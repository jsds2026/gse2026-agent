@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo.
echo   正在启动手机看板服务...
echo.
".venv\Scripts\python.exe" src\phone_server.py
pause
