"""Small shared pieces between the browser and the engine (used by recorder.py and replay_core.py).

    launch_browser(playwright, headless=True, offline=False, args=(), **more)   start the right browser
    host_rules()                     [(pattern, target)] from CEREBRO_HOST_RULES (tests only)
    reach(address)                   (address to connect to, Host header or None) for traffic outside the browser
    online_args(), offline_args()    the start-up switches alone, for launch_persistent_context
    one_line_headers(header_list)    [(name, value)] -> the dict Playwright's fulfill() wants
    header(header_list, name)        one header's value, or ""
    RedirectTap(context, answer, prologue)   answers the requests a redirect leads to (see the class)

Why RedirectTap exists: when a route handler answers with a redirect, the browser goes straight on
to the new address and the route handler is never asked about it. Left alone, that request would
reach the real site unrecorded and unchecked during capture, and miss the store at replay.
"""
import base64
import fnmatch
import itertools
import json
import os
import re
import time
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

# Only this engine may talk to the browser about the answer's length and packing: bodies are stored unpacked.
_NOT_REPLAYED = {"content-encoding", "content-length", "transfer-encoding", "connection", "keep-alive",
                 "trailer", "upgrade", "alt-svc", "strict-transport-security", "public-key-pins", "nel", "report-to"}


# A page answered by our handler counts as "from the internet", and the browser would then refuse its live
# connections to a site on the local network (a school or office server). Only the last --disable-features
# on the command line counts, so the ones Playwright itself sets are repeated here.
_LOCAL_SITES = "--disable-features=" + ",".join((
    "LocalNetworkAccessChecks", "LocalNetworkAccessChecksWebSockets", "LocalNetworkAccessChecksWebRTC",
    "BlockInsecurePrivateNetworkRequests", "AvoidUnnecessaryBeforeUnloadCheckSync", "DestroyProfileOnBrowserClose",
    "DialMediaRouteProvider", "GlobalMediaControls", "HttpsUpgrades", "LensOverlay", "MediaRouter", "PaintHolding",
    "ThirdPartyStoragePartitioning", "BlockOriginHeaderModificationOnRedirect", "Translate", "AutoDeElevate",
    "OptimizationHints", "msForceBrowserSignIn", "msEdgeUpdateLaunchServicesPreferredVersion"))


def host_rules():
    """Tests only: 'MAP lessons.test 127.0.0.1:18300, MAP *.cdn.test 127.0.0.1:18301' as a list."""
    out = []
    for part in os.environ.get("CEREBRO_HOST_RULES", "").split(","):
        w = part.split()
        if len(w) == 3 and w[0].upper() == "MAP":
            out.append((w[1].lower(), w[2]))
    return out


def reach(address):
    """The address to connect to from outside the browser, and the Host header that goes with it.
    The two differ only in tests, where made-up host names stand for a local server."""
    rules = host_rules()
    if not rules:
        return address, None
    p = urlsplit(address)
    host = (p.hostname or "").lower()
    port = p.port or (443 if p.scheme in ("https", "wss") else 80)
    for pattern, target in rules:
        want, _, want_port = pattern.partition(":")
        if want_port and str(port) != want_port or not fnmatch.fnmatchcase(host, want):
            continue
        if target.startswith("~"):
            return address, None
        if ":" not in target:
            target += f":{port}"
        return urlunsplit((p.scheme, target, p.path, p.query, "")), p.netloc.rpartition("@")[2]
    return address, None


def launch_browser(playwright, headless=True, offline=False, args=(), **more):
    """Start the browser. offline=True cuts the network at its root: no name can be looked up and no
    proxy is used, so nothing can leave even if a request slipped past every handler."""
    more = dict(more)
    if os.environ.get("CEREBRO_BROWSER"):
        more.setdefault("executable_path", os.environ["CEREBRO_BROWSER"])
    flags = list(args) + (offline_args() if offline else online_args())
    return playwright.chromium.launch(headless=headless, args=flags, **more)


