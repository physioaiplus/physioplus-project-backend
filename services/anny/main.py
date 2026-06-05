import base64
import json
import logging
import math
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import firebase_admin
from firebase_admin import firestore
from flask import Flask, request
from google.cloud import storage

from app.anny import anny_fitter

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("anny-service")

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT", "physio-project")
DEFAULT_BUCKET_NAME = os.getenv("GCS_BUCKET_NAME", "physioplus-assets")
RESULTS_BUCKET_NAME = os.getenv("GCS_RESULTS_BUCKET_NAME", DEFAULT_BUCKET_NAME)

storage_client = storage.Client()
results_bucket = storage_client.bucket(RESULTS_BUCKET_NAME)

if not firebase_admin._apps:
    firebase_admin.initialize_app()
db = firestore.client()

app = Flask(__name__)


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


if _env_bool("ANNY_PRELOAD_MODEL", False):
    started_at = time.perf_counter()
    preload_error = anny_fitter.warmup()
    elapsed = time.perf_counter() - started_at
    if preload_error:
        logger.warning("Anny native model preload failed after %.2fs: %s", elapsed, preload_error)
    else:
        logger.info("Anny native model preloaded in %.2fs", elapsed)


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
    if hasattr(value, "item"):
        try:
            return _clean_for_firestore(value.item(), inside_array)
        except Exception:
            return str(value)
    return str(value)


@app.route("/")
def health_check():
    return "OK", 200


def _extract_data(envelope: Dict[str, Any]) -> Dict[str, Any]:
    message = envelope.get("message", {})
    raw_data = message.get("data")
    if isinstance(raw_data, str):
        try:
            decoded = base64.b64decode(raw_data).decode("utf-8")
            payload = json.loads(decoded)
            return payload if isinstance(payload, dict) else {}
        except Exception as exc:
            logger.warning("Invalid Pub/Sub JSON payload ignored: %s", exc)
            return {}
    return {}


def _parse_gs_uri(uri: str) -> Optional[Tuple[str, str]]:
    if not isinstance(uri, str) or not uri.startswith("gs://"):
        return None
    remainder = uri[5:]
    if "/" not in remainder:
        return None
    bucket_name, blob_name = remainder.split("/", 1)
    return (bucket_name, blob_name) if bucket_name and blob_name else None


def _load_json(uri: str) -> Optional[Dict[str, Any]]:
    parsed = _parse_gs_uri(uri)
    if parsed:
        bucket_name, blob_name = parsed
        blob = storage_client.bucket(bucket_name).blob(blob_name)
    else:
        blob = results_bucket.blob(uri)
    if not blob.exists():
        return None
    payload = json.loads(blob.download_as_text())
    return payload if isinstance(payload, dict) else None


def _pick_primary_mediapipe_uri(data: Dict[str, Any], scan_data: Dict[str, Any], default_view: str) -> Tuple[Optional[str], str]:
    primary_view = str(data.get("primary_view") or default_view or "front").lower()
    mediapipe_uris = data.get("mediapipe_uris")
    if isinstance(mediapipe_uris, dict):
        uri = mediapipe_uris.get(primary_view)
        if isinstance(uri, str) and uri:
            return uri, primary_view
        for fallback_view in ("front", "left", "right"):
            uri = mediapipe_uris.get(fallback_view)
            if isinstance(uri, str) and uri:
                return uri, fallback_view

    payload_uri = data.get("mediapipe_uri")
    if isinstance(payload_uri, str) and payload_uri:
        return payload_uri, primary_view

    views = (scan_data.get("results", {}) or {}).get("views", {}) if isinstance(scan_data, dict) else {}
    if isinstance(views, dict):
        for view in (primary_view, "front", "left", "right"):
            view_data = views.get(view)
            if isinstance(view_data, dict) and isinstance(view_data.get("mediapipe_uri"), str):
                return view_data["mediapipe_uri"], view
    return None, primary_view


