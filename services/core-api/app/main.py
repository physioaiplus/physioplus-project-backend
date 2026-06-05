import os

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .routers.auth import router as auth_router
from .routers.camera import router as camera_router
from .routers.debug import router as debug_router
from .routers.patients import router as patients_router
from .routers.results import router as results_router
from .routers.status import router as status_router
from .routers.visits import router as visits_router
from .routers.ws import router as ws_router

import firebase_admin
from firebase_admin import credentials

load_dotenv()


DEFAULT_ALLOWED_ORIGINS = [
    "https://physioai-b5805.web.app",
    "https://physioai-b5805.firebaseapp.com",
    "https://physioai-staging.web.app",
    "https://physioai-staging.firebaseapp.com",
]


def build_allowed_origins() -> list[str]:
    origins = set(DEFAULT_ALLOWED_ORIGINS)

    frontend_url = os.getenv("FRONTEND_URL", "").strip().rstrip("/")
    if frontend_url:
        origins.add(frontend_url)
        if frontend_url.endswith(".web.app"):
            origins.add(frontend_url.replace(".web.app", ".firebaseapp.com"))
        elif frontend_url.endswith(".firebaseapp.com"):
            origins.add(frontend_url.replace(".firebaseapp.com", ".web.app"))

    extra_origins = os.getenv("CORS_ALLOW_ORIGINS", "")
    for raw_origin in extra_origins.split(","):
        origin = raw_origin.strip().rstrip("/")
        if origin:
            origins.add(origin)

    return sorted(origins)


def create_app() -> FastAPI:
    if not firebase_admin._apps:
        try:
            cred = credentials.ApplicationDefault()
            firebase_admin.initialize_app(cred)
            print("Firebase Admin initialized with ApplicationDefault credentials")
        except Exception as e:
            print(f"Warning: Could not initialize Firebase Admin: {e}")

    app = FastAPI(title="PhysioPlus Backend", version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=build_allowed_origins(),
        allow_origin_regex=r"^http://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def log_requests(request, call_next):
        import logging

        logger = logging.getLogger("uvicorn")
        logger.info(f"Request: {request.method} {request.url}")
        try:
            response = await call_next(request)
            logger.info(f"Response status: {response.status_code}")
            return response
        except Exception as e:
            logger.error(f"Request failed: {str(e)}")
            raise

    app.include_router(camera_router, prefix="/api/camera", tags=["camera"])
    app.include_router(visits_router, prefix="/api/visits", tags=["visits"])
    app.include_router(ws_router, tags=["ws"])
    app.include_router(results_router, tags=["results"])
    app.include_router(status_router, tags=["status"])
    app.include_router(auth_router, prefix="/api/auth", tags=["auth"])
    app.include_router(patients_router, prefix="/api/patients", tags=["patients"])
    app.include_router(debug_router, prefix="/api/debug", tags=["debug"])

    from .routers.admin import router as admin_router

    app.include_router(admin_router, prefix="/api/admin", tags=["admin"])

    @app.get("/api/debug/deployment_check")
    def deployment_check():
        return {"version": "1.0.2", "feature": "cors-hosting-fix"}

    from .routers.analysis import router as analysis_router

    app.include_router(analysis_router, prefix="/api/analysis", tags=["analysis"])

    from .routers.users import router as users_router

    app.include_router(users_router, prefix="/api/users", tags=["users"])

    from .routers.calendar import router as calendar_router

    app.include_router(calendar_router, prefix="/api/calendar", tags=["calendar"])

    return app


app = create_app()
