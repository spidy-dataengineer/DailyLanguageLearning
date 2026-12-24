"""The three-checker check of each card's Korean side and its fixes. Started 12-09 on the old cards (app repository
language-quiz docs/language-courses-2026-12-09/ai3-full-check.md); since 2026-12-15 the daily run
(ai3_routine_prompt.md) does it for each day's new cards too (owner: "매일 새카드에도 적용해야될듯"). The rule names, the
run `ai3-2026-12-09` and the card_fixes shapes stay those of ai3-full-check.md.
    python -m db.ai3_cards <command> ...
    check-batch <rule> <part> <n> <out-prefix> [--ecdict path]  proposed AI- fixes first, then unjudged cards, in files of 50
                          (--korean: Korean cards, each with its two explanations, in files of 15)
    save-reviews <batch.json> <verdicts.json>
    decide <part>         approve or reject the proposed AI- fixes all three checkers judged
    apply <part>          write the approved AI- fixes to the cards (daily_notion.py fix-cards)
    fix-batch <part> <n> <out.json>   cards the three checkers, a rule re-check or the daily check failed, not fixed yet
                          (--korean: Korean cards)
    option-batch <part> <n> <out.json>   cards whose explanation failed twice on a wrong option that is also right
    sweep-batch <rule> <since> <n> <out.json>   cards the re-check of one docs/card-quality.md rule (다시 검사) has
                          not judged yet; their verdicts go in as rule <rule>, run sweep-<rule>-<since>
    save-fixes <batch.json> <fixed.json> <skipped.json>
Prints counts and refusals, never the key.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile

import requests

from db import explanations_db
from db.cards_db import TIMEOUT, _get_all, _headers, _url, _when, cards_full
from db.explanations_db import (ALL, RULES, SHOWN, WRITTEN, _dump, _cards, _langs, _of_cards, _part, _with_dictionary)

RUN = "ai3-2026-12-09"
OPTION_NOTE = "배우는 쪽 오답 문제"
OPTION_START = "2026-12-15"  # the option fixes for those cards start here; earlier AI- rows were other fixes
FIELDS = ("id", "lang", "level", "style", "expression", "meaning_ko", "example", "example_ko", "example2",
          "example2_ko", "usage_note", "options", "content_flag")
SWEEP = "sweep-"  # run of a rule re-check: sweep-<rule>-<since>
DAILY_DAYS = 3  # daily-* fails older than this were the 08:00 job's to fix (routine_prompt.md step 7 until 2026-12-15)
CHUNK = 50
KO_FIELDS = FIELDS + ("pronunciation", "example_form")
KO_CHUNK = 15  # a Korean row also carries its two explanations
KST = dt.timezone(dt.timedelta(hours=9))


def _many(table: str, params: dict, ids: list[str], column: str = "card_id") -> list[dict]:
    out = []
    for i in range(0, len(ids), 100):
        out += _get_all(table, {**params, column: f"in.({','.join(ids[i:i + 100])})"})
    return out


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def check_batch(rule: str, part: str, n: int, prefix: str, ecdict: str | None, korean: bool = False) -> dict:
    """Rows this checker has not judged, proposed fixes first. Korean cards (2026-12-22) come only when asked for: the
    daily runs judge English and Chinese cards. A Korean row that is not a fix also carries its `explanations`
    {en, zh}, so one read judges the card and both."""
    fixes = _get_all("card_fixes", {"select": "id,card_id,after", "status": "eq.proposed", "rules": "like.AI-*",
                                    "order": "id", **_part("card_id", part)})
    judged_fixes = {r["run"] for r in _get_all("card_reviews", {"select": "run", "run": "like.ai3-fix-*",
                                                                "rule": f"eq.{rule}", "order": "id",
                                                                **_part("card_id", part)})}
    cards = {c["id"]: c for c in _get_all("cards", {"select": ",".join(KO_FIELDS if korean else FIELDS),
                                                     "archived_at": "is.null", "order": "id", **_cards(korean),
                                                     **_part("id", part)})}
    if korean:  # a fix of an older card, after a learner's report
        cards |= {c["id"]: c for c in _many("cards", {"select": ",".join(KO_FIELDS), "archived_at": "is.null", "lang": _langs(korean)},
                                            sorted({f["card_id"] for f in fixes} - set(cards)), column="id")}
    rows = [{**cards[f["card_id"]], **f["after"], "run": f"ai3-fix-{f['id']}"} for f in fixes
            if f"ai3-fix-{f['id']}" not in judged_fixes and f["card_id"] in cards][:n]
    n_fixes = len(rows)
    if len(rows) < n:
        judged = {r["card_id"] for r in _get_all("card_reviews", {"select": "card_id,cards!inner(lang)", "run": f"eq.{RUN}",
                                                                  "rule": f"eq.{rule}", "order": "id",
                                                                  **_of_cards(korean),
                                                                  **_part("card_id", part)})}
        taken = {r["id"] for r in rows}
        rows += [{**c, "run": RUN} for i, c in cards.items() if i not in judged and i not in taken][:n - len(rows)]
    if korean:
        texts: dict[str, dict[str, dict]] = {}
        for e in _many("card_explanations", {"select": ",".join(("card_id", "lang", "updated_at") + WRITTEN),
                                             "order": "card_id"}, [r["id"] for r in rows if r["run"] == RUN]):
            texts.setdefault(e["card_id"], {})[e["lang"]] = {k: e[k] for k in ("updated_at",) + WRITTEN}
        rows = [{**r, "explanations": texts[r["id"]]} if r["id"] in texts else r for r in rows]
    if rule == "AI-사전":
        _with_dictionary(rows, ecdict)
    files = []
    chunk = KO_CHUNK if korean else CHUNK
    for k in range(0, len(rows), chunk):
        part_rows = rows[k:k + chunk]
        path = f"{prefix}-{k // chunk + 1}.json"
        _dump(path, {"rule": rule, "rows": part_rows})
        if rule == "AI-되옮김":
            _dump(path[:-len(".json")] + ".blind.json", [
                {"id": r["id"], "lang": r["lang"], "meaning_ko": r["meaning_ko"], "example_ko": r["example_ko"],
                 "example2_ko": r["example2_ko"], "option_meanings": [m for _, m in r["options"] or []],
                 **({"explanations": {lang: {f: e[f] for f in SHOWN} for lang, e in r["explanations"].items()}}
                    if "explanations" in r else {})}
                for r in part_rows])
        files.append(path)
    return {"rows": len(rows), "fixes": n_fixes, "files": files}


def save_reviews(batch: dict, verdicts: list[dict]) -> dict:
    """Adds one checker's verdicts. On Korean rows a verdict with `explain` (en, zh) is on that explanation, one
    without it on the card."""
    rule, rows = batch["rule"], {r["id"]: r for r in batch["rows"]}
    if not rows:
        return {"saved": 0, "refused": []}
    explained = {}
    for lang in ("en", "zh"):
        shown = [{"id": i, "updated_at": r["explanations"][lang]["updated_at"]} for i, r in rows.items()
                 if lang in r.get("explanations", {})]
        if shown:
            explained[f"explanations {lang}"] = explanations_db.save_reviews(
                {"rule": rule, "explain": lang, "cards": shown}, [v for v in verdicts if v.get("explain") == lang])
    if explained:
        verdicts = [v for v in verdicts if v.get("explain") not in ("en", "zh")]
    done = {(r["card_id"], r["run"]) for r in _many("card_reviews", {"select": "card_id,run", "rule": f"eq.{rule}"},
                                                    list(rows))}
    out, refused, seen = [], [], set()
    for v in verdicts:
        row, verdict, reason = rows.get(v.get("card_id")), v.get("verdict"), (v.get("reason") or "").strip()
        if row is None:
            why = "묶음에 없는 카드"
        elif verdict not in ("pass", "fail", "unsure"):
            why = f"판정 값 {verdict!r}"
        elif verdict != "pass" and not reason:
            why = "fail·unsure 인데 이유 없음"
        elif (row["id"], row["run"]) in done or row["id"] in seen:
            why = "이미 판정함"
        else:
            seen.add(row["id"])
            out.append({"card_id": row["id"], "rule": rule, "verdict": verdict,
                        "reason": "" if verdict == "pass" else reason, "run": row["run"]})
            continue
        refused.append(f"{v.get('card_id')}: {why}")
    if out:
        r = requests.post(_url("card_reviews"), headers=_headers("return=minimal"), json=out, timeout=TIMEOUT)
        if not r.ok:
            sys.exit(f"판정 넣기 실패 {r.status_code}: {r.text[:300]}")
    return {"saved": len(out), "refused": refused, "missing": len(set(rows) - seen), **explained}


def _mechanical(fix: dict, card: dict | None) -> str | None:
    """ai3-full-check.md 고치기 2 의 기계 검사."""
    before, after = fix["before"], fix["after"]
    if card is None:
        return "카드가 없거나 보관됨"
    if not after:
        return "after 비어 있음"
    for k, v in after.items():
        if k not in before or v == before[k]:
            return f"{k}: before 에 없거나 같은 값"
        if v in (None, "", []):
            return f"{k}: 빈 값"
        if isinstance(v, str) and len(v) > 300:
            return f"{k}: 300자 넘음"
    options = after.get("options")
    if options is not None and not (
            isinstance(options, list) and len(options) == 3
            and all(isinstance(o, list) and len(o) == 2 and all(isinstance(x, str) and x.strip() for x in o)
                    and o[0] != card["expression"] for o in options)):
        return "options 는 [표현, 뜻] 3쌍, 카드 표현과 다름"
    return None


def _patch_fix(fix_id: int, change: dict) -> None:
    r = requests.patch(_url("card_fixes"), headers=_headers("return=minimal"), params={"id": f"eq.{fix_id}"},
                       json=change, timeout=TIMEOUT)
    r.raise_for_status()


def decide(part: str) -> dict:
    fixes = _get_all("card_fixes", {"select": "id,card_id,before,after", "status": "eq.proposed",
                                    "rules": "like.AI-*", "order": "id", **_part("card_id", part)})
    verdicts: dict[str, dict[str, dict]] = {}
    for v in _get_all("card_reviews", {"select": "run,rule,verdict,reason", "run": "like.ai3-fix-*", "order": "id",
                                       **_part("card_id", part)}):
        verdicts.setdefault(v["run"], {})[v["rule"]] = v
    ready = [f for f in fixes if set(verdicts.get(f"ai3-fix-{f['id']}", {})) >= set(RULES)]
    cards = cards_full(sorted({f["card_id"] for f in ready}))
    approved = rejected = 0
    for f in ready:
        vs = verdicts[f"ai3-fix-{f['id']}"]
        fails = [f"{rule}: {v['reason']}" for rule, v in vs.items() if rule in RULES and v["verdict"] != "pass"]
        problem = _mechanical(f, cards.get(f["card_id"]))
        if not fails and not problem:
            _patch_fix(f["id"], {"status": "approved", "decided_at": _now(), "note": "자동 허락: 검사 AI 3개 통과"})
            approved += 1
        else:
            _patch_fix(f["id"], {"status": "rejected", "decided_at": _now(),
                                 "note": "자동 거절: " + " / ".join(fails or [f"기계 검사 {problem}"])})
            rejected += 1
    return {"approved": approved, "rejected": rejected, "waiting": len(fixes) - len(ready)}


def _fix_cards(entries: list[dict], dry_run: bool) -> dict:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False)
    try:
        out = subprocess.run([sys.executable, "daily_notion.py", "fix-cards", f.name] + (["--dry-run"] if dry_run else []),
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout
    finally:
        os.unlink(f.name)
    return json.loads(out)


def _refusal(name: str, refused: list[str]) -> str | None:
    return next((r for r in refused if r.startswith(f"{name}:")), None)


def apply(part: str) -> dict:
    fixes = _get_all("card_fixes", {"select": "id,card_id,after", "status": "eq.approved", "rules": "like.AI-*",
                                    "order": "id", **_part("card_id", part)})
    if not fixes:
        return {"applied": 0, "refused": 0}
    cards = cards_full(sorted({f["card_id"] for f in fixes}))
    entries = [{"id": f["card_id"], "expression": cards[f["card_id"]]["expression"], **f["after"]}
               for f in fixes if f["card_id"] in cards]
    result = _fix_cards(entries, dry_run=False) if entries else {"fixed": [], "refused": []}
    done = {x["id"] for x in result["fixed"]}
    applied = refused = 0
    for f in fixes:
        card = cards.get(f["card_id"])
        if card and f["card_id"] in done:
            _patch_fix(f["id"], {"status": "applied"})
            applied += 1
        else:
            why = _refusal(card["expression"], result["refused"]) if card else None
            _patch_fix(f["id"], {"status": "refused", "note": why or "카드가 없거나 보관됨"})
            refused += 1
    return {"applied": applied, "refused": refused}


def fix_label(run: str) -> str:
    """card_fixes.rules of a fix answering a fail of `run`."""
    if run.startswith(SWEEP):
        return "AI-다시검사"
    return "AI-신고" if run.startswith("daily-report-") else "AI-매일검사"


def fails_due(fails: list[dict], fixes: list[dict], changed_at: dict[str, str]) -> dict[str, dict]:
    """Cards with a fail from a rule re-check or the daily check (runs sweep-*, daily-*) on their current text, by
    card id: {fails, first_try}. A fail stands until the card changes after it (any job's fix) or an AI- fix after
    it is skipped; two AI- fixes rejected after it leave the card to the owner, and an open fix (proposed,
    approved) makes it wait. Cards missing from changed_at (archived) are left out."""
    by_card: dict[str, list[dict]] = {}
    for f in fixes:
        by_card.setdefault(f["card_id"], []).append(f)
    due: dict[str, dict] = {}
    for card_id in sorted({v["card_id"] for v in fails} & set(changed_at)):
        mine = [f for f in by_card.get(card_id, []) if f["rules"].startswith("AI-")]
        if any(f["status"] in ("proposed", "approved") for f in by_card.get(card_id, [])):
            continue
        skipped = max((_when(f["created_at"]) for f in mine if f["status"] == "skipped"), default=None)
        stand = [v for v in fails if v["card_id"] == card_id and _when(v["reviewed_at"]) > _when(changed_at[card_id])
                 and (skipped is None or _when(v["reviewed_at"]) > skipped)]
        if not stand:
            continue
        since = min(_when(v["reviewed_at"]) for v in stand)
        rejected = [f for f in mine if f["status"] == "rejected" and _when(f["created_at"]) > since]
        if len(rejected) >= 2:
            continue
        due[card_id] = {"fails": stand,
                        "first_try": {"after": rejected[-1]["after"], "note": rejected[-1]["note"]} if rejected else None}
    return due


def fix_batch(part: str, n: int, out: str, korean: bool = False) -> dict:
    verdicts: dict[str, dict[str, dict]] = {}
    for v in _get_all("card_reviews", {"select": "card_id,rule,verdict,reason,cards!inner(lang)", "run": f"eq.{RUN}",
                                       "order": "id", **_of_cards(korean), **_part("card_id", part)}):
        verdicts.setdefault(v["card_id"], {})[v["rule"]] = v
    all_fixes = _get_all("card_fixes", {"select": "card_id,rules,status,after,note,created_at", "order": "id",
                                        **_part("card_id", part)})
    fixes: dict[str, list[dict]] = {}
    for f in all_fixes:
        fixes.setdefault(f["card_id"], []).append(f)
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=DAILY_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    fails = [v for v in _get_all("card_reviews", {"select": "card_id,rule,reason,reviewed_at,run", "verdict": "eq.fail",
                                                  "or": f"(run.like.{SWEEP}*,and(run.like.daily-*,reviewed_at.gte.{since}))",
                                                  "order": "id"}) if v["card_id"][-1] in part]
    changed_at = {c["id"]: c["updated_at"] for c in _many("cards", {"select": "id,updated_at", "archived_at": "is.null",
                                                                    "lang": _langs(korean)},
                                                          sorted({v["card_id"] for v in fails}), column="id")}
    others = fails_due(fails, all_fixes, changed_at)

    def waits(card_id: str) -> bool:
        rows = fixes.get(card_id, [])
        mine = [f for f in rows if f["rules"].startswith("AI-")]
        return (any(f["status"] in ("proposed", "approved", "skipped") for f in rows)
                or any(f["status"] == "applied" for f in mine)
                or sum(f["status"] == "rejected" for f in mine) >= 2)

    checked = {i for i, vs in verdicts.items() if set(vs) >= set(RULES)
               and any(vs[r]["verdict"] != "pass" for r in RULES) and not waits(i)}
    todo = sorted(checked | set(others))[:n]
    cards = cards_full(todo)
    rows = []
    for i in todo:
        if i not in cards:
            continue
        failing = [r for r in RULES if verdicts[i][r]["verdict"] != "pass"] if i in checked else []
        reasons = [f"{r}: {verdicts[i][r]['reason']}" for r in failing]
        first_try = None
        if i in checked:
            rejected = [f for f in fixes.get(i, []) if f["rules"].startswith("AI-") and f["status"] == "rejected"]
            first_try = {"after": rejected[-1]["after"], "note": rejected[-1]["note"]} if rejected else None
        if i in others:
            failing += sorted({fix_label(v["run"]) for v in others[i]["fails"]})
            reasons += [f"{v['rule']}: {v['reason']}" for v in others[i]["fails"]]
            first_try = first_try or others[i]["first_try"]
        c = cards[i]
        rows.append({**{k: c[k] for k in (*FIELDS, "example_form") if korean or k in FIELDS},
                     "rules": ", ".join(failing), "reasons": reasons,
                     "first_try": first_try})
    _dump(out, {"rows": rows})
    return {"rows": len(rows)}


def option_batch(part: str, n: int, out: str) -> dict:
    """Cards whose explanation failed twice because a wrong option also means the expression (writer_note
    "배우는 쪽 오답 문제"): only new options fix that (owner 2026-12-15 "2도 고치고"). Same row shape as fix-batch,
    with the explanation checkers' reasons. A card with an open fix waits; one skipped or two rejected option fixes
    leave it to the owner."""
    cards, rows, reviews = explanations_db.load(part)
    fixes: dict[str, list[dict]] = {}
    for f in _get_all("card_fixes", {"select": "card_id,rules,status,after,note,created_at", "order": "id",
                                     **_part("card_id", part)}):
        fixes.setdefault(f["card_id"], []).append(f)
    todo = []
    for c in cards:
        row = rows.get(c["id"])
        if not row or OPTION_NOTE not in (row["writer_note"] or "") or explanations_db.row_state(
                row, reviews.get(c["id"], []), c["card_explain_source"]) != "owner":
            continue
        mine = fixes.get(c["id"], [])
        tries = [f for f in mine if f["rules"].startswith("AI-") and f["created_at"] >= OPTION_START]
        if (any(f["status"] in ("proposed", "approved") for f in mine) or any(f["status"] == "skipped" for f in tries)
                or sum(f["status"] == "rejected" for f in tries) >= 2):
            continue
        failing = {r: v for r, v in explanations_db.current(row, reviews[c["id"]]).items() if v["verdict"] != "pass"}
        rejected = [f for f in tries if f["status"] == "rejected"]
        todo.append((c["id"], failing, rejected, row["writer_note"]))
    todo = todo[:n]
    full = cards_full([i for i, *_ in todo])
    out_rows = [{**{k: full[i][k] for k in FIELDS}, "rules": ", ".join(sorted(failing)),
                 "reasons": [f"{r}: {v['reason']}" for r, v in failing.items()], "writer_note": note,
                 "first_try": {"after": rejected[-1]["after"], "note": rejected[-1]["note"]} if rejected else None}
                for i, failing, rejected, note in todo if i in full]
    _dump(out, {"rows": out_rows})
    return {"rows": len(out_rows)}


def sweep_batch(rule: str, since: str, n: int, out: str) -> dict:
    """Cards in use the re-check of one rule has not judged yet (docs/card-quality.md 다시 검사). Their verdicts go
    in with save-reviews as rule <rule>, run sweep-<rule>-<since>; a fail becomes a fix-batch row."""
    run = f"{SWEEP}{rule}-{since}"
    judged = {r["card_id"] for r in _get_all("card_reviews", {"select": "card_id", "run": f"eq.{run}", "order": "id"})}
    left = [c["id"] for c in _get_all("cards", {"select": "id", "archived_at": "is.null", "lang": "in.(en,zh)", "order": "id"})
            if c["id"] not in judged]
    rows = _many("cards", {"select": ",".join(FIELDS), "order": "id"}, left[:n], column="id")
    _dump(out, {"rule": rule, "rows": [{**c, "run": run} for c in rows]})
    return {"rows": len(rows), "left": len(left)}


def save_fixes(batch: dict, fixed: list[dict], skipped: list[dict]) -> dict:
    rows = {r["id"]: r for r in batch["rows"]}
    batch_name = "fix-" + dt.datetime.now(KST).date().isoformat()
    entries = [e for e in fixed if e.get("id") in rows]
    result = _fix_cards(entries, dry_run=True) if entries else {"fixed": [], "refused": []}
    by_id = {x["id"]: x for x in result["fixed"]}
    posts = []
    for e in entries:
        row = rows[e["id"]]
        x = by_id.get(row["id"])
        if x:
            posts.append({"card_id": row["id"], "batch": batch_name, "rules": row["rules"], "before": x["before"],
                          "after": x["after"], "status": "proposed", "note": ""})
        else:
            posts.append({"card_id": row["id"], "batch": batch_name, "rules": row["rules"], "before": {}, "after": {},
                          "status": "skipped",
                          "note": _refusal(row["expression"], result["refused"]) or "기계 검사에 걸림"})
    for s in skipped:
        if s.get("id") in rows and s.get("id") not in {e["id"] for e in entries}:
            posts.append({"card_id": s["id"], "batch": batch_name, "rules": rows[s["id"]]["rules"], "before": {},
                          "after": {}, "status": "skipped", "note": (s.get("note") or "").strip() or "고칠 수 없음"})
    counts = {"proposed": 0, "skipped": 0, "conflict": 0}
    for p in posts:
        r = requests.post(_url("card_fixes"), headers=_headers("return=minimal"), json=p, timeout=TIMEOUT)
        if r.status_code == 409:
            counts["conflict"] += 1  # another fix for the card is already open (the cloud job made one meanwhile)
            continue
        if not r.ok:
            sys.exit(f"고칠 안 넣기 실패 {r.status_code}: {r.text[:300]}")
        counts[p["status"]] += 1
    return {**counts, "missing": len(set(rows) - {p["card_id"] for p in posts})}


def main(argv: list[str]) -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("check-batch")
    s.add_argument("rule", choices=RULES)
    s.add_argument("part")
    s.add_argument("n", type=int)
    s.add_argument("prefix")
    s.add_argument("--ecdict")
    s.add_argument("--korean", action="store_true")
    s = sub.add_parser("save-reviews")
    s.add_argument("batch")
    s.add_argument("verdicts")
    for name in ("decide", "apply"):
        sub.add_parser(name).add_argument("part")
    for name in ("fix-batch", "option-batch"):
        s = sub.add_parser(name)
        s.add_argument("part")
        s.add_argument("n", type=int)
        s.add_argument("out")
        if name == "fix-batch":
            s.add_argument("--korean", action="store_true")
    s = sub.add_parser("sweep-batch")
    s.add_argument("rule")
    s.add_argument("since")
    s.add_argument("n", type=int)
    s.add_argument("out")
    s = sub.add_parser("save-fixes")
    s.add_argument("batch")
    s.add_argument("fixed")
    s.add_argument("skipped")
    a = p.parse_args(argv)
    if getattr(a, "part", ALL).strip(ALL):
        sys.exit(f"몫은 {ALL} 중 글자들")

    def load(path: str):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    if a.cmd == "check-batch":
        result = check_batch(a.rule, a.part, a.n, a.prefix, a.ecdict, a.korean)
    elif a.cmd == "save-reviews":
        result = save_reviews(load(a.batch), load(a.verdicts))
    elif a.cmd == "decide":
        result = decide(a.part)
    elif a.cmd == "apply":
        result = apply(a.part)
    elif a.cmd == "fix-batch":
        result = fix_batch(a.part, a.n, a.out, a.korean)
    elif a.cmd == "option-batch":
        result = option_batch(a.part, a.n, a.out)
    elif a.cmd == "sweep-batch":
        result = sweep_batch(a.rule, a.since, a.n, a.out)
    else:
        result = save_fixes(load(a.batch), load(a.fixed), load(a.skipped))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()  # a local run; the cloud run's key comes from the environment (db/cards_db.py)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main(sys.argv[1:])
