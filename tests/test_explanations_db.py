from db import explanations_db as ex

WRITTEN_AT = "2026-12-10T05:00:00.000001+00:00"
ROW = {"card_id": "c1", "source_md5": "m1", "confirmed_at": None, "updated_at": WRITTEN_AT}


def verdict(rule, v="pass", at="2026-12-10T06:00:00+00:00"):
    return {"rule": rule, "verdict": v, "reason": "" if v == "pass" else "[meaning] x → y", "reviewed_at": at}


def test_a_row_waits_for_every_checker_on_its_current_text():
    assert ex.row_state(ROW, [verdict("AI-사전"), verdict("AI-원어민")], "m1") == "check"
    before = [verdict(r, at="2026-12-10T04:00:00+00:00") for r in ex.RULES]
    assert ex.row_state(ROW, before, "m1") == "check"  # judged an older text


def test_all_three_passing_is_ready_to_confirm_and_confirmed_is_done():
    passes = [verdict(r) for r in ex.RULES]
    assert ex.row_state(ROW, passes, "m1") == "confirm"
    assert ex.row_state({**ROW, "confirmed_at": WRITTEN_AT}, passes, "m1") == "done"


def test_a_changed_card_makes_even_a_confirmed_row_stale():
    assert ex.row_state({**ROW, "confirmed_at": WRITTEN_AT}, [], "m2") == "stale"


def test_one_fail_or_unsure_is_fixed_once_then_goes_to_the_owner():
    first = [verdict("AI-사전"), verdict("AI-원어민", "unsure"), verdict("AI-되옮김")]
    assert ex.row_state(ROW, first, "m1") == "fix"
    old = [verdict(r, "fail", "2026-12-10T04:00:00+00:00") for r in ex.RULES]
    assert ex.row_state(ROW, old + first, "m1") == "owner"


def test_write_order_takes_ready_cards_without_a_fresh_row_stale_ones_first():
    cards = [{"id": i, "card_explain_source": "m"} for i in ("a", "b", "c", "d", "e")]
    rows = {"d": {"source_md5": "old"}, "e": {"source_md5": "m"}}
    order = ex.write_order(cards, rows, ready={"a", "c", "d", "e"})
    assert [c["id"] for c in order] == ["d", "a", "c"]


def test_a_card_is_ready_once_the_old_check_is_done_with_it_and_no_fix_waits():
    verdicts = [{"card_id": i, "rule": r, "verdict": "pass"} for i in ("pass3", "waiting") for r in ex.RULES]
    verdicts += [{"card_id": "two", "rule": r, "verdict": "pass"} for r in ex.RULES[:2]]
    verdicts += [{"card_id": "failed", "rule": r, "verdict": "fail" if r == "AI-사전" else "pass"} for r in ex.RULES]
    fixes = [{"card_id": "fixed", "rules": "AI-원어민", "status": "applied"},
             {"card_id": "night", "rules": "오답-03", "status": "applied"},
             {"card_id": "waiting", "rules": "오답-03", "status": "approved"},
             {"card_id": "proposed", "rules": "AI-사전", "status": "proposed"}]
    assert ex.ready_cards(verdicts, fixes) == {"pass3", "fixed"}


def test_dictionary_lookups_also_try_without_to_and_articles():
    assert ex._variants("To Draw") == ["to draw", "draw"]
    assert ex._variants("a cold") == ["a cold", "cold"]
