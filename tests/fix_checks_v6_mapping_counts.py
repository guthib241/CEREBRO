"""Checks that mapping stays honest about downloads, on a small made-up site of its own.

    python tests/fix_checks_v6_mapping_counts.py [path/to/cerebro.py] [--quick]

  - a Download button that sends the page's own form back, or that starts its file a moment
    after the press, never reaches the site while mapping
  - a link that turns out to be a file is asked for once, counted once, and never when the
    allowance is used up; a stopped or limited run gets the rest later, each file once
  - the Check step never loads a video or document
  - 'Present perfect' is not a presentation, 'Mark as present' is never pressed
  - plain data a page loads in the background is not put on the list as a document

--quick leaves out the whole runs of the program. With no screen, CEREBRO_BROWSER=/path/to/chrome
uses that browser instead of Playwright's own.
"""
import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
argv = [a for a in sys.argv[1:] if not a.startswith("--")]
QUICK = "--quick" in sys.argv
PROG = Path(argv[0] if argv else HERE.parent / "cerebro.py").resolve()
WORK = Path(tempfile.mkdtemp(prefix="cerebro-fix-checks-"))
os.environ["CEREBRO_PRIVATE_DIR"] = str(WORK / "private")
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
os.environ.setdefault("NO_COLOR", "1")

fails = []


def check(ok, what, more=""):
    print(("PASS  " if ok else "FAIL  ") + what + (f"   ({more})" if more and not ok else ""), flush=True)
    if not ok:
        fails.append(what)


# ---------- the site ----------
HITS, SENT, HEAD_OK = Counter(), Counter(), [True]
FILES = 6


def pdf(name):
    return b"%PDF-1.4\n% " + name.encode() + b"\ntrailer<<>>\n%%EOF\n" + b" " * 3000


def html(title, body):
    return f"<!doctype html><html><head><title>{title}</title></head><body><h1>{title}</h1>{body}</body></html>".encode()


PAGES = {
    "/form": html("Lesson 5", """<form method="post" action="/form" id="f"><input type="hidden" name="t" value="">
        <a href="javascript:document.getElementById('f').submit()">Download worksheet (PDF)</a></form>"""),
    "/late": html("Pack", """<button type="button" onclick="setTimeout(function(){location.href='/late-file'}, 1600)">
        Download pack</button>"""),
    "/quiet": html("Quiet", "".join(f'<section><h2>Part {i}</h2><button type="button">Download pack</button></section>'
                                    for i in range(6))),
    "/menu": html("Menu", """<button type="button" onclick="document.getElementById('m').hidden=false">Download</button>
        <div id="m" hidden><button type="button" onclick="location.href='/files/menu.pdf'">Download as PDF</button></div>"""),
    "/lesson": html("Lesson 1", """<video controls preload="none" src="/media/play/123"></video>
        <video controls preload="none" src="/media/play/456"></video>
        <embed type="application/pdf" src="/viewer/doc/55"><img src="/pic/7">"""),
    "/grammar": html("Grammar unit", """
        <button type="button" onclick="s3.hidden=!s3.hidden">Lesson 3: Present perfect</button><div id="s3" hidden>have</div>
        <button type="button" onclick="s4.hidden=!s4.hidden">Past and present tense</button><div id="s4" hidden>walk</div>
        <button type="button" onclick="fetch('/api/attendance',{method:'POST',body:'pupil=7'})">Mark as present</button>
        <button type="button" aria-label="Present simple">1</button><button type="button">Present</button>"""),
    "/deck": html("Volcanoes", """<div id="d" class="carousel" style="width:800px;height:450px" hidden>
        <h2 id="t">Slide A</h2><button type="button" id="n" onclick="i++;t.textContent='Slide '+'ABCD'[i%4]">Next</button></div>
        <button type="button" onclick="d.hidden=false">Present this lesson</button><script>var i=0</script>"""),
    "/data": html("Player", """<script>fetch('/hls/enc.key'); fetch('/api/blob'); fetch('/api/state',{method:'POST',body:'x'});
        fetch('/api/given'); fetch('/bin/notes.pdf');</script>"""),
}
OCTET = "application/octet-stream"


