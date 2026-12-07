"""最小化的 ctypes Win32 声明（只包含本项目用到的部分）。"""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W

user32 = C.WinDLL("user32", use_last_error=True)
gdi32 = C.WinDLL("gdi32", use_last_error=True)
kernel32 = C.WinDLL("kernel32", use_last_error=True)
shell32 = C.WinDLL("shell32", use_last_error=True)

LRESULT = C.c_ssize_t
WNDPROC = C.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
HCURSOR = W.HANDLE

# ---- 常量
WS_CHILD = 0x40000000
WS_POPUP = 0x80000000
WS_CLIPSIBLINGS = 0x04000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_TIMER = 0x0113
WM_MOUSEACTIVATE = 0x0021
WM_RBUTTONUP = 0x0205
WM_LBUTTONDBLCLK = 0x0203
WM_SETCURSOR = 0x0020
WM_DPICHANGED = 0x02E0
MA_NOACTIVATE = 3

CS_DBLCLKS = 0x0008
IDC_ARROW = 32512

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
HWND_TOP = W.HWND(0)
HWND_TOPMOST = W.HWND(-1)

ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
DIB_RGB_COLORS = 0
BI_RGB = 0

MF_STRING = 0x0000
MF_GRAYED = 0x0001
MF_CHECKED = 0x0008
MF_SEPARATOR = 0x0800
TPM_RETURNCMD = 0x0100
TPM_RIGHTBUTTON = 0x0002
TPM_BOTTOMALIGN = 0x0020

ERROR_ALREADY_EXISTS = 183
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = C.c_void_p(-4)


# ---- 结构体
class WNDCLASSEXW(C.Structure):
    _fields_ = [
        ("cbSize", W.UINT), ("style", W.UINT), ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", C.c_int), ("cbWndExtra", C.c_int), ("hInstance", W.HINSTANCE),
        ("hIcon", W.HICON), ("hCursor", HCURSOR), ("hbrBackground", W.HBRUSH),
        ("lpszMenuName", W.LPCWSTR), ("lpszClassName", W.LPCWSTR), ("hIconSm", W.HICON),
    ]


class BLENDFUNCTION(C.Structure):
    _fields_ = [("BlendOp", C.c_ubyte), ("BlendFlags", C.c_ubyte),
                ("SourceConstantAlpha", C.c_ubyte), ("AlphaFormat", C.c_ubyte)]


class BITMAPINFOHEADER(C.Structure):
    _fields_ = [
        ("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG), ("biPlanes", W.WORD),
        ("biBitCount", W.WORD), ("biCompression", W.DWORD), ("biSizeImage", W.DWORD),
        ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD),
        ("biClrImportant", W.DWORD),
    ]


