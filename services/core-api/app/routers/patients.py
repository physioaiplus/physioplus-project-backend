from fastapi import APIRouter, HTTPException, Depends, Body
from typing import List, Optional
from pydantic import BaseModel
from datetime import datetime
import firebase_admin
from firebase_admin import firestore
import logging

from ..schemas import ApiResponse

router = APIRouter()
logger = logging.getLogger("uvicorn")

def get_db():
    return firestore.client()

# --- Schemas reflecting Frontend Types ---

class PatientCreate(BaseModel):
    nome: str
    cognome: str
    email: str
    altezza: Optional[str] = None # Frontend sends string often "180"
    peso: Optional[str] = None
    sesso: str
    patologia: Optional[str] = None
    obiettivo: Optional[str] = None
    privacy_accepted: bool = False
    signature_data: Optional[str] = None

class PatientResponse(BaseModel):
    id: str
    nome: str
    cognome: str
    email: str
    altezza: float
    peso: float
    sesso: str
    patologia: Optional[str] = None
    obiettivo: Optional[str] = None
    privacy_accepted: bool
    created_at: str
    updated_at: Optional[str] = None

# --- Helpers to map Firestore Nested Schema <-> Flat Frontend Schema ---

def map_firestore_to_patient(doc_id: str, data: dict) -> PatientResponse:
    p_info = data.get('personal_info', {})
    c_info = data.get('clinical_info', {})
    pr_consent = data.get('privacy_consent', {})
    
    created_at = data.get('createdAt')
    try:
        if isinstance(created_at, datetime):
            created_at = created_at.isoformat()
        elif created_at:
             # Try parsing if it's already a string but maybe custom format, or just keep if ISO
             # For safety, blindly str() might be safe enough typically, but let's be robust if needed
            created_at = str(created_at)
        else:
            created_at = datetime.now().isoformat()
    except Exception:
         created_at = datetime.now().isoformat()

    updated_at = data.get('updatedAt')
    try:
        if isinstance(updated_at, datetime):
            updated_at = updated_at.isoformat()
        elif updated_at:
            updated_at = str(updated_at)
        else:
             # Default to created_at if update is missing, or now
            updated_at = created_at
    except Exception:
        updated_at = datetime.now().isoformat()

    return PatientResponse(
        id=doc_id,
        nome=p_info.get('first_name', ''),
        cognome=p_info.get('last_name', ''),
        email=p_info.get('email', ''),
        altezza=float(c_info.get('height_cm', 0)),
        peso=float(c_info.get('weight_kg', 0)),
        sesso=p_info.get('gender', 'M'),
        patologia=c_info.get('diagnosis'),
        obiettivo=c_info.get('therapy_goal'),
        privacy_accepted=pr_consent.get('accepted_terms', False),
        created_at=created_at,
        updated_at=updated_at
    )

def map_patient_create_to_firestore(form: PatientCreate) -> dict:
    now = datetime.now()
    
    try:
        height = float(form.altezza) if form.altezza else 0
        weight = float(form.peso) if form.peso else 0
    except ValueError:
        height = 0
        weight = 0

    return {
        "createdAt": now,
        "updatedAt": now,
        "personal_info": {
            "first_name": form.nome,
            "last_name": form.cognome,
            "email": form.email,
            "gender": form.sesso,
            "birth_date": "" # Not in form yet
        },
        "clinical_info": {
            "height_cm": height,
            "weight_kg": weight,
            "diagnosis": form.patologia or "",
            "therapy_goal": form.obiettivo or ""
        },
        "privacy_consent": {
            "accepted_terms": form.privacy_accepted,
            "signed_at": now,
            "version": "v1.0",
            "signature_png": form.signature_data or ""
        }
    }

# --- Routes ---

@router.get("", response_model=ApiResponse[List[PatientResponse]])
@router.get("/", response_model=ApiResponse[List[PatientResponse]])
async def get_patients():
    try:
        db = get_db()
        patients_ref = db.collection('patients').stream()
        
        patients = []
        for doc in patients_ref:
            try:
                patients.append(map_firestore_to_patient(doc.id, doc.to_dict()))
            except Exception as e:
                logger.warning(f"Error mapping patient doc {doc.id}: {e}")
                continue
            
        return ApiResponse(success=True, data=patients)
    except Exception as e:
        logger.error(f"Error fetching patients: {e}")
        return ApiResponse(success=False, message=str(e))

@router.post("", response_model=ApiResponse[PatientResponse])
@router.post("/", response_model=ApiResponse[PatientResponse])
async def create_patient(patient: PatientCreate):
    try:
        db = get_db()
        
        # Map to Firestore Schema
        payload = map_patient_create_to_firestore(patient)
        
        # Add to Firestore
        update_time, doc_ref = db.collection('patients').add(payload)
        
        # Return mapped response
        response_model = map_firestore_to_patient(doc_ref.id, payload)
        
        return ApiResponse(success=True, data=response_model)
        
    except Exception as e:
        logger.error(f"Error creating patient: {e}")
        return ApiResponse(success=False, message=str(e))

@router.get("/{patient_id}", response_model=ApiResponse[PatientResponse])
async def get_patient(patient_id: str):
    try:
        db = get_db()
        doc_ref = db.collection('patients').document(patient_id)
        doc = doc_ref.get()
        
        if doc.exists:
            data = map_firestore_to_patient(doc.id, doc.to_dict())
            return ApiResponse(success=True, data=data)
        else:
            return ApiResponse(success=False, message="Patient not found")
            
    except Exception as e:
        logger.error(f"Error fetching patient {patient_id}: {e}")
        return ApiResponse(success=False, message=str(e))
