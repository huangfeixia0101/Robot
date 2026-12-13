
@echo off
setlocal EnableExtensions EnableDelayedExpansion
title ESP32 USB Permission Repair

set "ADB=D:\robot\platform-tools-latest-windows\platform-tools\adb.exe"
set "TMPFILE=%TEMP%\adb_devices_list.txt"
set "TARGETFILE=%TEMP%\adb_target_device.txt"

echo.
echo ==========================================
echo       ESP32 USB Permission Repair
echo ==========================================
echo.

if not exist "%ADB%" (
    echo [ERROR] ADB not found:
    echo %ADB%
    pause
    exit /b 1
)

echo [1/3] Checking ADB devices...

"%ADB%" devices -l
"%ADB%" devices -l > "%TMPFILE%"

echo.
echo [2/3] Finding Xiaomi phone...

REM Only select the intended phone model
findstr /C:"model:M2007J17C" "%TMPFILE%" > "%TARGETFILE%"

set "DEVICE="
set /a COUNT=0

for /f "usebackq tokens=1,2" %%A in ("%TARGETFILE%") do (
    if "%%B"=="device" (
        set "DEVICE=%%A"
        set /a COUNT+=1
    )
)

if "!COUNT!"=="0" (
    echo [ERROR] Xiaomi phone not found or ADB unauthorized.
    echo Please check ADB connection.
    del "%TMPFILE%" "%TARGETFILE%" 2>nul
    pause
    exit /b 1
)

if not "!COUNT!"=="1" (
    echo [ERROR] Multiple matching phones found.
    echo Please disconnect the extra devices.
    del "%TMPFILE%" "%TARGETFILE%" 2>nul
    pause
    exit /b 1
)

echo Selected phone: !DEVICE!

echo.
echo [3/3] Finding ESP32 and fixing permission...

"%ADB%" -s "!DEVICE!" shell "id"

"%ADB%" -s "!DEVICE!" shell "found=0; for d in /sys/bus/usb/devices/*; do [ -f \"$d/idVendor\" ] || continue; [ \"$(cat \"$d/idVendor\")\" = \"303a\" ] || continue; [ \"$(cat \"$d/idProduct\")\" = \"1001\" ] || continue; bus=$(printf '%%03d' \"$(cat \"$d/busnum\")\"); dev=$(printf '%%03d' \"$(cat \"$d/devnum\")\"); node=/dev/bus/usb/$bus/$dev; [ -e \"$node\" ] || continue; chmod 666 \"$node\" || exit 2; echo ESP32_FOUND:$node; ls -l \"$node\"; found=1; done; [ \"$found\" = 1 ] || { echo ESP32_NOT_FOUND; exit 3; }"

if errorlevel 1 (
    echo.
    echo [ERROR] Repair failed.
    echo Check ESP32 connection and Android root permission.
    del "%TMPFILE%" "%TARGETFILE%" 2>nul
    pause
    exit /b 1
)

del "%TMPFILE%" "%TARGETFILE%" 2>nul

echo.
echo ==========================================
echo [SUCCESS] ESP32 USB permission repaired.
echo You can now run auto_car_brain.py
echo ==========================================
pause
