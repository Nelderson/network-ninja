@echo off
rem Network Ninja host command for Windows. Usage: ninja.cmd help
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\ninja.ps1" %*
exit /b %ERRORLEVEL%
