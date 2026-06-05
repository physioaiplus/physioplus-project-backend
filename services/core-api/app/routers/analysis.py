import json
import math
import os
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from firebase_admin import firestore
from pydantic import BaseModel

from ..schemas import ApiResponse
from ..services.events import publish_job
from ..services.storage import RESULTS_BUCKET_NAME, delete_gs_uri, upload_file
from .auth import get_current_user

router = APIRouter()

CANONICAL_CAMERA_VIEWS = ("front", "left", "right")
ALLOWED_ASSET_BASENAMES = {
    "anny_mesh.obj",
    "anny_result.json",
    "smpl_mesh.obj",
    "smpl_result.json",
    "mediapipe_result.json",
    "movenet_result.json",
}


def _clean_for_firestore(value: Any, inside_array: bool = False) -> Any:
    if isinstance(value, dict):
        return {str(key): _clean_for_firestore(item, False) for key, item in value.items()}

    if isinstance(value, (list, tuple)):
        cleaned = [_clean_for_firestore(item, True) for item in value]
        if inside_array:
            return {str(index): item for index, item in enumerate(cleaned)}
        return cleaned

    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value

    if isinstance(value, int):
        return value

    if isinstance(value, float):
        return value if math.isfinite(value) else None

    return str(value)


class ScanStatusResponse(BaseModel):
    scan_id: str
    status: str
    steps: Dict[str, str]


def _safe_view(raw_view: Optional[str], fallback: str) -> str:
    if not raw_view:
        return fallback
    value = str(raw_view).strip().lower().replace(" ", "_")
    if not value:
        return fallback
    return value


def _parse_camera_manifest(camera_manifest: Optional[str]) -> List[Dict[str, Any]]:
    if not camera_manifest:
        return []
    try:
        parsed = json.loads(camera_manifest)
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict)]
    except Exception:
        pass
    return []


