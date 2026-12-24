"""Small shared pieces between the browser and the engine (used by recorder.py and replay_core.py).

    launch_browser(playwright, headless=True, offline=False, args=(), **more)   start the right browser
    host_rules()                     [(pattern, target)] from CEREBRO_HOST_RULES (tests only)
    reach(address)                   (address to connect to, Host header or None) for traffic outside the browser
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
from urllib.parse import urljoin, urlsplit, urlunsplit

# Only this engine may talk to the browser about the answer's length and packing: bodies are stored unpacked.
_NOT_REPLAYED = {"content-encoding", "content-length", "transfer-encoding", "connection", "keep-alive",
                 "trailer", "upgrade", "alt-svc", "strict-transport-security", "public-key-pins", "nel", "report-to"}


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
    flags = list(args)
    if offline:
        flags += offline_args()
    elif os.environ.get("CEREBRO_HOST_RULES"):
        flags += ["--host-resolver-rules=" + os.environ["CEREBRO_HOST_RULES"], "--no-proxy-server"]
    return playwright.chromium.launch(headless=headless, args=flags, **more)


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


class RedirectTap:
    """Catches the request a redirect leads to, wherever it starts: page, frame of another site, or
    worker.

        tap = RedirectTap(context, answer, prologue="")
        tap.ready(request)               can a redirect given to this request be followed up?
        tap.expect(request, target)      call BEFORE fulfilling the redirect
        answer(hop) -> (status, header_list, body) or None to refuse

    hop is a dict: address, method, headers, body, came_from, page, resource_type.
    prologue is JavaScript run in every worker before its first line (pages use add_init_script).
    on_message(page, event, params) receives other browser messages asked for with domains=(...).
    """

    def __init__(self, context, answer, prologue="", domains=(), on_message=None, binding=None):
        self.context, self.answer, self.prologue = context, answer, prologue
        self.domains, self.on_message, self.binding = tuple(domains), on_message, binding
        self.patterns, self.pages, self.kids, self.origin = [], {}, {}, {}
        self.ids = itertools.count(1)
        context.on("page", self._page)
        for p in context.pages:
            self._page(p)
        # context.new_page() returns before the "page" handler has finished: wait for the tap, so
        # that even the very first address of the new page can be a redirect.
        plain = context.new_page

        def new_page(*a, **k):
            page = plain(*a, **k)
            self._page(page)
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
            page.once("close", lambda *_: self.pages.pop(page, None))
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

    # ---- redirects
    def page_of(self, request):
        """The page a request belongs to, or None (the first address of a new window, a service worker)."""
        try:
            return request.frame.page
        except Exception:
            return None

    def ready(self, request):
        page = self.page_of(request)
        return bool(page and self.pages.get(page))

    def expect(self, request, target, came_from=""):
        """The browser is about to be sent on to target."""
        self._expect(self.page_of(request), target, came_from or request.url, request.resource_type)

    def _expect(self, page, target, came_from, kind):
        target = target.split("#")[0]
        self.origin[target] = (came_from, kind)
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
        came, kind = self.origin.get(address, ("", ""))
        body = None
        if r.get("postDataEntries"):
            body = b"".join(base64.b64decode(x.get("bytes") or "") for x in r["postDataEntries"])
        elif r.get("postData") is not None:
            body = r["postData"].encode("utf-8", "surrogateescape")
        hop = {"address": address, "method": r.get("method", "GET"), "body": body, "came_from": came, "page": page,
               "headers": {k.lower(): v for k, v in (r.get("headers") or {}).items()},
               "resource_type": kind or (e.get("resourceType") or "").lower()}
        try:
            got = self.answer(hop)
        except Exception:
            got = None
        if got is None:
            return self._say(page, path, "Fetch.failRequest", {"requestId": rid, "errorReason": "BlockedByClient"})
        status, headers, data = got
        if 300 <= status < 400 and header(headers, "location"):
            self._expect(page, urljoin(address, header(headers, "location")), address, hop["resource_type"])
        lines = [{"name": k, "value": v} for name, joined in one_line_headers(headers).items()
                 for k, v in ([(name, x) for x in joined.split("\n")] if name == "set-cookie" else [(name, joined)])]
        self._say(page, path, "Fetch.fulfillRequest", {
            "requestId": rid, "responseCode": status, "responseHeaders": lines,
            "body": base64.b64encode(data or b"").decode("ascii")})
