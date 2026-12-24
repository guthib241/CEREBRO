"""The small server on this computer that the CEREBRO browser extension talks to. It also shows a plain
list of the saved pages to a browser that has no extension.

    python cerebro_any.py serve DIR [--port N] [--no-browser]

    server = Server(folder, port=0)      open the copy in this folder (or start one) and listen
    server.start()                       in the background; server.serve_forever() does it here
    server.address                       open this in the browser: it lists the pages, and connects the
                                         extension by itself
    server.token                         what the extension must send with everything it asks
    server.store                         the Store that is being filled or read
    server.saving                        True while the extension is saving a site
    server.stop()                        writes everything down first

    extension_id()                       the extension's own number in every browser (from its key)
    simple_page(store, address, link)    a saved page as a simple picture of itself, without scripts

WHO MAY ASK
  Nobody outside this computer: it listens on 127.0.0.1 only, and the Host line must say so (a website
  can point its own name at 127.0.0.1, but then the Host line gives it away).
  /api/...   only the extension. It sends the token in the line X-Cerebro-Token, and the browser itself
             adds who is asking (Origin), which must be the extension. The token is made up anew at every
             start and handed over in the #part of the address, which browsers never send anywhere. Pages
             of the copy never see it: the extension's requests are not theirs.
  /KEY/...   the plain list. KEY is made up at every start too, so other programs can't guess it. Pages
             shown from here run no scripts and can load nothing from anywhere else.

WHAT THE EXTENSION ASKS (every question is a POST to /api/NAME)
  A question is JSON, or, when bytes go with it: 4 bytes with the length of the JSON, the JSON, the bytes.
  Answers are JSON; match answers in the second form.
    hello          what is in this copy                    state     the same, with the running numbers
    pages          the saved pages
    match          a request -> its recorded status, headers and body, or "saved": false
    record         a request the site answered -> kept     (and, around it: record-begin, judge, news, piece,
                   judge-socket, socket, stream, page, storage, second-look, record-end)
    open-begin     get ready to answer a tab               (then: match, talk for sockets, open-end)
"""
import base64
import contextlib
import hashlib
import hmac
import itertools
import json
import re
import secrets
import struct
import sys
import threading
import time
import webbrowser
from html import escape, unescape
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urldefrag, urljoin, urlsplit

from .gate import INIT_JS, Gate
from .recorder import _ENVIRONMENT_JS, NO_LAST_MESSAGES_JS, Asked, Recorder, part_answer
from .replay_core import _CLOCK_JS, _FILL_JS, _WORKER_SOCKETS_JS, Miss, Replay, _cookies, _js, entry_document
from .store import Store, page_name
from .wire import SAY_JS, header, one_line_headers

EXTENSION = Path(__file__).resolve().parent.parent / "extension"
FIRST_PORT = 47600                     # tried first, so the address is the same on most days
BIGGEST = 64 << 20                     # the most a page of the copy is handed in one answer
MOST_IN = 256 << 20                    # the most the extension may send in one question
MOST_SECOND_LOOKS = 10
FILL_PATH = "/__cerebro_blank"         # an address the extension answers itself, with an empty page


def extension_id():
    """Browsers work the number out from the key in the manifest: 32 letters a to p."""
    key = json.loads((EXTENSION / "manifest.json").read_text("utf-8"))["key"]
    return "".join(chr(97 + int(c, 16)) for c in hashlib.sha256(base64.b64decode(key)).hexdigest()[:32])


# ------------------------------------------------------------------ what runs inside the pages

# While saving: every message a page or worker wants to send over a live connection first asks whether it
# may, and everything said on it is written down.
RECORD_SOCKETS_JS = r"""(() => {
  const N = self.WebSocket; if (!N || self.__cbTap) return;
  const all = {}; Object.defineProperty(self, '__cbTap', {value: all}); let n = 0; const t0 = Date.now(); %SAY%
  const text = b => { let s = ''; for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode.apply(0, b.subarray(i, i + 8192)); return btoa(s); };
  const tell = (more, d) => {
    if (typeof d === 'string') return say({...more, text: d});
    if (d && d.arrayBuffer) return d.arrayBuffer().then(x => tell(more, x));
    say({...more, b64: text(ArrayBuffer.isView(d) ? new Uint8Array(d.buffer, d.byteOffset, d.byteLength) : new Uint8Array(d))});
  };
  self.WebSocket = class WebSocket extends N {
    #id = ++n; #seq = 0; #line = []; #bye = null;
    constructor(u, p) {
      super(u, p === undefined ? [] : p); all[this.#id] = this;
      say({id: this.#id, what: 'open', url: this.url});
      this.addEventListener('message', e => tell({id: this.#id, what: 'in', ms: Date.now() - t0}, e.data));
      this.addEventListener('close', () => { say({id: this.#id, what: 'close'}); delete all[this.#id]; });
    }
    send(d) {
      if (this.readyState !== 1) return super.send(d);
      const seq = ++this.#seq; this.#line.push({seq, d}); tell({id: this.#id, what: 'out', seq, ms: Date.now() - t0}, d);
    }
    close(...a) { if (this.#line.length && this.readyState === 1) this.#bye = a; else super.close(...a); }
    __cbGo(seq, ok) {
      const x = this.#line.find(x => x.seq === seq); if (x) x.ok = ok;
      while (this.#line.length && 'ok' in this.#line[0]) { const y = this.#line.shift(); if (y.ok && this.readyState === 1) super.send(y.d); }
      if (!this.#line.length && this.#bye) super.close(...this.#bye);
    }
  };
})();""".replace("%SAY%", SAY_JS)

# Runs apart from the page's own scripts: says only THAT a password is being typed, never what it is.
PASSWORD_JS = r"""(() => { if (self.__cbPw) return; self.__cbPw = 1;
  const look = e => { const f = e.composedPath ? e.composedPath()[0] : e.target;
    if (f && f.type === 'password' && f.value) { try { __cbPassword('typed'); } catch (x) {} } };
  for (const t of ['input', 'change', 'focusout']) addEventListener(t, look, true); })();"""

# On the copy: the site's own background worker never runs, but sites wait for it, so they are told that it does.
NO_SERVICE_WORKER_JS = r"""(() => { try { if (!navigator.serviceWorker || self.__cbSW) return; Object.defineProperty(self, '__cbSW', {value: 1});
  const E = () => new EventTarget(), was = %s;
  const worker = Object.assign(E(), {state: 'activated', scriptURL: '', postMessage() {}, onstatechange: null});
  const reg = Object.assign(E(), {active: worker, installing: null, waiting: null, scope: location.origin + '/', updateViaCache: 'imports',
    update: async () => reg, unregister: async () => true, getNotifications: async () => [], showNotification: async () => {}});
  const C = ServiceWorkerContainer.prototype, put = (k, v) => Object.defineProperty(C, k, {configurable: true, ...v});
  put('register', {value: async u => { try { worker.scriptURL = new URL(u, document.baseURI).href; } catch (e) {} return reg; }});
  put('ready', {get: () => Promise.resolve(reg)}); put('controller', {get: () => was ? worker : null});
  put('getRegistration', {value: async () => was ? reg : undefined}); put('getRegistrations', {value: async () => was ? [reg] : []});
  put('startMessages', {value() {}}); } catch (e) {} })();"""

