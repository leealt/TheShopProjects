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
import json
import os
import time
from datetime import date, datetime

from flask import Flask, jsonify, render_template_string, request, send_file

from wildApricotCommon import (
    DATE_FORMAT,
    MAX_OCCURRENCES,
    WEEKDAY_NAMES,
    WEEKDAYS,
    display_name,
    get_account_id,
    get_event,
    get_model_events,
    make_session,
    new_event_body,
    nth_xday,
    parse_occurrences,
    parse_start,
    parse_week,
    parse_weekday,
    write_event_bodies_excel,
    write_excel,
)
from recurrencePatterns import load_patterns

WEEK_OPTIONS = [(1, "First"), (2, "Second"), (3, "Third"), (4, "Fourth")]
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
  select.pattern { font: inherit; max-width: 16em; }
  input.count { width: 4em; }
  input.include { width: 1.1em; height: 1.1em; }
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
    <label>Which one in the month <select name="week">
      {% for number, label in week_options %}<option value="{{ number }}"{% if number == week %} selected{% endif %}>{{ label }}</option>{% endfor %}
    </select></label>
    <label>Number of dates to list (1-24) <input type="number" name="occurrences" value="{{ occurrences }}" min="1" max="24" style="width: 4em"></label>
    <button class="btn" type="submit">Update</button>
  </form>
  <input id="filter" type="search" placeholder="Filter by name…">
  <a class="btn" href="/?refresh=1&start={{ start }}&weekday={{ weekday }}&week={{ week }}&occurrences={{ occurrences }}">Refresh</a>
  <button class="btn" id="download-excel" type="button">Download Excel</button>
  <a class="btn" href="/events.json">JSON</a>
  <button class="btn" id="create-events" type="button">Create Events</button>
</header>
<form id="create-form" method="post" action="/create-events" target="_blank" hidden>
  <input type="hidden" name="selection">
</form>
{% if error %}<div class="error">{{ error }}</div>{% else %}
<table id="events">
  <thead><tr><th><input id="include-all" type="checkbox" checked aria-label="Check or uncheck all shown events"></th><th>Name</th><th>Pattern</th><th>Dates to list</th><th>Recurring Dates</th></tr></thead>
  <tbody>
  {% for e in events %}
    <tr data-id="{{ e.Id }}">
      <td><input class="include" type="checkbox" checked aria-label="Include {{ display_name(e.Name) }}"></td>
      <td>{% if e.get("Url") %}<a href="{{ e.Url }}" target="_blank" rel="noopener">{{ display_name(e.Name) }}</a>{% else %}{{ display_name(e.Name) }}{% endif %}</td>
      <td>
        <select class="pattern" aria-label="Recurrence pattern for {{ display_name(e.Name) }}">
          <option value="">Page settings above</option>
          {% for name in pattern_info if name %}<option value="{{ name }}" title="{{ pattern_summaries[name] }}">{{ name }}</option>{% endfor %}
        </select>
      </td>
      <td><input class="count" type="number" min="1" max="{{ max_occurrences }}" value="{{ pattern_info[''].default }}" aria-label="Number of dates to list for {{ display_name(e.Name) }}"></td>
      <td class="dates">{{ pattern_info[''].dates[:pattern_info[''].default]|join(", ") }}</td>
    </tr>
  {% endfor %}
  </tbody>
