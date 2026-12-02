"""Fetch model events from Wild Apricot via the v2.2 API.

Setup:
    pip install -r requirements.txt
    Put WA_API_KEY=your-api-key in a .env file (Wild Apricot > Settings > Authorized applications)

Usage:
    python getWildApricotEvents.py                 # prints model events
    python getWildApricotEvents.py --start 12-01-2026   # skip the start date prompt
    python getWildApricotEvents.py --out events.json
    python getWildApricotEvents.py --xlsx events.xlsx
"""
import argparse
import base64
import json
import os
from datetime import date, datetime
from tracemalloc import start

import requests
from dateutil.rrule import MONTHLY, TU, rrule
from dotenv import load_dotenv
from openpyxl import Workbook

load_dotenv()

AUTH_URL = "https://oauth.wildapricot.org/auth/token"
API_BASE = "https://api.wildapricot.org/v2.2"
PAGE_SIZE = 100
MODEL_PREFIX = "(Model Event)"
DATE_FORMAT = "%m-%d-%Y"


def get_token(api_key):
    creds = base64.b64encode(f"APIKEY:{api_key}".encode()).decode()
    resp = requests.post(
        AUTH_URL,
        headers={"Authorization": f"Basic {creds}"},
        data={"grant_type": "client_credentials", "scope": "auto"},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def get_account_id(session):
    resp = session.get(f"{API_BASE}/accounts", timeout=30)
    resp.raise_for_status()
    return resp.json()[0]["Id"]


def get_model_events(session, account_id):
    """Return events named "(Model Event) ...", newest first.

    The API only supports substring matching, so the filter is applied
    server-side with substringof and the prefix is confirmed here.
    """
    events, skip = [], 0
    while True:
        resp = session.get(
            f"{API_BASE}/accounts/{account_id}/events",
            params={
                "$filter": f"substringof(Name, '{MODEL_PREFIX}')",
                "$sort": "ByStartDate desc",
                "$skip": skip,
                "$top": PAGE_SIZE,
                "$async": "false",
            },
            timeout=60,
        )
        resp.raise_for_status()
        batch = resp.json().get("Events", [])
        events.extend(e for e in batch if e["Name"].startswith(MODEL_PREFIX))
        if len(batch) < PAGE_SIZE:
            return events
        skip += PAGE_SIZE


def first_tuesdays(months=3, today=None):
    """Return the next `months` first-Tuesdays-of-the-month, on or after the start date."""
    today = today or date.today()
    rule = rrule(MONTHLY, dtstart=today, byweekday=TU(1), count=months)
    return [d.date() for d in rule]

def nth_tuesdays(n=1, months=3, today=None):
    """Return the next `months` nth Tuesday-of-the-month, on or after the start date."""
    today = today or date.today()
    rule = rrule(MONTHLY, dtstart=today, byweekday=TU(n), count=months)
    return [d.date() for d in rule]

def parse_start(text):
    """Parse a MM-DD-YYYY or MM/DD/YYYY start date; blank means today."""
    text = (text or "").strip()
    if not text:
        return date.today()
    return datetime.strptime(text.replace("/", "-"), DATE_FORMAT).date()


def format_dates(dates):
    return ", ".join(d.strftime(DATE_FORMAT) for d in dates)


def write_excel(events, path, start=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "Model Events"
    ws.append(["Name", "End Date", "Url", "Recurring Dates"])
    recurring = format_dates(first_tuesdays(today=start))
    for e in events:
        ws.append(
            [
                e.get("Name"),
                e.get("EndDate"),
                e.get("Url"),
                recurring,
            ]
        )
    ws.freeze_panes = "A2"
    for col, width in zip("ABCD", (50, 24, 50, 36)):
        ws.column_dimensions[col].width = width
    wb.save(path)


def main():
    parser = argparse.ArgumentParser(description="Get Wild Apricot model events")
    parser.add_argument("--out", help="write events to this JSON file")
    parser.add_argument("--xlsx", help="write events to this Excel (.xlsx) file")
    parser.add_argument("--start", help="start date MM-DD-YYYY or MM/DD/YYYY (prompted for if omitted)")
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

    api_key = os.environ.get("WA_API_KEY")
    if not api_key:
        raise SystemExit("Set the WA_API_KEY environment variable.")

    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {get_token(api_key)}"
    session.headers["Accept"] = "application/json"

    events = get_model_events(session, get_account_id(session))

    if args.xlsx:
        write_excel(events, args.xlsx, start)
        print(f"Wrote {len(events)} events to {args.xlsx}")
    if args.out:
        with open(args.out, "w") as f:
            json.dump(events, f, indent=2)
        print(f"Wrote {len(events)} events to {args.out}")
    if not args.xlsx and not args.out:
        # recurring = format_dates(first_tuesdays(today=start))
        recurring = format_dates(nth_tuesdays(n=2, today=start))
        for e in events:
            print(f"{e['Name']}  next: {recurring}")
        print(f"\n{len(events)} model events")


if __name__ == "__main__":
    main()