def _collect_mediapipe_uris(data: Dict[str, Any], scan_data: Dict[str, Any], source_view: str, source_uri: str) -> Dict[str, str]:
    uri_map: Dict[str, str] = {}
    payload_map = data.get("mediapipe_uris")
    if isinstance(payload_map, dict):
        for view, uri in payload_map.items():
            if isinstance(uri, str) and uri:
                uri_map[str(view)] = uri
    if not uri_map:
        views = (scan_data.get("results", {}) or {}).get("views", {}) if isinstance(scan_data, dict) else {}
        if isinstance(views, dict):
            for view, view_data in views.items():
                if isinstance(view_data, dict) and isinstance(view_data.get("mediapipe_uri"), str):
                    uri_map[str(view)] = view_data["mediapipe_uri"]
    if source_uri and source_view not in uri_map:
        uri_map[source_view] = source_uri
    return uri_map


def _fuse_landmarks(results_by_view: Dict[str, Dict[str, Any]]) -> List[Dict[str, float]]:
    landmark_sets: List[List[Dict[str, Any]]] = []
    for payload in results_by_view.values():
        landmarks = payload.get("landmarks") if isinstance(payload, dict) else None
        if isinstance(landmarks, list) and landmarks:
            landmark_sets.append([lm for lm in landmarks if isinstance(lm, dict)])
    if not landmark_sets:
        return []

    fused: List[Dict[str, float]] = []
    for idx in range(max(len(items) for items in landmark_sets)):
        xs: List[float] = []
        ys: List[float] = []
        zs: List[float] = []
        vis: List[float] = []
        for landmarks in landmark_sets:
            if idx >= len(landmarks):
                continue
            current = landmarks[idx]
            try:
                xs.append(float(current.get("x", 0.0)))
                ys.append(float(current.get("y", 0.0)))
                zs.append(float(current.get("z", 0.0)))
                vis.append(float(current.get("visibility", 0.0)))
            except Exception:
                continue
        if xs:
            fused.append(
                {
                    "x": sum(xs) / len(xs),
                    "y": sum(ys) / len(ys),
                    "z": sum(zs) / len(zs),
                    "visibility": sum(vis) / len(vis) if vis else 0.0,
                }
            )
    return fused


def _subject_profile_from_sources(data: Dict[str, Any], scan_data: Dict[str, Any]) -> Dict[str, Any]:
    payload = data.get("subject_profile")
    if isinstance(payload, dict):
        return payload
    stored = scan_data.get("subject_profile") if isinstance(scan_data, dict) else None
    return stored if isinstance(stored, dict) else {}


def _camera_calibration_from_sources(data: Dict[str, Any], scan_data: Dict[str, Any]) -> Dict[str, Any]:
    payload = data.get("camera_calibration")
    if isinstance(payload, dict):
        return payload
    camera_setup = scan_data.get("camera_setup") if isinstance(scan_data, dict) else {}
    stored = camera_setup.get("calibration") if isinstance(camera_setup, dict) else None
    return stored if isinstance(stored, dict) else {}


