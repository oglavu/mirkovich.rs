import argparse
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import groupby, pairwise
from pathlib import Path
from threading import Lock
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


DATABASE = Path(os.environ.get("DATABASE_PATH", "putashestvija.sqlite3"))
NOMINATIM_URL = os.environ.get("NOMINATIM_URL", "https://nominatim.openstreetmap.org/search")
SERBIAN_LATIN = "abcčćdđefghijklmnoprsštuvzž"
SERBIAN_CYRILLIC = "абцчћдђефгхијклмнопрсштувзж"
LATIN_TO_CYRILLIC = str.maketrans(SERBIAN_LATIN + SERBIAN_LATIN.upper(), SERBIAN_CYRILLIC + SERBIAN_CYRILLIC.upper())
search_lock = Lock()
last_search_time = 0.0


class RequestError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def normalized_lower(value):
    return unicodedata.normalize("NFKC", value).lower()


def connect():
    connection = sqlite3.connect(DATABASE, timeout=10)
    connection.create_function("normalized_lower", 1, normalized_lower, deterministic=True)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def database(write=False):
    connection = connect()
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
    finally:
        connection.close()


def initialize():
    with closing(connect()) as connection, connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript("""
            BEGIN IMMEDIATE;

            CREATE TABLE IF NOT EXISTS event (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                phase INTEGER NOT NULL CHECK (phase BETWEEN 1 AND 5)
            );
            INSERT OR IGNORE INTO event VALUES (1, 1);

            CREATE TABLE IF NOT EXISTS proposals (
                id INTEGER PRIMARY KEY,
                nickname TEXT NOT NULL,
                city TEXT NOT NULL,
                slides_url TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS proposals_nickname_lower ON proposals(normalized_lower(nickname));
            CREATE UNIQUE INDEX IF NOT EXISTS proposals_city_lower ON proposals(normalized_lower(city));

            CREATE TABLE IF NOT EXISTS voters (
                id INTEGER PRIMARY KEY,
                nickname TEXT NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS voters_nickname_lower ON voters(normalized_lower(nickname));
        """)

        # The old schema only allowed proposers to vote.
        foreign_keys = connection.execute("PRAGMA foreign_key_list(rankings)")
        if any(key[3] == "voter_id" and key[2] == "proposals" for key in foreign_keys):
            if connection.execute("SELECT 1 FROM rankings LIMIT 1").fetchone():
                raise RuntimeError("Expected an empty rankings table before enabling open voting.")
            connection.execute("DROP TABLE rankings")
            if current_phase(connection) >= 3:
                connection.execute("INSERT INTO voters (id, nickname) SELECT id, nickname FROM proposals")

        connection.execute("""
            CREATE TABLE IF NOT EXISTS rankings (
                voter_id INTEGER NOT NULL REFERENCES voters(id),
                city_id INTEGER NOT NULL REFERENCES proposals(id),
                rank INTEGER NOT NULL CHECK (rank > 0),
                PRIMARY KEY (voter_id, city_id),
                UNIQUE (voter_id, rank)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS scores (
                city_id INTEGER PRIMARY KEY REFERENCES proposals(id),
                score INTEGER NOT NULL
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS place_searches (
                query TEXT PRIMARY KEY,
                results TEXT NOT NULL
            );
        """)
        columns = connection.execute("PRAGMA table_info(proposals)")
        if not any(column[1] == "slides_url" for column in columns):
            connection.execute("ALTER TABLE proposals ADD COLUMN slides_url TEXT")


def current_phase(connection):
    return connection.execute("SELECT phase FROM event WHERE id = 1").fetchone()[0]


def set_phase(connection, phase):
    connection.execute("UPDATE event SET phase = ? WHERE id = 1", (phase,))


def text_field(data, field, limit):
    value = data.get(field)
    field_name = {"nickname": "надимак", "city": "дестинацију"}[field]
    if not isinstance(value, str):
        raise RequestError(f"Дедер унеси {field_name}.")
    value = " ".join(unicodedata.normalize("NFC", value).split())
    if not value or len(value) > limit or any(unicodedata.category(char).startswith("C") for char in value):
        raise RequestError(f"Не мре. Мораш унети {field_name} (од 1 до {limit} знакова).")
    return value


def is_cyrillic_name(value):
    words = re.split(r"[ ,’'-]+", value)
    return all(word and all(char.isalpha() and unicodedata.name(char, "").startswith("CYRILLIC") for char in word) for word in words)


