@echo off
chcp 65001 >nul
cd /d "%~dp0"
python "%~dp0uart_usb_coldboot.py" %*
if errorlevel 1 (
    echo.
    echo [!] 오류가 발생했습니다. 위 안내 메시지를 확인해 주세요.
    pause
)
