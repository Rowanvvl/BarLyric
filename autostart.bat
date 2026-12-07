@echo off
rem 在 "启动" 文件夹创建快捷方式，实现开机自启；再次运行可取消
cd /d "%~dp0"
set "LNK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\TaskbarLyrics.lnk"
if exist "%LNK%" (
    del "%LNK%"
    echo 已取消开机自启
) else (
    powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%LNK%');$s.TargetPath='%~dp0.venv\Scripts\pythonw.exe';$s.Arguments='\"%~dp0main.py\"';$s.WorkingDirectory='%~dp0';$s.Save()"
    echo 已设置开机自启
)
pause
