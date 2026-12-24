"""Signing in, for every command that records a site.

    s = Session(store, start, user="", password="", login_url="")
    s.ensure(browser, playwright)        before recording: "in" (signed in), "open" (the site asked for no
                                         sign-in) or "out" (it did not work; s.why says why in plain words)
    context = s.new_context(browser, **more)      a browser context to record in, signed in already
    s.check(page, wanted="")             after opening a page: "in", "out" (the site has signed us out) or
                                         "wall" (only this page asks for a sign-in: it is not for this account)
    s.sign_in_again(context, playwright) -> True when it worked. The context is signed in again; load the page anew
    s.save(context)                      at the end: keep the login as it is now (sites renew it while they are used)

    Session.from_args(store, url, args), add_sign_in_options(parser)      the command line options
    sign_in_state(page, hosts)           what a page shows: "form", "busy" (a code, a CAPTCHA, another site's
                                         sign-in), "out" with a log-off button in sight: "in", else "clear"
    forget(folder) -> bool               remove the saved login and the private database of one copy
    may_go_while_signing_in(decision, request)   what still may not be sent while somebody signs in
    open_window(playwright)              a browser with a visible window; raises NoScreen where there is no screen

How it works. Signing in happens in a browser context of its own, which no recorder listens to, so nothing
of it can get into the copy. With a user name and password the program fills in the form itself, once: a
wrong password is not tried again, because sites lock accounts. For everything else (two steps, "sign in
with ...", CAPTCHAs) a visible window opens and the person does it; it is noticed by itself when they are in.
The login is then handed over to the context that is recorded.

What is kept: cookies and browser storage, in the private folder on this computer (login.json, readable
only for this user). Never in the save folder. The password is never written anywhere, only held in memory
to sign in again when the site signs the run out. Every sign-in value is told to the store, which keeps it
out of the copy.
"""
import asyncio
import getpass
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

from .gate import Gate
from .privacy import names_a_secret, secrets_in_text
from .recorder import recording_options
from .store import FOLDER, Store, page_name, private_dir
from .wire import host_rules, launch_browser, quiet

SIGN_IN_ADDRESS = re.compile(
    r"(^|/)(login|log-in|log_in|signin|sign-in|sign_in|logon|auth|authenticate|authorize|oauth2?|sso|saml2?|"
    r"wp-login\.php|2fa|mfa|otp|verify|verification|two-factor|2-step|challenge|identifier|"
    r"session/new|sessions/new)(/|$|\?|\.)", re.I)

LOOK_JS = r"""() => {
  const vis = e => { const r = e.getBoundingClientRect(); if (r.width < 3 || r.height < 3) return false;
    const s = getComputedStyle(e); return s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity !== 0; };
  const all = (css, root = document) => [...root.querySelectorAll(css),
    ...[...root.querySelectorAll('*')].filter(e => e.shadowRoot).flatMap(e => all(css, e.shadowRoot))];
  const words = e => [e.name, e.id, e.placeholder, e.getAttribute('aria-label'), e.autocomplete].join(' ');
  const inputs = all('input').filter(vis);
  const code = inputs.some(i => /one-time-code/i.test(i.autocomplete || '') ||
    /(^|[-_\s])(otp|2fa|mfa|totp|verification|verify|security[-_\s]?code|auth[-_\s]?code|passcode|one[-_\s]?time)([-_\s]|$)/i.test(words(i)));
  const user = inputs.some(i => /^(email|text|tel)$/i.test(i.type || 'text') &&
    /user|email|login|account|phone|identifier/i.test(words(i) + ' ' + i.type) && !/search/i.test(words(i)));
  const captcha = all('iframe').some(f => vis(f) &&
    /recaptcha\/api2\/anchor|hcaptcha|challenges\.cloudflare|arkoselabs|funcaptcha/i.test(f.src || '') &&
    !/size=invisible/i.test(f.src || '') && !f.closest('.grecaptcha-badge'));
  const OUT = /^\s*(log\s?out|sign\s?out|logout|signout|log\s?off|sign\s?off)\s*$/i;
  const logout = all('a[href], button, [role=button], [role=menuitem]').some(e =>
    /log-?out|sign-?out|log_out|sign_out|logoff|action=logout/i.test(e.getAttribute('href') || '') ||
    OUT.test((e.textContent || '').slice(0, 40)));
  return {pw: inputs.some(i => i.type === 'password'), code, user, captcha, logout, ready: document.readyState !== 'loading'};
}"""
SESSION_JS = "() => [location.origin, {...sessionStorage}]"
# In a tab where a site is opened for the first time since the last sign-in: what that sign-in left in it.
FILL_JS = """(() => { try { const have = %s[location.origin], mark = '__cb_filled_%s';
  if (!have || sessionStorage.getItem(mark)) return; for (const k in have) sessionStorage.setItem(k, have[k]);
  sessionStorage.setItem(mark, '1'); } catch (e) {} })();"""

