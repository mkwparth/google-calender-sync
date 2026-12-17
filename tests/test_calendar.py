import unittest
from datetime import UTC, datetime
from unittest.mock import Mock

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.calendar_sync import apply_google_event
from app.models import Event
from app.schemas import EventCreateRequest, RecurrenceRule


class CalendarTests(unittest.TestCase):
    # Test that events require an end time after the start time
    def test_event_requires_end_after_start(self):
        start = datetime(2026, 12, 22, 12, 30, tzinfo=UTC)
        with self.assertRaisesRegex(ValidationError, "ends_at must be later"):
            EventCreateRequest(
                title="Interview prep", starts_at=start, ends_at=start,
                time_zone="Asia/Kolkata",
            )
            
    # Test that the daily recurrence rule includes the last local day in the RRULE string  
    def test_daily_rule_includes_the_last_local_day(self):
        rule = RecurrenceRule(frequency="DAILY", until="2026-12-25")
        self.assertEqual(
            rule.to_rrule("Asia/Kolkata"),
            "RRULE:FREQ=DAILY;INTERVAL=1;UNTIL=20261225T182959Z",
        )

    # Test that renaming an existing series in Google updates the local event without queuing a write
    def test_google_rename_updates_existing_series_without_queuing_a_write(self):
        event = Event(google_event_id="series123", title="Original title")
        db = Mock(spec=Session)
        db.scalar.return_value = event
        item = {
            "id": "series123",
            "summary": "Updated in Google",
            "start": {"dateTime": "2026-12-22T18:00:00+05:30"},
            "end": {"dateTime": "2026-12-22T19:00:00+05:30"},
            "recurrence": ["RRULE:FREQ=DAILY;COUNT=4"],
        }

        apply_google_event(db, item, "Asia/Kolkata")

        self.assertEqual(event.title, "Updated in Google")
        self.assertEqual(event.recurrence, item["recurrence"])
        self.assertIsNone(event.sync_action)
        db.add.assert_not_called()
        db.delete.assert_not_called()
