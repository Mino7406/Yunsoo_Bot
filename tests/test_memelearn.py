import json

from bot import memes as memes_mod
from bot.er.community import GalleryRow
from bot.er.memelearn import LearnedMemes, Candidate, candidates, parse_memes, prompt_for


def row(no, title, kind="icon_txt"):
    return GalleryRow(no, title, kind, 100, 1, 1, "2026-11-09 16:00:00")


def test_candidates_are_repeated_phrases_minus_the_known():
    titles = {"bser": [row(1, "수아 말랑말랑 하다 진짜"), row(2, "수아 말랑말랑 보고감"), row(3, "리오 어때"), row(4, "리오 너프"),
                       row(5, "야짤 말랑말랑 후방"), row(6, "공지 말랑말랑", kind="icon_notice"), row(7, "점심 뭐먹지")],
              "lol": [row(8, "말랑말랑 소식 또"), row(9, "어쩔티비 ㅋㅋ"), row(10, "어쩔티비 개웃김")]}
    got = {c.phrase: c for c in candidates(titles, {"리오"}, [])}
    assert "말랑말랑" in got and got["말랑말랑"].count == 3          # three posts across two galleries; the notice and the crude one do not count
    assert "수아 말랑말랑" in got                                     # a word pair
    assert "리오" not in got and "리오 너프" not in got              # a character name is not a meme
    assert "어쩔티비" not in got                                      # already in the built-in glossary
    assert "점심" not in got                                          # seen once only


def test_known_phrases_are_not_asked_again():
    titles = {"bser": [row(1, "수아 말랑말랑 하다"), row(2, "수아 말랑말랑 보고감")]}
    assert candidates(titles, set(), ["말랑말랑"]) == [] or all("말랑말랑" not in c.phrase for c in candidates(titles, set(), ["말랑말랑"]))


def test_parse_keeps_only_real_candidates_with_meaning_and_reply():
    cands = [Candidate("말랑말랑", 3, ["a"]), Candidate("수아 말랑말랑", 2, ["b"])]
    raw = "설명 앞\n" + json.dumps([
        {"phrase": "말랑말랑", "meaning": "이리 수아 모델링 물리 드립", "reply": "ㅋㅋ 짧게 받는다"},
        {"phrase": "지어낸것", "meaning": "x", "reply": "y"},                  # not a candidate
        {"phrase": "수아 말랑말랑", "meaning": "", "reply": "y"},                # no meaning
        {"phrase": "말랑말랑", "meaning": "야짤 얘기", "reply": "z"}], ensure_ascii=False) + "\n끝"
    got = parse_memes(raw, cands)
    assert [g["phrase"] for g in got] == ["말랑말랑"]                          # the duplicate with a crude word is dropped too
    assert parse_memes("JSON 아님", cands) == [] and parse_memes("[깨진", cands) == []
    assert "말랑말랑 (글 3개)" in prompt_for(cands)


def test_learned_memes_are_kept_refreshed_forgotten_and_used(tmp_path):
    t = {"now": 1_000_000.0}
    store = LearnedMemes(tmp_path / "m.json", clock=lambda: t["now"])
    assert store.due()
    assert store.merge([{"phrase": "말랑말랑", "meaning": "수아 물리 드립", "reply": "ㅋㅋ"}], {"말랑말랑"}) == 1
    assert not store.due()
    t["now"] += 23 * 3600
    assert store.due() and store.merge([{"phrase": "말랑말랑", "meaning": "x", "reply": "y"}], set()) == 0   # seen again: refreshed, not new
    assert LearnedMemes(tmp_path / "m.json", clock=lambda: t["now"]).memes[0]["phrase"] == "말랑말랑"        # survives a restart
    t["now"] += 50 * 24 * 3600
    store.merge([], set())
    assert store.memes == []                                                                                   # not seen for 45+ days: forgotten


