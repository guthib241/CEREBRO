"""Saves made-up sites through the CEREBRO browser extension, then opens the copies through it.

  python tests/anysite_extension_check.py [SITE ...]      default: the sites in USUAL below
  python tests/anysite_extension_check.py --server-only   only the local server: who may ask it what

For every site:
  1. a browser with the extension opens the page that "serve" shows, which connects the two
  2. "Save this site" is pressed in the extension's own window, the answer sheet is followed like a person
     would, and "Finish" is pressed
  3. the site is switched off. A fresh browser, with no way to anything but this computer, opens the copy
     with "Open my copy", and does everything on the answer sheet once more
What must be true: every page and state shows the right words, every file is there byte for byte, nothing
that changes the account reached the site, no sign-in value is in the copy, and the site was asked for
nothing while the copy was open.

Options: --port N (the site; the server for the extension uses N+1), --keep, --talk, --patience SECONDS
"""
import argparse
import http.client
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from playwright.sync_api import sync_playwright  # noqa: E402

from anysite_check import EXPIRED, check_counters, check_files, find_secrets  # noqa: E402
from sites.server import Ground  # noqa: E402
from sites.walk import Walker  # noqa: E402

EXT = HERE.parent / "extension"
BROWSER = os.environ.get("CEREBRO_BROWSER") or None
USUAL = ["plain", "spa", "embed", "live", "worker", "strict", "token", "traps", "video", "downloads", "odds"]


class Chrome:
    """A browser with the extension in it, and with the extension's own window open in a tab."""

    def __init__(self, playwright, work, rules, log):
        self.profile, self.log = tempfile.mkdtemp(prefix="profile-", dir=work), log
        self.start(playwright, rules)

    def start(self, playwright, rules):
        self.context = playwright.chromium.launch_persistent_context(
            self.profile, executable_path=BROWSER, headless=True, accept_downloads=True,
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}", "--no-proxy-server",
                  "--host-resolver-rules=" + rules])
        self.home = self.context.new_page()

    def connect(self, server):
        self.home.goto(server.address)
        self.home.wait_for_function("() => document.getElementById('say').textContent.includes('is connected')", timeout=20000)
        assert "#" not in self.home.url, "the token stays in the address bar"
        self.popup = self.context.new_page()
        self.popup.goto(f"chrome-extension://{server.extension}/popup.html")
        self.popup.wait_for_selector("#ready:not([hidden])", timeout=15000)

    def background(self, code, arg=None):
        """Run something in the extension's background part."""
        ours = [w for w in self.context.service_workers if w.url.startswith("chrome-extension:")]
        worker = ours[-1] if ours else self.context.wait_for_event("serviceworker", timeout=15000)
        return worker.evaluate(code, arg)

    def state(self):
        return self.popup.evaluate("() => chrome.runtime.sendMessage({what: 'state'})")

    def wait(self, what, seconds=60):
        """Until the extension is busy with this ("" for nothing)."""
        end = time.monotonic() + seconds
        while self.state()["what"] != what:
            if time.monotonic() > end:
                raise RuntimeError(f"the extension never got to {what or 'being done'!r}: {json.dumps(self.state())[:600]}")
            self.popup.wait_for_timeout(200)

    def shown(self, id):  # noqa: A002
        return self.popup.evaluate("i => { const e = document.getElementById(i); return e.hidden ? '' : e.innerText; }", id)

    def close(self):
        self.context.close()


class ThroughExtension(Walker):
    """A person who has the extension take over every tab they open."""

    def __init__(self, chrome, *a, **k):
        super().__init__(chrome.context, *a, **k)
        self.chrome = chrome

    def new_page(self):
        before = set(self.chrome.background("() => chrome.tabs.query({}).then(all => all.map(t => t.id))"))
        page = super().new_page()
        new = set(self.chrome.background("() => chrome.tabs.query({}).then(all => all.map(t => t.id))")) - before
        self.chrome.background("id => cerebro.take(id, '')", new.pop())
        return page


