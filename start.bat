@echo off
cd /d "%~dp0"
echo Starting simulator ...
if not exist .venv\Scripts\python.exe (
  echo Creating virtual environment ...
  python -m venv .venv
)
.venv\Scripts\python.exe -c "import numpy, fastapi, uvicorn, wsproto" 2>nul || .venv\Scripts\python.exe -m pip install -r requirements.txt
start "" cmd /c "timeout /t 6 >nul & start http://127.0.0.1:8765"
.venv\Scripts\python.exe run.py
pause
