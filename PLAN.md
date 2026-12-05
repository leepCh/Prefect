# PLAN — One Timetable + Calendar Conflict Guards

Status: **Complete.** Implemented, tested, documented, and app data reset.

Today in the demo world: **Sat 2026-12-05**. Timezone everywhere: **Asia/Kolkata (+05:30)**.
Test PDFs live in `campus_chief_test_kit/` (the folder the prompt called `test_kit/`).

---

## 0. What already exists and must be reused

| Concern | Existing code | Reuse decision |
|---|---|---|
| PDF inspect / text+table extraction | `campus_chief/doc_pipeline/` (`parse_document`, `inspect`, `TableExtractor`, `OCRExtractor`, `repair`) | Reuse as-is for timetables via a new `DOC_TYPES["class_timetable"]` normalizer. No second PDF parser. |
| OCR fallback | `doc_pipeline/extractors/ocr.py` (Tesseract) | Reused automatically when `inspect()` says `needs_ocr`. |
| LLM repair fallback | `doc_pipeline/repair.py` | Extend the `repair()` prompt/schema for `class_timetable` only when deterministic extraction yields no slots. Never used for duplicate/conflict decisions. |
| Calendar parsing + review/edit UX | `calendar_parser.py`, `CalendarEventDraft`, `st.data_editor`, `/calendar/parse`, `/calendar/commit` | Mirror the same parse → review → commit flow for timetables. Add status badges to the existing calendar editor rather than a new UI. |
| Event model + kinds | `calendar_events` (`exam_window`, `holiday`, `timetable_override`, `fest`, `class`, `other`) | No new event kinds. Reading day / no-class / break detection reads existing `title`, `event_type`, and `attributes_json.evidence`. |
| Dashboard query | `services/schedule.py::get_schedule_and_deadlines`, `ui/pages/dashboard.py` | Extend the existing schedule service; keep response shape backwards-compatible (`days[].classes`, `events`, `deadlines`). |
| Upload registration + hashing | `services/documents.py::register_calendar_upload` (sha256, `documents.sha256 UNIQUE`) | Generalize to `register_upload(..., doc_type)`; keep deterministic `doc_id = "doc_" + sha256[:16]`. |
| Document table | `documents` (`filename`, `sha256`, `doc_type`, `ingested_at`, `metadata_json`) | Reuse for both upload types. Add `class_timetable` to the `doc_type` CHECK constraint via migration. |
| Delete by source doc | `DELETE /documents/{doc_id}` + `knowledge.store.delete_document` (cascades calendar events) | Reuse for calendar replace path. Add a timetable-specific delete that removes the active timetable and its source doc. |
| Chat schedule context | `services/knowledge.py::answer_chat` (DATE_TERMS → SQLite facts, max 50) | Add filtered, max-N timetable slot facts. Deterministic day/course filtering so “Monday” answers cannot leak other days. |
| MCP read tools | `mcp_server.py` (`EXPOSED_TOOLS`) | Add read-only `get_timetable` and update `EXPOSED_TOOLS`. |
| UI HTTP client | `ui/api.py`, `ui/common.py::call` | Add timetable calls; teach `call()` to render structured 409 rejections as `st.error` + details table, never raw JSON/stack trace. |
| Tests | `tests/…` (calendar parse/commit, schedule, MCP, UI smoke) | Keep all existing tests green; add `tests/test_timetable.py`, `tests/test_calendar_conflicts.py`, `tests/test_timetable_chat.py`. |

Note: the current calendar normalizer emits each event twice (table row + raw text). The guarded commit will **dedupe candidates by normalized title + dates** before classifying/inserting, so `01` is 20 unique dated events (not 40).

---

## 1. Schema changes (proposed)

All app timestamps are ISO strings with `+05:30`. Weekdays are integers **0=Monday … 6=Sunday** (Python `date.weekday()`).

