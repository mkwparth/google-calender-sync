# Google Calendar Sync · Milestone 2

Start the API against an empty PostgreSQL database and inspect the event schema. This checkpoint supports one calendar and timed events. Event CRUD, OAuth and automatic synchronization are later milestones.

## Start locally on Windows

Use Python 3.12 and Docker Desktop with Compose v2. Open PowerShell in the folder containing this README. Stop the Milestone 1 server with Ctrl+C if it is using port 8000.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

On the first setup, edit the new `.env` and set `POSTGRES_PASSWORD` to a local password. Keep that file private. Run the following two commands. The first waits for PostgreSQL to accept connections. The second applies pending migrations and starts FastAPI.

```powershell
docker compose up -d --wait db
.\.venv\Scripts\python.exe -m app
```

For macOS or Linux, use `python3.12 -m venv .venv`, `.venv/bin/python -m pip install -r requirements.txt` and `cp .env.example .env`. Set the password, run the same Compose command, then run `.venv/bin/python -m app`. If you already have a PostgreSQL database, point the five POSTGRES settings in your environment or .env at that database and skip the Compose command. The database user needs permission to create tables.

Open http://127.0.0.1:8000/docs and try GET /health from Milestone 1. It reports API process health. Verify database setup separately using these commands in a second terminal, with the default database and user names.

```powershell
docker compose exec db psql -U calendar -d calendar_sync -c '\d events'
docker compose exec db psql -U calendar -d calendar_sync -c 'SELECT * FROM alembic_version'
.\.venv\Scripts\python.exe -m alembic check
```

Expect nine event columns, the primary key on id, a unique constraint on google_event_id, a positive-duration check, migration revision 0001, and no pending model changes. To stop, press Ctrl+C in the API terminal and run `docker compose stop db`. The named volume retains your data between runs.

## Trace startup through the code

1. `app/__main__.py` is the entry point for `python -m app`. It calls Alembic's upgrade command with the target “head” (the latest revision) before it starts Uvicorn.
2. `migrations/env.py` opens a connection using `app/database.py`. Importing the Event class registers the table definition in `Base.metadata`. Alembic uses that metadata when you ask it to generate a migration.
3. `migrations/versions/0001_create_events.py` is the first versioned schema change. Alembic runs its upgrade function on a new database and records 0001 in alembic_version. On the next start, Alembic reads that value and skips the already-applied migration.
4. `app/models.py` defines how SQLAlchemy maps an Event object to a row. For example, `location: Mapped[str | None]` corresponds to a nullable PostgreSQL text column. Editing the Python class alone does not change a running database.

## How to read an event row

| Columns | Meaning |
| --- | --- |
| id, google_event_id | The local UUID is the primary key and is assigned by SQLAlchemy on insert. The Google ID can be empty before synchronization. Once present, the unique constraint prevents two local rows from claiming the same remote event in the single connected calendar. |
| title, description, location | Title is required. Description and location may be empty, including for events imported later. |
| starts_at, ends_at, time_zone | The timestamps store instants. The separate zone name, such as Asia/Kolkata, preserves the event's local scheduling context. PostgreSQL rejects a finish time equal to or before the start. |
| recurrence | A series occupies one row. The optional text array holds recurrence lines, for example RRULE:FREQ=WEEKLY;COUNT=4. Google integration will use them in a later milestone. |

## Practice a migration

Try this in a disposable copy of the project with its own development database. Add an optional `notes` field to the Event class using `location` as a pattern. Run the following commands one at a time. Inspect the generated Python file after the first command. Its upgrade should add a single nullable column, which lets existing rows keep their values.

```powershell
.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "add optional event notes"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
```

Next milestone: create, read, update and delete events through the local FastAPI endpoints.
