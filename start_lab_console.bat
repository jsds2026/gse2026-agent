@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo.
echo   正在启动 Lab1 可视化控制台...
echo   浏览器会自动打开 http://127.0.0.1:8787
echo.
".venv\Scripts\python.exe" src\lab_console.py
pause
