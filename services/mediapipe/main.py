import base64
import json
import logging
import math
import os
from typing import Any, Dict, List, Optional, Tuple

import firebase_admin
from firebase_admin import firestore
from flask import Flask, request
from google.cloud import pubsub_v1
from google.cloud import storage

from app.pose import global_pose_estimator

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mediapipe-worker")

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT", "physio-project")
DEFAULT_BUCKET_NAME = os.getenv("GCS_BUCKET_NAME", "physioplus-assets")
RESULTS_BUCKET_NAME = os.getenv("GCS_RESULTS_BUCKET_NAME", DEFAULT_BUCKET_NAME)
INPUT_BUCKET_NAME = os.getenv("GCS_INPUT_BUCKET_NAME", RESULTS_BUCKET_NAME)
TOPIC_ID = os.getenv("PUBSUB_TOPIC_JOBS", "scan-jobs")
MESH_RECONSTRUCTION_JOB_TYPE = os.getenv("MESH_RECONSTRUCTION_JOB_TYPE", "anny")

storage_client = storage.Client()
results_bucket = storage_client.bucket(RESULTS_BUCKET_NAME)

if not firebase_admin._apps:
    firebase_admin.initialize_app()
db = firestore.client()

app = Flask(__name__)
MIN_VISIBLE_LANDMARKS = 12
MIN_CAPTURE_SCORE = 2
MIN_UPPER_BODY_VISIBLE_LANDMARKS = 7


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
    worker_views = workers.get("mediapipe", {}) if isinstance(workers, dict) else {}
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


def _scan_step(scan_data: Dict[str, Any]) -> Optional[str]:
    scan_context = scan_data.get("scan_context", {}) if isinstance(scan_data, dict) else {}
    scan_key = scan_context.get("key") if isinstance(scan_context, dict) else None
    if isinstance(scan_key, str) and scan_key:
        return scan_key

    camera_setup = scan_data.get("camera_setup", {}) if isinstance(scan_data, dict) else {}
    sync_group_id = camera_setup.get("sync_group_id") if isinstance(camera_setup, dict) else None
    if not isinstance(sync_group_id, str):
        return None

    for step_name in ("SETUP", "POSTURE", "POSTURE_UPPER", "ARM_LEFT", "ARM_RIGHT", "LEG_LEFT", "LEG_RIGHT", "SIDE_LEFT", "SIDE_RIGHT", "SUMMARY"):
        if sync_group_id == step_name or sync_group_id.startswith(f"{step_name}-"):
            return step_name
    return None


def _is_upper_body_posture_scan(scan_data: Dict[str, Any]) -> bool:
    scan_context = scan_data.get("scan_context", {}) if isinstance(scan_data, dict) else {}
    category = scan_context.get("category") if isinstance(scan_context, dict) else None
    if isinstance(category, str) and category.lower() == "posture_upper":
        return True
    return _scan_step(scan_data) == "POSTURE_UPPER"


def _posture_result_field(scan_data: Dict[str, Any]) -> str:
    return "posture_upper_body" if _is_upper_body_posture_scan(scan_data) else "posture"


def _is_posture_scan(scan_data: Dict[str, Any]) -> bool:
    scan_context = scan_data.get("scan_context", {}) if isinstance(scan_data, dict) else {}
    category = scan_context.get("category") if isinstance(scan_context, dict) else None
    if isinstance(category, str) and category.lower() == "posture":
        return True
    if isinstance(category, str) and category.lower() == "posture_upper":
        return True

    return _scan_step(scan_data) in {"POSTURE", "POSTURE_UPPER", "SIDE_LEFT", "SIDE_RIGHT"}


def _view_capture_score(mediapipe_data: Dict[str, Any], prefer_posture: bool, posture_field: str = "posture") -> int:
    if prefer_posture:
        posture = mediapipe_data.get(posture_field)
        posture_score = posture.get("score") if isinstance(posture, dict) else None
        if isinstance(posture_score, (int, float)):
            return int(posture_score)

    score = mediapipe_data.get("score")
    if isinstance(score, (int, float)):
        return int(score)
    return 0


