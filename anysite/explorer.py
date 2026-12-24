"""The automatic capture: opens every page of a site, uses every harmless control on it, and follows
lists to their end, while the recorder saves what the site sends.

    python cerebro_any.py capture URL --out DIR [--max-pages N] [--user U --password P] [--login-url L]
                                      [--headed] [--at-once N] [--per-minute N] [--seconds-per-page N]
                                      [--also HOST] [--downloads N --per day] [--never WORDS]

    capture(args) -> exit code       the command. 0: finished; 4: the site asks to sign in (again);
                                     5: stopped before the end, or files wait for the next allowance
                                     (run the same command again to carry on)

    make_gate(context, ledger, words) -> Gate       the safety gate the explorer needs (it can let one
                                     page have its video)
    Explorer(context, store, recorder, gate, start, settings=Settings(), door=None, say=print)
        .offer(address, source, how="link") -> bool       the ONLY way onto the list of pages and files:
                                     applies the limits of the site and the gate's own check
        .run() -> Outcome            works until there is nothing left to do, or .stop is set
        .stop = True                 stop after the present step; everything done so far is kept
        .report() -> dict            what was opened, what was not tried and why (also in the store)
    Settings(...)                    the budgets; see the class
    Door(user, password, address)    how to sign in; without it a sign-in page stops the run

  Hook for media.py: Explorer.on_media(explorer, page, address, wanted) is called, if set, for a page
  whose video, audio or stream was held back, instead of the explorer's own way (let the page have it,
  play a moment). wanted: [(kind, address)]. The page is open and settled.

HOW A PRESS IS RECORDED (for the prover): store.presses(). control is a dictionary:
    css      selector for Playwright (page.locator(css).first; it works inside web components)
    frame    "" for the page itself, else the frame's address without parameters (" #2" for the second
             one with the same address); looking.frames_of(page) gives the same names
    do       "press", "hover" or "choose" (then value is the option's value)
    after    the steps that lead to this control from the freshly opened page: a list of the same
             dictionaries, each with times when it was pressed more than once in a row
  changed is a dictionary with any of
    answers  how many answers came that were not in the copy yet
    texts    words that appeared (at most 8), none of them seen on the page before
    address  the address the page went to        window   the address of a window that opened
    held     true when the safety gate held something back
  state is "done", "nothing" (it changed nothing), "failed" (it could not be pressed) or "again" (only
  repeated to get back to where the exploring was).

ONE CONTROL AT A TIME. From the freshly opened page each control is used once. What it revealed is
written down; controls that only then appeared are used next, at most three deep; then the page is put
back (by pressing again, or by opening it anew). A control that gave nothing new twice is not used
again anywhere on the site; of a row of the same controls a few are tried, and the rest only if those
gave something. "Next" and "More" are followed to the end. Of a filter each single value is chosen
once. What was left out is listed, with the reason.
"""
import os
import re
import time
import traceback
import uuid
from collections import deque, namedtuple
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import Error

from . import canon
from .crawling import Addresses, Jobs, Traffic, family, looks_like_file, together
from .gate import DOWNLOADISH, Gate, Ledger, clean_address, kind_of, no_fragment, process_alive, process_mark
from .looking import Control, INIT_JS, LABEL_JS, ask, controls_on, frames_of, what_is_wrong, words_on
from .store import page_name, private_dir
from .wire import header, quiet

MORE = re.compile(r"\bmore\b|\bolder\b|\bnext\b|\bforward\b|[\u203a\u00bb\u2192\u25b6\u276f\u27e9]|\bmehr\b|\bweiter\b|\bsuivant\w*|\bplus\b|"
                  r"\bsiguiente\b|\bm[a\u00e1]s\b|\bpr[o\u00f3]xim[oa]\b|\bmais\b|\bsuccessiv[oa]\b|\baltr[io]\b|\bvolgende\b|\bmeer\b|\bn[a\u00e4]sta\b|"
                  r"\bdalej\b|\bwi[e\u0119]cej\b|\u4e0b\u4e00|\u66f4\u591a|\u6b21\u3078|\ub2e4\uc74c|\u0435\u0449[\u0435\u0451]|\u0434\u0430\u043b\u0435\u0435", re.I)
BACK = re.compile(r"\bprev(?:ious)?\b|\bback\b|\bearlier\b|\bnewer\b|[\u2039\u00ab\u2190\u25c0\u276e]|\bzur[u\u00fc]ck\b|\bpr[e\u00e9]c[e\u00e9]dent\w*|\banterior\b", re.I)
CALENDAR = re.compile(r"\b(?:month|week|day|year|today|calendar|monat|woche|jahr|mois|semaine|mes|semana)\b", re.I)
MONTH_YEAR = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\.? (?:\d{1,2},? )?(?:19|20)\d\d\b", re.I)
USED_UP = re.compile(r"(?:download|daily|monthly|weekly)[^.]{0,60}(?:limit|allowance|quota)|(?:limit|allowance|quota)[^.]{0,40}(?:reached|used|exceeded)|"
                     r"used (?:up )?(?:all )?(?:of )?(?:your|today.s|this month.s)[^.]{0,30}downloads", re.I)
MEDIA = {"videos", "audio", "stream"}

PLAY_JS = r"""async ms => { const all = []; const find = r => { for (const e of r.querySelectorAll('*')) {
    if (e.localName === 'video' || e.localName === 'audio') all.push(e); if (e.shadowRoot) find(e.shadowRoot); } }; find(document);
  const some = all.slice(0, 12), rest = some.map(m => [m, m.muted, m.currentTime]);
  const until = Date.now() + ms;
  await Promise.all(some.map(async m => { try { m.muted = true; m.play().catch(() => 0);
    while (Date.now() < until && !(m.currentTime > .3) && !m.error) await new Promise(r => setTimeout(r, 100)); } catch (e) {} }));
  let moved = 0; for (const [m, was, at] of rest) { if (m.currentTime > at) moved++; try { m.pause(); m.currentTime = at; m.muted = was; } catch (e) {} }
  return [all.length, moved]; }"""
SCROLL_JS = r"""step => { const boxes = [document.scrollingElement || document.documentElement];
  for (const e of document.querySelectorAll('div,main,section,ul,ol,aside,article,tbody')) if (boxes.length < 6 && e.clientHeight > 150 && e.scrollHeight > e.clientHeight + 60 &&
      /auto|scroll/.test(getComputedStyle(e).overflowY)) boxes.push(e);
  let left = 0, tall = 0, at = 0;
  for (const b of boxes) { const h = b.clientHeight || innerHeight; tall += b.scrollHeight;
    if (step === 'top') b.scrollTop = 0; else if (step === 'nudge') b.scrollTop -= 200; else b.scrollTop += Math.max(100, h * .8);
    if (b.scrollTop + h < b.scrollHeight - 4) left++; at += b.scrollTop; }
  return [left, tall, at]; }"""


class SignInNeeded(Exception):
    pass


class PutOff(Exception):
    """This page is taken up again later (something else has to happen first)."""


class NotAPage(Exception):
    """The address gave a file to download, or nothing."""


@dataclass
class Settings:
    max_pages: int = 2000            # pages of the site in all, those of earlier runs included
    at_once: int = 4                 # pages open at the same time
    per_minute: int = 240            # requests for pages and data in a minute
    connections: int = 6             # requests under way at one site
    seconds_per_page: int = 180      # for using controls; opening and scrolling come on top
    controls_per_page: int = 150
    more: int = 100                  # times "more" or "next" is pressed on one control
    dates: int = 12                  # the same for a calendar, which never ends
    values: int = 60                 # values chosen from one list
    hovers: int = 25
    links_in_app: int = 30           # links used the way the site's own script handles them, per page
    depth: int = 3
    scrolls: int = 400
    scroll_seconds: int = 90
    checkpoint_minutes: float = 5


@dataclass
class Door:
    user: str = ""
    password: str = ""
    address: str = ""


Outcome = namedtuple("Outcome", "code why")


