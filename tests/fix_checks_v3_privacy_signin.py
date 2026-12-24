"""Signing in, and keeping the login out of the copy.

    python tests/fix_checks_v3_privacy_signin.py [path/to/cerebro.py] [only this part: rules, expire, ...]

It runs CEREBRO against a small made-up members' site on this computer (nothing on the internet) and
prints PASS or FAIL for each check:
  - after a sign-in in the middle of a run, no file in the copy holds the password, a session cookie
    or a token from an address
  - the login cookies for the video downloader are in the private folder, only those it needs, and gone
    afterwards - also what a stopped run left behind
  - a members' page that sends visitors to the public home page is signed in to, not copied signed out
  - a page the site refuses (HTTP 403) is tried again and listed, never saved as if it were the page
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import requests

HERE = Path(__file__).resolve().parent
PROG = Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "cerebro.py").resolve()
ONLY = set(sys.argv[2:])
USER, PW = "teacher@school.example", "Tr0ub4dor&Secret pw"
WORK = Path(tempfile.mkdtemp(prefix="cerebro-signin-"))
LESSONS = 8
fails = []


def check(ok, what, more=""):
    print(("PASS  " if ok else "FAIL  ") + what + (f"\n      {more}" if more and not ok else ""), flush=True)
    if not ok:
        fails.append(what)


def wanted(part):
    return not ONLY or part in ONLY


# ---------------------------------------------------------------- the made-up site
class Site:
    """expire: signed out once after a few lessons, sent to the sign-in form (at /wp-login.php)
    public: the same, but a signed-out visitor is sent to the public home page
    refuse: lesson 4 is always refused (403), lesson 5 twice, then it opens
    lapse:  signed out once after a few lessons; the lessons then say 403, with no form
    shell:  every address answers with one page that builds itself in the browser, all but the start
            page with the status 403 (as some file hosts do)"""

    def __init__(self, mode):
        self.mode, self.lock = mode, threading.Lock()
        self.sessions, self.issued, self.posts, self.served, self.expired, self.hits = set(), [], [], 0, False, {}
        site = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                site.get(self)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
                site.post(self, body)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @staticmethod
    def send(h, code, body, ctype="text/html; charset=utf-8", extra=()):
        b = body.encode("utf-8") if isinstance(body, str) else body
        try:
            h.send_response(code)
            for k, v in (("Content-Type", ctype), ("Content-Length", str(len(b))), ("Cache-Control", "no-store"), *extra):
                h.send_header(k, v)
            h.end_headers()
            h.wfile.write(b)
        except OSError:
            pass

    def authed(self, h):
        got = [p.strip().partition("=") for p in (h.headers.get("Cookie") or "").split(";")]
        return any(k == "wordpress_logged_in" and v in self.sessions for k, _, v in got)

    def get(self, h):
        u = urlparse(h.path)
        p, a = u.path, self.authed(h)
        with self.lock:
            self.hits[p] = self.hits.get(p, 0) + 1
            hit = self.hits[p]

        def page(title, body, code=200):
            self.send(h, code, f"<!doctype html><html><head><title>{title}</title></head><body>{body}</body></html>")

        def go(to, *extra):
            self.send(h, 302, "", extra=[("Location", to), *extra])
        login_at = "/wp-login.php?redirect_to=" + quote(p, safe="")
        out = '<a href="/wp-login.php?action=logout">Log out</a>'
        if p == "/wp-login.php":
            to = parse_qs(u.query).get("redirect_to", ["/dashboard"])[0]
            return page("Log In", f"""<h1>Log In</h1><form method="post" action="/wp-login.php">
