@echo off
setlocal
SET STAGING_PROJECT_ID=physioai-staging
SET STAGING_REPO=backend-repo
SET PROD_PROJECT_ID=physioai-b5805
SET PROD_REPO=physioplus-repo
SET REGION=europe-west1

echo ===================================================
echo [PRODUCTION] PROMOTE IMAGES FROM STAGING
echo Source: %STAGING_PROJECT_ID% / %STAGING_REPO%
echo Target: %PROD_PROJECT_ID% / %PROD_REPO%
echo Region: %REGION%
echo ===================================================
echo.
echo WARNING: This will deploy the 'staging' tag from STAGING project to PRODUCTION services.
echo Ensure you have verified the staging environment first.
pause

REM 1. Core API (Prod)
echo.
echo [1/4] Promoting Core API to Production...
call gcloud container images add-tag %REGION%-docker.pkg.dev/%STAGING_PROJECT_ID%/%STAGING_REPO%/core-api:staging %REGION%-docker.pkg.dev/%PROD_PROJECT_ID%/%PROD_REPO%/core-api:latest --project %PROD_PROJECT_ID% --quiet
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy physioplus-backend ^
    --image %REGION%-docker.pkg.dev/%PROD_PROJECT_ID%/%PROD_REPO%/core-api:latest ^
    --project %PROD_PROJECT_ID% ^
    --platform managed ^
    --region %REGION% ^
    --allow-unauthenticated ^
    --memory 512Mi ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROD_PROJECT_ID%,PUBSUB_TOPIC_JOBS=scan-jobs,GCS_BUCKET_NAME=physioplus-assets,GCS_RESULTS_BUCKET_NAME=physioplus-assets,GCS_INPUT_BUCKET_NAME=physioplus-inputs,ENVIRONMENT=production,FRONTEND_URL=https://physioai-b5805.web.app,BACKEND_BASE_URL=https://physioplus-backend-570782811346.europe-west1.run.app,MEDIAPIPE_WORKER_URL=https://mediapipe-worker-570782811346.europe-west1.run.app,MOVENET_WORKER_URL=https://movenet-worker-570782811346.europe-west1.run.app,SMPL_WORKER_URL=https://smpl-worker-570782811346.europe-west1.run.app ^
    --set-secrets GOOGLE_API_KEY=google-api-key:latest,GOOGLE_CLIENT_ID=google-client-id:latest,GOOGLE_CLIENT_SECRET=google-client-secret:latest
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%

REM 2. MediaPipe Worker (Prod)
echo.
echo [2/4] Promoting MediaPipe Worker to Production...
call gcloud container images add-tag %REGION%-docker.pkg.dev/%STAGING_PROJECT_ID%/%STAGING_REPO%/mediapipe-worker:staging %REGION%-docker.pkg.dev/%PROD_PROJECT_ID%/%PROD_REPO%/mediapipe-worker:latest --project %PROD_PROJECT_ID% --quiet
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy mediapipe-worker ^
    --image %REGION%-docker.pkg.dev/%PROD_PROJECT_ID%/%PROD_REPO%/mediapipe-worker:latest ^
    --project %PROD_PROJECT_ID% ^
    --platform managed ^
    --region %REGION% ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 1 ^
    --memory 2Gi ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROD_PROJECT_ID%,PUBSUB_SUBSCRIPTION=sub-mediapipe-work,GCS_BUCKET_NAME=physioplus-assets,GCS_RESULTS_BUCKET_NAME=physioplus-assets,GCS_INPUT_BUCKET_NAME=physioplus-inputs,ENVIRONMENT=production
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%

REM 3. MoveNet Worker (Prod)
echo.
echo [3/4] Promoting MoveNet Worker to Production...
call gcloud container images add-tag %REGION%-docker.pkg.dev/%STAGING_PROJECT_ID%/%STAGING_REPO%/movenet-worker:staging %REGION%-docker.pkg.dev/%PROD_PROJECT_ID%/%PROD_REPO%/movenet-worker:latest --project %PROD_PROJECT_ID% --quiet
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy movenet-worker ^
    --image %REGION%-docker.pkg.dev/%PROD_PROJECT_ID%/%PROD_REPO%/movenet-worker:latest ^
    --project %PROD_PROJECT_ID% ^
    --platform managed ^
    --region %REGION% ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 1 ^
    --memory 2Gi ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROD_PROJECT_ID%,PUBSUB_SUBSCRIPTION=sub-movenet-work,GCS_BUCKET_NAME=physioplus-assets,GCS_RESULTS_BUCKET_NAME=physioplus-assets,GCS_INPUT_BUCKET_NAME=physioplus-inputs,ENVIRONMENT=production
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%

REM 4. SMPL Worker (Prod)
echo.
echo [4/4] Promoting SMPL Worker to Production...
call gcloud container images add-tag %REGION%-docker.pkg.dev/%STAGING_PROJECT_ID%/%STAGING_REPO%/smpl-worker:staging %REGION%-docker.pkg.dev/%PROD_PROJECT_ID%/%PROD_REPO%/smpl-worker:latest --project %PROD_PROJECT_ID% --quiet
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call gcloud run deploy smpl-worker ^
    --image %REGION%-docker.pkg.dev/%PROD_PROJECT_ID%/%PROD_REPO%/smpl-worker:latest ^
    --project %PROD_PROJECT_ID% ^
    --platform managed ^
    --region %REGION% ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 0 ^
    --memory 4Gi ^
    --cpu 4 ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROD_PROJECT_ID%,PUBSUB_SUBSCRIPTION=sub-smpl-work,GCS_BUCKET_NAME=physioplus-assets,GCS_RESULTS_BUCKET_NAME=physioplus-assets,GCS_INPUT_BUCKET_NAME=physioplus-inputs,ENVIRONMENT=production
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%

echo.
echo ===================================================
echo PRODUCTION DEPLOYMENT COMPLETE
echo ===================================================
pause