class Site(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, body, ct="text/html; charset=utf-8", status=200, **headers):
        self.send_response(status)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            for i in range(0, len(body), 65536):
                self.wfile.write(body[i:i + 65536])
                SENT[self.path] += len(body[i:i + 65536])
        except OSError:
            self.close_connection = True

    def answer(self):
        p = self.path
        if p in PAGES:
            return self.send(PAGES[p])
        if "session=yes" not in (self.headers.get("Cookie") or "") and p in ("/start", "/login"):
            return self.send(html("Sign in", """<form method="post" action="/login"><input name="user" type="text">
                <input name="pass" type="password"><button type="submit">Sign in</button></form>"""))
        if p == "/start":
            return self.send(html("Start", "".join(
                f'<p><a href="/topic/{i}">Topic {i}</a> <a href="/resource/view?id={i}">Worksheet {i}</a></p>'
                for i in range(FILES))))
        if p.startswith("/topic/"):
            return self.send(html(f"Topic {p[-1]}", f"<p>All about topic number {p[-1]}, in a few words.</p>"
                                                    f'<a href="/resource/view?id={p[-1]}">Worksheet</a>'))
        if p.startswith("/resource/view"):
            return self.send(pdf(p), "application/pdf", Content_Disposition=f'attachment; filename="sheet-{p[-1]}.pdf"')
        if p in ("/late-file", "/files/menu.pdf"):
            return self.send(pdf(p), "application/pdf", Content_Disposition='attachment; filename="pack.pdf"')
        if p.startswith("/media/play/"):
            return self.send(b"\0\0\0\x18ftypmp42" + b"v" * 3_000_000, "video/mp4")
        if p == "/viewer/doc/55":
            return self.send(pdf(p) + b"p" * 500_000, "application/pdf")
        if p == "/pic/7":
            return self.send(b"\x89PNG\r\n\x1a\n" + b"i" * 5000, "image/png")
        if p in ("/hls/enc.key", "/api/blob"):
            return self.send(b"0123456789abcdef", OCTET)
        if p == "/api/given":
            return self.send(b"given", OCTET, Content_Disposition='attachment; filename="given.bin"')
        if p == "/bin/notes.pdf":
            return self.send(pdf(p), OCTET)
        return self.send(b"", "text/plain", 404)

    def do_GET(self):
        HITS["GET " + self.path] += 1
        self.answer()

    def do_HEAD(self):
        HITS["HEAD " + self.path] += 1
        self.answer() if HEAD_OK[0] else self.send(b"", "text/plain", 405)

    def do_POST(self):
        HITS["POST " + self.path] += 1
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/login":
            return self.send(b"", status=303, Location="/start", Set_Cookie="session=yes; Path=/")
        if self.path == "/form":
            return self.send(pdf("form"), "application/pdf", Content_Disposition='attachment; filename="worksheet.pdf"')
        return self.send(b"\0\1", OCTET)


server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{server.server_address[1]}"


# ---------- the program, loaded as a module ----------
def load():
    old, sys.argv = sys.argv, [str(PROG)]
    spec = importlib.util.spec_from_file_location("cerebro", PROG)
    m = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(m)
    sys.argv = old
    m.DISK.drives = []
    return m


c = load()


def grabber(*extra):
    class Got(Exception):
        pass
    box, real = {}, argparse.ArgumentParser.parse_args

    def fake(self, *a, **k):
        box["args"] = real(self, [BASE + "/start", "--out", tempfile.mkdtemp(prefix="out-", dir=WORK), *extra])
        raise Got()
    argparse.ArgumentParser.parse_args = fake
    try:
        c.main()
    except Got:
        pass
    finally:
        argparse.ArgumentParser.parse_args = real
    g = c.Grabber(box["args"])
    c.DISK.drives, c.NET.probe = [], None
    g.phase, g.scouted = "map", set()
    return g


