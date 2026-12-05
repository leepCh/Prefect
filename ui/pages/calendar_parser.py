"""Academic calendar parse, edit, commit, and event review page."""

import html
import json
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from campus_chief.calendar.validation import normalize_title, validate_event_candidate
from ui import api
from ui.common import call, frame, raw_response

EVENT_TYPES = ["exam_window", "holiday", "timetable_override", "fest", "class", "other"]
EDIT_FIELDS = ["selected", "title", "event_type", "start_date", "end_date", "start_time", "end_time", "all_day", "notes", "override_day_of_week", "confidence", "status", "conflict_with", "check", "evidence", "source_page"]
STATUS_CLASSES = {"committed": "approved", "approved": "approved", "pending": "pending", "rejected": "rejected", "edited": "edited"}


def _event_attributes(event: dict) -> dict:
    """Read an event's attributes JSON without trusting its shape."""
    value = event.get("attributes_json")
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _format_event_date(value: str | None) -> str:
    """Format a stored timestamp as a short human date."""
    if not value:
        return "Not set"
    try:
        return datetime.fromisoformat(str(value)).strftime("%a %d %b %Y")
    except ValueError:
        return str(value)


def _format_event_range(start_at: str | None, end_at: str | None) -> str:
    """Show one date, or a range when start and end fall on different days."""
    start_label = _format_event_date(start_at)
    end_label = _format_event_date(end_at)
    return start_label if start_label == end_label else f"{start_label} – {end_label}"


def _conflict_text(detail: dict | None) -> str:
    """Format a conflict detail for one review row."""
    if not detail:
        return ""
    return (
        f"Existing: {detail.get('existing_date')} "
        f"({detail.get('existing_source_file')})"
    )


def _ledger_html(events: list[dict]) -> str:
    """Render committed events as an escaped, wrapping HTML ledger."""
    rows = []
    for event in events:
        attributes = _event_attributes(event)
        status = str(attributes.get("status") or "committed")
        status_class = STATUS_CLASSES.get(status.casefold().replace(" ", "_"), "edited")
        title = html.escape(str(event.get("title") or "Untitled"))
        evidence = attributes.get("evidence")
        evidence_text = html.escape(str(evidence)).replace("\n", "<br>") if evidence else "Not set"
        debug = f"event_id={event.get('event_id')} source_doc_id={event.get('source_doc_id')}"
        rows.append(
            "<tr>"
            f'<td class="date">{html.escape(_format_event_range(event.get("start_at"), event.get("end_at")))}</td>'
            f'<td class="title" title="{html.escape(debug)}">{title}</td>'
            f'<td><span class="cc-status cc-status--{status_class}">{html.escape(status.replace("_", " ").upper())}</span></td>'
            f'<td><div class="cc-evidence">{evidence_text}</div></td>'
            "</tr>"
        )
    return (
        '<div class="cc-ledger-wrap"><table class="cc-ledger">'
        "<thead><tr><th>Date</th><th>Title</th><th>Status</th><th>Evidence</th></tr></thead>"
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )


