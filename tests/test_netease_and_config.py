import json
import os
import time
from pathlib import Path

from taskbar_lyrics.config import Config
from taskbar_lyrics.netease import NetEaseElogWatcher, _DEC_TABLE, decode_elog_bytes


def _encode(text: str) -> bytes:
    enc = {plain: cipher for cipher, plain in enumerate(_DEC_TABLE)}
    return bytes(enc[b] for b in text.encode("utf-8"))


def test_elog_decode_roundtrip():
    sample = '[26672:15248:1206/225439:225048265:INFO:audio_player.cpp(169)] Play 65533_A4HGMX|resume|598JML\n'
    assert decode_elog_bytes(_encode(sample)) == sample


def test_netease_state_machine_play_buffer_seek_pause(tmp_path: Path):
    elog = tmp_path / "cloudmusic.elog"
    pid = os.getpid()  # 存活 PID
    lines = [
        f"[{pid}:1:1206/225436:10000:INFO:audio_source_cache.cpp(1159)] [AudioStrategy] id:65533 param duration:239973",
        f"[{pid}:1:1206/225436:10000:INFO:audio_player.cpp(84)] AudioPlayer(2) 65533_A4HGMX audio device init success",
        f"[{pid}:1:1206/225439:11000:INFO:audio_player.cpp(495)] Enter buffering!",
        f"[{pid}:1:1206/225439:11200:INFO:audio_player.cpp(169)] Play 65533_A4HGMX|resume|598JML",
        f"[{pid}:1:1206/225441:13000:INFO:audio_player.cpp(518)] Leave buffering!",
        f"[{pid}:1:1206/225445:17000:INFO:audio_player.cpp(198)] Pause 65533|pause|WUNGW8",
    ]
    elog.write_bytes(_encode("\n".join(lines) + "\n"))
    w = NetEaseElogWatcher(path=elog)
    # 预填 metadata 避免网络请求
    w._meta_cache["65533"] = ("红玫瑰", "陈奕迅", "认了吧", 239.973)
    info, playing, pos, _ = w.poll()
    assert info is not None
    assert info["title"] == "红玫瑰"
    assert info["netease_id"] == "65533"
    assert playing is False
    # 从 Leave buffering (13000) 到 Pause (17000) 刚好播放了 4.0 秒
    assert abs(pos - 4.0) < 0.05

    # 追加 Seek + Play
    more = [
        f"[{pid}:1:1206/225450:20000:INFO:audio_play_info.cpp(140)] OnSeek pos:60",
        f"[{pid}:1:1206/225450:20000:INFO:audio_player.cpp(169)] Play 65533_A4HGMX|resume|XYZ",
    ]
    with open(elog, "ab") as fp:
        fp.write(_encode("\n".join(more) + "\n"))
    info, playing, pos, _ = w.poll()
    assert playing is True
    assert pos >= 60.0


def test_config_hot_reload(tmp_path: Path):
    p = tmp_path / "config.json"
    cfg = Config(path=p)
    assert cfg["players"] == []
    assert cfg["color"] == "auto"
    assert cfg.reload_if_changed() is False

    # 外部修改文件
    time.sleep(0.02)
    data = json.loads(p.read_text(encoding="utf-8"))
    data["color"] = "#FF8FC7"
    data["players"] = ["QQMusic"]
    p.write_text(json.dumps(data), encoding="utf-8")
    os.utime(p, (time.time() + 2, time.time() + 2))

    assert cfg.reload_if_changed() is True
    assert cfg["color"] == "#FF8FC7"
    assert cfg["players"] == ["QQMusic"]
    assert cfg.reload_if_changed() is False

    # 写入非法 JSON 时保留原配置不崩溃
    p.write_text("{bad json", encoding="utf-8")
    os.utime(p, (time.time() + 4, time.time() + 4))
    assert cfg.reload_if_changed() is False
    assert cfg["color"] == "#FF8FC7"
