@echo off
rem Chay app tu ma nguon (de thu truoc khi phat hanh). Ban nay khong tu cai dat, khong tu cap nhat.
set "APP_DIR=%~dp0"
set "PYTHONW=%LocalAppData%\Programs\Python\Python311\pythonw.exe"
if not exist "%PYTHONW%" set "PYTHONW=pythonw.exe"
start "PlayerzzVideo" "%PYTHONW%" "%APP_DIR%app.py" %*
