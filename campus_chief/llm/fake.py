"""Deterministic queued-response provider for tests and offline development."""

from collections import deque

from .base import LLMProvider


class FakeProvider(LLMProvider):
    """Return queued strings or raise queued exceptions."""

    name = "fake"
    supports_vision = True
    supports_native_json = True

    def __init__(self, responses: list[str | Exception] | None = None) -> None:
        """Create a fake provider with queued raw responses."""
        self.responses = deque(responses or [])
        self.calls: list[dict] = []

    def _complete(self, system: str, user: str, *, json_schema: dict | None, images: list[bytes] | None, temperature: float | None = None) -> str:
        """Record call arguments and return the next queued response."""
        self.calls.append({"system": system, "user": user, "json_schema": json_schema, "images": images, "temperature": temperature})
        if not self.responses:
            raise RuntimeError("FakeProvider response queue is empty")
        result = self.responses.popleft()
        if isinstance(result, Exception):
            raise result
        return result
