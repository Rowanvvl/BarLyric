"""歌词获取（QQ音乐 → 网易云 → LRCLIB）与 LRC 解析。"""
from __future__ import annotations

import bisect
import hashlib
import html
import json
import logging
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
_TIME_RE = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_OFFSET_RE = re.compile(r"\[offset:\s*([+-]?\d+)\s*\]", re.I)


@dataclass
class LyricLine:
    time: float          # 秒
    text: str
    trans: str = ""


@dataclass
class Lyrics:
    lines: list[LyricLine] = field(default_factory=list)
    source: str = ""

    def __post_init__(self):
        self._times = [ln.time for ln in self.lines]

    def index_at(self, t: float) -> int:
        """返回时间 t 所在行的下标，第一行之前返回 -1。"""
        return bisect.bisect_right(self._times, t) - 1

    def has_trans(self) -> bool:
        return any(ln.trans for ln in self.lines)

    def to_json(self) -> dict:
        return {"source": self.source, "lines": [[ln.time, ln.text, ln.trans] for ln in self.lines]}

    @classmethod
    def from_json(cls, d: dict) -> "Lyrics":
        return cls([LyricLine(*x) for x in d["lines"]], d.get("source", ""))


# ---------------------------------------------------------------- 解析

def parse_lrc(text: str) -> list[tuple[float, str]]:
    """解析 LRC 文本 -> [(秒, 歌词)]，已按时间排序，支持一行多个时间戳和 [offset:]。"""
    if not text:
        return []
    text = html.unescape(text)
    offset = 0.0
    m = _OFFSET_RE.search(text)
    if m:
        offset = int(m.group(1)) / 1000.0
    out: list[tuple[float, str]] = []
    for raw in text.splitlines():
        stamps = []
        pos = 0
        while True:
            m = _TIME_RE.match(raw, pos)
            if not m:
                break
            mm, ss, frac = m.group(1), m.group(2), m.group(3) or "0"
            t = int(mm) * 60 + int(ss) + int(frac) / (10 ** len(frac))
            stamps.append(max(0.0, t - offset))
            pos = m.end()
        if not stamps:
            continue
        content = raw[pos:].strip()
        for t in stamps:
            out.append((t, content))
    out.sort(key=lambda x: x[0])
    return out


def build_lyrics(lrc: str, trans_lrc: str = "", source: str = "") -> Lyrics | None:
    main = parse_lrc(lrc)
    # 只有 1~2 行（常见于"纯音乐，请欣赏"）也算有效，但完全为空则失败
    if not [x for x in main if x[1]]:
        return None
    trans_map: dict[int, str] = {}
    for t, s in parse_lrc(trans_lrc):
        if s and s != "//":
            trans_map[round(t * 100)] = s
    lines = []
    for t, s in main:
        tr = trans_map.get(round(t * 100), "")
        if not tr:  # 容忍 10ms 误差
            tr = trans_map.get(round(t * 100) + 1, "") or trans_map.get(round(t * 100) - 1, "")
        lines.append(LyricLine(t, s, tr))
    return Lyrics(lines, source)


# ---------------------------------------------------------------- 网络

