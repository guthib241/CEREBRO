#!/usr/bin/env python3
"""CEREBRO for any website: record it while it is browsed, then open and use the copy offline.
Run  python cerebro_any.py --help  for the commands."""
import sys

from anysite.cli import main

if __name__ == "__main__":
    sys.exit(main())
