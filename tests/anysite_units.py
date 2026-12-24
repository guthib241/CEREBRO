"""Checks of the any-site engine's base: request names, the store, recording and replaying.

    python tests/anysite_units.py [--quick]        --quick: without the browser part

A made-up site on this computer is recorded once, its server is stopped, and the copy is opened in a
fresh browser that has no way to the network. Nothing on the internet is contacted.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
work = Path(tempfile.mkdtemp(prefix="anysite_units_"))
os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "private")

from anysite import canon  # noqa: E402
from anysite.privacy import Redactor  # noqa: E402
from anysite.replay_core import Talk, answer, answer_from_store, classify_miss, context_options  # noqa: E402
from anysite.store import NewerCopy, Store  # noqa: E402

fails = []


def check(ok, what, more=""):
    print(("  ok   " if ok else "  FAIL ") + what + (f"   [{str(more)[:300]}]" if not ok and more != "" else ""), flush=True)
    if not ok:
        fails.append(what)


# ------------------------------------------------------------------------------ names of requests
print("Request names")
K = canon.canonical_key
A = "https://site.test/api"
J = "application/json"
check(K("get", "HTTPS://Site.test:443/%7Ea?b=2&a=1#x") == K("GET", "https://site.test/~a?a=1&b=2"),
      "one address written two ways has one name")
check(K("GET", A + "?page=1") != K("GET", A + "?page=2"), "page 1 and page 2 have different names")
check(K("GET", A + "?t=1&t=2") != K("GET", A + "?t=2&t=1"), "the order of repeated values counts")
check(K("GET", A + "?q=a%20b") == K("GET", A + "?q=a+b"), "a space written %20 or + is the same")
check(K("GET", A + "/a%2Fb") != K("GET", A + "/a/b"), "a coded slash is not a slash")
check(K("POST", A, b'{"b":1,"a":[1,2]}', J) == K("POST", A, b'{ "a": [1, 2], "b": 1 }', J), "JSON: order and spaces do not count")
check(K("POST", A, b'{"a":[1,2]}', J) != K("POST", A, b'{"a":[2,1]}', J), "JSON: the order of a list counts")


def form(boundary, fields):
    return b"".join(b"--" + boundary + b'\r\nContent-Disposition: form-data; name="' + n + b'"\r\n\r\n' + v + b"\r\n"
                    for n, v in fields) + b"--" + boundary + b"--\r\n"


def multi(boundary, fields):
    return K("POST", A, form(boundary, fields), "multipart/form-data; boundary=" + boundary.decode())


one = [(b"action", b"load"), (b"page", b"2")]
check(multi(b"----WebKitAAA", one) == multi(b"----WebKitBBB", one), "upload form: the made-up separator does not count")
check(multi(b"----WebKitAAA", one) == multi(b"----WebKitAAA", one[::-1]), "upload form: the order of fields does not count")
check(multi(b"----WebKitAAA", one) != multi(b"----WebKitAAA", [(b"action", b"load"), (b"page", b"3")]),
      "upload form: a different value counts")
check(multi(b"----WebKitAAA", one) == multi(b"----WebKitAAA", one + [(b"_wpnonce", b"a1b2c3")]), "upload form: a sign-in field is left out")


def gql(q, v, op="Lessons", **more):
    return K("POST", A, json.dumps({"query": q, "variables": v, "operationName": op, **more}).encode(), J)


Q = "query Lessons($p: Int) { lessons(page: $p) { id } }"
check(gql(Q, {"p": 1, "s": "x"}) == gql(Q.replace(" ", "\n  "), {"s": "x", "p": 1}), "GraphQL: layout and order do not count")
check(gql(Q, {"p": 1}) != gql(Q, {"p": 2}), "GraphQL: other variables, other name")
check(gql(Q, {"p": 1}) != gql(Q.replace("{ id }", "{ id title }"), {"p": 1}), "GraphQL: another question, another name")
get = A + "?operationName=Lessons&variables=" + "%7B%22p%22%3A1%2C%22s%22%3A2%7D"
check(K("GET", get) == K("GET", A + "?variables=%7B%22s%22:2,%20%22p%22:1%7D&operationName=Lessons"), "GraphQL by GET: the same")
check(canon.graphql_operations(json.dumps({"query": "mutation Done($i:ID!){done(id:$i){ok}}"}).encode()) == [("mutation", "Done")],
      "GraphQL: a change is told from a question")
check(K("GET", A + "?id=7&access_token=aaa") == K("GET", A + "?id=7&access_token=bbb") == K("GET", A + "?id=7"),
      "sign-in values are left out of the name")
S1 = "https://cdn.test/f.mp4?X-Amz-Date=20260101&X-Amz-Signature=ab&X-Amz-Expires=300&part=1"
check(K("GET", S1) == K("GET", S1.replace("=ab", "=cd").replace("20260101", "20270101")), "a signed address keeps its name when signed again")
check(K("GET", A + "?expires=1") != K("GET", A + "?expires=2"), "'expires' without a signature is an ordinary parameter")
check(K("POST", A, b'{"id":1,"csrfToken":"a"}', J) == K("POST", A, b'{"id":1,"csrfToken":"b"}', J), "JSON: a sign-in field is left out")
check(canon.strict_key("GET", A + "?token=a") != canon.strict_key("GET", A + "?token=b"), "the strict name keeps them")
F = canon.request_fields
check(canon.differing_fields(F(A + "?a=1&_=5"), F(A + "?a=1&_=9")) == ["q:_"], "two loads: the parameter that changed is found")
check(canon.differing_fields(F(A + "?a=1"), F(A + "?b=1")) is None, "two loads: other parameters, another request")
check(K("GET", A + "?a=1&_=5", volatile={"q:_"}) == K("GET", A + "?a=1", volatile={"q:_"}), "a volatile parameter is left out")
V = {"b:meta.at"}
check(K("POST", A, b'{"p":1,"meta":{"at":5}}', J, V) == K("POST", A, b'{"p":1,"meta":{"at":6}}', J, V), "a volatile JSON field is left out")
for odd in ("", "not an address", "https://[bad/", "https://site.test/%zz?%", "https://bücher.test/ü"):
    try:
        K("GET", odd, b"\xff\xfe", "text/plain")
    except Exception as e:
        check(False, f"a strange address does not stop the program: {odd!r}", e)

# ---------------------------------------------------------------------------------- sign-in values
print("Sign-in values")
r = Redactor()
TOKEN = "s3cr3t/Token+value==42abc"
JWT = "eyJhbGciOiJIUzI1NiJ9." + base64.urlsafe_b64encode(b'{"exp":99,"name":"Ann"}').decode().rstrip("=") + ".c2lnbmF0dXJlLXNpZ25hdHVyZQ"
r.add(TOKEN, "token")
r.add(JWT, "id_token")
check(not r.add("en", "cookie") and not r.add("true"), "short values are not swapped everywhere")
check(not r.add("sunshine", password=True) and r.add("Tr0ub4dor&3", "password", password=True), "a word is not swapped, a real password is")
text = json.dumps({"a": TOKEN, "u": "https://x.test/?t=s3cr3t%2FToken%2Bvalue%3D%3D42abc", "b": base64.b64encode(TOKEN.encode()).decode(), "j": JWT})
out = r.clean(text)
check(TOKEN not in out and "s3cr3t" not in out and base64.b64encode(TOKEN.encode()).decode() not in out and not r.still_in(out),
      "a secret goes in all its spellings", out)
check(len(out) == len(text) and out.split('"j": "')[1].startswith(JWT.rpartition(".")[0]), "same length, and a token stays readable")

# -------------------------------------------------------------------------------------- the store
print("The store")
folder = work / "copy one"
s = Store(folder)
s.add_exchange("GET", A + "?page=1", 200, [("Content-Type", J), ("Set-Cookie", "sid=HTTPONLY-secret-value-1; HttpOnly"),
                                          ("Set-Cookie", "seen=yes")], b'{"n":1}', page="https://site.test/", visit=1)
s.add_exchange("GET", A + "?page=2", 200, [("Content-Type", J)], b'{"n":2}', page="https://site.test/", visit=1)
check(s.find("GET", A + "?page=2").exchange["body"] == hashlib.sha256(b'{"n":2}').hexdigest(), "an answer is found")
check(s.find("GET", A + "?page=3").rung == "miss" and s.find("GET", A).rung == "miss", "page 3 is not answered with page 2")
for t, b in ((111, b"same"), (222, b"same")):
    s.add_exchange("GET", f"{A}/same?_={t}&k=1", 200, [], b, visit=1)
for t, b in ((111, b"one"), (222, b"two")):
    s.add_exchange("GET", f"{A}/other?_={t}&k=1", 200, [], b, visit=1)
check(s.find("GET", f"{A}/same?_=333&k=1").rung == "miss", "before learning, a new value is a miss")
s.learn_volatile(canon.address_family("GET", A + "/same"), "q:_")
s.learn_volatile(canon.address_family("GET", A + "/other"), "q:_")
check(s.find("GET", f"{A}/same?_=333&k=1").rung == "loose", "a learned parameter may differ")
check(s.find("GET", f"{A}/same?_=333&k=2").rung == "miss", "...any other may not")
check(s.find("GET", f"{A}/other?_=333&k=1").rung == "miss", "different recordings: not answered")
check(s.find("GET", f"{A}/other?_=333&k=1", nearest=True).rung == "nearest", "...unless asked for, and then marked")
s.add_exchange("GET", A + "/file?token=aaa", 200, [], b"file A", visit=1)
s.add_exchange("GET", A + "/file?token=bbb", 200, [], b"file B", visit=1)
check(s.read_body(s.find("GET", A + "/file?token=bbb").exchange["body"]) == b"file B" and s.find("GET", A + "/file?token=ccc").rung == "miss",
      "files told apart only by a token are never mixed up")
for n, state in enumerate(("working", "working on it", "done")):
    s.add_exchange("GET", A + "/poll", 200, [], state.encode(), page="https://site.test/", visit=2)
seen = [s.read_body(s.find("GET", A + "/poll", page="https://site.test/", nth=n).exchange["body"]).decode() for n in range(5)]
check(seen == ["working", "working on it", "done", "done", "done"], "a repeated request is answered in the recorded order", seen)
s.add_exchange("GET", A + "/again", 401, [], b"sign in")
s.add_exchange("GET", A + "/again", 200, [], b"welcome")
check(s.find("GET", A + "/again").exchange["status"] == 200, "the real answer wins over 'sign in first'")
s.add_exchange("GET", "https://site.test/app", 200, [], b"<html>", resource_type="document")
s.add_exchange("GET", "https://site.test/app", 200, [], b"{}", resource_type="fetch", request_headers={"X-Inertia": "true"})
check(s.read_body(s.find("GET", "https://site.test/app", document=True).exchange["body"]) == b"<html>"
      and s.read_body(s.find("GET", "https://site.test/app", document=False, variant="x-inertia=true").exchange["body"]) == b"{}",
      "one address, page or data: the right one")
big = os.urandom(3_000_000)
sha = s.add_body(big, "video/mp4")
check(s.read_body(sha, 1_000_000, 1_000_010) == big[1_000_000:1_000_010] and s.body_size(sha) == len(big), "part of a body is read")
check(s.add_body(big, "video/mp4") == sha and s.counts()["bodies"] == s.one("SELECT count(DISTINCT sha) FROM bodies"), "a body is kept once")
check(b"".join(s.iter_body(sha, 5, 2_500_000)) == big[5:2_500_000], "a body is read in blocks")
s.add_exchange("POST", "https://site.test/login", 200, [("Content-Type", J)], json.dumps({"access_token": TOKEN, "ok": 1}).encode(),
               request_body=b"user=ann&password=hunter2", content_type="application/x-www-form-urlencoded",
               request_headers={"Authorization": "Bearer " + JWT, "Cookie": "sid=HTTPONLY-secret-value-1"})
s.add_exchange("GET", A + "/me?access_token=" + canon._quote(TOKEN), 200, [], b"HTTPONLY-secret-value-1 is my session")
sealed = b"var t='" + TOKEN.encode() + b"'"
s.add_exchange("GET", "https://site.test/sealed.js", 200, [("content-type", "text/javascript")], sealed)
s.add_exchange("GET", "https://site.test/seals", 200, [("content-type", "text/html")],
               b'<script integrity="sha256-' + base64.b64encode(hashlib.sha256(sealed).digest()) + b'"></script>')
s.set_storage({"cookies": [{"name": "sid", "value": "HTTPONLY-secret-value-1", "httpOnly": True, "domain": "site.test", "path": "/"},
                           {"name": "lang", "value": "en", "httpOnly": False, "domain": "site.test", "path": "/"}],
               "origins": [{"origin": "https://site.test", "localStorage": [{"name": "authToken", "value": "LOCAL-token-value-12345"}]}]})
s.ensure_table("CREATE TABLE IF NOT EXISTS mine(id INTEGER PRIMARY KEY, note TEXT)")
s.run("INSERT INTO mine(note) VALUES(?)", ("holds " + TOKEN,))
left = s.checkpoint(final=True)
check([a for a, _ in left] == ["https://site.test/sealed.js"], "a file the browser checks byte by byte is left alone and reported", left)


def holds(folder, values):
    """Which of these values can be found anywhere in a folder's files?"""
    bad = set()
    for f in Path(folder).rglob("*"):
        if f.is_file():
            data = f.read_bytes()
            bad.update(f"{v} in {f.name[:12]}" for v in values if v.encode() in data)
    return bad


