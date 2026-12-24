"""Answers a browser from a recorded copy, at the site's own addresses, with the network cut.

    browser = launch_browser(playwright, headless=True, offline=True)        (from wire.py)
    context = browser.new_context(**context_options(store))
    replay = answer_from_store(context, store)
    page = context.new_page(); page.goto("https://the-real-address/...")
    replay.misses        [Miss] asked for and not in the copy, that matter (page, data, picture, script, socket)
    replay.quiet         [Miss] asked for and not in the copy, that do not matter (statistics, prefetch, beacons)
    replay.held          [Miss] held back by the safety gate during capture, so rightly not in the copy
    replay.approximate   [Miss] answered with the nearest recording (only with nearest=True), and pictures
                         that were saved in another size than the one asked for
    replay.answered      how many requests were answered from the copy
    replay.reset()       empty those lists

    answer_from_store(context, store, nearest=False, clock=True, on_miss=None) -> Replay
        nearest   answer with the nearest recording when only learned changing parameters differ and the
                  recordings differ too; each such answer is listed in .approximate
        clock     the page's clock starts at the capture time and ticks from there
        on_miss   called with every Miss that matters, as it happens
    context_options(store, **more)       keyword arguments for browser.new_context()
    restore_storage(context, store)      for a context that could not be made with context_options()
    classify_miss(method, address, resource_type, headers) -> "document" | "data" | "picture" | "asset" | "socket" | "quiet"
    answer(store, method, address, headers, body, ...)    one answer without a browser (used by serve.py)

Miss is a namedtuple: kind, method, address, page, resource_type, why.
"""
import base64
import json
import re
import threading
from collections import namedtuple
from email.utils import parsedate_to_datetime
from html import escape
from urllib.parse import urljoin, urlsplit

from .canon import canonical_key
from .recorder import NO_LAST_MESSAGES_JS, part_answer
from .standins import AGAIN, CLOCK_MORE_JS, STREAMS_JS, service_worker_js, workers_of
from .store import page_name, variant_of
from .wire import SAY_JS, RedirectTap, header, launch_browser, offline_args, one_line_headers, quiet, stub_page  # noqa: F401

Miss = namedtuple("Miss", "kind method address page resource_type why")
Reply = namedtuple("Reply", "status headers body rung exchange")

# Counting and advertising services: nothing the person sees depends on them.
_STATISTICS = re.compile(
    r"(^|\.)(google-analytics|googletagmanager|googleadservices|googlesyndication|doubleclick|analytics|hotjar|segment|"
    r"mixpanel|amplitude|fullstory|clarity|newrelic|nr-data|sentry|bugsnag|datadoghq|browser-intake-datadoghq|heapanalytics|"
    r"heap|matomo|plausible|scorecardresearch|quantserve|criteo|taboola|outbrain|adsrvr|adnxs|rubiconproject|pubmatic|"
    r"optimizely|crazyegg|mouseflow|posthog|rollbar|logrocket|chartbeat|parsely|permutive|onetrust|cookielaw|bat\.bing|"
    r"px\.ads\.linkedin|snap\.licdn|connect\.facebook)\.(com|net|io|org|eu|ms|co)$", re.I)
_STATISTICS_PATH = re.compile(r"/(collect|beacon|pixel|telemetry|analytics|heartbeat|metrics|rum|csp-report|log-?events?)(/|$|\?|\.)", re.I)


def classify_miss(method, address, resource_type="", headers=None):
    headers = headers or {}
    if resource_type == "websocket":
        return "socket"
    purpose = headers.get("sec-purpose", "") + headers.get("purpose", "") + headers.get("x-moz", "")
    try:
        parts = urlsplit(address)
    except ValueError:
        parts = urlsplit("")
    if resource_type in ("ping", "beacon", "cspreport", "cspviolationreport", "prefetch", "preflight") or "prefetch" in purpose:
        return "quiet"
    if resource_type == "document":
        return "document"
    if _STATISTICS.search(parts.hostname or "") or (resource_type in ("fetch", "xhr", "image", "other")
                                                    and _STATISTICS_PATH.search(parts.path)):
        return "quiet"
    if parts.path.endswith("/favicon.ico"):
        return "quiet"
    if resource_type == "image":
        return "picture"
    if resource_type in ("fetch", "xhr", "eventsource") or method not in ("GET", "HEAD"):
        return "data"
    return "asset"


