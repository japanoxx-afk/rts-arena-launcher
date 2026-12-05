@echo off
setlocal
call "%~dp0vcvars.cmd"
if errorlevel 1 exit /b 1
cd /d "%~dp0.."
if not exist dist\native mkdir dist\native
set "extra="
set "output=MythReplay"
if /I "%~1"=="test" set "extra=/DMYTH_REPLAY_TEST"
if /I "%~1"=="test" set "output=MythReplayTest"
if /I "%~1"=="observer-test" set "extra=/DMYTH_OBSERVER_CAMERA_TEST"
if /I "%~1"=="observer-test" set "output=MythReplayObserverTest"
if /I "%~1"=="hud-test" set "extra=/DMYTH_HUD_TEST"
if /I "%~1"=="hud-test" set "output=MythHudTest"
if /I "%~1"=="sync-test" set "extra=/DMYTH_SYNC_TEST"
if /I "%~1"=="sync-test" set "output=MythSyncTest"
if /I "%~1"=="perf-test" set "extra=/DMYTH_SYNC_TEST /DMYTH_PERF_TEST /DMYTH_REPLAY_TEST"
if /I "%~1"=="perf-test" set "output=MythRenderPerf"
if /I "%~1"=="perf-baseline" set "extra=/DMYTH_SYNC_TEST /DMYTH_PERF_TEST /DMYTH_REPLAY_TEST /DMYTH_TEXT_NO_CACHE"
if /I "%~1"=="perf-baseline" set "output=MythRenderPerfBaseline"
cl /nologo /utf-8 /std:c++17 /EHsc /W4 /O2 /MT /LD /DMMP2P_EMBEDDED %extra% native\replay.cpp native\mmp2p.c /Fo:dist\native\ /Fe:dist\native\%output%.dll /link user32.lib gdi32.lib ole32.lib strmiids.lib ws2_32.lib
exit /b %errorlevel%
