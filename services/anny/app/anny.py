from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Optional, Tuple


LANDMARK_NAMES = [
    "nose", "left_eye_inner", "left_eye", "left_eye_outer", "right_eye_inner",
    "right_eye", "right_eye_outer", "left_ear", "right_ear", "mouth_left",
    "mouth_right", "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
    "left_wrist", "right_wrist", "left_pinky", "right_pinky", "left_index",
    "right_index", "left_thumb", "right_thumb", "left_hip", "right_hip",
    "left_knee", "right_knee", "left_ankle", "right_ankle", "left_heel",
    "right_heel", "left_foot_index", "right_foot_index",
]


class AnnyFitter:
    def __init__(self) -> None:
        self.available = False
        self.init_error: Optional[str] = None
        self._model = None
        self._torch = None
        self._native_error: Optional[str] = None
        try:
            import anny  # type: ignore
            import torch  # type: ignore

            self._anny = anny
            self._torch = torch
            self.available = True
        except Exception as exc:
            self._anny = None
            self.init_error = str(exc)

    def warmup(self) -> Optional[str]:
        try:
            model = self._get_native_model()
            torch = self._torch
            if torch is None:
                raise RuntimeError("torch unavailable")

            phenotype_kwargs = self._native_phenotype_kwargs(
                model,
                {
                    "anny_gender": 0.5,
                    "anny_height": 0.5,
                    "anny_weight": 0.5,
                    "anny_muscle": 0.5,
                    "anny_proportions": 0.5,
                },
            )
            with torch.no_grad():
                model(
                    pose_parameters=None,
                    phenotype_kwargs=phenotype_kwargs,
                    return_bone_ends=False,
                )
            return None
        except Exception as exc:
            self._native_error = str(exc)
            return str(exc)

    def fit(
        self,
        landmarks_3d: list,
        subject_profile: Optional[Dict[str, Any]] = None,
        camera_calibration: Optional[Dict[str, Any]] = None,
        fitted_views: Optional[List[str]] = None,
    ) -> Tuple[Dict[str, Any], str]:
        landmarks = self._normalize_landmarks(landmarks_3d)
        subject = self._normalize_subject_profile(subject_profile)
        bmi = self._calculate_bmi(subject)
        calibration_status = self._camera_calibration_status(camera_calibration)
        points = self._landmark_points(landmarks)
        shape_priors = self._shape_priors(subject, bmi)
        mesh_obj, runtime, native_error = self._build_native_anny_obj(points, shape_priors)
        if mesh_obj is None:
            mesh_obj = self._build_landmark_body_obj(points, subject, bmi)
            runtime = "procedural_bootstrap"
            native_error = native_error or self._native_error

        params = {
            "model_family": "anny",
            "model_runtime": runtime,
            "fit_mode": "anny_native_anthropometric_fit" if runtime == "anny_native" else "anny_anthropometric_landmark_fit",
            "is_personalized": bool(subject.get("heightCm") or subject.get("weightKg") or landmarks),
            "anny_available": self.available,
            "anny_init_error": self.init_error,
            "anny_native_error": native_error,
            "source_landmarks_count": len(landmarks),
            "subject_profile_provided": bool(subject),
            "subject_height_cm": subject.get("heightCm"),
            "subject_weight_kg": subject.get("weightKg"),
            "subject_sex": subject.get("sex"),
            "subject_bmi": bmi,
            "fitted_views": list(fitted_views or []),
            "camera_calibration_status": calibration_status,
            "shape_priors": shape_priors,
            "native_coordinate_frame": self._native_coordinate_frame(),
            "note": (
                "Native Anny mesh generated from patient anthropometrics and aligned "
                "to fused landmarks without SMPL."
                if runtime == "anny_native"
                else "Anny worker fallback: procedural mesh generated from patient anthropometrics "
                "and fused landmarks because native Anny generation failed."
            ),
        }
        return params, mesh_obj

    def _normalize_subject_profile(self, subject_profile: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not isinstance(subject_profile, dict):
            return {}

        normalized: Dict[str, Any] = {}
        for key in ("patientId", "fullName", "sex", "analysisType", "visitId"):
            value = subject_profile.get(key)
            if isinstance(value, str) and value.strip():
                normalized[key] = value.strip()

        height = self._positive_float(subject_profile.get("heightCm") or subject_profile.get("height_cm"))
        weight = self._positive_float(subject_profile.get("weightKg") or subject_profile.get("weight_kg"))
        if height is not None:
            normalized["heightCm"] = height
        if weight is not None:
            normalized["weightKg"] = weight
        return normalized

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
                        "z": float(item.get("z", 0.0)),
                        "visibility": float(item.get("visibility", 1.0)),
                    }
                )
            except (KeyError, TypeError, ValueError):
                continue
        return normalized

    def _positive_float(self, value: Any) -> Optional[float]:
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return None
        return numeric if numeric > 0 else None

    def _calculate_bmi(self, subject: Dict[str, Any]) -> Optional[float]:
        height_cm = self._positive_float(subject.get("heightCm"))
        weight_kg = self._positive_float(subject.get("weightKg"))
        if height_cm is None or weight_kg is None:
            return None
        height_m = height_cm / 100.0
        return round(weight_kg / (height_m * height_m), 2)

    def _camera_calibration_status(self, camera_calibration: Optional[Dict[str, Any]]) -> str:
        if not isinstance(camera_calibration, dict) or not camera_calibration:
            return "missing"
        status = camera_calibration.get("profileStatus") or camera_calibration.get("profile_status")
        if isinstance(status, str) and status.strip():
            return status.strip().lower()
        views = camera_calibration.get("views")
        if not isinstance(views, list) or not views:
            return "missing"
        calibrated = [view for view in views if isinstance(view, dict) and view.get("isCalibrated")]
        if len(calibrated) == len(views):
            return "calibrated"
        return "partial" if calibrated else "uncalibrated"

    def _shape_priors(self, subject: Dict[str, Any], bmi: Optional[float]) -> Dict[str, Any]:
        sex = str(subject.get("sex") or "").lower()
        build = "average"
        if bmi is not None:
            if bmi < 18.5:
                build = "lean"
            elif bmi >= 30:
                build = "high_bmi"
            elif bmi >= 25:
                build = "solid"

        return {
            "height_cm": subject.get("heightCm"),
            "weight_kg": subject.get("weightKg"),
            "bmi": bmi,
            "sex": subject.get("sex"),
            "build": build,
            "shoulder_width_multiplier": 1.06 if ("m" in sex or "uomo" in sex) else 0.96 if ("f" in sex or "donna" in sex) else 1.0,
            "anny_gender": 0.86 if ("m" in sex or "uomo" in sex) else 0.14 if ("f" in sex or "donna" in sex) else 0.5,
            "anny_height": self._scale_to_unit(subject.get("heightCm"), 145.0, 200.0, 0.5),
            "anny_weight": self._scale_to_unit(subject.get("weightKg"), 45.0, 120.0, 0.5),
            "anny_muscle": 0.58 if build in ("solid", "high_bmi") else 0.46 if build == "lean" else 0.5,
            "anny_proportions": 0.5,
        }

    def _scale_to_unit(self, value: Any, low: float, high: float, fallback: float) -> float:
        numeric = self._positive_float(value)
        if numeric is None or high <= low:
            return fallback
        return max(0.0, min(1.0, (numeric - low) / (high - low)))

    def _get_native_model(self) -> Any:
        if self._model is not None:
            return self._model
        if not self.available or self._anny is None:
            raise RuntimeError(self.init_error or "anny package unavailable")

        import contextlib
        import io

        topology = os.getenv("ANNY_TOPOLOGY", "notoes_collapse5pc")
        rig = os.getenv("ANNY_RIG", "default-noeyes-notongue-noexpression-notoes-nohands-nobreasts")
        with contextlib.redirect_stdout(io.StringIO()):
            self._model = self._anny.create_fullbody_model(
                rig=rig,
                topology=topology,
                local_changes=False,
                remove_unattached_vertices=True,
                triangulate_faces=True,
                default_pose_parameterization="root_relative_world",
                extrapolate_phenotypes=True,
                all_phenotypes=False,
            )
        return self._model

    def _build_native_anny_obj(
        self,
        points: Dict[int, Tuple[float, float, float]],
        shape_priors: Dict[str, Any],
    ) -> Tuple[Optional[str], str, Optional[str]]:
        try:
            model = self._get_native_model()
            torch = self._torch
            if torch is None:
                raise RuntimeError("torch unavailable")

            phenotype_kwargs = self._native_phenotype_kwargs(model, shape_priors)
            with torch.no_grad():
                output = model(
                    pose_parameters=None,
                    phenotype_kwargs=phenotype_kwargs,
                    return_bone_ends=True,
                )
            vertices = output["vertices"][0].detach().cpu().tolist()
            faces = model.faces.detach().cpu().tolist()
            vertices = self._native_vertices_to_scene(vertices)
            vertices = self._align_vertices_to_landmarks(vertices, points)
            return self._to_obj(vertices, faces, object_name="AnnyNative"), "anny_native", None
        except Exception as exc:
            self._native_error = str(exc)
            return None, "procedural_bootstrap", str(exc)

    def _native_phenotype_kwargs(self, model: Any, shape_priors: Dict[str, Any]) -> Dict[str, Any]:
        torch = self._torch
        if torch is None:
            raise RuntimeError("torch unavailable")
        dtype = model.dtype
        device = model.device
        return {
            "gender": torch.tensor([shape_priors["anny_gender"]], dtype=dtype, device=device),
            "height": torch.tensor([shape_priors["anny_height"]], dtype=dtype, device=device),
            "weight": torch.tensor([shape_priors["anny_weight"]], dtype=dtype, device=device),
            "muscle": torch.tensor([shape_priors["anny_muscle"]], dtype=dtype, device=device),
            "proportions": torch.tensor([shape_priors["anny_proportions"]], dtype=dtype, device=device),
        }

    def _native_coordinate_frame(self) -> str:
        return os.getenv("ANNY_NATIVE_COORDINATE_FRAME", "z_up").strip().lower()

    def _native_vertices_to_scene(self, vertices: List[List[float]]) -> List[List[float]]:
        coordinate_frame = self._native_coordinate_frame()
        if coordinate_frame in ("raw", "anny", "none"):
            return vertices
        if coordinate_frame in ("z_up", "z-up", "zup"):
            return [[float(vertex[0]), float(vertex[2]), -float(vertex[1])] for vertex in vertices]
        if coordinate_frame in ("z_up_forward", "z-up-forward"):
            return [[float(vertex[0]), float(vertex[2]), float(vertex[1])] for vertex in vertices]
        return vertices

    def _align_vertices_to_landmarks(
        self,
        vertices: List[List[float]],
        points: Dict[int, Tuple[float, float, float]],
    ) -> List[List[float]]:
        if not vertices or not points:
            return vertices

        ys = [point[1] for point in points.values()]
        xs = [point[0] for point in points.values()]
        zs = [point[2] for point in points.values()]
        target_height = max(ys) - min(ys)
        if target_height <= 0:
            return vertices

        mesh_min_x = min(vertex[0] for vertex in vertices)
        mesh_max_x = max(vertex[0] for vertex in vertices)
        mesh_min_y = min(vertex[1] for vertex in vertices)
        mesh_max_y = max(vertex[1] for vertex in vertices)
        mesh_min_z = min(vertex[2] for vertex in vertices)
        mesh_max_z = max(vertex[2] for vertex in vertices)
        mesh_height = mesh_max_y - mesh_min_y
        if mesh_height <= 0:
            return vertices

        scale = target_height / mesh_height
        mesh_center_x = (mesh_min_x + mesh_max_x) / 2.0
        mesh_center_z = (mesh_min_z + mesh_max_z) / 2.0
        target_center_x = (min(xs) + max(xs)) / 2.0
        target_center_z = (min(zs) + max(zs)) / 2.0
        translation = (
            target_center_x - (mesh_center_x * scale),
            min(ys) - (mesh_min_y * scale),
            target_center_z - (mesh_center_z * scale),
        )
        return [
            [
                (vertex[0] * scale) + translation[0],
                (vertex[1] * scale) + translation[1],
                (vertex[2] * scale) + translation[2],
            ]
            for vertex in vertices
        ]

    def _to_obj(self, vertices: List[List[float]], faces: List[List[int]], object_name: str) -> str:
        lines = [f"# {object_name} mesh", f"o {object_name}"]
        for vertex in vertices:
            lines.append(f"v {float(vertex[0]):.6f} {float(vertex[1]):.6f} {float(vertex[2]):.6f}")
        for face in faces:
            if len(face) < 3:
                continue
            indices = [int(index) + 1 for index in face]
            for i in range(1, len(indices) - 1):
                lines.append(f"f {indices[0]} {indices[i]} {indices[i + 1]}")
        return "\n".join(lines)

    def _landmark_points(self, landmarks: List[Dict[str, float]]) -> Dict[int, Tuple[float, float, float]]:
        points: Dict[int, Tuple[float, float, float]] = {}
        for index, landmark in enumerate(landmarks):
            if landmark.get("visibility", 1.0) < 0.25:
                continue
            x = (landmark["x"] - 0.5) * 2.25
            y = (0.55 - landmark["y"]) * 3.2 + 1.25
            z = -landmark["z"] * 1.5
            points[index] = (x, y, z)
        return points

    def _build_landmark_body_obj(
        self,
        points: Dict[int, Tuple[float, float, float]],
        subject: Dict[str, Any],
        bmi: Optional[float],
    ) -> str:
        if not points:
            points = self._default_pose_points(subject)

        shoulder_width = self._distance(points.get(11), points.get(12)) or 0.82
        bmi_scale = 1.0 if bmi is None else max(0.82, min(1.24, 0.9 + ((bmi - 22.0) * 0.018)))
        sex = str(subject.get("sex") or "").lower()
        sex_scale = 1.05 if ("m" in sex or "uomo" in sex) else 0.96 if ("f" in sex or "donna" in sex) else 1.0
        build = bmi_scale * sex_scale

        torso_radius = max(0.18, min(0.36, shoulder_width * 0.28 * build))
        arm_radius = max(0.055, min(0.14, shoulder_width * 0.09 * build))
        leg_radius = max(0.07, min(0.18, shoulder_width * 0.115 * build))
        head_radius = max(0.20, min(0.34, shoulder_width * 0.24))

        vertices: List[Tuple[float, float, float]] = []
        faces: List[Tuple[int, int, int]] = []

        def add_capsule(start: Optional[Tuple[float, float, float]], end: Optional[Tuple[float, float, float]], radius: float, segments: int = 14) -> None:
            if not start or not end:
                return
            self._append_capsule(vertices, faces, start, end, radius, segments)

        shoulder_center = self._midpoint(points.get(11), points.get(12))
        hip_center = self._midpoint(points.get(23), points.get(24))
        neck = self._offset(shoulder_center, (0.0, 0.18, 0.0))
        head = points.get(0) or self._offset(neck, (0.0, 0.28, 0.0))

        add_capsule(shoulder_center, hip_center, torso_radius)
        add_capsule(neck, head, arm_radius * 0.8)
        if head:
            self._append_uv_sphere(vertices, faces, head, head_radius)

        for start, end, radius in (
            (points.get(11), points.get(13), arm_radius),
            (points.get(13), points.get(15), arm_radius * 0.82),
            (points.get(12), points.get(14), arm_radius),
            (points.get(14), points.get(16), arm_radius * 0.82),
            (points.get(23), points.get(25), leg_radius),
            (points.get(25), points.get(27), leg_radius * 0.82),
            (points.get(27), points.get(31), leg_radius * 0.62),
            (points.get(24), points.get(26), leg_radius),
            (points.get(26), points.get(28), leg_radius * 0.82),
            (points.get(28), points.get(32), leg_radius * 0.62),
        ):
            add_capsule(start, end, radius)

        lines = ["# Anny-compatible anthropometric landmark mesh", "o AnnyBootstrap"]
        for vertex in vertices:
            lines.append(f"v {vertex[0]:.6f} {vertex[1]:.6f} {vertex[2]:.6f}")
        for face in faces:
            lines.append(f"f {face[0]} {face[1]} {face[2]}")
        return "\n".join(lines)

    def _default_pose_points(self, subject: Dict[str, Any]) -> Dict[int, Tuple[float, float, float]]:
        height_cm = self._positive_float(subject.get("heightCm")) or 170.0
        scale = max(0.88, min(1.15, height_cm / 170.0))
        return {
            0: (0.0, 2.45 * scale, 0.0),
            11: (-0.42 * scale, 1.85 * scale, 0.0),
            12: (0.42 * scale, 1.85 * scale, 0.0),
            13: (-0.78 * scale, 1.20 * scale, 0.0),
            14: (0.78 * scale, 1.20 * scale, 0.0),
            15: (-0.92 * scale, 0.58 * scale, 0.0),
            16: (0.92 * scale, 0.58 * scale, 0.0),
            23: (-0.28 * scale, 0.70 * scale, 0.0),
            24: (0.28 * scale, 0.70 * scale, 0.0),
            25: (-0.30 * scale, -0.20 * scale, 0.0),
            26: (0.30 * scale, -0.20 * scale, 0.0),
            27: (-0.30 * scale, -1.05 * scale, 0.0),
            28: (0.30 * scale, -1.05 * scale, 0.0),
            31: (-0.32 * scale, -1.23 * scale, 0.18 * scale),
            32: (0.32 * scale, -1.23 * scale, 0.18 * scale),
        }

    def _append_capsule(
        self,
        vertices: List[Tuple[float, float, float]],
        faces: List[Tuple[int, int, int]],
        start: Tuple[float, float, float],
        end: Tuple[float, float, float],
        radius: float,
        segments: int,
    ) -> None:
        axis = self._subtract(end, start)
        length = self._norm(axis)
        if length < 0.05:
            return
        direction = self._scale(axis, 1.0 / length)
        helper = (0.0, 1.0, 0.0) if abs(direction[1]) < 0.92 else (1.0, 0.0, 0.0)
        normal = self._normalize(self._cross(direction, helper))
        binormal = self._normalize(self._cross(direction, normal))
        start_index = len(vertices) + 1

        for center in (start, end):
            for i in range(segments):
                angle = (2.0 * math.pi * i) / segments
                radial = self._add(self._scale(normal, math.cos(angle) * radius), self._scale(binormal, math.sin(angle) * radius))
                vertices.append(self._add(center, radial))

        for i in range(segments):
            n = (i + 1) % segments
            a = start_index + i
            b = start_index + n
            c = start_index + segments + i
            d = start_index + segments + n
            faces.append((a, c, b))
            faces.append((b, c, d))

        start_cap = len(vertices) + 1
        vertices.append(start)
        end_cap = len(vertices) + 1
        vertices.append(end)
        for i in range(segments):
            n = (i + 1) % segments
            faces.append((start_cap, start_index + n, start_index + i))
            faces.append((end_cap, start_index + segments + i, start_index + segments + n))

    def _append_uv_sphere(
        self,
        vertices: List[Tuple[float, float, float]],
        faces: List[Tuple[int, int, int]],
        center: Tuple[float, float, float],
        radius: float,
        rings: int = 8,
        segments: int = 14,
    ) -> None:
        start_index = len(vertices) + 1
        for ring in range(rings + 1):
            phi = math.pi * ring / rings
            for segment in range(segments):
                theta = 2.0 * math.pi * segment / segments
                vertices.append(
                    (
                        center[0] + radius * math.sin(phi) * math.cos(theta),
                        center[1] + radius * math.cos(phi),
                        center[2] + radius * math.sin(phi) * math.sin(theta),
                    )
                )
        for ring in range(rings):
            for segment in range(segments):
                n = (segment + 1) % segments
                a = start_index + (ring * segments) + segment
                b = start_index + (ring * segments) + n
                c = start_index + ((ring + 1) * segments) + segment
                d = start_index + ((ring + 1) * segments) + n
                faces.append((a, c, b))
                faces.append((b, c, d))

    def _distance(self, a: Optional[Tuple[float, float, float]], b: Optional[Tuple[float, float, float]]) -> Optional[float]:
        if not a or not b:
            return None
        return self._norm(self._subtract(a, b))

    def _midpoint(self, a: Optional[Tuple[float, float, float]], b: Optional[Tuple[float, float, float]]) -> Optional[Tuple[float, float, float]]:
        if not a or not b:
            return None
        return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0, (a[2] + b[2]) / 2.0)

    def _offset(self, a: Optional[Tuple[float, float, float]], delta: Tuple[float, float, float]) -> Optional[Tuple[float, float, float]]:
        return self._add(a, delta) if a else None

    def _add(self, a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
        return (a[0] + b[0], a[1] + b[1], a[2] + b[2])

    def _subtract(self, a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
        return (a[0] - b[0], a[1] - b[1], a[2] - b[2])

    def _scale(self, a: Tuple[float, float, float], factor: float) -> Tuple[float, float, float]:
        return (a[0] * factor, a[1] * factor, a[2] * factor)

    def _norm(self, a: Tuple[float, float, float]) -> float:
        return math.sqrt((a[0] * a[0]) + (a[1] * a[1]) + (a[2] * a[2]))

    def _normalize(self, a: Tuple[float, float, float]) -> Tuple[float, float, float]:
        length = self._norm(a)
        return (1.0, 0.0, 0.0) if length == 0 else self._scale(a, 1.0 / length)

    def _cross(self, a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
        return (
            (a[1] * b[2]) - (a[2] * b[1]),
            (a[2] * b[0]) - (a[0] * b[2]),
            (a[0] * b[1]) - (a[1] * b[0]),
        )


anny_fitter = AnnyFitter()