</table>
{% endif %}
<script>
  var PATTERNS = {{ pattern_info|tojson }};
  var MAX_COUNT = {{ max_occurrences }};
  var STORE_KEY = "eventPatterns";

  function savedRows() {
    try { return JSON.parse(localStorage.getItem(STORE_KEY)) || {}; } catch (e) { return {}; }
  }

  function clampCount(value, fallback) {
    var n = parseInt(value, 10);
    return n >= 1 ? Math.min(n, MAX_COUNT) : fallback;
  }

  function showRow(row) {
    var info = PATTERNS[row.querySelector("select.pattern").value];
    var n = clampCount(row.querySelector("input.count").value, info.default);
    row.querySelector(".dates").textContent = info.dates.slice(0, n).join(", ");
  }

  function saveRow(row) {
    var pattern = row.querySelector("select.pattern").value;
    var count = row.querySelector("input.count").value;
    var included = row.querySelector("input.include").checked;
    var all = savedRows();
    if (pattern || !included || parseInt(count, 10) !== PATTERNS[""].default) {
      all[row.dataset.id] = { pattern: pattern, occurrences: parseInt(count, 10), included: included };
    } else {
      delete all[row.dataset.id];
    }
    try { localStorage.setItem(STORE_KEY, JSON.stringify(all)); } catch (e) { /* storage unavailable */ }
  }

  var includeAll = document.getElementById("include-all");

  function shownRows() {
    return Array.prototype.filter.call(document.querySelectorAll("#events tbody tr"), function (row) {
      return !row.hidden;
    });
  }

  // The header box is checked when every shown row is, and half-way when only some are.
  function syncAll() {
    if (!includeAll) { return; }
    var boxes = shownRows().map(function (row) { return row.querySelector("input.include"); });
    var checked = boxes.filter(function (box) { return box.checked; }).length;
    includeAll.disabled = boxes.length === 0;
    includeAll.checked = boxes.length > 0 && checked === boxes.length;
    includeAll.indeterminate = checked > 0 && checked < boxes.length;
  }

  if (includeAll) {
    includeAll.addEventListener("change", function () {
      shownRows().forEach(function (row) {
        row.querySelector("input.include").checked = includeAll.checked;
        saveRow(row);
      });
      syncAll();
    });
  }

  var saved = savedRows();
  document.querySelectorAll("#events tbody tr").forEach(function (row) {
    var select = row.querySelector("select.pattern");
    var count = row.querySelector("input.count");
    var include = row.querySelector("input.include");
    var old = saved[row.dataset.id];
    if (typeof old === "string") { old = { pattern: old }; }  // earlier format: just the pattern name
    if (old) {
      if (old.pattern && PATTERNS[old.pattern]) { select.value = old.pattern; }
      count.value = clampCount(old.occurrences, PATTERNS[select.value].default);
      include.checked = old.included !== false;  // checked unless saved as unchecked
      showRow(row);
    }
    include.addEventListener("change", function () {
      saveRow(row);
      syncAll();
    });
    select.addEventListener("change", function () {
      count.value = PATTERNS[select.value].default;  // a new pattern starts at its own count
      showRow(row);
      saveRow(row);
    });
    count.addEventListener("input", function () {
      showRow(row);
      saveRow(row);
    });
  });

  // Send every checked row, with the dates currently shown for it, to the server.
  function sendChecked(action, target) {
    var selection = [];
    document.querySelectorAll("#events tbody tr").forEach(function (row) {
      if (!row.querySelector("input.include").checked) { return; }
      var dates = row.querySelector(".dates").textContent.split(", ").filter(Boolean);
      selection.push({ id: parseInt(row.dataset.id, 10), dates: dates });
    });
    if (!selection.length) {
      alert("Check at least one event first.");
      return;
    }
    var form = document.getElementById("create-form");
    form.action = action;
    form.target = target;
    form.elements.selection.value = JSON.stringify(selection);
    form.submit();
  }

  document.getElementById("create-events").addEventListener("click", function () {
    sendChecked("/create-events", "_blank");  // the JSON opens in a new tab
  });
  document.getElementById("download-excel").addEventListener("click", function () {
    sendChecked("/download.xlsx", "_self");  // a download leaves this page where it is
  });

  document.getElementById("filter").addEventListener("input", function () {
    var q = this.value.toLowerCase();
    document.querySelectorAll("#events tbody tr").forEach(function (row) {
      row.hidden = !row.cells[1].textContent.toLowerCase().includes(q);
    });
    syncAll();
  });
  syncAll();
</script>
</body>
</html>
"""


CREATE_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Create Events JSON</title>
<style>
  body { font-family: system-ui, sans-serif; margin: 0 16px 32px; color: #222; }
  header { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; padding: 16px 0; }
  h1 { font-size: 1.3rem; margin: 0 auto 0 0; }
  button, a.btn { font: inherit; padding: 6px 12px; border: 1px solid #bbb; border-radius: 6px;
                  background: #fff; color: inherit; text-decoration: none; cursor: pointer; }
  pre { background: #f6f6f6; border: 1px solid #ddd; border-radius: 6px; padding: 12px;
        overflow: auto; white-space: pre-wrap; word-break: break-word; }
  .error { color: #b00020; padding: 16px 0; }
  .note { color: #666; }
</style>
</head>
<body>
<header>
  <h1>Create Events JSON <span class="note">({{ count }} events)</span></h1>
  <button type="button" id="copy">Copy</button>
  <a class="btn" href="javascript:window.close()">Close</a>
</header>
{% if error %}<div class="error">{{ error }}</div>{% else %}
<p class="note">One body per new event, to send as <code>POST /accounts/{{ account_id }}/events</code>.
Nothing has been created in Wild Apricot.</p>
<pre id="json">{{ body }}</pre>
<script>
  document.getElementById("copy").addEventListener("click", function () {
    navigator.clipboard.writeText(document.getElementById("json").textContent);
    this.textContent = "Copied";
  });
</script>
{% endif %}
</body>
</html>
"""


