@echo off
SET PROJECT_ID=physioai-b5805
SET REGION=europe-west1
SET REPO=physioplus-repo

echo ===================================================
SETTING UP ARTIFACT REGISTRY CLEANUP POLICY
Repo: %REPO%
Policy: Delete > 15 days, Keep last 3
===================================================

echo Applying cleanup policy from cleanup_policy.json...
call gcloud artifacts repositories set-cleanup-policies %REPO% ^
    --project=%PROJECT_ID% ^
    --location=%REGION% ^
    --policy=cleanup_policy.json ^
    --quiet

echo.
echo Cleanup policy applied successfully.
echo.
echo [BONUS] Checking for untagged images to delete manually...
call gcloud artifacts docker images list %REGION%-docker.pkg.dev/%PROJECT_ID%/%REPO% --filter="NOT tags:*" --format="get(package)" > untagged_images.txt

for /f "tokens=*" %%a in (untagged_images.txt) do (
    echo Deleting untagged image: %%a
    call gcloud artifacts docker images delete %%a --quiet --delete-tags
)

del untagged_images.txt
echo Done.
pause
