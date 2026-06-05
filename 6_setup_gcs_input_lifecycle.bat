@echo off
SET PROJECT_ID=physioai-b5805
SET BUCKET=physioplus-inputs

echo ===================================================
echo SETTING UP GCS RAW INPUT LIFECYCLE
echo Bucket: %BUCKET%
echo Rule: Delete .webm scan inputs after 1 day
echo ===================================================

echo Applying lifecycle policy from gcs_inputs_lifecycle.json...
call gcloud storage buckets update gs://%BUCKET% ^
    --project=%PROJECT_ID% ^
    --lifecycle-file=gcs_inputs_lifecycle.json

echo.
echo Lifecycle policy applied successfully.
echo Note: Cloud Storage lifecycle changes can take up to 24 hours to take effect.
pause

