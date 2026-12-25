#!/bin/bash
# Double-click on a Mac to start the dashboard. The first run needs internet.
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] || python3 -m venv .venv || exit 1
.venv/bin/python -c "import flask, serial" 2>/dev/null || .venv/bin/pip install -q -r backend/requirements.txt || exit 1
(sleep 2; open http://localhost:5055) &
exec .venv/bin/python backend/app.py "$@"
