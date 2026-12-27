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
    DEFAULT_OCCURRENCES,
    MAX_OCCURRENCES,
    display_name,
    get_account_id,
    get_event,
    get_model_events,
    make_session,
    new_event_body,
    parse_occurrences,
    parse_start,
    parse_time,
    parse_week,
    parse_weekday,
    write_event_bodies_excel,
    write_excel,
)
from recurrencePatterns import load_patterns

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


PAGE = r"""<!doctype html>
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
  td.time { white-space: nowrap; }
  input.manual { font: inherit; }
  input.manual.bad { border-color: #b00020; }
  .msg { color: #b00020; font-size: 0.85em; }
  select.pattern:has(option.invalid:checked) { color: #b00020; font-weight: bold; }
  input.include { width: 1.1em; height: 1.1em; }
</style>
</head>
<body>
<header>
  <h1>Model Events <span class="count">({{ events|length }})</span></h1>
  <form method="get" action="/">
    <label>Start date <input type="date" name="start" value="{{ start }}"></label>
    <button class="btn" type="submit">Update</button>
  </form>
  <input id="filter" type="search" placeholder="Filter by name…">
  <a class="btn" href="/?refresh=1&start={{ start }}">Refresh</a>
  <button class="btn" id="download-excel" type="button">Download Excel</button>
  <a class="btn" href="/events.json">JSON</a>
  <button class="btn" id="create-events" type="button">Create Events</button>
</header>
<form id="create-form" method="post" action="/create-events" target="_blank" hidden>
  <input type="hidden" name="selection">
</form>
{% if error %}<div class="error">{{ error }}</div>{% else %}
<table id="events">
  <thead><tr><th><input id="include-all" type="checkbox" aria-label="Check or uncheck all shown events"></th><th>Name</th><th>Start time</th><th>End time</th><th>Pattern</th><th>Dates to list</th><th>Recurring Dates</th></tr></thead>
  <tbody>
  {% for e in events %}
    {% set chosen = row_patterns.get(e.Id, "") %}
    <tr data-id="{{ e.Id }}">
      <td><input class="include" type="checkbox"{% if chosen not in ("", "INVALID", "manual") %} checked{% endif %} aria-label="Include {{ display_name(e.Name) }}"></td>
      <td>{{ display_name(e.Name) }}</td>
      <td class="time">{{ time_of(e.get('StartDate')) }}</td>
      <td class="time">{{ time_of(e.get('EndDate')) }}</td>
      <td>
        <select class="pattern" aria-label="Recurrence pattern for {{ display_name(e.Name) }}">
          <option value="manual"{% if chosen == "manual" %} selected{% endif %}>Manual</option>
          <option value=""{% if chosen == "" %} selected{% endif %}>None</option>
          {% if chosen == "INVALID" %}<option value="INVALID" class="invalid" selected>INVALID</option>{% endif %}
          {% for name in pattern_info if name %}<option value="{{ name }}" title="{{ pattern_summaries[name] }}"{% if name == chosen %} selected{% endif %}>{{ name }}</option>{% endfor %}
        </select>
      </td>
      <td><input class="count" type="number"{% if chosen in ("", "INVALID", "manual") %} disabled{% endif %} min="1" max="{{ max_occurrences }}" value="{{ pattern_info[''].default }}" aria-label="Number of dates to list for {{ display_name(e.Name) }}"></td>
      <td class="dates">
        <span class="out">{% if chosen not in ("", "INVALID", "manual") %}{{ pattern_info[chosen].dates[:pattern_info[chosen].default]|join(", ") }}{% endif %}</span>
        <input class="manual" type="text" size="36" placeholder="MM-DD-YYYY, MM-DD-YYYY"{% if chosen != "manual" %} hidden{% endif %} aria-label="Dates for {{ display_name(e.Name) }}, separated by commas">
        <div class="msg" role="alert"></div>
      </td>
    </tr>
  {% endfor %}
  </tbody>
</table>
{% endif %}
<script>
  var PATTERNS = {{ js_info|tojson }};
  var MAX_COUNT = {{ max_occurrences }};

  // Earlier versions remembered each row's choices in the browser; clear what they left behind.
  try { localStorage.removeItem("eventPatterns"); } catch (e) { /* storage unavailable */ }

  function clampCount(value, fallback) {
    var n = parseInt(value, 10);
    return n >= 1 ? Math.min(n, MAX_COUNT) : fallback;
  }

  var DATE_PATTERN = /^(\d{1,2})[-\/](\d{1,2})[-\/](\d{4})$/;

  function pad(n) { return (n < 10 ? "0" : "") + n; }

  // Dates typed by hand: MM-DD-YYYY (or MM/DD/YYYY), separated by commas when there are several.
  function parseManual(text) {
    var value = text.trim();
    if (!value) { return { dates: [], error: "" }; }
    var dates = [], seen = {};
    var parts = value.split(",");
    for (var i = 0; i < parts.length; i++) {
      var part = parts[i].trim();
      if (!part) { return { dates: [], error: "Remove the extra comma." }; }
      var m = DATE_PATTERN.exec(part);
      if (!m) {
        return { dates: [], error: "\"" + part + "\" is not one date as MM-DD-YYYY. Separate several dates with commas." };
      }
      var month = +m[1], day = +m[2], year = +m[3], d = new Date(year, month - 1, day);
      if (d.getFullYear() !== year || d.getMonth() !== month - 1 || d.getDate() !== day) {
        return { dates: [], error: part + " is not a real date." };
      }
      var date = pad(month) + "-" + pad(day) + "-" + year;
      if (seen[date]) { return { dates: [], error: date + " is listed twice." }; }
      seen[date] = true;
      dates.push(date);
    }
    return { dates: dates, error: "" };
  }

  // Show or clear the problem with a row's hand-typed dates; returns what was parsed.
  function checkManual(row) {
    var box = row.querySelector("input.manual");
    var result = parseManual(box.value);
    row.querySelector(".msg").textContent = result.error;
    box.classList.toggle("bad", !!result.error);
    return result;
  }

  function showRow(row) {
    var pattern = row.querySelector("select.pattern").value;
    var info = PATTERNS[pattern];
    var manual = pattern === "manual";
    var n = clampCount(row.querySelector("input.count").value, info.default);
    // "None", INVALID and Manual have no pattern dates to count.
    row.querySelector("input.count").disabled = manual || !info.dates.length;
    row.querySelector("input.manual").hidden = !manual;
    row.querySelector(".out").textContent = manual ? "" : info.dates.slice(0, n).join(", ");
    if (manual) { checkManual(row); } else { row.querySelector(".msg").textContent = ""; }
  }

  // A row is checked when it has dates: a real pattern, or valid hand-typed dates.
  function autoCheck(row) {
    var pattern = row.querySelector("select.pattern").value;
    var include = row.querySelector("input.include");
    if (pattern === "manual") {
      var result = checkManual(row);
      include.checked = !result.error && result.dates.length > 0;
    } else {
      include.checked = pattern !== "" && pattern !== "INVALID";
    }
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
      });
      syncAll();
    });
  }

  document.querySelectorAll("#events tbody tr").forEach(function (row) {
    var select = row.querySelector("select.pattern");
    var count = row.querySelector("input.count");
    var include = row.querySelector("input.include");
    include.addEventListener("change", syncAll);
    select.addEventListener("change", function () {
      showRow(row);
      autoCheck(row);
      syncAll();
    });
    var manualBox = row.querySelector("input.manual");
    manualBox.addEventListener("input", function () {
      autoCheck(row);
      syncAll();
    });
    manualBox.addEventListener("change", function () {  // tidy up to MM-DD-YYYY, MM-DD-YYYY
      var result = checkManual(row);
      if (!result.error && result.dates.length) { manualBox.value = result.dates.join(", "); }
    });
    count.addEventListener("input", function () { showRow(row); });
    showRow(row);
  });

  // Send every checked row, with the dates currently shown for it, to the server.
  function sendChecked(action, target) {
    var selection = [], problems = [], firstBad = null;
    document.querySelectorAll("#events tbody tr").forEach(function (row) {
      if (!row.querySelector("input.include").checked) { return; }
      var dates;
      if (row.querySelector("select.pattern").value === "manual") {
        var result = checkManual(row);
        if (result.error) {
          problems.push(row.cells[1].textContent.trim() + ": " + result.error);
          firstBad = firstBad || row.querySelector("input.manual");
          return;
        }
        dates = result.dates;
      } else {
        dates = row.querySelector(".out").textContent.split(", ").filter(Boolean);
      }
      if (dates.length) { selection.push({ id: parseInt(row.dataset.id, 10), dates: dates }); }
    });
    if (problems.length) {
      alert("Fix these dates first:\n" + problems.join("\n"));
      firstBad.focus();
      return;
    }
    if (!selection.length) {
      alert("Check at least one event and give it a pattern or some dates first.");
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


def time_of(iso_text):
    """The "HH:MM" time of day of an ISO date-time text, or "" if there isn't one."""
    try:
        return datetime.fromisoformat(iso_text).strftime("%H:%M")
    except (TypeError, ValueError):
        return ""


