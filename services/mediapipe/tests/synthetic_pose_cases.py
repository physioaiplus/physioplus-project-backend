from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from tests.synthetic_pose_fixtures import (
    Keypoints,
    default_front_keypoints,
    default_lateral_keypoints,
    with_frontal_knee_deviation,
    with_front_tilt,
    with_joint_angle,
    with_lateral_cva,
    with_lateral_trunk_lean,
)


ExpectedKind = Literal["angle", "posture_metric"]


@dataclass(frozen=True)
class ExpectedMeasurement:
    kind: ExpectedKind
    key: str
    value_deg: float
    posture_field: str = "posture"


@dataclass(frozen=True)
class SyntheticPoseCase:
    case_id: str
    description: str
    view: str
    keypoints: Keypoints
    expected: ExpectedMeasurement


SYNTHETIC_POSE_CASES = [
    SyntheticPoseCase(
        case_id="front_shoulder_tilt_1deg",
        description="Vista frontale con spalla destra piu bassa di 1 grado.",
        view="front",
        keypoints=with_front_tilt(default_front_keypoints(), "left_shoulder", "right_shoulder", 1.0),
        expected=ExpectedMeasurement("posture_metric", "shoulder_tilt_deg", 1.0),
    ),
    SyntheticPoseCase(
        case_id="front_shoulder_tilt_4deg",
        description="Vista frontale con tilt spalle di 4 gradi.",
        view="front",
        keypoints=with_front_tilt(default_front_keypoints(), "left_shoulder", "right_shoulder", 4.0),
        expected=ExpectedMeasurement("posture_metric", "shoulder_tilt_deg", 4.0),
    ),
    SyntheticPoseCase(
        case_id="front_head_tilt_5deg",
        description="Vista frontale con inclinazione del capo di 5 gradi.",
        view="front",
        keypoints=with_front_tilt(default_front_keypoints(), "left_ear", "right_ear", 5.0),
        expected=ExpectedMeasurement("posture_metric", "head_tilt_deg", 5.0),
    ),
    SyntheticPoseCase(
        case_id="front_pelvic_obliquity_3deg",
        description="Vista frontale con obliquita del bacino di 3 gradi.",
        view="front",
        keypoints=with_front_tilt(default_front_keypoints(), "left_hip", "right_hip", 3.0),
        expected=ExpectedMeasurement("posture_metric", "pelvic_obliquity_deg", 3.0),
    ),
    SyntheticPoseCase(
        case_id="front_left_knee_deviation_9deg",
        description="Vista frontale con deviazione ginocchio sinistro di 9 gradi.",
        view="front",
        keypoints=with_frontal_knee_deviation(default_front_keypoints(), "left", 9.0),
        expected=ExpectedMeasurement("posture_metric", "left_knee_frontal_deviation_deg", 9.0),
    ),
    SyntheticPoseCase(
        case_id="front_right_knee_deviation_14deg",
        description="Vista frontale con deviazione ginocchio destro di 14 gradi.",
        view="front",
        keypoints=with_frontal_knee_deviation(default_front_keypoints(), "right", 14.0),
        expected=ExpectedMeasurement("posture_metric", "right_knee_frontal_deviation_deg", 14.0),
    ),
    SyntheticPoseCase(
        case_id="left_trunk_lean_1deg",
        description="Vista laterale sinistra con inclinazione tronco di 1 grado.",
        view="left",
        keypoints=with_lateral_trunk_lean(default_lateral_keypoints("left"), 1.0, "left"),
        expected=ExpectedMeasurement("posture_metric", "trunk_lean_deg", 1.0),
    ),
    SyntheticPoseCase(
        case_id="left_trunk_lean_6deg",
        description="Vista laterale sinistra con inclinazione tronco di 6 gradi.",
        view="left",
        keypoints=with_lateral_trunk_lean(default_lateral_keypoints("left"), 6.0, "left"),
        expected=ExpectedMeasurement("posture_metric", "trunk_lean_deg", 6.0),
    ),
    SyntheticPoseCase(
        case_id="left_cva_48deg",
        description="Vista laterale sinistra con angolo cranio-vertebrale di 48 gradi.",
        view="left",
        keypoints=with_lateral_cva(default_lateral_keypoints("left"), 48.0, "left"),
        expected=ExpectedMeasurement("posture_metric", "craniovertebral_angle_deg", 48.0),
    ),
    SyntheticPoseCase(
        case_id="front_left_elbow_100deg",
        description="Vista frontale con gomito sinistro a 100 gradi.",
        view="front",
        keypoints=with_joint_angle(default_front_keypoints(), "left_elbow", "left_shoulder", "left_wrist", 100.0),
        expected=ExpectedMeasurement("angle", "left_elbow", 100.0),
    ),
]
