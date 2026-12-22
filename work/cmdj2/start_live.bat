@echo off
setlocal EnableExtensions
rem HeadlessRetro CMDJ2 live HD launcher (analogue of rustdos_vram_stream\start_live.bat).
rem It only sets the emulator environment variables, then runs:
rem   cmdj2_live_render.py  (tails HRC_PLANE_BINLOG -> v3.1 route -> HD PNG)
rem   live_view.py         (separate Tk window, watches HD latest.png)
rem   rust-dos.exe         (user-played CMDJ2 window, normal real-time mode)
rem No debug server and no deterministic capture is involved.

set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..\..") do set "ROOT=%%~fI"
for %%I in ("%ROOT%\..\_tools\rust-dos-src\target\debug") do set "RUSTDOS_DIR=%%~fI"
set "RUSTDOS_EXE=%RUSTDOS_DIR%\rust-dos.exe"
set "GAME_DIR=%ROOT%\work\cmdj2\rustdos\c"
set "LIVE_RENDER=%SCRIPT_DIR%cmdj2_live_render.py"
set "LIVE_VIEW=%ROOT%\work\rustdos_vram_stream\live_view.py"

if not exist "%RUSTDOS_EXE%" goto :bad_rustdos
if not exist "%GAME_DIR%\GAME.EXE" goto :bad_game
if not exist "%LIVE_RENDER%" goto :bad_scripts
if not exist "%LIVE_VIEW%" goto :bad_scripts

rem Unique per-launch input/output directory; old runs are not mixed in.
set "STAMP="
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "STAMP=%%i"
if not defined STAMP set "STAMP=%RANDOM%%RANDOM%"
set "RUN_DIR=%ROOT%\work\cmdj2\live_runs\run_%STAMP%"
if exist "%RUN_DIR%" set "RUN_DIR=%RUN_DIR%_%RANDOM%"
mkdir "%RUN_DIR%\input" 2>nul
if errorlevel 1 goto :bad_dir

rem HRC_FRAME_BINLOG is needed for the shared display-present hook; the
rem plane snapshot is what cmdj2_live_render.py actually reads.
set "HRC_IMAGE_LOG=%RUN_DIR%\input\states.jsonl"
set "HRC_FRAME_BINLOG=%RUN_DIR%\input\frames.bin"
set "HRC_PLANE_BINLOG=%RUN_DIR%\input\planes.bin"
set "HRC_FRAME_MIN_MS=250"
set "HRC_VRAM_STREAM="
set "HRC_IMAGE_BINLOG="
set "HRC_PALETTE_BINLOG="
set "HRC_CONTENT_DUMP="
set "SDL_VIDEO_DRIVER="

> "%RUN_DIR%\run_info.txt" echo HeadlessRetro CMDJ2 live run
>> "%RUN_DIR%\run_info.txt" echo root=%ROOT%
>> "%RUN_DIR%\run_info.txt" echo game=%GAME_DIR%
>> "%RUN_DIR%\run_info.txt" echo input=%RUN_DIR%\input
>> "%RUN_DIR%\run_info.txt" echo output=%RUN_DIR%\live_out%

echo ============================================================
echo  HeadlessRetro CMDJ2 live HD
echo  run dir: %RUN_DIR%
echo.
echo  Starting cmdj2_live_render (watches plane snapshots) ...
start "CMDJ2 live-render" /min cmd /k python -u "%LIVE_RENDER%" --input-dir "%RUN_DIR%\input" --out-dir "%RUN_DIR%\live_out" --plane-file planes.bin --follow

rem Wait until the renderer created its output directory (max ~20s).
set /a WAIT_TRIES=0
:wait_out
if exist "%RUN_DIR%\live_out\frames" goto :out_ready
set /a WAIT_TRIES+=1
if %WAIT_TRIES% GEQ 20 goto :bad_live
ping -n 2 127.0.0.1 >nul
goto :wait_out

:out_ready
echo  Starting live_view (HD image window) ...
start "CMDJ2 live-view" cmd /k python "%LIVE_VIEW%" --hd-dir "%RUN_DIR%\live_out"
ping -n 2 127.0.0.1 >nul

echo  Starting rust-dos ... play CMDJ2 in the rust-dos window.
start "rust-dos (CMDJ2)" /D "%ROOT%" "%RUSTDOS_EXE%" --no-config -d "%GAME_DIR%" --cycles 30000 --audio-output null --no-run-lock

echo.
echo  Windows opened:
echo    - rust-dos (CMDJ2): play here (menu: Enter = start, arrows move)
echo    - CMDJ2 live-view:  HD output (waiting until first HD frame)
echo    - CMDJ2 live-render: minimized console; plane tail + v3.1 route + HD
echo.
echo  Input files:  %RUN_DIR%\input
echo  HD output:    %RUN_DIR%\live_out\frames\latest.png
echo  Run summary:  %RUN_DIR%\live_out\live_summary.json (on renderer exit)
echo.
echo  You can close this launcher window now. Close CMDJ2 live-view when done.
ping -n 6 127.0.0.1 >nul
exit /b 0

:bad_rustdos
echo ERROR: rust-dos.exe not found: %RUSTDOS_EXE%
goto :fail

:bad_game
echo ERROR: CMDJ2 GAME.EXE not found: %GAME_DIR%\GAME.EXE
goto :fail

:bad_scripts
echo ERROR: cmdj2_live_render.py or live_view.py not found
echo   %LIVE_RENDER%
echo   %LIVE_VIEW%
goto :fail

:bad_dir
echo ERROR: cannot create run directory: %RUN_DIR%
goto :fail

:bad_live
echo ERROR: cmdj2_live_render did not create %RUN_DIR%\live_out\frames
echo Check the CMDJ2 live-render console window for details.
goto :fail

:fail
echo.
echo Check the live-render console window for details.
pause
exit /b 1