# Everything a site keeps in the browser under its own address, in the form store.set_storage() takes.
READ_STORAGE_JS = r"""(async () => {
  const kinds = {i8: 'Int8Array', ui8: 'Uint8Array', ui8c: 'Uint8ClampedArray', i16: 'Int16Array', ui16: 'Uint16Array', i32: 'Int32Array',
    ui32: 'Uint32Array', f32: 'Float32Array', f64: 'Float64Array', bi64: 'BigInt64Array', bui64: 'BigUint64Array'};
  const b64 = b => { let s = ''; for (const c of b) s += String.fromCharCode(c); return btoa(s); };
  const ask = r => new Promise((y, n) => { r.onsuccess = () => y(r.result); r.onerror = () => n(r.error); });
  const plain = v => v === null || ['string', 'boolean'].includes(typeof v) || (typeof v === 'number' && isFinite(v) && !Object.is(v, -0))
    || (Array.isArray(v) ? v.every(plain) : typeof v === 'object' && Object.getPrototypeOf(v) === Object.prototype && Object.values(v).every(plain));
  let left = [];
  const pack = (v, c) => {
    if (v === undefined) return {v: 'undefined'}; if (v === null) return {v: 'null'};
    if (typeof v === 'number' && (!isFinite(v) || Object.is(v, -0))) return {v: Object.is(v, -0) ? '-0' : String(v)};
    if (['string', 'number', 'boolean'].includes(typeof v)) return v;
    if (typeof v === 'bigint') return {bi: String(v)};
    if (v instanceof Date) return {d: v.toJSON()}; if (v instanceof RegExp) return {r: {p: v.source, f: v.flags}};
    if (v instanceof ArrayBuffer) return {ab: {b: b64(new Uint8Array(v))}};
    for (const k in kinds) if (v instanceof self[kinds[k]]) return {ta: {b: b64(new Uint8Array(v.buffer, v.byteOffset, v.byteLength)), k}};
    if (c.seen.has(v)) return {ref: c.seen.get(v)};
    const id = ++c.n; c.seen.set(v, id);
    if (Array.isArray(v)) return {a: v.map(x => pack(x, c)), id};
    if (Object.getPrototypeOf(v) !== Object.prototype) c.odd = true;
    return {o: Object.keys(v).map(k => ({k, v: pack(v[k], c)})), id};
  };
  const out = {origin: location.origin, localStorage: [], indexedDB: [], left};
  try { out.localStorage = Object.keys(localStorage).map(name => ({name, value: localStorage.getItem(name)})); } catch (e) {}
  try { for (const {name, version} of await indexedDB.databases()) {
    const db = await ask(indexedDB.open(name));
    try {
      const stores = [];
      for (const s of db.objectStoreNames) {
        const st = db.transaction(s).objectStore(s), keys = await ask(st.getAllKeys()), values = await ask(st.getAll());
        const records = [];
        keys.forEach((key, i) => { const r = {}, c = {seen: new Map(), n: 0};
          if (st.keyPath === null) { if (plain(key)) r.key = key; else r.keyEncoded = pack(key, c); }
          if (plain(values[i])) r.value = values[i]; else r.valueEncoded = pack(values[i], c);
          if (c.odd) left.push(name + ' / ' + s); else records.push(r); });
        const path = p => typeof p === 'string' ? {keyPath: p} : Array.isArray(p) ? {keyPathArray: p} : {};
        const t = db.transaction(s).objectStore(s);
        stores.push({name: s, records, autoIncrement: st.autoIncrement, ...path(st.keyPath),
          indexes: [...t.indexNames].map(i => { const x = t.index(i); return {name: x.name, multiEntry: x.multiEntry, unique: x.unique, ...path(x.keyPath)}; })});
      }
      out.indexedDB.push({name, version, stores});
    } finally { db.close(); }
  } } catch (e) { left.push(String(e)); }
  out.left = [...new Set(left)];
  return JSON.stringify(out);
})()"""

# Puts one origin's databases back, on an empty page of that origin, before the copy is shown.
# own: what is there already came from the copy and may go. Otherwise it is the person's real one: then
# this answers "in use" and changes nothing.
FILL_STORAGE_JS = r"""(async (have, own) => {
  const kinds = {i8: Int8Array, ui8: Uint8Array, ui8c: Uint8ClampedArray, i16: Int16Array, ui16: Uint16Array, i32: Int32Array, ui32: Uint32Array,
    f32: Float32Array, f64: Float64Array, bi64: BigInt64Array, bui64: BigUint64Array};
  const ask = r => new Promise((y, n) => { r.onsuccess = () => y(r.result); r.onerror = () => n(r.error); });
  const bytes = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
  const open = (v, refs) => {
    if (v === undefined || v === null || typeof v !== 'object') return v;
    if ('ref' in v) return refs[v.ref];
    if ('v' in v) return {undefined: undefined, null: null, NaN, Infinity, '-Infinity': -Infinity, '-0': -0}[v.v];
    if ('d' in v) return new Date(v.d); if ('bi' in v) return BigInt(v.bi); if ('u' in v) return new URL(v.u); if ('r' in v) return new RegExp(v.r.p, v.r.f);
    if ('ta' in v) return new kinds[v.ta.k](bytes(v.ta.b).buffer); if ('ab' in v) return bytes(v.ab.b).buffer;
    if ('a' in v) { const a = refs[v.id] = []; for (const x of v.a) a.push(open(x, refs)); return a; }
    if ('o' in v) { const o = refs[v.id] = {}; for (const {k, v: x} of v.o) if (k !== '__proto__') o[k] = open(x, refs); return o; }
    return v;
  };
  const dbs = await indexedDB.databases().catch(() => []);
  if (own) { localStorage.clear(); sessionStorage.clear(); for (const d of dbs) await ask(indexedDB.deleteDatabase(d.name)).catch(() => 0); }
  else if (localStorage.length || dbs.length) return 'in use';
  for (const {name, value} of have.localStorage || []) localStorage.setItem(name, value);
  for (const d of have.indexedDB || []) {
    const r = indexedDB.open(d.name, d.version);
    r.onupgradeneeded = () => { for (const s of d.stores) {
      const st = r.result.createObjectStore(s.name, {autoIncrement: s.autoIncrement, keyPath: s.keyPathArray ?? s.keyPath ?? null});
      for (const i of s.indexes) st.createIndex(i.name, i.keyPathArray ?? i.keyPath, {unique: i.unique, multiEntry: i.multiEntry}); } };
    const db = await ask(r);
    for (const s of d.stores) if (s.records.length) { const st = db.transaction(s.name, 'readwrite').objectStore(s.name);
      for (const x of s.records) await ask(st.add('value' in x ? x.value : open(x.valueEncoded, {}), 'key' in x ? x.key : open(x.keyEncoded, {}))); }
    db.close();
  }
  return 'filled';
})"""

