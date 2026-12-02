"""Grounded chat page with per-answer citations."""

import streamlit as st

from ui import api
from ui.pages.common import call, raw_response


def render() -> None:
    """Render conversation history and ask the chat backend."""
    st.title("Chat")
    raw = {}
    course_code = st.sidebar.text_input("Chat course filter", key="chat_course_filter")
    history = st.session_state.setdefault("chat_history", [])
    for item in history:
        with st.chat_message(item["role"]):
            st.write(item["content"])
            if item.get("route"):
                st.caption(f"Answered from: {item['route']}")
            for citation in item.get("citations", []):
                st.caption(f"Source: {citation}")
    prompt = st.chat_input("Ask about your campus documents or schedule")
    if prompt:
        history.append({"role":"user", "content":prompt})
        with st.chat_message("user"):
            st.write(prompt)
        with st.chat_message("assistant"):
            result = call(raw, "chat", api.chat, prompt, course_code)
            if result:
                st.write(result.get("answer", ""))
                if result.get("route"):
                    st.caption(f"Answered from: {result['route']}")
                for citation in result.get("citations", []):
                    st.caption(f"Source: {citation}")
                history.append({"role":"assistant", **result, "content":result.get("answer", "")})
    raw_response(raw)


render()