def save(playwright, ground, site, copy, work, port, options, log):
    """Steps 1 and 2. Returns a list of problems."""
    from anysite.serve import Server
    problems, sheet = [], site.sheet
    server = Server(copy, port).start()
    chrome = Chrome(playwright, work, ground.rules, log)
    try:
        chrome.connect(server)
        first = chrome.context.new_page()
        first.goto(sheet["start"])
        chrome.popup.wait_for_function("() => !document.getElementById('save').disabled", timeout=10000)
        chrome.popup.click("#save")
        chrome.wait("saving")
        w = ThroughExtension(chrome, sheet, options.patience, log)
        w.give_up_on = EXPIRED
        w.sign_in()
        for x in w.look():
            if not x.ok and EXPIRED in x.why:
                w.sign_in()
                x = w.one(x.kind, x.name, x.name, next(e for e in sheet["pages"] if e["address"] == x.name))
            if not x.ok:
                state = next((s for s in sheet["states"] if x.name.endswith(" > " + s["id"])), {})
                if not state.get("held_is_fine"):
                    problems.append(f"while saving, {x.kind} {x.name}: {x.why}")
        chrome.popup.click("#finish")
        chrome.wait("", 240)
        chrome.popup.wait_for_selector("#last:not([hidden]), #problem:not([hidden])", timeout=10000)
        if chrome.shown("problem"):
            problems.append("the extension says: " + chrome.shown("problem"))
        log("the extension says: " + chrome.shown("last"))
        if options.talk:
            for x in chrome.state()["copy"]["losses"]:
                log(f"  not saved: {x['address']}: {x['reason']}")
            for x in chrome.state()["copy"]["refused"]:
                log(f"  held back: {x['method']} {x['address']}: {x['reason']}")
    finally:
        chrome.close()
        server.stop()
    return problems


def use(playwright, site, sheet, copy, work, port, options, log, notes):
    """Step 3."""
    from anysite.serve import Server
    problems = []
    server = Server(copy, port).start()
    chrome = Chrome(playwright, work, "MAP * ~NOTFOUND , EXCLUDE 127.0.0.1", log)
    try:
        chrome.connect(server)
        chrome.popup.click("#open")                # a new browser has not been told that private windows are fine
        chrome.popup.wait_for_selector("#private:not([hidden])", timeout=10000)
        chrome.popup.click("#here")
        chrome.wait("open", 40)
        w = ThroughExtension(chrome, sheet, options.patience, log)
        for x in w.look():
            state = next((s for s in sheet["states"] if x.kind == "state" and x.name.endswith(" > " + s["id"])), {})
            if not x.ok and not state.get("held_is_fine"):
                problems.append(f"on the copy, {x.kind} {x.name}: {x.why}")
        seen = chrome.state()["copy"]["open"]
        notes += [f"asked for and not in the copy: {m['method']} {m['address']}" for m in seen["missing"]]
        notes += dict.fromkeys(f"a script failed on the copy: {e}" for e in w.script_errors)
        if not seen["answered"]:
            problems.append("nothing was answered from the copy")
        chrome.popup.click("#close")
        chrome.wait("", 30)
        left = chrome.background("() => chrome.debugger.getTargets().then(all => all.filter(t => t.attached && t.type === 'page' && /test|localhost/.test(t.url)).length)")
        if left:
            problems.append("a tab of the copy stayed open after the copy was closed")
    finally:
        chrome.close()
        server.stop()
    return problems


def check(playwright, ground, name, work, options, log):
    site = ground.site(name)
    sheet, copy, notes = json.loads(json.dumps(site.sheet)), work / name / "copy", []
    copy.parent.mkdir(parents=True)
    site.reset()
    os.environ["CEREBRO_PRIVATE_DIR"] = str(work / name / "private")
    problems = save(playwright, ground, site, copy, work, options.port + 1, options, log)
    time.sleep(0.5)                                # the site may still hear a last word
    problems += check_counters(sheet, dict(site.counts))
    p, n = check_files(sheet, copy, walked=True)
    problems, notes = problems + p, notes + n
    door = sheet["sign_in"]
    problems += find_secrets(copy, set(site.secrets) | ({door["password"]} if door else set()))
    log(f"{len(site.log)} requests reached the site")
    site.reset()                                   # from here on, any request is one too many
    os.environ["CEREBRO_PRIVATE_DIR"] = str(work / name / "private-2")      # as on another computer
    problems += use(playwright, site, sheet, copy, work, options.port + 1, options, log, notes)
    if site.log:
        problems.append(f"the site was asked {len(site.log)} times while the copy was open, first for {site.log[0]['address']}")
    return problems, notes


