"""Browse model Wild Apricot events in a web browser.

Setup:
    pip install -r requirements.txt
    Put WA_API_KEY=your-api-key in a .env file

Usage:
    python getWildApricotEventsWeb.py
    then open http://127.0.0.1:5000

The API key stays on the server; the browser only sees the event data.
"""
import io
import os
import time
from datetime import date

from flask import Flask, jsonify, render_template_string, request, send_file

from wildApricotCommon import (
    WEEKDAY_NAMES,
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

CACHE_SECONDS = 600  # re-use fetched events for 10 minutes

app = Flask(__name__)
_cache = {"time": 0.0, "events": []}


def load_events(refresh=False):
    if refresh or time.time() - _cache["time"] > CACHE_SECONDS:
        api_key = os.environ.get("WA_API_KEY")
        if not api_key:
            raise RuntimeError("WA_API_KEY is not set in .env")
        session = make_session(api_key)
        events = get_model_events(session, get_account_id(session))
        _cache["events"] = events
        _cache["time"] = time.time()
    return _cache["events"]


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Model Events</title>
<style>
  body { font-family: system-ui, sans-serif; margin: 0 16px 32px; color: #222; }
  header { display: flex; flex-wrap: wrap; gap: 12px; align-items: center;
           padding: 16px 0; }
  h1 { font-size: 1.3rem; margin: 0 auto 0 0; }
  input, a.btn { font: inherit; padding: 6px 12px; border: 1px solid #bbb;
                 border-radius: 6px; background: #fff; color: inherit;
                 text-decoration: none; }
  button.btn { cursor: pointer; }
  form { display: flex; gap: 8px; align-items: center; margin: 0; }
  a.btn:hover { background: #f0f0f0; }
  table { border-collapse: collapse; width: 100%; }
  th, td { text-align: left; padding: 6px 10px; border-bottom: 1px solid #ddd; }
  th { position: sticky; top: 0; background: #f6f6f6; }
  .error { color: #b00020; padding: 16px 0; }
  .count { color: #666; }
</style>
</head>
<body>
<header>
  <h1>Model Events <span class="count">({{ events|length }})</span></h1>
  <form method="get" action="/">
    <label>Start date <input type="date" name="start" value="{{ start }}"></label>
    <label>Weekday <select name="weekday">
      {% for name in weekday_names %}<option value="{{ name }}"{% if name == weekday %} selected{% endif %}>{{ name.title() }}</option>{% endfor %}
    </select></label>
    <label>Which in month <input type="number" name="week" value="{{ week }}" min="1" max="4" style="width: 4em"></label>
    <label>Months <input type="number" name="months" value="{{ months }}" min="1" max="24" style="width: 4em"></label>
    <button class="btn" type="submit">Update</button>
  </form>
  <input id="filter" type="search" placeholder="Filter by name…">
  <a class="btn" href="/?refresh=1&start={{ start }}&weekday={{ weekday }}&week={{ week }}&months={{ months }}">Refresh</a>
  <a class="btn" href="/download.xlsx?start={{ start }}&weekday={{ weekday }}&week={{ week }}&months={{ months }}">Download Excel</a>
  <a class="btn" href="/events.json">JSON</a>
</header>
{% if error %}<div class="error">{{ error }}</div>{% else %}
<table id="events">
  <thead><tr><th>Name</th><th>Recurring Dates</th></tr></thead>
  <tbody>
  {% for e in events %}
    <tr>
      <td>{% if e.get("Url") %}<a href="{{ e.Url }}" target="_blank" rel="noopener">{{ e.Name }}</a>{% else %}{{ e.Name }}{% endif %}</td>
      <td>{{ recurring }}</td>
    </tr>
  {% endfor %}
  </tbody>
</table>
{% endif %}
<script>
  document.getElementById("filter").addEventListener("input", function () {
    var q = this.value.toLowerCase();
    document.querySelectorAll("#events tbody tr").forEach(function (row) {
      row.hidden = !row.cells[0].textContent.toLowerCase().includes(q);
    });
  });
</script>
</body>
</html>
"""


def start_from_request():
    """The ?start= date (the calendar sends YYYY-MM-DD), or today if missing or invalid."""
    text = request.args.get("start")
    for parse in (date.fromisoformat, parse_start):
        try:
            return parse(text)
        except (TypeError, ValueError):
            pass
    return date.today()


def weekday_from_request():
    """The ?weekday=name value as an index, or the default if missing or invalid."""
    try:
        return parse_weekday(request.args.get("weekday"))
    except ValueError:
        return parse_weekday(None)


def week_from_request():
    """The ?week=1-4 value, or the default if missing or invalid."""
    try:
        return parse_week(request.args.get("week"))
    except ValueError:
        return parse_week(None)


def months_from_request():
    """The ?months=1-24 value, or the default if missing or invalid."""
    try:
        return parse_months(request.args.get("months"))
    except ValueError:
        return parse_months(None)


@app.route("/")
def index():
    start = start_from_request()
    weekday = weekday_from_request()
    week = week_from_request()
    months = months_from_request()
    try:
        events = load_events(refresh=request.args.get("refresh") == "1")
        error = None
    except Exception as exc:  # show API/auth problems in the page
        events, error = [], f"Could not load events: {exc}"
    return render_template_string(
        PAGE,
        events=events,
        error=error,
        start=start.isoformat(),
        weekday=WEEKDAY_NAMES[weekday],
        weekday_names=WEEKDAY_NAMES,
        week=week,
        months=months,
        recurring=recurring_dates(start, week, months, weekday),
    )


@app.route("/events.json")
def events_json():
    return jsonify(load_events())


@app.route("/download.xlsx")
def download_xlsx():
    buf = io.BytesIO()
    write_excel(
        load_events(),
        buf,
        start_from_request(),
        week_from_request(),
        months_from_request(),
        weekday_from_request(),
    )
    buf.seek(0)
    return send_file(
        buf,
        as_attachment=True,
        download_name="events.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


if __name__ == "__main__":
    # Bound to localhost only: the page exposes your Wild Apricot data.
    app.run(host="127.0.0.1", port=5000)
