@echo off
rem 后台启动任务栏歌词（无控制台窗口）
cd /d "%~dp0"
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0main.py"
