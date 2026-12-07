"""离线验证：读取当前 SMTC 曲目 → 拉取歌词 → 渲染当前行到 PNG（不创建窗口）。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from taskbar_lyrics.config import CACHE_DIR  # noqa: E402
from taskbar_lyrics.lyrics import LyricsFetcher  # noqa: E402
from taskbar_lyrics.media import MediaWatcher  # noqa: E402
from taskbar_lyrics.render import Block, Style, render  # noqa: E402

out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("preview")
out.mkdir(parents=True, exist_ok=True)

m = MediaWatcher(["QQMusic"])
m.start()
time.sleep(1.5)
track, playing, pos = m.snapshot()
print("track:", track, "playing:", playing, "pos: %.2f" % pos)
lyr = LyricsFetcher(CACHE_DIR).fetch(track.title, track.artist, use_cache=False)
print("source:", lyr.source if lyr else None, "lines:", len(lyr.lines) if lyr else 0)
i = lyr.index_at(pos)
print("current line:", i, lyr.lines[i] if i >= 0 else None)

h = 72  # 150% 缩放下的任务栏高度
for name, bg, color, tcolor in [("dark", (32, 32, 32), (255, 255, 255), (200, 200, 200)),
                                ("light", (238, 238, 238), (24, 24, 24), (80, 80, 80))]:
    for k, blk in enumerate([Block(lyr.lines[max(i, 0)].text), Block("Hello darkness my old friend", "你好黑暗，我的老朋友")]):
        st = Style("msyhbd.ttc", "msyh.ttc", round(h * (0.31 if blk.trans else 0.36)), round(h * 0.245), color, tcolor)
        img = render(600, h, st, blk, None, 1.0, 0.0)
        from PIL import Image
        canvas = Image.new("RGBA", img.size, (*bg, 255))
        canvas.alpha_composite(img)
        canvas.save(out / f"{name}_{k}.png")
# 动画中间帧
st = Style("msyhbd.ttc", "msyh.ttc", 26, 18, (255, 255, 255), (200, 200, 200))
img = render(600, h, st, Block("下一句歌词"), Block("上一句歌词"), 0.4, 0.0)
from PIL import Image
canvas = Image.new("RGBA", img.size, (32, 32, 32, 255)); canvas.alpha_composite(img); canvas.save(out / "anim.png")
print("saved to", out)
