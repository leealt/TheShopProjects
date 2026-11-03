"""Fetch past events from Wild Apricot via the v2.2 API.

Setup:
    pip install -r requirements.txt
    Put WA_API_KEY=your-api-key in a .env file (Wild Apricot > Settings > Authorized applications)

Usage:
    python getWildApricotEvents.py                 # prints past events
    python getWildApricotEvents.py --out events.json
    python getWildApricotEvents.py --xlsx events.xlsx
    python getWildApricotEvents.py --xlsx events.xlsx --all   # every occurrence, not just the latest per name
"""
import argparse
import base64
import json
import os
from datetime import datetime

import requests
from dotenv import load_dotenv
from openpyxl import Workbook

load_dotenv()

AUTH_URL = "https://oauth.wildapricot.org/auth/token"
API_BASE = "https://api.wildapricot.org/v2.2"
PAGE_SIZE = 100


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


def get_past_events(session, account_id):
    """Return all events whose start date is before now, newest first."""
    now = datetime.now().strftime("%Y-%m-%d")
    events, skip = [], 0
    while True:
        resp = session.get(
            f"{API_BASE}/accounts/{account_id}/events",
            params={
                "$filter": f"StartDate lt {now}",
                "$sort": "ByStartDate desc",
                "$skip": skip,
                "$top": PAGE_SIZE,
                "$async": "false",
            },
            timeout=60,
        )
        resp.raise_for_status()
        batch = resp.json().get("Events", [])
        events.extend(batch)
        if len(batch) < PAGE_SIZE:
            return events
        skip += PAGE_SIZE


def name_key(name):
    """Normalize a name for comparison: drop a leading "(copy) ", ignore case."""
    name = name.strip()
    if name.lower().startswith("(copy) "):
        name = name[len("(copy) "):]
    return name.strip().lower()


def latest_by_name(events):
    """Keep only the most recent event for each name.

    Sorted newest first, then by name.
    """
    latest = {}
    for e in events:
        key = name_key(e["Name"])
        if key not in latest or e["StartDate"] > latest[key]["StartDate"]:
            latest[key] = e
    by_name = sorted(latest.values(), key=lambda e: name_key(e["Name"]))
    return sorted(by_name, key=lambda e: e["StartDate"], reverse=True)


def write_excel(events, path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Past Events"
    ws.append(["Start Date", "Name", "Id", "End Date", "Location", "Url"])
    for e in events:
        ws.append(
            [
                e.get("StartDate"),
                e.get("Name"),
                e.get("Id"),
                e.get("EndDate"),
                e.get("Location"),
                e.get("Url"),
            ]
        )
    ws.freeze_panes = "A2"
    for col, width in zip("ABCDEF", (24, 50, 12, 24, 30, 50)):
        ws.column_dimensions[col].width = width
    wb.save(path)


def main():
    parser = argparse.ArgumentParser(description="Get past Wild Apricot events")
    parser.add_argument("--out", help="write events to this JSON file")
    parser.add_argument("--xlsx", help="write events to this Excel (.xlsx) file")
    parser.add_argument(
        "--all", action="store_true", help="keep every occurrence instead of only the latest per name"
    )
    args = parser.parse_args()

    api_key = os.environ.get("WA_API_KEY")
    if not api_key:
        raise SystemExit("Set the WA_API_KEY environment variable.")

    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {get_token(api_key)}"
    session.headers["Accept"] = "application/json"

    events = get_past_events(session, get_account_id(session))
    if not args.all:
        events = latest_by_name(events)

    if args.xlsx:
        write_excel(events, args.xlsx)
        print(f"Wrote {len(events)} events to {args.xlsx}")
    if args.out:
        with open(args.out, "w") as f:
            json.dump(events, f, indent=2)
        print(f"Wrote {len(events)} events to {args.out}")
    if not args.xlsx and not args.out:
        for e in events:
            print(f"{e['StartDate']}  {e['Name']}  (id {e['Id']})")
        print(f"\n{len(events)} past events")


if __name__ == "__main__":
    main()
