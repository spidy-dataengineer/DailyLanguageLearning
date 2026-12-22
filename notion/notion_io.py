"""Notion I/O — Notion API client, schema/init, page layout, audio URLs, fetch + write modes.

Everything that talks to Notion's REST API lives here. See `docs/notion.md` for the data model
(properties, schemas) and `docs/dedup.md` for how this collaborates with `dedup.py`.
"""
from __future__ import annotations

import datetime as dt
import functools
import json
import os
import re
import sys
import unicodedata
from collections import Counter
from urllib.parse import quote

import httpx
import requests
from dotenv import load_dotenv
from notion_client import Client
from notion_client.errors import NotionClientErrorBase
from notion_client.helpers import collect_paginated_api

from content import sources
from constants import (CEFR_FILL, EN_SOURCES, HSK_LEVELS, KO_STYLES, SNS_DAYS, SNS_EN_DB_ID, SNS_TEXT_MAX,
                       SNS_ZH_DB_ID, STYLES, TARGETS, ZH_SOURCES, kst_today, period_labels)
from content.dedup import similar_to_any
from content.card_check import check_card
from content.explanation_check import check_explanation
from content.options_check import check_options, option_key
from db import cards_db
from notify.notify import notify_write

load_dotenv()


def _log(msg: str) -> None:
    print(f"[daily] {msg}", file=sys.stderr)


def _client() -> Client:
    return Client(auth=os.environ["NOTION_TOKEN"])


# --- Notion property helpers -------------------------------------------------

_ds_cache: dict[str, str] = {}


def data_source_id(notion: Client, db_id: str) -> str:
    if db_id not in _ds_cache:
        db = notion.databases.retrieve(database_id=db_id)
        ds_list = db.get("data_sources") or []
        if not ds_list:
            raise SystemExit(f"database {db_id} has no data sources")
        _ds_cache[db_id] = ds_list[0]["id"]
    return _ds_cache[db_id]


def _plain(prop) -> str:
    if not prop:
        return ""
    kind = prop.get("type")
    if kind in ("title", "rich_text"):
        return "".join(t.get("plain_text", "") for t in prop.get(kind, []))
    return ""


def _select_name(prop) -> str:
    if prop and prop.get("type") == "select" and prop.get("select"):
        return prop["select"]["name"]
    return ""


def _rich(text: str):
    return [{"type": "text", "text": {"content": (text or "")[:1900]}}] if text else []


def _due_date(prop):
    d = (prop or {}).get("date")
    return d.get("start") if d else None


def inbox_unprocessed(notion: Client, language: str):
    ds = data_source_id(notion, os.environ["NOTION_DB_ID_INBOX"])
    flt = {"and": [
        {"property": "Processed", "checkbox": {"equals": False}},
        {"property": "Language", "select": {"equals": language}},
    ]}
    rows = collect_paginated_api(notion.data_sources.query, data_source_id=ds, filter=flt)
    out = []
    for r in rows:
        p = r.get("properties", {})
        out.append({
            "inbox_page_id": r["id"],
            "link": (p.get("Link") or {}).get("url") or "",
            "raw_text": _plain(p.get("Raw text")),
            "note": _plain(p.get("Note")),
        })
    return out


def sns_unused(notion: Client, db_id: str, used_urls: set) -> list:
    """Posts the sns-classifier saved in that language's DB in the last SNS_DAYS days that no card cites yet.

    A card made from a post keeps the post's link in `Source URL`, so a used post drops out on its own.
    """
    ds = data_source_id(notion, db_id)
    since = (kst_today() - dt.timedelta(days=SNS_DAYS)).isoformat()
    flt = {"timestamp": "created_time", "created_time": {"on_or_after": since}}
    out = []
    for r in collect_paginated_api(notion.data_sources.query, data_source_id=ds, filter=flt):
        p = r.get("properties", {})
        link = (p.get("Source URL") or {}).get("url")
        if not link or link in used_urls:
            continue
        # The page body holds the post's OCR text and video transcript as code blocks.
        blocks = collect_paginated_api(notion.blocks.children.list, block_id=r["id"])
        body = "\n".join("".join(t["plain_text"] for t in b["code"]["rich_text"]) for b in blocks if b["type"] == "code")
        out.append({
            "link": link,
            "title": _plain(p.get("제목")),
            "summary": _plain(p.get("한글설명")),
            "tags": _plain(p.get("태그")),
            "text": body[:SNS_TEXT_MAX],
        })
    return out


# --- fetch mode --------------------------------------------------------------

