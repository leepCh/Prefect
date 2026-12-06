# Campus Chief of Staff

Campus Chief is a local-first assistant for campus schedules, academic PDFs, deadlines, email review, and form preparation. It runs as a FastAPI backend with a Streamlit web console, stores its data in SQLite, and uses ChromaDB only for semantic document search.

Everything runs on your machine. Proposed actions wait in an approval queue until you review and approve them.

![Campus Chief dashboard](screenshots/debug-root.png)

## Features

- **Daily dashboard:** classes from the active timetable, calendar events, and deadlines for a selected day.
- **Calendar parser:** upload an academic calendar PDF, review extracted events and evidence, edit, then commit.
- **Class timetable:** parse and commit one active timetable that drives the dashboard, chat, and deadline course matching.
- **Documents and knowledge search:** ingest PDFs, search their content, and ask grounded questions with citations.
- **Deadline capture:** extract deadlines from email, or turn a quick note into a proposed deadline.
- **Approval queue:** review, edit, approve, reject, and execute actions. Nothing runs automatically.
- **Email sync:** read email over IMAP, or paste a message into the app for local classification.
- **Google Form preparation:** inspect a form and prepare suggested answers for review. The app does not submit forms.
- **Shared user details:** save your profile once and reuse it in the dashboard, chat, and form answers.
- **REST API and MCP server:** use the same workflows from scripts or MCP-compatible clients.

See [FEATURES.md](FEATURES.md) for the full feature list, page descriptions, and current limitations.

## Screenshots

### Dashboard

Classes, calendar events, and deadlines for the selected day. Holidays and reading days suppress classes; exam dates are flagged.

![Dashboard](screenshots/debug-root.png)

### Calendar Parser

Upload a calendar PDF and review parsed events with their source evidence before committing.

![Calendar parser](screenshots/calendar-parser.png)

### Approvals

Every proposed action is shown as a review card. You can approve, edit, or reject it.

![Approvals review](screenshots/approvals-review.png)

Editing a proposal uses typed fields instead of raw JSON.

![Approvals edit](screenshots/approvals-edit.png)

After saving, the card shows exactly what changed.

![Approvals changes](screenshots/approvals-changes.png)

### Documents and Knowledge Search

Ingest PDFs and manage indexed documents.

![Documents](screenshots/documents.png)

Search indexed content with filters for document type, course code, and result count.

![Knowledge search](screenshots/knowledge-search.png)

### Chat

Ask questions about your documents and campus records. Answers include their source.

![Chat](screenshots/chat-response.png)

## Requirements

- Python 3.11 or newer
- SQLite 3.37 or newer
- One configured LLM provider for extraction and chat tasks
- Tesseract for local OCR on scanned PDFs (optional but recommended on Debian/Ubuntu: `sudo apt install tesseract-ocr`)
- A Chromium-based browser with remote debugging for Google Form preparation (optional)

## Quick start

Clone the repository and move into it:

```bash
git clone <repository-url>
cd campusassistant
```

Create a virtual environment and install the backend plus the web console:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[ui]'
```

Create your local configuration from the example:

```bash
cp .env.example .env
```

Open `.env` and set at least one provider. Groq is the default in the example:

```dotenv
LLM_PROVIDER=groq
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=model_id_from_groq_console
```

To try the app without IMAP or real email, enable demo mode:

```dotenv
DEMO_MODE=1
```

Start the backend in one terminal:

```bash
uvicorn campus_chief.api.main:app --host 127.0.0.1 --port 8000
```

Start the web console in a second terminal, using the same virtual environment:

```bash
streamlit run ui/app.py
```

Open `http://localhost:8501` in your browser. The sidebar shows whether the backend is reachable and which LLM provider is active.

### First run

1. Open **User Details** and save your name, roll number, college email, branch, and semester.
2. If `DEMO_MODE=1`, use **Load seed data** on the Dashboard to load sample classes and email.
3. Go to **Emails**, paste a message, and it will be classified for deadlines.
4. Review any suggested actions on the **Approvals** page.

## Configuration

All settings come from `.env` or the process environment. Copy `.env.example` to `.env` and keep it out of version control.

