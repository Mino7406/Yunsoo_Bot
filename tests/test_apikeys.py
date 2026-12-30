"""The API keys typed into /설정: asked about first, then kept in .env and used at once. (Every key in here is made up.)"""
import dataclasses
import io
import logging
import stat
import urllib.error
from types import SimpleNamespace

import pytest

from bot import apikeys
from bot.er.news import NewsError
from config import load_config

RIOT, NEXON, STEAM, HENRIK = (apikeys.find(f"{who}_api_key") for who in ("riot", "nexon", "steam", "henrik"))
NEW = "RGAPI-new-0000-1111"


def service(status: int = 200, asked: list | None = None, body: str = ""):
    """What http_text does with a service that answers this (0: it does not answer)."""
    def get(url, headers=None):
        if asked is not None:
            asked.append((url, headers or {}))
        if status == 200:
            return "{}"
        cause = urllib.error.HTTPError(url, status, "no", {}, io.BytesIO(body.encode())) if status else TimeoutError("timed out")
        raise NewsError(f"{url}: {cause}") from cause
    return get


def a_bot(folder, monkeypatch, env="DISCORD_TOKEN=d\n# 롤\nRIOT_API_KEY=RGAPI-old-0000\nSTEAM_API_KEY=\n"):
    monkeypatch.chdir(folder)
    (folder / ".env").write_text(env, encoding="utf-8")
    return SimpleNamespace(cfg=dataclasses.replace(load_config({}), riot_api_key="RGAPI-old-0000"))


@pytest.mark.parametrize("status, state", [(200, "ok"), (401, "denied"), (403, "denied"), (429, "rate"), (500, "unavailable"), (0, "unavailable")])
def test_what_a_service_answers_says_whether_the_key_works(status, state):
    assert [apikeys.check(key, NEW, service(status)) for key in apikeys.KEYS] == [state] * 4


def test_nexon_says_400_to_a_wrong_key_and_while_the_game_is_down():
    said = {code: apikeys.check(NEXON, NEW, service(400, body='{"error":{"name":"%s"}}' % code)) for code in ("OPENAPI00005", "OPENAPI00010", "")}
    assert said == {"OPENAPI00005": "denied", "OPENAPI00010": "unavailable", "": "unavailable"}


def test_every_key_goes_where_its_service_wants_it():
    asked = []
    for key in (RIOT, NEXON, HENRIK, STEAM):
        apikeys.check(key, NEW, service(asked=asked))
    assert [headers for _, headers in asked] == [{"X-Riot-Token": NEW}, {"x-nxopen-api-key": NEW}, {"Authorization": NEW}, {}]
    assert [NEW in url for url, _ in asked] == [False, False, False, True]


def test_a_key_that_works_is_kept_for_the_next_start_and_used_at_once(tmp_path, monkeypatch):
    bot = a_bot(tmp_path, monkeypatch)
    (tmp_path / ".env").chmod(0o600)
    assert apikeys.put(bot, RIOT, f"  {NEW}\n", service()) == "ok"
    assert bot.cfg.riot_api_key == NEW
    assert (tmp_path / ".env").read_text(encoding="utf-8") == f"DISCORD_TOKEN=d\n# 롤\nRIOT_API_KEY={NEW}\nSTEAM_API_KEY=\n"
    assert stat.S_IMODE((tmp_path / ".env").stat().st_mode) == 0o600
    assert apikeys.put(bot, HENRIK, "HDEV-new-0000", service()) == "ok"             # it had no line yet
    monkeypatch.setattr("os.environ", {})
    after = load_config()
    assert (after.discord_token, after.riot_api_key, after.henrik_api_key) == ("d", NEW, "HDEV-new-0000")


@pytest.mark.parametrize("typed, status, state", [(NEW, 403, "denied"), (NEW, 429, "rate"), (NEW, 0, "unavailable")])
def test_a_key_that_is_not_taken_changes_nothing(tmp_path, monkeypatch, typed, status, state):
    bot = a_bot(tmp_path, monkeypatch)
    before = (tmp_path / ".env").read_bytes()
    assert apikeys.put(bot, RIOT, typed, service(status)) == state
    assert bot.cfg.riot_api_key == "RGAPI-old-0000" and (tmp_path / ".env").read_bytes() == before


@pytest.mark.parametrize("typed", ["", "   ", "abc", "RGAPI-new\nDISCORD_TOKEN=x", "RGAPI-new DISCORD_TOKEN=x", "RGAPI-'new'-0000", "RGAPI-${HOME}-00", "키를 넣어줘 제발요", "x" * 400])
def test_what_is_no_key_is_not_even_asked_about(tmp_path, monkeypatch, typed):
    bot, asked = a_bot(tmp_path, monkeypatch), []
    before = (tmp_path / ".env").read_bytes()
    assert apikeys.put(bot, RIOT, typed, service(asked=asked)) == "malformed"
    assert not asked and bot.cfg.riot_api_key == "RGAPI-old-0000" and (tmp_path / ".env").read_bytes() == before


def test_a_file_that_cannot_be_written_is_told_and_the_old_key_stays(tmp_path, monkeypatch):
    bot = a_bot(tmp_path, monkeypatch)

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(apikeys, "set_key", full)
    assert apikeys.put(bot, RIOT, NEW, service()) == "unsaved" and bot.cfg.riot_api_key == "RGAPI-old-0000"


@pytest.mark.parametrize("status", [200, 403, 0])
def test_no_key_gets_into_the_log(tmp_path, monkeypatch, caplog, status):
    caplog.set_level(logging.DEBUG)
    bot = a_bot(tmp_path, monkeypatch)
    for key in apikeys.KEYS:                                                            # (Steam wants it in the address, and that is in its errors)
        apikeys.put(bot, key, NEW, service(status))
    assert NEW not in caplog.text and caplog.text.count("api key") == 4
