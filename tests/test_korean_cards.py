"""Korean cards for the foreign-learner courses (2026-12-17): levels, the day's candidates, and the checks write makes."""
import datetime as dt

import pytest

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


OFFICIAL = sources.ko_official


@pytest.fixture(autouse=True)
def official(monkeypatch):
    """The official list holds the test's own words at the levels their entries carry, in the order given."""
    monkeypatch.setattr(sources, "ko_official",
                        lambda: {e["word"]: e["level"] for e in sources.krdict_entries() if e["kind"] == "word"})


def test_words_come_from_the_two_emptiest_levels_most_used_first(monkeypatch):
    entries = [_entry("가다", level="KO1"), _entry("가게", level="KO1"), _entry("가방", level="KO1"),
               _entry("감기", level="KO2"), _entry("휴대폰", level="KO2"), _entry("속도", level="KO6"),
               _entry("-거든요", kind="grammar", dialog="가: 왜? 나: 약속이 있거든요."), _entry("-는데요", kind="grammar")]
    monkeypatch.setattr(sources, "krdict_entries", lambda: entries)
    monkeypatch.setattr(sources, "ko_official", lambda: {"속도": "KO6", "가방": "KO1", "가다": "KO1", "가게": "KO1",
                                                         "휴대폰": "KO2", "감기": "KO2"})
    saved = [{"expression": "가다", "level": "KO1"}, {"expression": "-는데요", "level": "KO2"},
             {"expression": "물살", "level": "KO6"}, {"expression": "맥", "level": "KO6"}]
    kinds, quota, candidates = dedup.ko_candidates(saved, seed=1)
    # KO3–KO5 have no cards but no entries either; KO1 and KO2 have one card each, KO6 two.
    assert quota == {"KO1": 7, "KO2": 7}
    assert [w["word"] for w in candidates["word"]] == ["가방", "가게", "휴대폰", "감기"]
    assert [g["word"] for g in candidates["grammar"]] == ["-거든요"]
    assert candidates["idiom"] == [] and candidates["proverb"] == []
    # Idioms and proverbs ran out: their 4 slots go to words.
    assert kinds == {"word": 14, "grammar": 3, "conversation": 3, "idiom": 0, "proverb": 0}


def test_a_word_takes_the_official_level_and_words_off_the_list_stay_out(monkeypatch):
    monkeypatch.setattr(sources, "krdict_entries", lambda: [_entry("엄청", level="KO6"), _entry("나무배", level="KO6")])
    monkeypatch.setattr(sources, "ko_official", lambda: {"엄청": "KO3"})
    kinds, quota, candidates = dedup.ko_candidates([], seed=1)
    assert quota == {"KO3": 17} and kinds["word"] == 17
    assert [(w["word"], w["level"]) for w in candidates["word"]] == [("엄청", "KO3")]
    assert [w["word"] for w in dedup.ko_pool([], "word", 5, "KO3")] == ["엄청"]


def test_no_words_left(monkeypatch):
    monkeypatch.setattr(sources, "krdict_entries", lambda: [])
    kinds, quota, candidates = dedup.ko_candidates([], seed=1)
    assert quota == {} and candidates["word"] == []


def test_the_official_list_file():
    words = OFFICIAL()
    assert len(words) > 9000 and set(words.values()) == {"KO1", "KO2", "KO3", "KO4", "KO5", "KO6"}
    assert words["가다"] == "KO1" and "나무배" not in words


def test_the_day_leaves_out_what_the_bulk_fill_chose_not_to_make(monkeypatch):
    entries = [_entry("가게", level="KO1", rank="1"), _entry("바보", level="KO1", rank="2"),
               _entry("-는구만", kind="grammar"), _entry("-거든요", kind="grammar")]
    monkeypatch.setattr(sources, "krdict_entries", lambda: entries)
    monkeypatch.setattr(sources, "krdict_skipped", lambda: {"바보", "-는구만"})
    kinds, quota, candidates = dedup.ko_candidates([], seed=1)
    assert [w["word"] for w in candidates["word"]] == ["가게"]
    assert [g["word"] for g in candidates["grammar"]] == ["-거든요"]


