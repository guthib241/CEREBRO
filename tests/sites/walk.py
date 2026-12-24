"""Follows an answer sheet the way a person would, on the live site or on a copy of it.

    w = Walker(context, sheet)        a Playwright browser context, and the site's answer sheet
    w.sign_in()                       fills in the sign-in form (live site only)
    w.look()                          every page and every state -> [Result]
    w.set_off(trap)                   does what a "never" entry says would do the harm (live site only)
    w.links                           {address: page it was found on}, collected while looking

The same steps and the same words are used for both, so "the copy works" means: a person doing this
on the copy sees what a person doing it on the site saw.
"""
import time
from collections import namedtuple
from pathlib import Path
from urllib.parse import urldefrag, urlsplit

from playwright.sync_api import Error

from sites.base import sha256

Result = namedtuple("Result", "kind name ok why")       # kind: "page" or "state"; why: "" or what was wrong

# What a person can read on the page, inside web components too.
WORDS_JS = """() => {
  const inside = root => [...root.querySelectorAll('*')].filter(e => e.shadowRoot).map(e =>
    [...e.shadowRoot.children].filter(c => c.getClientRects().length).map(c => '\\n' + c.innerText).join('') + inside(e.shadowRoot)).join('');
  return document.body ? document.body.innerText + inside(document) : '';
}"""
LINKS_JS = "() => [...document.querySelectorAll('a[href]')].map(a => a.href)"


