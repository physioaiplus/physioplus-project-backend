@echo off
SET GCLOUD=C:\Users\Luca\AppData\Local\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd
SET PROJECT_ID=physioai-staging
SET REGION=europe-west1
SET REPO=backend-repo

SET RESULTS_BUCKET=physioplus-assets-staging
SET INPUT_BUCKET=physioplus-inputs-staging

echo ===================================================
echo [STAGING] REDEPLOY POSE WORKERS
echo Project: %PROJECT_ID%
echo Region: %REGION%
echo ===================================================

echo.
echo [1/2] Building ^& Deploying MediaPipe Worker (Staging)...
cd services\mediapipe
call "%GCLOUD%" builds submit --project %PROJECT_ID% --tag %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/mediapipe-worker:staging .
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call "%GCLOUD%" run deploy mediapipe-worker-staging --project %PROJECT_ID% ^
    --image %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/mediapipe-worker:staging ^
    --platform managed ^
    --region %REGION% ^
    --no-allow-unauthenticated ^
    --no-cpu-throttling ^
    --min-instances 0 ^
    --memory 2Gi ^
    --set-env-vars GOOGLE_CLOUD_PROJECT=%PROJECT_ID%,PUBSUB_SUBSCRIPTION=sub-mediapipe-work-staging,GCS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_RESULTS_BUCKET_NAME=%RESULTS_BUCKET%,GCS_INPUT_BUCKET_NAME=%INPUT_BUCKET%,PUBSUB_TOPIC_JOBS=scan-jobs-staging,ENVIRONMENT=staging
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
cd ..\..

echo.
echo [2/2] Building ^& Deploying MoveNet Worker (Staging)...
cd services\movenet
call "%GCLOUD%" builds submit --project %PROJECT_ID% --tag %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO%/movenet-worker:staging .
if %ERRORLEVEL% NEQ 0 exit /b %ERRORLEVEL%
call "%GCLOUD%" run deploy movenet-worker-staging --project %PROJECT_ID% ^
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

echo.
echo ===================================================
echo STAGING WORKER REDEPLOY COMPLETE
echo ===================================================