class BITMAPINFO(C.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", W.DWORD * 3)]


def _fn(dll, name, restype, *argtypes):
    f = getattr(dll, name)
    f.restype = restype
    f.argtypes = argtypes
    return f


# ---- user32
RegisterClassExW = _fn(user32, "RegisterClassExW", W.ATOM, C.POINTER(WNDCLASSEXW))
CreateWindowExW = _fn(user32, "CreateWindowExW", W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
                      C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID)
DefWindowProcW = _fn(user32, "DefWindowProcW", LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
DestroyWindow = _fn(user32, "DestroyWindow", W.BOOL, W.HWND)
GetMessageW = _fn(user32, "GetMessageW", W.BOOL, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT)
TranslateMessage = _fn(user32, "TranslateMessage", W.BOOL, C.POINTER(W.MSG))
DispatchMessageW = _fn(user32, "DispatchMessageW", LRESULT, C.POINTER(W.MSG))
PostQuitMessage = _fn(user32, "PostQuitMessage", None, C.c_int)
PostMessageW = _fn(user32, "PostMessageW", W.BOOL, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
SetTimer = _fn(user32, "SetTimer", C.c_size_t, W.HWND, C.c_size_t, W.UINT, C.c_void_p)
FindWindowW = _fn(user32, "FindWindowW", W.HWND, W.LPCWSTR, W.LPCWSTR)
GetWindowRect = _fn(user32, "GetWindowRect", W.BOOL, W.HWND, C.POINTER(W.RECT))
GetParent = _fn(user32, "GetParent", W.HWND, W.HWND)
IsWindow = _fn(user32, "IsWindow", W.BOOL, W.HWND)
IsWindowVisible = _fn(user32, "IsWindowVisible", W.BOOL, W.HWND)
SetWindowPos = _fn(user32, "SetWindowPos", W.BOOL, W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT)
ShowWindow = _fn(user32, "ShowWindow", W.BOOL, W.HWND, C.c_int)
UpdateLayeredWindow = _fn(user32, "UpdateLayeredWindow", W.BOOL, W.HWND, W.HDC, C.POINTER(W.POINT),
                          C.POINTER(W.SIZE), W.HDC, C.POINTER(W.POINT), W.COLORREF,
                          C.POINTER(BLENDFUNCTION), W.DWORD)
GetDC = _fn(user32, "GetDC", W.HDC, W.HWND)
ReleaseDC = _fn(user32, "ReleaseDC", C.c_int, W.HWND, W.HDC)
LoadCursorW = _fn(user32, "LoadCursorW", HCURSOR, W.HINSTANCE, W.LPVOID)
CreatePopupMenu = _fn(user32, "CreatePopupMenu", W.HMENU)
AppendMenuW = _fn(user32, "AppendMenuW", W.BOOL, W.HMENU, W.UINT, C.c_size_t, W.LPCWSTR)
TrackPopupMenu = _fn(user32, "TrackPopupMenu", W.BOOL, W.HMENU, W.UINT, C.c_int, C.c_int, C.c_int,
                     W.HWND, C.c_void_p)
DestroyMenu = _fn(user32, "DestroyMenu", W.BOOL, W.HMENU)
SetForegroundWindow = _fn(user32, "SetForegroundWindow", W.BOOL, W.HWND)
GetCursorPos = _fn(user32, "GetCursorPos", W.BOOL, C.POINTER(W.POINT))
RegisterWindowMessageW = _fn(user32, "RegisterWindowMessageW", W.UINT, W.LPCWSTR)
GetDpiForWindow = _fn(user32, "GetDpiForWindow", W.UINT, W.HWND)
SetProcessDpiAwarenessContext = _fn(user32, "SetProcessDpiAwarenessContext", W.BOOL, C.c_void_p)
MessageBoxW = _fn(user32, "MessageBoxW", C.c_int, W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT)

# ---- gdi32
CreateCompatibleDC = _fn(gdi32, "CreateCompatibleDC", W.HDC, W.HDC)
DeleteDC = _fn(gdi32, "DeleteDC", W.BOOL, W.HDC)
CreateDIBSection = _fn(gdi32, "CreateDIBSection", W.HBITMAP, W.HDC, C.POINTER(BITMAPINFO), W.UINT,
                       C.POINTER(C.c_void_p), W.HANDLE, W.DWORD)
SelectObject = _fn(gdi32, "SelectObject", W.HGDIOBJ, W.HDC, W.HGDIOBJ)
DeleteObject = _fn(gdi32, "DeleteObject", W.BOOL, W.HGDIOBJ)

# ---- kernel32 / shell32
GetModuleHandleW = _fn(kernel32, "GetModuleHandleW", W.HMODULE, W.LPCWSTR)
CreateMutexW = _fn(kernel32, "CreateMutexW", W.HANDLE, C.c_void_p, W.BOOL, W.LPCWSTR)
ShellExecuteW = _fn(shell32, "ShellExecuteW", W.HINSTANCE, W.HWND, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR,
                    W.LPCWSTR, C.c_int)


def get_last_error() -> int:
    return C.get_last_error()