USER_BOX = ("input[type=email], input[autocomplete=username], input[autocomplete=email], input[name*=user i], "
            "input[name*=email i], input[name*=login i], input[name=log], input[id*=user i], input[id*=email i], input[id*=login i]")
NOT_SEARCH = (":not([type=search]):not([type=hidden]):not([type=password]):not([type=submit]):not([type=checkbox])"
              ":not([name*=search i]):not([id*=search i]):not([placeholder*=search i]):not([aria-label*=search i])")


def may_go_while_signing_in(decision, request):
    """While somebody signs in, everything goes that signing in may need. Still not sent: reports about what was
    looked at, and changes that a page of the site makes by itself. decision: what the gate said."""
    if decision.allow or quiet(request.is_navigation_request) or SIGN_IN_ADDRESS.search(urlsplit(request.url).path):
        return True
    here = quiet(lambda: request.frame.url) or ""
    return not (decision.category in ("progress", "leaving", "error") or decision.category == "write"
                and decision.cause == "page" and not SIGN_IN_ADDRESS.search(urlsplit(here).path))


class NoScreen(Exception):
    """A window has to be shown, and this computer has no screen."""


def open_window(playwright, **more):
    """A browser with a visible window, for the person."""
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise NoScreen("This needs a window on a screen, and there is no screen here. Run it on a computer with a desktop.")
    return launch_browser(playwright, headless=False, **more)


def ask_page(page, js, arg=None, seconds=4):
    """Ask a page or frame something, but never wait long for it: a page that shows a question or is busy
    would hold up everything. None when it does not answer."""
    try:
        return page._sync(asyncio.wait_for(page._impl_obj.evaluate(js, arg), seconds))
    except Exception:
        return None


def site_of(host):
    """'learn.school.co.uk' -> 'school.co.uk': the part that belongs to one owner."""
    host = (host or "").lower().rstrip(".")
    if re.fullmatch(r"[\d.]+|\[?[0-9a-f:]+\]?", host):
        return host
    p = host.split(".")
    n = 3 if len(p) > 2 and len(p[-1]) == 2 and p[-2] in ("co", "com", "ac", "edu", "gov", "org", "net", "sch", "gob", "ne", "or") else 2
    return ".".join(p[-n:])


def sign_in_state(page, hosts):
    """What the page shows: "form" (it asks for a password, or for a name on a sign-in page), "busy" (a code, a
    CAPTCHA, another site's sign-in, a page on its way), "in" (there is a log-off button) or "clear"."""
    f = {}
    for i, frame in enumerate([page.main_frame] + [x for x in page.frames if x is not page.main_frame][:8]):
        got = ask_page(frame, LOOK_JS)
        if got is None:
            if i == 0:
                return "busy"
            continue
        for k, v in got.items():
            f[k] = f.get(k) or bool(v) if i == 0 or k not in ("logout", "ready") else f.get(k)
    u = urlsplit(page.url)
    if not f.get("ready") or u.scheme not in ("http", "https"):
        return "busy"
    if f["pw"]:
        return "form"
    door = bool(SIGN_IN_ADDRESS.search(u.path))
    if f["code"] or f["captcha"] and (f["user"] or door):
        return "busy"
    if site_of(u.hostname) not in {site_of(h) for h in hosts}:
        return "busy"
    if f["logout"]:
        return "in"
    if door:
        return "form" if f["user"] else "busy"
    return "clear"


