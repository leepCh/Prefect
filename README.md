# Campus Chief of Staff backend

A local-first FastAPI backend for campus schedules, academic PDFs, deadlines, email review, and evidence-backed form preparation. SQLite is the source of truth; ChromaDB is used only for semantic retrieval. Proposed actions wait in an approval queue until approved through REST.

## Setup

Requires Python 3.11 or newer and SQLite 3.37 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
cp .env.example .env
```

Set `DATA_DIR` in `.env` if you want data somewhere other than `~/.campus_chief/`. The directory contains `user_data.db`, `chroma_db/`, `uploads/`, and `exports/`. Secrets belong in environment variables or `.env`; `.env` is ignored by Git.

Successful raw LLM responses are recorded in `DATA_DIR/logs/llm_outputs.jsonl`; provider and validation failures are recorded separately in `DATA_DIR/logs/llm_errors.jsonl`. Override paths with `LLM_OUTPUT_LOG` and `LLM_ERROR_LOG`. View them with `tail -f ~/.campus_chief/logs/llm_outputs.jsonl` and `tail -f ~/.campus_chief/logs/llm_errors.jsonl` when using the default data directory. The files exclude prompts and image payloads, rotate at 10 MB (three backups), and use owner-only permissions. Model outputs and extraction sidecars can contain document text, so keep them private and delete them when no longer needed. Document routing and repair use `DOC_ROUTER_MODEL` and `DOC_REPAIR_MODEL` (both default to `openai/gpt-oss-20b` on Groq); `GROQ_VISION_MODEL` defaults to `qwen/qwen3.8-27b` for vision only.

Groq is the default provider in the example configuration. Set `LLM_PROVIDER=groq`, then set `GROQ_API_KEY` and `GROQ_MODEL`. Groq uses its OpenAI-compatible API endpoint. Choose the model ID in your Groq Console; for calendar, email, and form extraction, select a model that supports Groq Structured Outputs. Model availability and rate limits vary by model and account.

```dotenv
LLM_PROVIDER=groq
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=model_id_from_groq_console
LLM_FALLBACKS=openai
```

Rate limits are surfaced immediately instead of blocking the request through a long retry delay. Providers in `LLM_FALLBACKS` are tried right away after a rate limit or temporary outage. For example, `LLM_FALLBACKS=openai,anthropic` requires those providers' keys and model variables too. `grok` is a separate xAI provider; it is not the same as `groq`.

Other provider keys/model variables are `ANTHROPIC_API_KEY`/`ANTHROPIC_MODEL`, `OPENAI_API_KEY`/`OPENAI_MODEL`, `XAI_API_KEY`/`GROK_MODEL`, and `GEMINI_API_KEY`/`GEMINI_MODEL`. Provider model names have no code defaults; check each provider's current model list.

### Local API token

The API is bound to `127.0.0.1`. `API_TOKEN` is optional. If left blank, the local API accepts requests without a token. To enable the check, put the same private value in `.env`; the backend validates `X-API-Token` and the Streamlit client sends it automatically. Use a random value, do not reuse an account password, and do not paste it into source code or chat.

### Google Workspace IMAP

The IMAP adapter uses SSL on port 993. For a Google-hosted campus mailbox, the usual host is `imap.gmail.com`; use the complete mailbox address as `IMAP_USER`. Put a Google **App Password**, not the regular account password, in `IMAP_APP_PASSWORD`:

```dotenv
DEMO_MODE=0
IMAP_HOST=imap.gmail.com
IMAP_USER=your_full_campus_address
IMAP_APP_PASSWORD=your_16_digit_app_password
```

Google App Passwords are 16-digit passcodes and require 2-Step Verification. Google may hide or disable this option for work or school accounts, including when an organization restricts it. If the App Passwords page is unavailable or IMAP login is rejected, ask campus IT whether IMAP and App Password access are enabled; this backend does not implement Gmail OAuth. Remove display spaces from the App Password when copying it into `.env`. App Passwords are credentials: keep `.env` private and revoke the App Password if it is exposed.

Use `DEMO_MODE=1` instead to select the included seed emails and reveal the dashboard's seed-data button. With demo mode off and valid IMAP credentials, email sync uses IMAP; without IMAP settings it uses messages saved through the Paste Email tab.

For Google Forms, start Brave or another Chromium-based browser with remote debugging enabled, sign into Google in that browser, and keep it running. On Linux with Brave installed, run `brave-browser --remote-debugging-port=9222 --user-data-dir="$HOME/.campus-chief-form-brave"`. Check that `curl http://127.0.0.1:9222/json/version` returns JSON, then use **Distill** in the Forms page. The backend connects with Playwright over CDP at `BROWSER_CDP_URL` (default `http://127.0.0.1:9222`). Firefox does not support this CDP connection; use Brave or another Chromium-based browser. Campus Chief opens the form prefilled but does not submit it.

