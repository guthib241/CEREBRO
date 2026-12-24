"""Records everything a site sends while it is browsed. One handler sits between the browser and the
site: it fetches each answer, keeps it, and only then hands it to the page, so nothing is lost when a
page moves on.

    rec = Recorder(context, store, gate=None)    context: a Playwright (sync) browser context
    page = context.new_page(); page.goto(address)
    rec.wait_quiet(page)                         until the page has stopped asking for things
    rec.on_page(page.url, title=..., how=...)    note a page that was opened
    n = rec.note_press(page, control, label)     BEFORE pressing a button (page: the Playwright page)
    rec.press_done(n, changed)                           after the page has settled again
    rec.learn_volatile(address)                  open it once more and learn which parameters change
    rec.checkpoint(final=False)                  snapshot browser storage, write the copy to disk
    rec.close()                                  finish: a last checkpoint, everything cleaned
    recording_options(**more)                    settings a recording browser context should be made with

    rec.fetch_whole(address, headers=None, page="")  -> sha256 or None     save a big file, a piece at a time
    rec.losses()                                 what could not be saved, and why (also in the store)

THE GATE (anysite/gate.py) plugs in here; nothing else may handle requests. Without a gate everything is
sent. The recorder uses these parts of it:
    gate.install()                      called once, before the first page (it must also keep pages from
                                        sending messages when they are left; without a gate
                                        LEAVE_QUIETLY_JS below does that)
    gate.judge(asked) -> decision       for every request and every step of a redirect. asked is an Asked,
                                        which can be read like a Playwright request. In the decision:
                                        allow, reason, category; status (when not allowed: answer the page
                                        with this instead of an error); store (False: hand the answer to
                                        the page, never keep it); ticket (a download already paid for)
    gate.judge_socket(address, message, page) -> decision
    gate.saw_answer(asked, status, headers)
    gate.pressing(page, label)          around a press, see note_press()
    gate.ledger.commit(ticket, sha256, size), gate.ledger.refund(ticket, why)
An error inside the gate means that the request is not sent.

SEVERAL PAGES AT ONCE: a press belongs to its page, so each page can have one under way. manners (see
Traffic in explorer.py) may keep the pace down:
    manners.before(asked, pause) -> None, or a finished answer (status, headers, body) to use again
    manners.done(asked)                     the request is over, however it ended
    manners.after(asked, status, headers, body, sha) -> None, or seconds to wait before asking once more
"""
import asyncio
import base64
import concurrent.futures
import hashlib
import json
import re
import time
from types import SimpleNamespace
from urllib.parse import urljoin, urlsplit

import requests

from . import canon
from .store import page_name
from .wire import SAY_JS, RedirectTap, header, host_rules, one_line_headers, quiet, reach, stub_page

# Answers bigger than this, and everything with sound or moving pictures, are saved straight to disk.
_BIG_NAMES = re.compile(r"\.(mp4|m4v|mov|webm|mkv|avi|mp3|m4a|wav|ogg|oga|ogv|flac|aac|zip|7z|rar|gz|tgz|iso|dmg|exe|msi|pkg|"
                        r"apk|bin|psd|ai|pptx?|mpg|mpeg|wmv)$", re.I)
_SKIP_HEADERS = {"host", "content-length", "connection", "accept-encoding", "if-none-match", "if-modified-since",
                 "if-range", "transfer-encoding", "range"}
PIECE = 4 << 20                                    # the most a video player is given in one answer

# A page that is being left sends its last messages past every handler ("mark as viewed", "time spent").
# They change things on the site, so the page is not told that it is being left, and has no way to send.
NO_LAST_MESSAGES_JS = r"""(() => {
  if (self.__cbNoLast) return; Object.defineProperty(self, '__cbNoLast', {value: 1});
  try { Navigator.prototype.sendBeacon = function () { return true; }; } catch (e) {}
  const f = self.fetch;
  if (f) self.fetch = function (a, o) {
    const m = String((o && o.method) || (a && a.method) || 'GET').toUpperCase();
    if (((o && o.keepalive) || (a && a.keepalive)) && m !== 'GET' && m !== 'HEAD') return Promise.resolve(new Response(null, {status: 204}));
    return f.apply(this, arguments);
  };
})();"""
LEAVE_QUIETLY_JS = NO_LAST_MESSAGES_JS + r"""(() => {
  if (self.__cbQuiet) return; Object.defineProperty(self, '__cbQuiet', {value: 1});
  const dead = new Set(['pagehide', 'unload', 'beforeunload', 'freeze']);
  const add = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = function (type, f, o) {
    if (dead.has(String(type)) && (this === self || this === document)) return;
    if (type === 'visibilitychange' && typeof f === 'function' && (this === document || this === self)) {
      const g = f; f = function (e) { if (document.visibilityState !== 'hidden') return g.call(this, e); };
    }
    return add.call(this, type, f, o);
  };
  for (const n of ['onpagehide', 'onunload', 'onbeforeunload', 'onfreeze'])
    try { Object.defineProperty(self, n, {configurable: true, get() { return null; }, set() {}}); } catch (e) {}
  try { Object.defineProperty(document, 'onvisibilitychange', {configurable: true, get() { return null; }, set() {}}); } catch (e) {}
})();"""

