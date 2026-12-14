@echo off
rem HDL Studio: double-click to open the app. Keep this window open while you use it.
setlocal
set MSYSTEM=UCRT64
set CHERE_INVOKING=1
cd /d "%~dp0"
title HDL Studio server
C:\msys64\usr\bin\bash.exe -lc "exec .venv/bin/python studio/server.py \"$@\"" studio %*
if errorlevel 1 pause
