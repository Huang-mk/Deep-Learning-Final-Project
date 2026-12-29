@echo off
setlocal
chcp 65001 >nul
where python.exe >nul 2>nul
if errorlevel 1 (
    py -3 -X utf8 "%~dp0scripts\launch.py" %*
) else (
    python.exe -X utf8 "%~dp0scripts\launch.py" %*
)
if errorlevel 1 pause
