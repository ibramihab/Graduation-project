@echo off
REM Double-click: opens the AI tests screen in your browser (http://localhost:5001).
REM Pick, add, edit or delete questions there, then run them. Nothing is sent to any device.
cd /d "%~dp0.."

if not exist venv\Scripts\python.exe (
    echo Run start.bat once first: it installs the libraries.
    pause
    exit /b
)

echo AI tests screen: http://localhost:5001   Close this window to stop.
venv\Scripts\python.exe evaluation\gui.py
pause