def fetch(lang: str) -> None:
    from content.dedup import english_fill, hsk_candidates, wordlist_candidates  # local to avoid touching dedup at module load
    notion = _client()
    today = kst_today().isoformat()
    if lang == "en":
        rows = cards_db.saved_rows("en")
        cefr_quota, basics = english_fill(rows)
        out = {
            "language": "en", "today": today, "target_count": TARGETS["en"],
            "styles": STYLES, "cefr_quota": cefr_quota, "en1_basics": basics,
            "saved_count": len({r["expression"] for r in rows if r["expression"]}),
            "candidates": {
                "cefr": {level: wordlist_candidates(rows, CEFR_FILL[level], n=2 * k) for level, k in cefr_quota.items()},
                "bbc": sources.bbc_six_minute(),
                "bbc_phrases": sources.bbc_the_english_we_speak(),
                "youtube": sources.youtube_channels(),
                "lukes": sources.lukes_english(),
                "tatoeba": sources.tatoeba_samples("eng", n=12),
                "tsl": wordlist_candidates(rows, "TSL"),
                "nawl": wordlist_candidates(rows, "NAWL"),
                "inbox": inbox_unprocessed(notion, "English"),
                "sns": sns_unused(notion, SNS_EN_DB_ID, {r["source_url"] for r in rows if r["source_url"]}),
                "starred": cards_db.starred_candidates("en", [r["expression"] for r in rows if r["expression"]]),
            },
        }
    elif lang == "zh":
        rows = cards_db.saved_rows("zh")
        hsk_quota, hsk = hsk_candidates(rows, TARGETS["zh"])
        hsk = [{**w, "tatoeba": sources.tatoeba_samples("cmn", contains=[w["simplified"]], n=3)} for w in hsk]
        out = {
            "language": "zh", "today": today, "target_count": TARGETS["zh"],
            "hsk_quota": hsk_quota, "styles": STYLES,
            "saved_count": len({r["expression"] for r in rows if r["expression"]}),
            "candidates": {
                "hsk": hsk,
                "inbox": inbox_unprocessed(notion, "Chinese"),
                "sns": sns_unused(notion, SNS_ZH_DB_ID, {r["source_url"] for r in rows if r["source_url"]}),
                "starred": cards_db.starred_candidates("zh", [r["expression"] for r in rows if r["expression"]]),
            },
        }
    elif lang == "ko" and not TARGETS["ko"]:
        out = {"language": "ko", "today": today, "target_count": 0,
               "paused": "Korean cards are being made in one bulk fill: skip Korean today."}
    elif lang == "ko":
        from content.dedup import ko_candidates  # local, as above
        rows = cards_db.saved_rows("ko")
        kinds, word_quota, candidates = ko_candidates(rows, seed=kst_today().toordinal())
        out = {
            "language": "ko", "today": today, "target_count": TARGETS["ko"], "kinds": kinds,
            "word_quota": word_quota, "styles": KO_STYLES,
            "saved_count": len({r["expression"] for r in rows if r["expression"]}),
            "level_counts": dict(Counter(r["level"] for r in rows)),
            "candidates": candidates,
        }
    else:
        raise SystemExit("fetch arg must be 'en', 'zh' or 'ko'")
    print(json.dumps(out, ensure_ascii=False, indent=2))


def fill(lang: str, total: int, below: int) -> None:
    """Material for the one-off fill (2026-12-01 user "batch로 한번 얼추 비슷하게"): `total` cards for the levels with
    fewer than `below` cards — zh the fewest HSK levels as in `fetch`, en EN6/EN7 from the Octanove C1/C2 lists.
    An empty `quota` means those levels are full."""
    from content.dedup import cefr_split, hsk_candidates, wordlist_candidates  # local, as in fetch
    if lang not in ("en", "zh"):
        raise SystemExit("fill arg must be 'en' or 'zh'")
    rows = cards_db.saved_rows(lang)
    if lang == "zh":
        quota, words = hsk_candidates(rows, total, below)
        candidates = [{**w, "tatoeba": sources.tatoeba_samples("cmn", contains=[w["simplified"]], n=3)} for w in words]
    else:
        quota = cefr_split(rows, total, below)
        candidates = {level: wordlist_candidates(rows, CEFR_FILL[level], n=2 * k) for level, k in quota.items()}
    print(json.dumps({"language": lang, "today": kst_today().isoformat(),
                      "level_counts": dict(Counter(r["level"] for r in rows)), "quota": quota,
                      "candidates": candidates}, ensure_ascii=False, indent=2))


