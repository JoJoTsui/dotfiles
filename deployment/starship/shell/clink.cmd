@echo off
set "DOTFILES_CLINK_STARTUP="
rem Use a short path where available. Clink locates its DLL via the ANSI code page.
for %%I in ("%DOTFILES_CLINK%") do "%%~fsI" inject --quiet --scripts "%~dp0."
if errorlevel 1 echo dotfiles: Clink could not initialize the CMD prompt. 1>&2
