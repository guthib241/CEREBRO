"""Checks of the download allowance: what counts, what gives its place back, and when it starts anew.
No internet and no browser: a small local site, and a clock that can be moved forward.

    python tests/fix_checks_v1_allowance.py [path/to/cerebro.py]
"""
import argparse
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

here = Path(__file__).resolve().parent
prog = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent / "cerebro.py").resolve()
work = Path(tempfile.mkdtemp(prefix="cerebro-allowance-"))
os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "private")
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
os.environ["NO_COLOR"] = "1"
sys.argv = [str(prog)]
spec = importlib.util.spec_from_file_location("cerebro", prog)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)

fails = []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        fails.append(what)


class Clock:
    """The time module, with a clock that jumps forward instead of sleeping."""
    ahead = 0.0

    def __getattr__(self, name):
        return getattr(time, name)

    def time(self):
        return time.time() + self.ahead

    def sleep(self, seconds):
        time.sleep(min(seconds, 0.02))
        if seconds >= 1:
            Clock.ahead += seconds

    def strftime(self, fmt, *a):
        return time.strftime(fmt, *(a or (time.localtime(self.time()),)))


c.time = Clock()
DAY = 86400
said = []
real_log = c.log
c.log = lambda msg="", *a, **k: said.append(str(msg))


# ---------- a small site ----------
asked, rate_left = [], [0]
pack = io.BytesIO()
with zipfile.ZipFile(pack, "w") as z:
    z.writestr("Volcano worksheet.pdf", b"%PDF-1.4 from the pack")


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def do_GET(self):
        asked.append(self.path)
        code, ct, body = 200, "application/pdf", b"%PDF-1.4\n" + self.path.encode() * 300
        if self.path.startswith("/dead"):
            time.sleep(0.4)
            code, ct, body = 404, "text/html", b"<html><body>Not found</body></html>"
        elif self.path.startswith("/drm"):
            ct, body = "application/vnd.apple.mpegurl", b'#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="skd://x"\n'
        elif self.path.startswith("/rate") and rate_left[0] > 0:
            rate_left[0] -= 1
            code, ct, body = 403, "application/json", b'{"message": "Rate limit exceeded"}'
        elif self.path.startswith("/slow-server"):
            code, ct, body = 400, "text/plain", b"Time limit exceeded"
        elif self.path.startswith("/quota"):
            code, ct, body = 403, "text/plain", b"Download limit reached for today"
        elif self.path.endswith(".zip"):
            ct, body = "application/zip", pack.getvalue()
        self.send_response(code)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_address[1]}"
page = base + "/lesson-1"


class Options(argparse.Namespace):
    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return None


def grabber(folder, fresh=True, **kw):
    out = work / folder
    if fresh:
        shutil.rmtree(out, ignore_errors=True)
    o = dict(url=base + "/", also_host=[], no_site_agent=True, only_under="", out=str(out), max_path=0, agents=1,
             restart=False, limit_period="day", max_downloads=50, download_delay=0, downloads=6, no_offline=True,
             min_image_bytes=0, max_slides=300, slide_wait=0, keep_going=False)
    o.update(kw)
    g = c.Grabber(Options(**o))
    c.DISK.drives = []
    g.write_checklist = lambda **k: None
    return g


def item(g, iid, where, **kw):
    it = {"id": iid, "url": base + where if where else None, "kind": "documents", "how": "link", "page": page,
          "pages": [page], "label": "", "name": "", "size": 0, "status": "listed", "path": "", "why": "", "tries": 0}
    it.update(kw)
    g.items[iid] = it
    return it


def on_disk(g):
    return json.loads(g.state_file.read_text("utf-8"))["allowance"]


def take(g, n):
    return sum(1 for _ in range(n) if g.reserve_download())


# ---------- a new day, week or month ----------
g = grabber("midnight")
take(g, 10)
Clock.ahead += DAY
got = take(g, 60)
check(got == 50, f"a run that goes on after midnight has the whole new day's allowance (50, got {got})")
g.save_state()
g = grabber("midnight", fresh=False)
got = take(g, 60)
check(got == 0, f"...and starting again that day gives nothing on top (0, got {got})")