def ko_batch(kind: str, n: int, level: str = "", skip_file: str | None = None, part: tuple[int, int] = (1, 1)) -> None:
    """Korean candidates for the one-off bulk fill: up to n unused dictionary entries of one kind (and level), less
    the ones listed in `skip_file` (a JSON array of `word`s the session chose not to make), in `part` (i, k) of k."""
    from content.dedup import ko_pool  # local, as in fetch
    if kind not in ("word", "grammar", "idiom", "proverb"):
        raise SystemExit("ko-batch kind must be word, grammar, idiom or proverb (conversation has no list)")
    rows = cards_db.saved_rows("ko")
    skip = set()
    if skip_file and os.path.exists(skip_file):
        with open(skip_file, encoding="utf-8") as f:
            skip = set(json.load(f))
    print(json.dumps({"kind": kind, "level": level, "part": f"{part[0]}/{part[1]}", "saved_count": len(rows), "skipped": len(skip),
                      "level_counts": dict(Counter(r["level"] for r in rows)),
                      "candidates": ko_pool(rows, kind, n, level, skip, part)}, ensure_ascii=False, indent=2))


def ko_options(kind: str, level: str = "", n: int = 80) -> None:
    """Korean wrong options still under the limit, least used first (cards_db.option_pool)."""
    print(json.dumps({"kind": kind, "level": level, "options": cards_db.option_pool(kind, level, n)},
                     ensure_ascii=False, indent=2))


# --- check mode --------------------------------------------------------------

def check(lang: str, path: str) -> None:
    """Sort candidate expressions (a JSON array of strings or item objects) against the saved rows."""
    from content.dedup import check_candidates
    if lang not in ("en", "zh", "ko"):
        raise SystemExit("check arg must be 'en', 'zh' or 'ko'")
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    cands = [((c.get("expression") if isinstance(c, dict) else c) or "").strip() for c in raw]
    cands = [c for c in cands if c]
    saved = sorted({r["expression"] for r in cards_db.saved_rows(lang) if r["expression"]})
    result = check_candidates(cands, saved)
    if lang == "zh":
        result["dictionary"] = {c: sources.cedict_readings(c) for c in cands}
    if lang == "ko":
        entries = sources.krdict_entries()
        result["dictionary"] = {c: [{k: e[k] for k in ("homonym", "kind", "pos", "level", "pron", "ko_def", "en", "zh")}
                                    for e in entries if e["word"] == c] for c in cands}
    print(json.dumps(result, ensure_ascii=False, indent=2))


# --- audio URLs (pronunciation) ----------------------------------------------

def youglish_url(expr: str, lang: str) -> str:
    """Pronunciation as a YouGlish search link — no file upload, hosting, or API key."""
    return f"https://youglish.com/pronounce/{quote(expr or '')}/{'chinese' if lang == 'zh' else 'english'}"


_AUDIO_CMN = "https://cdn.jsdelivr.net/gh/hugolpz/audio-cmn@master/64k/hsk/cmn-{}.mp3"


@functools.lru_cache(maxsize=None)
def zh_audio_url(word: str) -> str | None:
    """Native-speaker recording from audio-cmn (CC BY-SA) if it covers this word, else None.
    A 200 means the mp3 exists; 403/404 (word not in the set) or a network error -> None, so the
    caller falls back to a YouGlish link. Covers ~80% of single HSK words, fewer multi-char phrases."""
    if not word:
        return None
    url = _AUDIO_CMN.format(quote(word))
    try:
        ok = requests.head(url, timeout=8, allow_redirects=True).status_code == 200
    except requests.RequestException:
        return None
    return url if ok else None


def _audio_block(url: str) -> dict:
    return {"object": "block", "type": "audio", "audio": {"type": "external", "external": {"url": url}}}


_WIKI_UA = {"User-Agent": "DailyLanguageLearning/1.0 (personal language-study project)"}
_COMMONS_API = "https://commons.wikimedia.org/w/api.php"
_AUDIO_EXT = (".ogg", ".oga", ".wav", ".mp3")


def _ascii_pinyin(s: str) -> str:
    """Tone- and separator-free ascii pinyin for matching ('nǐ hǎo · 안녕' -> 'nihao')."""
    return "".join(c for c in unicodedata.normalize("NFKD", s or "") if c.isascii() and c.isalpha()).lower()


def _pinyin_matches(want: str, title: str) -> bool:
    name = re.sub(r"\.(ogg|oga|wav|mp3)$", "", title.split(":", 1)[-1], flags=re.I)
    name = re.sub(r"^\s*zh[-\s_]*", "", name, flags=re.I)
    got = _ascii_pinyin(name)
    return bool(want) and (want == got or (len(want) >= 4 and (want in got or got in want)))


