

def test_ordinary_words_containing_jeonjeok_do_not_look_like_a_stats_request():
    from bot import featureoff
    for text in ("윤수봇 새벽의 사전적 정의 찾아줘", "전적으로 동의함 알려줘"):
        assert not featureoff._ASK_STATS.search(text)
    assert featureoff._ASK_STATS.search("내 전적 보여줘")
