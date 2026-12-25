"""Uses the screens of the CEREBRO browser extension the way a person does: only by looking at them and pressing what is there.

  python tests/extension_ui_check.py [PART ...]

The parts:
  words      every word a screen uses is in extension/_locales, none is left over, and none is one that only technical people know
  screens    every screen and every state of it, also the rare ones, drawn from made-up reports of the background: in light and dark, wide and
             very narrow. Nothing is cut off, everything can be reached and named without a mouse, and the words are readable (contrast)
  page       the real thing on a made-up site: first run, save this page, the list of what was not saved, open my copy with the site switched
             off, download as a folder, rename, update, delete
  look       save while I look around: pause, carry on, finish
  site       save the whole site: pause and carry on, close the panel in the middle, what was not saved, open my copy with the site switched off
  linked     this page and the pages it links to, then one click further; a limit that is reached, and the rest after that
  restart    the browser is closed in the middle of a whole site, started again, and the saving is carried on
  signed-out the website signs the person out in the middle; they sign in again and carry on
  big        a site with thousands of pages and no limit: the panel asks before it goes on
  one-file   a copy as one file for CEREBRO, deleted, and added again from that file
  stopped    the tab is closed in the middle, the computer is full, a page that never opens, pages that may not be touched

Options: --extension FOLDER (another one than extension/), --port N (uses N and N+1), --shots FOLDER (a picture of every screen), --talk, --patience SECONDS, --keep
"""
import argparse
import json
import re
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from playwright.sync_api import Error, sync_playwright  # noqa: E402

import extension_core_check  # noqa: E402
from extension_core_check import Chrome, Tripwire  # noqa: E402
from sites.server import Ground  # noqa: E402

EXT = HERE.parent / "extension"
TECHNICAL = r"debug|request|origin|cache|service worker|script|server|\bURL\b|HTTP|cookie|token|\bAPI\b|\bHTML\b|\bZIP\b|\bcrawl|domain|session|storage|undefined|null|NaN|\[object|\$\d"
PARTS = ["words", "screens", "page", "look", "site", "linked", "restart", "signed-out", "big", "one-file", "stopped"]


class Panel:
    """The side panel, opened as an ordinary tab, about one tab with a website."""

    def __init__(self, chrome, shots, tab=None, width=360, height=780, stage=None, at="ui/panel.html"):
        self.chrome, self.shots = chrome, shots
        self.page = chrome.context.new_page()
        self.page.set_viewport_size({"width": width, "height": height})
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        if stage:
            self.page.add_init_script(stage)
        self.page.goto(f"chrome-extension://{chrome.id}/{at}" + (f"?tab={tab}" if tab else ""))

    def view(self):
        return self.page.evaluate("() => [...document.querySelectorAll('main > section')].filter(s => !s.hidden).map(s => s.id).join()")

    def wait(self, view, seconds=60):
        end = time.monotonic() + seconds
        while self.view() != view:
            if time.monotonic() > end:
                raise Error(f"the panel never showed \"{view}\"; it shows \"{self.view()}\": {self.words()[:300]!r}")
            self.page.wait_for_timeout(100)

    def words(self):
        return self.page.evaluate("() => document.body.innerText")

    def press(self, name, within="body"):
        """By its words, as a person finds it."""
        self.page.locator(within).get_by_role("button", name=name).first.click(timeout=20000)

    def shot(self, name):
        if self.shots:
            self.page.evaluate("() => scrollTo(0, 0)")
            self.page.wait_for_timeout(250)
            self.page.screenshot(path=str(self.shots / f"{name}.png"), full_page=True)


def messages():
    return {k: v["message"] for k, v in json.loads((EXT / "_locales/en/messages.json").read_text("utf-8")).items()}


def words(playwright, name, work, options, log):
    wrong, have = [], messages()
    code = {f.name: f.read_text("utf-8") for f in [*(EXT / "ui").glob("*.js"), *(EXT / "ui").glob("*.html"), EXT / "popup.html", EXT / "popup.js", EXT / "manifest.json"]}
    text = "\n".join(code.values())
    used = set(re.findall(r'data-t(?:-label)?="(\w+)"', text)) | set(re.findall(r"__MSG_(\w+)__", text))
    wrong += [f"the screens use \"{k}\", which has no words" for k in used if k not in have]
    said = set(re.findall(r"['\"`](\w+)['\"`]", text)) | used
    made = [r"why_\w+", r"left_out_\w+", r"clicks_\w+", r"reach_hint_\w+", r"copy_part_\w+", r"working_\w+", r"\w+_title", r"\w+_(one|other)", r"now_\w+"]        # names put together from pieces
    wrong += [f"\"{k}\" is not used anywhere" for k in have if k not in said and not any(re.fullmatch(m, k) for m in made)]
    for k, v in have.items():
        bad = re.search(TECHNICAL, re.sub(r"\$[1-9]", "", v), re.I)
        if bad:
            wrong.append(f"\"{k}\" has a technical word, {bad[0]!r}: {v}")
        if "!" in v or "  " in v:
            wrong.append(f"\"{k}\": {v}")
    loose = re.findall(r">\s*([A-Za-z][^<>{}]{2,})<", re.sub(r"<!--.*?-->|<title>.*?</title>|<code>.*?</code>|<h1>CEREBRO</h1>", "", code["panel.html"] + code["popup.html"], flags=re.S))
    wrong += [f"words that are not in _locales: {x.strip()!r}" for x in loose]
    return wrong, []


# ---------------------------------------------------------------- every screen, drawn from made-up reports

