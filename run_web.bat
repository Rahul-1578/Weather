@echo off
REM Weather Forecast - web app (double-click karo)
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py
%PY% --version >nul 2>nul || (echo Python nahi mila. python.org se Python 3.12 install karo ^(Add Python to PATH tick karna^). & pause & exit /b 1)
%PY% -m pip install -r requirements.txt || (echo pip install fail hua. Upar ka error dekho. & pause & exit /b 1)
start "" /min powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 80;$i++){ try { Invoke-WebRequest -Uri 'http://127.0.0.1:5000/api/config' -UseBasicParsing -TimeoutSec 1 | Out-Null; break } catch { Start-Sleep -Milliseconds 500 } }; Start-Process 'http://127.0.0.1:5000'"
echo.
echo Server chal raha hai: http://127.0.0.1:5000   ^(band karne ke liye Ctrl+C^)
%PY% web_app.py
pause
