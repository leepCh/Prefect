"""Private, rotating JSONL audit log for raw model responses and failures."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import threading

from campus_chief.config import settings

log = logging.getLogger(__name__)
_LOCK = threading.Lock()
_MAX_BYTES = 10 * 1024 * 1024
_BACKUPS = 3


def _log_path() -> Path:
    configured = os.getenv("LLM_OUTPUT_LOG") or settings.llm_output_log
    if configured:
        return Path(configured).expanduser()
    return settings.data_dir / "logs" / "llm_outputs.jsonl"


def output_log_path() -> Path:
    """Return the path for successful raw model responses."""
    return _log_path()


def error_log_path() -> Path:
    """Return the path for failed model requests."""
    configured = os.getenv("LLM_ERROR_LOG") or settings.llm_error_log
    return Path(configured).expanduser() if configured else _log_path().with_name("llm_errors.jsonl")


def log_paths() -> dict[str, str]:
    """Return paths used by the separate response and error logs."""
    return {"outputs": str(output_log_path()), "errors": str(error_log_path())}


def _read_records(path: Path, limit: int) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()[-max(1, min(limit, 50)):]
        records = []
        for line in lines:
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return records
    except OSError:
        log.exception("Could not read LLM output log at %s", path)
        return []


def _migrate_legacy_errors() -> None:
    """Move failures from the former combined JSONL file into the error log."""
    outputs, errors = output_log_path(), error_log_path()
    if not outputs.exists():
        return
    try:
        existing = [json.loads(line) for line in outputs.read_text(encoding="utf-8").splitlines()]
    except (OSError, json.JSONDecodeError):
        return
    failed = [item for item in existing if item.get("status") == "error"]
    if not failed:
        return
    succeeded = [item for item in existing if item.get("status") != "error"]
    errors.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not errors.exists():
        errors.touch(mode=0o600)
    with errors.open("a", encoding="utf-8") as stream:
        for item in failed:
            stream.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
    os.chmod(errors, 0o600)
    temporary = outputs.with_name(outputs.name + ".tmp")
    temporary.write_text("".join(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n" for item in succeeded), encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(outputs)


def recent_records(limit: int = 10, *, errors: bool = False) -> list[dict]:
    """Read recent raw responses or errors without exposing prompts or credentials."""
    with _LOCK:
        _migrate_legacy_errors()
        path = error_log_path() if errors else output_log_path()
        return _read_records(path, limit)


def _secrets() -> list[str]:
    names = ("API_TOKEN", "IMAP_APP_PASSWORD", "GROQ_API_KEY", "OPENAI_API_KEY",
             "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY")
    values = [os.getenv(name, "") for name in names]
    values.extend(str(getattr(settings, name.lower(), "") or "") for name in names)
    return sorted({value for value in values if len(value) >= 6}, key=len, reverse=True)


def _redact(value: str) -> str:
    for secret in _secrets():
        value = value.replace(secret, "[REDACTED]")
    return value


def _rotate(path: Path) -> None:
    if not path.exists() or path.stat().st_size < _MAX_BYTES:
        return
    oldest = path.with_name(path.name + f".{_BACKUPS}")
    oldest.unlink(missing_ok=True)
    for number in range(_BACKUPS - 1, 0, -1):
        source = path.with_name(path.name + f".{number}")
        if source.exists():
            source.replace(path.with_name(path.name + f".{number + 1}"))
    path.replace(path.with_name(path.name + ".1"))


def record(*, provider: str, model: str | None, operation: str, schema: str | None,
           duration_ms: float, output: str | None = None, error: BaseException | None = None) -> None:
    """Append one output/error record; logging failures never fail model calls."""
    path = error_log_path() if error else output_log_path()
    record_data = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "provider": provider,
        "model": model,
        "operation": operation,
        "schema": schema,
        "duration_ms": round(duration_ms, 2),
        "status": "error" if error else "ok",
    }
    if output is not None:
        record_data["output"] = _redact(output)
    if error is not None:
        record_data["error_type"] = type(error).__name__
        record_data["error"] = _redact(str(error))
        retry_after = getattr(error, "retry_after", None)
        if retry_after is not None:
            record_data["retry_after"] = retry_after
    try:
        encoded = (json.dumps(record_data, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        with _LOCK:
            _migrate_legacy_errors()
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _rotate(path)
            descriptor = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
            try:
                os.chmod(path, 0o600)
                remaining = memoryview(encoded)
                while remaining:
                    written = os.write(descriptor, remaining)
                    remaining = remaining[written:]
            finally:
                os.close(descriptor)
    except Exception:
        log.exception("Could not write LLM output log at %s", path)
