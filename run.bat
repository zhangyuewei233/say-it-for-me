@echo off
setlocal
cd /d "%~dp0"

if exist "dist\SayItForMe.exe" (
    start "" "dist\SayItForMe.exe" %*
    exit /b
)

where pyw >nul 2>nul && (start "" pyw -3 bg_app.py %* & exit /b)
where pythonw >nul 2>nul && (start "" pythonw bg_app.py %* & exit /b)
where python >nul 2>nul && (python bg_app.py %* & exit /b)
echo Python not found. Run dist\SayItForMe.exe or install Python 3.10+.
pause
exit /b 1