class ExplorerGate(Gate):
    """The safety gate, which also remembers what was held on which page, and can let one page have its
    own video, paid for from the allowance."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.held_on, self.letting = {}, {}

    def judge(self, request):
        page = None
        try:
            page = self._page_of(request)
            if page in self.letting:
                self._pay(self.letting[page], request)
        except Exception:  # noqa: BLE001 - then the gate decides as always
            pass
        d = super().judge(request)
        if d.kind and not d.allow:
            self.held_on.setdefault(page, []).append((d.kind, no_fragment(request.url), (request.method or "GET").upper()))
        return d

    def _pay(self, let, request):
        url = no_fragment(request.url)
        kind = kind_of(url, request.resource_type)
        if kind not in MEDIA or request.method != "GET" or url in self._expected:
            return
        folder = url.split("?")[0].rsplit("/", 1)[0]
        if folder in let["folders"] or let["folders"] and request.resource_type in ("fetch", "xhr") or let["have"](url):
            ticket = None                          # the next piece of something already paid for
        else:
            ticket = self.ledger.reserve(kind, url) if self.ledger is not None else None
            if ticket is None and self.ledger is not None:
                return                             # the allowance is used up: it stays held and listed
        if kind == "stream":
            let["folders"].add(folder)
        let["addresses"].append(url)
        self.expect_file(url, ticket)


def make_gate(context, ledger=None, words=None):
    return ExplorerGate(context, mode="explore", ledger=ledger, extra_words=words)


class Visit:
    """One page while it is being explored."""

    def __init__(self, page, address, job):
        self.page, self.address, self.job = page, address, job
        self.state, self.before = (), {}           # the steps taken since the page was opened; its words then
        self.places, self.texts, self.known = set(), set(), set()      # places that change by themselves; words; controls
        self.at_rest = {}                          # state -> what the page looks like in it
        self.scrolled = self.restless = False
        self.end, self.compared = 0, False
        self.presses = self.hovers = self.app_links = self.opened = 0
        self.links, self.more_links = [], False


@dataclass
class Step:
    """A control to use, and the steps that lead to it."""
    control: object
    chain: tuple = ()
    depth: int = 1
    top: object = None               # the control on the plain page this one was found behind
    values: list = field(default_factory=list)


class Explorer:
    def __init__(self, context, store, recorder, gate, start, settings=None, door=None, say=print):
        self.context, self.store, self.rec, self.gate = context, store, recorder, gate
        self.set, self.door, self.say = settings or Settings(), door, say
        self.start = start if "://" in start else "https://" + start
        self.jobs = Jobs(store, uuid.uuid4().hex[:8])
        self.where = Addresses(self.start, (store.get_meta("explorer_hosts") or "").split())
        for r in self.jobs.rows("kind='page' AND how<>'other site'"):
            self.where.learn(r["address"])
        self.stop, self.why_stopped, self.on_media = False, "", None
        self.tabs, self.strays = set(), []
        self.active = self.resting = 0
        self.want_door = self.at_door = False
        self.signed_in = 0                         # how many times
        self.tally = {}                            # what a control looks like -> [gave something, gave nothing in a row]
        self.site_words = set()                    # words that a press showed somewhere on the site
        self.in_app = {}                           # kind of page -> does its script handle its links itself?
        self.walked, self.learned = set(), {}
        self.last_checkpoint, self.saving = time.monotonic(), False
        self.counted_seen, self.refusal = 0, ""
        self.traffic = recorder.manners
        context.add_init_script(INIT_JS)
        context.on("page", lambda p: self.strays.append(p))

    # ------------------------------------------------------------------ the list
    def offer(self, address, source="", how="link", depth=0):
        """An address was found somewhere. Puts it on the list if it belongs there; True if it is new."""
        address = urljoin(source or self.start, (address or "").strip())
        base, _, part = address.partition("#")
        address = base + ("#" + part if part[:1] in ("/", "!") else "")
        if not address.startswith(("http://", "https://")) or len(address) > 4000:
            return False
        ok, why = self.gate.address_ok(address)
        if not ok:
            self.jobs.leave(source, "a link", "not opened, because " + why, address)
            return False
        kind = looks_like_file(address)
        if kind or DOWNLOADISH.search(address.partition(urlsplit(address).netloc)[2]):
            if not (self.where.same_owner(address) or self._used_by_site(address)):
                self.jobs.leave(source, "a file", "on another website", address)
                return False
            return self.jobs.add("file", no_fragment(address), source, how, depth, kind=kind or "documents", counted=kind != "small")
        if not self.where.inside(address):
            self.jobs.leave(source, "a link", "on another website", f"{urlsplit(address).scheme}://{urlsplit(address).netloc}")
            return False
        if self.door and self.door.address and page_name(address).split("?")[0] == page_name(self.door.address).split("?")[0]:
            return False
        if self.jobs.get("page", address):
            return False
        why = self.where.extra(address)
        self.where.learn(address)
        if why:
            self.jobs.leave(source, "a link", why, address)
            self.jobs.add("page", address, source, how, depth, "skipped", why)
            return False
        return self.jobs.add("page", address, source, how, depth)

    def _used_by_site(self, address):
        p = urlsplit(address)
        return bool(self.store.one("SELECT 1 FROM exchanges WHERE address LIKE ? LIMIT 1", (f"{p.scheme}://{p.netloc}/%",)))

    # ------------------------------------------------------------------ running
    def run(self):
        """Until there is nothing left to do. Outcome(code, why)."""
        other = (self.store.get_meta("explorer_running") or "").split("|")
        if len(other) == 2 and other[0].isdigit() and process_alive(int(other[0]), other[1]) and other != self._mark().split("|"):
            return Outcome(5, "Another CEREBRO is already saving into this folder.")
        self.store.set_meta("explorer_running", self._mark())
        try:
            if self.door and self.door.user and not self._sign_in():
                return Outcome(4, self.why_stopped)
            self.offer(self.start, how="start")
            n = max(1, self.set.at_once)
            self.active = n
            together(self.context, [lambda i=i: self._worker(i) for i in range(n)])
        finally:
            self.store.set_meta("explorer_running", "")
            self._keep_lists()
        if self.why_stopped:
            return Outcome(4, self.why_stopped)
        if self.stop:
            return Outcome(5, "Stopped. Run the same command again to carry on.")
        waiting = self.jobs.count("todo", "file")
        if waiting:
            return Outcome(5, f"{waiting} files wait for your next download allowance. Run the same command again then.")
        return Outcome(0, "")

    @staticmethod
    def _mark():
        return f"{os.getpid()}|{process_mark()}"

    def _worker(self, number):
        page = None
        try:
            while not self.stop:
                if self.want_door:
                    page = self._rest(page)
                    continue
                left = self.jobs.pages_opened() < self.set.max_pages
                resting = self.traffic.paused_for(self.start) if self.traffic else 0
                job = self.jobs.take(number, pages=left) if resting < 45 else None
                if job is None:
                    if self._finished(left):
                        break
                    self._sleep(0.25)
                    continue
                if page is None or page.is_closed():
                    page = self._tab()
                self._do(page, job)
                self._maybe_checkpoint()
        finally:
            self.active -= 1
            if page is not None:
                self._leave(page, close=True)

    def _finished(self, pages_left):
        """Nobody is busy and nothing is waiting that can still be done in this run."""
        if self.jobs.count("taken"):
            return False
        waiting = self.jobs.rows("state='todo'" + ("" if pages_left else " AND kind='file'"))
        soon = [w for w in waiting if w["until"] - time.time() < 1800]
        return not soon

    def _sleep(self, seconds):
        self.rec._pause(seconds)

    def _tab(self):
        page = self.context.new_page()
        self.tabs.add(page)
        page.on("download", lambda d: quiet(d.cancel))
        return page

    def _leave(self, page, close=False):
        """Quietly away from a page: nothing is sent at that moment."""
        if page.is_closed():
            return
        if page.url.startswith("http"):
            self.gate.leave(page)
        if close:
            self.tabs.discard(page)
            quiet(page.close)
        elif page.url != "about:blank":
            quiet(page.goto, "about:blank", timeout=15000)

    def _maybe_checkpoint(self):
        if not self.saving and time.monotonic() - self.last_checkpoint > self.set.checkpoint_minutes * 60:
            self.saving = True
            try:
                self.rec.checkpoint()
            finally:
                self.saving, self.last_checkpoint = False, time.monotonic()

    def _do(self, page, job):
        """One thing from the list, from beginning to end. It is done only when its last step is saved."""
        doing = self._file if job["kind"] == "file" else self._page
        signed_in = self.signed_in
        try:
            doing(page, job)
        except PutOff:
            self.jobs.later(job, "", counts=False)
        except SignInNeeded as e:
            self._forget_answers(page)
            self._signed_out(page, job, str(e), signed_in)
        except Exception as e:                     # noqa: BLE001 - one bad page must not end the run
            why = str(e).strip().split("\n")[0][:200] or type(e).__name__
            if os.environ.get("CEREBRO_DEBUG"):
                traceback.print_exc()
            if self.stop:
                self.jobs.later(job, "", counts=False)
            elif job["tries"] >= 2:
                self._give_up(job, "It could not be opened.", f"{type(e).__name__}: {why}")
            else:
                self.jobs.later(job, why, 3 * (job["tries"] + 1))
        finally:
            if not page.is_closed():
                self._leave(page)
            self._close_strays(page)

    def _give_up(self, job, reason, detail=""):
        self.jobs.fail(job, reason)
        self.store.lose(job["address"], reason, "GET", job["source"], "document", detail)
        self.say(f"  Not saved: {job['address']} - {reason}")

    # ------------------------------------------------------------------ signing in
    def _rest(self, page):
        """The sign-in has run out: every worker leaves its page, and the last one signs in for all. (While
        signing in the gate lets everything through, so no page of the site may be open then.)"""
        if page is not None:
            self._leave(page)
        self.resting += 1
        while self.want_door and not self.stop:
            if self.resting == self.active and not self.at_door:
                self.at_door = True
                try:
                    if not self._sign_in():
                        self.stop = True
                finally:
                    self.want_door = self.at_door = False
            else:
                self._sleep(0.1)
        self.resting -= 1
        return page

    def _signed_out(self, page, job, why, signed_in):
        if signed_in != self.signed_in:            # somebody signed in since this page was opened
            return self.jobs.later(job, why, counts=False)
        if job["how"] != "start":                  # is it only this page, or everything?
            self._leave(page)
            good = self._look_at(page, self.start)
            self._forget_answers(page)
            if good is None:
                if job["tries"] >= 1:
                    return self._give_up(job, "The site asks to sign in for this page" + (
                        ", although the sign-in still works elsewhere." if self.signed_in else "."), why)
                return self.jobs.later(job, why, 1)
        elif job["tries"] >= 2:
            self.why_stopped, self.stop = f"The site keeps asking to sign in ({why}).", True
        self.jobs.later(job, why, counts=job["how"] == "start")
        if not (self.door and self.door.user):
            self.why_stopped = (f"The site asks to sign in ({why}). Nothing of that was saved as a page. Run the same command again "
                                "with --user and --password, or use \"show\" and sign in yourself.")
            self.stop = True
        else:
            self.want_door = True

    def _look_at(self, page, address):
        """Is this page in order? None, or the Trouble."""
        try:
            r = page.goto(address, wait_until="load", timeout=60000)
            self._settle(page, 10)
            return what_is_wrong(controls_on(page), address, page.url, r.status if r else 0, self.door.address if self.door else "")
        except Error as e:
            return str(e)

    def _forget_answers(self, page):
        """A "sign in first" page must not stay in the copy as if it were the real one."""
        number = self.rec.visits.get(page)
        if number:
            self.store.run("DELETE FROM exchanges WHERE visit=? AND (resource_type='document' OR status=401 OR status=403)", (number,))

    def _sign_in(self):
        """Fill in the sign-in form. True when it worked."""
        if self.signed_in >= 4:
            self.why_stopped = "The site signed us out again and again. Wait a while, then run the same command again."
            return False
        self.signed_in += 1
        self.store.add_secret(self.door.password, "password", password=True)
        page = self._tab()
        say = "the sign-in page could not be opened"
        try:
            with self.gate.signing_in():
                page.goto(self.door.address or self.start, wait_until="load", timeout=60000)
                say = "no place to type the password was found"
                self._settle(page, 10)
                if not self.door.address:
                    self.door.address = page.url.split("?")[0]
                secret = page.locator("input[type=password]:visible").first
                name = page.locator("input:visible:is([type=email],[type=text],[type=tel],:not([type]))").first
                name.fill(self.door.user, timeout=20000)
                if not secret.count():             # first the name, then the password
                    self._press_button(page, name)
                secret.wait_for(timeout=20000)
                secret.fill(self.door.password)
                for box in page.locator("input[type=checkbox]:visible").all()[:3]:
                    if re.search(r"remember|keep me|stay", quiet(box.evaluate, LABEL_JS) or "", re.I):
                        quiet(box.check, timeout=1000)
                before = page.url
                self._press_button(page, secret)
                end = time.monotonic() + 40
                say = "the site did not accept the name or the password"
                while time.monotonic() < end:
                    page.wait_for_timeout(250)
                    if self.rec.busy.get(page):
                        continue
                    if not quiet(secret.is_visible) and page.url.startswith("http"):
                        self._settle(page, 15)
                        if quiet(page.locator("input[type=password]:visible").count) == 0:
                            self.say("  Signed in." if self.signed_in == 1 else "  Signed in again.")
                            return True
                    if page.url == before and time.monotonic() > end - 25 and ask(page, "() => document.readyState") == "complete":
                        break
        except Exception as e:                     # noqa: BLE001
            say += f" ({str(e).strip().splitlines()[0][:120]})"
        finally:
            self._leave(page, close=True)
        self.why_stopped = (f"Signing in did not work: {say}. Check the name, the password and --login-url. If the site asks for a code "
                            "or a puzzle, use \"show\" and sign in yourself.")
        return False

    @staticmethod
    def _press_button(page, inside):
        form = inside.locator("xpath=ancestor::form[1]")
        for where in ([form] if form.count() else []) + [page.locator("body")]:
            for css in ("button[type=submit]:visible, input[type=submit]:visible", "button:visible:not([type=button])", "button:visible, [role=button]:visible"):
                b = where.locator(css)
                if b.count():
                    return b.first.click(timeout=10000)
        inside.press("Enter")

    # ------------------------------------------------------------------ files
    def _file(self, page, job):
        address, source = job["address"], job["source"]
        have = self._saved(address)
        if have:
            return self.jobs.done(job)
        kind, ledger, ticket = job["more"].get("kind") or "documents", self.gate.ledger, None
        if job["more"].get("counted") and ledger is not None:
            ticket = ledger.reserve(kind, address)
            if ticket is None:
                at = ledger.next_reset()
                self.jobs.leave(source, "a file", "your download allowance is used up; it waits for the next one", address)
                return self.jobs.later(job, "waits for the next download allowance", max(3600, (at or 0) - time.time()), counts=False)
        self.gate.expect_file(address, ticket)
        last = self.store.one("SELECT max(id) FROM exchanges") or 0
        try:
            sha = self.rec.fetch_whole(address, {"referer": source} if source else None, source, "document")
        finally:
            self.gate.expect_file(address, False)
        got = self.store.exchanges("id>? AND method='GET' AND (body=? OR ? IS NULL) AND page=?", (last, sha, sha, page_name(source)))
        got = got[-1] if got else None
        if sha and ticket is not None:
            quiet(ledger.commit, ticket, sha, self.store.body_size(sha))
        if sha is None:
            if ticket is not None:
                quiet(ledger.refund, ticket, "the file did not come")
            status = got["status"] if got else 0
            if status in (401, 403, 410) and job["tries"] < 2 and self._fresh_link(page, job):
                return self.jobs.later(job, "its link had run out")
            if status in (0, 429, 500, 502, 503, 504) and job["tries"] < 3:
                return self.jobs.later(job, f"the site did not give it ({status or 'no answer'})", 5 * (job["tries"] + 1))
            return self._give_up(job, f"The site did not give the file ({status or 'no answer'}).")
        if got and "html" in got.content_type and not header(got["headers"], "content-disposition").lower().startswith("attachment"):
            text = re.sub(r"<[^>]+>", " ", self.store.read_body(sha)[:20000].decode("utf-8", "replace"))
            if USED_UP.search(text) and len(" ".join(text.split())) < 1500:
                self.store.run("DELETE FROM exchanges WHERE id=?", (got["id"],))
                if ledger is not None:
                    ledger.used_up("the site says so")
                self.jobs.leave(source, "a file", "the site says that your downloads are used up", address)
                at = ledger.next_reset() if ledger is not None else None
                return self.jobs.later(job, "waits for the next download allowance", max(3600, (at or 0) - time.time()), counts=False)
            self.jobs.done(job, "it is a page")    # its address only sounded like a file
            if self.where.inside(address) and self.jobs.add("page", address, source, job["how"], job["depth"], let=True):
                self.where.learn(address)
            return None
        self.store.found_again(address)
        self.jobs.done(job)
        self.say(f"  Saved the file {self.name_of(address, got)}")
        return None

    @staticmethod
    def name_of(address, exchange):
        m = re.search(r'filename="?([^";]+)', header(exchange["headers"], "content-disposition")) if exchange else None
        return m[1] if m else clean_address(address).split("?")[0].rsplit("/", 1)[-1] or clean_address(address)

    def _saved(self, address):
        """Is there a complete answer for this address already?"""
        got = self.store.find("GET", address).exchange
        return got if got and got["status"] in (200, 206) and got["body"] and got["body_state"] in ("complete", "refetched") \
            and self.store.body_path(got["body"]) else None

    def _fresh_link(self, page, job):
        """Open the page the file was found on again and take its link from there."""
        if not job["source"]:
            return False
        want = canon.canonical_key("GET", job["address"])
        if self._look_at(page, job["source"]) is not None:
            return False
        for x in controls_on(page).links:
            if canon.canonical_key("GET", no_fragment(x["url"])) == want:
                self.jobs.raw[job["id"]] = no_fragment(x["url"])
                self.store.run("UPDATE explorer_jobs SET address=? WHERE id=?", (no_fragment(x["url"]), job["id"]))
                return True
        return False

    # ------------------------------------------------------------------ one page
    def _page(self, page, job):
        why = self.where.extra(job["address"]) if job["how"] != "start" else ""
        if why:                                    # clear only now that more addresses are known
            self.jobs.leave(job["source"], "a link", why, job["address"])
            return self.jobs.skip(job, why)
        v = Visit(page, job["address"], job)
        if job["more"].get("let"):
            self.gate.expect_file(job["address"])
        try:
            trouble = self._open(v, learn=True)
        except NotAPage as e:
            return self._was_a_file(job, str(e))
        found = controls_on(page)
        if trouble is not None:
            return self._trouble(v, trouble)
        now = page.url
        if job["how"] == "start" and not self.where.inside(now):
            self.where.add_host(now)               # example.com that is really www.example.com or a school's own part
            self.store.set_meta("explorer_hosts", " ".join(sorted(self.where.hosts)))
        self.store.found_again(job["address"])
        moved = page_name(now) != page_name(job["address"])
        self.rec.on_page(job["address"], found.title, job["how"], job["source"], f"it leads to {page_name(now)}" if moved else "")
        if moved:
            self.offer(now, job["address"], "leads to", job["depth"])
            if self.jobs.get("page", now) or not self.where.inside(now):
                self._gather(v, found)
                self._take_counted()
                self._note_done(job, found)
                return None                        # it is explored under its own address
        self._gather(v, found)
        self._scroll(v)
        found = controls_on(page)
        self._gather(v, found)
        self._other_sizes(v, found)
        self._media(v, found)
        self._controls(v)
        self._volatile(v)
        self._take_counted()
        self._note_done(job, found)
        return None

    def _note_done(self, job, found):
        self.jobs.done(job)
        done, left = self.jobs.count("done", "page"), self.jobs.count("todo", "page")
        self.say(f"  {done} saved, {left} to go: {found.title or job['address']}")

    def _was_a_file(self, job, what):
        """The address gave a file (it is saved already), or the gate held it as one."""
        if self._saved(job["address"]):
            self.store.found_again(job["address"])
            self.jobs.done(job, "a file")
            self.say(f"  Saved the file {self.name_of(job['address'], self._saved(job['address']))}")
        elif what == "counted":
            self.jobs.skip(job, "it is a file")
            self.jobs.add("file", no_fragment(job["address"]), job["source"], job["how"], job["depth"], kind="documents", counted=True)
        elif what == "held":
            self.jobs.skip(job, "the safety check held it")
            self.jobs.leave(job["source"], "a link", "the safety check held it", job["address"])
        else:
            raise Error(what)

    def _trouble(self, v, trouble):
        job, page = v.job, v.page
        if trouble.kind == "sign-in":
            raise SignInNeeded(trouble.why)
        if trouble.kind in ("busy", "error"):
            number = self.rec.visits.get(page)
            self.store.run("DELETE FROM exchanges WHERE visit=? AND resource_type='document'", (number,))
            if job["tries"] < 3:
                wait = max(5 * 3 ** job["tries"], self.traffic.paused_for(job["address"]) + 1 if self.traffic else 0)
                return self.jobs.later(job, trouble.why, wait)
        if trouble.kind == "robot":
            self.store.run("DELETE FROM exchanges WHERE visit=? AND resource_type='document'", (self.rec.visits.get(page),))
            return self._give_up(job, "The site wants to check that a person is there. Open this page yourself with \"show\".")
        return self._give_up(job, trouble.why[0].upper() + trouble.why[1:] + ".")

    def _open(self, v, learn=False):
        """Open the page and wait until it has come to rest. Returns the Trouble with it, or None."""
        self._pulse(v)
        page = v.page
        self._leave(page)
        self.gate.held_on.pop(page, None)
        if learn or v.address in self.learned:
            self.rec.learning[page] = []
        self.jobs.renew(v.job)
        status = 0
        try:
            r = page.goto(v.address, wait_until="load", timeout=90000)
            status = r.status if r else 0
        except Error as e:
            said = str(e)
            held = [h for h in self.gate.held_on.get(page, []) if h[1] == no_fragment(v.address)]
            if held:
                raise NotAPage("counted") from None
            if "Download is starting" in said or "ERR_ABORTED" in said and self._saved(v.address) and not page.url.startswith("http"):
                raise NotAPage("file") from None
            if "ERR_ABORTED" in said and self.store.was_refused("GET", v.address):
                raise NotAPage("held") from None
            if "interrupted by another navigation" not in said and not ("Timeout" in said and page.url.startswith("http")):
                raise
        if page.url == "about:blank":              # an answer without a page (204): held, or nothing there
            raise NotAPage("counted" if self.gate.held_on.get(page) else "held" if self.store.was_refused("GET", v.address)
                           else "the site sent no page")
        v.restless = not self._settle(page, 15 if not v.restless else 4)
        v.before = self._steady(v, quick=v.opened > 0)
        v.opened += 1
        if page in self.rec.learning:
            self._compare(v, self.rec.learning.pop(page))
        trouble = what_is_wrong(controls_on(page), v.address, page.url, status, self.door.address if self.door else "")
        v.state, v.at_rest = (), {(): self._sum(v, v.before)}
        return trouble

    def _pulse(self, v=None):
        """Between two steps: must everything stop, or make room for signing in?"""
        if self.stop or self.want_door:
            raise PutOff

    def _settle(self, page, longest):
        ok = self.rec.wait_quiet(page, 400, longest * 1000)
        return self.gate.wait_settled(page, 3 if ok else 1) and ok

    def _sum(self, v, words):
        return hash(frozenset((k, t) for k, t in words.items() if not self._moving(v, k)))

    @staticmethod
    def _moving(v, place):
        return any(place == m or place.startswith(m + " ") for m in v.places)

    def _steady(self, v, quick=False):
        """The words on the page once they no longer change. Places that keep changing by themselves (a
        clock, an advertisement, a show of pictures) are remembered, and not looked at any more."""
        last, same, changing = words_on(v.page), 0, {}
        for i in range(10):
            v.page.wait_for_timeout(350)
            now = words_on(v.page)
            moved = {k for k in last.keys() | now.keys() if last.get(k) != now.get(k) and not self._moving(v, k)}
            last = now
            for k in moved:
                changing[k] = changing.get(k, 0) + 1
            same = 0 if moved else same + 1
            if same >= 2 and i >= 3 or quick and same:
                break
        for k, n in changing.items():              # twice or more in one place: it moves by itself
            if n >= 2:
                v.places.add(k)
        v.texts.update(t for k, t in last.items())
        return last

    # ------------------------------------------------------------------ what a page names and shows
    def _gather(self, v, found):
        here = v.page.url
        for x in found.links:
            if x["rel"] and re.search(r"\blogout\b", x["rel"]):
                continue
            self.offer(x["url"], here if here.startswith("http") else v.address, "link", v.job["depth"] + 1)

    def _take_counted(self):
        """Files the gate held back, wherever that was, go on the list of files."""
        rows = self.gate.counted[self.counted_seen:]
        self.counted_seen += len(rows)
        for r in rows:
            if r["reason"].startswith("the site sent a file") or self._saved(r["address"]):
                continue                           # it is here already
            if r.get("method", "GET") != "GET":
                self.jobs.leave(r["page"], r["label"] or "a file", "the site makes this file only when asked in a way that could change something", r["address"])
            elif r["kind"] in MEDIA and not self._is_plain_file(r):
                self.jobs.leave(r["page"], "a video or sound", "it is sent in pieces, and the pieces could not all be had here", r["address"])
            else:
                self.jobs.add("file", r["address"], r["page"], "press", 0, kind=r["kind"], counted=True)

    def _is_plain_file(self, r):
        return r["kind"] != "stream" and not re.search(r"(?:seg|frag|chunk|init|part)[-_]?\w*\d*\.\w+$", urlsplit(r["address"]).path, re.I)

    def _scroll(self, v):
        """All the way down, a screen at a time, so that everything that loads on being seen loads. The end
        is only believed after a few tries: some lists need a moment, or a small move back."""
        end, still, tall, was = time.monotonic() + self.set.scroll_seconds, 0, 0, -1
        for n in range(self.set.scrolls):
            self._pulse(v)
            left, height, at = 0, 0, 0
            for _, f in frames_of(v.page):
                got = ask(f, SCROLL_JS, "nudge" if still == 2 else "down")
                if got:
                    left, height, at = left + got[0], height + got[1], at + got[2]
            v.page.wait_for_timeout(90)
            if not left or still:
                self.rec.wait_quiet(v.page, 150, 5000 if not v.restless else 600)
            still = 0 if left and at != was or height > tall else still + 1
            tall, was = max(tall, height), at
            if n > 0 and still == 0 and n % 40 == 0:
                self.jobs.renew(v.job)
            if still >= 4 or n == 0 and not left and v.restless:
                break
            if time.monotonic() > end:
                self.jobs.leave(v.address, "a long page", "it was not followed to its end, because it took too long", v.address)
                break
        else:
            self.jobs.leave(v.address, "a long page", "it went on without end", v.address)
        for _, f in frames_of(v.page):
            ask(f, SCROLL_JS, "top")
        v.scrolled = True
        self.rec.wait_quiet(v.page, 300, 5000 if not v.restless else 600)
        v.before = self._steady(v, quick=True)
        v.at_rest[()] = self._sum(v, v.before)

    def _other_sizes(self, v, found):
        """The same pictures in the sizes another screen would ask for."""
        n = 0
        for u in dict.fromkeys(found.sizes):
            if n >= 120 or not u.startswith("http") or kind_of(u) or self._saved(u) or not (self.where.same_owner(u) or self._used_by_site(u)):
                continue
            n += 1
            self._pulse(v)
            quiet(self.rec.fetch_whole, u, {"referer": v.page.url}, v.page.url, "image")

    def _media(self, v, found):
        """Start every player for a moment, so that it asks for its file. What counts toward the allowance is
        held then; the page is opened once more and may have it, paid for from the allowance."""
        page = v.page
        self._play(page, found.players)
        held = list(dict.fromkeys((k, u) for k, u, m in self.gate.held_on.get(page, []) if k in MEDIA and m == "GET"))
        if not held:
            return
        if self.on_media:
            self.on_media(self, page, v.address, held)
            return self._reset(v)
        let = {"folders": set(), "addresses": [], "have": self._saved}
        self.gate.letting[page] = let
        try:
            if self._open(v) is not None:
                return None
            self._play(page, max(1, controls_on(page).players), 8000)
            self.rec.wait_quiet(page, 800, 60000)
        finally:
            self.gate.letting.pop(page, None)
            for u in let["addresses"]:
                self.gate.expect_file(u, False)
        for u in let["addresses"]:
            if self._saved(u):
                self.jobs.add("file", u, v.address, "player", 0, "done")
        return self._scroll(v) if v.scrolled else None

    def _play(self, page, players, ms=2500):
        if players:
            for _, f in frames_of(page):
                ask(f, PLAY_JS, ms, seconds=ms / 1000 + 10)
            self.rec.wait_quiet(page, 300, 10000)

    # ---- parameters that change by themselves
    def _compare(self, v, asked):
        """Two loads of one page ask for the same things; a parameter that differs says nothing."""
        before = self.learned.get(v.address)
        if before is not None:
            self.rec.compare_loads(before, asked)
            self.learned[family(v.address)] = self.learned.get(family(v.address), 0) + 1
            del self.learned[v.address]
            v.compared = True
        elif not v.compared:
            self.learned[v.address] = asked

    def _volatile(self, v):
        asked = self.learned.get(v.address)
        page = page_name(v.address)
        if asked and self.learned.get(family(v.address), 0) < 2 and any(
                (b or "?" in a) and page_name(a) != page for _, a, b, *_ in asked):
            self._open(v)
        self.learned.pop(v.address, None)

    # ------------------------------------------------------------------ the controls of a page
    def _controls(self, v):
        done = self.jobs.pressed(page_name(v.address))
        found = controls_on(v.page)
        todo = deque()
        self._line_up(v, found.controls, (), 1, None, todo, done)
        v.links = found.links
        todo.extend(self._app_links(v, done))
        v.end = time.monotonic() + self.set.seconds_per_page
        top, reasons = None, {}
        while todo:
            step = todo.popleft()
            if top is not None and step.top is not top:
                self.jobs.note_control(page_name(v.address), top.name, "done")      # with everything behind it
            top = step.top
            c = step.control
            why = self._not_worth(v, step)
            if not why:
                self._pulse(v)
                self.jobs.renew(v.job)
                try:
                    why = self._use(v, step, todo)
                except Error as e:
                    if v.page.is_closed():
                        raise
                    why = f"it could not be used ({str(e).strip().splitlines()[0][:80]})"
                    v.state = None
            if v.more_links:                       # now it is known that the site opens its links itself
                v.more_links = False
                todo.extend(self._app_links(v, done))
            if why:
                reasons.setdefault(why, []).append(c.label or c.kind)
        if top is not None:
            self.jobs.note_control(page_name(v.address), top.name, "done")
        for why, labels in reasons.items():
            if why != "-":
                self.jobs.leave(v.address, ", ".join(dict.fromkeys(x[:40] for x in labels[:8])) + (" ..." if len(labels) > 8 else ""), why, times=len(labels))

    def _line_up(self, v, controls, chain, depth, top, todo, done=(), front=False):
        """Put controls that were not seen on this page before on its list."""
        fresh = []
        for c in controls:
            if c.name in v.known:
                continue
            v.known.add(c.name)
            if c.off or c.chosen or c.name in done:
                continue
            fresh.append(Step(c, chain, depth, top or c))
        fresh.sort(key=lambda s: s.control.do == "hover")
        todo.extendleft(reversed(fresh)) if front else todo.extend(fresh)
        return len(fresh)

    def _app_links(self, v, done):
        """Does the site's script open its links itself, without loading a page? Then what it asks for on the
        way may differ from what the page asks for when it is opened directly, so each link is used once."""
        kind, out, families = family(v.address), [], set()
        if self.in_app.get(kind) is False or len([k for k, x in self.in_app.items() if x is False]) >= 5 and True not in self.in_app.values():
            return out
        for x in v.links:
            if not x["shown"] or x["target"] == "_blank" or x["download"] or not self.where.inside(x["url"]) or looks_like_file(x["url"]):
                continue
            to = page_name(x["url"])
            if to == page_name(v.address) or to in self.walked or family(to) in families and self.in_app.get(kind) is None:
                continue
            if not self.gate.address_ok(x["url"])[0] or self.where.extra(x["url"]) or DOWNLOADISH.search(x["url"]):
                continue
            families.add(family(to))
            c = Control(x["css"], x["shape"], x["label"], "link", "press", x["frame"], at=x["url"])
            if c.name not in done:
                out.append(Step(c, (), 1, c))
        return out[:self.set.links_in_app if self.in_app.get(kind) else 2]

    def _not_worth(self, v, step):
        """Why a control is left alone, or ""."""
        c = step.control
        if c.kind == "link" and c.at:
            kind = family(v.address)
            if self.in_app.get(kind) is False or page_name(c.at) in self.walked:
                return "-"
            if v.app_links >= self.set.links_in_app:
                return "-"
            return "" if time.monotonic() < v.end else "-"
        if time.monotonic() > v.end:
            return "there was no time left for this page"
        if v.presses >= self.set.controls_per_page:
            return "there are too many controls on this page"
        if c.do == "hover":
            if v.hovers >= self.set.hovers:
                return "there are too many places to point at on this page"
        gave, nothing = self.tally.get(c.looks, (0, 0))
        if nothing >= (4 if gave else 2):
            return "the same control gave nothing new before"
        gave, nothing = self.tally.get("row|" + c.do + c.frame + re.sub(r"\d+", "0", c.shape), (0, 0))
        if nothing >= 8 and not gave:
            return "others just like it gave nothing"
        return ""

    # ---- going back to where a control can be used
    def _reset(self, v):
        """The page as it is when freshly opened."""
        trouble = self._open(v)
        if trouble is not None:
            if trouble.kind == "sign-in":
                raise SignInNeeded(trouble.why)
            if trouble.kind in ("busy", "error"):
                raise Error(trouble.why)
        return True

    def _go_to(self, v, chain):
        """Bring the page into the state after these steps."""
        if v.state == chain:
            return True
        if v.state != ():
            self._reset(v)
        for i, (c, value, times) in enumerate(chain):
            for _ in range(times):
                if self._act(v, c, value, chain[:i], again=True) is None:
                    v.state = None
                    return False
        v.state = chain
        v.at_rest[chain] = self._sum(v, words_on(v.page))
        return True

    # ---- one press
    def _handle(self, v, c):
        """The control on the page as it is now, or None."""
        def look(css):
            f = dict(frames_of(v.page)).get(c.frame)
            if f is None:
                return None
            spot = f.locator(css).first
            return quiet(spot.element_handle, timeout=700) if quiet(spot.count) else None
        usable = lambda h: h if h is not None and quiet(h.is_visible) and quiet(h.is_enabled) else None  # noqa: E731
        h = usable(look(c.css))
        if h is not None and (c.toggles or quiet(h.evaluate, LABEL_JS) == c.label):
            return h
        now = controls_on(v.page)                  # it has moved: the one with the same words, if there is only one
        same = [x for x in now.controls if x.do == c.do and x.frame == c.frame and x.label == c.label and x.looks == c.looks]
        if len(same) == 1:
            c.css = same[0].css
            return usable(look(c.css))
        return h if h is not None and (not c.label or MORE.search(c.label)) else None

    def _act(self, v, c, value=None, chain=(), again=False):
        """Do one thing with one control, and see what comes of it. Returns the dictionary "changed" (see the
        top), or None when it could not be done or may not be."""
        page = v.page
        h = self._handle(v, c)
        if h is None and v.state == ():            # it may appear only further down
            for _, f in frames_of(page):
                for _ in range(12):
                    ask(f, SCROLL_JS, "down")
            page.wait_for_timeout(300)
            h = self._handle(v, c)
        if h is None:
            return None
        about = self.gate.describe(h)
        about["page"] = page.url
        ok, why = (True, "") if c.do == "hover" else self.gate.may_press(about)
        self.refusal = "" if ok else "not pressed, because " + why
        if not ok:
            return None
        control = {"css": c.css, "frame": c.frame, "do": c.do}
        if value is not None:
            control["value"] = value
        if chain:
            control["after"] = [{"css": k.css, "frame": k.frame, "do": k.do, **({"value": x} if x is not None else {}),
                                 **({"times": n} if n > 1 else {})} for k, x, n in chain]
        before, was, visit = words_on(page), page.url, self.rec.visits.get(page)
        last = self.store.one("SELECT max(id) FROM exchanges") or 0
        self.strays = [p for p in self.strays if not p.is_closed() and p not in self.tabs]
        number = self.rec.note_press(page, control, c.label)
        changed, state = {}, "failed"
        try:
            try:
                if c.do == "hover":
                    h.hover(timeout=3000)
                elif c.do == "choose":
                    h.select_option(value, timeout=3000)
                else:
                    try:
                        h.click(timeout=3000, no_wait_after=True)
                    except Error as e:
                        if "intercepts pointer events" not in str(e) and "Timeout" not in str(e):
                            raise
                        if not quiet(h.is_visible) or not quiet(h.is_enabled):
                            raise
                        h.evaluate("e => e.click()")       # something lies over it (a cookie notice, a banner)
                state = "nothing"
            except Error:
                return None
            after = self._after(v, visit)
            new_page = self.rec.visits.get(page) != visit
            window = self._windows(v)
            if window:
                changed["window"] = window
            if page_name(page.url) != page_name(was):
                changed["address"] = page_name(page.url)
            answers = self.store.one(
                "SELECT count(DISTINCT e.body) FROM exchanges e WHERE e.id>? AND e.press=? AND e.body IS NOT NULL AND e.status<400 "
                "AND NOT EXISTS(SELECT 1 FROM exchanges x WHERE x.body=e.body AND x.id<=?)", (last, number, last))
            if answers:
                changed["answers"] = answers
            texts = [t for k, t in after.items() if t not in v.texts and not self._moving(v, k)]
            if texts:
                changed["texts"] = [t for t in dict.fromkeys(texts) if not t.startswith("picture ")][:8]
            v.texts.update(texts)
            c.found = [t for t in texts if hash(t) not in self.site_words]
            self.site_words.update(map(hash, texts))
            c.moved = self._sum(v, before) != self._sum(v, after)
            c.sum, c.new_page = self._sum(v, after), new_page
            if changed or c.moved:
                state = "done"
            if again and state == "done":
                state = "again"
        finally:
            press = self.rec.press_done(number, changed, state)
        if press is not None and press.would_change:
            changed["held"] = True
            self.store.update_press(number, changed)
        return changed

    def _after(self, v, visit):
        """Wait until a press has had its effect. Returns the words on the page."""
        page, start = v.page, time.monotonic()
        longest = 2.5 if v.restless else 12
        page.wait_for_timeout(150)
        while time.monotonic() - start < longest:
            busy = self.rec.busy.get(page)
            if not busy and time.monotonic() - max(start, self.rec.last_busy.get(page, 0)) > 0.3:
                break
            page.wait_for_timeout(60)
        if self.rec.visits.get(page) != visit:
            quiet(page.wait_for_load_state, "load", timeout=30000)
            self._settle(page, 10)
        last = words_on(page)
        for _ in range(8):
            page.wait_for_timeout(130)
            now = words_on(page)
            if self._sum(v, now) == self._sum(v, last) and not self.rec.busy.get(page):
                break
            last = now
        return now

    def _windows(self, v):
        """A window that a press opened: its address goes on the list, and it is closed again."""
        out = ""
        for p in [p for p in self.strays if p not in self.tabs]:
            if p.is_closed():
                self.strays.remove(p)
                continue
            if quiet(p.opener) != v.page:
                continue
            self.strays.remove(p)
            quiet(p.wait_for_load_state, "load", timeout=20000)
            self.rec.wait_quiet(p, 300, 10000)
            if p.url.startswith("http"):
                out = page_name(p.url)
                found = controls_on(p)
                if self.where.inside(p.url) and what_is_wrong(found, p.url, p.url, 0) is None:
                    self.rec.on_page(p.url, found.title, "press", v.address)
                self.offer(p.url, v.address, "window", v.job["depth"] + 1)
            self._leave(p, close=True)
        return out

    def _close_strays(self, page):
        for p in [p for p in self.strays if p not in self.tabs and not p.is_closed()]:
            if quiet(p.opener) == page:
                self._leave(p, close=True)
        self.strays = [p for p in self.strays if not p.is_closed() and p not in self.tabs]

    # ---- one control, as often as it is worth
    def _use(self, v, step, todo):
        """Use a control and follow up what it gives. Returns why it was not used, or ""."""
        c = step.control
        if c.kind == "tab" and step.chain == () and v.state and len(v.state) < 6 and all(k.kind == "tab" and k.frame == c.frame for k, _, _ in v.state):
            step.chain = v.state                   # from one tab straight to the next
        if not self._go_to(v, step.chain):
            return "what leads to it could not be repeated"
        if c.do == "choose":
            return self._choose(v, step, todo)
        v.presses += 1
        v.hovers += c.do == "hover"
        first = self._act(v, c, None, step.chain)
        if first is None:
            return self.refusal or "it could not be used"
        if c.kind == "link" and c.at:
            return self._used_link(v, c)
        self._judge(c, first)
        if self._gone(v, c, first):
            return ""
        chain = (*step.chain, (c, None, 1))
        self._where_now(v, c, chain)
        times, last, dull, number = 1, first, 0, re.fullmatch(r"\d{1,4}", c.label or "")
        if number:
            return self._numbers(v, step, todo)
        going_on = bool(MORE.search(c.label or "") or BACK.search(c.label or "")) and c.do == "press"
        new = self._what_appeared(v, step, chain, todo) if not going_on else 0
        if c.do == "hover":
            quiet(v.page.mouse.move, 0, 0)
            if c.moved and not new:
                v.page.wait_for_timeout(150)
                self._where_now(v, c, chain, look=True)
            return ""
        if new or not c.moved or first.get("held"):
            return ""
        if v.state == step.chain:                  # it closed what was open
            return ""
        # once more: either it closes again what it opened, or it goes on to the next one
        date = CALENDAR.search(c.label or "") or any(MONTH_YEAR.search(t) for t in first.get("texts") or ())
        most = self.set.dates if date else self.set.more
        while times < most and time.monotonic() < v.end:
            self._pulse(v)
            if times % 10 == 0:
                self.jobs.renew(v.job)
            last = self._act(v, c, None, (*step.chain, (c, None, times)))
            if last is None:                       # it is gone, or switched off: the end
                break
            times += 1
            v.presses += 0 if going_on else 1
            chain = (*step.chain, (c, None, times))
            if self._gone(v, c, last):
                return ""
            self._where_now(v, c, chain)
            if last.get("held") or v.state == step.chain and not going_on:
                break
            dull = 0 if last.get("answers") or c.found else dull + 1
            if dull >= 2 or c.toggles or not c.moved:
                break
        else:
            if times > 1:
                self.jobs.leave(v.address, c.label[:60] or c.kind, "it goes on without end; the first ones are saved" if date else
                                "it was followed as far as the limit allows", times=times)
        if times > 1 and v.state is not None:
            self._what_appeared(v, step, v.state, todo)
        return ""

    def _judge(self, c, changed):
        """Keep count of controls that gave something, here and on other pages."""
        good = bool(changed.get("answers") or changed.get("window") or changed.get("address") or c.found)
        for name in (c.looks, "row|" + c.do + c.frame + re.sub(r"\d+", "0", c.shape)):
            gave, nothing = self.tally.get(name, (0, 0))
            self.tally[name] = (gave + 1, 0) if good else (gave, nothing + 1)

    def _gone(self, v, c, changed):
        """Did the press lead to another page?"""
        if not changed.get("address"):
            return False
        self.offer(v.page.url, v.address, "press", v.job["depth"] + 1)
        self._gather(v, controls_on(v.page))
        v.state = None
        return True

    def _where_now(self, v, c, chain, look=False):
        """Which known state is the page in after a press?"""
        now = self._sum(v, words_on(v.page)) if look else c.sum
        if c.new_page:
            v.at_rest = {}                         # a new document: nothing of before can be relied on
        for state, was in v.at_rest.items():
            if was == now:
                v.state = state
                return
        v.state = chain
        v.at_rest[chain] = now

    def _what_appeared(self, v, step, chain, todo):
        """Controls and links that were not there before the press."""
        found = controls_on(v.page)
        self._gather(v, found)
        if step.depth >= self.set.depth:
            return 0
        controls = found.controls
        if step.control.do == "choose" or step.control.kind in ("checkbox", "radio", "switch"):
            kept = [x for x in controls if not (re.fullmatch(r"\d{1,4}", x.label) or MORE.search(x.label) or BACK.search(x.label))]
            if any(x.name not in v.known for x in controls if x not in kept):
                self.jobs.leave(v.address, step.control.label[:60], "further pages of a filtered list")
            for x in controls:
                v.known.add(x.name) if x not in kept else None
            controls = kept
        return self._line_up(v, controls, chain, step.depth + 1, step.top, todo, front=True)

    def _numbers(self, v, step, todo):
        """Page numbers: 2, 3, 4 ... one after the other, also those that only appear on the way."""
        c, at = step.control, int(step.control.label)
        chain = v.state if v.state is not None else (*step.chain, (c, None, 1))
        for n in range(at + 1, at + self.set.more):
            if time.monotonic() > v.end:
                return "there was no time left for this page"
            self._what_appeared(v, step, chain, todo)
            row = [x for x in controls_on(v.page).controls if x.label == str(n) and x.kind == c.kind and x.frame == c.frame and x.do == "press"
                   and x.shape == c.shape and not x.off]
            if not row:
                break
            x = row[0]
            v.known.add(x.name)
            self._drop(todo, x)
            got = self._act(v, x, None, chain)
            if got is None or self._gone(v, x, got):
                break
            chain = (*chain, (x, None, 1))
            self._where_now(v, x, chain)
            v.state = chain
            if not (got.get("answers") or x.found or x.moved):
                break
        else:
            self.jobs.leave(v.address, "page numbers", "they were followed as far as the limit allows", times=self.set.more)
        return ""

    @staticmethod
    def _drop(todo, control):
        for s in [s for s in todo if s.control.label == control.label and s.control.shape == control.shape and s.control.frame == control.frame]:
            todo.remove(s)

    def _choose(self, v, step, todo):
        """Each single value of a list once; never combinations, which would only show the same things again."""
        c, nothing = step.control, 0
        values = [x for x in c.values if x != c.at]
        for n, value in enumerate(values):
            if n >= self.set.values or time.monotonic() > v.end:
                self.jobs.leave(v.address, c.label[:60], "not every value of this list was chosen", times=len(values) - n)
                break
            self._pulse(v)
            v.presses += 1
            got = self._act(v, c, value, step.chain)
            if got is None:
                return self.refusal or "it could not be used"
            chain = (*step.chain, (c, value, 1))
            if self._gone(v, c, got):
                if not self._go_to(v, step.chain):
                    return "what leads to it could not be repeated"
                continue
            self._what_appeared(v, Step(c, step.chain, self.set.depth - 1, step.top), chain, todo) if c.moved else None
            nothing = 0 if got.get("answers") or c.found else nothing + 1
            v.state = chain
            if got.get("held") or nothing >= 5:
                break
        got = self._act(v, c, c.at, step.chain, again=True) if values else {}
        v.state = None
        if got is not None and values:
            self._where_now(v, c, None, look=True)
        return ""

    def _used_link(self, v, c):
        """A link was pressed. Did the site's script open it itself?"""
        kind = family(v.address)
        v.app_links += 1
        self.walked.add(page_name(c.at))
        inside = v.page.url
        if c.new_page or not inside.startswith("http"):
            if self.in_app.get(kind) is None:
                self.in_app[kind] = False
        elif page_name(inside) != page_name(v.address):
            first = not self.in_app.get(kind)
            self.in_app[kind] = True
            self.offer(inside, v.address, "in-app", v.job["depth"] + 1)
            found = controls_on(v.page)
            self._gather(v, found)
            if first:                              # now it is known: the other links of this page as well
                v.more_links = True
        v.state = None
        return ""

    # ------------------------------------------------------------------ the lists for the report
    def _keep_lists(self):
        self._take_counted()
        for r in self.gate.report()["refused"]:
            self.jobs.leave(r["page"], r["label"][:120], "not pressed, because " + r["reason"] if r["category"] == "control" else r["reason"], times=r["times"])

    def report(self):
        """What was done and what was not. Everything in it is ready to show."""
        pages = {s: self.jobs.count(s, "page") for s in ("done", "todo", "failed", "skipped")}
        files = {s: self.jobs.count(s, "file") for s in ("done", "todo", "failed")}
        return {"pages": pages, "files": files, "presses": self.store.one("SELECT count(*) FROM presses WHERE state<>'again'"),
                "requests": self.traffic.asked if self.traffic else None, "slowed": self.traffic.slowed if self.traffic else 0,
                "failed": [{k: r[k] for k in ("kind", "address", "reason", "source")} for r in self.jobs.rows("state='failed'")],
                "waiting": [{k: r[k] for k in ("kind", "address", "reason")} for r in self.jobs.rows("state='todo'")],
                "not_tried": self.jobs.left()}


