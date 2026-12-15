@echo off
REM Weather Forecast - classic Tk desktop app (double-click karo)
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py
%PY% --version >nul 2>nul || (echo Python nahi mila. python.org se Python 3.12 install karo ^(Add Python to PATH tick karna^). & pause & exit /b 1)
%PY% -m pip install requests matplotlib numpy || (echo pip install fail hua. Upar ka error dekho. & pause & exit /b 1)
%PY% weather_app.py
pause