GB, NOW = 10**9, "Date.UTC(2026, 11, 25, 9, 30)"
COPY = {"id": "a", "name": "The bird book", "start": "https://birds.example/", "state": "done", "created": 1766655000000, "updated": 1766655000000, "counts": {"pages": 42, "exchanges": 300, "refused": 2, "losses": 3, "bytes": 38_400_000}}
MORE = [COPY, {**COPY, "id": "b", "name": "Evening course: Introduction to drawing with a very long name that goes on", "start": "https://learn.example/course", "state": "paused", "counts": {**COPY["counts"], "pages": 117, "bytes": 1.4 * GB, "losses": 0, "refused": 0}},
        {**COPY, "id": "c", "name": "Pancakes", "start": "https://cook.example/pancakes", "counts": {**COPY["counts"], "pages": 1, "bytes": 640_000, "losses": 0, "refused": 0}}]
LIST = [{"address": "https://birds.example/films/owl.mp4", "reason": "The site did not answer.", "page": "https://birds.example/owls", "times": 2, "held": False},
        {"address": "https://birds.example/map/tiles?x=2&y=7", "reason": "The site did not answer.", "page": "https://birds.example/map", "times": 1, "held": False},
        {"address": "https://birds.example/sounds/" + "very-long-name-" * 9 + ".mp3", "reason": "The answer broke off before it was complete.", "page": "https://birds.example/owls", "times": 1, "held": False},
        {"address": "https://birds.example/api/viewed", "reason": "This would have told the site what you did.", "page": "https://birds.example/owls", "times": 14, "held": True},
        {"address": "https://birds.example/owls", "reason": 'Needs the live site: "Add to my favourites" was not pressed, because it says "add".', "page": "https://birds.example/owls", "times": 1, "held": True},
        {"address": "https://birds.example/news", "reason": "The end of a long page: the page goes on without an end.", "page": "https://birds.example/news", "times": 1, "held": True},
        {"address": "https://birds.example/news/2019", "reason": "Not opened: the number of pages you chose was reached.", "page": "https://birds.example/news", "times": 1, "held": False},
        {"address": "https://birds.example/logout", "reason": "This would sign you out.", "page": "", "times": 1, "held": True}]
