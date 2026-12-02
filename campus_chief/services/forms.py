"""Google Forms distillation, evidence-based preparation and approval helpers."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from pydantic import BaseModel, Field

from campus_chief.config import settings
from campus_chief.knowledge.search import search_knowledge_base
from campus_chief.knowledge.store import COLLECTION_NAME, get_collection
from campus_chief.llm.registry import get_llm
from db.db import init_connection

TYPE_NAMES = {0:"short_text", 1:"paragraph", 2:"multiple_choice", 3:"checkboxes", 4:"dropdown", 5:"linear_scale", 6:"grid", 7:"date", 8:"time"}


def _flatten_strings(value: object) -> list[str]:
    """Collect human-readable strings from nested Forms public data."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [text for item in value for text in _flatten_strings(item)]
    return []


def _contains_true(value: object) -> bool:
    """Return whether nested public data contains a required marker."""
    if value is True:
        return True
    return any(_contains_true(item) for item in value) if isinstance(value, list) else False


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
        seen.add(field_id)
        kind = item[3] if isinstance(item[3], int) else -1
        options: list[str] = []
        if len(item) > 4:
            for nested in item[4:]:
                labels = _flatten_strings(nested)
                options.extend(value for value in labels if value.strip() and value != item[1])
        fields.append({
            "field_id": field_id,
            "label": item[1].strip(),
            "type": TYPE_NAMES.get(kind, "unknown"),
            "options": list(dict.fromkeys(options)),
            "required": _contains_true(item[4:]),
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
            browser = playwright.chromium.connect_over_cdp("http://localhost:9222")
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            data = page.evaluate("() => window.FB_PUBLIC_LOAD_DATA_ || null")
            page.close()
    except Exception as exc:
        return {"supported": False, "message": f"Could not connect to the attached Chrome or read the form: {exc}"}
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


def prepare_form(url: str, fields: list[dict]) -> dict:
    """Gather profile and semantic evidence, then queue an approval card."""
    connection = init_connection(settings.db_path)
    try:
        profile_row = connection.execute("SELECT * FROM student_profile WHERE id=1").fetchone()
        profile = dict(profile_row) if profile_row else {}
    finally:
        connection.close()
    evidence: list[dict] = []
    if profile:
        evidence.append({"source":"student_profile", "text":json.dumps(profile, ensure_ascii=False)})
    for kind in ("resume_portfolio", "grade_card", "past_form_answer"):
        result = search_knowledge_base("student information relevant to form fields", doc_type=kind, k=3)
        evidence.extend({"source":item["citation"], "text":item["text"]} for item in result["results"])
    prompt = (
        "Fill factual fields only when the supplied evidence directly supports the value. Never guess. "
        "For every filled field cite exactly one source label from the evidence. Put all unsupported fields in missing_inputs.\n"
        f"Form URL: {url}\nFields: {json.dumps(fields, ensure_ascii=False)}\nEvidence: {json.dumps(evidence, ensure_ascii=False)}"
    )
    prepared = get_llm().generate_structured("Prepare a form using only evidence and cite sources.", prompt, FormPreparation)
    source_labels = {item["source"] for item in evidence}
    accepted = [entry for entry in prepared.auto_filled if entry.source in source_labels and entry.value.strip()]
    missing = {entry.field_id: entry for entry in prepared.missing_inputs}
    for field in fields:
        if field["field_id"] not in {item.field_id for item in accepted} and field["field_id"] not in missing:
            missing[field["field_id"]] = MissingInput(field_id=field["field_id"], question=field["label"])
    payload = {
        "type":"populate_form", "url":url, "fields":fields,
        "auto_filled":[item.model_dump() for item in accepted],
        "missing_inputs":[item.model_dump() for item in missing.values()],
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


def submit_form_answers(action_id: int, answers: dict[str, str]) -> dict:
    """Add user-provided values to a pending form approval card."""
    connection = init_connection(settings.db_path)
    try:
        row = connection.execute("SELECT payload_json,status FROM approval_queue WHERE action_id=? AND action_type='populate_web_form'", (action_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown form action: {action_id}")
        if row["status"] != "awaiting_approval":
            raise ValueError("Form action is no longer awaiting approval")
        payload = json.loads(row["payload_json"])
        valid_ids = {field["field_id"] for field in payload.get("fields", [])}
        auto = {item["field_id"]: item for item in payload.get("auto_filled", [])}
        missing = {item["field_id"]: item for item in payload.get("missing_inputs", [])}
        for field_id, value in answers.items():
            if field_id in valid_ids and value.strip():
                auto[field_id] = {"field_id": field_id, "value": value.strip(), "source": "user"}
                missing.pop(field_id, None)
        payload["auto_filled"] = list(auto.values())
        payload["missing_inputs"] = list(missing.values())
        connection.execute("UPDATE approval_queue SET payload_json=? WHERE action_id=?", (json.dumps(payload, ensure_ascii=False), action_id))
        connection.commit()
        return {"action_id": action_id, "status": "awaiting_approval", **payload}
    finally:
        connection.close()


def build_prefilled_url(url: str, answers: list[dict]) -> str:
    """Build the Google Forms pre-filled URL without submitting the form."""
    parsed = urlsplit(url)
    query = parse_qsl(parsed.query, keep_blank_values=True)
    query.append(("usp", "pp_url"))
    query.extend((f"entry.{item['field_id']}", item["value"]) for item in answers)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), parsed.fragment))


def open_prefilled_form(url: str) -> None:
    """Open a pre-filled form in the user's existing Chrome session."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp("http://localhost:9222")
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)


def save_answers_to_knowledge(url: str, answers: list[dict]) -> str:
    """Store approved answers as a past_form_answer document and vector."""
    content = "Answers approved for form " + url + ":\n" + "\n".join(f"{item['field_id']}: {item['value']}" for item in answers)
    digest = sha256(content.encode()).hexdigest()
    doc_id = "doc_" + digest[:16]
    filename = f"form_answers_{digest[:12]}.txt"
    connection = init_connection(settings.db_path)
    try:
        existing = connection.execute("SELECT doc_id FROM documents WHERE sha256=?", (digest,)).fetchone()
        if existing:
            return existing["doc_id"]
        collection = get_collection()
        collection.upsert(
            ids=[f"{doc_id}_p1_c0"], documents=[content],
            metadatas=[{"doc_id":doc_id,"doc_type":"past_form_answer","course_code":"","filename":filename,"page":1,"chunk_index":0,"kind":"document"}],
        )
        connection.execute(
            "INSERT INTO documents(doc_id,filename,doc_type,sha256,page_count,chunk_count,metadata_json) VALUES(?,?,?,?,?,?,?)",
            (doc_id,filename,"past_form_answer",digest,1,1,json.dumps({"source_url":url})),
        )
        connection.commit()
        return doc_id
    finally:
        connection.close()


def execute_form_action(payload: dict) -> dict:
    """Open the reviewed prefilled URL and index its approved answers."""
    answers = payload.get("auto_filled", [])
    prefilled_url = build_prefilled_url(payload["url"], answers)
    open_prefilled_form(prefilled_url)
    doc_id = save_answers_to_knowledge(payload["url"], answers) if answers else None
    return {"prefilled_url":prefilled_url,"opened":True,"saved_doc_id":doc_id}
