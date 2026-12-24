"""The bookkeeping behind the explorer: how fast the site is asked, which addresses are worth opening,
and the list of things to do, kept in the copy's own database so a stopped run carries on.

    Traffic(store, per_minute=240, at_once=6)    manners for the recorder: keeps the pace down, waits as
                                                 long as a busy site says, asks for a picture only once
        .paused_for(address)                     seconds until this site may be asked again
    Addresses(start)                             .inside(address)  part of this site?
                                                 .extra(address)   why an address of a filtered or sorted
                                                                   list is not worth opening, or ""
    Jobs(store, run)                             the list of things to do; see the class
    together(context, functions)                 run several functions at once in one Playwright context
"""
import asyncio
import email.utils
import hashlib
import json
import re
import time
from urllib.parse import parse_qsl, urlsplit

import greenlet

from . import canon
from .gate import kind_of
from .store import page_name
from .wire import header


def together(context, functions):
    """Run functions at the same time, each doing ordinary Playwright calls. While one waits for the
    browser the others go on; only one runs at any moment, so there is never more than one writer."""
    left, done, wrong = [len(functions)], asyncio.Event(), []

    def body(fn):
        try:
            fn()
        except BaseException as e:                 # noqa: B036 - handed on below
            wrong.append(e)
        left[0] -= 1
        if not left[0]:
            done.set()

    async def go():
        loop = asyncio.get_running_loop()
        for fn in functions:
            loop.call_soon(greenlet.greenlet(lambda fn=fn: body(fn), parent=context._dispatcher_fiber).switch)
        await done.wait()
    context._sync(go())
    if wrong:
        raise wrong[0]


# ---------------------------------------------------------------- how fast

SMALL = {"image", "stylesheet", "script", "font", "manifest", "texttrack"}      # the parts a page is made of


class Traffic:
    """Keeps a paid account from being slowed down or closed. per_minute: pages and data asked for in a
    minute (a picture or script counts as a quarter). at_once: requests under way at one site."""
    LONGEST = 45                                   # a longer "come back later" is left to the list of jobs

    def __init__(self, store, per_minute=240, at_once=6, clock=time.monotonic):
        self.store, self.per_minute, self.at_once, self.clock = store, per_minute, at_once, clock
        self.credit, self.last = min(per_minute, 40), clock()
        self.open, self.until, self.kept = {}, {}, {}
        self.asked = self.saved_asking = self.slowed = 0
        self.bytes = 0

    @staticmethod
    def host(address):
        return urlsplit(address).netloc.lower()

    def paused_for(self, address):
        return max(0, self.until.get(self.host(address), 0) - self.clock())

    def before(self, asked, pause):
        ready = self._have(asked)
        if ready is not None:
            self.saved_asking += 1
            return ready
        host, cost = self.host(asked.address), 0.25 if asked.resource_type in SMALL else 1
        while True:
            now = self.clock()
            self.credit = min(max(self.per_minute / 6, 10), self.credit + (now - self.last) * self.per_minute / 60)
            self.last = now
            stop = self.until.get(host, 0) - now
            if stop > self.LONGEST:                # the site is left alone; the page is opened again later
                return 429, [("retry-after", str(int(stop) + 1)), ("content-type", "text/plain")], b"The site is being given a rest."
            if stop <= 0 and self.open.get(host, 0) < self.at_once and self.credit >= cost:
                break
            pause(min(max(stop, 0.03), 0.5))
        self.credit -= cost
        self.open[host] = self.open.get(host, 0) + 1
        self.asked += 1
        return None

    def done(self, asked):
        host = self.host(asked.address)
        self.open[host] = max(0, self.open.get(host, 1) - 1)

    def after(self, asked, status, headers, body, sha):
        host = self.host(asked.address)
        self.bytes += len(body or b"")
        if status == 429 or status == 503 and header(headers, "retry-after"):
            tries = asked.__dict__["busy_tries"] = asked.__dict__.get("busy_tries", 0) + 1
            wait = retry_after(header(headers, "retry-after"))
            wait = min(5 * 2 ** (tries - 1), 40) if wait is None else wait + 0.5
            self.until[host] = max(self.until.get(host, 0), self.clock() + wait)
            self.slowed += 1
            self.per_minute = max(20, self.per_minute * 0.6)
            self.at_once = max(1, self.at_once - 1)
            if wait <= self.LONGEST and tries <= 3 and asked.method in ("GET", "HEAD"):
                return wait
            return None
        if status == 200 and asked.method == "GET" and asked.resource_type in SMALL and body is not None:
            cache = header(headers, "cache-control").lower()
            if not re.search(r"no-store|no-cache|max-age=0", cache) and (
                    "max-age" in cache or header(headers, "etag") or header(headers, "last-modified") or header(headers, "expires")):
                self.kept[asked.address] = ([h for h in headers if h[0].lower() != "set-cookie"],
                                            hashlib.sha256(body).hexdigest(), asked.headers.get("origin"))
        return None

    def _have(self, asked):
        """A picture, style or script the site lets browsers keep is not asked for again in one run."""
        if asked.method != "GET" or asked.headers.get("range"):
            return None
        got = self.kept.get(asked.address)
        if got and asked.resource_type in SMALL and got[2] == asked.headers.get("origin"):
            try:
                return 200, got[0], self.store.read_body(got[1])
            except FileNotFoundError:              # it was cleaned of a sign-in value since
                del self.kept[asked.address]
        return None


