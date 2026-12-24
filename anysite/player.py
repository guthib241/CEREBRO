"""The CEREBRO window: opens a copy in a browser of its own, at the site's real addresses, with no way out
to the network.

    open_copy(folder, page="", headless=False, downloads=None) -> exit code        the "open" command
    with Window(playwright, store, headless=False, downloads=None) as w:            the same, from a program
        page = w.open(address="")        a page of the copy ("" = the list of saved pages)
        w.replay                         what was answered and what was missing (see replay_core.py)
        w.notes                          [(page address, kind, text)] shown to the person so far
        w.saved                          [Path] files put into the downloads folder
        w.stay()                         until the person closes the window
    START                                the address of the list of saved pages (it exists only in this window)
    start_page(store) -> HTML            that list
    marks(store) -> {page: [{find, label, why}]}    controls that were left alone during capture

What a person gets besides the site itself:
  - a first page that lists the saved pages and files
  - a small "Offline copy" button in the corner of every page, with the way back to that list
  - a short note when something they just pressed was not saved, or needs the live site
  - a dot on the controls that were left alone on purpose while the site was recorded; pressing one only
    says why (the site's own code would otherwise act as if it had worked)
  - files the site offers go into the person's Downloads folder, straight from the copy
All of it is drawn by a script in a world of its own: the site's code can neither see nor reach it, and
it never sends anything.
"""
import asyncio
import json
import re
import shutil
import threading
import time
from html import escape
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .gate import clean_address
from .replay_core import Replay, context_options
from .store import Store, page_name
from .wire import header, launch_browser, quiet

START = "https://saved-pages.cerebro.invalid/"
BIG = 30_000_000                                   # files above this go straight from disk to disk
_WORLD = "cerebro"

