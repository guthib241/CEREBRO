"""Saves made-up sites with the CEREBRO browser extension alone, then opens the copies with it. No other program.

  python tests/extension_core_check.py [PART ...]

The parts: any of the sites in tests/sites (default: the ones in USUAL), and
  key        the names of requests are the same in the extension as in Python (tests/key_cases.json)
  store      files are kept once, pieces of them can be read, deleting a copy frees its room, a full disk is told plainly
  one-page   the way of the "save this page" button: one page, saved and finished by itself
  cut-off    the background is stopped in the middle of a saving, and of an open copy; both go on afterwards
  full       the disk gets full in the middle of a saving: it stops with plain words, and can be carried on when there is room
  corners    a worker that pages share, a stream without an end, a file of 70 MB, databases in a frame from another address, a
             cookie that a page brings with it, a request that goes through two redirects, a page open twice at once
  busy       a page that asks for 300 things, with and without saving: how long it takes, and that all 300 are saved

For every site: a person saves it, following its answer sheet. Then the site is switched off, and something else listens at its
address that only counts. The copy is opened in a new tab of the same browser, and everything on the answer sheet is done once more.
What must be true: every page and state shows the right words, every file is there byte for byte, nothing that changes the account
reached the site, no sign-in value is in what was saved, something that was never saved is refused and listed, nothing at all is
sent to the site, and what the real site keeps in the browser is the same after the copy was used as before.

Options: --port N (uses N and N+1), --talk, --patience SECONDS, --keep
"""
import argparse
import base64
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

import extension_key_check  # noqa: E402
from anysite_check import EXPIRED, check_counters, check_files, find_secrets  # noqa: E402
from sites.server import Ground  # noqa: E402
from sites.walk import Walker  # noqa: E402

EXT = HERE.parent / "extension"
BROWSER = os.environ.get("CEREBRO_BROWSER") or None
USUAL = ["plain", "spa", "embed", "token", "live", "worker", "strict", "traps", "video", "downloads", "odds"]
PARTS = ["key", "store", "one-page", "cut-off", "full", "corners", "busy"]