IDLE = {"what": "", "note": "", "problem": "", "last": None, "by": "", "copy": None, "tabs": []}
RUN = {**IDLE, "what": "saving", "by": "site", "copy": {**COPY, "counts": {**COPY["counts"], "pages": 128, "bytes": 96_300_000}}, "saved": 2210, "tabs": [1]}
SITE = {"phase": "saving", "copy": "a", "start": "https://birds.example/", "done": 128, "todo": 214, "now": "https://birds.example/birds-of-the-world/owls/long-eared-owl", "bytes": 96_300_000, "limits": {"pages": 500, "bytes": 500e6, "steps": None, "subdomains": False}}
WEB = "https://birds.example/owls"
SCREENS = {
    "first-run": {"set": {"welcomed": False}},
    "home": {},
    "home-paused-copy": {"copies": MORE},
    "home-no-whole-site": {"site": None},
    "home-browser-page": {"address": "chrome://settings/"}, "home-new-tab": {"address": "chrome://newtab/"}, "home-web-store": {"address": "https://chromewebstore.google.com/detail/x"}, "home-file": {"address": "file:///home/x/a.html"},
    "home-problem": {"core": {**IDLE, "problem": "The browser did not let CEREBRO into this tab. Close its developer tools if they are open, then try again. (Another debugger is attached)"}},
    "saving-page": {"core": {**RUN, "by": "page", "note": "Looking at the whole page...", "saved": 37, "copy": {**COPY, "counts": {**COPY["counts"], "pages": 1, "bytes": 2_100_000}}}},
    "saving-look": {"core": {**RUN, "by": "person", "note": "", "copy": {**COPY, "counts": {**COPY["counts"], "pages": 6}}}},
    "saving-site-over-the-limit": {"core": RUN, "site": {**SITE, "todo": 1130}},
    "saving-site": {"core": RUN, "site": SITE},
    "saving-linked": {"core": RUN, "site": {**SITE, "done": 4, "todo": 31, "limits": {**SITE["limits"], "steps": 1}}},
    "saving-site-resting": {"core": RUN, "site": {**SITE, "resting": 40}},
    "saving-site-finishing": {"core": {**RUN, "what": "finishing", "note": "Taking your sign-in out of the copy..."}, "site": {**SITE, "phase": "finishing"}},
    "big-site": {"core": RUN, "site": {**SITE, "phase": "saving", "done": 180, "todo": 4020, "limits": {"pages": None, "bytes": None}}, "then": {"phase": "paused"}},
    "paused": {"site": {**SITE, "phase": "paused", "why": ""}},
    "signed-out": {"site": {**SITE, "phase": "paused", "why": "signed_out"}},
    "paused-by-a-problem": {"site": {**SITE, "phase": "paused", "why": "problem", "problem": "The website did not answer."}},
    "tab-closed": {"core": {**IDLE, "problem": "The tab was closed, so the saving stopped. What is saved is kept, and you can carry on.", "last": {"done": "paused", "copy": "a"}}},
    "cancel-pressed": {"core": {**IDLE, "problem": "The browser was told to stop. What is saved is kept, and you can carry on.", "last": {"done": "paused", "copy": "a"}}},
    "computer-full": {"core": {**IDLE, "problem": "There is no room left on this computer for this copy.", "last": {"done": "paused", "copy": "a"}}},
    "done-whole": {"core": {**IDLE, "last": {"done": "saved", "copy": "c", "left": []}}, "list": [], "copies": MORE},
    "done-some-missing": {"core": {**IDLE, "last": {"done": "saved", "copy": "a", "left": []}}},
    "done-linked": {"core": {**IDLE, "last": {"done": "saved", "copy": "a", "left": []}}, "list": [], "site": {**SITE, "phase": "done", "why": "", "limits": {**SITE["limits"], "steps": 1}}},
    "done-at-the-limit": {"core": {**IDLE, "last": {"done": "saved", "copy": "a", "left": [{"address": "https://birds.example/app.js", "what": "token"}]}}, "site": {**SITE, "phase": "done", "why": "pages"}},
    "done-making-folder": {"core": {**IDLE, "last": {"done": "saved", "copy": "a", "left": []}}, "folder": {"what": "simple", "copy": "a", "done": 42, "total": 100}},
    "done-folder-ready": {"core": {**IDLE, "last": {"done": "saved", "copy": "a", "left": []}}, "folder": {"what": "", "last": {"what": "simple", "copy": "a", "file": "/home/kim/Downloads/The bird book - offline copy.zip", "left_out": 1}}},
    "copy-open": {"core": {**IDLE, "what": "open", "copy": COPY, "tabs": [1], "lists": {"missing": []}}},
    "copy-open-missing": {"core": {**IDLE, "what": "open", "copy": COPY, "tabs": [1], "lists": {"missing": [{"address": "https://birds.example/puffins", "page": "https://birds.example/", "method": "GET"}]}}},
    "copies-download": {"copies": MORE, "press": ["My copies", "Download: Pancakes"]},
    "copies": {"copies": MORE, "press": ["My copies"]}, "copies-none": {"copies": [], "press": ["My copies"]},
    "copies-delete": {"copies": MORE, "press": ["My copies", "Delete: Pancakes"]}, "copies-rename": {"copies": MORE, "press": ["My copies", "Rename: Pancakes"]},
    "missing-list": {"copies": MORE, "press": ["My copies", "See what is missing"]},
    "settings": {"press": ["Settings"]},
}
# The window for the CEREBRO program: what it is told.
PROGRAM = {**IDLE, "connected": True, "known": True, "why": "", "privateAllowed": False, "last": None, "copy": {"name": "MyCopy", "start": WEB, "last": WEB, "list": "#", "counts": {**COPY["counts"]}, "losses": [x for x in LIST if not x["held"]], "refused": [x for x in LIST if x["held"]]}}
WINDOW = {
    "program-not-there": {**PROGRAM, "connected": False, "known": False, "copy": None}, "program-ready": PROGRAM, "program-saving": {**PROGRAM, "what": "saving"}, "program-finishing": {**PROGRAM, "what": "finishing"},
    "program-saved": {**PROGRAM, "last": {"done": "saved", "still": []}}, "program-open": {**PROGRAM, "what": "open", "copy": {**PROGRAM["copy"], "open": {"answered": 12, "missing": [{"address": WEB, "kind": "document"}]}}},
}
VIEWS = [("first-run", "hello"), ("home", "home"), ("saving", "working"), ("big", "big"), ("paused", "halted"), ("signed-out", "halted"), ("tab-", "halted"), ("cancel", "halted"), ("computer", "halted"), ("done", "done"),
         ("copy-open", "open"), ("copies", "copies"), ("missing", "missing"), ("settings", "settings")]
STAGE = """(() => {
  const s = %s, answers = {'core.state': s.core, 'site.state': s.site ?? undefined, 'export.state': s.folder, 'core.copies': {copies: s.copies, room: {used: 1.44e9, free: 58e9}}, 'ui.extras': {a: {picture: '', waiting: 212, opened: 500, set: {pages: 500, bytes: 5e8}}},
    'core.notSaved': {list: s.list, opened: null}, state: {connected: false}};
  chrome.runtime.sendMessage = async m => { if (m.what === 'site.pause' && s.then) { Object.assign(s.site, s.then); answers['core.state'] = s.idle; } return answers[m.what] ?? undefined; };
  chrome.storage.local.get = async () => ({set: s.set, kinds: {a: 'site', b: 'site', c: 'page'}});
  chrome.storage.local.set = chrome.storage.session.set = async () => {};
  chrome.storage.session.get = async () => ({});
  chrome.tabs.query = async () => [{id: 1, url: s.address, title: s.title}];
})()"""

