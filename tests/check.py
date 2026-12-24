"""Runs CEREBRO against the fake site and checks the copy it makes.

  python tests/check.py [--site "FAKE SITE OPTIONS"] [--old OTHER_CEREBRO.py] [-- CEREBRO OPTIONS]

It starts tests/fake_site.py, signs in, copies the whole site into a folder in your temp
folder, then counts what matters:
  - pages and files saved
  - links in the offline copy that lead nowhere, '/wp-content/...' style links left as they
    were, and links that go to the live site although that page was saved
  - how many copies of the 'Page not found' and account pages were saved
  - whether the login ended up inside the copy
  - the lessons' videos saved, and any address outside this computer the program asked for

Nothing comes from the internet: tests/no_internet cuts the program and its browser off from it, and
the fake site plays the part of the video players (see tests/README.md).

The three runs in the README's speed table:
  python tests/check.py --site "--subjects 2 --units 2 --lessons 4" -- --agents 2
  python tests/check.py --site "--subjects 2 --units 2 --lessons 5 --file-kb 10000 --mbps 30" -- --agents 2
  python tests/check.py --site "--subjects 4 --units 3 --lessons 4 --fail 8 --cut 10 --outage 25,15" -- --agents 2

With no screen (a server), CEREBRO_BROWSER=/path/to/chrome uses that browser instead of
Playwright's own, and --headless is passed for you.
"""
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent
args = sys.argv[1:]
extra = args[args.index("--") + 1:] if "--" in args else []
args = args[:args.index("--")] if "--" in args else args
site_opts = shlex.split(args[args.index("--site") + 1]) if "--site" in args else []
prog = Path(args[args.index("--old") + 1]) if "--old" in args else HERE.parent / "cerebro.py"

with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
work = Path(tempfile.mkdtemp(prefix="cerebro-check-"))
out = work / "SiteBackup"
env = dict(os.environ, SITE_USER="teacher@example.com", SITE_PASS="secret", NO_COLOR="1",
           CEREBRO_PRIVATE_DIR=str(work / "private"), NO_PROXY="127.0.0.1,localhost",
           no_proxy="127.0.0.1,localhost", PYTHONUNBUFFERED="1")
server = subprocess.Popen([sys.executable, str(HERE / "fake_site.py"), str(port), "--log",
                           str(work / "requests.log")] + site_opts, stdout=subprocess.PIPE, text=True)
print(server.stdout.readline().strip())
time.sleep(0.5)
base = f"http://127.0.0.1:{port}"
env.update(PYTHONPATH=os.pathsep.join(filter(None, [str(HERE / "no_internet"), str(HERE / "fake_ytdlp"),
                                                       env.get("PYTHONPATH")])),
           CEREBRO_WISTIA_HOST=f"{base}/wistia", CEREBRO_TEST_VIDEOS=base, CEREBRO_TEST_PLAYERS=f"127.0.0.1:{port}",
           CEREBRO_TEST_OUTSIDE=str(work / "outside.log"))
cmd = [sys.executable, str(prog), f"{base}/dashboard", "--out", str(out), "--auto-login",
       "--login-url", f"{base}/login", "--headless", "--no-screenshots"] + extra
t0 = time.monotonic()
try:
    with open(work / "run.log", "w") as log:
        p = subprocess.run(cmd, input="\n" * 20, text=True, stdout=log, stderr=subprocess.STDOUT, env=env)
finally:
    server.terminate()
took = time.monotonic() - t0
print(f"exit {p.returncode} after {took:.1f} s - the run's log: {work / 'run.log'}")

state = json.loads((out / "_agent_state" / "progress.json").read_text())
saved_pages = {pg["url"] for pg in state["pages"] if not pg.get("same_as")}
html = list((out / "offline").rglob("*.html"))
root_rel = dead = live = 0
attr = re.compile(r'\s(?:href|src|poster|data-src|srcset)="([^"]*)"')
for f in html:
    for v in attr.findall(f.read_text("utf-8", errors="replace")):
        v = v.replace("&amp;", "&")
        if not v or v.startswith(("#", "data:", "javascript:", "mailto:", "blob:")):
            continue
        for v in ([x.strip().split(" ")[0] for x in v.split(",")] if "," in v and " " in v else [v]):
            if v.startswith("/") and not v.startswith("//"):
                root_rel += 1
            elif v.startswith("http"):
                u = urlparse(v)
                if v.startswith(base) and not u.query and (base + u.path.rstrip("/")) in saved_pages:
                    live += 1
            elif not (f.parent / unquote(v.split("#")[0].split("?")[0])).exists():
                dead += 1
text = [f.read_text("utf-8", errors="replace") for f in html]
films = [it for it in state["items"].values() if it.get("how") == "player"]
outside = (work / "outside.log").read_text().split("\n")[:-1] if (work / "outside.log").exists() else []
print(json.dumps({
    "seconds": round(took, 1),
    "pages saved": len(saved_pages),
    "files saved": sum(1 for it in state["items"].values() if it["status"] == "saved"),
    "videos saved (Vimeo and Wistia players)": f"{sum(it['status'] == 'saved' for it in films)} of {len(films)}",
    "addresses outside this computer asked for": sorted(set(outside)),
    "links that lead nowhere": dead,
    "'/wp-content/...' style links left": root_rel,
    "links to the live site although the page was saved": live,
    "copies of 'Page not found'": sum("<h1>Page not found</h1>" in t for t in text),
    "copies of the account page": sum("<h1>My account</h1>" in t for t in text),
    "login inside the copy": [str(x) for x in out.rglob("*login_session*")],
}, indent=1))
