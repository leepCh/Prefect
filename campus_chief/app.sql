PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS student_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    full_name TEXT NOT NULL,
    roll_number TEXT NOT NULL,
    college_email TEXT NOT NULL,
    personal_email TEXT,
    branch TEXT NOT NULL,
    current_semester INTEGER NOT NULL CHECK (current_semester BETWEEN 1 AND 12),
    preferences_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(preferences_json)),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30')
) STRICT;

CREATE TABLE IF NOT EXISTS documents (
  doc_id TEXT PRIMARY KEY,
  filename TEXT NOT NULL,
  doc_type TEXT NOT NULL CHECK (doc_type IN ('academic_calendar','course_plan','grade_card','assignment_pdf','ordinance_rules','resume_portfolio','past_form_answer','ordinance','resume')),
  course_code TEXT,
  sha256 TEXT NOT NULL UNIQUE,
  page_count INTEGER,
  chunk_count INTEGER NOT NULL DEFAULT 0,
  stored_path TEXT,
  metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
  ingested_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30'),
  -- Legacy columns retained for existing callers/data compatibility.
  chroma_namespace TEXT NOT NULL DEFAULT 'student_knowledge_base',
  file_name TEXT,
  sha256_hash TEXT,
  uploaded_at TEXT
) STRICT;

CREATE TABLE IF NOT EXISTS calendar_events (
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_doc_id TEXT REFERENCES documents(doc_id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  event_type TEXT NOT NULL CHECK (event_type IN ('exam_window','holiday','timetable_override','fest','class','other')),
  start_at TEXT NOT NULL,
  end_at TEXT NOT NULL,
  attributes_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(attributes_json)),
  CHECK (end_at >= start_at)
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS ux_calendar_events_dedupe ON calendar_events(source_doc_id, title, start_at, end_at);
CREATE INDEX IF NOT EXISTS ix_calendar_events_range ON calendar_events(start_at, end_at);

CREATE TABLE IF NOT EXISTS timetable (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  weekday TEXT NOT NULL CHECK (weekday IN ('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday')),
  course_code TEXT NOT NULL,
  start_time TEXT NOT NULL,
  end_time TEXT NOT NULL,
  room TEXT
) STRICT;

CREATE TABLE IF NOT EXISTS deadlines (
    deadline_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_doc_id TEXT REFERENCES documents(doc_id) ON DELETE SET NULL,
    external_ref_id TEXT UNIQUE,
    gmail_message_id TEXT,
    dedupe_key TEXT UNIQUE,
    course_code TEXT,
    title TEXT NOT NULL,
    due_at TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('email','verbal_note','assignment_pdf','manual')),
    submission_channel TEXT NOT NULL CHECK (submission_channel IN ('offline_physical','portal_auth_walled','online_public','web_form')),
    details_accessible INTEGER NOT NULL DEFAULT 1 CHECK (details_accessible IN (0,1)),
    channel_meta_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(channel_meta_json)),
    summary TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','in_progress','submitted','missed','dismissed')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30')
) STRICT;
CREATE INDEX IF NOT EXISTS idx_deadlines_status_due ON deadlines(status, due_at);

CREATE TABLE IF NOT EXISTS approval_queue (
    action_id INTEGER PRIMARY KEY AUTOINCREMENT,
    deadline_id INTEGER REFERENCES deadlines(deadline_id) ON DELETE CASCADE,
    action_type TEXT NOT NULL CHECK (action_type IN ('sync_calendar_event','create_email_draft','populate_web_form')),
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    reasoning TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'awaiting_approval' CHECK (status IN ('awaiting_approval','approved','rejected','executed','failed')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30'),
    resolved_at TEXT,
    dedupe_key TEXT UNIQUE
) STRICT;
CREATE INDEX IF NOT EXISTS idx_approval_status ON approval_queue(status, created_at);

CREATE TABLE IF NOT EXISTS sync_state (
    channel TEXT PRIMARY KEY CHECK (channel IN ('imap_college','gmail_oauth')),
    last_sync_epoch INTEGER NOT NULL,
    last_synced_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS email_classifications (
    message_id TEXT PRIMARY KEY,
    classified_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30'),
    result_json TEXT NOT NULL CHECK (json_valid(result_json))
) STRICT;

CREATE TABLE IF NOT EXISTS pasted_emails (
    message_id TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    sender TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    received_at TEXT NOT NULL
) STRICT;
