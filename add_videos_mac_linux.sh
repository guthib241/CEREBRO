#!/bin/sh
# Puts the Vimeo / YouTube videos you downloaded into your offline copy.
# Put the files in SiteBackup/Files/Videos/Streamed videos first (see the note in that folder).
cd "$(dirname "$0")" || exit 1
PY=python3
# the parts start_mac_linux.sh put in the folder .venv
if .venv/bin/python -c 'import playwright, requests' >/dev/null 2>&1; then PY=.venv/bin/python; fi
if ! "$PY" -c 'import playwright, requests' >/dev/null 2>&1; then
  echo "The parts CEREBRO needs are not there yet - run start_mac_linux.sh once first."
  exit 1
fi
exec "$PY" cerebro.py --add-videos "$@"
