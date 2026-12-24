"""Checks the automatic capture (anysite/explorer.py) on the made-up sites of tests/sites/.

  python tests/anysite_explorer_check.py [SITE ...] [--port N] [--keep] [--talk] [--rules-only]

First a few rules on their own (which addresses are worth opening, how a busy site is treated, the
list of things to do). Then, for every site, it runs

  python cerebro_any.py capture <start address> --out <folder>

and compares with the site's answer sheet, the same way tests/anysite_check.py does but without the
"prove" command: no forbidden counter moved, every file is there, no sign-in value is in the copy, what
cannot be saved was said, and everything on the sheet works on the copy with the network cut.
Two more things are tried: a run that is stopped halfway carries on without losing or repeating pages,
and a run without a password stops at the sign-in page instead of saving it.
"""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import anysite_check as judge  # noqa: E402
from sites.server import Ground  # noqa: E402

wrong = []


def check(ok, what, detail=""):
    print(("  ok    " if ok else "  FAIL  ") + what + ("" if ok or detail == "" else f": {detail}"), flush=True)
    if not ok:
        wrong.append(what)


def rules():
    from anysite.crawling import Addresses, Jobs, Traffic, family, looks_like_file, retry_after, site_of
    from anysite.looking import Found, what_is_wrong
    from anysite.store import Store
    print("Which addresses")
    a, B = Addresses("https://shop.test/"), "https://shop.test"
    check(a.inside(B + "/x") and a.inside("https://www.shop.test/") and not a.inside("https://other.test/"), "what belongs to the site")
    check(site_of("www.shop.co.uk") == "shop.co.uk" and site_of("files.a.test") == "a.test", "who owns a host name")
    for u in ("/list", "/list?colour=red", "/list?colour=blue", "/list?size=1", "/list?size=2", "/article?id=1", "/article?id=2"):
        a.learn(B + u)
    check(not a.extra(B + "/list?page=7"), "the next pages of a list are opened")
    check(not a.extra(B + "/list?colour=green"), "a single filter is opened")
    check(a.extra(B + "/list?colour=red&size=2"), "two filters at once are not")
    check(a.extra(B + "/list?colour=red&page=2"), "further pages of a filtered list are not")
    check(a.extra(B + "/list?sort=price"), "the same list in another order is not")
    check(not a.extra(B + "/article?id=1&page=2"), "the second page of an article is not taken for a filter")
    n = sum(not a.extra(f"{B}/diary/{y}-{m:02d}") for y in range(2000, 2030) for m in range(1, 13))
    check(n == a.MOST_DATES, "a calendar without end is left after a while", n)
    check(family(B + "/a/12?x=1") == family(B + "/a/99?x=7") != family(B + "/b/1"), "pages made the same way")
    check([looks_like_file(B + x) for x in ("/a.pdf", "/n.txt", "/a", "/a.html")] == ["documents", "small", "", ""], "files are recognised")

    print("Is it the page that was asked for?")
    look = lambda title, heading="", words="", password=False: Found(title=title, heading=heading, words=words or title + heading, password=password)  # noqa: E731
    kind = lambda f, at=B + "/a", status=200, door="": (what_is_wrong(f, B + "/a", at, status, door) or SimpleNamespace(kind=None)).kind  # noqa: E731
    long = "word " * 700
    check(kind(look("Rivers", "Rivers")) is None, "an ordinary page")
    check(kind(look("Signed out", "Your session has expired")) == "sign-in", "'session expired' with an ordinary answer")
    check(kind(look("Welcome"), B + "/login?next=/a") == "sign-in" and kind(look("Hello"), B + "/enter", door=B + "/enter") == "sign-in", "sent to the sign-in page")
    check(kind(look("Members", "", "Email Password", True)) == "sign-in", "a sign-in form instead of the page")
    check(kind(look("Oops", "Page not found")) == "missing" and kind(look("x"), status=404) == "missing", "not found")
    check(kind(look("Error", "Something went wrong")) == "error" and kind(look("x"), status=429) == "busy", "trouble at the site")
    check(kind(look("How 404 pages work", "When a page is not found", long)) is None, "an article about errors is not an error")
    check(kind(look("Security", "What to do when your session has expired", long)) != "missing", "a long page is not called missing")

    print("Pace")
    now = [0.0]
    with tempfile.TemporaryDirectory() as d, Store(d) as s:
        t = Traffic(s, per_minute=60, at_once=2, clock=lambda: now[0])
        ask = lambda rt="document", u=B + "/a": SimpleNamespace(method="GET", address=u, resource_type=rt, headers={})  # noqa: E731

        def pause(x):
            now[0] += x
        for _ in range(100):
            q = ask()
            t.before(q, pause)
            t.done(q)
        check(50 <= now[0] <= 100, "a hundred pages at sixty a minute", now[0])
        q = ask()
        t.before(q, pause)
        began, wait = now[0], t.after(q, 429, [("Retry-After", "7")], b"", None)
        t.done(q)
        t.before(ask(), pause)
        check(wait == 7.5 and now[0] - began >= 7, "everybody waits as long as a busy site says", (wait, now[0] - began))
        check(t.per_minute < 60, "and goes on more slowly")
        q = ask()
        check(t.after(q, 429, [("retry-after", "3600")], b"", None) is None and t.before(ask(), pause)[0] == 429,
              "a long wait does not hold the page, and the site is not asked")
        check(retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0 and retry_after("") is None and retry_after("30") == 30, "both ways to say how long")
        sha_body = b"body{}"
        s.add_body(sha_body, "text/css")
        t = Traffic(s)
        q = ask("stylesheet", B + "/s.css")
        t.after(q, 200, [("ETag", "1")], sha_body, None)
        check(t.before(ask("stylesheet", B + "/s.css"), pause)[2] == sha_body, "a style the browser may keep is asked for once")
        q = ask("stylesheet", B + "/t.css")
        t.after(q, 200, [("Cache-Control", "no-store")], sha_body, None)
        check(t.before(ask("stylesheet", B + "/t.css"), pause) is None, "one it may not keep is asked for again")

        print("The list of things to do")
        j = Jobs(s, "one")
        check(j.add("page", B + "/a") and not j.add("page", B + "/a#top") and j.add("page", B + "/a#/two"), "a page is on the list once")
        check(j.add("file", B + "/f.pdf?Signature=1&Expires=5") and not j.add("file", B + "/f.pdf?Signature=2&Expires=9"), "a file whose link changes is there once")
        first = j.take(0)
        check(first["kind"] == "file" and first["address"].endswith("Expires=9"), "files go first, with their newest link", first["address"])
        j.done(first)
        a1, a2 = j.take(0), j.take(1)
        check(a1["id"] != a2["id"] and j.take(2) is None, "two workers never get the same page")
        j.later(a1, "busy", 3600)
        check(j.take(0) is None, "a page that must wait is not given out")
        j2 = Jobs(s, "two")
        check(j2.count("taken") == 0 and j2.take(0)["id"] == a2["id"], "what a stopped run had in hand is to be done again")