```sql
-- New metadata table (replaces the old 5-column timetable table)
CREATE TABLE IF NOT EXISTS timetable (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  term_label TEXT,
  effective_start TEXT,              -- YYYY-MM-DD, nullable
  effective_end   TEXT,              -- YYYY-MM-DD, nullable
  source_doc_id TEXT REFERENCES documents(doc_id) ON DELETE CASCADE,
  file_sha256 TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','active')),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30')
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS ux_timetable_one_active
  ON timetable(status) WHERE status = 'active';
CREATE UNIQUE INDEX IF NOT EXISTS ux_timetable_file_sha256
  ON timetable(file_sha256) WHERE file_sha256 IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_timetable_source ON timetable(source_doc_id);

CREATE TABLE IF NOT EXISTS timetable_slots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  timetable_id INTEGER NOT NULL REFERENCES timetable(id) ON DELETE CASCADE,
  weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
  start_time TEXT NOT NULL,          -- HH:MM 24h
  end_time   TEXT NOT NULL,          -- HH:MM 24h
  course_code TEXT NOT NULL,
  course_name TEXT,
  slot_type TEXT NOT NULL DEFAULT 'other'
             CHECK (slot_type IN ('lecture','lab','tutorial','other')),
  room TEXT,
  instructor TEXT,
  notes TEXT,
  page INTEGER,
  source_text TEXT
) STRICT;
CREATE INDEX IF NOT EXISTS ix_timetable_slots_grid
  ON timetable_slots(timetable_id, weekday, start_time);
```

Calendar work needs **no new columns** (confirmed against the fixtures):
- `calendar_events.source_doc_id` already exists and cascades on document delete.
- `calendar_events.event_type` already has `class/exam_window/holiday/...`.
- Conflict details get `existing_source_file` from `documents.filename` via `source_doc_id`.

### Migration approach (`db/db.py`)
`init_connection()` currently runs `app.sql` on every connect. Add `_migrate(connection)` **before** `executescript`:
1. If `timetable` exists with legacy columns (`weekday`, `course_code`, no `status`):
   `ALTER TABLE timetable RENAME TO timetable_legacy;`
   New `timetable`/`timetable_slots` are then created by `app.sql`.
2. Rebuild `documents` only if its CHECK lacks `class_timetable`:
   create `documents_new` with the same columns + updated CHECK, `INSERT … SELECT`, drop/rename, recreate indexes. Run with `PRAGMA foreign_keys=OFF` around the rebuild.
3. Update `app.sql` (and the two mirrored copies `campus_chief/app.sql`, `db/app.sql`) with the new schema.
4. Fresh databases get everything from `app.sql`; migrations are idempotent.

Compatibility: `services/schedule.py` reads the active new timetable when present; if none exists it falls back to `timetable_legacy` (when that table exists) so old installs and the current demo seed still render. `console.load_demo_seed()` will write the new tables (draft/active legacy timetable) so `tests/test_console.py` keeps its behaviour.

---

## 2. API routes to add / change

| Method | Path | Behaviour |
|---|---|---|
| POST | `/timetable/parse` | Multipart PDF. Order of guards **before reading/parsing**: (a) sha256 matches an active timetable → `409 duplicate_file`; (b) another active timetable exists → `409 timetable_exists`; (c) parse via shared pipeline, persist a `draft` timetable + slots + warnings/evidence, return `{timetable_id, doc_id, slots, warnings, unparsed, effective_start, effective_end, extractor_used}`. |
| POST | `/timetable/commit` | JSON `{timetable_id, slots[], effective_start?, effective_end?, term_label?}`. Inside `BEGIN IMMEDIATE`: re-check active-timetable guard + file hash, validate edited slots, then `status='active'`. Unique partial index catches races → `409 timetable_exists`. |
| GET | `/timetable` | Active timetable + slots (or `null`). |
| GET | `/timetable/week` | Weekly grid data (Mon–Sun columns, ordered slots). |
| DELETE | `/timetable/{id}` | Explicit delete: removes timetable + slots (cascade) and its `class_timetable` source document/artifacts, so a replacement can be uploaded. UI requires confirmation. |
| POST | `/calendar/parse` | Keep response shape. Add per-candidate `status` (`NEW`/`DUPLICATE`/`CONFLICT`) + `conflicts` details. Exact duplicate file rejected **before** parse. `commit=true` uses guarded commit. |
| POST | `/calendar/commit` | Guarded atomic commit: classify; any conflict → `409 calendar_conflict` (nothing inserted); zero NEW → `409 calendar_duplicate`; else insert only NEW and return `{inserted, skipped_duplicates}`. |
| DELETE | `/calendar/uploads/{doc_id}` | Explicit “remove this committed calendar upload” (reuses document delete); no silent overwrite. Existing `DELETE /documents/{doc_id}` stays. |