<label>Username <input type="text" name="log" id="user_login"></label>
<label>Secret <input type="password" name="pwd" id="user_pass"></label>
<input type="hidden" name="redirect_to" value="{to}"><input type="submit" value="Log In"></form>""")
        if p == "/" and self.mode == "public":
            return page("School site", '<h1>Welcome to the school site</h1><p>Lessons for members, plans below.</p>'
                                       '<a href="/wp-login.php">Log in</a> <a href="/pricing">Pricing</a>')
        if p == "/pricing":
            return page("Pricing", "<h1>Pricing</h1><p>Ten a month, for the whole school.</p>")
        if p == "/dashboard":
            if not a:
                return go("/" if self.mode == "public" else login_at)
            if self.mode == "shell":
                return self.send(h, 200, self.shell())
            links = "".join(f'<li><a href="/lesson/{i}">Lesson {i}</a></li>' for i in range(1, LESSONS + 1))
            return page("Dashboard", f"<h1>Dashboard</h1><p>Your lessons</p><ul>{links}</ul>{out}")
        if p.startswith("/lesson/"):
            n = int(p.rsplit("/", 1)[1])
            if not a and self.mode == "lapse":
                return page("Not allowed", "<h1>Not allowed</h1><p>You can't open this lesson at the moment.</p>", 403)
            if not a:
                return go("/" if self.mode == "public" else login_at)
            if self.mode == "shell":
                return self.send(h, 403, self.shell())
            if self.mode == "refuse" and (n == 4 or (n == 5 and hit <= 2)):
                return page("Access denied", "<h1>Access denied</h1><p>Blocked by the firewall. Reference 18.af3</p>", 403)
            with self.lock:
                self.served += 1
                if self.mode in ("expire", "public", "lapse") and self.served >= 3 and not self.expired:
                    self.expired = True
                    self.sessions.clear()
            text = " ".join(f"Lesson {n} sentence {k} about topic {n * 7 + k}." for k in range(12))
            more = ("<script>fetch('/api/files?access_token=TOKEN-IN-ADDRESS-' + 7 * 6 + '&lesson=1');"
                    "fetch('/api/playlist?q=/video/stream.m3u8').then(r => r.text());</script>") if self.mode == "expire" else ""
            if self.mode == "expire" and n == 1:
                more += '<video src="/video/stream.m3u8"></video>'
            return page(f"Lesson {n}", f'<h1>Lesson {n}</h1><p>{text}</p><a href="/dashboard">Back</a> {out}{more}')
        if p == "/api/files":
            return self.send(h, 200, '{"files": [], "ok": true}', "application/json")
        if p == "/video/stream.m3u8":
            return self.send(h, 200, "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:4\n#EXTINF:4.0,\nseg0.ts\n"
                                     "#EXT-X-ENDLIST\n", "application/vnd.apple.mpegurl")
        return page("Not found", "not found", 404)

    @staticmethod
    def shell():
        links = "".join(f'<a href="/lesson/{i}">Lesson {i}</a> ' for i in range(1, 4))
        return ("<!doctype html><html><head><title>App</title></head><body><nav>" + links +
                '<a href="/wp-login.php?action=logout">Log out</a></nav><main></main><script>'
                "document.querySelector('main').textContent = 'This is ' + location.pathname + ', written by the page itself.';"
                "document.title = 'App ' + location.pathname;</script></body></html>")

    def post(self, h, body):
        q = parse_qs(body)
        self.posts.append(h.path)
        if q.get("pwd", [""])[0] == PW and q.get("log", [""])[0] == USER:
            sid = "SESSION" + uuid.uuid4().hex
            with self.lock:
                self.sessions.add(sid)
                self.issued.append(sid)
            return self.send(h, 302, "", extra=[("Location", q.get("redirect_to", ["/dashboard"])[0]),
                                                ("Set-Cookie", f"wordpress_logged_in={sid}; Path=/; HttpOnly")])
        self.send(h, 302, "", extra=[("Location", "/wp-login.php?failed=1")])


# a stand-in for yt-dlp: writes down the cookie file it was given, then refuses the video
FAKE_YTDLP = '''import json, os, time
class YoutubeDL:
    def __init__(self, opts=None): self.opts = opts or {}
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def extract_info(self, url, download=True):
        jar = self.opts.get("cookiefile")
        left = [p for p in json.loads(os.environ["LEFTOVERS"]) if os.path.exists(p)]
        with open(os.environ["YTDLP_NOTES"], "a") as f:
            f.write(json.dumps({"url": url, "jar": jar, "text": open(jar).read() if jar else "", "left": left}) + "\\n")
        raise RuntimeError("(test) this video is not saved with yt-dlp")
'''


def run(mode, timeout=420):
    """One whole run of CEREBRO against the site; what it left, and what a watcher saw meanwhile."""
    site, work = Site(mode), WORK / mode
    out, private = work / "SiteBackup", work / "private"
    left = [out / "_agent_state" / "tmp" / "cookies-dead01.txt", private / "tmp" / "gone" / "cookies-dead02.txt"]
    for f in left:                                      # as a run that was killed leaves them
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("# Netscape HTTP Cookie File\n127.0.0.1\tFALSE\t/\tFALSE\t0\tsid\tOLD-SESSION\n")
        os.utime(f, (time.time() - 86400,) * 2)
    (work / "tools" / "yt_dlp").mkdir(parents=True)
    (work / "tools" / "yt_dlp" / "__init__.py").write_text(FAKE_YTDLP)
    env = dict(os.environ, SITE_USER=USER, SITE_PASS=PW, NO_COLOR="1", CEREBRO_PRIVATE_DIR=str(private),
               NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost", PYTHONUNBUFFERED="1",
               PYTHONPATH=str(work / "tools"), YTDLP_NOTES=str(work / "ytdlp.txt"),
               LEFTOVERS=json.dumps([str(f) for f in left]))
    seen, done = set(), threading.Event()

    def watch():
        tmp = out / "_agent_state" / "tmp"
        while not done.wait(0.03):
            seen.update(str(p) for p in tmp.glob("cookies-*.txt") if p.name != "cookies-dead01.txt")
            if (tmp / "browser" / "cache").exists():
                seen.add(str(tmp / "browser" / "cache"))
    w = threading.Thread(target=watch, daemon=True)
    w.start()
    with open(work / "run.log", "w") as log:
        try:
            code = subprocess.run([sys.executable, str(PROG), f"{site.base}/dashboard", "--out", str(out), "--auto-login",
                                   "--headless", "--no-screenshots", "--no-player-videos", "--agents", "1"],
                                  input="\n" * 20, text=True, stdout=log, stderr=subprocess.STDOUT, env=env,
                                  timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            code = "too long"
    done.set()
    w.join()
    site.server.shutdown()
    state = {}
    try:
        state = json.loads((out / "_agent_state" / "progress.json").read_text("utf-8"))
    except (OSError, ValueError):
        pass
    notes = work / "ytdlp.txt"
    return types.SimpleNamespace(
        site=site, out=out, private=private, code=code, seen=seen, state=state, log=(work / "run.log").read_text("utf-8"),
        saved={urlparse(p["url"]).path for p in state.get("pages", []) if not p.get("same_as")},
        notes=[json.loads(x) for x in notes.read_text().splitlines()] if notes.exists() else [])


def holds(folder, words):
    """Every file in the folder that holds one of the words."""
    found = []
    for f in folder.rglob("*"):
        if f.is_file():
            data = f.read_bytes()
            found += [f"{f.relative_to(folder)} ({w[:12]}...)" for w in words if w.encode("utf-8") in data]
    return found


def lesson_text(r, n):
    f = r.out / "site" / "lesson" / str(n) / "page - original source.html"
    return f.read_text("utf-8") if f.exists() else ""


ALL = {f"/lesson/{i}" for i in range(1, LESSONS + 1)} | {"/dashboard"}

# ---------------------------------------------------------------- the rules by themselves
if wanted("rules"):
    os.environ["CEREBRO_PRIVATE_DIR"] = str(WORK / "rules-private")
    argv, sys.argv = sys.argv, [str(PROG)]
    spec = importlib.util.spec_from_file_location("cerebro", PROG)
    c = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(c)
    sys.argv = argv
    hides = getattr(c, "holds_password", lambda b: False)
    c.CREDS["pw"] = PW
    for body in ("log=a%40b.c&pwd=x", '{"user":"a","password":"x"}', "user%5Bpassword%5D=x", "u=a&p1=" + quote(PW),
                 '{"q":' + json.dumps(PW) + "}", 'form-data; name="pass"\r\n\r\nx\r\n'):
        check(hides(body), f"a sent password is recognised: {body[:44]!r}")
    for body in ("action=get_lessons&id=4", '{"query":"compass directions"}', "bypass_cache=1&page=2"):
        check(hasattr(c, "holds_password") and not hides(body), f"ordinary data is kept: {body!r}")
    c.CREDS.clear()

    seen = []

    class Rec(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            seen.append((self.headers.get("Host"), self.path, self.headers.get("Cookie")))
            b = (b"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:4\n#EXTINF:4.0,\nseg0.ts\n#EXTINF:4.0,\n"
                 b"http://localhost:%d/other/seg1.ts\n#EXT-X-ENDLIST\n" % self.server.server_address[1]
                 if self.path.endswith("m3u8") else b"x" * 200)
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Rec)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    for k in ("NO_PROXY", "no_proxy"):
        os.environ[k] = "127.0.0.1,localhost"

    def cookie(name, value, domain, secure=False):
        return {"name": name, "value": value, "domain": domain, "path": "/", "secure": secure, "expires": -1}

    def grabber(cookies, start):
        g = object.__new__(c.Grabber)
        g.http = requests.Session()
        g.http.trust_env = False
        g.start, g.user_agent, g.page_index = start, "UA", {}
        g.host = urlparse(start).netloc
        g.allowed_hosts = {g.host, "www." + g.host}
        g.a = types.SimpleNamespace(video_quality="1080")
        g.out = WORK / "rules"
        g.tmp_dir = g.out / "_agent_state" / "tmp"
        g.tmp_dir.mkdir(parents=True, exist_ok=True)
        g.private_tmp = c.private_dir() / "tmp" / "here"
        g.sync_cookies(types.SimpleNamespace(cookies=lambda: cookies))
        return g

    school = [cookie("site", "SITE-SESSION", "members.school.example", True), cookie("SID", "GOOGLE", ".google.com", True),
              cookie("vuid", "VIMEO", ".vimeo.com", True), cookie("yt", "YOUTUBE", ".youtube.com", True)]
    g = grabber(school, "https://members.school.example/dashboard")
    plain = requests.Request("GET", "http://members.school.example/file.pdf").prepare()
    safe = requests.Request("GET", "https://members.school.example/file.pdf").prepare()
    check(requests.cookies.get_cookie_header(g.http.cookies, plain) is None
          and "SITE-SESSION" in (requests.cookies.get_cookie_header(g.http.cookies, safe) or ""),
          "a cookie meant for https only is not sent over plain http")

    # the video downloader's cookie file
    given = []

    class YD:
        class YoutubeDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, url, download=True):
                jar = self.opts.get("cookiefile")
                given.append((url, jar, Path(jar).read_text() if jar else ""))
                raise RuntimeError("the video is private")

    g.reserve_download, g.release_download, g.save_state_soon = (
        (lambda *a, **k: True), (lambda *a, **k: None), (lambda *a, **k: None))
    g.limit_hit, g.ffmpeg = None, None
    for url in ("https://player.vimeo.com/video/123456789", "https://youtu.be/abcdefghijk",
                "https://members.school.example/player/7", "https://player.elsewhere.example/v/7"):
        it = {"url": url, "page": "https://members.school.example/lesson/1", "status": "listed", "label": "v"}
        try:
            g.one_player(YD, it)
        except TypeError:                               # (an older version: the caller made the file)
            jar = g.cookie_jar()
            g.one_player(YD, it, jar)
    want = {"player.vimeo.com": "VIMEO", "youtu.be": "YOUTUBE", "members.school.example": "SITE-SESSION",
            "player.elsewhere.example": ""}
    names = ("SITE-SESSION", "GOOGLE", "VIMEO", "YOUTUBE")
    for url, jar, text in given:
        host = urlparse(url).netloc
        check([n for n in names if n in text] == ([want[host]] if want[host] else []),
              f"the video downloader gets only the cookies it needs for {host}", text)
        check(not jar or g.out not in Path(jar).parents, f"...in a file outside the copy ({host})", str(jar))
        check(not jar or not Path(jar).exists(), f"...which is gone afterwards ({host})")
    check(len(given) == 4, "each of the four videos was asked for")

    # what ffmpeg sends, with the real ffmpeg
    if shutil.which("ffmpeg"):
        g = grabber([cookie("site", "SITE-SESSION", "127.0.0.1"), cookie("SID", "GOOGLE", ".google.com"),
                     cookie("cdn", "CDN-KEY", "localhost")], f"http://127.0.0.1:{port}/dashboard")
        g.ffmpeg = shutil.which("ffmpeg")
        g.get_ytdlp = lambda: None
        try:
            g.download_stream(f"http://127.0.0.1:{port}/a/stream.m3u8", g.out, g.start)
        except Exception:  # noqa: BLE001   (the made-up pieces are no real video)
            pass
        by = {p: ck or "" for _, p, ck in seen}
        check("SITE-SESSION" in by.get("/a/seg0.ts", ""), "ffmpeg sends the site's cookie to the site", str(seen))
        check(by.get("/other/seg1.ts", "-") in ("", "cdn=CDN-KEY"),
              "...and another host gets only its own cookies", str(seen))
        check(not any("GOOGLE" in (ck or "") for _, _, ck in seen), "...and no other website's cookies go along")
    srv.shutdown()

    # what a killed run left behind
    if hasattr(g, "sweep_private"):
        files = [g.tmp_dir / "cookies-a1.txt", g.tmp_dir / "browser" / "cache" / "x", g.private_tmp / "cookies-b2.txt",
                 g.private_tmp.parent / "another" / "cookies-c3.txt"]
        fresh = g.private_tmp.parent / "another" / "cookies-d4.txt"
        for f in files + [fresh]:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("x")
        os.utime(files[-1], (time.time() - 86400,) * 2)
        g.sweep_private()
        check(not any(f.exists() for f in files), "leftovers of a killed run are removed at the next start")
        check(fresh.exists(), "...but not the file of another copy that is running right now")
    else:
        check(False, "leftovers of a killed run are removed at the next start")

# ---------------------------------------------------------------- whole runs
if wanted("expire"):
    r = run("expire")
    print(f"--- signed out in the middle (exit {r.code}, {len(r.site.issued)} sign-ins)")
    check(len(r.site.issued) >= 2 and r.saved >= ALL, "it signed in again and saved every page", f"{r.saved} {r.log[-800:]}")
    secrets = [PW, quote(PW), quote(PW, safe=""), PW.replace("&", "%26").replace(" ", "+"), "OLD-SESSION"] + r.site.issued
    bad = holds(r.out, sorted(set(secrets)))
    check(not bad, "no file in the copy holds the password or a session cookie", "; ".join(bad[:6]))
    check(bool(holds(r.private / "logins", r.site.issued[-1:])), "(the login is in the private folder, so the search can find it)")
    logs = [f for f in r.out.rglob("network log.json")]
    rows = [x for f in logs for x in json.loads(f.read_text("utf-8"))]
    api = [x["url"] for x in rows if "/api/files" in x["url"]]
    check(bool(api) and not any("TOKEN-IN-ADDRESS" in u for u in api), "a token in an address is blanked in the network log",
          str(api[:2]))
    check(bool(api) and all(u.endswith("&lesson=1") for u in api), "...and the rest of the address is kept")
    check(all("wp-login" not in x["url"] for x in rows), "the sign-in page is not part of any page's network log")
    check(all(f"<h1>Lesson {n}</h1>" in lesson_text(r, n) for n in range(1, LESSONS + 1)),
          "every lesson's original source is the lesson, not the sign-in page")
    check(not r.seen, "no cookie file and no browser cache was ever in the copy's folder", "; ".join(sorted(r.seen)[:3]))
    check(bool(r.notes) and all(r.site.issued[-1] in x["text"] for x in r.notes),
          "the video downloader still gets the site's login", str(r.notes)[:300])
    check(bool(r.notes) and not any(x["left"] for x in r.notes), "a killed run's cookie files are removed at the start",
          str([x["left"] for x in r.notes])[:300])
    check(not list(r.private.rglob("cookies-*.txt")), "no cookie file is left in the private folder")

if wanted("public"):
    r = run("public")
    print(f"--- visitors are sent to the public home page (exit {r.code}, {len(r.site.issued)} sign-ins)")
    check(len(r.site.issued) >= 1, "it signs in instead of taking the public home page for the members' page", r.log[:900])
    check(len(r.site.issued) >= 2, "signed out in the middle, it notices and signs in again")
    check(r.saved >= ALL, "every members' page is saved", f"missing: {sorted(ALL - r.saved)}")

if wanted("refuse"):
    r = run("refuse")
    print(f"--- pages the site refuses (exit {r.code})")
    check("/lesson/4" not in r.saved and not holds(r.out / "site", ["Access denied"]), "a refusal is not saved as the page")
    check(any(x.get("type") == "page" and x["url"].endswith("/lesson/4") and "403" in x.get("why", "")
              for x in r.state.get("skipped", [])), "it is on the list of pages that couldn't be opened")
    check("NOT complete" in r.log and "/lesson/4" in (r.out / "NOT_SAVED.csv").read_text("utf-8-sig"),
          "the reports say the copy is not complete, and why")
    check(r.saved >= ALL - {"/lesson/4"}, "a page refused twice, then let in, is saved", f"missing: {sorted(ALL - r.saved)}")
    check("<h1>Lesson 5</h1>" in lesson_text(r, 5), "...with its own source")

if wanted("lapse"):
    r = run("lapse")
    print(f"--- signed out, the pages just say 403 (exit {r.code}, {len(r.site.issued)} sign-ins)")
    check(len(r.site.issued) >= 2 and r.saved >= ALL and not holds(r.out / "site", ["Not allowed"]),
          "it finds out the login ran out, signs in again and saves every page", f"missing: {sorted(ALL - r.saved)}")

if wanted("shell"):
    r = run("shell")
    print(f"--- a site that builds its pages in the browser and calls them 403 (exit {r.code})")
    check(r.saved >= {"/dashboard", "/lesson/1", "/lesson/2", "/lesson/3"}, "its pages are saved",
          f"{sorted(r.saved)} {r.log[-600:]}")

if fails:
    print(f"\n{len(fails)} check(s) FAILED. The runs are in {WORK}")
    sys.exit(1)
shutil.rmtree(WORK, ignore_errors=True)
print("\nAll checks passed.")
