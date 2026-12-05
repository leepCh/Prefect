"""Shared template method for text and validated structured generations."""

from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from typing import Any
from typing import TypeVar

from pydantic import BaseModel, ValidationError
from tenacity import retry, retry_if_exception_type, stop_after_attempt

from .errors import LLMOutputError, LLMUnavailableError
from .audit import record as record_output

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMProvider(ABC):
    """Common provider API; subclasses only implement raw completion."""

    name = "base"
    supports_vision = False
    supports_native_json = False

    @abstractmethod
    def _complete(
        self,
        system: str,
        user: str,
        *,
        json_schema: dict | None,
        images: list[bytes] | None,
        temperature: float | None = None,
    ) -> str:
        """Return raw model text, optionally constrained by a schema."""

    def generate_text(self, system: str, user: str, *, temperature: float | None = None) -> str:
        """Generate unstructured text, optionally with a fixed sampling temperature."""
        return self._retry_complete(system, user, json_schema=None, images=None, temperature=temperature)

    @retry(
        # A 429 is returned immediately so the fallback can take over instead
        # of making the user wait through a Retry-After sleep that may be long.
        retry=retry_if_exception_type(LLMUnavailableError),
        stop=stop_after_attempt(3),
        reraise=True,
    )
    def _retry_complete(self, system: str, user: str, *, json_schema: dict | None, images: list[bytes] | None, temperature: float | None = None) -> str:
        """Retry transient provider failures with exponential backoff."""
        start = time.perf_counter()
        schema_name = (json_schema or {}).get("title")
        model = getattr(self, "model", None)
        try:
            if temperature is None:
                output = self._complete(system, user, json_schema=json_schema, images=images)
            else:
                output = self._complete(system, user, json_schema=json_schema, images=images, temperature=temperature)
        except Exception as exc:
            record_output(provider=self.name, model=model, operation="structured" if json_schema else "text",
                          schema=schema_name, duration_ms=(time.perf_counter() - start) * 1000, error=exc)
            raise
        record_output(provider=self.name, model=model, operation="structured" if json_schema else "text",
                      schema=schema_name, duration_ms=(time.perf_counter() - start) * 1000, output=output)
        return output

    def generate_structured(
        self,
        system: str,
        user: str,
        schema: type[T],
        images: list[bytes] | None = None,
    ) -> T:
        """Generate JSON and validate it, retrying malformed model output twice."""
        if images and not self.supports_vision:
            raise ValueError(f"Provider {self.name} does not support vision input")
        prompt = user
        last_error: Exception | None = None
        for attempt in range(3):
            raw = self._retry_complete(
                system,
                prompt,
                json_schema=schema.model_json_schema(),
                images=images,
            )
            try:
                payload = _strip_fence(raw)
                return schema.model_validate_json(payload)
            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                last_error = exc
                final_attempt = attempt == 2
                failure = LLMOutputError(f"Could not produce valid {schema.__name__} JSON: {exc}") if final_attempt else exc
                record_output(
                    provider=self.name,
                    model=getattr(self, "model", None),
                    operation="structured_validation" if final_attempt else "structured_validation_retry",
                    schema=schema.__name__,
                    duration_ms=0,
                    error=failure,
                )
                if attempt < 2:
                    prompt += (
                        "\nYour previous output was invalid because "
                        f"{exc}; return only valid JSON matching the schema."
                    )
        failure = LLMOutputError(f"Could not produce valid {schema.__name__} JSON: {last_error}")
        raise failure from last_error


def _strip_fence(raw: str) -> str:
    """Remove an optional Markdown JSON code fence."""
    value = raw.strip()
    if value.startswith("```"):
        lines = value.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        value = "\n".join(lines).strip()
    return value
