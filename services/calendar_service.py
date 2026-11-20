"""Calendar Service - Google Calendar v3 qua service account (calendar phải được share cho email của service account)."""

import os
import threading
from datetime import datetime, timedelta, timezone

from google.oauth2 import service_account
from googleapiclient.discovery import build

from config import GOOGLE_CALENDAR_ID, GOOGLE_SERVICE_ACCOUNT_FILE

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]
_service = None
# httplib2 bên dưới client Google không thread-safe; chat (nhiều người) và pipeline (3 email song song) gọi cùng lúc.
_lock = threading.Lock()


def _get_service():
    global _service
    if _service is None:
        if not os.path.exists(GOOGLE_SERVICE_ACCOUNT_FILE):
            raise FileNotFoundError(f"Không thấy file service account: '{GOOGLE_SERVICE_ACCOUNT_FILE}'")
        if not GOOGLE_CALENDAR_ID:
            raise RuntimeError("Thiếu GOOGLE_CALENDAR_ID trong .env")
        creds = service_account.Credentials.from_service_account_file(GOOGLE_SERVICE_ACCOUNT_FILE, scopes=SCOPES)
        _service = build("calendar", "v3", credentials=creds, cache_discovery=False)
    return _service


def list_upcoming_events(days_ahead: int = 14, query: str = None) -> dict:
    now = datetime.now(timezone.utc)
    params = {
        "calendarId": GOOGLE_CALENDAR_ID,
        "timeMin": now.isoformat(),
        "timeMax": (now + timedelta(days=days_ahead)).isoformat(),
        "singleEvents": True,
        "orderBy": "startTime",
        "maxResults": 50,
    }
    if query:
        params["q"] = query
    with _lock:
        items = _get_service().events().list(**params).execute().get("items", [])
    events = []
    for e in items:
        attendees = [a.get("email", "") for a in e.get("attendees", [])]
        events.append({
            "summary": e.get("summary", ""),
            "start": e["start"].get("dateTime") or e["start"].get("date"),
            "end": e["end"].get("dateTime") or e["end"].get("date"),
            "location": e.get("location", ""),
            "description": (e.get("description") or "")[:500],
            "attendees": attendees,
            "attendee_domains": sorted({a.split("@")[-1].lower() for a in attendees if "@" in a}),
        })
    return {"days_ahead": days_ahead, "query": query, "events": events}
