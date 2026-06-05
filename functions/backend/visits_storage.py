import json
import os
import uuid
from datetime import datetime, timezone
from typing import Any, List, Optional, Dict


VISITS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data", "visits"))
os.makedirs(VISITS_DIR, exist_ok=True)


def _visit_path(visit_id: str) -> str:
    return os.path.join(VISITS_DIR, f"{visit_id}.json")


def create_visit(payload: Dict[str, Any]) -> str:
    visit_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    data = {
        "id": visit_id,
        "patient_id": payload.get("patient_id", ""),
        "operator_id": payload.get("operator_id", ""),
        "tipo_analisi": payload.get("tipo_analisi", "completa"),
        "status": payload.get("status", "in_progress"),
        "note": payload.get("note", ""),
        "created_at": now,
        "exercises": [],
        "scan_plan": payload.get("scan_plan") or [],
        "report_summary": payload.get("report_summary"),
    }
    with open(_visit_path(visit_id), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return visit_id


def get_visit(visit_id: str) -> Optional[Dict[str, Any]]:
    path = _visit_path(visit_id)
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def update_exercises(visit_id: str, payload: Any) -> bool:
    path = _visit_path(visit_id)
    exercises = payload if isinstance(payload, list) else payload.get("exercises", [])
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = {
            "id": visit_id,
            "patient_id": "",
            "operator_id": "",
            "tipo_analisi": "completa",
            "status": "in_progress",
            "note": "",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "exercises": [],
            "scan_plan": payload.get("scan_plan", []) if isinstance(payload, dict) else [],
            "report_summary": payload.get("report_summary") if isinstance(payload, dict) else None,
        }
    data["exercises"] = exercises
    if isinstance(payload, dict):
        for key in ("status", "note", "scan_plan", "report_summary", "tipo_analisi"):
            if key in payload:
                data[key] = payload.get(key)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return True
