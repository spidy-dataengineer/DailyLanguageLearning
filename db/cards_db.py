"""The quiz app's card database (Supabase), the cards' source since 2026-11-10.

New cards go here first; the Notion page made after it is a backup, linked in `card_backups`. The app repo's
daily job keeps Notion following the database (language-quiz `docs/db-source-plan.md`).

The cloud routine sends no key: its environment holds the secret key as a network secret and adds the `apikey`
header on the way out, so the run never sees it. A local run reads SUPABASE_SERVICE_KEY from `.env` instead.
"""
from __future__ import annotations

import datetime as dt
import os
import re

import requests

from constants import STYLES, SUPABASE_URL
from content.options_check import option_key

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
    """Every card of the language still in use, in the shape dedup and the candidate lists read."""
    rows = _get_all("cards", {"select": "expression,level,origin,source_url", "lang": f"eq.{lang}",
                              "archived_at": "is.null", "order": "id"})
    return [{"expression": r["expression"], "level": r["level"], "source": r["origin"] or "",
             "source_url": r["source_url"]} for r in rows]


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
        "style": item.get("style") if item.get("style") in STYLES else "",
        "level": item.get("level") or "",
        "origin": item.get("source") or "",
        "source_url": item.get("source_url"),
        "audio_url": audio_url,
        "added_on": today.isoformat(),
        "options": options,
    }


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


def cards_by_id(ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    r = requests.get(_url("cards"), headers=_headers(), timeout=TIMEOUT, params={
        "select": "id,lang,expression,meaning_ko,example", "id": f"in.({','.join(ids)})"})
    r.raise_for_status()
    return {c["id"]: c for c in r.json()}


# Words learners starred among a question's wrong options (app 다른 보기, table option_stars since 2026-12-15). The
# morning routine makes them cards (owner 2026-12-16 "매일 작업이 카드로 만드는것도 허락"); once a card teaches the
# word, the learners' stars move to that card, so their 단어장 shows it as a full card. The key is the app's own
# (src/App.tsx cardOf): the expression trimmed and lowercased.
STARRED_MAX = 10


def _word_key(expression: str) -> str:
    return expression.strip().lower()


def starred_words(stars: list[dict], saved: list[str], levels: dict[str, str], n: int = STARRED_MAX) -> list[dict]:
    """The starred words no saved card teaches yet (same or nearly the same expression), the most learners first:
    expression, meaning_ko, learners, and the level of the card the word was a wrong option on."""
    from content.dedup import similar_to_any  # local, as in notion_io.fetch
    taught = {_word_key(e) for e in saved}
    words: dict[str, dict] = {}
    for s in stars:
        key = _word_key(s["expression"])
        if key not in words:
            if key in taught or similar_to_any(s["expression"], saved):
                continue
            words[key] = {"expression": s["expression"].strip(), "meaning_ko": s["meaning_ko"], "learners": 0,
                          "level": levels.get(s["card_id"])}
        words[key]["learners"] += 1
    return sorted(words.values(), key=lambda w: -w["learners"])[:n]


def starred_candidates(lang: str, saved: list[str]) -> list[dict]:
    stars = _get_all("option_stars", {"select": "expression,meaning_ko,card_id", "lang": f"eq.{lang}",
                                      "order": "created_at"})
    ids = sorted({s["card_id"] for s in stars})
    levels = {}
    for i in range(0, len(ids), 100):
        levels.update({c["id"]: c["level"] for c in _get_all("cards", {
            "select": "id,level", "id": f"in.({','.join(ids[i:i + 100])})", "order": "id"})})
    return starred_words(stars, saved, levels)


def move_stars(lang: str) -> int:
    """Moves each learner's star on a word that a card in use now teaches from option_stars to that card
    (card_stars). Returns how many stars moved. A star whose move failed stays and moves on the next run."""
    stars = _get_all("option_stars", {"select": "player_id,expression", "lang": f"eq.{lang}", "order": "created_at"})
    if not stars:
        return 0
    card_of: dict[str, str] = {}
    for c in _get_all("cards", {"select": "id,expression", "lang": f"eq.{lang}", "archived_at": "is.null",
                                "order": "id"}):
        card_of.setdefault(_word_key(c["expression"]), c["id"])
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
    rows = _get_all("cards", {"select": "id,lang,level,style,expression,updated_at," + ",".join(FIX_FIELDS),
                              "id": f"in.({','.join(ids)})", "archived_at": "is.null"})
    return {c["id"]: c for c in rows}


def update_card(card_id: str, expression: str, change: dict) -> bool:
    """Writes the changed fields if the card still has that expression; False when it changed meanwhile."""
    r = requests.patch(_url("cards"), headers=_headers("return=representation"), timeout=TIMEOUT,
                       params={"id": f"eq.{card_id}", "expression": f"eq.{expression}", "select": "id"}, json=change)
    r.raise_for_status()
    return bool(r.json())
