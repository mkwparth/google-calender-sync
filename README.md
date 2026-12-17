# Google Calendar Sync

A FastAPI backend synchronizes timed events between PostgreSQL and one user's primary Google Calendar. A single background worker delivers local edits and imports Google changes. A recurring series has one local UUID and one Google event ID. Updating or deleting that UUID acts on the whole series.

[Architecture and database design](ARCHITECTURE.md) covers the runtime components, database columns and constraints, and a recurring event’s journey in both directions.

## Run locally

Use Python 3.12, Git and Docker Compose v2. The commands below are for Windows PowerShell. On macOS or Linux, use `python3.12`, `.venv/bin/python` and `cp` in place of the corresponding Windows commands.

```powershell
git clone https://github.com/mkwparth/google-create-sync.git
cd google-create-sync
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

On first setup, set a local `POSTGRES_PASSWORD` in `.env`. Both Docker Compose and Python use `POSTGRES_PORT`. If the template's 5432 is already occupied, choose a free host port before starting the database. Generate the following two values once and copy each into the corresponding setting in your private `.env`:

```powershell
# SESSION_SECRET
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
# GOOGLE_TOKEN_ENCRYPTION_KEY
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

The session secret signs the browser's OAuth session cookie. The Fernet key encrypts and decrypts the saved refresh token. Retain the key across restarts. Commit only the example settings.

### Configure Google OAuth

1. Create or select a Google Cloud project and enable the **Google Calendar API**.
2. Under **Google Auth Platform → Branding**, configure the app name and contact email. For a personal Gmail demo, choose **External**, keep the app in **Testing**, and add your account under **Audience → Test users**.
3. Under **Data Access**, add `https://www.googleapis.com/auth/calendar.events.owned`.
4. Under **Clients**, create a **Web application**. Register `http://127.0.0.1:8000/auth/google/callback` as an **Authorized redirect URI**. Set that exact value in `GOOGLE_REDIRECT_URI` and put the client's ID and secret in `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.

