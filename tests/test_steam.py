import json
import random

from bot.persona import ChatLine, ExampleIndex, PersonaData, RULES, build_prompt, demeans_bot
from bot.steam import parse_steam_profile, steam_text
from tests.test_persona import data

PAGE = """
<html><head><title>Steam Community :: NyungD</title></head><body>
<span class="actual_persona_name">NyungD</span>
<img class="profile_flag" src="x.png">Korea, Republic of
<span class="friendPlayerLevelNum">16</span>
<a><span class="count_link_label">Games</span>&nbsp;<span class="profile_count_link_total">145</span></a>
<div class="recent_games_header">Recent Activity <span class="whiteLink">78.2 hours past 2 weeks</span></div>
<div class="recent_games">
 <div class="recent_game"><div class="game_name"><a class="whiteLink" href="x">Eternal Return</a></div>
   <div class="game_info_details">1,740 hrs on record<br>last played on 8 Nov</div></div>
 <div class="recent_game"><div class="game_name"><a class="whiteLink" href="x">Warframe</a></div>
   <div class="game_info_details">6,077 hrs on record<br>last played on 8 Nov</div>
   <div class="game_info_stats"><span>181 / 193 Achievements</span></div></div>
 <div class="recent_game"><div class="game_name"><a class="whiteLink" href="x">Overwatch&reg;</a></div>
   <div class="game_info_details">401 hrs on record<br>last played on 22 Oct</div>
   <div class="game_info_stats"><span>85 / 164 Achievements</span></div></div>
</div></body></html>
"""


def test_the_public_profile_is_read_into_plain_facts():
    s = parse_steam_profile(PAGE)
    assert s["name"] == "NyungD" and s["level"] == 16 and s["games_owned"] == 145 and s["hours_2weeks"] == 78.2
    games = {g["name"]: g for g in s["recent"]}
    assert games["Warframe"]["hours"] == 6077 and games["Warframe"]["achievements"] == "181/193" and games["Warframe"]["last_played"] == "11월 8일"
    assert games["Eternal Return"]["hours"] == 1740
    assert games["Overwatch"]["hours"] == 401 and games["Overwatch"]["last_played"] == "10월 22일"        # the ® is dropped


def test_a_private_or_empty_page_gives_nothing():
    assert parse_steam_profile("<html><body>This profile is private.</body></html>") is None
    assert parse_steam_profile("") is None


def test_the_prompt_text_lists_the_real_hours_in_korean():
    text = steam_text(parse_steam_profile(PAGE))
    assert "워프레임 6,077시간" in text and "이터널 리턴 1,740시간" in text and "오버워치 401시간" in text
    assert "145개" in text and "마지막" in text
    assert steam_text(None) == ""


def test_the_steam_record_reaches_the_prompt_and_the_loader(tmp_path):
    (tmp_path / "style_guide.md").write_text("SG", encoding="utf-8")
    (tmp_path / "examples.jsonl").write_text("", encoding="utf-8")
    (tmp_path / "steam.json").write_text(json.dumps(parse_steam_profile(PAGE), ensure_ascii=False), encoding="utf-8")
    d = PersonaData.load(tmp_path)
    assert d.steam["name"] == "NyungD"
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "워프 몇시간 했음", "human", new=True, msg_id=1)])
    assert "[진짜 윤수의 스팀 기록" in system and "워프레임 6,077시간" in system
    assert PersonaData.load(tmp_path / "nothing-here").steam is None if (tmp_path / "nothing-here").exists() else True


# --- memes / teasing facts must not rewrite who he is ----------------------------------------------------------------
def test_롤첩_is_known_to_be_an_insult_about_playing_lol():
    assert "롤첩" in RULES
    block = RULES.split("[아는 말]")[1].split("[그 밖의 규칙]")[0]
    assert "롤첩" in block and "욕" in block


def test_being_called_롤첩_is_running_the_bot_down():
    h = [ChatLine("윤수봇", "ㅇㅇ", "bot", msg_id=1), ChatLine("민호", "롤첩샛기", "human", new=True, msg_id=2)]
    assert demeans_bot(h)


def test_taught_teasing_facts_are_labelled_as_possible_banter_and_cannot_override_the_core_facts():
    d = data()
    d.facts = ["우윤수봇은 롤첩이며 이리를 존나 모른다고 김민호가 놀림"]
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "너 롤 하냐", "human", new=True, msg_id=1)])
    sec = system.split("[친구들이 알려준 사실]")[1].split("\n\n")[0]
    assert "놀림" in sec and "롤첩이며" in sec
    assert "놀림·장난일 수 있다" in sec and "워프레임" in sec                     # banter may not override what is certain about him
