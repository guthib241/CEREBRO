#!/usr/bin/env bash
# CEREBRO for Mac / Linux: it asks its questions itself.
cd "$(dirname "$0")" || exit 1
export CEREBRO_STARTER=1
# Homebrew (Mac) can get what's missing by itself
if ! command -v python3 >/dev/null 2>&1 && command -v brew >/dev/null 2>&1; then
  echo "Python is not installed yet - getting it now (one time only)..."
  brew install python
fi
if ! command -v ffmpeg >/dev/null 2>&1 && command -v brew >/dev/null 2>&1; then
  echo "Getting ffmpeg (for the site's own videos) - one time only..."
  brew install ffmpeg >/dev/null 2>&1
fi

stop_here() {
  echo
  for line in "$@"; do echo "$line"; done
  read -r -p "Press Enter to close..." _
  exit 1
}
new_enough() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; }
has_all()    { "$1" -c 'import playwright, requests, markdownify, PIL, yt_dlp' >/dev/null 2>&1; }
has_needed() { "$1" -c 'import playwright, requests' >/dev/null 2>&1; }      # the others may be missing

# ---- which Python: the usual one, or a newer one next to it when that is too old ----
SYS=""
for p in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
  if command -v "$p" >/dev/null 2>&1 && new_enough "$p"; then SYS="$p"; break; fi
done
if [ -z "$SYS" ]; then
  stop_here "Python 3 is not installed, or it is older than version 3.9." \
            "Get the newest one from https://www.python.org/downloads/ and run this again."
fi

# ---- the parts it needs live in the folder .venv, next to the program: many computers (Homebrew,
#      Debian, Ubuntu) no longer let programs add parts to the computer's own Python ----
MINE=".venv/bin/python"
if [ -x "$MINE" ] && has_all "$MINE"; then
  PY="$MINE"
elif has_all "$SYS"; then
  PY="$SYS"                                   # everything is there already (an earlier version put it there)
else
  echo "Getting things ready - the first time this takes a few minutes..."
  # (made again when the Python it was made with is gone, for example after an update)
  if ! new_enough "$MINE" || ! "$MINE" -m pip --version >/dev/null 2>&1; then
    "$SYS" -m venv --clear .venv >/dev/null 2>&1
  fi
  if new_enough "$MINE" && "$MINE" -m pip --version >/dev/null 2>&1; then
    PY="$MINE"
    "$PY" -m pip install --disable-pip-version-check -q -r requirements.txt
  else
    PY="$SYS"                                 # no .venv possible here: next to the computer's own parts
    "$PY" -m pip install --disable-pip-version-check -q -r requirements.txt ||
      "$PY" -m pip install --disable-pip-version-check -q --user -r requirements.txt
  fi
  if ! has_needed "$PY"; then
    if [ "$PY" = "$SYS" ] && command -v apt-get >/dev/null 2>&1; then
      stop_here "Couldn't get the parts CEREBRO needs: this computer's Python can't make a place for them." \
                "Type this line, press Enter, and then run this again:" \
                "  sudo apt-get install python3-venv python3-pip"
    fi
    stop_here "Couldn't get the parts CEREBRO needs - the reason is just above." \
              "Check the internet connection and run this again."
  fi
fi
"$PY" -m playwright install chromium
echo
"$PY" cerebro.py "$@"
status=$?
echo
if [ $status -ne 0 ]; then
  echo "The agent stopped because of an error - the message is just above."
  echo "Everything so far is kept: run this again to continue."
  echo "If it keeps happening, send the file log.txt from the _agent_state folder inside your save folder."
else
  echo "Finished for now."
fi
read -r -p "Press Enter to close..." _
