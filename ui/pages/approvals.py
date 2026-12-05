"""Review queued actions as readable approval cards, not raw JSON."""

import html
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st

from ui import api
from ui.approvals_schema import (
    FORM_ACTION,
    INTERNAL_KEYS,
    answers_map,
    clean_label,
    diff_payload,
    display_value,
    extra_payload_rows,
    humanize_key,
    is_form_section,
    merge_form_answers,
    schema_for,
    sources_map,
    validate_payload,
)
from ui.common import call


ACTION_LABELS = {
    "sync_calendar_event": "CALENDAR EVENT",
    "create_email_draft": "EMAIL DRAFT",
    "populate_web_form": "WEB FORM",
}
STATUS_LABELS = {
    "awaiting_approval": "PENDING",
    "approved": "APPROVED",
    "rejected": "REJECTED",
    "executed": "EXECUTED",
    "failed": "FAILED",
}
STATUS_CLASSES = {
    "awaiting_approval": "pending",
    "approved": "approved",
    "rejected": "rejected",
    "executed": "approved",
    "failed": "rejected",
}


def _pretty_timestamp(value: str | None) -> str:
    if not value:
        return ""
    try:
        return datetime.fromisoformat(value).strftime("%d %b %Y · %H:%M")
    except ValueError:
        return value


def _card_title(card: dict, payload: dict) -> str:
    title = payload.get("title") or payload.get("subject")
    if title:
        return str(title)
    if card.get("action_type") == FORM_ACTION:
        return "Review Google Form answers"
    return f"Action {card.get('action_id')}"


def _stored_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        return None


def _render_status(status: str, edited: bool) -> None:
    """Render a text status label; color is only a secondary cue."""
    label = STATUS_LABELS.get(status, status.replace("_", " ").upper())
    status_class = STATUS_CLASSES.get(status, "pending")
    parts = [f'<span class="cc-status cc-status--{status_class}">{html.escape(label)}</span>']
    if edited:
        parts.append('<span class="cc-status cc-status--edited">EDITED</span>')
    st.markdown(" ".join(parts), unsafe_allow_html=True)


def _render_section(label: str) -> None:
    st.markdown(f'<div class="cc-section">{html.escape(str(label))}</div>', unsafe_allow_html=True)


def _render_field_list(label: str, rows: list[tuple[str, str]]) -> None:
    if not rows:
        return
    _render_section(label)
    parts = ['<dl class="cc-fields">']
    for field_label, value in rows:
        text = "" if value is None else str(value)
        empty = not text.strip()
        display = text if not empty else "Not set"
        css = ' class="cc-empty"' if empty else ""
        parts.append(f"<dt>{html.escape(str(field_label))}</dt><dd{css}>{html.escape(display).replace(chr(10), '<br>')}</dd>")
    parts.append("</dl>")
    st.markdown("".join(parts), unsafe_allow_html=True)


def _review_sections(action_type: str, payload: dict) -> list[dict]:
    sections: list[dict] = []
    if action_type == FORM_ACTION:
        current = {"label": "Questions", "rows": []}
        answers = answers_map(payload)
        for field in payload.get("fields") or []:
            if is_form_section(field):
                if current["rows"]:
                    sections.append(current)
                current = {"label": clean_label(field.get("label")) or "Questions", "rows": []}
                continue
            field_id = str(field.get("field_id"))
            label = clean_label(field.get("label")) or f"Question {field_id}"
            if field.get("required"):
                label += " *"
            value = answers.get(field_id, "")
            formatted = display_value("date", value) if field.get("type") == "date" else display_value(field_id, value)
            current["rows"].append((label, formatted))
        if current["rows"]:
            sections.append(current)
    else:
        schema = schema_for(action_type)
        if schema:
            rows = [(spec.label, display_value(spec.key, payload.get(spec.key))) for spec in schema]
            sections.append({"label": "Details", "rows": rows})
        else:
            rows = [
                (humanize_key(key), display_value(key, value))
                for key, value in payload.items()
                if key not in INTERNAL_KEYS
            ]
            if rows:
                sections.append({"label": "Payload", "rows": rows})
    extra = extra_payload_rows(action_type, payload)
    if extra:
        sections.append({"label": "Additional details", "rows": extra})
    return sections


def _evidence_text(card: dict, payload: dict, action_type: str) -> str:
    parts: list[str] = []
    reasoning = str(card.get("reasoning") or payload.get("reasoning") or "").strip()
    if reasoning:
        parts.append(reasoning)
    if action_type == FORM_ACTION:
        sources = sorted({source for source in sources_map(payload).values() if source})
        if sources:
            parts.append("Sources: " + ", ".join(sources))
    if not parts:
        parts.append("No evidence was recorded for this proposal.")
    return "\n".join(parts)


