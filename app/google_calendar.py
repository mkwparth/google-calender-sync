import os
from datetime import UTC, datetime

from cryptography.fernet import Fernet
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials
from sqlalchemy.orm import Session

from app.database import get_engine
from app.models import GoogleCalendarConnection

# Load the Google OAuth2 credentials from the database. The refresh token is stored encrypted in the database and is decrypted using a symmetric key from the environment variables. 
# This function returns a Credentials object that can be used to authorize requests to the Google Calendar API.  
def load_google_credentials() -> Credentials:
    # Load the encrypted refresh token from the database and decrypt it to create a Credentials object.
    with Session(get_engine()) as db:
        connection = db.get(GoogleCalendarConnection, 1)
        if connection is None:
            raise RuntimeError("Connect your calendar at /auth/google/start first.")

        encrypted_token = connection.encrypted_refresh_token

    cipher = Fernet(os.environ["GOOGLE_TOKEN_ENCRYPTION_KEY"].encode())
    refresh_token = cipher.decrypt(encrypted_token.encode()).decode()
 
    return Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["GOOGLE_CLIENT_ID"],
        client_secret=os.environ["GOOGLE_CLIENT_SECRET"],
    )

# NOT USED: It's for testing the Google Calendar API connection. It fetches the next 5 upcoming events from the user's primary calendar and prints their start times and summaries.
def preview_google_events() -> None:
    credentials = load_google_credentials()
    url = "https://www.googleapis.com/calendar/v3/calendars/primary/events"

    with AuthorizedSession(credentials) as google:
        response = google.get(
            url,
            params={
                "timeMin": datetime.now(UTC).isoformat(),
                "singleEvents": "true",
                "orderBy": "startTime",
                "maxResults": 5,
                "fields": "items(summary,start)",
            },
            timeout=15,
        )
        response.raise_for_status()
        events = response.json().get("items", [])

    print(f"Google Calendar returned {len(events)} event(s) on this page.")
    for event in events:
        start = event["start"]
        when = start.get("dateTime") or start.get("date")
        print(when, "-", event.get("summary", "(untitled)"))


if __name__ == "__main__":
    preview_google_events()