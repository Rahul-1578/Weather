@echo off
REM Weather Forecast App -> single .exe (Windows)
python -m pip install --upgrade pip
python -m pip install requests matplotlib pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed --name WeatherApp --hidden-import matplotlib.backends.backend_tkagg weather_app.py
echo.
echo Done! Exe yahan hai: dist\WeatherApp.exe
echo (weather_data.json aur weather_cache.json exe ke saath wali folder me banengi)
pause