class Chrome:
    """A browser with the extension, and a page of the extension open to talk to it."""

    def __init__(self, playwright, work, port):
        self.profile = tempfile.mkdtemp(prefix="profile-", dir=work)
        self.context = playwright.chromium.launch_persistent_context(
            self.profile, executable_path=BROWSER, headless=True, accept_downloads=True,
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}", "--no-proxy-server",
                  f"--host-resolver-rules=MAP *.test 127.0.0.1:{port}, MAP *.localhost 127.0.0.1:{port}, MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"])
        worker = self.worker()
        self.id = worker.url.split("/")[2]
        self.desk = self.context.new_page()
        self.desk.goto(f"chrome-extension://{self.id}/popup.html")

    def worker(self):
        end = time.monotonic() + 60
        while time.monotonic() < end:
            ours = [w for w in self.context.service_workers if w.url.startswith("chrome-extension:")]
            if ours:
                return ours[-1]
            self.context.pages[0].wait_for_timeout(100)
        raise RuntimeError("the background of the extension did not start")

    def ask(self, what, **more):
        got = self.desk.evaluate("m => chrome.runtime.sendMessage(m)", {"what": "core." + what, **more})
        if got.get("problem") and what != "state":
            raise RuntimeError(f"{what}: {got['problem']}")
        return got

    def run(self, code, arg=None):
        """In a page of the extension; S is the store."""
        return self.desk.evaluate("async a => { const S = await (await import(chrome.runtime.getURL('core/store.js'))).openStore(); return (" + code + ")(S, a); }", arg)

    def wait(self, what, seconds=60):
        end = time.monotonic() + seconds
        while True:
            now = self.ask("state")
            if now["what"] == what:
                return now
            if time.monotonic() > end:
                raise RuntimeError(f"the extension never got to {what or 'being done'!r}: {json.dumps(now)[:500]}")
            self.desk.wait_for_timeout(150)

    def tabs(self):
        return {t["id"]: t["url"] for t in self.desk.evaluate("() => chrome.tabs.query({})")}

    def new_tab(self, address=None):
        """(page, number of the tab)"""
        before = set(self.tabs())
        page = self.context.new_page()
        number = (set(self.tabs()) - before).pop()
        if address:
            page.goto(address)
        return page, number

    def take(self, number):
        self.worker().evaluate("id => cerebroCore.take(id, '').then(() => 0)", number)

    def page_of(self, number, but=None, seconds=15):
        """The Playwright page of a tab that the extension opened (but: another tab with the same address)."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            address = self.tabs().get(number)
            for p in self.context.pages:
                if address and address.startswith("http") and p.url == address and p is not but:
                    return p
            self.desk.wait_for_timeout(100)
        raise RuntimeError("the tab of the copy never showed a page")

    def take_out(self, copy, folder):
        """Everything the extension keeps of this copy, as files, so that the usual judges can look at it."""
        (folder / "bodies").mkdir(parents=True)
        lists = self.run("""async (S, id) => { const c = await S.copy(id), out = {record: await S.info(id)};
          for (const l of ['pages', 'exchanges', 'presses', 'sockets', 'frames', 'refused', 'losses', 'volatile', 'notes', 'secrets']) out[l] = await c.list(l);
          out.uses = (await S.step(['uses'], 'readonly', of => new Promise(y => { of('uses').getAll().onsuccess = e => y(e.target.result); }))).filter(u => u.copy === id);
          return out; }""", copy)
        (folder / "lists.json").write_text(json.dumps(lists, ensure_ascii=False), "utf-8")
        for u in lists["uses"]:
            data = self.run("""async (S, [id, sha]) => { const {toBase64} = await import(chrome.runtime.getURL('core/bytes.js')); return toBase64(await (await S.copy(id)).readBody(sha)); }""", [copy, u["sha"]])
            (folder / "bodies" / u["sha"]).write_bytes(base64.b64decode(data))
        return lists

    def close(self):
        self.context.close()


class Person(Walker):
    """Somebody whose every new tab belongs to the saving, or to the open copy."""

    def __init__(self, chrome, *a, **k):
        super().__init__(chrome.context, *a, **k)
        self.chrome = chrome

    def new_page(self):
        before = set(self.chrome.tabs())
        page = super().new_page()
        self.chrome.take((set(self.chrome.tabs()) - before).pop())
        return page


class Tripwire:
    """Listens where the site was, and writes down whoever still asks it for something."""

    def __init__(self, port):
        self.asked = asked = []

        class H(BaseHTTPRequestHandler):
            def answer(self):
                asked.append(f"{self.command} {self.headers.get('Host')}{self.path}")
                self.send_error(410)
            do_GET = do_POST = do_HEAD = do_PUT = do_OPTIONS = do_DELETE = do_PATCH = answer

            def log_message(self, *a):
                pass
        ThreadingHTTPServer.allow_reuse_address = True
        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()


REAL = "() => JSON.stringify([{...localStorage}, {...sessionStorage}, document.cookie])"


def follow(chrome, w, sheet, where, wrong):
    for x in w.look():
        if not x.ok and EXPIRED in x.why:
            w.sign_in()
            x = w.one(x.kind, x.name, x.name, next(e for e in sheet["pages"] if e["address"] == x.name))
        state = next((s for s in sheet["states"] if x.kind == "state" and x.name.endswith(" > " + s["id"])), {})
        if not x.ok and not state.get("held_is_fine"):
            wrong.append(f"{where}, {x.kind} {x.name}: {x.why}")


def a_site(playwright, name, work, options, log):
    wrong, notes = [], []
    ground = Ground(options.port)
    ground.start()
    site = ground.site(name)
    sheet = json.loads(json.dumps(site.sheet))
    site.reset()
    chrome = Chrome(playwright, work, options.port)
    try:
        # ---- saving
        first, number = chrome.new_tab(sheet["start"])
        copy = chrome.ask("begin", tab=number)["copy"]
        w = Person(chrome, sheet, options.patience, log)
        w.give_up_on = EXPIRED
        w.sign_in()
        follow(chrome, w, sheet, "while saving", wrong)
        real = {}                                  # what the real site keeps in this browser
        first.goto(sheet["start"])
        first.wait_for_timeout(500)
        chrome.ask("finish")
        done = chrome.wait("", 120)
        if done["problem"] or not done["last"]:
            wrong.append(f"the saving did not end well: {done}")
        log(f"  {json.dumps(done['last'])}")
        real = first.evaluate(REAL)
        time.sleep(0.3)
        wrong += check_counters(sheet, dict(site.counts))
        lists = chrome.take_out(copy, work / name)
        p, n = check_files(sheet, work / name, walked=True)
        wrong, notes = wrong + p, notes + n
        door = sheet["sign_in"]
        wrong += find_secrets(work / name, set(site.secrets) | ({door["password"]} if door else set()))
        if lists["secrets"]:
            wrong.append("the list of sign-in values was not thrown away at the end")
        for x in chrome.ask("notSaved", copy=copy)["list"]:
            log(f"  {'held back' if x['held'] else 'not saved'}: {x['method']} {x['address']}: {x['reason']}")
        ground.stop()

        # ---- the copy
        with Tripwire(options.port) as wire:
            shown = chrome.ask("open", copy=copy)["tab"]
            page = chrome.page_of(shown, first)
            w = Person(chrome, sheet, options.patience, log)
            follow(chrome, w, sheet, "on the copy", wrong)
            never = sheet["start"].rstrip("/") + "/never-saved/data.json?x=1"
            got = page.evaluate("a => fetch(a).then(r => 'answered ' + r.status, e => 'refused')", never)
            now = chrome.ask("state")
            if got != "refused":
                wrong.append(f"something that was never saved: {got}")
            if not any(m["address"] == never for m in now["lists"]["missing"]):
                wrong.append("something that was never saved is not on the list")
            notes += [f"asked for and not in the copy: {m['method']} {m['address']}" for m in now["lists"]["missing"] if m["address"] != never]
            notes += dict.fromkeys(f"a script failed on the copy: {e}" for e in w.script_errors)
            log(f"  {json.dumps(now['shown'])}")
            chrome.ask("close")
            chrome.wait("", 30)
            if shown in chrome.tabs():
                wrong.append("the tab of the copy stayed open")
            if first.evaluate(REAL) != real:
                wrong.append(f"the copy changed what the real site keeps in the browser: {real[:200]} became {first.evaluate(REAL)[:200]}")
            names = first.evaluate("async () => indexedDB.databases ? (await indexedDB.databases()).map(d => d.name).filter(n => n.startsWith('cerebro-')) : []")
            if names:
                wrong.append(f"the copy left databases in the browser: {names}")
            if wire.asked:
                wrong.append(f"{len(wire.asked)} requests left for the site while the copy was open, first {wire.asked[0]}")
        # ---- throwing it away
        chrome.ask("delete", copy=copy)
        left = chrome.run("async S => { let n = 0; for await (const f of S.bodies.values()) for await (const x of f.keys()) n++; return [n, (await S.copies()).length]; }")
        if left != [0, 0]:
            wrong.append(f"after deleting the copy there are still {left[0]} files and {left[1]} copies")
    finally:
        chrome.close()
        ground.stop()
    return wrong, notes


def key(playwright, name, work, options, log):
    chrome = Chrome(playwright, work, options.port)
    try:
        data = extension_key_check.load()
        got = chrome.desk.evaluate("async cases => { const K = await import(chrome.runtime.getURL('core/key.js')); return (" + extension_key_check.JS + ")(K, cases); }", data["cases"])
        return extension_key_check.compare(data, {x["name"]: x for x in got}, "the extension"), []
    finally:
        chrome.close()


def store(playwright, name, work, options, log):
    chrome = Chrome(playwright, work, options.port)
    try:
        return chrome.run("""async S => {
          const wrong = [], is = (what, a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) wrong.push(`${what}: ${JSON.stringify(a)} instead of ${JSON.stringify(b)}`); };
          const {sha256, utf8, text} = await import(chrome.runtime.getURL('core/bytes.js')), {StoreFull} = await import(chrome.runtime.getURL('core/store.js'));
          const files = async () => { let n = 0; for await (const f of S.bodies.values()) for await (const x of f.keys()) n++; return n; };
          const a = await S.create({name: 'A', start: 'http://a.test/'}), b = await S.create({name: 'B', start: 'http://b.test/'}), big = new Uint8Array(12 << 20).map((x, i) => i * 7 + (i >> 9));
          const one = {method: 'GET', status: 200, headers: [['content-type', 'image/png']], page: 'http://a.test/', type: 'image'};
          await a.addExchange({...one, address: 'http://a.test/1.png', body: new Uint8Array([1, 2, 3])});
          await a.addExchange({...one, address: 'http://a.test/2.png', body: new Uint8Array([1, 2, 3])});
          await b.addExchange({...one, address: 'http://b.test/1.png', body: new Uint8Array([1, 2, 3])});
          is('the same picture three times', await files(), 1);
          const w = await a.bodyWriter();
          for (let i = 0; i < big.length; i += 1 << 20) await w.add(big.slice(i, i + (1 << 20)));
          const {sha, size} = await w.finish('video/mp4');
          is('the name of a big file', [sha, size], [sha256(big), big.length]);
          is('a piece of a big file', [...await a.readBody(sha, 5_000_000, 5_000_010)], [...big.slice(5_000_000, 5_000_010)]);
          is('the size of a copy', (await a.info()).bytes, big.length + 3);
          const {freed} = await S.remove(a.id);
          is('room given back', freed, big.length); is('files that are left', await files(), 1);
          is('the other copy still has its picture', [...await b.readBody((await b.find({address: 'http://b.test/1.png'})).exchange.body)], [1, 2, 3]);
          // a sign-in value that becomes known later is taken out of what was saved before
          const token = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwiZXhwIjoxNzAwMDAwMDAwfQ.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U', plain = 'Zk93jdkeWQ02mfkPPq81';
          await b.addExchange({...one, type: 'fetch', headers: [['content-type', 'application/json']], address: 'http://b.test/me', body: utf8('{"name": "Lou", "x": "' + plain + '", "y": "yes"}')});
          await b.addExchange({...one, type: 'fetch', headers: [['content-type', 'text/plain'], ['set-cookie', 'session=' + plain + '; HttpOnly']], request_headers: {authorization: 'Bearer ' + token, cookie: 'lang=en; ok=yes'}, address: 'http://b.test/it?access_token=' + plain, body: utf8('yes, en')});
          is('nothing left over', await b.clean({final: true}), []);
          let all = JSON.stringify([await b.exchanges(), await b.list('secrets'), await S.info(b.id)]);
          for (const x of await b.exchanges()) all += text(await b.readBody(x.body));
          is('sign-in values', [all.includes(plain), all.includes(token)], [false, false]);
          is('ordinary short words stay', [all.includes('yes, en'), all.includes('"y": "yes"')], [true, true]);
          is('still found by its address', (await b.find({address: 'http://b.test/it?access_token=other', })).rung, 'exact');
          // the disk is full
          const full = FileSystemWritableFileStream.prototype.write;
          FileSystemWritableFileStream.prototype.write = async () => { throw new DOMException('x', 'QuotaExceededError'); };
          let said = '';
          try { await b.addBody(new Uint8Array([9, 9])); } catch (e) { said = e instanceof StoreFull ? e.message : 'something else: ' + e; }
          FileSystemWritableFileStream.prototype.write = full;
          is('a full disk is told plainly', said.startsWith('There is no room left on this computer'), true);
          await b.addBody(new Uint8Array([9, 9]));
          await S.remove(b.id);
          await S.tidy();
          is('files at the end', await files(), 0);
          return wrong; }"""), []
    finally:
        chrome.close()


def one_page(playwright, name, work, options, log):
    wrong = []
    ground = Ground(options.port)
    ground.start()
    chrome = Chrome(playwright, work, options.port)
    try:
        first, number = chrome.new_tab("http://embed.test/lesson")
        chrome.ask("savePage", tab=number)
        end = chrome.wait("", 90)
        if not end["last"] or end["last"].get("done") != "saved":
            return [f"the page was not saved: {end}"], []
        ground.stop()
        with Tripwire(options.port) as wire:
            page = chrome.page_of(chrome.ask("open", copy=end["last"]["copy"])["tab"], first)
            page.wait_for_function("() => document.getElementById('note').textContent.includes('showing card 1')", timeout=options.patience * 1000)
            chrome.ask("close")
            if wire.asked:
                wrong.append(f"asked the site: {wire.asked[:3]}")
    finally:
        chrome.close()
        ground.stop()
    return wrong, []


def stop_background(chrome):
    """What the browser does to a background it finds idle, or what a crash does."""
    chrome.worker().evaluate("() => { self.before = 1; }")
    page = chrome.context.new_page()
    page.goto("chrome://serviceworker-internals/")
    page.wait_for_function("id => [...document.querySelectorAll('.serviceworker-registration')].some(r => r.textContent.includes(id) && r.querySelector('[data-command=stop]'))", arg=chrome.id, timeout=10000)
    page.evaluate("id => [...document.querySelectorAll('.serviceworker-registration')].find(r => r.textContent.includes(id)).querySelector('[data-command=stop]').click()", chrome.id)
    gone, end = False, time.monotonic() + 15
    while not gone and time.monotonic() < end:     # it comes back by itself when something needs it
        page.wait_for_timeout(300)
        try:
            gone = chrome.worker().evaluate("() => !self.before")
        except Error:
            pass
    page.close()
    return gone


def cut_off(playwright, name, work, options, log):
    wrong = []
    ground = Ground(options.port)
    ground.start()
    chrome = Chrome(playwright, work, options.port)
    try:
        page, number = chrome.new_tab("http://spa.test/")
        first = page
        copy = chrome.ask("begin", tab=number)["copy"]
        page.wait_for_function("() => document.body && document.body.innerText.includes('Poetry')")
        if not stop_background(chrome):
            return ["the background could not be stopped for this test"], []
        now = chrome.wait("saving", 30)            # asking wakes it up; it finds out by itself what it was doing
        if now["copy"]["id"] != copy or not now.get("carried_on"):
            wrong.append(f"the saving did not go on by itself: {now}")
        chrome.desk.wait_for_timeout(1500)
        page = chrome.page_of(number)
        page.wait_for_function("() => document.body && document.body.innerText.includes('Poetry')")
        page.click("text=People")
        page.wait_for_function("() => document.body.innerText.includes('Ada')")
        chrome.ask("finish")
        end = chrome.wait("", 60)
        if (end["last"] or {}).get("done") != "saved":
            wrong.append(f"it could not be finished: {end}")
        ground.stop()
        with Tripwire(options.port) as wire:
            chrome.ask("open", copy=copy)
            chrome.page_of(chrome.ask("state")["tabs"][0], first).wait_for_function("() => document.body && document.body.innerText.includes('Poetry')")
            if not stop_background(chrome):
                return wrong + ["the background could not be stopped with the copy open"], []
            now = chrome.wait("open", 30)
            chrome.desk.wait_for_timeout(500)
            page = chrome.page_of(chrome.ask("state")["tabs"][0], first)
            page.wait_for_function("() => document.body && document.body.innerText.includes('Poetry')", timeout=options.patience * 1000)
            page.click("text=People")
            page.wait_for_function("() => document.body.innerText.includes('Ada')", timeout=options.patience * 1000)
            chrome.ask("close")
            if wire.asked:
                wrong.append(f"the site was asked when the background was stopped: {wire.asked[:3]}")
    finally:
        chrome.close()
        ground.stop()
    return wrong, []


def full(playwright, name, work, options, log):
    wrong = []
    ground = Ground(options.port)
    ground.start()
    chrome = Chrome(playwright, work, options.port)
    try:
        page, number = chrome.new_tab("http://plain.test/login")
        chrome.worker().evaluate("""() => { self.write = FileSystemWritableFileStream.prototype.write;
          FileSystemWritableFileStream.prototype.write = async () => { throw new DOMException('x', 'QuotaExceededError'); }; }""")
        copy = chrome.ask("begin", tab=number)["copy"]
        now = chrome.wait("", 40)
        if not now["problem"].startswith("There is no room left on this computer"):
            wrong.append(f"a full disk was not told: {now}")
        kept = [c for c in chrome.ask("copies")["copies"] if c["id"] == copy]
        if not kept or kept[0]["state"] != "paused":
            wrong.append(f"the copy is not waiting to be carried on: {kept}")
        chrome.worker().evaluate("() => { FileSystemWritableFileStream.prototype.write = self.write; }")
        chrome.ask("begin", tab=number, copy=copy)
        page.wait_for_timeout(1500)
        chrome.ask("finish")
        end = chrome.wait("", 40)
        got = chrome.run("async (S, id) => (await (await S.copy(id)).exchanges()).filter(x => x.type === 'document' && x.size).length", copy)
        if (end["last"] or {}).get("done") != "saved" or not got:
            wrong.append(f"it did not go on afterwards: {end}, {got} pages")
    finally:
        chrome.close()
        ground.stop()
    return wrong, []


CORNERS = {
    "/": """<!doctype html><title>Corners</title><p id=shared></p><p id=live></p><p id=cookie></p><p id=hops></p><p id=size></p><p id=time></p>
