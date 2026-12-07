from taskbar_lyrics.lyrics import Lyrics, _score, build_lyrics, parse_lrc


def test_parse_basic_and_multi_stamps():
    lrc = "[ti:x]\n[00:01.50]a\n[00:03.00][00:10.25]b\n[01:02.5]c &apos;d\n"
    assert parse_lrc(lrc) == [(1.5, "a"), (3.0, "b"), (10.25, "b"), (62.5, "c 'd")]


def test_parse_offset():
    assert parse_lrc("[offset:500]\n[00:02.00]x") == [(1.5, "x")]


def test_build_with_translation_and_index():
    lyr = build_lyrics("[00:01.00]hello\n[00:05.00]world", "[00:01.00]你好\n[00:05.00]//")
    assert isinstance(lyr, Lyrics)
    assert lyr.lines[0].trans == "你好" and lyr.lines[1].trans == ""
    assert lyr.index_at(0.5) == -1
    assert lyr.index_at(1.0) == 0
    assert lyr.index_at(4.9) == 0
    assert lyr.index_at(100) == 1


def test_build_empty_returns_none():
    assert build_lyrics("[ti:x]\n") is None


def test_score():
    assert _score("夜曲", "周杰伦", "夜曲", "周杰伦") > _score("夜曲", "周杰伦", "夜曲-周杰伦", "泊翔")
    assert _score("夜曲", "周杰伦", "晴天", "周杰伦") < 0
    assert _score("Song (Live)", "A/B", "Song", "B") > 0