# Runs in a world of its own in every page. It waits until the page has settled, so it can't disturb a
# site that checks its own page while starting up.
_BAR_JS = r"""(() => {
  if (self !== top || !/^https?:$/.test(location.protocol) || location.origin === '%START%') return;
  const say = o => { try { cbWindow(JSON.stringify(o)); } catch (e) {} };
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };
  let host, root, pill, panel, list, notes, dots, touched = -1e9, away = 0, marks = [], waiting = [];
  for (const t of ['pointerdown', 'keydown']) addEventListener(t, e => { if (e.isTrusted) touched = performance.now(); }, true);
  const css = `:host{all:initial;font:14px/1.45 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;position:fixed;inset:0;width:auto;height:auto;margin:0;padding:0;border:0;background:none;overflow:visible;pointer-events:none;display:block}
    *{box-sizing:border-box}
    button,a{font:inherit;color:inherit;cursor:pointer}
    button:focus-visible,a:focus-visible{outline:2px solid #4c8dff;outline-offset:2px}
    .pill,.panel,.note{pointer-events:auto;background:#20242b;color:#f2f4f7;border:1px solid #ffffff2e;box-shadow:0 2px 10px #0005}
    .pill{position:fixed;left:12px;bottom:12px;border-radius:99px;padding:5px 12px;font-size:12px;opacity:.72}
    .pill:hover,.pill:focus-visible,.pill[aria-expanded=true]{opacity:1}
    .panel{position:fixed;left:12px;bottom:50px;width:min(330px,calc(100vw - 24px));max-height:60vh;overflow:auto;border-radius:10px;padding:14px}
    .panel p{margin:0 0 10px} .panel ul{margin:0 0 10px;padding-left:18px;font-size:12px;overflow-wrap:anywhere}
    .row{display:flex;gap:8px;flex-wrap:wrap} .row button,.note button{background:#ffffff1f;border:0;border-radius:6px;padding:6px 10px}
    .row button:hover,.note button:hover{background:#ffffff38}
    .notes{position:fixed;left:0;right:0;bottom:16px;display:flex;flex-direction:column;align-items:center;gap:8px}
    .note{display:flex;gap:12px;align-items:center;max-width:min(560px,calc(100vw - 24px));border-radius:10px;padding:10px 10px 10px 14px}
    .note span{overflow-wrap:anywhere}
    .dot{position:fixed;width:12px;height:12px;padding:0;border-radius:50%;background:#e8a33d;border:2px solid #20242b;pointer-events:auto}
    [hidden]{display:none!important}`;
  function build() {
    host = el('cerebro-window'); root = host.attachShadow({mode: 'closed'});
    const sheet = new CSSStyleSheet(); sheet.replaceSync(css); root.adoptedStyleSheets = [sheet];
    dots = el('div'); notes = el('div', 'notes'); notes.setAttribute('role', 'status');
    pill = el('button', 'pill', 'Offline copy'); pill.setAttribute('aria-expanded', 'false');
    panel = el('div', 'panel'); panel.hidden = true;
    pill.onclick = () => { panel.hidden = !panel.hidden; pill.setAttribute('aria-expanded', String(!panel.hidden)); if (!panel.hidden) say({ask: 'panel'}); };
    root.append(dots, notes, panel, pill);
    root.addEventListener('keydown', e => { if (e.key === 'Escape' && !panel.hidden) { pill.click(); pill.focus(); } });
    if (host.popover !== undefined) host.popover = 'manual';
  }
  function place() {                               // the site may have redrawn its whole page
    if (!host) build();
    if (!host.isConnected) { document.documentElement.append(host); if (host.showPopover) try { host.showPopover(); } catch (e) {} }
  }
  function note(text, kind) {
    if (!host) return waiting.push([text, kind]);
    place();
    for (const n of notes.children) if (n.firstChild.textContent === text) return;
    const n = el('div', 'note'); n.append(el('span', '', text)); const x = el('button', '', 'Close'); x.onclick = () => n.remove(); n.append(x);
    while (notes.children.length > 2) notes.firstChild.remove();
    notes.append(n); if (host.showPopover && host.matches(':popover-open')) { host.hidePopover(); host.showPopover(); }
    setTimeout(() => n.remove(), 9000); say({shown: text, kind});
  }
  const words = e => (e.getAttribute('aria-label') || e.innerText || e.value || e.title || '').trim().replace(/\s+/g, ' ');
  function find(m) {
    let e = null; try { e = m.find && document.querySelector(m.find); } catch (x) {}
    if (e && (!m.label || words(e).includes(m.label) || m.label.startsWith('('))) return e;
    if (!m.label || m.label.startsWith('(')) return null;
    return [...document.querySelectorAll('button,a,[role=button],input[type=submit],input[type=button],summary')].find(b => words(b) === m.label) || null;
  }
  function mark() {
    let i = 0;
    for (const m of marks.slice(0, 40)) {
      const e = find(m), r = e && e.getClientRects()[0], seen = r && r.width && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
      let d = m.dot; if (!seen) { if (d) d.hidden = true; continue; }
      if (!d) { d = m.dot = el('button', 'dot'); d.title = m.why; d.setAttribute('aria-label', (m.label || 'This control') + ': ' + m.why); d.onclick = () => note(m.why, 'held'); dots.append(d); }
      d.hidden = false; d.style.left = Math.min(innerWidth - 16, Math.max(2, r.right - 4)) + 'px'; d.style.top = Math.max(2, r.top - 6) + 'px'; i++;
    }
    return i;
  }
  addEventListener('click', e => { const p = e.composedPath && e.composedPath(); for (const m of marks) { const c = find(m); if (c && p.includes(c)) { e.preventDefault(); e.stopImmediatePropagation(); return note(m.why, 'held'); } } }, true);
  self.cbWindowDo = o => {
    if (o.marks) { marks = o.marks; if (host) { dots.replaceChildren(); mark(); } }
    if (o.note && (o.always || performance.now() - touched < 2500)) note(o.note, o.kind);
    if (o.panel) { panel.replaceChildren(el('p', '', o.panel.text));
      if (o.panel.missing.length) { panel.append(el('p', '', 'Asked for on this page and not in the copy:')); const u = el('ul'); for (const m of o.panel.missing) u.append(el('li', '', m)); panel.append(u); }
      const row = el('div', 'row'), go = el('button', '', 'All saved pages'), hide = el('button', '', 'Hide this button');
      go.onclick = () => say({ask: 'start'}); hide.onclick = () => { panel.hidden = pill.hidden = true; say({ask: 'hide'}); }; row.append(go, hide); panel.append(row); }
    if (o.hide) { if (!host) build(); pill.hidden = true; }
  };
  const begin = () => setTimeout(() => { place(); for (const w of waiting) note(...w); waiting = []; if (marks.length) mark();
    setInterval(() => { place(); if (marks.length) mark(); }, 700); for (const t of ['scroll', 'resize']) addEventListener(t, () => marks.length && mark(), {capture: true, passive: true}); say({ready: 1, at: location.href}); }, 400);
  document.readyState === 'complete' ? begin() : addEventListener('load', begin);
  say({hello: 1, at: location.href});
})();""".replace("%START%", START.rstrip("/"))

