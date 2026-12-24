"""What is in a copy, what is not and why, in words anybody can read.

    write_report(store, ledger=None, limit=None, period=None) -> dict
                                            writes REPORT.html and REPORT.csv into the save folder. The
                                            recorder does this when it closes; do it again after anything
                                            that changes the copy. In the answer: "html" and "csv" (the
                                            paths) and everything collect() gives
    collect(store, ledger=None, ...) -> dict    the same facts without writing anything:
        pages       [{"address", "title", "how", "states"}]
        files       [{"kind", "name", "address", "page", "size"}]      each different file once
        not_saved   [{"group", "what", "address", "page", "why", "times", "partly"}]   groups: see GROUPS
        needs_live  [{"page", "label", "address", "why", "times"}]     what the safety gate refused
        estimate    see estimate()
        personal    see personal_data()
    in_words(facts) -> [line]               a short summary for the window

    estimate(store=None, ledger=None, files=None, limit=None, period=None) -> dict
                                            BEFORE downloading: how many counted files there are, how big,
                                            how long the allowance takes. files: [{"address", "kind",
                                            "label", "size"}], or left out: those the copy knows of.
        "files", "count", "by_kind", "known_size", "unknown_sizes", "limit", "period", "left_now",
        "periods" (how many days, weeks ... it takes; None without a limit), "words" [line]
    waiting_files(store) -> [{"address", "kind", "label", "page", "size"}]    counted files not saved yet

    save_gate(store, gate)                  keep the gate's lists in the copy (the recorder does it at checkpoints)
    save_proof(store, complete, words=[])   keep what the check with the network cut said, for the report
    remember_person(store, name="", email="")   who is signed in, if the program was told. Kept in the
                                            private folder on this computer, never in the copy
    saw_sign_in(store, body, content_type)  the same, taken from a sign-in form that was sent
    personal_data(store) -> {"mine": [{"what", "value", "masked", "sure", "pages", "data"}], "others": [...], "not_cleaned": [...]}
                                            where the signed-in person's name and email can be seen
The files written into the save folder never spell the person's name or email out: they are shared with it.
"""
import csv
import html
import io
import json
import math
import os
import re
import shutil
import time
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from . import canon, search
from .gate import DOWNLOADISH, FILE_PARAM, PAGE_EXT, address_writes, clean_address, kind_of
from .store import FOLDER, Store, page_name
from .wire import header, quiet

HTML_NAME, CSV_NAME = "REPORT.html", "REPORT.csv"

_TABLE = """CREATE TABLE IF NOT EXISTS report_gate(
  key TEXT, list TEXT, kind TEXT, page TEXT, label TEXT, reason TEXT, category TEXT, cause TEXT, method TEXT, address TEXT,
  find TEXT, times INTEGER, PRIMARY KEY(list, key, page, label, find, reason));"""

# group -> (heading, what it means)
GROUPS = {
    "refused": ("Refused by the site", "The site would not show these to your account."),
    "gone": ("Not on the site any more", "The site itself says that these do not exist. Links to them are broken on the live site too."),
    "expired": ("The address had run out", "The site gives out addresses that work for a short time only. Record these pages again "
                "to get fresh ones."),
    "signed_out": ("Signed out", "The site asked to sign in again instead of showing these. Sign in and record them again."),
    "blocked": ("Blocked", "Something stopped these before an answer came."),
    "too_large": ("Too big", "These were too big to save."),
    "stream": ("Live streams", "These never end. What arrived while the site was being recorded is in the copy; it does not go on."),
    "protected": ("Copy-protected video", "Only the site's own player can show these, with the internet. CEREBRO does not break copy protection."),
    "cut": ("Cut short", "Only a part arrived. Record these again."),
    "no_answer": ("No answer", "The site did not answer, or was too busy. Trying again later often helps."),
    "damaged": ("Damaged in the copy", "The file in the save folder is missing or not whole. If the folder is synced, let it finish; "
                "otherwise record these again."),
    "unopened": ("Links that were never opened", "These were seen on a page of the site and nobody went there."),
    "other": ("Not saved", "Something went wrong with these."),
}
_BY_ITSELF = "Something the page asks for by itself"
_PERIOD = {"day": "day", "week": "week", "month": "month"}


# ---------------------------------------------------------------------------- what the gate held back
def save_gate(store, gate):
    """Keep what the gate refused, held and counted. The same thing twice is one row."""
    if gate is None or not hasattr(gate, "report"):
        return
    store.ensure_table(_TABLE)
    said, clean = gate.report(), store.redact
    for name, rows in said.items():
        for e in rows:
            address = e.get("address") or ""
            store.run("INSERT INTO report_gate VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(list,key,page,label,find,reason) "
                      "DO UPDATE SET times=max(times, excluded.times)",
                      (canon.canonical_key(e.get("method") or "GET", clean(address)) if address else "", name, e.get("kind") or "",
                       clean(page_name(e.get("page") or "")), clean(e.get("label") or ""), e.get("reason") or "",
                       e.get("category") or "", e.get("cause") or "", e.get("method") or "", clean(address),
                       clean(e.get("find") or ""), int(e.get("times") or 1)))
    ledger = getattr(gate, "ledger", None)
    if ledger is not None:
        store.set_meta("allowance", json.dumps({"limit": ledger.limit, "period": ledger.period}))


def save_proof(store, complete, words=()):
    """Keep what the check of the copy (prove) said, so that the report can say it too."""
    store.set_meta("proof", json.dumps({"complete": bool(complete), "when": time.strftime("%d %b %Y %H:%M"), "words": list(words)}))


def _gate_rows(store, name):
    store.ensure_table(_TABLE)
    return [dict(r) for r in store.rows("SELECT * FROM report_gate WHERE list=? ORDER BY rowid", (name,))]


