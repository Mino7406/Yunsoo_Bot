import json
from datetime import date

import pytest

from bot.er.news import NewsError, OfficialNews
from bot.er.patchnote import PatchNotes, PatchRequest, PatchWatcher, detect_patch_request, patch_day

TODAY = date(2026, 11, 9)


def ask(text, context=False):
    return detect_patch_request(text, context_game=context, today=TODAY)


# --- understanding the request -------------------------------------------------

def test_needs_the_game_and_the_patch_word():
    assert ask("이리 패치노트 보여줘") == PatchRequest()
    assert ask("이터널 리턴 패치노트 읽어줘") == PatchRequest()
    assert ask("패치노트 보여줘") is None                  # no game
    assert ask("이리 전적 보여줘") is None                  # no patch word
    assert ask("패치노트 보여줘", context=True) == PatchRequest()  # a game chat needs no game name
    assert ask("워프레임 패치노트 보여줘", context=True) is None  # another game is named: not ours
    assert ask("옵치 패치노트 뭐임") is None


@pytest.mark.parametrize("text,expected", [
    ("이리 10월 15일 패치노트", date(2026, 10, 15)),
    ("이리 패치노트 10월15일꺼", date(2026, 10, 15)),
    ("이리 2026.09.03 패치노트", date(2026, 9, 3)),
    ("이리 패치노트 10/29", date(2026, 10, 29)),
    ("이리 패치노트 어제꺼", date(2026, 11, 8)),
    ("이리 12월 3일 패치노트", date(2025, 12, 3)),  # December is far ahead of today: last year's
])
def test_dates(text, expected):
    assert ask(text).day == expected


def test_versions_months_and_previous():
    assert ask("이리 12.6 패치노트").dot == (12, 6)
    assert ask("이리 9월 패치노트").month == 9
    assert ask("이리 지난 패치노트").previous
    assert ask("이리 12.5 핫픽스 패치노트").hotfix
    assert ask("이리 패치노트").day is None


# --- finding the right note ----------------------------------------------------

POSTS = [  # newest first, like the site: (id, title, created)
    (3924, "2026.10.29 - 12.7 패치노트", "2026-10-28T08:00:00Z"),
    (3898, "2026.10.15 - 12.6 패치노트", "2026-10-14T08:00:00Z"),
    (3882, "12.5b 핫픽스", "2026-10-06T08:20:00Z"),
    (3867, "2026.10.01 - 12.5 패치노트", "2026-09-30T08:00:00Z"),
    (3838, "2026.09.17 - 12.4 패치노트", "2026-09-16T08:00:00Z"),
    (3813, "2026.09.03 - 12.3 패치노트", "2026-09-02T08:00:00Z"),
]


def make_notes(posts=POSTS, per_page=3):
    pages = [posts[i:i + per_page] for i in range(0, len(posts), per_page)]
    calls = {"list": 0, "article": 0}

    def get(path):
        if path.startswith("/api/v1/posts/news"):
            calls["list"] += 1
            n = int(path.split("page=")[1].split("&")[0])
            chunk = pages[n - 1] if n <= len(pages) else []
            return json.dumps({"articles": [{"id": i, "created_at": c, "url": f"https://site/{i}",
                                             "i18ns": {"ko_KR": {"title": t, "summary": "", "is_hidden": False}}} for i, t, c in chunk]})
        calls["article"] += 1
        pid = int(path.split("/posts/news/")[1].split("?")[0])
        return f'<div class="er-article-detail__content"><p>본문 {pid}</p></div>'

    return PatchNotes(OfficialNews(get)), calls


def test_latest_is_the_newest_regular_note_not_a_hotfix():
    notes, calls = make_notes()
    r = notes.lookup(PatchRequest(), TODAY)
    assert r.post.id == 3924 and r.exact
    assert r.messages == ["**2026.10.29 - 12.7 패치노트**\nhttps://site/3924"]   # the title and the link, no text
    assert calls["article"] == 0                      # the article is never even fetched


def test_previous_and_hotfix_flag():
    notes, _ = make_notes()
    assert notes.lookup(PatchRequest(previous=True), TODAY).post.id == 3898
    assert notes.lookup(PatchRequest(hotfix=True), TODAY).post.id == 3924
    assert notes.lookup(PatchRequest(day=date(2026, 10, 6), hotfix=True), TODAY).post.id == 3882


def test_exact_date_and_nearest_date():
    notes, _ = make_notes()
    exact = notes.lookup(PatchRequest(day=date(2026, 10, 15)), TODAY)
    assert (exact.post.id, exact.exact) == (3898, True)
    near = notes.lookup(PatchRequest(day=date(2026, 10, 12)), TODAY)  # 3 days from 10/15, 11 from 10/1
    assert (near.post.id, near.exact) == (3898, False)
    assert notes.lookup(PatchRequest(day=date(2026, 9, 8)), TODAY).post.id == 3813  # 5 days from 9/3, 9 from 9/17


def test_walks_back_through_pages_only_as_needed():
    notes, calls = make_notes()
    notes.lookup(PatchRequest(), TODAY)
    assert calls["list"] == 1                         # the newest needs just the first page
    notes.lookup(PatchRequest(day=date(2026, 9, 3)), TODAY)
    assert calls["list"] == 3                         # page 1 came from the cache; pages 2 and 3 (the empty end) were fetched


def test_version_and_month():
    notes, _ = make_notes()
    assert notes.lookup(PatchRequest(dot=(12, 4)), TODAY).post.id == 3838
    assert notes.lookup(PatchRequest(dot=(10, 15)), TODAY).post.id == 3898      # not a version: October 15th
    assert notes.lookup(PatchRequest(month=9), TODAY).post.id == 3838           # the newest September note
    with pytest.raises(NewsError):
        notes.lookup(PatchRequest(month=3), TODAY)


def test_patch_day_prefers_the_title_date():
    notes, _ = make_notes()
    assert patch_day(notes._page(1)[0]) == date(2026, 10, 29)  # posted on the 28th, live on the 29th
    assert patch_day(notes._page(1)[0]).isoformat() == "2026-10-29"


def test_new_patch_note_is_announced_once_and_a_restart_stays_quiet(tmp_path):
    state = tmp_path / "patchwatch.json"
    notes, _ = make_notes()
    watch = PatchWatcher(notes._news, state)
    assert watch.check() == []                     # first round: what is listed is only remembered
    assert watch.check() == []
    newer = [(3950, "2026.11.12 - 13.0 패치노트", "2026-11-11T08:00:00Z")] + POSTS
    notes2, _ = make_notes(newer)
    watch._news = notes2._news                     # the board now lists a new post
    (post,) = watch.check()
    assert post.id == 3950
    assert [p.id for p in watch.check()] == [3950]  # posting failed (not confirmed): offered again
    watch.confirm(post)
    assert watch.check() == []
    restarted = PatchWatcher(notes2._news, state)  # a restart does not repeat it
    assert restarted.check() == []
