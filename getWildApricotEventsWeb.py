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

import requests
from flask import Flask, jsonify, render_template_string, request, send_file

from getWildApricotEvents import (
    DATE_FORMAT,
    first_tuesdays,
    format_dates,
    get_account_id,
    get_model_events,
    parse_start,
    get_token,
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
        session = requests.Session()
        session.headers["Authorization"] = f"Bearer {get_token(api_key)}"
        session.headers["Accept"] = "application/json"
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
    <label>Start date <input type="text" name="start" value="{{ start }}" placeholder="MM-DD-YYYY" pattern="[0-9]{1,2}[-/][0-9]{1,2}[-/][0-9]{4}" size="12"></label>
    <button class="btn" type="submit">Update</button>
  </form>
  <input id="filter" type="search" placeholder="Filter by name…">
  <a class="btn" href="/?refresh=1&start={{ start }}">Refresh</a>
  <a class="btn" href="/download.xlsx?start={{ start }}">Download Excel</a>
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
    """The ?start=MM-DD-YYYY date, or today if missing or invalid."""
    try:
        return parse_start(request.args.get("start"))
    except ValueError:
        return parse_start(None)


@app.route("/")
def index():
    start = start_from_request()
    try:
        events = load_events(refresh=request.args.get("refresh") == "1")
        error = None
    except Exception as exc:  # show API/auth problems in the page
        events, error = [], f"Could not load events: {exc}"
    return render_template_string(
        PAGE,
        events=events,
        error=error,
        start=start.strftime(DATE_FORMAT),
        recurring=format_dates(first_tuesdays(today=start)),
    )


@app.route("/events.json")
def events_json():
    return jsonify(load_events())


@app.route("/download.xlsx")
def download_xlsx():
    buf = io.BytesIO()
    write_excel(load_events(), buf, start_from_request())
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
