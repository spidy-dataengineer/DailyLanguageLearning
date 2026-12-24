"""The English and Chinese explanations of the cards (`card_explanations`, docs/explanation.md) and their three checks.

The explanation job runs from here: pick cards to write, save what the writers wrote, hand rows to the three
checkers, save their verdicts, confirm the rows all three passed. The database is the job's only state, so a run
that stops picks up where it left off. Prints counts and refusals, never the key or the explanation text.

A card's part is the last character of its id (`0`-`f`); a command given `0123` works on those four parts.
    python -m db.explanations_db status [part]
    python -m db.explanations_db write-batch <part> <n> <out.json> [--ecdict ecdict.csv]
    python -m db.explanations_db fix-batch <part> <n> <out.json> [--ecdict ecdict.csv]
    python -m db.explanations_db check-batch <rule> <part> <n> <out.json> [--ecdict ecdict.csv]
    python -m db.explanations_db save <batch.json> <written.json>
    python -m db.explanations_db save-reviews <batch.json> <verdicts.json>
    python -m db.explanations_db confirm [part]
A Korean card has an English and a Chinese explanation: `--korean en` or `--korean zh` on status, write-batch,
fix-batch, check-batch and confirm works on that one. Without it a command sees English and Chinese cards only.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys

import requests

from content import sources
from content.dedup import _ko_keys
from content.explanation_check import check_explanation
from db.cards_db import TIMEOUT, _get_all, _headers, _url, _when

EXPLAIN = {"en": "zh", "zh": "en"}  # card language → explanation language
RULES = ("AI-사전", "AI-원어민", "AI-되옮김")
# A row that fails its check and fails again after one fix goes to the owner (handoff-company.md 병렬 방식).
MAX_ROUNDS = 2
OLD_RUN = "ai3-2026-12-09"  # the old cards' own three-checker check, run on their Korean side
ALL = "0123456789abcdef"
CARD_SELECT = "id,lang,level,style,expression,meaning_ko,example,example2,usage_note,options,card_explain_source"
ROW_SELECT = "card_id,lang,meaning,example,example2,usage_note,options,writer_note,source_md5,confirmed_at,updated_at"
WRITTEN = ("meaning", "example", "example2", "usage_note", "options", "writer_note")
SHOWN = ("meaning", "example", "example2", "options")  # what the back-translating checker reads first
CUT = 200  # characters kept of one dictionary entry
KST = dt.timezone(dt.timedelta(hours=9))
KO_DAYS = 14
KO_CHECKED = dt.datetime(2026, 12, 23, 23, tzinfo=dt.timezone.utc)  # 08:00 KST; the cards made from this morning on are not checked yet


def _part(column: str, part: str) -> dict:
    if set(part) >= set(ALL):
        return {}
    return {"or": "(" + ",".join(f"{column}.like.*{d}" for d in part) + ")"}


def _langs(korean) -> str:
    return "eq.ko" if korean else "in.(en,zh)"


def _cards(korean) -> dict:
    """The filter on `cards`. Every Korean card was checked once by 2026-12-24, so the daily runs read only those added
    or changed lately, not all 13,000 again (Supabase counts every byte sent)."""
    if not korean:
        return {"lang": _langs(korean)}
    since = max(dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=KO_DAYS), KO_CHECKED)
    return {"lang": _langs(korean), "updated_at": f"gte.{since.strftime('%Y-%m-%dT%H:%M:%SZ')}"}


def _of_cards(korean) -> dict:
    """Keeps a card_* table's rows to those cards; the select needs `cards!inner(lang)`."""
    return {f"cards.{k}": v for k, v in _cards(korean).items()}


def load(part: str, korean: str = "") -> tuple[list[dict], dict[str, dict], dict[str, list[dict]]]:
    """The part's cards in use, their explanation rows by card id, and the verdicts on those rows by card id.
    English and Chinese cards have one explanation language each, and for Korean cards `korean` picks one, so a card
    has at most one row."""
    cards = _get_all("cards", {"select": CARD_SELECT, "archived_at": "is.null", "order": "id", **_cards(korean),
                               **_part("id", part)})
    rows = {r["card_id"]: r for r in _get_all("card_explanations", {
        "select": ROW_SELECT + ",cards!inner(lang)", "order": "card_id", **_of_cards(korean),
        **({"lang": f"eq.{korean}"} if korean else {}), **_part("card_id", part)})}
    reviews: dict[str, list[dict]] = {}
    for lang in [korean] if korean else EXPLAIN.values():
        for r in _get_all("card_reviews", {"select": "card_id,rule,verdict,reason,reviewed_at,cards!inner(lang)",
                                           "run": f"like.ai3-{lang}-*", "order": "id", **_of_cards(korean),
                                           **_part("card_id", part)}):
            reviews.setdefault(r["card_id"], []).append(r)
    return cards, rows, reviews