def _count_visible_landmarks(mediapipe_data: Dict[str, Any], threshold: float = 0.65) -> int:
    landmarks = mediapipe_data.get("landmarks")
    if not isinstance(landmarks, list):
        return 0

    visible_count = 0
    for landmark in landmarks:
        if not isinstance(landmark, dict):
            continue
        try:
            if float(landmark.get("visibility", 0.0)) >= threshold:
                visible_count += 1
        except (TypeError, ValueError):
            continue
    return visible_count


def _missing_required_posture_keypoints(mediapipe_data: Dict[str, Any], posture_field: str) -> List[str]:
    posture = mediapipe_data.get(posture_field)
    if not isinstance(posture, dict):
        return []
    missing = posture.get("missing_required_keypoints")
    if not isinstance(missing, list):
        return []
    return [str(name) for name in missing if name]


def _quality_gate_spec(step_name: Optional[str], expected_views: List[str]) -> Dict[str, Any]:
    normalized_step = (step_name or "").upper()
    if normalized_step == "POSTURE":
        return {"minimum_good_views": 1, "required_groups": [("front",), ("left", "right")]}
    if normalized_step == "POSTURE_UPPER":
        return {"minimum_good_views": 1, "required_groups": [("front",)]}
    if normalized_step == "SIDE_LEFT":
        return {"minimum_good_views": 2, "required_groups": [("front",), ("left",)]}
    if normalized_step == "SIDE_RIGHT":
        return {"minimum_good_views": 2, "required_groups": [("front",), ("right",)]}
    if normalized_step in {"ARM_LEFT", "LEG_LEFT"}:
        return {"minimum_good_views": 1, "required_groups": [("front", "left")]}
    if normalized_step in {"ARM_RIGHT", "LEG_RIGHT"}:
        return {"minimum_good_views": 1, "required_groups": [("front", "right")]}
    return {"minimum_good_views": 1 if expected_views else 0, "required_groups": []}


def _describe_view_group(group: Tuple[str, ...]) -> str:
    labels = {
        "front": "vista frontale",
        "left": "vista laterale sinistra",
        "right": "vista laterale destra",
    }
    if group == ("left", "right"):
        return "almeno una vista laterale valida"
    if len(group) == 1:
        return labels.get(group[0], f"vista {group[0]}")
    joined = " o ".join(labels.get(view, f"vista {view}") for view in group)
    return joined


def _camera_calibration_status(scan_data: Dict[str, Any]) -> str:
    camera_setup = scan_data.get("camera_setup", {}) if isinstance(scan_data, dict) else {}
    calibration = camera_setup.get("calibration") if isinstance(camera_setup, dict) else None
    if isinstance(calibration, dict):
        raw_status = calibration.get("profileStatus") or calibration.get("profile_status")
        if isinstance(raw_status, str) and raw_status.strip():
            return raw_status.strip().lower()

        views = calibration.get("views")
        if isinstance(views, list):
            calibrated = [view for view in views if isinstance(view, dict) and bool(view.get("isCalibrated"))]
            if calibrated and len(calibrated) == len(views):
                return "calibrated"
            if calibrated:
                return "partial"
            if views:
                return "uncalibrated"
    return "missing"


