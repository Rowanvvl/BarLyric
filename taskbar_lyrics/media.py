"""通过 Windows SMTC + 网易云日志适配器自动追踪当前正在播放的音乐软件。"""
from __future__ import annotations

import asyncio
import ctypes as C
import datetime as dt
import logging
import threading
import time
from dataclasses import dataclass

from .netease import NetEaseElogWatcher

log = logging.getLogger(__name__)

PLAYING = 4  # GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING

_VK_MEDIA = {
    "toggle": 0xB3,  # VK_MEDIA_PLAY_PAUSE
    "next": 0xB0,    # VK_MEDIA_NEXT_TRACK
    "prev": 0xB1,    # VK_MEDIA_PREV_TRACK
}
_KEYEVENTF_KEYUP = 0x0002
_user32 = C.WinDLL("user32", use_last_error=True)


def _send_media_key(name: str) -> None:
    vk = _VK_MEDIA.get(name)
    if vk:
        _user32.keybd_event(vk, 0, 0, 0)
        _user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)


@dataclass(frozen=True)
class Track:
    app_id: str
    title: str
    artist: str
    album: str
    duration: float
    netease_id: str = ""

    @property
    def key(self) -> tuple[str, str]:
        return (self.title, self.artist)


class MediaWatcher(threading.Thread):
    """后台线程轮询 SMTC 与网易云日志，自动切换至正在播放的音乐软件。"""

    def __init__(self, players: list[str], interval: float = 0.25):
        super().__init__(daemon=True, name="smtc")
        self._lock = threading.Lock()
        self._players = [p.lower() for p in players]
        self.interval = interval
        self.track: Track | None = None
        self.playing = False
        self._base_pos = 0.0
        self._base_mono = 0.0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._session = None
        self._active_is_elog = False
        self._netease = NetEaseElogWatcher()
        self._smtc_active_mono: dict[str, float] = {}

    # ------------------------------------------------------------ 公共接口
    def set_players(self, players: list[str]) -> None:
        with self._lock:
            self._players = [p.lower() for p in players]

    def snapshot(self) -> tuple[Track | None, bool, float]:
        with self._lock:
            pos = self._base_pos
            if self.playing:
                pos += time.monotonic() - self._base_mono
            return self.track, self.playing, pos

    def command(self, name: str) -> None:
        """name: toggle / next / prev"""
        if self._active_is_elog:
            _send_media_key(name)
            return
        if not self._loop or not self._session:
            return
        asyncio.run_coroutine_threadsafe(self._do_command(name), self._loop)

    # ------------------------------------------------------------ 内部
    async def _do_command(self, name: str) -> None:
        s = self._session
        if s is None:
            return
        try:
            if name == "toggle":
                await s.try_toggle_play_pause_async()
            elif name == "next":
                await s.try_skip_next_async()
            elif name == "prev":
                await s.try_skip_previous_async()
        except Exception as e:  # noqa: BLE001
            log.warning("媒体控制失败: %s", e)

    def _match(self, app_id: str) -> bool:
        with self._lock:
            players = self._players
        return not players or any(p in app_id.lower() for p in players)

    async def _read_smtc_candidates(self, mgr):
        """返回 [(session, Track, playing, pos, last_active_mono)]。"""
        out = []
        now_mono = time.monotonic()
        now_utc = dt.datetime.now(dt.timezone.utc)
        for s in mgr.get_sessions():
            app_id = s.source_app_user_model_id or ""
            if not self._match(app_id):
                continue
            try:
                pb = s.get_playback_info()
                playing = pb.playback_status == PLAYING
                tl = s.get_timeline_properties()
                props = await s.try_get_media_properties_async()
                title = props.title or ""
                if not title:
                    continue
                pos = tl.position.total_seconds()
                upd = tl.last_updated_time
                active_mono = self._smtc_active_mono.get(app_id, 0.0)
                if upd and upd.year > 2000:
                    age = max(0.0, (now_utc - upd).total_seconds())
                    active_mono = max(active_mono, now_mono - age)
                    if playing:
                        pos += age
                if playing:
                    active_mono = now_mono
                self._smtc_active_mono[app_id] = active_mono
                track = Track(
                    app_id=app_id,
                    title=title,
                    artist=props.artist or "",
                    album=props.album_title or "",
                    duration=tl.end_time.total_seconds(),
                )
                out.append((s, track, playing, max(0.0, pos), active_mono))
            except Exception as e:  # noqa: BLE001
                log.debug("读取 SMTC 会话 %s 失败: %s", app_id, e)
        return out

    async def _poll_forever(self) -> None:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as Manager,
        )

        mgr = await Manager.request_async()
        while True:
            try:
                candidates = await self._read_smtc_candidates(mgr)
                has_netease_smtc = any(
                    "cloudmusic" in c[1].app_id.lower() or "netease" in c[1].app_id.lower()
                    for c in candidates
                )
                # 如果网易云没走 SMTC，则通过日志适配器补充
                if not has_netease_smtc and self._match("NetEase.CloudMusic"):
                    info, n_playing, n_pos, n_active = self._netease.poll()
                    if info and info.get("title"):
                        n_track = Track(
                            app_id=info["app_id"],
                            title=info["title"],
                            artist=info["artist"],
                            album=info["album"],
                            duration=info["duration"],
                            netease_id=info.get("netease_id", ""),
                        )
                        candidates.append((None, n_track, n_playing, n_pos, n_active))

                if not candidates:
                    self._session = None
                    self._active_is_elog = False
                    with self._lock:
                        self.track, self.playing = None, False
                else:
                    # 优先选正在播放的；同状态选最近活跃的（自动匹配当前正在播放的软件）
                    best = max(candidates, key=lambda c: (1 if c[2] else 0, c[4]))
                    sess, track, playing, pos, _ = best
                    self._session = sess
                    self._active_is_elog = sess is None
                    with self._lock:
                        self.track = track
                        self.playing = playing
                        self._base_pos = pos
                        self._base_mono = time.monotonic()
            except Exception as e:  # noqa: BLE001 — 播放器退出等情况
                log.debug("媒体轮询异常: %s", e)
                self._session = None
                self._active_is_elog = False
                with self._lock:
                    self.track, self.playing = None, False
            await asyncio.sleep(self.interval)

    def run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        while True:
            try:
                self._loop.run_until_complete(self._poll_forever())
            except Exception as e:  # noqa: BLE001
                log.warning("SMTC 管理器异常，3 秒后重试: %s", e)
                time.sleep(3)
