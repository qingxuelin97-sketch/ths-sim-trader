@echo off
cd /d "%~dp0"
echo Starting THS-Sim A-Share Realistic Orderbook Trading Simulator...
start "" http://127.0.0.1:8765
.venv\Scripts\python.exe run.py
pause
