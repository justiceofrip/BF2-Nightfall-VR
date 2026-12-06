@echo off
setlocal EnableDelayedExpansion
set "INI=%~dp0ps2light.ini"
if not exist "%INI%" (
    echo [ERROR] ps2light.ini not found next to this script!
    echo Make sure this file is inside your Battlefield 2 root folder.
    pause
    exit /b 1
)

set "CUR=0"
for /f "usebackq tokens=1,* delims==" %%A in ("%INI%") do (
    if /i "%%A"=="globalNight" set "CUR=%%B"
)

if "%CUR%"=="0" (
    set "NEXT=2"
    set "STATUS=ON  (All stock/custom daytime maps will play at NIGHT!)"
) else (
    set "NEXT=0"
    set "STATUS=OFF (Day maps stay DAY; the 6 Nightfall maps still play at NIGHT.)"
)

powershell -NoProfile -Command "$p='%INI%'; $t=Get-Content -Raw $p; if ($t -match '(?m)^globalNight=') { $t=$t -replace '(?m)^globalNight=\d+', 'globalNight=%NEXT%' } else { $t += \"`r`nglobalNight=%NEXT%`r`n\" }; Set-Content -NoNewline -Path $p -Value $t"

echo.
echo ====================================================================
echo   ALL-MAPS NIGHTFALL IS NOW: %STATUS%
echo ====================================================================
echo.
echo   Tip: You can also press F8 in-game at any time to switch
echo        Day ^<^-^> Nightfall live (automatically saved!).
echo.
timeout /t 4 >nul