g = grabber("midnight-count")
g.count_downloads(49)
Clock.ahead += DAY
g.count_downloads(1)
check(g.dl_used == 1 and not g.limit_hit, "a file the site sent while mapping counts on the day it came")

g = grabber("midnight-late", max_downloads=9)
g.dl_used = 3                                        # three files saved earlier today
take(g, 1)
g.release_download()
g.release_download()
check(g.dl_used == 3, f"giving a download back twice takes off one, not two (3, used {g.dl_used})")
take(g, 1)
Clock.ahead += DAY
other = threading.Thread(target=take, args=(g, 1))   # another lane, already in the new day
other.start()
other.join()
g.release_download()
check(g.dl_used == 1, f"a download begun yesterday that fails today isn't taken off today's count (1, used {g.dl_used})")

g = grabber("late-wait", max_downloads=2, keep_going=True)
take(g, 3)
g.on_their_way = {}
Clock.ahead += DAY                                   # the last files came in after midnight
before = Clock.ahead
ok = g.wait_for_allowance()
check(ok and Clock.ahead - before < 3600 and not g.limit_hit and g.dl_used == 0,
      "when midnight passed while the last files came in, it carries on at once instead of waiting a day")

# ---------- --restart ----------
g = grabber("restart")
take(g, 50)
g.save_state()
g = grabber("restart", fresh=False, restart=True)
check(g.dl_used == 50 and not g.reserve_download(), "--restart still knows what was downloaded today")
check(not g.items and g.phase == "map", "...and starts everything else from scratch")
Clock.ahead += DAY
g = grabber("restart", fresh=False, restart=True)
check(g.dl_used == 0, "...until the next day")
g.state_file.write_text("{ broken", "utf-8")
try:
    g = grabber("restart", fresh=False, restart=True)
    check(g.dl_used == 0, "--restart works when the saved progress can't be read")
except Exception as e:  # noqa: BLE001
    check(False, f"--restart works when the saved progress can't be read ({e})")

# ---------- --limit-period run ----------
g = grabber("run", limit_period="run", max_downloads=40, keep_going=True)
take(g, 25)
g.on_limit("the site keeps saying 'too many requests' (HTTP 429)")
ok = g.wait_for_allowance()
got = take(g, 60)
check(ok and got == 15, f"--limit-period run: waiting for the site doesn't start the count anew (15 left, got {got})")
g.save_state()
g = grabber("run", fresh=False, limit_period="run", max_downloads=40)
check(g.dl_used == 40, "...nor does the program's own restart after an error")

# ---------- the count on disk ----------
g = grabber("save")
real_dumps = json.dumps


def dumps(obj, *a, **k):
    text = real_dumps(obj, *a, **k)
    if isinstance(obj, dict) and "allowance" in obj:
        json.dumps = real_dumps
        g.reserve_download()                         # a download starts while progress is being written
    return text


json.dumps = dumps
g.save_state()
json.dumps = real_dumps
g.save_state_soon()
check(on_disk(g)["used"] == g.dl_used == 1, f"a download that starts during a save is saved at once after it ({on_disk(g)})")

# ---------- what gives its place back ----------
g = grabber("fail", max_downloads=3)
dead = [item(g, f"dead{i}", f"/dead{i}.pdf") for i in range(2)]
for it in dead:
    g.download_item(it, None, None)
check(all(it["status"] == "failed" for it in dead) and g.dl_used == 0, f"a dead link uses nothing (used {g.dl_used})")
it = item(g, "drm", "/drm.m3u8", kind="stream")
g.download_item(it, None, None)
check(it["status"] == "protected" and g.dl_used == 0, f"a protected stream uses nothing (used {g.dl_used})")
it = item(g, "good", "/good.pdf")
g.download_item(it, None, None)
check(it["status"] == "saved" and g.dl_used == 1, f"a saved file uses one (used {g.dl_used})")
zipped = item(g, "zip", "/pack.zip", label="Download all resources")
g.download_item(zipped, None, None)
n = len(asked)
it = item(g, "inside", "/volcano-worksheet.pdf", name="Volcano worksheet.pdf")
g.download_item(it, None, None)
check(it["status"] == "saved" and g.dl_used == 2 and len(asked) == n, "a file taken from a pack uses nothing")