@functools.lru_cache(maxsize=None)
def _commons_audio_url(word: str, pinyin: str) -> str | None:
    """A Wikimedia Commons recording whose filename pinyin matches `pinyin`, so we never attach the
    wrong word's audio. Requires a pinyin to verify against -> returns None without one (safe skip).
    Wikimedia requires a User-Agent and discourages hotlinking; acceptable for a last-resort fallback."""
    want = _ascii_pinyin(pinyin)
    if not word or len(want) < 2:
        return None
    try:
        hits = requests.get(_COMMONS_API, headers=_WIKI_UA, timeout=10, params={
            "action": "query", "list": "search", "srnamespace": "6", "srlimit": "5",
            "format": "json", "srsearch": f"zh pronunciation {word}"}).json()
        titles = [h["title"] for h in hits.get("query", {}).get("search", [])
                  if h["title"].lower().endswith(_AUDIO_EXT) and _pinyin_matches(want, h["title"])]
        if not titles:
            return None
        info = requests.get(_COMMONS_API, headers=_WIKI_UA, timeout=10, params={
            "action": "query", "titles": titles[0], "prop": "imageinfo",
            "iiprop": "url", "format": "json", "redirects": "1"}).json()
        page = next(iter(info["query"]["pages"].values()))
        return page.get("imageinfo", [{}])[0].get("url")
    except (requests.RequestException, ValueError, KeyError, StopIteration):
        return None


def native_audio_url(expr: str, pinyin: str) -> str | None:
    """Native ZH recording: audio-cmn (instant, ~80% single words) -> Wikimedia Commons (pinyin-verified)."""
    return zh_audio_url(expr) or _commons_audio_url(expr, pinyin)


def _audio_credit(url: str) -> tuple[str, str]:
    if "wikimedia.org" in url:
        return "🔊 원어민 발음: Wikimedia Commons (CC BY-SA)", "https://commons.wikimedia.org"
    return "🔊 원어민 발음: audio-cmn (CC BY-SA)", "https://github.com/hugolpz/audio-cmn"


# --- page layout (flashcard / practice rendering) ----------------------------

def _properties(item: dict, lang: str) -> dict:
    props = {
        "Expression": {"title": _rich(item.get("expression"))},
        "Meaning (KO)": {"rich_text": _rich(item.get("meaning_ko"))},
        "Example": {"rich_text": _rich(item.get("example"))},
        "Example (KO)": {"rich_text": _rich(item.get("example_ko"))},
        "Example 2": {"rich_text": _rich(item.get("example2"))},
        "Example 2 (KO)": {"rich_text": _rich(item.get("example2_ko"))},
        "Pronunciation": {"rich_text": _rich(item.get("pronunciation"))},
        "Usage note": {"rich_text": _rich(item.get("usage_note"))},
        "Date": {"date": {"start": kst_today().isoformat()}},
    }
    for name, val in period_labels(kst_today()).items():
        props[name] = {"select": {"name": val}}
    if item.get("style") in STYLES:
        props["Style"] = {"select": {"name": item["style"]}}
    level = item.get("level")
    if level:
        props["Level"] = {"select": {"name": level}}
    if item.get("source"):
        props["Source"] = {"select": {"name": item["source"]}}
    if item.get("source_url"):
        props["Source URL"] = {"url": item["source_url"]}
    if lang == "zh":
        expr = item.get("expression")
        props["Audio"] = {"url": native_audio_url(expr, item.get("pronunciation")) or youglish_url(expr, lang)}
    props["Box"] = {"number": 1}
    props["Next review"] = {"date": {"start": (kst_today() + dt.timedelta(days=1)).isoformat()}}
    return props


def _icon(lang: str) -> dict:
    return {"type": "emoji", "emoji": "🇬🇧" if lang == "en" else "🇨🇳"}


def _para(text: str, emoji: str = "") -> dict:
    return {"object": "block", "type": "paragraph",
            "paragraph": {"rich_text": _rich((f"{emoji} " if emoji else "") + (text or ""))}}


def _callout(text: str, emoji: str) -> dict:
    return {"object": "block", "type": "callout",
            "callout": {"icon": {"type": "emoji", "emoji": emoji}, "rich_text": _rich(text)}}


def _toggle(label: str, children: list) -> dict:
    return {"object": "block", "type": "toggle",
            "toggle": {"rich_text": _rich(label), "children": children}}


_BLANK = "____"


def cloze(example: str, expression: str) -> str:
    """Hide the expression inside the example with a blank for active recall. Case-insensitive;
    returns the example unchanged (fail-soft) when the expression isn't found verbatim."""
    if not example or not expression:
        return example or ""
    blanked, n = re.subn(re.escape(expression.strip()), _BLANK, example, flags=re.IGNORECASE)
    return blanked if n else example


