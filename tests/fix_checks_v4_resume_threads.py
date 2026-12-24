"""A stopped run must carry on exactly where it stopped: a page counts as done only when its last
step is done, and is never lost between the list of pages and the agent working on it.

    python tests/fix_checks_v4_resume_threads.py [path/to/cerebro.py] [port]

Uses only a small made-up site on this computer. Prints PASS or FAIL for each check.
"""
import argparse
import contextlib
import importlib.util
import io
import json
import logging
import os
import sys
import tempfile
import threading
import time
import traceback
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

here = Path(__file__).resolve().parent
prog = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent / "cerebro.py").resolve()
port = int(sys.argv[2]) if len(sys.argv) > 2 else 0
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
box = tempfile.TemporaryDirectory(prefix="fix-v4-", ignore_cleanup_errors=True)
tmp = Path(box.name)
os.environ["CEREBRO_PRIVATE_DIR"] = str(tmp / "private")
sys.argv = [str(prog)]
spec = importlib.util.spec_from_file_location("cerebro", prog)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
c.LOG_FILE = None
logging.getLogger("asyncio").setLevel(logging.CRITICAL)
fails = []


def check(ok, what, more=""):
    print(("PASS  " if ok else "FAIL  ") + what + (f"   [{more}]" if more and not ok else ""), flush=True)
    if not ok:
        fails.append(what)


def section(f):
    print(f"\n{f.__doc__.strip()}", flush=True)
    try:
        f()
    except BaseException as e:  # noqa: BLE001
        traceback.print_exc()
        check(False, f"{f.__name__} ran to its end", repr(e)[:200])
    c.STOP.halt.clear()
    c.STOP.pending = False


def args(url, out, *more):
    """The program's own settings, as its command line makes them."""
    got = {}
    keep = c.run_with_retries, c.set_log_file, c.keep_awake, c.STOP.install, c.wait_to_close
    c.run_with_retries, c.set_log_file, c.keep_awake = lambda a: got.update(a=a), lambda p: None, lambda: False
    c.STOP.install, c.wait_to_close = lambda: None, lambda *a: None
    sys.argv = [str(prog), url, "--out", str(out), "--no-site-agent", *more]
    try:
        with quiet():
            c.main()
    finally:
        c.run_with_retries, c.set_log_file, c.keep_awake, c.STOP.install, c.wait_to_close = keep
        sys.argv = [str(prog)]
    return got["a"]


@contextlib.contextmanager
def quiet():
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        yield buf


def grabber(url, out, *more):
    with quiet():
        g = c.Grabber(args(url, out, *more))
    g.write_checklist = lambda *a, **k: None
    return g


def saved(g):
    return json.loads(g.state_file.read_text("utf-8"))


S = "https://site.test"


class FakeBrowser:
    def is_connected(self):
        return True

    def close(self):
        pass


class FakeCtx:
    browser, pages = FakeBrowser(), []


class FakePage:
    """A tab that works and shows nothing."""
    context, url = FakeCtx(), "about:blank"

    def is_closed(self):
        return False

    def goto(self, *a, **k):
        return None

    def wait_for_timeout(self, ms):
        pass


def add_done(g, url, **more):
    e = {"url": url, "title": "t", **more}
    with g.qlock:
        g.pages.append(e)
        g.page_index[url] = e


# ------------------------------------------------------------------ the list of pages
def interrupted_before_the_page():
    """Ctrl+C between taking a page off the list and opening it"""
    g = grabber(S + "/", tmp / "between")
    g.queue = [[S + "/a", None, 1], [S + "/b", None, 1]]
    g.seen = {S + "/a", S + "/b"}
    c.STOP.pending = True                       # pressed while the browser was busy with the last page
    try:
        with quiet():
            g.map_loop(FakePage(), FakeCtx())
        stopped = False
    except KeyboardInterrupt:
        stopped = True
    g.save_state()
    q = [x[0] for x in saved(g)["queue"]]
    check(stopped and q == [S + "/a", S + "/b"], "the page just taken off the list is still on it, in front", str(q))


