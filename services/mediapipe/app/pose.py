from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
import json
import os
import numpy as np
import logging
import urllib.request
import cv2

logger = logging.getLogger(__name__)
VISIBILITY_THRESHOLD = 0.65
FRONTAL_TILT_GREEN_MAX_DEG = 2.0
FRONTAL_TILT_YELLOW_MAX_DEG = 5.0
LATERAL_CVA_YELLOW_MIN_DEG = 45.0
LATERAL_CVA_GREEN_MIN_DEG = 53.0
LATERAL_TRUNK_LEAN_GREEN_MAX_DEG = 2.0
LATERAL_TRUNK_LEAN_YELLOW_MAX_DEG = 5.0
FRONTAL_HEAD_TILT_GREEN_MAX_DEG = 3.0
FRONTAL_HEAD_TILT_YELLOW_MAX_DEG = 6.0
FRONTAL_KNEE_DEVIATION_GREEN_MAX_DEG = 8.0
FRONTAL_KNEE_DEVIATION_YELLOW_MAX_DEG = 15.0
MIN_VALID_VISIBLE_LANDMARKS = 8
MIN_LATERAL_CHAIN_VISIBLE_POINTS = 3
POSTURE_COMPLETE = "complete"
POSTURE_UPPER_BODY = "upper_body"

try:
    import mediapipe as mp  # type: ignore
    from mediapipe.tasks import python
    from mediapipe.tasks.python import vision
except Exception as e:
    import traceback
    traceback.print_exc()
    print(f"Error importing mediapipe: {e}")
    mp = None


LANDMARK_NAMES = [
    "nose", "left_eye_inner", "left_eye", "left_eye_outer", "right_eye_inner",
    "right_eye", "right_eye_outer", "left_ear", "right_ear", "mouth_left",
    "mouth_right", "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
    "left_wrist", "right_wrist", "left_pinky", "right_pinky", "left_index",
    "right_index", "left_thumb", "right_thumb", "left_hip", "right_hip",
    "left_knee", "right_knee", "left_ankle", "right_ankle", "left_heel",
    "right_heel", "left_foot_index", "right_foot_index",
]

MODEL_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "models")
MODEL_FILE = os.path.join(MODEL_DIR, "pose_landmarker_heavy.task")
MODEL_URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_heavy/float16/1/pose_landmarker_heavy.task"


def download_model_if_needed() -> bool:
    if os.path.exists(MODEL_FILE):
        return True

    os.makedirs(MODEL_DIR, exist_ok=True)
    logger.info("Downloading pose landmarker model to %s...", MODEL_FILE)
    try:
        urllib.request.urlretrieve(MODEL_URL, MODEL_FILE)
        logger.info("Model downloaded successfully")
        return True
    except Exception as e:
        logger.error("Failed to download model: %s", e)
        return False