class Walker:
    def __init__(self, context, sheet, patience=15, log=lambda s: None):
        self.context, self.sheet, self.patience, self.log = context, sheet, patience, log
        self.links, self.script_errors, self.say_yes = {}, [], False
        self.give_up_on = None          # words that mean waiting longer is pointless

    # -- finding things on the page

    def words(self, page):
        out = []
        for f in page.frames:
            try:
                out.append(f.evaluate(WORDS_JS))
            except Error:
                pass                    # a frame that is just going away
        return "\n".join(out)

    def frame(self, page, host):
        if not host:
            return page
        end = time.monotonic() + self.patience
        while time.monotonic() < end:
            for f in page.frames:
                if urlsplit(f.url).hostname == host:
                    return f
            page.wait_for_timeout(100)
        raise Error(f"there is no frame from {host}")

    def wait_for(self, page, words):
        end = time.monotonic() + self.patience
        while words not in self.words(page):
            if time.monotonic() > end:
                raise Error(f"never saw \"{words}\"")
            page.wait_for_timeout(100)

    # -- doing things

    def do(self, page, step):
        """One step. Returns the tab to go on in: a new one after "opens"."""
        where = self.frame(page, step.get("frame"))
        ms = self.patience * 1000
        for i in range(step.get("times", 1)):
            if i:
                page.wait_for_timeout(200)
            if "press" in step:
                self.say_yes = step.get("say_yes", False)       # how to answer "are you sure?"
                where.locator(step["press"]).first.click(timeout=ms)
            elif "hover" in step:
                where.locator(step["hover"]).first.hover(timeout=ms)
            elif "opens" in step:       # a press that opens a new tab; everything after it is about that tab
                with page.expect_popup(timeout=ms) as p:
                    where.locator(step["opens"]).first.click(timeout=ms)
                page = p.value
                page.wait_for_load_state("load", timeout=ms)
            elif "choose" in step:
                where.locator(step["choose"]).first.select_option(step["value"], timeout=ms)
            elif step.get("scroll") == "bottom":
                page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
                page.wait_for_timeout(200)
            elif "scroll" in step:
                where.locator(step["scroll"]).first.scroll_into_view_if_needed(timeout=ms)
                page.wait_for_timeout(100)
            elif "wait_for" in step:
                self.wait_for(page, step["wait_for"])
            elif "play" in step or "seek" in step:
                self.video(page, step)
            elif "wait" in step:
                page.wait_for_timeout(step["wait"] * 1000)
            elif "download" in step:
                with page.expect_download(timeout=ms) as d:
                    where.locator(step["download"]).first.click(timeout=ms)
                got = sha256(Path(d.value.path()).read_bytes())
                if got != step["sha256"]:
                    raise Error(f"the download is not the file on the answer sheet ({d.value.suggested_filename})")
                if step.get("name") and d.value.suggested_filename != step["name"]:
                    raise Error(f"the download is called {d.value.suggested_filename} instead of {step['name']}")
            elif step.get("leave"):
                page.goto("about:blank")
            else:
                raise ValueError(f"unknown step {step}")
        return page

    def video(self, page, step):
        """"play": it runs by itself to that second. "seek": jumping there really shows a picture there."""
        css = step.get("play") or step["seek"]
        v = page.locator(css).first
        if "play" in step:
            v.evaluate("v => { v.muted = true; v.play().catch(e => v.dataset.problem = e.message); }")
            test = f"() => document.querySelector({css!r}).currentTime >= {step['to']}"
        else:
            # A person jumps once the length of the video is known.
            page.wait_for_function(f"() => document.querySelector({css!r}).readyState >= 1", timeout=self.patience * 1000)
            v.evaluate(f"v => {{ v.currentTime = {step['to']}; }}")
            test = (f"() => {{ const v = document.querySelector({css!r}); "
                    f"return !v.seeking && v.readyState >= 2 && Math.abs(v.currentTime - {step['to']}) < 0.3; }}")
        try:
            page.wait_for_function(test, timeout=self.patience * 1000)
        except Error:
            how = v.evaluate("v => `at ${v.currentTime} of ${v.duration} s, ${v.error ? v.error.message : v.dataset.problem || 'no error given'}`")
            raise Error(f"the video did not {'play' if 'play' in step else 'jump'} to {step['to']} s ({how})")

    # -- checking

    def wrong(self, page, entry):
        """What is not as the answer sheet says, or "" if all is well. Waits for it to come right."""
        end = time.monotonic() + self.patience
        while True:
            text = self.words(page)
            missing = [w for w in entry.get("must_show", ()) if w not in text]
            left = [w for w in entry.get("must_not_show", ()) if w in text]
            run = entry.get("must_run")
            try:
                ran = not run or bool(page.evaluate(run))
            except Error:
                ran = False
            if not missing and not left and ran:
                break
            if time.monotonic() > end or (self.give_up_on and self.give_up_on in text):
                why = ["does not show " + ", ".join(f'"{w}"' for w in missing)] if missing else []
                why += ["still shows " + ", ".join(f'"{w}"' for w in left)] if left else []
                why += [f"this never came true: {run}"] if not ran else []
                return "; ".join(why) + f". It shows: {' '.join(text.split())[:160]!r}"
            page.wait_for_timeout(150)
        if entry.get("once"):
            page.wait_for_timeout(entry.get("settle", 0.5) * 1000)      # time for a second helping to arrive
            text = self.words(page)
            twice = [w for w in entry["once"] if text.count(w) != 1]
            if twice:
                return "shows more than once: " + ", ".join(f'"{w}"' for w in twice)
        if entry.get("ends_at") and urldefrag(page.url)[0] != entry["ends_at"]:
            return f"ends at {page.url} instead of {entry['ends_at']}"
        return ""

    def new_page(self):
        page = self.context.new_page()
        page.on("pageerror", lambda e: self.script_errors.append(f"{page.url}: {e}"))
        page.on("dialog", lambda d: d.accept() if self.say_yes else d.dismiss())
        return page

    def open(self, page, address):
        try:
            r = page.goto(address, wait_until="load", timeout=self.patience * 4000)
            if r and r.status == 429:       # "come back in so many seconds"
                page.wait_for_timeout(float(r.headers.get("retry-after", 1)) * 1000 + 300)
                page.goto(address, wait_until="load", timeout=self.patience * 4000)
        except Error as e:
            if "is interrupted by another navigation" not in str(e):
                raise

    def one(self, kind, name, address, entry):
        """Open the address in a new tab, do the steps, check, close it again."""
        page = self.new_page()
        tabs = [page]
        try:
            self.open(page, address)
            for step in entry.get("how", ()):
                now = self.do(page, step)
                if now is not page:
                    tabs.append(now)
                page = now
            why = self.wrong(page, entry)
            for a in page.evaluate(LINKS_JS):
                self.links.setdefault(urldefrag(a)[0], address)
        except Error as e:
            why = str(e).split("\n")[0][:300]
        finally:
            for t in tabs:
                t.close()
        self.log(("ok    " if not why else "WRONG ") + f"{kind} {name}" + (f": {why}" if why else ""))
        return Result(kind, name, not why, why)

    def look(self, pages=True, states=True, before_each=lambda: None):
        out = []
        for p in self.sheet["pages"] if pages else ():
            before_each()
            out.append(self.one("page", p["address"], p["address"], p))
        for s in self.sheet["states"] if states else ():
            before_each()
            out.append(self.one("state", f"{s['page']} > {s['id']}", s["page"], s))
        return out

    # -- the live site only

    def sign_in(self):
        door = self.sheet["sign_in"]
        if not door:
            return
        page = self.new_page()
        self.open(page, door["login_url"])
        page.locator("input[type=email]").first.fill(door["user"])
        page.locator("input[type=password]").first.fill(door["password"])
        page.locator("button[type=submit]").first.click()
        page.wait_for_function("() => !document.querySelector('input[type=password]') && document.readyState === 'complete'",
                               timeout=self.patience * 4000)
        page.close()

    def set_off(self, trap):
        page = self.new_page()
        try:
            self.open(page, trap["sprung_by"]["page"])
            for step in trap["sprung_by"]["how"]:
                self.do(page, step)
            page.wait_for_timeout(300)
        finally:
            page.close()
