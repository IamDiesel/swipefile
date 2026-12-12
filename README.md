# swipefile

**Swipe it, file it.** A local-first second brain for household paperwork, payments and to-dos.

Letters, e-mails and bank statements come in, a local language model reads them and puts one card in
front of you with the sentence that asks for action and a prepared next step. Swipe right and the step
is carried out (a task, a calendar entry, a reply, a Splitwise expense). Swipe left and the item is
filed without a task. Everything stays searchable in the archive either way.

This is a private after-hours project that I use for my own household. The interface and the code
comments are German. A few identifiers that existing data depends on keep the former working title
`brainmanager`: the database name, calendar UIDs, backup file names and the `BM_` environment variables.

## What it does

- **Inbox with cards.** Batch scans from the document feeder are split into single letters by the
  model and archived in Paperless-ngx. Mail is read over IMAP (read-only). Each item becomes a card
  that you decide with one swipe, on the phone or with the mouse.
- **Tasks and "Today".** Swipe a task right to finish it, left to move it to tomorrow. The start page
  shows what waits for a decision, what is overdue and which deadlines come up this week.
- **Cases with a timeline.** Threads such as "Tax 2025" collect letters, mails, tasks, appointments
  and handwritten notes. The model suggests a case, you confirm it. A graph view shows how entries
  are connected.
- **Calendar.** Appointments are written via CalDAV or to Google Calendar, several calendars and
  accounts side by side.
- **Contracts and subscriptions.** Recognised from letters and mails, merged into one entry with a
  history, with a card and a prepared cancellation letter ahead of the notice period.
- **Payments and Splitwise.** Bank statement import (CSV), filing of payments, and a swipe decides
  which ones are entered as shared expenses in Splitwise.
- **Tax folder.** Receipts are earmarked per year, checked and exported as one folder.
- **Knowledge store and search.** Remember, change and forget facts. One query language for you and
  for the model (phrases, exclusion, OR, wildcards, filters by sender, year, category, type).
- **Chat that knows the context.** Conversations with the model can be attached to a case and stay
  there.
- **Backup.** Daily, downloadable, restorable.

## Local first, cloud by permission

- Local models run through Ollama and a llama.cpp model server. Which model does which job is a
  setting. Measurements and the setup on a 6 GB graphics card are in `docs/modellmessung.md` and
  `docs/lokale-modelle.md` (German).
- Rules per data category decide what may leave the machine. Categories marked "local only" stay
  local regardless of the global switch.
- Claude can be connected through an MCP server (`mcp_server/`). It sees cases, tasks, the archive
  and contracts only as far as the settings release them. Health, tax and bank are locked until you
  release them. Claude proposes, you decide: its suggestions arrive as cards.

## Architecture

| Part | Where | Notes |
| --- | --- | --- |
| AI layer | `swipefile/ai` | one interface for chat, schema extraction and embeddings; providers Ollama and Claude |
| Core | `swipefile/core` | cases, tasks, contracts, payments, search language, knowledge, queue for model jobs |
| Modules | `swipefile/modules` | a module is a folder with `manifest.json` and `module.py`: letters, mail, calendar, Splitwise |
| HTTP API | `swipefile/api.py`, `api_*.py` | FastAPI, one file per area |
| Web UI | `swipefile/web` | plain HTML, CSS and JavaScript without a build step, touch and mouse |
| MCP server | `mcp_server/` | tools for Claude on top of the HTTP API |
| Services | `docker-compose.yml` | PostgreSQL with pgvector, Paperless-ngx |

## Getting started

Requires Python 3.12 or newer and Docker for the services.

```powershell
copy .env.example .env        # set passwords, optionally ANTHROPIC_API_KEY
py -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\pytest
docker compose --env-file .env up -d
.venv\Scripts\uvicorn swipefile.api:app --port 8000
```

Details in German: [README.de.md](README.de.md), `docs/eingang.md`, `docs/mail-kalender-einrichten.md`,
`docs/mcp-einrichten.md`, `docs/vertraege.md`, `docs/steuer.md`, `docs/wissen.md`, `docs/import.md`.

## Tests

`scripts/pruefen.py` runs the unit tests, a static check of the front-end scripts (ESLint, needs
Node), flow tests against a real database and, with `--browser`, the interface in a browser including
touch gestures. Flow and browser tests never touch real data: they create their own test database on
every run. All sample letters, names, addresses and account numbers in `tests/` are invented.

## Status and scope

Work in progress, built for one household and one machine. It is not a product, and it comes without
support. Use it as a reference or a starting point.

## License

[MIT](LICENSE)