@echo off
rem RTS-Arena build script (ASCII only - cmd.exe reads .bat files in the console code page)
setlocal
cd /d "%~dp0"

set "PY=python"
where python >nul 2>&1 || set "PY=py"

echo [0/3] Installing build tools (pyinstaller, sv-ttk, ziglang, pillow, pefile)...
%PY% -m pip install --quiet pyinstaller sv-ttk ziglang pillow pefile truststore
echo       Building TaejoWanggeon hole punching DLL...
%PY% arena_games\wanggun_p2p\build.py
if errorlevel 1 (
    echo [ERROR] wgp2p build failed.
    pause
    exit /b 1
)
echo       Fetching TaejoWanggeon game patch data...
%PY% tools\fetch_wanggun_data.py
if errorlevel 1 (
    echo [ERROR] TaejoWanggeon patch data download failed.
    pause
    exit /b 1
)
echo       Building rkp2p hole punching DLL...
%PY% arena_games\rhakmu_core\rkp2p\build.py
if errorlevel 1 (
    echo [ERROR] rkp2p build failed.
    pause
    exit /b 1
)

echo [1/3] Running tests...
%PY% -m unittest discover -s tests
if errorlevel 1 (
    echo.
    echo [ERROR] Tests failed. Build stopped.
    pause
    exit /b 1
)

echo [2/3] Building...
%PY% -m PyInstaller --noconfirm --clean RTSArena.spec
if errorlevel 1 (
    echo.
    echo [ERROR] PyInstaller build failed.
    pause
    exit /b 1
)

echo.
echo Done: dist\RTS-Arena\RTS-Arena.exe (app folder)
echo [3/3] Self-test (engine and data inside the app folder)...
start /wait "" "dist\RTS-Arena\RTS-Arena.exe" --self-test "%CD%\selftest.json"
echo Installer: "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DAppVersion=x.y.z /DKorean installer\RTSArena.iss  -^> dist\RTS-Arena-Setup.exe
type selftest.json
pause