def context_options(store, **more):
    """The browser settings of the capture, so the site asks for the same pictures and texts again,
    and the storage it had. The site's own service worker never runs on the copy."""
    env = store.environment()
    out = {"service_workers": "block", "ignore_https_errors": True}
    if env.get("viewport"):
        out["viewport"] = {k: int(env["viewport"][k]) for k in ("width", "height")}
    if env.get("scale"):
        out["device_scale_factor"] = float(env["scale"])
    for theirs, ours in (("user_agent", "user_agent"), ("locale", "language"), ("timezone_id", "time_zone"),
                         ("color_scheme", "colour_scheme"), ("reduced_motion", "reduced_motion"), ("has_touch", "touch")):
        if env.get(ours):
            out[theirs] = env[ours]
    if out.get("timezone_id") in ("UTC", "Etc/Unknown"):
        out["timezone_id"] = "Etc/UTC"
    state = store.storage()
    if state:
        out["storage_state"] = {"cookies": _cookies(state), "origins": state.get("origins") or []}
    out.update(more)
    return out


def _cookies(state):
    """The saved cookies without their end date: on the copy they never run out."""
    keep = ("name", "value", "domain", "path", "httpOnly", "secure", "sameSite", "partitionKey")
    return [{**{k: c[k] for k in keep if k in c}, "expires": -1} for c in state.get("cookies") or []]


def restore_storage(context, store):
    """Cookies and localStorage for a context made without context_options() (a lasting profile).
    IndexedDB needs context_options()."""
    state = store.storage()
    if not state:
        return
    for c in _cookies(state):
        quiet(context.add_cookies, [c])
    local = {o["origin"]: {i["name"]: i["value"] for i in o.get("localStorage") or []} for o in state.get("origins") or []}
    if local:
        context.add_init_script(_FILL_JS % ("localStorage", _js(local), "localStorage"))


def _js(value):
    return json.dumps(value).replace("<", "\\u003c")


# Fills a page's storage the first time an origin is opened in a window, never over what is there.
_FILL_JS = """(() => { try { const s = self.%s, have = %s[location.origin], mark = '__cb_filled_%s';
  if (!have || sessionStorage.getItem(mark)) return; sessionStorage.setItem(mark, '1');
  for (const k in have) if (s.getItem(k) === null) s.setItem(k, have[k]); } catch (e) {} })();"""

# The clock starts at the capture time and ticks. Cookies the page sets itself never run out: the
# browser compares their end date with today's real date, not with the copy's.
_CLOCK_JS = """(() => { if (self.__cbClock) return;
  const R = Date, off = %d - R.now(), now = () => R.now() + off;
  Object.defineProperty(self, '__cbClock', {value: 1});
  class D extends R { constructor(...a) { a.length ? super(...a) : super(now()); } static now() { return now(); } }
  Object.defineProperty(D, 'name', {value: 'Date'});
  const F = new Proxy(D, {apply: () => new D().toString()});
  D.prototype.constructor = F; self.Date = F;
  try { const T = performance.timeOrigin; Object.defineProperty(performance, 'timeOrigin', {get: () => T + off}); } catch (e) {}
  if (self.Document) { const c = Object.getOwnPropertyDescriptor(Document.prototype, 'cookie');
    if (c && c.set) Object.defineProperty(Document.prototype, 'cookie', {...c, set(v) {
      v = String(v).replace(/;\\s*expires\\s*=\\s*([^;]*)/i, (m, d) => { const t = R.parse(d); return t > now() ? '' : '; expires=Thu, 01 Jan 1970 00:00:00 GMT'; });
      return c.set.call(this, v); }}); }
})();"""