def saved_while_others_work():
    """A save while other agents are in the middle of their pages"""
    g = grabber(S + "/", tmp / "middle")
    g.queue = [[S + "/next", None, 1]]
    add_done(g, S + "/ok")
    add_done(g, S + "/half", parent=S + "/ok", depth=2, unfinished=True)
    add_done(g, S + "/same", parent=S + "/ok", depth=2, same_as=S + "/half")
    add_done(g, S + "/fine", parent=S + "/ok", depth=2, same_as=S + "/ok")
    g.working[S + "/half"] = [S + "/half", S + "/ok", 2]
    g.explored |= {S + "/half|card", S + "/ok|card", "menu"}
    g.save_state()
    s = saved(g)
    check([p["url"] for p in s["pages"]] == [S + "/ok", S + "/fine"],
          "half-done pages (and pages that are the same as one) are not saved as done", str([p["url"] for p in s["pages"]]))
    check({q[0] for q in s["queue"]} == {S + "/half", S + "/same", S + "/next"}, "...they wait to be done again")
    check(sorted(s["explored"]) == [S + "/ok|card", "menu"], "...and their buttons are tried again", str(s["explored"]))
    s["pages"].append({"url": S + "/cut", "parent": None, "depth": 1, "title": "t", "offline_files": [], "snaps": {}})
    g.state_file.write_text(json.dumps(s))
    g2 = grabber(S + "/", tmp / "middle")
    check(S + "/cut" not in g2.page_index and S + "/cut" in [q[0] for q in g2.queue],
          "a page an earlier version noted as done although it was cut off is done again")


def put_back_and_taken():
    """Six agents, every page fails once: none may get lost between them"""
    g = grabber(S + "/", tmp / "race", "--agents", "6")
    n = 12000
    g.queue = [[f"{S}/p{i}", None, 1] for i in range(n)]
    g.seen = {q[0] for q in g.queue}
    g.page_progress = g.save_state_soon = g.save_session = lambda *a, **k: None
    g.mapped_n, g.need_signin, g.retried = 0, None, set()
    failed, lock = set(), threading.Lock()

    def visit(page, ctx, url, parent, depth):
        with lock:
            first = url not in failed
            failed.add(url)
        if first:
            raise RuntimeError("boom")
        add_done(g, url)
    g.visit = visit

    def agent():
        while True:
            try:
                return g.map_loop(FakePage(), FakeCtx())
            except RuntimeError as e:
                if str(e) != "boom":
                    raise
    ths = [threading.Thread(target=agent, daemon=True) for _ in range(6)]
    real_log, c.log = c.log, lambda *a, **k: None
    every = sys.getswitchinterval()
    sys.setswitchinterval(1e-5)
    try:
        for t in ths:
            t.start()
        for t in ths:
            t.join(300)
    finally:
        c.log = real_log
        sys.setswitchinterval(every)
    lost = [u for u in g.seen if u not in g.page_index]
    check(not lost and not g.working and len(g.pages) == n, f"all {n} pages done, once each",
          f"{len(lost)} lost, {len(g.pages)} done, {len(g.working)} in hand")


