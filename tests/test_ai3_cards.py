from db import ai3_cards as ai3

FAILED_AT = "2026-12-16T01:00:00.000001+00:00"
UNCHANGED = {"a": "2026-12-15T00:00:00+00:00", "b": "2026-12-15T00:00:00+00:00", "c": "2026-12-15T00:00:00+00:00"}


def fail(card, rule="오답-09", at=FAILED_AT):
    return {"card_id": card, "rule": rule, "verdict": "fail", "reason": "[options 1] x → y", "reviewed_at": at}


def fix(card, status, at, rules="AI-다시검사"):
    return {"card_id": card, "rules": rules, "status": status, "after": {"options": []}, "note": "n", "created_at": at}


def test_a_fail_is_due_until_the_card_changes_after_it():
    changed = {**UNCHANGED, "b": "2026-12-16T02:00:00+00:00"}  # fixed after the fail, by any job
    due = ai3.fails_due([fail("a"), fail("b"), fail("c", at="2026-12-14T01:00:00+00:00")], [], changed)
    assert sorted(due) == ["a"]  # c judged an older text than the card has now
    assert due["a"] == {"fails": [fail("a")], "first_try": None}


def test_an_open_fix_waits_and_two_rejections_go_to_the_owner():
    due = ai3.fails_due([fail("a"), fail("b"), fail("c")], [
        fix("a", "proposed", "2026-12-16T02:00:00+00:00", rules="AI-원어민"),
        fix("b", "rejected", "2026-12-16T02:00:00+00:00"),
        fix("b", "rejected", "2026-12-16T03:00:00+00:00"),
        fix("c", "rejected", "2026-12-16T02:00:00+00:00"),
        fix("c", "rejected", "2026-12-15T02:00:00+00:00"),  # before the fail: another round
    ], UNCHANGED)
    assert sorted(due) == ["c"]
    assert due["c"]["first_try"] == {"after": {"options": []}, "note": "n"}


def test_a_skipped_fix_after_the_fail_leaves_it_to_the_owner():
    assert ai3.fails_due([fail("a")], [fix("a", "skipped", "2026-12-16T02:00:00+00:00")], UNCHANGED) == {}
    assert sorted(ai3.fails_due([fail("a")], [fix("a", "skipped", "2026-12-15T02:00:00+00:00")], UNCHANGED)) == ["a"]


def test_a_fix_label_names_where_the_fail_came_from():
    assert ai3.fix_label("sweep-오답-09-2026-12-16") == "AI-다시검사"
    assert ai3.fix_label("daily-report-2026-12-16") == "AI-신고"
    assert ai3.fix_label("daily-2026-12-15") == "AI-매일검사"