def _evaluate_smpl_quality_gate(scan_data: Dict[str, Any], views_results: Dict[str, Any], expected_views: List[str]) -> Dict[str, Any]:
    step_name = _scan_step(scan_data)
    prefer_posture = _is_posture_scan(scan_data)
    posture_field = _posture_result_field(scan_data)
    spec = _quality_gate_spec(step_name, expected_views)
    accepted_views: List[str] = []
    per_view: Dict[str, Any] = {}
    failures: List[str] = []
    recommendations: List[str] = []

    for view in expected_views:
        view_result = views_results.get(view, {}) if isinstance(views_results, dict) else {}
        mediapipe_data = view_result.get("mediapipe_data") if isinstance(view_result, dict) else None
        if not isinstance(mediapipe_data, dict):
            per_view[view] = {
                "accepted": False,
                "capture_score": 0,
                "visible_landmarks": 0,
                "reasons": ["Risultato MediaPipe assente per questa vista."],
            }
            continue

        capture_score = _view_capture_score(mediapipe_data, prefer_posture, posture_field)
        capture_score_percent = mediapipe_data.get("score_percent")
        if prefer_posture and isinstance(mediapipe_data.get(posture_field), dict):
            capture_score_percent = mediapipe_data[posture_field].get("score_percent", capture_score_percent)
        visible_landmarks = _count_visible_landmarks(mediapipe_data)
        quality_label = (
            mediapipe_data.get(posture_field, {}).get("quality_label")
            if prefer_posture and isinstance(mediapipe_data.get(posture_field), dict)
            else mediapipe_data.get("quality_label")
        )

        reasons: List[str] = []
        if _is_upper_body_posture_scan(scan_data):
            missing_required = _missing_required_posture_keypoints(mediapipe_data, posture_field)
            if missing_required:
                reasons.append(f"landmark upper body mancanti: {', '.join(missing_required)}.")
            if visible_landmarks < MIN_UPPER_BODY_VISIBLE_LANDMARKS:
                reasons.append(
                    f"landmark visibili={visible_landmarks} sotto la soglia minima upper body di {MIN_UPPER_BODY_VISIBLE_LANDMARKS}."
                )
        elif prefer_posture:
            if visible_landmarks < MIN_VISIBLE_LANDMARKS:
                reasons.append(f"landmark visibili={visible_landmarks} sotto la soglia minima di {MIN_VISIBLE_LANDMARKS}.")
        else:
            if capture_score < MIN_CAPTURE_SCORE:
                reasons.append(f"score={capture_score}/3 sotto la soglia minima.")
            if visible_landmarks < MIN_VISIBLE_LANDMARKS:
                reasons.append(f"landmark visibili={visible_landmarks} sotto la soglia minima di {MIN_VISIBLE_LANDMARKS}.")

        accepted = not reasons
        if accepted:
            accepted_views.append(view)

        per_view[view] = {
            "accepted": accepted,
            "capture_score": capture_score,
            "capture_score_percent": capture_score_percent,
            "quality_label": quality_label,
            "visible_landmarks": visible_landmarks,
            "reasons": reasons,
        }

    if len(accepted_views) < spec["minimum_good_views"]:
        failures.append(
            f"Servono almeno {spec['minimum_good_views']} viste utilizzabili; disponibili: {len(accepted_views)}."
        )

    for group in spec["required_groups"]:
        if not any(candidate in accepted_views for candidate in group):
            recommendations.append(f"Manca {_describe_view_group(group)}: la mesh resta una preview meno affidabile.")

    calibration_status = _camera_calibration_status(scan_data)
    if calibration_status != "calibrated":
        recommendations.append(
            "Calibrazione camere assente o incompleta: la mesh resta una preview non metrica."
        )
    if not scan_data.get("subject_profile"):
        recommendations.append(
            "Profilo paziente incompleto: altezza e peso non sono disponibili per i priors antropometrici Anny."
        )

    passed = not failures
    summary = (
        "Acquisizione sufficiente per lanciare lo step mesh 3D."
        if passed
        else "Acquisizione insufficiente: ripetere la scansione prima di lanciare la mesh 3D."
    )

    return {
        "passed": passed,
        "step": step_name,
        "summary": summary,
        "accepted_views": accepted_views,
        "requirements": spec,
        "per_view": per_view,
        "failures": failures,
        "recommendations": recommendations,
        "calibration_status": calibration_status,
        "subject_profile_available": bool(scan_data.get("subject_profile")),
    }