# ---------------------------------------------------------------- the command

def capture(args):
    import signal

    from playwright.sync_api import sync_playwright

    from .recorder import Recorder, recording_options
    from .store import Store
    from .wire import launch_browser
    start = args.address if "://" in args.address else "https://" + args.address
    settings = Settings(max_pages=args.max_pages, at_once=args.at_once, per_minute=args.per_minute, seconds_per_page=args.seconds_per_page)
    door = Door(args.user or "", args.password or "", args.login_url or "") if args.user or args.login_url else None
    if door and door.user and not door.password:
        import getpass
        door.password = getpass.getpass("Password: ")
    host = re.sub(r"[^a-z0-9.-]", "_", (urlsplit(start).hostname or "site").lower())
    books = private_dir() / "allowance"
    books.mkdir(parents=True, exist_ok=True)
    began = time.monotonic()
    with Store(args.out) as store, sync_playwright() as pw:
        ledger = Ledger(books / f"{host}.sqlite", limit=args.downloads, period=args.per)
        browser = launch_browser(pw, headless=not args.headed)
        context = browser.new_context(**recording_options(ignore_https_errors=args.any_certificate))
        gate = make_gate(context, ledger, args.never or None)
        traffic = Traffic(store, settings.per_minute, settings.connections)
        rec = Recorder(context, store, gate, verify=not args.any_certificate, manners=traffic)
        for host in args.also or ():
            store.set_meta("explorer_hosts", ((store.get_meta("explorer_hosts") or "") + " " + host).strip())
        e = Explorer(context, store, rec, gate, start, settings, door)

        def halt(*_):
            if e.stop:
                raise KeyboardInterrupt
            print("\nStopping after the present step. (Once more: at once.)", flush=True)
            e.stop = True
        for name in ("SIGINT", "SIGTERM"):
            quiet(lambda n=name: signal.signal(getattr(signal, n), halt))
        print(f"Saving {start} into {store.save}", flush=True)
        out = Outcome(5, "Stopped.")
        try:
            out = e.run()
        finally:
            not_clean = rec.close()
            report = e.report()
            quiet(context.close)
            quiet(browser.close)
            ledger.close()
        for line in in_words(report, store, not_clean, time.monotonic() - began, settings):
            print(line)
        if out.why:
            print(out.why)
        return out.code