def validate_place_query(data):
    query = text_field(data, "city", 80)
    if not is_cyrillic_name(query):
        raise RequestError("Не мре. Назив места унесидер ћирилицом.")
    return query


def cyrillic_place_name(result):
    names = result.get("namedetails") or {}
    for candidate in (names.get("name:sr-Cyrl"), names.get("name:sr"), names.get("name:sr-Latn"), result.get("name"), names.get("name")):
        if not isinstance(candidate, str):
            continue
        name = " ".join(unicodedata.normalize("NFC", candidate).split())
        for latin, cyrillic in (("dž", "џ"), ("lj", "љ"), ("nj", "њ")):
            name = name.replace(latin.upper(), cyrillic.upper()).replace(latin.capitalize(), cyrillic.upper()).replace(latin, cyrillic)
        name = name.translate(LATIN_TO_CYRILLIC)
        if 0 < len(name) <= 80 and is_cyrillic_name(name):
            return name
    return None


def fetch_places(query):
    global last_search_time
    params = urlencode({"q": query, "format": "jsonv2", "namedetails": 1, "addressdetails": 1,
                        "featureType": "settlement", "limit": 8, "accept-language": "sr-Cyrl,sr,sr-Latn,en"})
    request = Request(f"{NOMINATIM_URL}?{params}", headers={
        "User-Agent": "Putashestvija/1.0 (https://putashestvija.mirkovich.rs)",
        "Accept": "application/json",
    })
    time.sleep(max(0, 1.1 - (time.monotonic() - last_search_time)))
    last_search_time = time.monotonic()
    try:
        with urlopen(request, timeout=10) as response:
            results = json.load(response)
        if not isinstance(results, list):
            raise ValueError("Invalid geocoder response")
    except (URLError, TimeoutError, ValueError, OSError) as error:
        raise RequestError("Нешто неће. Пробај опет.", 503) from error

    places = {}
    for result in results:
        if not isinstance(result, dict) or result.get("osm_type") not in {"node", "way", "relation"} or not isinstance(result.get("osm_id"), int):
            continue
        name = cyrillic_place_name(result)
        if name:
            place_id = f"{result['osm_type']}:{result['osm_id']}"
            places[place_id] = {"id": place_id, "name": name, "description": result.get("display_name") or name}
    return list(places.values())


def search_places(data):
    query = validate_place_query(data)
    key = normalized_lower(query)
    with search_lock:
        with database() as connection:
            if current_phase(connection) != 1:
                raise RequestError("Предлагање дестинација је завршено.", 409)
            cached = connection.execute("SELECT results FROM place_searches WHERE query = ?", (key,)).fetchone()
        if cached is not None:
            return {"places": json.loads(cached["results"])}

        places = fetch_places(query)
        with database(write=True) as connection:
            if current_phase(connection) != 1:
                raise RequestError("Предлагање дестинација је завршено.", 409)
            connection.execute("INSERT INTO place_searches (query, results) VALUES (?, ?)", (key, json.dumps(places, ensure_ascii=False)))
        return {"places": places}