_STYLE = """:root{color-scheme:light dark;--ink:#1d2127;--soft:#5d6673;--line:#dfe3e8;--bg:#fafbfc;--hit:#eef3fb;--link:#1a56b0}
@media(prefers-color-scheme:dark){:root{--ink:#e8ebef;--soft:#9aa4b2;--line:#31363e;--bg:#16181c;--hit:#22272f;--link:#8ab4f8}}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:54rem;margin:0 auto;padding:7vh 1.5rem 5rem}h1{font-size:1.9rem;line-height:1.2;margin:0 0 .3rem;text-wrap:balance}
h2{font-size:1.05rem;margin:2.2rem 0 .4rem}p{max-width:40rem;margin:.4rem 0}.soft{color:var(--soft)}a{color:var(--link)}
input{font:inherit;width:100%;box-sizing:border-box;margin:1.6rem 0 0;padding:.65rem .8rem;border:1px solid var(--line);border-radius:8px;background:transparent;color:inherit}
input:focus-visible,a:focus-visible{outline:2px solid var(--link);outline-offset:2px}
ul{list-style:none;margin:0;padding:0}li{border-top:1px solid var(--line)}li a{display:flex;gap:1rem;justify-content:space-between;align-items:baseline;padding:.55rem .3rem;text-decoration:none}
li a:hover{background:var(--hit)}li a span:first-child{overflow-wrap:anywhere}li a span+span{color:var(--soft);font-size:.85rem;text-align:right;overflow-wrap:anywhere;max-width:45%}
code{overflow-wrap:anywhere;color:var(--soft)}"""

_FILTER_JS = """const f = document.getElementById('f'), none = document.getElementById('none');
f.addEventListener('input', () => { const w = f.value.toLowerCase().split(/\\s+/).filter(Boolean); let n = 0;
  for (const s of document.querySelectorAll('section')) { let k = 0; for (const l of s.querySelectorAll('li')) {
    const t = l.textContent.toLowerCase(); l.hidden = !w.every(x => t.includes(x)); k += !l.hidden; } s.hidden = !k; n += k; }
  none.hidden = n > 0; });"""


def _html(title, body, script=""):
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>{escape(title)}</title><style>{_STYLE}</style></head><body><main>{body}</main>"
            + (f"<script>{script}</script>" if script else "") + "</body></html>")


def _size(n):
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{max(1, round(n / 1e3))} KB"


def _when(store):
    ms = store.environment().get("capture_time")
    t = time.localtime(ms / 1000) if ms else None
    return f"{t.tm_mday} {time.strftime('%B %Y', t)}" if t else ""


# What people call a file, as opposed to a part of a page.
_FILE_NAME = re.compile(r"\.(pdf|docx?|pptx?|xlsx?|odt|ods|odp|rtf|csv|epub|zip|7z|rar|mp3|m4a|wav|mp4|m4v|mov|webm|key|pages|numbers)$", re.I)
_FILE_TYPE = re.compile(r"application/(pdf|msword|rtf|zip|epub|vnd\.(openxmlformats|ms-|oasis))|text/csv", re.I)


def files(store):
    """The files in the copy a person might want on their own: [(exchange number, name, size)], each once."""
    out, seen = [], set()
    for r in store.rows("SELECT id, address, headers, body, size FROM exchanges WHERE status=200 AND method='GET' AND body<>'' "
                        "AND body_state IN ('complete','refetched') AND resource_type<>'script' ORDER BY id"):
        heads = json.loads(r["headers"] or "[]")
        attached, path = header(heads, "content-disposition"), urlsplit(r["address"]).path
        wanted = attached.lower().startswith("attachment") or _FILE_TYPE.search(header(heads, "content-type")) or _FILE_NAME.search(path)
        if wanted and r["body"] not in seen and "json" not in header(heads, "content-type"):
            seen.add(r["body"])
            out.append((r["id"], _file_name(attached, path), r["size"]))
    return out


def _file_name(disposition, path):
    m = re.search(r"filename\*\s*=\s*[\w-]*'[^']*'([^;]+)", disposition, re.I)
    name = unquote(m[1]) if m else ""
    if not name:
        m = re.search(r'filename\s*=\s*("([^"]*)"|[^;]+)', disposition, re.I)
        name = (m[2] or m[1]).strip() if m else unquote(path.rstrip("/").rsplit("/", 1)[-1])
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", name).strip(". ")
    return name[:150] or "file"


