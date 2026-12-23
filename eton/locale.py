"""Publication times and Hebrew newspaper typography."""

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

ISRAEL = ZoneInfo("Asia/Jerusalem")
DAYS = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]
MONTHS = [
    "ינואר",
    "פברואר",
    "מרץ",
    "אפריל",
    "מאי",
    "יוני",
    "יולי",
    "אוגוסט",
    "ספטמבר",
    "אוקטובר",
    "נובמבר",
    "דצמבר",
]


def issue_label(day):
    weekday = DAYS[day.weekday()]
    if weekday != "שבת":
        weekday = "יום " + weekday
    return f"{weekday}, {day.day} ב{MONTHS[day.month - 1]} {day.year}"


def timestamp(value):
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        try:
            stamp = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    if stamp.tzinfo is None:
        return None
    return stamp.astimezone(UTC)


def local_date(value):
    stamp = timestamp(value)
    return stamp.astimezone(ISRAEL).strftime("%d.%m.%Y · %H:%M") if stamp else value


def is_hebrew(text):
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum("א" <= c <= "ת" for c in letters) > len(letters) / 2
