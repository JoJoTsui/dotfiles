@echo off
setlocal DisableDelayedExpansion
set "python=%~dp0..\..\.pixi\bin\python.exe"
if not exist "%python%" set "python=python.exe"
"%python%" -EsB "%~dp0..\lib\dotfiles\ego_lite.py" %*
exit /b %errorlevel%
