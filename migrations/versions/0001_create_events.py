"""Create the events table."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("google_event_id", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("time_zone", sa.Text(), nullable=False),
        sa.Column("location", sa.Text(), nullable=True),
        sa.Column("recurrence", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.CheckConstraint("ends_at > starts_at", name="ck_events_positive_duration"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("google_event_id", name="uq_events_google_event_id"),
    )


def downgrade() -> None:
    op.drop_table("events")
