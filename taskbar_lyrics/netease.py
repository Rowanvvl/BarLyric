"""通过解码网易云音乐 3.x 的 cloudmusic.elog 读取当前播放曲目与进度（无需开启 SMTC）。"""
from __future__ import annotations

import ctypes as C
import json
import logging
import os
import re
import threading
import time
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
ELOG_PATH = Path(os.environ.get("LOCALAPPDATA", "")) / "NetEase" / "CloudMusic" / "cloudmusic.elog"

# cloudmusic.elog 单字节解密查表：lo = (c>>4)^3, hi = (c&0xF)^lo^0xB
_DEC_TABLE = bytes(((((c & 0xF) ^ ((c >> 4) ^ 3) ^ 0xB) << 4) | ((c >> 4) ^ 3)) for c in range(256))
_ENC_LF = _DEC_TABLE.index(0x0A)

_kernel32 = C.WinDLL("kernel32", use_last_error=True)
_kernel32.GetTickCount64.restype = C.c_ulonglong
_kernel32.OpenProcess.restype = C.c_void_p
_kernel32.OpenProcess.argtypes = [C.c_uint32, C.c_int, C.c_uint32]
_kernel32.GetExitCodeProcess.restype = C.c_int
_kernel32.GetExitCodeProcess.argtypes = [C.c_void_p, C.POINTER(C.c_uint32)]
_kernel32.CloseHandle.argtypes = [C.c_void_p]

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259

# 日志行头：[PID:TID:MMDD/HHMMSS:TICK_MS:LEVEL:...]
_HEADER_RE = re.compile(r"^\[(\d+):\d+:\d{4}/\d{6}:(\d+):")
_INIT_RE = re.compile(r"AudioPlayer\(\d+\)\s+(\d+)_[A-Za-z0-9]+\s+audio device init success")
_PLAY_RE = re.compile(r"audio_player\.cpp\(\d+\)\]\s+Play\s+(\d+)_[^|\s]+\|")
_PAUSE_RE = re.compile(r"audio_player\.cpp\(\d+\)\]\s+Pause\s+(\d+)\|")
_PAUSE_JS_RE = re.compile(r'【playing】,"pause","(\d+)_')
_SEEK_RE = re.compile(r"(?:OnSeek|DoSeek)\s+pos:(\d+(?:\.\d+)?)")
_SEEK_JS_RE = re.compile(r'【playing】,"setPlayingPosition",(\d+(?:\.\d+)?)')
_RESTORE_RE = re.compile(r'【playing】,"appRestore，播放信息恢复",(\{.*\})')
_DUR_RE = re.compile(r"\[AudioStrategy\]\s+id:(\d+)\b.*?duration:(\d+)")
_END_RE = re.compile(r'【playing】,"(?:\d+_[A-Za-z0-9]+native播放结束---|stop playId=)')


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    h = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
    if not h:
        return False
    try:
        code = C.c_uint32(0)
        return bool(_kernel32.GetExitCodeProcess(h, C.byref(code)) and code.value == _STILL_ACTIVE)
    finally:
        _kernel32.CloseHandle(h)


def _tick_to_mono(event_tick: int, now_tick: int, now_mono: float) -> float:
    """把日志里的 32 位 GetTickCount 毫秒值换算为 time.monotonic() 秒数。"""
    delta_ms = ((now_tick & 0xFFFFFFFF) - (event_tick & 0xFFFFFFFF)) & 0xFFFFFFFF
    if delta_ms > 0x80000000:
        return now_mono
    return now_mono - delta_ms / 1000.0


def decode_elog_bytes(data: bytes) -> str:
    return data.translate(_DEC_TABLE).decode("utf-8", errors="replace")


def fetch_song_meta(song_id: str) -> tuple[str, str, str, float] | None:
    """从网易云公开接口查询 (title, artist, album, duration_sec)。"""
    url = f"https://music.163.com/api/song/detail/?id={song_id}&ids=%5B{song_id}%5D"
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://music.163.com/"})
    with urllib.request.urlopen(req, timeout=6.0) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    songs = data.get("songs") or []
    if not songs:
        return None
    s = songs[0]
    title = s.get("name") or ""
    artist = "/".join(a.get("name", "") for a in (s.get("artists") or []) if a.get("name"))
    album = (s.get("album") or {}).get("name") or ""
    dur = (s.get("duration") or 0) / 1000.0
    return (title, artist, album, dur)