def parse_selection(text):
    """Parse the posted [{"id": 1, "dates": ["MM-DD-YYYY", ...]}, ...] into (id, [date, ...]) pairs."""
    data = json.loads(text)
    if not isinstance(data, list) or not data:
        raise ValueError("nothing selected")
    selection = []
    for item in data:
        dates = [datetime.strptime(d, DATE_FORMAT).date() for d in item["dates"]]
        selection.append((int(item["id"]), dates))
    return selection


def build_bodies(selection):
    """Return (account_id, bodies): the JSON body for each new event in the selection."""
    known = {e["Id"] for e in load_events()}
    unknown = [event_id for event_id, _ in selection if event_id not in known]
    if unknown:
        raise ValueError(f"unknown events {unknown}")
    session = make_session(os.environ["WA_API_KEY"])
    account_id = get_account_id(session)
    bodies = []
    for event_id, dates in selection:
        model = get_event(session, account_id, event_id)
        bodies.extend(new_event_body(model, d) for d in dates)
    return account_id, bodies


@app.route("/create-events", methods=["POST"])
def create_events():
    try:
        account_id, bodies = build_bodies(parse_selection(request.form.get("selection", "")))
        error = None
    except Exception as exc:  # bad selection or an API problem: show it on the page
        bodies, account_id, error = [], "", f"Could not build the events: {exc}"
    return render_template_string(
        CREATE_PAGE,
        count=len(bodies),
        account_id=account_id,
        error=error,
        body=json.dumps(bodies, indent=2),
    )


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


def occurrences_from_request():
    """The ?occurrences=1-24 value, or the default if missing or invalid."""
    try:
        return parse_occurrences(request.args.get("occurrences"))
    except ValueError:
        return parse_occurrences(None)


@app.route("/")
def index():
    start = start_from_request()
    weekday = weekday_from_request()
    week = week_from_request()
    occurrences = occurrences_from_request()
    try:
        events = load_events(refresh=request.args.get("refresh") == "1")
        error = None
    except Exception as exc:  # show API/auth problems in the page
        events, error = [], f"Could not load events: {exc}"
    try:
        patterns = load_patterns()
    except (OSError, ValueError) as exc:  # keep the page working without the patterns
        patterns = {}
        error = error or f"Could not load recurrence patterns: {exc}"
    # Dates for each choice up to the maximum, so a row can show any number of them.
    def formatted(dates):
        return [d.strftime(DATE_FORMAT) for d in dates]

    page_dates = nth_xday(WEEKDAYS[weekday], n=week, occurrences=MAX_OCCURRENCES, today=start)
    pattern_info = {"": {"dates": formatted(page_dates), "default": occurrences}}
    for name, p in patterns.items():
        pattern_info[name] = {
            "dates": formatted(p.dates(start, MAX_OCCURRENCES)),
            "default": p.occurrences,
        }
    return render_template_string(
        PAGE,
        display_name=display_name,
        events=events,
        error=error,
        start=start.isoformat(),
        weekday=WEEKDAY_NAMES[weekday],
        weekday_names=WEEKDAY_NAMES,
        week_options=WEEK_OPTIONS,
        week=week,
        occurrences=occurrences,
        pattern_info=pattern_info,
        max_occurrences=MAX_OCCURRENCES,
        pattern_summaries={name: p.description or p.summary() for name, p in patterns.items()},
    )


@app.route("/events.json")
def events_json():
    return jsonify(load_events())


@app.route("/download.xlsx", methods=["GET", "POST"])
def download_xlsx():
    buf = io.BytesIO()
    if request.method == "POST":
        # The checked rows, one Excel row per new event: everything in the Create Events JSON.
        try:
            _, bodies = build_bodies(parse_selection(request.form.get("selection", "")))
        except Exception as exc:  # bad selection or an API problem
            return f"Could not build the Excel file: {exc}", 400
        write_event_bodies_excel(bodies, buf)
    else:  # a plain link: every event, using the page-wide settings in the query string
        write_excel(
            load_events(),
            buf,
            start_from_request(),
            week_from_request(),
            occurrences_from_request(),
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