_TYPES = {"preflight": "preflight", "signedexchange": "other", "cspviolationreport": "cspreport", "fedcm": "other", "": "other"}


def _kind(browser_name):
    """The browser's own name for a kind of request -> the one the rest of the engine uses."""
    low = (browser_name or "").lower()
    return _TYPES.get(low, low)


def _bytes(value):
    return base64.b64decode(value) if value else b""


# ------------------------------------------------------------------ saving

class _Tab:
    """A tab the extension is saving, as the safety gate wants to see one."""

    def __init__(self, number):
        self.number, self.url, self.frames, self.visit, self.document = number, "", {}, 0, ""
        self.main = _Frame(self, None)
        self.main_frame = self.main
        self.pressed = False                       # has the person pressed anything since the page was opened?

    def wait_for_timeout(self, ms):
        """Nothing to wait for: the extension sends its news about presses before it asks."""


class _Frame:
    def __init__(self, page, parent):
        self.page, self.parent_frame, self.url = page, parent, ""


class Tape:
    """One site being saved from the person's own browser. The browser fetches (it is signed in); this
    side decides what may be sent, and keeps what came back."""

    def __init__(self, store):
        self.store, self.lock = store, threading.RLock()
        self.gate = Gate(None, mode="show", counted="free")
        self.tabs, self.asked, self.files, self.sockets, self.streams = {}, {}, {}, {}, {}
        self.visit = int(store.one("SELECT max(visit) FROM exchanges") or 0)
        self.opened = {}                           # number of a visit -> the page it opened
        self.loads, self.compared = {}, set()      # page -> {visit: what it asked for by itself}; pages seen twice
        self.saved, self.held, self.last_saved = 0, 0, ""
        self.saved_at = time.monotonic()
        self.origins, self.session = {}, {}

    def begin(self, _p):
        return {"page_script": INIT_JS + RECORD_SOCKETS_JS, "worker_script": RECORD_SOCKETS_JS, "password_script": PASSWORD_JS,
                "environment_script": f"({_ENVIRONMENT_JS})()", "storage_script": READ_STORAGE_JS, "blank": FILL_PATH}

    def tab(self, number):
        with self.lock:
            if number not in self.tabs:
                self.tabs[number] = _Tab(number)
            return self.tabs[number]

    def _frame(self, tab, frame, parent=None):
        """The frame with the browser's number for it; "main" is the tab itself."""
        if not frame or frame == "main":
            return tab.main
        if frame not in tab.frames:
            tab.frames[frame] = _Frame(tab, self._frame(tab, parent))
        return tab.frames[frame]

    # -- news: what happened in a tab, in order
    def news(self, p):
        with self.lock:
            tab = self.tab(p["tab"])
            for n in p["news"]:
                what = n["what"]
                if what == "pressed":
                    tab.pressed = True
                    self.gate._on_pressed({"page": tab}, n.get("label") or "")
                elif what == "arrived":
                    f = self._frame(tab, n.get("frame"), n.get("parent"))
                    f.url = n["url"]
                    if f is tab.main:
                        self._arrived(tab, n["url"], n.get("shown", True))
                    self.gate._on_navigated(f)
                elif what == "moved":              # the site's own script changed the address
                    self._moved(tab, n["url"])
                elif what == "over":
                    a = self.asked.pop(n["id"], None)
                    if a:
                        self._over(a)
                elif what == "gone":
                    self.gate._forget(tab)
                    self.tabs.pop(p["tab"], None)
        return {}

    def _arrived(self, tab, url, shown):
        tab.url = tab.document = url
        tab.pressed = False
        if shown and url.startswith("http"):
            self.store.add_page(url, "", "person" if self.store.one("SELECT count(*) FROM pages") else "start", document=url)

    def _moved(self, tab, url):
        if url.startswith("http") and page_name(url) != page_name(tab.url):
            self.store.add_page(url, "", "in-app", came_from=tab.document, document=tab.document)
        tab.url = url

    def page(self, p):
        """The title of a page, once it is there, and the browser's own settings."""
        if p.get("url", "").startswith("http"):
            self.store.add_page(p["url"], (p.get("title") or "")[:300])
        env = p.get("environment")
        if env:
            if "capture_time" in self.store.environment():
                env.pop("capture_time", None)      # carrying on with an earlier copy: one clock for all of it
            self.store.set_environment({k: v for k, v in env.items() if v is not None})
        return {}

    # -- requests
    def judge(self, p, body):
        """May this request be sent? The person's own browser waits for the answer."""
        with self.lock:
            tab = self.tab(p["tab"])
            kind = _kind(p.get("type"))
            nav, worker = bool(p.get("nav")), bool(p.get("worker"))
            frame = None if worker else self._frame(tab, p.get("frame"), p.get("parent"))
            main = nav and frame is tab.main
            if main and not p.get("from"):
                self.visit += 1
                tab.visit = self.visit
            if main:                               # a page that sends you on is named after where you end up
                self.opened[tab.visit] = page_name(p["url"])
            headers = {k.lower(): v for k, v in (p.get("headers") or {}).items()}
            asked = Asked(p["method"], p["url"], headers, body or None, kind, p["url"] if main else p.get("page") or tab.url,
                          None, nav, worker, p.get("from") or "", None if worker else SimpleNamespace(frame=frame))
            asked.visit, asked.failure, asked.tab, asked.main = tab.visit, None, tab, main
            asked.first = main or not tab.pressed
            asked.signing = bool(p.get("signing"))
            if p.get("from"):
                asked.redirected_from = SimpleNamespace(url=p["from"])
            if kind not in ("prefetch",):
                self.gate._on_request(asked)
            with self.gate.signing_in() if asked.signing else contextlib.nullcontext():
                d = self.gate.judge(asked)
            asked.keep = d.store is not False
            if d.allow:
                self.asked[p["id"]] = asked
                return {"allow": True}
            self._over(asked)
            self.held += 1
        self.store.refuse(asked.method, asked.address, d.reason, asked.page, d.category, None, asked.body, asked.content_type)
        return {"allow": False, "status": d.status, "reason": d.reason}

    def _over(self, asked):
        self.gate._on_request_over(asked)

    def _known(self, p):
        """The request an answer belongs to. The site's own background worker answers some that never
        came past the gate, because they never went to the site."""
        asked = self.asked.pop(p.get("id"), None)
        if asked is None:
            tab = self.tab(p["tab"])
            asked = Asked(p["method"], p["url"], {k.lower(): v for k, v in (p.get("headers") or {}).items()}, _bytes(p.get("body")) or None,
                          _kind(p.get("type")), p.get("page") or tab.url)
            asked.visit, asked.tab, asked.main, asked.first, asked.signing = tab.visit, tab, False, not tab.pressed, False
        return asked

    def record(self, p, body):
        """An answer has arrived. state: complete, refetched, partial, none or failed."""
        with self.lock:
            asked = self._known(p)
            self._over(asked)
        state = p.get("state") or "complete"
        if state == "failed":
            self.store.lose(asked.address, "The site did not answer.", asked.method, asked.page, asked.resource_type, p.get("why") or "")
            self.store.add_exchange(asked.method, asked.address, 0, (), None, request_headers=asked.headers, request_body=asked.body,
                                    content_type=asked.content_type, page=asked.page, resource_type=asked.resource_type,
                                    body_state="failed", visit=asked.visit)
            return {}
        headers = [(str(k), str(v)) for k, v in p.get("answer") or []]
        if not asked.keep:                         # signing in: the page got the answer, the copy does not
            self.store.note_secrets(asked.headers, headers, body)
            self.store.refuse(asked.method, asked.address, "Part of signing in. It worked, and was not kept.", asked.page,
                              "sign-in", None, asked.body, asked.content_type)
            return {}
        sha = None
        if p.get("file"):
            sha, size, body = *self._finished(p["file"]), None
            want = header(headers, "content-length")
            if want.isdigit() and not header(headers, "content-encoding") and size < int(want):
                state = "partial"
        if state == "partial":
            self.store.lose(asked.address, "The site stopped in the middle of the file.", "GET", asked.page, asked.resource_type)
        if state in ("none", "partial") and sha is None and not body:
            body = None
        number = self.store.add_exchange(
            asked.method, asked.address, int(p["status"]), headers, body, body_sha=sha, request_headers=asked.headers,
            request_body=asked.body, content_type=asked.content_type, page=asked.page, resource_type=asked.resource_type,
            body_state=state, visit=asked.visit, source=p.get("source") or "site")
        if state in ("complete", "refetched"):
            self.store.found_again(asked.address, asked.method)
        with self.lock:
            self.gate.saw_answer(asked, int(p["status"]), dict(headers))
            self.saved += 1
            self.last_saved = asked.address
            if asked.first and not asked.in_worker:
                self._loaded(asked, number)
        self._sometimes_save()
        return {"number": number}

    def lost(self, p):
        """Something the extension could not get hold of."""
        with self.lock:
            asked = self._known(p)
            self._over(asked)
        self.store.lose(asked.address, p["why"], asked.method, asked.page, asked.resource_type, p.get("detail") or "")
        return {}

    def _loaded(self, asked, number):
        """Collect what each page asks for by itself. When a page is opened a second time, the two are
        compared, which shows the parts of an address that change on every load."""
        here = self.opened.get(asked.visit)
        if here:
            self.loads.setdefault(here, {}).setdefault(asked.visit, []).append(
                (asked.method, asked.address, asked.body, asked.content_type, number))

    def learn(self):
        """Compare the first two loads of every page that was opened more than once."""
        with self.lock:
            twice = [(k, list(v.values())[:2]) for k, v in self.loads.items() if len(v) > 1 and k not in self.compared]
            self.compared |= {k for k, _ in twice}
        for _, (a, b) in twice:
            Recorder.compare_loads(SimpleNamespace(store=self.store), list(a), list(b))

    def second_look(self, _p):
        """Which pages are worth opening once more, and the addresses whose storage has to be read."""
        self.learn()
        known, out = set(), []
        for k, v in self.loads.items():
            if len(v) > 1:
                known |= {self._family(x) for load in v.values() for x in load}
        for k, v in self.loads.items():
            if len(v) > 1 or not v or len(out) >= MOST_SECOND_LOOKS:
                continue
            new = {self._family(x) for x in list(v.values())[0] if x[2] or "?" in x[1]} - known
            if new and self.store.one("SELECT 1 FROM pages WHERE address=?", (self.store.redact(k),)):
                out.append(k)
                known |= new
        origins = {}
        for r in self.store.rows("SELECT DISTINCT address FROM exchanges WHERE resource_type='document' AND status BETWEEN 200 AND 299 "
                                 "ORDER BY id DESC"):
            u = urlsplit(r["address"])
            origins.setdefault(f"{u.scheme}://{u.netloc}")
        return {"pages": out, "origins": list(origins)[:20]}

    @staticmethod
    def _family(x):
        return x[0] + " " + x[1].partition("?")[0]

    # -- files that come in pieces
    def piece(self, p, body):
        with self.lock:
            f = self.files.get(p["file"])
            if f is None:
                path = self.store.scratch()
                f = self.files[p["file"]] = {"path": path, "sum": hashlib.sha256(), "size": 0, "out": open(path, "wb")}
        f["out"].write(body)
        f["sum"].update(body)
        f["size"] += len(body)
        return {"size": f["size"]}

    def _finished(self, name):
        with self.lock:
            f = self.files.pop(name, None)
        if f is None:                              # an empty file
            return self.store.add_body(b""), 0
        f["out"].close()
        return self.store.add_body_file(f["path"], f["sum"].hexdigest()), f["size"]

    # -- live connections
    def socket(self, p):
        """One thing that happened on a WebSocket. For what = "out": may it be sent?"""
        key, what = (p["tab"], p["socket"]), p["what"]
        data = p["text"] if "text" in p else _bytes(p.get("b64"))
        with self.lock:
            tab = self.tab(p["tab"])
            if what == "open":
                self.sockets[key] = (self.store.add_socket(p["url"], p.get("page") or tab.url, visit=tab.visit), p["url"])
                return {}
            number, address = self.sockets.get(key, (None, ""))
            if number is None:
                return {"allow": False}
            if what == "close":
                self.store.end_socket(number)
                self.sockets.pop(key)
                return {}
            if what == "out":
                d = self.gate.judge_socket(address, data, tab)
                if not d.allow:
                    self.held += 1
                    self.store.refuse("SOCKET", address, d.reason, tab.url, data[:200] if isinstance(data, str) else "")
                    return {"allow": False, "reason": d.reason}
        self.store.add_frame(number, what, data, p.get("ms") or 0)
        return {"allow": True}

    def stream(self, p):
        """The whole text so far of an event stream (the page keeps it open, so there is no end to wait for)."""
        with self.lock:
            key = (p["tab"], p["stream"])
            if key not in self.streams:
                asked = self._known(p)
                self._over(asked)
                self.streams[key] = self.store.add_exchange(
                    "GET", asked.address, 200, [("content-type", "text/event-stream")] + [
                        (k, v) for k, v in p.get("answer") or [] if k.lower().startswith("access-control-")], b"", page=asked.page,
                    resource_type="eventsource", body_state="stream", visit=asked.visit)
            if p.get("text"):
                sha = self.store.add_body(p["text"], "text/event-stream")
                self.store.update_exchange(self.streams[key], body=sha, size=self.store.body_size(sha))
        return {}

    # -- finishing
    def storage(self, p):
        """What the site keeps in the browser: cookies, and the storage of one or more addresses."""
        with self.lock:
            for o in p.get("origins") or []:
                self.origins[o["origin"]] = {k: o.get(k) or [] for k in ("localStorage", "indexedDB")}
                for what in o.get("left") or []:
                    self.store.lose(o["origin"] + "/", "A part of what the site keeps in the browser could not be saved.", detail=what)
            self.session.update(p.get("session") or {})
            old = self.store.storage()
            state = {"cookies": [self._cookie(c) for c in p["cookies"]] if "cookies" in p else old.get("cookies") or [],
                     "sessionStorage": {**(old.get("sessionStorage") or {}), **{k: v for k, v in self.session.items() if v}},
                     "origins": [{"origin": k, **v} for k, v in self.origins.items() if v["localStorage"] or v["indexedDB"]]}
            state["origins"] += [o for o in old.get("origins") or [] if o["origin"] not in self.origins]
            self.store.set_storage(state)
        return {}

    @staticmethod
    def _cookie(c):
        return {"name": c["name"], "value": c["value"], "domain": c["domain"], "path": c.get("path") or "/",
                "expires": -1 if c.get("session") else c.get("expires", -1), "httpOnly": bool(c.get("httpOnly")),
                "secure": bool(c.get("secure")), "sameSite": c.get("sameSite") or "Lax"}

    def _sometimes_save(self):
        """Every two minutes the copy in the save folder is brought up to date."""
        with self.lock:
            if time.monotonic() - self.saved_at < 120:
                return
            self.saved_at = time.monotonic()
        self.store.checkpoint()

    def end(self, _p=None):
        self.learn()
        with self.lock:
            for f in self.files.values():
                f["out"].close()
                f["path"].unlink(missing_ok=True)
            self.files.clear()
        left = self.store.checkpoint(final=True)
        return {"still_holds": [a for a, _ in left]}


