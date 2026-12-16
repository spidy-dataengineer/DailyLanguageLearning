import datetime as dt

from db import cards_db


def test_card_row_holds_everything_the_backup_page_has():
    item = {"expression": " spot me a few bucks ", "meaning_ko": "돈 좀 빌려줘", "example": "Can you spot me a few bucks?",
            "example_ko": "몇 달러만 빌려줄래?", "example2": "I'll spot you.", "example2_ko": "내가 내줄게.",
            "pronunciation": "/spɑt mi/", "usage_note": "친구끼리", "style": "slang", "level": "EN5",
            "source": "Instagram", "source_url": "https://www.instagram.com/p/x/"}
    row = cards_db.card_row(item, "en", [["a", "b"]] * 3, None, dt.date(2026, 11, 10))
    assert row == {
        "lang": "en", "expression": "spot me a few bucks", "meaning_ko": "돈 좀 빌려줘",
        "example": "Can you spot me a few bucks?", "example_ko": "몇 달러만 빌려줄래?",
        "example2": "I'll spot you.", "example2_ko": "내가 내줄게.", "pronunciation": "/spɑt mi/",
        "usage_note": "친구끼리", "style": "slang", "level": "EN5", "origin": "Instagram",
        "source_url": "https://www.instagram.com/p/x/", "audio_url": None, "added_on": "2026-11-10",
        "options": [["a", "b"]] * 3,
    }


def test_card_row_drops_a_style_the_app_does_not_know_and_fills_blanks():
    row = cards_db.card_row({"expression": "你好", "style": "made-up"}, "zh", None, "https://x/a.mp3", dt.date(2026, 11, 10))
    assert row["style"] == "" and row["example2"] == "" and row["origin"] == "" and row["options"] is None
    assert row["audio_url"] == "https://x/a.mp3"


def test_sends_the_key_only_when_this_machine_has_one(monkeypatch):
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    assert "apikey" not in cards_db._headers()  # the cloud environment adds it on the way out
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "local-key")
    assert cards_db._headers("return=minimal") == {
        "Content-Type": "application/json", "apikey": "local-key", "Prefer": "return=minimal"}


def test_starred_words_are_the_untaught_ones_most_learners_first():
    stars = [
        {"expression": "do a 360", "meaning_ko": "한 바퀴 돌다", "card_id": "c1"},
        {"expression": "make a splash", "meaning_ko": "큰 화제를 일으키다", "card_id": "c2"},
        {"expression": " Make a splash", "meaning_ko": "큰 화제를 일으키다", "card_id": "c3"},
        {"expression": "pay my bills", "meaning_ko": "공과금을 내다", "card_id": "c1"},  # a card teaches it
        {"expression": "Take a stand.", "meaning_ko": "입장을 밝히다", "card_id": "c1"},  # nearly a saved card
    ]
    words = cards_db.starred_words(stars, ["Pay my bills", "take a stand"], {"c1": "EN3", "c2": "EN2"})
    assert words == [
        {"expression": "make a splash", "meaning_ko": "큰 화제를 일으키다", "learners": 2, "level": "EN2"},
        {"expression": "do a 360", "meaning_ko": "한 바퀴 돌다", "learners": 1, "level": "EN3"},
    ]
    assert len(cards_db.starred_words(stars, [], {}, n=1)) == 1


class _Answer:
    def raise_for_status(self):
        pass


def test_moves_a_star_to_the_card_that_now_teaches_the_word(monkeypatch):
    tables = {
        "option_stars": [{"player_id": "p1", "expression": "Make a splash"}, {"player_id": "p2", "expression": "do a 360"}],
        "cards": [{"id": "c9", "expression": "make a splash"}],
    }
    monkeypatch.setattr(cards_db, "_get_all", lambda table, params: tables[table])
    calls = []
    monkeypatch.setattr(cards_db.requests, "post", lambda url, **kw: calls.append(("post", url, kw)) or _Answer())
    monkeypatch.setattr(cards_db.requests, "delete", lambda url, **kw: calls.append(("delete", url, kw)) or _Answer())
    assert cards_db.move_stars("en") == 1
    (post, star_url, star), (delete, gone_url, gone) = calls
    assert (post, delete) == ("post", "delete")
    assert star_url.endswith("/card_stars") and star["json"] == {"player_id": "p1", "card_id": "c9"}
    assert "ignore-duplicates" in star["headers"]["Prefer"]
    assert gone_url.endswith("/option_stars")
    assert gone["params"] == {"player_id": "eq.p1", "lang": "eq.en", "expression": "eq.Make a splash"}


def test_moving_stars_reads_no_cards_when_nobody_starred_a_word(monkeypatch):
    read = []
    monkeypatch.setattr(cards_db, "_get_all", lambda table, params: read.append(table) or [])
    assert cards_db.move_stars("zh") == 0 and read == ["option_stars"]
