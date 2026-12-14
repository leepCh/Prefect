"""Streamlit entry point and explicit page navigation."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui import api
from ui.theme import apply_theme

load_dotenv()

PAGES = (
    ("Dashboard", "dashboard.py", ":material/dashboard:"),
    ("Deadlines", "deadlines.py", ":material/event_available:"),
    ("Approvals", "approvals.py", ":material/approval:"),
    ("Calendar Parser", "calendar_parser.py", ":material/calendar_month:"),
    ("Timetable", "timetable.py", ":material/schedule:"),
    ("Chat", "chat.py", ":material/chat:"),
    ("Documents", "documents.py", ":material/description:"),
    ("Emails", "emails.py", ":material/mail:"),
    ("Forms", "forms.py", ":material/assignment:"),
    ("Knowledge Search", "knowledge_search.py", ":material/search:"),
    ("Quick Note", "quick_note.py", ":material/edit_note:"),
    ("User Details", "user_details.py", ":material/person:"),
)


def _page(filename: str) -> Path:
    """Return the absolute path for a page script."""
    return Path(__file__).parent / "pages" / filename


def build_navigation():
    """Build the sidebar from explicit titles and icons, never filenames."""
    pages = [
        st.Page(str(_page(filename)), title=title, icon=icon, default=filename == "dashboard.py")
        for title, filename, icon in PAGES
    ]
    return st.navigation(pages)


def sidebar_status() -> None:
    """Render backend health, provider and demo status beside navigation."""
    st.sidebar.title("Campus Chief")
    try:
        profile = api.student_profile()
        st.session_state["_student_profile"] = profile
        if profile.get("exists") and profile.get("full_name"):
            st.sidebar.markdown(f"**Hi, {profile['full_name']}**")
            extras = [str(profile.get("roll_number") or "").strip(), str(profile.get("branch") or "").strip()]
            summary = " · ".join(value for value in extras if value)
            if summary:
                st.sidebar.caption(summary)
        else:
            st.sidebar.info("Add your details in User Details to personalize Campus Chief.")
    except Exception:
        st.session_state.pop("_student_profile", None)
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


def main() -> None:
    """Run the selected page without failing when the API is unavailable."""
    st.set_page_config(page_title="Campus Chief", layout="wide")
    apply_theme()
    page = build_navigation()
    sidebar_status()
    page.run()


if __name__ == "__main__":
    main()
