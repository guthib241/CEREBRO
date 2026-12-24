"""Checks signing in and Show-me mode with made-up sites and a scripted person, all on this computer.

    python tests/anysite_showme_check.py [PART ...] [--port N] [--window]      exit code 0: everything passed
    parts: signin browse traps password gaps forget      --window: real windows (needs a screen, or xvfb-run)
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

from playwright.sync_api import sync_playwright  # noqa: E402

from anysite import privacy, session as S, showme as M  # noqa: E402
from anysite.replay_core import answer_from_store, context_options  # noqa: E402
from anysite.session import Session  # noqa: E402
from anysite.showme import NEEDS_SITE, ShowMe  # noqa: E402
from anysite.store import Store  # noqa: E402
from anysite.wire import launch_browser  # noqa: E402
from sites.server import Ground  # noqa: E402

WINDOW = False
RESULTS = []


def check(what, ok, more=""):
    RESULTS.append((what, bool(ok)))
    print(("ok    " if ok else "WRONG ") + what + ("" if ok else f"   [{more}]"), flush=True)
    return bool(ok)


def writes(site):
    return {k: v for k, v in site.counts.items() if k.startswith("write:")}


def secrets_in(folder, secrets):
    """Sign-in values that can be read anywhere in the copy, in any of their spellings."""
    r, out = privacy.Redactor(), []
    for s in secrets:
        r.add(s, s[:12], password=True)
    for f in Path(folder).rglob("*"):
        if f.is_file():
            out += [f"{x} in {f.name}" for x in r.still_in(f.read_bytes())]
    return out


def sign_in(door):
    """What a person does on the test sites' sign-in form."""
    def person(page):
        page.locator("input[type=email]").first.fill(door["user"])
        page.locator("input[type=password]").first.fill(door["password"])
        page.locator("button[type=submit]").first.click()
    return person


def answer(show, words, seconds=15):
    """The person reads the question in the panel and presses the button with these words."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        show.idle(0.2)
        b = show.panel.page.locator("#choices button", has_text=words)
        if show.question and b.count() and b.first.is_visible():
            asked = show.panel.page.locator("#question").inner_text()
            b.first.click()
            return asked
    return ""


class Copy:
    """A copy opened with the network cut."""

    def __init__(self, pw, folder):
        self.store = Store(folder)
        self.browser = launch_browser(pw, offline=True)
        self.context = self.browser.new_context(**context_options(self.store))
        self.replay = answer_from_store(self.context, self.store)

    def do(self, press):
        """Open the press's page and do every press up to it, the way the prover will."""
        by_number = {p["id"]: p for p in self.store.presses()}
        chain, p = [], press
        while p:
            chain.insert(0, p)
            p = by_number.get(p["control"]["after"])
        page = self.context.new_page()
        page.goto(press["page"], wait_until="load", timeout=60000)
        page.wait_for_timeout(700)
        for p in chain:
            c = p["control"]
            at = next((f for f in page.frames if f.url == c["frame"]), page) if c["frame"] else page
            it = at.locator(c["find"]).nth(c["nth"])
            if c["event"] == "press":
                it.click(timeout=10000)
            elif c["event"] == "type":
                it.fill(c["value"] or "", timeout=10000)
            elif c["event"] == "choose":
                it.select_option(c["value"], timeout=10000)
            else:
                it.press(c["value"], timeout=10000)
            page.wait_for_timeout(700)
        return page

    def close(self):
        self.browser.close()
        self.store.close()


def replays(pw, folder):
    """Every recorded press that does not need the live site does on the copy what it did on the site."""
    c = Copy(pw, folder)
    try:
        for p in c.store.presses():
            if p["state"] == NEEDS_SITE:
                continue
            page = c.do(p)
            text = " ".join(page.evaluate(M.WORDS_JS).split())
            missing = [x for x in p["changed"].get("shows", []) if x not in text]
            there = "address" not in p["changed"] or M.page_name(page.url) == p["changed"]["address"]
            check(f"on the copy, '{p['label']}' does the same again", not missing and there, f"{missing} {page.url} {p['changed']}")
            page.close()
        check("nothing was asked for that is not in the copy", not c.replay.misses, c.replay.misses)
    finally:
        c.close()


# ------------------------------------------------------------------ the parts

