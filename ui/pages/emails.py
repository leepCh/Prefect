"""Email sync, paste, and deadline review tabs."""

from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import streamlit as st

from ui import api
from ui.common import call, frame, raw_response


def render() -> None:
    """Render local email sync controls and deadline table."""
    st.title("Emails")
    raw = {}
    sync_tab, paste_tab, deadlines_tab = st.tabs(["Run sync", "Paste email", "Deadlines"])
    with sync_tab:
        force = st.checkbox("Force sync", value=False)
        if st.button("Sync emails"):
            result = call(raw, "sync", api.sync_emails, force)
            if result:
                if result.get("skipped"):
                    st.info(result.get("reason", "Sync skipped"))
                else:
                    st.success(f"Fetched {result.get('fetched', 0)} · classified {result.get('classified', 0)}")
                    reminders = result.get("reminders", [])
                    if reminders:
                        st.write("Manual reminders (no payment or submission is performed)")
                        st.json(reminders)
                    st.write("Calendar reminders waiting for approval")
                    st.caption("Approving these creates a calendar reminder. Campus Chief does not pay fees or submit applications/assignments.")
                    st.json(result.get("actions", []))
    with paste_tab:
        with st.form("paste_email"):
            subject = st.text_input("Subject")
            sender = st.text_input("Sender")
            now = datetime.now(ZoneInfo("Asia/Kolkata"))
            received_date = st.date_input("Received date (Asia/Kolkata)", value=now.date())
            received_time = st.time_input("Received time", value=now.time().replace(tzinfo=None))
            body = st.text_area("Email body")
            # Form edits do not rerun Streamlit until submission, so computing
            # disabled from these fields can leave the submit button disabled.
            submitted = st.form_submit_button("Save email")
        if submitted:
            if not subject.strip() or not body.strip():
                st.warning("Enter both a subject and an email body before saving.")
            else:
                received = datetime.combine(received_date, received_time, tzinfo=ZoneInfo("Asia/Kolkata"))
                saved = call(raw, "paste", api.paste_email, f"paste-{uuid4().hex}", subject.strip(), sender.strip(), body.strip(), received.astimezone(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds"))
                if saved:
                    result = call(raw, "paste_sync", api.sync_emails, True)
                    if result:
                        if result.get("error"):
                            st.error(result["error"])
                        elif result.get("skipped"):
                            st.warning(result.get("reason", "Sync skipped"))
                        else:
                            st.success(f"Email saved and classified ({result.get('classified', 0)} message(s)). Check Deadlines and Approvals.")
                            if result.get("actions"):
                                st.write("Calendar reminders waiting for approval")
                                st.json(result["actions"])
                            if result.get("reminders"):
                                st.write("Manual reminders (no payment or submission is performed)")
                                st.json(result["reminders"])
    with deadlines_tab:
        status = st.selectbox("Status", ["Active", "pending", "in_progress", "submitted", "missed", "dismissed", "All"])
        if status in {"Active", "All"}:
            items = call(raw, "deadlines", api.deadlines, "")
            if status == "Active" and items is not None:
                items = [item for item in items if item.get("status") != "dismissed"]
        else:
            items = call(raw, "deadlines", api.deadlines, status)
        if items is not None:
            st.dataframe(frame(items), use_container_width=True, hide_index=True)
            for item in items:
                if item.get("status") != "dismissed" and st.button(f"Dismiss {item.get('title', 'deadline')}", key=f"dismiss_{item['deadline_id']}"):
                    call(raw, f"dismiss_{item['deadline_id']}", api.dismiss_deadline, item["deadline_id"])
    raw_response(raw)


render()
