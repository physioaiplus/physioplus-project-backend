import firebase_admin
from firebase_admin import credentials, firestore
import os

# Use the staging project
project_id = "physioai-staging"

# Initialize Firebase (it will use ADC via gcloud auth or explicit key if available)
# Assicurati di aver fatto 'gcloud auth application-default login' prima se non hai serviceAccountKey
try:
    firebase_admin.initialize_app(options={'projectId': project_id})
except ValueError:
    pass # Already initialized

db = firestore.client()

# Find the most recent scan
scans_ref = db.collection('scans')
query = scans_ref.order_by('created_at', direction=firestore.Query.DESCENDING).limit(1)
results = list(query.stream())

if not results:
    print("No scans found.")
else:
    doc = results[0]
    data = doc.to_dict()
    scan_id = doc.id
    print(f"Latest Scan ID: {scan_id}")
    print(f"Created At: {data.get('created_at')}")
    print(f"Status: {data.get('status')}")
    print(f"User ID: {data.get('user_id')}")
    
    steps = data.get('steps', {})
    print(f"Steps: {steps}")
    
    res = data.get('results', {})
    print(f"Has MediaPipe Data: {'mediapipe_data' in res}")
    
    # Check key specific fields
    mp_data = data.get('results', {}).get('mediapipe_data', {})
    print(f"MP Data keys: {list(mp_data.keys())} (should include 'angles')")
    
    lms = mp_data.get('landmarks', [])
    print(f"Landmarks Type: {type(lms)}")
    print(f"Landmarks Len: {len(lms) if isinstance(lms, list) else 'N/A'}")
    
    avg_kps = mp_data.get('average_keypoints', {})
    print(f"Avg Keypoints Type: {type(avg_kps)}")
    if isinstance(avg_kps, dict) and avg_kps:
        keys = list(avg_kps.keys())[:2]
        print(f"Avg Keypoints First 2: {{k: avg_kps[k] for k in keys}}")
    else:
        print("Avg Keypoints Empty or Not Dict")

    if lms and len(lms) > 0:
        first = lms[0]
        print(f"First item type: {type(first)}")
        print(f"First item: {first}")
    else:
        print("[ERROR] Landmarks are missing or empty!")
    
    smpl_uri = res.get('smpl_mesh_uri')
    print(f"SMPL Mesh URI: {smpl_uri}")
    
    if smpl_uri:
        if smpl_uri.startswith("http"):
             print("[OK] URI format is HTTP (Signed URL) - OK for Frontend")
        elif smpl_uri.startswith("gs://"):
             print("[WARNING] URI format is gs:// - Requires Firebase SDK/Proxy")
        else:
             print("[ERROR] URI format unknown")
    else:
        print("[MISSING] smpl_mesh_uri")
