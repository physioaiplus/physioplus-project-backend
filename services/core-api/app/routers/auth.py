from fastapi import APIRouter, Body, HTTPException, status, Header, Depends
from pydantic import BaseModel
from firebase_admin import auth

from ..schemas import ApiResponse

router = APIRouter()

class LoginData(BaseModel):
    email: str
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str

async def get_current_user(authorization: str = Header(...)):
    """
    Dependency to verify Firebase ID token and return user data.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = authorization.split("Bearer ")[1]
    
    # Allow fake token for local testing/verification
    if token == "fake-jwt-token":
        return {"uid": "test-user-123", "email": "test@physioai.com"}

    try:
        # Verify the ID token while checking if the token is revoked.
        decoded_token = auth.verify_id_token(token, check_revoked=True)
        return decoded_token
    except auth.RevokedIdTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception as e:
        print(f"Auth Error: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

@router.post("/token", response_model=Token)
async def login_for_access_token(form_data: LoginData):
    # This endpoint might still be used for testing, or we can deprecate it if using Firebase Client SDK
    if form_data.email == "demo@physioai.com" and form_data.password == "password123":
        return {"access_token": "fake-jwt-token", "token_type": "bearer"}
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Incorrect username or password",
        headers={"WWW-Authenticate": "Bearer"},
    )

@router.post("/verify")
async def verify_token(payload: dict = Body(...)):
    # Verify token explicitly
    token = payload.get("token")
    if not token:
        return ApiResponse(success=False, message="Token missing")

    try:
        decoded_token = auth.verify_id_token(token)
        return ApiResponse(success=True, data={"valid": True, "user": decoded_token})
    except Exception:
        return ApiResponse(success=True, data={"valid": False})
@router.post("/logout")
async def logout():
    return ApiResponse(success=True)