def check_server(work, port):
    """Who may ask the local server, and what the simple copy lets through."""
    from anysite.serve import Server
    from anysite.store import Store
    os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "server-private")
    with Store(work / "server-copy") as s:
        s.add_page("http://a.test/", "A page", "start", document="http://a.test/")
        s.add_exchange("GET", "http://a.test/", 200, [("content-type", "text/html; charset=utf-8")],
                       '<!doctype html><title>A</title><body onload="x()"><h1>Héllo</h1><script>document.write("SCRIPT RAN")</script>'
                       '<img src="/p.png" srcset="/p.png 1x, /big.png 2x"><a href="/b?x=1&amp;y=2">b</a><a href="/gone">gone</a>'
                       '<a href="javascript:x()">j</a><link rel=stylesheet href="s.css"></body>'.encode(), resource_type="document")
        s.add_page("http://a.test/b?x=1&y=2", "B", "link", document="http://a.test/b?x=1&y=2")
        s.add_exchange("GET", "http://a.test/b?x=1&y=2", 200, [("content-type", "text/html")], b"<p>b", resource_type="document")
        s.add_exchange("GET", "http://a.test/p.png", 200, [("content-type", "image/png")], bytes(range(256)), resource_type="image")
        s.add_exchange("GET", "http://a.test/s.css", 200, [("content-type", "text/css")], b"b{background:url(p.png)}i{background:url(//else.test/q.png)}")
        s.set_storage({"cookies": [], "origins": []})
        s.checkpoint(final=True)
    wrong = []

    def ask(method, path, headers=None, body=None, host=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        c.putrequest(method, path, skip_host=True)
        c.putheader("Host", host or f"127.0.0.1:{port}")
        for k, v in (headers or {}).items():
            c.putheader(k, v)
        if body is not None:
            c.putheader("Content-Length", str(len(body)))
        c.endheaders(body)
        r = c.getresponse()
        out = r.status, dict(r.getheaders()), r.read()
        c.close()
        return out

    def expect(what, got, status, *words):
        text = got[2].decode("utf-8", "replace")
        if got[0] != status or any((w[1:] in text) if w.startswith("!") else (w not in text) for w in words):
            wrong.append(f"{what}: got {got[0]} {text[:300]!r}")

    with Server(work / "server-copy", port) as d:
        good = {"Origin": f"chrome-extension://{d.extension}", "X-Cerebro-Token": d.token, "Content-Type": "application/json"}
        expect("the extension", ask("POST", "/api/hello", good, b"{}"), 200, "server-copy")
        expect("no token", ask("POST", "/api/hello", {**good, "X-Cerebro-Token": ""}, b"{}"), 401, "!server-copy")
        expect("a wrong token", ask("POST", "/api/hello", {**good, "X-Cerebro-Token": d.token[:-1]}, b"{}"), 401, "!server-copy")
        expect("a website", ask("POST", "/api/hello", {**good, "Origin": "http://a.test"}, b"{}"), 403, "!server-copy")
        expect("another extension", ask("POST", "/api/hello", {**good, "Origin": "chrome-extension://" + "a" * 32}, b"{}"), 403)
        expect("nobody in particular", ask("POST", "/api/hello", {k: v for k, v in good.items() if k != "Origin"}, b"{}"), 403)
        expect("a website that calls itself 127.0.0.1", ask("POST", "/api/hello", good, b"{}", host=f"evil.test:{port}"), 403)
        expect("a name for this computer", ask("GET", f"/{d.key}/", host=f"evil.test:{port}"), 403, "!A page")
        expect("a preflight", ask("OPTIONS", "/api/hello", {"Origin": "http://a.test", "Access-Control-Request-Method": "POST"}), 403)
        expect("the list without its key", ask("GET", "/"), 404, "!A page")
        expect("the list with a wrong key", ask("GET", "/x" + d.key + "/"), 404, "!A page")
        expect("an unknown question", ask("POST", "/api/nonsense", good, b"{}"), 404)
        expect("a question at the wrong time", ask("POST", "/api/judge", good, b"{}"), 409)
        home = ask("GET", f"/{d.key}/")
        expect("the list", home, 200, "A page", "Simple copy", "!" + d.token)
        page = ask("GET", f"/{d.key}/page?u=http%3A%2F%2Fa.test%2F")
        expect("the simple copy", page, 200, "Simple copy.", "Héllo", "!SCRIPT RAN", "!onload", "!javascript:", "!href=\"/gone", "!http://a.test/p.png",
               "file?u=http%3A%2F%2Fa.test%2Fp.png", "page?u=http%3A%2F%2Fa.test%2Fb%3Fx%3D1%26y%3D2", "not in the copy", "!big.png")
        if "sandbox" not in page[1].get("Content-Security-Policy", ""):
            wrong.append("the simple copy is not shut in")
        expect("a style sheet of the simple copy", ask("GET", f"/{d.key}/file?u=http%3A%2F%2Fa.test%2Fs.css"), 200, "p.png", "!else.test")
        part = ask("GET", f"/{d.key}/file?u=http%3A%2F%2Fa.test%2Fp.png", {"Range": "bytes=10-19"})
        if part[0] != 206 or part[2] != bytes(range(10, 20)) or part[1].get("Content-Range") != "bytes 10-19/256":
            wrong.append(f"a piece of a file: {part[:2]}")
        whole = ask("GET", f"/{d.key}/file?u=http%3A%2F%2Fa.test%2Fp.png")
        if whole[2] != bytes(range(256)):
            wrong.append("a whole file is not what was saved")
        expect("a file that is not saved", ask("GET", f"/{d.key}/file?u=http%3A%2F%2Fa.test%2Fnone"), 404)
    return wrong


def private_window(playwright, ground, work, options, log):
    """The usual way for a person: the copy in a private window, with the setting switched on first."""
    from anysite.serve import Server
    copy = work / options.private_copy / "copy"
    sheet = ground.site(options.private_copy).sheet
    os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "private-3")
    server = Server(copy, options.port + 1).start()
    chrome = Chrome(playwright, work, "MAP * ~NOTFOUND , EXCLUDE 127.0.0.1", log)
    try:
        chrome.connect(server)
        settings = chrome.context.new_page()
        settings.goto("chrome://extensions")
        settings.evaluate("id => new Promise(done => chrome.developerPrivate.updateExtensionConfiguration({extensionId: id, incognitoAccess: true}, done))",
                          server.extension)
        settings.wait_for_timeout(1000)
        chrome.close()                             # the browser starts the extension again for this; so do we
        chrome.start(playwright, "MAP * ~NOTFOUND , EXCLUDE 127.0.0.1")
        chrome.connect(server)
        for again in ("the first time", "again"):
            chrome.popup.click("#open")
            chrome.wait("open", 40)
            words = sheet["pages"][0]["must_show"]
            text, end = "", time.monotonic() + options.patience
            while not all(w in text for w in words) and time.monotonic() < end:
                time.sleep(0.3)
                text = chrome.background("""async () => { const [id] = cerebro.tabs(); if (!id) return '';
                  const t = await chrome.tabs.get(id); const r = await chrome.debugger.sendCommand({tabId: id}, 'Runtime.evaluate',
                    {expression: 'document.body ? document.body.innerText : ""', returnByValue: true}).catch(() => null);
                  return (t.incognito ? 'private ' : 'ordinary ') + (r && r.result.value || ''); }""")
            if not text.startswith("private ") or not all(w in text for w in words):
                return [f"opened {again} in a private window, the copy shows {text[:200]!r}; the extension says {json.dumps(chrome.state())[:300]}"]
            chrome.popup.click("#close")
            chrome.wait("", 30)
        return []
    finally:
        chrome.close()
        server.stop()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sites", nargs="*", metavar="SITE")
    ap.add_argument("--server-only", action="store_true")
    ap.add_argument("--port", type=int, default=18440)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--talk", action="store_true")
    ap.add_argument("--patience", type=float, default=12)
    options = ap.parse_args()
    log = print if options.talk else lambda s: None
    work, bad = Path(tempfile.mkdtemp(prefix="extension-check-")), 0

    def tell(name, problems, notes=(), seconds=0.0):
        print(f"{'FAIL' if problems else 'PASS'}  {name:16} {seconds:5.0f} s", flush=True)
        for x in problems:
            print("      -", x)
        for x in dict.fromkeys(notes):
            print("        (note)", x)
        return bool(problems)
    try:
        bad += tell("the local server", check_server(work, options.port + 1))
        if not options.server_only:
            names = options.sites or USUAL
            with Ground(options.port) as ground, sync_playwright() as pw:
                for name in names:
                    t0 = time.monotonic()
                    log(f"-- {name}: {ground.site(name).about}")
                    try:
                        problems, notes = check(pw, ground, name, work, options, log)
                    except Exception as e:  # noqa: BLE001 - go on with the next site
                        problems, notes = [f"{type(e).__name__}: {str(e)[:900]}"], []
                    bad += tell(name, problems, notes, time.monotonic() - t0)
                options.private_copy, t0 = names[0], time.monotonic()
                try:
                    problems = private_window(pw, ground, work, options, log)
                except Exception as e:  # noqa: BLE001
                    problems = [f"{type(e).__name__}: {str(e)[:900]}"]
                bad += tell("a private window", problems, (), time.monotonic() - t0)
    finally:
        if options.keep:
            print("The copies:", work)
        else:
            shutil.rmtree(work, ignore_errors=True)
    print("\nAll is well." if not bad else f"\n{bad} failed.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
