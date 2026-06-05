@echo off
REM Legacy entrypoint kept for muscle memory.
REM Staging workers run through authenticated Pub/Sub push subscriptions.
call "%~dp05_setup_push_subscriptions_staging.bat"
