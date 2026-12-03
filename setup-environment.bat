@echo off
chcp 65001 >nul
title Cài đặt môi trường - Google One Plan A
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

echo ============================================================
echo   Google One Plan A - Cài đặt môi trường một chạm
echo   - Kiểm tra Python (^>= 3.9)
echo   - Cài đặt Frida 16.5.9
echo   - Tìm hoặc tự động tải Android platform-tools (ADB)
echo   - Kết nối giả lập MuMu / Android và tự kiểm tra nhanh
echo ============================================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [LỖI] Không tìm thấy Python trong PATH.
    echo Vui lòng tải và cài Python 3.10 - 3.12 tại:
    echo   https://www.python.org/downloads/
    echo Lưu ý: Khi cài đặt, nhớ tích chọn "Add Python to PATH".
    echo.
    pause
    exit /b 1
)

pause

python setup_env.py

echo.
echo ------------------------------------------------------------
echo   Quá trình cài đặt đã hoàn tất.
echo   Tiếp theo: chạy PlanA_30GB_Gmail_to_Ultra.bat để mở menu.
echo ------------------------------------------------------------
pause
