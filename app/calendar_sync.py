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

# Generate the payload for a Google Calendar event based on our local Event model. This includes the title, description, location, start and end times, time zone, and recurrence rules.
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

# Push a single event to Google Calendar.
def push_one(google: AuthorizedSession, event_id) -> None: 
    with Session(get_engine()) as db, db.begin():
        
        # Lock the row for update to prevent concurrent modifications while we push it to Google Calendar.
        event = db.get(Event, event_id, with_for_update=True)
        if event is None or event.sync_action is None:
            return

        # If the event has no Google Calendar ID, we use its local UUID as the remote ID. 
        # This ensures that we can create a new event on Google Calendar with a consistent ID. 
        remote_id = event.google_event_id
        url = f"{EVENTS_URL}/{quote(remote_id, safe='')}"
        action = event.sync_action

        # If the event is marked for deletion, we attempt to delete it from Google Calendar. 
        # If the event does not exist on Google Calendar (404 or 410), we simply remove it from our local database. 
        # Otherwise, we raise an error if the deletion fails.
        if action == "delete":
            response = google.delete(url, timeout=15)
            if response.status_code not in (404, 410):
                response.raise_for_status()
            db.delete(event)
            return

        # For create or update actions, we prepare the payload and send it to Google Calendar.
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

        # If the request was successful, we clear the sync_action to indicate that the event is now in sync with Google Calendar.
        response.raise_for_status()
        event.sync_action = None

# Push all pending events to Google Calendar. If any event fails to push, we log the error and continue with the next event.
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

# Apply a single Google Calendar event to the local database. If the event is not supported (e.g., it's a recurring event or has been deleted), 
# we remove it from the local database if it exists. Otherwise, we create or update the local event with the data from Google Calendar.
def apply_google_event(db: Session, item: dict, calendar_zone: str) -> None:
    event = db.scalar(
        select(Event)
        .where(Event.google_event_id == item["id"])
        .with_for_update()
    )

    # Local edits awaiting delivery win over incoming edits.
    if event is not None and event.sync_action is not None:
        return

    # Check if the event is supported by our application. We only support non-recurring events that have a start and end time.
    start = item.get("start", {})
    end = item.get("end", {})
    is_supported = (
        item.get("status") != "cancelled"
        and not item.get("recurringEventId")
        and "dateTime" in start
        and "dateTime" in end
    )

    # If the event is not supported (e.g., it's a recurring event or has been deleted), we remove it from the local database if it exists. 
    if not is_supported:
        if event is not None:
            db.delete(event)
        return

    # If the event is supported, we either create a new local event or update the existing one with the data from Google Calendar.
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


# Pull changes from Google Calendar and apply them to the local database. If the sync token has expired, we reset it to None so that the next sync will perform a full import.
def pull_changes(google: AuthorizedSession) -> None:
    with Session(get_engine()) as db, db.begin():

        # Fetch the Google Calendar connection to get the current sync token. If there is no connection, we cannot proceed with pulling changes.
        connection = db.get(GoogleCalendarConnection, 1)
        if connection is None:
            raise RuntimeError("Connect Google Calendar first.")

        # Set up the parameters for the Google Calendar API request. If we have a sync token, we include it to get only the changes since the last sync. 
        # Otherwise, we perform a full sync.
        params = {
            "singleEvents": "false",
            "showDeleted": "true",
            "eventTypes": "default",
            "maxResults": 250,
        }

        # If we have a sync token, we include it in the request parameters to get only the changes since the last sync.
        if connection.sync_token:
            params["syncToken"] = connection.sync_token

        full_sync = connection.sync_token is None
        
        # We maintain a set of seen Google Calendar event IDs during the sync process. 
        # This allows us to reconcile deletions that may have occurred while an old sync token was invalid.
        # After processing all pages of events, we compare the seen IDs with the local database and delete any local events that were not seen in the current sync.
        seen_ids = set()

        while True:
            # Make the request to the Google Calendar API to fetch events. If we receive a 410 Gone response, it means the sync token has expired, 
            # and we need to perform a full sync next time. If the request is successful, we process each event in the response.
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
            # Exponential backoff with a maximum of 2 minutes. 
            delay = min(delay * 2, 120)

        time.sleep(delay)


if __name__ == "__main__":
    main()