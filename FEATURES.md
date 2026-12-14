# Campus Chief of Staff

Campus Chief of Staff is a local-first assistant for keeping campus schedules, academic documents, deadlines, and related tasks in one place. It provides a FastAPI backend, a Streamlit web console, and an optional MCP server.

## What it can do

- **View a daily campus dashboard:** See classes from the active timetable, calendar events, and deadlines due for a selected day. Holidays and reading days suppress classes; exam dates are flagged.
- **Parse academic calendars:** Upload a PDF, extract text and tables, review candidate events and their evidence, edit the results, and commit selected events. Re-uploads of a committed calendar are rejected, duplicates are skipped, and any date/title conflict rejects the whole commit. Scanned PDFs can use local OCR; AI repair is used when extraction needs help. The parser keeps extraction details and reports why it did or did not create events.
- **Upload a class timetable:** Parse a PDF into weekday/time slots, review and edit them, and commit one active timetable. A second timetable is rejected until the current one is deleted. The timetable drives dashboard classes, chat answers, deadline course matching, and the weekly grid.
- **Upload and search documents:** Ingest PDFs into the local knowledge base, search their contents, and ask questions with document-based citations.
- **Track deadlines:** Capture a deadline as a note, add manual deadlines, update deadline statuses (`pending`, `in_progress`, `submitted`, `missed`, `dismissed`), or review deadline suggestions extracted from email.
- **Weekly digest & ICS export:** View a 7-day schedule and deadline digest on the Dashboard, and export classes, calendar events, and deadlines to a multi-event `.ics` calendar file.
- **Review actions before execution:** Suggested actions appear in an approval queue. Users can approve, edit, or reject them; supported actions execute only after approval.
- **Sync email:** Read email through the configured IMAP source, or paste messages into the app. The app can identify deadline suggestions for review.
- **Prepare Google Form answers:** Inspect a form and prepare evidence-backed suggested answers. Answers are saved for review; the app does not submit the form.
- **Save editable user details:** Maintain a shared profile on the User Details page. Campus Chief uses saved identity and academic details in the sidebar, dashboard, personal chat answers, and form preparation. Matching form answers can be remembered for future forms.
- **Inspect model activity:** Successful raw model responses and errors are logged separately in `~/.campus_chief/logs/llm_outputs.jsonl` and `~/.campus_chief/logs/llm_errors.jsonl`. The Calendar Parser also displays these logs.
- **Use the API or MCP server:** Core schedule, document, email, deadline, search, form, and approved-action workflows are available through the REST API. An MCP server exposes selected tools to MCP-compatible clients.

## Web console

The Streamlit console has these pages:

| Page | What it is for |
|---|---|
| Dashboard | Daily classes, events, deadlines, and 7-day digest |
| Deadlines | Filter, create, update deadlines, and export `.ics` schedules |
| Calendar Parser | Parse, inspect, edit, and commit calendar events |
| Timetable | Upload, review, edit, and commit the active class timetable |
| Documents | Upload PDFs and manage indexed documents |
| Knowledge Search | Search indexed document content |
| Chat | Ask questions about campus records and documents |
| Quick Note (verbal) | Turn a written or dictated note into a proposed deadline |
| Approvals | Review, edit, approve, reject, and execute proposed actions |
| Emails | Sync or paste email and review deadline suggestions |
| Forms | Inspect a Google Form and prepare suggested answers |

## Data and model setup

SQLite stores application records. ChromaDB supports semantic document retrieval. By default, application data is stored under `~/.campus_chief/`; `DATA_DIR` can point it elsewhere. Groq is the default LLM provider in the example configuration, and other providers can be configured with environment variables. Model calls are made only for tasks that need them; straightforward extraction can finish without an LLM request.

For Google-hosted email, configure IMAP and a Google App Password if the account and organization allow it. Google Forms support attaches to Brave or another Chromium-based browser started with remote debugging; Firefox is not supported for this connection.

## Run locally

Install the project and optional UI dependencies, configure `.env` using `.env.example`, then start the backend and console in separate terminals:

```bash
python -m pip install -e '.[ui]'
cp .env.example .env
uvicorn campus_chief.api.main:app --host 127.0.0.1 --port 8000
```

```bash
streamlit run ui/app.py
```

The console opens at `http://localhost:8501`. For installation details, configuration, API routes, and troubleshooting, see [README.md](README.md).

## Current limitations

- Calendar rows need explicit dates to become dated events. Descriptions such as “Third Week of July” are not assigned an invented day.
- Only one class timetable can be active at a time; replacement requires deleting the current timetable and its source upload first.
- Exactly one active timetable is enforced in SQLite, and a conflicted calendar commit is rejected atomically.
- Scanned calendar PDFs need Tesseract for local OCR; vision fallback requires a configured vision model.
- Email sync depends on working IMAP access. Gmail OAuth is not implemented.
- Form preparation requires a compatible Google Form and an already-running, signed-in Brave or Chromium debugging session. Forms are not submitted automatically.
- The interface is a local test console built with Streamlit.
