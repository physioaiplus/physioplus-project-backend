# physioplus-project-backend

Repository backend di Humotion / PhysioPlus.

## Struttura attiva

- `services/core-api`: API principale FastAPI esposta su Cloud Run.
- `services/mediapipe`: worker MediaPipe per keypoint e postura.
- `services/movenet`: worker MoveNet di supporto.
- `services/smpl`: worker SMPL per preview 3D e fitting non ancora clinico.

## Struttura legacy

- `functions/`: compatibilita storica Firebase Functions. Non deve essere il path principale di produzione.
- `models/`: archivio locale condiviso. I deploy attivi usano contesti self-contained dentro i servizi e non copiano piu automaticamente i modelli dal root.

## Deploy supportati

- `1_build_deploy_staging.bat`: build e deploy completo su staging.
- `deploy_smpl.bat`: deploy mirato del solo worker SMPL su staging.
- `3_deploy_microservices.bat`: build e deploy dei servizi su production.
- `2_promote_to_prod.bat`: promozione delle immagini da staging a production.

## Note operative

- I servizi AI usano Cloud Run + Pub/Sub + Firestore + Cloud Storage.
- `services/smpl` richiede modelli SMPL locali nel proprio contesto (`services/smpl/models/...`).
- Le credenziali locali e i file temporanei sono esclusi dai build context tramite `.gcloudignore` e `.dockerignore`.

## Stato funzionale

- La pipeline multi-view e consolidata sul piano di orchestrazione, metadati e quality gate.
- Il fitting SMPL resta una preview 3D non personalizzata in senso clinico: `is_personalized = false` finche non verra introdotto un optimizer parametrico reale.