def current(row: dict, reviews: list[dict]) -> dict[str, dict]:
    """The verdicts given to the row's text as it is now, by rule. A verdict older than the last change is not."""
    since = _when(row["updated_at"])
    return {r["rule"]: r for r in reviews if _when(r["reviewed_at"]) > since}


def row_state(row: dict, reviews: list[dict], source: str) -> str:
    """stale (the card changed after the text was written), done (confirmed), check (a checker has not judged this
    text), confirm (all three passed), fix, or owner (failed again after its fix)."""
    if row["source_md5"] != source:
        return "stale"
    if row["confirmed_at"]:
        return "done"
    now = current(row, reviews)
    if len(now) < len(RULES):
        return "check"
    if all(r["verdict"] == "pass" for r in now.values()):
        return "confirm"
    return "owner" if sum(r["rule"] == RULES[0] for r in reviews) >= MAX_ROUNDS else "fix"


def write_order(cards: list[dict], rows: dict[str, dict], ready: set[str]) -> list[dict]:
    """Cards to write: those `ready` without a row or with a row gone stale, the stale ones first."""
    todo = [c for c in cards if c["id"] in ready and (
        c["id"] not in rows or rows[c["id"]]["source_md5"] != c["card_explain_source"])]
    return sorted(todo, key=lambda c: (c["id"] not in rows, c["id"]))


def ready_cards(verdicts: list[dict], fixes: list[dict]) -> set[str]:
    """Cards the old-card check is done with (handoff-company.md, owner's decision 12-10: check, fix, then explain):
    all three checkers passed them as they were, or an `AI-` fix was written to them; and no fix is waiting. The fix
    job changes meaning_ko and usage_note, which the stamp leaves out, so explaining earlier would go stale unseen."""
    passed: dict[str, set[str]] = {}
    for r in verdicts:
        if r["verdict"] == "pass":
            passed.setdefault(r["card_id"], set()).add(r["rule"])
    done = {i for i, rules in passed.items() if rules >= set(RULES)}
    done |= {f["card_id"] for f in fixes if f["status"] == "applied" and f["rules"].startswith("AI-")}
    return done - {f["card_id"] for f in fixes if f["status"] in ("proposed", "approved")}


def _ready(part: str, korean: str = "") -> set[str]:
    verdicts = _get_all("card_reviews", {"select": "card_id,rule,verdict,cards!inner(lang)", "run": f"eq.{OLD_RUN}",
                                         "order": "id", **_of_cards(korean), **_part("card_id", part)})
    fixes = _get_all("card_fixes", {"select": "card_id,rules,status", "order": "id", **_part("card_id", part)})
    return ready_cards(verdicts, fixes)


def write_candidates(part: str, korean: str = "") -> list[dict]:
    cards, rows, _ = load(part, korean)
    return write_order(cards, rows, _ready(part, korean))


# --- batch files ------------------------------------------------------------------------------------------------

def _variants(word: str) -> list[str]:
    w = word.strip().lower()
    return [w] + [w[len(p):] for p in ("to ", "a ", "an ", "the ") if w.startswith(p)]


def _ecdict(keys: set[str], path: str) -> dict[str, str]:
    """ECDICT's Chinese senses (`translation`) of the given lowercase words. Senses marked [网络] are weak."""
    found: dict[str, str] = {}
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.reader(f):
            word = row[0].lower()
            if word in keys and word not in found:
                found[word] = row[3].replace("\\n", "; ").replace("\n", "; ")[:CUT]
    return found


def _krdict() -> dict[str, list[dict]]:
    """한국어기초사전's entries by spelling, read with and without their ( ) part (간(이) 떨어지다)."""
    found: dict[str, list[dict]] = {}
    for e in sources.krdict_entries():
        for k in _ko_keys(e["word"]):
            found.setdefault(k, []).append(e)
    return found


