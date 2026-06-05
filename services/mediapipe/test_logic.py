
from app.pose import PoseEstimator
import logging

# Mock logger
logging.basicConfig(level=logging.INFO)

def test_logic():
    print("Testing PoseEstimator logic...")
    estimator = PoseEstimator()
    
    # Mocking process_video logic without actual video
    # We want to test the SCORING logic specifically.
    # Let's verify the logic block by isolation.
    
    max_elbow_flexion = 0
    all_angles = [] # Emulating case where angles are present but Nones
    
    # Case 1: All None
    all_angles = [
        {"left_elbow": None, "right_elbow": None},
        {"left_elbow": None, "right_elbow": None}
    ]
    
    for angles in all_angles:
        left = angles.get("left_elbow")
        right = angles.get("right_elbow")
        vals = [v for v in [left, right] if v is not None]
        if vals:
             max_elbow_flexion = max(max_elbow_flexion, *vals)
             
    quality_label = "green"
    if max_elbow_flexion < 45:
        quality_label = "red"
    elif max_elbow_flexion < 90:
        quality_label = "yellow"
        
    score = 1 if quality_label == "red" else 2 if quality_label == "yellow" else 3
    print(f"Case 1 (All None): MaxFlex={max_elbow_flexion}, Quality={quality_label}, Score={score}")
    
    # Case 2: Good Angle
    max_elbow_flexion = 0
    all_angles = [
        {"left_elbow": 100.0, "right_elbow": None}
    ]
    for angles in all_angles:
        left = angles.get("left_elbow")
        right = angles.get("right_elbow")
        vals = [v for v in [left, right] if v is not None]
        if vals:
             max_elbow_flexion = max(max_elbow_flexion, *vals)
             
    quality_label = "green"
    if max_elbow_flexion < 45:
         quality_label = "red"
    elif max_elbow_flexion < 90:
         quality_label = "yellow"
         
    score = 1 if quality_label == "red" else 2 if quality_label == "yellow" else 3
    print(f"Case 2 (Good): MaxFlex={max_elbow_flexion}, Quality={quality_label}, Score={score}")

if __name__ == "__main__":
    test_logic()
