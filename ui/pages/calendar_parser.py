"""Academic calendar parse, edit, commit, and event review page."""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from ui import api
from ui.pages.common import call, frame, raw_response

EVENT_TYPES = ["exam_window", "holiday", "timetable_override", "fest", "class", "other"]
EDIT_FIELDS = ["selected", "title", "event_type", "start_date", "end_date", "start_time", "end_time", "all_day", "override_day_of_week", "confidence", "check", "evidence", "source_page"]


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
                rows.append({**draft, "selected": True, "check": "⚠️" if draft.get("confidence", 1) < 0.6 else ""})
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
                "confidence": st.column_config.NumberColumn("Confidence", min_value=0.0, max_value=1.0, format="%.2f"),
            },
            key="calendar_editor",
        )
        st.session_state["calendar_drafts"] = editor.to_dict(orient="records")
        if st.button("Commit selected"):
            selected = editor[editor["selected"].fillna(False)]
            drafts = []
            for row in selected.to_dict(orient="records"):
                draft = {}
                for key in ["title", "event_type", "start_date", "end_date", "start_time", "end_time", "all_day", "override_day_of_week", "confidence", "evidence", "source_page"]:
                    value = row.get(key)
                    if pd.isna(value):
                        value = None
                    if key == "all_day" and value is None:
                        value = True
                    draft[key] = value
                draft["original_label"] = row.get("original_label")
                if draft["title"] and draft["start_date"] and draft["end_date"]:
                    drafts.append(draft)
            if drafts:
                committed = call(raw, "commit", api.commit_calendar, st.session_state.get("calendar_doc_id", ""), drafts)
                if committed:
                    st.success(f"Inserted {committed.get('inserted', 0)}; skipped {committed.get('skipped', 0)}.")
            else:
                st.warning("Select at least one complete draft.")

    st.subheader("Committed events")
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    default_end = date(today.year, 12, 31) if today.month <= 12 else today
    start_date, end_date = st.date_input("Event range", value=(today, default_end), key="calendar_range")
    start = datetime.combine(start_date, time.min, tzinfo=ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds")
    end = datetime.combine(end_date, time(23, 59, 59), tzinfo=ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds")
    events = call(raw, "events", api.calendar_events, start, end)
    if events is not None:
        st.dataframe(frame(events), use_container_width=True, hide_index=True)
        doc_ids = sorted({item.get("source_doc_id") for item in events if item.get("source_doc_id")})
        for doc_id in doc_ids:
            if st.button(f"Delete source document {doc_id}", key=f"calendar_delete_{doc_id}"):
                call(raw, f"delete_{doc_id}", api.delete_document, doc_id)
    raw.pop("llm_logs", None)
    raw_response(raw)


render()
