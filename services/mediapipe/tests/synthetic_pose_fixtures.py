from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, Iterable, Tuple

import cv2
import numpy as np


Keypoints = Dict[str, dict]


def point(x: float, y: float, z: float = 0.0, visibility: float = 1.0) -> dict:
    return {"x": float(x), "y": float(y), "z": float(z), "visibility": float(visibility)}


def default_front_keypoints() -> Keypoints:
    return {
        "nose": point(0.50, 0.16),
        "left_ear": point(0.43, 0.18),
        "right_ear": point(0.57, 0.18),
        "left_shoulder": point(0.34, 0.30),
        "right_shoulder": point(0.66, 0.30),
        "left_elbow": point(0.26, 0.46),
        "right_elbow": point(0.74, 0.46),
        "left_wrist": point(0.21, 0.62),
        "right_wrist": point(0.79, 0.62),
        "left_hip": point(0.39, 0.55),
        "right_hip": point(0.61, 0.55),
        "left_knee": point(0.40, 0.74),
        "right_knee": point(0.60, 0.74),
        "left_ankle": point(0.40, 0.92),
        "right_ankle": point(0.60, 0.92),
        "left_heel": point(0.38, 0.95),
        "right_heel": point(0.62, 0.95),
        "left_foot_index": point(0.43, 0.96),
        "right_foot_index": point(0.57, 0.96),
    }


def default_lateral_keypoints(side: str = "left") -> Keypoints:
    prefix = "left" if side == "left" else "right"
    other = "right" if prefix == "left" else "left"
    visible = {
        "nose": point(0.53, 0.16),
        f"{prefix}_ear": point(0.52, 0.18),
        f"{prefix}_shoulder": point(0.50, 0.31),
        f"{prefix}_elbow": point(0.50, 0.48),
        f"{prefix}_wrist": point(0.50, 0.64),
        f"{prefix}_hip": point(0.50, 0.56),
        f"{prefix}_knee": point(0.50, 0.74),
        f"{prefix}_ankle": point(0.50, 0.92),
        f"{prefix}_heel": point(0.48, 0.95),
        f"{prefix}_foot_index": point(0.54, 0.96),
    }
    hidden = {
        f"{other}_ear": point(0.50, 0.18, visibility=0.15),
        f"{other}_shoulder": point(0.50, 0.31, visibility=0.15),
        f"{other}_elbow": point(0.50, 0.48, visibility=0.15),
        f"{other}_wrist": point(0.50, 0.64, visibility=0.15),
        f"{other}_hip": point(0.50, 0.56, visibility=0.15),
        f"{other}_knee": point(0.50, 0.74, visibility=0.15),
        f"{other}_ankle": point(0.50, 0.92, visibility=0.15),
        f"{other}_heel": point(0.48, 0.95, visibility=0.15),
        f"{other}_foot_index": point(0.54, 0.96, visibility=0.15),
    }
    return {**visible, **hidden}


def with_joint_angle(base: Keypoints, joint: str, proximal: str, distal: str, angle_deg: float) -> Keypoints:
    updated = {name: dict(value) for name, value in base.items()}
    center = updated[joint]
    radius = 0.16
    updated[proximal] = point(center["x"] - radius, center["y"])
    radians = math.radians(angle_deg)
    updated[distal] = point(center["x"] - radius * math.cos(radians), center["y"] + radius * math.sin(radians))
    return updated


def with_front_tilt(base: Keypoints, left_name: str, right_name: str, angle_deg: float) -> Keypoints:
    updated = {name: dict(value) for name, value in base.items()}
    left = updated[left_name]
    right = updated[right_name]
    dx = float(right["x"] - left["x"])
    right["y"] = float(left["y"] + math.tan(math.radians(angle_deg)) * dx)
    return updated


def with_lateral_trunk_lean(base: Keypoints, angle_deg: float, side: str = "left") -> Keypoints:
    updated = {name: dict(value) for name, value in base.items()}
    shoulder = updated[f"{side}_shoulder"]
    hip = updated[f"{side}_hip"]
    dy = float(hip["y"] - shoulder["y"])
    shoulder["x"] = float(hip["x"] + math.tan(math.radians(angle_deg)) * dy)
    return updated


def with_lateral_cva(base: Keypoints, angle_deg: float, side: str = "left") -> Keypoints:
    updated = {name: dict(value) for name, value in base.items()}
    ear = updated[f"{side}_ear"]
    shoulder = updated[f"{side}_shoulder"]
    dy = abs(float(shoulder["y"] - ear["y"]))
    ear["x"] = float(shoulder["x"] + dy / math.tan(math.radians(angle_deg)))
    return updated


def with_frontal_knee_deviation(base: Keypoints, side: str, deviation_deg: float) -> Keypoints:
    updated = {name: dict(value) for name, value in base.items()}
    hip = updated[f"{side}_hip"]
    ankle = updated[f"{side}_ankle"]
    knee = updated[f"{side}_knee"]
    reference_x = (hip["x"] + ankle["x"]) / 2.0
    half_vertical_span = min(abs(float(knee["y"] - hip["y"])), abs(float(ankle["y"] - knee["y"])))
    offset = math.tan(math.radians(deviation_deg / 2.0)) * half_vertical_span
    knee["x"] = float(reference_x + offset if side == "left" else reference_x - offset)
    return updated


def draw_pose_frame(
    keypoints: Keypoints,
    size: Tuple[int, int] = (640, 480),
    visible_threshold: float = 0.65,
) -> np.ndarray:
    width, height = size
    frame = np.full((height, width, 3), 245, dtype=np.uint8)
    limbs = [
        ("left_ear", "left_shoulder"),
        ("right_ear", "right_shoulder"),
        ("left_shoulder", "right_shoulder"),
        ("left_shoulder", "left_elbow"),
        ("left_elbow", "left_wrist"),
        ("right_shoulder", "right_elbow"),
        ("right_elbow", "right_wrist"),
        ("left_shoulder", "left_hip"),
        ("right_shoulder", "right_hip"),
        ("left_hip", "right_hip"),
        ("left_hip", "left_knee"),
        ("left_knee", "left_ankle"),
        ("right_hip", "right_knee"),
        ("right_knee", "right_ankle"),
    ]

    def px(name: str) -> Tuple[int, int]:
        p = keypoints[name]
        return int(round(p["x"] * width)), int(round(p["y"] * height))

    for a, b in limbs:
        if a in keypoints and b in keypoints:
            if keypoints[a].get("visibility", 0.0) >= visible_threshold and keypoints[b].get("visibility", 0.0) >= visible_threshold:
                cv2.line(frame, px(a), px(b), (35, 35, 35), 4, lineType=cv2.LINE_AA)

    for name, p in keypoints.items():
        if p.get("visibility", 0.0) >= visible_threshold:
            cv2.circle(frame, px(name), 6, (20, 110, 220), -1, lineType=cv2.LINE_AA)

    return frame


def write_synthetic_pose_video(
    path: Path,
    frames_keypoints: Iterable[Keypoints],
    fps: int = 30,
    size: Tuple[int, int] = (640, 480),
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, fps, size)
    if not writer.isOpened():
        raise RuntimeError(f"Unable to create synthetic video at {path}")
    try:
        for keypoints in frames_keypoints:
            writer.write(draw_pose_frame(keypoints, size=size))
    finally:
        writer.release()
    return path
