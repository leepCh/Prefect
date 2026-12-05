"""Edit the reusable student details shared across Campus Chief."""

import streamlit as st

from ui import api
from ui.common import call, raw_response

PROFILE_FACTS = {
    "mobile_number": "Mobile number",
    "faculty_advisor": "Faculty advisor name",
    "faculty_advisor_email": "Faculty advisor email",
    "linkedin_url": "LinkedIn profile URL",
    "degree": "Course / degree",
    "cgpa": "Current CGPA",
    "relevant_courses": "Relevant courses completed",
    "academic_achievements": "Academic achievements",
    "programming_proficiency": "Programming proficiency and languages",
    "ai_ml_tools": "AI/ML tools and libraries",
    "github_url": "GitHub profile URL",
    "top_repositories": "Top repositories and links",
    "ar_vr_experience": "AR/VR experience",
    "hackathons": "Hackathons and outcomes",
    "leadership_roles": "Leadership roles, clubs, or committees",
    "awards": "Awards and recognition",
    "motivation": "Motivation / why you want to apply",
    "focus_areas": "Areas of interest",
    "ai_problem": "Problem you would like to solve using AI",
    "learning_goals": "Learning goals",
}
LONG_PROFILE_FACTS = {
    "relevant_courses", "academic_achievements", "programming_proficiency", "ai_ml_tools",
    "top_repositories", "ar_vr_experience", "hackathons", "leadership_roles", "awards",
    "motivation", "focus_areas", "ai_problem", "learning_goals",
}


def render() -> None:
    st.title("User Details")
    st.caption("Keep your campus, contact, and application details here. Campus Chief reuses them across relevant features.")
    raw = {}
    profile = call({}, "student_profile", api.student_profile)
    if profile is None:
        raw_response(raw)
        return
    facts = profile.get("additional_facts") or {}
    with st.form("student_profile_form"):
        name_col, roll_col = st.columns(2)
        full_name = name_col.text_input("Full name (required)", value=profile.get("full_name", ""))
        roll_number = roll_col.text_input("Roll number (required)", value=profile.get("roll_number", ""))
        email_col, alternate_col = st.columns(2)
        college_email = email_col.text_input("College email (required)", value=profile.get("college_email", ""))
        personal_email = alternate_col.text_input("Alternate email", value=profile.get("personal_email", ""))
        branch_col, semester_col = st.columns(2)
        branch = branch_col.text_input("Department / branch (required)", value=profile.get("branch", ""))
        semester = semester_col.number_input("Current semester (required)", min_value=1, max_value=12, value=int(profile.get("current_semester") or 1), step=1)
        st.markdown("### Additional details")
        st.caption("Optional details can help personalize answers and applications. Add only what you want Campus Chief to remember.")
        additional_facts = {}
        fact_keys = list(PROFILE_FACTS)
        for offset in range(0, len(fact_keys), 2):
            columns = st.columns(2)
            for column, key in zip(columns, fact_keys[offset:offset + 2]):
                default = facts.get(key, "")
                if key in LONG_PROFILE_FACTS:
                    value = column.text_area(PROFILE_FACTS[key], value=default, key=f"profile_{key}", height=90)
                else:
                    value = column.text_input(PROFILE_FACTS[key], value=default, key=f"profile_{key}")
                additional_facts[key] = value
        saved = st.form_submit_button("Save User Details")
    if saved:
        result = call({}, "save_student_profile", api.save_student_profile, {
            "full_name": full_name, "roll_number": roll_number,
            "college_email": college_email, "personal_email": personal_email,
            "branch": branch, "current_semester": int(semester),
            "additional_facts": additional_facts,
        })
        if result and result.get("saved"):
            st.success("User details saved. Campus Chief will reuse them across the app.")
    raw_response(raw)


render()
