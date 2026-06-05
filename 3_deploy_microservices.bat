@echo off
setlocal
SET PROJECT_ID=physioai-b5805
SET REGION=europe-west1
SET REPO=physioplus-repo
SET SMPL_MODEL_MARKER=models\smpl\SMPL_NEUTRAL.pkl

echo ===================================================
echo DEPLOYING MICROSERVICES TO GOOGLE CLOUD
echo Project: %PROJECT_ID%
echo Region: %REGION%
echo ===================================================

if not exist "services\smpl\%SMPL_MODEL_MARKER%" (
    echo ERROR: Missing service-local SMPL models in services\smpl\%SMPL_MODEL_MARKER%.
    echo Keep the deploy context self-contained; this script no longer copies models from ..\models.
    exit /b 1
)

REM 1. Create Artifact Registry Repository if not exists
call gcloud artifacts repositories create %REPO% --repository-format=docker --location=%REGION% --description="PhysioPlus Microservices"
REM (Ignore error if exists)

REM 2. Configure Docker Auth
call gcloud auth configure-docker %REGION%-docker.pkg.dev

echo.
echo [1/5] Deploying Core API...
cd services\core-api
call gcloud builds submit --tag %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/core-api:latest .
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy core-api ^
    --image %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/core-api:latest ^
    --platform managed ^
    --region %REGION% ^
    --allow-unauthenticated ^
    --memory 1Gi ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROJECT_ID%,PUBSUB_TOPIC_JOBS=scan-jobs,GCS_BUCKET_NAME=physioplus-assets,GCS_RESULTS_BUCKET_NAME=physioplus-assets,GCS_INPUT_BUCKET_NAME=physioplus-inputs,ENVIRONMENT=production,FRONTEND_URL=https://physioai-b5805.web.app,BACKEND_BASE_URL=https://core-api-570782811346.europe-west1.run.app,MEDIAPIPE_WORKER_URL=https://mediapipe-worker-570782811346.europe-west1.run.app,MOVENET_WORKER_URL=https://movenet-worker-570782811346.europe-west1.run.app,SMPL_WORKER_URL=https://smpl-worker-570782811346.europe-west1.run.app,ANNY_WORKER_URL=https://anny-worker-570782811346.europe-west1.run.app ^
    --set-secrets GOOGLE_API_KEY=google-api-key:latest,GOOGLE_CLIENT_ID=google-client-id:latest,GOOGLE_CLIENT_SECRET=google-client-secret:latest
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
cd ..\..

echo.
echo [2/5] Deploying MediaPipe Worker...
cd services\mediapipe
call gcloud builds submit --tag %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/mediapipe-worker:latest .
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
REM Note: For Pull-based workers on Cloud Run, we should use --no-cpu-throttling (always on) or Cloud Run Jobs.
REM Here we deploy as a Service with a dummy port/healthcheck or rely on background processing.
REM Ideally, switch to Push Subscription or Cloud Run Jobs. 
REM For now deploying as service with min-instances 1 to keep listening.
call gcloud run deploy mediapipe-worker ^
    --image %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/mediapipe-worker:latest ^
    --platform managed ^
    --region %REGION% ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 1 ^
    --memory 2Gi ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROJECT_ID%,PUBSUB_SUBSCRIPTION=sub-mediapipe-work,GCS_BUCKET_NAME=physioplus-assets,GCS_RESULTS_BUCKET_NAME=physioplus-assets,GCS_INPUT_BUCKET_NAME=physioplus-inputs,MESH_RECONSTRUCTION_JOB_TYPE=anny
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
cd ..\..

echo.
echo [3/5] Deploying MoveNet Worker...
cd services\movenet
call gcloud builds submit --tag %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/movenet-worker:latest .
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy movenet-worker ^
    --image %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/movenet-worker:latest ^
    --platform managed ^
    --region %REGION% ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 1 ^
    --memory 2Gi ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROJECT_ID%,PUBSUB_SUBSCRIPTION=sub-movenet-work,GCS_BUCKET_NAME=physioplus-assets,GCS_RESULTS_BUCKET_NAME=physioplus-assets,GCS_INPUT_BUCKET_NAME=physioplus-inputs
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
cd ..\..

echo.
echo [4/5] Deploying Anny Worker...
cd services\anny
call gcloud builds submit --tag %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/anny-worker:latest .
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy anny-worker ^
    --image %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/anny-worker:latest ^
    --platform managed ^
    --region %REGION% ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 1 ^
    --memory 4Gi ^
    --cpu 4 ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROJECT_ID%,PUBSUB_SUBSCRIPTION=sub-anny-work,GCS_BUCKET_NAME=physioplus-assets,GCS_RESULTS_BUCKET_NAME=physioplus-assets,GCS_INPUT_BUCKET_NAME=physioplus-inputs,ANNY_TOPOLOGY=notoes_collapse5pc,ANNY_RIG=default-noeyes-notongue-noexpression-notoes-nohands-nobreasts,ANNY_NATIVE_COORDINATE_FRAME=z_up,ANNY_PRELOAD_MODEL=1
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
cd ..\..

echo.
echo [5/5] Deploying SMPL Worker (legacy fallback)...
cd services\smpl
call gcloud builds submit --tag %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/smpl-worker:latest .
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy smpl-worker ^
    --image %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/smpl-worker:latest ^
    --platform managed ^
    --region %REGION% ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 1 ^
    --memory 4Gi ^
    --cpu 4 ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROJECT_ID%,PUBSUB_SUBSCRIPTION=sub-smpl-work,GCS_BUCKET_NAME=physioplus-assets,GCS_RESULTS_BUCKET_NAME=physioplus-assets,GCS_INPUT_BUCKET_NAME=physioplus-inputs
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
cd ..\..

echo.
echo ===================================================
echo DEPLOYMENT COMPLETE
echo ===================================================
pause


