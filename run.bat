@echo off
chcp 65001 > nul
cd /d %~dp0
python kinako_tool.py
pause