[Google Calendar API](https://console.cloud.google.com/apis/library/calendar-json.googleapis.com) · [Google Auth Platform](https://console.cloud.google.com/auth/overview)

### Start the API, authorize, then start one worker

In the project root, start PostgreSQL and the API:

```powershell
docker compose up -d --wait db
.\.venv\Scripts\python.exe -m app
```

This entry point applies `alembic upgrade head` before starting Uvicorn on port 8000. Open the [authorization start route](http://127.0.0.1:8000/auth/google/start) in a browser, choose the test account and grant the Calendar permission. The callback verifies the browser state, exchanges the authorization code and saves the encrypted refresh token. Its success response is `{"connection_saved":true}`.

Open a **second terminal** in the same project directory and run:

```powershell
.\.venv\Scripts\python.exe -m app.calendar_sync
```

The worker reads and writes the connected account's **real primary calendar**. Use disposable events for edits and deletions. Keep both terminals running for two-way sync. To stop, press Ctrl+C in each terminal, then run `docker compose stop db`. The named volume retains the database. On restart, run the API and worker commands again. Reauthorize if the stored grant has expired or been revoked.

## Try the event API

Open [Swagger UI](http://127.0.0.1:8000/docs). Use a future date convenient for your demo.

| Method and path | Result |
|---|---|
| POST /events | Validates and commits a local event, queues its creation in Google, and returns 201 with the local UUID. |
| GET /events | Lists local events in start-time order. |
| GET /events/{event_id} | Returns one event by its local UUID, or 404. |
| PATCH /events/{event_id} | Changes the supplied fields, validates the merged event, and queues the update. |
| DELETE /events/{event_id} | Returns 204 and hides the event locally. For a mapped event, the worker deletes it remotely and then removes the row. |
| GET /health | Confirms the API process is responding. |

For a weekly series, use this POST body:

```json
{
  "title": "Calendar sync demo",
  "starts_at": "2026-12-21T18:00:00+05:30",
  "ends_at": "2026-12-21T18:30:00+05:30",
  "time_zone": "Asia/Kolkata",
  "recurrence": {"frequency": "WEEKLY", "interval": 1, "count": 3}
}
```

The response contains a local `id` and a recurrence array such as `["RRULE:FREQ=WEEKLY;INTERVAL=1;COUNT=3"]`. The start and end define a single session. The recurrence defines how it repeats. Supported frequencies are DAILY, WEEKLY and MONTHLY. The interval is a positive integer. Choose a fixed count or an inclusive local end date (for example, `"until": "2027-01-14"`), or omit both for an open-ended series. Omit recurrence for a one-time event. PATCH with `{"recurrence":null}` to turn a series into a one-time event. Datetimes must include an offset. A response timestamp ending in Z is UTC.

## How the two directions work

**API to Google.** A write commits the event and its pending action in the same database transaction. The worker uses the local UUID in hex form as a stable Google ID for an API-created event. After Google acknowledges delivery, the worker clears the pending action or removes the deleted row. A duplicate-ID response on a create leads to a PATCH using the same ID. A failed write stays pending and is logged for a later attempt.

**Google to PostgreSQL.** On first connection the worker pages through ordinary events using `singleEvents=false`. It matches by Google ID, applies changes and saves the final page's `nextSyncToken` in the same transaction. Later polls use that token to retrieve changes and cancellations. Imported changes do not enqueue outbound writes. An expired cursor (HTTP 410) schedules a full import for the following cycle.

**Timing.** One worker cycle pushes pending writes, pulls changes, then sleeps 15 seconds. A healthy change typically appears by the next completed cycle. Paging, backlogs or Google failures can extend the delay. A failed whole cycle increases the sleep up to 120 seconds. HTTP 201 confirms the local database commit. The worker delivers to Google separately.

| Table | What it stores |
|---|---|
| events | Local UUID primary key, unique Google ID, title, description, timestamps, IANA time zone, location, recurrence lines and pending sync action. A check constraint enforces positive duration. |
| google_calendar_connections | One row with ID 1 for the connected account, its encrypted refresh token and the Google sync cursor. |

The FastAPI routes are in `app/main.py`, request and response validation in `app/schemas.py`, OAuth in `app/google_auth.py`, credentials in `app/google_calendar.py`, and polling in `app/calendar_sync.py`. SQLAlchemy models are in `app/models.py`. Schema history is under `migrations/versions/`.

## Automated tests

After installing the project dependencies, run the unit tests from the repository root:

```sh
python -m unittest discover -s tests -v
```

The tests cover event duration, the local recurrence cutoff, and importing a renamed series. The import test uses a mock database session. Docker and Google credentials are optional for this command.

## Verification and demo recording

1. **Show an API write.** Create the sample series through Swagger, copy its local UUID, and open the first occurrence in Google Calendar. Show its repeat rule and the following occurrence.
2. **Show the return trip.** Rename the event in Google, choose **All events**, then GET the original local UUID after a polling cycle. The title should change and the UUID should match.
3. **Show an API update.** PATCH that UUID with `{"location":"Demo room"}`. Verify the new location in Google. Create a separate timed event directly in Google and look for its title and UUID in GET /events.
4. **Show deletion.** Delete the API-created demo series through Swagger and verify it disappears from Google. Delete the Google-created demo in Google and verify a local GET for its UUID returns 404 after polling.
5. **Check restart recovery.** Stop only the worker, create a fresh disposable event through the API, then restart the worker. Verify it appears once in Google. Restart the API and worker, then retrieve the same local UUID.

For migration verification, run `.\.venv\Scripts\python.exe -m alembic current` and `.\.venv\Scripts\python.exe -m alembic check` against the configured database. To inspect the demo row without displaying tokens or other events, replace the UUID in this command:

```powershell
docker compose exec db psql -U calendar -d calendar_sync -c "SELECT id, google_event_id, sync_action FROM events WHERE id = 'YOUR-DEMO-UUID';"
```

A blank sync action indicates no queued local operation. Record the event and Swagger response in the same clip. Keep private calendar entries, terminal secrets and the OAuth callback URL outside the recording.

## Scope and limitations

- Local development, one worker and one connected primary calendar. The API binds to loopback. Google OAuth authorizes calendar access. The local event routes have no separate user login.
- Imports cover ordinary timed events and recurring series masters. All-day events, special Google event types, and individual recurring exceptions are outside the implemented scope.
- Synchronization is eventually consistent. A queued local change takes precedence over an incoming change to that row. Per-event failures remain pending. Inspect the worker log if the same UUID repeatedly fails.
- Google account changes require separate local data. The current single-connection design assumes the same account across authorizations.
