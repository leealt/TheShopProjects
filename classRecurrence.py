"""Calculate how often each class recurs and when it is next expected.

Reads events.json, merges name variants, and writes class_recurrence.xlsx
with an "Event Counts" sheet and a "Recurrence" sheet.
"""
import collections
import json
import re
import statistics
from datetime import date, timedelta

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

EVENTS_FILE = "events.json"
OUTPUT_FILE = "class_recurrence.xlsx"
MIN_DATES = 3          # need at least this many distinct dates to find a pattern
INACTIVE_MIN_DAYS = 60  # inactive if last date is older than this AND 2x the usual gap


def clean_name(name):
    """Strip the '(copy)' prefix and '(Family Friendly)' suffix."""
    name = re.sub(r"^\(copy\)\s*", "", name.strip(), flags=re.I)
    name = re.sub(r"\s*\(family friendly\)", "", name, flags=re.I)
    return name.strip()


def merge_key(name):
    """Case- and whitespace-insensitive key used to merge variants."""
    return re.sub(r"\s+", " ", clean_name(name)).lower()


def group_events(events):
    """Return ({key: [start datetime strings]}, {key: display name})."""
    groups = collections.defaultdict(list)
    display = {}
    for event in events:
        key = merge_key(event["Name"])
        groups[key].append(event["StartDate"])
        display.setdefault(key, clean_name(event["Name"]))
    return groups, display


def next_expected(last, step_days, today):
    """Add step_days to last until the date is on or after today."""
    nxt = last + timedelta(days=step_days)
    while nxt < today:
        nxt += timedelta(days=step_days)
    return nxt


def analyze(starts, today):
    """Return the recurrence stats for one class, or None if too few dates."""
    dates = sorted({date.fromisoformat(s[:10]) for s in starts})
    if len(dates) < MIN_DATES:
        return None

    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    median_gap = statistics.median(gaps)
    step = max(7, round(median_gap / 7) * 7)  # snap to whole weeks
    last = dates[-1]

    weekday = collections.Counter(d.strftime("%a") for d in dates).most_common(1)[0][0]
    times = [t for t, _ in collections.Counter(s[11:16] for s in starts).most_common(2)]

    inactive = (today - last).days > max(2 * step, INACTIVE_MIN_DAYS)
    return {
        "dates": len(dates),
        "weekday": weekday,
        "times": ", ".join(times),
        "median_gap": median_gap,
        "min_gap": min(gaps),
        "max_gap": max(gaps),
        "last": last,
        "status": "Inactive (no recent dates)" if inactive else "Active",
        "next": "n/a" if inactive else next_expected(last, step, today),
    }


def style_sheet(ws):
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="305496")
    ws.freeze_panes = "A2"
    for i, column in enumerate(ws.columns, 1):
        width = max(len(str(c.value or "")) for c in column) + 2
        ws.column_dimensions[get_column_letter(i)].width = min(60, width)
        for c in column:
            if isinstance(c.value, date):
                c.number_format = "yyyy-mm-dd"


def main():
    today = date.today()
    with open(EVENTS_FILE) as f:
        events = json.load(f)
    groups, display = group_events(events)

    wb = Workbook()
    counts = wb.active
    counts.title = "Event Counts"
    counts.append(["Event", "Count", "Distinct Dates", "First Date", "Last Date"])
    recurrence = wb.create_sheet("Recurrence")
    recurrence.append([
        "Event", "Events", "Distinct Dates", "Usual Weekday", "Usual Start Time(s)",
        "Median Gap (days)", "Min Gap", "Max Gap", "Last Scheduled Date",
        "Status", "Next Expected Date",
    ])

    for key, starts in sorted(groups.items(), key=lambda kv: (-len(kv[1]), display[kv[0]])):
        dates = sorted({date.fromisoformat(s[:10]) for s in starts})
        counts.append([display[key], len(starts), len(dates), dates[0], dates[-1]])

        stats = analyze(starts, today)
        if stats:
            recurrence.append([
                display[key], len(starts), stats["dates"], stats["weekday"], stats["times"],
                stats["median_gap"], stats["min_gap"], stats["max_gap"], stats["last"],
                stats["status"], stats["next"],
            ])

    style_sheet(counts)
    style_sheet(recurrence)
    wb.save(OUTPUT_FILE)
    print(f"Wrote {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