def stuck_agent():
    """An agent stuck longer than the stop waits for it"""
    g = grabber(S + "/", tmp / "stuck", "--agents", "2", "--no-sitemap", "--no-scout", "--no-early")
    g.queue = [[f"{S}/p{i}", None, 1] for i in range(40)]
    g.seen = {q[0] for q in g.queue}
    g.sync_cookies = g.save_session = lambda *a, **k: None
    g.page_progress = lambda *a, **k: c.STOP.check()
    g.open_browser = lambda *a, **k: (FakeBrowser(), FakeCtx(), FakePage())
    started, go = [], threading.Event()

    def visit(page, ctx, url, parent, depth):
        me = threading.current_thread()
        started.append((me, url))
        if me is threading.main_thread():
            go.wait(20)
            raise KeyboardInterrupt                         # Ctrl+C
        add_done(g, url, unfinished=True)
        go.set()
        time.sleep(3)                                       # (a page that doesn't answer)
        g.page_index[url].pop("unfinished")
    g.visit = visit
    real_join = threading.Thread.join
    threading.Thread.join = lambda self, timeout=None: real_join(
        self, 0.5 if timeout and self.name.startswith("agent-") else timeout)
    try:
        with quiet():
            try:
                g.map_phase(FakePage(), FakeCtx())
            except KeyboardInterrupt:
                pass
            g.save_state()
            before, when = len(started), g.state_file.stat().st_mtime_ns
            stuck = [t for t, _ in started if t is not threading.main_thread()]
            check_alive = any(t.is_alive() for t in stuck)
            on_disk = saved(g)
            c.STOP.halt.clear()                             # (as the next step, or a new start, does)
            g._saved_at = -1e9
            for t in stuck:
                real_join(t, 20)
    finally:
        threading.Thread.join = real_join
    check(check_alive and not on_disk["pages"] and len(on_disk["queue"]) == 40,
          "the page it was on is saved as still to do", f"{len(on_disk['pages'])} done, {len(on_disk['queue'])} waiting")
    check(len(started) == before and not any(t.is_alive() for t in stuck),
          "it takes no other page once the run went on without it", f"{len(started) - before} more")
    check(g.state_file.stat().st_mtime_ns == when, "...and doesn't write over the progress")
    t = time.monotonic()
    c.STOP.halt.set()
    got = []

    def waits():
        try:
            c.STOP.sleep(60)
        except KeyboardInterrupt:
            got.append(time.monotonic() - t)
    th = threading.Thread(target=waits, daemon=True)
    th.start()
    th.join(5)
    c.STOP.halt.clear()
    check(bool(got) and got[0] < 3, "an agent waiting for a busy site stops at once")


# ------------------------------------------------------------------ the folder and its progress
def another_site():
    """A folder that holds another website's copy"""
    out = tmp / "sites"
    g = grabber("https://site-a.example/home", out)
    add_done(g, "https://site-a.example/home")
    g.queue, g.phase = [], "done"
    g.save_state()
    was = g.state_file.read_bytes()

    def opens(url, *more):
        with quiet() as said:
            try:
                return c.Grabber(args(url, out, *more)), ""
            except SystemExit:
                return None, said.getvalue()
    b, said = opens("https://site-b.example/")
    check(b is None and "site-a.example" in said and "--out" in said, "it stops and says whose folder it is", said[-200:])
    check(g.state_file.read_bytes() == was, "...and changes nothing in it")
    check(opens("https://www.site-a.example/other")[0] is not None, "the same site with www. carries on")
    check(opens("https://site-b.example/", "--also-host", "site-a.example")[0] is not None, "--also-host: it carries on")
    b, _ = opens("https://site-b.example/", "--restart")
    check(b is not None and b.queue == [["https://site-b.example/", None, 0]], "--restart: it starts over")
    old = c.ask_folder
    c.ask_folder = lambda prompt, default: default
    try:
        with quiet():
            new = c.own_folder("https://site-b.example/", str(out))
            same = c.own_folder("https://www.site-a.example/", str(out))
    finally:
        c.ask_folder = old
    check(new != str(out) and "site-b.example" in new and same == str(out), "the questions ask for another folder", new)


def restart_once():
    """--restart and a sign-in in the middle of the run"""
    out = tmp / "restart"
    g = grabber(S + "/", out)
    add_done(g, S + "/from-last-week")
    g.save_state()
    runs = []

    def run(self):
        runs.append((len(self.pages), len(self.items), self.dl_used))
        if len(runs) == 1:
            raise c.SignInAgain("before anything was saved")
        if len(runs) == 2:
            for i in range(5):
                add_done(self, f"{S}/p{i}")
            self.items["f"] = {"id": "f", "url": S + "/f.pdf", "kind": "documents", "how": "link", "page": None,
                               "pages": [], "status": "saved", "path": "f.pdf", "tries": 1}
            self.dl_used = 15
            self.save_state()
            raise c.SignInAgain("the site needs you to sign in again")
        self.save_state()
    real, c.Grabber.run = c.Grabber.run, run
    try:
        with quiet():
            c.run_with_retries(args(S + "/", out, "--restart", "--max-downloads", "20"))
    finally:
        c.Grabber.run = real
    check(runs[1] == (0, 0, 0), "a sign-in before anything was saved: it still starts over", str(runs))
    check(runs[2] == (5, 1, 15), "a sign-in later: it carries on with what the new run did", str(runs))


