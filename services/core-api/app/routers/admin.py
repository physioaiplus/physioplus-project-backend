from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
import os
import firebase_admin
from firebase_admin import auth

router = APIRouter()

class MakeAdminRequest(BaseModel):
    email: str
    secret: str

@router.post("/make-admin")
async def make_admin(request: MakeAdminRequest):
    """
    Promotes a user to Admin (sets custom claim 'admin': true).
    Requires ADMIN_SECRET environment variable to match the provided secret.
    """
    admin_secret = os.getenv("ADMIN_SECRET")
    
    if not admin_secret:
        raise HTTPException(status_code=500, detail="Server misconfiguration: ADMIN_SECRET not set")
    
    if request.secret != admin_secret:
        raise HTTPException(status_code=403, detail="Invalid secret")

    try:
        # Find user by email
        user = auth.get_user_by_email(request.email)
        
        # Set custom claims
        current_claims = user.custom_claims or {}
        current_claims['admin'] = True
        auth.set_custom_user_claims(user.uid, current_claims)
        
        return {
            "success": True, 
            "message": f"User {request.email} promoted to ADMIN.",
            "uid": user.uid
        }
        
    except firebase_admin.auth.UserNotFoundError:
        raise HTTPException(status_code=404, detail="User not found")
    except Exception as e:
        print(f"Error making admin: {e}")
        raise HTTPException(status_code=500, detail=str(e))