class PoseEstimator:
    def __init__(self) -> None:
        self.init_error = None
        self._landmarker = None

        if mp is None:
            logger.error("MediaPipe not available")
            self.init_error = "MediaPipe not available (import failed)"
            return

        try:
            if not download_model_if_needed():
                self.init_error = "Failed to download pose landmarker model"
                return

            base_options = mp.tasks.BaseOptions
            pose_landmarker = mp.tasks.vision.PoseLandmarker
            pose_landmarker_options = mp.tasks.vision.PoseLandmarkerOptions
            vision_running_mode = mp.tasks.vision.RunningMode

            options = pose_landmarker_options(
                base_options=base_options(model_asset_path=MODEL_FILE),
                running_mode=vision_running_mode.IMAGE,
                num_poses=1,
                min_pose_detection_confidence=0.5,
                min_pose_presence_confidence=0.5,
                min_tracking_confidence=0.5,
            )

            self._landmarker = pose_landmarker.create_from_options(options)
            logger.info("PoseEstimator initialized successfully with new Tasks API")
        except Exception as e:
            import traceback

            traceback.print_exc()
            self.init_error = f"Initialization error: {str(e)}"
            logger.error("PoseEstimator init failed: %s", e)
            self._landmarker = None

    def process(self, frame_bgr: np.ndarray) -> Tuple[Dict[str, dict], float, list]:
        if self._landmarker is None:
            raise RuntimeError(f"PoseEstimator not initialized. Error: {self.init_error}")

        frame_rgb = frame_bgr[..., ::-1].copy()
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
        result = self._landmarker.detect(mp_image)

        keypoints: Dict[str, dict] = {}
        landmarks_list = []
        quality = 0.0

        if result.pose_landmarks and len(result.pose_landmarks) > 0:
            lms = result.pose_landmarks[0]

            for kp in lms:
                landmarks_list.append({
                    "x": float(kp.x),
                    "y": float(kp.y),
                    "z": float(kp.z),
                    "visibility": float(kp.visibility) if hasattr(kp, "visibility") else 1.0,
                })

            count = min(len(lms), len(LANDMARK_NAMES))
            for index in range(count):
                kp = lms[index]
                vis = float(kp.visibility) if hasattr(kp, "visibility") else 1.0
                keypoints[LANDMARK_NAMES[index]] = {
                    "x": float(kp.x),
                    "y": float(kp.y),
                    "z": float(kp.z),
                    "visibility": vis,
                }
                quality += vis
            if count:
                quality /= count

        return keypoints, quality, landmarks_list

    def derive_angles(self, kps: Dict[str, dict]) -> Dict[str, Optional[float]]:
        def angle(a: str, b: str, c: str) -> Optional[float]:
            if a not in kps or b not in kps or c not in kps:
                return None
            if (
                kps[a]["visibility"] < VISIBILITY_THRESHOLD
                or kps[b]["visibility"] < VISIBILITY_THRESHOLD
                or kps[c]["visibility"] < VISIBILITY_THRESHOLD
            ):
                return None

            point_a = np.array([kps[a]["x"], kps[a]["y"]], dtype=float)
            point_b = np.array([kps[b]["x"], kps[b]["y"]], dtype=float)
            point_c = np.array([kps[c]["x"], kps[c]["y"]], dtype=float)
            ba = point_a - point_b
            bc = point_c - point_b
            numerator = float(np.dot(ba, bc))
            denominator = float(np.linalg.norm(ba) * np.linalg.norm(bc) + 1e-6)
            cosine = np.clip(numerator / denominator, -1.0, 1.0)
            return float(np.degrees(np.arccos(cosine)))

        return {
            "left_elbow": angle("left_shoulder", "left_elbow", "left_wrist"),
            "right_elbow": angle("right_shoulder", "right_elbow", "right_wrist"),
            "left_knee": angle("left_hip", "left_knee", "left_ankle"),
            "right_knee": angle("right_hip", "right_knee", "right_ankle"),
        }

    def _visible_point(self, kps: Dict[str, dict], name: str) -> Optional[dict]:
        point = kps.get(name)
        if not point:
            return None
        if float(point.get("visibility", 0.0)) < VISIBILITY_THRESHOLD:
            return None
        return point

    def _distance(self, point_a: dict, point_b: dict) -> float:
        return float(np.linalg.norm(np.array([point_a["x"], point_a["y"]]) - np.array([point_b["x"], point_b["y"]])))

    def _midpoint(self, point_a: dict, point_b: dict) -> dict:
        return {
            "x": float((point_a["x"] + point_b["x"]) / 2.0),
            "y": float((point_a["y"] + point_b["y"]) / 2.0),
            "z": float((point_a.get("z", 0.0) + point_b.get("z", 0.0)) / 2.0),
            "visibility": float(min(point_a.get("visibility", 1.0), point_b.get("visibility", 1.0))),
        }

    def _offset_pct(self, a: float, b: float, normalizer: float) -> float:
        if normalizer <= 1e-6:
            return 0.0
        return abs(a - b) / normalizer * 100.0

    def _angle_from_vertical(self, top: dict, bottom: dict) -> float:
        dx = float(top["x"] - bottom["x"])
        dy = float(bottom["y"] - top["y"])
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            return 0.0
        return abs(float(np.degrees(np.arctan2(dx, dy if abs(dy) > 1e-6 else 1e-6))))

    def _angle_from_horizontal(self, left: dict, right: dict) -> float:
        dx = abs(float(right["x"] - left["x"]))
        dy = float(right["y"] - left["y"])
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            return 0.0
        return abs(float(np.degrees(np.arctan2(dy, dx if abs(dx) > 1e-6 else 1e-6))))

    def _joint_angle(self, a: dict, b: dict, c: dict) -> float:
        point_a = np.array([a["x"], a["y"]], dtype=float)
        point_b = np.array([b["x"], b["y"]], dtype=float)
        point_c = np.array([c["x"], c["y"]], dtype=float)
        ba = point_a - point_b
        bc = point_c - point_b
        denominator = float(np.linalg.norm(ba) * np.linalg.norm(bc))
        if denominator <= 1e-6:
            return 180.0
        cosine = np.clip(float(np.dot(ba, bc)) / denominator, -1.0, 1.0)
        return float(np.degrees(np.arccos(cosine)))

    def _craniovertebral_angle(self, ear: dict, shoulder: dict) -> float:
        dx = abs(float(ear["x"] - shoulder["x"]))
        dy = abs(float(shoulder["y"] - ear["y"]))
        if dx < 1e-6 and dy < 1e-6:
            return 90.0
        return float(np.degrees(np.arctan2(dy, dx if dx > 1e-6 else 1e-6)))

    def _severity(self, value: float, yellow_threshold: float, red_threshold: float) -> str:
        if value >= red_threshold:
            return "red"
        if value >= yellow_threshold:
            return "yellow"
        return "green"

    def _severity_reverse(self, value: float, yellow_min: float, green_min: float) -> str:
        if value < yellow_min:
            return "red"
        if value < green_min:
            return "yellow"
        return "green"

    def _metric(self, label: str, value: float, unit: str, severity: str, direction: Optional[str] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "label": label,
            "value": round(float(value), 2),
            "unit": unit,
            "severity": severity,
        }
        if direction:
            payload["direction"] = direction
        return payload

    def _score_percent_from_severities(self, severities: List[str], visibility_factor: float = 1.0) -> int:
        if not severities:
            return 0

        severity_points = {"green": 100.0, "yellow": 62.0, "red": 18.0}
        base = sum(severity_points.get(severity, 0.0) for severity in severities) / len(severities)
        red_count = severities.count("red")
        yellow_count = severities.count("yellow")
        penalty = (max(0, red_count - 1) * 8.0) + (max(0, yellow_count - 1) * 3.0)
        adjusted = (base - penalty) * max(0.0, min(1.0, visibility_factor))
        return int(round(max(0.0, min(100.0, adjusted))))

    def _score_percent_from_motion(self, max_elbow_flexion: float, avg_angles: Dict[str, float], valid_frames: int, processed_frames: int) -> int:
        if not avg_angles or max_elbow_flexion <= 0:
            return 0

        motion_percent = max(0.0, min(100.0, (max_elbow_flexion / 135.0) * 100.0))
        frame_support = (valid_frames / processed_frames) if processed_frames > 0 else 0.0
        support_factor = max(0.35, min(1.0, frame_support))
        return int(round(max(0.0, min(100.0, motion_percent * support_factor))))

    def _pick_profile_side(self, kps: Dict[str, dict], view: str) -> str:
        normalized = (view or "").lower()
        if normalized in {"left", "right"}:
            return normalized

        left_score = sum(float(kps.get(name, {}).get("visibility", 0.0)) for name in ["left_ear", "left_shoulder", "left_hip", "left_ankle"])
        right_score = sum(float(kps.get(name, {}).get("visibility", 0.0)) for name in ["right_ear", "right_shoulder", "right_hip", "right_ankle"])
        return "left" if left_score >= right_score else "right"

    def _visible_keypoint_summary(self, kps: Dict[str, dict]) -> Dict[str, Dict[str, float]]:
        summary: Dict[str, Dict[str, float]] = {}
        for name, point in kps.items():
            visibility = float(point.get("visibility", 0.0))
            if visibility < VISIBILITY_THRESHOLD:
                continue
            summary[name] = {
                "x": round(float(point.get("x", 0.0)), 4),
                "y": round(float(point.get("y", 0.0)), 4),
                "z": round(float(point.get("z", 0.0)), 4),
                "visibility": round(visibility, 4),
            }
        return summary

    def _visibility_score_for_names(self, kps: Dict[str, dict], names: List[str]) -> float:
        if not names:
            return 0.0
        return float(sum(float(kps.get(name, {}).get("visibility", 0.0)) for name in names) / len(names))

    def _has_enough_visible_pose(self, kps: Dict[str, dict], view: Optional[str], global_quality: float) -> bool:
        visible_count = sum(
            1
            for point in kps.values()
            if float(point.get("visibility", 0.0)) >= VISIBILITY_THRESHOLD
        )
        if visible_count >= MIN_VALID_VISIBLE_LANDMARKS and global_quality >= 0.35:
            return True

        normalized_view = (view or "front").lower()
        if normalized_view == "front":
            core_names = ["left_shoulder", "right_shoulder", "left_hip", "right_hip", "left_knee", "right_knee"]
            core_visible = sum(1 for name in core_names if self._visible_point(kps, name))
            return core_visible >= 4

        side = self._pick_profile_side(kps, normalized_view)
        chain_names = [f"{side}_ear", f"{side}_shoulder", f"{side}_hip", f"{side}_knee", f"{side}_ankle"]
        chain_visible = sum(1 for name in chain_names if self._visible_point(kps, name))
        return chain_visible >= MIN_LATERAL_CHAIN_VISIBLE_POINTS

    def _median_keypoints(self, frames: List[Dict[str, dict]]) -> Dict[str, dict]:
        aggregated: Dict[str, dict] = {}
        for name in LANDMARK_NAMES:
            samples = [
                frame[name]
                for frame in frames
                if name in frame and float(frame[name].get("visibility", 0.0)) >= 0.30
            ]
            if not samples:
                continue

            aggregated[name] = {
                "x": float(np.median([float(sample.get("x", 0.0)) for sample in samples])),
                "y": float(np.median([float(sample.get("y", 0.0)) for sample in samples])),
                "z": float(np.median([float(sample.get("z", 0.0)) for sample in samples])),
                "visibility": float(np.median([float(sample.get("visibility", 0.0)) for sample in samples])),
            }
        return aggregated

    def _landmarks_from_keypoints(self, kps: Dict[str, dict]) -> List[dict]:
        landmarks: List[dict] = []
        for name in LANDMARK_NAMES:
            point = kps.get(name)
            if not point:
                landmarks.append({"x": 0.0, "y": 0.0, "z": 0.0, "visibility": 0.0})
                continue
            landmarks.append({
                "x": float(point.get("x", 0.0)),
                "y": float(point.get("y", 0.0)),
                "z": float(point.get("z", 0.0)),
                "visibility": float(point.get("visibility", 0.0)),
            })
        return landmarks

    def _posture_required_keypoints(self, view: str, mode: str, kps: Dict[str, dict]) -> List[str]:
        if mode == POSTURE_UPPER_BODY:
            return [
                "nose",
                "left_ear",
                "right_ear",
                "left_shoulder",
                "right_shoulder",
                "left_hip",
                "right_hip",
            ]

        if view == "front":
            return [
                "left_shoulder",
                "right_shoulder",
                "left_hip",
                "right_hip",
                "left_knee",
                "right_knee",
                "left_ankle",
                "right_ankle",
                "left_heel",
                "right_heel",
                "left_foot_index",
                "right_foot_index",
            ]

        side = self._pick_profile_side(kps, view)
        return [
            f"{side}_ear",
            f"{side}_shoulder",
            f"{side}_hip",
            f"{side}_knee",
            f"{side}_ankle",
            f"{side}_heel",
            f"{side}_foot_index",
        ]

    def derive_static_posture(self, kps: Dict[str, dict], view: Optional[str], mode: str = POSTURE_COMPLETE) -> Dict[str, Any]:
        # Heuristic static posture scoring based on standard visual posture assessment:
        # frontal symmetry of shoulders/pelvis and profile alignment of ear-shoulder-hip-ankle.
        normalized_view = (view or "front").lower()
        normalized_mode = POSTURE_UPPER_BODY if mode == POSTURE_UPPER_BODY else POSTURE_COMPLETE
        metrics: Dict[str, Dict[str, Any]] = {}
        findings: List[str] = []
        severities: List[str] = []
        required_keypoints = self._posture_required_keypoints(normalized_view, normalized_mode, kps)
        missing_required = [name for name in required_keypoints if not self._visible_point(kps, name)]
        visible_required_count = len(required_keypoints) - len(missing_required)
        coverage_factor = (visible_required_count / len(required_keypoints)) if required_keypoints else 0.0

        def register_metric(key: str, label: str, value: float, unit: str, severity: str, finding: Optional[str] = None, direction: Optional[str] = None) -> None:
            metrics[key] = self._metric(label, value, unit, severity, direction)
            severities.append(severity)
            if finding and severity != "green":
                findings.append(finding)

        if normalized_view == "front":
            left_shoulder = self._visible_point(kps, "left_shoulder")
            right_shoulder = self._visible_point(kps, "right_shoulder")
            left_hip = self._visible_point(kps, "left_hip")
            right_hip = self._visible_point(kps, "right_hip")
            left_ear = self._visible_point(kps, "left_ear")
            right_ear = self._visible_point(kps, "right_ear")
            left_knee = self._visible_point(kps, "left_knee")
            right_knee = self._visible_point(kps, "right_knee")
            left_ankle = self._visible_point(kps, "left_ankle")
            right_ankle = self._visible_point(kps, "right_ankle")
            nose = self._visible_point(kps, "nose")

            body_width = 0.0
            if left_shoulder and right_shoulder:
                body_width = max(body_width, self._distance(left_shoulder, right_shoulder))
            if left_hip and right_hip:
                body_width = max(body_width, self._distance(left_hip, right_hip))
            body_width = max(body_width, 1e-3)

            if left_shoulder and right_shoulder:
                shoulder_tilt = self._angle_from_horizontal(left_shoulder, right_shoulder)
                severity = self._severity(shoulder_tilt, FRONTAL_TILT_GREEN_MAX_DEG, FRONTAL_TILT_YELLOW_MAX_DEG)
                lower_side = "sinistra" if left_shoulder["y"] > right_shoulder["y"] else "destra"
                register_metric(
                    "shoulder_tilt_deg",
                    "Tilt spalle",
                    shoulder_tilt,
                    "deg",
                    severity,
                    f"Asimmetria delle spalle con lato {lower_side} piu basso." if severity != "green" else None,
                    lower_side,
                )

            if left_ear and right_ear:
                head_tilt = self._angle_from_horizontal(left_ear, right_ear)
                severity = self._severity(
                    head_tilt,
                    FRONTAL_HEAD_TILT_GREEN_MAX_DEG,
                    FRONTAL_HEAD_TILT_YELLOW_MAX_DEG,
                )
                lower_side = "sinistra" if left_ear["y"] > right_ear["y"] else "destra"
                register_metric(
                    "head_tilt_deg",
                    "Tilt capo",
                    head_tilt,
                    "deg",
                    severity,
                    f"Inclinazione del capo con lato {lower_side} piu basso." if severity != "green" else None,
                    lower_side,
                )

            if left_hip and right_hip:
                pelvic_obliquity = self._angle_from_horizontal(left_hip, right_hip)
                severity = self._severity(pelvic_obliquity, FRONTAL_TILT_GREEN_MAX_DEG, FRONTAL_TILT_YELLOW_MAX_DEG)
                lower_side = "sinistra" if left_hip["y"] > right_hip["y"] else "destra"
                register_metric(
                    "pelvic_obliquity_deg",
                    "Obliquita bacino",
                    pelvic_obliquity,
                    "deg",
                    severity,
                    f"Bacino inclinato con lato {lower_side} piu basso." if severity != "green" else None,
                    lower_side,
                )

            if left_shoulder and right_shoulder and left_hip and right_hip:
                shoulder_mid = self._midpoint(left_shoulder, right_shoulder)
                hip_mid = self._midpoint(left_hip, right_hip)
                trunk_axis = self._angle_from_vertical(shoulder_mid, hip_mid)
                severity = self._severity(trunk_axis, FRONTAL_TILT_GREEN_MAX_DEG, FRONTAL_TILT_YELLOW_MAX_DEG)
                lean_side = "sinistra" if shoulder_mid["x"] < hip_mid["x"] else "destra"
                register_metric(
                    "trunk_axis_deg",
                    "Asse tronco",
                    trunk_axis,
                    "deg",
                    severity,
                    f"Asse del tronco inclinato verso {lean_side}." if severity != "green" else None,
                    lean_side,
                )

                trunk_shift = self._offset_pct(shoulder_mid["x"], hip_mid["x"], body_width)
                severity = self._severity(trunk_shift, 4.0, 8.0)
                shift_side = "sinistra" if shoulder_mid["x"] < hip_mid["x"] else "destra"
                register_metric(
                    "trunk_shift_pct",
                    "Traslazione tronco",
                    trunk_shift,
                    "%",
                    severity,
                    f"Tronco traslato verso {shift_side} rispetto al bacino." if severity != "green" else None,
                    shift_side,
                )

                if nose:
                    head_shift = self._offset_pct(nose["x"], hip_mid["x"], body_width)
                    severity = self._severity(head_shift, 4.0, 8.0)
                    shift_side = "sinistra" if nose["x"] < hip_mid["x"] else "destra"
                    register_metric(
                        "head_shift_pct",
                        "Centratura capo",
                        head_shift,
                        "%",
                        severity,
                        f"Capo decentrato verso {shift_side} rispetto al bacino." if severity != "green" else None,
                        shift_side,
                    )

            if normalized_mode == POSTURE_COMPLETE and left_hip and left_knee and left_ankle:
                knee_angle = self._joint_angle(left_hip, left_knee, left_ankle)
                knee_deviation = abs(180.0 - knee_angle)
                severity = self._severity(
                    knee_deviation,
                    FRONTAL_KNEE_DEVIATION_GREEN_MAX_DEG,
                    FRONTAL_KNEE_DEVIATION_YELLOW_MAX_DEG,
                )
                reference_x = (left_hip["x"] + left_ankle["x"]) / 2.0
                direction = "valgo" if left_knee["x"] > reference_x else "varo"
                register_metric(
                    "left_knee_frontal_deviation_deg",
                    "Deviazione ginocchio sinistro",
                    knee_deviation,
                    "deg",
                    severity,
                    f"Possibile {direction} del ginocchio sinistro sul piano frontale." if severity != "green" else None,
                    direction,
                )

            if normalized_mode == POSTURE_COMPLETE and right_hip and right_knee and right_ankle:
                knee_angle = self._joint_angle(right_hip, right_knee, right_ankle)
                knee_deviation = abs(180.0 - knee_angle)
                severity = self._severity(
                    knee_deviation,
                    FRONTAL_KNEE_DEVIATION_GREEN_MAX_DEG,
                    FRONTAL_KNEE_DEVIATION_YELLOW_MAX_DEG,
                )
                reference_x = (right_hip["x"] + right_ankle["x"]) / 2.0
                direction = "valgo" if right_knee["x"] < reference_x else "varo"
                register_metric(
                    "right_knee_frontal_deviation_deg",
                    "Deviazione ginocchio destro",
                    knee_deviation,
                    "deg",
                    severity,
                    f"Possibile {direction} del ginocchio destro sul piano frontale." if severity != "green" else None,
                    direction,
                )
        else:
            side = self._pick_profile_side(kps, normalized_view)
            ear = self._visible_point(kps, f"{side}_ear")
            shoulder = self._visible_point(kps, f"{side}_shoulder")
            hip = self._visible_point(kps, f"{side}_hip")
            knee = self._visible_point(kps, f"{side}_knee")
            ankle = self._visible_point(kps, f"{side}_ankle")

            torso_height = self._distance(shoulder, hip) if shoulder and hip else 0.0
            torso_height = max(torso_height, 1e-3)

            if shoulder and hip:
                trunk_lean = self._angle_from_vertical(shoulder, hip)
                severity = self._severity(trunk_lean, LATERAL_TRUNK_LEAN_GREEN_MAX_DEG, LATERAL_TRUNK_LEAN_YELLOW_MAX_DEG)
                direction = "avanti" if shoulder["x"] > hip["x"] else "indietro"
                register_metric(
                    "trunk_lean_deg",
                    "Inclinazione tronco",
                    trunk_lean,
                    "deg",
                    severity,
                    f"Tronco inclinato in avanti." if severity != "green" and direction == "avanti" else ("Tronco inclinato indietro." if severity != "green" else None),
                    direction,
                )

            if ear and shoulder:
                craniovertebral_angle = self._craniovertebral_angle(ear, shoulder)
                severity = self._severity_reverse(
                    craniovertebral_angle,
                    LATERAL_CVA_YELLOW_MIN_DEG,
                    LATERAL_CVA_GREEN_MIN_DEG,
                )
                direction = "avanti" if ear["x"] > shoulder["x"] else "indietro"
                register_metric(
                    "craniovertebral_angle_deg",
                    "Angolo cranio-vertebrale",
                    craniovertebral_angle,
                    "deg",
                    severity,
                    f"Capo proiettato in avanti rispetto alle spalle." if severity != "green" and direction == "avanti" else ("Capo arretrato rispetto alle spalle." if severity != "green" else None),
                    direction,
                )

            if normalized_mode == POSTURE_COMPLETE and hip and ankle:
                hip_stack = self._offset_pct(hip["x"], ankle["x"], torso_height)
                severity = self._severity(hip_stack, 10.0, 16.0)
                direction = "avanti" if hip["x"] > ankle["x"] else "indietro"
                register_metric(
                    "hip_stack_pct",
                    "Allineamento bacino-caviglia",
                    hip_stack,
                    "%",
                    severity,
                    f"Bacino non allineato sopra la base d'appoggio." if severity != "green" else None,
                    direction,
                )

            if normalized_mode == POSTURE_COMPLETE and knee and ankle:
                knee_stack = self._offset_pct(knee["x"], ankle["x"], torso_height)
                severity = self._severity(knee_stack, 8.0, 14.0)
                direction = "avanti" if knee["x"] > ankle["x"] else "indietro"
                register_metric(
                    "knee_stack_pct",
                    "Allineamento ginocchio-caviglia",
                    knee_stack,
                    "%",
                    severity,
                    f"Ginocchio non centrato rispetto alla caviglia." if severity != "green" else None,
                    direction,
                )

        if not metrics:
            return {
                "view": normalized_view,
                "score": 1,
                "score_percent": 0,
                "quality_label": "red",
                "summary": "Visibilita insufficiente per stimare la postura statica.",
                "findings": ["Acquisizione non sufficiente per valutare il bacino in modo affidabile."],
                "metrics": {},
                "assessment_type": normalized_mode,
                "required_keypoints": required_keypoints,
                "missing_required_keypoints": missing_required,
                "algorithm_version": "static_posture_v3",
            }

        score_percent = self._score_percent_from_severities(severities)
        if normalized_mode == POSTURE_COMPLETE and missing_required:
            lower_body_missing = [
                name
                for name in missing_required
                if any(token in name for token in ("knee", "ankle", "heel", "foot_index"))
            ]
            if lower_body_missing:
                if "Acquisizione incompleta: servono anche ginocchia, caviglie e piedi per la postura completa." not in findings:
                    findings.append("Acquisizione incompleta: servono anche ginocchia, caviglie e piedi per la postura completa.")
            else:
                findings.append("Acquisizione incompleta: alcuni landmark richiesti per la postura completa non sono visibili.")
            coverage_cap = int(round(max(0.35, coverage_factor) * 100.0))
            score_percent = min(max(score_percent, 12), coverage_cap)
            severities.append("red" if len(missing_required) >= 2 else "yellow")
        elif normalized_mode == POSTURE_UPPER_BODY:
            if missing_required:
                findings.append("Acquisizione upper body incompleta: servono capo, spalle, tronco e bacino visibili.")
                core_missing = [
                    name
                    for name in missing_required
                    if any(token in name for token in ("shoulder", "hip"))
                ]
                score_percent = min(score_percent, int(round(max(0.35, coverage_factor) * 100.0)))
                severities.append("red" if len(core_missing) >= 2 else "yellow")
            else:
                score_percent = int(round(max(0.0, min(100.0, score_percent))))

        if "red" in severities:
            score = 1
            quality_label = "red"
        elif "yellow" in severities:
            score = 2
            quality_label = "yellow"
        else:
            score = 3
            quality_label = "green"

        if normalized_mode == POSTURE_UPPER_BODY and quality_label == "green":
            summary = "Valutazione preliminare upper body complessivamente ben allineata in questa vista."
        elif normalized_mode == POSTURE_UPPER_BODY and quality_label == "yellow":
            summary = "La valutazione preliminare upper body mostra lievi compensi di capo, tronco o bacino."
        elif normalized_mode == POSTURE_UPPER_BODY:
            summary = "La valutazione preliminare upper body mostra alterazioni da approfondire clinicamente."
        elif quality_label == "green":
            summary = "Postura statica completa complessivamente ben allineata in questa vista."
        elif quality_label == "yellow":
            summary = "Sono presenti lievi compensi posturali statici, soprattutto a livello di tronco, bacino o arti inferiori."
        else:
            summary = "Si osservano alterazioni posturali statiche o acquisizione incompleta da approfondire clinicamente."

        return {
            "view": normalized_view,
            "score": score,
            "score_percent": score_percent,
            "quality_label": quality_label,
            "summary": summary,
            "findings": findings[:4],
            "metrics": metrics,
            "assessment_type": normalized_mode,
            "required_keypoints": required_keypoints,
            "missing_required_keypoints": missing_required,
            "ignored_keypoints": [
                "left_knee",
                "right_knee",
                "left_ankle",
                "right_ankle",
                "left_heel",
                "right_heel",
                "left_foot_index",
                "right_foot_index",
            ] if normalized_mode == POSTURE_UPPER_BODY else [],
            "algorithm_version": "static_posture_v3",
        }

    def process_video(self, video_path: str, view: Optional[str] = None) -> Dict[str, Any]:
        logger.info("Starting process_video for: %s", video_path)
        if self._landmarker is None:
            raise RuntimeError(f"PoseEstimator not initialized. Error: {self.init_error}")

        if not os.path.exists(video_path):
            logger.error("Video file does not exist: %s", video_path)
            return {
                "quality_label": "red",
                "score": 1,
                "score_percent": 0,
                "feedback": "Errore: file video non trovato",
                "angles": {},
                "average_keypoints": {},
                "landmarks": [],
                "warnings": [],
                "posture": {
                    "view": (view or "front").lower(),
                    "score": 1,
                    "score_percent": 0,
                    "quality_label": "red",
                    "summary": "Video non disponibile per l'analisi posturale.",
                    "findings": [],
                    "metrics": {},
                },
                "posture_upper_body": {
                    "view": (view or "front").lower(),
                    "score": 1,
                    "score_percent": 0,
                    "quality_label": "red",
                    "summary": "Video non disponibile per l'analisi posturale preliminare upper body.",
                    "findings": [],
                    "metrics": {},
                    "assessment_type": POSTURE_UPPER_BODY,
                },
            }

        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            logger.error("Failed to open video: %s", video_path)
            return {
                "quality_label": "red",
                "score": 1,
                "score_percent": 0,
                "feedback": "Errore nell'apertura del video",
                "angles": {},
                "average_keypoints": {},
                "landmarks": [],
                "warnings": [],
                "posture": {
                    "view": (view or "front").lower(),
                    "score": 1,
                    "score_percent": 0,
                    "quality_label": "red",
                    "summary": "Video non leggibile per l'analisi posturale.",
                    "findings": [],
                    "metrics": {},
                },
                "posture_upper_body": {
                    "view": (view or "front").lower(),
                    "score": 1,
                    "score_percent": 0,
                    "quality_label": "red",
                    "summary": "Video non leggibile per l'analisi posturale preliminare upper body.",
                    "findings": [],
                    "metrics": {},
                    "assessment_type": POSTURE_UPPER_BODY,
                },
            }

        all_keypoints: List[Dict[str, dict]] = []
        all_angles: List[Dict[str, Optional[float]]] = []
        all_postures: List[Dict[str, Any]] = []
        first_processing_error: Optional[str] = None
        frame_count = 0
        processed_frames = 0
        raw_total_frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        total_frames = int(raw_total_frames) if raw_total_frames and raw_total_frames > 0 else None
        frame_stride = 5
        logger.info(
            "Video opened. Total frames: %s | sampling_stride=%s",
            total_frames if total_frames is not None else "unknown",
            frame_stride,
        )

        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break

            frame_count += 1
            if frame_count % frame_stride != 0:
                continue

            processed_frames += 1
            try:
                kps, quality, _landmarks_list = self.process(frame)
                if self._has_enough_visible_pose(kps, view, quality):
                    all_keypoints.append(kps)
                    all_angles.append(self.derive_angles(kps))
                    all_postures.append(self.derive_static_posture(kps, view, POSTURE_COMPLETE))
            except Exception as e:
                if first_processing_error is None:
                    first_processing_error = str(e)
                logger.warning("Error processing frame %s: %s", frame_count, e)

        cap.release()
        logger.info(
            "Finished processing. Decoded frames: %s, sampled frames: %s, valid pose frames: %s",
            frame_count,
            processed_frames,
            len(all_keypoints),
        )

        if not all_keypoints:
            if first_processing_error:
                raise RuntimeError(first_processing_error)
            logger.warning("No valid keypoints found in any frame.")
            return {
                "quality_label": "red",
                "score": 1,
                "score_percent": 0,
                "feedback": "Nessun movimento rilevato o scarsa visibilita",
                "angles": {},
                "average_keypoints": {},
                "landmarks": [],
                "warnings": [],
                "posture": {
                    "view": (view or "front").lower(),
                    "score": 1,
                    "score_percent": 0,
                    "quality_label": "red",
                    "summary": "Scarsa visibilita: impossibile stimare la postura statica.",
                    "findings": ["Landmark non sufficienti per valutare bacino e allineamento."],
                    "metrics": {},
                },
                "posture_upper_body": {
                    "view": (view or "front").lower(),
                    "score": 1,
                    "score_percent": 0,
                    "quality_label": "red",
                    "summary": "Scarsa visibilita: impossibile stimare la postura preliminare upper body.",
                    "findings": ["Landmark non sufficienti per valutare capo, spalle, tronco e bacino."],
                    "metrics": {},
                    "assessment_type": POSTURE_UPPER_BODY,
                },
            }

        avg_angles: Dict[str, float] = {}
        for key in ["left_elbow", "right_elbow", "left_knee", "right_knee"]:
            values = [angles[key] for angles in all_angles if key in angles and angles[key] is not None]
            if values:
                avg_angles[key] = float(np.mean(values))

        max_elbow_flexion = 0.0
        for angles in all_angles:
            candidates = [value for value in [angles.get("left_elbow"), angles.get("right_elbow")] if value is not None]
            if candidates:
                max_elbow_flexion = max(max_elbow_flexion, *candidates)

        quality_label = "green"
        feedback = "Movimento eseguito correttamente"
        if max_elbow_flexion < 45:
            quality_label = "red"
            feedback = "Movimento incompleto (flessione insufficiente)"
        elif max_elbow_flexion < 90:
            quality_label = "yellow"
            feedback = "Movimento parziale, cerca di estendere di piu"

        avg_kps = self._median_keypoints(all_keypoints)
        mid_landmarks = self._landmarks_from_keypoints(avg_kps)
        posture = self.derive_static_posture(avg_kps, view, POSTURE_COMPLETE)
        posture_upper_body = self.derive_static_posture(avg_kps, view, POSTURE_UPPER_BODY)
        posture["frame_support"] = {
            "sampled_frames": processed_frames,
            "valid_pose_frames": len(all_keypoints),
            "valid_posture_frames": len(all_postures),
            "visible_landmarks": len(self._visible_keypoint_summary(avg_kps)),
            "aggregation": "median_keypoints",
        }
        posture_upper_body["frame_support"] = dict(posture["frame_support"])

        if not avg_angles:
            logger.warning("Average angles empty despite keypoints. Forcing score 1.")
            quality_label = "red"
            feedback = "Movimento non analizzabile (angoli non rilevati)"

        final_score = 1 if quality_label == "red" else 2 if quality_label == "yellow" else 3
        final_score_percent = self._score_percent_from_motion(
            max_elbow_flexion,
            avg_angles,
            len(all_keypoints),
            processed_frames,
        )

        def convert_to_native(obj: Any) -> Any:
            if isinstance(obj, (np.integer, int)):
                return int(obj)
            if isinstance(obj, (np.floating, float)):
                return float(obj)
            if isinstance(obj, np.ndarray):
                return convert_to_native(obj.tolist())
            if isinstance(obj, list):
                return [convert_to_native(item) for item in obj]
            if isinstance(obj, dict):
                return {key: convert_to_native(value) for key, value in obj.items()}
            return obj

        result = {
            "quality_label": quality_label,
            "feedback": feedback,
            "score": final_score,
            "score_percent": final_score_percent,
            "angles": avg_angles,
            "average_keypoints": avg_kps,
            "landmarks": mid_landmarks,
            "warnings": [],
            "posture": posture,
            "posture_upper_body": posture_upper_body,
        }

        visible_keypoints = self._visible_keypoint_summary(avg_kps)
        logger.info(
            "Pose keypoints summary | view=%s | visible=%s/%s | names=%s",
            (view or "front").lower(),
            len(visible_keypoints),
            len(LANDMARK_NAMES),
            list(visible_keypoints.keys()),
        )
        logger.info(
            "Pose keypoints detail | view=%s | points=%s",
            (view or "front").lower(),
            json.dumps(visible_keypoints, ensure_ascii=False),
        )

        return convert_to_native(result)


try:
    global_pose_estimator = PoseEstimator()
except Exception:
    global_pose_estimator = None