# Everything that is cut off, has no name, can't be reached, or can't be read.
JUDGE = """() => {
  const wrong = [], seen = e => e.checkVisibility({contentVisibilityAuto: true, visibilityProperty: true}) && e.getClientRects().length && !e.closest('.aloud'), said = e => (e.innerText || e.getAttribute('aria-label') || e.id || e.tagName).trim().slice(0, 50);
  if (document.documentElement.scrollWidth > innerWidth) wrong.push(`wider than the panel: ${document.documentElement.scrollWidth} of ${innerWidth}`);
  for (const e of document.querySelectorAll('button, select, input, summary')) {
    if (!seen(e)) continue;
    const label = e.getAttribute('aria-label') || e.innerText || [...e.labels || []].map(l => l.innerText).join('');
    if (!label.trim()) wrong.push(`nothing says what this is: ${e.outerHTML.slice(0, 80)}`);
    if (e.tabIndex < 0) wrong.push(`can't be reached with the keyboard: ${said(e)}`);
    const r = e.getBoundingClientRect(), box = e.type === 'checkbox' ? e.closest('label').getBoundingClientRect() : r;
    if (box.height < 24 || box.width < 24) wrong.push(`too small to press: ${said(e)} ${Math.round(box.width)}x${Math.round(box.height)}`);
    if (e.scrollWidth > e.clientWidth + 1 && e.tagName === 'BUTTON') wrong.push(`the words don't fit: ${said(e)}`);
  }
  const pen = Object.assign(document.createElement('canvas'), {width: 1, height: 1}).getContext('2d', {willReadFrequently: true});
  const colour = c => { pen.clearRect(0, 0, 1, 1); pen.fillStyle = c; pen.fillRect(0, 0, 1, 1); return [...pen.getImageData(0, 0, 1, 1).data]; };
  const light = c => { const [r, g, b] = c.map(x => x / 255).map(x => x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const e = walk.currentNode.parentElement;
    if (!walk.currentNode.data.trim() || !seen(e) || e.closest('[aria-hidden]')) continue;
    let back = null;
    for (let b = e; b && !back; b = b.parentElement) { const c = colour(getComputedStyle(b).backgroundColor); if (c[3] === 255) back = c; }
    const [a, b] = [light(colour(getComputedStyle(e).color)), light(back || colour('Canvas'))].sort((x, y) => y - x), ratio = (a + 0.05) / (b + 0.05);
    if (ratio < 4.5) wrong.push(`hard to read (${ratio.toFixed(1)}): ${said(e)}`);
  }
  if (!document.querySelector('h1')) wrong.push('no title');
  return [...new Set(wrong)];
}"""


def screens(playwright, name, work, options, log):
    wrong = []
    chrome = Chrome(playwright, work, options.port)
    try:
        for name, given in SCREENS.items():
            core = given.get("core", IDLE)
            made = {"core": core, "then": given.get("then"), "idle": IDLE, "site": given.get("site", {"phase": ""}), "folder": given.get("folder", {"what": "", "last": None, "problem": ""}), "copies": given.get("copies", [COPY]), "list": given.get("list", LIST),
                    "set": {"welcomed": True, **given.get("set", {})}, "address": given.get("address", WEB), "title": "Owls and where to find them"}
            for look, width in (("light", 360), ("dark", 360), ("light", 250)):
                p = Panel(chrome, options.shots, width=width, stage=STAGE % json.dumps(made))
                p.page.emulate_media(color_scheme=look, reduced_motion="reduce")
                p.page.wait_for_function("() => [...document.querySelectorAll('main > section')].some(s => !s.hidden)")
                kind = next(v for k, v in VIEWS if name.startswith(k))
                try:
                    if not given.get("press"):
                        p.wait(kind, 8)
                    for button in given.get("press", ()):
                        p.press(button)
                    p.wait(kind, 8)
                except Error as e:
                    wrong.append(f"{name}: {str(e)[:200]}")
                p.page.wait_for_timeout(200)
                for d in p.page.locator("summary").all()[:2]:
                    if d.is_visible():
                        d.click()
                where = f"{name}, {look}, {width} wide"
                wrong += [f"{where}: {x}" for x in p.page.evaluate(JUDGE) + p.errors]
                bad = re.search(TECHNICAL, p.words().replace(".zip", ""), re.I)
                if bad:
                    wrong.append(f"{where}: a technical word, {bad[0]!r}")
                p.shot(f"{name}" + ("" if (look, width) == ("light", 360) else f"-{look}" if width == 360 else "-narrow"))
                log(f"  {where}: {p.view()}")
                p.page.close()
        for name, now in WINDOW.items():
            for look in ("light", "dark"):
                p = Panel(chrome, options.shots, at="popup.html", stage="""(() => { const s = %s; chrome.runtime.sendMessage = async () => s; chrome.tabs.query = async () => [{id: 1, url: %s}]; })()""" % (json.dumps(now), json.dumps(WEB)))
                p.page.emulate_media(color_scheme=look, reduced_motion="reduce")
                p.page.wait_for_timeout(400)
                wrong += [f"{name}, {look}: {x}" for x in p.page.evaluate(JUDGE) + p.errors]
                bad = re.search(TECHNICAL, p.words(), re.I)
                if bad:
                    wrong.append(f"{name}: a technical word, {bad[0]!r}")
                p.shot(name + ("" if look == "light" else "-dark"))
                p.page.close()
    finally:
        chrome.close()
    return wrong, []


# ---------------------------------------------------------------- the real thing

class Journey:
    """A site from tests/sites, a browser, a tab with the site and the panel about it."""

    def __init__(self, playwright, work, options, site, address, sign_in=True):
        self.ground = Ground(options.port)
        self.ground.start()
        self.site = self.ground.site(site)
        self.site.reset()
        self.chrome = Chrome(playwright, work, options.port)
        self.options = options
        door = self.site.sheet["sign_in"]
        self.tab, self.number = self.chrome.new_tab(door["login_url"] if door and sign_in else address)
        if door and sign_in:
            self.tab.fill("input[type=password]", door["password"])
            self.tab.fill("input:not([type=password]):not([type=hidden])", door["user"])
            self.tab.press("input[type=password]", "Enter")
            self.tab.wait_for_timeout(800)
            self.tab.goto(address)
        self.panel = Panel(self.chrome, options.shots, self.number)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.chrome.close()
        self.ground.stop()

    def welcome(self):
        self.panel.wait("hello")
        self.panel.shot("real-first-run")
        self.panel.press("Start")
        self.panel.wait("home")

    def copy_shows(self, words, wrong, inside=None):
        """Open my copy, with the site switched off."""
        self.ground.stop()
        with Tripwire(self.options.port) as wire:
            self.panel.press("Open my copy")
            self.panel.wait("open")
            page = self.chrome.page_of(self.chrome.ask("state")["tabs"][0], self.tab)
            try:
                page.wait_for_function("w => document.body && document.body.innerText.includes(w)", arg=words, timeout=self.options.patience * 1000)
                if inside:
                    inside(page)
            except Error as e:
                wrong.append(f"the copy does not show {words!r}: {e}")
            self.panel.shot("real-copy-open")
            self.panel.press("Close the copy")
            self.panel.wait("home")
            if wire.asked:
                wrong.append(f"the site was asked while the copy was open: {wire.asked[:3]}")


