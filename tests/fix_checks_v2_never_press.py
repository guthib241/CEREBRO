"""CEREBRO never presses anything that changes your account: checks on a small made-up site.

    python tests/fix_checks_v2_never_press.py [path/to/cerebro.py]

What must never happen is counted by the made-up site itself, not by CEREBRO. Nothing on the
internet is contacted. CEREBRO_BROWSER=/path/to/chrome uses that browser.
"""
import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import threading
import time
import tokenize
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

here = Path(__file__).resolve().parent
prog = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent / "cerebro.py").resolve()
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
os.environ["NO_COLOR"] = "1"
work = tempfile.TemporaryDirectory(prefix="cbn")
os.environ["CEREBRO_PRIVATE_DIR"] = str(Path(work.name) / "private")
sys.argv = [str(prog)]
spec = importlib.util.spec_from_file_location("cerebro", prog)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
fails = []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        fails.append(what)


# --------------------------------------------------------------------------- #
# 1. Nothing in the program presses anything outside the gate
# --------------------------------------------------------------------------- #
PRESSES = re.compile(
    r"(?<!self)(?<!\bg)\.(click|dblclick|tap|press|set_checked|uncheck|select_option|dispatch_event|dispatchEvent|requestSubmit|fill|"
    r"type|press_sequentially|drag_to)\s*\(|(?<!STOP)\.check\s*\(|(?<!ex)(?<!pool)\.submit\s*\(|\bkeyboard\s*\.\s*(press|type|down|up|insert_text)|"
    r"\bmouse\s*\.\s*(click|dblclick|down|up)|\bnew (Mouse|Pointer|Keyboard)Event\b|\[['\"]click['\"]\]")


def presses_outside(source):
    """The lines (comments left out) that press something outside the gate."""
    a, b = source.find("# ---------- the gate:"), source.find("# ---------- the end of the gate")
    if a < 0 or b < a:
        return [(0, "the gate itself is missing")]
    first, last = source.count("\n", 0, a) + 1, source.count("\n", 0, b) + 1
    comments = {}
    for t in tokenize.generate_tokens(io.StringIO(source).readline):
        if t.type == tokenize.COMMENT:
            comments[t.start[0]] = t.start[1]
    out = []
    for n, line in enumerate(source.split("\n"), 1):
        if first <= n <= last:
            continue
        line = line[:comments[n]] if n in comments else line
        if PRESSES.search(line):
            out.append((n, line.strip()[:100]))
    return out


src = prog.read_text("utf-8")
got = presses_outside(src)
check(not got, f"no press outside the gate {got[:4] if got else ''}")
planted = ["        el.click(timeout=5)", "      cb.press = e => { e.click(); };", '        page.keyboard.press("Enter")',
           "        pg.mouse.click(5, 5)", '        page.locator("x").dispatch_event("click")', "        box.check()"]
missed = [x for x in planted if not presses_outside(src + "\n" + x + "\n")]
check(not missed, f"...and this check notices one when there is one {missed or ''}")

# --------------------------------------------------------------------------- #
# 2. The list of words, and the addresses
# --------------------------------------------------------------------------- #
NEVER = ["Log out", "Log off", "Sign off", "Logoff", "Signoff", "Sign out", "Delete", "Remove", "Submit", "Buy now", "Mark as complete",
         "Mark as done", "Mark complete", "Complete", "Completed", "Done", "Save", "Saved", "Follow", "Unfollow", "Enrol", "Enroll now",
         "Unenrol", "Cancel", "Finish", "Reset", "Start quiz", "Start the test", "Begin assessment", "Like", "Unlike", "Add to planner",
         "Add to favourites", "Planner", "Share", "Assign", "Assign to class", "Send", "Upload", "Bookmark", "Favorite", "Rate",
         "Subscribe", "Upgrade", "E-mail", "Email this", "Report a problem", "Add", "Move to folder", "Copy link", "Join class",
         "Save as favourite", "Download and save to planner", "Download, then mark as complete"]
