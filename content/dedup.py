"""Similarity / dedup primitives — Python safety net for catching duplicate expressions.

Catches exact repeats, case/punctuation variants, whole-phrase containment, reordering,
and >=threshold string similarity. Does NOT try to catch morphological inflections
(take off / taking off) or semantic synonyms — that's the routine-Claude's job.
"""
from __future__ import annotations

import difflib
import random
import re
import sys
from collections import Counter

from content import sources
from constants import (CEFR_FILL, EN1_BASICS, HSK_FILL_LEVELS, HSK_LEVELS, IELTS_SLOTS, KO_FILL_LEVELS, KO_KINDS,
                       KO_WORD_LEVELS, SIM_THRESHOLD)


def _log(msg: str) -> None:
    print(f"[daily] {msg}", file=sys.stderr)


_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s一-鿿]", re.UNICODE)


def norm(s: str) -> str:
    s = _PUNCT.sub("", (s or "").strip().lower())
    return _WS.sub(" ", s).strip()


def similar(a: str, b: str, threshold: float = SIM_THRESHOLD) -> bool:
    """Conservative string-similarity safety net: catches exact repeats, case/punctuation
    variants, whole-phrase containment, reordering, and >=threshold string similarity.

    It deliberately does NOT try to catch morphological inflections (take off / taking off)
    or semantic synonyms -- a string metric can't do that without false positives
    (e.g. affect/effect). Those are the routine-Claude's job: check_candidates() hands it the
    saved expressions that share a word with each pick to judge."""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    short, long = sorted([na, nb], key=len)
    if len(short) >= 4 and re.search(rf"\b{re.escape(short)}\b", long):
        return True
    ta, tb = set(na.split()), set(nb.split())
    if len(ta) > 1 and len(tb) > 1 and len(ta & tb) / len(ta | tb) >= 0.8:
        return True
    return difflib.SequenceMatcher(None, na, nb).ratio() >= threshold


def similar_to_any(cand: str, existing, threshold: float = SIM_THRESHOLD) -> bool:
    return any(similar(cand, e, threshold) for e in existing)


_CJK = re.compile(r"[一-鿿]")
_STOP = {"the", "and", "for", "you", "your", "its", "it's", "are", "was", "with", "that", "this",
         "not", "but", "out", "off", "about", "into", "from", "what", "have", "has", "get", "got",
         "one", "all", "can", "just", "like", "who", "how", "why", "when", "there", "they"}
RELATED_LIMIT = 8


