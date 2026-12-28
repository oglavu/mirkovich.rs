# Putashestvija

Run the site from the repository root with `docker compose --profile public up -d --build`.
It uses the existing Cloudflare Tunnel route to `http://web:8080`.

## Event phases

The event starts in phase 1 with proposals open. Control it from the server with Docker Compose.

| Command | Action |
| --- | --- |
| `docker compose exec putashestvija python app.py phase` | Show the current phase and submission counts. |
| `docker compose exec putashestvija python app.py proposals` | Print all columns and rows of the proposals table, including hidden destination names. |
| `docker compose exec putashestvija python app.py phase 2` | Close proposals and display the wheel during pitches. |
| `docker compose exec putashestvija python app.py phase 1` | Reopen proposals from phase 2. |
| `docker compose exec putashestvija python app.py phase 3` | Open ranking submissions after the pitches. |
| `docker compose exec putashestvija python app.py phase 5` | Close voting and publish results using the ballots received (at least one ballot required). |

During phase 1, each proposal appears on the wheel as a question mark. Participants enter destinations in Cyrillic, search OpenStreetMap, and select a real place from the results. Destination names are unique regardless of capitalization.

In phase 2, press Space to reveal one destination at a time in submission order. Each page tracks its own progress until you reload it or change phases. On the wheel, click a revealed destination with a presentation to open it in a new tab. These links remain available during voting in phase 3.

Anyone can vote in phase 3. The voter list starts with the proposers and adds new nicknames as they vote. Each voter must rank every destination exactly once. Submitting again under the same nickname replaces the previous ballot. Voting stays open until the organizer runs `phase 5`. The server totals the ranks (phase 4) and publishes the winner and full results (phase 5). The lowest total wins. Ties are broken by the most first-place rankings, then the most second-place rankings, and so on. Identical scores and rank counts produce joint winners.

Place search uses Nominatim with explicit search requests, a persistent SQLite result cache, and at least 1.1 seconds between upstream requests. The public service is limited to light use under the [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/). Set `NOMINATIM_URL` in `.env` to switch to a different Nominatim search endpoint.

Nicknames are case-insensitive and act as the group's identity for submissions and voting.

The SQLite database is stored in the `putashestvija-data` Docker volume and survives container rebuilds and restarts. Keep that volume to retain the event data.

To enable open voting on an existing database, run `docker compose up -d --build --no-deps putashestvija` before the first ballot. On startup the backend replaces the empty legacy `rankings` table so voters can participate without a proposal. If the legacy table contains ballots, startup stops before replacing it.

## Testing

Commands to clean database and transition to phase 1 clean:
```
docker compose stop putashestvija
docker compose rm -f putashestvija
docker volume rm mirkovichrs_putashestvija-data
docker compose up -d putashestvija
```
