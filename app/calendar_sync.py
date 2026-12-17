import logging
import time
from datetime import datetime
from urllib.parse import quote

from google.auth.transport.requests import AuthorizedSession
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.google_calendar import load_google_credentials
from app.models import Event, GoogleCalendarConnection


EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
log = logging.getLogger("calendar_sync")


def google_payload(event: Event) -> dict:
    return {
        "summary": event.title,
        "description": event.description or "",
        "location": event.location or "",
        "start": {
            "dateTime": event.starts_at.isoformat(),
            "timeZone": event.time_zone,
        },
        "end": {
            "dateTime": event.ends_at.isoformat(),
            "timeZone": event.time_zone,
        },
        "recurrence": event.recurrence or [],
    }


def push_one(google: AuthorizedSession, event_id) -> None:
    with Session(get_engine()) as db, db.begin():
        event = db.get(Event, event_id, with_for_update=True)
        if event is None or event.sync_action is None:
            return

        remote_id = event.google_event_id
        url = f"{EVENTS_URL}/{quote(remote_id, safe='')}"
        action = event.sync_action

        if action == "delete":
            response = google.delete(url, timeout=15)
            if response.status_code not in (404, 410):
                response.raise_for_status()
            db.delete(event)
            return

        body = google_payload(event)

        if action == "create":
            response = google.post(
                EVENTS_URL, json={**body, "id": remote_id}, timeout=15
            )
            if response.status_code == 409:
                # A previous attempt may have created this same UUID.
                response = google.patch(url, json=body, timeout=15)
        elif action == "update":
            response = google.patch(url, json=body, timeout=15)
        else:
            raise ValueError(f"Unknown sync action: {action}")

        response.raise_for_status()
        event.sync_action = None


def push_pending(google: AuthorizedSession) -> None:
    with Session(get_engine()) as db:
        pending_ids = db.scalars(
            select(Event.id).where(Event.sync_action.is_not(None))
        ).all()

    for event_id in pending_ids:
        try:
            push_one(google, event_id)
        except Exception as exc:
            # Keep this row pending and continue with the other events.
            status = getattr(getattr(exc, "response", None), "status_code", None)
            log.warning("Push failed for %s: %s (%s)", event_id, type(exc).__name__, status)

def apply_google_event(db: Session, item: dict, calendar_zone: str) -> None:
    event = db.scalar(
        select(Event)
        .where(Event.google_event_id == item["id"])
        .with_for_update()
    )

    # Local edits awaiting delivery win over incoming edits.
    if event is not None and event.sync_action is not None:
        return

    start = item.get("start", {})
    end = item.get("end", {})
    is_supported = (
        item.get("status") != "cancelled"
        and not item.get("recurringEventId")
        and "dateTime" in start
        and "dateTime" in end
    )

    if not is_supported:
        if event is not None:
            db.delete(event)
        return

    if event is None:
        event = Event(google_event_id=item["id"])
        db.add(event)

    event.title = item.get("summary") or "(Untitled)"
    event.description = item.get("description")
    event.location = item.get("location")
    event.starts_at = datetime.fromisoformat(start["dateTime"])
    event.ends_at = datetime.fromisoformat(end["dateTime"])
    event.time_zone = start.get("timeZone") or calendar_zone
    event.recurrence = item.get("recurrence") or None


def pull_changes(google: AuthorizedSession) -> None:
    with Session(get_engine()) as db, db.begin():
        connection = db.get(GoogleCalendarConnection, 1)
        if connection is None:
            raise RuntimeError("Connect Google Calendar first.")

        params = {
            "singleEvents": "false",
            "showDeleted": "true",
            "eventTypes": "default",
            "maxResults": 250,
        }
        if connection.sync_token:
            params["syncToken"] = connection.sync_token

        full_sync = connection.sync_token is None
        seen_ids = set()

        while True:
            response = google.get(EVENTS_URL, params=params, timeout=20)

            if response.status_code == 410 and "syncToken" in params:
                connection.sync_token = None
                log.info("Sync token expired. Next cycle will perform a full import.")
                return

            response.raise_for_status()
            page = response.json()

            for item in page.get("items", []):
                apply_google_event(db, item, page.get("timeZone") or "UTC")
                if full_sync:
                    seen_ids.add(item["id"])

            if page.get("nextPageToken"):
                params["pageToken"] = page["nextPageToken"]
                continue

            if full_sync:
                # Reconcile deletions missed while an old token was invalid.
                linked_events = db.scalars(
                    select(Event)
                    .where(
                        Event.google_event_id.is_not(None),
                        Event.sync_action.is_(None),
                    )
                    .with_for_update()
                ).all()
                for event in linked_events:
                    if event.google_event_id not in seen_ids:
                        db.delete(event)

            connection.sync_token = page["nextSyncToken"]
            return


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    delay = 15

    while True:
        try:
            with AuthorizedSession(load_google_credentials()) as google:
                push_pending(google)
                pull_changes(google)
            delay = 15
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            log.warning("Sync cycle failed: %s (%s)", type(exc).__name__, status)
            delay = min(delay * 2, 120)

        time.sleep(delay)


if __name__ == "__main__":
    main()