def _title(p):
    if (p["title"] or "").strip():
        return p["title"].strip()
    u = urlsplit(p["address"])
    path = u.path.strip("/") + ("#" + u.fragment if u.fragment else "") + ("?" + u.query if u.query else "")
    return re.sub(r"[-_/]+", " ", unquote(path)).strip().capitalize() or u.netloc


def start_page(store):
    """The list of saved pages and files, as HTML."""
    pages, parts = store.pages(), {}
    for p in pages:
        parts.setdefault(urlsplit(p["address"]).netloc, []).append(p)
    host = urlsplit(pages[0]["address"]).netloc if pages else "this site"
    when, lost, taken = _when(store), store.losses(), files(store)
    out = [f"<h1>{escape(host)}</h1><p class=soft>{len(pages)} page{'s' if len(pages) != 1 else ''} saved"
           + (f" on {when}" if when else "") + ". Everything here opens from this computer; nothing is sent to the site.</p>"]
    if len(pages) + len(taken) > 8:
        out.append('<input id="f" type="search" placeholder="Find a page or a file by its name" aria-label="Find a page or a file by its name">')
    for name, group in parts.items():
        out.append(f"<section><h2>{escape(name) if len(parts) > 1 else 'Pages'}</h2><ul>" + "".join(
            f'<li><a href="{escape(p["address"], True)}"><span>{escape(_title(p))}</span><span>{escape(_short(p["address"]))}</span></a></li>'
            for p in group) + "</ul></section>")
    if taken:
        out.append("<section><h2>Files</h2><ul>" + "".join(
            f'<li><a href="{START}file/{n}"><span>{escape(name)}</span><span>{_size(size)}</span></a></li>' for n, name, size in taken)
            + "</ul></section>")
    if not pages:
        out.append("<p>No pages were noted in this copy yet.</p>")
    if lost:
        out.append(f'<h2>Not saved</h2><p>{len(lost)} thing{"s" if len(lost) != 1 else ""} could not be saved. '
                   f'<a href="{START}not-saved">See what they are</a></p>')
    out.append('<p id="none" class="soft" hidden>Nothing in this copy has a name like that.</p>')
    return _html(f"{host}, saved copy", "".join(out), _FILTER_JS if len(pages) + len(taken) > 8 else "")


def _short(address):
    p = urlsplit(address)
    return (p.path or "/") + ("?" + p.query if p.query else "") + ("#" + p.fragment if p.fragment else "")


def _lost_page(store):
    rows = "".join(f"<li><p>{escape(x['reason'])}<br><code>{escape(x['address'])}</code></p></li>" for x in store.losses()[:500])
    return _html("Not saved", f'<h1>What could not be saved</h1><p><a href="{START}">Back to the saved pages</a></p><ul>{rows}</ul>')


def _info_page(store, address, head, text):
    """Shown in place of a page that is not there."""
    near = []
    u = urlsplit(address)
    parts = [x for x in u.path.split("/") if x]
    for p in store.pages():
        v = urlsplit(p["address"])
        if v.netloc == u.netloc:
            same = 0
            for a, b in zip(parts, [x for x in v.path.split("/") if x]):
                if a != b:
                    break
                same += 1
            near.append((-same, p["id"], p))
    near = [n for n in sorted(near, key=lambda n: n[:2]) if n[0] < 0][:6]
    body = (f"<h1>{escape(head)}</h1><p>{escape(text)}</p><p><code>{escape(address)}</code></p>"
            f'<p><a href="{START}">All saved pages</a></p>')
    if near:
        body += "<h2>Saved pages close to it</h2><ul>" + "".join(
            f'<li><a href="{escape(p["address"], True)}"><span>{escape(_title(p))}</span><span>{escape(_short(p["address"]))}</span></a></li>'
            for _, _, p in near) + "</ul>"
    return _html(head, body).encode()


def _where(address):
    return page_name(clean_address(address)).split("#")[0]


