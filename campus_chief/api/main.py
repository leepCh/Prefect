"""Local FastAPI entry point."""

import hmac
import os
from fastapi import FastAPI, Request, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from campus_chief.llm.registry import configured_providers
from campus_chief.llm.errors import LLMRateLimitError
from campus_chief.llm.audit import log_paths, recent_records
from campus_chief.config import settings
from campus_chief.api.routers.calendar import router as calendar_router
from campus_chief.api.routers.knowledge import router as knowledge_router
from campus_chief.api.routers.timetable import router as timetable_router

async def require_optional_token(request: Request) -> None:
    """Check the optional bearer token on local API requests."""
    expected = os.getenv("API_TOKEN") or settings.api_token
    if expected:
        supplied = request.headers.get("X-API-Token", "")
        if not hmac.compare_digest(expected, supplied):
            raise HTTPException(status_code=401, detail="Invalid or missing API token")


app = FastAPI(title="Campus Chief of Staff", dependencies=[Depends(require_optional_token)])


@app.exception_handler(LLMRateLimitError)
async def rate_limit_response(request: Request, exc: LLMRateLimitError) -> JSONResponse:
    """Return rate limits promptly with a useful retry hint for the UI."""
    retry_after = exc.retry_after
    detail = "The configured AI provider is rate-limited. Wait briefly or configure an available fallback provider."
    headers = {"Retry-After": str(max(1, int(retry_after)))} if retry_after is not None else {}
    return JSONResponse(status_code=429, content={"detail": detail}, headers=headers)


app.include_router(calendar_router)
app.include_router(knowledge_router)
app.include_router(timetable_router)
from campus_chief.api.routers.operations import router as operations_router
app.include_router(operations_router)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://localhost(:\d+)?$",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    """Return a minimal liveness response."""
    return {"status": "ok"}


@app.get("/llm/providers")
def llm_providers() -> dict:
    """List configured provider names without exposing credentials."""
    return {"current": settings.llm_provider, "providers": configured_providers()}


@app.get("/llm/logs")
def llm_logs(limit: int = Query(default=10, ge=1, le=50)) -> dict:
    """Expose separate local model response and error logs in the diagnostic console."""
    return {
        "paths": log_paths(),
        "outputs": recent_records(limit),
        "errors": recent_records(limit, errors=True),
    }
