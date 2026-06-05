from fastapi import APIRouter
import os
import sys

from ..services.smpl import smpl_fitter

router = APIRouter()

@router.get("/smpl")
async def debug_smpl():
    info = {
        "available": smpl_fitter.available,
        "init_error": getattr(smpl_fitter, "init_error", None),
        "model_dir": getattr(smpl_fitter, "model_dir", None),
        "cwd": os.getcwd(),
        "files_in_model_dir": [],
        "env_vars": {k: v for k, v in os.environ.items() if "SMPL" in k or "PATH" in k},
        "python_path": sys.path
    }
    
    # Check libraries
    try:
        import smplx
        info["smplx_version"] = getattr(smplx, "__version__", "unknown")
        info["smplx_file"] = getattr(smplx, "__file__", "unknown")
        info["smplx_dir"] = dir(smplx)
    except ImportError as e:
        info["smplx_error"] = str(e)

    try:
        import torch
        info["torch_version"] = torch.__version__
    except ImportError as e:
        info["torch_error"] = str(e)

    # List files
    if info["model_dir"] and os.path.exists(info["model_dir"]):
        for root, dirs, files in os.walk(info["model_dir"]):
            for f in files:
                info["files_in_model_dir"].append(os.path.join(root, f).replace(info["model_dir"], ""))
    else:
        info["model_dir_exists"] = False
        
    return info

@router.get("/files")
async def list_files():
    import os
    files = []
    # Search in /app which is the WORKDIR in Dockerfile
    search_path = "/app"
    if not os.path.exists(search_path):
        search_path = "." # Fallback for local
        
    for root, dirs, filenames in os.walk(search_path):
        for filename in filenames:
            files.append(os.path.join(root, filename))
    return {"files": files}