class Session:
    PERSON_HAS = 900      # seconds the person has to sign in, when nobody can press "carry on"
    MOST_TRIES = 3        # times the program itself fills in the form in one run

    def __init__(self, store, start, user="", password="", login_url="", say=print, person=None, headless=False, **more):
        """say(text)       how to tell the person something
        person(page)    tests: called once with the sign-in page, in place of a person
        headless        tests: the "visible" window stays invisible
        more            settings for every browser context (ignore_https_errors=True ...)"""
        self.store, self.start, self.login_url = store, start, login_url or ""
        self.user, self._password = user or "", password or ""
        self.say, self.person, self.headless, self.more = say, person, headless, more
        self.why, self.tries, self.refused, self.fills = "", 0, False, 0
        self.give_up = None                        # asked now and then while the person signs in: stop waiting?
        self.file = Path(store.private) / "login.json"
        self.login = self._read()
        self.hosts = {urlsplit(a).hostname or "" for a in (start, self.login_url) if a}
        if self._password:
            store.add_secret(self._password, "password", password=True)
        if self.login:
            self._tell_store(self.login)

    @classmethod
    def from_args(cls, store, url, args, **more):
        password = getattr(args, "password", None) or os.environ.get("CEREBRO_PASSWORD", "")
        user = getattr(args, "user", None) or ""
        if user and not password and sys.stdin and sys.stdin.isatty():
            password = getpass.getpass("Password (it stays hidden, and is never saved): ")
        return cls(store, url, user, password, getattr(args, "login_url", None) or "", **more)

    # ------------------------------------------------------------------ the saved login
    def _read(self):
        try:
            got = json.loads(self.file.read_text("utf-8"))
            return got if isinstance(got.get("state"), dict) else None
        except (OSError, ValueError, AttributeError):
            return None

    def _write(self):
        part = self.file.with_suffix(".part")
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(self.login, f)
        os.replace(part, self.file)

    def drop(self):
        """Throw the saved login away (the site no longer accepts it)."""
        self.login = None
        self.file.unlink(missing_ok=True)

    def _tell_store(self, login):
        """Every sign-in value in a browser's storage is one the copy must not hold."""
        add, state = self.store.add_secret, login["state"]
        for c in state.get("cookies") or []:
            if c.get("httpOnly") or names_a_secret(c.get("name")):
                add(c.get("value"), "cookie")
                add(unquote(c.get("value") or ""), "cookie")
        pairs = [(i.get("name"), i.get("value")) for o in state.get("origins") or [] for i in o.get("localStorage") or []]
        pairs += [kv for o in (login.get("session") or {}).values() for kv in o.items()]
        for name, value in pairs:
            if names_a_secret(re.split(r"[:./]", str(name))[-1]):
                add(str(value).strip('"'), str(name))
            for v, n in secrets_in_text(str(value)):
                add(v, n)
        for o in state.get("origins") or []:
            if o.get("indexedDB"):
                for v, n in secrets_in_text(json.dumps(o["indexedDB"])):
                    add(v, n)

    @staticmethod
    def _state_of(context):
        """(cookies and storage, what each open tab keeps for itself)"""
        state = quiet(context.storage_state, indexed_db=True) or quiet(context.storage_state) or {"cookies": [], "origins": []}
        targets = {urlsplit("//" + t).hostname for _, t in host_rules()}
        state["cookies"] = [c for c in state["cookies"] if c["domain"] not in targets]
        session = {}
        for page in context.pages:
            for frame in page.frames:
                if frame.url.startswith("http"):
                    got = ask_page(frame, SESSION_JS)
                    mine = {k: v for k, v in (got[1] if got else {}).items() if not k.startswith("__cb_")}
                    if mine:
                        session[got[0]] = mine
        return state, session

    def save(self, context, page=None):
        """Keep the login this context has now. Does nothing for a site where nobody signed in."""
        if self.login is None and page is None:
            return
        old = self.login or {}
        state, session = self._state_of(context)
        if not state["cookies"] and not state["origins"] and old:
            return                                 # the browser has gone: what was saved before is better
        self.login = {"saved_at": time.strftime("%Y-%m-%d %H:%M:%S"), "start": self.start, "state": state,
                      "session": {**(old.get("session") or {}), **session}, "signed_in_page": old.get("signed_in_page", "")}
        if page is not None and not SIGN_IN_ADDRESS.search(urlsplit(page.url).path):
            self.login["signed_in_page"] = page.url
        self._tell_store(self.login)
        self._write()

    # ------------------------------------------------------------------ contexts to record in
    def new_context(self, browser, **more):
        """A context for the recorder, with the login in it. Make the Recorder before opening a page."""
        options = recording_options(**{**self.more, **more})
        if self.login:
            options["storage_state"] = self.login["state"]
        context = browser.new_context(**options)
        self._fill(context)
        return context

    def _fill(self, context):
        if self.login and self.login.get("session"):
            self.fills += 1
            context.add_init_script(FILL_JS % (json.dumps(self.login["session"]).replace("<", "\\u003c"), self.fills))

    def hand_over(self, context):
        """Give a context that is open already the login of now."""
        if self.login:
            try:
                context.set_storage_state(self.login["state"])
            except Exception:                      # an older Playwright, or a site that keeps its database busy
                quiet(context.add_cookies, self.login["state"].get("cookies") or [])
            self._fill(context)

    # ------------------------------------------------------------------ signing in
    def ensure(self, browser, playwright=None):
        """Sign in before anything is recorded, if the site wants it. browser: one that is running; when it
        has no window and the person is needed, one with a window is opened for that."""
        door = _Door(self, browser)
        try:
            page = door.open(self.start)
            state = door.settle()
            if not page.url.startswith("http"):
                self.why = "The site did not answer."
                return "out"
            here = urlsplit(page.url)
            if state == "busy" and not door.had_form and not SIGN_IN_ADDRESS.search(here.path) and not re.match(
                    r"(login|signin|auth|sso|id|idp|accounts?|identity|cas|adfs)[.-]", here.hostname or ""):
                self.hosts.add(here.hostname)      # the site has moved to another name: that is still the site
                state = door.settle()
            if state in ("clear", "in") and (self.login or not (self.user or self.login_url)):
                if self.login:
                    self.save(door.context, page)
                return "in" if self.login or state == "in" else "open"
            if self.login:
                self.say("The site has signed you out since last time.")
                self.drop()
            return "in" if self._sign_in(door, playwright) else "out"
        finally:
            door.close()

    def _sign_in(self, door, playwright):
        """Through this door by itself, or else through a visible one by the person."""
        if self.user and self._password and not self.refused and self.tries < self.MOST_TRIES:
            if self.login_url:
                door.open(self.login_url)
                door.settle()
            self.tries += 1
            self.why = door.fill_in(self.user, self._password)
            if not self.why:
                if door.wait_until_in(30):
                    self.save(door.context, door.page)
                    self.say("Signed in.")
                    return True
                self.why = "The site did not let the program in with this user name and password alone."
                self.refused = door.state() == "form"     # very likely wrong: never try it again
            self.say(self.why)
        address = door.page.url if door.state() in ("form", "busy") and door.page.url.startswith("http") else self.login_url or self.start
        if self.login_url:
            address = self.login_url
        return self._by_person(address, door, playwright)

    def _by_person(self, address, door, playwright):
        seen = door if door.visible or self.person else None
        window = None
        try:
            if seen is None:
                if playwright is None:
                    self.why = self.why or "The site wants you to sign in, and that needs a visible window."
                    return False
                try:
                    window = open_window(playwright) if not self.headless else launch_browser(playwright)
                except Exception as e:
                    self.why = str(e).split("\n")[0]
                    return False
                seen = _Door(self, window)
            if seen.page is None or page_name(seen.page.url) != page_name(address):
                seen.open(address)
            seen.settle()
            self.say("Please sign in, in the browser window that is open. Codes and CAPTCHAs are for you to do. "
                     "It carries on by itself as soon as you are in. Nothing you do there is recorded.")
            quiet(seen.page.bring_to_front)
            if self.person:
                self.person(seen.page)
            if seen.wait_until_in(self.PERSON_HAS):
                self.save(seen.context, seen.page)
                self.why = ""
                self.say("Signed in.")
                return True
            self.why = "The sign-in window was closed before you were signed in." if seen.gone() else "You did not sign in."
            return False
        finally:
            if seen is not None and seen is not door:
                seen.close()
            if window is not None:
                quiet(window.close)

    # ------------------------------------------------------------------ during a run
    def check(self, page, wanted=""):
        """Has the site signed us out? Call it when a page has settled. "out": the login is gone, call
        sign_in_again(). "wall": the login still works, only this page asks for one (do not save it as a page)."""
        if sign_in_state(page, self.hosts) not in ("form", "busy"):
            return "in"
        if sign_in_state(page, self.hosts) == "busy" and not SIGN_IN_ADDRESS.search(urlsplit(page.url).path):
            return "in"                            # a page with a CAPTCHA or a code box on it, or still loading
        proof = (self.login or {}).get("signed_in_page")
        if not self.login:
            return "wall"
        if not proof or page_name(proof) in (page_name(page.url), page_name(wanted or page.url)):
            return "out"
        now, session = self._state_of(page.context)
        self.login.update(state=now, session={**(self.login.get("session") or {}), **session})
        door = _Door(self, page.context.browser)
        try:
            door.open(proof)
            return "out" if door.settle() == "form" else "wall"
        finally:
            door.close()

    def sign_in_again(self, context, playwright=None):
        """The site has signed the run out: sign in once more, by itself when it can."""
        self.say("The site has signed you out. Signing in again.")
        self.drop()
        door = _Door(self, context.browser)
        try:
            door.open(self.login_url or self.start)
            door.settle()
            if not self._sign_in(door, playwright):
                return False
        finally:
            door.close()
        self.hand_over(context)
        return True


