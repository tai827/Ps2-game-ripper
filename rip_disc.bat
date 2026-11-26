@echo off
title Disc to ISO Ripper

rem --- Re-launch as Administrator if not already (needed to read the raw drive) ---
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting administrator rights...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

rem --- Pick Python launcher ---
where py >nul 2>&1 && (set PY=py) || (set PY=python)

echo ============================================
echo           Disc to ISO Ripper
echo ============================================
echo.
echo Optical drives found:
powershell -NoProfile -Command "Get-CimInstance Win32_CDROMDrive | ForEach-Object { '  ' + $_.Drive + '  ' + $_.VolumeName }"
echo.

set /p DRIVE=Drive letter with the disc (e.g. D): 
set /p NAME=Name for the ISO file (no .iso needed): 

set OUT=%USERPROFILE%\Desktop\%NAME%.iso

echo.
echo Ripping %DRIVE% to %OUT%
echo.

%PY% "%~dp0rip_iso_windows.py" %DRIVE% "%OUT%"

echo.
echo Done. Your ISO is on your Desktop (if no errors are shown above).
pause