def online_args():
    """The start-up switches for recording (also for launch_persistent_context)."""
    flags = [_LOCAL_SITES]
    if os.environ.get("CEREBRO_HOST_RULES"):
        flags += ["--host-resolver-rules=" + os.environ["CEREBRO_HOST_RULES"], "--no-proxy-server"]
    return flags


def offline_args():
    """The start-up switches that leave the browser no way out."""
    return ["--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND", "--disable-background-networking",
            "--dns-prefetch-disable", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]


def header(header_list, name):
    name = name.lower()
    for k, v in header_list or ():
        if k.lower() == name:
            return v
    return ""


def one_line_headers(header_list):
    """Headers as a dict, the way fulfill() takes them: cookies one per line, other repeats joined."""
    out = {}
    for k, v in header_list or ():
        k = k.lower()
        if k in _NOT_REPLAYED or k.startswith(":"):
            continue
        v = re.sub(r"[\r\n]+", " ", str(v))
        out[k] = out[k] + ("\n" if k == "set-cookie" else ", ") + v if k in out else v
    return out


def quiet(call, *a, **k):
    """Do something to a page that may be gone by now; None when it is."""
    try:
        return call(*a, **k)
    except Exception:
        return None


STUB = """<!doctype html><meta charset="utf-8"><title></title><script>location.replace(%s)</script>"""


def stub_page(target):
    """A page that goes straight on to another address: used where a redirect cannot be followed up
    (the first page of a new window), so the next address comes through the front door."""
    return STUB % json.dumps(target).replace("</", "<\\/")


# Nothing in a request says that a script is meant for a worker, and a worker may be running before the
# browser's debugger has a say. So the page's "new Worker(address)" first tells the address to the
# program, with a request that never leaves the browser and is waited for.
_WORKER_NOTE = "/__cerebro_worker?u="
_WORKER_HOOK_JS = """(() => { if (self.__cbWorkerHook) return; Object.defineProperty(self, '__cbWorkerHook', {value: 1});
  for (const n of ['Worker', 'SharedWorker']) { const W = self[n]; if (!W) continue;
    self[n] = new Proxy(W, {construct(t, a, nt) { try {
      const u = new URL(String(a[0]), self.document ? document.baseURI : location.href);
      if (/^https?:$/.test(u.protocol) && location.origin !== 'null') { const x = new XMLHttpRequest();
        x.open('GET', location.origin + '%s' + encodeURIComponent(u.href.split('#')[0]), false); x.send(); }
    } catch (e) {} return Reflect.construct(t, a, nt); }}); } })();""" % _WORKER_NOTE

# How a worker's prologue talks to the program: say({...}). The way out may open a moment later.
SAY_JS = """const waiting = [], pump = () => { if (!self.__cbSay) return setTimeout(pump, 10);
    while (waiting.length) self.__cbSay(waiting.shift()); }, say = o => { waiting.push(JSON.stringify(o)); pump(); };"""


