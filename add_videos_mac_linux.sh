#!/bin/sh
# Puts the Vimeo / YouTube videos you downloaded into your offline copy.
# Put the files in SiteBackup/Files/Videos/Streamed videos first (see the note in that folder).
cd "$(dirname "$0")" || exit 1
exec python3 cerebro.py --add-videos "$@"