def account(site):
    return [f"something on the site was changed: {k}" for k in dict(site.counts) if k.startswith("write:")]


def page(playwright, name, work, options, log):
    wrong, notes = [], []
    with Journey(playwright, work, options, "plain", "http://plain.test/lessons/1") as j:
        p = j.panel
        j.welcome()
        if "Rivers" not in p.words() or "plain.test" not in p.words():
            wrong.append(f"the panel does not say which page this is about: {p.words()[:200]}")
        p.shot("real-home")
        if not j.chrome.worker().evaluate("() => chrome.sidePanel.getPanelBehavior()")["openPanelOnActionClick"]:
            wrong.append("the button in the browser does not open the side panel")
        p.press("Save this page")
        p.wait("working", 20)
        p.shot("real-saving-page")
        p.wait("done", 90)
        p.page.wait_for_timeout(600)
        p.shot("real-done")
        if p.page.evaluate("() => document.activeElement.id") != "done-title":
            wrong.append("the keyboard is not at the title of the new screen: " + p.page.evaluate("() => document.activeElement.outerHTML.slice(0, 80)"))
        said = p.words()
        if "What was not saved" not in said or not ("Nothing is missing" in said or "Could not be saved" in said or "Left alone on purpose" in said):
            wrong.append(f"no list of what was not saved: {said}")
        # ---- as a folder
        if p.page.locator("#done-folder").is_enabled():
            wrong += folder(p, work, "Rivers")
        else:
            notes.append("the folder download is not there yet; its button says so")
            if "Not ready in this version" not in said:
                wrong.append("the button for the folder does not say why it can't be pressed")
        # ---- update, rename
        p.press("My copies")
        p.wait("copies")
        if not p.page.locator("#copies-list img.picture").count():
            wrong.append("the copy has no picture")
        p.shot("real-copies")
        p.press("Rename: Rivers")
        p.page.keyboard.type("My rivers")
        p.page.keyboard.press("Enter")
        p.page.get_by_text("My rivers").first.wait_for(timeout=10000)
        before = len(j.site.log)
        p.press("Update: My rivers")
        p.wait("working", 20)
        p.wait("done", 90)
        log(f"  the site was asked {before} times before the update and {len(j.site.log)} times after it")
        if len(j.site.log) <= before:
            wrong.append("updating did not ask the site for anything")
        if len(j.chrome.ask("copies")["copies"]) != 1:
            wrong.append("updating made a second copy")
        j.copy_shows("A river starts at its source.", wrong)
        # ---- away with it
        p.press("My copies")
        p.press("Delete: My rivers")
        p.page.wait_for_timeout(200)
        if p.page.evaluate("() => document.activeElement.innerText") != "Keep it":
            wrong.append("the safe answer is not the one the keyboard is on")
        p.press("Delete it")
        p.page.get_by_text("No copies yet").wait_for(timeout=15000)
        p.shot("real-copies-none")
        if j.chrome.ask("copies")["copies"]:
            wrong.append("the copy is still there")
        wrong += account(j.site) + p.errors
    return wrong, notes


def folder(p, work, words):
    p.press("Download as a folder")
    p.page.get_by_role("button", name="Show the file").wait_for(timeout=180000)
    p.shot("real-folder")
    file = p.page.evaluate("() => chrome.runtime.sendMessage({what: 'export.state'})")["last"]["file"]     # where the browser says it put it
    names = zipfile.ZipFile(file).namelist()
    text = "".join(zipfile.ZipFile(file).read(n).decode("utf-8", "replace") for n in names if n.endswith(".html"))
    return [] if words in text else [f"the folder does not have the page in it: {names[:20]}"]


def look(playwright, name, work, options, log):
    wrong = []
    with Journey(playwright, work, options, "spa", "http://spa.test/") as j:
        p = j.panel
        j.welcome()
        # With the keyboard alone.
        p.page.evaluate("() => { document.activeElement.blur(); scrollTo(0, 0); }")
        for _ in range(30):
            p.page.keyboard.press("Tab")
            if p.page.evaluate("() => document.activeElement.id") == "look":
                break
        else:
            wrong.append("the Tab key never gets to \"Save while I look around\"")
            p.page.focus("#look")
        p.page.keyboard.press("Enter")
        p.wait("working", 20)
        j.tab.wait_for_function("() => document.body && document.body.innerText.includes('Poetry')")
        p.shot("real-look")
        p.press("Pause")
        p.wait("halted", 40)
        p.shot("real-paused")
        p.press("Not now")
        p.wait("home")
        p.page.locator("#unfinished").get_by_role("button", name="Carry on").click()
        p.wait("working", 20)
        j.tab.wait_for_function("() => document.body && document.body.innerText.includes('Poetry')")
        j.tab.click("text=People")
        j.tab.wait_for_function("() => document.body.innerText.includes('Ada')")
        p.press("Finish")
        p.wait("done", 90)

        def inside(page):
            page.click("text=People")
            page.wait_for_function("() => document.body.innerText.includes('Ada')", timeout=options.patience * 1000)
        j.copy_shows("Poetry", wrong, inside)
        # a paused copy that is called finished as it is
        wrong += account(j.site) + p.errors
    return wrong, []


