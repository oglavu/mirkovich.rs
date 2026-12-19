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
| `docker compose exec putashestvija python app.py phase 5 --force` | Close voting early and publish results using the ballots received (at least one ballot required). |

During phase 1, each proposal appears on the wheel as a question mark. Destination names must use the Serbian Latin alphabet and are unique regardless of capitalization. Destination names are revealed in phase 2. Every proposal nickname counts as one participant. Each participant must rank every destination exactly once. They can replace their ballot until the last participant submits. The server then automatically totals the ranks (phase 4) and publishes the winner and full results (phase 5). The lowest total wins. Ties are broken by the most first-place rankings, then the most second-place rankings, and so on. Identical scores and rank counts produce joint winners.

Nicknames are case-insensitive and act as the group's identity for submissions and voting.

The SQLite database is stored in the `putashestvija-data` Docker volume and survives container rebuilds and restarts. Keep that volume to retain the event data.

## Testing

Commands to clean database and transition to phase 1 clean:
```
docker compose stop putashestvija
docker compose rm -f putashestvija
docker volume rm mirkovichrs_putashestvija-data
docker compose up -d putashestvija
```
