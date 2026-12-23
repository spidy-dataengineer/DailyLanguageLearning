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


def test_starred_words_split_into_new_ones_and_ones_a_card_has_most_learners_first():
    stars = [
        {"expression": "do a 360", "meaning_ko": "한 바퀴 돌다", "card_id": "c1"},
        {"expression": "make a splash", "meaning_ko": "큰 화제를 일으키다", "card_id": "c2"},
        {"expression": " Make a splash", "meaning_ko": "큰 화제를 일으키다", "card_id": "c3"},
        {"expression": "pick up", "meaning_ko": "태우러 가다", "card_id": "c1"},  # a card has it: compare the senses
        {"expression": "pay my bills", "meaning_ko": "공과금을 내다", "card_id": "c1"},  # judged already
        {"expression": "Take a stand.", "meaning_ko": "입장을 밝히다", "card_id": "c1"},  # nearly a saved card
    ]
    pick_up = {"id": "c5", "expression": "pick up", "meaning_ko": "(신호나 소리를) 감지하다", "pronunciation": ""}
    words = cards_db.starred_words(stars, ["pick up", "Pay my bills", "take a stand"], {"c1": "EN3", "c2": "EN2"},
                                   {"pay my bills"}, {"pick up": pick_up, "pay my bills": {"id": "c6"}})
    assert words == {
        "new": [{"expression": "make a splash", "meaning_ko": "큰 화제를 일으키다", "learners": 2, "level": "EN2"},
                {"expression": "do a 360", "meaning_ko": "한 바퀴 돌다", "learners": 1, "level": "EN3"}],
        "taught": [{"expression": "pick up", "meaning_ko": "태우러 가다", "learners": 1, "level": "EN3", "card": pick_up}],
    }
    assert [len(v) for v in cards_db.starred_words(stars, [], {}, set(), {}, n=1).values()] == [1, 0]


def test_a_star_judgment_stands_only_until_its_card_changes(monkeypatch):
    tables = {
        "card_reviews": [
            {"card_id": "c9", "rule": "star-link:make a splash", "verdict": "pass", "reviewed_at": "2026-12-17T00:00:00Z"},
            {"card_id": "c5", "rule": "star-link:pick up", "verdict": "fail", "reviewed_at": "2026-12-17T00:00:00Z"},
            {"card_id": "c7", "rule": "star-link:hit the road", "verdict": "pass", "reviewed_at": "2026-12-17T00:00:00Z"},
        ],
        "cards": [{"id": "c5", "updated_at": "2026-12-16T00:00:00Z"}, {"id": "c7", "updated_at": "2026-12-18T00:00:00Z"},
                  {"id": "c9", "updated_at": "2026-12-16T00:00:00Z"}],
    }
    seen = []
    monkeypatch.setattr(cards_db, "_get_all", lambda table, params: seen.append(params) or tables[table])
    assert cards_db._star_judgments("en") == {"make a splash": {"card_id": "c9", "verdict": "pass"},
                                              "pick up": {"card_id": "c5", "verdict": "fail"}}
    assert seen[0]["run"] == "like.star-link-en-*"


class _Answer:
    def raise_for_status(self):
        pass


def test_judging_stars_records_a_review_per_word(monkeypatch):
    calls = []
    monkeypatch.setattr(cards_db.requests, "post", lambda url, **kw: calls.append((url, kw)) or _Answer())
    cards_db.judge_stars("en", [{"card_id": "c9", "expression": " Make a splash", "same": True},
                                {"card_id": "c5", "expression": "pick up", "same": False, "reason": "다른 뜻"}],
                         dt.date(2026, 12, 17))
    (url, kw), = calls
    assert url.endswith("/card_reviews")
    assert kw["json"] == [
        {"card_id": "c9", "rule": "star-link:make a splash", "verdict": "pass", "reason": "", "run": "star-link-en-2026-12-17"},
        {"card_id": "c5", "rule": "star-link:pick up", "verdict": "fail", "reason": "다른 뜻", "run": "star-link-en-2026-12-17"},
    ]
    cards_db.judge_stars("en", [], dt.date(2026, 12, 17))
    assert len(calls) == 1


def test_moves_a_star_only_to_a_card_judged_to_teach_that_sense(monkeypatch):
    tables = {
        "option_stars": [{"player_id": "p1", "expression": "Make a splash"}, {"player_id": "p2", "expression": "do a 360"},
                         {"player_id": "p3", "expression": "pick up"}],
    }
    monkeypatch.setattr(cards_db, "_get_all", lambda table, params: tables[table])
    monkeypatch.setattr(cards_db, "_star_judgments", lambda lang: {"make a splash": {"card_id": "c9", "verdict": "pass"},
                                                                   "pick up": {"card_id": "c5", "verdict": "fail"}})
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


def test_cards_full_reads_the_korean_blank_form_the_card_check_needs(monkeypatch):
    # fix-cards checks the changed card with check_card, which refuses a Korean card whose example_form is missing
    # (12-21: every Korean fix was refused as "example_form (없음)").
    seen = []
    monkeypatch.setattr(cards_db, "_get_all", lambda table, params: seen.append(params) or [])
    cards_db.cards_full(["c1"])
    assert "example_form" in seen[0]["select"].split(",")


def test_a_card_taken_out_still_counts_as_saved_but_not_for_its_level(monkeypatch):
    asked = {}

    def rows(table, params):
        asked.update(params)
        return [{"expression": "-는구먼", "level": "KO3", "origin": "krdict", "source_url": None, "archived_at": None},
                {"expression": "-는구만", "level": "KO3", "origin": "krdict", "source_url": "u", "archived_at": "2026-12-23"}]

    monkeypatch.setattr(cards_db, "_get_all", rows)
    live, out = cards_db.saved_rows("ko")
    assert "archived_at" not in asked
    assert live == {"expression": "-는구먼", "level": "KO3", "source": "krdict", "source_url": None}
    assert out == {"expression": "-는구만", "level": "", "source": "", "source_url": "u"}