# Inside a worker: sockets are played back by the program, which hears of them through __cbSay.
_WORKER_SOCKETS_JS = """(() => { if (self.__cbWS || !self.WebSocket) return; const all = self.__cbWS = {}; let n = 0; %SAY%
  const N = self.WebSocket;
  class WebSocket extends EventTarget {
    constructor(u, p) { super(); this.url = String(new URL(u, location.href)).replace(/^http/, 'ws'); this.readyState = 0; this.binaryType = 'blob';
      this.protocol = [].concat(p || [])[0] || ''; this.extensions = ''; this.bufferedAmount = 0; this.id = ++n; all[n] = this;
      say({id: n, open: this.url}); }
    __go(what, a) {
      if (what === 'open') { this.readyState = 1; return this.__fire(new Event('open')); }
      if (what === 'fail') { this.readyState = 3; this.__fire(new Event('error')); return this.__fire(new CloseEvent('close', {code: 1006})); }
      let d = a.text; if (d === undefined) { d = Uint8Array.from(atob(a.b64), c => c.charCodeAt(0)).buffer; if (this.binaryType === 'blob') d = new Blob([d]); }
      this.__fire(new MessageEvent('message', {data: d, origin: new URL(this.url).origin})); }
    __fire(e) { const f = this['on' + e.type]; if (typeof f === 'function') f.call(this, e); this.dispatchEvent(e); }
    send(d) { if (this.readyState !== 1) throw new DOMException('not open', 'InvalidStateError');
      if (typeof d === 'string') return say({id: this.id, text: d});
      const b = ArrayBuffer.isView(d) ? new Uint8Array(d.buffer, d.byteOffset, d.byteLength) : new Uint8Array(d); let s = ''; for (const c of b) s += String.fromCharCode(c);
      say({id: this.id, b64: btoa(s)}); }
    close(code) { if (this.readyState > 1) return; this.readyState = 3; setTimeout(() => this.__fire(new CloseEvent('close', {code: code || 1000, wasClean: true})), 0); }
  }
  for (const [k, v] of [['CONNECTING', 0], ['OPEN', 1], ['CLOSING', 2], ['CLOSED', 3]]) { WebSocket[k] = v; WebSocket.prototype[k] = v; }
  self.WebSocket = WebSocket; })();""".replace("%SAY%", SAY_JS)

