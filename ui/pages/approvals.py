"""Review, approve, reject, and execute queued actions."""

import json
from pathlib import Path

import streamlit as st

from ui import api
from ui.pages.common import call, raw_response


def render() -> None:
    """Render pending and approved action cards."""
    st.title("Approvals")
    raw = {}
    cards = call(raw, "approvals", api.approvals, "all")
    if cards is not None:
        if not cards:
            st.info("No pending or approved actions.")
        for card in cards:
            action_id = card["action_id"]
            payload = card.get("payload", {})
            with st.container(border=True):
                st.subheader(f"Action {action_id} · {card.get('action_type')} · {card.get('status')}")
                st.write(card.get("reasoning", ""))
                payload_text = st.text_area("Payload JSON", value=json.dumps(payload, indent=2), key=f"payload_{action_id}", height=180)
                if card.get("status") == "awaiting_approval":
                    col1, col2 = st.columns(2)
                    if col1.button("Approve", key=f"approve_{action_id}"):
                        try:
                            edited = json.loads(payload_text)
                            if not isinstance(edited, dict):
                                raise ValueError("Payload must be a JSON object")
                            call(raw, f"approve_{action_id}", api.approve, action_id, edited)
                        except (json.JSONDecodeError, ValueError) as exc:
                            st.error(f"Invalid JSON: {exc}")
                    if col2.button("Reject", key=f"reject_{action_id}"):
                        call(raw, f"reject_{action_id}", api.reject, action_id)
                elif card.get("status") == "approved":
                    if st.button("Execute", key=f"execute_{action_id}"):
                        executed = call(raw, f"execute_{action_id}", api.execute, action_id)
                        if executed:
                            result = executed.get("result", {})
                            if result.get("path", "").endswith(".ics"):
                                filename = Path(result["path"]).name
                                content = call(raw, f"export_{action_id}", api.download_export, filename)
                                if content:
                                    st.download_button("Download .ics", content, file_name=filename, mime="text/calendar", key=f"download_{action_id}")
                            if "subject" in result:
                                st.write(f"**{result['subject']}**")
                                st.write(result.get("body", ""))
                                if result.get("mailto"):
                                    st.link_button("Open mail draft", result["mailto"])
                            if result.get("prefilled_url"):
                                st.link_button("Open prefilled form", result["prefilled_url"])
                            st.json(result)
    raw_response(raw)


render()
