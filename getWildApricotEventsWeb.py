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
import secrets
import time
from datetime import date, datetime
from urllib.parse import urlsplit

from flask import Flask, abort, g, jsonify, render_template_string, request, send_file

from wildApricotCommon import (
    get_api_key,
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

# Limits on what one Create Events / Download Excel request may ask for, so a request can't
# trigger an unbounded number of Wild Apricot calls or an enormous file.
MAX_SELECTED_EVENTS = 50
MAX_DATES_PER_EVENT = 10
MAX_NEW_EVENTS = 100

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 128 * 1024  # posted forms are tiny; refuse anything big
_cache = {"time": 0.0, "events": []}

# Where a form may send the browser: this app, plus Microsoft sign-in, which App Service
# Authentication redirects to when a session has expired.
FORM_TARGETS = "'self' https://login.microsoftonline.com"


UNAVAILABLE = "Could not reach Wild Apricot or the API key. The details are in the app's log."


class SelectionError(ValueError):
    """A problem with what the browser sent. Its message is safe to show on the page."""


@app.before_request
def security_checks():
    """Give each response a fresh nonce for its inline script and style, and refuse
    cross-site form posts (CSRF): a POST must come from one of this app's own pages."""
    g.csp_nonce = secrets.token_urlsafe(16)
    if request.method == "POST":
        source = request.headers.get("Origin") or request.headers.get("Referer") or ""
        if urlsplit(source).netloc != request.host:
            app.logger.warning("Refused a POST to %s from %r", request.path, source)
            abort(403, "Requests must come from this app's own pages.")


@app.context_processor
def template_globals():
    return {"csp_nonce": g.get("csp_nonce", "")}


@app.after_request
def security_headers(response):
    """Browser protections for every response."""
    nonce = g.get("csp_nonce", "")
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; "
        f"script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
        "img-src 'self' data:; "
        f"form-action {FORM_TARGETS}; "
        "frame-ancestors 'none'; base-uri 'none'"
    )
    response.headers["X-Frame-Options"] = "DENY"  # no embedding in other sites
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store"  # pages hold member data
    # Behind App Service, HTTPS ends at Azure's front end, which says so in this header.
    if request.is_secure or request.headers.get("X-Forwarded-Proto") == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


def load_events(refresh=False):
    if refresh or time.time() - _cache["time"] > CACHE_SECONDS:
        session = make_session(get_api_key())
        events = get_model_events(session, get_account_id(session))
        _cache["events"] = events
        _cache["time"] = time.time()
    return _cache["events"]


