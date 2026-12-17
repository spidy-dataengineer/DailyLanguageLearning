"""Korean cards for the foreign-learner courses (2026-12-17): levels, the day's candidates, and the checks write makes."""
import datetime as dt

from content import dedup, sources
from content.card_check import check_card
from content.prepare_sources import ko_level
from db import cards_db
from notion import notion_io

COLUMNS = ("word", "homonym", "kind", "pos", "grade", "level", "origin", "pron", "senses", "ko_def", "en", "zh",
           "sentence_ex", "dialog_ex", "rank2003")


def _entry(word, kind="word", level="", rank="", dialog=""):
    return {**{c: "" for c in COLUMNS}, "word": word, "kind": kind, "level": level, "rank2003": rank, "dialog_ex": dialog}


def test_levels_follow_the_dictionary_grade_and_the_2003_list():
    assert [ko_level("word", "초급", "A"), ko_level("word", "초급", "B"), ko_level("word", "초급", "")] == ["KO1", "KO2", "KO2"]
    assert [ko_level("word", "중급", "C"), ko_level("word", "중급", ""), ko_level("word", "고급", "B"),
            ko_level("word", "고급", "")] == ["KO3", "KO4", "KO5", "KO6"]
    assert ko_level("word", "없음", "") == ""
    assert ko_level("idiom", "초급", "A") == ""


def test_words_come_from_the_two_emptiest_levels_most_frequent_first(monkeypatch):
    entries = [_entry("가다", level="KO1", rank="25"), _entry("가게", level="KO1", rank="1195"),
               _entry("가방", level="KO1", rank="1530"), _entry("감기", level="KO2", rank="900"),
               _entry("휴대폰", level="KO2"), _entry("해결", level="KO3", rank="40"), _entry("속도", level="KO4", rank="1"),
               _entry("-거든요", kind="grammar", dialog="가: 왜? 나: 약속이 있거든요."), _entry("-는데요", kind="grammar")]
    monkeypatch.setattr(sources, "krdict_entries", lambda: entries)
    saved = [{"expression": "가다", "level": "KO1"}, {"expression": "속도", "level": "KO4"},
             {"expression": "해결", "level": "KO3"}, {"expression": "-는데요", "level": "KO2"}]
    quota, candidates = dedup.ko_candidates(saved, seed=1)
    # KO2 has 1 card, KO1 / KO3 / KO4 have 1 each: ties go to the lower level, so KO1 then KO2.
    assert quota == {"KO1": 5, "KO2": 5}
    assert [w["word"] for w in candidates["word"]] == ["가게", "가방", "감기", "휴대폰"]
    assert [g["word"] for g in candidates["grammar"]] == ["-거든요"]
    assert candidates["idiom"] == [] and candidates["proverb"] == []


KO = {"expression": "올라가다", "level": "KO1", "usage_note": "낮은 데서 높은 데로 갈 때",
      "example": "계단으로 3층까지 올라가요.", "example_form": "올라가요"}


def test_a_korean_example_counts_words_and_must_hold_the_form_it_uses():
    assert check_card(KO, "ko") is None
    assert check_card({**KO, "example": "올라가요."}, "ko") == "올라가다: 예문이 1어절 (3~30어절 밖)"
    assert "example_form (올라가다) 이 예문에 그대로 없음" in check_card({**KO, "example_form": "올라가다"}, "ko")
    assert "example_form (없음)" in check_card({**KO, "example_form": ""}, "ko")
    assert check_card({"expression": "fair enough", "usage_note": "씀", "example": "Fair enough, let's go."}, "en") is None


OPTIONS = [["내려가다", "높은 데서 낮은 데로 가다"], ["들어가다", "밖에서 안으로 가다"], ["돌아가다", "원래 있던 데로 가다"]]
EXPLAIN = {"meaning": "go up", "example": "I go up to the third floor by the stairs.", "example2": "",
           "usage_note": "Polite present: 올라가요.", "options": ["go down", "go in", "go back"]}


def test_a_korean_card_needs_its_options_and_both_explanations():
    item = {**KO, "options": OPTIONS, "explanations": {"en": EXPLAIN, "zh": {**EXPLAIN, "meaning": "上去"}}}
    assert notion_io.ko_problem(item, OPTIONS) is None
    assert "오답 없음" in notion_io.ko_problem(item, None)
    assert notion_io.ko_problem({**item, "explanations": {"en": EXPLAIN}}, OPTIONS) == "올라가다: zh 설명 없음"
    short = {"en": {**EXPLAIN, "options": ["go down"]}, "zh": EXPLAIN}
    assert notion_io.ko_problem({**item, "explanations": short}, OPTIONS).startswith("en 설명 올라가다: options")


def test_a_korean_row_keeps_its_kind_and_form_and_other_rows_have_no_form_column():
    today = dt.date(2026, 12, 17)
    row = cards_db.card_row({**KO, "style": "word"}, "ko", OPTIONS, None, today)
    assert row["lang"] == "ko" and row["style"] == "word" and row["example_form"] == "올라가요"
    assert cards_db.card_row({**KO, "style": "business"}, "ko", OPTIONS, None, today)["style"] == ""
    en = cards_db.card_row({"expression": "fair enough", "style": "word"}, "en", None, None, today)
    assert "example_form" not in en and en["style"] == ""


def test_the_bulk_fill_takes_one_kind_and_level_at_a_time(monkeypatch):
    entries = [_entry("가방", level="KO1", rank="1530"), _entry("가다", level="KO1", rank="25"),
               _entry("감기", level="KO2", rank="900"), _entry("가늠을 보다", kind="idiom"),
               _entry("발을 끊다", kind="idiom", dialog="가: 요즘 안 와? 나: 발을 끊었어.")]
    monkeypatch.setattr(sources, "krdict_entries", lambda: entries)
    saved = [{"expression": "가다", "level": "KO1"}]
    assert [e["word"] for e in dedup.ko_pool(saved, "word", 5, "KO1")] == ["가방"]
    assert [e["word"] for e in dedup.ko_pool([], "word", 5, "KO1")] == ["가다", "가방"]
    assert [e["word"] for e in dedup.ko_pool([], "idiom", 1)] == ["발을 끊다"]
    assert [e["word"] for e in dedup.ko_pool([], "word", 5, "KO1", skip={"가다"})] == ["가방"]