# Sockets opened inside a worker are out of the page handler's reach: this copies their messages out.
_WORKER_SOCKETS_JS = r"""(() => {
  const N = self.WebSocket; if (!N || self.__cbWorkerSockets) return; self.__cbWorkerSockets = 1;
  let n = 0; const t0 = Date.now(); %SAY%
  const pack = (id, dir, d) => {
    if (typeof d === 'string') return say({id, dir, text: d, ms: Date.now() - t0});
    const b = d instanceof ArrayBuffer ? new Uint8Array(d) : ArrayBuffer.isView(d) ? new Uint8Array(d.buffer, d.byteOffset, d.byteLength) : null;
    if (!b) return d && d.arrayBuffer && d.arrayBuffer().then(x => pack(id, dir, x));
    let s = ''; for (const c of b) s += String.fromCharCode(c); say({id, dir, b64: btoa(s), ms: Date.now() - t0});
  };
  self.WebSocket = class WebSocket extends N {
    constructor(u, p) { super(u, p === undefined ? [] : p); this.__cb = ++n; say({id: n, open: this.url});
      this.addEventListener('message', e => pack(this.__cb, 'in', e.data));
      this.addEventListener('close', () => say({id: this.__cb, close: 1})); }
    send(d) { pack(this.__cb, 'out', d); return super.send(d); }
  };
})();""".replace("%SAY%", SAY_JS)

_ENVIRONMENT_JS = """() => ({viewport: {width: innerWidth, height: innerHeight}, scale: devicePixelRatio,
  user_agent: navigator.userAgent, language: navigator.language, languages: [...navigator.languages],
  time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
  colour_scheme: matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light',
  reduced_motion: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'reduce' : 'no-preference',
  touch: navigator.maxTouchPoints > 0, capture_time: Date.now()})"""


def recording_options(**more):
    """Keyword arguments for browser.new_context() when recording. The site's own service worker is
    allowed: some answers exist only inside it."""
    return {"service_workers": "allow", **more}


class Asked:
    """One request. Has what a Playwright request has (url, method, headers, post_data_buffer,
    resource_type, frame, is_navigation_request()), and it can also stand for a step of a redirect,
    which Playwright has no request for."""

    def __init__(self, method, address, headers=None, body=None, resource_type="", page="", press=None,
                 navigation=False, in_worker=False, came_from="", request=None):
        self.method, self.address, self.headers = method.upper(), address, headers or {}
        self.body, self.resource_type = body, resource_type
        self.content_type = self.headers.get("content-type", "")
        self.page = page                           # the address of the page that asks
        self.press = press                         # the number of the press under way, or None
        self.navigation = navigation               # a page (or frame) is being opened
        self.in_worker = in_worker                 # asked by the site's service worker
        self.came_from = came_from                 # the address that redirected here, or ""
        self.request = request                     # Playwright's request (for a redirect: the first one)
        self.keep, self.ticket = True, None        # what the gate decided about the answer

    url = property(lambda self: self.address)
    post_data_buffer = property(lambda self: self.body)
    redirected_from = None

    @property
    def frame(self):
        """The frame that asks. Raises when there is none (a new window, a service worker), like Playwright."""
        if self.request is None:
            raise RuntimeError("no frame")
        return self.request.frame

    @property
    def service_worker(self):
        return self.request.service_worker if self.in_worker else None

    def is_navigation_request(self):
        return self.navigation

    def __repr__(self):
        return f"<Asked {self.method} {self.address} {self.resource_type} press={self.press}>"


