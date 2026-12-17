from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_session
from app.models import Event
from app.schemas import EventRead, EventCreate, EventUpdate, RecurrenceRule, EventCreateRequest
from uuid import UUID

from pydantic import BaseModel, ValidationError


app = FastAPI(title="Google Calendar Sync")


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Report that the API process can serve a request."""
    return HealthResponse(status="ok")

@app.get("/events", response_model=list[EventRead])
def list_events(session: Session = Depends(get_session)):
    statement = select(Event).order_by(Event.starts_at, Event.id)
    return session.scalars(statement).all()

@app.post("/events", response_model=EventRead, status_code=201)
def create_event(
    payload: EventCreateRequest,
    session: Session = Depends(get_session),
):
    event_data = payload.model_dump(exclude={"recurrence"})

    event = Event(
        **event_data,
        recurrence=[payload.recurrence.to_rrule()] if payload.recurrence else None,
    )

    with session.begin():
        session.add(event)

    session.refresh(event)
    return event

@app.get("/events/{event_id}", response_model=EventRead)
def get_event(event_id: UUID, session: Session = Depends(get_session)):
    event = session.get(Event, event_id)

    if event is None:
        raise HTTPException(status_code=404, detail="Event not found")

    return event

@app.patch("/events/{event_id}", response_model=EventRead)
def update_event(
    event_id: UUID,
    payload: EventUpdate,
    session: Session = Depends(get_session),
):
    changes = payload.model_dump(exclude_unset=True)

    with session.begin():
        event = session.get(Event, event_id, with_for_update=True)
        if event is None:
            raise HTTPException(status_code=404, detail="Event not found")

        current = {
            field: getattr(event, field)
            for field in EventCreate.model_fields
        }

        try:
            updated = EventCreate.model_validate({**current, **changes})
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=exc.errors(include_context=False, include_input=False),
            ) from exc

        for field in changes:
            setattr(event, field, getattr(updated, field))

    session.refresh(event)
    return event

@app.delete(
    "/events/{event_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_event(event_id: UUID, session: Session = Depends(get_session)):
    with session.begin():
        event = session.get(Event, event_id, with_for_update=True)
        if event is None:
            raise HTTPException(status_code=404, detail="Event not found")

        session.delete(event)

    return Response(status_code=status.HTTP_204_NO_CONTENT)
