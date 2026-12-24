"""Checks of the rules behind downloads: ZIP packs, cut-off files, file names, streamed videos and
videos from YouTube, Vimeo and the like. Everything is made up here; no website is contacted.

    python tests/fix_checks_v5_downloads_video.py [path/to/cerebro.py]
"""
import gzip
import importlib.util
import io
import os
import random
import shutil
import sys
import tempfile
import threading
import time
import types
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

here = Path(__file__).resolve().parent
prog = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent / "cerebro.py").resolve()
sys.argv = [str(prog)]
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("cerebro", prog)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
G = c.Grabber
TMP = Path(tempfile.mkdtemp(prefix="fix-downloads-"))
PAGE = "https://site.example/lesson-1"
fails = []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        fails.append(what)


def group(fn):
    """One group of checks; an unexpected error counts as a failure of the group."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(False, f"{fn.__name__}: {type(e).__name__}: {e}")


def grabber():
    g = G.__new__(G)
    g._w = c._Agent()
    tmp = Path(tempfile.mkdtemp(dir=TMP))
    g.out, g.tmp_dir, g.state_dir = tmp / "out", tmp / "tmp", tmp / "state"
    for d in (g.out / "site" / "lesson-1", g.tmp_dir, g.state_dir):
        d.mkdir(parents=True)
    g.a = types.SimpleNamespace(no_images=False, no_videos=False, download_delay=0, max_downloads=0, limit_period="day",
                                min_image_bytes=0, video_quality="1080", max_slides=200, slide_wait=0)
    g.lock, g.file_lock, g.qlock = threading.Lock(), threading.Lock(), threading.RLock()
    g.items, g.page_index, g.flags, g.outside = c.SafeDict(), {}, c.SafeDict(), c.SafeDict()
    g.decks_done, g.stats, g.hashes, g.asset_keys = c.SafeDict(), {}, {}, {}
    g.embeds, g.embed_keys, g.allowed_hosts = [], set(), {"site.example"}
    g.hls_children, g.phase, g.max_path = set(), "map", 240
    g.limit_hit, g.dl_used, g.dl_done, g.dl_total = None, 0, 0, 1
    g.site, g._alt_guard = None, threading.local()
    g.start, g.user_agent, g.host = "https://site.example/", "test", "site.example"
    g.folder_for = lambda p: g.out / "site" / "lesson-1"
    g.save_state_soon = lambda: None
    return g


def item(iid, url, label, how="link", **kw):
    d = {"id": iid, "url": url, "kind": "documents", "how": how, "page": PAGE, "pages": [PAGE], "label": label,
         "name": "", "status": "listed", "path": "", "why": "", "tries": 0}
    d.update(kw)
    return d


def button(iid, row):
    return item(iid, None, "Download", how="button", vias=[{"row": row, "label": f"Download · {row}", "key": iid, "page": PAGE}])


def with_pack(entries, name="Lesson 1 resources.zip", title=""):
    g = grabber()
    g.page_index[PAGE] = {"title": title}
    add_pack(g, "pack", entries, name)
    return g


def add_pack(g, iid, entries, name):
    zp = g.out / "Files" / "ZIP" / name
    zp.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zp, "w") as z:
        for n, b in entries.items():
            z.writestr(n, b)
    g.items[iid] = item(iid, f"https://site.example/dl/{iid}.zip", "Download all resources", status="saved",
                        path=str(zp.relative_to(g.out)))


def take(g, it):
    """What the pack gives for this item, or None (then it is downloaded normally)."""
    g.items[it["id"]] = it
    info = g.take_from_pack(it, g.out / "site" / "lesson-1")
    if not info:
        return None
    it.update(status="saved", path=info["path"])
    return (g.out / info["path"]).read_bytes()


WS, ANS = b"%PDF-WORKSHEET", b"%PDF-ANSWERS"
BOTH = {"Lesson 1 worksheet.pdf": WS, "Lesson 1 worksheet answers.pdf": ANS}


def packs_right_file():
    f = "https://site.example/files/"
    check(take(with_pack({"Lesson 1 worksheet.pdf": WS}), item("a", f + "lesson-1-worksheet-answers.pdf",
                                                             "Lesson 1 worksheet answers")) is None,
          "a file that isn't in the pack is not swapped for one with a shorter name")
    check(take(with_pack({"Worksheet.pdf": WS}), item("a", f + "worksheet-answers.pdf", "Worksheet answers")) is None,
          "'Worksheet answers' is not given the pack's 'Worksheet.pdf'")
    check(take(with_pack({"Year 5 science plants worksheet answers.pdf": ANS}),
               item("a", None, "Year 5 science plants worksheet")) is None, "...nor the other way round")
    g = with_pack({"Lesson 1 worksheet.pdf": WS})
    got = [take(g, item("a", f + "lesson-1-worksheet-answers.pdf", "Lesson 1 worksheet answers")),
           take(g, item("w", f + "lesson-1-worksheet.pdf", "Lesson 1 worksheet"))]
    check(got == [None, WS], "the order the files are taken in makes no difference (answers first)")
    check(take(with_pack(BOTH), item("a", "https://site.example/get.php?id=812", "Lesson 1 worksheet answers")) == ANS,
          "a link with no file name gets the file its words name exactly")
    g = with_pack(BOTH)
    got = [take(g, button("a", "Lesson 1 worksheet answers")), take(g, button("w", "Lesson 1 worksheet"))]
    check(got == [ANS, WS], "two buttons each get the file their own line names")
    check(take(with_pack(BOTH), item("a", f + "Lesson%201%20worksheet%20answers.pdf", "")) == ANS,
          "the file's own name still finds it in the pack")
    check(take(with_pack({"Colour/Worksheet.pdf": WS, "Outline/Worksheet.pdf": ANS}), item("w", None, "Worksheet")) is None,
          "two different files that fit equally well: no guessing")
    g = with_pack({"Worksheet.pdf": WS})
    add_pack(g, "unit", {"Worksheet.pdf": WS}, "Unit 1 resources.zip")
    check(take(g, item("w", f + "worksheet.pdf", "Worksheet")) == WS, "the same file in two packs is still taken")
    check(take(with_pack({"Plants - overview.pdf": WS}, title="Plants"), item("o", None, "Unit overview")) is None,
          "words that differ on both sides are not a match")
    check(take(with_pack({"Lesson 1 worksheet.pdf": WS}, title="Lesson 1: Plants"),
               button("w", "Plants Lesson 1 worksheet (PDF, 1.2 MB)")) == WS,
          "the lesson's own title and a file size around the name don't hide it")
    check(take(with_pack({"Worksheet.pdf": WS}, title="Lesson 2"), item("w", None, "Worksheet 2")) is None,
          "'Worksheet 2' is not 'Worksheet'")
    check(take(with_pack({"Worksheet.pdf": WS}), item("w", None, "Worksheet (docx)")) is None,
          "a Word button is not given the PDF")
    g = with_pack({"Lesson 1 worksheet.pdf": WS})
    its = [item(f"w{i}", f + "Lesson-1-worksheet.pdf", "Lesson 1 worksheet") for i in range(6)]
    got = []
    ts = [threading.Thread(target=lambda it=it: got.append(take(g, it))) for it in its]
    [t.start() for t in ts]
    [t.join() for t in ts]
    check(sorted(x is not None for x in got) == [False] * 5 + [True], "a packed file is given to one item only")


def pack_locked():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("Unit overview.pdf", WS)
    raw = bytearray(b.getvalue())
    raw[6] |= 1                                        # "this file needs a password"
    raw[raw.find(b"PK\x01\x02") + 8] |= 1
    g = with_pack({"x.txt": b"x"})
    (g.out / g.items["pack"]["path"]).write_bytes(bytes(raw))
    it = g.items["o"] = item("o", "https://site.example/files/Unit%20overview.pdf", "Unit overview")
    asked = []

    def direct(it, folder):
        asked.append(it["id"])
        p = g.out / "overview.pdf"
        p.write_bytes(WS)
        return {"path": "overview.pdf", "bytes": len(WS)}
    g.get_item_http = direct
    g.reserve_download = lambda: True
    g.download_item(it, None, None)
    check(it["status"] == "saved" and asked == ["o"], "a pack with a password: the file is downloaded normally instead")
    check(not it.get("from_pack") and not list(g.tmp_dir.iterdir()), "...with nothing left behind")


def packs_first():
    for label, url in (("Download all", None), ("Get all", None), ("Download all files", "https://site.example/l/5/all"),
                       ("Download all", "https://site.example/dl/l5.zip")):
        it = item("p", url, label, how="button-link" if url else "button")
        check(G.is_pack(it) and G.download_order(it) == 0, f"'{label}' ({url or 'a button'}) goes first, as a pack")
    check(G.download_order(item("w", "https://site.example/w.pdf", "Worksheet")) == 1, "a single file goes after the packs")
    check(G.download_order(item("i", "https://site.example/z.jpg", "zip line", kind="images")) == 5,
          "a picture of a zip line is not a pack")

    def early(pack):
        g = grabber()
        g.working, g.scouted, g.early_busy = {}, (), {}
        g.page_index = {PAGE: {}, PAGE + "/b": {}}
        sent = []
        g.early_pool = types.SimpleNamespace(
            submit=lambda fn, it: (sent.append(it["id"]), types.SimpleNamespace(done=lambda: False))[1])
        for it in (pack, item("ws", "https://site.example/ws.pdf", "Worksheet"),
                   item("other", "https://site.example/o.pdf", "Other", page=PAGE + "/b", pages=[PAGE + "/b"])):
            g.items[it["id"]] = it
        g.early_feed_once()
        g.early_feed_once()
        return sent, g
    check(early(item("pack", None, "Download all resources", how="button"))[0] == ["other"],
          "a page's files wait for its pack also when the pack needs its button pressed")
    sent, g = early(item("pack", "https://site.example/l1.zip", "Download all resources"))
    check(sent == ["pack", "other"], "a pack behind a plain link is fetched first, other pages go on")
    g.items["pack"]["status"] = "saved"
    g.early_busy["pack"] = types.SimpleNamespace(done=lambda: True)
    g.early_feed_once()
    check(sent[-1] == "ws", "...and the page's files follow once it is in")


def file_names():
    g = grabber()

    def name(url, ct=None, cd=None):
        h = {k: v for k, v in (("content-type", ct), ("content-disposition", cd)) if v}
        return g.pick_name(url, types.SimpleNamespace(headers=h), "", "documents")
    octet = "application/octet-stream"
    for got, want in (
            (name("https://s/f/Lesson%203.flipchart", octet), "Lesson 3.flipchart"),
            (name("https://s/dl.php?id=4", octet, 'attachment; filename="Lesson 3.notebook"'), "Lesson 3.notebook"),
            (name("https://s/f/budget.numbers", "application/zip"), "budget.numbers"),
            (name("https://s/f/song.somethingnew", octet), "song.somethingnew"),
            (name("https://s/f/plan.docx", octet), "plan.docx"),
            (name("https://s/f/worksheet", "application/pdf"), "worksheet.pdf"),
            (name("https://s/d?i=1", "application/pdf", 'attachment; filename="2. The great fire"'), "2. The great fire.pdf")):
        check(got == want, f"saved as '{want}'" + ("" if got == want else f" (got '{got}')"))


# ---- files that are cut off -------------------------------------------------
random.seed(1)
WORDS = ["%06x" % random.randrange(1 << 24) for _ in range(3000)]
RAW = " ".join(random.choice(WORDS) for _ in range(200000)).encode()
GZ = gzip.compress(RAW)
SEEN = {}
LIMIT = b"<html><body>You have reached your daily download limit.</body></html>"


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype, extra=(), cut=None, length=True):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if length:
            self.send_header("Content-Length", str(len(body)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body[:cut] if cut else body)
        self.wfile.flush()
        if cut or not length:
            self.close_connection = True

    def do_GET(self):
        rng = self.headers.get("Range")
        SEEN.setdefault(self.path, []).append(rng)
        n = len(SEEN[self.path])
        start = int(rng.split("=")[1].rstrip("-")) if rng else 0
        what = self.path.split("/")[1]
        packs = what == "gz" or (what == "gz-polite" and "gzip" in self.headers.get("Accept-Encoding", ""))
        body, enc = (GZ, [("Content-Encoding", "gzip")]) if packs else (RAW, [])
        if what == "gz-polite" and n == 2:             # and the second time it is cut off again
            return self.send(200, body, "text/csv", enc, cut=len(body) // 2)
        if what == "missing-end" and rng:              # says "nothing left" though there is
            return self.send(416, b"", "text/plain", [("Content-Range", f"bytes */{len(RAW)}")])
        if n == 1:
            return self.send(200, body, "text/csv", enc, cut=int(len(body) * float(self.path.rsplit("=", 1)[1])))
        if what in ("limit", "page"):
            return self.send(200, LIMIT if what == "limit" else b"<html>Please sign in</html>", "text/html")
        if start >= len(body):
            return self.send(416, b"", "text/plain", [("Content-Range", f"bytes */{len(body)}")])
        if rng:
            return self.send(206, body[start:], "text/csv", enc + [("Content-Range", f"bytes {start}-{len(body)-1}/{len(body)}")])
        return self.send(200, body, "text/csv", enc)


def cut_off():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    real_sleep = time.sleep
    c.time = types.SimpleNamespace(**{k: getattr(time, k) for k in dir(time) if not k.startswith("_")})
    c.time.sleep = lambda s: real_sleep(min(s, 0.02))
    c.NET.wait = c.NET.ready = lambda *a, **k: None
    try:
        def get(path):
            g = grabber()
            g.http = c.requests.Session()
            g.http.trust_env = False
            g.on_limit = lambda why: setattr(g, "limit_hit", why)
            try:
                res = g.download_file(base + path, "documents", "", g.out / "site" / "lesson-1", PAGE)
                return (g.out / res["path"]).read_bytes() == RAW, g
            except BaseException as e:  # noqa: BLE001
                return type(e).__name__, g
        for part in ("0.9", "0.6", "0.5", "0.1"):
            check(get(f"/gz/data.csv?cut={part}")[0] is True,
                  f"a packed (gzip) file cut off after {float(part):.0%} is saved whole")
        check(get("/gz-polite/data.csv?cut=0.5")[0] is True and str(SEEN["/gz-polite/data.csv?cut=0.5"][-1]).startswith("bytes="),
              "...asked for unpacked after that, so a second cut carries on where it stopped")
        check(get("/plain/data.csv?cut=0.5")[0] is True, "an ordinary file cut off in the middle is saved whole")
        check(str(SEEN["/plain/data.csv?cut=0.5"][-1]).startswith("bytes="), "...carrying on where it stopped")
        check(get("/missing-end/data.csv?cut=0.5")[0] is True,
              "a site that wrongly says 'nothing left': the file starts again, no half file is saved")
        got, g = get("/limit/data.csv?cut=0.5")
        check(got == "LimitReached" and bool(g.limit_hit), f"a 'limit reached' page on the second try is noticed ({got})")
        check(not list(g.tmp_dir.rglob("*.csv")), "...and the half file is cleared away")
        got, g = get("/page/data.csv?cut=0.5")
        check(got == "NotAFile", f"a web page on the second try is not saved as the file ({got})")
    finally:
        srv.shutdown()


# ---- streamed videos --------------------------------------------------------
def streams():
    b = "https://cdn.site.com"
    for x, y in (("/hls/master.m3u8?video=101", "/hls/master.m3u8?video=202"),
                 ("/videos/policy_intro.m3u8", "/videos/policy_summary.m3u8"),
                 ("/v/science_exp_1/index.m3u8", "/v/science_exp_2/index.m3u8"),
                 ("/v/Y5_Sig_Figs_1/master.m3u8", "/v/Y5_Sig_Figs_2/master.m3u8")):
        check(c.stream_key(b + x) != c.stream_key(b + y), f"two videos: {x} and {y}")
    old, new = "1f" * 20, "9c" * 20
    for x, y in (("/exp=17~acl=%2F*~hmac=aa/v/abc/index.m3u8", "/exp=18~acl=%2F*~hmac=bb/v/abc/index.m3u8"),
                 ("/bcdn_token=a1&expires=17/abc/index.m3u8", "/bcdn_token=b2&expires=18/abc/index.m3u8"),
                 (f"/token_{old}/abc/index.m3u8", f"/token_{new}/abc/index.m3u8"),
                 ("/abc/index.m3u8?token=1&expires=2", "/abc/index.m3u8?token=3&expires=4"),
                 ("/abc/index.m3u8?hdnts=exp=1~hmac=2", "/abc/index.m3u8?hdnts=exp=3~hmac=4"),
                 ("/abc/index.m3u8?e=1700000000", "/abc/index.m3u8?e=1700009999"),
                 (f"/abc/index.m3u8?zz={old}", f"/abc/index.m3u8?zz={new}"),
                 ("/abc/index.m3u8?v=7&token=1", "/abc/index.m3u8?token=2&v=7")):
        check(c.stream_key(b + x) == c.stream_key(b + y), f"one video, a new token: {x[:48]}")
    g = grabber()
    one = g._add_item(b + "/hls/master.m3u8?video=101&token=a", "stream", PAGE, "Intro")
    two = g._add_item(b + "/hls/master.m3u8?video=202&token=b", "stream", PAGE + "/2", "Summary")
    again = g._add_item(b + "/hls/master.m3u8?video=101&token=z", "stream", PAGE + "/3")
    check(len(g.items) == 2 and one is not two, "two videos told apart only after the '?' are two files on the list")
    check(again is one and "token=z" in one["url"] and "video=101" in one["url"], "...each keeping its own newest link")
    g._add_item(b + "/hls/master.m3u8", "stream", PAGE)
    check(len(g.items) == 2 and "video=101" in one["url"], "the same link with nothing after it is no third video")
    # a list made by an earlier version named the video without what follows the '?'
    g = grabber()
    g.items["stream:cdn.site.com/hls/master.m3u8"] = item(
        "stream:cdn.site.com/hls/master.m3u8", b + "/hls/master.m3u8?video=202", "", kind="stream", status="saved")
    g._add_item(b + "/hls/master.m3u8?video=202", "stream", PAGE)
    check(len(g.items) == 1, "a video saved by an earlier version is not listed again")
    g._add_item(b + "/hls/master.m3u8?video=101", "stream", PAGE)
    check(len(g.items) == 2, "...and the one it hid is found now")


# ---- the same presentation on two pages --------------------------------------
def genially_once():
    g = grabber()
    started, go, runs = threading.Event(), threading.Event(), []

    def deck_in_place(page, url, fsrc):
        runs.append(url)
        started.set()
        go.wait(20)
        raise c.LimitReached()                         # (ends the save here: only the guard is looked at)
    g.deck_in_place = deck_in_place
    ctx = types.SimpleNamespace(on=lambda *a: None, remove_listener=lambda *a: None, new_page=lambda: 1 / 0)
    page = types.SimpleNamespace(set_viewport_size=lambda *a: None)
    ends = {}

    def lane(url):
        it = {"page": url, "deck": {"kind": "genially", "frame": "https://view.genially.com/abc"}, "name": "x"}
        try:
            g.capture_genially(page, ctx, it, g.out)
        except BaseException as e:  # noqa: BLE001
            ends[url] = str(e)
    a = threading.Thread(target=lane, args=("one",), daemon=True)
    a.start()
    started.wait(20)
    b = threading.Thread(target=lane, args=("two",), daemon=True)
    b.start()
    b.join(3)
    check(runs == ["one"] and "being saved from another page" in ends.get("two", ""),
          "a second browser leaves a presentation alone while the first is saving it")
    go.set()
    a.join(20)
    b.join(20)
    lane("two")
    check(runs[-1] == "two", "...and may save it when the first gave up")
    check("genially_busy" not in g.flags, "...with no mark kept for the next run")


# ---- videos from YouTube, Vimeo ... ------------------------------------------
def players():
    for u in ("https://www.youtube.com/playlist?list=PLabc123456789", "https://www.youtube.com/kapowprimary",
              "https://www.youtube.com/results?search_query=x", "https://www.youtube.com/embed/videoseries?list=PLabc",
              "https://vimeo.com/showcase/8765432", "https://vimeo.com/album/8765432/embed",
              "https://vimeo.com/channels/1234567", "https://www.loom.com/share/folder/abc123def",
              "https://fast.wistia.net/embed/channel/abc123def", "https://www.youtube.com/@kapowprimary"):
        check(c.video_id(u) == "", f"not one video: {u}")
    for u, vid in (("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLabc", "dQw4w9WgXcQ"),
                   ("https://youtu.be/dQw4w9WgXcQ?t=3", "dQw4w9WgXcQ"), ("https://www.youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
                   ("https://vimeo.com/123456789/abcdef", "123456789"), ("https://vimeo.com/channels/staff/123456789", "123456789"),
                   ("https://vimeo.com/showcase/8765432/video/123456789", "123456789"),
                   ("https://player.vimeo.com/video/123456789?h=a", "123456789"),
                   ("https://www.loom.com/share/abc123def", "abc123def"),
                   ("https://fast.wistia.net/embed/iframe/abc123xyz9", "abc123xyz9")):
        check(c.video_id(u) == vid, f"one video: {u}")
    g = grabber()
    yt = "dQw4w9WgXcQ"
    for u in (f"https://www.youtube-nocookie.com/embed/{yt}", f"https://youtu.be/{yt}", f"https://www.youtube.com/watch?v={yt}",
              "https://player.vimeo.com/video/123456789", "https://vimeo.com/123456789",
              "https://www.youtube.com/playlist?list=PLaaaaaaaaaaaa"):
        g.add_embed(PAGE, u)
    check(len(g.player_items()) == 2, "one YouTube video behind three addresses is one file, and so is the Vimeo one")
    check("https://www.youtube.com/playlist?list=PLaaaaaaaaaaaa" in (g.outside.get("www.youtube.com") or {}).get("links", []),
          "a link to a playlist is noted with the other websites")
    # lists made by an earlier version
    g = grabber()
    for k, u, st in (("player:youtube:" + yt, f"https://www.youtube.com/embed/{yt}", "listed"),
                     ("player:youtu:" + yt, f"https://youtu.be/{yt}", "saved")):
        g.items[k] = item(k, u, "", how="player", kind="videos", status=st, page=k, pages=[k])
        g.embeds.append({"page": k, "embed": u, "title": ""})
    got = g.player_items()
    check([x["status"] for x in got] == ["saved"] and len(g.items) == 1 and len(got[0]["pages"]) == 2,
          "a video an earlier version saved under another address is not downloaded again")


def playlist_refused():
    """The real video downloader with a made-up website: a list of videos is not downloaded."""
    try:
        import yt_dlp
        from yt_dlp.extractor.common import InfoExtractor
    except ImportError:
        print("skip  (the video downloader isn't installed here)")
        return
    hits = []

    class V(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", "3000")
            self.end_headers()
            self.wfile.write(os.urandom(3000))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), V)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    class Tab(InfoExtractor):
        _VALID_URL = r"https?://made\.up/list/(?P<id>\d+)"

        def _real_extract(self, url):
            n = int(self._match_id(url))
            return self.playlist_result([{"id": f"v{i}", "title": f"video {i}", "url": f"{base}/v{i}.mp4", "ext": "mp4"}
                                         for i in range(n)], "PLx", "Our list")

    class YDL(yt_dlp.YoutubeDL):
        def __init__(self, params):
            super().__init__(dict(params, proxy=""), auto_init=False)
            self.add_info_extractor(Tab())
    try:
        for n in (3, 1):
            g = grabber()
            g.ffmpeg = None
            hits.clear()
            it = item("p", f"https://made.up/list/{n}", "Our list", how="player", kind="videos")
            g.one_player(types.SimpleNamespace(YoutubeDL=YDL), it, None)
            if n > 1:
                check(it["status"] == "failed" and not hits and g.dl_used == 0,
                      f"a list of {n} videos: nothing is downloaded or counted ({it['why'][:60]})")
            else:
                check(it["status"] == "saved" and len([h for h in hits]) >= 1, f"...a list with one video is saved ({it['why'][:60]})")
    finally:
        srv.shutdown()


for fn in (packs_right_file, pack_locked, packs_first, file_names, cut_off, streams, genially_once, players, playlist_refused):
    group(fn)
shutil.rmtree(TMP, ignore_errors=True)
print(f"RESULT: {len(fails)} FAILED" if fails else "RESULT: ALL GOOD")
os._exit(1 if fails else 0)