class RedirectTap:
    """Catches the request a redirect leads to, wherever it starts: page, frame of another site, or
    worker.

        tap = RedirectTap(context, answer, prologue="")
        tap.ready(request)               can a redirect given to this request be followed up?
        tap.expect(request, target)      call BEFORE fulfilling the redirect
        answer(hop) -> (status, header_list, body) or None to refuse

    hop is a dict: address, method, headers, body, came_from, page, resource_type, and request (the
    Playwright request that was redirected in the first place).
    prologue is JavaScript run in every worker before its first line (pages use add_init_script).
    tap.worker_note(address)         True for the hook's own request: answer it with an empty 204
    tap.for_worker(address, status, headers, body)   the body with the prologue before it, when this
                                     script is about to run in a worker
    on_message(page, event, params) receives other browser messages asked for with domains=(...).
    """

    def __init__(self, context, answer, prologue="", domains=(), on_message=None, binding=None, on_new_page=None):
        self.context, self.answer, self.prologue = context, answer, prologue
        self.domains, self.on_message, self.binding = tuple(domains), on_message, binding
        self.patterns, self.pages, self.kids, self.origin, self.sure = [], {}, {}, {}, {}
        self.ids, self.worker_scripts = itertools.count(1), set()
        if prologue:
            self.prologue = _WORKER_HOOK_JS + prologue
            context.add_init_script(_WORKER_HOOK_JS)
        context.on("page", self._page)
        for p in context.pages:
            self._page(p)
            self.sure[p] = 0
        # context.new_page() returns before the "page" handler has finished: wait for the tap, so
        # that even the very first address of the new page can be a redirect.
        plain = context.new_page

        def new_page(*a, **k):
            page = plain(*a, **k)
            self._page(page)
            self.sure[page] = 0                    # nothing can have been asked for yet
            if on_new_page:
                on_new_page(page)
            return page
        quiet(setattr, context, "new_page", new_page)

    # ---- one page, with its frames and workers
    def _page(self, page):
        if page in self.pages:
            for _ in range(200):                   # the other call is still busy with it
                if self.pages.get(page) or page.is_closed():
                    return
                quiet(page.wait_for_timeout, 10)
            return
        self.pages[page] = None
        try:
            s = self.context.new_cdp_session(page)
            s.on("Fetch.requestPaused", lambda e: self._paused(page, None, e))
            s.on("Target.attachedToTarget", lambda e: self._child(page, None, e))
            s.on("Target.receivedMessageFromTarget", lambda e: self._message(page, None, e))
            for d in self.domains:
                s.on(d, lambda e, d=d: self.on_message and self.on_message(page, d, e))
            if any(d.startswith("Network.") for d in self.domains):
                s.send("Network.enable")
            s.send("Fetch.enable", {"patterns": self._wanted()})
            s.send("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": False})
            self.pages[page] = s
            self.sure.setdefault(page, time.monotonic() + 3)
            page.once("close", lambda *_: [d.pop(page, None) for d in (self.pages, self.kids, self.sure)])
        except Exception:
            self.pages.pop(page, None)             # closed already

    def _wanted(self):
        # a pattern that matches nothing keeps the tap in place for requests under way
        return [{"urlPattern": "https://nothing.invalid/"}] + [
            {"urlPattern": re.sub(r"([*?\\])", r"\\\1", a)} for a in self.patterns[-300:]]

    def _say(self, page, path, method, params=None):
        """Send a command to the page (path None) or to one of its frames or workers."""
        s = self.pages.get(page)
        if not s:
            return
        for sid in reversed(path or ()):
            message = json.dumps({"id": next(self.ids), "method": method, "params": params or {}})
            method, params = "Target.sendMessageToTarget", {"sessionId": sid, "message": message}
        quiet(s.send, method, params or {})

    def _child(self, page, path, e):
        kid = (path or ()) + (e["sessionId"],)
        kind = e["targetInfo"]["type"]
        self.kids.setdefault(page, {})[kid] = kind
        self._say(page, kid, "Fetch.enable", {"patterns": self._wanted()})
        self._say(page, kid, "Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": False})
        if any(d.startswith("Network.") for d in self.domains):
            self._say(page, kid, "Network.enable")
        if kind in ("worker", "shared_worker"):
            if self.binding:
                self._say(page, kid, "Runtime.enable")
                self._say(page, kid, "Runtime.addBinding", {"name": self.binding})
            if self.prologue:
                self._say(page, kid, "Runtime.evaluate", {"expression": self.prologue})
        self._say(page, kid, "Runtime.runIfWaitingForDebugger")

    def _message(self, page, path, e):
        kid = (path or ()) + (e["sessionId"],)
        try:
            m = json.loads(e["message"])
        except ValueError:
            return
        what, params = m.get("method"), m.get("params") or {}
        if what == "Fetch.requestPaused":
            self._paused(page, kid, params)
        elif what == "Target.attachedToTarget":
            self._child(page, kid, params)
        elif what == "Target.receivedMessageFromTarget":
            self._message(page, kid, params)
        elif what == "Target.detachedFromTarget":
            self.kids.get(page, {}).pop(kid + (params.get("sessionId"),), None)
        elif what == "Runtime.bindingCalled" and self.on_message:
            self.on_message(page, what, {**params, "_reply": lambda js: self._say(page, kid, "Runtime.evaluate",
                                                                                  {"expression": js})})
        elif what in self.domains and self.on_message:
            self.on_message(page, what, params)

    def worker_note(self, address):
        _, found, told = address.partition(_WORKER_NOTE)
        if found:
            self.worker_scripts.add(unquote(told))
        return bool(found)

    def for_worker(self, address, status, headers, body):
        if not self.prologue or address.split("#")[0] not in self.worker_scripts:
            return body
        if 300 <= status < 400 and header(headers, "location"):
            self.worker_scripts.add(urljoin(address, header(headers, "location")).split("#")[0])
        if status != 200:
            return body
        strict = b'"use strict";' if re.match(rb"""\s*(?:/\*.*?\*/\s*|//[^\n]*\n\s*)*["']use strict["']""", body or b"", re.S) else b""
        return strict + self.prologue.encode("utf-8") + b"\n" + (body or b"")

    # ---- redirects
    def page_of(self, request):
        """The page a request belongs to, or None (the first address of a new window, a service worker)."""
        try:
            return request.frame.page
        except Exception:
            return None

    def ready(self, request):
        """Can a redirect be followed up? Ask as soon as the request comes in: a window the site opened
        itself is asking for its first page before the tap is in place, and such a request stays out of
        reach however long its answer takes."""
        page = self.page_of(request)
        return bool(page and self.pages.get(page) and time.monotonic() >= self.sure.get(page, 1e18))

    def expect(self, request, target, came_from=""):
        """The browser is about to be sent on to target."""
        self._expect(target, came_from or request.url, request.resource_type, request)

    def _expect(self, target, came_from, kind, request):
        target = target.split("#")[0]
        self.origin[target] = (came_from, kind, request)
        if target in self.patterns:
            return
        self.patterns.append(target)
        for pg in list(self.pages):
            self._say(pg, None, "Fetch.enable", {"patterns": self._wanted()})
            for kid in list(self.kids.get(pg, {})):
                self._say(pg, kid, "Fetch.enable", {"patterns": self._wanted()})

    def _paused(self, page, path, e):
        rid, r = e["requestId"], e["request"]
        if not e.get("redirectedRequestId"):       # an ordinary request to the same address: the route handler's
            return self._say(page, path, "Fetch.continueRequest", {"requestId": rid})
        address = r["url"]
        came, kind, first = self.origin.get(address, ("", "", None))
        body = None
        if r.get("postDataEntries"):
            body = b"".join(base64.b64decode(x.get("bytes") or "") for x in r["postDataEntries"])
        elif r.get("postData") is not None:
            body = r["postData"].encode("utf-8", "surrogateescape")
        hop = {"address": address, "method": r.get("method", "GET"), "body": body, "came_from": came, "page": page, "request": first,
               "headers": {k.lower(): v for k, v in (r.get("headers") or {}).items()},
               "resource_type": kind or (e.get("resourceType") or "").lower()}
        try:
            got = self.answer(hop)
        except Exception:
            got = None
        if got is None:
            return self._say(page, path, "Fetch.failRequest", {"requestId": rid, "errorReason": "BlockedByClient"})
        status, headers, data = got
        data = self.for_worker(address, status, headers, data)
        if 300 <= status < 400 and header(headers, "location"):
            self._expect(urljoin(address, header(headers, "location")), address, hop["resource_type"], first)
        lines = [{"name": k, "value": v} for name, joined in one_line_headers(headers).items()
                 for k, v in ([(name, x) for x in joined.split("\n")] if name == "set-cookie" else [(name, joined)])]
        self._say(page, path, "Fetch.fulfillRequest", {
            "requestId": rid, "responseCode": status, "responseHeaders": lines,
            "body": base64.b64encode(data or b"").decode("ascii")})