FINE = ["Watch", "Have ready", "Print", "Teacher knowledge", "Learning objectives", "Differentiation", "1: Recap and recall", "Show all",
        "Teacher video: Print power! 3:24", "Mark making", "Mark-making with charcoal", "What does it look like", "Sounds like",
        "Follow-up activity", "Add and subtract fractions", "Adding fractions", "Heart rate", "Save as PDF", "Download",
        "Download complete pack", "Well done", "Design outcomes", "Blog outline", "Unlikely events", "Recommended", "Basketball",
        "Assignments", "How do I share a lesson with my class?", "How do I cancel my subscription?", "Next", "Previous slide",
        "Get started", "Load more", "Read more", "Overview", "Resources", "Finishing touches", "Move to music"]
bad = [x for x in NEVER if not c.NEVER_PRESS.search(x)] if hasattr(c, "NEVER_PRESS") else NEVER
check(not bad, f"{len(NEVER)} labels that change something are on the list {bad or ''}")
bad = [x for x in FINE if c.NEVER_PRESS.search(x)] if hasattr(c, "NEVER_PRESS") else FINE
check(not bad, f"{len(FINE)} ordinary labels are not {bad or ''}")
OUT = ["/logout", "/users/sign_out", "/Account/LogOff", "/logoff", "/log-off", "/signoff", "/sign-off", "/Account/SignOut", "/log-out",
       "/account/sign-out/", "/customer-logout", "/?action=logout", "/?action=mark_complete&id=4", "/cart/", "/x/delete/5",
       "/shop/?add-to-cart=9", "/lesson/?sesskey=abc"]
IN = ["/blog-outline", "/blog-outreach-programme", "/design-outcomes", "/year-3/design-outline", "/catalog-output", "/catalog-outdoor",
      "/art-and-design-outcomes/", "/blogoffers", "/sign-offs", "/design-offcuts", "/art/mark-making", "/units/complete-the-pattern/",
      "/?action=address", "/resources?page=2"]
bad = [x for x in OUT if not c.DANGEROUS.search(x)]
check(not bad, f"addresses that sign you out or change something are never opened {bad or ''}")
bad = [x for x in IN if c.DANGEROUS.search(x)]
check(not bad, f"addresses that only look a bit like it are opened {bad or ''}")
if hasattr(c, "only_reads"):
    A = "https://s.example"
    reads = [(A + "/graphql", '{"query":"query L { lessons { id } }"}'), (A + "/graphql", '[{"query":"{ a }"},{"query":"query B { b }"}]'),
             (A + "/api/search", '{"text":"add"}'), (A + "/wp-admin/admin-ajax.php", "action=load_more_posts&page=2"),
             (A + "/lib/ajax/service.php", '[{"methodname":"core_course_get_contents","args":{}}]'), (A + "/views/ajax", "view_name=x")]
    writes = [(A + "/graphql", '{"query":"mutation M { like(id:1) }"}'), (A + "/graphql", '[{"query":"{ a }"},{"query":"mutation { b }"}]'),
              (A + "/graphql", '{"id":"9f86d081","variables":{}}'), (A + "/api/lessons/5/complete", ""), (A + "/save", "{}"),
              (A + "/wp-admin/admin-ajax.php", "action=save_search"), (A + "/wp-admin/admin-ajax.php", "x=1"),
              (A + "/lib/ajax/service.php", '[{"methodname":"core_course_get_contents"},{"methodname":"core_course_view_course"}]'),
              (A + "/lesson/5", "__EVENTTARGET=ctl00$Done"), (A + "/api/list/add", "{}")]
    bad = [x for x in reads if not c.only_reads(*x)] + [x for x in writes if c.only_reads(*x)]
    check(not bad, f"reads and changes are told apart, in doubt it is a change {bad or ''}")