def _aggregate_posture_summary(
    views_results: Dict[str, Any],
    expected_views: List[str],
    field_name: str = "posture",
) -> Optional[Dict[str, Any]]:
    views_payload: Dict[str, Any] = {}
    findings: List[str] = []
    overall_score = 3
    score_percents: List[float] = []

    for view in expected_views:
        view_result = views_results.get(view, {}) if isinstance(views_results, dict) else {}
        mediapipe_data = view_result.get("mediapipe_data") if isinstance(view_result, dict) else None
        posture = mediapipe_data.get(field_name) if isinstance(mediapipe_data, dict) else None
        if not isinstance(posture, dict):
            continue
        views_payload[view] = posture
        posture_score = posture.get("score")
        if isinstance(posture_score, (int, float)):
            overall_score = min(overall_score, int(posture_score))
        posture_score_percent = posture.get("score_percent")
        if isinstance(posture_score_percent, (int, float)):
            score_percents.append(float(posture_score_percent))
        for finding in posture.get("findings", []) or []:
            if isinstance(finding, str) and finding not in findings:
                findings.append(finding)

    if not views_payload:
        return None

    quality_label = "green" if overall_score >= 3 else "yellow" if overall_score == 2 else "red"
    is_upper_body = field_name == "posture_upper_body"
    if is_upper_body and quality_label == "green":
        summary = "Valutazione posturale preliminare upper body complessivamente ben allineata nelle viste acquisite."
    elif is_upper_body and quality_label == "yellow":
        summary = "La valutazione preliminare upper body mostra lievi compensi di capo, tronco o bacino da monitorare."
    elif is_upper_body:
        summary = "La valutazione preliminare upper body mostra alterazioni di capo, tronco o bacino da approfondire."
    elif quality_label == "green":
        summary = "Postura statica completa complessivamente ben allineata nelle viste acquisite."
    elif quality_label == "yellow":
        summary = "Si osservano lievi compensi posturali statici da monitorare, soprattutto a livello di tronco, bacino o arti inferiori."
    else:
        summary = "Sono presenti alterazioni posturali statiche o acquisizione incompleta da approfondire."

    return {
        "score": overall_score,
        "score_percent": int(round(min(score_percents))) if score_percents else (100 if overall_score >= 3 else 62 if overall_score == 2 else 18),
        "quality_label": quality_label,
        "summary": summary,
        "findings": findings[:6],
        "views": views_payload,
        "assessment_type": "upper_body" if is_upper_body else "complete",
    }


def _worker_view_status(scan_data: Dict[str, Any], worker_name: str, view: str) -> str:
    workers = scan_data.get("workers", {}) if isinstance(scan_data, dict) else {}
    by_view = workers.get(worker_name, {}) if isinstance(workers, dict) else {}
    if not isinstance(by_view, dict):
        return ""
    status = by_view.get(view)
    return str(status) if isinstance(status, str) else ""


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


@firestore.transactional
def _mark_smpl_triggered(transaction, doc_ref):
    snapshot = doc_ref.get(transaction=transaction)
    data = snapshot.to_dict() or {}
    workers = data.get("workers", {}) if isinstance(data, dict) else {}
    if workers.get("smpl_triggered") is True:
        return False
    transaction.update(doc_ref, {"workers.smpl_triggered": True})
    return True


