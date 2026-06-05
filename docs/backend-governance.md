## Canonical backend topology

- `services/core-api` is the canonical HTTP backend for patients, visits, calendar, scan orchestration and asset retrieval.
- `services/mediapipe`, `services/movenet` and `services/smpl` are the canonical compute workers behind the async scan pipeline.
- `functions/` is legacy compatibility code. It should not be the default path for production traffic and should only be kept until explicit retirement or replacement.

## Data access rules

- Patients and visits must be read and written through the core API only.
- Direct Firestore access from the frontend is acceptable only for scan-progress subscription paths that are not yet exposed by the API.
- Any new patient/visit feature must ship through `/api/...` endpoints first, then frontend code can consume the API client.

## Dependency ownership

- `services/core-api` must remain lightweight and must not vendor SMPL/Torch runtime dependencies or model payloads.
- `services/smpl` owns Torch, SMPL/SMPL-X models and any future fitting optimization logic.
- `services/mediapipe` and `services/movenet` own their inference dependencies independently.

## SMPL output contract

- Current worker output is a neutral template aligned to landmarks, not a personalized clinical fit.
- Any UI or report consuming `smpl_mesh.obj` or `smpl_result.json` must present it as a template reconstruction until full optimization and validation are implemented.
