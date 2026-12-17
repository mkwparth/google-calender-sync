import os
from typing import Literal

from dotenv import load_dotenv
from starlette.middleware.sessions import SessionMiddleware

from app.google_auth import router as google_auth_router

from fastapi import Depends, FastAPI, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from datetime import datetime, UTC

from app.database import get_session
from app.models import Event
from app.schemas import EventRead, EventCreate, EventUpdate, RecurrenceRule, EventCreateRequest
from uuid import UUID

from pydantic import BaseModel, ValidationError


app = FastAPI(title="Google Calendar Sync")
load_dotenv()
app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ["SESSION_SECRET"],
    same_site="lax",
    max_age=600,
)
app.include_router(google_auth_router)


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Report that the API process can serve a request."""
    return HealthResponse(status="ok")

# List all events
# endpoint: GET /events
# Returns a list of all events that are not marked for deletion. The events are ordered by their start time and ID.
@app.get("/events", response_model=list[EventRead])
def list_events(session: Session = Depends(get_session)):
    statement = (
            select(Event)
            .where(Event.sync_action.is_distinct_from("delete"))
            .order_by(Event.starts_at, Event.id)
        )
    return session.scalars(statement).all()

# Create a new event
# endpoint: POST /events
# Accepts an EventCreateRequest payload and creates a new Event in the database. The event is initialized with a sync_action of "create" and a google_event_id based on its UUID.
@app.post("/events", response_model=EventRead, status_code=201)
def create_event(
    payload: EventCreateRequest,
    session: Session = Depends(get_session),
):
    event_data = payload.model_dump(exclude={"recurrence"})

    event = Event(
        **event_data,
        recurrence=(
            [payload.recurrence.to_rrule(payload.time_zone)]
            if payload.recurrence
            else None
        ),
    )

    with session.begin():
        session.add(event)
        session.flush()
        event.google_event_id = event.id.hex
        event.sync_action = "create"

    session.refresh(event)
    return event

# Get a single event
# endpoint: GET /events/{event_id}
# Returns the details of a single event by its UUID. If the event is marked for deletion or does not exist, a 404 error is returned.
@app.get("/events/{event_id}", response_model=EventRead)
def get_event(event_id: UUID, session: Session = Depends(get_session)):
    event = session.get(Event, event_id)

    if event is None or event.sync_action == "delete":
        raise HTTPException(status_code=404, detail="Event not found")

    return event

# Update an existing event
# endpoint: PATCH /events/{event_id}
# Accepts an EventUpdate payload and updates the specified event. If the event is marked for deletion or does not exist, a 404 error is returned. 
# The sync_action is updated to "update" unless it was previously set to "create". If the recurrence rule is modified, it is converted to an RRULE string and stored in the database. 
# If the start time is changed for a recurring event, it is validated against the series cutoff.
@app.patch("/events/{event_id}", response_model=EventRead)
def update_event(
    event_id: UUID,
    payload: EventUpdate,
    session: Session = Depends(get_session),
):
    changes = payload.model_dump(exclude_unset=True)
    recurrence_supplied = "recurrence" in changes
    new_rule = changes.pop("recurrence", None)

    with session.begin():
        event = session.get(Event, event_id, with_for_update=True)
        
        # If the event does not exist or is marked for deletion, we raise a 404 error. This ensures that clients cannot update events that are no longer valid.
        if event is None or event.sync_action == "delete":
            raise HTTPException(status_code=404, detail="Event not found")

        current = {
            field: getattr(event, field)
            for field in EventCreate.model_fields
        }

        try:
            updated = EventCreateRequest.model_validate({
                **current,
                **changes,
                "recurrence": new_rule,
            })
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=exc.errors(include_context=False, include_input=False),
            ) from exc

        # If a recurrence rule is supplied, we convert it to an RRULE string and store it in the database. 
        # If the event already has a recurrence rule and the start time is changed, we validate that the new start time does not exceed the series cutoff defined by the existing RRULE. 
        # If it does, we raise a 422 error to indicate that the update is invalid. 
        if recurrence_supplied:
            rule = updated.recurrence
            event.recurrence = [rule.to_rrule(updated.time_zone)] if rule else None
        elif event.recurrence and "starts_at" in changes:
            # A start-time edit must still respect the saved series cutoff.
            for part in event.recurrence[0].removeprefix("RRULE:").split(";"):
                if part.startswith("UNTIL="):
                    cutoff = datetime.strptime(
                        part.removeprefix("UNTIL="), "%Y%m%dT%H%M%SZ"
                    ).replace(tzinfo=UTC)
                    if updated.starts_at > cutoff:
                        raise HTTPException(
                            status_code=422,
                            detail="First event starts after the series cutoff",
                        )

        for field in changes:
            setattr(event, field, getattr(updated, field))

        if event.google_event_id is None:
            event.google_event_id = event.id.hex
            event.sync_action = "create"
        elif event.sync_action != "create":
            event.sync_action = "update"

    session.refresh(event)
    return event

# Delete an event
# endpoint: DELETE /events/{event_id}
# Marks an event for deletion. If the event has no Google Calendar ID, it is removed from the database immediately. 
# If it has a Google Calendar ID, its sync_action is set to "delete" so that it will be deleted from Google Calendar during the next sync. 
# If the event does not exist or is already marked for deletion, a 404 error is returned.    
@app.delete(
    "/events/{event_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_event(event_id: UUID, session: Session = Depends(get_session)):
    with session.begin():
        event = session.get(Event, event_id, with_for_update=True)
        if event is None or event.sync_action == "delete":
            raise HTTPException(status_code=404, detail="Event not found")

        if event.google_event_id is None:
            session.delete(event)
        else:
            event.sync_action = "delete"

    return Response(status_code=status.HTTP_204_NO_CONTENT)
