"""Fetch model events from Wild Apricot via the v2.2 API.

Setup:
    pip install -r requirements.txt
    Put WA_API_KEY=your-api-key in a .env file (Wild Apricot > Settings > Authorized applications)

Usage:
    python getWildApricotEvents.py                 # prints model events
    python getWildApricotEvents.py --start 12-01-2026 --weekday friday --week 2 --months 6   # skip the prompts
    python getWildApricotEvents.py --out events.json
    python getWildApricotEvents.py --xlsx events.xlsx
"""
import argparse
import json
import os

from wildApricotCommon import (
    DEFAULT_MONTHS,
    DEFAULT_WEEK,
    DEFAULT_WEEKDAY,
    WEEKDAY_NAMES,
    MAX_MONTHS,
    get_account_id,
    get_model_events,
    make_session,
    parse_months,
    parse_start,
    parse_week,
    parse_weekday,
    recurring_dates,
    write_excel,
)


def main():
    parser = argparse.ArgumentParser(description="Get Wild Apricot model events")
    parser.add_argument("--out", help="write events to this JSON file")
    parser.add_argument("--xlsx", help="write events to this Excel (.xlsx) file")
    parser.add_argument("--start", help="start date MM-DD-YYYY or MM/DD/YYYY (prompted for if omitted)")
    parser.add_argument("--weekday", help="weekday name, e.g. tuesday (prompted for if omitted)")
    parser.add_argument("--week", help="which occurrence of the weekday in the month, 1-4 (prompted for if omitted)")
    parser.add_argument("--months", help="how many months of dates, 1-24 (prompted for if omitted)")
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

    months_text = args.months
    if months_text is None:
        try:
            months_text = input(f"How many months, 1-{MAX_MONTHS} (blank for {DEFAULT_MONTHS}): ")
        except EOFError:  # no terminal to prompt on
            months_text = ""
    try:
        months = parse_months(months_text)
    except ValueError:
        raise SystemExit(f"Invalid months {months_text!r}; use a number from 1 to {MAX_MONTHS}.")

    api_key = os.environ.get("WA_API_KEY")
    if not api_key:
        raise SystemExit("Set the WA_API_KEY environment variable.")

    session = make_session(api_key)
    events = get_model_events(session, get_account_id(session))

    if args.xlsx:
        write_excel(events, args.xlsx, start, week, months, weekday)
        print(f"Wrote {len(events)} events to {args.xlsx}")
    if args.out:
        with open(args.out, "w") as f:
            json.dump(events, f, indent=2)
        print(f"Wrote {len(events)} events to {args.out}")
    if not args.xlsx and not args.out:
        recurring = recurring_dates(start, week, months, weekday)
        for e in events:
            print(f"{e['Name']}  next: {recurring}")
        print(f"\n{len(events)} model events")


if __name__ == "__main__":
    main()
