from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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

    @model_validator(mode="after")
    def validate_recurrence_dates(self):
        try:
            zone = ZoneInfo(self.time_zone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Use a time zone name such as Asia/Kolkata") from exc

        if self.recurrence and self.recurrence.until is not None:
            first_date = self.starts_at.astimezone(zone).date()
            if self.recurrence.until < first_date:
                raise ValueError("until must be on or after the first event date")

        return self


class RecurrenceRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frequency: Literal["DAILY", "WEEKLY", "MONTHLY"]
    interval: int = Field(default=1, ge=1)
    count: int | None = Field(default=None, ge=1)

    until: date | None = None

    @model_validator(mode="after")
    def validate_end_condition(self):
        if self.count is not None and self.until is not None:
            raise ValueError("Choose either count or until for the repeat rule")
        return self

    def to_rrule(self, time_zone: str) -> str:
        parts = [f"FREQ={self.frequency}", f"INTERVAL={self.interval}"]

        if self.count is not None:
            parts.append(f"COUNT={self.count}")

        if self.until is not None:
            local_cutoff = datetime.combine(
                self.until, time(23, 59, 59), tzinfo=ZoneInfo(time_zone)
            )
            utc_cutoff = local_cutoff.astimezone(UTC)
            parts.append(f"UNTIL={utc_cutoff:%Y%m%dT%H%M%SZ}")

        return "RRULE:" + ";".join(parts)
class EventCreateRequest(EventCreate):
    recurrence: RecurrenceRule | None = None

class EventUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    time_zone: str | None = Field(default=None, min_length=1)
    description: str | None = None
    location: str | None = None
    recurrence: RecurrenceRule | None = None