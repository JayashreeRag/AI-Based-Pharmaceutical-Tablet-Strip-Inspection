@echo off
title AI-Based Pharmaceutical Tablet Strip Inspection and Defect Detection

echo ========================================
echo  AI-Based Pharmaceutical Tablet Strip Inspection and Defect Detection
echo ========================================
echo.

REM Kill any existing servers on port 8080 and 8888
for /f "tokens=5" %%a in ('netstat -aon ^| find ":8080" ^| find "LISTENING"') do taskkill /f /pid %%a >nul 2>&1
for /f "tokens=5" %%a in ('netstat -aon ^| find ":8888" ^| find "LISTENING"') do taskkill /f /pid %%a >nul 2>&1

echo Starting ESP32-CAM proxy on port 8888...
start "ESP32 Proxy" /b python "d:\AI Tablet Strip Inspection System\proxy.py"

echo Starting dashboard server on port 8080...
start "Dashboard" /b python -m http.server 8080 --directory "d:\AI Tablet Strip Inspection System\dashboard"

REM Wait for servers to start
timeout /t 2 /nobreak >nul

echo.
echo Proxy:     http://localhost:8888/stream?ip=YOUR_ESP32_IP
echo Dashboard: http://localhost:8080
echo.

REM Try Chrome
set CHROME=
if exist "C:\Program Files\Google\Chrome\Application\chrome.exe" (
    set CHROME="C:\Program Files\Google\Chrome\Application\chrome.exe"
)
if exist "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe" (
    set CHROME="C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
)

if "%CHROME%"=="" (
    echo Chrome not found. Opening default browser...
    start http://localhost:8080
) else (
    start "" %CHROME% "http://localhost:8080"
)

echo.
echo Both servers are running. Close this window to stop them.
echo.
pause

REM Clean up on exit
taskkill /f /fi "WINDOWTITLE eq ESP32 Proxy" >nul 2>&1
taskkill /f /fi "WINDOWTITLE eq Dashboard" >nul 2>&1
