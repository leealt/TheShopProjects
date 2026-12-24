#!/usr/bin/env bash
# Start the Wild Apricot events web app with gunicorn.
#
# Usage:
#   ./start.sh              # http://127.0.0.1:5000
#   ./start.sh --reload     # restart automatically when a file changes
#   PORT=5001 ./start.sh    # use another port (HOST works the same way)
set -euo pipefail

cd "$(dirname "$0")"

PYTHON=".venv/bin/python"
if [ ! -x "$PYTHON" ]; then
    echo "No virtual environment found at .venv. Create it with: python3 -m venv .venv" >&2
    exit 1
fi
if ! "$PYTHON" -c "import gunicorn" 2>/dev/null; then
    echo "gunicorn is not installed. Run: .venv/bin/pip install -r requirements.txt" >&2
    exit 1
fi

# The page shows your Wild Apricot data, so it listens on this computer only by default.
exec "$PYTHON" -m gunicorn \
    --bind "${HOST:-127.0.0.1}:${PORT:-5000}" \
    --timeout 120 \
    "$@" \
    getWildApricotEventsWeb:app
