"""Google Forms distillation, evidence-based preparation and approval helpers."""

from __future__ import annotations

from hashlib import sha256
import json
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from pydantic import BaseModel, Field

from campus_chief.config import settings
from campus_chief.knowledge.search import search_knowledge_base
from campus_chief.llm.registry import get_llm
from campus_chief.services.profile import merge_profile_facts, profile_key_for_label
from db.db import init_connection

TYPE_NAMES = {
    0: "short_text", 1: "paragraph", 2: "multiple_choice", 3: "checkboxes",
    4: "dropdown", 5: "linear_scale", 6: "multiple_choice_grid",
    7: "checkbox_grid", 8: "section_header", 9: "date", 10: "time", 13: "file_upload",
}
FILLABLE_TYPES = {"short_text", "paragraph", "multiple_choice", "checkboxes", "dropdown", "linear_scale", "date", "time"}


def _connect_browser(playwright):
    """Attach to the configured local Chromium-compatible browser over CDP."""
    return playwright.chromium.connect_over_cdp(settings.browser_cdp_url)


def _flatten_strings(value: object) -> list[str]:
    """Collect human-readable strings from nested Forms public data."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [text for item in value for text in _flatten_strings(item)]
    return []


def _required_flag(value: object) -> bool:
    """Read a question's required marker from Google Forms public data."""
    if value is True:
        return True
    if isinstance(value, list):
        # Question-detail records begin with a numeric ID; slot 2 is its
        # required flag. Option rows have text labels rather than numeric IDs.
        if len(value) > 2 and isinstance(value[0], int) and isinstance(value[2], (int, bool)):
            return value[2] == 1 or value[2] is True
        return any(_required_flag(item) for item in value)
    return False


def _option_labels(item: list, kind: int) -> list[str]:
    """Extract actual choice labels without validation/help text."""
    if kind not in {2, 3, 4, 6, 7}:
        return []
    labels: list[str] = []

    def visit(value: object) -> None:
        if not isinstance(value, list):
            return
        # Question detail: [numeric id, option rows, required, ...]. For grid
        # types, each row is itself a question detail of this shape.
        if len(value) > 1 and isinstance(value[0], int) and isinstance(value[1], list):
            for option in value[1]:
                strings = _flatten_strings(option)
                if strings and strings[0].strip():
                    labels.append(strings[0].strip())
            return
        for child in value:
            visit(child)

    visit(item[4:] if len(item) > 4 else [])
    return list(dict.fromkeys(labels))


def parse_public_load_data(data: object) -> list[dict]:
    """Extract entry IDs, labels, field types, choices and required flags."""
    candidates: list[list] = []

    def visit(value: object) -> None:
        """Walk nested public data and collect entry-shaped arrays."""
        if isinstance(value, list):
            if len(value) >= 4 and isinstance(value[0], int) and value[0] > 0 and isinstance(value[1], str):
                candidates.append(value)
            for child in value:
                visit(child)

    visit(data)
    fields: list[dict] = []
    seen: set[str] = set()
    for item in candidates:
        field_id = str(item[0])
        if field_id in seen or not item[1].strip():
            continue
        kind = item[3] if isinstance(item[3], int) else -1
        # Section titles have numeric IDs too, but are not answerable fields.
        if kind == 8:
            continue
        seen.add(field_id)
        options = _option_labels(item, kind)
        fields.append({
            "field_id": field_id,
            "label": item[1].strip(),
            "type": TYPE_NAMES.get(kind, "unknown"),
            "options": list(dict.fromkeys(options)),
            "required": _required_flag(item[4:]),
            "fillable": TYPE_NAMES.get(kind, "unknown") in FILLABLE_TYPES,
        })
    return fields


def distill_web_form(url: str) -> dict:
    """Read Google Forms public load data through the user's attached Chrome."""
    host = urlsplit(url).netloc.casefold()
    if "docs.google.com" not in host or "/forms/" not in urlsplit(url).path:
        return {"supported": False, "message": "Unsupported form. Only Google Forms are supported."}
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        return {"supported": False, "message": "Install Playwright to read Google Forms using Chrome DevTools Protocol."}
    try:
        with sync_playwright() as playwright:
            browser = _connect_browser(playwright)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            data = page.evaluate("() => window.FB_PUBLIC_LOAD_DATA_ || null")
            page.close()
    except Exception as exc:
        return {
            "supported": False,
            "message": (
                f"Could not connect to the browser at {settings.browser_cdp_url}. "
                "Start Brave with `brave-browser --remote-debugging-port=9222 "
                '--user-data-dir="$HOME/.campus-chief-form-brave"`, sign into Google, '
                f"and keep Brave open. Then retry. Details: {exc}"
            ),
        }
    if data is None:
        return {"supported": False, "message": "Google Forms did not expose FB_PUBLIC_LOAD_DATA_."}
    return {"supported": True, "fields": parse_public_load_data(data)}


