"""Daily schedule and deadline overview."""

from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from ui import api
from ui.pages.common import call, frame, raw_response


def render() -> None:
    """Render today's classes, events and deadlines."""
    st.title("Dashboard")
    raw = {}
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    selected = st.date_input("Day", value=today)
    if api.demo_mode() and st.button("Load seed data"):
        call(raw, "seed", api.seed)
    result = call(raw, "schedule", api.schedule, selected.isoformat(), selected.isoformat())
    if result:
        days = result.get("days", [])
        if days:
            day = days[0]
            if day.get("banner"):
                st.info(day["banner"])
            st.caption(f"Effective weekday: {day.get('effective_weekday', '')}")
            st.subheader("Classes")
            st.dataframe(frame(day.get("classes", []), ["course_code", "start_time", "end_time", "room"]), use_container_width=True, hide_index=True)
            st.subheader("Calendar events")
            events = [{key:event.get(key) for key in ("title", "event_type", "start_at", "end_at")} for event in day.get("events", [])]
            st.dataframe(frame(events, ["title", "event_type", "start_at", "end_at"]), use_container_width=True, hide_index=True)
            st.subheader("Deadlines due that day")
            start, end = selected.isoformat() + "T00:00:00+05:30", selected.isoformat() + "T23:59:59+05:30"
            due = [item for item in result.get("deadlines", []) if start <= item.get("due_at", "") <= end]
            st.dataframe(frame(due, ["title", "course_code", "due_at", "status"]), use_container_width=True, hide_index=True)
        else:
            st.info("No schedule data for this day.")
    raw_response(raw)


render()