class Recorder:
    def __init__(self, context, store, gate=None, verify=True, timeout=90, whole_file=None, manners=None):
        """verify=False accepts a site with a home-made certificate. timeout: seconds to wait for one answer.
        whole_file(asked) -> True/False/None may say that a request is for a big file (media.py)."""
        self.context, self.store, self.gate = context, store, gate
        self.verify, self.timeout, self.whole_file = verify, timeout, whole_file
        self.press = None                          # the number of the latest press still under way
        self.sockets_of = {}
        self.pressing = {}                         # page -> (number, the gate's "with", the gate's record of it)
        self.opened_by = {}                        # window -> the press that was under way when it opened
        self.manners = manners
        self.visit = int(store.one("SELECT max(visit) FROM exchanges") or 0)
        self.busy, self.last_busy = {}, {}         # page -> requests under way, and when the last one ended
        self.visits, self.document = {}, {}        # page -> number of its present visit, its loaded document
        self.whole, self.streams, self.worker_sockets = {}, {}, {}
        self.learning = {}                         # page -> requests seen, while learn_volatile() watches it
        self.env_done, self.closed = False, False
        self.pool = concurrent.futures.ThreadPoolExecutor(4, thread_name_prefix="whole-file")
        if hasattr(gate, "install"):
            gate.install()
        else:
            context.add_init_script(LEAVE_QUIETLY_JS)
        self.tap = RedirectTap(context, self._hop, prologue=_WORKER_SOCKETS_JS, binding="__cbSay",
                               domains=("Network.eventSourceMessageReceived", "Network.loadingFinished",
                                        "Network.loadingFailed", "Network.responseReceived"), on_message=self._told,
                               on_new_page=self._ready_page)      # before the first request, which must say the language
        context.on("page", self._new_page)
        for p in context.pages:
            self._new_page(p)
            self._environment(p)
        context.on("response", self._response)
        context.route("**/*", self._route)
        context.route_web_socket(re.compile(".*"), self._socket)

    # ------------------------------------------------------------------ what other modules call
    def on_page(self, address, title="", how="", came_from="", note=""):
        """A page has been opened and has settled."""
        doc = next((d for p, d in self.document.items() if quiet(lambda p=p: page_name(p.url)) == page_name(address)), "")
        return self.store.add_page(address, title, how, came_from, doc, note)

    def note_press(self, page, control, label=""):
        """A button is about to be pressed. Everything asked for until press_done() belongs to it.
        Returns its number. page: the Playwright page (an address will do when there is no gate)."""
        address, key = (page, None) if isinstance(page, str) else (page.url, page)
        if key in self.pressing:
            self.press_done(self.pressing[key][0])
        visit = self.visits.get(page, self.visit) if key else self.visit
        number = self.store.add_press(address, control, label, state="started", visit=visit)
        around = held = None
        if key and hasattr(self.gate, "pressing"):
            around = self.gate.pressing(page, label)
            held = around.__enter__()
        self.pressing[key], self.press = (number, around, held), number
        return number

    def press_done(self, number=None, changed="", state="done"):
        """The press is over and the page has settled. Returns the gate's own record of the press
        (what it held back), or None. Without a number: the latest press."""
        number = number or self.press
        if number:
            self.store.update_press(number, changed, state)
        key = next((k for k, p in self.pressing.items() if p[0] == number), "")
        if key == "":
            return None
        _, around, held = self.pressing.pop(key)
        self.press = max((p[0] for p in self.pressing.values()), default=None)
        if around is not None:
            around.__exit__(None, None, None)
        return held

    def _press_of(self, page):
        """The press that a request of this page belongs to, or None."""
        for key in (page, None):
            if key in self.pressing:
                return self.pressing[key][0]
        if page is None:                           # a window that is just opening, or a service worker
            return self.press
        number = self.opened_by.get(page)
        return number if any(p[0] == number for p in self.pressing.values()) else None

    def wait_quiet(self, page, quiet_ms=500, timeout_ms=30000):
        """Wait until the page has asked for nothing for a moment. False when it never stops."""
        end = time.monotonic() + timeout_ms / 1000
        quiet(page.wait_for_load_state, "domcontentloaded", timeout=timeout_ms)
        while time.monotonic() < end:
            if page.is_closed():
                return True
            if not self.busy.get(page) and time.monotonic() - self.last_busy.get(page, 0) > quiet_ms / 1000:
                return True
            page.wait_for_timeout(50)
        return False

    def losses(self):
        return self.store.losses()

    def checkpoint(self, final=False):
        """Snapshot the browser's storage and write the copy to disk. Returns what still holds a
        sign-in value and may not be changed: [(address, what)]."""
        for stream in list(self.streams.values()):
            self._save_stream(stream)
        self._snapshot_storage()
        return self.store.checkpoint(final=final)

    def close(self):
        """Finish the recording. The context stays open but can reach nothing any more; close it yourself."""
        if self.closed:
            return []
        left = self.checkpoint(final=True)
        self.closed = True
        self.pool.shutdown(wait=False, cancel_futures=True)
        return left

    # ------------------------------------------------------------------ pages
    def _new_page(self, page):
        if page in self.visits:
            return
        self.visit += 1
        self.visits[page] = self.visit
        self.opened_by[page] = self.press
        page.on("framenavigated", self._navigated)
        page.once("close", lambda *_: [d.pop(page, None) for d in (self.busy, self.last_busy, self.visits, self.document,
                                                                   self.opened_by, self.sockets_of)])
        self._sockets_of(page)

    def _sockets_of(self, page):
        """A socket does not say which page it belongs to, so every page gets a handler of its own. (The
        one for the whole context stays for a window that opens a socket before this is in place.)"""
        if page not in self.sockets_of:
            self.sockets_of[page] = True
            quiet(page.route_web_socket, re.compile(".*"), lambda ws: self._socket(ws, page))

    def _ready_page(self, page):
        self._sockets_of(page)
        self._environment(page)

    def _environment(self, page):
        if self.env_done:
            return
        self.env_done = True
        env = quiet(page.evaluate, _ENVIRONMENT_JS)
        if not env:
            self.env_done = False
            return
        if page.viewport_size:
            env["viewport"] = page.viewport_size
        if "capture_time" in self.store.environment():
            del env["capture_time"]                # carrying on with an earlier recording: one clock for all of it
        self.store.set_environment(env)

    def _navigated(self, frame):
        page = frame.page
        if frame != page.main_frame or not frame.url.startswith("http"):
            return
        self._environment(page)
        doc = self.document.get(page)
        if doc and page_name(frame.url) != page_name(doc) and page not in self.learning:
            # the address changed and no document was loaded for it: the site's own script did it
            self.store.add_page(frame.url, "", "in-app", came_from=doc, document=doc)

    def _page_address(self, page):
        return quiet(lambda: page.url) or "" if page else ""

    # ------------------------------------------------------------------ requests
    def _route(self, route):
        request = route.request
        address = request.url
        if not address.startswith(("http://", "https://")):
            return quiet(route.fallback)
        if self.closed:                            # the recording is finished: nothing more goes to the site
            return quiet(route.abort)
        if self.tap.worker_note(address):
            return quiet(route.fulfill, status=204, body="")
        page, can_follow = self.tap.page_of(request), self.tap.ready(request)
        self._begin(page)
        asked = None
        try:
            asked = self._asked(request, page)
            answer = self._answer(asked, page)
            if answer == "browser":                # an endless stream: only the browser can hold it open
                return route.continue_()
            if answer is None:
                return route.abort("blockedbyclient")
            status, headers, body = answer
            if asked.navigation and self.document.get(page) == address and (
                    status in (204, 205) or header(headers, "content-disposition").lower().startswith("attachment")):
                self.document[page] = asked.before # a download: the page itself stays where it is
            target = header(headers, "location") if 300 <= status < 400 else ""
            if target:
                target = urljoin(address, target)
                if can_follow:
                    self.tap.expect(request, target)
                elif asked.navigation and asked.method in ("GET", "HEAD"):
                    status, headers, body = 200, _cookies_of(headers) + [("content-type", "text/html")], stub_page(target)
                else:
                    status, headers, body = self._follow(asked, page, target, status)
            body = self.tap.for_worker(address, status, headers, body)
            route.fulfill(status=status, headers=one_line_headers(headers), body=body or b"")
        except Exception as e:
            if self.closed or (page and page.is_closed()) or "closed" in str(e).lower() or "already handled" in str(e):
                quiet(route.abort)
                return
            self.store.lose(address, "The answer could not be saved.", request.method,
                            asked.page if asked else "", request.resource_type, _first_line(e))
            quiet(route.abort)
        finally:
            self._end(page)

    def _begin(self, page):
        self.busy[page] = self.busy.get(page, 0) + 1

    def _end(self, page):
        self.busy[page] = max(0, self.busy.get(page, 1) - 1)
        self.last_busy[page] = time.monotonic()

    def _asked(self, request, page):
        worker = bool(quiet(lambda: request.service_worker))
        navigation = not worker and bool(quiet(request.is_navigation_request))
        main = navigation and (page is None or quiet(lambda: request.frame == page.main_frame))
        here, before = self._page_address(page), self.document.get(page, "")
        if main:
            here = request.url
            if page:
                self.visit += 1
                self.visits[page] = self.visit
                self.document[page] = request.url
        asked = Asked(request.method, request.url, dict(request.headers), quiet(lambda: request.post_data_buffer),
                     request.resource_type, here, self._press_of(page), navigation, worker, "", request)
        asked.before = before
        return asked

    def _hop(self, hop):
        """The request a redirect leads to (see RedirectTap)."""
        page = hop["page"]
        self._begin(page)
        try:
            asked = Asked(hop["method"], hop["address"], hop["headers"], hop["body"], hop["resource_type"],
                          self._page_address(page), self._press_of(page), hop["resource_type"] == "document", False,
                          hop["came_from"], hop["request"])
            if asked.navigation and self.document.get(page) and page_name(self.document[page]) == page_name(hop["came_from"]):
                self.document[page] = asked.page = asked.address
            answer = self._answer(asked, page)
            return None if answer in (None, "browser") else answer
        except Exception as e:
            if not self.closed and not page.is_closed():
                self.store.lose(hop["address"], "The answer could not be saved.", hop["method"], "",
                                hop["resource_type"], _first_line(e))
            return None
        finally:
            self._end(page)

    def _follow(self, asked, page, target, first):
        """Follow a redirect ourselves, where the browser's own next step could not be caught."""
        status, headers, body = 502, [], b""
        for _ in range(20):
            same = first in (307, 308)             # these two ask for the very same request again
            method = asked.method if same or asked.method in ("GET", "HEAD") else "GET"
            asked = Asked(method, target, {k: v for k, v in asked.headers.items()
                                           if k != "cookie" and (same or k != "content-type")},
                          asked.body if same else None, asked.resource_type, asked.page, asked.press, asked.navigation, asked.in_worker,
                          asked.address, asked.request)
            got = self._answer(asked, page)
            if got in (None, "browser"):
                return 502, [], b""
            status, headers, body = got
            first = status
            on = header(headers, "location") if 300 <= status < 400 else ""
            if not on:
                break
            target = urljoin(target, on)
        return status, headers, body

    def _judge(self, asked):
        """The gate's decision, or None when there is no gate."""
        if self.gate is None:
            return None
        try:
            return self.gate.judge(asked)
        except Exception as e:                     # fails closed: when in doubt, nothing is sent
            return SimpleNamespace(allow=False, status=None, category="error", store=True, ticket=None,
                                   reason=f"the safety check itself failed ({_first_line(e)})")

    def _answer(self, asked, page):
        """(status, header list, body) for the page, None to refuse, or "browser"."""
        d = self._judge(asked)
        if d is not None and not d.allow:
            self.store.refuse(asked.method, asked.address, d.reason, asked.page, getattr(d, "category", ""), asked.press,
                              asked.body, asked.content_type)
            status = getattr(d, "status", None)
            if not status:
                return None
            origin = asked.headers.get("origin")
            return status, [("access-control-allow-origin", origin or "*")] + (
                [("access-control-allow-credentials", "true")] if origin else []), b""
        asked.keep = d is None or getattr(d, "store", True) is not False
        asked.ticket = getattr(d, "ticket", None)
        if asked.resource_type == "eventsource" and page is not None:
            return "browser"
        return self._paced(asked, lambda: self._ask_site(asked, page))

    def _paced(self, asked, send):
        """Ask the site, no faster than manners allows."""
        if self.manners is None:
            return send()
        ready = self.manners.before(asked, self._pause)
        if ready is not None:
            return ready
        try:
            return send()
        finally:
            self.manners.done(asked)

    def _ask_site(self, asked, page):
        wants = asked.headers.get("range", "")
        if asked.method == "GET":
            big = self.whole_file(asked) if self.whole_file else None
            if big is None:
                big = bool(wants) or asked.resource_type == "media" or bool(_BIG_NAMES.search(urlsplit(asked.address).path))
            if big:
                return self._answer_whole(asked, page, wants)
        return self._fetch(asked, page)

    def _headers_for_site(self, asked):
        h = {k: v for k, v in asked.headers.items() if k not in _SKIP_HEADERS and not k.startswith(":")}
        if "accept-language" not in h:
            langs = self.store.environment().get("languages")
            if langs:
                # the browser adds these itself, after the point where the handler sees the request
                h["accept-language"] = ",".join(f"{x};q={1 - i / 10:.1f}" if i else x for i, x in enumerate(langs[:9]))
        if asked.address.startswith("https:") and "sec-fetch-mode" not in h:
            h.update(_fetch_headers(asked))
        return h

    def _cookies(self, address):
        return "; ".join(f"{c['name']}={c['value']}" for c in quiet(self.context.cookies, address) or [])

    def _fetch(self, asked, page):
        address, host = reach(asked.address)
        h = self._headers_for_site(asked)
        if host:
            h["host"] = host
            h.setdefault("cookie", self._cookies(asked.address))
            if not h["cookie"]:
                del h["cookie"]
        more = {"data": bytes(asked.body)} if asked.body else {}
        try:
            r = self.context.request.fetch(address, method=asked.method, headers=h, max_redirects=0, fail_on_status_code=False,
                                           timeout=self.timeout * 1000, ignore_https_errors=not self.verify or None,
                                           max_retries=2 if asked.method in ("GET", "HEAD") else 0, **more)
        except Exception as e:
            why = _first_line(e)
            if self.closed or (page and page.is_closed()):
                return None
            if asked.method == "GET" and re.search(r"string longer|too large|toobig|heap|allocation", why, re.I):
                return self._answer_whole(asked, page, "")
            self._failed(asked, page, "The site took too long to answer." if "imeout" in why else "The site did not answer.", why)
            return None
        try:
            status = r.status
            headers = [(x["name"], x["value"]) for x in r.headers_array]
            body = b"" if asked.method == "HEAD" or status in (204, 304) or 300 <= status < 400 else r.body()
        finally:
            quiet(r.dispose)
        state = "none" if asked.method == "HEAD" or status in (204, 304) or 300 <= status < 400 else "complete"
        want = header(headers, "content-length")
        if state == "complete" and want.isdigit() and not header(headers, "content-encoding") and len(body) < int(want):
            state = "partial"
            self.store.lose(asked.address, "The site stopped in the middle of its answer.", asked.method, asked.page,
                            asked.resource_type, f"{len(body)} of {want} bytes")
        if self._again(asked, status, headers, body, None):
            return self._fetch(asked, page)
        self._keep(asked, page, status, headers, body, None, state)
        return status, headers, body

    def _again(self, asked, status, headers, body, sha):
        """The site said "too busy, come back later": wait as long as it says. True: ask once more."""
        wait = self.manners.after(asked, status, headers, body, sha) if self.manners is not None else None
        if wait is None:
            return False
        self._pause(wait)
        return not self.closed

    def _paid(self, asked, sha=None, size=0, why=""):
        """Settle the ticket of a counted download: paid when the file is complete, else given back."""
        ticket, asked.ticket = asked.ticket, None
        ledger = getattr(self.gate, "ledger", None)
        if ticket is not None and ledger is not None:
            quiet(ledger.commit, ticket, sha, size) if sha else quiet(ledger.refund, ticket, why)

    def _failed(self, asked, page, reason, detail):
        """The site itself gave no answer: remembered, so the copy fails in the same place and way."""
        self._paid(asked, why=reason)
        self.store.lose(asked.address, reason, asked.method, asked.page, asked.resource_type, detail)
        self.store.add_exchange(asked.method, asked.address, 0, (), None, request_headers=asked.headers,
                                request_body=asked.body, content_type=asked.content_type, page=asked.page,
                                resource_type=asked.resource_type, body_state="failed", visit=self.visits.get(page, 0),
                                press=asked.press)

    def _keep(self, asked, page, status, headers, body, sha, state, source="site"):
        if not asked.keep:                         # signing in: the page gets the answer, the copy does not
            self.store.note_secrets(asked.headers, headers, body)
            self.store.refuse(asked.method, asked.address, "Part of signing in. It worked, and was not kept.", asked.page,
                              "sign-in", asked.press, asked.body, asked.content_type)
            return None
        number = self.store.add_exchange(
            asked.method, asked.address, status, headers, body, body_sha=sha, request_headers=asked.headers,
            request_body=asked.body, content_type=asked.content_type, page=asked.page, resource_type=asked.resource_type,
            body_state=state, visit=self.visits.get(page, 0), source=source, press=asked.press)
        if page in self.learning:
            self.learning[page].append((asked.method, asked.address, asked.body, asked.content_type, number))
        row = self.store.exchange(number)
        good = status in (200, 206) and state in ("complete", "refetched")
        self._paid(asked, row["body"] if good else None, row["size"], "the file did not arrive complete")
        if self.gate is not None and hasattr(self.gate, "saw_answer"):
            quiet(self.gate.saw_answer, asked, status, dict(headers))
        return number

    # ------------------------------------------------------------------ big files, saved whole
    def _answer_whole(self, asked, page, wants):
        got = self._whole(asked, page)
        if got is None:
            return None
        status, headers, sha, size = got
        if status != 200 or sha is None:
            return status, headers, self.store.read_body(sha) if sha else b""
        return part_answer(self.store, headers, sha, size, wants, asked.resource_type == "media")

    def _whole(self, asked, page):
        """Save the whole file behind an address, once, and give (status, headers, sha, size)."""
        name = canon.strict_key("GET", asked.address)
        headers = self._headers_for_site(asked)
        if "cookie" not in headers:
            headers["cookie"] = self._cookies(asked.address)
        task = self.whole.get(name)                # nothing may come between this look and the next lines
        if task is None:
            task = self.whole[name] = self.pool.submit(self._download, asked.address, headers)
            fresh = True
        else:
            fresh = False
        try:
            status, headers, path, digest, size, whole = self._wait(task)
        except Exception as e:
            self.whole.pop(name, None)
            if not self.closed and fresh:
                self._failed(asked, page, "The file could not be saved whole.", _first_line(e))
            return None
        if fresh:
            if self._again(asked, status, headers, None, digest):
                if path is not None:
                    path.unlink(missing_ok=True)
                self.whole.pop(name, None)
                task.kept = None                   # whoever waits for this one asks the browser again
                return self._whole(asked, page)
            sha = None
            if path is not None:
                sha = self.store.add_body_file(path, digest)
            for c in [v for k, v in headers if k.lower() == "set-cookie"]:
                self._take_cookie(asked.address, c)
            if not whole:
                self.store.lose(asked.address, "The site stopped in the middle of the file.", "GET", asked.page,
                                asked.resource_type, f"{size} bytes arrived")
            self._keep(asked, page, status, headers, None, sha, ("refetched" if whole else "partial") if sha else "none")
            if status >= 300 or not whole:
                self.whole.pop(name, None)
            task.kept = (status, headers, sha, size)
        else:
            for _ in range(600):                   # whoever asked first is still putting it away
                if hasattr(task, "kept"):
                    break
                self._pause(0.05)
        return getattr(task, "kept", None)

    def _wait(self, future):
        """Wait for a thread while the browser's other requests keep being answered."""
        while not future.done():
            self._pause(0.03)
        return future.result()

    def _pause(self, seconds):
        self.context._sync(asyncio.sleep(seconds))

    def _download(self, address, headers):
        """In a thread: the file, a piece at a time, straight to disk."""
        to, host = reach(address)
        h = {k: v for k, v in headers.items() if v}
        h["accept-encoding"] = "identity"
        if host:
            h["host"] = host
        path, last = self.store.scratch(), None
        s = requests.Session()
        s.trust_env = urlsplit(to).hostname not in ("127.0.0.1", "localhost", "::1")
        digest, size, attempt = hashlib.sha256(), 0, 0
        with open(path, "wb") as f:
            while True:
                ask = {**h, "range": f"bytes={size}-"} if size else h
                try:
                    with s.get(to, headers=ask, stream=True, allow_redirects=False, timeout=(30, self.timeout),
                               verify=self.verify) as r:
                        if size and (r.status_code != 206 or not header(list(r.headers.items()), "content-range")
                                     .startswith(f"bytes {size}-")):
                            break                  # the site cannot carry on where it stopped
                        if not size:
                            first = r
                            raw = [(k, v) for k, v in r.raw.headers.items()]
                            want = r.headers.get("content-length", "")
                            want = int(want) if want.isdigit() and not r.headers.get("content-encoding") else None
                        if 300 <= r.status_code < 400:
                            f.close()
                            path.unlink(missing_ok=True)
                            return r.status_code, raw, None, None, 0, True
                        for block in r.iter_content(1 << 18):
                            if self.closed:
                                raise RuntimeError("the recording was stopped")
                            f.write(block)
                            digest.update(block)
                            size += len(block)
                    if want is None or size >= want:
                        break
                except requests.RequestException as e:
                    last = e
                    if not size and attempt >= 2:
                        raise
                attempt += 1
                if attempt > 5:
                    break
                time.sleep(min(attempt, 3))
        if not size and last is not None and want:
            raise last
        return first.status_code, raw, path, digest.hexdigest(), size, want is None or size >= want

    def _take_cookie(self, address, line):
        """Give the browser a cookie that came with a file it did not fetch itself."""
        name, _, rest = line.partition("=")
        value, *attrs = rest.split(";")
        c = {"name": name.strip(), "value": value.strip(), "url": address}
        for a in attrs:
            k, _, v = a.strip().partition("=")
            k = k.lower()
            if k == "httponly":
                c["httpOnly"] = True
            elif k == "domain" and v:
                c.pop("url", None)
                c["domain"] = "." + v.lstrip(".")
                c.setdefault("path", "/")
            elif k == "path" and v.startswith("/") and "domain" in c:
                c["path"] = v
        quiet(self.context.add_cookies, [c])

    def fetch_whole(self, address, headers=None, page="", resource_type="media"):
        """Save a big file by its address through the person's own session, asking the gate first.
        Returns the sha256 of the saved file, or None (then it is on the list of what was not saved)."""
        for _ in range(10):
            asked = Asked("GET", address, {k.lower(): v for k, v in (headers or {}).items()}, None, resource_type, page)
            d = self._judge(asked)
            if d is not None and not d.allow:
                self.store.refuse("GET", address, d.reason, page, getattr(d, "category", ""))
                return None
            asked.ticket = getattr(d, "ticket", None)
            got = self._paced(asked, lambda: self._whole(asked, None))
            if got is None:
                return None
            status, answer, sha, _size = got
            if 300 <= status < 400 and header(answer, "location"):
                address = urljoin(address, header(answer, "location"))
                continue
            if status != 200:
                self.store.lose(address, f"The site refused the file (answer {status}).", "GET", page, resource_type)
                return None
            return sha
        return None

    # ------------------------------------------------------------------ answers that bypass the handler
    def _response(self, response):
        """Answers made by the site's own service worker: the page's request never reaches _route."""
        if self.closed or not quiet(lambda: response.from_service_worker):
            return
        request = response.request
        page = self.tap.page_of(request)
        if not request.url.startswith("http"):
            return
        self._begin(page)
        try:
            asked = self._asked(request, page)
            status = response.status
            headers = [(h["name"], h["value"]) for h in response.headers_array()]
            body = b"" if 300 <= status < 400 else response.body()
            self._keep(asked, page, status, headers, body, None, "complete", source="worker")
        except Exception as e:
            if not (page and page.is_closed()):
                self.store.lose(request.url, "The site's own background worker answered, and the page moved on before "
                                "the answer could be kept.", request.method, self._page_address(page),
                                request.resource_type, _first_line(e))
        finally:
            self._end(page)

    # ------------------------------------------------------------------ event streams and worker sockets
    def _told(self, page, what, e):
        if self.closed:
            return
        if what == "Runtime.bindingCalled":
            return self._worker_socket(page, e)
        key = (page, e.get("requestId"))
        if what == "Network.responseReceived":
            if e.get("type") == "EventSource" and e["response"].get("status") == 200:
                r = e["response"]
                address = self._page_address(page)
                number = self.store.add_exchange("GET", r["url"], 200, [("content-type", "text/event-stream")] + [
                    (k, v) for k, v in r.get("headers", {}).items() if k.lower().startswith("access-control-")], b"",
                    page=address, resource_type="eventsource", body_state="stream", visit=self.visits.get(page, 0),
                    press=self._press_of(page))
                self.streams[key] = {"number": number, "text": [], "saved": 0}
        elif what == "Network.eventSourceMessageReceived" and key in self.streams:
            t = []
            if e.get("eventId"):
                t.append(f"id: {e['eventId']}")
            if e.get("eventName") and e["eventName"] != "message":
                t.append(f"event: {e['eventName']}")
            t += ["data: " + line for line in e.get("data", "").split("\n")]
            self.streams[key]["text"].append("\n".join(t) + "\n\n")
        elif what in ("Network.loadingFinished", "Network.loadingFailed") and key in self.streams:
            self._save_stream(self.streams.pop(key))

    def _save_stream(self, s):
        if len(s["text"]) == s["saved"]:
            return
        s["saved"] = len(s["text"])
        sha = self.store.add_body("".join(s["text"]), "text/event-stream")
        self.store.update_exchange(s["number"], body=sha, size=self.store.body_size(sha))

    def _worker_socket(self, page, e):
        try:
            m = json.loads(e["payload"])
        except (KeyError, ValueError):
            return
        key = (page, e.get("executionContextId"), m.get("id"))
        if "open" in m:
            self.worker_sockets[key] = self.store.add_socket(m["open"], self._page_address(page), visit=self.visits.get(page, 0))
        elif key in self.worker_sockets:
            if m.get("close"):
                self.store.end_socket(self.worker_sockets.pop(key))
            else:
                data = m["text"] if "text" in m else base64.b64decode(m.get("b64", ""))
                self.store.add_frame(self.worker_sockets[key], m["dir"], data, m.get("ms", 0))

    # ------------------------------------------------------------------ sockets
    def _socket(self, ws, page=None):
        """A WebSocket of a page: passed on to the site, with every message kept."""
        address, start = ws.url, time.monotonic()
        page = page or next((p for p in self.context.pages if self.busy.get(p)), None) or (self.context.pages or [None])[-1]
        here = self._page_address(page)
        number = self.store.add_socket(address, here, visit=self.visits.get(page, 0))
        site = ws.connect_to_server()

        def ms():
            return (time.monotonic() - start) * 1000

        def to_site(data):
            if self.gate is not None and hasattr(self.gate, "judge_socket"):
                try:
                    d = self.gate.judge_socket(address, data, page)
                    ok, why = d.allow, d.reason
                except Exception as e:
                    ok, why = False, f"the safety check itself failed ({_first_line(e)})"
                if not ok:
                    self.store.refuse("SOCKET", address, why, here, data[:200] if isinstance(data, str) else "", self._press_of(page))
                    return
            self.store.add_frame(number, "out", data, ms())
            site.send(data)

        def to_page(data):
            self.store.add_frame(number, "in", data, ms())
            ws.send(data)

        ws.on_message(to_site)
        site.on_message(to_page)
        # Closing is passed on by Playwright itself. Do not add on_close handlers: a socket closed without
        # a code (the usual case) makes Playwright 1.63 raise an error in whatever call is waiting.

    # ------------------------------------------------------------------ browser storage
    def _snapshot_storage(self):
        state = None
        for more in ({"indexed_db": True}, {}):
            state = quiet(self.context.storage_state, **more)
            if state:
                break
        if not state:
            return
        mapped = {urlsplit("//" + t).hostname for _, t in host_rules()}
        state["cookies"] = [c for c in state["cookies"] if c["domain"] not in mapped]
        session = (self.store.storage() or {}).get("sessionStorage") or {}
        for page in self.context.pages:
            for frame in page.frames:
                if frame.url.startswith("http"):
                    got = quiet(frame.evaluate, "() => [location.origin, {...sessionStorage}]")
                    if got and got[1]:
                        session[got[0]] = got[1]
        state["sessionStorage"] = session
        # sites seen earlier whose storage the browser has let go of since
        have = {o["origin"] for o in state.get("origins", [])}
        state.setdefault("origins", []).extend(o for o in self.store.storage().get("origins", []) if o["origin"] not in have)
        self.store.set_storage(state)

    # ------------------------------------------------------------------ learning what changes by itself
    def learn_volatile(self, address, timeout_ms=30000):
        """Open an address twice more in a page of its own and compare what it asks for: a parameter
        that differs between two loads of the same page says nothing about the answer. Returns
        [(family, field)] learned."""
        runs = []
        page = self.context.new_page()
        try:
            for _ in range(2):
                self.learning[page] = []
                quiet(page.goto, address, wait_until="load", timeout=timeout_ms)
                self.wait_quiet(page, timeout_ms=timeout_ms)
                runs.append(self.learning.pop(page))
        finally:
            self.learning.pop(page, None)
            quiet(page.close)
        return self.compare_loads(*runs)

    def compare_loads(self, first, second):
        """Two lists of (method, address, body, content_type, exchange number) from two loads of one page."""
        learned, groups = [], {}
        for side, run in enumerate((first, second)):
            for m, a, b, t, n in run:
                groups.setdefault(canon.address_family(m, a), ([], []))[side].append((canon.canonical_key(m, a, b, t), a, b, t, n))
        for family, (one, two) in groups.items():
            keys_one, keys_two = {x[0] for x in one}, {x[0] for x in two}
            left = [x for x in one if x[0] not in keys_two]
            right = [x for x in two if x[0] not in keys_one]
            for x in left:
                fx = canon.request_fields(x[1], x[2], x[3])
                options = []
                for y in right:
                    d = canon.differing_fields(fx, canon.request_fields(y[1], y[2], y[3]))
                    if d and "b:" not in d:
                        options.append((len(d), d, y))
                if not options:
                    continue
                _, names, y = min(options, key=lambda o: o[0])
                right.remove(y)
                ex, ey = self.store.exchange(x[4]), self.store.exchange(y[4])
                same = bool(ex and ey and ex["body"] == ey["body"])
                for field in names:
                    if not canon.is_credential(field[2:]):
                        self.store.learn_volatile(family, field, same)
                        learned.append((family, field))
        return learned