def marks(store):
    """{page: [{find, label, why}]}: the controls that were left alone on purpose while recording, from the
    gate's own list and from presses that were noted as held or refused."""
    out, seen = {}, set()

    def add(page, find, label, reason):
        where = _where(page or "")
        label = " ".join(str(label or "").split())
        if (not find and not label) or (where, find, label) in seen:
            return
        seen.add((where, find, label))
        out.setdefault(where, []).append({"find": find or "", "label": label, "why": _why(reason)})
    try:
        report = json.loads(store.get_meta("gate_report") or "{}")
    except ValueError:
        report = {}
    for e in report.get("refused", []) + report.get("held", []):
        if e.get("category") != "question" and (e.get("category") == "control" or e.get("label")):
            add(e.get("page"), e.get("find"), e.get("label"), e.get("reason"))
    for p in store.presses():
        if str(p["state"]).startswith(("held", "refused", "blocked")):
            c = p["control"] if isinstance(p["control"], dict) else {"find": p["control"]}
            add(p["page"], c.get("find") or c.get("css") or c.get("selector") or "", p["label"] or c.get("label") or c.get("name"), "")
    return out


def _why(reason):
    return "This needs the live site." + (f" It was not pressed while recording: {reason}." if reason else "")


class _Answers(Replay):
    """The replay with a person in front of it: the nearest recording is better than nothing, and a
    missing page explains itself."""
    window = None

    def _route(self, route):
        address = route.request.url
        if address.startswith(START):
            return quiet(self.window._own_page, route, address[len(START):])
        return super()._route(route)

    def _answer(self, method, address, headers, body, kind, page, here):
        document = kind == "document"
        if document and method == "GET" and page is not None:
            x = self.store.find("GET", address, document=True).exchange
            if x and x["status"] == 200 and x["size"] > BIG:
                name = _file_name(header(x["headers"], "content-disposition"), urlsplit(address).path)
                self.answered += 1
                self.window._keep_file(x["body"], name, page)
                return 204, [], b""
        got = super()._answer(method, address, headers, body, kind, page, here)
        if not document:
            return got
        if got is not None and (method == "GET" or header(got[1], "x-cerebro") != "not-saved"):
            if header(got[1], "x-cerebro") == "not-saved":
                got = 404, got[1], _info_page(self.store, address, "This page is not in the copy",
                                              "It was not opened while the site was recorded. Nothing was sent to the real site.")
            return got
        # held back at capture, or a form that would go to the site: the person stays where they are
        text = "This needs the live site. Nothing was sent."
        if self.store.one("SELECT 1 FROM refused WHERE address=? AND detail='counted'", (self.store.redact(address),)):
            text = "This file is not in the copy: it was not downloaded while the site was recorded. Nothing was sent."
        if page is not None and (quiet(lambda: page.url) or "").startswith("http"):
            self.window._note(page, text, "held", always=True)
            return 204, [], b""
        return 404, [("content-type", "text/html; charset=utf-8")], _info_page(self.store, address, "This needs the live site",
                                                                              "It was held back while the site was recorded, so it is not in the copy.")

    def _note(self, where, *what):
        super()._note(where, *what)
        w = self.window
        if w is None or what[0] in ("document", "failed") or where is self.quiet:
            return
        if where is self.held or (where is self.misses and what[0] in ("data", "socket")):
            text = ("This needs the live site. Nothing was sent." if where is self.held or what[1] not in ("GET", "HEAD")
                    else "This part was not saved. It was not opened while the site was recorded.")
            for p in w.pages_at(what[3]):
                w._note(p, text, "held" if where is self.held else "missing")