def test_a_learned_meme_reaches_the_prompt_after_the_built_in_ones():
    store = LearnedMemes("/nonexistent/none.json")
    store.memes = [{"phrase": "말랑 말랑", "meaning": "수아 물리 드립", "reply": "ㅋㅋ 가볍게 받는다", "seen": 0, "approved": True},
                   {"phrase": "망호", "meaning": "지어낸 뜻", "reply": "x", "seen": 0, "approved": False},
                   {"phrase": "옛날꺼", "meaning": "승인 표시 없음", "reply": "x", "seen": 0}]
    try:
        memes_mod.set_learned(store.as_memes())
        hit = [m.name for m in memes_mod.memes_in("수아 말랑말랑? 어쩔티비 망호 옛날꺼")]
        assert hit == ["어쩔티비", "말랑 말랑"]                  # built-in first; spaces optional; unapproved ones never reach the prompt
    finally:
        memes_mod.set_learned([])


def test_new_memes_are_auto_approved_and_learning_is_off_by_default(tmp_path):
    from bot.settings import DEFAULTS
    assert DEFAULTS["meme_learning_enabled"] is False
    store = LearnedMemes(tmp_path / "m.json")
    store.merge([{"phrase": "말랑말랑", "meaning": "m", "reply": "r"}], set())
    assert store.memes[0]["approved"] is True and len(store.as_memes()) == 1


def test_nothing_learned_yet_is_retried_every_hour_not_every_day(tmp_path):
    t = {"now": 5_000_000.0}
    store = LearnedMemes(tmp_path / "m.json", clock=lambda: t["now"])
    store.merge([], set())                       # a run that learned nothing
    assert not store.due()
    t["now"] += 3700
    assert store.due()                            # empty: try again after an hour
    store.merge([{"phrase": "말랑말랑", "meaning": "m", "reply": "r"}], set())
    t["now"] += 3700
    assert not store.due()                        # something learned: back to once a day


def test_gallery_tags_profanity_and_plain_words_are_not_candidates():
    titles = {"internet": [row(1, "[싱갤] 말랑말랑 개웃김 ㅋㅋ"), row(2, "[리갤] 말랑말랑 하는데 씨발"), row(3, "[미갤] 근황 말랑말랑"), row(4, "[싱갤] 근황 올림")]}
    got = {c.phrase for c in candidates(titles, set(), [])}
    assert "말랑말랑" in got
    assert not ({"싱갤", "리갤", "미갤", "근황", "하는데", "씨발"} & got)       # tags, a common word, grammar, profanity


def test_a_reply_that_asks_what_it_means_is_not_kept():
    cands = [Candidate("말랑말랑", 3, ["a"]), Candidate("념글", 3, ["b"]), Candidate("꿀잼각", 2, ["c"])]
    raw = json.dumps([{"phrase": "말랑말랑", "meaning": "수아 물리 드립", "reply": "오 뭔데 뭔데, 궁금하다 ㅋㅋ"},
                      {"phrase": "념글", "meaning": "추천 많이 받은 글", "reply": "'ㅇㅇ 념글 갔네'로 짧게 받는다"},
                      {"phrase": "꿀잼각", "meaning": "재밌을 각", "reply": "그게 뭐임?"}], ensure_ascii=False)
    assert [m["phrase"] for m in parse_memes(raw, cands)] == ["념글"]


def test_what_a_meme_means_is_asked_of_the_research_model(tmp_path):
    from types import SimpleNamespace

    from bot.llm import RESEARCH
    from bot.main import YunsooBot
    asked = []

    def complete(system, prompt, max_tokens, tier=None):
        asked.append(tier)
        return json.dumps([{"phrase": "말랑말랑", "meaning": "이리 수아 모델링 물리 드립", "reply": "ㅋㅋ 짧게 받는다"}], ensure_ascii=False)

    rows = [row(1, "수아 말랑말랑 하다 진짜"), row(2, "리오 말랑말랑 보고감"), row(3, "말랑말랑 소식 또")]
    gallery = SimpleNamespace(rows=lambda recommended=False: [] if recommended else rows)
    bot = SimpleNamespace(responder=SimpleNamespace(_provider=SimpleNamespace(complete=complete)), charinfo=None, game_adapters=[],
                          trend_watchers={"bser": SimpleNamespace(_gallery=gallery)}, learned_memes=LearnedMemes(tmp_path / "memes.json"))
    try:
        YunsooBot._learn_memes(bot)
    finally:
        memes_mod.set_learned([])
    assert asked == [RESEARCH] and [m.name for m in bot.learned_memes.as_memes()] == ["말랑말랑"]
