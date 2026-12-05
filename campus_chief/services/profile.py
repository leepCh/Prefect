"""Local student profile storage used as evidence for form preparation."""

from __future__ import annotations

import json

from campus_chief.config import settings
from db.db import init_connection


_PROFILE_FIELD_MATCHERS = [
    ("faculty_advisor_email", ("faculty advisor email", "advisor email", "email id of the faculty advisor")),
    ("faculty_advisor", ("faculty advisor", "advisor name")),
    ("college_email", ("nitc email", "college email")),
    ("personal_email", ("alternate email", "personal email")),
    ("full_name", ("full name", "applicant name")),
    ("mobile_number", ("mobile number", "phone number", "contact number")),
    ("roll_number", ("roll number", "roll no")),
    ("linkedin_url", ("linkedin", "linked in")),
    ("relevant_courses", ("relevant courses", "courses completed")),
    ("academic_achievements", ("academic achievement",)),
    ("programming_proficiency", ("programming proficiency",)),
    ("ai_ml_tools", ("ai/ml", "ai ml", "tools and libraries")),
    ("github_url", ("github",)),
    ("top_repositories", ("repositories", "repositories links")),
    ("ar_vr_experience", ("ar/vr", "ar vr")),
    ("hackathons", ("hackathon",)),
    ("leadership_roles", ("leadership", "clubs", "committees")),
    ("awards", ("award", "recognition")),
    ("motivation", ("why do you want", "motivation")),
    ("focus_areas", ("focus areas", "areas interest", "interest most")),
    ("ai_problem", ("problem you would like to solve", "problem using ai")),
    ("learning_goals", ("learning goals",)),
    ("degree", ("course degree", "degree program", "degree")),
    ("branch", ("department branch", "branch", "department")),
    ("current_semester", ("current semester", "semester")),
    ("cgpa", ("cgpa", "grade point")),
]
_PROFILE_COLUMNS = {"full_name", "roll_number", "college_email", "personal_email", "branch", "current_semester"}


def profile_key_for_label(label: str) -> str | None:
    """Map a recognizable form label to a reusable profile key."""
    normalized = " ".join(str(label).casefold().replace("/", " ").replace("-", " ").split())
    return next((key for key, terms in _PROFILE_FIELD_MATCHERS if any(term in normalized for term in terms)), None)


def merge_profile_facts(connection, facts: dict[str, str]) -> int:
    """Merge user-confirmed values into the existing profile on this connection."""
    row = connection.execute("SELECT * FROM student_profile WHERE id=1").fetchone()
    if row is None:
        return 0
    updates: dict[str, str | int | None] = {}
    additional = json.loads(row["preferences_json"] or "{}")
    accepted = 0
    for key, raw_value in facts.items():
        value = str(raw_value).strip()
        if not value:
            continue
        if key == "current_semester":
            roman = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12}
            value = roman.get(value.upper(), value)
            if not str(value).isdigit() or not 1 <= int(value) <= 12:
                continue
            updates[key] = int(value)
            accepted += 1
        elif key in _PROFILE_COLUMNS:
            updates[key] = value
            accepted += 1
        else:
            if additional.get(key) != value:
                additional[key] = value
                accepted += 1
    if updates:
        assignments = ",".join(f"{key}=?" for key in updates)
        connection.execute(
            f"UPDATE student_profile SET {assignments},updated_at=(strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30') WHERE id=1",
            list(updates.values()),
        )
    if additional != json.loads(row["preferences_json"] or "{}"):
        connection.execute(
            "UPDATE student_profile SET preferences_json=?,updated_at=(strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30') WHERE id=1",
            (json.dumps(additional, ensure_ascii=False),),
        )
    return accepted


def get_student_profile() -> dict:
    """Return the saved profile, or an empty form payload when none exists."""
    connection = init_connection(settings.db_path)
    try:
        row = connection.execute("SELECT * FROM student_profile WHERE id=1").fetchone()
        if row is None:
            return {
                "exists": False,
                "full_name": "",
                "roll_number": "",
                "college_email": "",
                "personal_email": "",
                "branch": "",
                "current_semester": 1,
                "additional_facts": {},
            }
        result = dict(row)
        result["additional_facts"] = json.loads(result.pop("preferences_json") or "{}")
        result["exists"] = True
        return result
    finally:
        connection.close()


def save_student_profile(profile: dict) -> dict[str, bool]:
    """Create or update the student's local profile and optional form facts."""
    required = ("full_name", "roll_number", "college_email", "branch")
    cleaned = {key: str(profile.get(key) or "").strip() for key in required}
    if any(not value for value in cleaned.values()):
        raise ValueError("Full name, roll number, college email, and branch are required.")
    semester = int(profile.get("current_semester", 0))
    if not 1 <= semester <= 12:
        raise ValueError("Current semester must be between 1 and 12.")
    personal_email = str(profile.get("personal_email") or "").strip() or None
    additional_facts = {
        str(key): str(value).strip()
        for key, value in (profile.get("additional_facts") or {}).items()
        if str(value).strip()
    }
    connection = init_connection(settings.db_path)
    try:
        connection.execute(
            """INSERT INTO student_profile
               (id,full_name,roll_number,college_email,personal_email,branch,current_semester,preferences_json)
               VALUES(1,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                 full_name=excluded.full_name,
                 roll_number=excluded.roll_number,
                 college_email=excluded.college_email,
                 personal_email=excluded.personal_email,
                 branch=excluded.branch,
                 current_semester=excluded.current_semester,
                 preferences_json=excluded.preferences_json,
                 updated_at=(strftime('%Y-%m-%dT%H:%M:%S','now','+5 hours','+30 minutes') || '+05:30')""",
            (cleaned["full_name"], cleaned["roll_number"], cleaned["college_email"], personal_email,
             cleaned["branch"], semester, json.dumps(additional_facts, ensure_ascii=False)),
        )
        connection.commit()
        return {"saved": True}
    finally:
        connection.close()
