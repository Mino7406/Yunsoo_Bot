from bot.games.accounts import GameAccounts, Query, Teaching, describe, detect_query, detect_teaching, maple_summary, profile_url

ROSTER = {"이종률": 1, "종률": 1, "김민호": 2, "민호": 2}
NAMES = {1: "이종률", 2: "김민호"}
ME = (2, "김민호")


def teach(text):
    return detect_teaching(text, ME, ROSTER, NAMES)


def test_a_friend_teaches_their_own_accounts():
    assert teach("내 배틀태그 Foo#1234") == Teaching(2, "김민호", "overwatch", "Foo#1234")
    assert teach("내 배틀태그는 Foo#1234 임") == Teaching(2, "김민호", "overwatch", "Foo#1234")
    assert teach("내 메이플 닉은 바보멍청이야") == Teaching(2, "김민호", "maple", "바보멍청이")
    assert teach("제 롤 닉네임 Hide#KR1") == Teaching(2, "김민호", "lol", "Hide#KR1")
    assert teach("내 발로 닉 Foo#KR1") == Teaching(2, "김민호", "valorant", "Foo#KR1")
    assert teach("내 워프레임 닉 Tenno7") == Teaching(2, "김민호", "warframe", "Tenno7")


def test_the_shape_of_the_id_decides_between_battletag_and_riot_id():
    assert teach("내 배틀태그 Foo#KR1").game == "riot"          # an alphabetic tag is a Riot ID
    assert teach("내 라이엇 계정 Foo#KR1") == Teaching(2, "김민호", "riot", "Foo#KR1")


def test_teaching_about_someone_else_goes_to_that_person_by_name():
    t = teach("종률이 메이플 닉은 불꽃머리임")
    assert t == Teaching(1, "이종률", "maple", "불꽃머리")
    assert teach("이종률 롤 닉 Faker#KR1").person_id == 1


def test_id_first_sentence():
    assert teach("Foo#1234 이거 내 배틀태그야") == Teaching(2, "김민호", "overwatch", "Foo#1234")


def test_not_teaching():
    assert teach("내 롤 닉 뭐였지") is None                      # a question
    assert teach("모르는사람 메이플 닉은 바보") is None           # not in the roster: nobody to tie it to
    assert teach("메이플 하자") is None
    assert teach("내 이리 닉은 바보임") is None                   # Eternal Return has its own flow


def test_querying_someones_accounts():
    q = lambda t: detect_query(t, ME, ROSTER, NAMES)
    assert q("종률이 메이플 닉 보여줘") == Query([(1, "이종률")], "maple")
    assert q("내 롤 계정 뭐였지") == Query([(2, "김민호")], "lol")
    assert q("민호랑 종률 배틀태그 알려줘") == Query([(2, "김민호"), (1, "이종률")], "overwatch")
    assert q("종률이 계정 다 보여줘") == Query([(1, "이종률")], None)    # every game on file
    assert q("종률이 오늘 뭐함") is None
    assert q("종률이 이리 전적 보여줘") is None                          # Eternal Return stats: the existing flow
    assert q("메이플 전적 보여줘") == Query([(2, "김민호")], "maple")      # no one named: the one asking
    assert q("옵치 프로필 알려줘") == Query([(2, "김민호")], "overwatch")
    assert q("보여줘") is None                                           # no game, no name


def test_accounts_are_remembered_across_restarts(tmp_path):
    path = tmp_path / "accounts.json"
    store = GameAccounts(path)
    assert store.learn(Teaching(2, "김민호", "maple", "바보")) is True
    assert store.learn(Teaching(2, "김민호", "maple", "바보")) is False        # nothing new
    assert store.learn(Teaching(None, "모르는사람", "maple", "x")) is False
    store.learn(Teaching(2, "김민호", "overwatch", "Foo#1234"))
    assert GameAccounts(path).accounts(2) == {"maple": "바보", "overwatch": "Foo#1234"}