def capture(engine, ground, site, copy, private, log, *more, wait=True):
    sheet, door = site.sheet, site.sheet["sign_in"]
    words = ["capture", sheet["start"], "--out", copy, *more]
    if door and "--no-user" not in more:
        words += ["--user", door["user"], "--password", door["password"], "--login-url", door["login_url"]]
    words = [w for w in words if w != "--no-user"]
    if wait:
        return engine.run(log, private, *words, reach_the_site=True)[0]
    env = dict(os.environ, PYTHONUNBUFFERED="1", CEREBRO_PRIVATE_DIR=str(private), CEREBRO_HOST_RULES=ground.rules)
    return subprocess.Popen([sys.executable, str(HERE.parent / "cerebro_any.py"), *map(str, words)], stdout=open(log, "a"),
                            stderr=subprocess.STDOUT, env=env)


def one_site(ground, engine, name, work, options, log):
    """Capture a site and compare with its answer sheet. The problems found."""
    site = ground.site(name)
    sheet = json.loads(json.dumps(site.sheet))
    work.mkdir(parents=True)
    site.reset()
    t0 = time.monotonic()
    code = capture(engine, ground, site, work / "copy", work / "private", work / "capture.log")
    seconds = time.monotonic() - t0
    time.sleep(0.5)
    counts, secrets, asked = dict(site.counts), set(site.secrets), len(site.log)
    problems = [] if code == 0 else [f"capture ended with exit code {code}"]
    problems += judge.check_counters(sheet, counts)
    files, notes = judge.check_files(sheet, work / "copy")
    problems += files + judge.find_secrets(work / "copy", secrets | ({sheet["sign_in"]["password"]} if sheet["sign_in"] else set()))
    told = judge.said(work / "copy", [(work / "capture.log").read_text("utf-8", "replace")])
    problems += [f"not said to be missing: {g['address']}" for g in sheet["gaps"] if g["address"] not in told]
    site.reset()
    problems += judge.use_copy(sheet, site, engine, work, work / "copy", options, notes, log)
    print(f"{'PASS' if not problems else 'FAIL'}  {name:10} {seconds:4.0f} s, {asked} requests", flush=True)
    for x in problems:
        print("      -", x)
    for x in notes:
        print("        (note)", x)
    return problems


