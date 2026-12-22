"""Tests for the dedup safety net (content.dedup)."""
from content.dedup import check_candidates, norm, similar, similar_to_any


def test_norm_lowercases_and_strips_punct():
    assert norm("  Read the Room!! ") == "read the room"


def test_similar_exact_and_case_variant():
    assert similar("no worries", "no worries")
    assert similar("call it a day", "Call it a day.")


def test_similar_whole_phrase_containment():
    assert similar("rain check", "take a rain check")


def test_similar_distinct_expressions():
    assert not similar("read the room", "call it a day")


def test_similar_to_any():
    pool = ["fair enough", "read the room"]
    assert similar_to_any("Read the room!", pool)
    assert not similar_to_any("touch base", pool)


def test_check_candidates_splits_duplicates_related_and_clear():
    existing = ["read the room", "take off", "fair enough", "call it a day"]
    out = check_candidates(["Read the room!", "taking off", "touch base", "fair enough"], existing)
    assert out["duplicates"] == [
        {"candidate": "Read the room!", "matches": ["read the room"]},
        {"candidate": "fair enough", "matches": ["fair enough"]},
    ]
    # a morphological variant is not a string duplicate, so it comes back for Claude to judge
    assert out["check_meaning"] == [{"candidate": "taking off", "related": ["take off"]}]
    assert out["clear"] == ["touch base"]


def test_check_candidates_catches_repeats_inside_the_list():
    out = check_candidates(["touch base", "Touch base."], [])
    assert out["duplicates"] == [{"candidate": "Touch base.", "matches": ["touch base"]}]
    assert out["clear"] == ["touch base"]


def test_check_candidates_ignores_common_words():
    out = check_candidates(["on the fence"], ["on the go", "in the loop"])
    assert out["clear"] == ["on the fence"]


def test_check_candidates_chinese_shares_characters():
    out = check_candidates(["爱好", "图书馆"], ["我的爱好", "电脑"])
    assert out["duplicates"] == []
    assert out["check_meaning"] == [{"candidate": "爱好", "related": ["我的爱好"]}]
    assert out["clear"] == ["图书馆"]


def test_similar_korean_only_the_same_spelling():
    # Korean words are 2-4 syllables: one syllable apart is another word, and a word is not the idiom built on it
    assert not similar("대답하다", "대하다")
    assert not similar("강아지", "강아지풀")
    assert not similar("떨어지다", "간이 떨어지다")
    # the same spelling, spaced or with the dictionary's ( ) and [ ] marks, is a repeat
    assert similar("가만두다", "가만 두다")
    assert similar("간(이) 떨어지다", "간이 떨어지다")
    assert similar("가려운 곳을[데를] 긁어 주다", "가려운 곳을 긁어 주다")
    # the ( ) part may be left out: a card saved without it is the same entry (12-19, idiom lane saw them come back)
    assert similar("눈 뜨고(는) 못 보다", "눈 뜨고 못 보다")
    assert similar("눈 뜨고(는) 못 보다", "눈 뜨고는 못 보다")
    assert not similar("손(을) 놓다", "손을 떼다")


def test_check_candidates_korean_lists_spellings_inside_each_other():
    out = check_candidates(["-냐니까는", "그러게", "대답하다"], ["-냐니까", "그러게요", "대하다", "가다"])
    assert out["duplicates"] == []
    assert out["check_meaning"] == [{"candidate": "-냐니까는", "related": ["-냐니까"]},
                                    {"candidate": "그러게", "related": ["그러게요"]}]
    assert out["clear"] == ["대답하다"]
