import pytest

from bot.gameinfo import GAMES, detect_info_question, source_kind


@pytest.mark.parametrize("text,game", [
    ("워프 이번 업뎃 뭐임", "warframe"),
    ("와프레임 프라임 언제 나옴?", "warframe"),
    ("warframe 신규 프레임 누구냐", "warframe"),
    ("이리 지금 1티어 누구", "eternal_return"),
    ("이터널리턴 이번 패치 뭐 바뀜", "eternal_return"),
    ("옵치 이번 시즌 메타 알려줘", "overwatch"),
    ("오버워치 신규 영웅 이름 뭐임", "overwatch"),
    ("야 됫고 워프레임 바불 토리드 국룰모딩 아케인포 다시 얘기해봐", "warframe"),
    ("워프 토리드 세팅 말해줘", "warframe"),
    ("이리 레니 설명 좀", "eternal_return"),
    ("바불 토리드 국룰모딩 아케인포 얘기해줘", "warframe"),
    ("리븐 시세 알려줘", "warframe"),
    ("코발트 실험체 1티어 누구", "eternal_return"),
    ("메르시 경쟁전 메타 알려줘", "overwatch"),
])
def test_detects_game_info_questions(text, game):
    q = detect_info_question(text)
    assert q is not None and q.game == game and q.domains == GAMES[game].domains


@pytest.mark.parametrize("text", ["이리 와봐", "워프 ㄱ?", "옵치 하자", "점심 뭐먹냐", "하이 윤수", ""])
def test_ignores_non_info_chat(text):
    assert detect_info_question(text) is None


def test_other_games_only_when_asked_to_search():
    q = detect_info_question("엘든링 dlc 출시일 검색해봐")
    assert q is not None and q.game == "other" and q.domains == ()
    assert detect_info_question("엘든링 재밌냐") is None


def test_the_trusted_sites_of_a_game_are_no_message_boards():
    for g in GAMES.values():
        kinds = {source_kind(f"https://{d}/") for d in g.domains}
        assert "공식" in kinds and kinds <= {"공식", "통계 사이트", "위키"}, g.name


def test_lol_and_valorant_questions_are_game_questions():
    from bot.gameinfo import detect_info_question
    assert detect_info_question("롤 이번 패치 뭐 바뀜").game == "lol"
    assert detect_info_question("칼바람 챔프 추천해줘").game == "lol"
    assert detect_info_question("발로란트 요원 티어 알려줘").game == "valorant"
    assert detect_info_question("발로 메타 뭐임").game == "valorant"
    assert detect_info_question("롤은 요즘 메타 뭐임").game == "lol"         # with a particle
    assert detect_info_question("롤케이크 레시피 알려줘") is None            # an ordinary word that starts with 롤
    assert detect_info_question("발로 차는 법 알려줘") is None


def test_every_named_game_gets_the_expert_brief_and_three_lines():
    import random
    from bot.gameinfo import detect_info_question
    from tests.test_responder import FakeSearch, _game_history, looked_up, responder, told
    raw = ["하나", "둘", "셋", "넷"]
    for text, game in (("롤 이번 패치 뭐 바뀜", "lol"), ("옵치 이번 업뎃 뭐임", "overwatch"), ("이리 이번 업뎃 뭐임", "eternal_return")):
        p = FakeSearch(told(*raw), search=looked_up("이번 업데이트 내용"))
        out = responder(p).answer_game(_game_history(), detect_info_question(text))
        assert out.messages == raw[:3], game
        assert "게임 전문가 모드" in p.systems[0] and "워프레임 전문가 모드" not in p.systems[0]
    p = FakeSearch(told(*raw), search=looked_up("이번 업데이트 내용"))
    assert responder(p).answer_game(_game_history(), detect_info_question("이번 업뎃 검색해줘")).messages == raw[:2]  # no game: as before
    assert "전문가 모드" not in p.systems[0]