# ------------------------------------------------------------------ opening the copy

class Copy(Replay):
    """Answers the tabs the extension has taken over. The same rules as replay_core.Replay, which works
    on a browser that CEREBRO started itself."""

    def __init__(self, store):                     # Replay's own beginning needs that browser
        self.store, self.nearest, self.on_miss = store, True, None
        self.lock = threading.Lock()
        self.reset()
        self.asked, self.visit, self.talks = {}, {}, {}

    def begin(self, p):
        env, state = self.store.environment(), self.store.storage()
        when = env.get("capture_time")
        clock = _CLOCK_JS % int(when) if when else ""
        fill = {o["origin"]: o for o in state.get("origins") or []}
        had_worker = bool(self.store.one("SELECT 1 FROM exchanges WHERE source='worker' LIMIT 1"))
        page = clock + NO_LAST_MESSAGES_JS + NO_SERVICE_WORKER_JS % json.dumps(had_worker) + _WORKER_SOCKETS_JS
        if state.get("sessionStorage"):
            page += _FILL_JS % ("sessionStorage", _js(state["sessionStorage"]), "sessionStorage")
        start = self._start(p.get("address") or "")
        own = f"{urlsplit(start).scheme}://{urlsplit(start).netloc}"
        fill.setdefault(own, {"origin": own})
        hosts = {urlsplit(r["address"]).hostname for r in self.store.rows(
            "SELECT DISTINCT address FROM exchanges WHERE resource_type='document'")}
        return {"start": start, "page_script": page, "worker_script": clock + _WORKER_SOCKETS_JS, "blank": FILL_PATH,
                "environment_script": f"({_ENVIRONMENT_JS})()", "fill_script": FILL_STORAGE_JS,
                "fill": [{"origin": o, "have": _js({k: v.get(k) or [] for k in ("localStorage", "indexedDB")})} for o, v in fill.items()],
                "cookies": [{k: v for k, v in c.items() if k not in ("expires", "partitionKey")} for c in _cookies(state)],
                "environment": env, "hosts": sorted(h for h in hosts if h)}

    def _start(self, wanted):
        """The page to show first: the one asked for when it is in the copy, else the first page."""
        rows = self.store.pages()
        name = self.store.redact(page_name(wanted)) if wanted else ""
        if name and any(r["address"] == name for r in rows):
            return wanted
        for how in ("start", "person", "link", ""):
            for r in rows:
                if r["how"] == how or not how:
                    return r["address"]
        raise LookupError("There is no saved page in this copy yet.")

    def match(self, p, body):
        tab, address, method = p["tab"], p["url"], p["method"].upper()
        headers = {k.lower(): v for k, v in (p.get("headers") or {}).items()}
        kind, here = _kind(p.get("type")), p.get("page") or ""
        if p.get("nav") and p.get("frame") == "main":
            self.visit[tab] = self.visit.get(tab, 0) + 1
            here = address
        if not headers.get("range"):
            x = self.store.find(method, address, body or None, headers.get("content-type", ""), page=here).exchange
            if x and x["status"] == 200 and (x["size"] or 0) > BIGGEST and method != "HEAD":
                with self.lock:
                    self.answered += 1
                return {"saved": True, "status": 200, "big": x["size"], "headers": []}, b""
        got = self._answer(method, address, headers, body or None, kind, tab, here)
        if got is None:
            return {"saved": False}, b""
        status, lines, data = got
        lines = [[k, v] for name, joined in one_line_headers(lines).items()
                 for k, v in ([(name, x) for x in joined.split("\n")] if name == "set-cookie" else [(name, joined)])]
        return {"saved": header(lines, "x-cerebro") != "not-saved", "status": status, "headers": lines}, data or b""

    def talk(self, p):
        """A page of the copy opens a live connection, or says something on one: what the site said then."""
        key, here = (p["tab"], p["socket"]), p.get("page") or ""
        if p["what"] == "open":
            talk = self._talk(p["url"], here)
            if talk is None:
                if self.store.was_refused("SOCKET", p["url"]):
                    self.misses.pop()
                return {"saved": False}
            self.talks[key] = (talk, p["url"])
            said = talk.opening()
        elif key in self.talks:
            talk, address = self.talks[key]
            said = self._reply(talk, p["text"] if "text" in p else _bytes(p.get("b64")), address, here)
        else:
            said = []
        return {"saved": True, "say": [{"text": d} if isinstance(d, str) else {"b64": base64.b64encode(d).decode()} for d in said]}

    def lists(self):
        with self.lock:
            seen = dict.fromkeys((m.method, m.address, m.kind) for m in self.misses)
            return {**self.summary(), "missing": [{"method": a, "address": b, "kind": c} for a, b, c in list(seen)[-50:]]}


