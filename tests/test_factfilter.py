import json

from bot.factfilter import usable_fact
from bot.learning import FactStore


def test_dev_chatter_and_teasing_are_not_persona_facts():
    for bad in ("김민호는 윤수봇 프롬프트를 수정 중임", "김민호가 윤수봇 서버 메모리를 300MB에서 700MB로 늘려줌",
                "우윤수봇은 롤첩이며 이리를 존나 모른다고 김민호가 놀림", "봇이 클로드로 돌아감", "토큰 사용량이 많음"):
        assert not usable_fact(bad), bad
    for good in ("시렌은 이터널 리턴 실험체임", "김민호는 대구대 학생임", "종률이는 워프레임을 안 함", "우윤수는 오버워치에서 솔져만 함"):
        assert usable_fact(good), good
    assert not usable_fact("")


def test_the_store_ignores_old_junk_and_refuses_new_junk(tmp_path):
    path = tmp_path / "facts.json"
    path.write_text(json.dumps(["김민호는 대구대 학생임", "김민호는 윤수봇 프롬프트를 수정 중임"], ensure_ascii=False), encoding="utf-8")
    store = FactStore(path)
    assert store.facts == ["김민호는 대구대 학생임"]                 # already on file, but never shown in a prompt
    assert store.add("서버 메모리를 늘림") is False and store.add("시렌은 실험체임") is True
    assert FactStore(path).facts == ["김민호는 대구대 학생임", "시렌은 실험체임"]


def test_persona_data_does_not_load_them_either(tmp_path):
    import shutil
    from pathlib import Path
    from bot.persona import PersonaData
    src = Path("persona_data")
    if not (src / "examples.jsonl").exists():
        return
    for name in ("examples.jsonl", "emojis.json", "farewells.json", "short_replies.json", "style_guide.md", "gifs.jsonl", "holdout.jsonl", "people.json", "settings.json"):
        if (src / name).exists():
            shutil.copy(src / name, tmp_path / name)
    (tmp_path / "facts.json").write_text(json.dumps(["시렌은 실험체임", "윤수봇 프롬프트 수정함"], ensure_ascii=False), encoding="utf-8")
    assert PersonaData.load(tmp_path).facts == ["시렌은 실험체임"]


def test_friends_teasing_each_other_is_still_a_fact():
    assert usable_fact("경빈이는 병신같다고 놀림받음")
    assert usable_fact("종률이가 민호를 놀림")
