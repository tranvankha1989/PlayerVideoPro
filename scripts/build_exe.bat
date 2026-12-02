@echo off
rem Build ban exe doc lap: dist\PlayerzzVideo.exe (may nguoi dung khong can cai Python).
rem libmpv-2.dll va ffmpeg.exe KHONG nam trong exe: app tu tai components.zip lan dau (xem playerzz\components.py).
setlocal
cd /d "%~dp0.."
set "ROOT=%CD%"
set "OUT=%~1"
if "%OUT%"=="" set "OUT=dist"

py -3.11 -m pip install -r requirements.txt pyinstaller || (echo Khong cai duoc thu vien. & exit /b 1)
py -3.11 -m unittest discover -s tests -t . || (echo Test that bai, dung build. & exit /b 1)
if not exist build mkdir build
py -3.11 -m playerzz.icons build\icon.ico || (echo Khong tao duoc icon. & exit /b 1)
py -3.11 -m PyInstaller --noconfirm --clean --workpath build --distpath "%OUT%" scripts\PlayerzzVideo.spec || (echo Build that bai. & exit /b 1)
echo Da tao %OUT%\PlayerzzVideo.exe