class _Door:
    """A browser context that only serves for signing in. Nobody records it. The page still may not report
    what the person looked at, and it is left without a message."""

    def __init__(self, session, browser):
        self.session, self.page = session, None
        self.visible = bool(quiet(lambda: _is_visible(browser)))
        options = {"service_workers": "allow", **session.more}
        if self.visible:
            options["no_viewport"] = True
        if session.login:
            options["storage_state"] = session.login["state"]
        self.context = browser.new_context(**options)
        session._fill(self.context)
        self.gate = Gate(self.context, mode="show", counted="free").install()
        self.context.route("**/*", self._tap)
        self.had_form = False

    def _tap(self, route):
        d = self.gate.judge(route.request)
        return quiet(route.continue_) if may_go_while_signing_in(d, route.request) else self.gate.turn_away(route, d)

    def open(self, address):
        if self.page is None or self.page.is_closed():
            self.page = self.context.new_page()
        else:
            self.gate.leave(self.page)
        quiet(self.page.goto, address, wait_until="domcontentloaded", timeout=60000)
        return self.page

    def _front(self):
        """The page to look at: the one it began with, or the last one when that was closed."""
        if self.page is not None and self.page.is_closed() and self.context.pages:
            self.page = self.context.pages[-1]
        return self.page

    def gone(self):
        return not self.context.pages

    def state(self):
        page = self._front()
        if self.gone():
            return "gone"
        st = sign_in_state(page, self.session.hosts)
        self.had_form = self.had_form or st == "form"
        return st

    def settle(self, seconds=20):
        """Wait for the page to come to rest; many sites decide only then whether to ask for a sign-in."""
        end = time.monotonic() + seconds
        last, same = None, 0
        while time.monotonic() < end and not self.gone():
            st = self.state()
            calm = self.gate.settled(self._front())
            same = same + 1 if st == last and st != "busy" and calm else 0
            last = st
            if same >= 2:
                break
            self._wait(250)
        return last

    def _wait(self, ms):
        page = self._front()
        if quiet(page.wait_for_timeout, ms) is None and page.is_closed():
            time.sleep(ms / 1000)

    def wait_until_in(self, seconds):
        """Until the page shows that the sign-in is over. A page that shows neither a form nor a log-off button
        counts as well, when there was a form before."""
        end, good = time.monotonic() + seconds, 0
        while time.monotonic() < end:
            st = self.state()
            if st == "gone" or self.session.give_up and self.session.give_up():
                return False
            good = good + 1 if st in ("in", "clear") else 0
            if good >= 3 and self.gate.settled(self._front()):
                return True
            self._wait(400)
        return False

    def boxes(self):
        """(password box, name box); either may be None."""
        page = self._front()
        frames = [page.main_frame] + [f for f in page.frames if f is not page.main_frame][:8]
        for fr in frames:
            pw = fr.locator("input[type=password]:visible").first
            if quiet(pw.count):
                form = pw.locator("xpath=ancestor::form[1]")
                scope = form if quiet(form.count) else fr
                for css in (USER_BOX, "input[type=text], input[type=tel], input:not([type])"):
                    u = scope.locator(f":is({css}){NOT_SEARCH}:visible").first
                    if quiet(u.count):
                        return pw, u
                return pw, None
        for fr in frames:
            u = fr.locator(f":is({USER_BOX}){NOT_SEARCH}:visible").first
            if quiet(u.count):
                return None, u
        return None, None

    def _find(self, seconds, password=False):
        end = time.monotonic() + seconds
        while True:
            pw, user = self.boxes()
            if pw is not None or user is not None and not password or time.monotonic() > end:
                return pw, user
            self._wait(300)

    def fill_in(self, user, password):
        """Fill in the form and send it. Returns "" or, in plain words, what stood in the way."""
        page = self._front()
        pw, name = self._find(8)
        if pw is None and (name is None or not SIGN_IN_ADDRESS.search(urlsplit(page.url).path)):
            said = re.compile(r"^\s*(log\s?in|sign\s?in|member(s)?\s+log\s?in|log\s?in\s+here|sign\s?in\s+here|account\s+log\s?in)\s*$", re.I)
            for role in ("link", "button"):
                at = page.get_by_role(role, name=said).locator("visible=true").first
                if quiet(at.count):
                    quiet(at.click, timeout=5000)
                    self.settle(10)
                    pw, name = self._find(10)
                    break
        if pw is None and name is None:
            return "There is no sign-in form that the program can fill in by itself."
        try:
            if pw is None:                         # the name first, the password on the next step
                name.fill(user, timeout=8000)
                name.press("Enter", timeout=5000)
                pw, _ = self._find(20, password=True)
                if pw is None:
                    return "The site did not ask for a password after the user name."
            elif name is not None:
                name.fill(user, timeout=8000)
            form = pw.locator("xpath=ancestor::form[1]")
            keep = form.locator("input[type=checkbox][name*=remember i], input[type=checkbox][id*=remember i], "
                                "input[type=checkbox][name*=keep i], input[type=checkbox][id*=keep i]").first
            if quiet(keep.is_visible, timeout=500):
                quiet(keep.check, timeout=2000)
            pw.fill(password, timeout=8000)
            self.had_form = True
            before = self._front().url
            pw.press("Enter", timeout=5000, no_wait_after=True)
            for _ in range(8):
                self._wait(300)
                if self._front().url != before or not quiet(pw.is_visible, timeout=300) or not self.gate.settled(self._front()):
                    return ""
            send = form.locator("button[type=submit], input[type=submit], button:not([type])").first
            said = quiet(lambda: ask_page(self._front(), "() => document.body.innerText")) or ""
            if quiet(send.count) and not re.search(r"\b(wrong|incorrect|invalid|not right|not recogni[sz]ed|try again)\b", said, re.I):
                quiet(send.click, timeout=5000)    # Enter did not send it
            return ""
        except Exception:
            return "The sign-in form did not react."

    def close(self):
        for page in self.context.pages:
            quiet(self.gate.leave, page)
        quiet(self.context.close)


