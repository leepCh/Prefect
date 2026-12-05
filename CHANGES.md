# Changes

## Class timetable and calendar conflict guards

- Added a reviewed class-timetable flow: upload/parse, edit slots, commit one active timetable, weekly grid, and delete.
- Added `timetable` and `timetable_slots` tables with a partial unique index that allows only one `active` timetable; commits use `BEGIN IMMEDIATE` and are safe under concurrent requests.
- Added a one-time migration that renames the old timetable table to `timetable_legacy`, rebuilds `documents` for the new `class_timetable` type, and keeps the legacy schedule fallback.
- Added deterministic timetable parsing for weekdays, times, rooms, instructors, labs, and effective dates. Missing weekdays, ambiguous AM/PM times, and unparsed rows are surfaced as warnings instead of invented slots.
- Added structured HTTP `409` rejections for `duplicate_file`, `timetable_exists`, `calendar_conflict`, and `calendar_duplicate`.
- Added calendar upload guards and duplicate/conflict classification. Exact re-uploads are rejected before extraction; duplicates are skipped; any conflict rejects the whole commit; `DELETE /calendar/uploads/{doc_id}` supports deliberate replacement.
- Added the Timetable Streamlit page, dashboard no-class/exam captions, calendar conflict badges and disabled commit, and UI rendering for structured rejections.
- Added timetable-aware chat answers, a read-only `get_timetable` MCP tool, timetable course codes for deadline detection, and non-blocking warnings when slots fall on committed holidays/no-class days.
- Fixed a fresh-install issue where reading the active timetable before the data directory existed returned HTTP 500; it now returns an empty timetable.
- Added acceptance tests for timetable parsing, guards, concurrency, dashboard suppression, calendar conflicts/add-ons/replacement/OCR, and timetable chat.

## Data reset

- Verified the migration on a copy of the existing `~/.campus_chief/user_data.db`.
- Reset the local app data directory as approved.
