@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title Harbor Mail - Startup
echo 1. Start phone mode at Windows sign-in and remember pairing on this PC
echo 2. Remove automatic startup
echo 3. Cancel
echo.
echo The PC must stay awake and online. The pairing key is stored in your
echo Windows-encrypted vault. Only enable this on your own trusted PC.
choice /c 123 /n /m "Choose 1, 2 or 3: "
if errorlevel 3 exit /b
if errorlevel 2 goto disable
set "HM_STARTUP=enable"
goto apply
:disable
set "HM_STARTUP=disable"
:apply
set "HM_DIR=%CD%"
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $path=Join-Path ([Environment]::GetFolderPath('Startup')) 'Harbor Mail Phone.lnk'; $shell=New-Object -ComObject WScript.Shell; $link=$shell.CreateShortcut($path); $target=Join-Path $env:HM_DIR 'Launch Harbor Mail.cmd'; if((Test-Path -LiteralPath $path) -and ($link.TargetPath -ne $target -or $link.Arguments -ne 'startup-phone')){throw 'An unrelated shortcut already exists. No changes made.'}; if($env:HM_STARTUP -eq 'enable'){$link.TargetPath=$target; $link.WorkingDirectory=$env:HM_DIR; $link.Arguments='startup-phone'; $link.WindowStyle=7; $link.Save(); Write-Host 'Enabled for your Windows account. Starts at next sign-in.'}else{if(Test-Path -LiteralPath $path){Remove-Item -LiteralPath $path}; Write-Host 'Automatic startup disabled. Launch with Phone once to replace the remembered key.'}"
if errorlevel 1 goto done
if "%HM_STARTUP%"=="disable" goto done
echo Close any existing Harbor Mail terminal before starting now.
choice /m "Start Harbor Mail with remembered phone pairing now"
if errorlevel 2 goto done
call "%~dp0Launch Harbor Mail.cmd" startup-phone
exit /b
:done
pause
