from __future__ import annotations

import os
import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class SmplFitter:
    def __init__(self) -> None:
        self.available = False
        self._smplx = None
        self._torch = None
        self.model_dir: Optional[str] = None
        self.init_error = None
        try:
            import smplx  # type: ignore
            import torch  # type: ignore

            self._smplx = smplx
            self._torch = torch
            # Individua directory modelli: env var o cartella locale 'models'
            self.model_dir = os.getenv("SMPL_MODEL_DIR") or os.path.abspath("models")
            if os.path.isdir(self.model_dir):
                self.available = True
            else:
                self.init_error = f"Model directory not found: {self.model_dir}"
                # Create it if it doesn't exist? smplx needs specific files.
                # In docker, we might mount them or burn them in.
                logging.warning(self.init_error)

        except Exception as e:
            self.available = False
            self.init_error = str(e)
            import traceback
            print(f"SmplFitter init error: {e}")
            traceback.print_exc()

    def _positive_float(self, value: Any) -> Optional[float]:
        try:
            numeric_value = float(value)
        except (TypeError, ValueError):
            return None
        return numeric_value if numeric_value > 0 else None

    def _normalize_subject_profile(self, subject_profile: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not isinstance(subject_profile, dict):
            return {}

        normalized: Dict[str, Any] = {}
        for key in ("patientId", "fullName", "sex", "analysisType", "visitId"):
            value = subject_profile.get(key)
            if isinstance(value, str) and value.strip():
                normalized[key] = value.strip()

        height_cm = self._positive_float(subject_profile.get("heightCm") or subject_profile.get("height_cm"))
        weight_kg = self._positive_float(subject_profile.get("weightKg") or subject_profile.get("weight_kg"))
        if height_cm is not None:
            normalized["heightCm"] = height_cm
        if weight_kg is not None:
            normalized["weightKg"] = weight_kg

        return normalized

    def _summarize_calibration(
        self,
        camera_calibration: Optional[Dict[str, Any]],
        fitted_views: Optional[List[str]],
    ) -> Dict[str, Any]:
        if not isinstance(camera_calibration, dict):
            return {
                "profile_status": "missing",
                "profile_id": None,
                "calibrated_views": [],
                "matched_views": list(fitted_views or []),
            }

        raw_views = camera_calibration.get("views")
        all_views = [view for view in raw_views if isinstance(view, dict)] if isinstance(raw_views, list) else []
        matched_view_names = set(fitted_views or [])
        matched_views = [
            view
            for view in all_views
            if not matched_view_names or str(view.get("view") or "").lower() in matched_view_names
        ]
        calibrated_views = [
            str(view.get("view") or "").lower()
            for view in matched_views
            if bool(view.get("isCalibrated"))
        ]

        raw_status = camera_calibration.get("profileStatus") or camera_calibration.get("profile_status")
        if isinstance(raw_status, str) and raw_status.strip():
            profile_status = raw_status.strip().lower()
        elif calibrated_views and len(calibrated_views) == len(matched_views):
            profile_status = "calibrated"
        elif calibrated_views:
            profile_status = "partial"
        elif matched_views:
            profile_status = "uncalibrated"
        else:
            profile_status = "missing"

        return {
            "profile_status": profile_status,
            "profile_id": camera_calibration.get("profileId") or camera_calibration.get("profile_id"),
            "calibrated_views": calibrated_views,
            "matched_views": [str(view.get("view") or "").lower() for view in matched_views if view.get("view")],
        }

    def fit(
        self,
        landmarks_3d: list,
        subject_profile: Optional[Dict[str, Any]] = None,
        camera_calibration: Optional[Dict[str, Any]] = None,
        fitted_views: Optional[List[str]] = None,
    ) -> Tuple[Dict, Optional[str]]:
        """
        Generates a neutral SMPL mesh and aligns its global scale/translation to the
        fused landmark cloud when available.

        This is still not a full SMPLify optimization or a personalized clinical fit.
        """
        normalized_landmarks = self._normalize_landmarks(landmarks_3d)
        normalized_subject = self._normalize_subject_profile(subject_profile)
        calibration_summary = self._summarize_calibration(camera_calibration, fitted_views)
        if not self.available:
            logging.warning("SMPL not available, returning fallback")
            return self._fallback(normalized_landmarks, normalized_subject, calibration_summary, fitted_views)

        try:
            torch = self._torch
            smplx = self._smplx
            device = torch.device("cpu")

            # Initialize Model in neutral T-pose
            model = smplx.create(
                model_path=self.model_dir,
                model_type="smpl",
                gender="NEUTRAL",
                use_pca=False,
                batch_size=1,
            ).to(device)

            # Use default parameters (T-pose)
            betas = torch.zeros([1, 10], device=device)
            body_pose = torch.zeros([1, 69], device=device)
            global_orient = torch.zeros([1, 3], device=device)
            transl = torch.zeros([1, 3], device=device)

            # Generate mesh in T-pose
            with torch.no_grad():
                output = model(
                    betas=betas, 
                    body_pose=body_pose, 
                    global_orient=global_orient, 
                    transl=transl, 
                    pose2rot=True
                )
                verts = output.vertices[0].cpu().numpy()
                faces = model.faces
                
                scale, translation, bbox = self._estimate_subject_transform(normalized_landmarks, verts)
                fit_mode = "neutral_template"
                note = "Neutral template mesh generated without per-subject optimization."

                if scale is not None and translation is not None:
                    verts = (verts * scale) + translation
                    fit_mode = "neutral_template_scaled"
                    note = (
                        "Neutral template mesh scaled and translated to fused landmarks. "
                        "This is not a personalized biomechanical fit."
                    )
                elif normalized_landmarks:
                    fit_mode = "neutral_template_unaligned"
                    note = (
                        "Neutral template mesh generated from SMPL defaults because landmark "
                        "alignment was insufficient."
                    )

                note_parts = [note]
                if normalized_subject:
                    note_parts.append(
                        "Anthropometric priors were received but are not yet used for metric optimization."
                    )
                if calibration_summary["profile_status"] != "calibrated":
                    note_parts.append(
                        "Camera calibration is missing or incomplete, so the mesh is not metric."
                    )

                params = {
                    "betas": betas.squeeze(0).tolist(),
                    "pose": torch.cat([global_orient, body_pose], dim=1).squeeze(0).tolist(),
                    "transl": transl.squeeze(0).tolist(),
                    "fit_mode": fit_mode,
                    "is_personalized": False,
                    "source_landmarks_count": len(normalized_landmarks),
                    "landmark_bbox": bbox,
                    "scale": scale if scale is not None else 1.0,
                    "note": " ".join(note_parts),
                    "subject_profile_provided": bool(normalized_subject),
                    "subject_height_cm": normalized_subject.get("heightCm"),
                    "subject_weight_kg": normalized_subject.get("weightKg"),
                    "subject_sex": normalized_subject.get("sex"),
                    "subject_analysis_type": normalized_subject.get("analysisType"),
                    "camera_calibration_status": calibration_summary["profile_status"],
                    "camera_calibration_profile_id": calibration_summary["profile_id"],
                    "calibrated_views": calibration_summary["calibrated_views"],
                    "fitted_views": list(fitted_views or []),
                }
                mesh_obj = self._to_obj(verts, faces)
                
                logging.info(f"Generated SMPL mesh with {len(verts)} vertices")
                return params, mesh_obj

        except Exception as e:
            print(f"[SmplFitter] Error during fit: {e}")
            import traceback
            traceback.print_exc()
            return self._fallback(normalized_landmarks, normalized_subject, calibration_summary, fitted_views)

    def _normalize_landmarks(self, landmarks_3d: list) -> List[Dict[str, float]]:
        normalized: List[Dict[str, float]] = []
        if not isinstance(landmarks_3d, list):
            return normalized

        for item in landmarks_3d:
            if not isinstance(item, dict):
                continue

            try:
                normalized.append(
                    {
                        "x": float(item["x"]),
                        "y": float(item["y"]),
                        "z": float(item["z"]),
                        "visibility": float(item.get("visibility", 1.0)),
                    }
                )
            except (KeyError, TypeError, ValueError):
                continue

        return normalized

    def _estimate_subject_transform(
        self,
        landmarks: List[Dict[str, float]],
        vertices: Any,
    ) -> Tuple[Optional[float], Optional[List[float]], Optional[Dict[str, float]]]:
        if not landmarks:
            return None, None, None

        xs = [landmark["x"] for landmark in landmarks]
        ys = [landmark["y"] for landmark in landmarks]
        zs = [landmark["z"] for landmark in landmarks]
        bbox = {
            "min_x": min(xs),
            "max_x": max(xs),
            "min_y": min(ys),
            "max_y": max(ys),
            "min_z": min(zs),
            "max_z": max(zs),
        }

        subject_height = bbox["max_y"] - bbox["min_y"]
        if subject_height <= 0:
            return None, None, bbox

        mesh_min_x = float(vertices[:, 0].min())
        mesh_max_x = float(vertices[:, 0].max())
        mesh_min_y = float(vertices[:, 1].min())
        mesh_max_y = float(vertices[:, 1].max())
        mesh_min_z = float(vertices[:, 2].min())
        mesh_max_z = float(vertices[:, 2].max())
        mesh_height = mesh_max_y - mesh_min_y
        if mesh_height <= 0:
            return None, None, bbox

        scale = subject_height / mesh_height
        mesh_center_x = (mesh_min_x + mesh_max_x) / 2.0
        mesh_center_z = (mesh_min_z + mesh_max_z) / 2.0
        subject_center_x = (bbox["min_x"] + bbox["max_x"]) / 2.0
        subject_center_z = (bbox["min_z"] + bbox["max_z"]) / 2.0
        translation = [
            subject_center_x - (mesh_center_x * scale),
            bbox["min_y"] - (mesh_min_y * scale),
            subject_center_z - (mesh_center_z * scale),
        ]

        return scale, translation, bbox

    def _fallback(
        self,
        landmarks: Optional[List[Dict[str, float]]] = None,
        subject_profile: Optional[Dict[str, Any]] = None,
        calibration_summary: Optional[Dict[str, Any]] = None,
        fitted_views: Optional[List[str]] = None,
    ):
        note_parts = [self.init_error or "SMPL model unavailable"]
        if subject_profile:
            note_parts.append("Anthropometric priors received but not applied.")
        if isinstance(calibration_summary, dict) and calibration_summary.get("profile_status") != "calibrated":
            note_parts.append("Camera calibration missing or incomplete.")

        params = {
            "betas": [0.0] * 10,
            "pose": [0.0] * 72,
            "transl": [0.0, 0.0, 0.0],
            "fit_mode": "unavailable",
            "is_personalized": False,
            "source_landmarks_count": len(landmarks or []),
            "landmark_bbox": None,
            "scale": 1.0,
            "note": " ".join(note_parts),
            "subject_profile_provided": bool(subject_profile),
            "subject_height_cm": (subject_profile or {}).get("heightCm"),
            "subject_weight_kg": (subject_profile or {}).get("weightKg"),
            "subject_sex": (subject_profile or {}).get("sex"),
            "subject_analysis_type": (subject_profile or {}).get("analysisType"),
            "camera_calibration_status": (calibration_summary or {}).get("profile_status", "missing"),
            "camera_calibration_profile_id": (calibration_summary or {}).get("profile_id"),
            "calibrated_views": (calibration_summary or {}).get("calibrated_views", []),
            "fitted_views": list(fitted_views or []),
        }
        return params, None

    def _to_obj(self, vertices, faces) -> str:
        lines = ["# SMPL mesh", "o SMPL"]
        for v in vertices:
            lines.append(f"v {v[0]:.6f} {v[1]:.6f} {v[2]:.6f}")
        for f in faces:
            # OBJ usa indici 1-based
            lines.append(f"f {int(f[0])+1} {int(f[1])+1} {int(f[2])+1}")
        return "\n".join(lines)


# Singleton instance
smpl_fitter = SmplFitter()
