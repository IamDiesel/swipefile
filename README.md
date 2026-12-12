# swipefile

**Swipe it, file it.** A self-hosted web app for household paperwork, payments and to-dos, built around local LLMs.

Scanned letters, e-mail and bank statements become cards. Each card shows the sentence that calls
for action and a suggested next step. Swiping right carries out the step (a task, a calendar entry,
a reply, a Splitwise expense). Swiping left files the item without a task. Either way it stays
searchable in the archive.

A private after-hours project, in daily use for one household. The interface and the code comments
are in German. A few identifiers that existing data depends on keep the former working title
`brainmanager`: the database name, calendar UIDs, backup file names and the `BM_` environment variables.

## Features

- **Inbox.** Batch scans from the document feeder, split into single letters by the model and
  archived in Paperless-ngx. Read-only IMAP for e-mail. One card per item, handled by touch or mouse.
- **Tasks and "Today".** Swipe right to complete a task, left to postpone it to tomorrow. A start
  page with pending decisions, overdue items and this week's deadlines.
- **Cases.** Threads such as "Tax 2025" with a timeline of letters, e-mails, tasks, appointments
  and notes. Suggested by the model, confirmed by the user. A graph view of how entries are linked.
- **Calendar.** Appointments written via CalDAV or to Google Calendar, with several calendars and
  accounts side by side.
- **Contracts and subscriptions.** Detected in letters and e-mails and merged into one entry with
  its history. A card with a draft cancellation letter ahead of each notice period.
- **Payments and Splitwise.** CSV import of bank statements. A swipe decides which payments are
  entered in Splitwise as shared expenses.
- **Tax folder.** Receipts flagged per year, reviewed and exported as one folder.
- **Knowledge store and search.** Facts that can be saved, edited and deleted. One query language
  for the user and the model: phrases, exclusion, OR, wildcards, and filters by sender, year,
  category and type.
- **Chat.** Conversations with the model, attached to a case and stored with it.
- **Backup.** Daily and on demand, with download and restore.

## Privacy

- **Local by default.** Local models run through Ollama and a llama.cpp server. Each job can be
  assigned to a different model. Benchmarks and the setup for a 6 GB graphics card are documented
  in `docs/modellmessung.md` and `docs/lokale-modelle.md` (German).
- **Rules per document category.** Categories marked "local only" never leave the machine,
  whatever the global setting.
- **Claude by permission.** An MCP server (`mcp_server/`) exposes cases, tasks, the archive and
  contracts only as far as the settings allow. Health, tax and bank documents stay locked until
  released. Suggestions from Claude arrive as cards and need a swipe like everything else.

## Architecture

| Part | Location | Notes |
| --- | --- | --- |
| AI layer | `swipefile/ai` | one interface for chat, schema-based extraction and embeddings; Ollama and Claude as providers |
| Core | `swipefile/core` | cases, tasks, contracts, payments, query language, knowledge store, job queue for the models |
| Modules | `swipefile/modules` | one folder per module with `manifest.json` and `module.py`: letters, mail, calendar, Splitwise |
| HTTP API | `swipefile/api.py`, `api_*.py` | FastAPI, one file per area |
| Web UI | `swipefile/web` | plain HTML, CSS and JavaScript, no build step, touch and mouse |
| MCP server | `mcp_server/` | tools for Claude on top of the HTTP API |
| Services | `docker-compose.yml` | PostgreSQL with pgvector, Paperless-ngx |

## Getting started

Requires Python 3.12 or later and Docker.

```powershell
copy .env.example .env        # set passwords, optionally ANTHROPIC_API_KEY
py -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\pytest
docker compose --env-file .env up -d
.venv\Scripts\uvicorn swipefile.api:app --port 8000
```

Further documentation is in German: [README.de.md](README.de.md), `docs/eingang.md`,
`docs/mail-kalender-einrichten.md`, `docs/mcp-einrichten.md`, `docs/vertraege.md`, `docs/steuer.md`,
`docs/wissen.md`, `docs/import.md`.

## Tests

`scripts/pruefen.py` runs everything in one go: unit tests, linting of the front-end scripts
(ESLint, requires Node), API tests against a real database and, with `--browser`, UI tests in a
browser including touch gestures. API and browser tests never touch real data. They create a fresh
test database on every run. All sample letters, names, addresses and account numbers in `tests/`
are fictitious.

## Status

Work in progress, built for one household and one machine. Not a product, and there is no support.
Meant as a reference or a starting point.

## License

[MIT](LICENSE)