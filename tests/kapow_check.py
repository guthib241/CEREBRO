"""Runs CEREBRO's Kapow agent against tests/kapow_site.py and checks every part of the result.

    python3 tests/kapow_check.py [CEREBRO_PY] [OUT_DIR] [PORT]
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

here = Path(__file__).resolve().parent
prog = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent / "cerebro.py").resolve()
out = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/kapow-out").resolve()
port = sys.argv[3] if len(sys.argv) > 3 else "8765"
import tempfile
launcher = Path(tempfile.gettempdir()) / "cerebro_kapow_launch.py"
launcher.write_text('''import runpy, sys
from playwright.sync_api._generated import BrowserType
_l = BrowserType.launch
def launch(self, *a, **k):
    import os
    if os.path.exists("/usr/bin/google-chrome"):
        k.setdefault("executable_path", "/usr/bin/google-chrome")
    k["headless"] = True
    return _l(self, *a, **k)
BrowserType.launch = launch
s = sys.argv[1]; sys.argv = [s] + sys.argv[2:]
runpy.run_path(s, run_name="__main__")
''')
if out.exists():
    subprocess.run(["rm", "-rf", str(out), str(out) + "-private"])
env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(here / "no_internet"), str(here / "fake_ytdlp"), os.environ.get("PYTHONPATH")])), SITE_USER="teacher@example.com", SITE_PASS="secret", NO_COLOR="1", NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost",
           PYTHONUNBUFFERED="1", CEREBRO_PRIVATE_DIR=str(out) + "-private",
           CEREBRO_WISTIA_HOST=f"http://127.0.0.1:{port}/wistia",
           CEREBRO_KAPOW_SISTERS=f"localhost:{port},127.0.0.1:{port}")
site = subprocess.Popen([sys.executable, str(here / "kapow_site.py"), port], env=env)
time.sleep(1.0)
try:
    t0 = time.monotonic()
    cmd = [sys.executable, str(launcher), str(prog), f"http://localhost:{port}/", "--out", str(out), "--headless",
           "--site-agent", "kapow", "--no-screenshots", "--agents", "1", "--slide-wait", "300",
           "--auto-login", "--login-url", f"http://localhost:{port}/login"]
    with open(str(out) + ".log", "w") as lf:
        r = subprocess.run(cmd, input="\n" * 30, text=True, stdout=lf, stderr=subprocess.STDOUT, env=env, timeout=1500)
    took = time.monotonic() - t0
    stats = json.loads(urllib.request.urlopen(f"http://localhost:{port}/_stats").read())
finally:
    site.terminate()

log = Path(str(out) + ".log").read_text(errors="replace")
state = json.loads((out / "_agent_state" / "progress.json").read_text())
items = list(state["items"].values())
saved = [i for i in items if i["status"] == "saved"]
pages = {p["url"] for p in state["pages"]}
off = out / "offline"
fails = []


def check(ok, what):
    print(("  ok   " if ok else "  FAIL ") + what)
    if not ok:
        fails.append(what)


print(f"exit {r.returncode}, {took:.0f} s, {len(pages)} pages, {len(saved)} files saved")
base = f"http://localhost:{port}"
for u in ("/", "/unit", "/unit/lesson-1", "/unit/lesson-2", "/unit/lesson-1/lesson-1", "/unit/lesson-2/lesson-2",
          "/subject-planning", "/featured_documents/vocab-display", "/featured_documents/display-s5",
          "/featured_documents/only-on-page-3"):
    check(any(p.rstrip("/") == (base + u).rstrip("/") for p in pages), f"page visited: {u}")
check(stats["wrapper"] == 0, f"the download wrapper was never needed ({stats['wrapper']})")
check(stats["account"] == 0 and stats["cct"] == 0 and stats["signup"] == 0,
      f"account / connection test / sign-up never visited ({stats['account']}, {stats['cct']}, {stats['signup']})")
check(stats["feedback"] == 0, f"'Send us feedback' never pressed ({stats['feedback']})")
check(stats["toggle_slide"] == 0, f"presentation-mode slide chooser never touched ({stats['toggle_slide']})")
vb = [i for i in items if i.get("how") in ("button", "button-link") and re.search(r"video", i.get("label") or "", re.I)
      and i["status"] in ("listed", "failed", "saved")]
check(not vb, f"no video button taken for a file ({[i.get('label') for i in vb][:3]})")
check("didn't give a file" not in log, "no 'the button didn't give a file' in the log")
check(stats["deck_alone"] == 0, f"presentations captured inside their lesson, never opened on their own ({stats['deck_alone']})")
shot = [i for i in items if "Screenshot-2025-07-16" in (i.get("url") or "")]
check(len(shot) == 1 and shot[0]["status"] == "saved" and shot[0]["url"].endswith("%E2%80%AFpm-1.png"),
      f"a screenshot with a narrow space in its name: one whole address, saved ({[i['url'][-30:] for i in shot]})")
check(stats["cut_short"] == 0, f"its address never cut short at the narrow space ({stats['cut_short']})")
sis = [i for i in saved if (i.get("url") or "").endswith("-Kapow-Primary.pdf")]
check(len(sis) == 1 and stats["sister_missing"] >= 1 and "where the same file is" in log,
      "a file only the sister site has: saved from there")
gone = [i for i in items if (i.get("url") or "").endswith("/gone-black.svg")]
check(len(gone) == 1 and gone[0]["status"] == "failed" and "doesn't have" in (gone[0].get("why") or ""),
      "a file the site doesn't have: reported as missing on the site")
check(stats["gone"] <= 3, f"...and not asked for again in the retry pass ({stats['gone']} requests)")
check(stats["wistia_refused"] >= 1, f"Wistia refused its list to anyone but the player at least once ({stats['wistia_refused']})")
names = [Path(i.get("path") or "").name for i in saved]
for f in ("activity1.pdf", "activity2.pdf", "vocab.pdf", "work1.png", "work3.png"):
    check(any(n == f for n in names), f"file saved under its real name: {f}")
check(any("lesson-pack" in n for n in names), "header 'Download' gave its file")
check(any("all-resources" in n for n in names), "'Download all resources' gave its file")
vids = [i for i in saved if i.get("kind") == "videos" and "wistia" in (i.get("url") or "")]
for v in ("tch1wst01", "lrn1wst02", "tch2wst01", "lrn2wst02"):
    got = [i for i in vids if (i.get("url") or "").rstrip("/").endswith(v)]
    check(len(got) == 1 and (out / got[0]["path"]).exists(), f"Wistia video {v} saved once ({len(got)})")
    if got and (out / got[0]["path"]).exists():
        body = (out / got[0]["path"]).read_bytes()
        check(f"{v}-1080".encode() in body, f"  ...the 1080p .mp4 from Wistia's list (not the original .mov, not 720p)")
    if got:
        check(any(f.suffix == ".vtt" for f in (out / got[0]["path"]).parent.glob(Path(got[0]["path"]).stem + "*")),
              f"  ...with its captions")
check(any(p.rstrip("/").endswith("/slides/what-is-an-algorithm") for p in pages), "one-slide page in a frame visited")

decks = [i for i in saved if i.get("kind") == "slides"]
gen = [i for i in decks if (i.get("deck") or {}).get("kind") == "genially" and not i.get("same_as")]
check(len(gen) == 2, f"two Genially decks saved ({len(gen)})")
for i in gen:
    check(i.get("slides") == 4, f"  {i['name']}: all 4 pages ({i.get('slides')})")
pm = [i for i in decks if (i.get("deck") or {}).get("kind") == "kapow-pm"]
for i in pm:
    d = (out / i["path"]).parent
    check(len(list(d.glob("slide 001 - interactive *.jpg"))) == 3, f"  {d.name}: the LI / SC / A-Z overlays kept ({len(list(d.glob('slide 001 - interactive *.jpg')))})")
check(len(pm) == 2 and all(i.get("slides") == 4 for i in pm), f"presentation mode stepped through ({[i.get('slides') for i in pm]})")
views = list(out.rglob("view.html"))
check(len(views) == 2, f"each deck has its in-place offline viewer ({len(views)})")
check((out / "cb-replay-sw.js").exists(), "the offline copy has its presentation player helper")
for v in views:
    lj = v.parent / "live.json"
    if not lj.exists():
        check(False, f"  {v.parent.name}: its own files kept")
        continue
    m = json.loads(lj.read_text())
    fs = m["files"]
    n = v.parent.name.split()[-1]
    have = lambda end: any(u.split("?")[0].endswith(end) for u in fs)
    check(have(f"/genially/deck{n}") and have("/genially/static/player.js") and have("/genially/static/player.css")
          and have("/genially/static/font.woff2") and have(f"/genially/api/deck{n}.json"),
          f"  {v.parent.name}: its page, script, style sheet, font and data kept ({len(fs)} files)")
    check(have(f"/g/deck{n}-late.png"), f"  {v.parent.name}: the picture it loads on its last page kept")
    check(have(f"/g/deck{n}-sound.mp3"), f"  {v.parent.name}: the sound named only in its data fetched and kept")
    check(all((out / f[0].lstrip("/")).exists() for f in fs.values()), f"  {v.parent.name}: every kept file is there")
if views:
    v = views[0].read_text()
    data = json.loads(re.search(r"var P = (\[.*?\]), i = 0", v, re.S).group(1))
    kinds = [s["kind"] for p in data for s in p["spots"]]
    check(len(data) == 4, f"viewer has 4 pages ({len(data)})")
    check(kinds.count("pop") >= 4, f"pictures and the window open big offline ({kinds.count('pop')})")
    check(kinds.count("state") >= 2, f"gallery dots work offline ({kinds.count('state')})")
    check("next" in kinds and "prev" in kinds and ("first" in kinds or "goto" in kinds), "page arrows work offline")
    imgs = [p["img"] for p in data] + [s["img"] for p in data for s in p["spots"] if s.get("img")]
for v in views:
    d = json.loads(re.search(r"var P = (\[.*?\]), i = 0", v.read_text(), re.S).group(1))
    homes = [s for pg in d for s in pg["spots"] if s["kind"] == "first" or (s["kind"] == "goto" and s.get("page") == 1)]
    pops = [s for pg in d for s in pg["spots"] if s["kind"] == "pop"]
    check(homes and not any("go to" in (s.get("label") or "").lower() for s in pops),
          f"  {v.parent.name}: the home button goes to page 1 offline, never taken for a picture ({len(homes)})")
    check(all((views[0].parent / x).exists() for x in imgs), "every picture the viewer shows exists")

les = next((f for f in off.rglob("index.html") if "lesson-1" in str(f) and "lesson-1/lesson-1" not in str(f).replace(os.sep, "/")), None)
check(les is not None, "lesson 1 offline copy exists")
if les:
    t = les.read_text(errors="replace")
    live = json.loads(re.search(r"window.__cbLive=(\{.*?\});\(function", t, re.S).group(1))
    kinds = sorted(g["kind"] for g in live["G"].values())
    print("     recorded:", kinds)
    check(kinds.count("set") >= 2, "tabs and the Watch video buttons recorded")
    check(kinds.count("toggle") >= 7, "slide-down sections recorded (each sidebar part on its own)")
    check("carousel" in kinds, "pupils' work slider recorded")
    check("data-cbt=" in t and "view.html" in t, "video swap kept, deck in place (iframe -> view.html)")
    check("fast.wistia.net/embed/iframe/" not in re.sub(r'data-online="[^"]*"', "", t),
          "every Wistia player (also the ones inside the video buttons' states) replaced by the saved video")
    check(len(re.findall(r'<video[^>]+data-cerebro-video="(?:tch1wst01|lrn1wst02)"', t)) >= 3,
          "Teacher video, Learner video (button state) and Learner video in the plan play offline")
    check("genially/deck" not in re.sub(r"<template.*?</template>", "", t, flags=re.S) or "view.html" in t,
          "the live deck address is replaced")
    check("file-download.php" not in t, "no link to the download wrapper left")
    check("activity1.pdf" in t, "Print tab links to the saved file")
    check('aria-label="Chat Widget"' not in t and "CybotCookiebotDialogBodyButtonDecline" not in t,
          "cookie banner and chat left out")
    check("data-cb-fs" in t, "'Make presentation full-screen' works offline")
    hidden = re.findall(r'class="panel hide" data-p="2"', t)
    check(len(hidden) == 1, "the copy opens on the Watch tab, like the site")

pml = next((f for f in off.rglob("index.html") if "lesson-1/lesson-1" in str(f).replace(os.sep, "/")), None)
if pml:
    t = pml.read_text(errors="replace")
    check('data-cb-open="slides.html"' in t and (pml.parent / "slides.html").exists(),
          "presentation mode: 'Prepare your lesson' opens the saved slides offline")
print("problems in the log:", len(re.findall(r"Traceback|problem saving this page", log)))
print("RESULT:", "ALL GOOD" if not fails else f"{len(fails)} problem(s)")
sys.exit(1 if fails else 0)
