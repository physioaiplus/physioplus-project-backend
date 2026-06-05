import base64
import json
import logging
import math
import os
from typing import Any, Dict, List, Optional, Tuple

import firebase_admin
from firebase_admin import firestore
from flask import Flask, request
from google.cloud import storage

from app.movenet_infer import global_movenet_estimator

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("movenet-worker")

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT", "physio-project")
DEFAULT_BUCKET_NAME = os.getenv("GCS_BUCKET_NAME", "physioplus-assets")
RESULTS_BUCKET_NAME = os.getenv("GCS_RESULTS_BUCKET_NAME", DEFAULT_BUCKET_NAME)
INPUT_BUCKET_NAME = os.getenv("GCS_INPUT_BUCKET_NAME", RESULTS_BUCKET_NAME)

storage_client = storage.Client()
results_bucket = storage_client.bucket(RESULTS_BUCKET_NAME)

if not firebase_admin._apps:
    firebase_admin.initialize_app()
db = firestore.client()

app = Flask(__name__)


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
        return json.loads(base64.b64decode(raw_data).decode("utf-8"))
    return {}


def _expected_views(scan_data: Dict[str, Any], fallback_view: str) -> List[str]:
    camera_setup = scan_data.get("camera_setup", {}) if isinstance(scan_data, dict) else {}
    if isinstance(camera_setup.get("expected_views"), list):
        views = [str(v) for v in camera_setup.get("expected_views") if v]
        if views:
            return views

    workers = scan_data.get("workers", {}) if isinstance(scan_data, dict) else {}
    worker_views = workers.get("movenet", {}) if isinstance(workers, dict) else {}
    if isinstance(worker_views, dict) and worker_views:
        return list(worker_views.keys())

    return [fallback_view]


def _is_all_completed(status_by_view: Dict[str, Any], views: List[str]) -> bool:
    return all(status_by_view.get(view) == "COMPLETED" for view in views)


def _primary_view(scan_data: Dict[str, Any], views: List[str], fallback: str) -> str:
    camera_setup = scan_data.get("camera_setup", {}) if isinstance(scan_data, dict) else {}
    primary = camera_setup.get("primary_view") if isinstance(camera_setup, dict) else None
    if isinstance(primary, str) and primary in views:
        return primary
    if "front" in views:
        return "front"
    return views[0] if views else fallback


def _worker_view_status(scan_data: Dict[str, Any], worker_name: str, view: str) -> str:
    workers = scan_data.get("workers", {}) if isinstance(scan_data, dict) else {}
    by_view = workers.get(worker_name, {}) if isinstance(workers, dict) else {}
    if not isinstance(by_view, dict):
        return ""
    status = by_view.get(view)
    return str(status) if isinstance(status, str) else ""


def _build_movenet_summary(result: Dict[str, Any]) -> Dict[str, Any]:
    if isinstance(result, dict) and isinstance(result.get("summary"), dict):
        summary = dict(result.get("summary") or {})
        summary["model"] = result.get("model", summary.get("model", "movenet"))
        return summary

    frames = result.get("frames") if isinstance(result, dict) else []
    frame_count = len(frames) if isinstance(frames, list) else 0
    first_frame = frames[0] if frame_count > 0 and isinstance(frames[0], dict) else {}
    keypoints = first_frame.get("keypoints") if isinstance(first_frame, dict) else []
    keypoints_per_frame = len(keypoints) if isinstance(keypoints, list) else 0
    return {
        "model": result.get("model") if isinstance(result, dict) else "movenet",
        "frame_count": frame_count,
        "keypoints_per_frame": keypoints_per_frame,
    }


def _parse_gs_uri(uri: str) -> Optional[Tuple[str, str]]:
    if not isinstance(uri, str) or not uri.startswith("gs://"):
        return None

    remainder = uri[5:]
    if "/" not in remainder:
        return None

    bucket_name, blob_name = remainder.split("/", 1)
    if not bucket_name or not blob_name:
        return None

    return bucket_name, blob_name


def _resolve_input_location(input_uri: str) -> Tuple[str, str]:
    parsed = _parse_gs_uri(input_uri)
    if parsed:
        return parsed
    return INPUT_BUCKET_NAME, input_uri


