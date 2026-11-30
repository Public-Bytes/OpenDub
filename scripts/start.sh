#!/bin/bash
# Start the app as a per-user background service and open it in the browser.
# Use --foreground to run the server in this terminal instead (Ctrl+C stops it).
set -euo pipefail
repo_root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$repo_root"
if [ ! -x .web-venv/bin/python ]; then
  echo "The web environment is missing. Run: bash scripts/setup.sh" >&2
  exit 1
fi
if [ "${1:-}" = "--foreground" ]; then
  (for _ in $(seq 1 60); do
     if curl --silent --fail http://127.0.0.1:7861/api/config >/dev/null; then open http://127.0.0.1:7861; break; fi
     sleep 0.5
   done) &
  exec .web-venv/bin/python -m uvicorn opendub.server:app --host 127.0.0.1 --port 7861
fi
exec .web-venv/bin/python scripts/local_service.py start --open
