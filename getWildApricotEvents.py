"""Fetch model events from Wild Apricot via the v2.2 API.

Setup:
    pip install -r requirements.txt
    Put WA_API_KEY=your-api-key in a .env file (Wild Apricot > Settings > Authorized applications)

Usage:
    python getWildApricotEvents.py                 # prints model events
    python getWildApricotEvents.py --start 12-01-2026 --weekday friday --week 2 --occurrences 6   # skip the prompts
    python getWildApricotEvents.py --out events.json
    python getWildApricotEvents.py --xlsx events.xlsx
"""
import argparse
import json
import os

from wildApricotCommon import (
    display_name,
    DEFAULT_OCCURRENCES,
    DEFAULT_WEEK,
    DEFAULT_WEEKDAY,
    WEEKDAY_NAMES,
    MAX_OCCURRENCES,
    get_account_id,
    get_model_events,
    make_session,
    parse_occurrences,
    format_dates,
    parse_start,
    parse_week,
    parse_weekday,
    recurring_dates,
    write_excel,
)
from recurrencePatterns import PATTERNS_FILE, load_patterns


def prompt_occurrences(args):
    """Ask how many dates to list, unless given as an argument."""
    occurrences_text = args.occurrences
    if occurrences_text is None:
        try:
            occurrences_text = input(f"How many dates to list, 1-{MAX_OCCURRENCES} (blank for {DEFAULT_OCCURRENCES}): ")
        except EOFError:  # no terminal to prompt on
            occurrences_text = ""
    try:
        occurrences = parse_occurrences(occurrences_text)
    except ValueError:
        raise SystemExit(f"Invalid number of dates {occurrences_text!r}; use a number from 1 to {MAX_OCCURRENCES}.")
    return occurrences


def prompt_weekday_and_week(args):
    """Ask for (week, weekday) unless given as arguments."""
    weekday_text = args.weekday
    if weekday_text is None:
        default_name = WEEKDAY_NAMES[DEFAULT_WEEKDAY]
        try:
            weekday_text = input(f"Which weekday, e.g. {default_name} (blank for {default_name}): ")
        except EOFError:  # no terminal to prompt on
            weekday_text = ""
    try:
        weekday = parse_weekday(weekday_text)
    except ValueError:
        raise SystemExit(f"Invalid weekday {weekday_text!r}; use a name like tuesday or tue.")

    week_text = args.week
    if week_text is None:
        try:
            week_text = input(f"Which {WEEKDAY_NAMES[weekday].title()} of the month, 1-4 (blank for {DEFAULT_WEEK}): ")
        except EOFError:  # no terminal to prompt on
            week_text = ""
    try:
        week = parse_week(week_text)
    except ValueError:
        raise SystemExit(f"Invalid week {week_text!r}; use a number from 1 to 4.")

    return week, weekday


def main():
    parser = argparse.ArgumentParser(description="Get Wild Apricot model events")
    parser.add_argument("--out", help="write events to this JSON file")
    parser.add_argument("--xlsx", help="write events to this Excel (.xlsx) file")
    parser.add_argument("--start", help="start date MM-DD-YYYY or MM/DD/YYYY (prompted for if omitted)")
    parser.add_argument(
        "--pattern", help=f"named recurrence pattern from {PATTERNS_FILE.name} (replaces the weekday and week prompts)"
    )
    parser.add_argument("--weekday", help="weekday name, e.g. tuesday (prompted for if omitted)")
    parser.add_argument("--week", help="which occurrence of the weekday in the month, 1-4 (prompted for if omitted)")
    parser.add_argument("--occurrences", help="how many dates to list, 1-24 (prompted for if omitted)")
    args = parser.parse_args()

    start_text = args.start
    if start_text is None:
        try:
            start_text = input("Start date (MM-DD-YYYY or MM/DD/YYYY, blank for today): ")
        except EOFError:  # no terminal to prompt on
            start_text = ""
    try:
        start = parse_start(start_text)
    except ValueError:
        raise SystemExit(f"Invalid start date {start_text!r}; use MM-DD-YYYY or MM/DD/YYYY.")

    if args.pattern:
        try:
            pattern = load_patterns()[args.pattern]
        except KeyError:
            raise SystemExit(f"Unknown pattern {args.pattern!r}; see {PATTERNS_FILE.name}.")
        except (OSError, ValueError) as exc:
            raise SystemExit(f"Could not load {PATTERNS_FILE.name}: {exc}")
        recurring = format_dates(pattern.dates(prompt_occurrences(args), start))
    else:
        week, weekday = prompt_weekday_and_week(args)
        recurring = recurring_dates(start, week, prompt_occurrences(args), weekday)

    api_key = os.environ.get("WA_API_KEY")
    if not api_key:
        raise SystemExit("Set the WA_API_KEY environment variable.")

    session = make_session(api_key)
    events = get_model_events(session, get_account_id(session))

    if args.xlsx:
        write_excel(events, args.xlsx, start, recurring=recurring)
        print(f"Wrote {len(events)} events to {args.xlsx}")
    if args.out:
        with open(args.out, "w") as f:
            json.dump(events, f, indent=2)
        print(f"Wrote {len(events)} events to {args.out}")
    if not args.xlsx and not args.out:
        for e in events:
            print(f"{display_name(e['Name'])}  next: {recurring}")
        print(f"\n{len(events)} model events")


if __name__ == "__main__":
    main()
