"""启动入口：pythonw main.py（无窗口）或 python main.py --debug（带控制台日志）。"""
import sys

from taskbar_lyrics.app import main

if __name__ == "__main__":
    sys.exit(main())
