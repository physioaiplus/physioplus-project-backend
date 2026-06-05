import os
import datetime
import json
import secrets
from datetime import timedelta, timezone
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from firebase_admin import firestore
from cryptography.fernet import Fernet, InvalidToken

# Google Libraries
from google_auth_oauthlib.flow import Flow
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from google.auth.transport.requests import Request as GoogleRequest
from googleapiclient.errors import HttpError

# Internal
from .auth import get_current_user
from ..services.encryption import EncryptionConfigError, encrypt_token, decrypt_token, get_key
from ..schemas import ApiResponse

router = APIRouter()

# --- Config ---
# In Cloud Run, set these through Secret Manager and --set-secrets.
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "").strip()
# Frontend URL to redirect back to after success
FRONTEND_URL = os.getenv("FRONTEND_URL", "https://physioai-b5805.web.app").strip()
# Backend URL for callback (Must match Google Console)
BACKEND_BASE_URL = os.getenv("BACKEND_BASE_URL", "https://physioplus-backend-85640149506.europe-west1.run.app").strip().rstrip('/') 
REDIRECT_URI = f"{BACKEND_BASE_URL}/api/calendar/callback"
STATE_COLLECTION = "google_calendar_oauth_states"
STATE_PURPOSE = "google_calendar_connect"
STATE_TTL_SECONDS_DEFAULT = 600

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]

# --- Pydantic Models ---
class EventBase(BaseModel):
    summary: str
    description: Optional[str] = None
    location: Optional[str] = None
    start: str # ISO format
    end: str   # ISO format
    timeZone: Optional[str] = "Europe/Rome"

class EventCreate(EventBase):
    pass

class EventUpdate(BaseModel):
    summary: Optional[str] = None
    description: Optional[str] = None
    location: Optional[str] = None
    start: Optional[str] = None
    end: Optional[str] = None

# --- Helpers ---
def get_firestore_db():
    return firestore.client()


def _require_google_oauth_config() -> None:
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        raise HTTPException(
            status_code=500,
            detail="Google OAuth is not configured. Mount GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET as Cloud Run secrets.",
        )


def _get_state_ttl_seconds() -> int:
    raw_ttl = os.getenv("GOOGLE_CALENDAR_STATE_TTL_SECONDS", str(STATE_TTL_SECONDS_DEFAULT)).strip()
    try:
        ttl = int(raw_ttl)
    except ValueError as exc:
        raise RuntimeError("GOOGLE_CALENDAR_STATE_TTL_SECONDS must be an integer") from exc
    if ttl <= 0:
        raise RuntimeError("GOOGLE_CALENDAR_STATE_TTL_SECONDS must be greater than zero")
    return ttl


def _get_state_fernet() -> Fernet:
    return Fernet(get_key())


