@echo off
rem ===============================================================
rem  PakTool2 launcher.  Double-click this file to start.
rem
rem  Layout:
rem    Engine\.venv\      -- Python + PyQt6 runtime
rem    UEMODPakTool\      -- application code and resources
rem    run.bat            -- this launcher
rem
rem  IMPORTANT: keep this file CRLF and ASCII-only.
rem  LF-only or non-ASCII .bat files make cmd mis-parse if/goto,
rem  which can launch the app twice (two windows) or print
rem  "file not found".
rem ===============================================================
setlocal
cd /d "%~dp0"

set "VENV_W=%~dp0Engine\.venv\Scripts\pythonw.exe"
set "VENV_P=%~dp0Engine\.venv\Scripts\python.exe"
set "APP=%~dp0UEMODPakTool\LauncherPackTool.py"

if not exist "%APP%" goto :no_app
if exist "%VENV_W%" goto :run_venv_w
if exist "%VENV_P%" goto :run_venv_p
goto :run_path

:run_venv_w
start "" "%VENV_W%" "%APP%" --from-venv
exit /b 0

:run_venv_p
start "" "%VENV_P%" "%APP%" --from-venv
exit /b 0

:run_path
where pythonw >nul 2>nul
if %errorlevel%==0 goto :run_path_w
where python >nul 2>nul
if %errorlevel%==0 goto :run_path_p
goto :no_python

:run_path_w
start "" pythonw "%APP%"
exit /b 0

:run_path_p
start "" python "%APP%"
exit /b 0

:no_app
echo [ERROR] Launcher not found:
echo    %APP%
echo Make sure run.bat sits next to the Engine and UEMODPakTool folders.
pause
exit /b 1

:no_python
echo [ERROR] No Python runtime found.
echo Engine\.venv is missing and Python is not in PATH.
echo.
echo Create the runtime under the PakTool2 folder:
echo    Engine\.venv\Scripts\python.exe -m venv Engine\.venv
echo    Engine\.venv\Scripts\pip install PyQt6
echo Or install Python 3.11+ and add it to PATH.
pause
exit /b 1
