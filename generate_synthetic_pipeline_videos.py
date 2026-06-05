from __future__ import annotations

import json
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent / "services" / "mediapipe"
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from tests.synthetic_pose_cases import SYNTHETIC_POSE_CASES  # noqa: E402
from tests.synthetic_pose_fixtures import write_synthetic_pose_video  # noqa: E402


OUTPUT_DIR = Path("test_data/synthetic_pipeline")
FPS = 30
DURATION_SEC = 2


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = []

    for case in SYNTHETIC_POSE_CASES:
        path = OUTPUT_DIR / f"{case.case_id}.mp4"
        write_synthetic_pose_video(
            path,
            [case.keypoints for _ in range(FPS * DURATION_SEC)],
            fps=FPS,
        )
        manifest.append({
            "case_id": case.case_id,
            "description": case.description,
            "view": case.view,
            "video_path": str(path).replace("\\", "/"),
            "expected": {
                "kind": case.expected.kind,
                "key": case.expected.key,
                "value_deg": case.expected.value_deg,
                "posture_field": case.expected.posture_field,
            },
        })

    manifest_path = OUTPUT_DIR / "expected_measurements.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Generated {len(manifest)} synthetic pipeline videos in {OUTPUT_DIR}")
    print(f"Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
