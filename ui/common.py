"""Shared error handling and response display for console pages."""

from __future__ import annotations

import json
import streamlit as st
import httpx

from ui import api


def _rejection_payload(body: str) -> dict | None:
    """Return a structured rejection body when the backend sent one."""
    try:
        parsed = json.loads(body)
    except (TypeError, ValueError):
        return None
    if isinstance(parsed, dict) and parsed.get("status") == "rejected":
        return parsed
    return None


def _render_rejection(payload: dict) -> None:
    """Render a 409 guard rejection as a readable message and details table."""
    st.error(str(payload.get("message") or payload.get("reason") or "Upload rejected"))
    st.caption(f"Reason: {payload.get('reason', 'unknown')}")
    details = payload.get("details") or {}
    rows = details if isinstance(details, list) else details.get("conflicts") or details.get("files") or []
    if not rows and isinstance(details, dict) and details:
        rows = [details]
    if rows:
        st.dataframe(frame(rows), use_container_width=True, hide_index=True)


def call(raw: dict, key: str, function, *args, **kwargs):
    """Call an API wrapper and show compact backend/network errors."""
    try:
        result = function(*args, **kwargs)
        if isinstance(result, bytes):
            raw[key] = {"content_bytes": len(result), "preview": result[:80].decode("utf-8", errors="replace")}
        else:
            raw[key] = result
        return result
    except api.APIError as exc:
        raw[key] = {"error": exc.body, "status_code": exc.status_code}
        rejection = _rejection_payload(exc.body)
        if rejection:
            _render_rejection(rejection)
        elif exc.status_code == 429:
            st.warning("The AI provider is at its rate limit. Your request was not lost; wait briefly and retry, or configure a fallback provider. " + exc.body)
        else:
            st.error(f"Backend error (HTTP {exc.status_code}): {exc.body}")
    except httpx.HTTPError as exc:
        raw[key] = {"error": str(exc)}
        st.error(f"Could not reach the backend: {exc}")
    except Exception as exc:
        raw[key] = {"error": str(exc)}
        st.error(f"Request failed: {exc}")
    return None


def raw_response(raw: dict) -> None:
    """Show this page's latest API response and sidebar data."""
    with st.expander("Raw response"):
        st.json({"sidebar": st.session_state.get("_sidebar_raw"), "page": raw or {"message": "No API response yet."}})


def frame(rows: list[dict], columns: list[str] | None = None):
    """Build a pandas frame or an empty frame with known columns."""
    import pandas as pd
    result = pd.DataFrame(rows)
    if columns and result.empty:
        return pd.DataFrame(columns=columns)
    return result
