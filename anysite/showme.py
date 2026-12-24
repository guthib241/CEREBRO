"""Show-me mode: the person uses the site in a visible window, and everything they see is saved.

    python cerebro_any.py show URL --out DIR            browse, press Done in the small window, finished
    python cerebro_any.py show --out DIR                carry on with a copy: opens what is still missing in it

    show = ShowMe(store, start, session=None, headless=False)       store: a Store; session: a Session (session.py)
    with sync_playwright() as pw:
        show.open(pw)                 signs in if need be, opens the site's window and the panel -> True when it worked
        show.run()                    until the person presses Done or closes the window
        show.finish()                 -> the counts, for the closing words (safe to call twice)
    incomplete_pages(store) -> [{"address", "why"}]       pages of a copy with something missing
    wait_until_quiet(...)             see ShowMe.idle(seconds): what run() does, for a limited time (tests)

What is written down for each press (store.presses(), used by the prover). "control" says how to do it again:
    event     "press", "type" (value is what stands in the box afterwards), "choose" (value of a list), or "key" (value: its name)
    find, nth        the control: page.locator(find).nth(nth). ' >> ' leads into a web component
    name, kind       what it says and what it is, in case the page has changed
    frame            the address of the frame it is in, or "" for the page itself
    after            the number of the press before it on the same opened page, or None when it was the first: to
                     see what this press did, open the page and do all of them, the oldest first
and "changed" what it did: shows, hides (lines of text that came and went), address (where it led), loaded
(True: by opening a page), opens (addresses of new tabs), needs_site (why it needs the live site), flagged
(why the safety gate would not have pressed it). state is "done" or "needs the live site".

The safety gate stays on. What pages do by themselves is judged as always. When the person's own press would
change something on the site, nothing is sent until they have answered a question in the panel; no answer
within two minutes counts as no. A change they do send is not kept as an answer, and the copy says that it
needs the live site. Messages on live connections that would change something are never sent.
When a page asks for a password, nothing is kept until the person is in; then the page is loaded once more.
"""
import json
import re
import time
from urllib.parse import urlsplit

from . import canon
from .gate import DESCRIBE_JS, Body, Decision, Gate, clean_address, no_fragment
from .panel import Panel
from .recorder import SIGNING_IN, Recorder
from .session import (LOOK_JS, SESSION_JS, SIGN_IN_ADDRESS, NoScreen, Session, add_sign_in_options, ask_page,
                      may_go_while_signing_in, open_window, sign_in_state)
from .store import Store, page_name
from .wire import launch_browser, quiet

NEEDS_SITE = "needs the live site"
ANSWER_WITHIN = 120                                # seconds for a question; then nothing is sent
PASSWORD = re.compile(rb"""(?:^|[&"'\[_.-])(?:password|passwd|passwort|pass|pwd)[\w\]-]*["']?\s*[=:]|name="[^"]*(?:password|passwd|pwd)""", re.I)
MOST_LINES, LONGEST_LINE = 40, 200

# What a person reads in a frame, inside web components too.
WORDS_JS = """() => { const inside = root => [...root.querySelectorAll('*')].filter(e => e.shadowRoot).map(e =>
    [...e.shadowRoot.children].filter(c => c.getClientRects().length).map(c => '\\n' + c.innerText).join('') + inside(e.shadowRoot)).join('');
  return document.body ? (document.body.innerText + inside(document)).slice(0, 200000) : ''; }"""

# Tells the program what the person presses and types: which control, and the page's words just before.
WATCH_JS = r"""(() => {
  if (self.__cbWatch) return; Object.defineProperty(self, '__cbWatch', {value: 1});
  const describe = %DESCRIBE%, words = %WORDS%, tell = o => { try { self.__cerebroShow(o); } catch (e) {} };
  const CONTROL = 'button,a,area,summary,label,input,select,textarea,video,audio,[role],[onclick],[tabindex],[contenteditable]';
  const parts = e => { const d = describe(e), root = e.getRootNode(); let nth = 0;
    try { nth = Math.max(0, [...root.querySelectorAll(d.find)].indexOf(e)); } catch (x) {}
    if (root.host) { const up = parts(root.host); d.find = up.find + (up.nth ? ' >> nth=' + up.nth : '') + ' >> ' + d.find; }
    d.nth = nth; return d; };
  const control = e => { const path = e.composedPath().filter(n => n.nodeType === 1);
    return path.find(n => n.matches(CONTROL)) || path[0]; };
  const report = (event, e, node, more) => { if (!node) return; const d = parts(node);
    tell({...d, ...more, event, words: words(), on: performance.now(), control: node.matches(CONTROL)}); };
  const writes = n => n && (n.isContentEditable || n.tagName === 'TEXTAREA' || n.tagName === 'INPUT' &&
    !/^(button|submit|reset|image|checkbox|radio|range|color|file|hidden)$/.test(n.type));
  const private_ = n => n.type === 'password' || /^cc-|one-time-code|password/i.test(n.autocomplete || '') ||
    /passw|pwd|card.?num|cvc|cvv|iban|security.?code|(^|[-_])(otp|pin|ssn)([-_]|$)/i.test([n.name, n.id].join(' '));
  let last = 0, lastSecret = 0;
  const secret = e => { const n = e.composedPath()[0];
    if (!n || n.tagName !== 'INPUT' || n.type !== 'password' || Date.now() - lastSecret < 500) return;
    lastSecret = Date.now(); tell({event: 'secret', boxes: [...document.querySelectorAll('input[type=password]')].filter(x => x.getClientRects().length).length}); };
  const on = (type, f) => window.addEventListener(type, e => { if (e.isTrusted) try { f(e); } catch (x) {} }, true);
  on('focusin', secret); on('beforeinput', secret);
  on('pointerdown', e => { if (e.button === 0) report('down', e, control(e)); });
  on('click', e => { const now = performance.now(), again = now - last < 40; last = now;
    if (!again && !e.composedPath()[0].matches('select,option')) report('click', e, control(e)); });
  on('keydown', e => { const n = e.composedPath()[0];
    if (e.key === 'Enter' && writes(n) && n.tagName === 'INPUT') { last = performance.now(); report('key', e, n, {value: 'Enter'}); }
    else if (e.key === 'Escape' || /^Arrow(Left|Right)$/.test(e.key) && !writes(n)) report('key', e, n, {value: e.key}); });
  on('input', e => { const n = e.composedPath()[0];
    if (writes(n)) report('type', e, n, {value: private_(n) ? null : String(n.isContentEditable ? n.innerText : n.value).slice(0, 500)}); });
  on('change', e => { const n = e.composedPath()[0]; if (n.tagName === 'SELECT') report('choose', e, n, {value: n.value}); });
})();""".replace("%DESCRIBE%", DESCRIBE_JS).replace("%WORDS%", WORDS_JS)


