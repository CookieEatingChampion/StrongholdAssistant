@echo off
echo AlphaArk by Archettto - CC BY-NC 4.0 weights - non-commercial use only
echo First run downloads AlphaArk, models and CPU PyTorch into LocalAppData.
where py >nul 2>nul
if errorlevel 1 (
    python -B "%~dp0setup_alpha_ark.py"
) else (
    py -3 -B "%~dp0setup_alpha_ark.py"
)
if errorlevel 1 pause