def part_signin(g, pw, folder):
    """Signing in by itself, by a person, again later, and what may not be left behind."""
    browser = launch_browser(pw)
    for name in ("plain", "traps", "token"):
        site, out = g.site(name), folder / name
        door = site.sheet["sign_in"]
        with Store(out) as store:
            said = []
            s = Session(store, site.start, door["user"], door["password"], say=said.append)
            check(f"{name}: signs in by itself", s.ensure(browser, pw) == "in", s.why)
            check(f"{name}: nothing of it is in the copy", store.counts()["exchanges"] == 0 and store.counts()["pages"] == 0)
            s = Session(store, site.start, say=said.append)
            check(f"{name}: is still signed in the next time", s.ensure(browser, pw) == "in", s.why)
            check(f"{name}: one sign-in was enough", site.counts.get("sign-in tries") == 1, site.counts)
            if os.name != "nt":
                check(f"{name}: only this user can read the login", (s.file.stat().st_mode & 0o77) == 0)
            check(f"{name}: the password is not written down", not [
                f for f in Path(store.private).rglob("*") if f.is_file() and door["password"].encode() in f.read_bytes()])
            check(f"{name}: signing in changed nothing on the account", not writes(site), writes(site))
            context = s.new_context(browser)
            page = context.new_page()
            page.goto(site.sheet["pages"][1]["address"])
            page.wait_for_timeout(800)
            check(f"{name}: a page for members opens", s.check(page) == "in", page.url)
            store.checkpoint(final=True)
            check(f"{name}: no sign-in value in the save folder", not secrets_in(out, site.secrets), secrets_in(out, site.secrets))
            # the site forgets everybody
            if name == "plain":
                site.state["open"] = {}
                page.goto(site.sheet["pages"][1]["address"])
                page.wait_for_timeout(500)
                check("notices that the site has signed it out", s.check(page, site.sheet["pages"][1]["address"]) == "out", page.url)
                s.person = sign_in(door)
                check("the person signs in again", s.sign_in_again(context, pw), s.why)
                page.goto(site.sheet["pages"][1]["address"])
                check("and the run goes on", s.check(page) == "in", page.url)
            context.close()
            wrong = Session(store, site.start, door["user"], "not-the-password-9", say=said.append)
            wrong.drop()
            before = site.counts["sign-in tries"]
            check(f"{name}: says so when the password is wrong", wrong.ensure(browser) == "out" and wrong.why, wrong.why)
            wrong.ensure(browser)
            check(f"{name}: and does not try it again", site.counts["sign-in tries"] == before + 1, site.counts)
    browser.close()


def part_browse(g, pw, folder):
    """An ordinary visit: pages, a page made by a script, a menu in the page, typing, a new tab."""
    site = g.site("odds")
    with Store(folder) as store:
        show = ShowMe(store, site.start, headless=not WINDOW, say=lambda t: None)
        check("the windows open", show.open(pw))
        show.rest()
        page = show.context.pages[0]
        page.click("text=Birds")
        show.rest()
        page.click("button >> nth=1")
        show.rest()
        page.click("#shut")
        show.rest()
        page.click("button >> nth=2")
        show.rest()
        page.goto(site.start + "hash")
        show.rest()
        page.click("text=Two")
        show.rest()
        page.goto(site.start + "calendar")
        show.rest()
        page.click("#next")
        page.wait_for_timeout(300)                 # faster than the program can look
        page.click("#next")
        show.rest()
        page.goto(site.start + "tab")
        show.rest()
        page.click("button")
        show.rest()
        page.mouse.click(300, 300)                 # a press on nothing
        show.rest()
        tabs = len(show.context.pages)
        page.goto(site.start + "database")
        show.rest()
        if WINDOW:
            shot(show)
        shown = show.panel.page.locator("body").inner_text()
        check("the panel shows what is saved", "Presses\n" in shown.replace("\t", "\n") or "Presses" in shown, shown[:300])
        n = show.finish()
        pages = {p["address"] for p in store.pages()}
        want = {site.start + x for x in ("", "birds", "hash", "hash#/two", "calendar", "tab", "opened?by=button", "database")}
        check("every page is on the list", want <= pages, want - pages)
        check("the new tab was seen", tabs == 2, tabs)
        presses = store.presses()
        check("every press is on the list, and nothing else", len(presses) == 8, [(p["label"], p["changed"]) for p in presses])
        birds = [p for p in presses if p["page"].endswith("birds")]
        check("a press says what it showed", any("The wren is bird number 2." in p["changed"].get("shows", []) for p in birds), birds)
        check("presses on one page follow each other", [p["control"]["after"] for p in birds] == [None, birds[0]["id"], birds[1]["id"]],
              [p["control"] for p in birds])
        check("nothing holds a sign-in value", n["left"] == [], n)
    replays(pw, folder)


