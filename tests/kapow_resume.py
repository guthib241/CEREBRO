"""A run that stopped before its presentations were saved (a full disk, an older version): run
CEREBRO again on the same folder and every presentation on the saved pages must be saved, in its
lesson. Uses the folder tests/kapow_check.py leaves (run that first).

    python tests/kapow_check.py && python tests/kapow_resume.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

here = Path(__file__).resolve().parent
prog = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent / "cerebro.py").resolve()
out = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/kapow-out").resolve()
port = sys.argv[3] if len(sys.argv) > 3 else "8765"
fails = []


def check(ok, what):
    print(("  ok   " if ok else "  FAIL ") + what)
    if not ok:
        fails.append(what)


sf = out / "_agent_state" / "progress.json"
state = json.loads(sf.read_text())
decks = {k: it for k, it in state["items"].items() if (it.get("deck") or {}).get("kind") == "genially"}
srcs = {it["deck"]["frame"]: it for it in decks.values()}
check(len(srcs) == 2, f"the first run saved the two presentations ({len(srcs)})")

# undo them, as if the run had stopped first: no list entries, no saved decks, pages still online
for k, it in decks.items():
    state["items"].pop(k)
    if it.get("path"):
        shutil.rmtree((out / it["path"]).parent, ignore_errors=True)
state.get("flags", {}).pop("frame_map", None)
state.get("flags", {}).pop("genially_done", None)
sf.write_text(json.dumps(state))
lessons = [p for p in (out / "offline").rglob("index.html") if "view.html" in p.read_text(errors="replace")]
for p in lessons:
    t = p.read_text(errors="replace")
    for src in srcs:
        n = src.rstrip("/").rsplit("deck", 1)[-1]
        t = re.sub(r'src="[^"]*Ancient%20art%20' + n + r'/view\.html"', f'src="{src}"', t)
    p.write_text(t)
check(lessons and all(src in "".join(p.read_text() for p in lessons) for src in srcs),
      f"the saved lessons point at the online presentations again ({len(lessons)} lessons)")

launcher = Path(tempfile.gettempdir()) / "cerebro_kapow_launch.py"     # written by kapow_check.py
env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(here / "no_internet"), str(here / "fake_ytdlp"), os.environ.get("PYTHONPATH")])),
           SITE_USER="teacher@example.com", SITE_PASS="secret", NO_COLOR="1", NO_PROXY="127.0.0.1,localhost",
           no_proxy="127.0.0.1,localhost", PYTHONUNBUFFERED="1", CEREBRO_PRIVATE_DIR=str(out) + "-private",
           CEREBRO_WISTIA_HOST=f"http://127.0.0.1:{port}/wistia", CEREBRO_KAPOW_SISTERS=f"localhost:{port},127.0.0.1:{port}")
site = subprocess.Popen([sys.executable, str(here / "kapow_site.py"), port], env=env)
time.sleep(1.0)
try:
    cmd = [sys.executable, str(launcher), str(prog), f"http://localhost:{port}/", "--out", str(out), "--headless",
           "--site-agent", "kapow", "--no-screenshots", "--agents", "1", "--slide-wait", "300",
           "--auto-login", "--login-url", f"http://localhost:{port}/login"]
    with open(str(out) + "-resume.log", "w") as lf:
        subprocess.run(cmd, input="\n" * 30, text=True, stdout=lf, stderr=subprocess.STDOUT, env=env, timeout=1500)
finally:
    site.terminate()

log = Path(str(out) + "-resume.log").read_text(errors="replace")
check("weren't on the list yet" in log, "the second run found the presentations on the saved pages")
state = json.loads(sf.read_text())
again = [it for it in state["items"].values() if (it.get("deck") or {}).get("kind") == "genially"]
check(len(again) == 2 and all(it["status"] == "saved" for it in again),
      f"...and saved both ({[(it.get('name'), it['status']) for it in again]})")
check(all("Ancient art" in (it.get("name") or "") for it in again), "...under their own names")
views = [(out / it["path"]).parent / "view.html" for it in again if it.get("path")]
check(len(views) == 2 and all(v.exists() for v in views), "each has its offline viewer again")
text = "".join(p.read_text(errors="replace") for p in lessons)
check(not any(f'src="{src}"' in text for src in srcs) and text.count("view.html") >= 2,
      "the lessons show the saved presentations again, in their places")



def run_again(*extra, logname):
    site = subprocess.Popen([sys.executable, str(here / "kapow_site.py"), port], env=env)
    time.sleep(1.0)
    try:
        with open(logname, "w") as lf:
            subprocess.run(cmd + list(extra), input="\n" * 30, text=True, stdout=lf, stderr=subprocess.STDOUT,
                           env=env, timeout=1500)
    finally:
        site.terminate()
    return Path(logname).read_text(errors="replace")


# a missing-files list, as Excel: a lesson the run never reached, a file it never saw, a page it has
import openpyxl
wb = openpyxl.Workbook()
ws = wb.active
ws.append(["What is missing", "Link"])
ws.append(["Hidden lesson", f"http://localhost:{port}/unit/hidden-lesson/"])
ws.append(["Extra sheet", f"http://localhost:{port}/wp-content/uploads/from-the-list.pdf"])
ws.append(["Lesson 1 (saved already)", f"http://localhost:{port}/unit/lesson-1/"])
lst = Path(tempfile.gettempdir()) / "MISSING FILES LIST.xlsx"
wb.save(lst)
before = {v: v.stat().st_mtime for v in views}
log3 = run_again("--redo-slides", "--add", str(lst), logname=str(out) + "-add.log")
state = json.loads(sf.read_text())
pages_now = {p["url"].rstrip("/") for p in state["pages"]}
check(f"http://localhost:{port}/unit/hidden-lesson" in pages_now, "--add: the lesson only the list knew is saved")
items = list(state["items"].values())
check(any((i.get("url") or "").endswith("/from-the-list.pdf") and i["status"] == "saved" for i in items)
      and any((i.get("url") or "").endswith("/hidden-sheet.pdf") and i["status"] == "saved" for i in items),
      "--add: the file on the list, and the one on the new lesson, are saved")
check("1 already saved" in log3 or "already saved" in log3, "--add: the page saved already is left alone")
n_slides = sum(1 for i in json.loads(sf.read_text())["items"].values() if i.get("how") == "slides")
check(f"--redo-slides: {n_slides} presentation(s)" in log3 and all(v.stat().st_mtime > before[v] for v in views),
      f"--redo-slides: every presentation ({n_slides}, presentation mode too) saved again from the start, in its own folder")
check(not re.search(r"saved (Documents|Images): (activity|vocab|work)", log3, re.I),
      "...and the files saved before are not fetched again")

before = {v: v.stat().st_mtime for v in views}
log4 = run_again("--slides-only", "--redo-slides", logname=str(out) + "-slides.log")
m4 = re.search(r"STEP 3 of 4 - DOWNLOAD: (\d+) file", log4)
check(m4 and m4.group(1) == str(n_slides), f"--slides-only: step 3 does only the {n_slides} presentations ({m4 and m4.group(1)})")
check(all(v.stat().st_mtime > before[v] for v in views), "--slides-only --redo-slides: both saved again")
check("Videos from Vimeo" not in log4 and "Streamed videos" not in log4, "--slides-only: no videos")
text = "".join(p.read_text(errors="replace") for p in lessons)
check(text.count("view.html") >= 2, "the lessons still show the saved presentations")
dirs = sorted(p.name for p in (out / "Files" / "Slides").rglob("view.html"))
check(not any("(2)" in str(p) for p in (out / "Files" / "Slides").rglob("view.html")),
      f"no presentation saved twice in a second folder ({len(dirs)} viewers)")

print("RESULT:", "ALL GOOD" if not fails else f"{len(fails)} problem(s)")
sys.exit(1 if fails else 0)
