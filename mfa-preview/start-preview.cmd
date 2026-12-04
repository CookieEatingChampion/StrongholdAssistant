@echo off
"%~dp0..\app\.venv\Scripts\python.exe" "%~dp0launch.py" %*
if errorlevel 1 pause