def _stem(word: str) -> str:
    for suffix in ("ing", "ied", "ies", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    return word[:-1] if word.endswith("e") and len(word) > 3 else word


def _keys(s: str) -> set:
    """Chinese: its characters. English: stems of its content words (take/taking/takes -> tak)."""
    n = norm(s)
    if _CJK.search(n):
        return set(_CJK.findall(n))
    return {_stem(w) for w in n.split() if len(w) >= 3 and w not in _STOP}


def check_candidates(candidates, existing) -> dict:
    """Sort the routine's candidate expressions against what is already saved.

    duplicates    — the write step would skip these (same test as write()), so replace them
    check_meaning — share a word/character with saved expressions; the routine's Claude decides
                    whether one is the same expression in another form or a near-synonym
    clear         — nothing close was found
    Replaces handing Claude the whole saved list (5,800+ English rows, ~118KB) every morning.
    """
    keyed = [(e, _keys(e)) for e in existing]
    out = {"duplicates": [], "check_meaning": [], "clear": []}
    accepted = []
    for cand in candidates:
        matches = [e for e in existing if similar(cand, e)] or [a for a in accepted if similar(cand, a)]
        if matches:
            out["duplicates"].append({"candidate": cand, "matches": matches[:RELATED_LIMIT]})
            continue
        accepted.append(cand)
        ck, nc = _keys(cand), norm(cand)
        need = 2 if _CJK.search(nc) else 1  # one shared character (好, 的) means nothing
        scored = []
        for e, ek in keyed:
            shared = len(ck & ek)
            if shared >= need or (_CJK.search(nc) and nc in norm(e)):
                scored.append((-shared, e))
        if scored:
            related = [e for _, e in sorted(scored)[:RELATED_LIMIT]]
            out["check_meaning"].append({"candidate": cand, "related": related})
        else:
            out["clear"].append(cand)
    return out


def _unused_hsk(num: int, covered_norm: set, covered_raw: list, n: int) -> list:
    """The first n words of a level's list with no card yet. Stops at n: the 7–9 list has ~5,600 words and each check
    compares against every saved card."""
    unused = []
    for w in sources.hsk_level_words(num):
        if (w["simplified"] and norm(w["simplified"]) not in covered_norm
                and not similar_to_any(w["simplified"], covered_raw)):
            unused.append(w)
            if len(unused) == n:
                break
    return unused


def hsk_candidates(existing_zh, total: int, below: int | None = None):
    """(quota, words) for `total` Chinese cards (2026-11-30: fill the short levels first). The HSK_FILL_LEVELS levels
    with the fewest saved cards that still have unused list words share the total (ties: the lower level; any
    remainder to the fewest); each gets twice its share of words, most common first, tagged with its card `level`.
    `below` (the one-off fill) leaves out levels with that many cards or more. Nothing when the lists could not be
    fetched or every level reached `below`."""
    covered_norm = {norm(r["expression"]) for r in existing_zh}
    covered_raw = [r["expression"] for r in existing_zh]
    count = Counter(r["level"] for r in existing_zh)
    picked = {}
    for num, level in sorted(HSK_LEVELS.items(), key=lambda kv: count[kv[1]]):
        if below is not None and count[level] >= below:
            break
        words = _unused_hsk(num, covered_norm, covered_raw, 2 * total)
        if words:
            picked[level] = words
            if len(picked) == HSK_FILL_LEVELS:
                break
    if not picked:
        return {}, []
    base, extra = divmod(total, len(picked))
    quota = {level: base + (i < extra) for i, level in enumerate(picked)}
    return quota, [{**w, "level": level} for level, words in picked.items() for w in words[:2 * quota[level]]]


KO_SHOWN = ("word", "homonym", "pos", "level", "pron", "ko_def", "en", "zh", "sentence_ex", "dialog_ex")


def ko_candidates(existing_ko, seed: int = 0) -> tuple[dict, dict]:
    """(word_quota, candidates) for the day's Korean cards (constants.KO_KINDS). Words come from the KO_FILL_LEVELS
    levels of KO1–KO4 with the fewest cards (ties: the lower level), most frequent first (the 2003 list's rank), three
    for each slot; grammar, idioms and proverbs four for each slot, those with a dialogue example first (the
    dictionary gives one to the ones people say), shuffled by `seed` so the days do not walk the dictionary from ㄱ.
    Conversational phrases have no list: the routine writes them. Entries a saved card already teaches are left out."""
    covered_norm = {norm(r["expression"]) for r in existing_ko}
    covered_raw = [r["expression"] for r in existing_ko]
    count = Counter(r["level"] for r in existing_ko)
    entries = sources.krdict_entries()

    def unused(pool, n):
        out = []
        for e in pool:
            if norm(e["word"]) not in covered_norm and not similar_to_any(e["word"], covered_raw):
                out.append({k: e[k] for k in KO_SHOWN})
                if len(out) == n:
                    break
        return out

    levels = sorted(KO_WORD_LEVELS, key=lambda level: (count[level], KO_WORD_LEVELS.index(level)))[:KO_FILL_LEVELS]
    base, extra = divmod(KO_KINDS["word"], len(levels))
    quota = {level: base + (i < extra) for i, level in enumerate(levels)}
    by_rank = sorted((e for e in entries if e["kind"] == "word" and e["level"] in quota),
                     key=lambda e: int(e["rank2003"]) if e["rank2003"] else 10 ** 6)
    candidates = {"word": [w for level in quota for w in unused((e for e in by_rank if e["level"] == level),
                                                                 3 * quota[level])]}
    for kind in ("grammar", "idiom", "proverb"):
        pool = [e for e in entries if e["kind"] == kind]
        random.Random(seed).shuffle(pool)
        pool.sort(key=lambda e: not e["dialog_ex"])
        candidates[kind] = unused(pool, 4 * KO_KINDS[kind])
    return quota, candidates


def ko_pool(existing_ko, kind: str, n: int, level: str = "", skip: set | None = None) -> list[dict]:
    """Up to n dictionary entries of one kind (and, for words, one level) that no saved card teaches yet, for the
    one-off bulk fill: words by the 2003 list's rank, the rest with a dialogue example first, both then in dictionary
    order. `skip` holds the entries (`word`) the session decided not to make, so they do not come back. One fill
    session per kind and level, so two sessions never take the same entries."""
    covered_norm = {norm(r["expression"]) for r in existing_ko}
    covered_raw = [r["expression"] for r in existing_ko]
    pool = [e for e in sources.krdict_entries() if e["kind"] == kind and (not level or e["level"] == level)
            and e["word"] not in (skip or set())]
    pool.sort(key=(lambda e: int(e["rank2003"]) if e["rank2003"] else 10 ** 6) if kind == "word"
              else (lambda e: not e["dialog_ex"]))
    out = []
    for e in pool:
        if norm(e["word"]) not in covered_norm and not similar_to_any(e["word"], covered_raw):
            out.append({k: e[k] for k in KO_SHOWN})
            if len(out) == n:
                break
    return out


def cefr_split(existing_en, slots: int, floor: int) -> dict:
    """How many of `slots` English cards take Octanove words for EN6 (C1) / EN7 (C2): only the levels with fewer
    cards than `floor`, split by how far each trails it."""
    count = Counter(r["level"] for r in existing_en)
    behind = {level: floor - count[level] for level in CEFR_FILL if count[level] < floor}
    if len(behind) == 2:
        en6 = round(slots * behind["EN6"] / (behind["EN6"] + behind["EN7"]))
        return {"EN6": en6, "EN7": slots - en6}
    return {level: slots for level in behind}


def english_fill(existing_en) -> tuple[dict, int]:
    """(ielts slots per level for Octanove words, everyday slots for EN1 basics), 2026-11-30 "얼추 비슷하게":
    EN6/EN7 while they trail every level EN1–EN5, EN1 basics while EN1 is the smallest of those."""
    count = Counter(r["level"] for r in existing_en)
    floor = min(count[f"EN{i}"] for i in range(1, 6))
    return cefr_split(existing_en, IELTS_SLOTS, floor), EN1_BASICS if count["EN1"] == floor else 0


def wordlist_candidates(existing_en, name: str, n: int = 20):
    """Random words of a list (TSL / NAWL / Octanove C1 / C2) with no card of their own yet, each with real sentences
    to draw on."""
    saved = {norm(r["expression"]).removeprefix("to ") for r in existing_en}
    unused = [w for w in sources.english_wordlist(name) if not saved & set(w["forms"])]
    picked = random.sample(unused, min(n, len(unused)))
    return [{"word": w["word"], "tatoeba": sources.tatoeba_with_word(w["forms"], n=3)} for w in picked]
