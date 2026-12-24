"""strict.test: a site whose security rules refuse any script, style or address it did not list.

Scripts need a number that changes on every load (a nonce) or an exact fingerprint; data is checked
in a web worker, and one request is only answered when a cookie the script reads comes back as a header."""
import base64
import hashlib

from sites.base import Reply, Site, now, page, sheet

SITE = Site("strict", "http://strict.test/", ["strict.test"], "strict security rules, fingerprints on scripts, a web worker")
S = "http://strict.test"
#   (module (func (export "add") (param i32 i32) (result i32) local.get 0 local.get 1 i32.add))
WASM = bytes.fromhex("0061736d0100000001070160027f7f017f030201000707010361646400000a09010700200020016a0b")

APP = SITE.asset("strict.test/app.js", """
const put = (id, t) => { document.getElementById(id).textContent = t; };
put('script', 'The checked script ran');
const key = (document.cookie.match(/form_key=([^;]+)/) || [])[1];
fetch('/api/words', { method: 'POST', headers: { 'content-type': 'application/json', 'x-form-key': key || '' }, body: '{"list":"spelling"}' })
  .then(r => r.json()).then(j => put('words', j.words || j.error));
const w = new Worker('/worker.js');
w.onmessage = e => put('worker', e.data);
w.postMessage('start');
WebAssembly.instantiateStreaming(fetch('/add.wasm')).then(m => put('wasm', 'Two and three make ' + m.instance.exports.add(2, 3)));
""", "text/javascript")
STYLE = SITE.asset("strict.test/look.css", "h1 { color: rgb(1, 2, 3) }", "text/css")
SITE.asset("strict.test/worker.js", """
importScripts('/worker-part.js');
onmessage = async () => { const r = await fetch('/api/from-worker?n=3'); postMessage(label + (await r.json()).answer); };
""", "text/javascript")
SITE.asset("strict.test/worker-part.js", "const label = 'The worker says: ';", "text/javascript")
SITE.asset("strict.test/add.wasm", WASM, "application/wasm")
SITE.asset("strict.test/modules/sums.js", "import { twice } from 'helpers'; export const sum = n => 'Twice seven is ' + twice(n);", "text/javascript")
SITE.asset("strict.test/modules/helpers.v3.js", "export const twice = n => 2 * n;", "text/javascript")


def fingerprint(body):
    return "sha384-" + base64.b64encode(hashlib.sha384(body.encode() if isinstance(body, str) else body).digest()).decode()


def rules(ask, extra=""):
    n = SITE.state["loads"] = SITE.state.get("loads", 0) + 1
    nonce = hashlib.sha256(f"{n} {now()}".encode()).hexdigest()[:20]
    return nonce, {"Content-Security-Policy":
                   f"default-src 'none'; script-src 'nonce-{nonce}' 'wasm-unsafe-eval'; worker-src 'self'; style-src 'self'; "
                   f"img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'{extra}",
                   "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                   "Cross-Origin-Opener-Policy": "same-origin"}


@SITE.get("strict.test/")
def home(ask):
    nonce, h = rules(ask)
    key = SITE.state.setdefault("form key", hashlib.sha256(b"form key").hexdigest()[:24])
    h["Set-Cookie"] = f"form_key={key}; Path=/; SameSite=Strict"
    return Reply(page("Strict", """<h1>Strict</h1><p id="script">Script not run</p><p id="words"></p><p id="worker"></p><p id="wasm"></p>
<a href="/modules">Modules</a>""",
                      f'<link rel="stylesheet" href="/look.css" integrity="{fingerprint(STYLE)}">'
                      f'<script defer nonce="{nonce}" src="/app.js" integrity="{fingerprint(APP)}"></script>'), headers=h)


@SITE.get("strict.test/modules")
def modules(ask):
    nonce, h = rules(ask, "; require-trusted-types-for 'script'")
    return Reply(page("Modules", """<h1>Modules</h1><p id="sum">Nothing yet</p><p id="inline">Nothing yet</p>""",
                      f'<script type="importmap" nonce="{nonce}">{{"imports": {{"helpers": "/modules/helpers.v3.js"}}}}</script>'
                      f'<script type="module" nonce="{nonce}">import {{ sum }} from "/modules/sums.js";'
                      'document.getElementById("sum").textContent = sum(7);'
                      'document.getElementById("inline").textContent = "The script in the page ran";</script>'), headers=h)


@SITE.post("strict.test/api/words")
def words(ask):
    key = ask.cookies.get("form_key")
    if not key or ask.headers.get("X-Form-Key") != key:
        ask.count("form key missing")
        return Reply('{"error": "The form key is missing"}', "application/json", 403)
    return {"words": "Necessary, rhythm, separate"}


@SITE.get("strict.test/api/from-worker")
def from_worker(ask):
    return {"answer": "nine"}


sheet(SITE,
      pages=[{"address": S + "/", "must_show": ["The checked script ran", "Necessary, rhythm, separate", "The worker says: nine",
                                                "Two and three make 5"],
              "must_run": "getComputedStyle(document.querySelector('h1')).color === 'rgb(1, 2, 3)'"},
             {"address": S + "/modules", "must_show": ["Twice seven is 14", "The script in the page ran"]}],
      limits=[{"counter": "form key missing", "most": 0, "means": "a request without the key from the cookie"}])
