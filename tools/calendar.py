"""Calendar tool."""

from registry.models import ToolDefinition
from services.calendar_service import list_upcoming_events

list_events_tool = ToolDefinition(
    name="list_upcoming_events",
    description=(
        "List upcoming meetings from the user's Google Calendar. Optionally filter by free text "
        "(company name or domain). Each event has start time, attendees and attendee_domains."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "days_ahead": {"type": "integer", "description": "How many days ahead to look (default 14)."},
            "query": {"type": "string", "description": "Free-text filter, e.g. company name."},
        },
    },
    required_scopes=["calendar:read"],
    handler=list_upcoming_events,
)

ALL_CALENDAR_TOOLS = [list_events_tool]