def validate_slides_url(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    error = "Унесидер исправан Google Slides или Google Drive линк за презентацију."
    if not isinstance(value, str):
        raise RequestError(error)
    value = value.strip()
    if len(value) > 2048 or re.search(r"[\s\x00-\x1f\x7f\\]", value):
        raise RequestError(error)
    try:
        url = urlsplit(value)
    except ValueError:
        raise RequestError(error) from None
    if url.scheme == "https":
        if url.netloc.lower() == "docs.google.com" and re.match(
            r"^/presentation/(?:u/\d+/)?d/(?:e/)?[\w-]+(?:/|$)", url.path
        ):
            return value
        if url.netloc.lower() == "drive.google.com" and (
            re.match(r"^/file/d/[\w-]+(?:/|$)", url.path)
            or (url.path == "/open" and re.search(r"(?:^|&)id=[\w-]+(?:&|$)", url.query))
        ):
            return value
    raise RequestError(error)


def submit_proposal(data):
    nickname = text_field(data, "nickname", 40)
    slides_url = validate_slides_url(data.get("slides_url"))
    query = validate_place_query(data)
    place_id = data.get("place_id")
    with database(write=True) as connection:
        if current_phase(connection) != 1:
            raise RequestError(f"Касно {nickname} на Косово стиже. Предлагање дестинација је завршено.", 409)
        cached = connection.execute("SELECT results FROM place_searches WHERE query = ?", (normalized_lower(query),)).fetchone()
        places = json.loads(cached["results"]) if cached else []
        place = next((place for place in places if place["id"] == place_id), None)
        if place is None:
            raise RequestError("Изаберидер место из резултата претраге.")
        city = place["name"]
        existing = connection.execute(
            "SELECT nickname FROM proposals WHERE normalized_lower(city) = normalized_lower(?)", (city,)
        ).fetchone()
        if existing and normalized_lower(existing["nickname"]) != normalized_lower(nickname):
            raise RequestError(f"Касно {nickname} на Косово стиже. Та дестинација је већ предложена. Изаберидер другу.", 409)
        connection.execute("""
            INSERT INTO proposals (nickname, city, slides_url)
            VALUES (?, ?, ?)
            ON CONFLICT(normalized_lower(nickname)) DO UPDATE SET
                nickname = excluded.nickname, city = excluded.city,
                slides_url = CASE WHEN ? THEN excluded.slides_url ELSE proposals.slides_url END
        """, (nickname, city, slides_url, "slides_url" in data))


def show_proposals():
    with database() as connection:
        cursor = connection.execute("SELECT * FROM proposals ORDER BY id")
        headers = [column[0] for column in cursor.description]
        rows = [tuple("" if value is None else str(value) for value in row) for row in cursor]

    widths = [max(len(value) for value in column) for column in zip(headers, *rows)]
    print(" | ".join(header.ljust(width) for header, width in zip(headers, widths)))
    print("-+-".join("-" * width for width in widths))
    for row in rows:
        print(" | ".join(value.ljust(width) for value, width in zip(row, widths)))


def tally(connection):
    set_phase(connection, 4)
    connection.execute("""
        INSERT INTO scores (city_id, score)
        SELECT city_id, SUM(rank) FROM rankings GROUP BY city_id
    """)
    set_phase(connection, 5)


def submit_ballot(data):
    nickname = text_field(data, "nickname", 40)
    ranking = data.get("ranking")
    if not isinstance(ranking, list) or any(type(city_id) is not int for city_id in ranking):
        raise RequestError("Рангирајдер све дестинације пре слања гласа.")
    with database(write=True) as connection:
        if current_phase(connection) != 3:
            raise RequestError(f"Касно {nickname} на Косово стиже. Гласање је завршено.", 409)
        cities = {row[0] for row in connection.execute("SELECT id FROM proposals")}
        if len(ranking) != len(cities) or set(ranking) != cities:
            raise RequestError("Рангирајдер сваку дестинацију тачно једном пре слања гласа.")
        connection.execute("""
            INSERT INTO voters (nickname) VALUES (?)
            ON CONFLICT(normalized_lower(nickname)) DO NOTHING
        """, (nickname,))
        voter_id = connection.execute(
            "SELECT id FROM voters WHERE normalized_lower(nickname) = normalized_lower(?)", (nickname,)
        ).fetchone()[0]
        connection.execute("DELETE FROM rankings WHERE voter_id = ?", (voter_id,))
        connection.executemany(
            "INSERT INTO rankings (voter_id, city_id, rank) VALUES (?, ?, ?)",
            [(voter_id, city_id, rank) for rank, city_id in enumerate(ranking, 1)],
        )


def get_state():
    with database() as connection:
        phase = current_phase(connection)
        if phase == 1:
            count = connection.execute("SELECT COUNT(*) FROM proposals").fetchone()[0]
            cities = [{"id": index, "name": "?"} for index in range(1, count + 1)]
        elif phase in (2, 3):
            cities = [dict(row) for row in connection.execute(
                "SELECT id, city AS name, slides_url FROM proposals ORDER BY id"
            )]
        else:
            cities = [dict(row) for row in connection.execute(
                "SELECT id, city AS name FROM proposals ORDER BY id"
            )]
        if phase <= 2:
            voter_rows = connection.execute("""
                SELECT nickname, 0 AS voted FROM proposals ORDER BY normalized_lower(nickname)
            """)
        else:
            voter_rows = connection.execute("""
                SELECT v.nickname, EXISTS (
                    SELECT 1 FROM rankings r WHERE r.voter_id = v.id
                ) AS voted
                FROM voters v ORDER BY normalized_lower(v.nickname)
            """)
        voters = [
            {"nickname": row["nickname"], "voted": bool(row["voted"])}
            for row in voter_rows
        ]
        state = {
            "phase": phase, "cities": cities, "voters": voters,
            "participants": len(voters), "ballots": sum(voter["voted"] for voter in voters),
        }
        if phase == 5:
            scores = [dict(row) for row in connection.execute("""
                SELECT p.id, p.city AS name, s.score
                FROM scores s JOIN proposals p ON p.id = s.city_id
                ORDER BY normalized_lower(p.city)
            """)]
            rank_counts = {city["id"]: [0] * len(cities) for city in cities}
            votes = {}
            for row in connection.execute("""
                SELECT voter.id, voter.nickname, r.city_id, r.rank
                FROM rankings r JOIN voters voter ON voter.id = r.voter_id
                ORDER BY normalized_lower(voter.nickname), r.rank
            """):
                vote = votes.setdefault(row["id"], {"nickname": row["nickname"], "ranking": []})
                vote["ranking"].append(row["city_id"])
                rank_counts[row["city_id"]][row["rank"] - 1] += 1

            def result_key(score):
                return score["score"], tuple(-count for count in rank_counts[score["id"]])

            scores.sort(key=result_key)
            best_result = result_key(scores[0])
            state["winners"] = [score["id"] for score in scores if result_key(score) == best_result]

            for _, tied_scores in groupby(scores, key=lambda score: score["score"]):
                # Identical rank counts share a position. Compare adjacent distinct positions.
                groups = [list(group) for _, group in groupby(tied_scores, key=result_key)]
                for higher, lower in pairwise(groups):
                    higher_counts = rank_counts[higher[0]["id"]]
                    lower_counts = rank_counts[lower[0]["id"]]
                    rank = next(i for i, (a, b) in enumerate(zip(higher_counts, lower_counts)) if a != b)
                    for score in higher + lower:
                        marker = {"rank": rank + 1, "count": rank_counts[score["id"]][rank]}
                        markers = score.setdefault("tiebreakers", [])
                        if marker not in markers:
                            markers.append(marker)

            state["scores"] = scores
            state["votes"] = list(votes.values())
        return state


def change_phase(phase, force=False):
    if force and phase != 5:
        raise RequestError("The --force option is only available for phase 5.")
    with database(write=True) as connection:
        current = current_phase(connection)
        if phase == current:
            return phase
        if current == 3 and phase == 5:
            if not connection.execute("SELECT 1 FROM rankings LIMIT 1").fetchone():
                raise RequestError("At least one ballot is required to calculate results.")
            tally(connection)
            return phase
        if (current, phase) not in {(1, 2), (2, 1), (2, 3)}:
            raise RequestError("Open proposals (1), then pitches (2), then voting (3). Close voting with phase 5.")
        if phase == 2 and not connection.execute("SELECT 1 FROM proposals LIMIT 1").fetchone():
            raise RequestError("At least one place must be proposed before closing proposals.")
        if phase == 3:
            connection.execute("INSERT INTO voters (id, nickname) SELECT id, nickname FROM proposals")
        set_phase(connection, phase)
        return phase


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/state":
            self.send_json(200, get_state())
        else:
            self.send_json(404, {"error": "Нема јбг."})

    def do_POST(self):
        try:
            handlers = {"/api/places": search_places, "/api/proposals": submit_proposal, "/api/ballots": submit_ballot}
            if self.path not in handlers:
                raise RequestError("Нема јбг.", 404)
            if self.headers.get_content_type() != "application/json":
                raise RequestError("Пошаљи податке у ЈСОН формату.", 415)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 32768:
                    raise ValueError
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError
            except (ValueError, UnicodeError):
                raise RequestError("Не ваља.") from None
            result = handlers[self.path](data)
            self.send_json(200, get_state() if result is None else result)
        except RequestError as error:
            self.send_json(error.status, {"error": str(error)})


def main():
    parser = argparse.ArgumentParser(description="Putashestvija trip voting")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve")
    commands.add_parser("proposals", help="Print the complete proposals table.")
    phase_command = commands.add_parser("phase")
    phase_command.add_argument("number", type=int, choices=range(1, 6), nargs="?")
    phase_command.add_argument("--force", action="store_true", help="Optional when closing voting with phase 5.")
    args = parser.parse_args()
    if args.command == "proposals":
        show_proposals()
        return
    initialize()
    if args.command == "serve":
        ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
    else:
        try:
            if args.force or args.number is not None:
                change_phase(args.number, force=args.force)
            state = get_state()
            print(f"Phase {state['phase']} | {len(state['cities'])} proposals | {state['ballots']} ballots")
        except RequestError as error:
            sys.exit(str(error))


if __name__ == "__main__":
    main()
