@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -3.14 -m venv .venv
if not exist ".venv\Scripts\python.exe" goto failed
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto failed
.venv\Scripts\python.exe -m PyInstaller --noconfirm manager.spec || goto failed
echo Built dist\nDisplay Render Manager.exe
exit /b 0
:failed
echo Build failed. Check Python 3.14 x64 and package access.
pause
exit /b 1
