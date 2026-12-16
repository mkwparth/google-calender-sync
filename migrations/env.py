from alembic import context

from app.database import Base, get_engine
from app.models import Event  # Register events in Base.metadata for autogeneration.


def run_migrations() -> None:
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        dialect_name="postgresql", target_metadata=Base.metadata, literal_binds=True
    )
    run_migrations()
else:
    with get_engine().connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        run_migrations()