def site(playwright, name, work, options, log):
    wrong = []
    with Journey(playwright, work, options, "plain", "http://plain.test/home") as j:
        p = j.panel
        j.welcome()
        p.page.wait_for_timeout(500)
        if not p.page.locator("#save-site").is_enabled():
            said = "not ready in this version" in p.words()
            return ([] if said else ["the button for the whole site does not say why it can't be pressed"]), ["whole-site saving is not there yet; its button says so"]
        p.press("Save the whole site")
        p.wait("working", 20)
        p.page.wait_for_timeout(1500)
        p.shot("real-saving-site")
        p.press("Pause")
        p.wait("halted", 60)
        p.shot("real-site-paused")
        p.press("Carry on")
        p.wait("working", 60)
        # The panel is closed, and opened again when all is done.
        p.page.close()
        wrong += p.errors
        end = time.monotonic() + 400
        while j.chrome.desk.evaluate("() => chrome.runtime.sendMessage({what: 'site.state'})")["phase"] != "done":
            if time.monotonic() > end:
                raise Error("the saving never ended after the panel was closed")
            j.chrome.desk.wait_for_timeout(300)
        if j.chrome.worker().evaluate("() => chrome.action.getBadgeText({})") != "✓":
            wrong.append("the button in the browser does not show that the saving is done")
        p = j.panel = Panel(j.chrome, options.shots, j.number)
        p.wait("done", 20)
        p.page.wait_for_timeout(800)
        p.shot("real-site-done")
        log("  " + " | ".join(p.words().split("\n")))
        pages = {x["address"] for x in j.chrome.ask("pages", copy=j.chrome.ask("copies")["copies"][0]["id"])["pages"]}
        for x in ("lessons/1", "lessons/2", "lessons/3", "about", "account"):
            if f"http://plain.test/{x}" not in pages:
                wrong.append(f"not in the copy: {x}")
        if "logout" in "".join(pages):
            wrong.append("it opened the page that signs out")
        if p.page.locator("#done-folder").is_enabled():
            wrong += folder(p, work, "Mountains are made by folding rock.")

        def inside(page):
            page.click("text=About")
            page.wait_for_function("() => document.body.innerText.includes('About this site')", timeout=options.patience * 1000)
        j.copy_shows("Welcome back", wrong, inside)
        wrong += account(j.site) + p.errors
    return wrong, []


def saved_pages(chrome):
    return {x["address"].replace("http://plain.test/", "") for x in chrome.ask("pages", copy=chrome.ask("copies")["copies"][0]["id"])["pages"]}


def linked(playwright, name, work, options, log):
    wrong = []
    with Journey(playwright, work, options, "plain", "http://plain.test/lessons/1") as j:
        p = j.panel
        j.welcome()
        if not p.page.locator("#save-linked").is_enabled():
            return [], ["saving linked pages is not there yet"]
        p.press("Save this page and its links")
        p.wait("done", 200)
        p.page.wait_for_timeout(600)
        p.shot("real-linked")
        first = saved_pages(j.chrome)
        log(f"  one click: {sorted(first)}")
        p.press("Go one click further")
        p.wait("working", 60)
        p.wait("done", 200)
        more = saved_pages(j.chrome)
        log(f"  two clicks: {sorted(more)}")
        if not {"lessons/1", "lessons/2"} <= first or "lessons/3" in first:
            wrong.append(f"one click away is not what was saved: {sorted(first)}")
        if not first < more or "lessons/3" not in more:
            wrong.append(f"one click further did not bring more: {sorted(more)}")
        # ---- a limit, and the rest
        p.press("Save something else")
        p.wait("home")
        p.press("My copies")
        p.press("Delete: ")
        p.press("Delete it")
        p.page.get_by_text("No copies yet").wait_for(timeout=15000)
        p.page.get_by_role("button", name="Save", exact=True).click()
        p.page.evaluate("""() => { const e = document.getElementById('limit-pages'); e.append(new Option('2', '2')); e.value = '2'; e.dispatchEvent(new Event('change')); }""")      # a limit that this small site reaches
        p.press("Save the whole site")
        p.wait("done", 200)
        p.page.wait_for_timeout(600)
        p.shot("real-limit")
        if "It stopped at your limit of 2 pages" not in p.words():
            wrong.append(f"the limit is not told: {p.words()[:300]}")
        p.press("My copies")
        p.page.get_by_text("A part of the site:").wait_for(timeout=10000)
        p.shot("real-copies-part")
        few = len(saved_pages(j.chrome))
        p.press("Save the rest: ")
        p.wait("done", 200)
        if len(saved_pages(j.chrome)) <= few:
            wrong.append("Save the rest did not save more")
        wrong += account(j.site) + p.errors
    return wrong, []


class Again(Chrome):
    """The same browser, started once more."""

    def __init__(self, playwright, old, port):
        self.profile = old.profile
        self.context = playwright.chromium.launch_persistent_context(
            self.profile, executable_path=extension_core_check.BROWSER, headless=True, accept_downloads=True,
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}", "--no-proxy-server",
                  f"--host-resolver-rules=MAP *.test 127.0.0.1:{port}, MAP *.localhost 127.0.0.1:{port}, MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"])
        self.id = old.id
        self.desk = self.context.new_page()
        self.desk.goto(f"chrome-extension://{self.id}/popup.html")