s.run("DELETE FROM bodies WHERE sha=?", (hashlib.sha256(sealed).hexdigest(),))
s.body_path(hashlib.sha256(sealed).hexdigest()).unlink()
check(not holds(folder, [TOKEN, "HTTPONLY-secret-value-1", JWT, "hunter2", "LOCAL-token-value-12345", "s3cr3t%2F"]),
      "no sign-in value anywhere in the save folder", holds(folder, [TOKEN, "HTTPONLY-secret-value-1", JWT, "hunter2", "LOCAL-token-value-12345"]))
check(s.find("GET", A + "/me?access_token=" + canon._quote(TOKEN)).rung == "exact", "...and the cleaned request is still found")
got = s.find("POST", "https://site.test/login", b"user=ann&password=other77", "application/x-www-form-urlencoded")
check(got.rung == "exact" and json.loads(s.read_body(got.exchange["body"]))["ok"] == 1, "...also the sign-in itself, with its data readable")
check([c["name"] for c in s.storage()["cookies"]] == ["lang"], "a cookie scripts cannot see is not in the copy")
s.refuse("POST", A + "/buy", "would change something", page="https://site.test/")
s.refuse("POST", A + "/buy", "would change something", page="https://site.test/")
check(len(s.refused()) == 1 and s.refused()[0]["times"] == 2 and s.was_refused("POST", A + "/buy"), "a held request is listed once, with a count")
s.checkpoint()
n = s.counts()
s.close()
names = {f.name for f in (folder / "_capture").iterdir()}
check(names == {"capture.sqlite", "copy.json", "bodies"}, "the save folder holds a finished snapshot only", names)
moved = work / "moved copy"
shutil.copytree(folder, moved)
os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "other computer")
s2 = Store(moved)
check(s2.counts() == n and s2.find("GET", A + "?page=2").rung == "exact" and not s2.check_bodies(deep=True),
      "the copy opens on another computer", (n, s2.counts()))
