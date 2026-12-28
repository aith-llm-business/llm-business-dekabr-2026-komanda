@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -X utf8 run.py --stop
if errorlevel 1 pause
".venv\Scripts\python.exe" -X utf8 run.py --stop --port 18751
if errorlevel 1 pause
