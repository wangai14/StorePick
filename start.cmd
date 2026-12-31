@echo off
cd /d "%~dp0"
curl.exe -fsS http://127.0.0.1:8731/jobs >nul 2>&1 && goto running
if not exist ".venv\Scripts\python.exe" python -m venv .venv
.venv\Scripts\python.exe -c "import fastapi,uvicorn,bs4,openpyxl,urllib3,defusedxml" 2>nul || .venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto error
echo Open http://127.0.0.1:8731/ in your browser. Keep this window open.
.venv\Scripts\python.exe app.py
if errorlevel 1 goto error
exit /b
:running
start "" "http://127.0.0.1:8731/"
exit /b
:error
pause
