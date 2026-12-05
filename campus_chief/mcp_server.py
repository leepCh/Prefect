"""Separate MCP entry point exposing only approved operational tools."""

from mcp.server.fastmcp import FastMCP

from campus_chief.services.schedule import get_schedule_and_deadlines as _get_schedule
from campus_chief.services.deadlines import log_verbal_deadline as _log_verbal, propose_deadline_action as _propose
from campus_chief.knowledge.search import search_knowledge_base as _search
from campus_chief.services.emails import fetch_new_emails as _fetch_emails
from campus_chief.services.actions import execute_approved_action as _execute
from campus_chief.services.forms import distill_web_form as _distill
from campus_chief.timetable.repository import get_week as _get_timetable

mcp = FastMCP("Campus Chief of Staff")
EXPOSED_TOOLS = (
    "get_schedule_and_deadlines", "get_timetable", "propose_deadline_action", "log_verbal_deadline",
    "search_knowledge_base", "fetch_new_emails", "distill_web_form", "execute_approved_action",
)


@mcp.tool()
def get_schedule_and_deadlines(start_date: str, end_date: str) -> dict:
    """Get classes, calendar events, and pending deadlines for a date range."""
    return _get_schedule(start_date, end_date)


@mcp.tool()
def get_timetable() -> dict:
    """Get the active weekly timetable and its slots."""
    return _get_timetable()


@mcp.tool()
def propose_deadline_action(deadline_obj: dict, proposed_action: dict) -> dict:
    """Create an approval card without executing the proposed action."""
    return _propose(deadline_obj, proposed_action)


@mcp.tool()
def log_verbal_deadline(raw_note: str, reference_iso: str) -> dict:
    """Parse a verbal deadline and put a proposed action in the approval queue."""
    return _log_verbal(raw_note, reference_iso)


@mcp.tool()
def search_knowledge_base(query: str, doc_type: str | None = None, course_code: str | None = None, k: int = 4) -> dict:
    """Search indexed campus documents."""
    return _search(query, doc_type=doc_type, course_code=course_code, k=k)


@mcp.tool()
def fetch_new_emails(max_results: int = 50, force: bool = False) -> dict:
    """Fetch and classify new deadline-related emails."""
    return _fetch_emails(max_results=max_results, force=force)


@mcp.tool()
def distill_web_form(url: str) -> dict:
    """Distill Google Forms fields using the attached Chrome session."""
    return _distill(url)


@mcp.tool()
def execute_approved_action(action_id: int) -> dict:
    """Execute an action only if it has already been approved through REST."""
    return _execute(action_id)


def main() -> None:
    """Run the MCP server over stdio."""
    mcp.run()


if __name__ == "__main__":
    main()