def files_asked():
    return {i: HITS[f"GET /resource/view?id={i}"] for i in range(FILES)}


def part_buttons(ctx, page):
    def press(path):
        g = grabber()
        page.remove_listener("response", press.r) if press.r else None
        page.remove_listener("download", press.d) if press.d else None
        press.r, press.d = (lambda r: g.responses.append(r)), (lambda d: g.pending_dl.append(d))
        page.on("response", press.r)
        page.on("download", press.d)
        page.goto(BASE + path)
        page.wait_for_timeout(300)
        t = time.monotonic()
        g.discover_buttons(page, ctx, BASE + path, 0, {"tried": set(), "parents": {}}, None)
        took = time.monotonic() - t
        page.wait_for_timeout(2500)
        return g, took
    press.r = press.d = None

    g, _ = press("/form")
    check(HITS["POST /form"] == 0, "a button that sends the page's own form back: stopped while mapping")
    check([i["how"] for i in g.items.values()] == ["button"] and g.dl_used == 0, "...and its file is on the list, not counted")
    for it in list(g.items.values()):
        g.phase = "download"
        g.download_item(it, page, ctx)
        check(it["status"] == "saved" and HITS["POST /form"] == 1 and g.dl_used == 1,
              "...step 3 presses it once and saves the file, counted once", f"{it['status']} {it['why']} {HITS['POST /form']}")
    g, _ = press("/late")
    check(HITS["GET /late-file"] == 0, "a file that starts 1.6 s after the press: stopped while mapping")
    check(any(q[0].endswith("/late-file") for q in g.queue) or any("late-file" in (i.get("url") or "") for i in g.items.values()),
          "...and its address is noted")
    g, _ = press("/menu")
    check([i.get("url") for i in g.items.values()] == [BASE + "/files/menu.pdf"] and not HITS["GET /files/menu.pdf"],
          "a Download button that opens a menu: the file inside is found, not fetched")
    g, took = press("/quiet")
    check(took < 25, "buttons that never give anything are not waited for again and again", f"{took:.0f} s")
    if getattr(g, "late_buttons", None):
        check(max(g.late_buttons.values()) == 3, "...the longer wait is tried three times, then left out")


def part_presentations(ctx, page):
    g = grabber("--max-downloads", "5")
    page.goto(BASE + "/grammar")
    page.wait_for_timeout(300)
    res = page.evaluate(g.PRESENT_MARK_JS, {"nth": 0})
    check(res["n"] == 1, "'Present perfect', 'present tense', 'Mark as present' are no presentations; 'Present' is",
          str(res.get("ids")))
    g.note_presentation(page, ctx, BASE + "/grammar", None)
    check(HITS["POST /api/attendance"] == 0, "'Mark as present' is not pressed while mapping")
    entry = {"url": BASE + "/grammar", "title": "Grammar unit", "offline_files": [], "snaps": {}}
    g.pages.append(entry)
    g.page_index[entry["url"]] = entry
    decks = [i for i in g.items.values() if i["kind"] == "slides"]
    got = []
    for tries in (1, 2):
        for it in decks:
            it["tries"] = tries
            try:
                got.append(g.capture_deck(page, ctx, it, g.folder_for(entry["url"])).get("path"))
            except (c.NotAFile, c.NoFileButton) as e:
                got.append(type(e).__name__)
    check(got == ["NotAFile", "NoFileButton"] and g.dl_used == 0,
          "a 'Present' button with no presentation behind it: tried twice, nothing saved, nothing counted", str(got))
    check(HITS["POST /api/attendance"] == 0, "'Mark as present' is not pressed in step 3 either")

    for label, want in (("Present", 1), ("Present to class", 1), ("slideshow\nPresent", 1), ("View and present", 1),
                        ("Presentation mode", 1), ("Start the presentation", 1), ("Past\nand present", 0),
                        ("Present tense", 0), ("Christmas present", 0), ("Presents", 0), ("Mark as present", 0)):
        page.set_content(f'<button type="button" style="white-space:pre">{label}</button>')
        n = page.evaluate(g.PRESENT_MARK_JS, {"nth": 0})["n"]
        check(n == want, f"{label!r}: {'a' if want else 'not a'} presentation button")

    g = grabber("--max-downloads", "5")
    page.goto(BASE + "/deck")
    g.note_presentation(page, ctx, BASE + "/deck", None)
    decks = [i for i in g.items.values() if i["kind"] == "slides"]
    g.page_index[BASE + "/deck"] = {"url": BASE + "/deck", "title": "Volcanoes"}
    r = g.capture_deck(page, ctx, decks[0], g.folder_for(BASE + "/deck")) if decks else {}
    check(r.get("slides", 0) >= 4 and g.dl_used == 1, "a real presentation behind a button is still saved, counted once", str(r))