# ------------------------------------------------------------------ the simple copy: pages without scripts

_LABEL = """<div style="all:initial;display:block;font:15px/1.5 system-ui,sans-serif;background:#fff4d6;color:#3b2f00;border-bottom:1px solid #e2c46b;padding:8px 14px">
<b>Simple copy.</b> This is how the page was sent by the site, without its buttons and scripts. For the working copy, open it with the CEREBRO extension or with
<code>open</code>. <a style="color:#6b4a00" href="%s" target="_top">All saved pages</a></div>"""
_CSS_LINK = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)\s"']+))\s*\)|@import\s+(?:"([^"]*)"|'([^']*)')""", re.I)


def simple_css(css, base, link):
    def one(m):
        there = next(g for g in m.groups() if g is not None)
        if there.startswith(("data:", "#", "blob:")) or not there:
            return m.group(0)
        new = link(urljoin(base, there.strip()), "file") or "data:,"
        return f'@import "{new}"' if m.group(0).lower().startswith("@import") else f'url("{new}")'
    return _CSS_LINK.sub(one, css)


class _Simple(HTMLParser):
    """Writes a page out again without scripts, with every address pointed at the copy."""
    ADDRESSES = {("img", "src"), ("source", "src"), ("video", "src"), ("audio", "src"), ("track", "src"), ("video", "poster"),
                 ("input", "src"), ("image", "href"), ("image", "xlink:href"), ("use", "href"), ("use", "xlink:href"), ("embed", "src"),
                 ("object", "data"), ("body", "background"), ("td", "background"), ("table", "background")}
    DROPPED = {"integrity", "crossorigin", "nonce", "ping", "target", "srcdoc", "formaction"}

    def __init__(self, base, link, label):
        super().__init__(convert_charrefs=False)
        self.base, self.link, self.label = base, link, label
        self.out, self.skip, self.css, self.labelled = [], None, False, False

    def _one(self, tag, attrs):
        a = {k: v for k, v in reversed(attrs)}     # a name given twice: the first one counts
        if tag == "base":
            if a.get("href"):
                self.base = urljoin(self.base, a["href"])
            return ""
        if tag == "meta" and a.get("http-equiv") or tag == "link" and not re.search(r"stylesheet|icon", a.get("rel") or "", re.I):
            return ""
        out = []
        for k, v in attrs:
            v = v or ""
            if k.startswith("on") or k in self.DROPPED:
                continue
            if (tag, k) in self.ADDRESSES or tag == "link" and k == "href":
                if not v.startswith(("data:", "#")):
                    v = self.link(urljoin(self.base, v.strip()), "file") or "data:,"
            elif k in ("srcset", "imagesrcset"):
                found = [(self.link(urljoin(self.base, u), "file"), size) for u, size in re.findall(r"([^\s,][^\s]*[^\s,])(\s+[\d.]+[wx])?\s*(?:,|$)", v)]
                v = ", ".join(u + size for u, size in found if u)
                if not v:
                    continue
            elif k == "style":
                v = simple_css(v, self.base, self.link)
            elif tag in ("iframe", "frame") and k == "src":
                v = self.link(urljoin(self.base, v.strip()), "page") or "about:blank"
            elif tag in ("a", "area") and k == "href":
                there, part = urldefrag(urljoin(self.base, v.strip()))
                new = v if v.startswith("#") else self.link(there, "page")
                if new is None:
                    out.append(' title="This page is not in the copy"')
                    continue
                v = new + ("#" + part if part and not v.startswith("#") else "")
            elif tag == "form" and k == "action" or v.strip().lower().startswith("javascript:"):
                continue
            out.append(f' {k}="{escape(v)}"')
        return f"<{tag}{''.join(out)}>"

    def handle_starttag(self, tag, attrs):
        if self.skip:
            return
        if tag == "script":
            self.skip = tag
            return
        self.css = tag == "style"
        self.out.append(self._one(tag, attrs))
        if tag == "body":
            self._put_label()

    def _put_label(self):
        if not self.labelled:
            self.labelled = True
            self.out.append(self.label)

    def handle_startendtag(self, tag, attrs):
        if not self.skip and tag != "script":
            self.out.append(self._one(tag, attrs)[:-1] + "/>" if tag != "base" else self._one(tag, attrs))

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip:
                self.skip = None
            return
        self.css = False
        self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(simple_css(data, self.base, self.link) if self.css else data)

    def handle_entityref(self, name):
        if not self.skip:
            self.out.append(f"&{name};")

    def handle_charref(self, name):
        if not self.skip:
            self.out.append(f"&#{name};")

    def handle_decl(self, decl):
        self.out.append(f"<!{decl}>")

    def text(self):
        if not self.labelled:                      # a page that never says <body>
            at = 1 if self.out and self.out[0].lower().startswith("<!doctype") else 0
            self.out.insert(at, self.label)
        return "".join(self.out)


