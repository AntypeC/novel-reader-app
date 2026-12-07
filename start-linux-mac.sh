#!/bin/sh
# Starts the reader app on this computer only, then opens it in your browser.
# Leave this window open while you add books. Press Ctrl+C to stop.
cd "$(dirname "$0")" || exit 1
PORT=8780
URL="http://localhost:$PORT/"
if command -v python3 >/dev/null 2>&1; then PY=python3; elif command -v python >/dev/null 2>&1; then PY=python; else
  echo "Python is needed to start the app. Install Python 3, then run this again."; exit 1; fi
openit() { (xdg-open "$URL" || open "$URL") >/dev/null 2>&1; }
# Something already answers on the port: this app from an earlier start, or another program.
STATE=$("$PY" - "$URL" <<'PYEOF'
import sys, urllib.request
try:
    body = urllib.request.urlopen(sys.argv[1], timeout=2).read(20000).decode("utf-8", "ignore")
    print("ours" if "manifest.webmanifest" in body else "other")
except Exception as e:
    print("other" if getattr(e, "code", None) else "free")
PYEOF
)
if [ "$STATE" = "ours" ]; then
  echo "The reader app is already running at $URL (started earlier). Opening it."
  openit; exit 0
elif [ "$STATE" = "other" ]; then
  echo "Port $PORT is used by another program. Close that program (or the terminal that started it), then run this again."
  exit 1
fi
echo "Novel reader is at $URL (always use this exact address so your books stay in one place)"
( sleep 1; openit ) &
exec "$PY" server.py
