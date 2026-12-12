@echo off
rem Startet aktualisieren.ps1, auch wenn Windows das Ausfuehren von PowerShell-Skripten sperrt (die Ausnahme gilt nur
rem fuer diesen einen Aufruf). Per Doppelklick oder:  scripts\aktualisieren.cmd [-Pruefen]
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0aktualisieren.ps1" %*
if errorlevel 1 pause
