@echo off
rem Build vickyhome-launcher.exe (requires Python 3 with pip on Windows)
cd /d "%~dp0"
echo Installing PyInstaller (if missing)...
pip install --quiet pyinstaller || goto :err
echo Building...
pyinstaller --noconfirm --onefile --noconsole --name vickyhome-launcher vickyhome_launcher.py || goto :err
echo.
echo Built: %~dp0dist\vickyhome-launcher.exe
exit /b 0
:err
echo Build failed.
exit /b 1