# ---------------------------------------------------------------------------- what was saved
_KINDS = [("PDF documents", {".pdf"}), ("Word documents", {".doc", ".docx", ".docm", ".dot", ".dotx", ".rtf", ".odt", ".pages"}),
          ("Presentations", {".ppt", ".pptx", ".pptm", ".pps", ".ppsx", ".pot", ".potx", ".odp", ".key", ".flipchart", ".notebook"}),
          ("Spreadsheets", {".xls", ".xlsx", ".xlsm", ".xlsb", ".ods", ".csv", ".tsv", ".numbers"}),
          ("Packed files", {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2"}),
          ("Subtitles", {".vtt", ".srt", ".ttml"})]
KIND_ORDER = [k for k, _ in _KINDS[:5]] + ["Other documents", "Videos", "Pieces of videos", "Audio", "Subtitles", "Pictures",
                                          "Text files", "Web pages", "Data for the pages", "Scripts, styles and fonts", "Other files"]
_FILES = set(KIND_ORDER[:9]) | {"Subtitles", "Text files"}       # what a person would call a file


def file_kind(address, headers=(), resource_type=""):
    """What a saved answer is, in plain words (one of KIND_ORDER)."""
    ct = header(headers, "content-type").lower().split(";")[0].strip()
    ext = os.path.splitext(search.file_name(address, headers))[1].lower()
    if ct in ("text/html", "application/xhtml+xml"):
        return "Web pages"
    for name, exts in _KINDS:
        if ext in exts:
            return name
    if resource_type in ("script", "stylesheet", "font") or re.search(r"javascript|ecmascript|css|font|wasm|manifest", ct):
        return "Scripts, styles and fonts"
    counted = kind_of(address)
    if counted == "stream" or "mpegurl" in ct or "dash+xml" in ct:
        return "Pieces of videos"
    if ct.startswith("video/") or counted == "videos":
        return "Videos"
    if ct.startswith("audio/") or counted == "audio":
        return "Audio"
    if ct.startswith("image/"):
        return "Pictures"
    if ct == "application/pdf":
        return "PDF documents"
    if counted == "documents":
        return "Other documents"
    if re.search(r"json|xml|graphql|event-stream|protobuf|grpc", ct):
        return "Data for the pages"
    if "attachment" in header(headers, "content-disposition").lower():
        return "Text files" if ct.startswith("text/") else "Other documents"
    return "Text files" if ct.startswith("text/") and resource_type == "document" else "Data for the pages" if ct.startswith("text/") else "Other files"


def saved_pages(store):
    states = Counter(r["page"] for r in store.presses() if r["state"] == "done")
    return [{"address": p["address"], "title": p["title"] or p["address"], "how": p["how"], "states": states.get(p["address"], 0)}
            for p in store.pages()]


def saved_files(store):
    """Every different file once, with the first address and page it was seen at."""
    out, seen = [], set()
    for r in store.rows("SELECT address, headers, body, size, page, resource_type FROM exchanges WHERE body IS NOT NULL "
                        "AND status IN (200, 206) AND body_state NOT IN ('partial', 'failed', 'missing') ORDER BY id"):
        if r["body"] in seen or not r["size"]:
            continue
        seen.add(r["body"])
        headers = json.loads(r["headers"] or "[]")
        name = search.file_name(r["address"], headers) or urlsplit(r["address"]).hostname or r["address"]
        out.append({"kind": file_kind(r["address"], headers, r["resource_type"]), "name": name, "address": r["address"],
                    "page": r["page"] if r["page"] != page_name(r["address"]) else "", "size": r["size"]})
    return sorted(out, key=lambda f: KIND_ORDER.index(f["kind"]))


# ---------------------------------------------------------------------------- what was not saved
def _good(store):
    """The names of all requests the copy has a proper answer for."""
    return {r[0] for r in store.rows("SELECT DISTINCT key FROM exchanges WHERE status BETWEEN 200 AND 399 "
                                     "AND body_state NOT IN ('partial', 'failed', 'missing')")}


def _status_group(status, address):
    if status in (404, 410):
        return "gone", f"The site says it does not exist (answer {status})."
    if status in (401, 403):
        names = [k.lower() for k, _ in parse_qsl(urlsplit(address).query)]
        if any(re.search(r"signature|^sig$|^expires?$|^hdn", n) for n in names):
            return "expired", f"The address worked for a short time only, and that time was over (answer {status})."
        return "refused", f"The site did not let your account have it (answer {status})."
    if status == 451:
        return "refused", "The site may not show it for legal reasons (answer 451)."
    if status == 413:
        return "too_large", "The site says it is too big (answer 413)."
    if status == 429:
        return "no_answer", "The site said there were too many requests (answer 429)."
    if status >= 500:
        return "no_answer", f"The site had a fault of its own (answer {status})."
    return "refused", f"The site refused it (answer {status})."


def _reason_group(reason, detail, address):
    m = re.search(r"\(answer (\d{3})\)", reason)
    if m:
        return _status_group(int(m[1]), address)[0]
    t = f"{reason} {detail}".lower()
    for group, words in (("protected", r"copy[- ]?protect|\bdrm\b|encrypted media|widevine"), ("expired", r"expired|ran out|run out"),
                         ("too_large", r"too (big|large)|space|disk"), ("cut", r"in the middle|cut (short|off)|not complete|incomplete|only part"),
                         ("stream", r"stream"), ("blocked", r"block|safety check"), ("gone", r"not found|does not exist"),
                         ("refused", r"refused the|forbidden|not allowed"), ("no_answer", r"did not answer|too long|timed? ?out|busy")):
        if re.search(words, t):
            return group
    return "other"


# Pages that say "not there" while claiming that all is well. Only short pages, and only a short line of
# their own: a lesson about error 404 is a lesson.
_SAYS_GONE = re.compile(r"^(?:error\s*)?(?:404\b.{0,30}|.{0,30}\b(?:not found|can(?:no|'|\u2019)t be found|could not be found|"
                        r"does(?: not|n'?t|n\u2019t) exist|no longer (?:exists|available)))[.!]?$", re.I)
_SAYS_NO = re.compile(r"^(?:(?:error\s*)?403\b.{0,40}|(?:access|permission) denied|you do(?: not|n'?t|n\u2019t) have (?:access|permission).{0,60}|"
                      r"not authori[sz]ed)[.!]?$", re.I)
_SAYS_SIGN_IN = re.compile(r"^(?:your )?session (?:has )?(?:expired|timed out|ended)\b.{0,60}$|^(?:please )?(?:sign|log) ?in (?:again|to continue)\b.{0,40}$|"
                           r"^you have been (?:signed|logged) out\b.{0,40}$", re.I)


def _what_a_page_says(title, text):
    if len(text) > 1500:
        return None
    for line in [title or ""] + text.split("\n")[:15]:
        for pattern, group, why in ((_SAYS_GONE, "gone", "The site says it is not there"), (_SAYS_NO, "refused", "The site does not let your account in"),
                                    (_SAYS_SIGN_IN, "signed_out", "The site asked to sign in again")):
            if pattern.search(line.strip()):
                return group, f"{why}: \u201c{line.strip()[:100]}\u201d"
    return None


def not_saved(store, deep=False):
    """Everything that should be in the copy and is not, with the reason in plain words."""
    from .replay_core import classify_miss
    out, seen, unimportant = [], set(), 0
    good = _good(store)
    titles = {p["address"]: p["title"] for p in store.pages()}

    def add(group, what, address, page, why, times=1, partly=False, key=None):
        key = key or canon.canonical_key("GET", address)
        if key in seen:
            return
        seen.add(key)
        out.append({"group": group, "what": what, "address": address, "page": page if page != page_name(address) else "",
                    "why": why, "times": times, "partly": partly})

    def what(address, resource_type=""):
        if resource_type == "document" or page_name(address) in titles:
            return "page"
        if not resource_type and os.path.splitext(urlsplit(address).path)[1].lower() in PAGE_EXT and not _link_kind(address):
            return "page"
        return {"documents": "document", "videos": "video", "audio": "audio", "stream": "video"}.get(kind_of(address, resource_type)) or \
            {"image": "picture", "stylesheet": "style", "script": "script", "font": "font", "fetch": "data", "xhr": "data",
             "eventsource": "live stream", "websocket": "live connection"}.get(resource_type, "file")

    for r in store.losses():
        if r["key"] in good:
            continue
        if classify_miss(r["method"], r["address"], r["resource_type"]) == "quiet":
            unimportant += 1
            continue
        kind, group = what(r["address"], r["resource_type"]), _reason_group(r["reason"], r["detail"], r["address"])
        add(group, "video" if group == "protected" and kind == "file" else kind, r["address"], r["page"], r["reason"], r["times"], key=r["key"])
    for r in store.rows("SELECT key, method, address, status, body_state, page, resource_type, count(*) AS n, max(id) FROM exchanges "
                        "WHERE status>=400 OR body_state IN ('partial', 'failed', 'missing') GROUP BY key ORDER BY id"):
        if r["key"] in good or r["key"] in seen:
            continue
        if classify_miss(r["method"], r["address"], r["resource_type"]) == "quiet":
            unimportant += 1
            continue
        if r["status"] >= 400:
            group, why = _status_group(r["status"], r["address"])
        elif r["body_state"] == "partial":
            group, why = "cut", "Only a part of it arrived."
        else:
            group, why = "no_answer", "The site did not answer."
        add(group, what(r["address"], r["resource_type"]), r["address"], r["page"], why, r["n"], key=r["key"])
    store.ensure_table(search._TABLES)
    for r in store.rows("SELECT address, title, text FROM search_texts WHERE kind='page' ORDER BY id"):
        said = _what_a_page_says(r["title"], r["text"])
        if said:
            add(said[0], "page", r["address"], "", said[1])
    for r in store.rows("SELECT address, page, count(*) AS n FROM exchanges WHERE body_state='stream' GROUP BY key ORDER BY id"):
        add("stream", "live stream", r["address"], r["page"], "What arrived while recording is in the copy.", r["n"], partly=True)
    for r in store.refused():
        if r["detail"] == "error" and r["key"] not in good:
            add("blocked", what(r["address"]), r["address"], r["page"], _sentence(r["reason"]), r["times"], key=r["key"])
    bad = store.check_bodies(deep=deep)
    for sha in bad:
        for r in store.rows("SELECT address, page, resource_type FROM exchanges WHERE body=? LIMIT 1", (sha,)):
            add("damaged", what(r["address"], r["resource_type"]), r["address"], r["page"], "Its file in the save folder is missing or not whole.",
                key="damaged " + sha)
    for x in _never_opened(store, good):
        if not x["kind"] and not x["writes"]:
            add("unopened", what(x["address"]), x["address"], x["page"], "It was linked and never opened.", key=x["key"])
    linked = {canon.canonical_key("GET", x["address"]): x["page"] for x in search.links(store)}
    for x in out:
        x["page"] = x["page"] or linked.get(canon.canonical_key("GET", x["address"]), "")
    order = list(GROUPS)
    out.sort(key=lambda x: order.index(x["group"]))
    return out, unimportant


def _never_opened(store, good):
    """Links on saved pages that lead somewhere on the same site where nobody went."""
    hosts = {_site(p["address"]) for p in store.pages()}
    known = set(good) | {r[0] for r in store.rows("SELECT key FROM exchanges UNION SELECT key FROM losses UNION SELECT key FROM refused")}
    known |= {canon.canonical_key("GET", p["address"]) for p in store.pages()}
    out = []
    for x in search.links(store):
        key = canon.canonical_key("GET", x["address"])
        if _site(x["address"]) in hosts and key not in known:
            known.add(key)
            out.append({**x, "key": key, "kind": _link_kind(x["address"]), "writes": address_writes(x["address"])})
    return out


def _link_kind(address):
    """The kind of file a link leads to, as the gate sees it; None for a page."""
    p = urlsplit(address)
    there = p.path + ("?" + p.query if p.query else "")
    if os.path.splitext(p.path)[1].lower() in PAGE_EXT and (DOWNLOADISH.search(there) or FILE_PARAM.search(there)):
        return "documents"
    return kind_of(address)


def _site(address):
    return (urlsplit(address).hostname or "").removeprefix("www.")


def _sentence(text):
    text = (text or "").strip()
    return text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", "?")) or not text else ".")


# ---------------------------------------------------------------------------- what needs the live site
def needs_live(store):
    """Controls and links that were never used because they might change something: [{"page", "label",
    "address", "why", "times"}]. The second value counts reports to the site ("viewed", "time spent")
    that were not sent."""
    out, seen, silent = [], set(), 0
    labels = {p["id"]: p["label"] for p in store.presses()}

    def add(page, label, address, why, times):
        key = (page, label, why if label else address)
        if key not in seen:
            seen.add(key)
            out.append({"page": page, "label": label, "address": address, "why": _sentence(why), "times": times})

    for e in _gate_rows(store, "refused"):
        add(e["page"], e["label"], "", e["reason"], e["times"])
    for r in store.refused():
        if r["detail"] in ("sign-in", "counted", "error"):
            continue
        if r["detail"] in ("progress", "leaving"):
            silent += r["times"]
            continue
        add(r["page"], labels.get(r["press"]) or "", r["address"], r["reason"], r["times"])
    known = {canon.canonical_key("GET", e["address"]) for e in out if e["address"]}
    said = {(e["page"], e["label"]) for e in out}
    for x in _never_opened(store, set()):
        if x["writes"] and x["key"] not in known and (x["page"], x["label"]) not in said:
            add(x["page"], x["label"], clean_address(x["address"]), x["writes"], 1)
    return out, silent


# ---------------------------------------------------------------------------- before downloading
_SIZE = re.compile(r"(?<![\w.,])(\d{1,4}(?:[.,]\d{1,3})?)\s*(bytes|[KMG]i?B|[KMG]o)\b", re.I)


def size_in_words(text):
    """'Worksheet (2.3 MB)' -> 2300000, or None."""
    m = _SIZE.search(text or "")
    if not m:
        return None
    unit = m[2].lower()
    if unit == "bytes":
        return int(re.sub(r"\D", "", m[1]))
    return int(float(m[1].replace(",", ".")) * {"k": 1e3, "m": 1e6, "g": 1e9}[unit[0]])


def waiting_files(store):
    """Counted files the copy knows of and does not have: held by the gate, or linked and never fetched."""
    good, out = _good(store), {}

    def add(key, address, kind, label, page):
        if key in good:
            return
        x = out.setdefault(key, {"address": address, "kind": kind or "documents", "label": label, "page": page, "size": None})
        x["label"], x["size"] = x["label"] or label, x["size"] or size_in_words(label)

    for e in _gate_rows(store, "counted"):
        add(e["key"], e["address"], e["kind"], e["label"], e["page"])
    for r in store.refused():
        if r["detail"] == "counted":
            add(r["key"], clean_address(r["address"]), kind_of(r["address"]), "", r["page"])
    said = {}
    for x in search.links(store):
        key = canon.canonical_key("GET", x["address"])
        said[key] = x["label"]
        if key in out:
            out[key]["label"], out[key]["size"] = x["label"] or out[key]["label"], out[key]["size"] or size_in_words(x["label"])
    for x in _never_opened(store, good):
        if x["kind"]:
            add(x["key"], clean_address(x["address"]), x["kind"], x["label"], x["page"])
    return list(out.values())


def estimate(store=None, ledger=None, files=None, limit=None, period=None):
    """How much there is to download and how long the allowance makes it take. Asks the site nothing."""
    if files is None:
        files = waiting_files(store) if store is not None else []
    if ledger is not None:
        files = [f for f in files if not ledger.have(f["address"])]
    saved = json.loads(store.get_meta("allowance") or "{}") if store is not None else {}
    limit = limit if limit is not None else ledger.limit if ledger is not None else saved.get("limit") or 0
    period = period or (ledger.period if ledger is not None else saved.get("period")) or "day"
    left = ledger.remaining() if ledger is not None and limit else limit or None
    count = len(files)
    by_kind = Counter({"stream": "videos"}.get(f.get("kind"), f.get("kind") or "documents") for f in files)
    sizes = [f.get("size") for f in files]
    known, unknown = sum(s for s in sizes if s), sum(not s for s in sizes)
    periods = None
    if limit:
        left = min(left, limit)
        periods = 0 if not count else (1 if left else 0) + math.ceil(max(0, count - left) / limit)
        if count and not left:
            periods += 1                           # nothing more fits in the running period, which has to end first
    out = {"files": files, "count": count, "by_kind": dict(by_kind), "known_size": known, "unknown_sizes": unknown,
           "limit": limit, "period": period, "left_now": left, "periods": periods, "words": []}
    say = out["words"].append
    if not count:
        say("There is nothing left to download.")
        return out
    one = {"documents": "document", "videos": "video", "audio": "audio file"}
    many = {"audio": "audio files"}
    say(f"{_n(count, 'file')} to download: " + ", ".join(
        f"{n:,} {one.get(k, k) if n == 1 else many.get(k, k)}" for k, n in by_kind.most_common()) + ".")
    if known:
        say(f"Their size: about {_size(known)}" + (f", and {_n(unknown, 'file')} that {'does' if unknown == 1 else 'do'} not say how big "
                                                   f"{'it is' if unknown == 1 else 'they are'}." if unknown else "."))
    else:
        say("The site does not say how big they are.")
    if not limit:
        say("No download allowance is set, so nothing limits how many are taken in a day.")
    else:
        every = {"run": "each time the program runs"}.get(period) or (f"a {_PERIOD[period]}" if period in _PERIOD else f"every {period[:-1]} hours")
        now = {"day": "today", "week": "this week", "month": "this month", "run": "this time"}.get(period, "now")
        text = f"Your allowance is {_n(limit, 'file')} {every}, with {left:,} left {now}. "
        if periods == 1:
            text += f"All of them fit {now}." if now != "now" else "All of them fit now."
        elif period in _PERIOD:
            text += f"They will take {_n(periods, _PERIOD[period])}" + (", counting this one, which is used up." if not left else ".")
        elif period == "run":
            text += f"The program has to run {periods} times."
        else:
            text += f"They will take about {_hours((periods - 1) * int(period[:-1]))}."
        say(text)
    if store is not None and known:
        free = quiet(lambda: shutil.disk_usage(store.save if store.save.exists() else store.save.anchor).free)
        if free is not None and known > free * 0.9:
            say(f"Careful: only {_size(free)} is free on the disk of the save folder.")
    return out


def _hours(h):
    return _n(h, "hour") if h < 48 else _n(math.ceil(h / 24), "day")


# ---------------------------------------------------------------------------- the person's own data
def _person_file(store):
    return store.private / "person.json"


def remember_person(store, name="", email=""):
    """Who is signed in, as far as the program was told. Stays on this computer."""
    have = quiet(lambda: json.loads(_person_file(store).read_text("utf-8"))) or {}
    have.update({k: v.strip() for k, v in (("name", name), ("email", email)) if v and v.strip()})
    f = _person_file(store)
    f.write_text(json.dumps(have), "utf-8")
    quiet(os.chmod, f, 0o600)


def saw_sign_in(store, body, content_type=""):
    """A sign-in form has been sent: remember the name typed into it (never the password)."""
    for field, value in canon.request_fields("http://x.invalid/", body or b"", content_type or "").items():
        value = str(value).strip(' "')
        if re.search(r"pass|pwd|token|secret|code", field, re.I):
            continue
        if _EMAIL.fullmatch(value):
            return remember_person(store, email=value)
        # a user name, unless it is an ordinary word ("teacher") that would be found everywhere
        if re.search(r"(^|[:._\[-])(user(name)?|login|log|account|member)\]?$", field, re.I) and re.fullmatch(r"(?=.*[\d._-])[\w.-]{4,60}", value):
            remember_person(store, name=value)


_EMAIL = re.compile(r"[A-Za-z0-9._%+'-]{1,64}@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,24}")
_ME_ADDRESS = re.compile(r"/(me|whoami|self|viewer|(current|logged-?in|auth)[-_]?user|user-?info|session|account|profile|user|my[-_]?(account|profile))"
                         r"(\.json)?/?$", re.I)
_ME_KEY = re.compile(r"^(me|viewer|current_?user|logged_?in_?user|auth_?user|signed_?in_?user|my_?(account|profile))$", re.I)
_ME_SCRIPT = re.compile(r"[\"']?\b(?:me|viewer|current_?user|logged_?in_?user|auth_?user)[\"']?\s*[:=]\s*(\{)", re.I)
_SIGNED_IN_AS = re.compile(r"\b(?:signed|logged) in as:?\s+(.{2,60}?)\s*(?:$|[(|.,]\s|\blog ?out\b|\bsign ?out\b)", re.I)
_GREETING = re.compile(r"^(?:welcome(?: back)?|hello|hi),\s+([^\W\d_][\w'\u2019-]*(?: [^\W\d_][\w'\u2019-]*){0,3})\s*[!.]?$", re.I)
_NOBODY = {"guest", "visitor", "everyone", "all", "there", "world", "user", "teacher", "student", "teachers", "students", "friend", "friends"}


def _about_me(value, found, me=False, depth=0):
    """Look through data from the site for the description of the signed-in person."""
    if depth > 6:
        return
    if isinstance(value, list):
        for v in value[:50] if not me else ():
            _about_me(v, found, False, depth + 1)
        return
    if not isinstance(value, dict):
        return
    if me:
        flat = {re.sub(r"[^a-z]", "", str(k).lower()): v for k, v in value.items() if isinstance(v, str) and v.strip()}
        email = next((flat[k] for k in ("email", "emailaddress", "mail", "useremail") if k in flat and _EMAIL.fullmatch(flat[k].strip())), "")
        name = next((flat[k] for k in ("name", "fullname", "displayname", "realname") if k in flat), "")
        first = next((flat[k] for k in ("firstname", "givenname", "forename") if k in flat), "")
        last = next((flat[k] for k in ("lastname", "familyname", "surname") if k in flat), "")
        name = name or " ".join(x for x in (first, last) if x)
        if email or name and (flat.keys() & {"username", "login", "avatar", "avatarurl", "role", "picture"} or first):
            found.append((name.strip(), email.strip()))
        picture = next((flat[k] for k in ("avatar", "avatarurl", "picture", "photo", "photourl", "profilepicture", "profileimage") if k in flat), "")
        if picture and (email or name):
            found.append(("picture", picture))
    for k, v in value.items():
        inner = _ME_KEY.match(str(k)) or me and str(k).lower() in ("data", "user", "account", "profile", "result", "attributes", "person")
        _about_me(v, found, bool(inner), depth + 1)


def _json_at(text, start):
    try:
        return json.JSONDecoder().raw_decode(text, start)[0]
    except ValueError:
        return None


def mask(value):
    """A name or address so that its owner knows it and nobody else does: 'sam@site.test' -> 's**@site.test'."""
    who, at, host = value.partition("@")
    return " ".join(w[:1] + "*" * max(2, len(w) - 1) for w in who.split()) + at + host


def _everywhere(value):
    """A pattern for a name or address in page data, however it is written there."""
    forms = {re.escape(value), re.escape(json.dumps(value)[1:-1]), re.escape(html.escape(value)), re.escape(value.replace("@", "%40"))}
    return re.compile(r"(?<![^\W_])(?:" + "|".join(sorted(forms, key=len, reverse=True)) + r")(?![^\W_])", re.I)


def personal_data(store):
    """Where the signed-in person can be recognised in the copy. "mine": their name, email and picture
    (sure: False when it is only a guess); "others": other email addresses on the pages; "not_cleaned":
    files that still hold a sign-in value."""
    store.ensure_table(search._TABLES)
    told = quiet(lambda: json.loads(_person_file(store).read_text("utf-8"))) or {}
    sure, guess, pictures = [(told.get("name") or "", told.get("email") or "")], [], []
    texts = store.rows("SELECT address, text FROM search_texts WHERE kind<>'file' ORDER BY id")
    data = [r for r in store.rows("SELECT address, page, headers, body, resource_type FROM exchanges WHERE body IS NOT NULL AND status=200 "
                                  "AND size<5000000 GROUP BY body ORDER BY id")
            if re.search(r"json|html", header(json.loads(r["headers"] or "[]"), "content-type"), re.I)]

    def text_of(r):
        return search.decoded(quiet(store.read_body, r["body"]) or b"", header(json.loads(r["headers"]), "content-type"))

    found = []
    for r in data:
        text = text_of(r)
        if text.lstrip()[:1] in ("{", "["):
            path = urlsplit(r["address"]).path
            me = bool(_ME_ADDRESS.search(path)) and not any(_is_id(s) for s in path.split("/")) and r["resource_type"] != "document"
            _about_me(_json_at(text, len(text) - len(text.lstrip())), found, me)
        else:
            for m in list(_ME_SCRIPT.finditer(text))[:20]:
                _about_me(_json_at(text, m.start(1)), found, True)
    for o in (store.storage() or {}).get("origins") or []:
        for i in o.get("localStorage") or []:
            v = _json_at(i.get("value") or "", 0)
            _about_me(v, found, bool(re.search(r"user|account|profile|auth", i.get("name") or "", re.I)))
    for name, email in found:
        (pictures.append(email) if name == "picture" else sure.append((name, email)))
    for r in texts:
        for line in r["text"].split("\n"):
            if len(line) < 200:
                m = _SIGNED_IN_AS.search(line)
                if m:
                    who = m[1].strip()
                    sure.append(("", who) if _EMAIL.fullmatch(who) else (who, ""))
                m = _GREETING.search(line)
                if m and m[1].lower() not in _NOBODY:
                    guess.append(m[1])
    mine, values = [], {}
    for certain, people in ((True, sure), (False, [(g, "") for g in guess])):
        for name, email in people:
            for what, v in (("your e-mail address", email), ("your name", name)):
                if len(v) >= 3 and v.lower() not in values:
                    values[v.lower()] = {"what": what, "value": v, "masked": mask(v), "sure": certain, "pages": [], "data": []}
    patterns = {k: _everywhere(x["value"]) for k, x in values.items()}
    others = {}
    for r in texts:
        for k, p in patterns.items():
            if p.search(r["text"]) and r["address"] not in values[k]["pages"]:
                values[k]["pages"].append(r["address"])
        for e in set(_EMAIL.findall(r["text"])):
            if e.lower() not in values:
                others.setdefault(e.lower(), {"value": e, "masked": mask(e), "pages": []})["pages"].append(r["address"])
    for r in data:
        text = None
        for k, p in patterns.items():
            text = text_of(r) if text is None else text
            if page_name(r["address"]) not in values[k]["pages"] and p.search(text):
                values[k]["data"].append(r["address"])
    mine = [x for x in values.values() if x["pages"] or x["data"]]
    saved = _good(store)
    for address in dict.fromkeys(pictures):
        row = next((r for r in store.rows("SELECT address, page, key FROM exchanges WHERE status=200 AND resource_type='image'")
                    if r["address"].split("?")[0].endswith(urlsplit(address).path) and r["key"] in saved), None) if urlsplit(address).path.strip("/") else None
        if row:
            mine.append({"what": "your picture", "value": row["address"], "masked": row["address"], "sure": True, "pages": [row["page"]], "data": []})
    left = json.loads(store.get_meta("not_cleaned") or "[]")
    return {"mine": mine, "others": list(others.values()), "not_cleaned": [{"address": a, "what": w} for a, w in left]}


def _is_id(segment):
    """Is a part of an address a number or a code that stands for one thing among many?"""
    return bool(re.fullmatch(r"\d+|[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{16,}", segment, re.I))


# ---------------------------------------------------------------------------- putting it together
def collect(store, ledger=None, limit=None, period=None, deep=False):
    search.index_saved(store)
    missing, unimportant = not_saved(store, deep)
    live, silent = needs_live(store)
    not_there = {page_name(x["address"]) for x in missing if not x["partly"]}
    pages = [p for p in saved_pages(store) if p["address"] not in not_there]
    return {"pages": pages, "proof": json.loads(store.get_meta("proof") or "null"), "files": saved_files(store), "not_saved": missing, "unimportant": unimportant,
            "needs_live": live, "silent": silent, "estimate": estimate(store, ledger, None, limit, period),
            "personal": personal_data(store), "folder": str(store.save),
            "recorded": store.environment().get("capture_time")}


def _n(count, word):
    return f"{count:,} {word}" + ("" if count == 1 else "s")


def _size(size):
    for unit, by in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if size >= by:
            return f"{size / by:.1f} {unit}"
    return _n(int(size), "byte")


def by_kind(files):
    """[(kind, how many, bytes)] in the order of KIND_ORDER."""
    count, size = Counter(f["kind"] for f in files), Counter()
    for f in files:
        size[f["kind"]] += f["size"]
    return [(k, count[k], size[k]) for k in KIND_ORDER if count[k]]


def in_words(facts):
    """The report in a few lines, for the window."""
    lost = [x for x in facts["not_saved"] if not x["partly"]]
    files = [f for f in facts["files"] if f["kind"] in _FILES]
    states = sum(p["states"] for p in facts["pages"])
    lines = ["SAVED", f"  {_n(len(facts['pages']), 'page')}, {states:,} {'press' if states == 1 else 'presses'} recorded on them, "
             f"{_n(len(files), 'document, video or sound file')}, {_size(sum(f['size'] for f in facts['files']))} in all"]
    lines += [f"    {k}: {n:,} ({_size(s)})" for k, n, s in by_kind(facts["files"])]
    lines.append("NOT SAVED")
    if not lost:
        lines.append("  Nothing that was asked for is missing.")
    for group, n in Counter(x["group"] for x in lost).items():
        lines.append(f"  {GROUPS[group][0]}: {n:,}")
        lines += [f"    - {x['address']}: {x['why']}" for x in [x for x in lost if x["group"] == group][:5]]
        if n > 5:
            lines.append(f"    - and {n - 5:,} more, listed in {HTML_NAME}")
    lines.append("NEEDS THE LIVE SITE")
    groups = _same_control(facts["needs_live"])
    lines += [f"  {g['label'] or g['address']} ({g['why'].rstrip('.')})" + (f", on {_n(len(g['pages']), 'page')}" if len(g["pages"]) > 1 else "")
              for g in groups[:8]] or ["  Nothing was held back."]
    if len(groups) > 8:
        lines.append(f"  and {len(groups) - 8:,} more, listed in {HTML_NAME}")
    if facts["estimate"]["count"]:
        lines += ["STILL TO DOWNLOAD"] + ["  " + w for w in facts["estimate"]["words"]]
    lines += _warning(facts["personal"], full=True)
    return lines


def _warning(personal, full=False):
    """The personal-data warning. full: with the name itself, for the person's own window only."""
    mine, lines = personal["mine"], []
    if mine:
        lines.append("BEFORE YOU SHARE THE FOLDER")
        for x in mine:
            where = len(set(x["pages"])) or len(x["data"])
            maybe = "" if x["sure"] else ", as far as CEREBRO can tell"
            lines.append(f"  {x['what'].capitalize()} ({x['value' if full else 'masked']}{maybe}) is on "
                         f"{_n(where, 'saved page') if x['pages'] else _n(where, 'data file') + ' behind the pages'}.")
        lines.append("  Anyone who gets the folder can read this.")
    if personal["not_cleaned"]:
        lines.append(f"  {_n(len(personal['not_cleaned']), 'saved file')} still {'holds' if len(personal['not_cleaned']) == 1 else 'hold'} a "
                     "sign-in value that could not be removed. Do not share the folder.")
    return lines


def _same_control(rows):
    """One entry for a control that is on many pages ("Log out")."""
    out = {}
    for x in rows:
        g = out.setdefault((x["label"], x["why"]) if x["label"] else ("", x["address"], x["why"]), {**x, "pages": []})
        if x["page"] and x["page"] not in g["pages"]:
            g["pages"].append(x["page"])
    return list(out.values())


# ---------------------------------------------------------------------------- the files
_CSS = """:root{color-scheme:light dark;--bg:#f5f5f7;--card:#fff;--text:#1d1d1f;--soft:#6e6e73;--line:#e2e2e7;--link:#4f42e0;
--ok:#0f8a66;--bad:#d02a45;--warn:#fff4d6;--warnline:#e8c766}
@media (prefers-color-scheme:dark){:root{--bg:#000;--card:#1c1c1e;--text:#f5f5f7;--soft:#a1a1a6;--line:#2e2e31;--link:#a49dff;
--ok:#29e0a4;--bad:#ff6b83;--warn:#2d2610;--warnline:#6b5716}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",
system-ui,Roboto,"Helvetica Neue",Arial,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1000px;margin:0 auto;padding:48px 28px 96px}h1{font-size:36px;line-height:1.1;letter-spacing:-.02em;margin:0}
h2{font-size:21px;margin:44px 0 4px}h3{font-size:16px;margin:24px 0 2px}p{margin:6px 0}.sub{color:var(--soft)}
a{color:var(--link)}.card{background:var(--card);border-radius:14px;box-shadow:0 0 0 1px var(--line);margin:12px 0;overflow:hidden}
.warn{background:var(--warn);box-shadow:0 0 0 1px var(--warnline);padding:14px 20px;border-radius:14px;margin:24px 0}.warn h2{margin:0 0 4px}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:24px 0;padding:0;list-style:none}
.facts li{background:var(--card);border-radius:14px;box-shadow:0 0 0 1px var(--line);padding:14px 18px;color:var(--soft)}
.facts b{display:block;font-size:26px;color:var(--text)}.facts .bad b{color:var(--bad)}.facts .ok b{color:var(--ok)}
table{width:100%;border-collapse:collapse}th{font-size:12px;color:var(--soft);text-align:left;padding:11px 20px 8px}
td{padding:9px 20px;border-top:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}.n{text-align:right;white-space:nowrap}td:first-child{min-width:5.5em}
td small{display:block;color:var(--soft)}details{margin:12px 0}summary{cursor:pointer;color:var(--link)}
@media (max-width:640px){main{padding:28px 14px 64px}td,th{padding-left:12px;padding-right:12px}}"""
_MOST = 300                  # rows of one table in the page; the rest is in the CSV


def _html(facts):
    e = html.escape
    titles = {p["address"]: p["title"] for p in facts["pages"]}
    lost = [x for x in facts["not_saved"] if not x["partly"]]
    files = [f for f in facts["files"] if f["kind"] in _FILES]
    host = _site(facts["pages"][0]["address"]) if facts["pages"] else "this copy"
    when = facts["recorded"] and time.strftime("%d %b %Y %H:%M", time.localtime(facts["recorded"] / 1000))

    def place(address):
        if not address:
            return ""
        title = titles.get(address)
        return (f"{e(title)}<small>{e(address)}</small>" if title and title != address else e(address))

    def table(head, rows, total=None):
        body = "".join("<tr>" + "".join(f"<td{' class=n' if h.startswith('#') else ''}>{c}</td>" for h, c in zip(head, r)) + "</tr>"
                       for r in rows[:_MOST])
        more = f'<p class=sub>The first {_MOST:,} of {len(rows):,}. All of them are in {CSV_NAME}.</p>' if len(rows) > _MOST else ""
        return "<div class=card><table><tr>" + "".join(f"<th{' class=n' if h.startswith('#') else ''}>{h.lstrip('#')}</th>" for h in head) + \
            f"</tr>{body}{total or ''}</table></div>{more}"

    out = [f'<h1>What is in this copy</h1><p class=sub>{e(host)}' + (f" &middot; recorded {when}" if when else "") +
           f" &middot; this page was written {time.strftime('%d %b %Y %H:%M')} &middot; the same as a table: <b>{CSV_NAME}</b> (opens in Excel)</p>"]
    warning = _warning(facts["personal"])
    if warning:
        pages = list(dict.fromkeys(p for x in facts["personal"]["mine"] for p in x["pages"]))
        behind = list(dict.fromkeys(p for x in facts["personal"]["mine"] for p in x["data"]))
        lines = [w.strip() for w in warning if w != "BEFORE YOU SHARE THE FOLDER"]
        out.append("<section class=warn role=note><h2>Before you share the folder</h2>" + "".join(f"<p>{e(w)}</p>" for w in lines) +
                   (f"<details><summary>Where ({_n(len(pages) + len(behind), 'place')})</summary><ul>" + "".join(
                       f"<li>{place(p)}</li>" for p in pages[:_MOST]) + "".join(f"<li>{e(p)} <span class=sub>(data behind a page)</span></li>"
                                                                               for p in behind[:_MOST]) + "</ul></details>" if pages or behind else "") +
                   "</section>")
    states = sum(p["states"] for p in facts["pages"])
    controls = _same_control(facts["needs_live"])
    out.append(f"<ul class=facts><li><b>{len(facts['pages']):,}</b>pages saved</li><li><b>{states:,}</b>presses recorded on them</li>"
               f"<li><b>{len(files):,}</b>documents, videos and sound files</li><li><b>{_size(sum(f['size'] for f in facts['files']))}</b>in all</li>"
               f"<li class={'bad' if lost else 'ok'}><b>{len(lost):,}</b>not saved</li><li><b>{len(controls):,}</b>things that need the live site</li></ul>")
    if facts["proof"]:
        x = facts["proof"]
        out.append(f"<p><b>{'Checked and complete.' if x['complete'] else 'Checked, and not complete.'}</b> <span class=sub>On {e(x['when'])} the copy was "
                   "opened with the network cut and compared with the recording.</span></p>" + (
                       "<ul>" + "".join(f"<li>{e(str(w))}</li>" for w in x["words"][:50]) + "</ul>" if x["words"] else ""))
    est = facts["estimate"]
    if est["count"]:
        out.append("<h2>Still to download</h2>" + "".join(f"<p>{e(w)}</p>" for w in est["words"]))
        out.append(table(["File", "Kind", "Found on", "#Size"], [
            [e(f["label"] or search.file_name(f["address"])) + f"<small>{e(f['address'])}</small>", e(f["kind"]), place(f["page"]),
             _size(f["size"]) if f["size"] else "not known"] for f in est["files"]]))
    out.append("<h2>Not saved, and why</h2>")
    if not facts["not_saved"]:
        out.append("<p>Nothing that was asked for is missing.</p>")
    for group in GROUPS:
        rows = [x for x in facts["not_saved"] if x["group"] == group]
        if rows:
            out.append(f"<h3>{GROUPS[group][0]} ({len(rows):,})</h3><p class=sub>{GROUPS[group][1]}</p>" + table(
                ["What", "Address", "Found on", "Why"], [[e(x["what"]), e(x["address"]), place(x["page"]), e(x["why"])] for x in rows]))
    if facts["unimportant"]:
        out.append(f"<p class=sub>{_n(facts['unimportant'], 'request')} to counting and advertising services got no answer. Nothing you see depends on them.</p>")
    out.append("<h2>Needs the live site</h2>")
    if controls:
        out.append("<p class=sub>These could change something in your account (send, delete, sign out, mark as done), so they were never "
                   "used. They do nothing in the copy. Use the real site for them.</p>")
        out.append(table(["What", "Where", "Why it was left alone"], [
            [e(g["label"]) or f"{_BY_ITSELF}<small>{e(g['address'])}</small>", place(g["pages"][0]) + (f"<small>and {_n(len(g['pages']) - 1, 'more page')}</small>" if len(g["pages"]) > 1 else "")
             if g["pages"] else "", e(g["why"])] for g in controls]))
    else:
        out.append("<p>Nothing was held back.</p>")
    if facts["silent"]:
        out.append(f"<p class=sub>{_n(facts['silent'], 'message')} telling the site what was looked at (\u201cviewed\u201d, \u201ctime spent\u201d) "
                   f"{'was' if facts['silent'] == 1 else 'were'} not sent.</p>")
    kinds = by_kind(facts["files"])
    out.append("<h2>Saved files</h2>" + table(["Kind", "#Files", "#Size"], [[k, f"{n:,}", _size(s)] for k, n, s in kinds],
               f"<tr><td><b>All</b></td><td class=n><b>{sum(n for _, n, _ in kinds):,}</b></td><td class=n><b>{_size(sum(s for _, _, s in kinds))}</b></td></tr>"))
    if files:
        out.append(table(["File", "Kind", "Found on", "#Size"], [
            [e(f["name"]) + f"<small>{e(f['address'])}</small>", e(f["kind"]), place(f["page"]), _size(f["size"])] for f in files]))
    out.append(f"<h2>Saved pages ({len(facts['pages']):,})</h2>" + table(["Page", "#Presses recorded"], [
        [f"{e(p['title'])}<small>{e(p['address'])}</small>", f"{p['states']:,}"] for p in facts["pages"]]))
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>Report - {e(host)}</title><link rel="icon" href="data:,"><style>{_CSS}</style></head><body><main>' + "\n".join(out) +
            "</main></body></html>")


def _csv(facts):
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\r\n")
    w.writerow(["Part", "Type", "Name", "Address", "Found on page", "Size (MB)", "Why", "Times"])

    def row(*cells):
        # a cell that begins like this would be run as a formula by Excel
        w.writerow([("'" + c if isinstance(c, str) and c[:1] in ("=", "+", "-", "@", "\t") else c) for c in cells])

    def mb(size):
        return max(round(size / 1e6, 3), 0.001) if size else ""

    for p in facts["pages"]:
        row("Saved", "Page", p["title"], p["address"], "", "", "", "")
    for x in facts["files"]:
        row("Saved", x["kind"], x["name"], x["address"], x["page"], mb(x["size"]), "", "")
    for x in facts["not_saved"]:
        row("Partly saved" if x["partly"] else "Not saved", x["what"], GROUPS[x["group"]][0], x["address"], x["page"], "", x["why"], x["times"])
    for x in facts["estimate"]["files"]:
        row("Still to download", x["kind"], x["label"] or search.file_name(x["address"]), x["address"], x["page"], mb(x["size"]), "", "")
    for x in facts["needs_live"]:
        row("Needs the live site", "Control or link" if x["label"] else "Request", x["label"] or _BY_ITSELF, x["address"], x["page"], "", x["why"], x["times"])
    for x in facts["personal"]["mine"]:
        for address in x["pages"]:
            row("Personal data", x["what"], x["masked"], address, "", "", "It can be read on this page.", "")
        for address in x["data"]:
            row("Personal data", x["what"], x["masked"], address, "", "", "It is in the data behind a page.", "")
    for x in facts["personal"]["others"]:
        for address in x["pages"]:
            row("Personal data", "another e-mail address", x["masked"], address, "", "", "It can be read on this page.", "")
    for x in facts["personal"]["not_cleaned"]:
        row("Personal data", "sign-in value", x["what"], x["address"], "", "", "It could not be removed. Do not share the folder.", "")
    return f.getvalue()


def _put(path, text):
    """Write a file in one step. When it is open in another program (Excel keeps it locked), write next to it."""
    part = path.with_name("." + path.name + ".part")
    part.write_bytes(text.encode("utf-8", "replace"))
    for to in (path, path.with_name(f"{path.stem} {time.strftime('%Y-%m-%d %H-%M-%S')}{path.suffix}")):
        try:
            os.replace(part, to)
            return to
        except PermissionError:
            continue
    part.unlink(missing_ok=True)
    raise PermissionError(f"{path} could not be written. Close it in the other program and try again.")


def write_report(store, ledger=None, limit=None, period=None, deep=False):
    """Write REPORT.html and REPORT.csv into the save folder. deep=True also reads every saved file to see
    whether it has changed since."""
    facts = collect(store, ledger, limit, period, deep)
    texts = [_html(facts), "\ufeff" + _csv(facts)]
    for x in facts["personal"]["mine"]:            # the report is shared with the folder
        if x["what"] != "your picture":
            p = _everywhere(x["value"])
            texts = [p.sub(x["masked"].replace("\\", ""), t) for t in texts]
    store.save.mkdir(parents=True, exist_ok=True)
    facts["html"], facts["csv"] = (_put(store.save / n, store.redact(t)) for n, t in zip((HTML_NAME, CSV_NAME), texts))
    return facts


def _command(args):
    if not (Path(args.folder).expanduser() / FOLDER).is_dir():
        print(f"There is no recorded site in {args.folder}.")
        return 1
    search.plain_window()
    with Store(args.folder) as store:
        facts = write_report(store, limit=args.allowance, period=args.per, deep=args.check_files)
    print("\n".join(in_words(facts)))
    print(f"\nThe whole report: {facts['html']}\nAs a table:       {facts['csv']}")
    return 0


def register_cli(subparsers):
    p = subparsers.add_parser("report", help="what a copy holds, what it does not and why")
    p.add_argument("folder", metavar="DIR")
    p.add_argument("--allowance", type=int, metavar="N", help="files the site lets you download, for the estimate (0: no limit)")
    p.add_argument("--per", choices=["day", "week", "month"], help="the time the allowance is for (day)")
    p.add_argument("--check-files", action="store_true", help="also read every saved file to see whether it is damaged (slow)")
    p.set_defaults(run=_command)