def retry_after(value):
    """Seconds, from "120" or from a date. None when it says nothing."""
    value = (value or "").strip()
    if re.fullmatch(r"\d+(\.\d+)?", value):
        return float(value)
    try:
        return max(0.0, email.utils.parsedate_to_datetime(value).timestamp() - time.time())
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- which addresses

PAGE_PARAM = re.compile(r"^(?:page|p|pg|paged|page_?(?:no|num|number|index)|offset|start|skip|cursor|after|currentpage)$", re.I)
SORT_PARAM = re.compile(r"^(?:sort|sort_?by|order|order_?by|dir|direction|sort_?(?:order|dir)|per_?page|page_?size|limit|display|view_?as)$", re.I)
NO_MATTER = re.compile(r"^(?:utm_\w+|fbclid|gclid|mc_[ce]id|ref|referrer|igshid|_ga)$", re.I)
DATE_AT_END = re.compile(r"(?:19|20)\d\d[-/.]?(?:0?[1-9]|1[0-2])(?:[-/.]?(?:0?[1-9]|[12]\d|3[01]))?/?$")
FILE_EXT = re.compile(r"\.(?:txt|csv|tsv|json|xml|ics|vcf|vtt|srt|png|jpe?g|gif|webp|avif|svg|bmp|tiff?|ico|heic|woff2?|ttf|js|css|md|log)$", re.I)
TWO_PART = {"co", "com", "org", "net", "ac", "gov", "edu", "sch", "ltd", "me", "or", "ne", "go", "k12"}


def site_of(host):
    """The part of a host name one owner has: 'www.shop.co.uk' -> 'shop.co.uk'."""
    host = (host or "").lower().rstrip(".")
    parts = host.split(".")
    if len(parts) < 3 or re.fullmatch(r"[\d.]+|.*:.*", host):
        return host
    return ".".join(parts[-3:] if len(parts[-1]) == 2 and parts[-2] in TWO_PART else parts[-2:])


def family(address):
    """The address with its numbers taken out: pages that are probably made the same way."""
    p = urlsplit(address)
    path = "/".join("0" if re.fullmatch(r"\d+|[0-9a-f-]{16,}|\w*\d{3,}\w*", s) else re.sub(r"\d+", "0", s) for s in p.path.split("/"))
    names = sorted({k for k, _ in parse_qsl(p.query, True)})
    return f"{p.netloc}{path}" + ("?" + "&".join(names) if names else "") + ("#" if p.fragment else "")


