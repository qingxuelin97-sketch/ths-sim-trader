@echo off
cd /d "%~dp0"
echo Starting THS-Sim v2 ...
start "" cmd /c "timeout /t 5 >nul & start http://127.0.0.1:8765"
.venv\Scripts\python.exe run.py
pause
