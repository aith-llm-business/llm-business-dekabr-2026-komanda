@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -X utf8 run.py --demo
if errorlevel 1 pause