def _page_body(item: dict, lang: str) -> list:
    """Flashcard layout: a cloze example on top (active recall), the full answer hidden in a
    '뜻 보기' toggle, plus a reverse toggle (meaning shown -> expression hidden)."""
    blocks = []
    example = item.get("example") or ""
    blanked = cloze(example, item.get("expression"))
    if example:
        blocks.append(_callout(blanked, "💬"))
    answer = []
    if item.get("meaning_ko"):
        answer.append(_para(item["meaning_ko"]))
    if blanked != example:
        answer.append(_para(example))
    if item.get("example_ko"):
        answer.append(_para("→ " + item["example_ko"]))
    if item.get("example2"):
        answer.append(_para("〔다른 상황〕 " + item["example2"]))
        if item.get("example2_ko"):
            answer.append(_para("→ " + item["example2_ko"]))
    blocks.append(_toggle("👀 뜻 보기", answer or [_para("—")]))
    rev_label = "🔄 거꾸로 (뜻→표현)" + (f": {item['meaning_ko']}" if item.get("meaning_ko") else "")
    blocks.append(_toggle(rev_label, [_para(item.get("expression") or "—")]))
    if item.get("pronunciation"):
        blocks.append(_para(item["pronunciation"], "🔊"))
    if lang == "zh":
        expr = item.get("expression")
        native = native_audio_url(expr, item.get("pronunciation"))
        if native:
            blocks.append(_audio_block(native))
            label, link = _audio_credit(native)
            blocks.append({"object": "block", "type": "paragraph", "paragraph": {
                "rich_text": [{"type": "text", "text": {"content": label, "link": {"url": link}}}]}})
        else:
            blocks.append({"object": "block", "type": "paragraph", "paragraph": {
                "rich_text": [{"type": "text", "text": {"content": "🔊 발음 듣기",
                               "link": {"url": youglish_url(expr, lang)}}}]}})
    if item.get("usage_note"):
        blocks.append(_callout(item["usage_note"], "📝"))
    src, url = item.get("source") or "", item.get("source_url") or ""
    if url:
        blocks.append({"object": "block", "type": "paragraph", "paragraph": {
            "rich_text": [{"type": "text", "text": {"content": "🔗 " + (src or url), "link": {"url": url}}}]}})
    elif src:
        blocks.append(_para(src, "🔗"))
    return blocks


def _practice_body(sentences: list) -> list:
    """A daily-practice page: each sentence visible (zh + pinyin), Korean hidden in a toggle."""
    blocks = [_callout("오늘 배운 표현으로 만든 문장 — 읽고 뜻을 떠올려본 뒤 펼쳐 확인하세요.", "✍️")]
    for s in sentences:
        head = s.get("zh", "")
        if s.get("pinyin"):
            head = f"{head}  ({s['pinyin']})"
        blocks.append({"object": "block", "type": "toggle",
                       "toggle": {"rich_text": _rich(head), "children": [_para(s.get("ko") or "—")]}})
    return blocks


def _write_practice(notion: Client, ds: str, sentences: list) -> None:
    if not sentences:
        return
    today = kst_today()
    props = {"Expression": {"title": _rich(f"📝 오늘의 연습 · {today.isoformat()}")},
             "Date": {"date": {"start": today.isoformat()}}}
    for name, val in period_labels(today).items():
        props[name] = {"select": {"name": val}}
    notion.pages.create(
        parent={"type": "data_source_id", "data_source_id": ds},
        properties=props,
        icon={"type": "emoji", "emoji": "✍️"},
        children=_practice_body(sentences))


# --- write mode --------------------------------------------------------------

KO_EXPLAIN = ("en", "zh")  # a Korean card is explained in both (language-quiz docs/language-courses.md 2절)


def ko_problem(item: dict, options) -> str | None:
    """Why a Korean card is refused beyond check_card: it needs its three wrong options (they are on the card and in
    each explanation) and an English and a Chinese explanation that pass docs/explanation.md's checks."""
    name = (item.get("expression") or "").strip()
    if options is None:
        return f"{name}: 오답 없음 (한국어 카드는 오답과 같이 써야 함)"
    card = {"expression": name, "example": item.get("example") or "", "example2": item.get("example2") or "",
            "options": [o[0] for o in options]}
    for lang in KO_EXPLAIN:
        exp = (item.get("explanations") or {}).get(lang)
        if not isinstance(exp, dict):
            return f"{name}: {lang} 설명 없음"
        why = check_explanation(exp, card)
        if why:
            return f"{lang} 설명 {why}"
    return None