THEME_CSS = r"""
  :root {
    color-scheme: light dark;
    --bg: #f6f4f0; --surface: #ffffff; --surface-2: #faf8f5; --border: #e7e2da;
    --text: #1f1c18; --muted: #6d665c; --accent: #c2410c; --accent-hover: #9a3412;
    --on-accent: #ffffff; --accent-soft: #fff3ea; --danger: #b42318; --danger-soft: #fdecea;
    --ring: rgba(194, 65, 12, 0.28);
    --shadow: 0 1px 2px rgba(31, 28, 24, 0.05), 0 10px 30px rgba(31, 28, 24, 0.07);
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #121110; --surface: #1c1a17; --surface-2: #23201c; --border: #35302a;
      --text: #f3efe8; --muted: #a59e93; --accent: #fb923c; --accent-hover: #fdba74;
      --on-accent: #1d1206; --accent-soft: #2a1c11; --danger: #f97066; --danger-soft: #2c1715;
      --ring: rgba(251, 146, 60, 0.32);
      --shadow: 0 1px 2px rgba(0, 0, 0, 0.3), 0 10px 30px rgba(0, 0, 0, 0.35);
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 28px clamp(16px, 4vw, 44px) 48px; background: var(--bg); color: var(--text);
    font: 15px/1.45 ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  }
  .wrap { max-width: 1440px; margin: 0 auto; }
  .top { display: flex; flex-wrap: wrap; gap: 16px 24px; align-items: center; justify-content: space-between;
         margin-bottom: 20px; }
  .title { display: flex; gap: 14px; align-items: center; }
  .mark { width: 44px; height: 44px; border-radius: 12px; display: grid; place-items: center; flex: none;
          background: linear-gradient(135deg, var(--accent), #ea580c 60%, #f59e0b); color: #fff;
          box-shadow: 0 6px 18px var(--ring); }
  h1 { font-size: 1.45rem; line-height: 1.15; margin: 0; letter-spacing: -0.01em; }
  .sub { margin: 2px 0 0; color: var(--muted); font-size: 0.9rem; }
  .btn, input, select {
    font: inherit; font-size: 0.9rem; color: var(--text); background: var(--surface);
    border: 1px solid var(--border); border-radius: 9px; padding: 7px 12px;
    transition: border-color 0.15s, box-shadow 0.15s, background 0.15s;
  }
  .btn { cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 6px;
         font-weight: 500; white-space: nowrap; }
  .btn:hover { border-color: var(--muted); }
  .btn.ghost { background: transparent; }
  .btn.primary { background: var(--accent); border-color: var(--accent); color: var(--on-accent); font-weight: 600; }
  .btn.primary:hover { background: var(--accent-hover); border-color: var(--accent-hover); }
  .btn:focus-visible, input:focus-visible, select:focus-visible {
    outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px var(--ring);
  }
  .error { background: var(--danger-soft); color: var(--danger); border: 1px solid var(--danger);
           border-radius: 12px; padding: 14px 16px; }
"""


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Model Events</title>
<style nonce="{{ csp_nonce }}">""" + THEME_CSS + r"""
  .stats { display: flex; flex-wrap: wrap; gap: 8px; }
  .stat { background: var(--surface); border: 1px solid var(--border); border-radius: 999px;
          padding: 5px 12px; font-size: 0.85rem; color: var(--muted); }
  .stat b { color: var(--text); font-variant-numeric: tabular-nums; margin-right: 3px; }
  .stat.warn { border-color: var(--danger); color: var(--danger); background: var(--danger-soft); }
  .stat.warn b { color: var(--danger); }
  .toolbar { display: flex; flex-wrap: wrap; gap: 10px 12px; align-items: center; margin-bottom: 16px;
             background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
             padding: 12px; box-shadow: var(--shadow); }
  .start-form { display: flex; gap: 8px; align-items: center; margin: 0; }
  .start-form label { display: flex; gap: 8px; align-items: center; color: var(--muted); font-size: 0.85rem; }
  .search { flex: 1 1 220px; min-width: 0; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-left: auto; }
  .selected { color: var(--muted); font-size: 0.85rem; font-variant-numeric: tabular-nums; margin-right: 4px; }
  .table-card { background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
                box-shadow: var(--shadow); overflow: auto; max-height: calc(100vh - 230px); min-height: 260px; }
  table { border-collapse: separate; border-spacing: 0; width: 100%; min-width: 980px; }
  th { position: sticky; top: 0; z-index: 1; background: var(--surface-2); text-align: left;
       font-size: 0.72rem; font-weight: 650; letter-spacing: 0.07em; text-transform: uppercase;
       color: var(--muted); padding: 11px 12px; border-bottom: 1px solid var(--border); }
  td { padding: 10px 12px; border-bottom: 1px solid var(--border); vertical-align: middle; }
  tbody tr:last-child td { border-bottom: 0; }
  tbody tr { transition: background 0.15s; }
  tbody tr:hover td { background: var(--surface-2); }
  tbody tr:has(input.include:checked) td { background: var(--accent-soft); }
  tbody tr:has(input.include:checked) td:first-child { box-shadow: inset 3px 0 0 var(--accent); }
  th:first-child, td:first-child { width: 44px; padding-left: 16px; }
  td.name { font-weight: 550; }
  td.time { white-space: nowrap; color: var(--muted); font-variant-numeric: tabular-nums; }
  input[type="checkbox"] { width: 17px; height: 17px; padding: 0; accent-color: var(--accent); cursor: pointer; }
  select.pattern {
    appearance: none; -webkit-appearance: none; max-width: 15em; padding-right: 30px; cursor: pointer;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%23948c80' stroke-width='2.5' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");
    background-repeat: no-repeat; background-position: right 10px center;
  }
  select.pattern:has(option.invalid:checked) { color: var(--danger); border-color: var(--danger);
                                               background-color: var(--danger-soft); font-weight: 650; }
  input.count { width: 4.6em; font-variant-numeric: tabular-nums; }
  input:disabled { opacity: 0.4; cursor: not-allowed; }
  td.dates { min-width: 18em; }
  .out { font-variant-numeric: tabular-nums; font-size: 0.88rem; }
  input.manual { width: 100%; min-width: 18em; font-variant-numeric: tabular-nums; }
  input.manual.bad { border-color: var(--danger); box-shadow: 0 0 0 3px var(--danger-soft); }
  .msg { color: var(--danger); font-size: 0.8rem; margin-top: 5px; }
  .msg:empty { display: none; }
  @media (max-width: 640px) {
    .actions { margin-left: 0; width: 100%; }
    .table-card { max-height: none; }
  }