| Variable | Purpose |
|---|---|
| `LLM_PROVIDER` | Active provider: `groq`, `openai`, `anthropic`, `grok`, or `gemini` |
| `LLM_FALLBACKS` | Comma-separated providers to try after a rate limit or outage |
| `GROQ_API_KEY`, `GROQ_MODEL` | Groq credentials and model ID |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | OpenAI credentials and model ID |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | Anthropic credentials and model ID |
| `XAI_API_KEY`, `GROK_MODEL` | xAI credentials and model ID |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini credentials and model ID |
| `DOC_ROUTER_MODEL`, `DOC_REPAIR_MODEL` | Models used for document routing and repair |
| `GROQ_VISION_MODEL` | Vision model for image-based extraction |
| `DEMO_MODE` | `1` enables seed data, the seed email source, and the dashboard seed button |
| `DATA_DIR` | Application data directory (default `~/.campus_chief/`) |
| `API_TOKEN` | Optional local API token sent as `X-API-Token` |
| `BROWSER_CDP_URL` | Chromium remote-debugging URL for Google Form preparation |
| `LLM_OUTPUT_LOG`, `LLM_ERROR_LOG` | Raw model response and error log paths |
| `IMAP_HOST`, `IMAP_USER`, `IMAP_APP_PASSWORD` | Email sync over IMAP |

Provider model IDs have no built-in defaults. Check each provider's current model list.

### Email setup

For a Google-hosted campus mailbox, use `imap.gmail.com` on SSL port 993 and a Google App Password, not your normal account password:

```dotenv
DEMO_MODE=0
IMAP_HOST=imap.gmail.com
IMAP_USER=your_full_campus_address
IMAP_APP_PASSWORD=your_16_digit_app_password
```

Google App Passwords require 2-Step Verification and may be disabled for work or school accounts. This project does not implement Gmail OAuth. If App Passwords are unavailable, ask campus IT or use the **Paste email** tab.

With demo mode enabled, the email sync source merges the bundled seed emails with messages saved through **Paste email**, so pasted messages are still classified.

### Google Forms setup

Start Brave or another Chromium-based browser with remote debugging enabled, sign into Google, and keep it running:

```bash
brave-browser --remote-debugging-port=9222 --user-data-dir="$HOME/.campus-chief-form-brave"
```

Confirm it is reachable at `http://127.0.0.1:9222/json/version`. Firefox is not supported for this connection. Campus Chief opens the form prefilled but does not submit it.

## Where data is stored

By default, application data lives in `~/.campus_chief/`. Set `DATA_DIR` to move it.

| Path | Contents |
|---|---|
| `user_data.db` | SQLite database: timetable, calendar events, deadlines, approvals, profile, pasted emails |
| `chroma_db/` | ChromaDB vectors for semantic search |
| `uploads/` | Uploaded PDFs |
| `exports/` | Generated `.ics` calendar files |
| `document_extractions/` | Raw extraction results and sidecars |
| `logs/llm_outputs.jsonl` | Successful raw model responses |
| `logs/llm_errors.jsonl` | Provider and validation failures |

Deadlines are stored in the `deadlines` table of `DATA_DIR/user_data.db`. Dismissed deadlines remain in the table but are hidden by the default **Active** filter on the Emails page.

Model logs can contain document text. Keep them private and delete them when no longer needed.

## API