class Window:
    def __init__(self, playwright, store, headless=False, downloads=None):
        self.store, self.headless = store, headless
        self.downloads = Path(downloads) if downloads else Path.home() / "Downloads"
        self.notes, self.saved, self.hidden = [], [], False
        self.worlds, self.sessions = {}, {}        # page -> our script's world there / the way to talk to it
        self.marks = marks(store)
        env = store.environment()
        more = {}
        options = context_options(store)
        if not headless:                           # a window a person can make bigger and smaller
            size = env.get("viewport") or {"width": 1280, "height": 800}
            more = {"args": [f"--window-size={int(size['width']) + 16},{int(size['height']) + 90}"],
                    "ignore_default_args": ["--enable-automation"]}
            for k in ("viewport", "device_scale_factor"):
                options.pop(k, None)
            options["no_viewport"] = True
        self.browser = launch_browser(playwright, headless=headless, offline=True, **more)
        self.context = self.browser.new_context(**options)
        self.replay = _Answers(self.context, store, nearest=True)
        self.replay.window = self
        self.context.on("page", self._page)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        quiet(self.context.close)
        quiet(self.browser.close)

    def open(self, address=""):
        """Open a page of the copy in a new tab. An address without its beginning ("/lessons/3") will do."""
        page = self.context.new_page()
        self._page(page)
        try:
            page.goto(self.full_address(address), wait_until="load", timeout=120_000)
        except Exception as e:
            if not re.search(r"ERR_ABORTED|interrupted by another navigation|Download is starting", str(e)):
                raise
        return page

    def full_address(self, address):
        if not address:
            return START
        if re.match(r"https?://", address):
            return address
        pages = self.store.pages()
        if address.startswith("/") and pages:
            u = urlsplit(pages[0]["address"])
            return f"{u.scheme}://{u.netloc}{address}"
        return next((p["address"] for p in pages if p["address"].partition("://")[2].rstrip("/") == address.rstrip("/")), "http://" + address)

    def stay(self):
        """Until the person closes the last tab."""
        while True:
            pages = [p for p in self.context.pages if not p.is_closed()]
            if not pages or not self.browser.is_connected():
                return
            quiet(pages[0].wait_for_timeout, 400)

    def pages_at(self, address):
        return [p for p in self.context.pages if quiet(lambda p=p: p.url) == address]

    # ---- pages of our own
    def _own_page(self, route, path):
        path = path.split("?")[0]
        if path.startswith("file/") and path[5:].isdigit():
            x = self.store.exchange(int(path[5:]))
            page = self.replay.tap.page_of(route.request)
            if x and x["body"]:
                self._keep_file(x["body"], _file_name(header(x["headers"], "content-disposition"), urlsplit(x["address"]).path), page)
                return route.fulfill(status=204, body="")
        body = {"": start_page, "not-saved": _lost_page}.get(path, lambda s: _html("Nothing here", "<h1>Nothing here</h1>"))(self.store)
        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)

    # ---- files for the person
    def _target(self, name):
        """A free name in the downloads folder."""
        self.downloads.mkdir(parents=True, exist_ok=True)
        to, n = self.downloads / name, 2
        while to.exists():
            to = self.downloads / f"{Path(name).stem} ({n}){Path(name).suffix}"
            n += 1
        return to

    def _keep_file(self, sha, name, page):
        """Copy a file of the copy into the downloads folder."""
        source, to = self.store.body_path(sha), None
        try:
            to = self._target(name)
            to.touch()                             # the name is taken from now on
            work = threading.Thread(target=self._copy, args=(source, to, done := []))
            work.start()
            while work.is_alive() and page is not None and not page.is_closed():
                quiet(page.wait_for_timeout, 30)
            work.join()
            if done:
                raise done[0]
            self.saved.append(to)
            self._note(page, f"Saved: {to}", "download", always=True)
        except Exception as e:
            if to is not None and to.exists() and not to.stat().st_size:
                quiet(to.unlink)
            self._note(page, f"The file could not be put into {self.downloads}: {e}", "download", always=True)

    @staticmethod
    def _copy(source, to, done):
        try:
            shutil.copyfile(source, to)
        except Exception as e:
            done.append(e)

    def _download(self, d):
        """The site itself offered a file (from the copy)."""
        page = quiet(lambda: d.page)
        try:
            to = self._target(_file_name("", "/" + d.suggested_filename))
            d.save_as(to)
            self.saved.append(to)
            self._note(page, f"Saved: {to}", "download", always=True)
        except Exception as e:
            self._note(page, f"The file could not be saved: {str(e).splitlines()[0]}", "download", always=True)

    # ---- the notes on the page
    def _page(self, page):
        if page in self.sessions:
            return
        self.sessions[page] = None
        page.on("download", self._download)
        page.once("close", lambda *_: [d.pop(page, None) for d in (self.worlds, self.sessions)])
        try:
            s = self.context.new_cdp_session(page)
            s.on("Runtime.bindingCalled", lambda e: self._told(page, e))
            s.send("Runtime.enable")
            s.send("Runtime.addBinding", {"name": "cbWindow", "executionContextName": _WORLD})
            s.send("Page.enable")
            s.send("Page.addScriptToEvaluateOnNewDocument", {"source": _BAR_JS, "worldName": _WORLD, "runImmediately": True})
            self.sessions[page] = s
        except Exception:
            self.sessions.pop(page, None)          # closed already

    def _tell(self, page, what):
        if self.worlds.get(page):
            self._run(page, f"self.cbWindowDo && cbWindowDo({json.dumps(what)})", contextId=self.worlds[page])

    def _run(self, page, js, **more):
        """Run something in a page without waiting for it. A page that is just asking for its next
        address answers nobody until it has it, so waiting here would stop both."""
        s = self.sessions.get(page)

        async def send():
            try:
                await s._impl_obj.send("Runtime.evaluate", {"expression": js, **more})
            except Exception:
                pass                               # the page has gone
        if s:
            asyncio.ensure_future(send(), loop=self.context._loop)

    def _note(self, page, text, kind, always=False):
        if page is None or page not in self.sessions:
            return
        if (quiet(lambda: page.url) or "").startswith(START):
            self.notes.append((page.url, kind, text))
            self._run(page, f"({_START_NOTE_JS})({json.dumps(text)})")
        else:
            self._tell(page, {"note": text, "kind": kind, "always": always})

    def _told(self, page, e):
        try:
            m = json.loads(e["payload"])
        except (KeyError, ValueError):
            return
        address = m.get("at") or quiet(lambda: page.url) or ""
        if "hello" in m or "ready" in m:           # told twice: a page that is only just there may miss the first
            self.worlds[page] = e.get("executionContextId")
            mine = self.marks.get(_where(address))
            if mine:
                self._tell(page, {"marks": mine})
            if self.hidden:
                self._tell(page, {"hide": True})
        elif "shown" in m:
            self.notes.append((address, m.get("kind"), m["shown"]))
        elif m.get("ask") == "hide":
            self.hidden = True
        elif m.get("ask") == "start":
            quiet(page.goto, START)
        elif m.get("ask") == "panel":
            when, missing = _when(self.store), []
            for x in self.replay.misses:
                if x.page == address and x.address not in missing:
                    missing.append(x.address)
            more = [f"and {len(missing) - 6} more"] if len(missing) > 6 else []
            self._tell(page, {"panel": {"text": "You are looking at a copy on this computer" + (f", recorded on {when}" if when else "")
                                        + ". Nothing you do here reaches the site.", "missing": missing[:6] + more}})