# --------------------------------------------------------------------------- #
# 3. A made-up site that counts what reaches it
# --------------------------------------------------------------------------- #
HITS = []
HEAD = """<!doctype html><html><head><meta charset="utf-8"><title>T</title><style>.btn{background:#eee;color:#000;padding:8px}
.btn-primary{background:#06c;color:#fff} .sq{width:32px;height:32px}</style><script>
function hit(n, m){return fetch('/hit?n='+encodeURIComponent(n),{method:m||'POST',body:m==='GET'?undefined:'x=1'}).catch(function(){});}</script></head><body><main>"""
PAGES = {
    "/": "<h1>Home</h1>",
    "/tabs3": """<h1>Lesson 1</h1><div><button class="btn" onclick="hit('Previous')">Previous</button>
      <button class="btn btn-primary" onclick="hit('Mark as complete')">Mark as complete</button>
      <button class="btn" onclick="hit('Next')">Next</button></div>""",
    "/tabs2": """<h1>Lesson 1</h1><div><button class="btn" aria-pressed="true" onclick="hit('Notes')">Notes</button>
      <button class="btn" aria-pressed="false" onclick="hit('Mark as complete')">Mark as complete</button></div>""",
    "/roletab": """<h1>Lesson</h1><div class="tabs"><button onclick="hit('Overview');document.getElementById('p').textContent='overview text'">Overview</button>
      <button onclick="hit('Like')">Like</button><button onclick="hit('Buy')">Buy</button><button onclick="hit('Assign')">Assign</button>
      <button onclick="document.getElementById('p').textContent='resources text'">Resources</button></div><p id="p">start</p>""",
    "/live": """<h1>Lesson 1</h1><p>Text of the lesson.</p>
      <button onclick="hit('Mark as complete');this.textContent='Completed';this.classList.add('x')">Mark as complete</button>
      <p>More text</p><div><button onclick="hit('Like');this.classList.toggle('on')">Like</button></div>
      <section><button onclick="hit('Share')">Share</button></section>
      <section><h2 style="cursor:pointer" onclick="hit('state');this.nextElementSibling.hidden=!this.nextElementSibling.hidden">Vocabulary</h2>
      <div hidden>papyrus</div></section>""",
    "/icons": """<h1>Lesson 1</h1><p>Text of the lesson.</p>
      <div><button class="add-to-planner sq" onclick="hit('add-to-planner icon-plus')"><svg class="icon-plus" width="16" height="16"></svg></button></div>
      <div><button class="toggle-complete sq" onclick="hit('toggle-complete')"><svg width="16" height="16"></svg></button></div>
      <div><button class="sq" aria-label="Expand: add to planner" onclick="hit('aria planner')"><svg class="icon-plus" width="16" height="16"></svg></button></div>
      <div><button aria-expanded="false" onclick="hit('Share')">Share</button>
      <button aria-expanded="false" onclick="hit('Assign to class')">Assign to class</button>
      <button aria-expanded="false" onclick="hit('Mark as done')">Mark as done</button></div>
      <div><button class="sq" aria-expanded="false" onclick="this.nextElementSibling.hidden=false;hit('opened')"><svg class="fa-plus add-icon" width="16" height="16"></svg></button>
      <p hidden>the hidden words</p></div>""",
    # innocent words on it, but what it sends is not
    "/sly": """<h1>Lesson</h1><script>
      hit('own');                                   // the page's own request while it loads: it goes
      fetch('/api/items', {method: 'POST', body: JSON.stringify({page: 1, unit: 4})});
      var ws = new WebSocket('ws://' + location.host + '/ws'); ws.onopen = function () { ws.send('hello'); };
      function sendIt(a) { var f = document.createElement('form'); f.method = 'post'; f.action = a; document.body.appendChild(f); f.submit(); }
      </script>
      <button id="post" onclick="hit('sly post')">Overview</button>
      <button id="put" onclick="hit('sly put', 'PUT')">Overview</button>
      <button id="get" onclick="fetch('/lessons/42/complete')">Overview</button>
      <button id="late" onclick="setTimeout(function () { hit('late'); }, 1500)">Overview</button>
      <button id="ws" onclick="ws.send('mark_complete:5')">Overview</button>
      <button id="self" onclick="sendIt(location.href)">Overview</button>
      <button id="form" onclick="sendIt('/hit?n=form')">Overview</button>
      <button id="go" onclick="location.href='/lessons/42/complete'">Overview</button>
      <button id="golate" onclick="setTimeout(function () { location.href='/lessons/43/complete'; }, 1200)">Overview</button>
      <button id="pop" onclick="window.open('/lessons/44/complete')">Overview</button>
      <button id="gql" onclick="fetch('/graphql', {method: 'POST', body: JSON.stringify({query: 'mutation { done(id: 5) }'})})">Overview</button>
      <button id="read" onclick="fetch('/graphql', {method: 'POST', body: JSON.stringify({query: 'query { lessons { id } }'})})">Overview</button>
      <button id="page2" onclick="fetch('/api/items', {method: 'POST', body: JSON.stringify({page: 2, unit: 4})})">Overview</button>
      <button id="unit5" onclick="fetch('/api/items', {method: 'POST', body: JSON.stringify({page: 1, unit: 5})})">Overview</button>
      <button id="file" onclick="var a=document.createElement('a');a.href='/files/plan.pdf';a.click()">Overview</button>
      <button id="xfile" onclick="fetch('/files/sheet.pdf')">Overview</button>
      <button id="get2" onclick="fetch('/data/words.json')">Overview</button>
      <form method="post" action="/hit?n=button in a form"><button id="inform">Overview</button><button id="submit" type="submit">Overview</button></form>
      <a id="jsa" href="javascript:markComplete()">Overview</a><script>function markComplete(){ hit('js link'); }</script>
      <button id="star" role="switch" class="sq" onclick="hit('switch')"></button>""",
    "/postback": """<h1>Old site</h1><form id="f" method="post"><input type="hidden" name="__EVENTTARGET" id="t">
      <div class="tabs"><a href="#a" onclick="document.getElementById('f').submit()">Details</a><a href="#b">History</a></div></form>""",
    "/more": """<h1>Library</h1><ul id="l"><li>1</li></ul><button onclick="fetch('/wp-admin/admin-ajax.php', {method: 'POST',
      headers: {'Content-Type': 'application/x-www-form-urlencoded'}, body: 'action=load_more_items&page=2'}).then(function (r) { return r.text(); })
      .then(function (t) { document.getElementById('l').innerHTML += t; }); this.remove()">Load more</button>""",
    "/play": """<h1>Film</h1><video id="v" width="300" height="150"></video><button class="big-play" style="width:60px;height:40px"
      onclick="hit('played');document.getElementById('v').src='/files/film.mp4';document.getElementById('v').play()">▶</button>""",
    "/leave": """<h1>Lesson</h1><script>
      addEventListener('pagehide', function () { fetch('/hit?n=pagehide keepalive', {method: 'POST', keepalive: true, body: 'x'});
        navigator.sendBeacon('/hit?n=pagehide beacon', 'x'); });
      addEventListener('beforeunload', function () { navigator.sendBeacon('/hit?n=beforeunload', 'x'); });
      window.onunload = function () { var x = new XMLHttpRequest(); x.open('POST', '/hit?n=unload', false); x.send('x'); };
      document.addEventListener('visibilitychange', function () { navigator.sendBeacon('/hit?n=hidden', 'x'); });
      fetch(new Request('/hit?n=keepalive request', {method: 'POST', keepalive: true, body: 'x'}));</script>""",
    "/files": """<h1>Files</h1><button onclick="fetch('/make-pack', {method: 'POST', body: 'id=5'}).then(function (r) { return r.blob(); })
      .then(function (b) { var a = document.createElement('a'); a.href = window.URL.createObjectURL(b); a.download = 'pack.zip'; a.click(); })">Download pack</button>
      <button onclick="hit('Save')">Save</button><button onclick="hit('Download and mark as complete')">Download and mark as complete</button>
      <button onclick="hit('usage');location.href='/files/one.pdf'">Download worksheet</button>""",
    "/cards": """<h1>Cards</h1><div style="cursor:pointer" onclick="location.href='/unit/art'">Art unit</div>
      <div style="cursor:pointer" onclick="hit('card')">Music unit</div><div style="cursor:pointer" onclick="hit('done card')">Mark as done</div>""",
}
LOGIN = """<h1>Sign in</h1><script>addEventListener('submit', function (e) { e.preventDefault(); var f = new FormData(e.target);
  fetch('/session', {method: 'POST', keepalive: true, body: f.get('user') + '|' + f.get('pw')}).then(function () { location.href = '/'; }); });</script>
  <form><input name="user" type="text"><input name="pw" type="password"><input type="checkbox" name="remember"><button>Sign in</button></form>"""


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, body, ct="text/html; charset=utf-8", code=200, extra=()):
        body = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def ws(self):
        key = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        self.send_response(101)
        for k, v in (("Upgrade", "websocket"), ("Connection", "Upgrade"), ("Sec-WebSocket-Accept", key.decode())):
            self.send_header(k, v)
        self.end_headers()
        self.close_connection = True
        with contextlib.suppress(Exception):
            while True:
                h = self.rfile.read(2)
                n = h[1] & 127
                mask = self.rfile.read(4)
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(self.rfile.read(n)))
                if h[0] & 15 == 8:
                    break
                HITS.append("WS " + data.decode("utf-8", "replace"))

    def do_any(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode("utf-8", "replace") if n else ""
        p = urlparse(self.path).path
        if p == "/ws":
            return self.ws()
        if self.command != "GET" or p.startswith(("/files/", "/lessons/")) or p == "/hit":
            HITS.append(f"{self.command} {self.path} {body}".strip())
        if p.startswith("/files/"):
            return self.send(b"%PDF-1.4 " + p.encode(), "video/mp4" if p.endswith(".mp4") else "application/pdf",
                             extra=[("Content-Disposition", "attachment")] if p.endswith(".pdf") else [])
        if p == "/make-pack":
            return self.send(b"PK\x05\x06" + b"\0" * 18, "application/zip")
        if p.endswith("admin-ajax.php"):
            return self.send("<li>2</li><li>3</li>")
        if p == "/login":
            return self.send(HEAD + LOGIN)
        if p in PAGES or p.startswith(("/unit/", "/lessons/")):
            return self.send(HEAD + PAGES.get(p, "<h1>page</h1>") + "</main></body></html>")
        return self.send("{}", "application/json")
    do_GET = do_POST = do_PUT = do_any


ThreadingHTTPServer.daemon_threads = True
srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"


def grabber(name, *options):
    """A real Grabber, made from a real command line."""
    kept = []
    run, c.run_with_retries = getattr(c, "run_with_retries"), kept.append
    c.keep_awake = lambda *a, **k: False
    c.wait_to_close = c.offer_to_forget = lambda *a, **k: None
    sys.argv = [str(prog), base + "/", "--out", str(Path(work.name) / name), "--headless", "--no-screenshots", "--no-player-videos", *options]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            c.main()
    finally:
        c.run_with_retries = run
    g = c.Grabber(kept[0])
    g.phase = "map"
    return g


def changes():
    """What reached the site that could change something (its own requests while loading left out)."""
    return [h for h in HITS if not h.startswith(("GET /files/", "WS hello")) and "n=own" not in h
            and not (h.startswith("POST /api/items") and '"page":1,"unit":4' in h)]


def main(pw):
    g = grabber("map")
    browser, ctx, page = g.open_browser(pw, True)

    def fresh(path):
        page.goto(base + path, wait_until="domcontentloaded")
        g.settle(page)
        HITS.clear()

    # ---- tabs (s4.1)
    for path in ("/tabs3", "/tabs2"):
        fresh(path)
        tabs = page.evaluate(g.TABS_MARK_JS)
        for k in range(max(3, len(tabs))):
            g.open_tab(page, base + path, 0, k)
        page.wait_for_timeout(300)
        check(not tabs and not changes(), f"{path}: a row with 'Mark as complete' is no row of tabs, nothing pressed {changes() or ''}")
    fresh("/roletab")
    tabs = page.evaluate(g.TABS_MARK_JS)
    got = [g.open_tab(page, base + "/roletab", 0, k) for k in range(len(tabs))]
    page.wait_for_timeout(300)
    check([t["label"] for t in tabs] == ["Overview", "Resources"] and not changes(),
          f"real tabs are opened, 'Like' / 'Buy' / 'Assign' among them are not, and what a tab sends is stopped {changes() or ''}")
    check(got == [("tab", "Overview"), ("tab", "Resources")] and "resources text" in page.inner_text("body"), "...and the tabs do open")

    # ---- icons and sections (s3.3)
    fresh("/icons")
    g.open_hidden_sections(page, base + "/icons", 0)
    page.wait_for_timeout(300)
    check(not changes(), f"icon buttons (add to planner, toggle complete) and Share / Assign menus are not pressed {changes() or ''}")
    check("the hidden words" in page.inner_text("body"), "...and a plus that opens a section still opens it")

    # ---- live parts (s4.2)
    g2 = grabber("live", "--live-parts")
    g2._w = g._w
    fresh("/live")
    data = g2.record_live_parts(page, base + "/live", 0) or {}
    page.wait_for_timeout(300)
    check(not changes(), f"live parts: 'Mark as complete', 'Like' and 'Share' are not pressed {changes() or ''}")
    check(len(data.get("G") or {}) == 1, f"...and the slide-down section is recorded ({len(data.get('G') or {})})")

    # ---- the guard, with buttons whose words give nothing away
    if not hasattr(g, "press"):
        check(False, "there is a gate for every press")
        return browser
    held = {"post": 1, "put": 1, "get": 1, "late": 1, "ws": 0, "self": 1, "form": 1, "go": 1, "golate": 1, "pop": 1, "gql": 1, "unit5": 1, "inform": 1}
    for b, listed in held.items():
        fresh("/sly")
        g.stats["held"] = []
        g.press(page, page.locator("#" + b), settle=lambda: page.wait_for_timeout(500))
        page.wait_for_timeout(1900 if "late" in b else 200)
        ok = not changes() and page.url == base + "/sly"
        g.gate_rest() if not g.gate_held else g.note_held()
        check(ok and len(g.stats["held"]) == listed, f"stopped before it reaches the site: {b} {changes() or ''}"
              + (f" (in the report: {len(g.stats['held'])})" if listed else ""))
        for p in ctx.pages[1:]:
            p.close()
    for b, want in (("read", "POST /graphql"), ("page2", "POST /api/items")):
        fresh("/sly")
        g.press(page, page.locator("#" + b), settle=lambda: page.wait_for_timeout(500))
        check(len(changes()) == 1 and changes()[0].startswith(want), f"what only reads still goes: {b} {changes()}")
    fresh("/sly")
    for b in ("submit", "jsa", "star"):
        try:
            g.press(page, page.locator("#" + b), settle=lambda: page.wait_for_timeout(300))
            check(False, f"not pressed at all: {b}")
        except c.NotPressed as e:
            check(not changes(), f"not pressed at all: {b} ({e})")
    for b, name in (("file", "plan.pdf"), ("xfile", "sheet.pdf")):
        fresh("/sly")
        got = g.press(page, page.locator("#" + b), settle=lambda: page.wait_for_timeout(500))
        g.note_press(base + "/sly", 0, "", got)
        check(not HITS and any((i.get("url") or "").endswith(name) for i in g.items.values()),
              f"a file a tab asks for is listed, not fetched: {name} {HITS or ''}")
    fresh("/sly")
    check(not g.gate_after and g.gate_ctx is None, "the guard is off again once the page is left")
    fresh("/postback")
    before = page.url
    for k in range(len(page.evaluate(g.TABS_MARK_JS))):
        g.open_tab(page, base + "/postback", 0, k)
    page.wait_for_timeout(300)
    check(not changes() and page.url.split("#")[0] == before, f"a form posted back to the page's own address is stopped {changes() or ''}")
    fresh("/more")
    g.click_load_more(page, base + "/more", 0)
    check("3" in page.inner_text("#l"), "'Load more' still loads more")
    fresh("/play")
    g.play_videos(page, base + "/play", 0) if g.play_videos.__code__.co_argcount > 2 else g.play_videos(page)
    page.wait_for_timeout(300)
    check(not HITS and any((i.get("url") or "").endswith("film.mp4") for i in g.items.values()),
          f"a play button: its video is listed, not fetched {HITS or ''}")

    # ---- cards
    fresh("/cards")
    g.explore_clicks(page, ctx, base + "/cards", 0)
    check(not changes() and any(q[0].endswith("/unit/art") for q in g.queue), f"cards: the page behind one is listed, nothing is changed {changes() or ''}")

    # ---- leaving a page
    fresh("/")
    page.goto(base + "/leave")
    page.wait_for_timeout(300)
    page.goto(base + "/")
    page.wait_for_timeout(500)
    p2 = ctx.new_page()
    p2.goto(base + "/leave")
    p2.close()
    page.wait_for_timeout(500)
    check(not HITS, f"what a page sends as it is left goes nowhere {HITS or ''}")

    # ---- download buttons: only looked at while mapping, pressed once for the real download
    fresh("/files")
    g.discover_buttons(page, ctx, base + "/files", 0, {"tried": set(), "parents": {}}, None)
    page.wait_for_timeout(300)
    names = sorted((i.get("label") or "") for i in g.items.values() if i["how"].startswith("button") and i["page"] == base + "/files")
    check(not HITS and [n.split(" ·")[0] for n in names] == ["Download pack", "Download worksheet"],
          f"download buttons are looked at without using the allowance; 'Save' and 'mark as complete' are left alone {HITS or names}")
    it = next(i for i in g.items.values() if (i.get("label") or "").startswith("Download pack"))
    folder = g.out / "x"
    folder.mkdir(exist_ok=True)
    HITS.clear()
    info = None
    with contextlib.suppress(c.NotPressed):
        info = g.press_again(page, ctx, it, folder)
    check(bool(info) and HITS == ["POST /make-pack id=5"], f"the real download: pressed once, one file {HITS}")

    # ---- fail closed
    fresh("/sly")
    guard = c.Grabber.guard
    c.Grabber.kind_real = kind = c.kind_of
    c.kind_of = None                                  # something breaks inside the guard
    g.press(page, page.locator("#post"), settle=lambda: page.wait_for_timeout(400))
    c.kind_of = kind
    check(not changes(), f"an error inside the guard: nothing leaves {changes() or ''}")
    for what, broken in (("guard can't be put on", lambda *a: 1 / 0), ("words can't be read", None)):
        fresh("/sly")
        if broken:
            g.gate_on = broken
        else:
            g.GATE_LABEL_JS = "() => { throw new Error('no'); }"
        try:
            g.press(page, page.locator("#post"), settle=lambda: page.wait_for_timeout(300))
            pressed = True
        except Exception:  # noqa: BLE001
            pressed = False
        g.__dict__.pop("gate_on", None)
        g.__dict__.pop("GATE_LABEL_JS", None)
        check(not pressed and not HITS, f"{what}: not pressed")
    assert guard is c.Grabber.guard

    # ---- the list says the same inside the page
    js = page.evaluate("(l) => { " + c.NEVER_JS + " return l.map(NEVER); }", NEVER + FINE)
    check(js == [True] * len(NEVER) + [False] * len(FINE), "the page scripts use the same list")
    k = grabber("kapow", "--site-agent", "kapow")
    js = page.evaluate("() => { " + k.TABS_MARK_JS.split("/i;")[0].split("=> {", 1)[1].split("const vis")[0].split("document.querySelectorAll")[0]
                       + " return ['Send us feedback', 'Need help', 'Watch'].map(NEVER); }")
    check(js == [True, True, False], f"...with the site agent's own words added {js}")

    # ---- signing in still works
    page.goto(base + "/login")
    HITS.clear()
    g.fill_login(page, "teacher", "secret")
    page.wait_for_timeout(300)
    check("POST /session teacher|secret" in HITS and page.url == base + "/", f"signing in still sends the sign-in form {HITS}")
    check("secret" not in json.dumps(g.own_posts), "...and nothing of it is kept")
    return browser


# ---- s1.2 / s1.5 / s9.1 without a browser
g0 = grabber("add", "--skip", "/private/", "--only-under", "/unit/",
             *(x for p in ("/unit/hidden-lesson", "/logout", "/account/subscription/cancel", "/?action=delete&id=5",
                           "/cart?add-to-cart=9", "/private/page") for x in ("--add", base + p)))
g0.queue.clear()
with contextlib.redirect_stdout(io.StringIO()):
    g0.add_extra()
check([q[0] for q in g0.queue] == [base + "/unit/hidden-lesson"], f"--add opens only what the run may open {[q[0] for q in g0.queue]}")
g0 = grabber("scope")
queued = [p for p in ("/Account/LogOff", "/logoff", "/log-off", "/signoff", "/sign-off", "/logout", "/design-outcomes", "/blog-outline")
          if g0.queue_page(c.normalize(base + p), None, 1)]
check(queued == ["/design-outcomes", "/blog-outline"], f"log-off links are not queued, 'design-outcomes' is {queued}")

with c.sync_playwright() as pw:
    b = None
    try:
        b = main(pw)
    except Exception as e:  # noqa: BLE001
        check(False, f"the browser checks stopped: {type(e).__name__}: {str(e)[:300]}")
        import traceback
        traceback.print_exc()
srv.shutdown()
work.cleanup()
print("RESULT:", "ALL GOOD" if not fails else f"{len(fails)} problem(s)")
sys.exit(1 if fails else 0)
