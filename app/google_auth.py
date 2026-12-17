import os

from fastapi import APIRouter, Request, HTTPException, Depends
from fastapi.responses import RedirectResponse
from google_auth_oauthlib.flow import Flow
from secrets import compare_digest

from oauthlib.oauth2 import InvalidGrantError, OAuth2Error
from requests.exceptions import RequestException

from cryptography.fernet import Fernet
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database import get_session
from app.models import GoogleCalendarConnection

router = APIRouter(prefix="/auth/google", tags=["Google Calendar"])

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events.owned"


def build_google_flow() -> Flow:
    client_config = {
        "web": {
            "client_id": os.environ["GOOGLE_CLIENT_ID"],
            "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    }

    return Flow.from_client_config(
        client_config,
        scopes=[CALENDAR_SCOPE],
        redirect_uri=os.environ["GOOGLE_REDIRECT_URI"],
        autogenerate_code_verifier=True,
    )

# Start the OAuth flow by redirecting the user to Google's authorization page. The state and code verifier are stored in the session for later verification during the callback.
@router.get("/start")
def start_google_auth(request: Request):
    flow = build_google_flow()
    authorization_url, state = flow.authorization_url(
        access_type="offline",
        prompt="consent",
    )

    request.session["google_oauth_state"] = state
    request.session["google_code_verifier"] = flow.code_verifier

    return RedirectResponse(authorization_url, status_code=302)

# Handle the OAuth callback from Google. 
# This endpoint verifies the state and code verifier, exchanges the authorization code for a refresh token, encrypts it, and stores it in the database. 
# If any step fails, an appropriate HTTP error is raised.
@router.get("/callback")
def google_auth_callback(
    request: Request,
    state: str | None = None,
    code: str | None = None,
    error: str | None = None,
    session: Session = Depends(get_session),
):
    # Check that this browser started the OAuth flow.
    expected_state = request.session.get("google_oauth_state")
    if not state or not expected_state or not compare_digest(
        state.encode(), expected_state.encode()
    ):
        raise HTTPException(
            status_code=400,
            detail="OAuth session expired or state did not match. Start again.",
        )

    request.session.pop("google_oauth_state")
    verifier = request.session.pop("google_code_verifier", None)

    if error == "access_denied":
        raise HTTPException(
            status_code=403,
            detail="Calendar permission was declined.",
        )
    if error or not code or not verifier:
        raise HTTPException(
            status_code=400,
            detail="Incomplete OAuth response. Start again.",
        )

    # Exchange Google's temporary code for credentials.
    flow = build_google_flow()
    print("flow", flow)
    
    try:
        print("Fetched token:", flow.fetch_token(code=code, code_verifier=verifier, timeout=10))
    except InvalidGrantError:
        raise HTTPException(
            status_code=400,
            detail="Google rejected the authorization code. Start again.",
        ) from None
    except (OAuth2Error, RequestException):
        raise HTTPException(
            status_code=502,
            detail="The token exchange with Google failed.",
        ) from None

    # Encrypt the refresh token before saving it to PostgreSQL.
    refresh_token = flow.credentials.refresh_token
    if not refresh_token:
        raise HTTPException(
            status_code=409,
            detail="Google did not return a refresh token. Start consent again.",
        )

    cipher = Fernet(os.environ["GOOGLE_TOKEN_ENCRYPTION_KEY"].encode())
    encrypted_token = cipher.encrypt(refresh_token.encode()).decode()

    statement = insert(GoogleCalendarConnection).values(
        id=1,
        encrypted_refresh_token=encrypted_token,
    )
    statement = statement.on_conflict_do_update(
        index_elements=[GoogleCalendarConnection.id],
        set_={"encrypted_refresh_token": encrypted_token},
    )

    with session.begin():
        session.execute(statement)

    return {"connection_saved": True}