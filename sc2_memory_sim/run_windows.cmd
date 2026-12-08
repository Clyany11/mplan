@echo off
py -3 -B -X utf8 "%~dp0audit.py" game
if errorlevel 1 (
  pause
  exit /b 1
)
start "" "%~dp0results\game\report.html"