def _build_calendar_state(user_uid: str) -> str:
    now = datetime.datetime.now(timezone.utc)
    nonce = secrets.token_urlsafe(32)
    payload = {
        "uid": user_uid,
        "nonce": nonce,
        "purpose": STATE_PURPOSE,
        "iat": int(now.timestamp()),
    }
    token = _get_state_fernet().encrypt(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("utf-8")

    db = get_firestore_db()
    db.collection(STATE_COLLECTION).document(nonce).set(
        {
            "uid": user_uid,
            "purpose": STATE_PURPOSE,
            "issued_at": firestore.SERVER_TIMESTAMP,
            "expires_at": now + timedelta(seconds=_get_state_ttl_seconds()),
            "used_at": None,
        }
    )
    return token


def _decode_calendar_state(state_token: str) -> Dict[str, Any]:
    try:
        raw = _get_state_fernet().decrypt(state_token.encode("utf-8"), ttl=_get_state_ttl_seconds())
        payload = json.loads(raw.decode("utf-8"))
    except InvalidToken as exc:
        raise HTTPException(status_code=400, detail="Invalid or expired OAuth state") from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid OAuth state") from exc

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid OAuth state payload")

    uid = payload.get("uid")
    nonce = payload.get("nonce")
    purpose = payload.get("purpose")
    issued_at = payload.get("iat")
    if not isinstance(uid, str) or not uid:
        raise HTTPException(status_code=400, detail="OAuth state missing uid")
    if not isinstance(nonce, str) or not nonce:
        raise HTTPException(status_code=400, detail="OAuth state missing nonce")
    if purpose != STATE_PURPOSE:
        raise HTTPException(status_code=400, detail="OAuth state purpose mismatch")
    if not isinstance(issued_at, int):
        raise HTTPException(status_code=400, detail="OAuth state missing timestamp")

    return payload


def _consume_calendar_state(payload: Dict[str, Any]) -> None:
    db = get_firestore_db()
    doc_ref = db.collection(STATE_COLLECTION).document(payload["nonce"])
    expected_uid = payload["uid"]
    expected_purpose = payload["purpose"]
    expires_at = datetime.datetime.fromtimestamp(payload["iat"], tz=timezone.utc) + timedelta(seconds=_get_state_ttl_seconds())

    @firestore.transactional
    def _mark_used(transaction, ref):
        snapshot = ref.get(transaction=transaction)
        if not snapshot.exists:
            raise HTTPException(status_code=400, detail="OAuth state not found or already used")

        data = snapshot.to_dict() or {}
        if data.get("purpose") != expected_purpose:
            raise HTTPException(status_code=400, detail="OAuth state purpose mismatch")
        if data.get("uid") != expected_uid:
            raise HTTPException(status_code=400, detail="OAuth state user mismatch")

        stored_expires_at = data.get("expires_at")
        if hasattr(stored_expires_at, "tzinfo") and stored_expires_at.tzinfo is None:
            stored_expires_at = stored_expires_at.replace(tzinfo=timezone.utc)
        if stored_expires_at and stored_expires_at <= datetime.datetime.now(timezone.utc):
            raise HTTPException(status_code=400, detail="OAuth state expired")
        if expires_at <= datetime.datetime.now(timezone.utc):
            raise HTTPException(status_code=400, detail="OAuth state expired")
        if data.get("used_at"):
            raise HTTPException(status_code=400, detail="OAuth state already used")

        transaction.update(
            ref,
            {
                "used_at": firestore.SERVER_TIMESTAMP,
            },
        )

    transaction = db.transaction()
    _mark_used(transaction, doc_ref)

def get_flow():
    _require_google_oauth_config()
    # Dynamically create flow from client config
    # In prod, usually loaded from a file, but here we can construct dict
    client_config = {
        "web": {
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    }
    return Flow.from_client_config(
        client_config=client_config,
        scopes=SCOPES,
        redirect_uri=REDIRECT_URI
    )

def credentials_to_dict(credentials):
    return {
        'token': credentials.token,
        'refresh_token': credentials.refresh_token,
        'token_uri': credentials.token_uri,
        'client_id': credentials.client_id,
        'client_secret': credentials.client_secret,
        'scopes': credentials.scopes
    }

def get_user_credentials(user_uid: str) -> Optional[Credentials]:
    db = get_firestore_db()
    doc_ref = db.collection('users').document(user_uid).collection('integrations').document('google_calendar')
    doc = doc_ref.get()
    
    if not doc.exists:
        return None
    
    data = doc.to_dict()
    try:
        access_token = data.get('access_token')
        if not access_token:
            raise HTTPException(status_code=500, detail="Google Calendar credentials are incomplete")
        token = decrypt_token(access_token)
        refresh_token = decrypt_token(data['refresh_token']) if data.get('refresh_token') else None
        
        creds = Credentials(
            token=token,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=GOOGLE_CLIENT_ID,
            client_secret=GOOGLE_CLIENT_SECRET,
            scopes=SCOPES
        )
        return creds
    except EncryptionConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error decrypting tokens for user {user_uid}: {e}")
        raise HTTPException(status_code=500, detail="Google Calendar credentials are unavailable")

# --- Routes ---

@router.get("/status")
async def get_connection_status(current_user: dict = Depends(get_current_user)):
    """Check if user is connected to Google Calendar"""
    try:
        creds = get_user_credentials(current_user['uid'])
    except HTTPException as exc:
        if exc.status_code >= 500:
            return ApiResponse(success=True, data={"connected": False})
        raise
    is_connected = creds is not None and creds.valid
    
    # If invalid but has refresh token, it's virtually connected (will auto-refresh)
    if creds and not creds.valid and creds.refresh_token:
        is_connected = True
        
    return ApiResponse(success=True, data={"connected": is_connected})

@router.post("/connect")
async def connect_google_calendar(current_user: dict = Depends(get_current_user)):
    """Start Authorization Flow"""
    flow = get_flow()

    try:
        state_payload = _build_calendar_state(current_user["uid"])
    except EncryptionConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    print(f"DEBUG: Connecting with Client ID: {GOOGLE_CLIENT_ID[:10]}... (len={len(GOOGLE_CLIENT_ID)})")
    print(f"DEBUG: Redirect URI: {REDIRECT_URI}")
    
    authorization_url, state = flow.authorization_url(
        access_type='offline',
        include_granted_scopes='true',
        state=state_payload,
        prompt='consent' # Always force consent to ensure we get refresh_token
    )
    
    print(f"DEBUG: Generated Auth URL: {authorization_url}")
    return ApiResponse(success=True, data={"url": authorization_url})

@router.get("/callback")
async def google_callback(request: Request):
    """Handle callback from Google"""
    code = request.query_params.get("code")
    state = request.query_params.get("state") # This contains the opaque OAuth state token
    error = request.query_params.get("error")

    if error:
        return RedirectResponse(f"{FRONTEND_URL}/calendar?error={error}")

    if not code or not state:
        return RedirectResponse(f"{FRONTEND_URL}/calendar?error=missing_params")

    try:
        state_payload = _decode_calendar_state(state)
        _consume_calendar_state(state_payload)
        user_uid = state_payload["uid"]
        flow = get_flow()
        flow.fetch_token(code=code)
        creds = flow.credentials
        
        # Save to DB
        db = get_firestore_db()
        doc_ref = db.collection('users').document(user_uid).collection('integrations').document('google_calendar')
        
        data = {
            'access_token': encrypt_token(creds.token),
            'updated_at': firestore.SERVER_TIMESTAMP
        }
        if creds.refresh_token:
            data['refresh_token'] = encrypt_token(creds.refresh_token)
        
        doc_ref.set(data, merge=True)
        try:
            db.collection(STATE_COLLECTION).document(state_payload["nonce"]).delete()
        except Exception:
            pass
        
        return RedirectResponse(f"{FRONTEND_URL}/calendar?status=success")
        
    except EncryptionConfigError as e:
        print(f"Callback Error: {e}")
        return RedirectResponse(f"{FRONTEND_URL}/calendar?error=server_misconfigured")
    except Exception as e:
        print(f"Callback Error: {e}")
        return RedirectResponse(f"{FRONTEND_URL}/calendar?error=auth_failed")

@router.post("/disconnect")
async def disconnect_google(current_user: dict = Depends(get_current_user)):
    """Revoke tokens and delete from DB"""
    # 1. Revoke (Optional but good practice) - skipped for brevity, just deleting local
    
    # 2. Delete from DB
    db = get_firestore_db()
    ref = db.collection('users').document(current_user['uid']).collection('integrations').document('google_calendar')
    ref.delete()
    
    return ApiResponse(success=True, data={"success": True})

# --- Event Operations ---

@router.get("/events")
async def list_events(
    timeMin: Optional[str] = None, 
    timeMax: Optional[str] = None,
    q: Optional[str] = None,
    current_user: dict = Depends(get_current_user)
):
    creds = get_user_credentials(current_user['uid'])
    if not creds:
        print(f"DEBUG: No credentials found for user {current_user['uid']}")
        raise HTTPException(status_code=400, detail="Google Calendar not connected")
    
    print(f"DEBUG: Creds found. Valid={creds.valid}, Expired={creds.expired}, RefreshToken={'YES' if creds.refresh_token else 'NO'}")

    try:
        # Auto-refresh if needed
        if not creds.valid and creds.refresh_token and creds.expired:
            print("DEBUG: Token expired. Attempting refresh...")
            # Force refresh with client secrets
            creds.token_uri = "https://oauth2.googleapis.com/token"
            creds.client_id = GOOGLE_CLIENT_ID
            creds.client_secret = GOOGLE_CLIENT_SECRET
            try:
                creds.refresh(GoogleRequest())
                print("DEBUG: Refresh successful.")
            except Exception as refresh_err:
                print(f"DEBUG: Refresh FAILED: {refresh_err}")
                # We let it continue to fail downstream or raise here
                
        service = build('calendar', 'v3', credentials=creds)
        
        # Defaults
        if not timeMin:
            timeMin = datetime.datetime.utcnow().isoformat() + 'Z' # 'Z' indicates UTC time
        
        events_result = service.events().list(
            calendarId='primary', 
            timeMin=timeMin,
            timeMax=timeMax,
            maxResults=50, 
            singleEvents=True,
            orderBy='startTime',
            q=q
        ).execute()
        
        return ApiResponse(success=True, data={"events": events_result.get('items', [])})
        
    except HttpError as e:
        print(f"DEBUG: Google API HttpError: {e}")
        status_code = e.resp.status if hasattr(e, 'resp') else 500
        if status_code in [401, 403]:
             # Simple signal to frontend that token is bad
             raise HTTPException(status_code=401, detail="Token expired or revoked")
        raise HTTPException(status_code=status_code, detail=f"Google API Error: {e}")
    except Exception as e:
        print(f"DEBUG: General Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/events")
async def create_event(event: EventCreate, current_user: dict = Depends(get_current_user)):
    creds = get_user_credentials(current_user['uid'])
    if not creds:
        raise HTTPException(status_code=400, detail="Not connected")
        
    try:
        # Auto-refresh if needed (Manual override due to missing secrets in creds obj)
        if not creds.valid and creds.refresh_token and creds.expired:
            creds.token_uri = "https://oauth2.googleapis.com/token"
            creds.client_id = GOOGLE_CLIENT_ID
            creds.client_secret = GOOGLE_CLIENT_SECRET
            creds.refresh(GoogleRequest())
        service = build('calendar', 'v3', credentials=creds)
        
        body = {
            'summary': event.summary,
            'description': event.description,
            'location': event.location,
            'start': {
                'dateTime': event.start,
                'timeZone': event.timeZone,
            },
            'end': {
                'dateTime': event.end,
                'timeZone': event.timeZone,
            },
        }
        
        created_event = service.events().insert(calendarId='primary', body=body).execute()
        return ApiResponse(success=True, data=created_event)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/events/{event_id}")
async def delete_event(event_id: str, current_user: dict = Depends(get_current_user)):
    creds = get_user_credentials(current_user['uid'])
    if not creds:
        raise HTTPException(status_code=400, detail="Not connected")

    try:
        # Auto-refresh if needed
        if not creds.valid and creds.refresh_token and creds.expired:
            creds.token_uri = "https://oauth2.googleapis.com/token"
            creds.client_id = GOOGLE_CLIENT_ID
            creds.client_secret = GOOGLE_CLIENT_SECRET
            creds.refresh(GoogleRequest())
        service = build('calendar', 'v3', credentials=creds)
        service.events().delete(calendarId='primary', eventId=event_id).execute()
        return ApiResponse(success=True, data={"success": True})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.put("/events/{event_id}")
async def update_event(event_id: str, event: EventUpdate, current_user: dict = Depends(get_current_user)):
    creds = get_user_credentials(current_user['uid'])
    if not creds:
        raise HTTPException(status_code=400, detail="Not connected")
        
    try:
        # Auto-refresh if needed
        if not creds.valid and creds.refresh_token and creds.expired:
            creds.token_uri = "https://oauth2.googleapis.com/token"
            creds.client_id = GOOGLE_CLIENT_ID
            creds.client_secret = GOOGLE_CLIENT_SECRET
            creds.refresh(GoogleRequest())
        service = build('calendar', 'v3', credentials=creds)
        
        # First retrieve existing event to preserve fields not being updated
        # (Though PATCH semantics might be better, PUT usually replaces or merges in Google API if body is partial?)
        # Google API 'update' replaces the resource. 'patch' updates supports partial. 
        # We will use patch for safety if we only send partial data, or update if we send full.
        # Let's use patch method of Google API which maps better to our partial Pydantic model
        
        body = {}
        if event.summary is not None:
            body['summary'] = event.summary
        if event.description is not None:
            body['description'] = event.description
        if event.location is not None:
            body['location'] = event.location
            
        if event.start:
            body['start'] = {'dateTime': event.start}
            # Add timeZone if we want to support changing it, tricky with just ISO string
            # For now assume same timezone or contained in ISO string
            
        if event.end:
            body['end'] = {'dateTime': event.end}

        updated_event = service.events().patch(calendarId='primary', eventId=event_id, body=body).execute()
        return ApiResponse(success=True, data=updated_event)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
