from pathlib import Path

from services.mediapipe.tests.synthetic_pose_fixtures import (
    default_front_keypoints,
    write_synthetic_pose_video,
)


output_path = Path("test_data/input_sample.mp4")
fps = 30
duration_sec = 2
keypoints = default_front_keypoints()

write_synthetic_pose_video(
    output_path,
    [keypoints for _ in range(fps * duration_sec)],
    fps=fps,
)

print(f"Created deterministic synthetic pose video at {output_path}")