def write(en_file, zh_file, ko_file=None, notify: bool = True) -> None:
    """Each card goes to the database first (its source), then to a Notion backup page linked in card_backups.

    A card the database refused is left out entirely and reported. A backup page that failed is only reported:
    the app repo's daily job makes it from the database.
    """
    # A Korean-only write (the bulk fill) needs no Notion: Korean cards have no Notion database.
    notion = _client() if any(p and os.path.exists(p) for p in (en_file, zh_file)) else None
    today = kst_today()
    written = {"en": [], "zh": [], "ko": []}
    skipped, db_failed, backup_pending, options_refused, options_warnings = [], [], [], [], []
    cards_refused = []
    processed_inbox = []
    judgments = {"en": [], "zh": [], "ko": []}  # starred words: is a card the sense the option showed (cards_db.judge_stars)
    # Korean cards have no Notion database: the card database is their only copy (2026-12-17).
    for lang, path, db_env in [("en", en_file, "NOTION_DB_ID_EN"), ("zh", zh_file, "NOTION_DB_ID_ZH"), ("ko", ko_file, None)]:
        if not path or not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            items = json.load(f)
        ds = data_source_id(notion, os.environ[db_env]) if db_env else None
        seen = [r["expression"] for r in cards_db.saved_rows(lang) if r["expression"]]
        used = cards_db.option_uses(lang)
        for item in items:
            if item.get("type") == "practice":
                _write_practice(notion, ds, item.get("sentences") or [])
                continue
            if item.get("type") == "star-link":
                judgments[lang].append(item)
                continue
            expr = (item.get("expression") or "").strip()
            if not expr:
                continue
            if similar_to_any(expr, seen):
                skipped.append(f"{lang}: {expr}")
                continue
            problem = check_card({**item, "expression": expr}, lang)
            if problem:
                cards_refused.append(f"{lang}: {problem}")
                continue
            options = item.get("options")
            if options is not None:
                problem, warnings = check_options({**item, "expression": expr}, options, used, lang)
                options_warnings += warnings
                if problem:
                    options_refused.append(problem)
                    options = None
                else:
                    for e, _ in options:
                        used[option_key(e)] = used.get(option_key(e), 0) + 1
            if lang == "ko":
                problem = ko_problem({**item, "expression": expr}, options)
                if problem:
                    cards_refused.append(f"ko: {problem}")
                    continue
            audio = (native_audio_url(expr, item.get("pronunciation")) or youglish_url(expr, lang)) if lang == "zh" else None
            try:
                card_id = cards_db.insert_card(cards_db.card_row(item, lang, options, audio, today))
            except requests.RequestException as e:
                db_failed.append(f"{lang}: {expr} ({e})")
                continue
            if lang == "ko":
                try:
                    cards_db.insert_explanations(card_id, {k: item["explanations"][k] for k in KO_EXPLAIN})
                except requests.RequestException as e:
                    db_failed.append(f"ko: {expr} 설명 ({e}), 카드는 저장됨")
            seen.append(expr)
            written[lang].append(item)
            if item.get("from_star"):
                judgments[lang].append({"card_id": card_id, "expression": expr, "same": True,
                                        "reason": "made from the starred word"})
            if item.get("inbox_page_id"):
                processed_inbox.append(item["inbox_page_id"])
            if not ds:
                continue
            try:
                page = notion.pages.create(parent={"type": "data_source_id", "data_source_id": ds},
                                           properties=_properties(item, lang),
                                           icon=_icon(lang),
                                           children=_page_body(item, lang))
                cards_db.record_backup(card_id, page["id"])
            except (NotionClientErrorBase, httpx.HTTPError, requests.RequestException) as e:
                backup_pending.append(f"{lang}: {expr} ({e})")
    for pid in set(processed_inbox):
        notion.pages.update(page_id=pid, properties={"Processed": {"checkbox": True}})
    stars_moved, stars_failed = {}, []
    for lang in ("en", "zh"):
        try:
            cards_db.judge_stars(lang, judgments[lang], today)
            stars_moved[lang] = cards_db.move_stars(lang)
        except requests.RequestException as e:
            stars_failed.append(f"{lang}: {e}")
    if notify:
        notify_write(written)
    if skipped:
        _log(f"skipped {len(skipped)} similar/duplicate: {skipped}")
    print(json.dumps({"written_en": len(written["en"]), "written_zh": len(written["zh"]),
                      "written_ko": len(written["ko"]), "skipped": skipped,
                      "cards_refused": cards_refused,
                      "db_failed": db_failed, "backup_pending": backup_pending,
                      "options_refused": options_refused, "options_warnings": options_warnings,
                      "stars_moved": stars_moved, "stars_failed": stars_failed},
                     ensure_ascii=False, indent=2))