_NOT_SAVED_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Not in this copy</title>
<style>body{font:17px/1.5 system-ui,sans-serif;max-width:34em;margin:12vh auto;padding:0 1.5em;color:#222}
code{background:#f2f2f2;padding:.1em .3em;overflow-wrap:anywhere}@media(prefers-color-scheme:dark){body{background:#181818;color:#ddd}code{background:#333}}</style>
<h1>This page is not in the copy</h1><p>It was not opened when the site was recorded, so there is nothing to show here.
Nothing was sent to the real site.</p><p><code>%s</code></p>"""


def _tidy_cookie(line, captured_ms):
    """A recorded Set-Cookie line without its end date, unless its purpose was to delete the cookie."""
    parts = [p.strip() for p in line.split(";")]
    keep = [parts[0]]
    for p in parts[1:]:
        k, _, v = p.partition("=")
        k = k.lower()
        if k == "max-age":
            if re.fullmatch(r"-?\d+", v) and int(v) <= 0:
                keep.append("Max-Age=0")
        elif k == "expires":
            try:
                if captured_ms and parsedate_to_datetime(v).timestamp() * 1000 <= captured_ms:
                    keep.append("Max-Age=0")
            except (TypeError, ValueError, OverflowError):
                pass
        else:
            keep.append(p)
    return "; ".join(keep)


def answer(store, method, address, headers=None, body=None, resource_type="", page="", nth=0, nearest=False):
    """One request answered from the copy: a Reply (rung "miss" and status 0 when it is not there)."""
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    content_type = headers.get("content-type", "")
    document = resource_type == "document" if resource_type else None
    got = store.find(method, address, body, content_type, page=page, nth=nth, document=document,
                     variant=variant_of(headers), nearest=nearest)
    x = got.exchange
    if x is None and document and method == "GET":
        entry = entry_document(store, address)
        if entry:
            got = store.find("GET", entry, document=True)
            x = got.exchange
    if x is None and resource_type == "image" and method == "GET":
        x = other_size(store, address)
        if x:
            got = got._replace(rung="size")
    if x is None:
        return Reply(0, [], b"", "miss", None)
    if not x["status"] or x["body_state"] in ("failed", "missing"):
        return Reply(0, [], b"", "failed", x)      # the real site gave no answer either
    captured = store.environment().get("capture_time")
    out = [(k, _tidy_cookie(v, captured) if k.lower() == "set-cookie" else v) for k, v in x["headers"]]
    if x["resource_type"] == "eventsource":
        played = _streams(store, x, page)
        if nth >= len(played) and (resource_type == "eventsource" or AGAIN in headers.get("accept", "")):
            return Reply(204, [], b"", got.rung, x)    # everything was played already: stop asking again
        x = played[min(nth, len(played) - 1)]
    if x["status"] == 200 and x["body"]:
        if headers.get("range"):
            status, out, data = part_answer(store, out, x["body"], x["size"], headers["range"], resource_type == "media")
            return Reply(status, out, data, got.rung, x)
        if method == "HEAD":
            return Reply(200, out, b"", got.rung, x)
    return Reply(x["status"], out, store.read_body(x["body"]) if x["body"] and method != "HEAD" else b"", got.rung, x)


def _streams(store, x, page):
    """The recordings of an event stream, one for each time a page connected to it: those of the visit
    that heard the most (a visit that was cut short heard only the beginning)."""
    rows = store.exchanges("key=? AND resource_type='eventsource' AND status=200", (x["key"],))
    here = page_name(page)
    rows = [r for r in rows if r["page"] == here] or rows
    visits = {}
    for r in rows:
        visits.setdefault((r["page"], r["visit"]), []).append(r)
    return max(visits.values(), key=lambda v: sum(r["size"] for r in v)) if visits else [x]


# The ways an address says how big a picture should be. A bare number ("photo-481.jpg") is not among
# them: that may well be another picture. For those the page itself is asked (see _SIZES_JS).
_SIZE_FIELD = re.compile(r"^(?:(?:w|h|width|height|s|sz|q|quality|dpr|imwidth|imheight|imw|wid|hei|cw|ch|mw|mh|maxwidth|maxheight)="
                         r"[\d.]+(?:px)?|(?:size|fit|crop|resize|format|fm|auto|rect|scale|strip|sharp|usm|zoom)=.*)$", re.I)
_SIZE_PART = re.compile(r"(?<![a-z0-9])(?:\d{2,4}x\d{2,4}|\d{3,4}w|\d{2,4}px|(?:w|h|width|height)[_=-]\d{2,4}|"
                        r"small|medium|large|thumb|thumbnail|xlarge|original|full)(?![a-z0-9])|"
                        r"(?<=[=/])s\d{2,4}(?:-[a-z]{1,2})*(?=/|$)|(?<=,)(?:q|dpr|c|f)_[\w.]+|(?<=/)(?:q|c|f)_[\w.]+(?=,)|@\d(?:\.\d)?x", re.I)


def _any_size(address):
    """(the address without what says how big the picture is, the biggest number in what was left out)."""
    p = urlsplit(address)
    fields = [f for f in p.query.split("&") if f]
    said = " ".join(f for f in fields if _SIZE_FIELD.match(f)) + " " + " ".join(_SIZE_PART.findall(p.path))
    path = re.sub(r"[-_/,]*#[-_/,#]*", "/", _SIZE_PART.sub("#", p.path)).replace("/.", ".")
    rest = "&".join(sorted(f for f in fields if not _SIZE_FIELD.match(f)))
    return (p.netloc.lower(), path, rest), max([int(n) for n in re.findall(r"\d+", said) if len(n) < 5] or [0])


def other_size(store, address, same=()):
    """The same picture as it was saved in another size: an exchange, or None. same: addresses that are
    known to be this picture in other sizes (a page's own srcset)."""
    name, want = _any_size(address)
    found = []
    for a in same:
        x = store.find("GET", a).exchange
        if x and x["status"] == 200 and x["body"]:
            found.append((max([int(n) for n in re.findall(r"\d+", a) if 1 < len(n) < 5] or [0]), x))
    if found:
        want = max([int(n) for n in re.findall(r"\d+", address) if 1 < len(n) < 5] or [0])
    elif not same:
        start = address.split("?")[0]
        start = start[:start.find("/", 8) + 1]
        for r in store.rows("SELECT id, address FROM exchanges WHERE resource_type='image' AND status=200 AND body<>'' "
                            "AND substr(address, 1, ?)=?", (len(start), start)):
            n, size = _any_size(r["address"])
            if n == name:
                found.append((size, store.exchange(r["id"])))
    if not found:
        return None
    bigger = [f for f in found if f[0] >= want]    # shrinking a big one looks better than blowing up a small one
    return min(bigger, key=lambda f: f[0])[1] if bigger else max(found, key=lambda f: f[0])[1]


# The other sizes a page itself offers for one of its pictures.
_SIZES_JS = """u => { const out = new Set(), of = s => (s || '').split(/,\\s+|\\s+\\S+,\\s*/).map(x => x.trim().split(/\\s+/)[0]).filter(Boolean)
    .map(x => { try { return new URL(x, document.baseURI).href; } catch (e) { return ''; } });
  for (const i of document.querySelectorAll('img')) { const all = [i.src, ...of(i.srcset)];
    if (i.parentElement && i.parentElement.tagName === 'PICTURE') for (const s of i.parentElement.querySelectorAll('source')) all.push(...of(s.srcset));
    if (all.includes(u) || i.currentSrc === u) all.forEach(a => a && a !== u && out.add(a)); }
  return [...out]; }"""


def entry_document(store, address):
    """For an address the site's own script makes up (a "page" that was never loaded as one): the page
    that was really loaded and then showed it. None when the site does not work that way."""
    name = page_name(address)
    row = store.rows("SELECT document FROM pages WHERE address=? AND document<>'' AND document<>address", (name,))
    if row:
        return row[0]["document"]
    p = urlsplit(address)
    origin = f"{p.scheme}://{p.netloc}".lower() + "/"
    routes = [r for r in store.rows("SELECT address, document FROM pages WHERE how='in-app' AND document<>''")
              if r["address"].lower().startswith(origin)]
    if not routes:
        return None
    # an address nobody visited: only when it lies next to one the app made up, or the whole site is one app
    first = p.path.strip("/").split("/")[0]
    for r in routes:
        if first and urlsplit(r["address"]).path.strip("/").split("/")[0] == first:
            return r["document"]
    pages = store.rows("SELECT DISTINCT body FROM exchanges WHERE resource_type='document' AND status=200 AND page=address "
                       "AND substr(lower(address), 1, ?)=?", (len(origin), origin))
    return routes[0]["document"] if len(pages) == 1 else None


class Replay:
    def __init__(self, context, store, nearest=False, clock=True, on_miss=None):
        self.context, self.store, self.nearest, self.on_miss = context, store, nearest, on_miss
        self.lock = threading.Lock()
        self.reset()
        self.asked, self.visit = {}, {}
        self.worker_sockets = {}
        when = store.environment().get("capture_time")
        prologue = _CLOCK_JS % int(when) + CLOCK_MORE_JS if clock and when else ""
        if prologue:
            context.add_init_script(prologue)
        context.add_init_script(service_worker_js(workers_of(store)))
        prologue += STREAMS_JS
        context.add_init_script(STREAMS_JS)
        context.add_init_script(NO_LAST_MESSAGES_JS)
        session = store.storage().get("sessionStorage")
        if session:
            context.add_init_script(_FILL_JS % ("sessionStorage", _js(session), "sessionStorage"))
        self.tap = RedirectTap(context, self._hop, prologue=prologue + _WORKER_SOCKETS_JS, binding="__cbSay",
                               on_message=self._told)
        context.route("**/*", self._route)
        context.route_web_socket(re.compile(".*"), self._socket)

    def reset(self):
        self.misses, self.quiet, self.held, self.approximate, self.failed = [], [], [], [], []
        self.answered = 0

    def summary(self):
        return {"answered": self.answered, "misses": len(self.misses), "approximate": len(self.approximate),
                "held": len(self.held), "quiet": len(self.quiet), "failed_live_too": len(self.failed)}

    # ---- one request
    def _route(self, route):
        request = route.request
        if not request.url.startswith(("http://", "https://")):
            return quiet(route.fallback)
        if self.tap.worker_note(request.url):
            return quiet(route.fulfill, status=204, body="")
        try:
            page, can_follow = self.tap.page_of(request), self.tap.ready(request)
            navigation = bool(quiet(request.is_navigation_request))
            if navigation and (page is None or quiet(lambda: request.frame == page.main_frame)):
                self.visit[page] = self.visit.get(page, 0) + 1
                here = request.url
            else:
                here = quiet(lambda: page.url) or ""
            got = self._answer(request.method, request.url, dict(request.headers), quiet(lambda: request.post_data_buffer),
                               request.resource_type, page, here)
            if got is None:
                return route.abort("blockedbyclient")
            status, headers, body = got
            target = header(headers, "location") if 300 <= status < 400 else ""
            if target:
                target = urljoin(request.url, target)
                if can_follow:
                    self.tap.expect(request, target)
                elif navigation:
                    status, body = 200, stub_page(target)
                    headers = [(k, v) for k, v in headers if k.lower() == "set-cookie"] + [("content-type", "text/html")]
                else:
                    status, headers, body = self._follow(request, page, here, target)
            body = self.tap.for_worker(request.url, status, headers, body)
            route.fulfill(status=status, headers=one_line_headers(headers), body=body or b"")
        except Exception as e:                     # refused, never passed on
            if "closed" not in str(e).lower():
                self._note(self.misses, "data", request.method, request.url, "", request.resource_type,
                           f"the copy could not answer: {str(e).splitlines()[0][:200] if str(e) else type(e).__name__}")
            quiet(route.abort)

    def _hop(self, hop):
        return self._answer(hop["method"], hop["address"], hop["headers"], hop["body"], hop["resource_type"], hop["page"],
                            quiet(lambda: hop["page"].url) or "")

    def _follow(self, request, page, here, target):
        got = (502, [], b"")
        for _ in range(20):
            got = self._answer("GET", target, {}, None, request.resource_type, page, here) or (502, [], b"")
            on = header(got[1], "location") if 300 <= got[0] < 400 else ""
            if not on:
                break
            target = urljoin(target, on)
        return got

    def _answer(self, method, address, headers, body, kind, page, here):
        times = (page, self.visit.get(page, 0), canonical_key(method, address, body, headers.get("content-type", "")))
        nth = 0 if headers.get("range") else self.asked.get(times, 0)
        r = answer(self.store, method, address, headers, body, kind, here, nth, self.nearest)
        self.asked[times] = nth + 1
        if r.rung == "failed":
            self._note(self.failed, "failed", method, address, here, kind, "the site did not answer this either")
            return None
        if r.rung == "miss" and kind == "image" and page is not None:
            same = quiet(page.evaluate, _SIZES_JS, address) if page.url.startswith("http") else None
            x = other_size(self.store, address, same) if same else None
            if x:
                r = Reply(200, x["headers"], self.store.read_body(x["body"]), "size", x)
        if r.rung == "miss":
            return self._missed(method, address, headers, body, kind, here)
        with self.lock:
            self.answered += 1
        if r.rung == "nearest":
            self._note(self.approximate, "approximate", method, address, here, kind, "answered with a similar recording")
        if r.rung == "size":
            self._note(self.approximate, "picture", method, address, here, kind, "shown in another size")
        return r.status, r.headers, r.body

    def _missed(self, method, address, headers, body, kind, here):
        what = classify_miss(method, address, kind, headers)
        if self.store.was_refused(method, address, body, headers.get("content-type", "")):
            self._note(self.held, "held", method, address, here, kind, "held back by the safety check during capture")
            return None
        if what == "quiet":
            self._note(self.quiet, what, method, address, here, kind, "")
            return 204, [("access-control-allow-origin", headers.get("origin", "*")),
                         ("access-control-allow-credentials", "true")], b""
        self._note(self.misses, what, method, address, here, kind, "not in the copy")
        if what == "document":
            return 404, [("content-type", "text/html; charset=utf-8"), ("x-cerebro", "not-saved")], \
                (_NOT_SAVED_PAGE % escape(address)).encode()
        return None

    def _note(self, where, *what):
        m = Miss(*what)
        with self.lock:
            where.append(m)
        if where is self.misses and self.on_miss:
            quiet(self.on_miss, m)

    # ---- sockets
    def _talk(self, address, page):
        """The recorded conversation to play for a new socket: the first one not played yet."""
        all_ = self.store.sockets(address)
        if not all_:
            self._note(self.misses, "socket", "SOCKET", address, page, "websocket", "not in the copy")
            return None
        here = page_name(page)
        mine = [s for s in all_ if s["page"] == here] or all_
        n = self.asked.get(("socket", page, address), 0)
        self.asked[("socket", page, address)] = n + 1
        return Talk(mine[min(n, len(mine) - 1)]["frames"], mine)

    def _socket(self, ws):
        page = next((p.url for p in reversed(self.context.pages)), "")
        talk = self._talk(ws.url, page)
        if talk is None:
            if self.store.was_refused("SOCKET", ws.url):
                self.misses.pop()
            ws.close(code=1001, reason="not in this copy")
            return
        ws.on_message(lambda data: [ws.send(d) for d in self._reply(talk, data, ws.url, page)])
        for d in talk.opening():
            ws.send(d)

    def _reply(self, talk, data, address, page):
        got = talk.reply(data)
        if got is None:
            shown = data if isinstance(data, str) else f"{len(data)} bytes"
            self._note(self.misses, "socket", "SOCKET", address, page, "websocket", f"a message not in the copy: {shown[:120]}")
            return []
        if talk.guessed:
            talk.guessed = False
            self._note(self.approximate, "socket", "SOCKET", address, page, "websocket", "answered with a similar recording")
        return got

    def _told(self, page, what, e):
        """A socket opened inside a worker (see _WORKER_SOCKETS_JS)."""
        if what != "Runtime.bindingCalled":
            return
        m = json.loads(e["payload"])
        say = e["_reply"]
        key = (page, e.get("executionContextId"), m["id"])

        def push(d):
            a = {"text": d} if isinstance(d, str) else {"b64": base64.b64encode(d).decode()}
            say(f"self.__cbWS[{int(m['id'])}].__go('message', {_js(a)})")
        if "open" in m:
            talk = self._talk(m["open"], quiet(lambda: page.url) or "")
            if talk is None:
                return say(f"self.__cbWS[{int(m['id'])}].__go('fail')")
            self.worker_sockets[key] = (talk, m["open"])
            say(f"self.__cbWS[{int(m['id'])}].__go('open')")
            for d in talk.opening():
                push(d)
        elif key in self.worker_sockets:
            talk, address = self.worker_sockets[key]
            for d in self._reply(talk, m["text"] if "text" in m else base64.b64decode(m["b64"]), address, quiet(lambda: page.url) or ""):
                push(d)


class Talk:
    """A recorded socket conversation. Each message of the page is found among the recorded ones, and
    what the site sent after that one is sent again. Messages often carry the time or a number made up
    on the spot: those may differ, and are put into the recorded answers as the page expects them."""

    def __init__(self, frames, others=()):
        self.frames, self.others = frames, [s["frames"] for s in others]
        self.used, self.now = set(), {}            # now: a made-up value when recorded -> the page's present one
        self.guessed = False                       # the last answer was one of several that differ

    @staticmethod
    def _after(frames, i):
        out = []
        for direction, data, _ms in frames[i:]:
            if direction == "out":
                break
            out.append(data)
        return out

    @staticmethod
    def _parsed(text):
        """The value in a message like {"a": 1} or 42["a", 1], with what stands before it."""
        m = re.match(r"([^\[{]{0,24})([\[{].*)\Z", text, re.S) if isinstance(text, str) else None
        try:
            return (m[1], json.loads(m[2])) if m else None
        except ValueError:
            return None

    @classmethod
    def _same(cls, a, b):
        return a == b or (cls._parsed(a) is not None and cls._parsed(a) == cls._parsed(b))

    @classmethod
    def _alike(cls, a, b):
        """{recorded value: present value} when the two differ only in times and made-up numbers, or None."""
        one, two, swaps = cls._parsed(a), cls._parsed(b), {}

        def walk(x, y):
            if x == y and type(x) is type(y):
                return True
            if isinstance(x, dict) and isinstance(y, dict):
                return x.keys() == y.keys() and all(walk(x[k], y[k]) for k in x)
            if isinstance(x, list) and isinstance(y, list):
                return len(x) == len(y) and all(map(walk, x, y))
            if _made_up(x) and _made_up(y) and isinstance(x, str) == isinstance(y, str):
                swaps[str(x)] = str(y)
                return True
            return False
        return swaps if one and two and one[0] == two[0] and walk(one[1], two[1]) else None

    def _give(self, frames, i):
        out = self._after(frames, i)
        for old, new in self.now.items():
            out = [d.replace(old, new) if isinstance(d, str) else d for d in out]
        return out

    def opening(self):
        return self._after(self.frames, 0)

    def reply(self, data):
        self.guessed = False
        for again in (False, True):                # a message sent twice gets its second answer, then the last
            for i, (direction, d, _ms) in enumerate(self.frames):
                if direction == "out" and (again or i not in self.used) and self._same(d, data):
                    self.used.add(i)
                    return self._give(self.frames, i + 1)
        for frames in self.others:
            for i, (direction, d, _ms) in enumerate(frames):
                if direction == "out" and self._same(d, data):
                    return self._give(frames, i + 1)
        near = [(frames is not self.frames or i in self.used, n, i, frames, swaps)
                for n, frames in enumerate([self.frames] + self.others) for i, (direction, d, _ms) in enumerate(frames)
                if direction == "out" for swaps in [self._alike(d, data)] if swaps is not None]
        if not near:
            return None
        late, _, i, frames, swaps = min(near, key=lambda c: c[:3])
        if frames is self.frames:
            self.used.add(i)
        mine = self._after(frames, i + 1)
        self.guessed = late and any(not self._equal(mine, self._after(c[3], c[2] + 1)) for c in near)
        self.now.update(swaps)
        return self._give(frames, i + 1)

    @classmethod
    def _equal(cls, a, b):
        return len(a) == len(b) and all(x == y or cls._alike(x, y) is not None for x, y in zip(a, b))


def _made_up(v):
    """A time, or a number or name made up on the spot: it is different every time a page is opened.
    Strict on purpose: "lesson-12" and "lesson-13" are two different things."""
    if isinstance(v, bool) or v is None:
        return False
    if isinstance(v, str) and re.fullmatch(r"\d{10,16}", v):
        v = int(v)
    if isinstance(v, (int, float)):                # seconds, thousandths or millionths since 1970; or 0.123456
        return v != int(v) or any(1.4e9 * k < v < 2.6e9 * k for k in (1, 1e3, 1e6))
    if not isinstance(v, str):
        return False
    if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f-]{27}|\d{4}-\d\d-\d\dT[\d:.]+(Z|[+-][\d:]+)?", v, re.I):
        return True
    turns = len(re.findall(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", v, re.I))
    return bool(re.fullmatch(r"[\w-]{8,64}", v)) and turns >= 4


def answer_from_store(context, store, nearest=False, clock=True, on_miss=None):
    """Answer everything this browser context asks for from the copy. See the top of this file."""
    return Replay(context, store, nearest, clock, on_miss)
