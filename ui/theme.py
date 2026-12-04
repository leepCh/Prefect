"""Shared Streamlit theme injection helper."""

from functools import lru_cache
from pathlib import Path

import streamlit as st


@lru_cache(maxsize=1)
def _theme_css() -> str:
    return (Path(__file__).with_name("theme.css")).read_text(encoding="utf-8")


def apply_theme() -> None:
    """Inject the stylesheet once at the start of a page render."""
    st.markdown(f"<style>{_theme_css()}</style>", unsafe_allow_html=True)