W = "https://www.kapowprimary.com/file-download.php?file=https://www.kapowprimary.com/wp-content/uploads/2024/08/%s.pdf"
F = "https://www.kapowprimary.com/wp-content/uploads/2024/08/%s.pdf"
L = "https://www.kapowprimary.com/unit/lesson-%d"


def wrapped_files():
    """A folder whose files were listed under a download script's address"""
    out = tmp / "wrapped"
    (out / "_agent_state").mkdir(parents=True)

    def rec(key, url, status, lesson, **more):
        return key, {"id": key, "url": url, "kind": "documents", "how": "link", "page": L % lesson, "pages": [L % lesson],
                     "label": "", "name": "", "size": 1, "status": status, "path": "Files/x.pdf" if status == "saved" else "",
                     "why": "", "tries": 0, **more}

    def key(n):
        return c.file_key(W % n)
    items = dict([rec(key("saved"), W % "saved", "saved", 1), rec(key("listed"), W % "listed", "listed", 1),
                  rec(key("later"), F % "later", "listed", 1),                      # (address repaired before, not its place)
                  rec(key("twice"), W % "twice", "saved", 1), rec(F % "twice", F % "twice", "listed", 3),
                  rec(F % "other", F % "other", "saved", 1, from_pack=[key("saved"), "a.pdf"])])
    (out / "_agent_state" / "progress.json").write_text(json.dumps({
        "mapper": c.MAPPER, "start_url": "https://www.kapowprimary.com/", "phase": "map", "queue": [[L % 2, None, 1]],
        "seen": [L % 1, L % 2], "pages": [{"url": L % 1, "title": "L1"}], "items": items}))
    g = grabber("https://www.kapowprimary.com/", out)
    for n in ("saved", "listed", "later", "twice"):
        g.add_item(W % n, "documents", L % 2, "x", how="link")
    st = {k.rsplit("/", 1)[-1]: it["status"] for k, it in g.items.items()}
    check(len(g.items) == 5 and st == {"saved.pdf": "saved", "listed.pdf": "listed", "later.pdf": "listed",
                                       "twice.pdf": "saved", "other.pdf": "saved"},
          "each file is on the list once, and a saved one stays saved", str(st))
    check(all(k == it["id"] == it["url"] for k, it in g.items.items()), "...under its own address")
    check(g.items.get(F % "twice", {}).get("pages") == [L % 1, L % 3, L % 2], "...with every page it is on")
    check(g.items[F % "other"]["from_pack"][0] == F % "saved", "a file taken from a pack still knows its pack")
    (out / "LIST.csv").write_text("ID\n" + "\n".join(k for k in items if "later" not in k) + "\n", "utf-8-sig")
    with quiet():
        g.apply_list_edits()
    check(g.items[F % "listed"]["status"] == "listed" and g.items[F % "later"]["status"] == "skipped",
          "a LIST.csv made before still says which files you took out")


