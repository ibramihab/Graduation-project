@echo off
:: Makes EVE-NG "Capture" open Wireshark WITHOUT the black window.
:: The black window is still there, only hidden: it carries the traffic from EVE to Wireshark.
:: To undo: double-click "C:\Program Files\EVE-NG\win7_64bit_wireshark.reg".

:: Needs Administrator (it changes a Windows setting)
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator privileges...
    powershell -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)

set "EVE_DIR=C:\Program Files\EVE-NG"
if not exist "%EVE_DIR%\wireshark_wrapper.bat" (
    echo [ERROR] "%EVE_DIR%\wireshark_wrapper.bat" was not found.
    echo Please install the EVE-NG Windows Client Pack first.
    pause
    exit /b 1
)

:: The hidden launcher. The capture address is passed WITHOUT extra quotes
:: (extra quotes were what broke the old version: the connection to EVE failed).
(
echo Set WshShell = CreateObject^("WScript.Shell"^)
echo If WScript.Arguments.Count ^> 0 Then
echo     WshShell.Run """C:\Program Files\EVE-NG\wireshark_wrapper.bat"" " ^& WScript.Arguments^(0^), 0, False
echo End If
) > "%EVE_DIR%\wireshark_hidden.vbs"

:: "capture://..." links now go to the hidden launcher
reg add "HKEY_CLASSES_ROOT\capture\shell\open\command" /ve /t REG_SZ /d "wscript.exe \"%EVE_DIR%\wireshark_hidden.vbs\" \"%%1\"" /f

echo.
echo [DONE] Capture in EVE-NG now opens Wireshark without the black window.
echo To undo: double-click "%EVE_DIR%\win7_64bit_wireshark.reg"
pause