<iframe src="http://other.test/frame" id=f></iframe><a id=big href="/big.bin">big</a><script>
const put = (id, t) => { document.getElementById(id).textContent = t; };
put('cookie', 'cookie: ' + document.cookie);
const w = new SharedWorker('/shared.js', 'one'); w.port.onmessage = e => put('shared', 'shared: ' + e.data); w.port.postMessage('hello');
fetch('/hop1').then(r => r.text().then(t => put('hops', t + ' at ' + new URL(r.url).pathname)));
fetch('/endless').then(async r => { const d = new TextDecoder(), x = r.body.getReader(); let s = '';
  for (;;) { const {done, value} = await x.read(); if (done) break; s += d.decode(value); put('live', s); } });
</script>""",
    "/shared.js": """let n = 0; onconnect = e => { const p = e.ports[0]; p.onmessage = async m => { p.postMessage(m.data + ' ' + ++n + ' ' + await (await fetch('/for-worker.txt')).text()); }; };""",
    "/for-worker.txt": "words for the worker", "/hop3": "landed",
    "/frame": """<!doctype html><title>Frame</title><p id=db>frame</p><script>
const r = indexedDB.open('shelf', 1); r.onupgradeneeded = () => r.result.createObjectStore('s');
r.onsuccess = () => { const s = r.result.transaction('s', 'readwrite').objectStore('s'), g = s.get('k');
  g.onsuccess = () => { if (!g.result) s.put({made: new Date(5), n: Math.floor(performance.timeOrigin)}, 'k'); document.getElementById('db').textContent = 'shelf: ' + (g.result ? 'kept ' + g.result.made.getTime() : 'empty'); }; };