</style>
</head>
<body>
<div class="wrap">
<header class="top">
  <div class="title">
    <div class="mark" aria-hidden="true">
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
           stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="17" rx="3"/>
        <path d="M8 2v4M16 2v4M3 10h18"/><path d="M15.5 14.5a3.5 3.5 0 1 1-1-2.5"/><path d="M15 11v2.2h-2.2"/></svg>
    </div>
    <div>
      <h1>Model Events</h1>
      <p class="sub">Plan recurring classes from your Wild Apricot model events</p>
    </div>
  </div>
  <div class="stats">
    <span class="stat"><b>{{ events|length }}</b>events</span>
    <span class="stat"><b>{{ stats.patterned }}</b>on a pattern</span>
    <span class="stat"><b>{{ stats.manual }}</b>manual</span>
    {% if stats.invalid %}<span class="stat warn"><b>{{ stats.invalid }}</b>invalid tag{{ "s" if stats.invalid != 1 }}</span>{% endif %}
  </div>
</header>
<section class="toolbar" aria-label="Controls">
  <form class="start-form" method="get" action="/">
    <label>Start date <input type="date" name="start" value="{{ start }}"></label>
    <button class="btn" type="submit">Update</button>
  </form>
  <input id="filter" class="search" type="search" placeholder="Filter by name…" aria-label="Filter by name">
  <div class="actions">
    <span id="selected-count" class="selected" aria-live="polite"></span>
    <a class="btn ghost" href="/?refresh=1&start={{ start }}">Refresh</a>
    <a class="btn ghost" href="/events.json">JSON</a>
    <button class="btn" id="download-excel" type="button">Download Excel</button>
    <button class="btn primary" id="create-events" type="button">Create Events</button>
  </div>
</section>
<form id="create-form" method="post" action="/create-events" target="_blank" hidden>
  <input type="hidden" name="selection">
</form>
{% if error %}<div class="error">{{ error }}</div>{% else %}
<div class="table-card">
<table id="events">
  <thead><tr><th><input id="include-all" type="checkbox" aria-label="Check or uncheck all shown events"></th><th>Name</th><th>Start time</th><th>End time</th><th>Pattern</th><th>Dates to list</th><th>Recurring Dates</th></tr></thead>
  <tbody>
  {% for e in events %}
    {% set chosen = row_patterns.get(e.Id, "") %}
    <tr data-id="{{ e.Id }}">
      <td><input class="include" type="checkbox"{% if chosen not in ("", "INVALID", "manual") %} checked{% endif %} aria-label="Include {{ display_name(e.Name) }}"></td>
      <td class="name">{{ display_name(e.Name) }}</td>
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
</div>
{% endif %}
</div>
<script nonce="{{ csp_nonce }}">
  var PATTERNS = {{ js_info|tojson }};
  var MAX_COUNT = {{ max_occurrences }};
  var MAX_DATES = {{ max_dates_per_event }};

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
    if (dates.length > MAX_DATES) { return { dates: [], error: "At most " + MAX_DATES + " dates per event." }; }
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
    var counter = document.getElementById("selected-count");
    if (counter) {
      counter.textContent = document.querySelectorAll("#events tbody input.include:checked").length + " selected";
    }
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


CREATE_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Create Events JSON</title>
<style nonce="{{ csp_nonce }}">""" + THEME_CSS + r"""
  .actions { display: flex; gap: 8px; }
  .note { color: var(--muted); margin: 0 0 12px; }
  code { font: 0.85em ui-monospace, SFMono-Regular, Menlo, monospace; background: var(--surface-2);
         border: 1px solid var(--border); border-radius: 6px; padding: 1px 6px; }
  pre { margin: 0; background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
        box-shadow: var(--shadow); padding: 18px 20px; overflow: auto; max-height: calc(100vh - 190px);
        white-space: pre-wrap; word-break: break-word;
        font: 0.82rem/1.55 ui-monospace, SFMono-Regular, Menlo, monospace; }
</style>
</head>
<body>
<div class="wrap">
<header class="top">
  <div class="title">
    <div class="mark" aria-hidden="true">
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
           stroke-linecap="round" stroke-linejoin="round"><path d="m8 7-5 5 5 5M16 7l5 5-5 5"/></svg>
    </div>
    <div>
      <h1>Create Events JSON</h1>
      <p class="sub">{{ count }} new event{{ "s" if count != 1 }} ready to send</p>
    </div>
  </div>
  <div class="actions">
    <button class="btn primary" type="button" id="copy">Copy JSON</button>
    <button class="btn ghost" type="button" id="close">Close</button>
  </div>
