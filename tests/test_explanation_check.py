from content.explanation_check import check_explanation, check_file

CARD = {"id": "c1", "expression": "outdoor", "example": "The outdoor spa is wonderful.", "example2": "",
        "options": [["private", "개인의"], ["public", "공공의"], ["heated", "온수의"]]}
GOOD = {"card_id": "c1", "meaning": "户外的，室外的", "example": "露天水疗真棒。", "example2": "",
        "usage_note": "形容词，放在名词前，如 outdoor activities（户外活动）。", "options": ["私人的", "公共的", "加热的"]}


def test_a_good_explanation_passes():
    assert check_explanation(GOOD, CARD) is None


def test_refuses_an_empty_meaning():
    assert "meaning" in check_explanation({**GOOD, "meaning": " "}, CARD)


def test_every_example_needs_its_translation_and_nothing_else():
    assert "example 해석 빠짐" in check_explanation({**GOOD, "example": ""}, CARD)
    assert "example2" in check_explanation({**GOOD, "example2": "这周末办户外电影之夜。"}, CARD)


def test_options_follow_the_cards_wrong_options():
    assert "3개" in check_explanation({**GOOD, "options": ["私人的", "公共的"]}, CARD)
    assert "3개" in check_explanation({**GOOD, "options": ["私人的", "", "加热的"]}, CARD)
    assert "오답이 없는데" in check_explanation(GOOD, {**CARD, "options": None})
    assert check_explanation({**GOOD, "options": None}, {**CARD, "options": None}) is None


def test_refuses_dashes_anywhere_and_labels_in_the_note():
    assert "options 2" in check_explanation({**GOOD, "options": ["私人的", "公共的—", "加热的"]}, CARD)
    assert "Note:" in check_explanation({**GOOD, "usage_note": "Note: used before nouns."}, CARD)
    assert "注意：" in check_explanation({**GOOD, "usage_note": "注意：放在名词前。"}, CARD)
    assert check_explanation({**GOOD, "usage_note": "Take note of the word order."}, CARD) is None


def test_the_file_check_names_cards_missing_doubled_or_not_asked_for():
    batch = {"cards": [CARD, {**CARD, "id": "c2", "expression": "indoor"}]}
    assert check_file(batch, [GOOD, GOOD, {**GOOD, "card_id": "x"}]) == [
        "outdoor: 두 번 씀", "x: 묶음에 없는 카드", "indoor: 안 씀"]