def _parse_json_object(raw_value: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw_value:
        return None
    try:
        parsed = json.loads(raw_value)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    return None


def _parse_subject_profile(subject_profile: Optional[str]) -> Optional[Dict[str, Any]]:
    parsed = _parse_json_object(subject_profile)
    if not parsed:
        return None

    normalized: Dict[str, Any] = {}
    for key in ("patientId", "fullName", "sex", "analysisType", "visitId"):
        value = parsed.get(key)
        if isinstance(value, str) and value.strip():
            normalized[key] = value.strip()

    for key in ("heightCm", "weightKg"):
        raw_value = parsed.get(key)
        try:
            numeric_value = float(raw_value)
        except (TypeError, ValueError):
            continue
        if numeric_value > 0:
            normalized[key] = numeric_value

    return normalized or None


def _parse_camera_calibration(camera_calibration: Optional[str]) -> Optional[Dict[str, Any]]:
    parsed = _parse_json_object(camera_calibration)
    if not parsed:
        return None

    views = parsed.get("views")
    if isinstance(views, list):
        parsed["views"] = [view for view in views if isinstance(view, dict)]
    else:
        parsed["views"] = []

    profile_status = parsed.get("profileStatus")
    if not isinstance(profile_status, str) or not profile_status.strip():
        calibrated_count = sum(1 for view in parsed["views"] if bool(view.get("isCalibrated")))
        if calibrated_count == len(parsed["views"]) and parsed["views"]:
            profile_status = "calibrated"
        elif calibrated_count > 0:
            profile_status = "partial"
        elif parsed["views"]:
            profile_status = "uncalibrated"
        else:
            profile_status = "missing"
        parsed["profileStatus"] = profile_status

    return parsed


def _ordered_views(camera_inputs: Dict[str, str]) -> List[str]:
    ordered = [view for view in CANONICAL_CAMERA_VIEWS if view in camera_inputs]
    ordered.extend([view for view in camera_inputs.keys() if view not in ordered])
    return ordered


@router.post("/pose/analyze", response_model=ApiResponse[ScanStatusResponse])
async def analyze_pose(
    file: Optional[UploadFile] = File(default=None),
    files: List[UploadFile] = File(default=[]),
    camera_manifest: Optional[str] = Form(default=None),
    camera_calibration: Optional[str] = Form(default=None),
    subject_profile: Optional[str] = Form(default=None),
    sync_group_id: Optional[str] = Form(default=None),
    capture_started_at_ms: Optional[int] = Form(default=None),
    capture_stopped_at_ms: Optional[int] = Form(default=None),
    scan_key: Optional[str] = Form(default=None),
    scan_label: Optional[str] = Form(default=None),
    scan_category: Optional[str] = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    import logging

    logger = logging.getLogger("uvicorn")

    incoming_files: List[UploadFile] = files if files else ([file] if file is not None else [])
    if not incoming_files:
        return ApiResponse(success=False, message="No input video provided")

    scan_id = str(uuid.uuid4())
    logger.info("Starting async multi-view analysis for scan_id=%s", scan_id)

    camera_inputs: Dict[str, str] = {}
    sync_views: Dict[str, Dict[str, Any]] = {}
    doc_ref = None
    published_any_job = False

    try:
        manifest_entries = _parse_camera_manifest(camera_manifest)
        calibration_payload = _parse_camera_calibration(camera_calibration)
        subject_payload = _parse_subject_profile(subject_profile)

        for index, upload in enumerate(incoming_files):
            manifest_item = manifest_entries[index] if index < len(manifest_entries) else {}
            fallback_view = (
                CANONICAL_CAMERA_VIEWS[index]
                if index < len(CANONICAL_CAMERA_VIEWS)
                else f"cam_{index + 1}"
            )
            base_view = _safe_view(manifest_item.get("view"), fallback_view)
            view = base_view
            suffix = 2
            while view in camera_inputs:
                view = f"{base_view}_{suffix}"
                suffix += 1

            destination = f"scans/{scan_id}/inputs/{view}.webm"
            gs_uri = upload_file(
                upload.file,
                destination,
                content_type=upload.content_type or "video/webm",
            )
            camera_inputs[view] = gs_uri
            sync_views[view] = {
                "device_id": manifest_item.get("deviceId"),
                "label": manifest_item.get("label"),
                "started_at_ms": manifest_item.get("startedAtMs"),
                "stopped_at_ms": manifest_item.get("stoppedAtMs"),
                "upload_filename": upload.filename,
            }

        ordered_views = _ordered_views(camera_inputs)
        primary_view = "front" if "front" in camera_inputs else ordered_views[0]
        default_worker_state = {view: "PENDING" for view in ordered_views}
        logger.info(
            "Prepared scan %s camera inputs | expected_views=%s | primary_view=%s | uploaded_files=%s",
            scan_id,
            ordered_views,
            primary_view,
            [upload.filename for upload in incoming_files],
        )

        db = firestore.client()
        doc_ref = db.collection("scans").document(scan_id)

        initial_state = {
            "id": scan_id,
            "user_id": current_user.get("uid"),
            "status": "PROCESSING",
            "created_at": firestore.SERVER_TIMESTAMP,
            "camera_setup": {
                "expected_views": ordered_views,
                "primary_view": primary_view,
                "sync_group_id": sync_group_id or scan_id,
                "capture_started_at_ms": capture_started_at_ms,
                "capture_stopped_at_ms": capture_stopped_at_ms,
                "calibration": calibration_payload or {"profileStatus": "missing", "views": []},
            },
            "scan_context": {
                "key": scan_key or sync_group_id or scan_id,
                "label": scan_label or scan_key or "Scan",
                "category": scan_category or "generic",
            },
            "subject_profile": subject_payload or {},
            "sync": {"views": sync_views},
            "steps": {
                "mediapipe": "PENDING",
                "movenet": "PENDING",
                "smpl": "PENDING",
            },
            "workers": {
                "expected_views": ordered_views,
                "mediapipe": dict(default_worker_state),
                "movenet": dict(default_worker_state),
                "smpl_triggered": False,
            },
            "results": {"views": {}},
        }
        initial_state = _clean_for_firestore(initial_state)
        doc_ref.set(initial_state)

        for view in ordered_views:
            payload = {
                "scan_id": scan_id,
                "view": view,
                "input_uri": camera_inputs[view],
                "camera_setup": {
                    "expected_views": ordered_views,
                    "primary_view": primary_view,
                    "calibration": initial_state["camera_setup"]["calibration"],
                },
                "scan_context": initial_state["scan_context"],
                "subject_profile": initial_state["subject_profile"],
                "sync": sync_views.get(view, {}),
            }
            logger.info("Publishing pose jobs for scan_id=%s view=%s input_uri=%s", scan_id, view, camera_inputs[view])
            if not publish_job(scan_id, "mediapipe", payload, attributes={"view": view}):
                raise RuntimeError(f"Failed to publish MediaPipe job for view '{view}'")
            published_any_job = True
            if not publish_job(scan_id, "movenet", payload, attributes={"view": view}):
                raise RuntimeError(f"Failed to publish MoveNet job for view '{view}'")
            published_any_job = True

        return ApiResponse(
            success=True,
            data=ScanStatusResponse(
                scan_id=scan_id,
                status="PROCESSING",
                steps=initial_state["steps"],
            ),
        )

    except Exception as e:
        import traceback

        if not published_any_job:
            for uri in camera_inputs.values():
                delete_gs_uri(uri)

        if doc_ref is not None:
            try:
                doc_ref.set(
                    {
                        "status": "FAILED",
                        "failed_at": firestore.SERVER_TIMESTAMP,
                        "error": str(e),
                    },
                    merge=True,
                )
            except Exception as status_error:
                logger.warning("Failed to persist scan failure status for %s: %s", scan_id, status_error)

        error_msg = f"Error in analyze_pose: {str(e)}\\n{traceback.format_exc()}"
        logger.error(error_msg)
        return ApiResponse(success=False, message=str(e))


@router.get("/scans/{scan_id}", response_model=ApiResponse[Dict[str, Any]])
async def get_scan_status(scan_id: str):
    try:
        db = firestore.client()
        doc = db.collection("scans").document(scan_id).get()
        if not doc.exists:
            return ApiResponse(success=False, message="Scan not found")

        data = doc.to_dict()
        if data.get("created_at"):
            data["created_at"] = str(data["created_at"])

        return ApiResponse(success=True, data=data)
    except Exception as e:
        return ApiResponse(success=False, message=str(e))


@router.post("/smpl/reconstruct")
async def reconstruct_smpl_trigger(request: Dict[str, Any] = Body(...)):
    return ApiResponse(success=False, message="Please use the async scan pipeline.")


@router.get("/scans/{scan_id}/asset/{asset_path:path}")
async def get_scan_asset(scan_id: str, asset_path: str, current_user: dict = Depends(get_current_user)):
    from fastapi.responses import Response
    from google.cloud import storage as gcs
    import logging

    logger = logging.getLogger("uvicorn")

    asset_basename = os.path.basename(asset_path)
    if asset_basename not in ALLOWED_ASSET_BASENAMES:
        raise HTTPException(status_code=400, detail=f"Asset '{asset_basename}' not allowed")

    try:
        db = firestore.client()
        doc = db.collection("scans").document(scan_id).get()
        if not doc.exists:
            raise HTTPException(status_code=404, detail="Scan not found")

        bucket_name = RESULTS_BUCKET_NAME
        blob_path = f"scans/{scan_id}/{asset_path}"
        logger.info("Fetching asset: gs://%s/%s", bucket_name, blob_path)

        client = gcs.Client()
        bucket = client.bucket(bucket_name)
        blob = bucket.blob(blob_path)

        if not blob.exists():
            raise HTTPException(status_code=404, detail=f"Asset '{asset_path}' not found for scan {scan_id}")

        content = blob.download_as_bytes()
        content_type = "application/octet-stream"
        if asset_basename.endswith(".obj"):
            content_type = "text/plain"
        elif asset_basename.endswith(".json"):
            content_type = "application/json"

        return Response(content=content, media_type=content_type)

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error fetching asset: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