def part_answer(store, headers, sha, size, wants, media=False):
    """The answer to a request for a piece of a saved file: a real 206, or the whole file."""
    headers = [(k, v) for k, v in headers if k.lower() not in ("content-range", "accept-ranges", "content-length")]
    m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", wants or "")
    if not m or not (m[1] or m[2]):
        return 200, headers + [("accept-ranges", "bytes")], store.read_body(sha)
    if m[1]:
        start, end = int(m[1]), min(int(m[2]) + 1 if m[2] else size, size)
        if media and end - start > PIECE:
            end = start + PIECE                    # a player asks again for the next piece
    else:
        start, end = max(0, size - int(m[2])), size
    if start >= size or end <= start:
        return 416, [("content-range", f"bytes */{size}")], b""
    return 206, headers + [("accept-ranges", "bytes"), ("content-range", f"bytes {start}-{end - 1}/{size}")], \
        store.read_body(sha, start, end)


_DEST = {"document": "document", "stylesheet": "style", "image": "image", "media": "video", "font": "font",
         "script": "script", "manifest": "manifest", "texttrack": "track"}


def _fetch_headers(asked):
    """The headers in which the browser says what a request is for; sites may answer differently without."""
    top = asked.navigation and quiet(lambda: asked.frame.parent_frame) is None
    page = "" if top else asked.page
    referer = page or asked.headers.get("referer", "")
    a, b = urlsplit(asked.address), urlsplit(referer)
    if not referer:
        site = "none"
    elif (a.scheme, a.netloc) == (b.scheme, b.netloc):
        site = "same-origin"
    else:
        site = "same-site" if (a.hostname or "").split(".")[-2:] == (b.hostname or "").split(".")[-2:] else "cross-site"
    out = {"sec-fetch-dest": _DEST.get(asked.resource_type, "empty") if top or not asked.navigation else "iframe",
           "sec-fetch-mode": "navigate" if asked.navigation else "cors" if asked.headers.get("origin") or
           asked.resource_type in ("fetch", "xhr", "font") else "no-cors", "sec-fetch-site": site}
    if top:
        out["sec-fetch-user"] = "?1"
    return out


def _cookies_of(headers):
    return [(k, v) for k, v in headers if k.lower() == "set-cookie"]


def _first_line(e):
    return str(e).strip().split("\n")[0][:300]
