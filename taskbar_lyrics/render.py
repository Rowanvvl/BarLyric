"""用 Pillow 把歌词渲染成带透明通道的位图。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_DIRS = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
             Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"]
FALLBACK_FONTS = ["msyhbd.ttc", "msyh.ttc", "simhei.ttf", "segoeui.ttf"]


@lru_cache(maxsize=32)
def load_font(name: str, size: int) -> ImageFont.FreeTypeFont:
    cands = [name] + FALLBACK_FONTS
    for n in cands:
        p = Path(n)
        paths = [p] if p.is_absolute() else [d / n for d in FONT_DIRS]
        for fp in paths:
            if fp.exists():
                try:
                    return ImageFont.truetype(str(fp), size)
                except OSError:
                    continue
    return ImageFont.load_default(size)


@dataclass(frozen=True)
class Block:
    """一屏歌词内容：主歌词 + 可选翻译。"""
    main: str = ""
    trans: str = ""


@dataclass
class Style:
    font: str
    font_trans: str
    main_size: int
    trans_size: int
    color: tuple[int, int, int]
    trans_color: tuple[int, int, int]


def text_width(text: str, font: ImageFont.FreeTypeFont) -> int:
    if not text:
        return 0
    return int(font.getlength(text))


def _draw_line(layer: Image.Image, text: str, font, color, baseline_y: float, scroll: float, alpha: float):
    """在 layer 上画一行。scroll ∈ [0,1] 用于超长行的横向滚动。"""
    if not text or alpha <= 0:
        return
    w = layer.width
    tw = text_width(text, font)
    x = 0.0
    if tw > w:
        x = -(tw - w) * scroll
    # 先画灰度蒙版再合成，避免透明背景上抗锯齿边缘发黑
    mask = Image.new("L", layer.size, 0)
    ImageDraw.Draw(mask).text((x, baseline_y), text, font=font, fill=255, anchor="ls")
    if alpha < 1:
        mask = mask.point(lambda v: int(v * alpha))
    solid = Image.new("RGBA", layer.size, (*color, 0))
    solid.putalpha(mask)
    layer.alpha_composite(solid)


def _block_layout(block: Block, style: Style, height: int):
    """返回 [(text, font, color, baseline_y)]，使整体在垂直方向居中。"""
    f1 = load_font(style.font, style.main_size)
    a1, d1 = f1.getmetrics()
    if not block.trans:
        base = (height + a1 - d1) / 2
        return [(block.main, f1, style.color, base)]
    f2 = load_font(style.font_trans, style.trans_size)
    a2, d2 = f2.getmetrics()
    gap = max(1, round(height * 0.02))
    total = a1 + d1 + gap + a2 + d2
    top = (height - total) / 2
    return [
        (block.main, f1, style.color, top + a1),
        (block.trans, f2, style.trans_color, top + a1 + d1 + gap + a2),
    ]


def render(width: int, height: int, style: Style, cur: Block, prev: Block | None,
           anim: float, scroll: float) -> Image.Image:
    """
    anim: 换行动画进度 0→1（1 表示动画结束）
    scroll: 当前行播放进度 0→1，用于超长歌词滚动
    """
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ease = 1 - (1 - anim) ** 3  # easeOutCubic
    shift = height * 0.45
    if prev is not None and anim < 1:
        for text, font, color, y in _block_layout(prev, style, height):
            _draw_line(img, text, font, color, y - shift * ease, 1.0, 1 - ease)
    for text, font, color, y in _block_layout(cur, style, height):
        dy = shift * (1 - ease) if prev is not None and anim < 1 else 0
        _draw_line(img, text, font, color, y + dy, scroll, ease if prev is not None else 1.0)
    return img
