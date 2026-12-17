"""Discord webhook notifications — three flavors: daily write summary, review ping, stats."""
from __future__ import annotations

import os
import sys

import requests

from constants import kst_today


def _log(msg: str) -> None:
    print(f"[daily] {msg}", file=sys.stderr)


_LIMIT = 1990  # Discord caps a message at 2000 chars; keep a margin


def _chunks(lines: list) -> list:
    """Pack lines into as few messages as fit under _LIMIT, splitting only between lines."""
    out, cur = [], ""
    for line in lines:
        if cur and len(cur) + 1 + len(line) > _LIMIT:
            out.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        out.append(cur)
    return [c[:_LIMIT] for c in out]


def _post(url: str, lines: list, what: str) -> None:
    """Send lines as one or more messages, in order; fail-soft, stopping at the first error."""
    for content in _chunks(lines):
        try:
            requests.post(url, json={"content": content}, timeout=20).raise_for_status()
        except requests.RequestException as e:
            # never log the exception text: requests embeds the full webhook URL (the secret) in it
            _log(f"{what} failed: {e.response.status_code if e.response is not None else type(e).__name__}")
            return


def _stats_lines(s: dict) -> list:
    en, zh = s["by_lang"]["en"], s["by_lang"]["zh"]
    boxes: dict = {}
    for e in (en, zh):
        for k, v in e["boxes"].items():
            boxes[k] = boxes.get(k, 0) + v
    lines = [f"📊 누적 {s['total']}개 (🇬🇧 {en['total']} · 🇨🇳 {zh['total']}) · 🔥 연속 {s['streak']}일",
             "📦 박스 " + (" ".join(f"{k}:{boxes[k]}" for k in sorted(boxes)) or "—")]
    if zh.get("hsk"):
        lines.append("🇨🇳 HSK " + " ".join(f"{k}:{v}" for k, v in zh["hsk"].items()))
    return lines


def notify_write(written: dict) -> None:
    """Discord ping for the daily-write summary: lists each new card grouped by language."""
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not url:
        _log("no DISCORD_WEBHOOK_URL; skipping notification")
        return
    if not (written.get("en") or written.get("zh") or written.get("ko")):
        _log("nothing written; skipping notification")
        return
    lines = [f"📚 **오늘의 표현** ({kst_today().isoformat()})"]
    if written["en"]:
        lines += ["", "🇬🇧 **English**"]
        lines += [f"• **{i.get('expression','')}** — {i.get('meaning_ko','')}" for i in written["en"]]
    if written["zh"]:
        lines += ["", "🇨🇳 **中文**"]
        lines += [f"• **{i.get('expression','')}** ({i.get('pronunciation','')}) — {i.get('meaning_ko','')}"
                  for i in written["zh"]]
    if written.get("ko"):
        lines += ["", "🇰🇷 **한국어** (외국인 코스, 공개 전)"]
        lines += [f"• **{i.get('expression','')}** ({i.get('level','')}) — {i.get('meaning_ko','')}" for i in written["ko"]]
    for label, env in [("English", "NOTION_DB_ID_EN"), ("中文", "NOTION_DB_ID_ZH")]:
        db = os.environ.get(env, "")
        if db:
            lines.append(f"📖 {label}: https://www.notion.so/{db.replace('-', '')}")
    _post(url, lines, "Discord notify")


def notify_review(due: dict, stats: dict | None = None, left: int = 0) -> None:
    """Discord ping for SRS review: today's capped slice with meanings hidden as ||spoilers||;
    `left` = due cards held back for later days."""
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    n = len(due["en"]) + len(due["zh"])
    if not url or n == 0:
        _log("review: nothing due or no webhook; skipping ping")
        return
    lines = [f"🧠 **복습 ({kst_today().isoformat()}) — {n}개** · 뜻은 ||가림||, 기억했으면 Notion에서 Recall 표시"
             + (f" · 밀린 {left}개는 다음 날부터" if left else "")]
    for lang, flag in (("en", "🇬🇧 English"), ("zh", "🇨🇳 中文")):
        if due[lang]:
            lines += ["", f"**{flag}**"]
            lines += [f"• **{r['expression']}** — ||{r['meaning_ko']}|| "
                      f"([Notion](https://www.notion.so/{r['page_id'].replace('-', '')}))"
                      for r in due[lang]]
    if stats:
        lines += [""] + _stats_lines(stats)
    _post(url, lines, "review ping")


def notify_stats(s: dict) -> None:
    """Discord ping for the stats CLI command."""
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not url:
        _log("no DISCORD_WEBHOOK_URL; skipping stats notification")
        return
    lines = [f"📈 **학습 통계 ({s['today']})**"] + _stats_lines(s)
    _post(url, lines, "stats notify")
