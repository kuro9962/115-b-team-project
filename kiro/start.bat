@echo off
rem One-click launcher: starts the server and opens the browser (http://localhost:8000).
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    py server.py
    goto :end
)
where python >nul 2>nul
if %errorlevel%==0 (
    python server.py
    goto :end
)
echo Python 3.9+ was not found. Please install it from https://www.python.org/downloads/
:end
pause