</script>"""}


def corners(playwright, name, work, options, log):
    """See the list at the top."""
    asked, big, loads = [], bytes(range(251)) * (70_000_000 // 251), [0]

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path
            asked.append(path)
            if path in ("/hop1", "/hop2"):
                self.send_response(302)
                self.send_header("Location", "/hop2" if path == "/hop1" else "/hop3")
                return self.end_headers()
            if path == "/endless":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    for i in range(600):
                        self.wfile.write(f"tick {i}. ".encode())
                        self.wfile.flush()
                        time.sleep(0.2)
                except OSError:
                    return
            data = big if path == "/big.bin" else CORNERS.get(path, "").encode()
            self.send_response(200 if data else 404)
            self.send_header("Content-Type", "application/octet-stream" if data is big else "text/javascript" if path.endswith(".js") else "text/html" if data.startswith(b"<") else "text/plain")
            self.send_header("Content-Length", str(len(data)))
            if path == "/":
                loads[0] += 1
                self.send_header("Set-Cookie", f"load=number{loads[0]}; Path=/")
            self.end_headers()
            try:
                self.wfile.write(data)
            except OSError:
                pass

        def log_message(self, *a):
            pass
    wrong = []
    server = ThreadingHTTPServer(("127.0.0.1", options.port), H)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    chrome = Chrome(playwright, work, options.port)

    def look(page, where, *words):
        end = time.monotonic() + options.patience
        while True:
            text = " | ".join(f.evaluate("() => document.body ? document.body.innerText : ''") for f in page.frames)
            missing = [w for w in words if w not in text]
            if not missing:
                return
            if time.monotonic() > end:
                return wrong.append(f"{where}: missing {missing} in {' '.join(text.split())[:400]!r}")
            page.wait_for_timeout(100)
    try:
        first, number = chrome.new_tab()
        chrome.desk.evaluate("id => chrome.tabs.update(id, {url: 'http://corners.test/'})", number)
        first.wait_for_url("http://corners.test/")
        copy = chrome.ask("begin", tab=number)["copy"]
        first.wait_for_timeout(1500)
        look(first, "while saving", "shared: hello 1 words for the worker", "tick 3.", "landed at /hop3", "shelf: kept 5")
        download, tab = chrome.new_tab()
        chrome.take(tab)
        try:
            download.goto("http://corners.test/big.bin")
        except Error:
            pass                                   # it is a download, not a page
        first.wait_for_timeout(500)
        chrome.ask("finish")
        end = chrome.wait("", 90)
        if (end["last"] or {}).get("done") != "saved":
            return wrong + [f"not finished: {end}"], []
        for x in chrome.ask("notSaved", copy=copy)["list"]:
            log(json.dumps(x))
        have = chrome.run("async (S, id) => (await (await S.copy(id)).exchanges()).map(x => [x.address, x.status, x.body_state, x.size])", copy)
        if not any(a.endswith("/big.bin") and size == len(big) for a, _, _, size in have):
            wrong.append(f"the big file is not in the copy: {[h for h in have if 'big' in h[0]]}")
        server.shutdown()
        server.server_close()
        number_then = f"cookie: load=number{loads[0]}"
        with Tripwire(options.port) as wire:
            page = chrome.page_of(chrome.ask("open", copy=copy)["tab"], first)
            look(page, "on the copy", "shared: hello 1 words for the worker", "tick 3.", "landed at /hop3", "shelf: kept 5", number_then)
            second, tab = chrome.new_tab()
            chrome.take(tab)
            second.goto("http://corners.test/")
            look(second, "a second tab of the copy", "shared: hello", "shelf: kept 5", number_then)
            second.goto("http://corners.test/big.bin")
            with second.expect_download(timeout=60000) as d:
                second.click("#a")
            if Path(d.value.path()).read_bytes() != big or d.value.suggested_filename != "big.bin":
                wrong.append("the big file did not come out of the copy as it went in")
            chrome.ask("close")
            chrome.wait("", 30)
            left = chrome.run("S => S.setting('left behind', {})")
            if left:
                wrong.append(f"databases of the copy were not taken away: {left}")
            if wire.asked:
                wrong.append(f"the site was asked: {wire.asked[:3]}")
    finally:
        chrome.close()
        server.server_close()
    return wrong, []


def busy(playwright, name, work, options, log):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            if self.path == "/":
                kind, data = "text/html", ("<!doctype html><title>Busy</title><p id=n></p>" + "".join(f"<img src=/p/{i}.svg width=9 height=9>" for i in range(200)) +
                                           "<script>Promise.all([...Array(100)].map((_, i) => fetch('/d/' + i + '.json').then(r => r.json()))).then(a => { n.textContent = 'all ' + a.length; })</script>").encode()
            elif self.path.startswith("/p/"):
                kind, data = "image/svg+xml", f"<svg xmlns='http://www.w3.org/2000/svg' width='9' height='9'><!--{self.path * 1500}--></svg>".encode()
            else:
                kind, data = "application/json", json.dumps({"n": self.path, "words": "many words " * 800}).encode()
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", options.port), H)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    chrome = Chrome(playwright, work, options.port)

    def once(page):
        page.goto("http://busy.test/", wait_until="load")
        page.wait_for_function("() => document.getElementById('n').textContent === 'all 100'")
        return page.evaluate("() => performance.getEntriesByType('resource').reduce((n, r) => Math.max(n, r.responseEnd), 0)")
    try:
        page, number = chrome.new_tab()
        once(page)
        plain = sorted(once(page) for _ in range(5))[2]
        copy = chrome.ask("begin", tab=number)["copy"]
        page.wait_for_timeout(1000)
        saving = sorted(once(page) for _ in range(5))[2]
        chrome.ask("finish")
        chrome.wait("", 120)
        n = chrome.run("async (S, id) => new Set((await (await S.copy(id)).exchanges({limit: 1e6})).filter(x => x.body_state === 'complete').map(x => x.address)).size", copy)
        said = f"300 requests: {plain:.0f} ms without saving, {saving:.0f} ms while saving (the middle one of five each)"
        return ([] if n >= 301 else [f"only {n} of 301 answers were saved"]), [said]
    finally:
        chrome.close()
        server.shutdown()
        server.server_close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("parts", nargs="*", metavar="PART")
    ap.add_argument("--port", type=int, default=18460)
    ap.add_argument("--talk", action="store_true")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--patience", type=float, default=12)
    options = ap.parse_args()
    log = (lambda s: print("     ", s, flush=True)) if options.talk else (lambda s: None)
    does = {"key": key, "store": store, "one-page": one_page, "cut-off": cut_off, "full": full, "corners": corners, "busy": busy}
    work, bad = Path(tempfile.mkdtemp(prefix="core-check-")), 0
    try:
        for part in options.parts or PARTS + USUAL:
            began = time.monotonic()
            try:
                with sync_playwright() as p:
                    wrong, notes = does.get(part, a_site)(p, part, work, options, log)
            except Exception as e:
                wrong, notes = [f"the check itself stopped: {type(e).__name__}: {str(e)[:500]}"], []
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
