"""Checks an English or Chinese explanation of a card (docs/explanation.md) before it is written.

A refused explanation is left out of the write so the writer fixes it. Run it on a writer's file before handing it
in: `python -m content.explanation_check <batch.json> <written.json>` (no network).
"""
from __future__ import annotations

import json
import re
import sys

from content.card_check import _DASH, _NOTES

# 설명-01: the labels card_check refuses on Korean notes, and the English and Chinese ones a writer might add.
_LABELS = re.compile(_NOTES.pattern + r"|(^|[\s/])(Note|ZH|注|注意|备注)\s*[:：]")
TEXTS = ("meaning", "example", "example2", "usage_note")


def check_explanation(exp: dict, card: dict) -> str | None:
    """Why the explanation is refused, or None. `card` holds expression, example, example2 and options."""
    name = card["expression"]
    if not (exp.get("meaning") or "").strip():
        return f"{name}: meaning 비어 있음"
    for field in ("example", "example2"):
        has_example, has_translation = bool((card.get(field) or "").strip()), bool((exp.get(field) or "").strip())
        if has_example != has_translation:
            return f"{name}: {field} " + ("해석 빠짐" if has_example else "카드에 예문이 없는데 해석 있음")
    want, mine = card.get("options"), exp.get("options")
    if want is None:
        if mine is not None:
            return f"{name}: 카드에 오답이 없는데 options 있음"
    elif not isinstance(mine, list) or len(mine) != len(want) or not all(isinstance(o, str) and o.strip() for o in mine):
        return f"{name}: options 가 카드 오답 {len(want)}개와 안 맞음"
    for field, text in [(f, exp.get(f) or "") for f in TEXTS] + [(f"options {i}", o) for i, o in enumerate(mine or [], 1)]:
        if _DASH.search(text):
            return f"{name}: 줄표 ({field})"
    label = _LABELS.search(exp.get("usage_note") or "")
    if label:
        return f"{name}: 쓰임 메모에 메모·틀 이름 ({label.group(0).strip()})"
    return None


def check_file(batch: dict, written: list[dict]) -> list[str]:
    """Every refusal of a writer's file against its batch, including cards written twice, missing or not asked for."""
    cards = {c["id"]: c for c in batch["cards"]}
    seen: set[str] = set()
    out = []
    for exp in written:
        card_id = exp.get("card_id")
        if card_id not in cards:
            out.append(f"{card_id}: 묶음에 없는 카드")
        elif card_id in seen:
            out.append(f"{cards[card_id]['expression']}: 두 번 씀")
        else:
            seen.add(card_id)
            why = check_explanation(exp, cards[card_id])
            if why:
                out.append(why)
    out += [f"{c['expression']}: 안 씀" for i, c in cards.items() if i not in seen]
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    with open(sys.argv[1], encoding="utf-8") as f, open(sys.argv[2], encoding="utf-8") as g:
        refused = check_file(json.load(f), json.load(g))
    print("\n".join(refused) or "거부 0")