## Run

```bash
uvicorn campus_chief.api.main:app --host 127.0.0.1 --port 8000
```

The separate MCP server uses stdio:

```bash
python -m campus_chief.mcp_server
```

## HTTP endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness |
| GET | `/llm/providers` | Provider names and configured flags, never keys |
| POST | `/calendar/parse` | Multipart calendar PDF parse; `academic_year_hint`, `mode`, and `commit` are optional fields |
| POST | `/calendar/commit` | Commit edited calendar drafts as JSON `{ "doc_id": "...", "drafts": [...] }` |
| GET | `/calendar/events?start=...&end=...` | Events overlapping the timestamp range |
| DELETE | `/calendar/uploads/{doc_id}` | Delete a calendar upload and its committed events before trying a replacement |
| POST | `/timetable/parse` | Multipart class-timetable parse; rejected with `409` before extraction when a timetable is active or the file was uploaded before |
| POST | `/timetable/commit` | Commit reviewed slots as JSON `{ "timetable_id": "...", "slots": [...], "effective_start": "...", "effective_end": "..." }` |
| GET | `/timetable` | The single active timetable and its slots |
| GET | `/timetable/week` | Active slots grouped into a weekly grid |
| DELETE | `/timetable/{id}` | Delete a timetable and its slots |
| DELETE | `/documents/{doc_id}` | Remove SQLite and Chroma records |
| POST | `/documents/ingest` | Multipart PDF ingestion with `doc_type` and optional `course_code` |
| GET | `/documents` | List registered documents |
| POST | `/chat` | Grounded document chat or SQLite-backed date facts |
| GET | `/knowledge/search?query=...` | Semantic document search with optional filters |
| GET | `/schedule?start=YYYY-MM-DD&end=YYYY-MM-DD` | Effective timetable, events, and pending deadlines |
| POST | `/capture/verbal` | JSON `{ "raw_note": "...", "reference_iso": "...+05:30" }` |
| GET | `/approvals` | Pending approval cards |
| POST | `/approvals/{id}/approve` | Approve, optionally with `edited_payload` |
| POST | `/approvals/{id}/reject` | Reject a pending action |
| POST | `/actions/{id}/execute` | Execute an already approved action |
| POST | `/emails/paste` | Add a raw email to the local paste source |
| POST | `/sync/emails` | Sync and classify email; accepts `force` and `max_results` query parameters |
| GET | `/deadlines?status=` | List deadlines |
| POST | `/deadlines/{id}/dismiss` | Dismiss a deadline |
| POST | `/dev/seed` | Idempotent sample data loader, available only with `DEMO_MODE=1` |
| GET | `/exports/{filename}` | Download a generated ICS export |
| GET | `/forms/distill?url=...` | Inspect a Google Form in attached Chrome |
| POST | `/forms/prepare` | Queue evidence-backed suggested answers for review |
| POST | `/forms/answers` | Add user answers to a pending form approval |
| GET/PUT | `/profile` | Read or save the local student profile used as form evidence |

