@echo off
setlocal
set PYTHONUTF8=1
set PY=%~dp0pob-engine\next\v\Scripts\python.exe
if not exist "%PY%" set PY=python
"%PY%" "%~dp0poe" %*