</header>
{% if error %}<div class="error">{{ error }}</div></div>{% else %}
<p class="note">One body per new event, to send as <code>POST /accounts/{{ account_id }}/events</code>.
Nothing has been created in Wild Apricot.</p>
<pre id="json">{{ body }}</pre>
</div>
{% endif %}
<script nonce="{{ csp_nonce }}">
  document.getElementById("close").addEventListener("click", function () { window.close(); });
  var json = document.getElementById("json");
  var copy = document.getElementById("copy");
  if (!json) { copy.disabled = true; }
  copy.addEventListener("click", function () {
    var button = this;
    navigator.clipboard.writeText(json.textContent).then(function () {
      button.textContent = "Copied ✓";
      setTimeout(function () { button.textContent = "Copy JSON"; }, 1800);
    });
  });
</script>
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
    a blank or missing time means "keep the model event's". Raises SelectionError for
    anything malformed or over the limits.
    """
    try:
        data = json.loads(text)
    except ValueError:
        raise SelectionError("The selection wasn't valid. Reload the page and try again.")
    if not isinstance(data, list) or not data:
        raise SelectionError("Nothing was selected.")
    if len(data) > MAX_SELECTED_EVENTS:
        raise SelectionError(f"Select at most {MAX_SELECTED_EVENTS} events at a time.")
    selection, seen, total = [], set(), 0
    for item in data:
        try:
            event_id = int(item["id"])
            raw_dates = item["dates"]
            if not isinstance(raw_dates, list):
                raise TypeError
            dates = [datetime.strptime(d, DATE_FORMAT).date() for d in raw_dates]
            start, end = parse_time(item.get("start")), parse_time(item.get("end"))
        except (KeyError, TypeError, ValueError):
            raise SelectionError("The selection wasn't valid. Reload the page and try again.")
        if event_id in seen:
            raise SelectionError("An event was selected twice. Reload the page and try again.")
        if len(dates) > MAX_DATES_PER_EVENT:
            raise SelectionError(f"Give each event at most {MAX_DATES_PER_EVENT} dates.")
        seen.add(event_id)
        total += len(dates)
        selection.append((event_id, dates, start, end))
    if total > MAX_NEW_EVENTS:
        raise SelectionError(f"That's {total} new events; make at most {MAX_NEW_EVENTS} at a time.")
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
    if any(event_id not in known for event_id, *_ in selection):
        raise SelectionError("Some selected events are no longer model events. Refresh the page.")
    session = make_session(get_api_key())
    account_id = get_account_id(session)
    bodies = []
    for event_id, dates, start_time, end_time in selection:
        model = get_event(session, account_id, event_id)
        bodies.extend(new_event_body(model, d, start_time, end_time) for d in dates)
    return account_id, bodies


@app.route("/create-events", methods=["POST"])
def create_events():
    bodies, account_id, error = [], "", None
    selection = request.form.get("selection", "")  # outside the try: an oversized post is a 413
    try:
        account_id, bodies = build_bodies(parse_selection(selection))
    except SelectionError as exc:  # our own message about the selection
        error = str(exc)
    except Exception:  # an API or Key Vault problem: details go to the log, not the page
        app.logger.exception("Could not build the events")
        error = UNAVAILABLE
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
    except Exception:  # an API or Key Vault problem: details go to the log, not the page
        app.logger.exception("Could not load events")
        events, error = [], UNAVAILABLE
    try:
        patterns = load_patterns()
    except (OSError, ValueError):  # keep the page working without the patterns
        app.logger.exception("Could not load the recurrence patterns")
        patterns = {}
        error = error or "Could not load the recurrence patterns. The details are in the app's log."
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
    choices = list(row_patterns.values())
    stats = {
        "manual": choices.count("manual"),
        "invalid": choices.count("INVALID"),
        "patterned": sum(1 for c in choices if c not in ("manual", "INVALID", "")),
    }
    return render_template_string(
        PAGE,
        display_name=display_name,
        time_of=time_of,
        js_info=js_info,
        row_patterns=row_patterns,
        stats=stats,
        events=events,
        error=error,
        start=start.isoformat(),
        pattern_info=pattern_info,
        # The "Dates to list" box can't offer more dates than a request may hold.
        max_occurrences=min(MAX_OCCURRENCES, MAX_DATES_PER_EVENT),
        max_dates_per_event=MAX_DATES_PER_EVENT,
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
        selection = request.form.get("selection", "")  # outside the try: an oversized post is a 413
        try:
            _, bodies = build_bodies(parse_selection(selection))
        except SelectionError as exc:
            return str(exc), 400, {"Content-Type": "text/plain; charset=utf-8"}
        except Exception:
            app.logger.exception("Could not build the Excel file")
            return UNAVAILABLE, 502, {"Content-Type": "text/plain; charset=utf-8"}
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