def lint(en_file, zh_file, ko_file=None) -> None:
    """The checks `write` makes (docs/card-quality.md), without writing, so the routine can fix cards first."""
    out = {"cards_refused": [], "options_refused": [], "options_warnings": []}
    for lang, path in [("en", en_file), ("zh", zh_file), ("ko", ko_file)]:
        if not path or not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            items = [i for i in json.load(f) if i.get("type") not in ("practice", "star-link")]
        used = cards_db.option_uses(lang)
        for item in items:
            problem = check_card(item, lang)
            if problem:
                out["cards_refused"].append(f"{lang}: {problem}")
            if item.get("options") is not None:
                problem, warnings = check_options(item, item["options"], used, lang)
                out["options_warnings"] += warnings
                if problem:
                    out["options_refused"].append(problem)
                else:
                    for e, _ in item["options"]:
                        used[option_key(e)] = used.get(option_key(e), 0) + 1
            if lang == "ko":
                problem = ko_problem(item, item.get("options"))
                if problem:
                    out["cards_refused"].append(f"ko: {problem}")
    print(json.dumps(out, ensure_ascii=False, indent=2))


# --- wrong options for cards that have none (docs/options.md) ----------------

def missing_options(lang: str, n: int) -> None:
    if lang not in ("en", "zh"):
        raise SystemExit("missing-options arg must be 'en' or 'zh'")
    cards = cards_db.missing_options(lang, n)
    print(json.dumps({"left_shown": len(cards), "cards": cards}, ensure_ascii=False, indent=2))


def add_options(path: str) -> None:
    """Checks [{"id", "expression", "options"}] against the cards in the database and writes the ones that pass."""
    with open(path, encoding="utf-8") as f:
        entries = json.load(f)
    cards = cards_db.cards_by_id([e["id"] for e in entries if e.get("id")])
    used = {lang: cards_db.option_uses(lang) for lang in {c["lang"] for c in cards.values()}}
    added, refused, warnings = 0, [], []
    for e in entries:
        card = cards.get(e.get("id"))
        if not card or card["expression"] != e.get("expression"):
            refused.append(f"{e.get('expression')}: 카드가 없거나 표현이 바뀜")
            continue
        problem, warns = check_options(card, e.get("options"), used[card["lang"]], card["lang"])
        warnings += warns
        if problem:
            refused.append(problem)
        elif cards_db.set_options(card["id"], card["expression"], e["options"]):
            added += 1
            for o, _ in e["options"]:
                used[card["lang"]][option_key(o)] = used[card["lang"]].get(option_key(o), 0) + 1
        else:
            refused.append(f"{card['expression']}: 쓰는 사이 표현이 바뀜")
    print(json.dumps({"added": added, "refused": refused, "warnings": warnings}, ensure_ascii=False, indent=2))


# --- fixing saved cards (docs/card-quality.md) ------------------------------

def fix_cards(path: str, dry_run: bool = False) -> None:
    """Rewrites fields of saved cards ([{"id", "expression", <fields>}]) after the checks `write` makes, and prints
    each change before and after. Only `cards_db.FIX_FIELDS` change here. `dry_run` checks and prints without
    writing (the old-card fixes are proposed first and written only after the owner approves)."""
    with open(path, encoding="utf-8") as f:
        entries = json.load(f)
    cards = cards_db.cards_full([e["id"] for e in entries if e.get("id")])
    used = {lang: cards_db.option_uses(lang) for lang in {c["lang"] for c in cards.values()}}
    fixed, refused, warnings = [], [], []
    for e in entries:
        name, card = e.get("expression"), cards.get(e.get("id"))
        if not card or card["expression"] != name:
            refused.append(f"{name}: 카드가 없거나 표현이 바뀜")
            continue
        others = sorted(set(e) - {"id", "expression"} - set(cards_db.FIX_FIELDS))
        if others:
            refused.append(f"{name}: 여기서 못 고치는 칸 ({', '.join(others)})")
            continue
        change = {k: e[k] for k in cards_db.FIX_FIELDS if k in e and e[k] != card[k]}
        if not change:
            refused.append(f"{name}: 바뀐 칸 없음")
            continue
        if change.get("content_flag", "vulgar") not in ("vulgar", "sexual", None):
            refused.append(f"{name}: content_flag 는 vulgar, sexual, null 중 하나")
            continue
        lang, after = card["lang"], {**card, **change}
        problem = check_card(after, lang)
        if not problem and "options" in change:
            # The card's own old options leave with this change, so they don't count against the new ones.
            mine = [option_key(o) for o, _ in card["options"] or []]
            for k in mine:
                used[lang][k] -= 1
            problem, warns = check_options(after, change["options"], used[lang], lang)
            warnings += warns
            for k in mine if problem else [option_key(o) for o, _ in change["options"]]:
                used[lang][k] = used[lang].get(k, 0) + 1
        if problem:
            refused.append(problem)
        elif dry_run or cards_db.update_card(card["id"], name, change):
            fixed.append({"id": card["id"], "expression": name, "before": {k: card[k] for k in change}, "after": change})
        else:
            refused.append(f"{name}: 쓰는 사이 표현이 바뀜")
    print(json.dumps({"dry_run": dry_run, "fixed": fixed, "refused": refused, "warnings": warnings},
                     ensure_ascii=False, indent=2))


