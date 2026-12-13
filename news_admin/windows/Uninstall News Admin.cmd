@echo off
rem Removes the app and its shortcut. Your private data folder is kept.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall.ps1"
pause