### Structured rejection (shared)

```json
{"status":"rejected","reason":"duplicate_file|timetable_exists|calendar_conflict|calendar_duplicate",
 "message":"human text","details":{...}}
```

HTTP **409**. Implement one helper used by routers; `ui/common.call()` parses it and renders `st.error(message)` plus a short `st.dataframe(details)`.

### Deterministic algorithms (no LLM)

- `normalize_title_for_match()`: lowercase, strip leading/inline weekday prefixes, strip date tokens, strip parenthetical noise, remove punctuation, collapse whitespace.
- `titles_match(a, b)`: equality **or** one contains the other **or** `difflib.SequenceMatcher(...).ratio() >= TITLE_MATCH_THRESHOLD (0.85)` **or** matching first 4 meaningful tokens (handles existing titles that still contain the Notes column, e.g. `Fall Final Examinations Begin Exam timetable on portal` vs `Fall Final Examinations Begin`).
- Calendar classification per unique candidate: `DUPLICATE` (same event, same dates) / `CONFLICT` (same event, different dates; or overlapping exam windows with different boundaries; or overlapping holiday/break ranges with different boundaries) / `NEW`.
- Undated rows (e.g. “Third Week of July”, “TBA”) are never compared and never inserted with a date.
- Timetable time parser: `10:00 AM - 11:15 AM`, `10:00-11:15`, `10.00 - 11.15`, `14:00-16:00`, multiline cells. Normalize to `HH:MM`. If AM/PM is absent **and** hours are ≤12, flag the row as ambiguous instead of guessing.
- Weekday parser: `Mon/Monday/MON` → 0–6. Header mapping is case-insensitive with variants; cells are never concatenated across columns.
- Validation warnings (not auto-fixes): overlap within timetable, end ≤ start, missing room/course.
- Timetable commit cross-check (UI warnings only): classes on weekdays inside the effective range that fall on committed holidays.

---

## 3. Streamlit changes

- **New page `Timetable`** (`ui/pages/timetable.py`, added to `PAGES`):
  - Upload → parse → review/edit slots in `st.data_editor` (weekday, time, code, name, type, room, instructor) + effective dates.
  - “Commit timetable” (disabled/blocked with clear message if a 409 is returned).
  - Active timetable weekly grid (Mon–Sat columns, ordered time rows) + list view.
  - Delete button with explicit confirmation checkbox/id input; explains “delete first, then upload”.
  - Structured rejection rendering via `ui/common.call`.
- **Calendar Parser** (`ui/pages/calendar_parser.py`):
  - Add `status` column/badges (`NEW`/`DUPLICATE`/`CONFLICT`) and a side-by-side conflict table (new vs existing value, source file).
  - Disable **Commit** while any `CONFLICT` exists; show `calendar_duplicate` cleanly.
  - Keep the existing delete-source-document control; label it “Delete this calendar upload (replace path)”.
- **Dashboard** (`ui/pages/dashboard.py` + `services/schedule.py`):
  - Classes come from the active timetable for the selected weekday, ordered by start time, only within `effective_start..effective_end` when set.
  - On calendar days marked holiday / “no classes” / reading day / break range, suppress timetable classes and show `No classes: Reading Day` (etc.). Existing `exam_window` + classes render together with the exam labelled.
  - Keep existing calendar-event table; dedupe if the same class appears from both sources.
  - Fallback to `timetable_legacy` when no active new timetable exists.
- **Chat** (`services/knowledge.py`): timetable slots become `SCHEDULE` facts, filtered by weekday/course and capped (max 10). Class questions are answered deterministically from these filtered facts so “Monday” cannot include other weekdays. Never dump the full timetable.

---

## 4. Test plan (pytest, new files)