_START_NOTE_JS = """t => { let n = document.getElementById('said'); if (!n) { n = document.createElement('p'); n.id = 'said'; n.setAttribute('role', 'status');
  n.style.cssText = 'position:fixed;left:0;right:0;bottom:0;margin:0;max-width:none;padding:.8rem 1.5rem;background:#20242b;color:#f2f4f7;overflow-wrap:anywhere'; document.body.append(n); }
  n.textContent = t; }"""


def has_copy(folder):
    return (Path(folder) / "_capture").is_dir()


def open_copy(folder, page="", headless=False, downloads=None):
    if not has_copy(folder):
        print(f"There is no recorded site in {folder}.")
        return 1
    from playwright.sync_api import sync_playwright
    with Store(folder) as store, sync_playwright() as pw:
        try:
            window = Window(pw, store, headless, downloads)
        except Exception as e:
            if not headless and re.search(r"display|XServer|X server", str(e), re.I):
                print("The window could not be opened: this computer has no screen that programs can use.")
                return 1
            raise
        with window:
            p = window.open(page)
            if not headless:
                print("The copy is open in its own window. Nothing you do there reaches the site. Close the window when you are done.")
                window.stay()
                return 0
            quiet(p.wait_for_load_state, "networkidle", timeout=15_000)
            missing = list(dict.fromkeys((m.address, m.kind) for m in window.replay.misses))
            print(f"Opened \"{p.title()}\" ({p.url}): {window.replay.answered} answers from the copy, {len(missing)} missing.")
            for address, _ in missing:
                print(f"  Not in the copy: {address}")
            return 1 if missing else 0


def _command(args):
    return open_copy(args.folder, args.page or "", args.headless, args.downloads)


def register_cli(subparsers):
    p = subparsers.add_parser("open", help="open a copy in the CEREBRO window, without the internet")
    p.add_argument("folder", metavar="DIR")
    p.add_argument("--page", metavar="ADDRESS", help="go straight to this page (default: a list of the saved pages)")
    p.add_argument("--downloads", metavar="FOLDER", help="where files from the copy go (default: your Downloads folder)")
    p.add_argument("--headless", action="store_true", help="no window: open the page, say what was missing, and stop (for tests)")
    p.set_defaults(run=_command)