g = grabber("lanes", max_downloads=3)
g.sync_cookies = lambda ctx: None
for i in range(3):
    item(g, f"a{i}", f"/dead{i}.pdf")
for i in range(5):
    item(g, f"b{i}", f"/good{i}.pdf")
g.run_downloads(list(g.items.values()), None, None)
saved = sum(it["status"] == "saved" for it in g.items.values())
check(saved == 3 and g.dl_used == 3 and bool(g.limit_hit),
      f"with several lanes: three dead links and five files, an allowance of 3 saves 3 files ({saved})")

# ---------- presentations ----------
shot = io.BytesIO()
if c.Image is not None:
    c.Image.new("RGB", (40, 30), "white").save(shot, "JPEG")


def failing_once(g):
    real, tries = g.write_slides, []

    def write(*a, **k):
        tries.append(1)
        if len(tries) == 1:
            raise PermissionError("the file is open in another program")
        return real(*a, **k)
    g.write_slides = write


class Fake:
    """A page that isn't there: enough for the capture steps between which nothing is checked here."""
    mouse = type("M", (), {"move": staticmethod(lambda *a: None)})()

    def __getattr__(self, name):
        return lambda *a, **k: shot.getvalue() if name == "screenshot" else None


g = grabber("deck", max_downloads=5)
failing_once(g)
g.open_deck = lambda *a: (Fake(), Fake(), None, None)
g.to_first_slide = lambda *a: None
g.slide_state = lambda *a, **k: ("s1", "Volcanoes", shot.getvalue())
g.deck_print = lambda st: "print-1"
g.step_slides = lambda *a: ([("s1", "Volcanoes", shot.getvalue()), ("s2", "Lava", shot.getvalue())], [])
g.find_toggle = lambda *a: None
g.close_page = lambda p: None
it = item(g, "deck", None, kind="slides", how="slides", deck={"kind": "page"})
g.download_item(it, Fake(), Fake())
check(it["status"] == "failed" and g.dl_used == 0, f"a presentation that couldn't be written uses nothing (used {g.dl_used})")
g.download_item(it, Fake(), Fake())
check(it["status"] == "saved" and g.dl_used == 1, f"...and saved on the next try it uses one (used {g.dl_used})")
two = item(g, "deck2", None, kind="slides", how="slides", deck={"kind": "page"}, page=base + "/lesson-2")
g.download_item(two, Fake(), Fake())
check(two["status"] == "saved" and g.dl_used == 1, "...and the same one on another page uses nothing")

g = grabber("genially", max_downloads=5)
failing_once(g)
g.deck_in_place = lambda *a: (Fake(), None)
g.g_state = lambda pg: {"total": 1, "n": 1, "text": "Volcanoes"}
g.g_top = lambda pg: None
g.g_extras = lambda *a: ([], [])
g.live_bodies = lambda *a: None
it = item(g, "gen", None, kind="slides", how="slides", deck={"kind": "genially", "frame": base + "/view/abc"})
g.download_item(it, Fake(), Fake())
check(it["status"] == "failed" and g.dl_used == 0, f"a Genially that couldn't be written uses nothing (used {g.dl_used})")
g.download_item(it, Fake(), Fake())
check(it["status"] == "saved" and g.dl_used == 1 and len(g.decks_done[page]) == 1,
      f"...and the next try saves it as the same presentation, not a second one ({it['why'] or g.decks_done[page]})")