def _decoded(data, content_type):
    m = re.search(r"charset=[\"']?([\w-]+)", content_type or "", re.I) or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", data[:4096], re.I)
    name = m.group(1) if m else "utf-8"
    try:
        return data.decode(name if isinstance(name, str) else name.decode(), "replace")
    except LookupError:
        return data.decode("utf-8", "replace")


def saved_file(store, address, document=None):
    """The recorded good answer to a plain GET, or None."""
    x = store.find("GET", address, document=document, nearest=True).exchange
    return x if x and x["status"] == 200 and x["body"] else None


def simple_page(store, address, link, home="#"):
    """A saved page without its scripts, or None when the store has no document for it.
    link(address, kind) gives the address to use instead ("page" or "file"), or None when it is not saved."""
    x = saved_file(store, entry_document(store, address) or address, True)
    if x is None or not re.search(r"html", x.content_type or "text/html", re.I):
        return None
    s = _Simple(x["address"], link, _LABEL % escape(home))
    s.feed(_decoded(store.read_body(x["body"]), x.content_type))
    s.close()
    return s.text()


_HOME = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Your copy - CEREBRO</title>
<style>:root{color-scheme:light dark;--line:#8883;--soft:#8881}body{font:16px/1.55 system-ui,sans-serif;max-width:46em;margin:6vh auto;padding:0 1.2em}
h1{font-size:1.6em;margin:0 0 .2em}h2{font-size:1.1em;margin:2em 0 .5em}.box{border:1px solid var(--line);border-radius:10px;padding:.8em 1.1em;margin:1.2em 0}
ul{list-style:none;padding:0;margin:0}li{border-top:1px solid var(--line);padding:.55em 0;display:flex;gap:1em;align-items:baseline}
li span{flex:1;min-width:0;overflow-wrap:anywhere}small{display:block;opacity:.7}button{font:inherit;padding:.25em .9em;border-radius:7px;border:1px solid var(--line);background:var(--soft);cursor:pointer}
code{background:var(--soft);padding:.1em .35em;border-radius:4px;overflow-wrap:anywhere}[hidden]{display:none}</style>
<h1>__NAME__</h1><div>__COUNT__</div>
<div class="box" id="say" role="status">Looking for the CEREBRO extension...</div>
<div class="box" id="how" hidden><b>To add the extension to Chrome or Edge:</b><ol><li>Open <code>chrome://extensions</code> and switch on Developer mode.</li>
<li>Press "Load unpacked" and choose this folder: <code>__EXTENSION__</code></li><li>Come back here and load this page again.</li></ol></div>
<h2>Saved pages</h2><p id="simple">"Simple copy" shows a page without its buttons and scripts. It works in any browser.</p><ul>__ROWS__</ul>
<script nonce="__NONCE__">
const say = document.getElementById('say'), token = location.hash.slice(1) || sessionStorage.cerebro || '';
if (location.hash) { sessionStorage.cerebro = token; history.replaceState(null, '', location.pathname); }
const ask = m => new Promise(done => { try { chrome.runtime.sendMessage('__ID__', m, r => { void chrome.runtime.lastError; done(r); }); } catch (e) { done(null); } });
(async () => {
  const r = token && await ask({what: 'connect', address: location.origin, token});
  if (r && r.ok) { say.textContent = 'The CEREBRO extension is connected. Press its button at the top of the browser to save a site or to open this copy.';
    for (const b of document.querySelectorAll('button[data-page]')) { b.hidden = false;
      b.onclick = async () => { const a = await ask({what: 'open', address: b.dataset.page}); if (a && a.problem) { say.textContent = a.problem; say.scrollIntoView(); } }; }
  } else if (!token) say.textContent = 'To connect the CEREBRO extension, open the whole address that CEREBRO shows, with everything after the # sign.';
  else { say.textContent = 'The CEREBRO extension is not in this browser. You can read the simple copy below.'; document.getElementById('how').hidden = false; }
})();
</script></html>"""


# ------------------------------------------------------------------ the server

class _Refuse(Exception):
    def __init__(self, status, why):
        super().__init__(why)
        self.status, self.why = status, why


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    wbufsize = -1                                  # head and body leave together
    desk = None

    def version_string(self):
        return "CEREBRO"

    def log_message(self, *a):
        pass

    def do_GET(self):
        self._do(self._plain)

    do_HEAD = do_GET

    def do_POST(self):
        self._do(self._api)

    def do_OPTIONS(self):
        self._do(lambda: self._no(403, "Not allowed."))

    def _do(self, how):
        try:
            if self.headers.get("Host") != f"127.0.0.1:{self.desk.port}":
                raise _Refuse(403, "This address is not served here.")
            how()
        except _Refuse as e:
            self.close_connection = True           # what was sent along may not have been read
            self._no(e.status, e.why)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as e:  # noqa: BLE001 - one failed question must not end the server
            self.close_connection = True
            with contextlib.suppress(Exception):
                self._no(500, f"CEREBRO could not do this: {type(e).__name__}: {str(e)[:300]}")

    def _no(self, status, why):
        self._send(status, "application/json", json.dumps({"problem": why}).encode())

    def _send(self, status, kind, body=b"", more=(), size=None):
        self.send_response(status)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body) if size is None else size)), ("Cache-Control", "no-store"),
                     ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), *more):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
            self.wfile.flush()

    # -- the extension
    def _api(self):
        d = self.desk
        if self.headers.get("Origin") != f"chrome-extension://{d.extension}":
            raise _Refuse(403, "Only the CEREBRO extension may ask this.")
        if not hmac.compare_digest((self.headers.get("X-Cerebro-Token") or "").encode(), d.token.encode()):
            raise _Refuse(401, "The connection has run out. Open the address that CEREBRO shows once more.")
        size = self.headers.get("Content-Length") or ""
        if not size.isdigit() or int(size) > MOST_IN:
            raise _Refuse(413, "That is too much at once.")
        raw = self.rfile.read(int(size))
        body = b""
        if self.headers.get("Content-Type", "").startswith("application/octet-stream"):
            n = struct.unpack("!I", raw[:4])[0]
            raw, body = raw[4:4 + n], raw[4 + n:]
        path = urlsplit(self.path).path
        got = d.ask(path[5:] if path.startswith("/api/") else "", json.loads(raw or b"{}"), body)
        if isinstance(got, tuple):
            head = json.dumps(got[0]).encode()
            return self._send(200, "application/octet-stream", struct.pack("!I", len(head)) + head + got[1])
        self._send(200, "application/json", json.dumps(got).encode())

    # -- the plain list and the simple copy
    def _plain(self):
        d = self.desk
        u = urlsplit(self.path)
        parts = u.path.split("/")
        if len(parts) < 3 or not hmac.compare_digest(parts[1].encode(), d.key.encode()):
            raise _Refuse(404, "Nothing here. Open the address that CEREBRO shows.")
        origin = self.headers.get("Origin")
        if origin not in (None, "null", f"http://127.0.0.1:{d.port}"):
            raise _Refuse(403, "Not allowed.")
        if parts[2] == "":
            nonce = secrets.token_urlsafe(16)
            return self._send(200, "text/html; charset=utf-8", d.home(nonce).encode(), (
                ("Content-Security-Policy", f"default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-{nonce}'; frame-ancestors 'none'; "
                                            "base-uri 'none'; form-action 'none'"),))
        address = (parse_qs(u.query).get("u") or [""])[0]
        if parts[2] == "page":
            text = simple_page(d.store, address, d.link, f"/{d.key}/")
            if text is None:
                return self._send(404, "text/html; charset=utf-8", b"<!doctype html><title>Not in this copy</title>"
                                  b"<p>There is no simple copy of this page.</p>", (self.SHUT,))
            return self._send(200, "text/html; charset=utf-8", text.encode("utf-8", "replace"), (self.SHUT,))
        if parts[2] == "file":
            return self._file(address)
        raise _Refuse(404, "Nothing here.")

    # Nothing in a simple page may run, and nothing may be fetched from anywhere but here.
    SHUT = ("Content-Security-Policy", "sandbox allow-popups allow-top-navigation-by-user-activation; default-src 'none'; img-src 'self' data:; "
            "media-src 'self' data:; font-src 'self' data:; style-src 'self' 'unsafe-inline' data:; frame-src 'self'; form-action 'none'; base-uri 'none'")

    def _file(self, address):
        d = self.desk
        x = saved_file(d.store, address)
        if x is None:
            raise _Refuse(404, "This file is not in the copy.")
        kind = x.content_type or "application/octet-stream"
        more = [self.SHUT, ("Access-Control-Allow-Origin", "*"), ("Accept-Ranges", "bytes")]
        name = header(x["headers"], "content-disposition")
        if name:
            more.append(("Content-Disposition", re.sub(r"[^\x20-\x7e]", "_", name)))
        if "css" in kind:
            text = simple_css(_decoded(d.store.read_body(x["body"]), kind), x["address"], d.link)
            return self._send(200, "text/css; charset=utf-8", text.encode("utf-8", "replace"), more)
        if self.headers.get("Range"):
            status, lines, data = part_answer(d.store, [], x["body"], x["size"], self.headers["Range"], True)
            if status != 200:
                more += [("Content-Range", v) for k, v in lines if k == "content-range"]
                return self._send(status, kind, data, more)
        self._send(200, kind, b"", more, size=x["size"])
        if self.command != "HEAD":
            for block in d.store.iter_body(x["body"]):
                self.wfile.write(block)
            self.wfile.flush()


class Server:
    """See the top of this file."""

    def __init__(self, folder, port=None):
        self.store = Store(folder)
        self.token, self.key = secrets.token_urlsafe(32), secrets.token_urlsafe(12)
        self.extension = extension_id()
        self.tape = self.copy = None
        self.lock, self.heard = threading.RLock(), 0.0
        self.on_change = lambda text: None         # told in a sentence what begins and ends
        handler = type("Handler", (_Handler,), {"desk": self})
        tries = [port] if port is not None else [*range(FIRST_PORT, FIRST_PORT + 10), 0]
        try:
            for i, n in enumerate(tries):
                try:
                    self.http = _Http(("127.0.0.1", n), handler)
                    break
                except OSError:
                    if i == len(tries) - 1:
                        raise
        except OSError:
            self.store.close()
            raise
        self.port = self.http.server_address[1]
        self.address = f"http://127.0.0.1:{self.port}/{self.key}/#{self.token}"

    saving = property(lambda self: self.tape is not None)

    def start(self):
        threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
        return self

    def serve_forever(self):
        self.http.serve_forever(poll_interval=0.2)

    def stop(self):
        """Stop listening. A site that is still being saved is written down as far as it got."""
        self.http.shutdown()
        self.http.server_close()
        with self.lock:
            tape, self.tape = self.tape, None
        if tape:
            tape.end()
        self.store.close()

    def __enter__(self):
        return self.start()

    def __exit__(self, *_):
        self.stop()

    # -- questions
    def ask(self, name, p, body):
        self.heard = time.monotonic()
        simple = {"hello": self.hello, "state": self.state, "pages": self.pages, "record-begin": self.record_begin,
                  "record-end": self.record_end, "open-begin": self.open_begin, "open-end": self.open_end}
        if name in simple:
            return simple[name](p)
        for busy, names in ((self.tape, ("news", "page", "socket", "stream", "storage", "second-look", "lost")), (self.copy, ("talk",))):
            if name in names:
                return getattr(self._there(busy), name.replace("-", "_"))(p)
        for busy, names in ((self.tape, ("judge", "record", "piece")), (self.copy, ("match",))):
            if name in names:
                return getattr(self._there(busy), name)(p, body)
        raise _Refuse(404, "CEREBRO does not know this question. The extension and the program may be of different versions.")

    @staticmethod
    def _there(busy):
        if busy is None:
            raise _Refuse(409, "Nothing is being saved or opened now.")
        return busy

    def hello(self, _p=None):
        rows = self.store.pages()
        return {"name": self.store.save.name, "folder": str(self.store.save), "pages": len(rows), "start": rows[0]["address"] if rows else "",
                "saving": self.saving, "list": f"http://127.0.0.1:{self.port}/{self.key}/"}

    def state(self, _p=None):
        n = self.store.counts()
        out = {**self.hello(), "counts": n, "losses": [{"address": x["address"], "reason": x["reason"]} for x in self.store.losses()[-50:]],
               "refused": [{"address": x["address"], "reason": x["reason"], "method": x["method"], "times": x["times"]}
                           for x in self.store.refused()[-50:]]}
        if self.tape:
            out["last"] = self.tape.last_saved
        if self.copy:
            out["open"] = self.copy.lists()
        return out

    def pages(self, _p=None):
        return {"pages": [{k: r[k] for k in ("address", "title", "how", "document")} for r in self.store.pages()]}

    def record_begin(self, p):
        with self.lock:
            if self.tape is None:
                self.tape = Tape(self.store)
            tape = self.tape
        self.on_change(f"Saving: {p.get('address') or 'a site'}")
        return tape.begin(p)

    def record_end(self, p):
        with self.lock:
            tape, self.tape = self._there(self.tape), None
        out = tape.end(p)
        n = self.store.counts()
        self.on_change(f"Saved: {n['pages']} pages, {n['exchanges']} requests, {n['bytes'] / 1e6:.1f} MB. Held back: {n['refused']}. "
                       f"Not saved: {n['losses']}.")
        for a in out["still_holds"]:
            self.on_change(f"Warning: {a} still holds a sign-in value. Do not share this copy.")
        return out

    def open_begin(self, p):
        with self.lock:
            copy = Copy(self.store)
            try:
                out = copy.begin(p)
            except LookupError as e:
                raise _Refuse(409, str(e)) from None
            self.copy = copy
        self.on_change(f"Opening the copy: {out['start']}")
        return out

    def open_end(self, _p):
        with self.lock:
            copy, self.copy = self.copy, None
        got = copy.lists() if copy else {}
        if copy:
            self.on_change(f"The copy was closed. {got['answered']} requests were answered from it, {len(got['missing'])} were not in it.")
        return got

    # -- the plain list
    def link(self, address, kind):
        address = urldefrag(address)[0]
        if not address.startswith(("http://", "https://")):
            return None
        x = saved_file(self.store, address, kind == "page")
        if kind == "page" and x is None and self.store.one("SELECT 1 FROM pages WHERE address=?", (page_name(address),)):
            x = saved_file(self.store, entry_document(self.store, address) or address, True)
        if x is None:
            return None
        what = "page" if kind == "page" and "html" in (x.content_type or "") else "file"
        return f"/{self.key}/{what}?u={quote(address, safe='')}"

    def home(self, nonce):
        rows = []
        for r in self.store.pages():
            name, plain = r["title"] or r["address"], self.link(r["address"], "page")
            rows.append(f'<li><span>{escape(name)}<small>{escape(r["address"])}</small></span>'
                        f'<button hidden data-page="{escape(r["address"])}">Open</button>'
                        + (f'<a href="{escape(plain)}" target="_blank" rel="noopener">Simple copy</a>' if plain else "<small>no simple copy</small>") + "</li>")
        n = len(rows)
        out = _HOME
        for k, v in (("__ROWS__", "".join(rows) or "<li>Nothing yet. Open the site you want in this browser, then press the CEREBRO button.</li>"),
                     ("__NAME__", escape(self.store.save.name)), ("__COUNT__", f"{n} saved page{'' if n == 1 else 's'} in {escape(str(self.store.save))}"),
                     ("__EXTENSION__", escape(str(EXTENSION))), ("__ID__", self.extension), ("__NONCE__", nonce)):
            out = out.replace(k, v)
        return out


class _Http(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64
    allow_reuse_address = sys.platform != "win32"  # on Windows that would let two servers share one port

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


def _serve(args):
    try:
        server = Server(args.folder, args.port)
    except OSError as e:
        print(f"Port {args.port} can't be used ({e.strerror or e}). Leave --port out and a free one is found.")
        return 1
    server.on_change = lambda text: print(time.strftime("%H:%M  ") + text, flush=True)
    print(f"The copy in {server.store.save}\n\nOpen this address in the browser you want to use. It connects the CEREBRO extension by itself:\n\n"
          f"  {server.address}\n\nThe extension is in {EXTENSION}\nLeave this window open while you save a site or use the copy. "
          "Press Ctrl+C to stop.\n", flush=True)
    if not args.no_browser:
        with contextlib.suppress(Exception):
            webbrowser.open(server.address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping." + (" What was saved so far is kept." if server.saving else ""))
    finally:
        server.stop()
    return 0


def register_cli(subparsers):
    p = subparsers.add_parser("serve", help="let the CEREBRO browser extension save a site into a folder, or open the copy in it")
    p.add_argument("folder", metavar="DIR", help="the folder with the copy (it is made when it is not there)")
    p.add_argument("--port", type=int, default=None, metavar="N", help="use this port on this computer")
    p.add_argument("--no-browser", action="store_true", help="only show the address, do not open it")
    p.set_defaults(run=_serve)