def test_profile_links():
    assert profile_url("overwatch", "Foo#1234") == "https://op.gg/ko/overwatch/search?name=Foo%231234"
    assert profile_url("lol", "Hide on bush#KR1") == "https://www.op.gg/summoners/kr/Hide%20on%20bush-KR1"
    assert profile_url("valorant", "Foo#KR1").startswith("https://tracker.gg/valorant/profile/riot/Foo%23KR1")
    assert profile_url("warframe", "Tenno7") is None


RANKING = ('<table><tr><td>2938</td><td>-44</td><td>아델</td><td>아델</td><td>Lv.298</td><td>604,723,460,037,974</td><td>9,946</td><td>리더</td></tr>'
           '<tr><td>2939</td><td>-17</td><td>데스녀</td><td>배틀메이지</td><td>Lv.298</td><td>1</td><td>2</td><td>x</td></tr></table>')


def test_maple_summary_reads_the_official_ranking_row():
    assert maple_summary("데스녀", get=lambda url: RANKING) == "레벨 298, 직업 배틀메이지, 월드 랭킹 2939위"
    assert maple_summary("없는닉", get=lambda url: RANKING) is None


def test_describe_shows_account_numbers_and_link():
    out = describe("김민호", "maple", "데스녀", get=lambda url: RANKING)
    assert out.startswith("김민호 메이플: 데스녀 (레벨 298, 직업 배틀메이지") and "<https://maplestory.nexon.com" in out
    both = describe("김민호", "riot", "Foo#KR1")
    assert "op.gg" in both and "tracker.gg" in both
    broken = describe("김민호", "maple", "다른닉", get=lambda url: (_ for _ in ()).throw(OSError("down")))
    assert broken.startswith("김민호 메이플: 다른닉") and "레벨" not in broken      # the link still goes out


def test_the_real_yunsu_states_his_warframe_name_in_the_ways_he_probably_will():
    roster = {"우윤수": 3}
    names = {3: "우윤수"}
    me = (3, "우윤수")
    for text, expected in (("내 워프레임 닉네임은 Tenno7 야", "Tenno7"), ("내 워프레임 닉네임은 Tenno7야", "Tenno7"),
                           ("내워프레임 닉네임은 Tenno7 야", "Tenno7"), ("내 워프레임 닉네임은 Tenno7이야", "Tenno7"),
                           ("내 워프 닉네임은 Tenno_7 임", "Tenno_7"), ("내 워프레임 닉네임은 Tenno-7.야", "Tenno-7"),
                           ("내 워프레임 닉네임은 불꽃머리 야", "불꽃머리"), ("내 워프레임 아이디는 Tenno7 야", "Tenno7"),
                           ("내 워프레임 닉네임은 Tenno7 야 ㅋㅋ", "Tenno7"), ("내 워프레임 닉네임 Tenno7 야~", "Tenno7")):
        t = detect_teaching(text, me, roster, names)
        assert t is not None and (t.person_id, t.game, t.account) == (3, "warframe", expected), text


def test_the_answer_after_the_bot_asks_is_a_name_or_a_sentence_around_one():
    from bot.games.accounts import parse_pending_answer as p
    assert p("Tenno7") == "Tenno7" and p("Hide#KR1") == "Hide#KR1"
    assert p("닉네임은 Tenno7 야") == "Tenno7" and p("내 워프레임 닉은 Tenno7") == "Tenno7"      # no game word needed: it was just asked
    assert p("닉네임은 불꽃머리야") == "불꽃머리" and p("내 닉은 불꽃머리임") == "불꽃머리"      # a Korean name needs the wording
    assert p("잠시만") is None and p("알겠음") is None and p("ㅇㅋ") is None                  # chat, not a name
    assert p("점심 뭐먹지") is None and p("내 워프레임 닉네임 뭐였지") is None


def test_calling_the_bot_by_name_in_the_same_message_saves_the_account():
    from bot.trigger import strip_invocation
    roster, names, me = {"우윤수": 3}, {3: "우윤수"}, (3, "우윤수")
    for raw in ("하이 윤수봇 내 워프레임 닉네임은 Tenno7 야", "하이 엄윤수 내 워프레임 닉네임은 Tenno7 야", "윤수봇 내 워프레임 닉네임은 Tenno7 야",
                "윤수야 내 워프레임 닉네임은 Tenno7 야", "엄윤수 내 워프레임 닉네임은 Tenno7 야", "@윤수봇 내 워프레임 닉네임은 Tenno7 야"):
        t = detect_teaching(strip_invocation(raw), me, roster, names)
        assert t is not None and (t.person_id, t.game, t.account) == (3, "warframe", "Tenno7"), raw