def _try_mark_smpl_triggered(doc_ref) -> bool:
    transaction = db.transaction()
    return bool(_mark_smpl_triggered(transaction, doc_ref))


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
    job_type = attributes.get("type")
    view = str(data.get("view") or attributes.get("view") or "front").lower()
    message_id = pubsub_message.get("messageId", "unknown")

    logger.info(
        "Received message: %s, scan_id: %s, type: %s, view: %s",
        message_id,
        scan_id,
        job_type,
        view,
    )

    if job_type != "mediapipe":
        logger.info("Ignoring job type: %s", job_type)
        return "OK", 200

    local_path = None

    try:
        input_uri = data.get("input_uri")
        if not input_uri:
            logger.warning("No input_uri provided, skipping")
            return "OK", 200

        doc_ref = db.collection("scans").document(scan_id)
        scan_data = doc_ref.get().to_dict() or {}
        if _worker_view_status(scan_data, "mediapipe", view) == "COMPLETED":
            logger.info("Skipping duplicate MediaPipe job for scan %s view %s", scan_id, view)
            return "OK", 200

        logger.info("Processing Scan ID: %s, Input: %s", scan_id, input_uri)

        input_bucket_name, blob_name = _resolve_input_location(input_uri)
        local_path = f"tmp_{scan_id}_{view}_input.webm"
        storage_client.bucket(input_bucket_name).blob(blob_name).download_to_filename(local_path)
        logger.info("Downloaded to %s", local_path)

        if global_pose_estimator:
            result = global_pose_estimator.process_video(local_path, view=view)
        else:
            raise RuntimeError("PoseEstimator not initialized")
        if _is_posture_scan(scan_data):
            posture_field = _posture_result_field(scan_data)
            posture_payload = result.get(posture_field)
            if isinstance(posture_payload, dict):
                result["quality_label"] = posture_payload.get("quality_label", result.get("quality_label"))
                result["score"] = posture_payload.get("score", result.get("score"))
                result["score_percent"] = posture_payload.get("score_percent", result.get("score_percent"))
                result["feedback"] = posture_payload.get("summary", result.get("feedback"))
        result = _clean_for_firestore(result)

        result_blob_name = f"scans/{scan_id}/views/{view}/mediapipe_result.json"
        result_blob = results_bucket.blob(result_blob_name)
        result_blob.upload_from_string(json.dumps(result, allow_nan=False), content_type="application/json")
        logger.info("Uploaded result to gs://%s/%s", RESULTS_BUCKET_NAME, result_blob_name)

        result_uri = f"gs://{RESULTS_BUCKET_NAME}/{result_blob_name}"
        doc_ref.update(
            {
                f"workers.mediapipe.{view}": "COMPLETED",
                f"results.views.{view}.mediapipe_uri": result_uri,
                f"results.views.{view}.mediapipe_data": result,
                "status": "PROCESSING",
            }
        )

        snapshot = doc_ref.get()
        scan_data = snapshot.to_dict() or {}
        if _maybe_delete_raw_input(scan_data, view, input_uri):
            logger.info("Deleted raw input for scan %s view %s", scan_id, view)

        expected = _expected_views(scan_data, view)
        worker_state = (scan_data.get("workers", {}) or {}).get("mediapipe", {}) or {}

        if _is_all_completed(worker_state, expected):
            logger.info(
                "All MediaPipe views completed for scan %s | expected=%s | worker_state=%s",
                scan_id,
                expected,
                worker_state,
            )
            views_results = (scan_data.get("results", {}) or {}).get("views", {}) or {}
            primary_view = _primary_view(scan_data, expected, view)
            primary_view_result = views_results.get(primary_view, {}) or {}

            primary_uri = primary_view_result.get("mediapipe_uri") or result_uri
            primary_data = dict(primary_view_result.get("mediapipe_data") or result)
            posture_summary = _aggregate_posture_summary(views_results, expected)
            posture_upper_body_summary = _aggregate_posture_summary(views_results, expected, "posture_upper_body")
            score_posture_summary = posture_upper_body_summary if _is_upper_body_posture_scan(scan_data) else posture_summary

            if posture_summary:
                primary_data["posture"] = posture_summary
                warnings = list(primary_data.get("warnings") or [])
                for finding in posture_summary.get("findings", []) or []:
                    if finding not in warnings:
                        warnings.append(finding)
                primary_data["warnings"] = warnings[:6]

            if posture_upper_body_summary:
                primary_data["posture_upper_body"] = posture_upper_body_summary
            if _is_posture_scan(scan_data) and score_posture_summary:
                primary_data["quality_label"] = score_posture_summary["quality_label"]
                primary_data["score"] = score_posture_summary["score"]
                primary_data["score_percent"] = score_posture_summary["score_percent"]
                primary_data["feedback"] = score_posture_summary["summary"]

            quality_gate = _evaluate_smpl_quality_gate(scan_data, views_results, expected)
            warnings = list(primary_data.get("warnings") or [])
            for message in quality_gate.get("recommendations", []) or []:
                if _is_posture_scan(scan_data) and quality_gate["passed"]:
                    continue
                if message not in warnings:
                    warnings.append(message)
            if not quality_gate["passed"]:
                for message in quality_gate.get("failures", []) or []:
                    if message not in warnings:
                        warnings.append(message)
                primary_data["feedback"] = quality_gate["summary"]
                primary_data["capture_note"] = quality_gate["summary"]
                primary_data["recapture_required"] = True

            primary_data["warnings"] = warnings[:8]
            primary_data["capture_quality_gate"] = quality_gate
            primary_data = _clean_for_firestore(primary_data)
            quality_gate = _clean_for_firestore(quality_gate)

            update_payload = {
                "steps.mediapipe": "COMPLETED",
                "results.mediapipe_uri": primary_uri,
                "results.mediapipe_data": primary_data,
                "results.quality_gate": quality_gate,
            }
            if quality_gate["passed"]:
                update_payload["status"] = "PROCESSING"
            else:
                update_payload["steps.smpl"] = "SKIPPED"
                update_payload["results.smpl_note"] = quality_gate["summary"]
                update_payload["status"] = "NEEDS_RECAPTURE"

            doc_ref.update(_clean_for_firestore(update_payload))

            mediapipe_uris = {
                candidate_view: (views_results.get(candidate_view, {}) or {}).get("mediapipe_uri")
                for candidate_view in expected
                if (views_results.get(candidate_view, {}) or {}).get("mediapipe_uri")
            }

            if not quality_gate["passed"]:
                if _try_mark_smpl_triggered(doc_ref):
                    logger.info(
                        "Skipping mesh reconstruction for scan %s due to quality gate failure: %s",
                        scan_id,
                        quality_gate["failures"],
                    )
                return "OK", 200

            if _try_mark_smpl_triggered(doc_ref):
                try:
                    publisher = pubsub_v1.PublisherClient()
                    topic_path = publisher.topic_path(PROJECT_ID, TOPIC_ID)
                    payload = {
                        "scan_id": scan_id,
                        "primary_view": primary_view,
                        "mediapipe_uri": primary_uri,
                        "mediapipe_uris": mediapipe_uris,
                        "subject_profile": scan_data.get("subject_profile") or {},
                        "camera_calibration": ((scan_data.get("camera_setup", {}) or {}).get("calibration") or {}),
                        "quality_gate": quality_gate,
                    }
                    future = publisher.publish(
                        topic_path,
                        json.dumps(payload).encode("utf-8"),
                        scan_id=str(scan_id),
                        type=MESH_RECONSTRUCTION_JOB_TYPE,
                    )
                    logger.info("Triggered %s mesh job. Msg ID: %s", MESH_RECONSTRUCTION_JOB_TYPE, future.result())
                except Exception as e:
                    logger.error("Failed to trigger SMPL job: %s", e)
        else:
            pending_views = [candidate for candidate in expected if worker_state.get(candidate) != "COMPLETED"]
            logger.info(
                "Waiting for remaining MediaPipe views for scan %s | completed_view=%s | expected=%s | pending=%s | worker_state=%s",
                scan_id,
                view,
                expected,
                pending_views,
                worker_state,
            )

        return "OK", 200

    except Exception as e:
        import traceback

        try:
            if scan_id:
                failure_doc_ref = db.collection("scans").document(scan_id)
                update_payload = {
                    "status": "FAILED",
                    "error": str(e),
                    "steps.mediapipe": "FAILED",
                }
                if view:
                    update_payload[f"workers.mediapipe.{view}"] = "FAILED"
                failure_doc_ref.set(update_payload, merge=True)
        except Exception as persist_error:
            logger.error("Failed to persist worker failure for %s/%s: %s", scan_id, view, persist_error)

        logger.error("Error processing message: %s\n%s", e, traceback.format_exc())
        return f"Error: {e}", 500
    finally:
        if local_path and os.path.exists(local_path):
            os.remove(local_path)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)