class AutoFilled(BaseModel):
    """One fact-filled form field with its evidence source."""
    field_id: str
    value: str
    source: str


class MissingInput(BaseModel):
    """A form field that needs the user's factual input."""
    field_id: str
    question: str


class FormPreparation(BaseModel):
    """LLM structured output for form answers and missing fields."""
    auto_filled: list[AutoFilled] = Field(default_factory=list)
    missing_inputs: list[MissingInput] = Field(default_factory=list)


def _direct_profile_answer(field: dict, profile: dict) -> AutoFilled | None:
    """Map straightforward profile questions without relying on LLM guesses."""
    if not field.get("fillable", field.get("type", "short_text") in FILLABLE_TYPES):
        return None
    key = profile_key_for_label(field.get("label", ""))
    if key is None:
        return None
    value = profile.get(key)
    if value is None or not str(value).strip():
        return None
    value = str(value).strip()
    if key == "current_semester":
        semester = {"1": "I", "2": "II", "3": "III", "4": "IV", "5": "V", "6": "VI", "7": "VII", "8": "VIII", "9": "IX", "10": "X", "11": "XI", "12": "XII"}
        value = semester.get(value, value)
    options = [str(option).strip().casefold() for option in field.get("options", [])]
    if options and value.casefold() not in options:
        return None
    return AutoFilled(field_id=str(field["field_id"]), value=value, source="student_profile")


def _answer_fits_field(field: dict, value: str) -> bool:
    """Reject model answers that are not one of a question's listed choices."""
    if field.get("type") not in {"multiple_choice", "checkboxes", "dropdown", "linear_scale"}:
        # Older queued form records can contain validation hints (for example
        # "@nitc.ac.in") on short-text fields. Those are not answer choices.
        return True
    options = {str(option).strip().casefold() for option in field.get("options", []) if str(option).strip()}
    if not options:
        return True
    value = value.strip()
    if field.get("type") == "checkboxes":
        choices = [part.strip().casefold() for part in value.replace(";", ",").split(",") if part.strip()]
        return bool(choices) and all(choice in options for choice in choices)
    return value.casefold() in options


def prepare_form(url: str, fields: list[dict]) -> dict:
    """Gather profile and semantic evidence, then queue an approval card."""
    connection = init_connection(settings.db_path)
    try:
        profile_row = connection.execute("SELECT * FROM student_profile WHERE id=1").fetchone()
        profile = dict(profile_row) if profile_row else {}
        if profile:
            profile.pop("id", None)
            profile.pop("updated_at", None)
            additional_facts = json.loads(profile.pop("preferences_json", "{}") or "{}")
            profile.update(additional_facts)
    finally:
        connection.close()
    evidence: list[dict] = []
    if profile:
        evidence.append({"source":"student_profile", "text":json.dumps(profile, ensure_ascii=False)})
    for kind in ("resume_portfolio", "grade_card", "past_form_answer"):
        result = search_knowledge_base("student information relevant to form fields", doc_type=kind, k=3)
        evidence.extend({"source":item["citation"], "text":item["text"]} for item in result["results"])
    fillable_fields = [
        field for field in fields
        if field.get("fillable", field.get("type", "short_text") in FILLABLE_TYPES)
    ]
    deterministic = [answer for field in fillable_fields if (answer := _direct_profile_answer(field, profile))]
    prompt = (
        "Fill factual fields only when the supplied evidence directly supports the value. Never guess. "
        "For every filled field cite exactly one source label from the evidence. Put all unsupported fields in missing_inputs.\n"
        f"Form URL: {url}\nFields: {json.dumps(fillable_fields, ensure_ascii=False)}\nEvidence: {json.dumps(evidence, ensure_ascii=False)}"
    )
    prepared = get_llm().generate_structured("Prepare a form using only evidence and cite sources.", prompt, FormPreparation) if fillable_fields else FormPreparation()
    source_labels = {item["source"] for item in evidence}
    valid_ids = {str(field["field_id"]) for field in fillable_fields}
    accepted_by_id = {entry.field_id: entry for entry in deterministic}
    for entry in prepared.auto_filled:
        field = next((candidate for candidate in fillable_fields if str(candidate["field_id"]) == entry.field_id), None)
        if (
            field
            and entry.field_id not in accepted_by_id
            and entry.source in source_labels
            and entry.value.strip()
            and _answer_fits_field(field, entry.value)
        ):
            accepted_by_id[entry.field_id] = entry
    accepted = list(accepted_by_id.values())
    accepted_ids = set(accepted_by_id)
    missing = {entry.field_id: entry for entry in prepared.missing_inputs if entry.field_id in valid_ids and entry.field_id not in accepted_ids}
    for field in fields:
        if str(field["field_id"]) in valid_ids and str(field["field_id"]) not in accepted_ids and str(field["field_id"]) not in missing:
            missing[field["field_id"]] = MissingInput(field_id=field["field_id"], question=field["label"])
    unsupported_fields = [field for field in fields if str(field["field_id"]) not in valid_ids]
    payload = {
        "type":"populate_form", "url":url, "fields":fields,
        "auto_filled":[item.model_dump() for item in accepted],
        "missing_inputs":[item.model_dump() for item in missing.values()],
        "unsupported_fields":unsupported_fields,
    }
    dedupe_key = sha256((url + json.dumps(fields, sort_keys=True)).encode()).hexdigest()
    connection = init_connection(settings.db_path)
    try:
        cursor = connection.execute(
            "INSERT OR IGNORE INTO approval_queue(action_type,payload_json,reasoning,status,dedupe_key) VALUES('populate_web_form',?,?,?,?)",
            (json.dumps(payload, ensure_ascii=False), "Review the evidence-backed answers and missing fields before opening the form.", "awaiting_approval", dedupe_key),
        )
        row = connection.execute("SELECT action_id,status FROM approval_queue WHERE dedupe_key=?", (dedupe_key,)).fetchone()
        connection.commit()
        return {"action_id":row["action_id"], "status":row["status"], **payload}
    finally:
        connection.close()


