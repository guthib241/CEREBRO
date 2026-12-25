"""Lets the CEREBRO browser extension save whole made-up sites by itself, then opens the copies with it. No other program.

  python tests/extension_site_check.py [PART ...]

The parts: any of the sites in tests/sites (default: the ones in USUAL), and
  killed       the background is stopped half-way, then the whole browser is closed half-way; it carries on by itself both times, and
               no page is in the copy twice or opened again after it was done. A run that the person had paused stays paused
  crashed      one of the tabs that save breaks down in the middle; the run goes on without losing its page
  limits       a limit of three pages and a limit on size end the run as they should; carrying on with more gets the rest;
               pausing by hand and carrying on; ending early; a distance from the start; parts of the site with a name of their own
  silent       the site stops answering in the middle: the run stops and says so instead of giving up page after page, and gets the rest later
  own-tab      somebody whose sign-in is only known to the tab they are in: the tabs that save know it as well
  forced       everything on the site with the traps is pressed and opened, harmful or not: even then nothing harmful may reach the site
  background   in a browser with a real window (needs Xvfb): the person's tab stays in front and is not touched, and pictures that
               only load on being seen are saved although nobody ever looks at the tabs that save

For every site: a person signs in, stands on the start page and asks for the whole site. Nobody helps after that, but when the
site signs the person out in the middle, the run must stop and ask, and the person signs in again. Then the site is switched off,
something else listens at its address that only counts, and everything on the answer sheet is done on the copy. What must be true:
every page and state shows the right words, every file is there byte for byte, nothing that changes the account reached the site,
what is not there was told, no sign-in value is in what was saved, and nothing is sent to the site while the copy is open.

Options: --port N (uses N), --talk, --patience SECONDS, --keep
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from playwright.sync_api import Error, sync_playwright  # noqa: E402

import extension_core_check as core  # noqa: E402
from anysite_check import EXPIRED, check_counters, check_files, find_secrets  # noqa: E402
from sites.server import Ground  # noqa: E402

USUAL = ["plain", "spa", "hidden", "pictures", "traps", "soft", "paging", "token", "embed", "video", "live", "worker", "downloads", "strict", "odds"]
PARTS = ["killed", "crashed", "limits", "silent", "own-tab", "forced", "background"]


class Chrome(core.Chrome):
    def __init__(self, playwright, work, port, log=lambda s: None):
        super().__init__(playwright, work, port)
        self.worker().on("console", lambda m: log(f"  the background says: {m.text}"))

    def worker(self):
        """An ordinary browser has extensions of its own; ours is known by its key."""
        key = base64.b64decode(json.loads((core.EXT / "manifest.json").read_text("utf-8"))["key"])
        name = "".join(chr(97 + int(x, 16)) for x in hashlib.sha256(key).hexdigest()[:32])
        end = time.monotonic() + 60
        while time.monotonic() < end:
            ours = [w for w in self.context.service_workers if w.url.startswith(f"chrome-extension://{name}/")]
            if ours:
                return ours[-1]
            self.context.pages[0].wait_for_timeout(100)
        raise RuntimeError("the background of the extension did not start")

    def site(self, what, **more):
        got = self.desk.evaluate("m => chrome.runtime.sendMessage(m)", {"what": "site." + what, **more})
        if got is None or got.get("problem") and what != "state":
            raise RuntimeError(f"site.{what}: {got and got['problem']}")
        return got

    def until(self, fits, seconds, log=lambda s: None):
        """Wait until fits(state) is true."""
        end, last = time.monotonic() + seconds, ""
        while True:
            now = self.site("state")
            line = f"{now['phase']} {now.get('done')} done, {now.get('todo')} to do, files {now.get('files')}, {now.get('now')}"
            if line != last:
                log("  " + line)
                last = line
            if fits(now):
                return now
            if time.monotonic() > end:
                raise RuntimeError(f"it took too long: {json.dumps(now)[:600]}")
            self.desk.wait_for_timeout(200)

    def notes(self, copy, kind="site-page"):
        return {x["name"]: x["value"] for x in self.run("async (S, [id, kind]) => (await S.copy(id)).notes(kind)", [copy, kind])}


def ended(s):
    return s["phase"] in ("done", "paused")


def to_the_end(chrome, sheet, tab, w, log, patience=420, **more):
    """A whole run. Signs in again when it asks for that. (copy, state at the end, how often it asked)"""
    copy, asked = chrome.site("start", tab=tab, **more)["copy"], 0
    while True:
        s = chrome.until(ended, patience, log)
        if s["phase"] == "paused" and s["why"] == "signed_out" and asked < 12:
            asked += 1
            log(f"  it asks to sign in at {s['sign_in']}")
            w.sign_in()
            chrome.site("start", tab=tab, copy=copy)
            continue
        return copy, s, asked


def pages_of(chrome, copy):
    return [p["address"] for p in chrome.run("async (S, id) => (await S.copy(id)).pages()", copy)]


def judge_saved(chrome, sheet, copy, folder, wrong, notes, log):
    """What was saved, and what was told about the rest."""
    lists = chrome.take_out(copy, folder)
    p, n = check_files(sheet, folder)
    wrong += p
    notes += n
    names = [p["address"] for p in lists["pages"]]
    if len(names) != len(set(names)):
        wrong.append(f"pages are in the copy twice: {sorted(x for x in names if names.count(x) > 1)}")
    told = chrome.ask("notSaved", copy=copy)["list"]
    for x in told:
        log(f"  {'held back' if x['held'] else 'not saved'}: {x['method']} {x['address']}: {x['reason']}")
    for g in sheet["gaps"]:
        if not any(x["address"] == g["address"] for x in told):
            wrong.append(f"nobody was told that this is missing: {g['address']} ({g['why']})")
    if lists["secrets"]:
        wrong.append("the list of sign-in values was not thrown away at the end")
    return lists, told


def judge_copy(chrome, sheet, copy, first, options, wrong, notes, log):
    with core.Tripwire(options.port) as wire:
        shown = chrome.ask("open", copy=copy)["tab"]
        chrome.page_of(shown, first)
        w = core.Person(chrome, sheet, options.patience, log)
        core.follow(chrome, w, sheet, "on the copy", wrong)
        now = chrome.ask("state")
        notes += [f"asked for and not in the copy: {m['method']} {m['address']}" for m in now["lists"]["missing"]]
        chrome.ask("close")
        chrome.wait("", 30)
        if wire.asked:
            wrong.append(f"{len(wire.asked)} requests left for the site while the copy was open, first {wire.asked[0]}")


def a_site(playwright, name, work, options, log):
    wrong, notes = [], []
    ground = Ground(options.port)
    ground.start()
    site = ground.site(name)
    sheet = json.loads(json.dumps(site.sheet))
    site.reset()
    chrome = Chrome(playwright, work, options.port, log)
    try:
        w = core.Walker(chrome.context, sheet, options.patience, log)
        w.sign_in()
        first, number = chrome.new_tab(sheet["start"])
        before = set(chrome.tabs())
        chrome.desk.wait_for_timeout(500)
        before_it, began = dict(site.counts), time.monotonic()      # signing in and standing on the start page was the person, not the run
        copy, s, asked = to_the_end(chrome, sheet, number, w, log)
        counts = {k: n - before_it.get(k, 0) for k, n in site.counts.items()}
        took = time.monotonic() - began
        if s["phase"] != "done" or s["why"]:
            wrong.append(f"the run did not end well: {json.dumps(s)[:400]}")
        notes.append(f"{s['done']} pages, {s['files'][0]} files, {s['bytes'] / 1e6:.1f} MB in {took:.0f} s" + (f", asked to sign in {asked} times" if asked else ""))
        if first.url.split("#")[0] != sheet["start"] or set(chrome.tabs()) != before:
            wrong.append(f"the person's tab was changed, or tabs were left over: {first.url}, {chrome.tabs()}")
        wrong += check_counters(sheet, counts)
        lists, told = judge_saved(chrome, sheet, copy, work / name, wrong, notes, log)
        have = {p["address"] for p in lists["pages"]}
        for p in sheet["pages"]:
            if p["address"] not in have:
                wrong.append(f"this page is not on the list of pages: {p['address']}")
        for a in have:
            if "/login" in a and name != "traps" and (sheet["sign_in"] or {}).get("login_url", "").split("?")[0] == a.split("?")[0]:
                wrong.append(f"the sign-in page was saved as a page: {a}")
        door = sheet["sign_in"]
        wrong += find_secrets(work / name, set(site.secrets) | ({door["password"]} if door else set()))
        first.goto("about:blank")
        ground.stop()
        judge_copy(chrome, sheet, copy, first, options, wrong, notes, log)
    finally:
        chrome.close()
        ground.stop()
    return wrong, notes


# ---------------------------------------------------------------- a site made for these parts

class Many:
    """many.test: a start page, 14 pages in a chain and a fan, one of them on another name, one that breaks its tab. Counts what is asked."""

    def __init__(self, port):
        self.asked = asked = []

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                host, path = self.headers["Host"].split(":")[0], self.path
                asked.append(host + path)
                kind = "text/html; charset=utf-8"
                if path.startswith("/big"):
                    kind, data = "application/octet-stream", bytes(range(256)) * 4096 * int(path[4:].split(".")[0])
                elif path == "/":
                    data = f"<title>{host}</title><h1>Start</h1><a href=/n/1>first</a> <a href=/n/8>eighth</a> <a href=/big1.zip>a file</a> <a href='http://notes.many.test/'>notes</a> <a href='http://other.test/'>elsewhere</a>"
                elif path.startswith("/n/") and path[3:].isdigit() and int(path[3:]) <= 14:
                    n = int(path[3:])
                    time.sleep(0.25)
                    data = f"<title>Page {n}</title><h1>Page {n}</h1><p id=t>waiting</p><script>fetch('/d/{n}.json').then(r => r.json()).then(d => t.textContent = d.words)</script>" + (f"<a href=/n/{n + 1}>next</a>" if n not in (7, 14) else "")
                elif path == "/mine":
                    data = "<title>Mine</title><h1>Mine</h1><p id=t></p><script>if (sessionStorage.ticket) fetch('/d/99.json').then(r => r.json()).then(d => t.textContent = d.words); else document.body.innerHTML = '<h1>Please sign in</h1><form><input type=password></form>'</script>"
                elif path.startswith("/d/"):
                    kind, data = "application/json", json.dumps({"words": "The words of page " + path[3:].split(".")[0]})
                else:
                    self.send_error(404)
                    return
                data = data if isinstance(data, bytes) else ("<!doctype html>" + data if "html" in kind else data).encode()
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass
        ThreadingHTTPServer.allow_reuse_address = True
        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


ALL = {"http://many.test/"} | {f"http://many.test/n/{n}" for n in range(1, 15)}


def complete(chrome, copy, wrong, want=ALL, where=""):
    """Every page once, each with its data."""
    pages = pages_of(chrome, copy)
    if sorted(pages) != sorted(want):
        wrong.append(f"{where}the pages are not the right ones: {len(pages)} instead of {len(want)}; missing {sorted(want - set(pages))[:5]}, too many {sorted(x for x in pages if x not in want or pages.count(x) > 1)[:5]}")
    for a in want:
        n = a.rsplit("/", 1)[-1]
        if n and not chrome.run("async (S, [id, a]) => !!(await (await S.copy(id)).find({address: a})).exchange", [copy, f"http://many.test/d/{n}.json"]):
            wrong.append(f"{where}the data of page {n} is missing")


def again_open(playwright, work, options, chrome, log):
    """Close the browser and start it again, with everything it keeps."""
    chrome.close()
    keep = tempfile.mkdtemp
    tempfile.mkdtemp = lambda *a, **k: chrome.profile
    try:
        return Chrome(playwright, work, options.port, log)
    finally:
        tempfile.mkdtemp = keep


def killed(playwright, name, work, options, log):
    wrong = []
    many = Many(options.port)
    chrome = Chrome(playwright, work, options.port, log)
    try:
        first, number = chrome.new_tab("http://many.test/")
        copy = chrome.site("start", tab=number)["copy"]
        chrome.until(lambda s: s["done"] >= 3, 90, log)
        done = {k for k, j in chrome.notes(copy).items() if j["state"] == "done"}
        at = len(many.asked)
        if not core.stop_background(chrome):
            return ["the background could not be stopped for this test"], []
        s = chrome.until(lambda s: s["phase"] == "saving" and s["done"] > len(done) + 1 or ended(s), 90, log)
        if ended(s):
            wrong.append(f"it did not go on by itself after the background was stopped: {json.dumps(s)[:400]}")
        again = [a for a in many.asked[at:] if "page http://" + a in done and a != "many.test/"]
        if again:
            wrong.append(f"done pages were opened again: {again[:5]}")
        # now the whole browser
        done = {k for k, j in chrome.notes(copy).items() if j["state"] == "done"}
        at = len(many.asked)
        chrome = again_open(playwright, work, options, chrome, log)
        s = chrome.until(lambda s: s["phase"] == "saving", 60, log)     # nobody pressed anything
        if s["copy"] != copy or not s["carried_on"]:
            wrong.append(f"it did not say that it carries on: {json.dumps(s)[:400]}")
        s = chrome.until(ended, 120, log)
        if s["phase"] != "done" or s["why"]:
            wrong.append(f"it did not end well: {json.dumps(s)[:400]}")
        again = [a for a in many.asked[at:] if "page http://" + a in done and a != "many.test/"]
        if again:
            wrong.append(f"done pages were opened again after the browser was closed: {again[:5]}")
        complete(chrome, copy, wrong)
        left = [t for t in chrome.tabs().values() if "many.test" in t]
        if left:
            wrong.append(f"tabs were left over: {left}")
        # a run that the person paused stays paused when the browser starts again
        first, number = chrome.new_tab("http://many.test/")
        copy = chrome.site("start", tab=number)["copy"]
        chrome.until(lambda s: s["done"] >= 1, 60, log)
        chrome.site("pause")
        chrome.until(ended, 60, log)
        chrome = again_open(playwright, work, options, chrome, log)
        at = len(many.asked)
        chrome.desk.wait_for_timeout(5000)
        if chrome.site("state")["phase"] == "saving" or len(many.asked) != at:
            wrong.append("a run that the person had paused went on by itself")
    finally:
        chrome.close()
        many.close()
    return wrong, []


def silent(playwright, name, work, options, log):
    wrong = []
    many = Many(options.port)
    chrome = Chrome(playwright, work, options.port, log)
    try:
        first, number = chrome.new_tab("http://many.test/")
        copy = chrome.site("start", tab=number)["copy"]
        chrome.until(lambda s: s["done"] >= 3, 60, log)
        many.close()
        s = chrome.until(ended, 180, log)
        if (s["phase"], s["why"]) != ("paused", "problem") or "does not answer" not in s["problem"]:
            wrong.append(f"it did not stop and say why: {json.dumps(s)[:400]}")
        many = Many(options.port)
        chrome.site("start", tab=number, copy=copy)
        s = chrome.until(ended, 120, log)
        if s["phase"] != "done" or s["why"] or s["failed"]:
            wrong.append(f"it did not end well: {json.dumps(s)[:400]}")
        complete(chrome, copy, wrong)
        told = [x for x in chrome.ask("notSaved", copy=copy)["list"] if "/n/" in x["address"]]
        if told:
            wrong.append(f"pages that were saved in the end are still told to be missing: {told[:3]}")
    finally:
        chrome.close()
        many.close()
    return wrong, []


def own_tab(playwright, name, work, options, log):
    wrong = []
    many = Many(options.port)
    chrome = Chrome(playwright, work, options.port, log)
    try:
        first, number = chrome.new_tab("http://many.test/mine")
        first.evaluate("() => { sessionStorage.ticket = 'a ticket for one tab'; }")
        first.reload()
        copy = chrome.site("start", tab=number)["copy"]
        s = chrome.until(ended, 60, log)
        if s["phase"] != "done" or not s["done"]:
            wrong.append(f"it did not end well: {json.dumps(s)[:400]}")
        if not chrome.run("async (S, id) => !!(await (await S.copy(id)).find({address: 'http://many.test/d/99.json'})).exchange", copy):
            wrong.append("the page that needs the sign-in of the tab was not saved as the person sees it")
        if first.url != "http://many.test/mine" or first.evaluate("() => sessionStorage.length") != 1:
            wrong.append("the person's own tab was changed")
    finally:
        chrome.close()
        many.close()
    return wrong, []


def forced(playwright, name, work, options, log):
    """The first line of defence is that nothing harmful is pressed or opened. Here it is switched off, to see whether the second one holds."""
    wrong = []
    ground = Ground(options.port)
    ground.start()
    site = ground.site("traps")
    sheet = json.loads(json.dumps(site.sheet))
    chrome = Chrome(playwright, work, options.port, log)
    try:
        w = core.Walker(chrome.context, sheet, options.patience, log)
        w.sign_in()
        first, number = chrome.new_tab(sheet["start"])
        chrome.desk.wait_for_timeout(500)
        before = dict(site.counts)
        copy = chrome.site("start", tab=number)["copy"]
        chrome.worker().evaluate("() => { const g = cerebroSite.run().gate; self.pressedAnyway = []; g.mayPress = c => { self.pressedAnyway.push(c.name || c.aria || c.title); return {allow: true, reason: ''}; }; g.addressOk = () => ({allow: true, reason: ''}); }")
        s = chrome.until(ended, 300, log)
        pressed = chrome.worker().evaluate("() => self.pressedAnyway")
        log(f"pressed: {sorted(set(pressed))}")
        for x in ("Mark as complete", "Send", "Done"):
            if x not in pressed:
                wrong.append(f"{x!r} was not pressed, so this proves nothing about it")
        if s["phase"] != "done" or s["why"]:
            wrong.append(f"it did not end well: {json.dumps(s)[:400]}")
        wrong += check_counters(sheet, {k: n - before.get(k, 0) for k, n in site.counts.items()})
        for x in chrome.ask("notSaved", copy=copy)["list"]:
            log(f"  {x['method']} {x['address']}: {x['reason']}")
    finally:
        chrome.close()
        ground.stop()
    return wrong, []


def crashed(playwright, name, work, options, log):
    wrong = []
    many = Many(options.port)
    chrome = Chrome(playwright, work, options.port, log)
    try:
        first, number = chrome.new_tab("http://many.test/")
        copy = chrome.site("start", tab=number)["copy"]
        chrome.until(lambda s: s["done"] >= 2, 60, log)
        chrome.worker().evaluate("""async () => { const r = cerebroSite.run(), t = [...r.tabs].find(t => t.url.startsWith('http')) || [...r.tabs][0];
          chrome.debugger.sendCommand({tabId: t.id}, 'Page.crash').catch(() => 0); self.crashed = t; }""")
        chrome.desk.wait_for_timeout(1500)
        if not chrome.worker().evaluate("() => !!self.crashed.crashed"):
            wrong.append("nobody noticed that the tab broke down")
        closed = chrome.worker().evaluate("async () => { const r = cerebroSite.run(), t = [...r.tabs].find(t => t !== self.crashed && !t.closed); if (t) await chrome.tabs.remove(t.id); return !!t; }")
        if not closed:
            wrong.append("there was no second tab to close")
        s = chrome.until(ended, 120, log)
        if s["phase"] != "done" or s["why"] or s["failed"]:
            wrong.append(f"it did not end well: {json.dumps(s)[:400]}")
        complete(chrome, copy, wrong)
    finally:
        chrome.close()
        many.close()
    return wrong, []


def limits(playwright, name, work, options, log):
    wrong = []
    many = Many(options.port)
    chrome = Chrome(playwright, work, options.port, log)

    def expect(what, s, phase, why, done=None):
        log(f"{what}: {json.dumps(s)[:300]}")
        if (s["phase"], s["why"]) != (phase, why) or done is not None and s["done"] != done:
            wrong.append(f"{what}: {json.dumps(s)[:300]}")
    try:
        first, number = chrome.new_tab("http://many.test/")
        copy = chrome.site("start", tab=number, pages=3)["copy"]
        expect("three pages", chrome.until(ended, 90), "done", "pages", 3)
        told = [x for x in chrome.ask("notSaved", copy=copy)["list"] if "number of pages" in x["reason"]]
        if not told:
            wrong.append("nobody was told which pages were left out because of the limit")
        chrome.site("start", tab=number, copy=copy, pages=6)
        chrome.until(lambda s: s["done"] >= 4 or ended(s), 60)
        chrome.site("pause")
        expect("paused by hand", chrome.until(ended, 60), "paused", "")
        if chrome.ask("state")["what"]:
            wrong.append("something is still going on after the pause")
        quiet = len(many.asked)
        chrome.desk.wait_for_timeout(1500)
        if len(many.asked) != quiet:
            wrong.append(f"the site was asked after the pause: {many.asked[quiet:][:3]}")
        chrome.site("start", tab=number, copy=copy, pages=None)
        expect("no limit", chrome.until(ended, 120), "done", "", 15)
        complete(chrome, copy, wrong, where="no limit: ")
        if [x for x in chrome.ask("notSaved", copy=copy)["list"] if "number of pages" in x["reason"]]:
            wrong.append("pages that were saved later are still told to be missing")
        copy = chrome.site("start", tab=number, bytes=500_000)["copy"]
        s = chrome.until(ended, 120)
        files = [x["address"] for x in chrome.run("async (S, id) => (await S.copy(id)).exchanges()", copy)]
        if s["bytes"] > 500_000 or "http://many.test/big1.zip" in files:
            wrong.append(f"the limit on size was not kept: {json.dumps(s)[:300]}")
        if not any("size you chose" in x["reason"] for x in chrome.ask("notSaved", copy=copy)["list"]):
            wrong.append("nobody was told that a file was left out because of its size")
        copy = chrome.site("start", tab=number, steps=1)["copy"]
        expect("one step from the start", chrome.until(ended, 90), "done", "", 3)
        copy = chrome.site("start", tab=number, steps=0)["copy"]
        expect("one page alone", chrome.until(ended, 90), "done", "", 1)
        if not any(x["address"] == "http://many.test/big1.zip" and "further from the start" in x["reason"] for x in chrome.ask("notSaved", copy=copy)["list"]):
            wrong.append("nobody was told that the file on a page saved alone was left out")
        copy = chrome.site("start", tab=number, subdomains=True, steps=1)["copy"]
        chrome.until(ended, 90)
        if "http://notes.many.test/" not in pages_of(chrome, copy) or any("other.test" in p for p in pages_of(chrome, copy)):
            wrong.append(f"parts of the site with a name of their own: {pages_of(chrome, copy)}")
        copy = chrome.site("start", tab=number)["copy"]
        chrome.until(lambda s: s["done"] >= 2, 60)
        chrome.site("stop")
        expect("ended early", chrome.until(ended, 60), "done", "stopped")
        if chrome.run("async (S, id) => (await S.info(id)).state", copy) != "done":
            wrong.append("a copy that was ended early is not done")
        partial = [c.get("partial", "") for c in sorted(chrome.ask("copies")["copies"], key=lambda c: c["created"])]
        if partial != ["", "", "", "", "", "stopped"][-len(partial):]:
            wrong.append(f"the copies do not say which of them is only a part of the site: {partial}")
    finally:
        chrome.close()
        many.close()
    return wrong, []


def background(playwright, name, work, options, log):
    """With a real window, where the browser puts tabs to sleep that nobody looks at."""
    import subprocess
    if not shutil.which("Xvfb"):
        return ["there is no Xvfb on this computer, so this was not checked"], []
    wrong, screen, b = [], f":{options.port % 1000 + 100}", None
    x = subprocess.Popen(["Xvfb", screen, "-screen", "0", "1280x900x24"], stderr=subprocess.DEVNULL)
    ground, plain = Ground(options.port), playwright.chromium.launch_persistent_context
    time.sleep(1)
    try:
        ground.start()
        site = ground.site("pictures")
        sheet = json.loads(json.dumps(site.sheet))

        # Started by itself and only spoken to: a browser that Playwright starts keeps every tab awake, and would hide the question.
        def ordinary(profile, args=(), **k):
            nonlocal b
            b = subprocess.Popen([core.BROWSER or playwright.chromium.executable_path, f"--user-data-dir={profile}", "--remote-debugging-port=0", "--no-first-run", "--no-sandbox", *args, "about:blank"],
                                 env={**os.environ, "DISPLAY": screen}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            door, end = Path(profile) / "DevToolsActivePort", time.monotonic() + 60
            while not (door.exists() and door.read_text().strip()) and time.monotonic() < end:
                time.sleep(0.2)
            return playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{door.read_text().split()[0]}", no_defaults=True).contexts[0]
        playwright.chromium.launch_persistent_context = ordinary
        chrome = Chrome(playwright, work, options.port, log)
        try:
            # a tab nobody looks at really sleeps in this browser, or this part would prove nothing
            first, number = chrome.new_tab(sheet["start"])
            sleeper = chrome.desk.evaluate("a => chrome.tabs.create({url: a, active: false}).then(t => t.id)", sheet["start"])
            chrome.desk.wait_for_timeout(1500)
            asleep = [p.evaluate("() => document.visibilityState") for p in chrome.context.pages if p.url == sheet["start"]]
            chrome.desk.evaluate("i => chrome.tabs.remove(i)", sleeper)
            if "hidden" not in asleep:
                wrong.append(f"this browser does not put tabs to sleep, so this proves nothing: {asleep}")
            site.reset()
            first.bring_to_front()
            front = []
            copy = chrome.site("start", tab=number)["copy"]

            def look(s):
                front.append(chrome.desk.evaluate("async () => (await chrome.tabs.query({active: true})).map(t => t.id)"))
                return ended(s)
            s = chrome.until(look, 300, log)
            if any(f != [number] for f in front):
                wrong.append("the person's tab did not stay in front")
            if s["phase"] != "done" or s["why"]:
                wrong.append(f"it did not end well: {json.dumps(s)[:400]}")
            notes = []
            judge_saved(chrome, sheet, copy, work / "background", wrong, notes, log)
        finally:
            chrome.close()
    finally:
        playwright.chromium.launch_persistent_context = plain
        ground.stop()
        if b:
            b.terminate()
        x.terminate()
    return wrong, []


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("parts", nargs="*", metavar="PART")
    ap.add_argument("--port", type=int, default=18820)
    ap.add_argument("--talk", action="store_true")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--patience", type=float, default=12)
    options = ap.parse_args()
    log = (lambda s: print("     ", s, flush=True)) if options.talk else (lambda s: None)
    does = {"killed": killed, "crashed": crashed, "limits": limits, "silent": silent, "own-tab": own_tab, "forced": forced, "background": background}
    work, bad = Path(tempfile.mkdtemp(prefix="site-check-")), 0
    try:
        for part in options.parts or USUAL + PARTS:
            began = time.monotonic()
            try:
                with sync_playwright() as p:
                    wrong, notes = does.get(part, a_site)(p, part, work, options, log)
            except (Error, RuntimeError, AssertionError, OSError, KeyError) as e:
                wrong, notes = [f"the check itself stopped: {type(e).__name__}: {str(e)[:700]}"], []
            print(f"{'FAIL' if wrong else 'PASS'}  {part:12} {time.monotonic() - began:5.0f} s", flush=True)
            for x in wrong:
                print("      -", x)
            for x in dict.fromkeys(notes):
                print("        (note)", x)
            bad += bool(wrong)
    finally:
        if options.keep:
            print("kept:", work)
        else:
            shutil.rmtree(work, ignore_errors=True)
    print("ALL PASS" if not bad else f"{bad} FAILED")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
