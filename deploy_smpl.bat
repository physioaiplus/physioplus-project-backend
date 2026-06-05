@echo off
setlocal
echo Deploying SMPL Worker to Cloud Run STAGING...

SET RESULTS_BUCKET=physioplus-assets-staging
SET INPUT_BUCKET=physioplus-inputs-staging
SET SMPL_CONTEXT=services\smpl
SET SMPL_MODEL_MARKER=models\smpl\SMPL_NEUTRAL.pkl

if not exist "%SMPL_CONTEXT%\%SMPL_MODEL_MARKER%" (
    echo ERROR: Missing service-local SMPL models in %SMPL_CONTEXT%\%SMPL_MODEL_MARKER%.
    echo Keep the deploy context self-contained; this script does not copy models from ..\models.
    exit /b 1
)

rem 1. Build and Submit to Artifact Registry
call gcloud builds submit --project physioai-staging --tag europe-west1-docker.pkg.dev/physioai-staging/backend-repo/smpl-worker:staging %SMPL_CONTEXT%
if %ERRORLEVEL% NEQ 0 (
    echo Build failed. Check permissions and logs.
    exit /b %ERRORLEVEL%
)

rem 2. Deploy to Cloud Run
call gcloud run deploy smpl-worker-staging ^
    --project physioai-staging ^
    --image europe-west1-docker.pkg.dev/physioai-staging/backend-repo/smpl-worker:staging ^
    --platform managed ^
    --region europe-west1 ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 0 ^
    --memory 4Gi ^
    --cpu 2 ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=physioai-staging,GCS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_RESULTS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_INPUT_BUCKET_NAME=%INPUT_BUCKET%,PUBSUB_TOPIC_JOBS=scan-jobs-staging,ENVIRONMENT=staging

if %ERRORLEVEL% NEQ 0 (
    echo Deploy failed.
    exit /b %ERRORLEVEL%
)

echo SMPL Worker Deployed Successfully!
