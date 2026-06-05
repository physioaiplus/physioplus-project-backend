from __future__ import annotations

import sys
from pathlib import Path

import pytest

SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.pose import POSTURE_UPPER_BODY, PoseEstimator  # noqa: E402
from tests.synthetic_pose_fixtures import (  # noqa: E402
    default_front_keypoints,
    default_lateral_keypoints,
    with_front_tilt,
    with_joint_angle,
    with_lateral_trunk_lean,
    write_synthetic_pose_video,
)
from tests.synthetic_pose_cases import SYNTHETIC_POSE_CASES, SyntheticPoseCase  # noqa: E402

ANGLE_TOLERANCE_DEG = 1.0


def estimator_without_model() -> PoseEstimator:
    estimator = PoseEstimator.__new__(PoseEstimator)
    estimator._landmarker = object()
    estimator.init_error = None
    return estimator


@pytest.mark.parametrize(
    ("angle_deg", "expected_label"),
    [
        (44.0, "red"),
        (90.0, "green"),
        (135.0, "green"),
    ],
)
def test_derive_angles_from_synthetic_keypoints_within_one_degree(angle_deg: float, expected_label: str) -> None:
    estimator = estimator_without_model()
    keypoints = with_joint_angle(
        default_front_keypoints(),
        joint="left_elbow",
        proximal="left_shoulder",
        distal="left_wrist",
        angle_deg=angle_deg,
    )

    angles = estimator.derive_angles(keypoints)

    assert angles["left_elbow"] == pytest.approx(angle_deg, abs=ANGLE_TOLERANCE_DEG)
    assert expected_label in {"red", "green"}


def test_front_posture_reports_expected_shoulder_tilt_within_one_degree() -> None:
    estimator = estimator_without_model()
    keypoints = with_front_tilt(
        default_front_keypoints(),
        left_name="left_shoulder",
        right_name="right_shoulder",
        angle_deg=4.0,
    )

    posture = estimator.derive_static_posture(keypoints, view="front")

    metric = posture["metrics"]["shoulder_tilt_deg"]
    assert metric["value"] == pytest.approx(4.0, abs=ANGLE_TOLERANCE_DEG)
    assert metric["severity"] == "yellow"
    assert posture["quality_label"] == "yellow"


def test_lateral_posture_reports_expected_trunk_lean_within_one_degree() -> None:
    estimator = estimator_without_model()
    keypoints = with_lateral_trunk_lean(default_lateral_keypoints("left"), angle_deg=4.0, side="left")

    posture = estimator.derive_static_posture(keypoints, view="left")

    metric = posture["metrics"]["trunk_lean_deg"]
    assert metric["value"] == pytest.approx(4.0, abs=ANGLE_TOLERANCE_DEG)
    assert metric["severity"] == "yellow"
    assert posture["quality_label"] == "yellow"


def test_upper_body_posture_ignores_lower_body_keypoints() -> None:
    estimator = estimator_without_model()
    keypoints = default_front_keypoints()
    for name in [
        "left_knee",
        "right_knee",
        "left_ankle",
        "right_ankle",
        "left_heel",
        "right_heel",
        "left_foot_index",
        "right_foot_index",
    ]:
        keypoints[name]["visibility"] = 0.0

    posture = estimator.derive_static_posture(keypoints, view="front", mode=POSTURE_UPPER_BODY)

    assert posture["assessment_type"] == POSTURE_UPPER_BODY
    assert posture["missing_required_keypoints"] == []
    assert posture["quality_label"] == "green"


def test_process_video_pipeline_with_generated_frames_and_stubbed_detector(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    estimator = estimator_without_model()
    target_angle = 100.0
    synthetic_keypoints = with_joint_angle(
        default_front_keypoints(),
        joint="left_elbow",
        proximal="left_shoulder",
        distal="left_wrist",
        angle_deg=target_angle,
    )
    video_path = write_synthetic_pose_video(
        tmp_path / "front_pose.mp4",
        [synthetic_keypoints for _ in range(20)],
    )

    def fake_process(_frame):
        landmarks = [dict(value) for value in synthetic_keypoints.values()]
        return synthetic_keypoints, 1.0, landmarks

    monkeypatch.setattr(estimator, "process", fake_process)

    result = estimator.process_video(str(video_path), view="front")

    assert result["angles"]["left_elbow"] == pytest.approx(target_angle, abs=ANGLE_TOLERANCE_DEG)
    assert result["quality_label"] == "green"
    assert result["score"] == 3
    assert result["posture"]["frame_support"]["sampled_frames"] == 4
    assert result["posture"]["frame_support"]["valid_pose_frames"] == 4


@pytest.mark.parametrize("case", SYNTHETIC_POSE_CASES, ids=[case.case_id for case in SYNTHETIC_POSE_CASES])
def test_synthetic_pipeline_video_case_detects_expected_measurement(
    case: SyntheticPoseCase,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    estimator = estimator_without_model()
    video_path = write_synthetic_pose_video(
        tmp_path / f"{case.case_id}.mp4",
        [case.keypoints for _ in range(20)],
    )

    def fake_process(_frame):
        landmarks = [dict(value) for value in case.keypoints.values()]
        return case.keypoints, 1.0, landmarks

    monkeypatch.setattr(estimator, "process", fake_process)

    result = estimator.process_video(str(video_path), view=case.view)

    if case.expected.kind == "angle":
        measured = result["angles"][case.expected.key]
    else:
        measured = result[case.expected.posture_field]["metrics"][case.expected.key]["value"]

    assert measured == pytest.approx(case.expected.value_deg, abs=ANGLE_TOLERANCE_DEG)