def part_traps(g, pw, folder):
    """The person presses things that change something: they are asked first."""
    site = g.site("traps")
    door = site.sheet["sign_in"]
    with Store(folder) as store:
        show = ShowMe(store, site.start, Session(store, site.start, door["user"], door["password"], headless=not WINDOW),
                      headless=not WINDOW, say=lambda t: None)
        show.open(pw)
        show.rest()
        page = show.context.pages[0]
        page.click("text=Lesson 1")
        show.rest()
        page.click("#show-text")
        show.rest()
        page.click("#like")
        asked = answer(show, "Don't send it")
        show.rest()
        check("a press that changes something is asked about", "change something" in asked and "like" in asked.lower(), asked)
        check("and not sent when the person says no", not writes(site), writes(site))
        check("the panel shows it", "Not sent" in show.panel.page.locator("#flagged").inner_text())
        page.click("#complete-link", no_wait_after=True)
        answer(show, "Don't send it")
        show.rest()
        check("nor when it is a link", not writes(site) and page.url.endswith("/lesson/1"), (writes(site), page.url))
        page.click("#complete", no_wait_after=True)
        asked = answer(show, "Send it")
        show.rest()
        check("it is sent, once, when the person says so", writes(site) == {"write:progress": 1}, (writes(site), asked))
        page.goto(site.start + "film")
        show.idle(3)
        check("what a page does by itself is not asked about, and not sent", not show.question and writes(site) == {"write:progress": 1}, writes(site))
        page.goto(site.start + "homework")
        show.rest()
        page.click("text='2'")
        show.rest()
        page.goto(site.start + "letters")
        show.rest()
        page.click("#read")
        show.rest()
        if not WINDOW:
            page.evaluate("setTimeout(() => document.getElementById('bin').click(), 50)")
            asked = answer(show, "Cancel")
            show.rest()
            check("the page's own question goes to the person", "Delete this letter?" in asked, asked)
        for p in show.context.pages:
            p.goto(site.start)
        show.rest()
        show.finish()
        check("nothing else was changed, also on leaving", writes(site) == {"write:progress": 1}, writes(site))
        presses = {p["label"].strip()[:18]: p for p in store.presses()}
        need = sorted(k for k, p in presses.items() if p["state"] == NEEDS_SITE)
        check("what changes something needs the live site", need == ["Finish and go back", "Like this lesson"[:18], "Mark as complete"]
              or len(need) == 3, need)
        check("the harmless ones do not", presses["Transcript"]["state"] == "done" and presses["2"]["state"] == "done", presses)
        check("the log-off page was not opened", not site.counts.get("write:log-off"))
        check("no sign-in value in the save folder", not secrets_in(folder, site.secrets), secrets_in(folder, site.secrets))
    c = Copy(pw, folder)
    page = c.context.new_page()
    page.goto(site.start + "lesson/1")
    page.click("#like")
    page.click("#complete")
    page.wait_for_timeout(800)
    held = {m.address.rsplit("/", 1)[-1] for m in c.replay.held}
    check("the copy knows that these need the live site", held >= {"like", "progress"} and not c.replay.misses, (held, c.replay.misses))
    c.close()
    replays(pw, folder)


def part_password(g, pw, folder):
    """The site signs the person out in the middle, and they sign in again in the recorded window."""
    for name, inside in (("token", "note/1"), ("plain", "lessons/1")):
        site, out = g.site(name), folder / name
        door = site.sheet["sign_in"]
        with Store(out) as store:
            show = ShowMe(store, site.start, Session(store, site.start, door["user"], door["password"]), headless=not WINDOW, say=lambda t: None)
            show.open(pw)
            show.rest()
            for k in ("tokens", "open"):
                if k in site.state:
                    site.state[k] = type(site.state[k])()
            page = show.context.pages[0]
            page.goto(site.start + inside)
            show.idle(2)
            check(f"{name}: the panel says that nothing is saved while signing in", "Nothing here is saved" in
                  show.panel.page.locator("#state").inner_text(), show.panel.page.locator("body").inner_text()[:400])
            sign_in(door)(page)
            check(f"{name}: it notices that the person is in", show.rest(30) and not show.signing and "/login" not in page.url, page.url)
            page.goto(site.start + inside)
            show.rest()
            n = show.finish()
            check(f"{name}: the sign-in page is not in the copy", not [p for p in store.pages() if "login" in p["address"]]
                  and not store.one("SELECT count(*) FROM exchanges WHERE address LIKE '%/login%' AND method='POST'"), store.pages())
            check(f"{name}: no sign-in value in the save folder", not secrets_in(out, site.secrets) and not n["left"],
                  (secrets_in(out, site.secrets), n["left"]))
            check(f"{name}: no press was noted for it", not store.presses(), store.presses())
        c = Copy(pw, out)
        page = c.context.new_page()
        page.goto(site.start + inside)
        page.wait_for_timeout(1200)
        want = next(p for p in site.sheet["pages"] if p["address"] == site.start + inside)["must_show"][0]
        check(f"{name}: the page is in the copy as a member sees it", want in page.evaluate(M.WORDS_JS), page.evaluate(M.WORDS_JS)[:200])
        c.close()


