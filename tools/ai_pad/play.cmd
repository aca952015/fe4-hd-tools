@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0..\.." || exit /b 1
if not exist "ai_pad.py" goto missing
if not exist "tools\ai_pad\route\index.json" goto missing
set "ENGINE=%GODOT_BIN%"
if defined ENGINE goto menu
where godot.exe >nul 2>nul && set "ENGINE=godot.exe"
if defined ENGINE goto menu
for %%f in ("Godot_v4.8*win64.exe" "Godot_v4.8*win64_console.exe") do if exist "%%~ff" set "ENGINE=%%~ff"
if not defined ENGINE goto missing
:menu
echo FE4-HD   AI Gamepad   /   Extended
echo.
echo   A   Prologue        B   Chapter 1       C   Chapter 2
echo   D   Chapter 3       E   Chapter 4       F   Chapter 5
echo   G   Gaiden 1        H   Chapter 6       I   Gaiden 2
echo   J   Chapter 7       K   Gaiden 3        L   Chapter 8
echo   M   Chapter 9       N   Chapter 10      O   Finale
echo   P   All 15 chapters
echo.
echo F7   Toggle controller     F8   Pause / Resume     F10   Quit
choice /C ABCDEFGHIJKLMNOP /N /M "Choose A-P  "
set "SEL=%errorlevel%"
if %SEL% LSS 1 goto fail
if %SEL% GTR 16 goto fail
set "ARG="
for /f "tokens=%SEL%" %%i in ("00 01 02 03 04 05 g1 06 g2 07 g3 08 09 10 11 all") do if not "%%i"=="all" set "ARG=--only=%%i"
python ai_pad.py play --godot "%ENGINE%" %ARG%
if errorlevel 1 goto fail
popd
exit /b 0
:missing
echo Use fe4-hd-tools with Python, Git, Godot 4.8 and a sibling fe4-hd checkout.
echo If needed, set GODOT_BIN to the full path of the Godot executable.
:fail
popd
pause
exit /b 1
