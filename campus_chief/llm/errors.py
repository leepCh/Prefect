"""Typed provider failures used by callers and fallback logic."""


class LLMError(RuntimeError):
    """Base exception for language model failures."""


class LLMRateLimitError(LLMError):
    """The provider rejected a request due to rate limiting."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        """Store an optional server-provided retry delay in seconds."""
        super().__init__(message)
        self.retry_after = retry_after


class LLMAuthError(LLMError):
    """The provider rejected the configured credentials."""


class LLMOutputError(LLMError):
    """The provider repeatedly returned invalid structured output."""


class LLMUnavailableError(LLMError):
    """The provider is temporarily unavailable or misconfigured."""


class LLMRequestError(LLMError):
    """The provider rejected a request that should not be retried unchanged."""
