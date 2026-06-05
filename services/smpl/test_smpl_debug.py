
import sys
import os
import torch
import numpy as np

# Force CPU for test
os.environ["CUDA_VISIBLE_DEVICES"] = ""

# Add current directory to path so we can import app.smpl
sys.path.append(os.getcwd())

print(f"Numpy version: {np.__version__}")
print(f"Torch version: {torch.__version__}")


try:
    import smplx
    print(f"SMPLX imported")
    # print(f"SMPLX version: {smplx.__version__}")
except ImportError:
    print("SMPLX not found")

try:
    from app.smpl import SmplFitter, smpl_fitter
    print("Import successful")
except ImportError as e:
    print(f"Import failed: {e}")
    sys.exit(1)

# Manually set model dir if needed for test
smpl_fitter.model_dir = os.path.abspath("models")
print(f"Model dir: {smpl_fitter.model_dir}")
print(f"Model dir exists: {os.path.isdir(smpl_fitter.model_dir)}")
print(f"Model internal available flag: {smpl_fitter.available}")

if not smpl_fitter.available:
    print(f"Init error: {smpl_fitter.init_error}")
    # Force initialization attempt to see error
    try:
        # Re-run init logic
        smpl_fitter.available = True # Force true to try fit
    except Exception as e:
        print(f"Re-init failed: {e}")

print("Attempting fit...")
# Dummy landmarks
lms = [{'x': 0, 'y': 0, 'z': 0} for _ in range(33)]

try:
    params, mesh = smpl_fitter.fit(lms)
    print(f"Fit result mesh: {'Present' if mesh else 'None'}")
    if params:
        print("Params keys:", params.keys())
except Exception as e:
    print(f"Fit crashed: {e}")
    import traceback
    traceback.print_exc()
