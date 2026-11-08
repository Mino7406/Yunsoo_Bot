import json
from pathlib import Path

from bot.people import People


def write(tmp_path: Path) -> Path:
    p = tmp_path / "people.json"
    p.write_text(json.dumps([
        {"discord_id": 1, "name": "우윤수", "note": "본체", "target": True, "traits": "무뚝뚝"},
        {"discord_id": 2, "name": "최욱진", "note": "미친련", "target": False, "traits": "욕 많음"},
    ], ensure_ascii=False), encoding="utf-8")
    return p


def test_name_for_known_and_unknown(tmp_path):
    people = People.load(write(tmp_path))
    assert people.name_for(2, "wook_jin2") == "최욱진"
    assert people.name_for(99, "누군가") == "누군가"


def test_roster_text_lists_everyone_with_traits(tmp_path):
    text = People.load(write(tmp_path)).roster_text()
    assert "최욱진" in text and "욕 많음" in text and "미친련" in text
    assert "우윤수" in text and "본체" in text


def test_missing_file_is_empty(tmp_path):
    people = People.load(tmp_path / "nope.json")
    assert people.name_for(2, "x") == "x" and people.roster_text() == ""