def _render_changes(action_type: str, original: dict, edited: dict) -> None:
    rows = diff_payload(action_type, original, edited)
    if not rows:
        return
    _render_section("Changes")
    parts = ['<div class="cc-diff">']
    for label, old, new in rows:
        parts.append(
            f"<div><strong>{html.escape(str(label))}</strong>: "
            f'<span class="old">{html.escape(str(old))}</span> → '
            f'<span class="new">{html.escape(str(new))}</span></div>'
        )
    parts.append("</div>")
    st.markdown("".join(parts), unsafe_allow_html=True)


def _render_form_question(field: dict, action_id: int, current: str, source: str) -> str:
    """Render one form question with a native control chosen from its type."""
    label = clean_label(field.get("label")) or f"Question {field.get('field_id')}"
    if field.get("required"):
        label += " *"
    field_id = str(field.get("field_id"))
    kind = str(field.get("type") or "short_text")
    options = [str(option) for option in field.get("options", []) if str(option).strip()]
    key = f"approval_form_{action_id}_{field_id}"

    if kind in {"unknown", "file_upload"}:
        st.markdown(f"**{html.escape(label)}**")
        st.caption("Complete this upload directly in Google Forms.")
        return ""
    if current and source:
        st.caption(f"Suggested answer · {current} · {source}")

    if kind in {"multiple_choice", "dropdown", "linear_scale"} and options:
        choices = ["— Choose an answer —"] + options
        selected = current if current in options else choices[0]
        result = st.selectbox(label, choices, index=choices.index(selected), key=key)
        return "" if result == choices[0] else result
    if kind == "checkboxes" and options:
        selected = [item.strip() for item in current.split(",") if item.strip() in options]
        return ", ".join(st.multiselect(label, options, default=selected, key=key))
    if kind == "date":
        stored = _stored_datetime(current)
        day = stored.date() if stored else date.today()
        return st.date_input(label, value=day, key=key).isoformat()
    if kind == "time":
        stored = _stored_datetime(current)
        clock = stored.time().replace(tzinfo=None) if stored else time(9, 0)
        return st.time_input(label, value=clock, key=key).isoformat(timespec="minutes")
    if kind == "paragraph":
        return st.text_area(label, value=current, height=100, key=key)
    return st.text_input(label, value=current, key=key)


def _render_form_fields(payload: dict, action_id: int) -> tuple[dict[str, str], dict[str, object]]:
    answers: dict[str, str] = {}
    slots: dict[str, object] = {}
    filled = answers_map(payload)
    sources = sources_map(payload)
    fields = payload.get("fields") or []
    if not fields:
        st.info("This form has no questions to edit.")
    for field in fields:
        if is_form_section(field):
            _render_section(clean_label(field.get("label")) or "Section")
            continue
        field_id = str(field.get("field_id"))
        answers[field_id] = _render_form_question(field, action_id, filled.get(field_id, ""), sources.get(field_id, ""))
        slots[field_id] = st.empty()
    return answers, slots


def _render_field(spec, value, key: str):
    """Render one schema field with its native control."""
    if spec.kind == "text":
        return st.text_input(spec.label, value="" if value is None else str(value), key=key)
    if spec.kind == "long_text":
        return st.text_area(spec.label, value="" if value is None else str(value), height=160, key=key)
    if spec.kind == "datetime":
        stored = _stored_datetime(value)
        day = stored.date() if stored else date.today()
        clock = stored.time().replace(tzinfo=None) if stored else time(9, 0)
        timezone = stored.tzinfo if stored else None
        day_col, time_col = st.columns(2)
        chosen_day = day_col.date_input(f"{spec.label} date", value=day, key=f"{key}_date")
        chosen_time = time_col.time_input(f"{spec.label} time", value=clock, key=f"{key}_time")
        combined = datetime.combine(chosen_day, chosen_time)
        if timezone is not None:
            combined = combined.replace(tzinfo=timezone)
        return combined.isoformat(timespec="seconds")
    if spec.kind == "date":
        stored = _stored_datetime(value)
        return st.date_input(spec.label, value=stored.date() if stored else date.today(), key=key).isoformat()
    if spec.kind == "bool":
        return st.toggle(spec.label, value=bool(value), key=key)
    if spec.kind == "choice":
        options = list(spec.options)
        if not options:
            return st.text_input(spec.label, value="" if value is None else str(value), key=key)
        index = options.index(value) if value in options else 0
        return st.selectbox(spec.label, options, index=index, key=key)
    if spec.kind == "number":
        try:
            number = float(value) if value is not None else 0.0
        except (TypeError, ValueError):
            number = 0.0
        return st.number_input(spec.label, value=number, key=key)
    return st.text_input(spec.label, value="" if value is None else str(value), key=key)


