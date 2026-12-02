"""Shared helpers for the Wild Apricot event scripts.

Used by getWildApricotEvents.py (command line) and getWildApricotEventsWeb.py (web).
Needs WA_API_KEY in the environment or a .env file.
"""
import base64
from datetime import date, datetime

import requests
from dateutil.rrule import FR, MO, MONTHLY, SA, SU, TH, TU, WE, rrule
from dotenv import load_dotenv
from openpyxl import Workbook

load_dotenv()

AUTH_URL = "https://oauth.wildapricot.org/auth/token"
API_BASE = "https://api.wildapricot.org/v2.2"
PAGE_SIZE = 100
MODEL_PREFIX = "(Model Event)"
DATE_FORMAT = "%m-%d-%Y"
WEEKDAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WEEKDAYS = [MO, TU, WE, TH, FR, SA, SU]  # same order as WEEKDAY_NAMES
DEFAULT_WEEKDAY = 1  # index into WEEKDAY_NAMES (tuesday), when the user doesn't say
DEFAULT_WEEK = 1  # which occurrence of the weekday in the month, when the user doesn't say
DEFAULT_MONTHS = 1  # how many months of dates, when the user doesn't say
MAX_MONTHS = 24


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


def make_session(api_key):
    """Return a requests session authorized with an access token for `api_key`."""
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {get_token(api_key)}"
    session.headers["Accept"] = "application/json"
    return session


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


def nth_xdays(weekday=TU, n=1, months=3, today=None):
    """Return the next `months` nth-`weekday`-of-the-month dates, on or after the start date.

    `weekday` is a dateutil weekday constant (MO, TU, WE, TH, FR, SA, SU).
    """
    today = today or date.today()
    rule = rrule(MONTHLY, dtstart=today, byweekday=weekday(n), count=months)
    return [d.date() for d in rule]


def parse_start(text):
    """Parse a MM-DD-YYYY or MM/DD/YYYY start date; blank means today."""
    text = (text or "").strip()
    if not text:
        return date.today()
    return datetime.strptime(text.replace("/", "-"), DATE_FORMAT).date()


def format_dates(dates):
    return ", ".join(d.strftime(DATE_FORMAT) for d in dates)


def parse_weekday(text):
    """Parse a weekday name ("tuesday" or "tue") into an index; blank means DEFAULT_WEEKDAY."""
    text = (text or "").strip().lower()
    if not text:
        return DEFAULT_WEEKDAY
    for index, name in enumerate(WEEKDAY_NAMES):
        if len(text) >= 3 and name.startswith(text):
            return index
    raise ValueError(text)


def parse_week(text):
    """Parse which occurrence of the weekday in the month (1-4); blank means DEFAULT_WEEK."""
    text = (text or "").strip()
    if not text:
        return DEFAULT_WEEK
    week = int(text)
    if not 1 <= week <= 4:
        raise ValueError(week)
    return week


def parse_months(text):
    """Parse how many months of dates (1-MAX_MONTHS); blank means DEFAULT_MONTHS."""
    text = (text or "").strip()
    if not text:
        return DEFAULT_MONTHS
    months = int(text)
    if not 1 <= months <= MAX_MONTHS:
        raise ValueError(months)
    return months


def recurring_dates(start=None, week=DEFAULT_WEEK, months=DEFAULT_MONTHS, weekday=DEFAULT_WEEKDAY):
    """Recurring dates for display, e.g. "02-09-2027, 03-09-2027, 04-13-2027".

    `weekday` is an index into WEEKDAY_NAMES.
    """
    return format_dates(nth_xdays(WEEKDAYS[weekday], n=week, months=months, today=start))


def write_excel(events, path, start=None, week=DEFAULT_WEEK, months=DEFAULT_MONTHS, weekday=DEFAULT_WEEKDAY):
    wb = Workbook()
    ws = wb.active
    ws.title = "Model Events"
    ws.append(["Name", "End Date", "Url", "Recurring Dates"])
    recurring = recurring_dates(start, week, months, weekday)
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
