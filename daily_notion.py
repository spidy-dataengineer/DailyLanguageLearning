"""Daily bilingual language-learning routine: Notion (REST) + Discord — CLI entry point.

Modes:
  python daily_notion.py init <en_page_id> <zh_page_id> [inbox_page_id]   # create the 3 databases
  python daily_notion.py fetch <en|zh|ko>                                 # gather raw material -> JSON on stdout
  python daily_notion.py fill <en|zh> <total> <below>                     # material for the one-off fill of short levels
  python daily_notion.py check <en|zh|ko> <candidates.json>               # which candidates are already saved
  python daily_notion.py lint <en_items.json> <zh_items.json> [<ko_items.json>]   # write's checks (docs/card-quality.md), no writing
  python daily_notion.py write <en_items.json> <zh_items.json> [<ko_items.json>] [--no-notify]  # cards to the database, Notion backup + notify
  python daily_notion.py ko-batch <word|grammar|idiom|proverb> <n> [<KO1..KO6>] [--skip <skip.json>] [--part <i>/<k>]  # Korean bulk fill: unused dictionary entries
  python daily_notion.py ko-options <kind> [<KO1..KO6>] [<n>]  # Korean wrong options still under the 8-card limit, least used first
  python daily_notion.py missing-options <en|zh> <n>                      # cards with no written wrong options yet
  python daily_notion.py add-options <options.json>                       # check + write wrong options to the database
  python daily_notion.py fix-cards <fixes.json> [--dry-run]               # check + rewrite fields of saved cards
  python daily_notion.py review                                           # SRS: surface due cards, reschedule
  python daily_notion.py stats                                            # read-only aggregates -> JSON + Discord
  python daily_notion.py migrate                                          # ensure SRS properties on existing DBs
  python daily_notion.py check-env                                        # which required env vars are set (names + lengths only)
  python daily_notion.py check-db                                         # the card database answers and takes the key

Python only does I/O (gather + write). The /schedule routine's own Claude reasoning turns the
fetched raw material into the day's items (see routine_prompt.md). Code is split by concern:
  notion/notion_io.py — Notion API + schema/init + page layout + audio + fetch + write
  db/cards_db.py      — the quiz app's card database (Supabase), the cards' source; Notion is its backup
  content/options_check.py — checks written wrong options (docs/options.md)
  content/sources.py  — external source fetchers (MW, BBC, Luke's, HSK, Tatoeba)
  content/dedup.py    — similarity-based duplicate detection + HSK progression
  srs/review.py       — SRS (spaced repetition) review logic
  srs/stats.py        — read-only aggregates
  notify/notify.py    — Discord webhook senders
  constants.py        — shared constants (root); feedparser.py — feedparser shim (root)
"""
from __future__ import annotations

import json
import os
import sys

from constants import REQUIRED_ENV
from db import cards_db
from notion.notion_io import (add_options, check, fetch, fill, fix_cards, init, ko_batch, ko_options, lint, migrate,
                              missing_options, write)
from srs.review import review
from srs.stats import stats


def check_env() -> None:
    """Report which of REQUIRED_ENV are set, as names + lengths only; exit 1 when any is missing.

    The routine's Claude must use this instead of guessing variable names (it once looked for
    NOTION_EN_DB_ID, found nothing, and stopped the whole run).
    """
    present = {name: len(os.environ[name]) for name in REQUIRED_ENV if os.environ.get(name)}
    missing = [name for name in REQUIRED_ENV if name not in present]
    print(json.dumps({"ok": not missing, "missing": missing, "present": present}))
    if missing:
        raise SystemExit(1)


def main(argv) -> None:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp949; force UTF-8
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if len(argv) < 2:
        raise SystemExit(__doc__)
    cmd = argv[1]
    if cmd == "init":
        if len(argv) < 4:
            raise SystemExit("usage: daily_notion.py init <en_page_id> <zh_page_id> [inbox_page_id]")
        init(argv[2], argv[3], argv[4] if len(argv) > 4 else None)
    elif cmd == "fetch":
        if len(argv) < 3:
            raise SystemExit("usage: daily_notion.py fetch <en|zh|ko>")
        fetch(argv[2])
    elif cmd == "fill":
        if len(argv) < 5:
            raise SystemExit("usage: daily_notion.py fill <en|zh> <total> <below>")
        fill(argv[2], int(argv[3]), int(argv[4]))
    elif cmd == "check":
        if len(argv) < 4:
            raise SystemExit("usage: daily_notion.py check <en|zh|ko> <candidates.json>")
        check(argv[2], argv[3])
    elif cmd == "check-env":
        check_env()
    elif cmd == "check-db":
        result = cards_db.reachable()
        print(json.dumps(result))
        if not result["ok"]:
            raise SystemExit(1)
    elif cmd == "missing-options":
        if len(argv) < 4:
            raise SystemExit("usage: daily_notion.py missing-options <en|zh> <n>")
        missing_options(argv[2], int(argv[3]))
    elif cmd == "add-options":
        if len(argv) < 3:
            raise SystemExit("usage: daily_notion.py add-options <options.json>")
        add_options(argv[2])
    elif cmd == "fix-cards":
        if len(argv) < 3:
            raise SystemExit("usage: daily_notion.py fix-cards <fixes.json> [--dry-run]")
        fix_cards(argv[2], "--dry-run" in argv[3:])
    elif cmd == "migrate":
        migrate()
    elif cmd == "review":
        review()
    elif cmd == "stats":
        stats()
    elif cmd == "lint":
        lint(*[argv[i] if len(argv) > i else None for i in (2, 3, 4)])
    elif cmd == "write":
        files = [a for a in argv[2:] if not a.startswith("--")]
        write(*[files[i] if len(files) > i else None for i in (0, 1, 2)], notify="--no-notify" not in argv)
    elif cmd == "ko-batch":
        if len(argv) < 4:
            raise SystemExit("usage: daily_notion.py ko-batch <word|grammar|idiom|proverb> <n> [<KO1..KO6>] [--skip <skip.json>] [--part <i>/<k>]")
        skip_file = argv[argv.index("--skip") + 1] if "--skip" in argv[:-1] else None
        part = argv[argv.index("--part") + 1] if "--part" in argv[:-1] else "1/1"
        rest = [a for a in argv[4:] if a not in ("--skip", skip_file, "--part", part)]
        ko_batch(argv[2], int(argv[3]), rest[0] if rest else "", skip_file, tuple(int(x) for x in part.split("/")))
    elif cmd == "ko-options":
        if len(argv) < 3:
            raise SystemExit("usage: daily_notion.py ko-options <word|grammar|conversation|idiom|proverb> [<KO1..KO6>] [<n>]")
        rest = argv[3:]
        level = next((a for a in rest if a.startswith("KO")), "")
        n = next((int(a) for a in rest if a.isdigit()), 80)
        ko_options(argv[2], level, n)
    else:
        raise SystemExit(f"unknown command: {cmd}")


if __name__ == "__main__":
    main(sys.argv)
