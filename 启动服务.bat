@echo off
chcp 65001 >nul
title 电梯困人预警 · 服务端 (127.0.0.1:18080)
cd /d "%~dp0"

set PY=%~dp0.venv\Scripts\python.exe
if not exist "%PY%" set PY=python

echo ============================================
echo  电梯困人主动预警 · 服务端
echo  地址: http://127.0.0.1:18080/
echo  日志: %~dp0logs\service.log
echo  关闭本窗口即停止服务
echo ============================================
echo.

if not exist "%~dp0logs" mkdir "%~dp0logs"

echo [%date% %time%] start >> "%~dp0logs\service.log"
"%PY%" -m service.main

echo.
echo 服务已退出（退出码 %errorlevel%）。按任意键关闭窗口。
pause >nul
