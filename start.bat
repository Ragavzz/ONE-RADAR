@echo off
title One Radar
echo ========================================================
echo              Starting One Radar Platform
echo ========================================================
echo.

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
pause
