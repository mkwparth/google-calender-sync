# Model definitions for the database tables
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="ck_events_positive_duration"),
        UniqueConstraint("google_event_id", name="uq_events_google_event_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    google_event_id: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    time_zone: Mapped[str] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(Text)
    recurrence: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    sync_action: Mapped[str | None] = mapped_column(Text)

class GoogleCalendarConnection(Base):
    __tablename__ = "google_calendar_connections"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_google_calendar_single_connection"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    encrypted_refresh_token: Mapped[str] = mapped_column(Text, nullable=False)
    sync_token: Mapped[str | None] = mapped_column(Text)