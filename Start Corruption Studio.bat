@echo off
rem Starts Corruption Studio. The first time, it installs the Python add-ons it needs.
cd /d "%~dp0"
title Corruption Studio
if not exist corruption_studio.py goto not_extracted
where py >nul 2>nul
if errorlevel 1 goto no_python
py -c "import PySide6, minecraft_launcher_lib, pyautogui, PIL, psutil" >nul 2>nul
if errorlevel 1 goto install
goto start

:install
echo First start: installing the add-ons Corruption Studio needs.
echo That is about 100 MB and takes a few minutes, one time only.
echo.
py -m pip install -r requirements.txt
if errorlevel 1 goto install_failed
echo.
echo Done. Opening Corruption Studio...

:start
start "" pyw corruption_studio.py %*
exit /b 0

:not_extracted
echo.
echo corruption_studio.py was not found next to this file.
echo This usually means the zip was not extracted first: right-click Corruption_Studio.zip,
echo choose Extract All, then run this file from the folder that appears.
echo.
pause
exit /b 1

:no_python
echo.
echo Python is not installed, or it was installed without "Add python.exe to PATH".
echo Get it from https://www.python.org/downloads/ - tick "Add python.exe to PATH" in the
echo installer - then run this file again. README.html, Part 1, shows each step.
echo.
pause
exit /b 1

:install_failed
echo.
echo Installing the add-ons failed. The red text above says why; the usual causes are no
echo internet connection or a very new Python. See Troubleshooting in README.html.
echo.
pause
exit /b 1