@app.route("/pubsub", methods=["POST"])
def pubsub_push():
    envelope = request.get_json()
    if not envelope or not isinstance(envelope, dict) or "message" not in envelope:
        return "Bad Request: invalid Pub/Sub message", 400

    pubsub_message = envelope["message"]
    data = _extract_data(envelope)
    attributes = pubsub_message.get("attributes", {}) or {}
    scan_id = attributes.get("scan_id") or data.get("scan_id")
    message_id = pubsub_message.get("messageId", "unknown")
    logger.info("Received message: %s, scan_id: %s", message_id, scan_id)

    try:
        doc_ref = db.collection("scans").document(scan_id)
        scan_data = doc_ref.get().to_dict() or {}
        default_primary = ((scan_data.get("camera_setup", {}) or {}).get("primary_view") or "front")
        subject_profile = _subject_profile_from_sources(data, scan_data)
        camera_calibration = _camera_calibration_from_sources(data, scan_data)
        quality_gate = data.get("quality_gate") if isinstance(data.get("quality_gate"), dict) else (
            ((scan_data.get("results", {}) or {}).get("quality_gate") or {}) if isinstance(scan_data, dict) else {}
        )

        primary_uri, source_view = _pick_primary_mediapipe_uri(data, scan_data, default_primary)
        if not primary_uri:
            logger.warning("No mediapipe_uri provided, skipping")
            return "OK", 200

        uri_map = _collect_mediapipe_uris(data, scan_data, source_view, primary_uri)
        results_by_view: Dict[str, Dict[str, Any]] = {}
        for view, uri in uri_map.items():
            loaded = _load_json(uri)
            if loaded is not None:
                results_by_view[view] = loaded

        primary_data = results_by_view.get(source_view) or _load_json(primary_uri)
        if primary_data is None:
            logger.warning("Unable to load primary mediapipe payload")
            return "OK", 200
        results_by_view[source_view] = primary_data

        fused_landmarks = _fuse_landmarks(results_by_view)
        landmarks = fused_landmarks or primary_data.get("landmarks", [])

        params, mesh = anny_fitter.fit(
            landmarks,
            subject_profile=subject_profile,
            camera_calibration=camera_calibration,
            fitted_views=list(results_by_view.keys()),
        )
        logger.info("Anny reconstruction completed for scan %s using %d view(s)", scan_id, len(results_by_view))

        mesh_blob_name = f"scans/{scan_id}/anny_mesh.obj"
        mesh_blob = results_bucket.blob(mesh_blob_name)
        mesh_blob.upload_from_string(mesh, content_type="text/plain")
        legacy_mesh_blob_name = f"scans/{scan_id}/smpl_mesh.obj"
        legacy_mesh_blob = results_bucket.blob(legacy_mesh_blob_name)
        legacy_mesh_blob.upload_from_string(mesh, content_type="text/plain")

        result = _clean_for_firestore(
            {
                "params": params,
                "mesh": mesh,
                "mesh_uri": f"gs://{RESULTS_BUCKET_NAME}/{mesh_blob_name}",
                "fused_views": list(results_by_view.keys()),
                "fused_landmarks_count": len(landmarks),
                "subject_profile_used": bool(subject_profile),
                "quality_gate": quality_gate,
            }
        )
        result_blob_name = f"scans/{scan_id}/anny_result.json"
        result_blob = results_bucket.blob(result_blob_name)
        result_blob.upload_from_string(json.dumps(result, allow_nan=False), content_type="application/json")
        legacy_result_blob_name = f"scans/{scan_id}/smpl_result.json"
        legacy_result_blob = results_bucket.blob(legacy_result_blob_name)
        legacy_result_blob.upload_from_string(json.dumps(result, allow_nan=False), content_type="application/json")
        logger.info("Uploaded Anny results to gs://%s/%s", RESULTS_BUCKET_NAME, result_blob_name)

        signed_or_gs_uri = f"gs://{RESULTS_BUCKET_NAME}/{mesh_blob_name}"
        try:
            signed_or_gs_uri = mesh_blob.generate_signed_url(expiration=3600, method="GET")
        except Exception as ex:
            logger.warning("Could not generate signed URL: %s. Fallback to gs://", ex)

        cleaned_params = _clean_for_firestore(params)
        update_data = {
            "steps.smpl": "COMPLETED",
            "steps.anny": "COMPLETED",
            "results.anny_uri": f"gs://{RESULTS_BUCKET_NAME}/{result_blob_name}",
            "results.anny_mesh_uri": signed_or_gs_uri,
            "results.anny_source_view": source_view,
            "results.anny_fused_views": list(results_by_view.keys()),
            "results.anny_params": cleaned_params,
            "results.anny_fit_mode": params.get("fit_mode"),
            "results.anny_is_personalized": bool(params.get("is_personalized", False)),
            "results.anny_note": params.get("note"),
            "results.mesh_model_family": "anny",
            "results.smpl_uri": f"gs://{RESULTS_BUCKET_NAME}/{result_blob_name}",
            "results.smpl_mesh_uri": signed_or_gs_uri,
            "results.smpl_source_view": source_view,
            "results.smpl_fused_views": list(results_by_view.keys()),
            "results.smpl_params": cleaned_params,
            "results.smpl_fit_mode": params.get("fit_mode"),
            "results.smpl_is_personalized": bool(params.get("is_personalized", False)),
            "results.smpl_note": params.get("note"),
            "results.smpl_landmarks_count": params.get("source_landmarks_count", len(landmarks)),
            "results.smpl_subject_profile_used": bool(subject_profile),
            "results.smpl_camera_calibration_status": params.get("camera_calibration_status"),
            "status": "COMPLETED",
        }
        doc_ref.update(_clean_for_firestore(update_data))
        logger.info("Updated Firestore status")
        return "OK", 200

    except Exception as exc:
        import traceback

        logger.error("Error processing message: %s\n%s", exc, traceback.format_exc())
        return f"Error: {exc}", 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
