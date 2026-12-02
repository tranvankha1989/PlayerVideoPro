@echo off
rem Phat hanh ban moi len GitHub Releases (chi can tren may nha phat trien).
rem Truoc khi chay: tang APP_VERSION trong playerzz\config.py, ghi release_notes.md (muc "## Co gi moi"), commit.
rem Can: Python 3.11, git, GitHub CLI (gh) da dang nhap. Nguoi dung app KHONG can cac cong cu nay.
setlocal
cd /d "%~dp0.."
set "ROOT=%CD%"

where gh >nul 2>nul || (echo Chua cai GitHub CLI: https://cli.github.com & pause & exit /b 1)
gh auth status >nul 2>nul || (echo Hay chay "gh auth login" truoc. & pause & exit /b 1)

for /f "delims=" %%v in ('py -3.11 -c "from playerzz import config; print(config.APP_VERSION)"') do set "VERSION=%%v"
for /f "delims=" %%r in ('py -3.11 -c "from playerzz import config; print(config.UPDATE_REPO)"') do set "REPO=%%r"
for /f "delims=" %%c in ('py -3.11 -c "from playerzz import components; print(components.COMPONENTS_TAG)"') do set "COMP=%%c"
if "%VERSION%"=="" (echo Khong doc duoc APP_VERSION. & pause & exit /b 1)
echo Phat hanh phien ban %VERSION% len %REPO%

gh release view v%VERSION% -R %REPO% >nul 2>nul && (
    echo Ban v%VERSION% da phat hanh. Hay tang APP_VERSION trong playerzz\config.py.
    pause & exit /b 1
)
git diff --quiet && git diff --cached --quiet || (
    echo Con thay doi chua commit. Hay commit truoc khi phat hanh.
    pause & exit /b 1
)
git push -u origin main || (echo Khong day duoc code len GitHub. & pause & exit /b 1)

rem Thanh phan (libmpv + ffmpeg) chi tai len 1 lan cho moi COMPONENTS_TAG.
gh release view %COMP% -R %REPO% >nul 2>nul || (
    if not exist _deps\components\libmpv-2.dll (echo Thieu _deps\components\libmpv-2.dll & pause & exit /b 1)
    py -3.11 scripts\build_components.py _deps\components build\components || (echo Loi dong goi thanh phan. & pause & exit /b 1)
    gh release create %COMP% build\components\components.zip build\components\components.zip.sha256 -R %REPO% ^
        --title "Thanh phan %COMP% (libmpv + FFmpeg)" --notes "Thanh phan app tu tai lan dau. Khong can tai tay." --latest=false || (
        echo Tai thanh phan that bai. & pause & exit /b 1
    )
)

call scripts\build_exe.bat release || (pause & exit /b 1)
py -3.11 -c "import hashlib; d=open(r'release\PlayerzzVideo.exe','rb').read(); open(r'release\PlayerzzVideo.exe.sha256','w').write(hashlib.sha256(d).hexdigest()+'  PlayerzzVideo.exe\n')"

set "NOTES=--generate-notes"
if exist release_notes.md set "NOTES=--notes-file release_notes.md"
gh release create v%VERSION% release\PlayerzzVideo.exe release\PlayerzzVideo.exe.sha256 -R %REPO% --title "PlayerzzVideo %VERSION%" --latest %NOTES% || (
    echo Tao ban phat hanh that bai. & pause & exit /b 1
)
echo.
echo Da phat hanh v%VERSION%. App cua nguoi dung se tu bao co ban moi.
pause
