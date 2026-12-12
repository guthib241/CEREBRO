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
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. Get it from https://www.python.org/downloads/ and run this again."
  read -r -p "Press Enter to close..." _
  exit 1
fi
if ! python3 -c "import playwright, requests, markdownify, PIL, yt_dlp" >/dev/null 2>&1; then
  echo "Getting things ready - the first time this takes a few minutes..."
  python3 -m pip install -q -r requirements.txt || python3 -m pip install -q --user -r requirements.txt
fi
python3 -m playwright install chromium
echo
python3 cerebro.py "$@"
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