def restart(playwright, name, work, options, log):
    wrong = []
    with Journey(playwright, work, options, "plain", "http://plain.test/home") as j:
        p = j.panel
        j.welcome()
        if not p.page.locator("#save-site").is_enabled():
            return [], ["whole-site saving is not there yet"]
        p.press("Save the whole site")
        p.page.wait_for_function("() => Number(document.getElementById('n-done').textContent) >= 1", timeout=60000)
        wrong += p.errors
        cookies = [c for c in j.chrome.context.cookies()]
        j.chrome.close()
        j.chrome = Again(playwright, j.chrome, options.port)
        j.chrome.context.add_cookies(cookies)     # a browser forgets a sign-in "until the browser is closed"; this part is not about that
        before = saved_pages(j.chrome)
        j.tab, j.number = j.chrome.new_tab("http://plain.test/home")
        p = j.panel = Panel(j.chrome, options.shots, j.number)
        p.wait("home")
        p.page.locator("#unfinished button").wait_for(timeout=20000)
        p.shot("real-restarted")
        log(f"  saved before the browser was closed: {sorted(before)}")
        p.page.locator("#unfinished").get_by_role("button", name="Carry on").click()
        p.wait("done", 300)
        pages = saved_pages(j.chrome)
        if not before <= pages or not {"lessons/1", "lessons/2", "lessons/3", "about", "account"} <= pages:
            wrong.append(f"not all pages are there after carrying on: {sorted(pages)}")
        if len(j.chrome.ask("copies")["copies"]) != 1:
            wrong.append("carrying on made a second copy")
        j.copy_shows("Welcome back", wrong)
        wrong += account(j.site) + p.errors
    return wrong, []


def signed_out(playwright, name, work, options, log):
    wrong = []
    with Journey(playwright, work, options, "plain", "http://plain.test/home") as j:
        p, context = j.panel, j.chrome.context
        j.welcome()
        if not p.page.locator("#save-site").is_enabled():
            return [], ["whole-site saving is not there yet"]
        p.press("Save the whole site")
        p.page.wait_for_function("() => Number(document.getElementById('n-done').textContent) >= 1", timeout=60000)
        cookies = context.cookies()
        context.clear_cookies()
        p.wait("halted", 120)
        p.shot("real-signed-out")
        if "You were signed out" not in p.words():
            wrong.append(f"being signed out is not told: {p.words()}")
        with context.expect_page() as opened:
            p.press("Go to the website")
        log(f"  the page to sign in: {opened.value.url}")
        context.add_cookies(cookies)
        opened.value.close()
        p.press("Carry on")
        p.wait("done", 300)
        pages = saved_pages(j.chrome)
        if not {"lessons/1", "lessons/2", "lessons/3", "about", "account"} <= pages:
            wrong.append(f"not all pages are there after signing in again: {sorted(pages)}")
        j.copy_shows("Welcome back", wrong)
        wrong += account(j.site) + p.errors
    return wrong, []


class Gone:
    """A website that is switched off a moment later."""

    def __init__(self, port, links=0):
        self.on, self.links = True, links

        class H(BaseHTTPRequestHandler):
            def do_GET(h):
                if self.on:
                    self.answer(h)

            def log_message(self, *a):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, h):
        h.send_response(200)
        h.send_header("Content-Type", "text/html")
        h.end_headers()
        h.wfile.write(b"<!doctype html><title>Here for a moment</title><p>Hello" + (b"".join(b"<a href='/page/%d'>Page %d</a> " % (i, i) for i in range(self.links)) if h.path == "/" else b""))

    def stop(self):
        self.on = False
        self.server.shutdown()
        self.server.server_close()


def big(playwright, name, work, options, log):
    wrong = []
    with Journey(playwright, work, options, "plain", "http://plain.test/about") as j:
        p = j.panel
        j.welcome()
        if not p.page.locator("#save-site").is_enabled():
            return [], ["whole-site saving is not there yet"]
        many = Gone(options.port + 1, links=2500)
        j.tab.goto(f"http://127.0.0.1:{options.port + 1}/")
        p.page.get_by_text("Here for a moment").wait_for(timeout=10000)
        p.page.select_option("#limit-pages", label="No limit")
        p.press("Save the whole site")
        p.wait("big", 120)
        p.page.wait_for_timeout(500)
        p.shot("real-big")
        log("  " + " | ".join(p.words().split("\n")))
        # Closed and opened again, it still asks.
        p.page.close()
        p = j.panel = Panel(j.chrome, options.shots, j.number)
        p.wait("big", 20)
        p.press("Finish with what I have")
        p.wait("done", 120)
        p.page.wait_for_timeout(500)
        p.shot("real-big-done")
        if "more pages were found" in p.words() or "Saved a part of the site" not in p.words():
            wrong.append(f"the end does not say that it is only a part: {p.words()[:300]}")
        if "Not reached" not in p.words() or "Nothing is missing" in p.words():
            wrong.append("the pages that were found and not saved are not on the list")
        many.stop()
        wrong += p.errors
    return wrong, []