def test_an_unreadable_name_is_not_saved_as_a_piece_of_the_word_nickname():
    roster, names, me = {"우윤수": 3}, {3: "우윤수"}, (3, "우윤수")
    for text in ("내 워프레임 닉네임은 ○○ 야", "내 워프레임 닉네임은 ~ 야", "내 워프레임 닉은 ○○ 야"):
        assert detect_teaching(text, me, roster, names) is None, text         # a placeholder, nothing to remember
    assert detect_teaching("내 워프레임 닉은 Tenno7", me, roster, names).account == "Tenno7"      # the short word still works
    assert detect_teaching("내 워프레임 닉은 불꽃머리", me, roster, names).account == "불꽃머리"
    assert detect_teaching("내 워프레임 닉이 Tenno7야", me, roster, names).account == "Tenno7"      # a particle after the word is fine


# --- the scenario: a friend gives an account in their own words, then someone asks for the stats ---------------------------
_ROSTER = {"희건": 1, "이희건": 1, "민호": 2}
_NAMES = {1: "이희건", 2: "김민호"}
_HEEGUN, _MINO = (1, "이희건"), (2, "김민호")


import pytest  # noqa: E402


@pytest.mark.parametrize("text,game,account", [
    ("내 발로 이름은 Foo#KR1", "valorant", "Foo#KR1"),
    ("발로란트 이름 Foo#KR1야", "valorant", "Foo#KR1"),
    ("발로 닉 Foo#KR1", "valorant", "Foo#KR1"),
    ("나 발로 Foo#KR1로 함", "valorant", "Foo#KR1"),
    ("발로란트는 Foo#KR1로 해", "valorant", "Foo#KR1"),
    ("내 롤 닉은 Hide on bush#KR1", "lol", "Hide on bush#KR1"),
    ("Hide on bush#KR1 이게 내 롤 닉임", "lol", "Hide on bush#KR1"),
    ("내 옵치 이름은 Foo#1234", "overwatch", "Foo#1234"),
    ("내 메이플 이름 바보멍청이", "maple", "바보멍청이"),
    ("Tenno7 이게 내 워프 닉임", "warframe", "Tenno7"),
])
def test_account_taught_in_many_phrasings(text, game, account):
    t = detect_teaching(text, _HEEGUN, _ROSTER, _NAMES)
    assert t is not None and (t.person_id, t.game, t.account) == (1, game, account)


@pytest.mark.parametrize("text,speaker", [
    ("발로 전적 검색해줘", _HEEGUN), ("내 발로 전적 좀", _HEEGUN), ("희건이 발로 전적검색해줘", _MINO),
    ("희건 발로란트 이름 알려줘", _MINO), ("이희건 롤 전적 보여줘", _MINO),
])
def test_stats_asked_in_many_phrasings(text, speaker):
    q = detect_query(text, speaker, _ROSTER, _NAMES)
    assert q is not None and q.game is not None and q.people[0][0] == 1


def test_a_chat_line_is_not_taken_for_an_account():
    assert detect_teaching("그거 내 롤 닉이야", _HEEGUN, _ROSTER, _NAMES) is None
    assert detect_teaching("철수 롤 닉 Foo123", _HEEGUN, _ROSTER, _NAMES) is None  # not a friend on the roster


def test_a_bare_korean_nick_is_taken_only_right_after_the_bot_asked():
    from bot.games.accounts import parse_pending_answer as p
    assert p("오교곳") is None and p("오교곳", bare_ok=True) == "오교곳"
    for chat in ("잠시만", "알겠음", "ㅇㅋ", "점심 뭐먹지", "뭐임", "아니야"):
        assert p(chat, bare_ok=True) is None, chat