check(s2.rows("SELECT note FROM mine")[0]["note"].startswith("holds "), "another module's own table came along")
s2.add_page("https://site.test/new", "New")
s2.checkpoint()
s2.close()
shutil.rmtree(folder)
shutil.copytree(moved, folder)
os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "private")
s = Store(folder)
check(len(s.pages()) == 1, "work done on another computer is taken over from the folder")
s.close()
note = json.loads((moved / "_capture/copy.json").read_text())
(moved / "_capture/copy.json").write_text(json.dumps({**note, "schema": 99}))
try:
    Store(moved)
    check(False, "a copy from a newer version is refused")
except NewerCopy as e:
    check("newer version" in str(e), "a copy from a newer version is refused, in plain words")
s = Store(work / "threads")
ts = [threading.Thread(target=lambda k=k: [s.add_exchange("GET", f"{A}/{k}/{i}", 200, [], f"{k}{i}".encode()) for i in range(40)]) for k in range(4)]
[t.start() for t in ts], [t.join() for t in ts]
check(s.counts()["exchanges"] == 160 and not s.check_bodies(), "several threads may write at once")
s.close()
s = Store(work / "crashed")
s.add_exchange("GET", A, 200, [], b"kept")
s.close()                                          # no checkpoint: as if the computer went off
s = Store(work / "crashed")
check(s.find("GET", A).rung == "exact", "a recording that stopped before its first save carries on")
s.checkpoint()
s.close()
shutil.rmtree(work / "crashed")
s = Store(work / "crashed")
check(s.counts()["exchanges"] == 0, "a copy the person deleted starts afresh")
s.forget()
check(not s.private.exists(), "forgetting a copy removes the private part")
talk = Talk([("in", "hello", 0), ("out", '{"op":1,"x":2}', 5), ("in", "a", 6), ("in", "b", 7), ("out", "ping", 8), ("in", "pong", 9)])
check(talk.opening() == ["hello"] and talk.reply('{"x":2,"op":1}') == ["a", "b"] and talk.reply("ping") == ["pong"]
      and talk.reply("ping") == ["pong"] and talk.reply("never") is None, "a socket conversation is played back")
