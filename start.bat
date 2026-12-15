@echo off
setlocal
cd /d "%~dp0"
if not defined STUDY_RUNTIME set "STUDY_RUNTIME=%TEMP%\study-buddy-phase01-runtime"
if exist "%STUDY_RUNTIME%\python\cpython-3.12.13-windows-x86_64-none\python.exe" set "PATH=%STUDY_RUNTIME%\python\cpython-3.12.13-windows-x86_64-none;%PATH%"
if exist "%STUDY_RUNTIME%\node\node-v20.20.2-win-x64\node.exe" set "PATH=%STUDY_RUNTIME%\node\node-v20.20.2-win-x64;%PATH%"
python -c "import sys; assert sys.version_info[:2]==(3,12)" || (echo Python 3.12 required & exit /b 1)
node -e "process.exit(process.versions.node.startsWith('20.') ? 0 : 1)" || (echo Node 20 required & exit /b 1)
if not exist ".venv\Scripts\python.exe" python -m venv .venv
if errorlevel 1 exit /b 1
set "PIP_CONFIG_FILE=%CD%\docker\pip.conf"
set "PYTHONPATH=%CD%\backend"
.venv\Scripts\python.exe -m pip install -q -r backend\requirements.lock || exit /b 1
if not exist backend\app\static\index.html (
    call npm.cmd --prefix frontend ci || exit /b 1
    call npm.cmd --prefix frontend run build || exit /b 1
)
.venv\Scripts\python.exe -m app
exit /b %errorlevel%