def parse_selection(text):
    """Parse the posted selection into (id, [date, ...], start_time, end_time) tuples.

    The text is [{"id": 1, "dates": ["MM-DD-YYYY", ...], "start": "HH:MM", "end": "HH:MM"}, ...];
    a blank or missing time means "keep the model event's".
    """
    data = json.loads(text)
    if not isinstance(data, list) or not data:
        raise ValueError("nothing selected")
    selection = []
    for item in data:
        dates = [datetime.strptime(d, DATE_FORMAT).date() for d in item["dates"]]
        selection.append(
            (int(item["id"]), dates, parse_time(item.get("start")), parse_time(item.get("end")))
        )
    return selection


RECURRENCE_TAG = "recurrence:"


def tag_pattern(event, patterns):
    """The pattern named by an event's "recurrence:<name>" tag.

    Returns "manual" when the event has no such tag (or the tag says "manual"), the
    pattern's name when it matches one (ignoring case and spaces around the name), and
    "INVALID" when it matches none.
    """
    for tag in event.get("Tags") or []:
        if tag.lower().startswith(RECURRENCE_TAG):
            wanted = tag[len(RECURRENCE_TAG):].strip().lower()
            if wanted == "manual":
                return "manual"
            return next((name for name in patterns if name.lower() == wanted), "INVALID")
    return "manual"


