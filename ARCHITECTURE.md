# Google Calendar Sync · Architecture and database design

A FastAPI process serves clients from PostgreSQL. A separate Python worker synchronizes that database with one Google primary calendar. These processes have different completion points: the API returns when a local write commits, and the worker records when Google acknowledges it. A client can therefore read its own edit immediately, even if Google is temporarily unavailable.

## Runtime components

```mermaid
flowchart TD
    Client["Browser or Swagger UI"] -->|Event CRUD| API["FastAPI"]
    Client -->|Consent| Auth["Google OAuth"]
    API -->|Exchange authorization code| Auth
    API -->|Read events and commit local edits| DB[("PostgreSQL")]
    Worker["Sync worker"] -->|Read pending writes and persist imports| DB
    Worker -->|Refresh access token| Auth
    Worker -->|Send edits and poll changes| Calendar["Google Calendar API"]
```

| Component | Owns | Entry point |
|---|---|---|
| FastAPI | Request validation, event CRUD, OAuth start and callback. SQLAlchemy sessions scope database work to each request. | [API routes](app/main.py) · [Pydantic schemas](app/schemas.py) · [OAuth routes](app/google_auth.py) |
| PostgreSQL | Events, queued operations, the encrypted credential and the last committed Google sync cursor. | [ORM models](app/models.py) · [database engine and sessions](app/database.py) |
| Sync worker | Reads pending events, writes them to Google, then imports remote changes. Runs as a separate process using one connected account. | [Worker](app/calendar_sync.py) · [Google credentials](app/google_calendar.py) |
| Alembic | Applies versioned schema changes before Uvicorn starts. A failed migration stops application startup. | [Startup](app/__main__.py) · [migration history](migrations/versions/) |

## What one event does in both directions

Consider “Interview prep” from 6 to 7 PM in Ahmedabad on December 22, repeating daily through December 25.

1. **Create locally.** The caller sends a one-hour event with `time_zone="Asia/Kolkata"` and recurrence `{"frequency":"DAILY","until":"2026-12-25"}`. The API validates the request and builds the recurrence rule. In one transaction it creates the event, obtains a UUID, assigns the UUID's hex form as the Google event ID, and sets `sync_action='create'`. At this point the client receives HTTP 201.
2. **Publish to Google.** The worker locks that row and sends the start, end, zone and rule to Google. A successful acknowledgment clears the pending action. Google displays four one-hour occurrences. The database stores one series row. The end timestamp sets each meeting's duration, while the rule's cutoff sets the last eligible start.
3. **Edit in Google.** The user renames the series and chooses **All events**. On a subsequent poll, the worker matches the Google ID to the existing local row, updates the title, and saves the new cursor. The imported edit leaves `sync_action` empty, so the following push cycle does not send the rename back.
4. **Read by local UUID.** A GET using the original UUID now returns the updated title. Response timestamps can appear in UTC. For this example, 6 PM in Ahmedabad is 12:30 UTC.

For a series first created in Google, the worker preserves Google's event ID and SQLAlchemy assigns a fresh local UUID. All later imports use the Google ID to find the same row.

## Database design

There are **two application tables**. All events belong to the same configured primary calendar, and the worker reads connection ID 1. This association is implicit at application level. The schema defines no foreign key between the two tables. Alembic maintains a separate `alembic_version` table for migration tracking.

### events — one timed event or recurring series per row

| Column | PostgreSQL type | Required | Purpose |
|---|---|---|---|
| id | UUID | Yes, primary key | Stable local identity used in REST URLs. SQLAlchemy generates it on insert. |
| google_event_id | TEXT | Nullable, unique when present | Identity used for Google writes, imports and replay. The schema allows older local rows without a mapping. |
| title | TEXT | Yes | Display name. Maps to Google's `summary`. |
| description | TEXT | No | Event description. |
| starts_at, ends_at | TIMESTAMPTZ | Both | Absolute start and end instants. A database check enforces `ends_at > starts_at`. |
| time_zone | TEXT | Yes | IANA zone such as `Asia/Kolkata`, retained for local scheduling and recurrence. |
| location | TEXT | No | Event location. |
| recurrence | TEXT[] | No | Calendar recurrence lines. The example stores `RRULE:FREQ=DAILY;INTERVAL=1;UNTIL=20261225T182959Z`. |
| sync_action | TEXT | No | Application-managed pending operation. The worker recognizes `create`, `update`, and `delete`. NULL means no queued operation. |

The primary key supports lookup by local UUID. The unique constraint on the Google ID also provides an index for the worker's inbound lookup. The pending action lives on the event row so a single PostgreSQL commit persists both the desired data and the work required to publish it.

### google_calendar_connections — one connected calendar

| Column | PostgreSQL type | Required | Purpose |
|---|---|---|---|
| id | INTEGER | Yes, primary key | The check `id = 1` and the primary key together allow at most one connection. |
| encrypted_refresh_token | TEXT | Yes | Fernet-encrypted Google OAuth refresh token. The worker uses the encryption key from its environment to read it. |
| sync_token | TEXT | No | Opaque bookmark from Google's events list. NULL triggers a full import. The final page supplies the next bookmark. |

The **refresh token** answers “how can I get permission to make the next API call?” The **sync token** answers “which changes have I already imported?” They have separate lifecycles. The OAuth callback saves the encrypted refresh token. The worker advances the sync token when it commits a completed import.

## Delivery, retries and consistency

| Operation | Database behavior | Google behavior |
|---|---|---|
| Create then immediately edit | The pending action stays `create` while the row receives the latest values. | The worker can publish the latest version in one create. |
| Update a mapped event | The API records `update`. The worker clears it after success. | PATCH addresses the existing Google ID. |
| Delete a mapped event | The API records `delete`, returns 204 and hides it from reads. The worker removes the row after handling the remote response. | The worker sends DELETE and treats 404 or 410 as already removed. |
| Replay a create after a crash | The stable ID survives restart with the queued operation. | If the earlier insert succeeded, the worker handles a 409 by patching the same ID. |
| Import a page of changes | The worker matches Google IDs and applies the pages and final cursor within one transaction. | The initial import lists default events with `singleEvents=false` and `showDeleted=true`. Later polls send the saved cursor. |

**Polling and recovery.** The worker pushes first, pulls second, then sleeps 15 seconds. End-to-end delay also includes API latency and any backlog. An individual write failure is logged and leaves its action pending. A failure of the whole cycle increases the delay up to 120 seconds. A 410 on an incremental list clears the expired cursor. The following full import reconciles mapped rows without a pending action against the completed listing.

**Transaction boundary.** PostgreSQL and Google commit separately. A remote write may succeed before its local acknowledgment is saved. Stable IDs make retries of that queued operation target the same event. A second independent client POST generates a new local UUID and represents a new event.

**Concurrency and scope.** The API and worker use row locks when changing a mapped event. The outbound worker holds its lock during the Google request, so an API edit to that row can wait on network latency. The inbound worker skips rows with pending local operations, including incoming cancellations. The intended deployment uses one worker, one account, ordinary timed events and whole-series edits. All-day events, special event types, and per-occurrence edits are outside the implemented scope.

## OAuth and local access

The browser starts consent via `/auth/google/start`. The callback checks the returned state against the signed browser session, uses the stored PKCE verifier in the authorization-code exchange and encrypts the refresh token before saving connection row 1. The worker reconstructs credentials from that row and lets Google's client obtain access tokens as needed. Google OAuth authorizes access to the user's calendar. The local REST routes have no separate user authentication and the documented server binds to loopback.

[Setup, configuration and demo steps](README.md)
