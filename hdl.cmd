@echo off
rem Run a Makefile target in MSYS2 UCRT64. Works from cmd, Windows PowerShell 5.1 and
rem PowerShell 7, whatever the script execution policy (a .cmd file is not a PowerShell script).
rem   hdl            -> make all
rem   hdl cocotb MODS="alu lfsr"
setlocal
set MSYSTEM=UCRT64
set CHERE_INVOKING=1
cd /d "%~dp0"
rem Arguments go to bash as separate argv entries ("$@"), so quoted values keep their spaces.
C:\msys64\usr\bin\bash.exe -lc "exec mingw32-make \"$@\"" hdl %*
exit /b %ERRORLEVEL%