# ------------------------------------------------------------------ stopping the videos
def stopping_videos():
    """Ctrl+C while streamed videos are being saved"""
    g = grabber(S + "/", tmp / "videos")
    for i in range(12):
        g.items[f"v{i}"] = {"id": f"v{i}", "url": f"{S}/v{i}.m3u8", "kind": "stream", "how": "network", "page": None,
                            "pages": [], "status": "listed", "tries": 0}
    g.sync_cookies = lambda ctx: None
    began = []

    def item(it, page, ctx):
        began.append(it["id"])
        for _ in range(10):
            time.sleep(0.1)
            c.STOP.check()
        it["status"] = "saved"
    g.download_item = item
    g.download_progress = lambda: (_ for _ in ()).throw(KeyboardInterrupt()) if len(began) >= 3 else None
    t = time.monotonic()
    try:
        with quiet():
            g.download_streams(FakePage(), FakeCtx())
        stopped = False
    except KeyboardInterrupt:
        stopped = True
    took = time.monotonic() - t
    check(stopped and len(began) <= 4 and not any(it["status"] == "saved" for it in g.items.values()) and took < 3,
          "it stops at once: nothing that waits is started", f"{len(began)} started, {took:.1f} s")
    check(not c.STOP.halt.is_set(), "...and the next step can work again")
    t, got = time.monotonic(), []

    def tool():
        try:
            c.run_tool([sys.executable, "-c", "import time; time.sleep(60)"], capture_output=True, text=True)
        except KeyboardInterrupt:
            got.append(time.monotonic() - t)
    th = threading.Thread(target=tool, daemon=True)
    th.start()
    time.sleep(0.5)
    c.STOP.halt.set()
    th.join(10)
    c.STOP.halt.clear()
    check(bool(got) and got[0] < 8, "a video tool on its way is ended too")
    p = c.run_tool([sys.executable, "-c", "import sys; print('out'); print('bad', file=sys.stderr); sys.exit(3)"],
                   capture_output=True, text=True)
    check((p.returncode, p.stdout.strip(), p.stderr.strip()) == (3, "out", "bad"), "...and otherwise its answer is read as before")


