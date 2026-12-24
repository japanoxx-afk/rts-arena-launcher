@echo off
rem Build the in-game menu hook DLL with i686 MinGW. Usage: build.cmd [outdir]
rem Set ESL_CC to the compiler path to override the search.
setlocal
set "OUT=%~1"
if "%OUT%"=="" set "OUT=%~dp0..\dist"
if not exist "%OUT%" mkdir "%OUT%"
set "CC=%ESL_CC%"
if "%CC%"=="" (
  set "CC=i686-w64-mingw32-gcc"
  where i686-w64-mingw32-gcc >nul 2>nul || set "CC=%USERPROFILE%\.cache\bg-toolchain\mingw32\bin\i686-w64-mingw32-gcc.exe"
)
"%CC%" -O2 -s -shared -static-libgcc -Wall -o "%OUT%\esl_menu.dll" "%~dp0esl_menu.c" "%~dp0esl_replay.c" "%~dp0esl_hero.c" "%~dp0esl_crash.c" "%~dp0esl_wide.c" "%~dp0esl_screen.c" "%~dp0esl_window.c" "%~dp0esl_net.c" "%~dp0esl_p2p.c" -lgdi32 -lws2_32 -Wl,--kill-at
