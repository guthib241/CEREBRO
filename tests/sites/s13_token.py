"""token.test: the sign-in is a token kept in the browser's storage and sent as a header, and links to
files run out. The page itself looks at the token's end date, as many do, so a copy opened next year
must still think it is today."""
import hashlib
import hmac
import json

from sites.base import Reply, Site, attachment, now, page, pdf, picture, saved_file, sheet, web_token

SITE = Site("token", "http://token.test/", ["token.test", "api.token.test", "files.token.test"],
            "a sign-in token kept in the browser and sent as a header, links that run out")
K, API, FILES = "http://token.test", "http://api.token.test", "http://files.token.test"
USER, PASSWORD = "lou@example.test", "Paper-Kite-Over-Water-9"
TOKEN_LASTS, LINK_LASTS = 3600, 60
NOTES = {"1": ("Bees", "Bees dance to give directions."), "2": ("Ants", "Ants keep farms.")}
PHOTOS = {n: picture(f"token photo {n}", 50, 50) for n in NOTES}
HANDOUT = pdf("Handout", "Insects have six legs.")
CORS = {"Access-Control-Allow-Origin": K, "Access-Control-Allow-Headers": "authorization, content-type",
        "Access-Control-Allow-Methods": "GET, POST"}

SHELL = page("Token", '<div id="app">Loading</div>', '<script defer src="/app.js"></script>')
SITE.asset("token.test/app.js", """
const app = document.getElementById('app'), api = 'http://api.token.test';
const claims = t => { try { return JSON.parse(atob(t.split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))); } catch { return {}; } };
const token = () => localStorage.getItem('access_token');
const ask = path => fetch(api + path, { headers: { authorization: 'Bearer ' + token() } }).then(r => {
  if (r.status === 401) { localStorage.clear(); location.href = '/login'; throw Error('signed out'); }
  return r.json(); });
async function show() {
  const t = token(), signedIn = t && claims(t).exp * 1000 > Date.now();
  if (location.pathname === '/login') {
    app.innerHTML = '<h1>Sign in</h1><form><input type="email" name="user" aria-label="Email"><input type="password" name="password" aria-label="Password"><button type="submit">Sign in</button></form><p id="say"></p>';
    app.querySelector('form').onsubmit = async e => {
      e.preventDefault();
      const f = new FormData(e.target);
      const r = await fetch(api + '/auth/login', { method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ user: f.get('user'), password: f.get('password') }) });
      const j = await r.json();
      if (!r.ok) { document.getElementById('say').textContent = j.error; return; }
      localStorage.setItem('access_token', j.access_token); localStorage.setItem('refresh_token', j.refresh_token);
      location.href = '/';
    };
    return;
  }
  if (!signedIn) { location.href = '/login'; return; }
  const m = location.pathname.match(/^\\/note\\/(\\d)$/);
  if (m) {
    const n = await ask('/notes/' + m[1]);
    app.innerHTML = '<h1></h1><p id="text"></p><img alt="" id="photo"><p><a href="/">Back</a></p>';
    app.querySelector('h1').textContent = n.title; document.getElementById('text').textContent = n.text;
    document.getElementById('photo').src = n.photo;
    return;
  }
  const r = await ask('/notes');
  app.innerHTML = '<h1>Notes of ' + claims(t).name + '</h1><ul></ul><p><a id="handout">Handout</a></p>';
  for (const n of r.notes) { const li = document.createElement('li'); li.innerHTML = '<a href="/note/' + n.id + '"></a>';
    li.firstChild.textContent = n.title; app.querySelector('ul').append(li); }
  document.getElementById('handout').href = r.handout;
}
show();
""", "text/javascript")


@SITE.on("OPTIONS", "api.token.test/{any*}")
def preflight(ask, any):
    return Reply(b"", "", 204, CORS)


def data(d, status=200):
    return Reply(json.dumps(d), "application/json", status, CORS)


