"""主程序：把歌词窗口挂到任务栏（Shell_TrayWnd）里，并驱动刷新。"""
from __future__ import annotations

import ctypes as C
import logging
import os
import sys
import time
import winreg
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes as W

from PIL import Image

from . import win32 as w
from .config import CACHE_DIR, Config
from .lyrics import Lyrics, LyricsFetcher
from .media import MediaWatcher, Track
from .render import Block, Style, load_font, render, text_width

log = logging.getLogger(__name__)

MAIN_CLASS = "TaskbarLyricsMain"
BAR_CLASS = "TaskbarLyricsBar"
TIMER_FRAME, TIMER_CHECK = 1, 2
FRAME_MS, CHECK_MS = 33, 1500

# 菜单命令 ID
(CMD_TOGGLE, CMD_PREV, CMD_NEXT, CMD_EARLIER, CMD_LATER, CMD_TRANS, CMD_WIDER, CMD_NARROWER,
 CMD_LEFT, CMD_RIGHT, CMD_RELOAD, CMD_CONFIG, CMD_RELOAD_CFG, CMD_AUTOSTART, CMD_QUIT,
 CMD_HIDE_PAUSED) = range(100, 116)

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_NAME = "TaskbarLyrics"


def _autostart_cmd() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    exe = pyw if os.path.exists(pyw) else sys.executable
    main_py = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "main.py"))
    return f'"{exe}" "{main_py}"'


def _get_autostart() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            winreg.QueryValueEx(k, _RUN_NAME)
            return True
    except OSError:
        return False


def _set_autostart(enable: bool) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enable:
                winreg.SetValueEx(k, _RUN_NAME, 0, winreg.REG_SZ, _autostart_cmd())
            else:
                try:
                    winreg.DeleteValue(k, _RUN_NAME)
                except FileNotFoundError:
                    pass
    except OSError as e:
        log.warning("设置开机自启失败: %s", e)


