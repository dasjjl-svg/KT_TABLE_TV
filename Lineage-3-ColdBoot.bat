@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul && (py -3 -B scripts\lineage_oneclick.py coldboot %*) || (python -B scripts\lineage_oneclick.py coldboot %*)
pause
