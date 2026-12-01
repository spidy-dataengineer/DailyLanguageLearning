"""Tests for filling the levels with the fewest cards first (2026-11-30 "얼추 비슷하게")."""
from content import dedup, prepare_sources, sources

LISTS = {1: ["一"], 2: ["三"], 3: ["四"], 4: ["五", "六", "七"], 5: ["八"], 6: ["九"], 7: ["十", "百", "千"]}
SAVED = {"HSK1": ["一"], "HSK3": ["三", "四"], "HSK4": ["甲"], "HSK5": ["乙", "丙", "丁"], "HSK6": ["戊", "己"]}


def _rows(by_level):
    return [{"expression": e, "level": level} for level, exprs in by_level.items() for e in exprs]


def _lists(monkeypatch, lists):
    monkeypatch.setattr(sources, "hsk_level_words",
                        lambda num: [{"simplified": w, "readings": []} for w in lists.get(num, [])])


def test_chinese_comes_from_the_three_levels_with_fewest_cards_that_still_have_words(monkeypatch):
    _lists(monkeypatch, LISTS)
    # Fewest first: HSK2 (0, its word 三 is saved under HSK3) and HSK1 / HSK3 are used up; HSK5 has the most cards.
    quota, words = dedup.hsk_candidates(_rows(SAVED), total=4)
    assert quota == {"HSK7-9": 2, "HSK4": 1, "HSK6": 1}
    assert [(w["simplified"], w["level"]) for w in words] == [
        ("十", "HSK7-9"), ("百", "HSK7-9"), ("千", "HSK7-9"), ("五", "HSK4"), ("六", "HSK4"), ("九", "HSK6")]


def test_one_level_left_takes_the_whole_day_and_twice_its_share_of_words(monkeypatch):
    _lists(monkeypatch, {7: ["甲", "乙", "丙", "丁", "戊", "己"]})
    quota, words = dedup.hsk_candidates([], total=2)
    assert quota == {"HSK7-9": 2}
    assert [w["simplified"] for w in words] == ["甲", "乙", "丙", "丁"]


def test_the_one_off_fill_leaves_out_levels_that_reached_its_target(monkeypatch):
    _lists(monkeypatch, LISTS)
    quota, words = dedup.hsk_candidates(_rows(SAVED), total=4, below=2)  # only HSK2 (used up), HSK7-9, HSK1, HSK4 < 2
    assert quota == {"HSK7-9": 2, "HSK4": 2}
    assert dedup.hsk_candidates(_rows(SAVED), total=4, below=1) == ({"HSK7-9": 4}, [
        {"simplified": w, "readings": [], "level": "HSK7-9"} for w in ["十", "百", "千"]])
    assert dedup.hsk_candidates(_rows(SAVED), total=4, below=0) == ({}, [])


def test_no_lists_fetched_gives_nothing(monkeypatch):
    _lists(monkeypatch, {})
    assert dedup.hsk_candidates(_rows(SAVED), total=30) == ({}, [])


def _en(counts):
    return _rows({level: [f"{level}-{i}" for i in range(n)] for level, n in counts.items()})


def test_english_ielts_slots_go_to_en6_en7_by_how_far_they_trail():
    counts = {"EN1": 10, "EN2": 20, "EN3": 20, "EN4": 20, "EN5": 15, "EN6": 6, "EN7": 2}
    assert dedup.english_fill(_en(counts)) == ({"EN6": 3, "EN7": 7}, 3)  # trail the smallest (EN1 10) by 4 and 8


def test_a_level_that_caught_up_stops_taking_slots():
    counts = {"EN1": 10, "EN2": 20, "EN3": 20, "EN4": 20, "EN5": 15, "EN6": 10, "EN7": 2}
    assert dedup.english_fill(_en(counts)) == ({"EN7": 10}, 3)
    counts = {"EN1": 12, "EN2": 20, "EN3": 20, "EN4": 20, "EN5": 10, "EN6": 10, "EN7": 11}
    assert dedup.english_fill(_en(counts)) == ({}, 0)  # EN1 is no longer the smallest either


def test_the_one_off_english_fill_splits_its_cards_up_to_the_target():
    counts = {"EN1": 10, "EN2": 20, "EN3": 20, "EN4": 20, "EN5": 15, "EN6": 6, "EN7": 2}
    assert dedup.cefr_split(_en(counts), 30, 14) == {"EN6": 12, "EN7": 18}  # trail 14 by 8 and 12
    assert dedup.cefr_split(_en(counts), 30, 6) == {"EN7": 30}
    assert dedup.cefr_split(_en(counts), 30, 2) == {}


def test_fill_prints_the_quota_and_words_for_it(monkeypatch, capsys):
    import json
    from notion import notion_io
    counts = {"EN1": 10, "EN2": 20, "EN3": 20, "EN4": 20, "EN5": 15, "EN6": 6, "EN7": 2}
    monkeypatch.setattr(notion_io.cards_db, "saved_rows", lambda lang: _en(counts))
    monkeypatch.setattr(dedup, "wordlist_candidates", lambda rows, name, n: [{"word": f"{name}-{i}"} for i in range(n)])
    notion_io.fill("en", 3, 6)
    out = json.loads(capsys.readouterr().out)
    assert out["quota"] == {"EN7": 3}
    assert out["candidates"] == {"EN7": [{"word": f"C2-{i}"} for i in range(6)]}
    assert out["level_counts"]["EN7"] == 2


def test_octanove_rows_keep_each_word_once_with_its_spellings(tmp_path):
    path = tmp_path / "octanove.csv"
    path.write_text("headword,pos,CEFR,notes\nharbor/harbour,verb,C1,\nharbor/harbour,noun,C1,\n"
                    "turn to ,verb,C2,\nLucid,adjective,C2,\n", encoding="utf-8")
    assert list(prepare_sources.octanove_rows(path)) == [
        ("C1", "harbor", ["harbor", "harbour"]), ("C2", "turn to", ["turn to"]), ("C2", "lucid", ["lucid"])]