def _clear_widget_state(action_id: int) -> None:
    prefixes = (
        f"approval_field_{action_id}_",
        f"approval_form_{action_id}_",
        f"approval_remember_{action_id}",
    )
    for key in list(st.session_state.keys()):
        if str(key).startswith(prefixes):
            st.session_state.pop(key, None)


def _render_edit_form(action_type: str, payload: dict, action_id: int) -> None:
    """Render a schema-driven edit form; return to review after saving."""
    edit_key = f"approval_edit_{action_id}"
    edited_key = f"approval_edited_payload_{action_id}"
    values: dict[str, object] = {}
    slots: dict[str, object] = {}
    answers: dict[str, str] = {}

    with st.form(f"approval_edit_form_{action_id}"):
        _render_section("Edit proposal")
        if action_type == FORM_ACTION:
            answers, slots = _render_form_fields(payload, action_id)
            remember = st.checkbox(
                "Remember matching answers in User Details",
                value=False,
                key=f"approval_remember_{action_id}",
            )
        else:
            schema = schema_for(action_type)
            if schema is None:
                st.info("This action type has no defined editable schema. Approve or reject the original payload.")
                return
            remember = False
            for spec in schema:
                values[spec.key] = _render_field(spec, payload.get(spec.key), f"approval_field_{action_id}_{spec.key}")
                slots[spec.key] = st.empty()

        save_col, cancel_col = st.columns(2, gap="small")
        saved = save_col.form_submit_button("Save changes", type="primary", use_container_width=True)
        cancelled = cancel_col.form_submit_button("Cancel", use_container_width=True)
        if cancelled:
            _clear_widget_state(action_id)
            st.session_state[edit_key] = False
            st.rerun()
        if not saved:
            return

        if action_type == FORM_ACTION:
            edited = merge_form_answers(payload, answers)
        else:
            edited = dict(payload)
            edited.update(values)
        errors = validate_payload(action_type, edited)
        if errors:
            for key, message in errors.items():
                if key in slots:
                    slots[key].error(message)
            return

        if action_type == FORM_ACTION and remember:
            remembered = call({}, f"form_answers_{action_id}", api.submit_form_answers, action_id, answers, True)
            if remembered:
                edited["auto_filled"] = remembered.get("auto_filled", edited.get("auto_filled", []))
                edited["missing_inputs"] = remembered.get("missing_inputs", edited.get("missing_inputs", []))

        st.session_state[edited_key] = edited
        st.session_state[f"approval_saved_{action_id}"] = True
        st.session_state[edit_key] = False
        _clear_widget_state(action_id)
        st.rerun()


def _render_execution_result(raw: dict, action_id: int, executed: dict | None) -> None:
    if not executed:
        return
    result = executed.get("result", {})
    if result.get("path", "").endswith(".ics"):
        filename = Path(result["path"]).name
        content = call(raw, f"export_{action_id}", api.download_export, filename)
        if content:
            st.download_button("Download .ics", content, file_name=filename, mime="text/calendar", key=f"download_{action_id}")
    if "subject" in result:
        st.markdown(f"**{result['subject']}**")
        st.write(result.get("body", ""))
        if result.get("mailto"):
            st.link_button("Open mail draft", result["mailto"])
    if result.get("prefilled_url"):
        st.success(result.get("message", "Prefilled form opened. Review and submit it in Google Forms."))
        st.link_button("Open prefilled form", result["prefilled_url"])
    if result.get("error"):
        st.error(result["error"])


