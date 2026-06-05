from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
import firebase_admin
from firebase_admin import auth, firestore
from datetime import datetime, timedelta, timezone
import logging

from ..schemas import ApiResponse

router = APIRouter()
# db = firestore.client() # Removed global init

logger = logging.getLogger("uvicorn")

def get_db():
    return firestore.client()

class ActivityHeartbeat(BaseModel):
    timestamp: str

@router.post("/activity/heartbeat")
async def record_activity(
    activity: ActivityHeartbeat, 
    authorization: str = Header(None)
):
    """
    Updates the user's last_active_at timestamp.
    Logs an access entry if the last log was > 1 hour ago.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid token")
    
    token = authorization.split("Bearer ")[1]
    
    try:
        decoded_token = auth.verify_id_token(token)
        uid = decoded_token['uid']
        
        db = get_db()
        now_utc = datetime.now(timezone.utc)
        
        user_ref = db.collection('users').document(uid)
        user_doc = user_ref.get()
        
        last_log_time = None
        if user_doc.exists:
            user_data = user_doc.to_dict()
            if 'last_log_at' in user_data:
                last_log_time = user_data['last_log_at']

        # Update last_active_at (frequent update)
        update_data = {
            'last_active_at': now_utc,
            'email': decoded_token.get('email', '') # Ensure email is stored
        }
        
        # Check if we should log a new "access" (e.g., session start)
        should_log_access = True
        if last_log_time:
            # If logged within the last hour, don't count as a new "access" for the graph
            if (now_utc - last_log_time).total_seconds() < 3600:
                should_log_access = False
        
        if should_log_access:
            update_data['last_log_at'] = now_utc
            # Add to access_logs collection
            access_log = {
                'uid': uid,
                'timestamp': now_utc,
                'email': decoded_token.get('email')
            }
            db.collection('access_logs').add(access_log)
            logger.info(f"Logged new access for user {uid}")

        user_ref.set(update_data, merge=True)
        
        return ApiResponse(success=True)
        
    except Exception as e:
        logger.error(f"Error recording activity: {e}")
        raise HTTPException(status_code=401, detail="Invalid token or update failed")

@router.get("/health")
async def users_health():
    return ApiResponse(success=True, data={"status": "users-router-active"})

@router.get("")
@router.get("/")
async def list_users(authorization: str = Header(None)):
    if not authorization:
         raise HTTPException(status_code=401, detail="Unauthorized")
    
    try:
        if authorization and authorization.startswith("Bearer "):
             token = authorization.split("Bearer ")[1]
             
             decoded_token = auth.verify_id_token(token)
             if not decoded_token.get('admin'):
                  raise HTTPException(status_code=403, detail="Not an admin")
             
             auth_users = auth.list_users(max_results=100)
             users_list = []
             now_utc = datetime.now(timezone.utc)
             db = get_db()
             users_docs = db.collection('users').stream()
             user_status_map = {doc.id: doc.to_dict() for doc in users_docs}
             
             for user in auth_users.users:
                 status_data = user_status_map.get(user.uid, {})
                 last_active = status_data.get('last_active_at')
                 is_online = False
                 if last_active:
                     time_diff = now_utc - last_active
                     if time_diff.total_seconds() < 300:
                         is_online = True
                 users_list.append({
                     'uid': user.uid,
                     'email': user.email,
                     'photo_url': user.photo_url,
                     'created_at': user.user_metadata.creation_timestamp,
                     'last_sign_in': user.user_metadata.last_sign_in_timestamp,
                     'last_active_at': last_active,
                     'is_online': is_online
                 })
             return ApiResponse(success=True, data={"count": len(users_list), "users": users_list})
             
    except Exception as e:
        logger.error(f"Error fetching users: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/{uid}/stats")
async def get_user_stats(
    uid: str, 
    year: int = None, 
    month: int = None, 
    authorization: str = Header(None)
):
    try:
        # Basic admin check (should be shared dependency)
        decoded_token = auth.verify_id_token(authorization.split("Bearer ")[1])
        if not decoded_token.get('admin'):
             raise HTTPException(status_code=403, detail="Not an admin")

        db = get_db()
        
        # Default to current month/year if not provided
        now = datetime.now(timezone.utc)
        if year is None:
            year = now.year
        if month is None:
            month = now.month

        # Calculate start and end of the month
        start_date = datetime(year, month, 1, tzinfo=timezone.utc)
        
        if month == 12:
            end_date = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
        else:
            end_date = datetime(year, month + 1, 1, tzinfo=timezone.utc)

        # Query access logs for this specific month range
        logs_ref = db.collection('access_logs')\
            .where('uid', '==', uid)\
            .where('timestamp', '>=', start_date)\
            .where('timestamp', '<', end_date)\
            .stream()
            
        daily_counts = {}
        
        # Initialize all days in month with 0 (optional, but good for frontend)
        # We'll just return what we have, frontend can fill gaps if needed, 
        # or we return a map keyed by "YYYY-MM-DD"
        
        for log in logs_ref:
            data = log.to_dict()
            ts = data['timestamp'] 
            # ensure ts is datetime
            day_key = ts.strftime("%Y-%m-%d")
            daily_counts[day_key] = daily_counts.get(day_key, 0) + 1
            
        return ApiResponse(success=True, data={"daily_access": daily_counts, "period": f"{year}-{month:02d}"})

    except Exception as e:
        logger.error(f"Error fetching stats for {uid}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