def _korean_senses(word: str, krdict: dict[str, list[dict]]) -> str:
    """Each homonym's pronunciation, definition and English / Chinese words. The file holds an entry's first sense."""
    entries = {id(e): e for k in sorted(_ko_keys(word)) for e in krdict.get(k, [])}.values()
    return " | ".join(f"[{e['pron']}] {e['ko_def'][:80]} ({e['en']} / {e['zh']})" for e in entries)[:3 * CUT]


def _with_dictionary(cards: list[dict], ecdict: str | None) -> None:
    """Adds `dictionary` {word: senses} for each card's expression and wrong options: CC-CEDICT's English senses for
    Chinese cards, ECDICT's Chinese senses for English cards, 한국어기초사전 for Korean cards (docs/explanation.md 기준
    사전). "" = not there."""
    words = {c["id"]: [c["expression"]] + [o[0] for o in c.get("options") or []] for c in cards}
    english = {k for c in cards if c["lang"] == "en" for w in words[c["id"]] for k in _variants(w)}
    if english and not ecdict:
        sys.exit("영어 카드가 있어 --ecdict <ecdict.csv 경로> 필요")
    found = _ecdict(english, ecdict) if english else {}
    krdict = _krdict() if any(c["lang"] == "ko" for c in cards) else {}
    for c in cards:
        if c["lang"] == "ko":
            c["dictionary"] = {w: _korean_senses(w, krdict) for w in words[c["id"]]}
        elif c["lang"] == "zh":
            c["dictionary"] = {w: "; ".join(f"[{e['pinyin']}] {'/'.join(e['meanings'])}"
                                            for e in sources.cedict_readings(w))[:CUT] for w in words[c["id"]]}
        else:
            c["dictionary"] = {w: next((found[k] for k in _variants(w) if k in found), "") for w in words[c["id"]]}


def _card(c: dict, note: bool) -> dict:
    keys = ("id", "lang", "level", "style", "expression", "meaning_ko", "example", "example2") + (
        ("usage_note",) if note else ()) + ("options",)
    return {**{k: c[k] for k in keys}, "source": c["card_explain_source"]}


def _dump(path: str, data) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def export_write(path: str, cards: list[dict], ecdict: str | None, korean: str = "") -> int:
    """A writer's batch: each card with its Korean note and dictionary senses."""
    out = [_card(c, note=True) for c in cards]
    _with_dictionary(out, ecdict)
    _dump(path, {"kind": "write", "explain": korean, "cards": out})
    return len(out)


def export_fix(path: str, part: str, n: int, ecdict: str | None, korean: str = "") -> int:
    """A writer's batch of rows to fix: the card, the text as it is and why the checkers failed it."""
    cards, rows, reviews = load(part, korean)
    out = []
    for c in cards:
        row = rows.get(c["id"])
        if row and len(out) < n and row_state(row, reviews.get(c["id"], []), c["card_explain_source"]) == "fix":
            reasons = [f"{r['rule']}: {r['reason']}" for r in current(row, reviews[c["id"]]).values()
                       if r["verdict"] != "pass"]
            out.append({**_card(c, note=True), "explanation": {f: row[f] for f in WRITTEN}, "reasons": reasons})
    _with_dictionary(out, ecdict)
    _dump(path, {"kind": "fix", "explain": korean, "cards": out})
    return len(out)


def export_check(path: str, rule: str, part: str, n: int, ecdict: str | None, korean: str = "") -> int:
    """A checker's batch: rows whose current text `rule` has not judged. The back-translating checker also gets
    `<out>.blind.json` with the explanation alone, to translate before it opens the cards."""
    cards, rows, reviews = load(part, korean)
    out = []
    for c in cards:
        row = rows.get(c["id"])
        if (row and len(out) < n and row_state(row, reviews.get(c["id"], []), c["card_explain_source"]) == "check"
                and rule not in current(row, reviews.get(c["id"], []))):
            out.append({**_card(c, note=False), "explanation": {f: row[f] for f in WRITTEN},
                        "updated_at": row["updated_at"]})
    if rule == "AI-사전":
        _with_dictionary(out, ecdict)
    _dump(path, {"kind": "check", "rule": rule, "explain": korean, "cards": out})
    if rule == "AI-되옮김":
        _dump(path[:-len(".json")] + ".blind.json" if path.endswith(".json") else path + ".blind",
              [{"id": c["id"], "back_translate_into": c["lang"], **{f: c["explanation"][f] for f in SHOWN}}
               for c in out])
    return len(out)