check(classify_miss("POST", "https://www.google-analytics.com/g/collect", "fetch") == "quiet"
      and classify_miss("GET", A, "fetch") == "data" and classify_miss("GET", A, "document") == "document"
      and classify_miss("GET", A, "script", {"purpose": "prefetch"}) == "quiet", "what is missing is sorted by what it matters")


# --------------------------------------------------------------------------------- the made-up site
BIG = bytes(range(256)) * 4096 * 30               # 31 MB
rate, seconds = 8000, 600
WAV = b"RIFF" + struct.pack("<I", 36 + rate * seconds) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate, 1, 8) \
    + b"data" + struct.pack("<I", rate * seconds) + bytes(128 + (i // 20 % 2) * 8 for i in range(rate)) * seconds
hits, languages = [], []

MAIN = """<!doctype html><html><head><meta charset="utf-8"><title>Unit 1</title><link rel="stylesheet" href="/style.css"></head>
<body><h1 id="h">loading</h1><img id="pic" src="/pic.svg"><iframe id="f" src="http://player.other.test/frame"></iframe><audio id="a" src="/long.wav" muted preload="metadata"></audio>
<script>
const out = window.out = {host: location.hostname, cookie: document.cookie};
const sum = b => { let a = 1, c = 0; for (let i = 0; i < b.length; i++) { a = (a + b[i]) % 65521; c = (c + a) % 65521; } return b.length + ':' + a + ':' + c; };
const jobs = [];
const job = (name, f) => jobs.push(Promise.resolve().then(f).then(v => { out[name] = v; }, e => { out[name] = 'ERR ' + e; }));
job('xhr', () => new Promise(r => { const x = new XMLHttpRequest(); x.open('GET', '/api/lessons?page=1'); x.onload = () => r(x.responseText); x.send(); }));
job('page2', () => fetch('/api/lessons?page=2').then(r => r.json()).then(j => j.title));
job('stamp', () => fetch('/api/stamp?_=' + Date.now() + Math.random()).then(r => r.text()));
job('post', () => fetch('/api/search', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({q: 'art', page: 1})}).then(r => r.json()));
job('form', () => { const f = new FormData(); f.append('action', 'load'); f.append('page', '3'); return fetch('/api/form', {method: 'POST', body: f}).then(r => r.text()); });
job('cors', () => fetch('http://player.other.test/api/cors', {method: 'POST', headers: {'content-type': 'application/json', 'x-mine': '1'}, body: '{"a":1}'}).then(r => r.text()));
job('redirect', () => fetch('/old').then(async r => [r.redirected, r.url, await r.text()]));
job('refused', () => fetch('/api/broken').then(r => r.status));
job('big', () => fetch('/big.bin').then(r => r.arrayBuffer()).then(b => sum(new Uint8Array(b))));
job('part', () => fetch('/big.bin', {headers: {Range: 'bytes=1000-1099'}}).then(async r => [r.status, r.headers.get('content-range'), sum(new Uint8Array(await r.arrayBuffer()))]));
job('socket', () => new Promise((r, no) => { const got = [], s = new WebSocket('ws://' + location.host + '/ws'); s.onerror = e => no('socket ' + got); s.onclose = e => no('closed ' + e.code + got);
  s.onmessage = m => { got.push(m.data); if (got.length === 1) s.send('one'); else if (got.length === 2) s.send('two'); else r(got); }; }));
job('events', () => new Promise(r => { const got = [], s = new EventSource('/events'); s.onmessage = m => { got.push(m.data); if (got.length === 3) { s.close(); r(got); } }; }));
job('worker', () => new Promise(r => { const got = {}, w = new Worker('/worker.js'); w.onmessage = m => { Object.assign(got, m.data); if (Object.keys(got).length === 3) r(got); }; }));
job('frame', () => new Promise(r => addEventListener('message', e => r([e.origin, e.data]))));
job('audio', () => new Promise(r => { const a = document.getElementById('a'); const go = () => { a.onseeked = () => r([Math.round(a.duration), Math.round(a.currentTime)]); a.currentTime = 500; }; a.readyState ? go() : a.onloadedmetadata = go; }));
job('stored', () => { const had = localStorage.getItem('visits'); localStorage.setItem('visits', 'some'); sessionStorage.setItem('tab', 'x1'); return had; });
Promise.all(jobs).then(() => { document.getElementById('h').textContent = 'ready'; out.done = true; });
</script><a href="/unit/2">next</a></body></html>"""
FRAME = """<!doctype html><title>frame</title><script>
let wall; try { wall = String(parent.document.title); } catch (e) { wall = 'blocked'; }
const host = location.hostname;
if (host !== 'player.other.test') parent.postMessage('wrong host ' + host, '*');
else fetch('/hop').then(r => r.text()).then(t => parent.postMessage({host, wall, said: t}, 'http://lessons.school.test'));
</script>"""
WORKER = """const s = new WebSocket('ws://' + location.host + '/ws'); const got = [];
s.onmessage = m => { got.push(m.data); if (got.length === 1) s.send('from worker'); else postMessage({socket: got}); };
s.onerror = () => postMessage({socket: 'ERR'});
fetch('/api/lessons?page=9').then(r => r.text()).then(t => postMessage({fetch: t}));
fetch('/old').then(r => r.text()).then(t => postMessage({redirect: t}));"""
APP = """<!doctype html><title>App</title><div id="v"></div><script>
const show = () => { document.getElementById('v').textContent = 'view of ' + location.pathname; };
if (location.pathname === '/app') setTimeout(() => { history.pushState({}, '', '/app/settings'); show(); }, 50); show();</script>"""
SW = """self.addEventListener('install', e => self.skipWaiting()); self.addEventListener('activate', e => e.waitUntil(clients.claim()));
self.addEventListener('fetch', e => { if (new URL(e.request.url).pathname === '/made-up') e.respondWith(new Response('made by the worker')); });"""
SWPAGE = """<!doctype html><title>sw</title><script>window.done = (async () => { await navigator.serviceWorker.register('/sw.js');
if (!navigator.serviceWorker.controller) await Promise.race([new Promise(r => navigator.serviceWorker.addEventListener('controllerchange', r)), new Promise(r => setTimeout(r, 3000))]);
return (await fetch('/made-up')).text(); })().catch(e => 'ERR ' + e);</script>"""
LEAVE = """<!doctype html><title>leave</title><script>addEventListener('pagehide', () => { navigator.sendBeacon('/left', 'x'); fetch('/left', {method: 'POST', keepalive: true, body: 'x'}); });
</script>bye"""


class Site(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, body, kind="text/html; charset=utf-8", status=200, more=()):
        body = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        for k, v in more:
            self.send_header(k, v)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def ranged(self, data, kind):
        m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
        if not m:
            return self.send(data, kind, more=[("Accept-Ranges", "bytes")])
        a, b = int(m[1]), min(int(m[2] or len(data) - 1), len(data) - 1)
        self.send(data[a:b + 1], kind, 206, [("Content-Range", f"bytes {a}-{b}/{len(data)}")])

    def handle_any(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        path = self.path.partition("?")[0]
        host = (self.headers.get("Host") or "").split(":")[0]
        languages.append(self.headers.get("Accept-Language") or "")
        hits.append((self.command, host, self.path, self.headers.get("Cookie") or "", self.headers.get("Range") or ""))
        try:
            self.site(path, host, body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def site(self, path, host, body):
        if self.headers.get("Upgrade", "").lower() == "websocket":
            return self.websocket()
        cors = [("Access-Control-Allow-Origin", self.headers.get("Origin") or "*")]
        if self.command == "OPTIONS":
            return self.send("", status=204, more=cors + [("Access-Control-Allow-Headers", "content-type, x-mine")])
        if host == "player.other.test":
            if path == "/frame":
                return self.send(FRAME)
            if path == "/hop":
                return self.send("", status=302, more=[("Location", "/hop/end")])
            if path == "/hop/end":
                return self.send("hop done")
            if path == "/api/cors":
                return self.send("cors ok " + body.decode(), "text/plain", more=cors)
        elif path == "/unit/1":
            return self.send(MAIN, more=[("Set-Cookie", "sid=HTTPONLY-session-0123456789; Path=/; HttpOnly"),
                                         ("Set-Cookie", "seen=yes; Path=/; Expires=" + time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime(time.time() + 3600)))])
        elif path == "/unit/2":
            return self.send("<title>Unit 2</title>two" if "HTTPONLY-session" in self.headers.get("Cookie", "") else "<title>signed out</title>")
        elif path == "/start":
            return self.send("", status=302, more=[("Location", "/start/2"), ("Set-Cookie", "hop=1; Path=/")])
        elif path == "/start/2":
            return self.send("", status=301, more=[("Location", "/unit/2")])
        elif path == "/style.css":
            return self.send("h1{color:rgb(1,2,3)}", "text/css")
        elif path == "/pic.svg":
            return self.send('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="30"/>', "image/svg+xml")
        elif path == "/api/lessons":
            return self.send(json.dumps({"title": "Lesson list " + self.path.partition("page=")[2], "me": "ann"}), "application/json")
        elif path == "/api/stamp":
            return self.send("always the same", "text/plain")
        elif path == "/api/search":
            return self.send(json.dumps({"found": 3, "for": json.loads(body)}), "application/json")
        elif path == "/api/form":
            return self.send("form page " + str(b"\r\n\r\n3\r\n" in body), "text/plain")
        elif path == "/api/signin":
            return self.send(json.dumps({"access_token": "SIGNIN-token-abcdefghijk"}), "application/json")
        elif path == "/api/broken":
            return self.send("no", "text/plain", 500)
        elif path == "/old":
            return self.send("", status=302, more=[("Location", "/new?from=old")])
        elif path == "/new":
            return self.send("the new place", "text/plain")
        elif path == "/big.bin":
            return self.ranged(BIG, "application/octet-stream")
        elif path == "/long.wav":
            return self.ranged(WAV, "audio/wav")
        elif path == "/worker.js":
            return self.send(WORKER, "text/javascript")
        elif path in ("/app", "/sw"):
            return self.send(APP if path == "/app" else SWPAGE)
        elif path == "/sw.js":
            return self.send(SW, "text/javascript")
        elif path == "/leave":
            return self.send(LEAVE)
        elif path == "/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for i in range(3):
                self.wfile.write(f"id: {i}\ndata: event {i}\n\n".encode())
                self.wfile.flush()
                time.sleep(0.1)
            self.close_connection = True
            return time.sleep(1)
        self.send("nothing here", status=404)

    def websocket(self):
        key = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        self.wfile.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + key + b"\r\n\r\n")

        def say(text):
            self.wfile.write(bytes([0x81, len(text)]) + text)
            self.wfile.flush()
        self.close_connection = True
        say(b"welcome")
        while True:
            head = self.rfile.read(2)
            if len(head) < 2 or head[0] & 15 == 8:
                return
            size = head[1] & 127
            mask = self.rfile.read(4)
            say(b"echo " + bytes(c ^ mask[i % 4] for i, c in enumerate(self.rfile.read(size))))

    do_GET = do_POST = do_HEAD = do_OPTIONS = do_PUT = handle_any


def browser_part():
    from playwright.sync_api import sync_playwright
    from anysite.recorder import Recorder, recording_options
    from anysite.wire import launch_browser
    print("Recording")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    os.environ["CEREBRO_HOST_RULES"] = f"MAP *.test 127.0.0.1:{port}"
    base = "http://lessons.school.test"
    folder = work / "site copy"

    class Gate:
        """A stand-in for the real gate, with the parts the recorder uses."""
        def __init__(self):
            self.saw, self.answers, self.ledger = [], [], None

        def judge(self, asked):
            self.saw.append(asked)
            if asked.url.endswith("/explode"):
                raise ValueError("bug")
            ok = asked.method != "PUT"
            return SimpleNamespace(allow=ok, reason="" if ok else "this would change something", category="read" if ok else "write",
                                   status=None, store=not asked.url.endswith("/api/signin"), ticket=None)

        def judge_socket(self, address, message, page):
            return SimpleNamespace(allow=message != "delete everything", reason="this would change something")

        def saw_answer(self, asked, status, headers):
            self.answers.append((asked.url, status))

    def done(page):
        try:
            page.wait_for_function("window.out && window.out.done", timeout=90_000)
        except Exception:
            print("     not finished:", page.evaluate("Object.keys(window.out || {})"))
        return page.evaluate("window.out")

    with sync_playwright() as pw:
        b = launch_browser(pw)
        ctx = b.new_context(**recording_options(viewport={"width": 900, "height": 700}, locale="nl-NL", timezone_id="Asia/Tokyo",
                                                color_scheme="dark", device_scale_factor=2))
        st, gate = Store(folder), Gate()
        rec = Recorder(ctx, st, gate)
        page = ctx.new_page()
        page.goto(base + "/unit/1")
        live = done(page)
        check(rec.wait_quiet(page), "the page came to rest")
        rec.on_page(page.url, page.title(), "start")
        check(not [k for k, v in live.items() if str(v).startswith("ERR")], "the live page works while it is recorded", live)
        got = {h[2].partition("?")[0]: h for h in hits}
        check("sid=HTTPONLY" in got["/api/lessons"][3], "the browser's own session is used")
        check(languages[0].startswith("nl-NL"), "the very first request says the person's language", languages[:2])
        check(sum(1 for h in hits if h[2] == "/big.bin") == 1 and sum(1 for h in hits if h[2] == "/long.wav") == 1,
              "a big file and a sound are fetched whole, once each", [h for h in hits if h[2] in ("/big.bin", "/long.wav")])
        n = rec.note_press(page, {"css": "a"}, "try to change")
        check(page.evaluate("fetch('/api/thing', {method: 'PUT', body: 'x'}).then(() => 'sent', () => 'refused')") == "refused"
              and gate.saw[-1].press == n and not any(h[0] == "PUT" for h in hits), "the gate's hold is obeyed, and it knows about the press")
        check(page.evaluate("fetch('/explode').then(() => 'sent', () => 'refused')") == "refused"
              and not any(h[2] == "/explode" for h in hits), "an error in the gate means: not sent")
        rec.press_done(n, "nothing")
        check(page.evaluate("fetch('/api/signin', {method: 'POST', body: 'user=ann'}).then(r => r.json()).then(j => j.access_token.length)") == 24
              and not st.exchanges("address=?", (base + "/api/signin",)), "an answer that belongs to signing in reaches the page and is not kept")
        check(any(a.came_from.endswith("/old") for a in gate.saw), "the gate is asked about every step of a redirect")
        page.goto(base + "/leave")
        page.goto(base + "/start")
        check(page.url == base + "/unit/2" and page.title() == "Unit 2", "a page behind two redirects is reached live", (page.url, page.title()))
        rec.on_page(page.url, page.title(), "link")
        page.goto(base + "/app")
        page.wait_for_timeout(500)
        check(not any(h[2] == "/left" for h in hits), "nothing is sent when a page is left")
        with ctx.expect_page() as popup:
            page.evaluate("void open('/start')")
        popup.value.wait_for_url("**/unit/2", timeout=20_000)
        popup.value.close()
        page.goto(f"http://localhost:{port}/sw")
        check(page.evaluate("window.done") == "made by the worker", "the site's own service worker works while recording")
        rec.wait_quiet(page)
        learned = rec.learn_volatile(base + "/unit/1")
        check((f"GET {base}/api/stamp", "q:_") in learned and len(learned) == 1, "the changing parameter is learned, and only that one", learned)
        left = rec.close()
        check(left == [] and [x["address"] for x in st.losses()] == [], "nothing was lost", (left, st.losses()))
        env = st.environment()
        check(env["language"] == "nl-NL" and env["time_zone"] == "Asia/Tokyo" and env["colour_scheme"] == "dark" and env["scale"] == 2
              and env["viewport"] == {"width": 900, "height": 700}, "the browser's settings are noted", env)
        check(any(p["how"] == "in-app" and p["address"].endswith("/app/settings") for p in st.pages()), "a page made up by the site's script is noted")
        row = st.exchanges("address=?", (base + "/old",))[0]
        check(row["status"] == 302 and ("Location", "/new?from=old") in row["headers"], "a redirect is kept as a redirect")
        form_row = st.exchanges("address=?", (base + "/api/form",))[0]
        check(b'name="page"' in st.read_body(form_row["request_body"]), "what was sent is kept too")
        ctx.close()
        b.close()
        st.close()
        check(not holds(folder, ["HTTPONLY-session-0123456789", "SIGNIN-token-abcdefghijk"]), "the session cookie is not in the save folder")
        run = subprocess.run([sys.executable, str(ROOT / "cerebro_any.py"), "capture-one", base + "/unit/2", "--out", str(work / "one")],
                             capture_output=True, text=True, timeout=180)
        check(run.returncode == 0 and "Saved" in run.stdout, "capture-one works", run.stdout + run.stderr)
        run = subprocess.run([sys.executable, str(ROOT / "cerebro_any.py"), "info", str(work / "one")], capture_output=True, text=True, timeout=60)
        check(run.returncode == 0 and "Requests answered:   1" in run.stdout, "info works", run.stdout + run.stderr)

    print("Replaying: the site is gone, the network is cut")
    server.shutdown()
    server.server_close()
    del os.environ["CEREBRO_HOST_RULES"]
    before = len(hits)
    os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "third computer")
    with sync_playwright() as pw:
        b = launch_browser(pw, offline=True)
        st = Store(folder)
        ctx = b.new_context(**context_options(st))
        rep = answer_from_store(ctx, st)
        page = ctx.new_page()
        page.goto(base + "/unit/1")
        copy = done(page)
        live["stored"], live["cookie"] = "some", copy["cookie"] if "seen=yes" in copy["cookie"] else live["cookie"]
        for k in sorted(live):
            check(copy.get(k) == live[k], f"offline the page gets the same: {k}", (copy.get(k), live[k]))
        check(rep.misses == [] and rep.approximate == [], "nothing was missing", (rep.misses, rep.approximate))
        e = page.evaluate("""() => ({w: innerWidth, d: devicePixelRatio, l: navigator.language, t: Intl.DateTimeFormat().resolvedOptions().timeZone,
            now: Date.now(), again: new Date() instanceof Date, colour: getComputedStyle(h).color, pic: pic.naturalWidth, tab: sessionStorage.getItem('tab')})""")
        check((e["w"], e["d"], e["l"], e["t"]) == (900, 2, "nl-NL", "Asia/Tokyo"), "same window, language and time zone", e)
        check(-1000 < e["now"] - env["capture_time"] < 120_000 and e["again"], "the clock starts at the capture time", e["now"] - env["capture_time"])
        page.wait_for_timeout(300)
        check(page.evaluate("Date.now()") >= e["now"] + 250, "...and ticks")
        check(e["colour"] == "rgb(1, 2, 3)" and e["pic"] == 40 and e["tab"] == "x1", "styles, pictures and the tab's storage are there", e)
        rep.reset()
        check(page.evaluate("fetch('/api/never').then(() => 'answered', () => 'refused')") == "refused"
              and [(m.kind, m.address) for m in rep.misses] == [("data", base + "/api/never")], "a request never recorded is refused and listed", rep.misses)
        check(page.evaluate("fetch('/api/thing', {method: 'PUT', body: 'x'}).then(() => 1, () => 'refused')") == "refused" and len(rep.held) == 1
              and len(rep.misses) == 1, "one the gate held back is not called missing", rep.held)
        check(page.evaluate("fetch('https://www.google-analytics.com/g/collect?v=2').then(r => r.status)") == 204 and len(rep.quiet) == 1,
              "statistics get a silent answer")
        rep.reset()
        page.goto(base + "/start")
        check(page.url == base + "/unit/2" and page.title() == "Unit 2", "redirects lead to the same page offline", (page.url, page.title()))
        with ctx.expect_page() as popup:
            page.evaluate("void open('/start')")
        popup.value.wait_for_url("**/unit/2", timeout=20_000)
        check(popup.value.title() == "Unit 2", "...also in a new window")
        page.goto(base + "/app/settings")
        check(page.inner_text("#v") == "view of /app/settings" and rep.misses == [], "a page made up by the site's script opens cold", rep.misses)
        page.goto(f"http://localhost:{port}/sw")
        check(page.evaluate("fetch('/made-up').then(r => r.text())") == "made by the worker", "what only the site's service worker knew is answered")
        page.goto(base + "/unit/77")
        check("not in the copy" in page.inner_text("h1") and rep.misses[-1].kind == "document", "a page never opened says so", rep.misses)
        ctx.close()
        b.close()
        r = answer(st, "GET", base + "/big.bin", {"Range": "bytes=-5"})
        check(r.status == 206 and r.body == BIG[-5:], "an answer without a browser, with a range")
        st.close()
    check(len(hits) == before, "the site heard nothing", hits[before:])


if "--quick" not in sys.argv:
    os.environ.setdefault("CEREBRO_BROWSER", "/opt/pw-browsers/chromium") if Path("/opt/pw-browsers/chromium").exists() else None
    browser_part()
if "--keep" not in sys.argv:
    shutil.rmtree(work, ignore_errors=True)
else:
    print("kept:", work)
print(f"\n{len(fails)} failed: " + "; ".join(fails) if fails else "\nAll good.")
sys.exit(1 if fails else 0)