def _parse_color(v: str, default: tuple[int, int, int]) -> tuple[int, int, int]:
    if isinstance(v, str) and v.startswith("#") and len(v) == 7:
        try:
            return tuple(int(v[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]
        except ValueError:
            pass
    return default


def _system_light_theme() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "SystemUsesLightTheme")[0] == 1
    except OSError:
        return False


class LayeredSurface:
    """把 PIL RGBA 图像推送到分层窗口（UpdateLayeredWindow，逐像素透明）。"""

    def push(self, hwnd, img: Image.Image) -> bool:
        width, height = img.size
        # 预乘 alpha + BGRA 字节序
        pre = img.convert("RGBa")
        r, g, b, a = pre.split()
        data = Image.merge("RGBA", (b, g, r, a)).tobytes()

        screen = w.GetDC(None)
        mem = w.CreateCompatibleDC(screen)
        bmi = w.BITMAPINFO()
        bmi.bmiHeader.biSize = C.sizeof(w.BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # 自上而下
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = w.BI_RGB
        bits = C.c_void_p()
        hbmp = w.CreateDIBSection(screen, C.byref(bmi), w.DIB_RGB_COLORS, C.byref(bits), None, 0)
        ok = False
        if hbmp and bits:
            C.memmove(bits, data, len(data))
            old = w.SelectObject(mem, hbmp)
            size = W.SIZE(width, height)
            src = W.POINT(0, 0)
            blend = w.BLENDFUNCTION(w.AC_SRC_OVER, 0, 255, w.AC_SRC_ALPHA)
            ok = bool(w.UpdateLayeredWindow(hwnd, screen, None, C.byref(size), mem, C.byref(src), 0,
                                            C.byref(blend), w.ULW_ALPHA))
            if not ok:
                log.warning("UpdateLayeredWindow 失败, err=%s", w.get_last_error())
            w.SelectObject(mem, old)
            w.DeleteObject(hbmp)
        w.DeleteDC(mem)
        w.ReleaseDC(None, screen)
        return ok


class App:
    def __init__(self):
        self.cfg = Config()
        self.media = MediaWatcher(self.cfg["players"])
        self.fetcher = LyricsFetcher(CACHE_DIR)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="lyrics")
        self.surface = LayeredSurface()
        self.hinst = w.GetModuleHandleW(None)

        self.main_hwnd = None
        self.bar_hwnd = None
        self.tray_hwnd = None
        self.embedded = True          # False = 回退为置顶浮窗模式
        self.bar_rect = (0, 0, 0, 0)  # x, y, w, h（嵌入模式下相对任务栏）
        self.scale = 1.0
        self.light = _system_light_theme()

        self.track_key = None
        self.lyrics: Lyrics | None = None
        self.lyrics_state = "none"   # none / loading / ok / missing
        self.cur_block = Block()
        self.prev_block: Block | None = None
        self.anim_start = 0.0
        self.last_frame_sig = None
        self._wndproc = w.WNDPROC(self._proc)  # 保持引用防止被回收
        self.msg_taskbar_created = w.RegisterWindowMessageW("TaskbarCreated")

    # ================================================================ 窗口
    def _register(self):
        cursor = w.LoadCursorW(None, C.c_void_p(w.IDC_ARROW))
        for name, style in ((MAIN_CLASS, 0), (BAR_CLASS, w.CS_DBLCLKS)):
            wc = w.WNDCLASSEXW()
            wc.cbSize = C.sizeof(w.WNDCLASSEXW)
            wc.style = style
            wc.lpfnWndProc = self._wndproc
            wc.hInstance = self.hinst
            wc.hCursor = cursor
            wc.lpszClassName = name
            if not w.RegisterClassExW(C.byref(wc)):
                raise OSError(f"RegisterClassExW 失败: {w.get_last_error()}")

    def _create_main(self):
        # 隐藏的顶层窗口：承载计时器、接收 TaskbarCreated 广播、作为菜单宿主、供 --quit 查找
        self.main_hwnd = w.CreateWindowExW(w.WS_EX_TOOLWINDOW, MAIN_CLASS, "TaskbarLyrics", w.WS_POPUP,
                                           0, 0, 0, 0, None, None, self.hinst, None)
        if not self.main_hwnd:
            raise OSError(f"创建主窗口失败: {w.get_last_error()}")

    def _destroy_bar(self):
        if self.bar_hwnd and w.IsWindow(self.bar_hwnd):
            w.DestroyWindow(self.bar_hwnd)
        self.bar_hwnd = None

    def _compute_rect(self):
        """根据任务栏位置/大小/DPI 计算歌词区域。返回 None 表示不显示（如任务栏竖放）。"""
        r = W.RECT()
        if not self.tray_hwnd or not w.GetWindowRect(self.tray_hwnd, C.byref(r)):
            return None
        tw, th = r.right - r.left, r.bottom - r.top
        if tw <= 0 or th <= 0 or tw < th:
            return None
        self.scale = (w.GetDpiForWindow(self.tray_hwnd) or 96) / 96
        x = round(self.cfg["x_offset"] * self.scale)
        wv = self.cfg["width"]
        width = tw * wv if wv <= 1 else wv * self.scale
        width = int(min(width, self.cfg["max_width"] * self.scale, tw - x))
        width = max(width, 50)
        if self.embedded:
            return (x, 0, width, th)
        return (r.left + x, r.top, width, th)

    def _create_bar(self):
        self._destroy_bar()
        self.tray_hwnd = w.FindWindowW("Shell_TrayWnd", None)
        if not self.tray_hwnd:
            log.info("未找到任务栏，稍后重试")
            return
        rect = self._compute_rect()
        if rect is None:
            return
        x, y, cw, ch = rect
        if self.embedded:
            ex = w.WS_EX_LAYERED | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE
            hwnd = w.CreateWindowExW(ex, BAR_CLASS, "TaskbarLyricsBar", w.WS_CHILD | w.WS_CLIPSIBLINGS,
                                     x, y, cw, ch, self.tray_hwnd, None, self.hinst, None)
        else:
            ex = w.WS_EX_LAYERED | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE | w.WS_EX_TOPMOST
            hwnd = w.CreateWindowExW(ex, BAR_CLASS, "TaskbarLyricsBar", w.WS_POPUP,
                                     x, y, cw, ch, None, None, self.hinst, None)
        if not hwnd:
            log.error("创建歌词窗口失败(embedded=%s): %s", self.embedded, w.get_last_error())
            if self.embedded:
                self.embedded = False
                self._create_bar()
            return
        self.bar_hwnd = hwnd
        self.bar_rect = rect
        self.last_frame_sig = None
        # 先推一帧透明图检验分层子窗口是否可用
        if not self.surface.push(hwnd, Image.new("RGBA", (cw, ch), (0, 0, 0, 0))):
            if self.embedded:
                log.warning("分层子窗口不可用，回退为置顶浮窗模式")
                self.embedded = False
                self._create_bar()
            return
        insert_after = w.HWND_TOP if self.embedded else w.HWND_TOPMOST
        w.SetWindowPos(hwnd, insert_after, x, y, cw, ch, w.SWP_NOACTIVATE | w.SWP_SHOWWINDOW)
        log.info("歌词窗口已创建: embedded=%s rect=%s scale=%.2f", self.embedded, rect, self.scale)

    def _apply_config(self):
        """将当前配置应用到播放器监听与界面布局。"""
        self.media.set_players(self.cfg["players"])
        self.last_frame_sig = None

    def _check_bar(self):
        """定期检查：配置热更新、资源管理器重启、任务栏尺寸/DPI 变化、主题变化。"""
        if self.cfg.reload_if_changed():
            self._apply_config()
        self.light = _system_light_theme()
        tray = w.FindWindowW("Shell_TrayWnd", None)
        if not self.bar_hwnd or not w.IsWindow(self.bar_hwnd) or tray != self.tray_hwnd:
            self._create_bar()
            return
        rect = self._compute_rect()
        if rect is None:
            w.ShowWindow(self.bar_hwnd, w.SW_HIDE)
            return
        insert_after = w.HWND_TOP if self.embedded else w.HWND_TOPMOST
        if rect != self.bar_rect:
            self.bar_rect = rect
            self.last_frame_sig = None
        x, y, cw, ch = rect
        # 重新置顶（任务栏内部 XAML 层可能盖住我们）
        w.SetWindowPos(self.bar_hwnd, insert_after, x, y, cw, ch, w.SWP_NOACTIVATE | w.SWP_SHOWWINDOW)

    # ================================================================ 歌词逻辑
    def _on_track(self, track: Track | None):
        key = track.key if track else None
        if key == self.track_key:
            return
        self.track_key = key
        self.lyrics = None
        if track is None:
            self.lyrics_state = "none"
            return
        self._fetch(track, use_cache=True)

    def _fetch(self, track: Track, use_cache: bool):
        self.lyrics_state = "loading"
        key = track.key

        def job():
            try:
                return self.fetcher.fetch(track.title, track.artist, use_cache=use_cache,
                                          netease_id=track.netease_id)
            except Exception:  # noqa: BLE001
                log.exception("获取歌词异常")
                return None

        def done(fut):
            # 回调在工作线程，仅做简单赋值；切歌后旧结果丢弃
            if self.track_key == key:
                self.lyrics = fut.result()
                self.lyrics_state = "ok" if self.lyrics else "missing"

        self.pool.submit(job).add_done_callback(done)

    def _current_content(self) -> tuple[Block, float]:
        """返回 (要显示的内容, 当前行播放进度)。"""
        track, playing, pos = self.media.snapshot()
        self._on_track(track)
        if track is None or (not playing and self.cfg["hide_when_paused"]):
            return Block(), 0.0
        title_line = f"{track.title} - {track.artist}" if track.artist else track.title
        lyr = self.lyrics
        if self.lyrics_state != "ok" or lyr is None or not lyr.lines:
            if self.lyrics_state == "loading" or self.cfg["show_title_when_no_lyric"]:
                return Block(title_line), 0.0
            return Block(), 0.0
        t = pos + self.cfg["offset_ms"] / 1000.0
        i = lyr.index_at(t)
        if i < 0:
            return Block(title_line), 0.0
        ln = lyr.lines[i]
        nxt = lyr.lines[i + 1].time if i + 1 < len(lyr.lines) else (track.duration or ln.time + 5)
        span = max(0.5, nxt - ln.time)
        prog = min(1.0, max(0.0, (t - ln.time) / span))
        text = ln.text or "♪"
        trans = ln.trans if self.cfg["show_translation"] else ""
        return Block(text, trans), prog

    def _style(self, height: int) -> Style:
        fs = self.cfg["font_size"]
        two = self.cur_block.trans or (self.prev_block and self.prev_block.trans)
        if fs:
            main = round(fs * self.scale)
            trans = round(main * 0.78)
        elif two:
            main, trans = round(height * 0.31), round(height * 0.245)
        else:
            main, trans = round(height * 0.36), round(height * 0.26)
        if self.light:
            dc, dt = (24, 24, 24), (80, 80, 80)
        else:
            dc, dt = (255, 255, 255), (200, 200, 200)
        return Style(self.cfg["font"], self.cfg["font_trans"], main, trans,
                     _parse_color(self.cfg["color"], dc), _parse_color(self.cfg["trans_color"], dt))

    def _frame(self):
        if not self.bar_hwnd:
            return
        block, prog = self._current_content()
        now = time.monotonic()
        if block != self.cur_block:
            self.prev_block = self.cur_block if self.cur_block.main else None
            self.cur_block = block
            self.anim_start = now
        dur = self.cfg["animation_ms"] / 1000.0
        anim = 1.0 if dur <= 0 or self.prev_block is None else min(1.0, (now - self.anim_start) / dur)
        if anim >= 1.0:
            self.prev_block = None
        _, _, cw, ch = self.bar_rect
        style = self._style(ch)
        # 只有超长行才需要滚动；否则 prog 不参与签名，避免无意义重绘
        long_line = text_width(block.main, load_font(style.font, style.main_size)) > cw or (
            block.trans and text_width(block.trans, load_font(style.font_trans, style.trans_size)) > cw)
        scroll = min(1.0, max(0.0, (prog - 0.1) / 0.75)) if long_line else 0.0
        sig = (block, self.prev_block, round(anim, 3), round(scroll * cw), cw, ch, style)
        if sig == self.last_frame_sig:
            return
        self.last_frame_sig = sig
        img = render(cw, ch, style, block, self.prev_block, anim, scroll)
        self.surface.push(self.bar_hwnd, img)

    # ================================================================ 菜单
    def _show_menu(self):
        track, playing, _ = self.media.snapshot()
        m = w.CreatePopupMenu()

        def add(cmd, text, checked=False, grayed=False):
            flags = w.MF_STRING | (w.MF_CHECKED if checked else 0) | (w.MF_GRAYED if grayed else 0)
            w.AppendMenuW(m, flags, cmd, text)

        def sep():
            w.AppendMenuW(m, w.MF_SEPARATOR, 0, None)

        if track:
            src = f"  [{self.lyrics.source}]" if self.lyrics else ("  [搜索中…]" if self.lyrics_state == "loading" else "  [无歌词]")
            add(0, f"{track.title} - {track.artist}{src}", grayed=True)
            sep()
        add(CMD_TOGGLE, "暂停" if playing else "播放", grayed=not track)
        add(CMD_PREV, "上一首", grayed=not track)
        add(CMD_NEXT, "下一首", grayed=not track)
        sep()
        off = self.cfg["offset_ms"]
        add(CMD_EARLIER, f"歌词提前 0.5 秒（当前 {off / 1000:+.1f}s）")
        add(CMD_LATER, "歌词延后 0.5 秒")
        add(CMD_TRANS, "显示翻译", checked=self.cfg["show_translation"])
        add(CMD_HIDE_PAUSED, "暂停时隐藏", checked=self.cfg["hide_when_paused"])
        sep()
        add(CMD_WIDER, "加宽")
        add(CMD_NARROWER, "变窄")
        add(CMD_LEFT, "左移")
        add(CMD_RIGHT, "右移")
        sep()
        add(CMD_RELOAD, "重新搜索歌词", grayed=not track)
        add(CMD_CONFIG, "打开配置文件")
        add(CMD_RELOAD_CFG, "刷新配置")
        add(CMD_AUTOSTART, "开机自启", checked=_get_autostart())
        add(CMD_QUIT, "退出")

        pt = W.POINT()
        w.GetCursorPos(C.byref(pt))
        w.SetForegroundWindow(self.main_hwnd)
        cmd = w.TrackPopupMenu(m, w.TPM_RETURNCMD | w.TPM_RIGHTBUTTON | w.TPM_BOTTOMALIGN,
                               pt.x, pt.y, 0, self.main_hwnd, None)
        w.DestroyMenu(m)
        self._run_cmd(cmd, track)

    def _cur_width_px(self) -> float:
        """把 width 配置统一换算为逻辑像素。"""
        return self.bar_rect[2] / self.scale

    def _run_cmd(self, cmd: int, track: Track | None):
        cfg = self.cfg
        if cmd == CMD_TOGGLE:
            self.media.command("toggle")
        elif cmd == CMD_PREV:
            self.media.command("prev")
        elif cmd == CMD_NEXT:
            self.media.command("next")
        elif cmd == CMD_EARLIER:
            cfg["offset_ms"] = cfg["offset_ms"] + 500
        elif cmd == CMD_LATER:
            cfg["offset_ms"] = cfg["offset_ms"] - 500
        elif cmd == CMD_TRANS:
            cfg["show_translation"] = not cfg["show_translation"]
        elif cmd == CMD_HIDE_PAUSED:
            cfg["hide_when_paused"] = not cfg["hide_when_paused"]
        elif cmd in (CMD_WIDER, CMD_NARROWER):
            step = 40 if cmd == CMD_WIDER else -40
            new = max(80, round(self._cur_width_px() + step))
            cfg["max_width"] = max(cfg["max_width"], new)
            cfg["width"] = new
            self._check_bar()
        elif cmd in (CMD_LEFT, CMD_RIGHT):
            cfg["x_offset"] = max(0, cfg["x_offset"] + (-20 if cmd == CMD_LEFT else 20))
            self._check_bar()
        elif cmd == CMD_RELOAD and track:
            self.lyrics = None
            self._fetch(track, use_cache=False)
        elif cmd == CMD_CONFIG:
            w.ShellExecuteW(None, "open", str(cfg.path), None, None, 1)
        elif cmd == CMD_RELOAD_CFG:
            if cfg.reload():
                self._apply_config()
                self._check_bar()
        elif cmd == CMD_AUTOSTART:
            _set_autostart(not _get_autostart())
        elif cmd == CMD_QUIT:
            w.PostMessageW(self.main_hwnd, w.WM_CLOSE, 0, 0)
        self.last_frame_sig = None

    # ================================================================ 消息
    def _proc(self, hwnd, msg, wparam, lparam):
        try:
            if hwnd == self.main_hwnd:
                if msg == w.WM_TIMER:
                    if wparam == TIMER_FRAME:
                        self._frame()
                    elif wparam == TIMER_CHECK:
                        self._check_bar()
                    return 0
                if msg == self.msg_taskbar_created:
                    log.info("任务栏已重建，重新挂载")
                    self.embedded = True
                    self._create_bar()
                    return 0
                if msg == w.WM_CLOSE:
                    self._destroy_bar()
                    w.DestroyWindow(hwnd)
                    return 0
                if msg == w.WM_DESTROY:
                    w.PostQuitMessage(0)
                    return 0
            elif hwnd == self.bar_hwnd:
                if msg == w.WM_MOUSEACTIVATE:
                    return w.MA_NOACTIVATE
                if msg == w.WM_RBUTTONUP:
                    self._show_menu()
                    return 0
                if msg == w.WM_LBUTTONDBLCLK:
                    self.media.command("toggle")
                    return 0
        except Exception:  # noqa: BLE001 — 绝不能让异常穿过 WndProc
            log.exception("WndProc 异常 msg=0x%x", msg)
        return w.DefWindowProcW(hwnd, msg, wparam, lparam)

    def run(self) -> int:
        self._register()
        self._create_main()
        self.media.start()
        self._create_bar()
        w.SetTimer(self.main_hwnd, TIMER_FRAME, FRAME_MS, None)
        w.SetTimer(self.main_hwnd, TIMER_CHECK, CHECK_MS, None)
        msg = W.MSG()
        while w.GetMessageW(C.byref(msg), None, 0, 0) > 0:
            w.TranslateMessage(C.byref(msg))
            w.DispatchMessageW(C.byref(msg))
        self.pool.shutdown(wait=False, cancel_futures=True)
        log.info("已退出")
        return 0


def quit_running() -> bool:
    hwnd = w.FindWindowW(MAIN_CLASS, None)
    if hwnd:
        w.PostMessageW(hwnd, w.WM_CLOSE, 0, 0)
        return True
    return False


def main(argv: list[str] | None = None) -> int:
    import argparse
    from logging.handlers import RotatingFileHandler

    from .config import ROOT

    ap = argparse.ArgumentParser(description="Win11 任务栏歌词")
    ap.add_argument("--quit", action="store_true", help="退出正在运行的实例")
    ap.add_argument("--debug", action="store_true", help="输出调试日志")
    args = ap.parse_args(argv)

    w.SetProcessDpiAwarenessContext(w.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
    if args.quit:
        print("已通知退出" if quit_running() else "没有正在运行的实例")
        return 0

    (ROOT / "logs").mkdir(exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(ROOT / "logs" / "app.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")]
    if os.path.basename(sys.executable).lower() == "python.exe":
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    w.CreateMutexW(None, False, "Local\\TaskbarLyrics_lockmuto")
    if w.get_last_error() == w.ERROR_ALREADY_EXISTS:
        log.info("已有实例在运行")
        return 1
    return App().run()