def prepare_form_url(url: str) -> dict:
    """Distill a Google Form URL and prepare its evidence-backed approval card."""
    distilled = distill_web_form(url)
    if not distilled.get("supported"):
        return distilled
    return prepare_form(url, distilled["fields"])


def submit_form_answers(action_id: int, answers: dict[str, str], remember_profile: bool = False) -> dict:
    """Save user-provided values to an approval card and optionally the profile."""
    connection = init_connection(settings.db_path)
    try:
        row = connection.execute("SELECT payload_json,status FROM approval_queue WHERE action_id=? AND action_type='populate_web_form'", (action_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown form action: {action_id}")
        if row["status"] != "awaiting_approval":
            raise ValueError("Form action is no longer awaiting approval")
        payload = json.loads(row["payload_json"])
        fields = {str(field["field_id"]): field for field in payload.get("fields", [])}
        valid_ids = set(fields)
        auto = {item["field_id"]: item for item in payload.get("auto_filled", [])}
        missing = {item["field_id"]: item for item in payload.get("missing_inputs", [])}
        profile_facts = {}
        for field_id, value in answers.items():
            normalized_id = str(field_id)
            field = fields.get(normalized_id)
            if not field or not value.strip() or not field.get("fillable", field.get("type", "short_text") in FILLABLE_TYPES):
                continue
            if not _answer_fits_field(field, value):
                continue
            auto[normalized_id] = {"field_id": normalized_id, "value": value.strip(), "source": "user"}
            missing.pop(normalized_id, None)
            profile_key = profile_key_for_label(field.get("label", ""))
            if remember_profile and profile_key:
                profile_facts[profile_key] = value.strip()
        payload["auto_filled"] = list(auto.values())
        payload["missing_inputs"] = list(missing.values())
        connection.execute("UPDATE approval_queue SET payload_json=? WHERE action_id=?", (json.dumps(payload, ensure_ascii=False), action_id))
        profile_updated = merge_profile_facts(connection, profile_facts) if profile_facts else 0
        connection.commit()
        return {"action_id": action_id, "status": "awaiting_approval", "profile_updated": profile_updated, **payload}
    finally:
        connection.close()


def build_prefilled_url(url: str, answers: list[dict]) -> str:
    """Build a Google Forms pre-filled URL without submitting the form."""
    parsed = urlsplit(url)
    answer_keys = {f"entry.{item['field_id']}" for item in answers}
    query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True) if key != "usp" and key not in answer_keys]
    query.append(("usp", "pp_url"))
    query.extend((f"entry.{item['field_id']}", item["value"]) for item in answers)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), parsed.fragment))


def open_prefilled_form(url: str) -> None:
    """Open a pre-filled form in the user's existing Chrome session."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = _connect_browser(playwright)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)


def execute_form_action(payload: dict) -> dict:
    """Open a reviewed prefilled form; the user must review and submit it."""
    answers = payload.get("auto_filled", [])
    prefilled_url = build_prefilled_url(payload["url"], answers)
    open_prefilled_form(prefilled_url)
    return {
        "prefilled_url": prefilled_url,
        "opened": True,
        "submitted": False,
        "message": "Form opened with suggested answers. Review them and click Submit in Google Forms; Campus Chief does not submit the form.",
    }
