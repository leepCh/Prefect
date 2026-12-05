"""Semantic knowledge search page."""

import streamlit as st

from ui import api
from ui.common import call, raw_response

def render() -> None:
    """Render query controls and semantic search results."""
    st.title("Knowledge Search")
    raw = {}
    query = st.text_input("Search query")
    k = st.slider("Results", min_value=1, max_value=10, value=4)
    if st.button("Search", disabled=not query.strip()):
        result = call(raw, "search", api.knowledge_search, query, k)
        if result:
            if result.get("fallback"):
                st.info("No course-plan match was found; results fell back to all document types.")
            for index, hit in enumerate(result.get("results", []), start=1):
                with st.container():
                    st.markdown(f"**{index}. {hit.get('citation', 'No citation')}** · score {hit.get('score', 0):.3f}")
                    st.write(hit.get("text", ""))
    raw_response(raw)


render()
