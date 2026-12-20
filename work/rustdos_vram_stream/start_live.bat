@echo off
setlocal EnableExtensions
rem HeadlessRetro live block-HD demo launcher.
rem It only sets the emulator environment variables, then runs:
rem   live_render.py (file watcher, incremental block-HD engine)
rem   live_view.py   (separate Tk window, watches HD PNGs only)
rem   rust-dos.exe   (user-played window, normal real-time mode)
rem No debug server / deterministic capture is involved.

set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..\..") do set "ROOT=%%~fI"
for %%I in ("%ROOT%\..\_tools\rust-dos-src\target\debug") do set "RUSTDOS_DIR=%%~fI"
set "RUSTDOS_EXE=%RUSTDOS_DIR%\rust-dos.exe"
set "GAME_DIR=%ROOT%\work\sword\rustdos\c"

if not exist "%RUSTDOS_EXE%" goto :bad_rustdos
if not exist "%GAME_DIR%\GAME.EXE" goto :bad_game
if not exist "%SCRIPT_DIR%live_render.py" goto :bad_scripts
if not exist "%SCRIPT_DIR%live_view.py" goto :bad_scripts

rem Unique per-launch input/output directory; old runs are not mixed in.
set "STAMP="
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "STAMP=%%i"
if not defined STAMP set "STAMP=%RANDOM%%RANDOM%"
set "RUN_DIR=%ROOT%\work\rustdos_vram_stream\live_runs\run_%STAMP%"
if exist "%RUN_DIR%" set "RUN_DIR=%RUN_DIR%_%RANDOM%"
mkdir "%RUN_DIR%\input\content" 2>nul
if errorlevel 1 goto :bad_dir

set "HRC_IMAGE_LOG=%RUN_DIR%\input\states.jsonl"
set "HRC_VRAM_STREAM=%RUN_DIR%\input\vram.bin"
set "HRC_PALETTE_BINLOG=%RUN_DIR%\input\palette.bin"
set "HRC_CONTENT_DUMP=%RUN_DIR%\input\content"
set "SDL_VIDEO_DRIVER="

> "%RUN_DIR%\run_info.txt" echo HeadlessRetro live run
>> "%RUN_DIR%\run_info.txt" echo root=%ROOT%
>> "%RUN_DIR%\run_info.txt" echo game=%GAME_DIR%
>> "%RUN_DIR%\run_info.txt" echo input=%RUN_DIR%\input
>> "%RUN_DIR%\run_info.txt" echo output=%RUN_DIR%\live_out%

echo ============================================================
echo  HeadlessRetro Live block-HD demo
echo  run dir: %RUN_DIR%
echo.
echo  Starting live_render (watches environment files) ...
start "HRC live-render" /min cmd /k python -u "%SCRIPT_DIR%live_render.py" --input-dir "%RUN_DIR%\input" --out-dir "%RUN_DIR%\live_out" --seed-root "%SCRIPT_DIR%sword" --follow

rem Wait until live_render created its output directory (max ~20s).
set /a WAIT_TRIES=0
:wait_out
if exist "%RUN_DIR%\live_out" goto :out_ready
set /a WAIT_TRIES+=1
if %WAIT_TRIES% GEQ 20 goto :bad_live
ping -n 2 127.0.0.1 >nul
goto :wait_out

:out_ready
echo  Starting live_view (HD image window) ...
start "HRC live-view" cmd /k python "%SCRIPT_DIR%live_view.py" --hd-dir "%RUN_DIR%\live_out"
ping -n 2 127.0.0.1 >nul

echo  Starting rust-dos ... play in the rust-dos window.
start "rust-dos (SWORD)" /D "%ROOT%" "%RUSTDOS_EXE%" --no-config -d "%GAME_DIR%" --cycles 30000 --audio-output null --no-run-lock

echo.
echo  Windows opened:
echo    - rust-dos (SWORD): play here
echo    - HRC live-view:   HD output (waiting until first HD frame)
echo    - HRC live-render: minimized console; file watcher/state machine
echo.
echo  Input files:  %RUN_DIR%\input
echo  HD output:    %RUN_DIR%\live_out\frames\latest.png
echo  Run summary:  %RUN_DIR%\live_out\live_summary.json (after live_render stops)
echo.
echo  You can close this launcher window now. Close HRC live-view when done.
ping -n 6 127.0.0.1 >nul
exit /b 0

:bad_rustdos
echo ERROR: rust-dos.exe not found: %RUSTDOS_EXE%
goto :fail

:bad_game
echo ERROR: SWORD GAME.EXE not found: %GAME_DIR%\GAME.EXE
goto :fail

:bad_scripts
echo ERROR: live_render.py / live_view.py not found in %SCRIPT_DIR%
goto :fail

:bad_dir
echo ERROR: cannot create run directory: %RUN_DIR%
goto :fail

:bad_live
echo ERROR: live_render did not create %RUN_DIR%\live_out
goto :fail

:fail
echo.
echo Check the live-render console window for details.
pause
exit /b 1
