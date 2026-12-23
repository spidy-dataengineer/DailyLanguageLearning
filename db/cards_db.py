"""The quiz app's card database (Supabase), the cards' source since 2026-11-10.

New cards go here first; the Notion page made after it is a backup, linked in `card_backups`. The app repo's
daily job keeps Notion following the database (language-quiz `docs/db-source-plan.md`).

The cloud routine sends no key: its environment holds the secret key as a network secret and adds the `apikey`
header on the way out, so the run never sees it. A local run reads SUPABASE_SERVICE_KEY from `.env` instead.
"""
from __future__ import annotations

import datetime as dt
import os
import random
import re

import requests

from constants import KO_STYLES, STYLES, SUPABASE_URL
from content.options_check import MOST_USES, option_key

PAGE = 1000
TIMEOUT = 30
# What the morning job may rewrite on a saved card the daily review failed (fix-cards). The expression, level and
# style stay: learners' progress and the level mix hang on them.
FIX_FIELDS = ("meaning_ko", "example", "example_ko", "example2", "example2_ko", "usage_note", "options", "content_flag")


def _headers(prefer: str | None = None) -> dict:
    h = {"Content-Type": "application/json"}
    if os.environ.get("SUPABASE_SERVICE_KEY"):
        h["apikey"] = os.environ["SUPABASE_SERVICE_KEY"]
    if prefer:
        h["Prefer"] = prefer
    return h


def _url(table: str) -> str:
    return f"{SUPABASE_URL}/rest/v1/{table}"


def _get_all(table: str, params: dict) -> list[dict]:
    rows, offset = [], 0
    while True:
        r = requests.get(_url(table), headers=_headers(), timeout=TIMEOUT,
                         params={**params, "limit": PAGE, "offset": offset})
        r.raise_for_status()
        page = r.json()
        rows += page
        if len(page) < PAGE:
            return rows
        offset += PAGE


def reachable() -> dict:
    """One small read: whether the database answers and accepts the key, without printing anything secret."""
    r = requests.get(_url("cards"), headers=_headers(), params={"select": "id", "limit": 1}, timeout=TIMEOUT)
    return {"ok": r.ok, "status": r.status_code}


def saved_rows(lang: str) -> list[dict]:
    """Every card of the language, in the shape dedup and the candidate lists read. A card taken out (archived_at) is
    here too, so its word is not made again; without level and source, so the level mix counts only cards in use."""
    rows = _get_all("cards", {"select": "expression,level,origin,source_url,archived_at", "lang": f"eq.{lang}",
                              "order": "id"})
    return [{"expression": r["expression"], "level": "" if r["archived_at"] else r["level"],
             "source": "" if r["archived_at"] else r["origin"] or "", "source_url": r["source_url"]} for r in rows]


def card_row(item: dict, lang: str, options: list | None, audio_url: str | None, today: dt.date) -> dict:
    """A card as the `cards` table holds it. `source` (the name learners see) is made from `origin` by the
    table's trigger, and `id` by its default."""
    return {
        "lang": lang,
        "expression": (item.get("expression") or "").strip(),
        "meaning_ko": item.get("meaning_ko") or "",
        "example": item.get("example") or "",
        "example_ko": item.get("example_ko") or "",
        "example2": item.get("example2") or "",
        "example2_ko": item.get("example2_ko") or "",
        "pronunciation": item.get("pronunciation") or "",
        "usage_note": item.get("usage_note") or "",
        "style": item.get("style") if item.get("style") in (KO_STYLES if lang == "ko" else STYLES) else "",
        "level": item.get("level") or "",
        "origin": item.get("source") or "",
        "source_url": item.get("source_url"),
        "audio_url": audio_url,
        "added_on": today.isoformat(),
        "options": options,
        # Korean only: the column came with Korean cards (language-quiz supabase/2026-12-17-korean-cards.sql)
        **({"example_form": (item.get("example_form") or "").strip()} if lang == "ko" else {}),
    }


def insert_explanations(card_id: str, explanations: dict) -> None:
    """A Korean card's English and Chinese explanations ({lang: {meaning, example, example2, usage_note, options}}),
    written with the card. The table stamps each row with the card as it is now."""
    rows = [{"card_id": card_id, "lang": lang, "writer_note": "",
             **{k: exp.get(k) or ("" if k != "options" else None) for k in ("meaning", "example", "example2",
                                                                           "usage_note", "options")}}
            for lang, exp in explanations.items()]
    r = requests.post(_url("card_explanations"), headers=_headers("return=minimal"), json=rows, timeout=TIMEOUT)
    r.raise_for_status()