def _render_card(card: dict, raw: dict) -> None:
    action_id = card["action_id"]
    action_type = card.get("action_type", "action")
    status = card.get("status", "awaiting_approval")
    original_payload = card.get("payload") or {}
    edited_payload = st.session_state.get(f"approval_edited_payload_{action_id}")
    payload = edited_payload or original_payload
    is_edited = edited_payload is not None and edited_payload != original_payload
    type_label = ACTION_LABELS.get(action_type, action_type.replace("_", " ").upper())
    edit_key = f"approval_edit_{action_id}"

    with st.container(key=f"card_{action_id}_{status}"):
        st.markdown(
            f'<div class="cc-header-strip">{html.escape(type_label)} · ACTION {action_id} · {html.escape(_pretty_timestamp(card.get("created_at")))}</div>',
            unsafe_allow_html=True,
        )
        title = _card_title(card, payload)
        title_class = ' class="cc-rejected-title"' if status == "rejected" else ""
        st.markdown(f"<h3{title_class}>{html.escape(title)}</h3>", unsafe_allow_html=True)
        _render_status(status, is_edited)

        if st.session_state.pop(f"approval_saved_{action_id}", False):
            st.success("Changes saved.")

        for section in _review_sections(action_type, payload):
            _render_field_list(section["label"], section["rows"])
        if action_type == FORM_ACTION and payload.get("url"):
            st.markdown(f"[Open the original Google Form]({payload['url']})")

        _render_section("Why this was suggested")
        evidence = html.escape(_evidence_text(card, payload, action_type)).replace("\n", "<br>")
        st.markdown(f'<div class="cc-evidence">{evidence}</div>', unsafe_allow_html=True)

        if is_edited:
            _render_changes(action_type, original_payload, edited_payload)

        if status == "awaiting_approval" and st.session_state.get(edit_key, False):
            _render_edit_form(action_type, payload, action_id)

        if status == "awaiting_approval" and not st.session_state.get(edit_key, False):
            with st.container(key=f"approval_footer_{action_id}"):
                approve_col, edit_col, reject_col = st.columns(3, gap="small")
                if approve_col.button("Approve", key=f"action_approve_{action_id}", type="primary", use_container_width=True):
                    result = call(raw, f"approve_{action_id}", api.approve, action_id, payload)
                    if result:
                        _clear_widget_state(action_id)
                        st.session_state.pop(f"approval_edited_payload_{action_id}", None)
                        st.session_state.pop(edit_key, None)
                        st.session_state.pop(f"approval_saved_{action_id}", None)
                        st.rerun()
                if edit_col.button("Edit", key=f"action_edit_{action_id}", use_container_width=True):
                    st.session_state[edit_key] = True
                    st.rerun()
                if reject_col.button("Reject", key=f"action_reject_{action_id}", use_container_width=True):
                    result = call(raw, f"reject_{action_id}", api.reject, action_id)
                    if result:
                        _clear_widget_state(action_id)
                        st.session_state.pop(f"approval_edited_payload_{action_id}", None)
                        st.session_state.pop(edit_key, None)
                        st.session_state.pop(f"approval_saved_{action_id}", None)
                        st.rerun()
        elif status == "approved":
            with st.container(key=f"approval_footer_{action_id}"):
                if st.button("Execute approved action", key=f"execute_{action_id}", type="primary"):
                    executed = call(raw, f"execute_{action_id}", api.execute, action_id)
                    _render_execution_result(raw, action_id, executed)

        with st.expander("Advanced: raw data"):
            st.json(payload)


def render() -> None:
    """Render pending, approved, and rejected action cards."""
    st.title("Approvals")
    st.caption("Review each proposed action. Nothing runs until you approve it.")
    raw = {}
    needs_date = call(raw, "needs_date_deadlines", api.deadlines, "needs_date")
    if needs_date:
        st.subheader("Deadlines needing a date")
        st.caption("These notes had no exact date, so no date was invented. Resolve one to move it into the pending deadline queue.")
        for item in needs_date:
            st.write(f"**{item.get('title', 'Untitled')}** · {item.get('course_code') or 'no course'}")
            day_column, time_column, button_column = st.columns([2, 1, 1])
            chosen_day = day_column.date_input("Due date", value=date.today(), key=f"needs_date_day_{item['deadline_id']}")
            chosen_time = time_column.time_input("Due time", value=time(17, 0), key=f"needs_date_time_{item['deadline_id']}")
            if button_column.button("Set date", key=f"needs_date_set_{item['deadline_id']}"):
                resolved = datetime.combine(chosen_day, chosen_time, tzinfo=ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds")
                result = call(raw, f"set_due_{item['deadline_id']}", api.set_deadline_due, item["deadline_id"], resolved)
                if result:
                    st.success("Deadline date saved.")
                    st.rerun()
    pending_and_approved = call(raw, "approvals", api.approvals, "all")
    rejected = call(raw, "rejected_approvals", api.approvals, "rejected")
    if pending_and_approved is None:
        return
    cards_by_id = {card["action_id"]: card for card in pending_and_approved}
    for card in rejected or []:
        cards_by_id[card["action_id"]] = card
    cards = sorted(cards_by_id.values(), key=lambda item: (item.get("created_at", ""), item["action_id"]), reverse=True)
    if not cards:
        st.info("No actions need review yet.")
    else:
        pending_count = sum(item.get("status") == "awaiting_approval" for item in cards)
        approved_count = sum(item.get("status") == "approved" for item in cards)
        st.caption(f"{pending_count} PENDING  ·  {approved_count} APPROVED  ·  {sum(item.get('status') == 'rejected' for item in cards)} REJECTED")
        with st.container(key="approval_queue"):
            for card in cards:
                _render_card(card, raw)


render()
