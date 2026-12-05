"""Class timetable upload, review, commit, weekly grid and delete page."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from campus_chief.timetable.parsing import WEEKDAYS
from ui import api
from ui.common import call, frame, raw_response

SLOT_TYPES = ["lecture", "lab", "tutorial", "other"]
EDIT_FIELDS = ["weekday", "start_time", "end_time", "course_code", "course_name", "slot_type", "room", "instructor", "notes"]


def _grid_frame(slots: list[dict]) -> pd.DataFrame:
    """Pivot slots into a simple Monday-Saturday by time grid."""
    times = sorted({f"{slot['start_time']}-{slot['end_time']}" for slot in slots})
    rows = []
    for label in times:
        row = {"Time": label}
        for index, name in enumerate(WEEKDAYS[:6]):
            cell = [
                f"{slot['course_code']} {slot.get('course_name') or ''}".strip()
                + (f" ({slot['room']})" if slot.get("room") else "")
                for slot in slots
                if slot["weekday"] == index and f"{slot['start_time']}-{slot['end_time']}" == label
            ]
            row[name] = "\n".join(cell)
        rows.append(row)
    return pd.DataFrame(rows, columns=["Time", *WEEKDAYS[:6]])


def render() -> None:
    """Render timetable parse/review/commit plus the active weekly grid."""
    st.title("Timetable")
    st.caption("Upload one class timetable. At most one timetable can be active; delete it before uploading a different one.")
    raw = {}
    upload = st.file_uploader("Timetable PDF", type=["pdf"], key="timetable_upload")
    if st.button("Parse timetable", disabled=upload is None):
        for key in ("timetable_parsed", "timetable_editor", "timetable_parse_message"):
            st.session_state.pop(key, None)
        parsed = call(raw, "parse_timetable", api.parse_timetable, upload.name, upload.getvalue())
        if parsed:
            st.session_state["timetable_parsed"] = parsed
    parsed = st.session_state.get("timetable_parsed")
    if parsed:
        slots = parsed.get("slots") or []
        st.success(f"Found {len(slots)} timetable slot candidates. Review them before committing.")
        for warning in parsed.get("warnings", []):
            st.warning(warning)
        unparsed = parsed.get("unparsed") or []
        if unparsed:
            st.warning(f"{len(unparsed)} row(s) could not be read safely and were kept for review.")
            st.dataframe(frame(unparsed), use_container_width=True, hide_index=True)
        rows = [
            {
                "weekday": WEEKDAYS[int(slot["weekday"])],
                "start_time": slot["start_time"],
                "end_time": slot["end_time"],
                "course_code": slot.get("course_code") or "",
                "course_name": slot.get("course_name") or "",
                "slot_type": slot.get("slot_type") or "other",
                "room": slot.get("room") or "",
                "instructor": slot.get("instructor") or "",
                "notes": slot.get("notes") or "",
            }
            for slot in slots
        ]
        default_start = parsed.get("effective_start") or ""
        default_end = parsed.get("effective_end") or ""
        start_col, end_col = st.columns(2)
        effective_start = start_col.text_input("Effective start (YYYY-MM-DD)", value=default_start, key="timetable_effective_start")
        effective_end = end_col.text_input("Effective end (YYYY-MM-DD)", value=default_end, key="timetable_effective_end")
        editor = st.data_editor(
            pd.DataFrame(rows, columns=EDIT_FIELDS),
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            column_order=EDIT_FIELDS,
            column_config={
                "weekday": st.column_config.SelectboxColumn("Weekday", options=list(WEEKDAYS), required=True),
                "slot_type": st.column_config.SelectboxColumn("Type", options=SLOT_TYPES, required=True),
            },
            key="timetable_editor",
        )
        if st.button("Commit timetable"):
            cleaned = []
            for row in editor.to_dict(orient="records"):
                weekday_name = str(row.get("weekday") or "").strip()
                code = str(row.get("course_code") or "").strip()
                start = str(row.get("start_time") or "").strip()
                end = str(row.get("end_time") or "").strip()
                if weekday_name not in WEEKDAYS or not code or not start or not end:
                    continue
                cleaned.append({
                    "weekday": WEEKDAYS.index(weekday_name),
                    "start_time": start,
                    "end_time": end,
                    "course_code": code,
                    "course_name": str(row.get("course_name") or "").strip() or None,
                    "slot_type": str(row.get("slot_type") or "other"),
                    "room": str(row.get("room") or "").strip() or None,
                    "instructor": str(row.get("instructor") or "").strip() or None,
                    "notes": str(row.get("notes") or "").strip() or None,
                })
            if not cleaned:
                st.warning("Add at least one complete slot (weekday, start, end, course code) before committing.")
            else:
                committed = call(raw, "commit_timetable", api.commit_timetable, {
                    "timetable_id": parsed["timetable_id"],
                    "name": parsed.get("filename"),
                    "effective_start": effective_start or None,
                    "effective_end": effective_end or None,
                    "slots": cleaned,
                })
                if committed:
                    st.success(f"Timetable committed with {committed.get('slot_count', len(cleaned))} slots.")
                    for warning in committed.get("warnings", []):
                        st.warning(warning)
                    st.session_state.pop("timetable_parsed", None)

    active = call(raw, "timetable", api.timetable)
    if active is not None:
        timetable = active.get("timetable")
        if not timetable:
            st.info("No active timetable yet. Upload and commit one above.")
        else:
            st.subheader("Active timetable")
            st.caption(f"{timetable.get('name')} · status {timetable.get('status')} · uploaded {timetable.get('created_at')}")
            slots = active.get("slots") or []
            st.markdown("**Weekly grid**")
            st.dataframe(_grid_frame(slots), use_container_width=True, hide_index=True)
            st.markdown("**List view**")
            st.dataframe(frame(slots, ["weekday", "start_time", "end_time", "course_code", "course_name", "slot_type", "room", "instructor"]), use_container_width=True, hide_index=True)
            confirm = st.checkbox("I understand this permanently deletes the active timetable and its source upload.", key="timetable_delete_confirm")
            if st.button("Delete active timetable", disabled=not confirm):
                deleted = call(raw, "delete_timetable", api.delete_timetable, timetable["id"])
                if deleted:
                    st.success("Timetable deleted. You can now upload a replacement.")
                    st.session_state.pop("timetable_parsed", None)
    raw_response(raw)


render()
