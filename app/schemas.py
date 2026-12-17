from datetime import datetime
from uuid import UUID
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class EventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    description: str | None
    starts_at: datetime
    ends_at: datetime
    time_zone: str
    location: str | None
    recurrence: list[str] | None

class EventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1)
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    time_zone: str = Field(min_length=1)
    description: str | None = None
    location: str | None = None

    @model_validator(mode="after")
    def validate_duration(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be later than starts_at")
        return self

class EventUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    time_zone: str | None = Field(default=None, min_length=1)
    description: str | None = None
    location: str | None = None


class RecurrenceRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frequency: Literal["DAILY", "WEEKLY", "MONTHLY"]
    interval: int = Field(default=1, ge=1)
    count: int | None = Field(default=None, ge=1)

    def to_rrule(self) -> str:
        parts = [f"FREQ={self.frequency}", f"INTERVAL={self.interval}"]

        if self.count is not None:
            parts.append(f"COUNT={self.count}")

        return "RRULE:" + ";".join(parts)
class EventCreateRequest(EventCreate):
    recurrence: RecurrenceRule | None = None