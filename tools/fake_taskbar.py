"""测试用：在当前桌面创建一个假的 Shell_TrayWnd，验证跨进程挂载逻辑。运行 N 秒后自动退出。"""
import ctypes as C
import sys
import threading
from ctypes import wintypes as W
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from taskbar_lyrics import win32 as w  # noqa: E402

secs = float(sys.argv[1]) if len(sys.argv) > 1 else 15


@w.WNDPROC
def proc(h, m, wp, lp):
    if m == w.WM_DESTROY:
        w.PostQuitMessage(0)
        return 0
    return w.DefWindowProcW(h, m, wp, lp)


wc = w.WNDCLASSEXW(cbSize=C.sizeof(w.WNDCLASSEXW), lpfnWndProc=proc,
                   hInstance=w.GetModuleHandleW(None), lpszClassName="Shell_TrayWnd")
w.RegisterClassExW(C.byref(wc))
hwnd = w.CreateWindowExW(w.WS_EX_TOOLWINDOW, "Shell_TrayWnd", "", w.WS_POPUP | 0x10000000,
                         0, 1032, 1920, 48, None, None, wc.hInstance, None)
print("fake tray", hwnd, flush=True)
threading.Timer(secs, lambda: w.PostMessageW(hwnd, w.WM_CLOSE, 0, 0)).start()
msg = W.MSG()
while w.GetMessageW(C.byref(msg), None, 0, 0) > 0:
    w.TranslateMessage(C.byref(msg))
    w.DispatchMessageW(C.byref(msg))
print("fake tray closed", flush=True)