# --- writes -----------------------------------------------------------------------------------------------------

def _clean(value):
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def _ids(ids) -> dict:
    return {"card_id": f"in.({','.join(ids)})"}


def save(batch: dict, written: list[dict]) -> dict:
    """Upserts the explanations that pass the mechanical check. The trigger stamps each row with the card as it is at
    that moment; a row whose stamp differs from the card the writer read was written for an older card, so its stamp
    is put back to the card the text was written from, which makes it stale and the next write batch takes it."""
    cards = {c["id"]: c for c in batch["cards"]}
    good: dict[str, dict] = {}
    refused = []
    for exp in written:
        card = cards.get(exp.get("card_id"))
        why = f"{exp.get('card_id')}: 묶음에 없는 카드" if card is None else check_explanation(exp, card)
        if why:
            refused.append(why)
        else:
            good[card["id"]] = exp
    changed = []
    if good:
        rows = [{"card_id": i, "lang": batch.get("explain") or EXPLAIN[cards[i]["lang"]],
                 **{f: _clean(e.get(f)) if f == "options" else _clean(e.get(f) or "") for f in WRITTEN}}
                for i, e in good.items()]
        r = requests.post(_url("card_explanations"), headers=_headers("resolution=merge-duplicates,return=representation"),
                          params={"on_conflict": "card_id,lang", "select": "card_id,lang,source_md5"}, json=rows,
                          timeout=TIMEOUT)
        if not r.ok:
            sys.exit(f"설명 넣기 실패 {r.status_code}: {r.text[:300]}")
        for row in r.json():
            if row["source_md5"] != cards[row["card_id"]]["source"]:
                changed.append(row["card_id"])
                p = requests.patch(_url("card_explanations"), headers=_headers("return=minimal"), timeout=TIMEOUT,
                                   params={"card_id": f"eq.{row['card_id']}", "lang": f"eq.{row['lang']}"},
                                   json={"source_md5": cards[row["card_id"]]["source"]})
                p.raise_for_status()
    return {"saved": len(good) - len(changed), "card_changed_meanwhile": len(changed), "refused": refused,
            "missing": len(set(cards) - set(good) - {e.get("card_id") for e in written})}


def save_reviews(batch: dict, verdicts: list[dict]) -> dict:
    """Adds one checker's verdicts. Refuses a verdict on a row that changed since the batch was made or that this
    checker already judged."""
    rule = batch["rule"]
    exported = {c["id"]: c for c in batch["cards"]}
    if not exported:
        return {"saved": 0, "refused": []}
    rows = {r["card_id"]: r for r in _get_all("card_explanations", {
        "select": "card_id,lang,updated_at", **({"lang": f"eq.{batch['explain']}"} if batch.get("explain") else {}),
        **_ids(exported)})}
    judged = {r["card_id"] for r in _get_all("card_reviews", {"select": "card_id,run,reviewed_at",
                                                              "rule": f"eq.{rule}", **_ids(exported)})
              if r["card_id"] in rows and r["run"].startswith(f"ai3-{rows[r['card_id']]['lang']}-")
              and _when(r["reviewed_at"]) > _when(rows[r["card_id"]]["updated_at"])}
    today = dt.datetime.now(KST).date().isoformat()
    out, refused, seen = [], [], set()
    for v in verdicts:
        card_id, verdict, reason = v.get("card_id"), v.get("verdict"), (v.get("reason") or "").strip()
        row = rows.get(card_id)
        if card_id not in exported or row is None:
            why = "묶음에 없는 카드"
        elif verdict not in ("pass", "fail", "unsure"):
            why = f"판정 값 {verdict!r}"
        elif verdict != "pass" and not reason:
            why = "fail·unsure 인데 이유 없음"
        elif row["updated_at"] != exported[card_id]["updated_at"]:
            why = "판정하는 사이 설명이 바뀜"
        elif card_id in judged or card_id in seen:
            why = "이미 판정함"
        else:
            seen.add(card_id)
            out.append({"card_id": card_id, "rule": rule, "verdict": verdict,
                        "reason": "" if verdict == "pass" else reason, "run": f"ai3-{row['lang']}-{today}"})
            continue
        refused.append(f"{card_id}: {why}")
    if out:
        r = requests.post(_url("card_reviews"), headers=_headers("return=minimal"), json=out, timeout=TIMEOUT)
        if not r.ok:
            sys.exit(f"판정 넣기 실패 {r.status_code}: {r.text[:300]}")
    return {"saved": len(out), "refused": refused, "missing": len(set(exported) - seen - judged)}


