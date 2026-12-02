"""Google Forms distillation and answer preparation page."""

import streamlit as st

from ui import api
from ui.pages.common import call, raw_response


def render() -> None:
    """Render Google Forms field inspection and preparation workflow."""
    st.title("Forms")
    raw = {}
    url = st.text_input("Google Form URL")
    if st.button("Distill", disabled=not url.strip()):
        result = call(raw, "distill", api.distill_form, url)
        if result and result.get("supported"):
            st.session_state["form_url"] = url
            st.session_state["form_fields"] = result.get("fields", [])
        elif result:
            st.warning(result.get("message", "Unsupported form"))
    fields = st.session_state.get("form_fields", [])
    if fields:
        st.subheader("Form fields")
        st.dataframe(fields, use_container_width=True, hide_index=True)
        if st.button("Prepare"):
            result = call(raw, "prepare", api.prepare_form, st.session_state.get("form_url", url))
            if result:
                st.session_state["form_preparation"] = result
    prepared = st.session_state.get("form_preparation")
    if prepared:
        st.subheader("Suggested answers")
        st.json(prepared.get("auto_filled", []))
        missing = prepared.get("missing_inputs", [])
        answers = {}
        if missing:
            st.subheader("Your answers")
            for item in missing:
                answers[item["field_id"]] = st.text_input(item.get("question", "Answer"), key=f"form_answer_{item['field_id']}")
        if st.button("Save answers to approval card", disabled=not prepared.get("action_id")):
            submitted = call(raw, "form_answers", api.submit_form_answers, prepared["action_id"], answers)
            if submitted:
                st.success(f"Approval card {submitted['action_id']} is ready for review.")
                st.json({key:submitted.get(key) for key in ("action_id", "status", "auto_filled", "missing_inputs")})
    raw_response(raw)


render()