def render() -> None:
    """Render calendar upload and review workflow."""
    st.title("Calendar Parser")
    st.caption("Upload a calendar once. The app reads text and tables first, then uses OCR for scans and AI only when a result needs repair.")
    raw = {}
    upload = st.file_uploader("Calendar PDF", type=["pdf"])
    academic_year = st.text_input("Academic year hint", value="2026-27")
    if st.button("Parse calendar", disabled=upload is None):
        st.session_state.pop("calendar_parse_raw", None)
        st.session_state.pop("calendar_drafts", None)
        st.session_state.pop("calendar_editor", None)
        st.session_state.pop("calendar_debug_text", None)
        parsed = call(raw, "parse", api.parse_calendar, upload.name, upload.getvalue(), academic_year, "auto")
        if parsed:
            st.session_state.pop("calendar_editor", None)
            st.session_state["calendar_doc_id"] = parsed["doc_id"]
            rows = []
            for draft in parsed.get("drafts", []):
                rows.append({
                    **draft,
                    "selected": True,
                    "status": draft.get("match_status") or "NEW",
                    "conflict_with": _conflict_text(draft.get("conflict_with")),
                    "check": "⚠️" if draft.get("confidence", 1) < 0.6 else "",
                })
            st.session_state["calendar_drafts"] = rows
            st.session_state["calendar_parse_raw"] = parsed
    parsed = st.session_state.get("calendar_parse_raw")
    if parsed:
        if parsed.get("drafts"):
            st.success(f"Found {len(parsed['drafts'])} event candidates. Review their dates and evidence before committing.")
        else:
            st.warning("No event candidates were produced. Open the extraction details below to see what text/table data was read and whether AI repair ran.")
        for warning in parsed.get("warnings", []):
            st.warning(warning)
        statuses = parsed.get("candidate_statuses") or []
        conflicts = [item.get("detail") for item in statuses if item.get("status") == "CONFLICT" and item.get("detail")]
        duplicates = sum(1 for item in statuses if item.get("status") == "DUPLICATE")
        new_count = sum(1 for item in statuses if item.get("status") == "NEW")
        if statuses:
            st.caption(f"New: {new_count} · Duplicates: {duplicates} · Conflicts: {len(conflicts)}")
        if conflicts:
            st.error("Conflicts must be resolved before this calendar can be committed. The commit button is disabled.")
            st.dataframe(frame(conflicts), use_container_width=True, hide_index=True)

        debug = parsed.get("debug") or {}
        with st.expander("Why did parsing do this? · extraction details", expanded=True):
            st.write(f"Extractor: **{parsed.get('extractor_used', 'unknown')}** · Raw text: **{len(debug.get('raw_text') or '')} characters** · Tables: **{len(debug.get('tables') or [])}**")
            diagnostics = debug.get("diagnostics") or []
            if diagnostics:
                st.dataframe(frame(diagnostics), use_container_width=True, hide_index=True)
            tab_text, tab_tables, tab_fields, tab_llm = st.tabs(["Extracted text", "Extracted tables", "Events before/after repair", "LLM activity"])
            with tab_text:
                st.text_area("Text read from the PDF", debug.get("raw_text") or "No selectable text was extracted.", height=240, disabled=True, key="calendar_debug_text")
            with tab_tables:
                tables = debug.get("tables") or []
                if tables:
                    for index, table in enumerate(tables, start=1):
                        st.caption(f"Table {index}")
                        st.dataframe(frame(table), use_container_width=True, hide_index=True)
                else:
                    st.info("No PDF tables were detected.")
            with tab_fields:
                st.caption("Raw candidates come from the PDF table/text rules. Final events are what the review table uses.")
                st.json({"before_repair": debug.get("raw_fields", []), "final_fields": debug.get("fields", [])})
            with tab_llm:
                logs = call(raw, "llm_logs", api.llm_logs, 8)
                if logs:
                    output_tab, error_tab = st.tabs(["Successful responses", "Errors"])
                    with output_tab:
                        st.caption(f"Response file: {logs.get('paths', {}).get('outputs', 'unknown')}")
                        if not logs.get("outputs"):
                            st.info("No successful model responses logged yet. The parser may have completed without needing an LLM call.")
                        for record in reversed(logs.get("outputs", [])):
                            title = f"{record.get('timestamp', '')} · {record.get('model') or record.get('provider')} · response"
                            st.markdown(f"**{title}**")
                            st.json(record)
                            st.divider()
                    with error_tab:
                        st.caption(f"Error file: {logs.get('paths', {}).get('errors', 'unknown')}")
                        if not logs.get("errors"):
                            st.info("No model errors logged.")
                        for record in reversed(logs.get("errors", [])):
                            title = f"{record.get('timestamp', '')} · {record.get('model') or record.get('provider')} · error"
                            st.markdown(f"**{title}**")
                            st.json(record)
                            st.divider()
    rows = st.session_state.get("calendar_drafts", [])
    if rows:
        for draft in rows:
            try:
                draft["check"] = "⚠️" if float(draft.get("confidence", 1) or 1) < 0.6 else ""
            except (TypeError, ValueError):
                draft["check"] = "⚠️"
        editor = st.data_editor(
            pd.DataFrame(rows),
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            column_order=EDIT_FIELDS,
            column_config={
                "selected": st.column_config.CheckboxColumn("Commit", default=True),
                "event_type": st.column_config.SelectboxColumn("Event type", options=EVENT_TYPES, required=True),
                "all_day": st.column_config.CheckboxColumn("All day"),
                "check": st.column_config.TextColumn("Check", disabled=True),
                "status": st.column_config.TextColumn("Status", disabled=True),
                "conflict_with": st.column_config.TextColumn("Conflicting existing event", disabled=True),
                "confidence": st.column_config.NumberColumn("Confidence", min_value=0.0, max_value=1.0, format="%.2f"),
            },
            key="calendar_editor",
        )
        st.session_state["calendar_drafts"] = editor.to_dict(orient="records")
        has_conflicts = any(str(row.get("status") or "").upper() == "CONFLICT" for row in editor.to_dict(orient="records"))
        if st.button("Commit selected", disabled=has_conflicts):
            selected = editor[editor["selected"].fillna(False)]
            drafts = []
            for row in selected.to_dict(orient="records"):
                draft = {}
                for key in ["title", "event_type", "start_date", "end_date", "start_time", "end_time", "all_day", "notes", "override_day_of_week", "confidence", "evidence", "source_page"]:
                    value = row.get(key)
                    if pd.isna(value):
                        value = None
                    if key == "all_day" and value is None:
                        value = True
                    draft[key] = value
                draft["original_label"] = row.get("original_label")
                if draft["title"] and draft["start_date"] and draft["end_date"]:
                    draft["title"] = normalize_title(draft["title"])
                    valid, reason = validate_event_candidate(draft)
                    if not valid:
                        st.warning(f"Skipped '{draft['title'] or 'untitled'}': {reason}")
                        continue
                    drafts.append(draft)
            if drafts:
                committed = call(raw, "commit", api.commit_calendar, st.session_state.get("calendar_doc_id", ""), drafts)
                if committed:
                    st.success(f"Inserted {committed.get('inserted', 0)}; skipped {committed.get('skipped', 0)}.")
            else:
                st.warning("Select at least one complete draft.")

    st.subheader("Committed events")
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    default_end = date(today.year, 12, 31)
    selected_range = st.date_input("Event range", value=(today, default_end), key="calendar_range")
    if isinstance(selected_range, tuple):
        start_date, end_date = selected_range if len(selected_range) == 2 else (selected_range[0], selected_range[0])
    else:
        start_date = end_date = selected_range
    start = datetime.combine(start_date, time.min, tzinfo=ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds")
    end = datetime.combine(end_date, time(23, 59, 59), tzinfo=ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds")
    events = call(raw, "events", api.calendar_events, start, end)
    if events is not None:
        if events:
            st.markdown(_ledger_html(events), unsafe_allow_html=True)
        else:
            st.info("No committed events in this range.")
        with st.expander("Advanced: raw event data"):
            st.json(events)
        doc_ids = sorted({item.get("source_doc_id") for item in events if item.get("source_doc_id")})
        for doc_id in doc_ids:
            if st.button(f"Delete committed calendar upload {doc_id} (replace path)", key=f"calendar_delete_{doc_id}"):
                call(raw, f"delete_{doc_id}", api.delete_calendar_upload, doc_id)
    raw.pop("llm_logs", None)
    raw_response(raw)


render()
