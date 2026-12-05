"""Google Forms distillation and answer preparation page."""

import streamlit as st

from ui import api
from ui.common import call, raw_response


def render() -> None:
    """Render Google Forms field inspection and preparation workflow."""
    st.title("Forms")
    st.caption("Campus Chief can prepare suggested answers and open a prefilled Google Form. You review the answers and submit the form yourself.")
    if st.session_state.get("_form_parser_version") != 2:
        for key in ("form_url", "form_fields", "form_preparation"):
            st.session_state.pop(key, None)
        st.session_state["_form_parser_version"] = 2
    raw = {}
    profile = call({}, "student_profile", api.student_profile)
    required = (profile or {}).get("full_name"), (profile or {}).get("roll_number"), (profile or {}).get("college_email"), (profile or {}).get("branch")
    profile_ready = bool((profile or {}).get("exists")) and all(str(value or "").strip() for value in required)
    profile_ready = profile_ready and 1 <= int((profile or {}).get("current_semester") or 0) <= 12
    if not profile_ready:
        st.info("Complete the required fields on the **User Details** page first. Forms uses that shared profile.")
        raw_response(raw)
        return
    url = st.text_input("Google Form URL")
    if st.button("Distill", disabled=not url.strip()):
        st.session_state.pop("form_preparation", None)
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
        suggestions = prepared.get("auto_filled", [])
        if suggestions:
            st.json(suggestions)
        else:
            st.info("No answers matched your saved profile or documents. Add details on the User Details page or fill the missing answers below.")
        unsupported = prepared.get("unsupported_fields", [])
        if unsupported:
            st.info("These fields cannot be prefilled by this app (such as file uploads or grid questions). Complete them directly in Google Forms: " + ", ".join(item.get("label", "Unknown field") for item in unsupported))
        missing = prepared.get("missing_inputs", [])
        answers = {}
        fields_by_id = {str(field.get("field_id")): field for field in prepared.get("fields", [])}
        if missing:
            st.subheader("Your answers")
            for item in missing:
                field_id = str(item["field_id"])
                field = fields_by_id.get(field_id, {})
                label = item.get("question", "Answer")
                field_type = field.get("type")
                options = field.get("options", [])
                if field_type in {"multiple_choice", "dropdown", "linear_scale"} and options:
                    answers[field_id] = st.selectbox(label, [""] + options, key=f"form_answer_{field_id}")
                elif field_type == "checkboxes" and options:
                    answers[field_id] = ", ".join(st.multiselect(label, options, key=f"form_answer_{field_id}"))
                elif field_type == "paragraph":
                    answers[field_id] = st.text_area(label, key=f"form_answer_{field_id}")
                else:
                    answers[field_id] = st.text_input(label, key=f"form_answer_{field_id}")
        remember_profile = st.checkbox("Remember matching answers in User details for future forms", value=True)
        if st.button("Save answers to approval card", disabled=not prepared.get("action_id")):
            submitted = call(raw, "form_answers", api.submit_form_answers, prepared["action_id"], answers, remember_profile)
            if submitted:
                st.success(f"Approval card {submitted['action_id']} is ready for review.")
                if submitted.get("profile_updated"):
                    st.info(f"Remembered {submitted['profile_updated']} matching detail(s) in User details for next time.")
                st.json({key:submitted.get(key) for key in ("action_id", "status", "auto_filled", "missing_inputs")})
                st.info("Next: open Approvals, approve this form card, then click Execute. That opens the prefilled form; review it and click Submit in Google Forms.")
    raw_response(raw)


render()
