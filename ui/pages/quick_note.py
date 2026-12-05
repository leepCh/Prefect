"""Capture a verbal deadline and queue it for approval."""

from datetime import datetime, time
from zoneinfo import ZoneInfo

import streamlit as st

from ui import api
from ui.common import call, raw_response

IST = ZoneInfo("Asia/Kolkata")


def render() -> None:
    """Render verbal note input and resolved deadline response."""
    st.title("Quick Note (verbal)")
    raw = {}
    note = st.text_area("What did you hear?", placeholder="DAA assignment due Friday 5 PM")
    now = datetime.now(IST)
    ref_date = st.date_input("Reference date (Asia/Kolkata)", value=now.date())
    ref_time = st.time_input("Reference time", value=now.time().replace(tzinfo=None))
    if st.button("Capture deadline", disabled=not note.strip()):
        reference = datetime.combine(ref_date, ref_time, tzinfo=IST)
        result = call(raw, "capture", api.capture_verbal, note, reference.astimezone(IST).isoformat(timespec="seconds"))
        if result:
            deadline = result.get("deadline", {})
            st.success(f"Captured: {deadline.get('title', note)}")
            st.write(f"Course: {deadline.get('course_code') or 'not matched'}")
            if deadline.get("due_at"):
                st.write(f"Due: {deadline.get('due_at')}")
            else:
                st.warning("No exact date was found, so nothing was invented. Resolve the date in Approvals or on the Dashboard.")
            st.write(f"Status: {result.get('status', deadline.get('status', 'pending'))}")
            st.write("Approval card")
            st.json({key:result.get(key) for key in ("action_id", "status", "deadline_id") if key in result})
    raw_response(raw)


render()