class PersonGate(Gate):
    """The safety gate for a person's own presses: where the ordinary one says no, it asks."""

    def __init__(self, context, show, **more):
        super().__init__(context, mode="show", **more)
        self.show, self.background, self.reads_only = show, set(), set()

    def why_flagged(self, control):
        """Why the program itself would never have pressed this, or ""."""
        try:
            return self._why_not(control)
        except Exception:
            return "it could not be checked"

    def judge(self, request):
        d = super().judge(request)
        try:
            return self._reconsider(d, request)
        except Exception:                          # when in doubt, the gate's own answer stands
            return d

    def _reconsider(self, d, request):
        page, url = self._page_of(request), request.url
        body = request.post_data_buffer if request.method not in ("GET", "HEAD") else None
        signing = self.show.signing
        if signing and (page is None or signing.covers(page)):
            if not may_go_while_signing_in(d, request):
                return d
            if not d.allow:
                self._take_back(d, request)
                self._pending.setdefault(self._frame_of(request), {"urls": set()})["urls"].add(no_fragment(url))
            return Decision(True, "signing in", "sign-in", cause=d.cause, store=False)
        what = (request.method, urlsplit(url).netloc + urlsplit(url).path)
        if d.allow or d.category != "write":
            return d
        press = self._press_for(page)
        if d.cause != "press" or press is None:    # the page does this by itself, every so often
            self.background.add(what)
            return d
        if what in self.background:
            return d
        if body and PASSWORD.search(body[:20000]) and self.show.may_be_sign_in(page):
            self.show.begin_signing(page)
            self._take_back(d, request)
            return Decision(True, "signing in", "sign-in", cause="press", store=False)
        kind = (*what, *sorted(set(self._names(url, {k.lower(): v for k, v in request.headers.items()}, _body(body, request)))))
        answer = "read" if kind in self.reads_only else self.show.ask_to_send(d, request, press)
        if answer == "read":
            self.reads_only.add(kind)
            self._take_back(d, request)
            self._let_page_open(request, url)
            return Decision(True, "you said that it only looks something up", "read", cause="press", label=d.label)
        if answer == "yes":
            self._let_page_open(request, url)
            press.sent += 1
            return Decision(True, f"You sent this yourself. It changes something on the site ({d.reason}).", "sent",
                            cause="press", label=d.label, store=False)
        return d

    def _let_page_open(self, request, url):
        if request.is_navigation_request():
            self._pending.setdefault(self._frame_of(request), {"urls": set()})["urls"].add(no_fragment(url))

    def _take_back(self, d, request):
        """It was held a moment ago, and goes after all: off the lists."""
        address = clean_address(request.url)
        same = lambda e: e.get("address") == address and e.get("method") == request.method and e.get("reason") == d.reason  # noqa: E731
        for rows in [self.held] + [p.held for p in self._presses]:
            rows[:] = [e for e in rows if not same(e)]
        self._index = {k: e for k, e in self._index.items() if not (k[0] == "held" and same(e))}

    def _on_dialog(self, d):
        """The page's own questions are for the person here."""
        if d.type == "beforeunload":
            return quiet(d.accept)
        return self.show.page_asks(d)


def _body(raw, request):
    return Body(raw, {k.lower(): v for k, v in request.headers.items()}.get("content-type", ""))


class _Tab:
    """One tab of the person's."""

    def __init__(self, page, came_from=""):
        self.page, self.came_from = page, came_from
        self.noted, self.moved, self.moved_at = "", True, time.monotonic()
        self.chain = None                          # the last press on the page as it is loaded now
        self.asking = False                        # the page shows a question of its own: it answers nothing now
        self.state, self.good, self.looked = "", 0, 0.0


