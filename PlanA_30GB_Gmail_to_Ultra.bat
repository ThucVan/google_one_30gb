@echo off
chcp 65001 >nul
title Plan A - Công cụ hỗ trợ Google One (30GB + Gmail -> AI Ultra)
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
if not defined PLAN_A_KEEP_NETWORK set PLAN_A_KEEP_NETWORK=1

echo ============================================================
echo   Google One Plan A - Khởi chạy trên Windows
echo ============================================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [LỖI] Không tìm thấy Python trong PATH.
    echo Vui lòng cài Python 3.10 - 3.12 tại: https://www.python.org/downloads/
    echo Lưu ý: Khi cài đặt, nhớ tích chọn "Add Python to PATH".
    echo.
    pause
    exit /b 1
)

python setup_env.py --check-env
if errorlevel 1 (
    echo.
    echo [!] Môi trường chưa đầy đủ ^(thiếu Frida hoặc ADB^).
    echo     Đang tự động chạy trình cài đặt môi trường ^(setup_env.py^)...
    echo.
    python setup_env.py
    if errorlevel 1 (
        echo.
        echo [LỖI] Cài đặt môi trường thất bại. Vui lòng xem hướng dẫn phía trên rồi thử lại.
        echo       Bạn cũng có thể chạy riêng setup-environment.bat để kiểm tra chi tiết.
        echo.
        pause
        exit /b 1
    )
    echo.
    echo [OK] Cài đặt môi trường hoàn tất! Đang mở menu Plan A...
    echo.
)

python plan_a_menu.py
if errorlevel 1 (
    echo.
    echo Chương trình đã kết thúc với mã lỗi %errorlevel%.
    pause
)