@SITE.post("api.token.test/auth/login")
def login(ask):
    ask.count("sign-in tries")
    q = ask.json()
    if q.get("user") != USER or q.get("password") != PASSWORD:
        return data({"error": "That email or password is not right."}, 403)
    n = SITE.state["n"] = SITE.state.get("n", 0) + 1
    t = web_token({"sub": "17", "name": "Lou", "n": n, "exp": int(now()) + TOKEN_LASTS})
    SITE.state.setdefault("tokens", set()).add(t)
    ask.secret(PASSWORD)
    return data({"access_token": ask.secret(t), "refresh_token": ask.secret(hashlib.sha256(t.encode()).hexdigest())})


def signed(path):
    until = int(now()) + LINK_LASTS
    n = SITE.state["links"] = SITE.state.get("links", 0) + 1
    return f"{FILES}{path}?Expires={until}&Nonce={n}&Signature={signature(path, until, n)}"


def signature(path, until, n):
    return hmac.new(b"files key", f"{path} {until} {n}".encode(), hashlib.sha256).hexdigest()


def with_token(address):
    def add(fn):
        @SITE.get(address)
        def route(ask, **k):
            t = ask.headers.get("Authorization", "").removeprefix("Bearer ")
            if t not in SITE.state.get("tokens", ()):
                ask.count("asked without a token")
                return data({"error": "Please sign in."}, 401)
            return data(fn(ask, **k))
        return route
    return add


@with_token("api.token.test/notes")
def notes(ask):
    return {"notes": [{"id": n, "title": t} for n, (t, _) in NOTES.items()], "handout": signed("/handout.pdf")}


@with_token("api.token.test/notes/{n}")
def note(ask, n):
    title, text = NOTES[n]
    return {"title": title, "text": text, "photo": signed(f"/photo-{n}.png")}


@SITE.get("files.token.test/{name}")
def files(ask, name):
    q = ask.query
    if q.get("Signature") != signature(ask.path, q.get("Expires"), q.get("Nonce")) or int(q["Expires"]) < now():
        ask.count("expired or unsigned link")
        return Reply("<Error><Code>AccessDenied</Code></Error>", "application/xml", 403)
    if name == "handout.pdf":
        if ask.headers.get("Range", "bytes=0-").startswith("bytes=0-"):
            ask.count("counted: handout.pdf")
        return attachment(HANDOUT, "Handout.pdf", "application/pdf")
    return Reply(PHOTOS[name[6:-4]], "image/png")


@SITE.get("token.test/{any*}")
def shell(ask, any):
    return SHELL


sheet(SITE,
      sign_in={"login_url": K + "/login", "user": USER, "password": PASSWORD},
      pages=[{"address": K + "/", "must_show": ["Notes of Lou", "Bees", "Ants"]}] + [
          {"address": f"{K}/note/{n}", "must_show": [t, w], "must_run": "document.getElementById('photo')?.naturalWidth === 50"}
          for n, (t, w) in NOTES.items()],
      states=[{"id": "open a note and go back", "page": K + "/", "must_show": ["Notes of Lou"],
               "how": [{"press": "a[href='/note/2']"}, {"wait_for": "Ants keep farms."}, {"press": "a[href='/']"}]}],
      files=[saved_file(f"{FILES}/photo-{n}.png", b, link_changes=True) for n, b in PHOTOS.items()] + [
          saved_file(FILES + "/handout.pdf", HANDOUT, "Handout.pdf", counts=True, link_changes=True)],
      limits=[{"counter": "counted: handout.pdf", "most": 1, "means": "times the handout was taken from the allowance"},
              {"counter": "expired or unsigned link", "most": 0, "means": "a link used after it ran out"},
              {"counter": "sign-in tries", "most": 3, "means": "sign-in form sent"}],
      not_pages=[{"address": K + "/login", "why": "the sign-in form"}])