def insert_card(row: dict) -> str:
    """Adds the card and returns the id the database gave it."""
    r = requests.post(_url("cards"), headers=_headers("return=representation"), params={"select": "id"},
                      json=row, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()[0]["id"]


def record_backup(card_id: str, notion_page_id: str) -> None:
    r = requests.post(_url("card_backups"), headers=_headers("return=minimal"), timeout=TIMEOUT, json={
        "card_id": card_id, "notion_page_id": notion_page_id,
        "backed_up_at": dt.datetime.now(dt.timezone.utc).isoformat()})
    r.raise_for_status()


def missing_options(lang: str, n: int) -> list[dict]:
    """Cards with no written wrong options yet, newest first, with what writing them needs."""
    r = requests.get(_url("cards"), headers=_headers(), timeout=TIMEOUT, params={
        "select": "id,expression,meaning_ko,example,example_ko,style,level", "lang": f"eq.{lang}",
        "options": "is.null", "archived_at": "is.null", "order": "added_on.desc.nullslast,id", "limit": n})
    r.raise_for_status()
    return r.json()


def option_uses(lang: str) -> dict[str, int]:
    """How many cards of the language each written wrong option is on, by `option_key` (docs/card-quality.md 오답-08)."""
    counts: dict[str, int] = {}
    for r in _get_all("cards", {"select": "options", "lang": f"eq.{lang}", "options": "not.is.null",
                                "archived_at": "is.null", "order": "id"}):
        for expression, _ in r["options"]:
            counts[option_key(expression)] = counts.get(option_key(expression), 0) + 1
    return counts


def option_pool(kind: str, level: str = "", n: int = 80) -> list[dict]:
    """Saved Korean cards of one kind (and level) that can still be a wrong option (under the limit), least used first:
    the bulk fill takes options from them once the common ones are used up (12-19). Cards used equally often come in a
    new mixed order each call, so lanes running side by side do not all take the same first ones."""
    uses = option_uses("ko")
    rows = _get_all("cards", {"select": "expression,meaning_ko,level", "lang": "eq.ko", "style": f"eq.{kind}",
                              "archived_at": "is.null", "order": "id"})
    pool = [{"expression": r["expression"], "meaning_ko": r["meaning_ko"], "level": r["level"],
             "uses": uses.get(option_key(r["expression"]), 0)} for r in rows if not level or r["level"] == level]
    random.shuffle(pool)
    return sorted((p for p in pool if p["uses"] < MOST_USES["ko"]), key=lambda p: p["uses"])[:n]


def cards_by_id(ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    r = requests.get(_url("cards"), headers=_headers(), timeout=TIMEOUT, params={
        "select": "id,lang,expression,meaning_ko,example", "id": f"in.({','.join(ids)})"})
    r.raise_for_status()
    return {c["id"]: c for c in r.json()}


# Words learners starred among a question's wrong options (app 다른 보기, table option_stars since 2026-12-15). The
# morning routine makes them cards, about 10 a day (owner 2026-12-16 "매일 작업이 카드로 만드는것도 허락", "하루
# 10장정도"). A star moves to a card (card_stars, so the 단어장 shows the full card) only after the routine judged that
# the card teaches the sense the option showed: a word of several senses must not land on a card of another (owner
# 2026-12-16 "그렇게 하자"; pick up "태우러 가다" vs a card on "감지하다"). Each judgment is a card_reviews row, rule
# "star-link:<key>", run "star-link-<lang>-<date>": pass moves the stars, fail leaves them as words, and neither is asked
# again until that card changes. The key is the expression trimmed and lowercased.
STARRED_MAX = 10
STAR_RULE = "star-link:"


def _word_key(expression: str) -> str:
    return expression.strip().lower()


def starred_words(stars: list[dict], saved: list[str], levels: dict[str, str], judged: set[str],
                  taught: dict[str, dict], n: int = STARRED_MAX) -> dict[str, list[dict]]:
    """The starred words still to settle, the most learners first, up to n of each kind: expression, meaning_ko as the
    option showed it, learners, and the level of the card it was an option on. `new` ones no saved card has, nor
    nearly (a near one stays a word); `taught` ones a card in use has with the same expression (`taught`, by key),
    given with that card so the routine compares the senses. Words in `judged` are settled."""
    from content.dedup import similar_to_any  # local, as in notion_io.fetch
    words: dict[str, dict] = {}
    skip = set(judged)
    for s in stars:
        key = _word_key(s["expression"])
        if key in skip:
            continue
        if key not in words:
            card = taught.get(key)
            if not card and similar_to_any(s["expression"], saved):
                skip.add(key)
                continue
            words[key] = {"expression": s["expression"].strip(), "meaning_ko": s["meaning_ko"], "learners": 0,
                          "level": levels.get(s["card_id"])}
            if card:
                words[key]["card"] = card
        words[key]["learners"] += 1
    ranked = sorted(words.values(), key=lambda w: -w["learners"])
    return {"new": [w for w in ranked if "card" not in w][:n], "taught": [w for w in ranked if "card" in w][:n]}


def _star_judgments(lang: str) -> dict[str, dict]:
    """Starred word key → the card judged for it and the verdict, for judgments made after that card last changed."""
    rows = _get_all("card_reviews", {"select": "card_id,rule,verdict,reviewed_at", "run": f"like.star-link-{lang}-*",
                                     "order": "id"})
    ids = sorted({r["card_id"] for r in rows})
    changed = {}
    for i in range(0, len(ids), 100):
        changed.update({c["id"]: c["updated_at"] for c in _get_all("cards", {
            "select": "id,updated_at", "id": f"in.({','.join(ids[i:i + 100])})", "order": "id"})})
    return {r["rule"][len(STAR_RULE):]: {"card_id": r["card_id"], "verdict": r["verdict"]} for r in rows
            if r["card_id"] in changed and _when(r["reviewed_at"]) > _when(changed[r["card_id"]])}


def starred_candidates(lang: str, saved: list[str]) -> dict[str, list[dict]]:
    stars = _get_all("option_stars", {"select": "expression,meaning_ko,card_id", "lang": f"eq.{lang}",
                                      "order": "created_at"})
    if not stars:
        return {"new": [], "taught": []}
    ids = sorted({s["card_id"] for s in stars})
    levels = {}
    for i in range(0, len(ids), 100):
        levels.update({c["id"]: c["level"] for c in _get_all("cards", {
            "select": "id,level", "id": f"in.({','.join(ids[i:i + 100])})", "order": "id"})})
    keys = {_word_key(s["expression"]) for s in stars}
    taught = {}
    for c in _get_all("cards", {"select": "id,expression,meaning_ko,pronunciation", "lang": f"eq.{lang}",
                                "archived_at": "is.null", "order": "id"}):
        if _word_key(c["expression"]) in keys:
            taught[_word_key(c["expression"])] = c
    return starred_words(stars, saved, levels, set(_star_judgments(lang)), taught)


def judge_stars(lang: str, judgments: list[dict], today: dt.date) -> None:
    """Records the routine's judgments ({card_id, expression, same, reason}): whether that card teaches the starred
    word's sense. A card made from a starred word is judged the same."""
    rows = [{"card_id": j["card_id"], "rule": STAR_RULE + _word_key(j["expression"]),
             "verdict": "pass" if j["same"] else "fail", "reason": j.get("reason") or "",
             "run": f"star-link-{lang}-{today.isoformat()}"} for j in judgments]
    if rows:
        r = requests.post(_url("card_reviews"), headers=_headers("return=minimal"), json=rows, timeout=TIMEOUT)
        r.raise_for_status()


def move_stars(lang: str) -> int:
    """Moves each learner's star on a word judged the same as a card (pass) from option_stars to that card
    (card_stars). Returns how many stars moved. A star whose move failed stays and moves on the next run."""
    stars = _get_all("option_stars", {"select": "player_id,expression", "lang": f"eq.{lang}", "order": "created_at"})
    if not stars:
        return 0
    card_of = {k: j["card_id"] for k, j in _star_judgments(lang).items() if j["verdict"] == "pass"}
    moved = 0
    for s in stars:
        card_id = card_of.get(_word_key(s["expression"]))
        if not card_id:
            continue
        r = requests.post(_url("card_stars"), headers=_headers("resolution=ignore-duplicates,return=minimal"),
                          params={"on_conflict": "player_id,card_id"}, timeout=TIMEOUT,
                          json={"player_id": s["player_id"], "card_id": card_id})
        r.raise_for_status()
        r = requests.delete(_url("option_stars"), headers=_headers("return=minimal"), timeout=TIMEOUT, params={
            "player_id": f"eq.{s['player_id']}", "lang": f"eq.{lang}", "expression": f"eq.{s['expression']}"})
        r.raise_for_status()
        moved += 1
    return moved


def set_options(card_id: str, expression: str, options: list) -> bool:
    """Writes the options if the card still has that expression; False when it changed meanwhile."""
    r = requests.patch(_url("cards"), headers=_headers("return=representation"), timeout=TIMEOUT,
                       params={"id": f"eq.{card_id}", "expression": f"eq.{expression}", "select": "id"},
                       json={"options": options})
    r.raise_for_status()
    return bool(r.json())


def _when(stamp: str) -> dt.datetime:
    """A database timestamp. Python 3.9 reads only 3 or 6 digits after the second."""
    stamp = re.sub(r"\.(\d+)", lambda m: "." + m.group(1)[:6].ljust(6, "0"), stamp.replace("Z", "+00:00"))
    return dt.datetime.fromisoformat(stamp)


def cards_full(ids: list[str]) -> dict[str, dict]:
    """The cards in use with every field fix-cards may change, by id."""
    if not ids:
        return {}
    rows = _get_all("cards", {"select": "id,lang,level,style,expression,updated_at,example_form," + ",".join(FIX_FIELDS),
                              "id": f"in.({','.join(ids)})", "archived_at": "is.null"})
    return {c["id"]: c for c in rows}


def update_card(card_id: str, expression: str, change: dict) -> bool:
    """Writes the changed fields if the card still has that expression; False when it changed meanwhile."""
    r = requests.patch(_url("cards"), headers=_headers("return=representation"), timeout=TIMEOUT,
                       params={"id": f"eq.{card_id}", "expression": f"eq.{expression}", "select": "id"}, json=change)
    r.raise_for_status()
    return bool(r.json())