The backend binds to `127.0.0.1:8000` by default. If `API_TOKEN` is set, send it as the `X-API-Token` header.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness |
| GET | `/llm/providers` | Provider names and configured flags |
| POST | `/calendar/parse` | Parse a calendar PDF |
| POST | `/calendar/commit` | Commit edited calendar drafts |
| GET | `/calendar/events?start=...&end=...` | Events overlapping a range |
| DELETE | `/calendar/uploads/{doc_id}` | Delete a calendar upload and its events |
| POST | `/timetable/parse` | Parse a class timetable PDF |
| POST | `/timetable/commit` | Commit reviewed timetable slots |
| GET | `/timetable` | Active timetable and slots |
| GET | `/timetable/week` | Active timetable as a weekly grid |
| DELETE | `/timetable/{id}` | Delete a timetable and its slots |
| POST | `/documents/ingest` | Ingest a PDF |
| GET | `/documents` | List indexed documents |
| DELETE | `/documents/{doc_id}` | Remove a document and its vectors |
| GET | `/knowledge/search?query=...` | Semantic document search |
| POST | `/chat` | Grounded document chat or SQLite date facts |
| GET | `/schedule?start=YYYY-MM-DD&end=YYYY-MM-DD` | Timetable, events, and pending deadlines |
| POST | `/capture/verbal` | Capture a deadline from a note |
| GET | `/deadlines?status=` | List deadlines |
| POST | `/deadlines/{id}/dismiss` | Dismiss a deadline |
| POST | `/deadlines/{id}/due` | Resolve a deadline saved without a date |
| POST | `/emails/paste` | Add an email to the local paste source |
| POST | `/sync/emails` | Classify email; accepts `force` and `max_results` |
| GET | `/approvals` | List approval cards |
| POST | `/approvals/{id}/approve` | Approve, optionally with an edited payload |
| POST | `/approvals/{id}/reject` | Reject an action |
| POST | `/actions/{id}/execute` | Execute an approved action |
| GET | `/forms/distill?url=...` | Inspect a Google Form |
| POST | `/forms/prepare` | Prepare suggested form answers |
| POST | `/forms/answers` | Add answers to a pending form action |
| GET/PUT | `/profile` | Read or save the student profile |
| GET | `/exports/{filename}` | Download a generated ICS file |
| POST | `/dev/seed` | Load demo data when `DEMO_MODE=1` |

Upload guards are deterministic and run before extraction. Duplicate files return HTTP `409` with `reason: "duplicate_file"`; a second timetable returns `reason: "timetable_exists"`; calendar date or title conflicts return `reason: "calendar_conflict"`; and an all-duplicate calendar commit returns `reason: "calendar_duplicate"`.

## MCP server

The optional MCP server uses stdio and exposes schedule, deadline, knowledge search, email sync, form, and approved-action tools:

```bash
python -m campus_chief.mcp_server
```

Approval and rejection are available only through REST.

## Tests

Install the development dependencies and run the test suite:

```bash
python -m pip install -e '.[dev,ui]'
pytest
```

Tests use a fake LLM provider and do not need API keys. The UI smoke tests require the `ui` extra. Chroma may download its default embedding model on first use.

## Troubleshooting

**The console says the backend is offline.** Make sure uvicorn is running on the URL in `BACKEND_URL` (default `http://127.0.0.1:8000`). If `API_TOKEN` is set in one process, set the same value in both.

**Model requests fail.** Check that `LLM_PROVIDER` matches the key and model variables you set. Rate limits and validation errors are written to `DATA_DIR/logs/llm_errors.jsonl`; successful raw responses are in `llm_outputs.jsonl`.

**Email sync fails.** IMAP requires the correct host, full address, and app password. Password login with a normal Google account password will not work. Use the paste tab if IMAP is unavailable.

**A PDF upload is rejected with 409.** The response `reason` explains the guard. To replace a calendar, delete its upload first. To replace a timetable, delete the active timetable first.

**Google Forms do not open.** Confirm the debugging browser is running and `BROWSER_CDP_URL` points at it, then verify `curl http://127.0.0.1:9222/json/version`.

**Start over with sample data.** Stop the app, back up or delete the contents of `~/.campus_chief/`, then start again. This removes all local data, including your profile.

## Project layout

```text
campus_chief/
  api/            FastAPI app and routers
  services/       email, deadlines, approvals, schedule, forms, console
  calendar/       calendar parsing, validation, and conflict checks
  timetable/      timetable parsing and repository
  doc_pipeline/   PDF inspection, extraction, routing, and repair
  knowledge/      ChromaDB storage, chunking, and search
  llm/            provider adapters and audit logging
  mcp_server.py   optional MCP server
db/               SQLite connection helpers
seed/             demo email data
ui/               Streamlit console and pages
screenshots/      console screenshots used in this README
tests/            pytest suite
```

## Security

- Keep `.env` private. It contains provider keys, IMAP credentials, and possibly the local API token.
- Never commit `.env` or any generated logs that may contain document text.
- Revoke an exposed API key or app password immediately.
- The backend is intended to bind to `127.0.0.1`. Do not expose it to a network without adding authentication and TLS.

## More documentation

- [FEATURES.md](FEATURES.md): complete feature list, page descriptions, and limitations
- [CHANGES.md](CHANGES.md): implementation notes for recent changes
- [ASSUMPTIONS.md](ASSUMPTIONS.md): design assumptions
