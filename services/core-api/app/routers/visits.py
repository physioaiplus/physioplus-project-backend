import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Depends
import firebase_admin
from firebase_admin import firestore

from ..schemas import ApiResponse, Visit

router = APIRouter()
logger = logging.getLogger("uvicorn")

def get_db():
    return firestore.client()

@router.post("")
@router.post("/")
def create_visit(payload: dict = Body(...)) -> ApiResponse:
    try:
        visit_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc) # Keep as datetime for Firestore
        
        visit_data = {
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
        
        db = get_db()
        db.collection('visits').document(visit_id).set(visit_data)
        
        return ApiResponse(success=True, data={"visit_id": visit_id})
    except Exception as e:
        logger.error(f"Error creating visit: {e}")
        return ApiResponse(success=False, message=str(e))


@router.get("/{visit_id}")
def get_visit(visit_id: str) -> ApiResponse:
    try:
        db = get_db()
        doc_ref = db.collection('visits').document(visit_id)
        doc = doc_ref.get()
        
        if doc.exists:
            data = doc.to_dict()
            return ApiResponse(success=True, data=data)
        
        return ApiResponse(success=False, message="Visit not found")
    except Exception as e:
        logger.error(f"Error fetching visit {visit_id}: {e}")
        return ApiResponse(success=False, message=str(e))


@router.put("/{visit_id}/exercises")
def update_exercises(visit_id: str, payload: Any = Body(...)) -> ApiResponse:
    try:
        db = get_db()
        doc_ref = db.collection('visits').document(visit_id)
        exercises = payload if isinstance(payload, list) else payload.get("exercises", [])
        update_data: Dict[str, Any] = {"exercises": exercises}

        if isinstance(payload, dict):
            for key in ("status", "note", "scan_plan", "report_summary", "tipo_analisi"):
                if key in payload:
                    update_data[key] = payload.get(key)

        # We can use set with merge=True to create if not exists, or update if exists
        # Original code created a default stucture if it didn't exist.
        
        doc = doc_ref.get()
        if not doc.exists:
             # Create default structure if missing (fallback from original logic)
             data = {
                "id": visit_id,
                "patient_id": "",
                "operator_id": "",
                "tipo_analisi": "completa",
                "status": "in_progress",
                "note": "",
                "created_at": datetime.now(timezone.utc),
                "exercises": exercises,
                "scan_plan": payload.get("scan_plan", []) if isinstance(payload, dict) else [],
                "report_summary": payload.get("report_summary") if isinstance(payload, dict) else None,
            }
             doc_ref.set(data)
        else:
            doc_ref.update(update_data)
            
        return ApiResponse(success=True)
    except Exception as e:
        logger.error(f"Error updating exercises for visit {visit_id}: {e}")
        return ApiResponse(success=False, message=str(e))


@router.get("")
@router.get("/")
def list_visits(patient_id: Optional[str] = None, limit: Optional[int] = None) -> ApiResponse:
    try:
        db = get_db()
        visits_ref = db.collection('visits')

        if patient_id:
            docs = visits_ref.where('patient_id', '==', patient_id).stream()
        else:
            docs = visits_ref.stream()

        visits = [doc.to_dict() for doc in docs]

        def sort_key(item: dict) -> str:
            created_at = item.get('created_at')
            if hasattr(created_at, 'isoformat'):
                return created_at.isoformat()
            return str(created_at or '')

        visits.sort(key=sort_key, reverse=True)

        if limit is not None and limit > 0:
            visits = visits[:limit]

        return ApiResponse(success=True, data=visits)
    except Exception as e:
        logger.error(f"Error listing visits: {e}")
        return ApiResponse(success=False, message=str(e))