# ------------------------------------------------------------------ with a real browser
class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        p = self.path.split("?")[0].rstrip("/") or "/"
        if p not in ("/", "/a", "/b", "/heavy", "/c"):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        links = "".join(f'<p><a href="{x}">to {x}</a></p>' for x in ("/a", "/heavy", "/b", "/c")) if p == "/" else ""
        body = (f"<!doctype html><title>Page {p}</title><h1>Page {p}</h1><p>Some words about {p}.</p>{links}").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def with_browser():
    """Real tabs that crash, and a real page half done"""
    srv = ThreadingHTTPServer(("127.0.0.1", port), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    more = ("--agents", "1", "--no-sitemap", "--no-scout", "--no-early", "--no-screenshots")

    def crash(page):
        try:
            page.goto("chrome://crash", timeout=8000)          # the tab dies, as when memory runs out
        except Exception:  # noqa: BLE001
            pass
        try:
            page.wait_for_timeout(5000)                         # (until the browser has noticed)
        except Exception:  # noqa: BLE001
            pass

    def path(u):
        return u.replace(base, "") or "/"
    try:
        with c.sync_playwright() as pw:
            # 1. a tab that dies once on a page: that page is done again, all pages are saved
            g = grabber(base + "/", tmp / "crash1", *more)
            real_settle, real_found, crashed, middle = g.settle, g.record_found, [], {}

            def settle(page):
                if page.url.endswith("/heavy") and not crashed:
                    crashed.append(1)
                    return crash(page)
                return real_settle(page)

            def found(*a):
                if path(a[1]) == "/a":                          # another agent saves the progress right now
                    g.save_state()
                    middle.update(saved(g))
                return real_found(*a)
            g.settle, g.record_found = settle, found
            browser, ctx, page = g.open_browser(pw, True)
            crash(page)                                         # ...and the tab it starts with is dead already
            with quiet():
                g.map_phase(page, ctx)
            done = sorted(path(p["url"]) for p in g.pages)
            check(crashed and done == ["/", "/a", "/b", "/c", "/heavy"] and not g.skipped,
                  "a tab that crashes: a new one carries on, every page is saved", f"{done} {g.skipped}")
            check([path(p["url"]) for p in middle.get("pages", [])] == ["/"]
                  and path(middle["queue"][0][0]) == "/a", "a page is not saved as done while it is still being read",
                  str([p["url"] for p in middle.get("pages", [])]))
            s = saved(g)
            check(len(s["pages"]) == 5 and not s["queue"] and "unfinished" not in json.dumps(s),
                  "...and is once its last step is done")
            # 2. dead tab in step 3: the file that did it gets one more go in a new tab
            it = {"id": "b1", "url": None, "kind": "documents", "how": "button", "page": base + "/", "pages": [],
                  "status": "listed", "tries": 0}
            tabs = []

            def item(it, page, ctx, **k):
                tabs.append(page)
                it["tries"] += 1
                if len(tabs) == 1:
                    crash(page)
                    it["status"], it["why"] = "failed", "Target crashed"
                else:
                    page.goto(base + "/a")
                    it["status"] = "saved"
            g.download_item = item
            with quiet():
                g.run_downloads([it], page, ctx)
            check(it["status"] == "saved" and len(tabs) == 2, "a tab that crashes in step 3: the file is tried in a new one")
            browser.close()
            # 3. the program that works the browser dies with it: a new start, not a wait for ever
            began, said = time.monotonic(), []

            def dies():
                with c.sync_playwright() as pw2:
                    g2 = grabber(base + "/", tmp / "crash3", *more)
                    b2, ctx2, page2 = g2.open_browser(pw2, True)
                    real3 = g2.settle

                    def settle2(page):
                        pw2._impl_obj._connection._transport._proc.kill()
                        return real3(page)
                    g2.settle = settle2
                    try:
                        g2.map_phase(page2, ctx2)
                    except Exception:  # noqa: BLE001
                        said.append([path(q[0]) for q in g2.queue])
                        try:
                            page2.title()                       # (this used to wait for ever)
                        except Exception:  # noqa: BLE001
                            said.append(c.Grabber.browser_gone(page2))
            th = threading.Thread(target=dies, daemon=True)
            with quiet():
                th.start()
                th.join(60)
            check(said == [["/"], True] and time.monotonic() - began < 55,
                  "the browser's helper program dies: noticed at once, and the page is kept for the new start", str(said))
            # 4. a page that kills its tab every time: noted, and all the others are saved
            g = grabber(base + "/", tmp / "crash2", *more)
            real2 = g.settle
            g.settle = lambda page: crash(page) if page.url.endswith("/heavy") else real2(page)
            browser, ctx, page = g.open_browser(pw, True)
            with quiet():
                g.map_phase(page, ctx)
            done = sorted(path(p["url"]) for p in g.pages)
            check(done == ["/", "/a", "/b", "/c"] and [path(x["url"]) for x in g.skipped] == ["/heavy"]
                  and g.phase == "list", "a page that crashes it every time is noted, the others are saved",
                  f"{done} {g.skipped}")
            g.save_session(ctx)
            g.save_state()
            browser.close()
        # 5. --redo-slides is done once, also when the run carries on after an error
        redone, went = [], []

        def list_phase(self):
            went.append(1)
            if len(went) == 1:
                raise RuntimeError("boom")
            self.stopped = True
            raise KeyboardInterrupt
        g = c.Grabber
        keep = g.redo_slides, g.list_phase, g.map_phase, c.time.sleep
        g.redo_slides, g.list_phase = lambda self: redone.append(1), list_phase
        g.map_phase = lambda self, page, ctx: setattr(self, "phase", "list")
        real_sleep = time.sleep
        c.time.sleep = lambda s: real_sleep(0 if s == 30 else s)
        try:
            with quiet():
                c.run_with_retries(args(base + "/", tmp / "crash2", "--headless", "--redo-slides", *more))
        finally:
            g.redo_slides, g.list_phase, g.map_phase, c.time.sleep = keep
        check(len(went) == 2 and len(redone) == 1, "--redo-slides: once, not again when it carries on after an error",
              f"{len(went)} starts, {len(redone)} times")
    finally:
        srv.shutdown()


for part in (interrupted_before_the_page, saved_while_others_work, put_back_and_taken, stuck_agent, another_site,
             restart_once, wrapped_files, stopping_videos, with_browser):
    section(part)
print("\nRESULT:", "ALL GOOD" if not fails else f"{len(fails)} problem(s)")
sys.stdout.flush()
box.cleanup()
os._exit(1 if fails else 0)
