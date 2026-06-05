@echo off
REM ============================================
REM Configure Pub/Sub Push Subscriptions for Staging
REM ============================================
REM
REM USAGE: Run this script after deploying the workers
REM to configure Pub/Sub to send messages via HTTP push.
REM This enables Cloud Run serverless scaling to work correctly.
REM ============================================

SET PROJECT_ID=physioai-staging
SET TOPIC_ID=scan-jobs-staging
SET REGION=europe-west1
SET SERVICE_ACCOUNT=1019788781494-compute@developer.gserviceaccount.com

echo ===================================================
echo [STAGING] Configuring Pub/Sub Push Subscriptions
echo Project: %PROJECT_ID%
echo ===================================================

echo.
echo [0/4] Granting Cloud Run invoke permissions to Pub/Sub push identity...
gcloud run services add-iam-policy-binding mediapipe-worker-staging --project=%PROJECT_ID% --region=%REGION% --member=serviceAccount:%SERVICE_ACCOUNT% --role=roles/run.invoker --quiet
gcloud run services add-iam-policy-binding movenet-worker-staging --project=%PROJECT_ID% --region=%REGION% --member=serviceAccount:%SERVICE_ACCOUNT% --role=roles/run.invoker --quiet
gcloud run services add-iam-policy-binding anny-worker-staging --project=%PROJECT_ID% --region=%REGION% --member=serviceAccount:%SERVICE_ACCOUNT% --role=roles/run.invoker --quiet
gcloud run services add-iam-policy-binding smpl-worker-staging --project=%PROJECT_ID% --region=%REGION% --member=serviceAccount:%SERVICE_ACCOUNT% --role=roles/run.invoker --quiet

echo.
echo [1/4] Configuring MediaPipe Subscription...
gcloud pubsub subscriptions delete sub-mediapipe-work-staging --project=%PROJECT_ID% --quiet 2>nul
gcloud pubsub subscriptions create sub-mediapipe-work-staging --project=%PROJECT_ID% --topic=%TOPIC_ID% --push-endpoint=https://mediapipe-worker-staging-1019788781494.%REGION%.run.app/pubsub --push-auth-service-account=%SERVICE_ACCOUNT% --message-filter="attributes.type = \"mediapipe\"" --ack-deadline=300 --message-retention-duration=7d

echo.
echo [2/4] Configuring MoveNet Subscription...
gcloud pubsub subscriptions delete sub-movenet-work-staging --project=%PROJECT_ID% --quiet 2>nul
gcloud pubsub subscriptions create sub-movenet-work-staging --project=%PROJECT_ID% --topic=%TOPIC_ID% --push-endpoint=https://movenet-worker-staging-1019788781494.%REGION%.run.app/pubsub --push-auth-service-account=%SERVICE_ACCOUNT% --message-filter="attributes.type = \"movenet\"" --ack-deadline=300 --message-retention-duration=7d

echo.
echo [3/4] Configuring Anny Subscription...
gcloud pubsub subscriptions delete sub-anny-work-staging --project=%PROJECT_ID% --quiet 2>nul
gcloud pubsub subscriptions create sub-anny-work-staging --project=%PROJECT_ID% --topic=%TOPIC_ID% --push-endpoint=https://anny-worker-staging-1019788781494.%REGION%.run.app/pubsub --push-auth-service-account=%SERVICE_ACCOUNT% --message-filter="attributes.type = \"anny\"" --ack-deadline=300 --message-retention-duration=7d

echo.
echo [4/4] Configuring SMPL Subscription (legacy fallback)...
gcloud pubsub subscriptions delete sub-smpl-work-staging --project=%PROJECT_ID% --quiet 2>nul
gcloud pubsub subscriptions create sub-smpl-work-staging --project=%PROJECT_ID% --topic=%TOPIC_ID% --push-endpoint=https://smpl-worker-staging-1019788781494.%REGION%.run.app/pubsub --push-auth-service-account=%SERVICE_ACCOUNT% --message-filter="attributes.type = \"smpl\"" --ack-deadline=300 --message-retention-duration=7d

echo.
echo ===================================================
echo PUSH SUBSCRIPTIONS CONFIGURED
echo ===================================================
echo.
gcloud pubsub subscriptions list --project=%PROJECT_ID% --format="table(name,pushConfig.pushEndpoint,filter)"
echo.