class _Signing:
    """The time during which the person signs in inside the recorded window."""

    def __init__(self, page):
        self.page, self.address, self.last = page, page_name(page.url), time.monotonic()
        self.since = time.monotonic()
        self.pages = {page}

    def covers(self, page):
        return page in self.pages


class ShowMe:
    PRESS_REST = 0.6          # a press is over when nothing was asked for this long
    LONGEST_PRESS = 15.0
    SNAPSHOT_EVERY = 120.0    # seconds between two versions of the copy in the save folder
    MOST_SECOND_LOOKS = 30

    def __init__(self, store, start="", session=None, headless=False, say=print, quick=False, gate_options=None, **more):
        """quick: skip the second look at the pages at the end. gate_options: more for the Gate (ledger=...).
        more: settings for the browser context (ignore_https_errors=True ...)."""
        self.store, self.headless, self.quick, self.more = store, headless, quick, more
        self.gate_options, self.first_environment = gate_options or {}, None
        self.pages_missing = incomplete_pages(store)
        first = next((p["address"] for p in store.pages() if p["address"].startswith("http")), "")
        self.start = start or (self.pages_missing or [{"address": first}])[0]["address"]
        if not self.start:
            raise ValueError("There is no address to open yet.")
        self.session = session or Session(store, start or first or self.start, say=self.tell, headless=headless, **more)
        self.say, self.session.say = say, self.tell
        self.session.give_up = self._stop_waiting
        self.tabs, self.now, self.signing, self.question, self.dialogs = {}, None, None, None, []
        self.note, self.flagged, self.answers, self.numbers = "", [], {}, 0
        self.misses = {}                           # page -> what the recording before this one could not save
        for x in store.losses() + [r for r in store.refused() if r["detail"] == "counted"]:
            self.misses.setdefault(x["page"], []).append({"method": x["method"], "what": x["address"], "why": x["reason"],
                                                          "time": x["time"] if "resource_type" in x else 0})
        self.sign_in_pages, self.visited, self.tab_storage, self.restless = set(), [], {}, {}
        self.browser = self.context = self.rec = self.panel = self.pw = None
        self.done = self.finished = self.busy = False
        self.saved_at, self.last_press, self._counted, self._saved_rows = time.monotonic(), time.monotonic(), 0, []

    # ------------------------------------------------------------------ opening
    def open(self, playwright):
        """Open the windows. False (after saying why) when there is no screen or nobody signed in."""
        self.pw = playwright
        try:
            self.browser = launch_browser(playwright) if self.headless else open_window(playwright)
        except NoScreen as e:
            self.say(str(e))
            return False
        self.panel = Panel(self.browser, self.headless)
        self.tell("Looking whether the site wants you to sign in.")
        signed = self.session.ensure(self.browser, playwright)
        if self.done or self.panel.closed:
            return False
        self.context = self.session.new_context(self.browser, **self._window())
        self.context.expose_binding("__cerebroShow", self._told)
        self.context.add_init_script(WATCH_JS)
        self.gate = PersonGate(self.context, self, **self.gate_options)
        self.context.on("page", self._new_tab)
        self.rec = Recorder(self.context, self.store, self.gate, verify=not self.more.get("ignore_https_errors"))
        page = self.context.new_page()
        self._new_tab(page)
        self.panel.beside(page)
        self.tell({"in": "You are signed in. ", "out": self.session.why + " You can still use what is open to everyone. "}.get(signed, "")
                  + "Use the site as you always do. Everything you open and press in the big window is saved.")
        quiet(page.bring_to_front)
        self.go(self.start, page)
        return True

    def _window(self):
        """A new copy gets the window as it is. A copy that exists already is carried on with the same page
        size, language and so on, because sites send other pictures for another size."""
        env = self.store.environment()
        if not env.get("viewport"):
            return {"no_viewport": True} if not self.headless else {}
        from .replay_core import context_options
        keep = ("viewport", "device_scale_factor", "locale", "timezone_id", "color_scheme", "reduced_motion", "has_touch")
        self.first_environment = env
        return {k: v for k, v in context_options(self.store).items() if k in keep}

    def go(self, address, page=None):
        """Open an address in the person's window."""
        page = page or next((p for p in reversed(list(self.tabs)) if not p.is_closed()), None) or self.context.new_page()
        self._finish_press()
        self.gate.leave(page)
        try:
            page.goto(address, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            why = str(e).split("\n")[0]
            if "ERR_ABORTED" not in why and "interrupted" not in why:
                self.tell("This page did not open. Look whether the address is right and the site is there.")
        return page

    def _new_tab(self, page):
        if page in self.tabs:
            return
        opener = self.now
        self.tabs[page] = _Tab(page, opener.page_address if opener else "")
        if self.signing:
            self.signing.pages.add(page)
        page.on("framenavigated", self._navigated)
        page.on("domcontentloaded", lambda p: self._fresh(page))
        page.once("close", lambda *_: self._closed(page))
        try:                                       # to learn when the person has answered a question of the page
            cdp = self.context.new_cdp_session(page)
            cdp.on("Page.javascriptDialogClosed", lambda e: self._dialog_closed(page))
            cdp.send("Page.enable")
        except Exception:
            pass
        if opener:
            opener.opens.append(page)

    def _navigated(self, frame):
        tab = self.tabs.get(frame.page)
        if tab and frame == frame.page.main_frame:
            tab.moved, tab.moved_at = True, time.monotonic()

    def _fresh(self, page):
        tab = self.tabs.get(page)
        if tab:
            tab.chain = None

    def _closed(self, page):
        self.tabs.pop(page, None)

    # ------------------------------------------------------------------ what the person does
    def _told(self, source, m):
        """The page reports a press, a key or a letter. What it says is only taken as a description."""
        try:
            page, frame = source["page"], source["frame"]
            event = m.get("event")
            if event == "secret":
                if m.get("boxes") == 1 and self.may_be_sign_in(page):
                    self.begin_signing(page)
                return
            if self.signing and self.signing.covers(page) or self.finished or self.done:
                return
            now, time_ = self.now, time.monotonic()
            if event == "click" and now and now.page is page and now.event == "press" and not now.clicked and time_ - now.started < 10:
                now.clicked, now.last = True, time_
                return
            if event == "type" and now and now.event == "type" and now.page is page and now.control["find"] == m.get("find"):
                now.control["value"], now.last = m.get("value"), time_
                return
            self._begin_press(page, frame, "press" if event in ("down", "click") else event, m, event != "down")
        except Exception:                          # the page said something odd, or has gone
            pass

    def _begin_press(self, page, frame, event, m, sure):
        if self.now:
            self._finish_press(m.get("words") if self.now.page is page and self.now.frame is frame else None)
        tab = self.tabs.get(page)
        label = next((str(m[k]) for k in ("name", "aria", "label", "title", "value", "hint") if m.get(k)), "")[:80]
        if event in ("type", "key"):
            label = next((str(m[k]) for k in ("aria", "label", "title") if m.get(k)), "")[:80] or m.get("kind") or "box"
        if m.get("kind") == "password":
            return
        control = {"event": event, "find": str(m.get("find") or ""), "nth": int(m.get("nth") or 0), "name": str(m.get("name") or "")[:200],
                   "kind": m.get("kind") or "", "frame": "" if frame == page.main_frame else frame.url,
                   "after": tab.chain if tab else None}
        if event != "press":
            control["value"] = m.get("value")
        number = self.rec.note_press(page, control, label)
        p = self.now = _Pressed(number, page, frame, event, control, label, str(m.get("words") or ""), sure)
        p.on_control = bool(m.get("control"))
        p.gate, p.visit = self.rec.held, self.rec.visits.get(page)
        self.last_press = time.monotonic()
        if event in ("press", "choose"):
            p.flagged = self.gate.why_flagged(m)
            if p.flagged and sure:
                self.draw()

    def _finish_press(self, words=None):
        """Write down what a press did. words: the frame's text now, if it is known already."""
        p, self.now = self.now, None
        if p is None:
            return
        tab = self.tabs.get(p.page)
        changed, closed = {}, p.page.is_closed()
        address = "" if closed else p.page.url
        if address and page_name(address) != page_name(p.page_address):
            changed["address"] = page_name(address)
        loaded = not closed and self.rec.visits.get(p.page) != p.visit
        if loaded:
            changed["loaded"] = True
        if p.opens:
            changed["opens"] = [page_name(quiet(lambda x=x: x.url) or "") for x in p.opens]
        if words is None and not closed and not (tab and tab.asking) and not loaded:
            words = ask_page(p.frame, WORDS_JS) if not p.frame.is_detached() else None
        if words is not None and not loaded:
            if p.first_look:                       # a line that has changed again by itself says nothing about the press
                self._restless(p.page_address).update(_shape(x) for x in set(_lines(p.first_look[1])) - set(_lines(words)))
            for name, a, b in (("shows", p.words, words), ("hides", words, p.words)):
                had = set(_lines(a))
                new = [x for x in dict.fromkeys(_lines(b)) if x not in had and _shape(x) not in self._restless(p.page_address)]
                if new:
                    changed[name] = [self.store.redact(x[:LONGEST_LINE]) for x in new[:MOST_LINES]]
        held = [e for e in (p.gate.held if p.gate else []) if e["category"] == "write"]
        reasons = list(dict.fromkeys(([p.sent] if p.sent else []) + [e["reason"] for e in held if (
            e["method"], _path(e["address"])) not in self.gate.background]))
        if reasons:
            changed["needs_site"] = reasons
            if p.event != "press" or p.control["kind"] not in ("button", "link", "a"):
                p.control.pop("value", None)
        if p.flagged:
            changed["flagged"] = p.flagged
        self.rec.press_done(p.number, changed, NEEDS_SITE if reasons else "done")
        asked = self.store.one("SELECT count(*) FROM exchanges WHERE press=?", (p.number,))
        if not reasons and not changed.keys() - {"flagged"} and not asked and not (p.sure or p.clicked) or (
                not p.on_control and not changed and not asked):
            self.store.run("DELETE FROM presses WHERE id=?", (p.number,))     # only a stray click, or a drag
            return
        self.store.run("UPDATE presses SET control=? WHERE id=?", (_plain(self.store, p.control), p.number))
        if tab and not loaded:
            tab.chain = p.number
        if reasons or p.flagged:
            why = "Sent, because you said so." if p.sent else "Not sent to the site." if reasons else \
                f"Saved. The program would not have pressed it by itself: {p.flagged}."
            self.flagged.insert(0, {"label": p.label or "(no words on it)", "why": why + (
                " On the copy it will say that it needs the live site." if reasons else "")})
            del self.flagged[12:]

    def _restless(self, address):
        """Lines of a page that change without anybody pressing anything: a clock, an advertisement."""
        return self.restless.setdefault(page_name(address), set())

    def _calm_presses(self):
        """At the end: what turned out later to change by itself is no result of the earlier presses either."""
        for r in self.store.presses():
            shapes = self.restless.get(r["page"])
            if shapes and isinstance(r["changed"], dict):
                new = {**r["changed"], **{k: [x for x in r["changed"][k] if _shape(x) not in shapes] for k in ("shows", "hides") if k in r["changed"]}}
                new = {k: v for k, v in new.items() if v or k not in ("shows", "hides")}
                if new != r["changed"]:
                    self.store.update_press(r["id"], new)

    # ------------------------------------------------------------------ questions
    def ask_to_send(self, d, request, press):
        """Something the person's press would change. Returns "yes", "no" or "read" (it only looks something up)."""
        known = self.answers.get(id(press))
        if known:
            return known[1]
        unproven = d.reason.startswith(("nothing shows", "it is a shortened", "it may change", "its name says it may"))
        label = (self.now.label if self.now else "") or press.label
        choices = [("no", "Don't send it"), ("yes", "Send it: I want to change this")]
        if unproven:
            choices.insert(0, ("read", "It only looks something up: send it, and save the answer"))
        answer = self._ask("This may change something on the site" if unproven else "This would change something on the site",
                           (f"You pressed \"{label}\". " if label else "") + f"What the site wants to send: {d.reason}.",
                           f"{request.method} {clean_address(request.url)}", choices, ANSWER_WITHIN) or "no"
        self.answers[id(press)] = (press, answer)  # the press is kept too, so that its id is not used again
        if answer == "yes" and self.now:
            self.now.sent = d.reason
        return answer

    def page_asks(self, d):
        """The page shows a question of its own ("Are you sure?"). The person answers it, in the browser's
        own box, or in the panel when there is no window."""
        page = quiet(lambda: d.page)
        tab = self.tabs.get(page)
        if tab is None:
            return quiet(d.dismiss)
        tab.asking = True
        if not self.headless:
            return None                            # the browser shows it; _dialog_closed() hears of the answer
        choices = [("yes", "OK")] if d.type == "alert" else [("yes", "OK"), ("no", "Cancel")]
        answer = self._ask("The page asks you something", d.message[:500], "", choices, 600)
        tab.asking = False
        return quiet(d.accept) if answer == "yes" else quiet(d.dismiss)

    def _dialog_closed(self, page):
        if page in self.tabs:
            self.tabs[page].asking = False
        if self.now:
            self.now.last = time.monotonic()

    def _ask(self, title, text, detail, choices, seconds):
        """Put a question in the panel and wait; the browser goes on working meanwhile. None: no answer."""
        while self.question and not self.panel.closed:         # one at a time
            self.rec._pause(0.1)
        self.numbers += 1
        q = self.question = {"id": self.numbers, "title": title, "text": self.store.redact(text), "detail": self.store.redact(detail),
                             "choices": choices}
        end, answer = time.monotonic() + seconds, None
        self.draw()
        self.panel.call()
        while time.monotonic() < end and not self.panel.closed and not self.done:
            got = next((c for c in self.panel.clicks if c[0] == "answer" and c[1].startswith(f"{q['id']}:")), None)
            if got:
                self.panel.clicks.remove(got)
                answer = got[1].split(":", 1)[1]
                break
            if any(c[0] == "done" for c in self.panel.clicks):
                break
            self.rec._pause(0.1)
        self.question = None
        if self.now:
            self.now.last = time.monotonic()
        self.draw()
        return answer

    # ------------------------------------------------------------------ signing in inside the window
    def may_be_sign_in(self, page):
        """A password is asked for: is it to sign in? Not when the page shows that somebody is in already
        (changing a password, or "type your password to delete your account")."""
        if page is None:
            return False
        got = ask_page(page, LOOK_JS) or {}
        return not got.get("logout")

    def begin_signing(self, page):
        if self.signing:
            self.signing.last = time.monotonic()
            return
        self._finish_press()
        self.signing = _Signing(page)
        self.sign_in_pages.add(page_name(page.url))
        self.tell("The site asks you to sign in. Go ahead: nothing is saved until you are in.")

    def _signing_over(self, page, well):
        s, self.signing = self.signing, None
        if well:
            self.session.save(self.context, page)
            self.tell("You are signed in. The page is loaded once more, so that it is saved too.")
            self.tabs[page].moved = True
            self.gate.leave(page)
            quiet(page.reload, wait_until="domcontentloaded", timeout=60000)
        else:
            self.tell("Everything you open and press is saved again.")
        return s

    def _watch_signing(self):
        s = self.signing
        page = next((p for p in [s.page] + list(s.pages) if not p.is_closed()), None)
        tab = self.tabs.get(page)
        if tab is None:
            self.signing = None
            return
        if tab.asking or time.monotonic() - tab.looked < 0.4:
            return
        tab.looked = time.monotonic()
        st = sign_in_state(page, self.session.hosts)
        here = page_name(page.url)
        if st == "form" and SIGN_IN_ADDRESS.search(urlsplit(here).path):
            self.sign_in_pages.add(here)
        tab.good = tab.good + 1 if st in ("in", "clear") else 0
        if tab.good >= 2 and not self.rec.busy.get(page):
            return self._signing_over(page, True)
        elsewhere = here != s.address and not SIGN_IN_ADDRESS.search(urlsplit(here).path)
        if st == "form" and (elsewhere and time.monotonic() - tab.moved_at > 2 or time.monotonic() - s.last > 60):
            self._signing_over(page, False)        # a page that has a sign-in box in a corner: they went on without it

    def _sign_in_apart(self):
        """The person asks for the separate sign-in window (some sites accept nothing else)."""
        page = next((p for p in reversed(list(self.tabs)) if not p.is_closed()), None)
        self.signing = None
        if self.session.sign_in_again(self.context, self.pw) and page:
            tab = self.tabs.get(page)
            tab.moved = True
            here = page.url
            self.go(self.start if SIGN_IN_ADDRESS.search(urlsplit(here).path) or not here.startswith("http") else here, page)
        elif self.session.why:
            self.tell(self.session.why)

    # ------------------------------------------------------------------ keeping up
    def tick(self):
        """One look at everything: presses that are over, pages that have settled, the panel's buttons."""
        if self.finished:
            return
        for tab in list(self.tabs.values()):
            if tab.page.is_closed():
                self.tabs.pop(tab.page, None)
        p, now = self.now, time.monotonic()
        if p and not self.question and not (self.tabs.get(p.page) and self.tabs[p.page].asking):
            quiet_for = now - max(p.last, self.rec.last_busy.get(p.page, 0))
            if p.page.is_closed() or (quiet_for > self.PRESS_REST and not self.rec.busy.get(p.page)
                                      and (p.sure or p.clicked or quiet_for > 1.5)) or now - p.last > self.LONGEST_PRESS:
                if p.first_look is None and not p.page.is_closed() and self.rec.visits.get(p.page) == p.visit:
                    p.first_look = (now, ask_page(p.frame, WORDS_JS) or "")
                elif p.first_look is None or now - p.first_look[0] > 0.35:
                    self._finish_press()
        if self.signing:
            self._watch_signing()
        else:
            for tab in list(self.tabs.values()):
                self._look_at(tab)
                if self.signing:
                    break
        self._obey()
        if now - self.saved_at > self.SNAPSHOT_EVERY and now - self.last_press > 4 and not self.now and not self.signing \
                and not any(self.rec.busy.values()):
            self.saved_at = now
            if self.store.one("SELECT max(id) FROM exchanges") != getattr(self, "saved_up_to", None):
                self.saved_up_to = self.store.one("SELECT max(id) FROM exchanges")
                quiet(self.store.checkpoint)
        self.draw()

    def _look_at(self, tab):
        """A page the person has opened: note it when it has come to rest."""
        page = tab.page
        address = page.url
        if tab.asking or not tab.moved or not address.startswith("http"):
            return
        waited = time.monotonic() - max(tab.moved_at, self.rec.last_busy.get(page, 0))
        if (self.rec.busy.get(page) or waited < 0.7) and time.monotonic() - tab.moved_at < 20:
            return
        state = sign_in_state(page, self.session.hosts)
        if state == "form" and (SIGN_IN_ADDRESS.search(urlsplit(address).path) or tab.state == "wall"):
            return self.begin_signing(page)
        if not tab.moved or page.url != address:
            return
        tab.moved = False
        name, title = page_name(address), ask_page(page, "() => document.title") or ""
        answered = self.store.rows("SELECT status FROM exchanges WHERE resource_type='document' AND page=? "
                                   "ORDER BY id DESC LIMIT 1", (self.store.redact(name),))
        status = answered[0]["status"] if answered else 200
        note = f"the site answered with an error ({status})" if status >= 400 or status == 0 else ""
        self.rec.on_page(address, self.store.redact(title), "person", tab.noted or tab.came_from, note)
        tab.noted = name
        if name not in self.visited and not note:
            self.visited.append(name)
        for frame in page.frames:                  # kept now: a tab takes this with it when it is closed
            got = ask_page(frame, SESSION_JS, seconds=2) if frame.url.startswith("http") else None
            if got and got[1]:
                self.tab_storage[got[0]] = got[1]
        self._found_again(name)

    def _found_again(self, page=None):
        """Losses of the first recording that are saved now."""
        for x in self.store.losses():
            if self._is_saved(x["method"], x["address"], x["time"]):
                self.store.found_again(x["address"], x["method"])

    def _is_saved(self, method, address, since=0):
        return bool(self.store.one(
            "SELECT 1 FROM exchanges WHERE key=? AND body_state IN ('complete','refetched','stream','none') AND status BETWEEN 200 AND 399 "
            "AND time>=?", (canon.canonical_key(method, address), since or 0)))

    def _obey(self):
        """The panel's buttons."""
        while self.panel.clicks:
            what, value = self.panel.clicks.pop(0)
            if what == "done":
                self.done = True
            elif what == "open":
                self.go(value)
            elif what == "signin":
                self._sign_in_apart()
        if self.panel.closed or not any(not p.is_closed() for p in self.tabs):
            self.done = True

    def _stop_waiting(self):
        """While a sign-in window is open: does the person want to stop?"""
        if self.panel is None:
            return False
        self.draw()
        if self.panel.closed or any(c[0] == "done" for c in self.panel.clicks):
            self.done = True
        return self.done

    def idle(self, seconds):
        """Keep up for a while."""
        end = time.monotonic() + seconds
        while time.monotonic() < end and not self.done:
            self.panel.wait(150)
            self.tick()

    def rest(self, seconds=20):
        """Keep up until the last press is written down and every open page is noted (tests)."""
        end = time.monotonic() + seconds
        while time.monotonic() < end and not self.done:
            self.idle(0.3)
            if not self.now and not self.signing and not self.question and not any(
                    t.moved and p.url.startswith("http") for p, t in list(self.tabs.items()) if not p.is_closed()):
                return True
        return False

    def run(self):
        """Until the person is done."""
        while not self.done:
            try:
                self.panel.wait(200)
                self.tick()
            except KeyboardInterrupt:
                self.done = True
            except Exception:
                if self.browser is None or not self.browser.is_connected():
                    self.done = True               # the whole browser was closed
                elif not any(not p.is_closed() for p in list(self.tabs)):
                    self.done = True

    # ------------------------------------------------------------------ the panel
    def tell(self, text):
        self.note = text
        if self.panel is None or self.panel.closed:
            self.say(text)
        else:
            self.draw()

    def draw(self):
        if self.panel is None or self.panel.closed:
            return
        self.panel.draw(self.state())

    def state(self):
        """What the panel shows now, as plain data."""
        now = time.monotonic()
        if now - self._counted > 1.5 or not self._saved_rows:
            self._counted, n = now, self.store.counts()
            media = self.store.one("SELECT count(DISTINCT body) FROM exchanges WHERE body IS NOT NULL AND (resource_type='media' "
                                   "OR headers LIKE '%\"video/%' OR headers LIKE '%\"audio/%')")
            self._saved_rows = [["Pages", str(n["pages"])], ["Presses", str(n["presses"])], ["Files", str(n["bodies"])],
                                ["Videos and sounds", str(media)], ["Size", f"{n['bytes'] / 1e6:.1f} MB"]]
            for g in self.pages_missing:
                g["saved"] = g.get("saved") or g["address"] in self.visited and not [
                    x for x in self.store.losses() if x["page"] == g["address"]]
        page = next((p for p in reversed(list(self.tabs)) if not p.is_closed()), None)
        here = None
        if page is not None and page.url.startswith("http"):
            tab, name = self.tabs[page], page_name(page.url)
            state = ("You are signing in. Nothing here is saved." if self.signing else
                     "Saving" if self.now or tab.moved or self.rec.busy.get(page) else "Saved")
            here = {"name": self.store.redact(name), "state": state, "missed": self._missed(name), "signin": bool(self.signing)}
        return {"title": "Finishing" if self.busy else "Show me", "site": urlsplit(self.start).hostname or "", "note": self.note,
                "question": self.question, "saved": self._saved_rows, "here": here, "flagged": self.flagged[:6],
                "gaps": [{"name": g.get("title") or g["address"], "address": g["address"], "why": g["why"], "saved": bool(g.get("saved"))}
                         for g in self.pages_missing[:200]], "done": "Finishing. Please wait" if self.busy else "Done", "busy": self.busy}

    def _missed(self, name):
        """What an earlier, automatic recording could not save on this page, and whether it is saved by now."""
        out = []
        for m in self.misses.get(name, [])[:30]:
            m["saved"] = m.get("saved") or self._is_saved(m["method"], m["what"], m["time"])
            out.append({"what": m["what"], "why": "Saved now." if m["saved"] else m["why"], "saved": bool(m["saved"])})
        return out

    # ------------------------------------------------------------------ the end
    def finish(self):
        """Save everything and close the windows. Returns the counts, with "left" (what still holds a sign-in value)."""
        if self.finished or self.rec is None:
            self.finished = True
            quiet(lambda: self.browser.close())
            return self.store.counts() | {"left": []}
        self.busy, self.question = True, None
        quiet(self._finish_press)
        for tab in list(self.tabs.values()):
            if not self.signing:
                tab.moved_at -= 30                 # note it now, settled or not
                quiet(self._look_at, tab)
        was_signing, self.signing = self.signing, None
        self.tell("Saving the last things. This window closes by itself.")
        alive = self.browser.is_connected()
        if alive and not self.quick and not was_signing:
            self._second_look()
        self._forget_sign_in()
        self._calm_presses()
        self._found_again()
        if alive:
            quiet(self.session.save, self.context)
        if self.tab_storage:
            kept = self.store.storage()
            kept["sessionStorage"] = {**self.tab_storage, **(kept.get("sessionStorage") or {})}
            self.store.set_storage(kept)
        for page in list(self.context.pages) if alive else ():
            quiet(self.gate.leave, page)
        left = quiet(self.rec.close)
        if left is None:                           # the browser has gone: what was recorded is still all there
            self.rec.closed = True
            left = self.store.checkpoint(final=True)
        if self.first_environment:
            self.store.set_environment(self.first_environment)
            left = self.store.checkpoint(final=True)
        self.finished = True
        quiet(self.context.close)
        self.panel.close()
        quiet(self.browser.close)
        return self.store.counts() | {"left": left}

    def _second_look(self):
        """Pages that ask for data are opened twice more, to learn which parts of their questions change by
        themselves (a time, a random number). Without that the copy would not recognise them."""
        asks = [a for a in self.visited if self.store.one(
            "SELECT 1 FROM exchanges WHERE page=? AND resource_type NOT IN ('document','image','font','stylesheet','media') "
            "AND (address LIKE '%?%' OR request_body IS NOT NULL)", (self.store.redact(a),))]
        for i, address in enumerate(asks[:self.MOST_SECOND_LOOKS]):
            if self.panel.closed or not self.browser.is_connected():
                break
            self.tell(f"Taking a second look at {i + 1} of {min(len(asks), self.MOST_SECOND_LOOKS)} pages. The windows close by themselves.")
            quiet(self.rec.learn_volatile, address, timeout_ms=20000)

    def _forget_sign_in(self):
        """The sign-in page is no page of the copy, and what was needed to sign in is not on its lists."""
        for address in self.sign_in_pages - set(self.visited):
            a = self.store.redact(address)
            self.store.run("DELETE FROM exchanges WHERE page=?", (a,))
            self.store.run("DELETE FROM pages WHERE address=? OR document=?", (a, a))
            self.store.run("DELETE FROM presses WHERE page=?", (a,))
            self.store.run("DELETE FROM refused WHERE page=?", (a,))
        self.store.run("DELETE FROM refused WHERE reason=? AND key IN (SELECT key FROM exchanges)", (SIGNING_IN,))


class _Pressed:
    """A press that is not over yet."""

    def __init__(self, number, page, frame, event, control, label, words, sure):
        self.number, self.page, self.frame, self.event = number, page, frame, event
        self.control, self.label, self.words, self.sure = control, label, words, sure
        self.page_address, self.started = page.url, time.monotonic()
        self.last, self.clicked, self.opens = self.started, False, []
        self.visit, self.flagged, self.sent, self.gate, self.on_control = None, "", "", None, True
        self.first_look = None


def _lines(text):
    return [" ".join(x.split()) for x in (text or "").split("\n") if x.strip()]


def _shape(line):
    """A line without its numbers: 'Offer number 7' and 'Offer number 8' are the same line, changing."""
    return re.sub(r"\d+", "#", line)


def _path(address):
    u = urlsplit(address)
    return u.netloc + u.path


def _plain(store, control):
    return store.redact(json.dumps(control))


def incomplete_pages(store):
    """Pages of this copy with something missing, the worst first: [{"address", "title", "why"}]. From the
    prover's last run when there was one, and from the recorder's own list."""
    titles = {p["address"]: p["title"] for p in store.pages()}
    found = {}
    for x in store.losses():
        a = x["page"] or (x["address"] if x["resource_type"] == "document" else "")
        if a:
            found.setdefault(a, []).append(x["reason"])
    for p in store.pages():
        if p["note"]:
            found.setdefault(p["address"], []).append(p["note"])
    out = []
    for a, why in found.items():
        kinds = list(dict.fromkeys(why))
        out.append({"address": a, "title": titles.get(a) or "", "count": len(why),
                    "why": kinds[0] + (f" (and {len(why) - 1} more)" if len(why) > 1 else "")})
    return sorted(out, key=lambda g: -g["count"])


def _show(args):
    from pathlib import Path
    from playwright.sync_api import sync_playwright
    known = (Path(args.out) / "_capture").is_dir()
    if not args.address and not known:
        print(f"There is no copy in {args.out} yet. Give the site's address too: show https://... --out {args.out}")
        return 2
    address = args.address
    if address and not re.match(r"https?://", address):
        address = "https://" + address
    more = {"ignore_https_errors": True} if args.any_certificate else {}
    with Store(args.out) as store, sync_playwright() as pw:
        first = address or next((p["address"] for p in store.pages()), "")
        session = Session.from_args(store, first, args, **more)
        show = ShowMe(store, address, session, quick=args.quick, **more)
        try:
            if not show.open(pw):
                return 1
            show.run()
        finally:
            n = show.finish()
        print(f"Saved into {store.save}: {n['pages']} pages, {n['presses']} presses, {n['bodies']} files, {n['bytes'] / 1e6:.1f} MB.")
        gaps = incomplete_pages(store)
        for g in gaps[:20]:
            print(f"  Something is missing on {g['address']}: {g['why']}")
        if gaps:
            print(f"To fill the gaps: show --out {args.out}")
        for where, what in n["left"]:
            print(f"  Warning: {where} still holds a sign-in value ({what}). Do not share this copy.")
    return 0


def register_cli(subparsers):
    p = subparsers.add_parser("show", help="use the site yourself in a window, and everything you see is saved")
    p.add_argument("address", metavar="URL", nargs="?", help="where to begin; leave it out to fill the gaps of a copy")
    p.add_argument("--out", metavar="DIR", required=True, help="the folder of the copy")
    p.add_argument("--quick", action="store_true", help="skip the second look at the pages at the end")
    p.add_argument("--any-certificate", action="store_true", help="accept a home-made certificate")
    add_sign_in_options(p)
    p.set_defaults(run=_show)