def part_data(ctx):
    g = grabber()
    page, seen = ctx.new_page(), []
    page.on("response", lambda r: seen.append(r))
    page.goto(BASE + "/data")
    page.wait_for_timeout(1000)
    folder = g.folder_for(BASE + "/data")
    folder.mkdir(parents=True, exist_ok=True)
    for r in seen:
        g.harvest_one(r, BASE + "/data", folder, page.main_frame)
    page.close()
    got = sorted(i["url"].replace(BASE, "") for i in g.items.values())
    check(len(seen) >= 6 and got == ["/api/given", "/bin/notes.pdf"],
          "background data (a video key, a blob, a POST's answer) is not listed; offered files and a PDF are", str(got))


def part_check_step():
    for opts, listed in (((), True), (("--no-videos",), False)):
        SENT.clear()
        HITS.clear()
        g = grabber("--max-downloads", "5", *opts)
        url = BASE + "/lesson"
        if listed:
            g.add_item(BASE + "/media/play/123", "videos", url, how="page")
            g.add_item(BASE + "/media/play/456", "videos", url, how="page")
            g.add_item(BASE + "/viewer/doc/55", "documents", url, how="page")
        odir = g.offline_dir(g.canon(url))
        odir.mkdir(parents=True, exist_ok=True)
        (odir / "index.html").write_text(PAGES["/lesson"].decode(), "utf-8")
        entry = {"url": url, "title": "Lesson 1", "offline_files": ["index.html"], "snaps": {}}
        g.pages.append(entry)
        g.page_index[url] = entry
        g.relink_offline()
        time.sleep(0.3)
        asked = HITS["GET /media/play/123"] + HITS["GET /media/play/456"] + HITS["GET /viewer/doc/55"]
        if listed:
            check(asked == 0, "the Check step doesn't ask for a listed video or document", str(asked))
        else:
            big = max(SENT["/media/play/123"], SENT["/media/play/456"])
            check(big < 3_000_000, "with --no-videos the Check step doesn't load the videos", f"{big} bytes")
        check(HITS["GET /pic/7"] == 1 and "_assets" in (odir / "index.html").read_text("utf-8"),
              "...and still fetches the missing picture")


