@echo off
setlocal
SET PROJECT_ID=physioai-staging
SET REGION=europe-west1
SET REPO=backend-repo

SET RESULTS_BUCKET=physioplus-assets-staging
SET INPUT_BUCKET=physioplus-inputs-staging
SET SMPL_MODEL_MARKER=models\smpl\SMPL_NEUTRAL.pkl

echo ===================================================
echo [STAGING] BUILD AND DEPLOY MICROSERVICES
echo Project: %PROJECT_ID%
echo Region: %REGION%
echo ===================================================

if not exist "services\smpl\%SMPL_MODEL_MARKER%" (
    echo ERROR: Missing service-local SMPL models in services\smpl\%SMPL_MODEL_MARKER%.
    echo Keep the deploy context self-contained; this script no longer copies models from ..\models.
    exit /b 1
)

REM 1. Core API (Staging)
echo.
echo [1/5] Building ^& Deploying Core API (Staging)...
cd services\core-api
call gcloud builds submit --project %PROJECT_ID% --tag %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/core-api:staging .
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy physioplus-backend --project %PROJECT_ID% ^
    --image %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/core-api:staging ^
    --platform managed ^
    --region %REGION% ^
    --allow-unauthenticated ^
    --memory 512Mi ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROJECT_ID%,PUBSUB_TOPIC_JOBS=scan-jobs-staging,GCS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_RESULTS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_INPUT_BUCKET_NAME=%INPUT_BUCKET%,ENVIRONMENT=staging,FRONTEND_URL=https://physioai-staging.web.app,BACKEND_BASE_URL=https://physioplus-backend-1019788781494.europe-west1.run.app,MEDIAPIPE_WORKER_URL=https://mediapipe-worker-staging-1019788781494.europe-west1.run.app,MOVENET_WORKER_URL=https://movenet-worker-staging-1019788781494.europe-west1.run.app,SMPL_WORKER_URL=https://smpl-worker-staging-1019788781494.europe-west1.run.app,ANNY_WORKER_URL=https://anny-worker-staging-1019788781494.europe-west1.run.app ^
    --set-secrets GOOGLE_API_KEY=google-api-key:latest,GOOGLE_CLIENT_ID=google-client-id:latest,GOOGLE_CLIENT_SECRET=google-client-secret:latest
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
cd ..\..

REM 2. MediaPipe Worker (Staging)
echo.
echo [2/5] Building ^& Deploying MediaPipe Worker (Staging)...
cd services\mediapipe
call gcloud builds submit --project %PROJECT_ID% --tag %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/mediapipe-worker:staging .
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy mediapipe-worker-staging --project %PROJECT_ID% ^
    --image %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/mediapipe-worker:staging ^
    --platform managed ^
    --region %REGION% ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 0 ^
    --memory 2Gi ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROJECT_ID%,PUBSUB_SUBSCRIPTION=sub-mediapipe-work-staging,GCS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_RESULTS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_INPUT_BUCKET_NAME=%INPUT_BUCKET%,PUBSUB_TOPIC_JOBS=scan-jobs-staging,MESH_RECONSTRUCTION_JOB_TYPE=anny,ENVIRONMENT=staging
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
cd ..\..

REM 3. MoveNet Worker (Staging)
echo.
echo [3/5] Building ^& Deploying MoveNet Worker (Staging)...
cd services\movenet
call gcloud builds submit --project %PROJECT_ID% --tag %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/movenet-worker:staging .
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy movenet-worker-staging --project %PROJECT_ID% ^
    --image %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/movenet-worker:staging ^
    --platform managed ^
    --region %REGION% ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 0 ^
    --memory 2Gi ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROJECT_ID%,PUBSUB_SUBSCRIPTION=sub-movenet-work-staging,GCS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_RESULTS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_INPUT_BUCKET_NAME=%INPUT_BUCKET%,ENVIRONMENT=staging
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
cd ..\..

REM 4. Anny Worker (Staging)
echo.
echo [4/5] Building ^& Deploying Anny Worker (Staging)...
cd services\anny
call gcloud builds submit --project %PROJECT_ID% --tag %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/anny-worker:staging .
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy anny-worker-staging --project %PROJECT_ID% ^
    --image %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/anny-worker:staging ^
    --platform managed ^
    --region %REGION% ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 1 ^
    --memory 4Gi ^
    --cpu 4 ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROJECT_ID%,PUBSUB_SUBSCRIPTION=sub-anny-work-staging,GCS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_RESULTS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_INPUT_BUCKET_NAME=%INPUT_BUCKET%,ENVIRONMENT=staging,ANNY_TOPOLOGY=notoes_collapse5pc,ANNY_RIG=default-noeyes-notongue-noexpression-notoes-nohands-nobreasts,ANNY_NATIVE_COORDINATE_FRAME=z_up,ANNY_PRELOAD_MODEL=1
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
cd ..\..

REM 5. SMPL Worker (Staging, legacy fallback)
echo.
echo [5/5] Building ^& Deploying SMPL Worker (Staging, legacy fallback)...
cd services\smpl
call gcloud builds submit --project %PROJECT_ID% --tag %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/smpl-worker:staging .
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy smpl-worker-staging --project %PROJECT_ID% ^
    --image %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/smpl-worker:staging ^
    --platform managed ^
    --region %REGION% ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 0 ^
    --memory 4Gi ^
    --cpu 4 ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROJECT_ID%,PUBSUB_SUBSCRIPTION=sub-smpl-work-staging,GCS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_RESULTS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_INPUT_BUCKET_NAME=%INPUT_BUCKET%,ENVIRONMENT=staging
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
cd ..\..

echo.
echo ===================================================
echo STAGING DEPLOYMENT COMPLETE
echo ===================================================

