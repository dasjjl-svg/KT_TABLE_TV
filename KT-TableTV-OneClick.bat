@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

rem The three Lineage-* launchers pass their legacy Live-USB subcommands.
if "%~1"=="" goto :installer
if "%~1"=="--verify" goto :installer
if "%~1"=="--changes" goto :installer
if "%~1"=="--stock" goto :installer
if "%~1"=="selftest" goto :installer
set "TAG=%CT1105_RELEASE_TAG%"
if "%TAG%"=="" set "TAG=v0.33-liveusb"
set "BASE=https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/%TAG%"
set "BIN_DIR=%~dp0runtime\bin"
set "EXE=%BIN_DIR%\KT-TableTV-OneClick-Windows-x64.exe"
set "SHA_FILE=%BIN_DIR%\KT-TableTV-OneClick-Windows-x64.exe.sha256"

if not exist "%BIN_DIR%" mkdir "%BIN_DIR%"

if not exist "%EXE%" (
    echo [KT-TableTV-OneClick] 파이썬 불필요 올인원 실행파일 다운로드 중...
    curl.exe -fL "%BASE%/KT-TableTV-OneClick-Windows-x64.exe.sha256" -o "%SHA_FILE%" || goto :fallback_py
    curl.exe -fL "%BASE%/KT-TableTV-OneClick-Windows-x64.exe" -o "%EXE%.part" || goto :fallback_py
    powershell -NoProfile -Command "$exp = (Get-Content '%SHA_FILE%' -Raw).Trim().Split()[0].ToLower(); $act = (Get-FileHash -Algorithm SHA256 '%EXE%.part').Hash.ToLower(); if ($exp -ne $act) { Remove-Item '%EXE%.part' -Force; exit 1 }" || (
        echo [!] SHA-256 무결성 검증에 실패했습니다.
        pause
        exit /b 1
    )
    move /y "%EXE%.part" "%EXE%" >nul
)

"%EXE%" %*
exit /b %ERRORLEVEL%

:fallback_py
where py >nul 2>nul && (py -3 -B scripts\lineage_oneclick.py %* & pause & exit /b %ERRORLEVEL%)
where python >nul 2>nul && (python -B scripts\lineage_oneclick.py %* & pause & exit /b %ERRORLEVEL%)
echo [!] 실행파일 다운로드에 실패했습니다. 인터넷 연결을 확인하거나 GitHub Releases에서 KT-TableTV-OneClick-Windows-x64.exe를 직접 받아 실행해 주세요.
pause
exit /b 1

:installer
powershell.exe -NoProfile -File "%~dp0KT-TableTV.ps1" %*
exit /b %ERRORLEVEL%