def one_file(playwright, name, work, options, log):
    wrong = []
    with Journey(playwright, work, options, "plain", "http://plain.test/lessons/2") as j:
        p = j.panel
        j.welcome()
        p.press("Save this page")
        p.wait("done", 90)
        p.press("My copies")
        p.wait("copies")
        button = p.page.get_by_role("button", name="Download: ")
        if not button.is_enabled():
            return [], ["files to take along are not there yet; the button can't be pressed"]
        button.click()
        p.press("As one file for CEREBRO")
        p.page.get_by_role("button", name="Show the file").wait_for(timeout=120000)
        p.shot("real-one-file")
        file = work / "lesson.cerebro"
        shutil.copy(p.page.evaluate("() => chrome.runtime.sendMessage({what: 'export.state'})")["last"]["file"], file)
        p.press("Delete: ")
        p.press("Delete it")
        p.page.get_by_text("No copies yet").wait_for(timeout=15000)
        p.page.set_input_files("#file", str(file))
        p.page.get_by_text("Added: Mountains").wait_for(timeout=60000)
        p.shot("real-added")
        j.ground.stop()
        with Tripwire(options.port) as wire:
            p.press("Open: Mountains")
            p.wait("open")
            page = j.chrome.page_of(j.chrome.ask("state")["tabs"][0], j.tab)
            page.wait_for_function("() => document.body && document.body.innerText.includes('folding rock')", timeout=options.patience * 1000)
            p.press("Close the copy")
            p.wait("home")
            if wire.asked:
                wrong.append(f"the site was asked while the copy was open: {wire.asked[:3]}")
        file = work / "holiday.cerebro"
        file.write_bytes(b"this is not a copy")
        p.press("My copies")
        p.page.set_input_files("#file", str(file))
        p.page.locator("#trouble").wait_for(state="visible", timeout=20000)
        p.shot("real-wrong-file")
        log("  a wrong file: " + p.page.locator("#trouble-text").inner_text())
        wrong += p.errors
    return wrong, []


def stopped(playwright, name, work, options, log):
    wrong = []
    with Journey(playwright, work, options, "plain", "http://plain.test/lessons/2") as j:
        p, chrome = j.panel, j.chrome
        j.welcome()
        # ---- the tab is closed in the middle
        chrome.new_tab("http://plain.test/about")
        other, number = chrome.new_tab("http://plain.test/lessons/3")
        q = Panel(chrome, options.shots, number)
        q.press("Save this page")
        q.wait("working", 20)
        other.close()
        q.wait("halted", 40)
        q.shot("real-tab-closed")
        if "The tab was closed" not in q.words():
            wrong.append(f"a closed tab is not told: {q.words()}")
        q.press("Finish with what I have")
        q.wait("done", 30)
        q.press("Save something else")
        q.wait("home")
        q.page.close()
        # ---- the computer is full
        chrome.worker().evaluate("""() => { self.write = FileSystemWritableFileStream.prototype.write;
          FileSystemWritableFileStream.prototype.write = async () => { throw new DOMException('x', 'QuotaExceededError'); }; }""")
        p.press("Save this page")
        p.wait("halted", 60)
        p.shot("real-full")
        if "Your computer is full" not in p.words():
            wrong.append(f"a full computer is not told: {p.words()}")
        chrome.worker().evaluate("() => { FileSystemWritableFileStream.prototype.write = self.write; }")
        p.press("Carry on")
        p.wait("done", 90)
        p.press("Save something else")
        # ---- a page that never opens, and pages that may not be touched
        copies = len(chrome.ask("copies")["copies"])
        gone = Gone(options.port + 1)
        j.tab.goto(f"http://127.0.0.1:{options.port + 1}/")
        gone.stop()
        p.page.get_by_text("Here for a moment").wait_for(timeout=10000)
        p.press("Save this page")
        p.page.locator("#trouble").wait_for(state="visible", timeout=90000)
        p.shot("real-not-opened")
        p.page.wait_for_timeout(1500)
        log("  " + " | ".join(p.words().split("\n")[:8]))
        if len(chrome.ask("copies")["copies"]) != copies:
            wrong.append("a page that never opened left an empty copy")
        p.press("OK")
        j.tab.goto("chrome://version/")
        p.page.get_by_text("This page belongs to the browser").wait_for(timeout=10000)
        if p.page.locator("#save-page").is_enabled():
            wrong.append("a page of the browser itself can be pressed to be saved")
        wrong += p.errors
    return wrong, []


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("parts", nargs="*", metavar="PART")
    a.add_argument("--port", type=int, default=18844)
    a.add_argument("--shots", type=Path)
    a.add_argument("--extension", type=Path, default=EXT)
    a.add_argument("--patience", type=float, default=20)
    a.add_argument("--talk", action="store_true")
    a.add_argument("--keep", action="store_true")
    options = a.parse_args()
    if options.shots:
        options.shots.mkdir(parents=True, exist_ok=True)
    globals()["EXT"] = extension_core_check.EXT = options.extension.resolve()
    failed = 0
    for part in options.parts or PARTS:
        if part not in PARTS:
            a.error(f"there is no part {part}. The parts: {', '.join(PARTS)}")
        work = Path(tempfile.mkdtemp(prefix=f"cerebro-ui-{part}-"))
        try:
            with sync_playwright() as playwright:
                wrong, notes = globals()[part.replace("-", "_")](playwright, part, work, options, print if options.talk else lambda s: None)
        except Exception as e:                     # one part that breaks must not hide the others
            wrong, notes = [f"{type(e).__name__}: {e}"], []
        finally:
            if not options.keep:
                shutil.rmtree(work, ignore_errors=True)
        print(f"{'ok    ' if not wrong else 'WRONG '} {part}" + "".join(f"\n         {x}" for x in wrong) + "".join(f"\n       note: {x}" for x in notes), flush=True)
        failed += bool(wrong)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
