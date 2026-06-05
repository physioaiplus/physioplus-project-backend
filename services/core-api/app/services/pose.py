class PoseEstimator:
    def __init__(self):
        self._landmarker = None
        self.init_error = "Pose processing is handled by the dedicated MediaPipe worker."

    def process(self, frame):
        raise RuntimeError(self.init_error)

    def derive_angles(self, keypoints):
        return {}

    def derive_symmetry(self, keypoints):
        return {}

    def process_video(self, path):
        raise RuntimeError(self.init_error)


global_pose_estimator = PoseEstimator()
