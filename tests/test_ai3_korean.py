"""The three checkers on Korean cards (2026-12-22): off unless asked for, a card and its two explanations in one read."""
from db import ai3_cards as ai3
from db import explanations_db as ex

CARD = {"id": "k1", "lang": "ko", "level": "KO1", "style": "word", "expression": "충전", "meaning_ko": "전기를 채움",
        "example": "충전 좀 해 주세요.", "example_ko": "", "example2": "", "example2_ko": "", "usage_note": "n",
        "options": [["결제", "돈을 냄"], ["송금", "돈을 보냄"], ["환전", "돈을 바꿈"]], "content_flag": None,
        "pronunciation": "[충전] chung-jeon", "example_form": "충전", "card_explain_source": "m1"}


def explanation(lang):
    return {"card_id": "k1", "lang": lang, "meaning": f"charge {lang}", "example": "e", "example2": "", "usage_note": "u",
            "options": ["a", "b", "c"], "writer_note": "", "source_md5": "m1", "confirmed_at": None,
            "updated_at": "2026-12-20T00:00:00+00:00"}


def database(monkeypatch, asked):
    def get(table, params):
        asked.append((table, params))
        if table == "cards":
            return [dict(CARD)] if params.get("lang") == "eq.ko" else []
        if table == "card_explanations":
            return [explanation(lang) for lang in ("en", "zh") if params.get("lang", f"eq.{lang}") == f"eq.{lang}"]
        return []
    monkeypatch.setattr(ai3, "_get_all", get)
    monkeypatch.setattr(ex, "_get_all", get)


def test_the_daily_check_still_leaves_korean_cards_out(monkeypatch, tmp_path):
    asked = []
    database(monkeypatch, asked)
    assert ai3.check_batch("AI-원어민", ex.ALL, 9, str(tmp_path / "c"), None)["rows"] == 0
    assert all(p["lang"] == "in.(en,zh)" for t, p in asked if t == "cards")
    ex.load(ex.ALL)
    assert [p["cards.lang"] for t, p in asked if t == "card_explanations"] == ["in.(en,zh)"]


def test_a_korean_row_carries_both_explanations_and_the_twin_hides_the_card(monkeypatch, tmp_path):
    database(monkeypatch, [])
    result = ai3.check_batch("AI-되옮김", ex.ALL, 9, str(tmp_path / "c"), None, korean=True)
    import json
    row = json.load(open(result["files"][0], encoding="utf-8"))["rows"][0]
    assert row["pronunciation"] and row["explanations"]["zh"]["meaning"] == "charge zh"
    twin = open(str(tmp_path / "c-1.blind.json"), encoding="utf-8").read()
    assert "charge en" in twin and "charge zh" in twin and "충전" not in twin


def test_verdicts_go_to_the_card_or_to_the_explanation_they_name(monkeypatch):
    split = {}
    monkeypatch.setattr(ai3, "_many", lambda *a, **k: [])
    monkeypatch.setattr(ai3.explanations_db, "save_reviews", lambda batch, v: split.update({batch["explain"]: (batch, v)}) or {"saved": len(v)})
    posted = []
    monkeypatch.setattr(ai3.requests, "post", lambda url, json, **k: posted.extend(json) or type("R", (), {"ok": True}))
    row = {**CARD, "run": ai3.RUN, "explanations": {lang: explanation(lang) for lang in ("en", "zh")}}
    result = ai3.save_reviews({"rule": "AI-사전", "rows": [row]}, [
        {"card_id": "k1", "verdict": "pass", "reason": ""},
        {"card_id": "k1", "explain": "en", "verdict": "pass", "reason": ""},
        {"card_id": "k1", "explain": "zh", "verdict": "fail", "reason": "[meaning] x → y"}])
    assert [p["run"] for p in posted] == [ai3.RUN] and result["saved"] == 1 and result["refused"] == []
    assert split["en"][1][0]["verdict"] == "pass" and split["zh"][1][0]["verdict"] == "fail"
    assert split["zh"][0]["cards"] == [{"id": "k1", "updated_at": "2026-12-20T00:00:00+00:00"}]


def test_one_explanation_language_is_loaded_and_named_in_the_batch(monkeypatch, tmp_path):
    asked = []
    database(monkeypatch, asked)
    cards, rows, _ = ex.load(ex.ALL, "zh")
    assert cards[0]["lang"] == "ko" and rows["k1"]["lang"] == "zh"
    import json
    assert ex.export_check(str(tmp_path / "e.json"), "AI-원어민", ex.ALL, 9, None, "zh") == 1
    assert json.load(open(tmp_path / "e.json", encoding="utf-8"))["explain"] == "zh"


def test_the_korean_dictionary_gives_each_homonym_and_reads_bracketed_idioms():
    rows = [{"id": "k", "lang": "ko", "expression": "배", "options": [["간이 떨어지다", "놀라다"], ["없는말임", "x"]]}]
    ex._with_dictionary(rows, None)
    found = rows[0]["dictionary"]
    assert "pear" in found["배"] and "船" in found["배"] and found["간이 떨어지다"] and found["없는말임"] == ""


def test_two_cards_of_the_same_spelling_keep_their_own_fix(monkeypatch):
    """과장, 공적 and 공용 are two Korean cards each."""
    rows = [{**CARD, "id": i, "expression": "과장", "rules": "AI-사전"} for i in ("k1", "k2")]
    fixed = [{"id": r["id"], "expression": "과장", "before": {"meaning_ko": "old"}, "after": {"meaning_ko": r["id"]}} for r in rows]
    monkeypatch.setattr(ai3, "_fix_cards", lambda entries, dry_run: {"fixed": fixed, "refused": []})
    posted = []
    monkeypatch.setattr(ai3.requests, "post", lambda url, json, **k: posted.append(json) or type("R", (), {"ok": True, "status_code": 201}))
    ai3.save_fixes({"rows": rows}, [{"id": r["id"], "expression": "과장", "meaning_ko": r["id"]} for r in rows], [])
    assert {p["card_id"]: p["after"]["meaning_ko"] for p in posted} == {"k1": "k1", "k2": "k2"}


def test_korean_runs_read_only_cards_added_or_changed_lately(monkeypatch, tmp_path):
    monkeypatch.setattr(ex, "KO_DAYS", 9999)  # whatever today is, the start is KO_CHECKED
    asked = []
    database(monkeypatch, asked)
    ai3.check_batch("AI-원어민", ex.ALL, 9, str(tmp_path / "c"), None, korean=True)
    ex.load(ex.ALL, "en")
    big = [p for t, p in asked if t == "cards" or (t == "card_reviews" and "ai3-fix" not in p["run"])]
    assert len(big) == 4 and all((p.get("updated_at") or p["cards.updated_at"]) == "gte.2026-12-23T23:00:00Z" for p in big)
    asked.clear()
    ex.load(ex.ALL)
    assert not any("updated_at" in p or "cards.updated_at" in p for _, p in asked)


def test_a_proposed_fix_of_an_older_korean_card_is_still_judged(monkeypatch, tmp_path):
    def get(table, params):
        if table == "card_fixes":
            return [{"id": 7, "card_id": "k1", "after": {"usage_note": "new"}}]
        return [dict(CARD)] if table == "cards" and "updated_at" not in params else []
    monkeypatch.setattr(ai3, "_get_all", get)
    assert ai3.check_batch("AI-원어민", ex.ALL, 9, str(tmp_path / "c"), None, korean=True)["fixes"] == 1