def test_things_that_change_daily_are_searched_and_maple_is_a_game():
    from bot.gameinfo import detect_info_question
    for text in ("오늘 서울 날씨 어때", "지금 환율 얼마임", "내일 날씨 알려줘", "요즘 뉴스 뭐 있음", "미세먼지 어때"):
        q = detect_info_question(text)
        assert q is not None and q.game == "other", text
    assert detect_info_question("한국 수도 어디임") is None             # plain knowledge is answered from memory, not searched
    assert detect_info_question("메이플 이번 업데이트 뭐임").game == "maple"
    assert detect_info_question("메이플 하자") is None


def test_common_knowledge_is_in_the_fixed_prompt():
    import random
    from bot.llm import CACHE_BREAK
    from bot.persona import ChatLine, ExampleIndex, build_prompt
    from tests.test_persona import data
    d = data()
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "광합성이 뭐임", "human", new=True)], rng=random.Random(0))
    static = system.split(CACHE_BREAK)[0]
    assert "[기본 상식]" in static and "틀린 정보를 지어내는 게 제일 나쁘다" in static      # in the cached part: costs almost nothing


def test_pokemon_champions_uses_op_gg():
    q = detect_info_question("포켓몬 챔피언스 티어 알려줘")
    assert q and q.game == "pokemon_champions" and "op.gg" in q.domains


def test_unlisted_game_stats_question_is_searched_openly():
    q = detect_info_question("신작 게임 티어표 알려줘")
    assert q and q.game == "other" and q.domains == ()


def test_overwatch_searches_op_gg():
    assert "op.gg" in GAMES["overwatch"].domains


def test_pokemon_sample_request_is_a_game_question():
    q = detect_info_question("포켓몬 샘플 좀 짜줘")
    assert q and q.game == "pokemon_champions"


def test_you_addressed_to_the_bot_means_the_real_yunsoo_account():
    from bot.games.asking import about_real
    assert about_real("니 롤 닉 뭐임") and about_real("너 발로 전적 보여줘")
    assert not about_real("내 롤 닉 뭐임")


def test_persona_rules_spell_out_who_na_and_ni_mean():
    from bot.persona import RULES
    assert "나/내" in RULES and "니/네/너" in RULES


def test_question_without_a_game_name_follows_the_chat_game():
    ctx = ["프라임 파츠 보유 여부랑 아케인도 대충 보임", "워프레임 계정 연동 되나봄"]
    q = detect_info_question("보유 무기 중 사용 빈도도 볼 수 있음?", ctx)
    assert q and q.game == "warframe"
    assert detect_info_question("보유 무기 중 사용 빈도도 볼 수 있음?") is None      # no chat game: nothing to search
    assert detect_info_question("점심 뭐 먹음", ctx) is None                          # not an info question


def test_saved_accounts_reach_the_prompt_and_no_fake_fetching():
    from bot.persona import ACCOUNTS_HEAD, RULES
    assert "다시 묻거나" in ACCOUNTS_HEAD
    assert "뽑는 중" in RULES and "대신 조회" in RULES and "24자리 계정 코드" in RULES and "게임을 고르는 메뉴가 뜬다" in RULES


def test_warframe_mobile_and_pc_accounts_are_kept_apart():
    from bot.games.accounts import detect_teaching, detect_query
    sp, roster, names = (1, "철수"), {"철수": 1}, {1: "철수"}
    assert detect_teaching("내 모바일 워프 닉은 Groovy7", sp, roster, names).game == "warframe_mobile"
    assert detect_teaching("내 워프 pc 닉 _Groovy", sp, roster, names).game == "warframe_pc"
    assert detect_teaching("내 워프레임 닉은 Tenno7", sp, roster, names).game == "warframe"
    assert detect_query("내 모바일 워프 닉 뭐임", sp, roster, names).game == "warframe_mobile"
    assert detect_query("내 워프 닉 뭐임", sp, roster, names).game == "warframe"


def test_pending_warframe_answer_picks_the_platform():
    from bot.games.accounts import parse_pending_answer, platform_key
    assert parse_pending_answer("모바일 닉은 Groovy7") == "Groovy7"
    assert platform_key("warframe", "모바일 닉은 Groovy7") == "warframe_mobile"
    assert platform_key("warframe", "pc 닉 _Groovy") == "warframe_pc"
    assert platform_key("warframe", "Tenno7") == "warframe" and platform_key("lol", "모바일") == "lol"