def _get(url: str, referer: str = "", data: bytes | None = None, timeout: float = 6.0) -> str:
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _norm(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[\(\（\[【].*?[\)\）\]】]", "", s)   # 去掉括号内容 (Live) 等
    return re.sub(r"[\s\-_·・.,，。'’\"!！?？&/、]+", "", s)


def _artists(s: str) -> set[str]:
    return {_norm(x) for x in re.split(r"[/&、,，;；]|\bfeat\.?|\bft\.?", s, flags=re.I) if _norm(x)}


def _score(want_title: str, want_artist: str, title: str, artist: str) -> int:
    score = 0
    wt, t = _norm(want_title), _norm(title)
    if wt == t:
        score += 10
    elif wt and t and (wt in t or t in wt):
        score += 5
    else:
        return -1
    wa, a = _artists(want_artist), _artists(artist)
    if wa and a:
        if wa & a:
            score += 6
        elif any(x in y or y in x for x in wa for y in a):
            score += 3
    if "伴奏" in title.lower() and "伴奏" not in want_title.lower():
        score -= 4
    return score


def _qq(title: str, artist: str) -> Lyrics | None:
    q = f"{title} {artist}".strip()
    data = json.loads(_get("https://c.y.qq.com/splcloud/fcgi-bin/smartbox_new.fcg?"
                           + urllib.parse.urlencode({"key": q, "format": "json"}), "https://y.qq.com/"))
    items = (((data.get("data") or {}).get("song") or {}).get("itemlist")) or []
    ranked = sorted(items, key=lambda it: -_score(title, artist, it.get("name", ""), it.get("singer", "")))
    for it in ranked[:3]:
        if _score(title, artist, it.get("name", ""), it.get("singer", "")) < 0:
            continue
        r = json.loads(_get("https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg?" + urllib.parse.urlencode(
            {"songmid": it["mid"], "format": "json", "nobase64": 1, "g_tk": 5381}), "https://y.qq.com/"))
        lyr = build_lyrics(r.get("lyric", ""), r.get("trans", ""), "QQ音乐")
        if lyr:
            return lyr
    return None


def _netease_by_id(song_id: str) -> Lyrics | None:
    ref = "https://music.163.com/"
    r = json.loads(_get(f"https://music.163.com/api/song/lyric?id={song_id}&lv=1&tv=-1", ref))
    return build_lyrics((r.get("lrc") or {}).get("lyric", ""), (r.get("tlyric") or {}).get("lyric", ""), "网易云")


def _netease(title: str, artist: str) -> Lyrics | None:
    ref = "https://music.163.com/"
    data = json.loads(_get("https://music.163.com/api/search/get?" + urllib.parse.urlencode(
        {"s": f"{title} {artist}".strip(), "type": 1, "limit": 8}), ref))
    songs = ((data.get("result") or {}).get("songs")) or []
    ranked = sorted(songs, key=lambda s: -_score(title, artist, s.get("name", ""),
                                                 "/".join(a.get("name", "") for a in s.get("artists", []))))
    for s in ranked[:3]:
        if _score(title, artist, s.get("name", ""), "/".join(a.get("name", "") for a in s.get("artists", []))) < 0:
            continue
        lyr = _netease_by_id(str(s["id"]))
        if lyr:
            return lyr
    return None


def _lrclib(title: str, artist: str) -> Lyrics | None:
    data = json.loads(_get("https://lrclib.net/api/search?" + urllib.parse.urlencode(
        {"track_name": title, "artist_name": artist})))
    for it in data[:5]:
        if it.get("syncedLyrics") and _score(title, artist, it.get("trackName", ""), it.get("artistName", "")) >= 0:
            lyr = build_lyrics(it["syncedLyrics"], "", "LRCLIB")
            if lyr:
                return lyr
    return None


SOURCES = [("qq", _qq), ("netease", _netease), ("lrclib", _lrclib)]


class LyricsFetcher:
    """带磁盘缓存的歌词获取器（阻塞调用，请在后台线程使用）。"""

    def __init__(self, cache_dir: Path):
        self.cache_dir = cache_dir
        cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_file(self, title: str, artist: str) -> Path:
        key = hashlib.md5(f"{title}\x00{artist}".encode("utf-8")).hexdigest()
        return self.cache_dir / f"{key}.json"

    def fetch(self, title: str, artist: str, use_cache: bool = True, netease_id: str = "") -> Lyrics | None:
        if not title:
            return None
        cf = self._cache_file(title, artist)
        if use_cache and cf.exists():
            try:
                return Lyrics.from_json(json.loads(cf.read_text(encoding="utf-8")))
            except (OSError, ValueError, TypeError):
                pass
        sources = list(SOURCES)
        if netease_id:
            sources.insert(0, ("netease_id", lambda _t, _a: _netease_by_id(netease_id)))
        for name, fn in sources:
            try:
                lyr = fn(title, artist)
            except Exception as e:  # noqa: BLE001 — 任一源失败都继续尝试下一个
                log.warning("歌词源 %s 失败: %s", name, e)
                continue
            if lyr:
                log.info("歌词来自 %s: %s - %s (%d 行)", lyr.source, title, artist, len(lyr.lines))
                try:
                    cf.write_text(json.dumps(lyr.to_json(), ensure_ascii=False), encoding="utf-8")
                except OSError:
                    pass
                return lyr
        log.info("未找到歌词: %s - %s", title, artist)
        return None