def in_words(report, store, not_clean, seconds, settings):
    """The end of a capture, for the person."""
    n, pages, files = store.counts(), report["pages"], report["files"]
    yield (f"\nSaved {pages['done']} pages and {files['done']} files: {n['exchanges']} answers of the site, {n['bytes'] / 1e6:.1f} MB, "
           f"{report['presses']} presses, in {seconds / 60:.0f} minutes.")
    if pages["todo"]:
        yield f"{pages['todo']} more pages are waiting" + (f" (the limit is {settings.max_pages} pages; --max-pages changes it)."
                                                          if pages["done"] + pages["failed"] >= settings.max_pages else ".")
    if report["slowed"]:
        yield f"The site asked us to slow down {report['slowed']} times, and we did."
    lost = store.losses()
    if lost:
        yield "Not saved:"
        for x in lost[:100]:
            yield f"  {x['address']} - {x['reason']}"
        if len(lost) > 100:
            yield f"  ... and {len(lost) - 100} more (see the report)"
    groups = {}
    for x in report["not_tried"]:
        groups.setdefault(x["reason"], []).append(x)
    if groups:
        yield "Left alone:"
        for why, some in sorted(groups.items(), key=lambda g: -len(g[1]))[:25]:
            names = list(dict.fromkeys((x["address"] or x["what"] if x["what"] in ("a link", "a file") else x["what"]) for x in some))
            yield f"  {why}: {', '.join(names[:4])}" + (f" and {len(names) - 4} more" if len(names) > 4 else "")
    for address, what in not_clean:
        yield f"Warning: {address} still holds a sign-in value ({what}). Do not share this copy."