class NetEaseElogWatcher:
    """增量读取 cloudmusic.elog，维护网易云当前播放状态。"""

    def __init__(self, path: Path = ELOG_PATH, tail_bytes: int = 512 * 1024):
        self.path = path
        self.tail_bytes = tail_bytes
        self._offset = 0
        self._rem = b""
        self._initialized = False

        self.pid = 0
        self.song_id = ""
        self.playing = False
        self.buffering = False
        self.base_pos = 0.0
        self.base_mono = 0.0
        self.last_active_mono = 0.0
        self.durations: dict[str, float] = {}

        self._meta_lock = threading.Lock()
        self._meta_cache: dict[str, tuple[str, str, str, float] | None] = {}
        self._meta_inflight: set[str] = set()

    def _reset_state(self) -> None:
        self.pid = 0
        self.song_id = ""
        self.playing = False
        self.buffering = False
        self.base_pos = 0.0
        self.base_mono = 0.0

    def _advance_pos(self, event_mono: float) -> None:
        if self.playing and not self.buffering and self.base_mono > 0:
            self.base_pos = max(0.0, self.base_pos + max(0.0, event_mono - self.base_mono))
        self.base_mono = event_mono

    def _feed_line(self, line: str, now_tick: int, now_mono: float) -> None:
        hm = _HEADER_RE.match(line)
        if not hm:
            return
        pid = int(hm.group(1))
        tick = int(hm.group(2))
        ev_mono = _tick_to_mono(tick, now_tick, now_mono)

        if pid != self.pid:
            # 进程切换（网易云重启或另一子进程）：只跟踪写播放日志的主进程
            if any(k in line for k in ("audio_player.cpp", "【playing】", "audio_source_cache.cpp", "audioplayer.cpp")):
                self.pid = pid

        m = _DUR_RE.search(line)
        if m:
            self.durations[m.group(1)] = int(m.group(2)) / 1000.0
            return

        m = _RESTORE_RE.search(line)
        if m:
            try:
                obj = json.loads(m.group(1))
                sid = str(obj.get("id") or obj.get("trackId") or "")
                if sid:
                    self.song_id = sid
                    self.base_pos = float(obj.get("current") or 0)
                    self.playing = not bool(obj.get("pause", True))
                    self.buffering = False
                    self.base_mono = ev_mono
                    self.last_active_mono = ev_mono
            except ValueError:
                pass
            return

        m = _INIT_RE.search(line)
        if m:
            sid = m.group(1)
            if sid != self.song_id:
                self.song_id = sid
                self.base_pos = 0.0
            self.playing = False
            self.buffering = False
            self.base_mono = ev_mono
            self.last_active_mono = ev_mono
            return

        if "Enter buffering!" in line:
            self._advance_pos(ev_mono)
            self.buffering = True
            return

        if "Leave buffering!" in line or "PlayerBufferingEnd" in line:
            self.buffering = False
            self.base_mono = ev_mono
            if self.playing:
                self.last_active_mono = ev_mono
            return

        m = _PLAY_RE.search(line)
        if m:
            sid = m.group(1)
            if sid != self.song_id:
                self.song_id = sid
                self.base_pos = 0.0
            self.playing = True
            self.base_mono = ev_mono
            self.last_active_mono = ev_mono
            return

        m = _SEEK_RE.search(line) or _SEEK_JS_RE.search(line)
        if m:
            self.base_pos = float(m.group(1))
            self.base_mono = ev_mono
            self.last_active_mono = ev_mono
            return

        if _PAUSE_RE.search(line) or _PAUSE_JS_RE.search(line):
            self._advance_pos(ev_mono)
            self.playing = False
            self.buffering = False
            self.last_active_mono = ev_mono
            return

        if _END_RE.search(line):
            self._advance_pos(ev_mono)
            self.playing = False
            self.buffering = False
            return

    def _ensure_meta(self, song_id: str) -> tuple[str, str, str, float] | None:
        with self._meta_lock:
            if song_id in self._meta_cache:
                return self._meta_cache[song_id]
            if song_id in self._meta_inflight:
                return None
            self._meta_inflight.add(song_id)

        def worker():
            meta = None
            try:
                meta = fetch_song_meta(song_id)
                if meta:
                    log.info("网易云曲目详情: [%s] %s - %s", song_id, meta[0], meta[1])
            except Exception as e:  # noqa: BLE001
                log.warning("获取网易云曲目详情失败(%s): %s", song_id, e)
            finally:
                with self._meta_lock:
                    if meta is not None:
                        self._meta_cache[song_id] = meta
                    self._meta_inflight.discard(song_id)

        threading.Thread(target=worker, daemon=True, name="netease-meta").start()
        return None

    def poll(self) -> tuple[dict | None, bool, float, float]:
        """
        轮询日志增量。
        返回 (track_info_dict_or_None, is_playing, position_sec, last_active_mono)。
        """
        if not self.path.exists():
            return None, False, 0.0, 0.0
        try:
            size = self.path.stat().st_size
            if not self._initialized:
                self._offset = max(0, size - self.tail_bytes)
                self._initialized = True
            elif size < self._offset:
                # 日志被轮转/清空
                self._offset = 0
                self._rem = b""
                self._reset_state()

            if size > self._offset:
                with open(self.path, "rb") as fp:
                    fp.seek(self._offset)
                    chunk = fp.read(size - self._offset)
                self._offset += len(chunk)
                raw = self._rem + chunk
                cut = raw.rfind(_ENC_LF)
                if cut >= 0:
                    complete, self._rem = raw[:cut + 1], raw[cut + 1:]
                    text = decode_elog_bytes(complete)
                    now_tick = int(_kernel32.GetTickCount64())
                    now_mono = time.monotonic()
                    for ln in text.splitlines():
                        self._feed_line(ln.strip(), now_tick, now_mono)
                else:
                    self._rem = raw
        except OSError as e:
            log.debug("读取 cloudmusic.elog 失败: %s", e)
            return None, False, 0.0, 0.0

        if not self.song_id or not _pid_alive(self.pid):
            return None, False, 0.0, 0.0

        meta = self._ensure_meta(self.song_id)
        if not meta:
            return None, False, 0.0, 0.0

        title, artist, album, dur = meta
        if dur <= 0:
            dur = self.durations.get(self.song_id, 0.0)
        now_mono = time.monotonic()
        pos = self.base_pos
        if self.playing and not self.buffering and self.base_mono > 0:
            pos += max(0.0, now_mono - self.base_mono)
        if dur > 0:
            pos = min(pos, dur)
        info = {
            "app_id": "NetEase.CloudMusic",
            "title": title,
            "artist": artist,
            "album": album,
            "duration": dur,
            "netease_id": self.song_id,
        }
        return info, self.playing, max(0.0, pos), self.last_active_mono
