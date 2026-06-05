
import os
import json
import tensorflow as tf
import tensorflow_hub as hub
import numpy as np
import cv2
import logging

logger = logging.getLogger(__name__)

KEYPOINT_NAMES = [
    "nose",
    "left_eye",
    "right_eye",
    "left_ear",
    "right_ear",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
]

class MoveNetEstimator:
    def __init__(self):
        self.model = None
        # Download model from TF Hub
        # Variant: MoveNet Thunder (slower, more accurate)
        self.model_url = "https://tfhub.dev/google/movenet/singlepose/thunder/4"
        try:
            logger.info(f"Loading MoveNet from {self.model_url}...")
            self.model = hub.load(self.model_url)
            self.movenet = self.model.signatures['serving_default']
            logger.info("MoveNet loaded successfully")
        except Exception as e:
            logger.error(f"Failed to load MoveNet: {e}")
            raise e

    def process_frame(self, frame):
        # MoveNet expects int32 tensor [1, 256, 256, 3] or similar?
        # Thunder: Input 256x256
        input_image = tf.image.resize_with_pad(tf.expand_dims(frame, axis=0), 256, 256)
        input_image = tf.cast(input_image, dtype=tf.int32)

        outputs = self.movenet(input_image)
        # Output: [1, 1, 17, 3] (y, x, score)
        keypoints = outputs['output_0'].numpy()[0, 0, :, :]
        return keypoints

    def process_video(self, video_path):
        logger.info(f"Processing video with MoveNet: {video_path}")
        cap = cv2.VideoCapture(video_path)

        all_keypoints = []
        frame_count = 0
        sampled_frames = 0
        frame_score_means = []

        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break

            frame_count += 1
            if frame_count % 5 != 0:
                continue

            # Convert BGR to RGB
            frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

            kps = self.process_frame(frame_rgb)
            sampled_frames += 1

            frame_kps = []
            frame_scores = []
            for i in range(17):
                y, x, s = kps[i]
                score = float(s)
                frame_scores.append(score)
                frame_kps.append({
                    "name": KEYPOINT_NAMES[i],
                    "y": float(y),
                    "x": float(x),
                    "score": score,
                })

            if frame_scores:
                frame_score_means.append(float(np.mean(frame_scores)))
            all_keypoints.append({"keypoints": frame_kps})

        cap.release()

        if not all_keypoints:
            logger.warning("MoveNet found no sampled frames for %s", video_path)
            return {
                "model": "movenet",
                "frames": [],
                "summary": {
                    "total_frames_read": frame_count,
                    "sampled_frames": sampled_frames,
                    "avg_keypoint_score": 0.0,
                    "mid_frame_visible_keypoints": {},
                },
            }

        mid_frame = all_keypoints[len(all_keypoints) // 2]["keypoints"]
        visible_mid_frame = {
            point["name"]: {
                "x": round(float(point["x"]), 4),
                "y": round(float(point["y"]), 4),
                "score": round(float(point["score"]), 4),
            }
            for point in mid_frame
            if float(point["score"]) >= 0.25
        }
        avg_keypoint_score = float(np.mean(frame_score_means)) if frame_score_means else 0.0

        logger.info(
            "MoveNet summary | total_frames=%s | sampled_frames=%s | avg_score=%.4f | visible_names=%s",
            frame_count,
            sampled_frames,
            avg_keypoint_score,
            list(visible_mid_frame.keys()),
        )
        logger.info("MoveNet keypoints detail | points=%s", json.dumps(visible_mid_frame, ensure_ascii=False))

        return {
            "model": "movenet",
            "frames": all_keypoints,
            "summary": {
                "total_frames_read": frame_count,
                "sampled_frames": sampled_frames,
                "avg_keypoint_score": round(avg_keypoint_score, 4),
                "mid_frame_visible_keypoints": visible_mid_frame,
            },
        }

global_movenet_estimator = MoveNetEstimator()