# ---------- 'slow down' is not 'your downloads are used up' ----------
g = grabber("rate", max_downloads=0)
rate_left[0] = 1
it = item(g, "rate", "/rate.pdf")
g.download_item(it, None, None)
c.NET.pause_until = 0
check(it["status"] == "saved" and not g.limit_hit, f"'Rate limit exceeded': it waits and gets the file ({it['why'] or it['status']})")
it = item(g, "time", "/slow-server.pdf")
g.download_item(it, None, None)
check(not g.limit_hit, "'Time limit exceeded' (a slow server) doesn't stop the other downloads")
rate_left[0] = 99
it = item(g, "rate2", "/rate2.pdf")
Clock.sleep, real_sleep = (lambda self, s: setattr(c.NET, "pause_until", 0)), Clock.sleep
g.download_item(it, None, None)
Clock.sleep = real_sleep
c.NET.pause_until = 0
check(bool(g.limit_hit) and it["status"] == "listed", "...but a site that keeps saying it is left alone")
g = grabber("quota", max_downloads=0)
it = item(g, "quota", "/quota.pdf")
g.download_item(it, None, None)
check(bool(g.limit_hit) and it["status"] == "listed", "'Download limit reached' still stops the downloads")
check(all(g.limit_message(x) for x in ("509 Bandwidth Limit Exceeded", "Quota exceeded", "Daily limit reached",
                                       "You have reached your monthly download limit")),
      "...and so do the other ways to say it")


# ---------- whole runs ----------
class NoPlaywright:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeYtdlp:
    class YoutubeDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=True):
            vid = c.video_id(url)
            Path(self.opts["outtmpl"] % {"id": vid, "ext": "mp4"}).write_bytes(b"video " + vid.encode() * 50)
            return {"id": vid, "title": f"Video {vid}"}


c.sync_playwright = NoPlaywright


def ready_to_run(g):
    g.open_browser = lambda *a, **k: (Fake(), Fake(), Fake())
    g.login = lambda *a, **k: None
    g.sync_cookies = lambda ctx: None
    g.save_session = lambda ctx: None
    g.get_ytdlp = lambda: FakeYtdlp
    g.write_reports = g.completeness_check = g.upload = lambda *a, **k: None
    g.browser_gone = lambda p: False
    g.queue, g.pages, g.phase = [], [], "download"
    return g


g = ready_to_run(grabber("keep-going", max_downloads=2, keep_going=True))
item(g, "doc", "/one.pdf")
for i in range(4):
    g.embeds.append({"page": page, "embed": f"https://player.vimeo.com/video/10000000{i}", "title": f"Video {i}"})
start = Clock.ahead
g.run()
left = [k for k, it in g.items.items() if it["status"] != "saved"]
days = (Clock.ahead - start) / DAY
check(not left and len(g.items) == 5, f"--keep-going also waits for the videos at the end: all saved (left: {left})")
check(1 < days < 2.2 and on_disk(g)["used"] <= 2, f"...a new day's allowance at a time ({days:.1f} days)")


def redo_run(fresh=False, **kw):
    g = ready_to_run(grabber("redo", fresh=fresh, max_downloads=2, redo_slides=True, **kw))
    g.captured = []

    def capture(page, ctx, it, folder):
        if not g.reserve_download():
            raise c.LimitReached()
        g.captured.append(it["id"])
        f = g.out / f"{it['id']}.pdf"
        f.write_bytes(b"x")
        return {"path": f.name, "bytes": 1, "slides": 2, "kind": "slides", "page": it["page"]}
    g.capture_deck = capture
    return g


g = redo_run(fresh=True)
for i in range(5):
    item(g, f"s{i}", None, kind="slides", how="slides", status="saved", path=f"s{i}.pdf", page=f"{base}/l{i}")
done = []
for day in range(3):                                 # the same command, three days in a row
    g.run()
    done += g.captured
    Clock.ahead += DAY
    g = redo_run()
check(sorted(done) == [f"s{i}" for i in range(5)],
      f"--redo-slides over several days does each presentation once ({len(done)} captures of {len(set(done))})")
g.run()
check(len(g.captured) == 2, f"...and when all are done, asking for it later does them again ({len(g.captured)} the first day)")

server.shutdown()
shutil.rmtree(work, ignore_errors=True)
print("RESULT:", "ALL GOOD" if not fails else f"{len(fails)} problem(s)")
sys.exit(1 if fails else 0)
