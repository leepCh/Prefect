"""Streamlit entry point and sidebar navigation."""

from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui import api

load_dotenv()

PAGES = {
    "Dashboard": "dashboard.py",
    "Calendar Parser": "calendar_parser.py",
    "Documents": "documents.py",
    "Knowledge Search": "knowledge_search.py",
    "Chat": "chat.py",
    "Quick Note (verbal)": "quick_note.py",
    "Approvals": "approvals.py",
    "Emails": "emails.py",
    "Forms": "forms.py",
}


def sidebar() -> str:
    """Render navigation, backend health, provider and demo status."""
    st.sidebar.title("Campus Chief")
    page = st.sidebar.radio("Go to", list(PAGES))
    try:
        health = api.health()
        st.sidebar.success("Backend online")
        providers = api.providers()
        st.sidebar.caption(f"LLM provider: {providers.get('current', 'unknown')}")
        st.session_state["_sidebar_raw"] = {"health": health, "providers": providers}
    except api.APIError as exc:
        st.sidebar.error(f"Backend error (HTTP {exc.status_code}): {exc.body}")
        st.session_state["_sidebar_raw"] = {"error": exc.body, "status_code": exc.status_code}
    except Exception as exc:
        st.sidebar.error(f"Backend offline: {exc}")
        st.session_state["_sidebar_raw"] = {"error": str(exc)}
    if api.demo_mode():
        st.sidebar.success("DEMO_MODE enabled")
    else:
        st.sidebar.caption("DEMO_MODE disabled")
    return page


def main() -> None:
    """Run the selected page without failing when the API is unavailable."""
    st.set_page_config(page_title="Campus Chief test console", layout="wide")
    page = sidebar()
    target = Path(__file__).parent / "pages" / PAGES[page]
    runpy.run_path(str(target), run_name="__main__")


if __name__ == "__main__":
    main()
