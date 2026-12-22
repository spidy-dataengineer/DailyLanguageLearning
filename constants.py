"""Shared constants for the daily language-learning routine."""
import datetime as dt

STYLES = ["everyday", "business", "ielts", "academic", "travel", "slang", "idiom"]
EN_SOURCES = ["BBC", "Luke's", "Claude", "Merriam-Webster", "Tatoeba", "TSL", "NAWL", "Octanove", "Instagram", "YouTube"]
ZH_SOURCES = ["HSK", "CC-CEDICT", "Tatoeba", "Instagram", "YouTube"]
# ko 0 = the daily Korean cards paused (2026-12-17 to 12-20, while the one-off bulk fill ran: language-quiz
# docs/language-courses-2026-12-17/handoff-korean-cards.md). Back on 2026-12-21 (owner "매일 한국어 카드도 켜주고").
KO_DAILY = 20  # the day's Korean cards (the split below adds up to this)
TARGETS = {"en": 30, "zh": 30, "ko": KO_DAILY}
# Korean cards for the foreign-learner courses (2026-12-17, owner "1부터 하고"): kept from learners until the six
# directions open together (language-quiz supabase/2026-12-17-korean-cards.sql). The day's kinds (language-quiz
# docs/language-courses.md 5절); slang waits for its material (saved posts, 우리말샘).
KO_KINDS = {"word": 10, "grammar": 3, "conversation": 3, "idiom": 2, "proverb": 2}
KO_LEVELS = ["KO1", "KO2", "KO3", "KO4", "KO5", "KO6"]
KO_STYLES = ["word", "grammar", "conversation", "slang", "idiom", "proverb"]  # a Korean card's kind, in cards.style
KO_FILL_LEVELS = 2  # the day's words come from the levels of KO1–KO4 with the fewest cards (and entries left)
# Once KO1–KO4 run out (the 2026-12-20 bulk fill), the words come from KO6 (36,043 words with no frequency to rank them
# by; owner 2026-12-21 "KO6 낱말도 쓰기"). KO5 was made in full by the fill.
KO_WORD_LEVELS = KO_LEVELS[:4]
SIM_THRESHOLD = 0.85
# The 2025 HSK syllabus lists by file number (drkameleon `newest`: 7 = the 7–9 band) and the card level each gives.
HSK_LEVELS = {1: "HSK1", 2: "HSK2", 3: "HSK3", 4: "HSK4", 5: "HSK5", 6: "HSK6", 7: "HSK7-9"}
# Levels with about the same number of cards (2026-11-30 user "얼추 비슷하게"): the day's Chinese cards come from this
# many levels, those with the fewest cards; the ielts slots take Octanove C1/C2 words while EN6/EN7 trail EN1–EN5,
# and the everyday slots lean to EN1 basics while EN1 is the smallest of EN1–EN5.
HSK_FILL_LEVELS = 3
CEFR_FILL = {"EN6": "C1", "EN7": "C2"}
IELTS_SLOTS = 10
EN1_BASICS = 3
INTERVALS = {1: 1, 2: 3, 3: 7, 4: 16, 5: 35}
# Exact names of the environment variables the routine needs (values are never printed; see check-env).
REQUIRED_ENV = ["NOTION_TOKEN", "NOTION_DB_ID_EN", "NOTION_DB_ID_ZH", "NOTION_DB_ID_INBOX", "DISCORD_WEBHOOK_URL"]
# sns-classifier's "중국어 저장게시물" / "영어 저장게시물" DBs: their new posts become extra cards on top of TARGETS.
SNS_ZH_DB_ID = "3325aa0acd6948e5b238ce0e83201ec8"
SNS_EN_DB_ID = "9e5d11a21cb94d838bf71c297ee2ffc0"
# The quiz app's Supabase project: the cards' source since 2026-11-10 (Notion keeps a backup that follows it).
# Not secret: the app ships the same address. The key travels separately, see db/cards_db.py.
SUPABASE_URL = "https://qvdtpzbzatiiaoywuybs.supabase.co"
SNS_DAYS = 7  # posts saved this many days back are offered until a card cites them
SNS_TEXT_MAX = 3000  # chars of OCR text + transcript per post
REVIEW_CAP = 25  # unmarked cards reviewed per language per day; the rest stay due, longest-waiting first

# All "today" stamps use Korea time. The cloud routine runs in UTC, so a plain
# date.today() at the 08:00 KST (23:00 UTC) run resolves to the previous day.
# KST has no DST, so a fixed +9 offset is correct year-round (no tzdata dependency).
KST = dt.timezone(dt.timedelta(hours=9))


def kst_today() -> dt.date:
    return dt.datetime.now(KST).date()


def period_labels(d: dt.date) -> dict[str, str]:
    """Calendar Year / Month / Week-of-month labels for grouping cards in a Notion view.

    Week starts Sunday (Korean wall-calendar convention) and the week containing the 1st of the
    month is week 1. Month is zero-padded so a plain string sort orders the select options
    chronologically ('2026 04월' before '2026 10월'). Derived from a card's Date, so English and
    Chinese cards bucket identically. See docs/notion.md.
    """
    first_dow = (d.replace(day=1).weekday() + 1) % 7  # weekday of the 1st, Sun=0 .. Sat=6
    week = (d.day + first_dow - 1) // 7 + 1
    return {
        "Year": f"{d.year}",
        "Month": f"{d.year} {d.month:02d}월",
        "Week": f"{d.year} {d.month:02d}월 {week}주",
    }
