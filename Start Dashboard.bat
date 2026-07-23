@echo off
REM Launch the QAQC Form Validator local web dashboard, then open the browser.
cd /d "%~dp0"
start "" http://127.0.0.1:8000
".venv\Scripts\python.exe" -m qaqc serve --port 8000