class Addresses:
    MOST_DATES = 24                                # of one calendar whose pages have a date in their address

    def __init__(self, start, also=()):
        self.hosts = {h.lower() for h in also}
        self.add_host(start)
        self.seen, self.dates = {}, {}

    def add_host(self, address):
        host = (urlsplit(address).hostname or "").lower()
        self.hosts |= {host, "www." + host if not host.startswith("www.") else host[4:]}
        self.sites = {site_of(h) for h in self.hosts}

    def inside(self, address):
        return (urlsplit(address).hostname or "").lower() in self.hosts

    def same_owner(self, address):
        return site_of(urlsplit(address).hostname) in self.sites

    @staticmethod
    def _split(address):
        p = urlsplit(address)
        return p, frozenset((k, v) for k, v in parse_qsl(p.query, True) if not NO_MATTER.match(k))

    def learn(self, address):
        p, pairs = self._split(address)
        self.seen.setdefault((p.netloc, p.path), set()).add(pairs)

    def extra(self, address):
        """Lists are followed to their end in their own order, and each single filter is opened once.
        Everything else would be the same things again in another order."""
        p, pairs = self._split(address)
        known = self.seen.get((p.netloc, p.path), set())
        if pairs and len(known) > 1:
            sort = {x for x in pairs if SORT_PARAM.match(x[0]) and not x[1].isdigit() or re.match(r"(?i)per_?page|page_?size|limit", x[0])}
            if sort and pairs - sort in known:
                return "the same list, only sorted or shown another way"
            pages = {x for x in pairs if PAGE_PARAM.match(x[0])}
            rest = pairs - sort - pages
            if frozenset() in known and rest:
                names = {n for n, _ in rest}
                alone = {n for n in names if len({x for k in known for x in k if x[0] == n and {y[0] for y in k} == {n}}) > 0}
                if len(names) > 1 and len(alone) > 1:
                    return "several filters at once"
                several = len({x for k in known for x in k if x[0] in names}) > 1
                if pages and alone == names and several and not all(v in ("0", "1", "") for _, v in pages):
                    return "further pages of a filtered list"
        if DATE_AT_END.search(p.path) or any(DATE_AT_END.search(v) for _, v in pairs):
            dates = self.dates.setdefault(DATE_AT_END.sub("", p.path) + "?" + "&".join(sorted(n for n, _ in pairs)), set())
            if address not in dates and len(dates) >= self.MOST_DATES:
                return "a calendar without end"
            dates.add(address)
        return ""


# ---------------------------------------------------------------- what is to be done