# --- init / migrate ----------------------------------------------------------

_SRS_PROPS = {
    "Box": {"number": {"format": "number"}},
    "Next review": {"date": {}},
    "Recall": {"select": {"options": [{"name": "Got it"}, {"name": "Forgot"}]}},
    "Last reviewed": {"date": {}},
}

_PERIOD_PROPS = {
    "Year": {"select": {}},
    "Month": {"select": {}},
    "Week": {"select": {}},
}

_EXAMPLE2_PROPS = {
    "Example 2": {"rich_text": {}},
    "Example 2 (KO)": {"rich_text": {}},
}

_EXPR_SCHEMA_BASE = {
    "Expression": {"title": {}},
    "Meaning (KO)": {"rich_text": {}},
    "Example": {"rich_text": {}},
    "Example (KO)": {"rich_text": {}},
    "Pronunciation": {"rich_text": {}},
    "Style": {"select": {"options": [{"name": s} for s in STYLES]}},
    "Usage note": {"rich_text": {}},
    "Source URL": {"url": {}},
    "Date": {"date": {}},
    "Audio": {"url": {}},
    **_SRS_PROPS,
    **_PERIOD_PROPS,
    **_EXAMPLE2_PROPS,
}

_INBOX_SCHEMA = {
    "Item": {"title": {}},
    "Link": {"url": {}},
    "Raw text": {"rich_text": {}},
    "Language": {"select": {"options": [{"name": "English"}, {"name": "Chinese"}]}},
    "Note": {"rich_text": {}},
    "Processed": {"checkbox": {}},
    "Added": {"date": {}},
}


def _expr_schema(lang: str) -> dict:
    schema = dict(_EXPR_SCHEMA_BASE)
    if lang == "en":
        schema["Level"] = {"select": {"options": [{"name": "EN-advanced"}]}}
        schema["Source"] = {"select": {"options": [{"name": s} for s in EN_SOURCES]}}
    else:
        schema["Level"] = {"select": {"options": [{"name": level} for level in HSK_LEVELS.values()]}}
        schema["Source"] = {"select": {"options": [{"name": s} for s in ZH_SOURCES]}}
    return schema


def _create_db(notion: Client, parent_page_id: str, title: str, schema: dict) -> str:
    db = notion.databases.create(
        parent={"type": "page_id", "page_id": parent_page_id},
        title=[{"type": "text", "text": {"content": title}}],
        initial_data_source={"properties": schema},
    )
    return db["id"]


def init(en_page_id: str, zh_page_id: str, inbox_page_id: str | None = None) -> None:
    notion = _client()
    inbox_page_id = inbox_page_id or en_page_id
    for pid in {en_page_id, zh_page_id, inbox_page_id}:
        try:
            notion.pages.retrieve(page_id=pid)
        except Exception as e:
            raise SystemExit(f"Cannot access page {pid}: add the integration via '•••' > Connections.\n  {e}")
    en = _create_db(notion, en_page_id, "English Expressions", _expr_schema("en"))
    zh = _create_db(notion, zh_page_id, "Chinese Expressions", _expr_schema("zh"))
    inbox = _create_db(notion, inbox_page_id, "Language Inbox", _INBOX_SCHEMA)
    print("# Add these to .env / your routine env vars:")
    print(f"NOTION_DB_ID_EN={en}")
    print(f"NOTION_DB_ID_ZH={zh}")
    print(f"NOTION_DB_ID_INBOX={inbox}")


def migrate() -> None:
    """Add SRS + calendar-period (Year/Month/Week) + Example 2 properties to the English + Chinese
    databases, then backfill Year/Month/Week on rows that lack them, from each row's Date (idempotent)."""
    notion = _client()
    for env in ("NOTION_DB_ID_EN", "NOTION_DB_ID_ZH"):
        ds = data_source_id(notion, os.environ[env])
        notion.data_sources.update(data_source_id=ds,
                                   properties={**_SRS_PROPS, **_PERIOD_PROPS, **_EXAMPLE2_PROPS})
        backfilled = 0
        for r in collect_paginated_api(notion.data_sources.query, data_source_id=ds):
            p = r.get("properties", {})
            if _select_name(p.get("Week")):
                continue  # period labels already set on a prior migrate
            d = _due_date(p.get("Date"))
            if not d:
                continue
            labels = period_labels(dt.date.fromisoformat(d))
            notion.pages.update(page_id=r["id"],
                                properties={k: {"select": {"name": v}} for k, v in labels.items()})
            backfilled += 1
        print(f"migrated {env}: SRS + period + Example 2 properties ensured, backfilled {backfilled} rows")
