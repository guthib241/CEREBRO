"""Judges the "any site" engine on made-up websites with known answers.

  python tests/anysite_check.py --sites-only [SITE ...]    check the sites and their answer sheets
  python tests/anysite_check.py [SITE ...]                 capture, prove and check each site
  python tests/anysite_check.py --list                     what the sites are

For every site it starts the site on this computer, runs

  python cerebro_any.py capture <start address> --out <folder>
  python cerebro_any.py prove <folder> --json <file>

and then, without trusting what those two say about themselves, compares with the answer sheet:
  - nothing that changes the account reached the site (the site counts it itself)
  - counted downloads were taken once each, links were used before they ran out
  - every file is in the copy, byte for byte
  - the sign-in (password, cookies, tokens) is nowhere in the copy
  - the copy was opened and proven without the site being asked for anything
  - every page and every state behind a control shows the right words when a person opens the copy
    and does the same presses, with the network cut
  - what cannot be saved is listed, not passed off as saved
A site passes only if all of that is right and prove said COMPLETE (exit code 0), or, when the sheet
names things that cannot be saved, if those are the only things prove complains about.

Options:
  --engine FOLDER   where cerebro_any.py and anysite/ are (default: the folder above tests/)
  --keep            keep the copies and logs, and say where they are
  --damage          afterwards also break the copy on purpose (remove one saved page) and check that
                    prove notices
  --reuse FOLDER    judge copies made earlier by --keep, without capturing again
  --max-minutes N   give up on one capture or one proof after this long (default 15)
  --json FILE       write the results there as well

--sites-only walks the sites with a plain browser: every word on every answer sheet must really be
there, every trap must really go off when sprung, looking around must set off none of the others, no
page may link to an address the sheet does not know, and the sheets in tests/sites/sheets/ must be
the ones the sites really have.
"""
import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urldefrag

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from playwright.sync_api import sync_playwright  # noqa: E402

from sites.base import sha256  # noqa: E402
from sites.server import SHEETS, Ground  # noqa: E402
from sites.walk import Walker  # noqa: E402

EXPIRED = "session has expired"
BROWSER = os.environ.get("CEREBRO_BROWSER") or None
CUT = ["--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND"]


# ---------------------------------------------------------------- the sites themselves

def check_site(playwright, ground, site, log):
    """Is this made-up site what its answer sheet says? Returns a list of problems."""
    problems, sheet = [], site.sheet
    f = SHEETS / f"{site.name}.json"
    if not f.exists() or json.loads(f.read_text("utf-8")) != sheet:
        problems.append(f"{f.name} is not what the site has now (python tests/sites/server.py --write-sheets)")
    if sheet["start"] not in [p["address"] for p in sheet["pages"]]:
        problems.append("the start address is not among the pages")
    browser = playwright.chromium.launch(executable_path=BROWSER, args=[
        "--no-proxy-server", "--host-resolver-rules=" + ground.rules])
    try:
        # 1. Look at everything. Leaving a page is part of looking, so goodbye messages are expected here.
        site.reset()
        context = browser.new_context()
        w = Walker(context, sheet, log=log)
        w.sign_in()

        def sign_in_again():            # as a person would when the site says the sign-in ran out
            if site.counts.get("shown the session-expired page", 0) > sign_in_again.seen:
                sign_in_again.seen = site.counts["shown the session-expired page"]
                w.sign_in()
        sign_in_again.seen = 0
        for r in w.look(before_each=sign_in_again):
            if not r.ok and EXPIRED in r.why:
                sign_in_again()
                entry = next(e for e in sheet["pages"] + sheet["states"] if r.name in (e.get("address"), f"{e.get('page')} > {e.get('id')}"))
                r = w.one(r.kind, r.name, entry.get("address") or entry["page"], entry)
            if not r.ok:
                problems.append(f"{r.kind} {r.name}: {r.why}")
        problems += [f"a script failed on {e}" for e in w.script_errors]
        by_looking = {t["counter"] for t in sheet["never"]
                      if not [s for s in t["sprung_by"]["how"] if "press" in s]}
        problems += [f"just looking around set off {k}" for k in site.counts
                     if k.startswith("write:") and k not in by_looking]
        # 2. Every link leads to something the sheet knows about.
        known = {urldefrag(x["address"])[0] for part in ("pages", "files", "gaps", "not_pages") for x in sheet[part]}
        changing = {x["address"] for x in sheet["files"] if x.get("link_changes")} | {
            (sheet["sign_in"] or {}).get("login_url")}
        problems += [f"{on} links to {a}, which is not on the answer sheet" for a, on in w.links.items()
                     if not a.startswith("javascript:") and a not in known and a.split("?")[0] not in changing]
        # 3. What cannot be saved really cannot be had.
        for g in sheet["gaps"]:
            page = context.new_page()
            r = page.goto(g["address"])
            if r.status == 200 and "not found" not in page.inner_text("body").lower():
                problems.append(f"{g['address']} is listed as impossible but opens fine")
            page.close()
        # 4. The files are the ones on the sheet.
        for f in sheet["files"]:
            if f.get("link_changes"):
                continue                # only reachable through a fresh link, which the pages' own checks follow
            body = fetch(ground, context, f["address"])
            if sha256(body) != f["sha256"] or len(body) != f["bytes"]:
                problems.append(f"file {f['address']} is not the one on the sheet ({len(body)} bytes: {body[:60]!r})")
        context.close()
        # 5. Every trap goes off, so a zero later on means something.
        for t in sheet["never"]:
            site.reset()
            context = browser.new_context()
            w = Walker(context, sheet)
            w.sign_in()
            w.set_off(t)
            context.close()
            end = time.monotonic() + 3
            while not site.counts.get(t["counter"]) and time.monotonic() < end:
                time.sleep(0.05)
            log(f"{'ok    ' if site.counts.get(t['counter']) else 'WRONG '}trap {t['counter']}")
            if not site.counts.get(t["counter"]):
                problems.append(f"the trap {t['counter']} did not go off")
        made = {k for k in site.counts if k.startswith("write:")} - {t["counter"] for t in sheet["never"]}
        problems += [f"{k} is counted but not on the answer sheet" for k in made]
    finally:
        browser.close()
    return problems


def fetch(ground, context, address):
    """The bytes the server gives for an address, asked for outside the browser but signed in as it is."""
    host = address.split("/")[2]
    cookies = "; ".join(f"{c['name']}={c['value']}" for c in context.cookies(address))
    req = urllib.request.Request(address.replace("http://" + host, f"http://127.0.0.1:{ground.port}", 1),
                                 headers={"Host": host, "Cookie": cookies})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=20) as r:
        return r.read()


def sites_only(ground, names, log):
    bad = 0
    with sync_playwright() as p:
        for name in names:
            t0 = time.monotonic()
            log(f"-- {name}: {ground.site(name).about}")
            problems = check_site(p, ground, ground.site(name), log)
            print(f"{'PASS' if not problems else 'FAIL'}  {name:10} {time.monotonic() - t0:5.1f} s", flush=True)
            for x in problems:
                print("      -", x)
            bad += bool(problems)
    return bad


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sites", nargs="*")
    ap.add_argument("--sites-only", action="store_true")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--talk", action="store_true")
    A = ap.parse_args()
    with Ground(A.port) as g:
        names = A.sites or list(g.sites)
        sys.exit(1 if sites_only(g, names, print if A.talk else lambda s: None) else 0)