class Jobs:
    """Pages to open and files to fetch. Each is a small state machine, written down at every step:
        todo      waiting (perhaps until a time)
        taken     a worker has it, until a time; when the program stops, it is todo again
        done      everything about it has been saved
        failed    could not be had; reason says why
        skipped   not worth opening, or not allowed; reason says why
    kind is "page" or "file"."""

    def __init__(self, store, run):
        self.store, self.run, self.raw = store, run, {}
        store.ensure_table("""
            CREATE TABLE IF NOT EXISTS explorer_jobs(
              id INTEGER PRIMARY KEY, kind TEXT, name TEXT, address TEXT, source TEXT, how TEXT, depth INTEGER,
              state TEXT, worker TEXT, until REAL, tries INTEGER, reason TEXT, more TEXT, UNIQUE(kind, name));
            CREATE INDEX IF NOT EXISTS explorer_jobs_state ON explorer_jobs(state, kind);
            CREATE TABLE IF NOT EXISTS explorer_controls(page TEXT, name TEXT, result TEXT, PRIMARY KEY(page, name));
            CREATE TABLE IF NOT EXISTS explorer_left(
              page TEXT, what TEXT, reason TEXT, address TEXT, times INTEGER, PRIMARY KEY(page, what, reason, address));
            CREATE INDEX IF NOT EXISTS explorer_ex_body ON exchanges(body);
            CREATE INDEX IF NOT EXISTS explorer_ex_press ON exchanges(press);
            CREATE INDEX IF NOT EXISTS explorer_ex_visit ON exchanges(visit);""")
        store.run("UPDATE explorer_jobs SET state='todo', worker='', until=0 WHERE state='taken'")

    @staticmethod
    def name(kind, address):
        return canon.canonical_key("GET", address) if kind == "file" else page_name(address)

    def add(self, what, address, source="", how="", depth=0, state="todo", reason="", **more):
        """Put something on the list; what is "page" or "file". True when it was not there yet. A fresh link to a file that is
        still waiting replaces the old one, which may have run out."""
        name = self.store.redact(self.name(what, address))
        cur = self.store.run("INSERT OR IGNORE INTO explorer_jobs(kind,name,address,source,how,depth,state,worker,until,tries,reason,more) "
                             "VALUES(?,?,?,?,?,?,?,'',0,0,?,?)", (what, name, address, source, how, depth, state, reason, json.dumps(more)))
        if cur.rowcount:
            self.raw[cur.lastrowid] = address
            return True
        row = self.get(what, address)
        if row and what == "file" and row["state"] == "todo":
            self.raw[row["id"]] = address
            self.store.run("UPDATE explorer_jobs SET address=? WHERE id=?", (address, row["id"]))
        return False

    def get(self, kind, address):
        got = self.store.rows("SELECT * FROM explorer_jobs WHERE kind=? AND name=?", (kind, self.store.redact(self.name(kind, address))))
        return dict(got[0]) if got else None

    def take(self, worker, pages=True, minutes=20):
        """The next thing to do, or None. Files first: their links may run out."""
        now = time.time()
        with self.store.lock:
            rows = self.store.rows("SELECT * FROM explorer_jobs WHERE (state='todo' AND until<=? OR state='taken' AND until<=?)"
                                   + ("" if pages else " AND kind='file'") + " ORDER BY kind, depth, id LIMIT 1", (now, now))
            if not rows:
                return None
            self.store.run("UPDATE explorer_jobs SET state='taken', worker=?, until=? WHERE id=?",
                           (f"{self.run}/{worker}", now + minutes * 60, rows[0]["id"]))
        job = dict(rows[0])
        job["address"], job["more"] = self.raw.get(job["id"], job["address"]), json.loads(job["more"] or "{}")
        return job

    def _set(self, job, state, reason="", until=0.0, tries=0):
        self.store.run("UPDATE explorer_jobs SET state=?, reason=?, until=?, tries=tries+?, worker='' WHERE id=?",
                       (state, reason, until, tries, job["id"]))

    def renew(self, job, minutes=20):
        self.store.run("UPDATE explorer_jobs SET until=? WHERE id=?", (time.time() + minutes * 60, job["id"]))

    def done(self, job, note=""):
        self._set(job, "done", note)

    def fail(self, job, reason):
        self._set(job, "failed", reason)

    def skip(self, job, reason):
        self._set(job, "skipped", reason)

    def later(self, job, reason, seconds=0, counts=True):
        self._set(job, "todo", reason, time.time() + seconds, int(counts))

    def count(self, state, kind=None):
        return self.store.one("SELECT count(*) FROM explorer_jobs WHERE state=?" + (" AND kind=?" if kind else ""),
                              (state, kind) if kind else (state,))

    def pages_opened(self):
        return self.store.one("SELECT count(*) FROM explorer_jobs WHERE kind='page' AND state IN ('taken','done','failed')")

    def next_in(self):
        """Seconds until something that has to wait may be tried again, or None when nothing waits."""
        t = self.store.one("SELECT min(until) FROM explorer_jobs WHERE state='todo'")
        return None if t is None else max(0.0, t - time.time())

    def rows(self, where="1", args=()):
        return [dict(r) for r in self.store.rows(f"SELECT * FROM explorer_jobs WHERE {where} ORDER BY id", args)]

    # ---- controls already used on a page, so that a page taken up again does not start over
    def pressed(self, page):
        return {r["name"]: r["result"] for r in self.store.rows("SELECT name, result FROM explorer_controls WHERE page=?", (page,))}

    def note_control(self, page, name, result):
        self.store.run("INSERT OR REPLACE INTO explorer_controls VALUES(?,?,?)", (page, name, result))

    # ---- what was not tried
    def leave(self, page, what, reason, address="", times=1):
        self.store.run("INSERT INTO explorer_left VALUES(?,?,?,?,?) ON CONFLICT(page, what, reason, address) DO UPDATE SET times=times+excluded.times",
                       (self.store.redact(page), what, reason, self.store.redact(address), times))

    def left(self):
        return [dict(r) for r in self.store.rows("SELECT * FROM explorer_left ORDER BY reason, page")]


def looks_like_file(address):
    """The kind of a file ("documents", "videos", ... or "small" for text and pictures), or ""."""
    return kind_of(address) or ("small" if FILE_EXT.search(urlsplit(address).path) else "")
