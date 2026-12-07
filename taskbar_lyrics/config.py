"""配置读写：首次运行自动生成 config.json，支持运行时热刷新。"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
from pathlib import Path

log = logging.getLogger(__name__)

# PyInstaller 打包后 __file__ 在临时目录，数据文件应存放在 exe 同级目录
ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
CACHE_DIR = ROOT / "cache"

DEFAULTS: dict = {
    # 只跟随这些播放器（子串匹配，不区分大小写）；留空列表 = 自动匹配任意正在播放的音乐软件
    "players": [],
    # 歌词区域距任务栏左边缘的距离（逻辑像素，会按 DPI 缩放）
    "x_offset": 12,
    # 歌词区域宽度：<=1 表示占任务栏宽度的比例，>1 表示逻辑像素
    "width": 0.30,
    # 宽度上限（逻辑像素），防止大屏上盖住居中的图标
    "max_width": 640,
    # 字体文件名（C:\Windows\Fonts 下）或绝对路径
    "font": "msyhbd.ttc",
    "font_trans": "msyh.ttc",
    # 字号（逻辑像素），0 = 按任务栏高度自动
    "font_size": 0,
    # 文字颜色："auto" 跟随系统深浅色，或 "#RRGGBB"
    "color": "auto",
    "trans_color": "auto",
    # 有翻译时是否显示第二行翻译
    "show_translation": True,
    # 找不到歌词时显示 "歌名 - 歌手"
    "show_title_when_no_lyric": True,
    # 暂停时是否隐藏歌词
    "hide_when_paused": False,
    # 歌词整体偏移（毫秒），正数 = 歌词提前显示
    "offset_ms": 300,
    # 换行动画时长（毫秒），0 关闭
    "animation_ms": 260,
}


class Config:
    def __init__(self, path: Path = CONFIG_PATH):
        self.path = path
        self._lock = threading.Lock()
        self._mtime = 0.0
        self.data = dict(DEFAULTS)
        self.load()

    def _stat_mtime(self) -> float:
        try:
            return self.path.stat().st_mtime
        except OSError:
            return 0.0

    def load(self) -> None:
        if self.path.exists():
            try:
                user = json.loads(self.path.read_text(encoding="utf-8"))
                self.data = dict(DEFAULTS)
                self.data.update({k: v for k, v in user.items() if k in DEFAULTS})
            except (OSError, ValueError):
                pass
        self.save()  # 补全新增字段

    def reload(self) -> bool:
        """从磁盘重新读取配置；JSON 解析失败时保留旧配置并返回 False。"""
        if not self.path.exists():
            return False
        try:
            user = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(user, dict):
                return False
        except (OSError, ValueError) as e:
            log.warning("重新读取配置失败（请检查 JSON 格式）: %s", e)
            return False
        with self._lock:
            merged = dict(DEFAULTS)
            merged.update({k: v for k, v in user.items() if k in DEFAULTS})
            self.data = merged
            self._mtime = self._stat_mtime()
        log.info("配置已刷新")
        return True

    def reload_if_changed(self) -> bool:
        """若磁盘上的 config.json 被修改，自动重新加载并返回 True。"""
        mt = self._stat_mtime()
        if mt and mt != self._mtime:
            return self.reload()
        return False

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
            self._mtime = self._stat_mtime()

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value
        self.save()