def build_bodies(selection):
    """Return (account_id, bodies): the JSON body for each new event in the selection."""
    known = {e["Id"] for e in load_events()}
    unknown = [event_id for event_id, *_ in selection if event_id not in known]
    if unknown:
        raise ValueError(f"unknown events {unknown}")
    session = make_session(os.environ["WA_API_KEY"])
    account_id = get_account_id(session)
    bodies = []
    for event_id, dates, start_time, end_time in selection:
        model = get_event(session, account_id, event_id)
        bodies.extend(new_event_body(model, d, start_time, end_time) for d in dates)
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
    try:
        events = load_events(refresh=request.args.get("refresh") == "1")
        # By the name as shown (ignoring case), then by the start time shown.
        events = sorted(events, key=lambda e: (display_name(e["Name"]).casefold(), time_of(e.get("StartDate"))))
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

    # A row starts with no pattern ("" = None), which has no dates.
    pattern_info = {"": {"dates": [], "default": DEFAULT_OCCURRENCES}}
    for name, p in patterns.items():
        pattern_info[name] = {
            "dates": formatted(p.dates(MAX_OCCURRENCES, start)),
            "default": DEFAULT_OCCURRENCES,
        }
    no_dates = {"dates": [], "default": DEFAULT_OCCURRENCES}
    js_info = {**pattern_info, "INVALID": no_dates, "manual": no_dates}
    row_patterns = {e["Id"]: tag_pattern(e, patterns) for e in events}
    return render_template_string(
        PAGE,
        display_name=display_name,
        time_of=time_of,
        js_info=js_info,
        row_patterns=row_patterns,
        events=events,
        error=error,
        start=start.isoformat(),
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
