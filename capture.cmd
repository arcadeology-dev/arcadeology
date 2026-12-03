@echo off
rem Wrapper per lanciare capture.ps1 da cmd o con doppio clic.
rem Esempio: capture -Game gng -Record gng_play1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0capture.ps1" %*