def confirm(part: str, korean: str = "") -> int:
    """Sets confirmed_at on the rows all three checkers passed as they are now. A row changed meanwhile is left."""
    cards, rows, reviews = load(part, korean)
    done = 0
    for c in cards:
        row = rows.get(c["id"])
        if row and row_state(row, reviews.get(c["id"], []), c["card_explain_source"]) == "confirm":
            r = requests.patch(_url("card_explanations"), headers=_headers("return=representation"), timeout=TIMEOUT,
                               params={"card_id": f"eq.{row['card_id']}", "lang": f"eq.{row['lang']}",
                                       "updated_at": f"eq.{row['updated_at']}", "select": "card_id"},
                               json={"confirmed_at": dt.datetime.now(dt.timezone.utc).isoformat()})
            r.raise_for_status()
            done += bool(r.json())
    return done


def status(part: str, korean: str = "") -> dict:
    """How many cards stand where, by explanation language; `check` also by the checker still to judge. `write` cards
    are ready to explain, `wait` ones wait for the old-card check."""
    cards, rows, reviews = load(part, korean)
    ready = _ready(part, korean)
    out: dict[str, dict[str, int]] = {}
    for c in cards:
        row = rows.get(c["id"])
        if row is None:
            state = "write" if c["id"] in ready else "wait"
        else:
            state = row_state(row, reviews.get(c["id"], []), c["card_explain_source"])
        counts = out.setdefault(korean or EXPLAIN[c["lang"]], {})
        counts[state] = counts.get(state, 0) + 1
        if state == "check":
            for rule in set(RULES) - set(current(row, reviews.get(c["id"], []))):
                counts[f"check {rule}"] = counts.get(f"check {rule}", 0) + 1
    return out


def main(argv: list[str]) -> None:
    p = argparse.ArgumentParser(prog="python -m db.explanations_db")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("status", "confirm"):
        s = sub.add_parser(name)
        s.add_argument("part", nargs="?", default=ALL)
        s.add_argument("--korean", choices=("en", "zh"), default="")
    for name in ("write-batch", "fix-batch", "check-batch"):
        s = sub.add_parser(name)
        if name == "check-batch":
            s.add_argument("rule", choices=RULES)
        s.add_argument("part")
        s.add_argument("n", type=int)
        s.add_argument("out")
        s.add_argument("--ecdict")
        s.add_argument("--korean", choices=("en", "zh"), default="")
    for name, second in (("save", "written"), ("save-reviews", "verdicts")):
        s = sub.add_parser(name)
        s.add_argument("batch")
        s.add_argument(second)
    a = p.parse_args(argv)
    if getattr(a, "part", ALL).strip(ALL):
        sys.exit(f"몫은 {ALL} 중 글자들")
    if a.cmd == "status":
        result = status(a.part, a.korean)
    elif a.cmd == "confirm":
        result = {"confirmed": confirm(a.part, a.korean)}
    elif a.cmd == "write-batch":
        result = {"cards": export_write(a.out, write_candidates(a.part, a.korean)[:a.n], a.ecdict, a.korean)}
    elif a.cmd == "fix-batch":
        result = {"cards": export_fix(a.out, a.part, a.n, a.ecdict, a.korean)}
    elif a.cmd == "check-batch":
        result = {"cards": export_check(a.out, a.rule, a.part, a.n, a.ecdict, a.korean)}
    else:
        with open(a.batch, encoding="utf-8") as f, open(getattr(a, "written", None) or a.verdicts, encoding="utf-8") as g:
            batch, given = json.load(f), json.load(g)
        result = save(batch, given) if a.cmd == "save" else save_reviews(batch, given)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main(sys.argv[1:])