def test_a_maple_name_said_outright_is_looked_up_and_a_question_word_is_no_name():
    roster, names, me = {"희건": 1}, {1: "이희건"}, (2, "김민호")
    q = detect_query("오교곳 메이플 전적 보여줘", me, roster, names)
    assert q is not None and q.nick == "오교곳"
    assert detect_query("메이플 오교곳 전적 보여줘", me, roster, names).nick == "오교곳"
    assert detect_query("내 메이플 전적 보여줘", me, roster, names).nick is None
    assert detect_query("희건이 메이플 전적 보여줘", me, roster, names).nick is None
    assert detect_teaching("메이플 닉네임이 어떻게 오교곳임", me, roster, names) is None


def test_talk_about_maple_is_not_a_name_lookup():
    roster, names, me = {"희건": 1}, {1: "이희건"}, (2, "김민호")
    for t in ("전적 이미지가 뭐야? 거기서 내 메이플 캐릭터의 레벨이나 전투력을 조회할 수 있어?", "메이플스토리 캐릭터도 정보나 전적 확인 가능해?"):
        q = detect_query(t, me, roster, names)
        assert q is None or q.nick is None, t
    assert detect_query("오교굣 메이플 전적 보여줘", me, roster, names).nick == "오교굣"


def test_a_quoted_maple_name_is_looked_up_even_inside_a_question():
    roster, names, me = {"희건": 1}, {1: "이희건"}, (2, "김민호")
    q = detect_query('전적 이미지가 뭐야? 거기서 내 메이플 "정기검진"의 레벨이나 전투력을 조회할 수 있어?', me, roster, names)
    assert q is not None and q.nick == "정기검진"


def test_every_way_of_asking_for_a_maple_name_is_understood():
    roster, names, me = {"희건": 1}, {1: "이희건"}, (2, "김민호")
    q = lambda t: detect_query(t, me, roster, names)
    for t in ("오교굣 메이플 전적 보여줘", "오교굣 메이플 전적 해줘", "오교굣 메이플 전적 좀 보여줘", "오교굣 메이플 정보 알려줘", "오교굣 메이플 전투력 보여줘",
              "메이플 오교굣 전적 보여줘", "메이플 오교굣 보여줘", "오교굣 메이플 보여줘", "오교굣 메이플 캐릭터 보여줘", "오교굣 메이플 유니온 보여줘",
              "오교굣 메이플 장비 보여줘", "오교굣 전투력 보여줘", "오교굣 메이플 스펙 봐줘", "오교굣 메이플 조회해줘", "메이플 오교굣 검색해줘",
              "오교굣 메이플 전적 보여줘 ㅋㅋ", "오교굣 무릉 보여줘"):
        assert q(t) is not None and q(t).nick == "오교굣", t
    for t in ("오교굣 메이플 전적", "메이플 재밌음", "새로운 메이플 정보 알려줘", "요즘 메이플 전적 보여줘", "내 메이플 전적 해줘", "희건이 메이플 장비 보여줘"):
        assert q(t) is None or q(t).nick is None, t
    assert q("내 메이플 전투력 보여줘").people == [me] and q("희건이 메이플 장비 보여줘").people == [(1, "이희건")]


def test_a_steam_profile_link_is_the_account_not_the_word_link():
    from bot.games.accounts import detect_query, detect_teachings
    roster, names, me = {"희건": 1}, {1: "이희건"}, (2, "김민호")
    t = "이게 내 스팀 프로필 링크야 :\nhttps://steamcommunity.com/id/20201541213/\n\n플레이타임이 가장 많은 게임을 알려줘. 가능하다면 이 사용자의 게임 플레이 성향을 보고서형식으로 작성해봐"
    got = detect_teachings(t, me, roster, names)
    assert [(x.person_id, x.game, x.account) for x in got] == [(2, "steam", "20201541213")]
    rest = t.replace("20201541213", " ")                                         # what main.py asks after taking the account out
    q = detect_query(rest, me, roster, names)
    assert q is not None and q.game == "steam" and q.people == [me]               # and the same message asks for it
    assert detect_teachings("희건이 스팀 링크 https://steamcommunity.com/id/abc 보여줘", me, roster, names) == []   # someone else's link is no teaching


