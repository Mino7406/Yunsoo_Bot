from datetime import datetime
from pathlib import Path

from persona.sources import discord_turns, kakao_turns, parse_kakao

FIX = Path(__file__).parent / "fixtures"


def test_parse_kakao_multiline():
    lines = parse_kakao(FIX / "kakao_sample.txt")
    target = [l for l in lines if l.is_target]
    assert target[0].text == "첫줄\n둘째줄"
    assert target[0].time == datetime(2020, 10, 3, 13, 58)
    assert not lines[0].is_target and lines[0].author == "철수"


def test_kakao_turns_skip_media():
    turns = kakao_turns(parse_kakao(FIX / "kakao_sample.txt"))
    replies = [t.reply for t in turns]
    assert ["ㅇㅇ"] in replies          # "사진" dropped from the burst
    assert ["이모티콘"] not in replies   # media-only burst makes no turn
    assert all("사진" not in r for t in turns for r in t.reply)


def test_kakao_turns_context():
    turns = kakao_turns(parse_kakao(FIX / "kakao_sample.txt"))
    last = turns[-1]
    assert last.reply == ["r1", "r2", "r3"]
    assert [l.text for l in last.context] == ["a3", "a4", "a5", "a6", "a7", "a8"]
    assert last.source == "kakao"


def test_discord_turns_gif():
    turns = discord_turns(FIX / "discord_sample.jsonl")
    assert turns[0].gifs == ["https://tenor.com/view/duck-123"]
    assert turns[0].reply == []
    assert turns[0].source == "discord"


def test_discord_turns_merge_burst():
    turns = discord_turns(FIX / "discord_sample.jsonl")
    assert len(turns) == 2
    assert turns[1].reply == ["게임", "ㄱ?"]
    assert [l.text for l in turns[1].context] == ["뭐함"]


def test_kakao_turns_linear_time():
    import time as _t
    from persona.sources import Line
    t0 = datetime(2021, 1, 1)
    lines = []
    for i in range(40000):
        lines.append(Line("철수", f"q{i}", False, t0))
        lines.append(Line("우윤수", f"r{i}", True, t0))
    start = _t.perf_counter()
    turns = kakao_turns(lines)
    assert len(turns) == 40000
    assert _t.perf_counter() - start < 2.0


def test_klipy_link_is_a_gif_link():
    from persona.sources import TENOR_RE
    url = "https://klipy.com/gifs/emoji-emoji-disintegrating"
    assert TENOR_RE.fullmatch(url)
    assert TENOR_RE.sub("", f"ㅋㅋ {url}").strip() == "ㅋㅋ"