`tests/test_timetable.py`
1. `10` parses → 10 slots, no warnings; commit → active.
2. Mon CS301 10:00–11:15 Hall C-101; Fri CS301 lab 14:00–16:00 Lab L-3.
3. `11` while `10` active → 409 `timetable_exists`; no timetable row; `parse_document`/LLM mocked to assert not called.
4. Re-upload bytes of `10` → 409 `duplicate_file`.
5. Delete active, then `11` parses.
6. Two concurrent commits → exactly one succeeds (partial unique index).
7. Ambiguous/missing time or weekday → flagged in `unparsed`, not invented.
8. Dashboard Mon 2027-01-18 → CS301 10:00 + CS305 11:30; Sat 2026-12-05 (outside range) → no timetable classes.
9. Reading Day / no-class event suppresses classes with note.

`tests/test_calendar_conflicts.py`
10. Commit `01` → 20 dated events, 0 conflicts (undated rows stay undated).
11. Parse `12` after `01` → 4 CONFLICT + 1 DUPLICATE; commit rejected; DB unchanged.
12. Parse `13` after `01` → 2 DUPLICATE + 2 NEW; commit inserts 2, skips 2.
13. Re-upload `01` bytes → 409 `duplicate_file`.
14. Scanned `02` after `01` → accepted, no conflicts (needs Tesseract; see risk R1).
15. Delete calendar upload `01`, then commit `12` → accepted.
16. Unit tests for normalization + similarity (`"Mon Last Day of Classes - Fall Semester"` ~ `"Last Day of Classes - Fall Semester"`).

`tests/test_timetable_chat.py`
17. “What classes do I have on Monday?” → CS301 10:00 + CS305 11:30, nothing from other days.
18. “Where is my Database Systems lab?” → Lab L-3, Friday 14:00–16:00.

All tests use `tmp_path` + monkeypatched `settings.data_dir`; no real `~/.campus_chief` data and no API keys.

---

## 5. Data reset / test-kit

Per the request, after approval I will **reset app data** (not source code) before manual testing:
- Back up then clear `~/.campus_chief/user_data.db`, `chroma_db/`, `uploads/`, `document_extractions/`, `logs/` (or point `DATA_DIR` at a fresh folder).
- Manual demo uses `campus_chief_test_kit/` files `01`, `02`, `10`–`13`.
- Automated tests remain isolated in `tmp_path`.

---

## 6. Risks / open questions (max 5)

1. **Tesseract is not installed in this environment** (`which tesseract` fails, no sudo). Test 14 needs OCR for `02`. Options: (a) install/extract Tesseract locally for the run, (b) `pytest.skip` when unavailable, (c) use the configured vision LLM — but tests must stay offline/deterministic. Recommend (b) plus documenting `sudo apt install tesseract-ocr`; tell me if you want me to attempt a local install.
2. **Deleting a timetable**: should `DELETE /timetable/{id}` also delete its `class_timetable` source document and extraction sidecar? Recommend **yes** (clean replacement, no orphan docs).
3. **Legacy timetable rows**: keep `timetable_legacy` as a read-only dashboard fallback (recommended, preserves old data/tests) or discard them? Recommend keep.
4. **Existing committed titles are noisy** (they include the Notes column, e.g. `Fall Final Examinations Begin Exam timetable on portal`). Conflict matching will use the first-4-token / containment heuristic described above rather than requiring a re-import. Confirm this is acceptable; no historical rewrite.
5. **Reset confirmation**: the instruction “delete all the existing files and data” is read as resetting `~/.campus_chief` app data only (never source/git). Confirm before I delete the current DB (it currently has `01` committed: 20 events, 4 documents, 0 timetable rows).

---

## 7. Phased execution (all phases complete)

1. **Phase 1 (done)**: migrations, hashing helper, structured 409 helper, UI rejection rendering. Run `pytest`.
2. **Phase 2 (done)**: timetable schema/repository/parser/API, Streamlit page, dashboard + chat + MCP integration. Run `pytest`.
3. **Phase 3 (done)**: calendar classification/guards, calendar UI badges + delete path. Run `pytest`.
4. **Done**: updated `README.md`, `FEATURES.md`, `CHANGES.md`, ran full `pytest`.
5. **Done**: final summary delivered; only provider smoke tests are skipped without credentials.
