"""Deadline lifecycle tracker, manual entry, and ICS calendar export."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import streamlit as st

from ui import api
from ui.common import call, frame, raw_response

IST = ZoneInfo("Asia/Kolkata")
STATUS_OPTIONS = ("all", "pending", "in_progress", "needs_date", "submitted", "missed", "dismissed")
EDITABLE_STATUSES = ("pending", "in_progress", "submitted", "missed", "dismissed")
CHANNEL_OPTIONS = ("online_public", "portal_auth_walled", "web_form", "offline_physical")


def _render_summary(raw: dict) -> None:
    """Display top-level deadline counts and overdue alerts."""
    summary = call(raw, "summary", api.deadlines_summary)
    if not isinstance(summary, dict) or not summary:
        return
    counts = summary.get("counts") or {}
    cols = st.columns(5)
    cols[0].metric("Pending", int(counts.get("pending", 0)))
    cols[1].metric("In Progress", int(counts.get("in_progress", 0)))
    cols[2].metric("Overdue", int(summary.get("overdue_count", 0)))
    cols[3].metric("Needs Date", int(counts.get("needs_date", 0)))
    cols[4].metric("Submitted", int(counts.get("submitted", 0)))

    overdue = summary.get("overdue") or []
    if overdue:
        st.warning(f"{len(overdue)} deadline(s) are past due and still active.")


def _render_add_form(raw: dict) -> None:
    """Render a form to add a manual deadline."""
    with st.expander("Add manual deadline"):
        with st.form("manual_deadline_form", clear_on_submit=True):
            title = st.text_input("Title", placeholder="Submit OS Lab 4 report")
            col1, col2 = st.columns(2)
            course_code = col1.text_input("Course code (optional)", placeholder="CS301")
            channel = col2.selectbox("Submission channel", CHANNEL_OPTIONS, index=0)
            has_due = st.checkbox("Set due date & time", value=True)
            today = datetime.now(IST).date()
            d_col, t_col = st.columns(2)
            due_date = d_col.date_input("Due date", value=today + timedelta(days=1))
            due_time = t_col.time_input("Due time (IST)", value=time(23, 59))
            summary = st.text_area("Notes (optional)", height=70)
            submitted = st.form_submit_button("Create deadline")
            if submitted:
                if not title.strip():
                    st.error("Title is required.")
                else:
                    due_iso = (
                        datetime.combine(due_date, due_time, tzinfo=IST).isoformat(timespec="seconds")
                        if has_due
                        else None
                    )
                    created = call(
                        raw,
                        "create_deadline",
                        api.create_deadline,
                        title.strip(),
                        due_iso,
                        course_code=course_code.strip() or None,
                        summary=summary.strip() or None,
                        submission_channel=channel,
                    )
                    if created:
                        st.success(f"Saved deadline #{created.get('deadline_id')} ({created.get('status')}).")
                        st.rerun()


def _render_ics_export(raw: dict) -> None:
    """Render date-range ICS export controls."""
    with st.expander("Export schedule & deadlines (.ics)"):
        today = datetime.now(IST).date()
        c1, c2 = st.columns(2)
        start_day = c1.date_input("From", value=today, key="ics_start")
        end_day = c2.date_input("To", value=today + timedelta(days=14), key="ics_end")
        t1, t2, t3 = st.columns(3)
        inc_classes = t1.checkbox("Classes", value=True)
        inc_events = t2.checkbox("Calendar events", value=True)
        inc_deadlines = t3.checkbox("Deadlines", value=True)
        if st.button("Generate ICS export"):
            if end_day < start_day:
                st.error("End date must be on or after start date.")
            else:
                meta = call(
                    raw,
                    "export_ics",
                    api.export_schedule_ics,
                    start_day.isoformat(),
                    end_day.isoformat(),
                    include_classes=inc_classes,
                    include_events=inc_events,
                    include_deadlines=inc_deadlines,
                )
                if meta and meta.get("filename"):
                    ics_bytes = call(raw, "download_ics", api.download_export, meta["filename"])
                    if isinstance(ics_bytes, bytes):
                        st.session_state["_latest_ics"] = {
                            "filename": meta["filename"],
                            "data": ics_bytes,
                            "count": meta.get("event_count", 0),
                        }
        latest = st.session_state.get("_latest_ics")
        if latest:
            st.caption(f"Ready: {latest['filename']} ({latest['count']} event(s))")
            st.download_button(
                "Download .ics file",
                data=latest["data"],
                file_name=latest["filename"],
                mime="text/calendar",
            )


def render() -> None:
    """Render the Deadlines management console."""
    st.title("Deadlines")
    raw: dict = {}
    _render_summary(raw)
    _render_add_form(raw)
    _render_ics_export(raw)

    f1, f2 = st.columns([1, 2])
    selected_status = f1.selectbox("Status filter", STATUS_OPTIONS, index=0)
    course_filter = f2.text_input("Filter by course or title", placeholder="e.g. CS301 or lab")

    items = call(raw, "deadlines", api.deadlines, "" if selected_status == "all" else selected_status)
    if items is None:
        raw_response(raw)
        return

    query = course_filter.strip().casefold()
    if query:
        items = [
            item for item in items
            if query in str(item.get("course_code") or "").casefold()
            or query in str(item.get("title") or "").casefold()
        ]

    st.subheader(f"Deadlines ({len(items)})")
    if not items:
        st.info("No deadlines match the current filter.")
        raw_response(raw)
        return

    st.dataframe(
        frame(items, ["deadline_id", "title", "course_code", "due_at", "status", "source_type", "submission_channel"]),
        use_container_width=True,
        hide_index=True,
    )

    st.subheader("Update deadline")
    for item in items:
        did = item["deadline_id"]
        label = f"#{did} · {item.get('title', 'Untitled')}"
        if item.get("course_code"):
            label = f"#{did} · [{item['course_code']}] {item.get('title', 'Untitled')}"
        with st.expander(f"{label} — {item.get('status', 'pending')}"):
            st.caption(f"Due: {item.get('due_at') or 'Needs date'} | Channel: {item.get('submission_channel', 'online_public')}")
            if item.get("summary"):
                st.write(item["summary"])

            if item.get("status") == "needs_date":
                today = datetime.now(IST).date()
                dc, tc = st.columns(2)
                resolved_date = dc.date_input("Resolve date", value=today + timedelta(days=1), key=f"resolve_d_{did}")
                resolved_time = tc.time_input("Resolve time (IST)", value=time(23, 59), key=f"resolve_t_{did}")
                if st.button("Set due date", key=f"set_due_{did}"):
                    due_iso = datetime.combine(resolved_date, resolved_time, tzinfo=IST).isoformat(timespec="seconds")
                    if call(raw, f"set_due_{did}", api.set_deadline_due, did, due_iso):
                        st.success("Due date saved and moved to pending.")
                        st.rerun()

            current_status = item.get("status") if item.get("status") in EDITABLE_STATUSES else "pending"
            sc, bc = st.columns([2, 1])
            new_status = sc.selectbox(
                "Status",
                EDITABLE_STATUSES,
                index=EDITABLE_STATUSES.index(current_status),
                key=f"status_sel_{did}",
            )
            if bc.button("Save status", key=f"save_status_{did}"):
                updated = call(raw, f"status_{did}", api.update_deadline_status, did, new_status)
                if updated:
                    st.success(f"Updated #{did} to {updated.get('status')}.")
                    st.rerun()

    raw_response(raw)


render()