def part_links():
    """The parts by themselves: the source reader, the browsers' list of pages, the allowance."""
    url = BASE + "/resource/view?id=0"
    HITS.clear()
    g = grabber()
    g.queue_page(url, BASE + "/start", 1)
    g.scout_one(url, 1)
    it = g.items.get(c.file_key(url)) or {}
    check(it.get("status") == "saved" and HITS["GET /resource/view?id=0"] == 1 and g.dl_used == 1
          and not any(q[0] == url for q in g.queue), "the source reader meets a file: saved from that one answer, counted once")
    if hasattr(g, "scouting"):
        other = BASE + "/topic/1"
        g.queue = [[other, None, 1]]
        g.scouting[other] = time.monotonic()
        check(g.next_page() == "wait" and g.queue == [[other, None, 1]], "a page being read this moment is not opened yet")
        g.scouting[other] = time.monotonic() - 100
        check(g.next_page()[0] == other, "...but it isn't held for long")
        g.working.clear()
    g = grabber("--max-downloads", "1")
    g.dl_used = 1
    HITS.clear()
    g.queue_page(url, BASE + "/start", 1)
    g.scout_one(url, 1)
    check(HITS["GET /resource/view?id=0"] == 0, "allowance used up: the source reader doesn't ask for what may be a file")


def run(out, *extra):
    env = dict(os.environ, SITE_USER="t@example.com", SITE_PASS="secret", PYTHONUNBUFFERED="1")
    p = subprocess.run([sys.executable, str(PROG), BASE + "/start", "--out", str(out), "--auto-login", "--login-url",
                        BASE + "/login", "--headless", "--no-screenshots", "--no-player-videos", "--agents", "2", *extra],
                       input="\n" * 20, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=900)
    (WORK / "run.log").write_text(p.stdout, "utf-8")
    s = json.loads((out / "_agent_state" / "progress.json").read_text("utf-8"))
    saved = [i for i in s["items"].values() if i["status"] == "saved" and "/resource/view" in (i.get("url") or "")]
    topics = {x["url"] for x in s["pages"] if "/topic/" in x["url"]}
    return s, len(saved), len(topics)


def part_runs():
    HITS.clear()
    s, saved, topics = run(WORK / "a")
    check(saved == FILES and topics == FILES and set(files_asked().values()) == {1},
          "a whole run: every page and file, each file asked for once", f"{saved} files, {topics} pages, {files_asked()}")
    check(s["allowance"]["used"] == FILES, "...and the count is what the site served", str(s["allowance"]))
    for heads in (True, False):
        HEAD_OK[0] = heads
        site = "" if heads else ", on a site that won't say what a link is"
        out = WORK / f"b{heads}"
        HITS.clear()
        s, saved, topics = run(out, "--max-downloads", "2")
        asked = sum(files_asked().values())
        check(asked <= 2 and s["allowance"]["used"] == asked == saved,
              "a run with an allowance of 2: the site serves 2 files, no more" + site,
              f"asked {asked}, saved {saved}, count {s['allowance']}")
        if heads:
            check(topics == FILES, "...and every page is still mapped", str(topics))
        s, saved, topics = run(out, "--max-downloads", "50")
        check(saved == FILES and topics == FILES and set(files_asked().values()) == {1},
              "...the next run gets the rest, no file twice" + site, f"{saved} files, {topics} pages, {files_asked()}")
    HEAD_OK[0] = True


try:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        own = {"executable_path": os.environ["CEREBRO_BROWSER"]} if os.environ.get("CEREBRO_BROWSER") else {}
        br = pw.chromium.launch(headless=True, **own)
        ctx = br.new_context(accept_downloads=True)
        page = ctx.new_page()
        c.Grabber.watch_net(page)
        for part, a in ((part_buttons, (ctx, page)), (part_presentations, (ctx, page)), (part_data, (ctx,))):
            try:
                part(*a)
            except Exception as e:  # noqa: BLE001
                check(False, part.__name__, f"{type(e).__name__}: {e}")
        br.close()
    for part in (part_check_step, part_links) + (() if QUICK else (part_runs,)):
        try:
            part()
        except Exception as e:  # noqa: BLE001
            check(False, part.__name__, f"{type(e).__name__}: {e}")
finally:
    server.shutdown()
    if not fails:
        shutil.rmtree(WORK, ignore_errors=True)
print(f"\n{len(fails)} check(s) FAILED - see {WORK}" if fails else "\nAll checks passed.")
sys.exit(1 if fails else 0)