def register_cli(subparsers):
    p = subparsers.add_parser("capture", help="save a whole site by itself")
    p.add_argument("address", metavar="URL", help="where to start")
    p.add_argument("--out", metavar="DIR", required=True, help="the folder to save into; the same folder again carries on")
    p.add_argument("--max-pages", type=int, default=Settings.max_pages, metavar="N", help="open at most this many pages (default %(default)s)")
    p.add_argument("--user", metavar="U", help="the name or email address to sign in with")
    p.add_argument("--password", metavar="P", help="the password (asked for when left out)")
    p.add_argument("--login-url", metavar="L", help="the address of the sign-in page")
    p.add_argument("--headed", action="store_true", help="show the browser window")
    p.add_argument("--at-once", type=int, default=Settings.at_once, metavar="N", help="pages open at the same time (default %(default)s)")
    p.add_argument("--per-minute", type=int, default=Settings.per_minute, metavar="N",
                   help="ask the site for at most this many pages and data a minute (default %(default)s)")
    p.add_argument("--seconds-per-page", type=int, default=Settings.seconds_per_page, metavar="N",
                   help="how long to try the buttons of one page (default %(default)s)")
    p.add_argument("--also", action="append", metavar="HOST", help="another host name that is part of the site")
    p.add_argument("--downloads", type=int, metavar="N", help="how many counted downloads the account allows (0: no limit)")
    p.add_argument("--per", metavar="PERIOD", help="for each day, week, month, or a number of hours like 24h")
    p.add_argument("--never", action="append", metavar="WORDS", help="never press a control that says this")
    p.add_argument("--any-certificate", action="store_true", help="accept a home-made certificate")
    p.set_defaults(run=capture)