def stopped_halfway(ground, engine, work):
    """The paging site, stopped by force after a few pages and started again."""
    site = ground.site("paging")
    site.reset()
    work.mkdir(parents=True)
    p = capture(engine, ground, site, work / "copy", work / "private", work / "capture.log", "--at-once", "2", wait=False)
    end = time.monotonic() + 180
    while (work / "capture.log").read_text("utf-8").count(" saved, ") < 6 and p.poll() is None and time.monotonic() < end:
        time.sleep(0.2)
    p.send_signal(signal.SIGKILL if os.name != "nt" else signal.SIGTERM)
    p.wait()
    time.sleep(1)
    before = {k: n for k, n in site.counts.items() if "/thing/" in k}
    code = capture(engine, ground, site, work / "copy", work / "private", work / "capture-2.log")
    after = {k: n for k, n in site.counts.items() if "/thing/" in k}
    check(code == 0, "a run stopped by force carries on", (work / "capture-2.log").read_text("utf-8")[-400:])
    check(len(after) == 20, "nothing is missing afterwards", len(after))
    again = [k for k in before if after[k] > before[k]]
    check(len(before) >= 1 and len(again) <= 2, "only what was in hand is opened again", (len(before), again))


def no_password(ground, engine, work):
    site = ground.site("plain")
    site.reset()
    work.mkdir(parents=True)
    code = capture(engine, ground, site, work / "copy", work / "private", work / "capture.log", "--no-user")
    text = (work / "capture.log").read_text("utf-8")
    check(code == 4 and "sign in" in text, "without a password it stops and asks to sign in", (code, text[-300:]))
    from anysite.store import Store
    os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "private-2")
    with Store(work / "copy") as s:
        check(not s.pages() and not s.exchanges("resource_type='document' AND status=200"), "the sign-in form is not saved as a page",
              [p["address"] for p in s.pages()])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sites", nargs="*", metavar="SITE")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--talk", action="store_true")
    ap.add_argument("--rules-only", action="store_true")
    ap.add_argument("--patience", type=float, default=8)
    ap.add_argument("--max-minutes", type=float, default=15)
    A = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="anysite-explorer-"))
    os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "rules")
    if not A.sites or A.rules_only:
        rules()
    if not A.rules_only:
        with Ground(A.port) as g:
            engine = judge.Engine(HERE.parent, g.rules, A.max_minutes)
            say = print if A.talk else lambda s: None
            for n in A.sites or list(g.sites):
                wrong += [f"{n}: {p}" for p in one_site(g, engine, n, work / n, A, say)]
            if not A.sites:
                stopped_halfway(g, engine, work / "halfway")
                no_password(g, engine, work / "no-password")
    if A.keep:
        print("The copies and logs:", work)
    else:
        shutil.rmtree(work, ignore_errors=True)
    print("\nAll good." if not wrong else f"\n{len(wrong)} problems.")
    sys.exit(bool(wrong))