def test_the_skip_list_file_holds_the_fills_entries():
    skipped = sources.krdict_skipped()
    assert len(skipped) > 3000 and "바보" in skipped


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
    entries = [_entry("가다", level="KO1"), _entry("가방", level="KO1"),
               _entry("감기", level="KO2"), _entry("가늠을 보다", kind="idiom"),
               _entry("발을 끊다", kind="idiom", dialog="가: 요즘 안 와? 나: 발을 끊었어.")]
    monkeypatch.setattr(sources, "krdict_entries", lambda: entries)
    saved = [{"expression": "가다", "level": "KO1"}]
    assert [e["word"] for e in dedup.ko_pool(saved, "word", 5, "KO1")] == ["가방"]
    assert [e["word"] for e in dedup.ko_pool([], "word", 5, "KO1")] == ["가다", "가방"]
    assert [e["word"] for e in dedup.ko_pool([], "idiom", 1)] == ["발을 끊다"]
    assert [e["word"] for e in dedup.ko_pool([], "word", 5, "KO1", skip={"가다"})] == ["가방"]


def test_the_bulk_fill_splits_a_level_into_parts_that_stay_put(monkeypatch):
    words = ["가방", "나무", "다리", "라면", "마음"]
    monkeypatch.setattr(sources, "krdict_entries",
                        lambda: [_entry(w, level="KO4", rank=str(r)) for r, w in enumerate(words, 1)])
    assert [e["word"] for e in dedup.ko_pool([], "word", 9, "KO4", part=(1, 2))] == ["가방", "다리", "마음"]
    assert [e["word"] for e in dedup.ko_pool([], "word", 9, "KO4", part=(2, 2))] == ["나무", "라면"]
    # a saved card or a skip does not move the other entries to another part
    saved = [{"expression": "가방", "level": "KO4"}]
    assert [e["word"] for e in dedup.ko_pool(saved, "word", 9, "KO4", skip={"다리"}, part=(1, 2))] == ["마음"]
    assert [e["word"] for e in dedup.ko_pool(saved, "word", 9, "KO4", part=(2, 2))] == ["나무", "라면"]


def test_ko_options_lists_saved_cards_of_the_kind_that_can_still_be_an_option(monkeypatch, capsys):
    import json
    rows = [{"expression": "손님", "meaning_ko": "찾아온 사람", "level": "KO1"},
            {"expression": "이웃", "meaning_ko": "가까이 사는 사람", "level": "KO1"},
            {"expression": "주인", "meaning_ko": "가진 사람", "level": "KO1"},
            {"expression": "고객", "meaning_ko": "물건을 사는 사람", "level": "KO3"}]
    seen = []
    monkeypatch.setattr(cards_db, "_get_all", lambda table, params: seen.append(params) or rows)
    monkeypatch.setattr(cards_db, "option_uses", lambda lang: {"손님": 8, "이웃": 3})
    notion_io.ko_options("word", "KO1", 5)
    out = json.loads(capsys.readouterr().out)
    # 손님 is on 8 cards already (the limit); the least used come first; only the asked level
    assert [o["expression"] for o in out["options"]] == ["주인", "이웃"]
    assert out["options"][1] == {"expression": "이웃", "meaning_ko": "가까이 사는 사람", "level": "KO1", "uses": 3}
    assert seen[0]["style"] == "eq.word" and seen[0]["lang"] == "eq.ko"


def test_option_pool_mixes_cards_used_equally_often(monkeypatch):
    # Parallel lanes all took the first of the never-used cards (saved order), so the same words hit the limit (12-19).
    rows = [{"expression": w, "meaning_ko": "뜻", "level": "KO4"} for w in ["나이프", "냅킨", "나팔", "단호박"]]
    monkeypatch.setattr(cards_db, "_get_all", lambda table, params: rows)
    monkeypatch.setattr(cards_db, "option_uses", lambda lang: {"냅킨": 2})
    monkeypatch.setattr(cards_db.random, "shuffle", lambda xs: xs.reverse())
    got = [o["expression"] for o in cards_db.option_pool("word", "KO4", 10)]
    assert got == ["단호박", "나팔", "나이프", "냅킨"]