Calendar timestamps and other application timestamps use the Asia/Kolkata `+05:30` offset. The MCP server exposes schedule, deadline proposal/capture, knowledge search, email sync, form distillation, approved action execution, and a read-only `get_timetable` tool. Approval and rejection are available only through REST.

Upload guards are deterministic and run before any LLM extraction. Duplicate file uploads return HTTP `409` with `reason: "duplicate_file"`; a second timetable returns `reason: "timetable_exists"`; calendar date/title conflicts return `reason: "calendar_conflict"`; and an all-duplicate calendar commit returns `reason: "calendar_duplicate"`. Every rejection uses `{ "status": "rejected", "reason": "...", "message": "...", "details": {...} }`.

The **User Details** page stores a shared, editable profile: required name, roll number, college email, branch, and current semester, plus optional contact and application facts. Campus Chief uses these details across the app, including the sidebar greeting, dashboard, direct answers to personal chat questions, and form preparation. Google Form controls stay locked until the required profile fields are complete. When answering missing form fields, matching answers can be saved back to User Details for later reuse. Profile facts are sent to the configured LLM when the user clicks **Prepare**. File uploads and grid questions must still be completed in Google Forms.

The Calendar page has one **Parse calendar** action. It reads selectable text and tables first, uses OCR/vision for scans, and displays the extracted text, table cells, event drafts, and separate successful-response and error logs in the expanded extraction-details panel. Exact dates are required; relative descriptions such as “Third Week of July” are shown with an explanation and are not converted into invented dates. Before extraction, an exact re-upload of an already committed calendar is rejected. After parsing, each candidate is marked `NEW`, `DUPLICATE`, or `CONFLICT`: duplicates are skipped, and a commit containing any conflict is rejected atomically so no partial calendar is written. To replace a wrong calendar upload, delete that upload first and parse the replacement.

The **Timetable** page uploads a class timetable, shows parsed weekday/time slots for review and editing, and commits one active timetable. Commit returns non-blocking warnings when a slot falls on a committed holiday or no-class day. A second timetable cannot be uploaded while one is active; delete the current timetable first. The dashboard reads classes from the active timetable, suppresses them on holidays and no-class calendar days, flags exam dates, and falls back to the legacy timetable only when no new active timetable exists. Chat answers class, lab, and weekday questions from the active timetable only. The commit is atomic, so concurrent attempts leave exactly one active timetable.

PDF extraction uses one shared inspect → route → deterministic extract → validate/repair pipeline. It preserves raw extraction JSON under `DATA_DIR/document_extractions/`, and stores the normalized fields and warnings with each indexed document. Text layers and tables are extracted locally first; the LLM is used only to classify routing or repair a low-confidence result. Scanned PDFs use local Tesseract when installed (`sudo apt install tesseract-ocr` on Debian/Ubuntu). Vision extraction is reserved for explicit vision/automatic fallback and is blocked for PDFs with a text layer. Image and DOCX inspection/extraction are supported by the same pipeline; upload screens currently accept PDFs.

## Tests

```bash
pytest
```

Tests use `FakeProvider` for model output and do not need API keys. Install `python -m pip install -e '.[ui]'` to include the Streamlit `AppTest` checks. Chroma uses its bundled `DefaultEmbeddingFunction`; it may need to download its default ONNX model on first use.

## Test console

Install the UI extra with `python -m pip install -e '.[ui]'`. Run the API and console in separate terminals from the repository root:

```bash
# Terminal 1
uvicorn campus_chief.api.main:app --host 127.0.0.1 --port 8000

# Terminal 2
streamlit run ui/app.py
```

The console reads `BACKEND_URL` (default `http://127.0.0.1:8000`) and `API_TOKEN` from the environment or `.env`; the latter is sent as `X-API-Token`. Set `DEMO_MODE=1` in both processes to enable the dashboard's repeatable seed button and seed email source. Streamlit uses only the HTTP API and does not access backend services or databases directly.