def _delete_input_uri(input_uri: str) -> bool:
    parsed = _parse_gs_uri(input_uri)
    if not parsed:
        return False

    bucket_name, blob_name = parsed
    blob = storage_client.bucket(bucket_name).blob(blob_name)
    if not blob.exists():
        return False

    blob.delete()
    return True


def _maybe_delete_raw_input(scan_data: Dict[str, Any], view: str, input_uri: str) -> bool:
    if _worker_view_status(scan_data, "mediapipe", view) != "COMPLETED":
        return False
    if _worker_view_status(scan_data, "movenet", view) != "COMPLETED":
        return False
    return _delete_input_uri(input_uri)


@app.route("/pubsub", methods=["POST"])
def pubsub_push():
    envelope = request.get_json()

    if not envelope:
        logger.error("No Pub/Sub message received")
        return "Bad Request: no Pub/Sub message", 400

    if not isinstance(envelope, dict) or "message" not in envelope:
        logger.error("Invalid Pub/Sub message format")
        return "Bad Request: invalid Pub/Sub message format", 400

    pubsub_message = envelope["message"]
    data = _extract_data(envelope)

    attributes = pubsub_message.get("attributes", {}) or {}
    scan_id = attributes.get("scan_id") or data.get("scan_id")
    view = str(data.get("view") or attributes.get("view") or "front").lower()
    message_id = pubsub_message.get("messageId", "unknown")

    logger.info("Received message: %s, scan_id: %s, view: %s", message_id, scan_id, view)

    local_path = None

    try:
        input_uri = data.get("input_uri")
        if not input_uri:
            logger.warning("No input_uri provided, skipping")
            return "OK", 200

        doc_ref = db.collection("scans").document(scan_id)
        scan_data = doc_ref.get().to_dict() or {}
        if _worker_view_status(scan_data, "movenet", view) == "COMPLETED":
            logger.info("Skipping duplicate MoveNet job for scan %s view %s", scan_id, view)
            return "OK", 200

        input_bucket_name, blob_name = _resolve_input_location(input_uri)
        local_path = f"tmp_mn_{scan_id}_{view}.webm"
        storage_client.bucket(input_bucket_name).blob(blob_name).download_to_filename(local_path)
        logger.info("Downloaded to %s", local_path)

        result = global_movenet_estimator.process_video(local_path)
        result = _clean_for_firestore(result)
        movenet_summary = _clean_for_firestore(_build_movenet_summary(result))
        logger.info("MoveNet summary for scan %s, view %s: %s", scan_id, view, movenet_summary)
        logger.info("Processing completed for scan %s, view %s", scan_id, view)

        result_blob_name = f"scans/{scan_id}/views/{view}/movenet_result.json"
        result_blob = results_bucket.blob(result_blob_name)
        result_blob.upload_from_string(json.dumps(result, allow_nan=False), content_type="application/json")
        logger.info("Uploaded result to gs://%s/%s", RESULTS_BUCKET_NAME, result_blob_name)

        result_uri = f"gs://{RESULTS_BUCKET_NAME}/{result_blob_name}"
        doc_ref.update(
            {
                f"workers.movenet.{view}": "COMPLETED",
                f"results.views.{view}.movenet_uri": result_uri,
                f"results.views.{view}.movenet_summary": movenet_summary,
                "status": "PROCESSING",
            }
        )

        scan_data = doc_ref.get().to_dict() or {}
        if _maybe_delete_raw_input(scan_data, view, input_uri):
            logger.info("Deleted raw input for scan %s view %s", scan_id, view)

        expected = _expected_views(scan_data, view)
        worker_state = (scan_data.get("workers", {}) or {}).get("movenet", {}) or {}

        if _is_all_completed(worker_state, expected):
            views_results = (scan_data.get("results", {}) or {}).get("views", {}) or {}
            primary_view = _primary_view(scan_data, expected, view)
            primary_view_result = views_results.get(primary_view, {}) or {}
            primary_uri = primary_view_result.get("movenet_uri") or result_uri

            doc_ref.update(
                _clean_for_firestore({
                    "steps.movenet": "COMPLETED",
                    "results.movenet_uri": primary_uri,
                    "results.movenet_summary": movenet_summary,
                })
            )

        return "OK", 200

    except Exception as e:
        import traceback

        logger.error("Error processing message: %s\n%s", e, traceback.format_exc())
        return f"Error: {e}", 500
    finally:
        if local_path and os.path.exists(local_path):
            os.remove(local_path)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