def _is_visible(browser):
    """Does this browser show windows? Asked of the browser itself."""
    cdp = browser.new_browser_cdp_session()
    try:
        return "headless" not in cdp.send("Browser.getVersion")["userAgent"].lower()
    finally:
        quiet(cdp.detach)


def add_sign_in_options(parser):
    parser.add_argument("--user", metavar="NAME", help="your user name or email, to sign in by itself")
    parser.add_argument("--password", metavar="WORD", help="your password; it is never saved. Leave it out to be asked for it, "
                        "hidden, or put it in CEREBRO_PASSWORD")
    parser.add_argument("--login-url", metavar="URL", help="the site's sign-in page, when it is not shown by itself")


def forget(folder):
    """Remove the saved login and the private database of the copy in this folder, also when the folder itself
    has been deleted. The copy is not touched. False when there was nothing."""
    save = Path(folder).expanduser().resolve()
    captures = private_dir() / "captures"
    here = SimpleNamespace(save=save)
    name, ids = Store._name_file(here), set()
    try:
        ids.add(json.loads((save / FOLDER / "copy.json").read_text("utf-8")).get("id"))
    except (OSError, ValueError, AttributeError):
        pass
    try:
        ids.add(name.read_text("utf-8").strip())
    except OSError:
        pass
    found = False
    for number in ids - {None, ""}:
        place = Store._private_for(here, number)
        if place.is_dir() and captures in place.parents:
            shutil.rmtree(place)
            found = True
    name.unlink(missing_ok=True)
    return found


def _forget(args):
    if forget(args.folder):
        print(f"Forgotten: the saved login and this computer's working data for {args.folder}. The copy itself is unchanged.")
        return 0
    print(f"This computer keeps nothing about {args.folder}.")
    return 1


def register_cli(subparsers):
    p = subparsers.add_parser("forget", help="remove the saved login and this computer's working data for a copy")
    p.add_argument("folder", metavar="DIR")
    p.set_defaults(run=_forget)