def test_talk_about_what_the_bot_did_is_no_request_even_while_the_chat_is_on_warframe():
    from bot.games.accounts import detect_query, detect_wf_stats
    roster, names, me = {"희건": 1}, {1: "이희건"}, (2, "김민호")
    t = '너 방금 스팀 프로필 조회할 때 캐릭터 이름을 "링크"로 입력했다는게 실화야? 아오 텅텅이 수준 어쩌지'
    assert detect_wf_stats(t, me, roster, names, chat_is_warframe=True) is None and detect_query(t, me, roster, names) is None
    assert detect_wf_stats("내 프로필 보여줘", me, roster, names, chat_is_warframe=True) is not None          # a plain ask while the chat is on Warframe still works
    assert detect_wf_stats("내 메이플 프로필 보여줘", me, roster, names, chat_is_warframe=True) is None         # but not when it names another game
    assert detect_query("내 스팀 플레이타임 보여줘", me, roster, names).game == "steam"


def test_a_request_word_is_never_saved_as_the_name():
    # real chat: "내 메이플 캐릭터 조회해줘" saved 조회해줘 and "내 메이플 캐릭터 정보 알려줘" saved 정보 as the nickname
    from bot.games.accounts import detect_teachings
    for text in ("내 메이플 캐릭터 조회해줘 ㅠㅠ", "내 메이플 캐릭터 정보 알려줘", "내 메이플 캐릭터 전적 보여줘", "내 메이플 캐릭터 조회해줘"):
        assert detect_teachings(text, ME, ROSTER, NAMES) == []
        assert detect_query(text, ME, ROSTER, NAMES) == Query([ME], "maple")


def test_the_nickname_said_after_the_request_is_taught_and_looked_up():
    from bot.games.accounts import detect_teachings
    text = "내 메이플 캐릭터 조회해줘 닉네임은 반마겸상안함 이야"
    assert detect_teachings(text, ME, ROSTER, NAMES) == [Teaching(2, "김민호", "maple", "반마겸상안함")]


def test_a_correction_in_a_maple_chat_teaches_the_new_name():
    from bot.games.accounts import detect_teachings
    text = "내 닉네임이 정보가 아니라 이 씨봉방새끼야 내 캐릭터는 반마겸상안함이야 다시."
    assert detect_teachings(text, ME, ROSTER, NAMES) == []                                # no game said, the chat unknown: nothing
    assert detect_teachings(text, ME, ROSTER, NAMES, "maple") == [Teaching(2, "김민호", "maple", "반마겸상안함")]


def test_calm_down_is_not_the_answer_to_a_nick_question():
    # real chat: a friend pinged about a lookup he never asked for said "진정" and it was saved as his MapleStory name
    from bot.games.accounts import parse_pending_answer
    for word in ("진정", "진정해", "안함", "아예안함"):
        assert parse_pending_answer(word, bare_ok=True) is None
    assert parse_pending_answer("오교곳", bare_ok=True) == "오교곳"
    assert parse_pending_answer("진정", bare_ok=False) is None


def test_a_denial_forgets_what_was_saved_wrongly(tmp_path):
    from bot.games.accounts import detect_denials
    store = GameAccounts(tmp_path / "a.json")
    store.learn(Teaching(2, "김민호", "maple", "정보"))
    store.learn(Teaching(1, "이종률", "maple", "진정"))
    known = store.accounts
    assert detect_denials("내 닉네임이 정보가 아니라 이 씨봉방새끼야", ME, ROSTER, NAMES, known) == [(2, "김민호", "maple", "정보")]
    assert detect_denials("종률이는 메이플을 아예안함", ME, ROSTER, NAMES, known) == [(1, "이종률", "maple", "진정")]
    assert detect_denials("아니야", ME, ROSTER, NAMES, known, (2, "maple", "정보", 0)) == [(2, "김민호", "maple", "정보")]
    assert detect_denials("아니야", ME, ROSTER, NAMES, known) == []                      # nothing was just learned: plain talk
    assert store.forget(2, "maple", "정보") == [("maple", "정보")] and store.accounts(2) == {}
    assert store.forget(2, "maple", "정보") == []
