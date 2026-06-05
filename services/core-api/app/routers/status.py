import os

from fastapi import APIRouter

from ..schemas import ApiResponse
from ..services.camera import camera


router = APIRouter()


def _configured_worker_url(env_name: str) -> str | None:
    value = os.getenv(env_name, "").strip()
    if not value:
        return None
    return value.rstrip("/")


def _pose_status() -> dict:
    worker_url = _configured_worker_url("MEDIAPIPE_WORKER_URL")
    if worker_url:
        return {
            "available": True,
            "error": None,
            "mode": "worker",
            "url": worker_url,
        }

    status = {"available": False, "error": None, "mode": "local", "url": None}
    try:
        from ..services.pose import global_pose_estimator

        if global_pose_estimator and getattr(global_pose_estimator, "_landmarker", None):
            status["available"] = True
        else:
            status["error"] = (
                getattr(global_pose_estimator, "init_error", None)
                if global_pose_estimator
                else "Global instance is None"
            ) or "Local pose estimator not initialized"
    except Exception as e:
        status["error"] = str(e)
    return status


def _smpl_status() -> dict:
    worker_url = _configured_worker_url("SMPL_WORKER_URL")
    if worker_url:
        return {
            "available": True,
            "error": None,
            "mode": "worker",
            "url": worker_url,
            "model_dir": None,
        }

    status = {"available": False, "error": None, "mode": "local", "url": None, "model_dir": None}
    try:
        from ..services.smpl import smpl_fitter

        status["available"] = bool(getattr(smpl_fitter, "available", False))
        status["model_dir"] = getattr(smpl_fitter, "model_dir", None)
        if not status["available"]:
            status["error"] = getattr(smpl_fitter, "init_error", None) or "Local SMPL fitter not initialized"
    except Exception as e:
        status["error"] = str(e)
        status["model_dir"] = os.getenv("SMPL_MODEL_DIR")
    return status


def _movenet_status() -> dict:
    worker_url = _configured_worker_url("MOVENET_WORKER_URL")
    if worker_url:
        return {
            "available": True,
            "error": None,
            "mode": "worker",
            "url": worker_url,
        }

    return {
        "available": False,
        "error": "MoveNet worker URL not configured",
        "mode": "worker",
        "url": None,
    }


@router.get("/api/status")
def backend_status() -> ApiResponse:
    pose_status = _pose_status()
    smpl_status = _smpl_status()
    movenet_status = _movenet_status()

    data = {
        "version": "0.1.0",
        "pose": pose_status,
        "smpl": smpl_status,
        "movenet": movenet_status,
        "pose_available": pose_status["available"],
        "smpl_available": smpl_status["available"],
        "smpl_model_dir": smpl_status["model_dir"],
        "camera": camera.status(),
        "ws_endpoints": {
            "pose_stream": "/ws/pose-stream/{visit_id}",
        },
    }
    return ApiResponse(success=True, data=data)
