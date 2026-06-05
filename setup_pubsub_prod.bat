@echo off
SET PROJECT_ID=physioai-b5805

echo Setting up Pub/Sub Topics and Subscriptions for Project: %PROJECT_ID%

REM Create Topics
call gcloud pubsub topics create scan-jobs --project=%PROJECT_ID%
call gcloud pubsub topics create scan-events --project=%PROJECT_ID%

REM Create Subscriptions with Filters
REM MediaPipe
call gcloud pubsub subscriptions create sub-mediapipe-work ^
    --topic=scan-jobs ^
    --message-filter="attributes.type = \"mediapipe\"" ^
    --ack-deadline=300 ^
    --project=%PROJECT_ID%

REM MoveNet
call gcloud pubsub subscriptions create sub-movenet-work ^
    --topic=scan-jobs ^
    --message-filter="attributes.type = \"movenet\"" ^
    --ack-deadline=300 ^
    --project=%PROJECT_ID%

REM Anny
call gcloud pubsub subscriptions create sub-anny-work ^
    --topic=scan-jobs ^
    --message-filter="attributes.type = \"anny\"" ^
    --ack-deadline=600 ^
    --project=%PROJECT_ID%

REM SMPL
call gcloud pubsub subscriptions create sub-smpl-work ^
    --topic=scan-jobs ^
    --message-filter="attributes.type = \"smpl\"" ^
    --ack-deadline=600 ^
    --project=%PROJECT_ID%

echo Pub/Sub Configuration Complete.
pause