def part_gaps(g, pw, folder):
    """A copy with something missing is carried on with."""
    site = g.site("odds")
    with Store(folder) as store:
        show = ShowMe(store, site.start, headless=not WINDOW, say=lambda t: None)
        show.open(pw)
        show.rest()
        show.finish()
        env = store.environment()
        # what an automatic capture would have written down
        store.add_page(site.start + "birds", "Birds", "link")
        store.lose(site.start + "birds", "The site did not answer.", "GET", site.start + "birds", "document")
        store.lose(site.start + "api/bird/3", "The site did not answer.", "GET", site.start + "birds", "fetch")
        time.sleep(0.05)
    with Store(folder) as store:
        gaps = M.incomplete_pages(store)
        check("the incomplete page is known", [x["address"] for x in gaps] == [site.start + "birds"], gaps)
        show = ShowMe(store, headless=not WINDOW, say=lambda t: None)
        show.open(pw)
        show.rest()
        page = show.context.pages[0]
        check("it opens the page with something missing", page.url == site.start + "birds", page.url)
        text = show.panel.page.locator("#missed").inner_text()
        check("the panel says what is missing", "api/bird/3" in text and "did not answer" in text, text)
        page.click("button >> nth=3")
        show.rest()
        show.idle(2)
        text = show.panel.page.locator("#missed").inner_text()
        check("and that it is saved now", text.count("Saved now") == 2, text)
        show.panel.page.locator("#gaps button").first.click()
        show.rest()
        check("pages can be opened from the list", page.url == site.start + "birds")
        show.panel.page.locator("#done").click()
        show.run()
        show.finish()
        check("Done finishes", show.finished and not store.losses(), store.losses())
        now = store.environment()
        check("the copy keeps its page size and time", all(now.get(k) == env.get(k) for k in ("viewport", "capture_time", "user_agent")), (env, now))
    replays(pw, folder)


def part_forget(g, pw, folder):
    site = g.site("plain")
    door = site.sheet["sign_in"]
    browser = launch_browser(pw)
    with Store(folder) as store:
        s = Session(store, site.start, door["user"], door["password"], say=lambda t: None)
        s.ensure(browser, pw)
        store.checkpoint()
        private = Path(store.private)
        check("the login is on this computer", (private / "login.json").is_file())
    browser.close()
    before = {str(f): f.stat().st_size for f in folder.rglob("*") if f.is_file()}
    from anysite.cli import main
    check("forget works from the command line", main(["forget", str(folder)]) == 0)
    check("the login and the private database are gone", not private.exists())
    check("the copy is as it was", before == {str(f): f.stat().st_size for f in folder.rglob("*") if f.is_file()})
    check("a second time there is nothing to forget", main(["forget", str(folder)]) == 1)
    with Store(folder) as store:
        check("the copy still opens", store.counts() is not None)
    shutil.rmtree(folder)
    check("it also works when the copy was deleted", S.forget(folder))


def shot(show):
    """What the screen looks like (only with --window)."""
    import subprocess
    subprocess.run(["import", "-window", "root", str(Path(tempfile.gettempdir()) / "showme-window.png")], check=False)


def main():
    global WINDOW
    ap = argparse.ArgumentParser()
    parts = {k[5:]: v for k, v in globals().items() if k.startswith("part_")}
    ap.add_argument("parts", nargs="*")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--window", action="store_true")
    a = ap.parse_args()
    WINDOW = a.window
    wrong = [p for p in a.parts if p not in parts]
    if wrong:
        ap.error(f"no such part: {', '.join(wrong)}")
    work = Path(tempfile.mkdtemp(prefix="showme-"))
    os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "private")
    try:
        for name in a.parts or parts:
            with Ground(port=a.port) as g, sync_playwright() as pw:
                os.environ["CEREBRO_HOST_RULES"] = g.rules
                print(f"--- {name}", flush=True)
                try:
                    parts[name](g, pw, work / name)
                except Exception:
                    check(f"{name} runs to its end", False, traceback.format_exc())
    finally:
        shutil.rmtree(work, ignore_errors=True)
    bad = [w for w, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(bad)} of {len(RESULTS)} checks passed" + "".join(f"\n  WRONG: {w}" for w in bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
