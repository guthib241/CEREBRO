"""Checks of the search and the report of the any-site engine (anysite/search.py, anysite/report.py).

    python tests/anysite_search_check.py [--quick] [--port N] [--sites plain,soft] [--keep]
    --quick: without the browser part

The browser part records some of the made-up sites in tests/sites/ on this computer, then searches the
copies, reads the reports and opens the search panel with the network cut. Nothing on the internet is contacted.
"""
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
work = Path(tempfile.mkdtemp(prefix="anysite_search_"))
os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "private")

from anysite import report, search  # noqa: E402
from anysite.gate import Ledger  # noqa: E402
from anysite.store import Store  # noqa: E402

fails = []
SITES = sys.argv[sys.argv.index("--sites") + 1].split(",") if "--sites" in sys.argv else ["plain", "soft", "downloads", "hidden", "strict"]


def check(ok, what, more=""):
    print(("  ok   " if ok else "  FAIL ") + what + (f"   [{str(more)[:600]}]" if not ok and more != "" else ""), flush=True)
    if not ok:
        fails.append(what)


HTML = [("content-type", "text/html; charset=utf-8")]
JSON = [("content-type", "application/json")]
S = "https://site.test"


def page(store, path, title, body, how="link"):
    store.add_exchange("GET", S + path, 200, HTML, f"<title>{title}</title><body>{body}</body>".encode(), page=S + path, resource_type="document")
    store.add_page(S + path, title, how, document=S + path)


def example(folder):
    """A small copy, made without a browser."""
    s = Store(folder)
    page(s, "/", "Home", "<script>var hidden='waterfall'</script><style>.x{}</style><h1>Rivers &amp; lakes</h1><p>The <b>caf\u00e9</b> by the "
         "slow water.</p><p>Hello, Zo\u00eb Marsh!</p><p>Ask help@site.test</p>")
    page(s, "/long", "Mountains", "<p>" + "Filler words stand here. " * 200 + "The granite summit is cold. " + "More filler text. " * 200 + "</p>")
    page(s, "/ja", "\u65e5\u672c\u8a9e", "<p>\u6771\u4eac\u306e\u5ddd\u306f\u9577\u3044\u3067\u3059</p>")
    page(s, "/none", "Not found", "<h1>Page not found</h1>")
    page(s, "/lesson-404", "What 404 means", "<p>404 means that a page was not found. " + "This is a lesson. " * 100 + "</p>")
    s.add_exchange("GET", S + "/f?id=1", 200, [("content-type", "application/pdf"), (
        "content-disposition", "attachment; filename*=UTF-8''Fractions%20%E2%80%93%20sheet.pdf")], b"%PDF-1.4 made up", page=S + "/", resource_type="document")
    s.add_exchange("GET", S + "/talk.vtt", 200, [("content-type", "text/vtt")], b"WEBVTT\n\n00:01.000 --> 00:02.000\nWe speak of glaciers\n",
                   page=S + "/", resource_type="texttrack")
    s.add_exchange("GET", S + "/api/me", 200, JSON, json.dumps({"data": {"firstName": "Zo\u00eb", "lastName": "Marsh", "email": "zoe.marsh@school.test"}}).encode(),
                   page=S + "/", resource_type="fetch")
    s.add_exchange("GET", S + "/api/comments", 200, JSON, json.dumps([{"user": {"name": "Other Person", "email": "other@school.test"}}]).encode(),
                   page=S + "/", resource_type="fetch")
    for path, status, kind in (("/gone.png", 404, "image"), ("/private", 403, "document"), ("/v.mp4?Expires=1&Signature=abc", 403, "media"),
                               ("/slow", 503, "fetch"), ("/later", 500, "fetch"), ("/later", 200, "fetch"), ("/collect", 500, "xhr")):
        s.add_exchange("GET", S + path, status, JSON, b"{}", page=S + "/", resource_type=kind)
    s.add_exchange("GET", S + "/events", 200, [("content-type", "text/event-stream")], b"data: 1\n\n", page=S + "/", resource_type="eventsource", body_state="stream")
    s.lose(S + "/film.mpd", "The video is copy-protected.", page=S + "/", resource_type="media")
    s.lose(S + "/huge.bin", "The file is too big for the disk.", page=S + "/")
    s.lose(S + "/half.zip", "The site stopped in the middle of the file.", page=S + "/")
    press = s.add_press(S + "/", "#like", "Like")
    s.refuse("POST", S + "/api/like", "it changes something", S + "/", "write", press)
    s.refuse("POST", S + "/api/viewed", "a progress report", S + "/", "progress")
    s.refuse("GET", S + "/files/plan.docx", "a counted file", S + "/", "counted")
    return s


# ------------------------------------------------------------------------------------------ the parts
print("Finding words")
real_fts = search.has_fts5
for name, fts in (("with the word index", True), ("without it", False)):
    search.has_fts5 = real_fts if fts else (lambda store: False)
    s = example(work / ("copy " + name))
    if fts and not real_fts(s):
        print("  (this computer's SQLite has no FTS5)")
        continue

    def where(words, **k):
        return [r["address"][len(S):] for r in search.search(s, words, **k)]
    check(search.index_saved(s) > 0 and search.index_saved(s) == 0, f"{name}: everything is read once")
    check(where("cafe") == ["/"] and where("CAF\u00c9 WATER") == ["/"], f"{name}: accents and capitals do not matter", where("cafe"))
    check(where("moun") == ["/long"], f"{name}: the beginning of a word is enough", where("moun"))
    check(where("ountains") == [], f"{name}: the middle of a word is not", where("ountains"))
    check(where('"slow water"') == ["/"] and where('"water slow"') == [], f"{name}: words in quotes stand together", where('"water slow"'))
    check(where("granite water") == [], f"{name}: all words must be there", where("granite water"))
    check(where("waterfall") == [], f"{name}: scripts are not text", where("waterfall"))
    check(where("\u5ddd") == ["/ja"] and where("\u6771\u4eac") == ["/ja"], f"{name}: Japanese, written without spaces", where("\u5ddd"))
    check(where("glaciers") == ["/talk.vtt"] and where("fractions") == ["/f?id=1"], f"{name}: files by name and subtitles", where("fractions"))
    check(search.search(s, "fractions")[0]["open"] == S + "/", f"{name}: a file that is only downloaded opens on its page")
    r = search.search(s, "granite summit")[0]
    check([r["snippet"][a:b] for a, b in r["marks"]] == ["granite", "summit"] and len(r["snippet"]) < 200 and r["snippet"].startswith("... "),
          f"{name}: the line around the words", r)
    for odd in ('"', "* OR (", "-", "a AND", "NEAR(x", "'; DROP", "\u0000", "caf\u00e9 +", "x" * 5000, "%_"):
        try:
            search.search(s, odd)
        except Exception as e:
            check(False, f"{name}: odd words do not stop it: {odd[:20]!r}", e)
    s.close()
search.has_fts5 = real_fts

print("Words that came with a press")


class FakePage:
    """What note_page() and note_press() use of a Playwright page."""

    def __init__(self, url, title, text, links=()):
        self.url, self.now = url, {"title": title, "text": text, "links": list(links)}
        self.main_frame = SimpleNamespace(evaluate=lambda js: self.now)
        self.frames = [self.main_frame]


s = Store(work / "states")
p = FakePage(S + "/a", "Animals", "Animals\nCats\nMore", [(S + "/b#x", "Next"), (S + "/b", "Next")])
s.add_page(p.url, "Animals")
check(search.note_page(s, p) and not search.note_page(s, p, once=True), "a page is read, and with once only once")
p.now["text"] = "Animals\nCats\nDogs sleep\nMore"
check(search.note_press(s, p, "More", 7) and s.one("SELECT text FROM search_texts WHERE kind='state'") == "Dogs sleep", "only the new lines are kept")
check(not search.note_press(s, p, "More", 8), "a press that shows nothing new is not kept")
r = search.search(s, "dogs")
check(len(r) == 1 and (r[0]["kind"], r[0]["state"], r[0]["press"]) == ("state", "More", 7), "it is found with the button that showed it", r)
r = search.search(s, "cats dogs")
check(len(r) == 1 and r[0]["kind"] == "page", "words spread over a page and its press find the page", r)
p.url = S + "/b"
check(search.note_press(s, p, "Go", 9) and s.one("SELECT count(*) FROM search_texts WHERE kind='page'") == 2, "a press that leads elsewhere is a page")
check([(x["address"], x["label"]) for x in search.links(s)] == [(S + "/b", "Next")], "links are kept once")
p.url, p.wait_for_timeout = S + "/b#/two", lambda ms: p.now.update(text="Second view")
search.note_page(s, p)
check([r["address"] for r in search.search(s, "second view")] == [S + "/b#/two"], "a view that is a moment late is read when it is there")
p.url = S + "/b"
SECRET = "Zq8-kT5_vN2wLr7Xy4Bp"
p.now["text"] = f"Your key is {SECRET} today"
search.note_page(s, p)
s.add_secret(SECRET, "a key")
s.checkpoint(final=True)
raw = b"".join(f.read_bytes() for f in (work / "states").rglob("*") if f.is_file())
check(SECRET.encode() not in raw and b"kT5" not in raw, "a sign-in value learned later is gone from the texts and the index")
check(search.search(s, "key today") and not search.search(s, "kT5") and not search.search(s, SECRET), "and can't be found")
s.run("INSERT INTO search_index(search_index, rank) VALUES('integrity-check', 1)")
s.close()
os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "another computer")
s = Store(work / "states")
check([r["press"] for r in search.search(s, "dogs")] == [7], "the copy can be searched on another computer")
s.close()
os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "private")

print("The report")
s = Store(work / "copy with the word index")
facts = report.write_report(s)
got = {x["address"][len(S):]: x["group"] for x in facts["not_saved"]}
want = {"/gone.png": "gone", "/private": "refused", "/v.mp4?Expires=1&Signature=abc": "expired", "/slow": "no_answer", "/events": "stream",
        "/film.mpd": "protected", "/huge.bin": "too_large", "/half.zip": "cut", "/none": "gone"}
check(got == want, "everything missing is listed once, for the right reason", {k: (got.get(k), want.get(k)) for k in got.keys() | want.keys() if got.get(k) != want.get(k)})
check(facts["unimportant"] == 1, "counting services are not held against the copy", facts["unimportant"])
check([(x["label"], x["address"]) for x in facts["needs_live"]] == [("Like", S + "/api/like")] and facts["silent"] == 1, "what the gate refused, with its button", facts["needs_live"])
mine = {x["what"]: x for x in facts["personal"]["mine"]}
check(mine["your e-mail address"]["value"] == "zoe.marsh@school.test" and mine["your name"]["value"] == "Zo\u00eb Marsh", "the signed-in person is recognised", mine)
check(mine["your name"]["pages"] == [S + "/"] and mine["your e-mail address"]["data"] == [S + "/api/me"], "and where they appear", mine)
check("Other Person" not in str(mine) and [x["value"] for x in facts["personal"]["others"]] == ["help@site.test"], "other people are not taken for them", facts["personal"])
text = facts["html"].read_text("utf-8")
table = facts["csv"].read_text("utf-8-sig")
check("zoe.marsh" not in text + table and "Marsh" not in text + table and "z********@school.test" in text, "the report does not spell the person out")
rows = list(csv.DictReader(table.splitlines()))
check({"Saved", "Not saved", "Partly saved", "Still to download", "Needs the live site", "Personal data"} == {r["Part"] for r in rows}, "the table has every part", {r["Part"] for r in rows})
check(any(r["Name"] == "Fractions \u2013 sheet.pdf" and r["Type"] == "PDF documents" for r in rows), "files carry the name the site gives them")
check(S + "/none" not in [p["address"] for p in facts["pages"]] and S + "/lesson-404" in [p["address"] for p in facts["pages"]],
      "a page that says it is not there is not counted as saved, a lesson about it is")
check(all(x in " ".join(report.in_words(facts)) for x in ("NOT SAVED", "Not on the site any more", "BEFORE YOU SHARE")), "the short version says the same")


class Balanced(HTMLParser):
    def __init__(self):
        super().__init__()
        self.open, self.bad = [], []

    def handle_starttag(self, tag, attrs):
        if tag not in ("meta", "link", "br"):
            self.open.append(tag)

    def handle_endtag(self, tag):
        if not self.open or self.open.pop() != tag:
            self.bad.append(tag)


b = Balanced()
b.feed(text)
check(not b.bad and not b.open, "the page is well formed", (b.bad, b.open))
report.save_proof(s, False, ["One picture is <missing>."])
s.add_page(S + "/x", '=cmd|"<script>alert(1)</script>')
facts = report.write_report(s)
check("<script" not in facts["html"].read_text("utf-8") and '"\'=cmd' in facts["csv"].read_text("utf-8-sig"), "titles can't run as scripts or formulas")
check("One picture is &lt;missing&gt;." in facts["html"].read_text("utf-8"), "the result of the check is in the report")
sha = s.one("SELECT body FROM exchanges WHERE address LIKE '%f?id=1'")
s.checkpoint()
s.body_path(sha).write_bytes(b"%PDF")
check([x["group"] for x in report.collect(s)["not_saved"] if "f?id=1" in x["address"]] == ["damaged"], "a damaged file is reported")
s.close()

print("The estimate")
check([report.size_in_words(t) for t in ("Plan (2.3 MB)", "1,5 Mo", "812 KB", "2 bytes", "Unit 3", "MB")] == [2300000, 1500000, 812000, 2, None, None], "sizes are read from the words of a link")
files = [{"address": f"{S}/{i}.pdf", "kind": "documents", "size": 1000000 if i % 2 else None} for i in range(120)]
e = report.estimate(files=files, limit=50, period="day")
check((e["count"], e["known_size"], e["unknown_sizes"], e["periods"]) == (120, 60000000, 60, 3), "120 files at 50 a day take 3 days", e["words"])
clock = [1_800_000_000.0]
led = Ledger(work / "ledger.sqlite", limit=50, period="day", clock=lambda: clock[0])
for i in range(30):
    led.commit(led.reserve("documents", files[i]["address"]), f"{i:064d}", 10)
e = report.estimate(ledger=led, files=files)
check((e["count"], e["left_now"], e["periods"]) == (90, 20, 3), "files already paid for are left out, and what is left today counts", e["words"])
for i in range(30, 50):
    led.commit(led.reserve("documents", files[i]["address"]), f"{i:064d}", 10)
e = report.estimate(ledger=led, files=files)
check((e["count"], e["left_now"], e["periods"]) == (70, 0, 3) and "used up" in e["words"][-1], "an allowance that is used up", e["words"])
check(report.estimate(files=files)["periods"] is None and report.estimate(files=[])["words"] == ["There is nothing left to download."], "no allowance, and nothing to do")
check(report.estimate(files=files, limit=50, period="24h")["words"][-1].endswith("about 48 hours.") or "2 days" in report.estimate(files=files, limit=50, period="24h")["words"][-1], "an allowance by hours", report.estimate(files=files, limit=50, period="24h")["words"])
led.close()


# ------------------------------------------------------------------------------------------ the browser
def record(playwright, ground, name, folder):
    """Browse a made-up site the way the explorer does, with the real gate: every page, every harmless press."""
    from anysite.gate import Gate
    from anysite.recorder import Recorder, recording_options
    from anysite.wire import launch_browser
    site = ground.site(name)
    site.reset()
    sheet = site.sheet
    with Store(folder) as store:
        browser = launch_browser(playwright, headless=True)
        try:
            context = browser.new_context(**recording_options())
            gate = Gate(context, "explore")
            rec = Recorder(context, store, gate)
            p = context.new_page()

            def go(address):
                gate.leave(p)
                p.goto("about:blank")              # a new part after the # alone would not load the page again
                p.goto(address, wait_until="load")

            def sign_in():
                door = sheet["sign_in"]
                p.goto(door["login_url"])
                p.locator("input[type=email]").fill(door["user"])
                p.locator("input[type=password]").fill(door["password"])
                with gate.signing_in():
                    p.locator("button[type=submit]").click()
                    p.wait_for_load_state("load")
                    rec.wait_quiet(p)
            if sheet["sign_in"]:
                sign_in()
            for address in dict.fromkeys([x["address"] for x in sheet["pages"]] + [x["page"] for x in sheet["states"]] +
                                         ([x["address"] for x in sheet["gaps"]] if name != "plain" else [])):
                for _ in range(3):
                    go(address)
                    rec.wait_quiet(p)
                    if "session has expired" in p.inner_text("body"):
                        sign_in()
                    elif "Too many visitors" in p.inner_text("body"):
                        p.wait_for_timeout(2300)
                    else:
                        break
                gate.wait_settled(p)
                rec.on_page(p.url, p.title(), "link")
                buttons = p.locator("button, [role=tab], summary, a[href]")
                for i in range(min(buttons.count(), 25)):
                    if not buttons.nth(i).is_visible():
                        continue
                    about = gate.describe(buttons.nth(i))
                    if not gate.may_press(about)[0] or about.get("href") and not about["href"].startswith("#"):
                        continue
                    label = " ".join((about.get("name") or "").split())
                    number = rec.note_press(p, about["find"], label)
                    try:
                        buttons.nth(i).click(timeout=3000)
                        rec.wait_quiet(p, timeout_ms=8000)
                        rec.press_done(number, "")
                    except Exception:
                        rec.press_done(number, "", "failed")
                    if p.url != address:
                        go(address)
                        rec.wait_quiet(p)
            rec.close()
            context.close()
        finally:
            browser.close()
    return site


def command(*words):
    r = subprocess.run([sys.executable, str(ROOT / "cerebro_any.py"), *map(str, words)], capture_output=True, text=True, encoding="utf-8",
                       timeout=300, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return r.returncode, r.stdout + r.stderr


def everything_written(folder):
    return "".join(f.read_text("utf-8", "replace") for f in Path(folder).glob("REPORT*"))


def browser_part(port):
    from playwright.sync_api import sync_playwright

    from anysite.replay_core import answer_from_store, context_options
    from anysite.wire import launch_browser
    from sites.server import Ground

    with Ground(port=port) as ground, sync_playwright() as pw:
        os.environ["CEREBRO_HOST_RULES"] = ground.rules
        for name in SITES:
            print(f"The site {name}")
            folder = work / name
            site = record(pw, ground, name, folder)
            sheet = site.sheet
            made = [k for k in site.counts if k.startswith("write:") and site.counts[k]]
            check(not made, "nothing was changed on the site", made)
            check((folder / "REPORT.html").is_file() and (folder / "REPORT.csv").is_file(), "the report is there when the recording ends")
            written = everything_written(folder)
            facts = None
            with Store(folder) as store:
                facts = report.collect(store)
                opened = {x["address"] for x in sheet["pages"]}
                for e in sheet["pages"]:
                    words = e["must_show"][0]
                    found = [r["address"] for r in search.search(store, f'"{words}"', 50)]
                    check(e.get("ends_at", e["address"]) in found, f"\"{words}\" finds {e['address']}", found)
            missing = [g["address"] for g in sheet["gaps"] if g["address"] not in written.replace("&amp;", "&")]
            check(not missing, "every gap of the answer sheet is in the report", missing)
            wrong = [x for x in facts["not_saved"] if x["address"] in opened]
            check(not wrong, "no page that was saved is called missing", wrong)
            leaks = [v[:4] for v in site.secrets if v in written]
            check(not leaks, "no sign-in value is in the report", leaks)
            if name == "plain":
                who = {x["what"]: x for x in facts["personal"]["mine"]}
                check(who.get("your name", {}).get("value") == "Sam Sample" and len(who["your name"]["pages"]) >= 6, "the person's name is found on every page", who)
                check("Sam Sample" not in written, "and not written out in the report")
                check(any(x["label"] == "Log out" for x in facts["needs_live"]), "Log out needs the live site", facts["needs_live"])
                code, out = command("search", folder, "folding", "rock")
                check(code == 0 and "http://plain.test/lessons/2" in out, "the search command", out)
                check(command("search", folder, "xylophone")[0] == 1 and command("search", work / "nowhere", "x")[0] == 1, "it says so when there is nothing")
                code, out = command("report", folder, "--allowance", "2", "--per", "day")
                check(code == 0 and "SAVED" in out and "REPORT.html" in out and "http://plain.test/gone" in out, "the report command", out)
            if name == "soft":
                kinds = {x["address"]: x["group"] for x in facts["not_saved"]}
                check(kinds.get("http://soft.test/planet/99") == "gone" and kinds.get("http://soft.test/staff") == "refused",
                      "a page that politely says 'not found' is not called saved", kinds)
                with Store(folder) as store:
                    check((json.loads((store.private / "person.json").read_text("utf-8"))).get("email") == sheet["sign_in"]["user"], "the name typed at signing in is known on this computer only")
                    check(sheet["sign_in"]["user"].encode() not in b"".join(f.read_bytes() for f in folder.rglob("*") if f.is_file()), "and is not in the copy")
            if name == "downloads":
                est = facts["estimate"]
                check(est["count"] == len(sheet["files"]), "the estimate counts every counted file once", [f["address"] for f in est["files"]])
                check(not site.counts.get("counted downloads"), "and none was downloaded for it", dict(site.counts))
            if name == "hidden":
                with Store(folder) as store:
                    states = [r for r in store.rows("SELECT * FROM search_texts WHERE kind='state'")]
                    check(states, "texts that only a press shows can be found")
                    for r in states[:3]:
                        words = r["text"].split("\n")[0]
                        hit = search.search(store, f'"{words}"')
                        check(any(h["press"] == r["press"] for h in hit), f"\"{words[:40]}\" is found, after pressing \"{r['state']}\"", hit)
            panel_part(pw, folder, sheet, launch_browser, context_options, answer_from_store)
        os.environ.pop("CEREBRO_HOST_RULES")
        look_at_the_report(pw)


def panel_part(pw, folder, sheet, launch_browser, context_options, answer_from_store):
    from sites.walk import WORDS_JS
    with Store(folder) as store:
        browser = launch_browser(pw, headless=True, offline=True)
        try:
            context = browser.new_context(**context_options(store))
            replay = answer_from_store(context, store)
            panel = search.install_panel(context, store)
            p = context.new_page()
            trouble = []
            p.on("pageerror", lambda e: trouble.append(str(e)))
            p.on("console", lambda m: trouble.append(m.text) if m.type == "error" and re.search("refused|violates|requires", m.text, re.I) else None)
            p.goto(sheet["start"], wait_until="load")
            p.wait_for_timeout(300)
            trouble.clear()
            before = len(replay.misses)
            target = sheet["pages"][-1] if not sheet["pages"][-1].get("ends_at") else sheet["pages"][-2]
            p.keyboard.press("Control+Shift+F")
            p.wait_for_timeout(300)
            check(p.evaluate("document.activeElement.localName") == "cerebro-search", "the key opens the panel, ready to type")
            p.keyboard.type(f'"{target["must_show"][0]}"')
            p.wait_for_timeout(900)
            (work / "shots").mkdir(exist_ok=True)
            p.screenshot(path=str(work / "shots" / f"{sheet['site']}-panel.png"))
            p.keyboard.press("Escape")
            check(p.locator("cerebro-search").count() == 0, "Escape closes it")
            wanted = search.search(store, f'"{target["must_show"][0]}"')[0]
            panel.show(p, f'"{target["must_show"][0]}"')
            p.wait_for_timeout(700)
            p.keyboard.press("Enter")
            try:
                p.wait_for_url(lambda u: search.page_name(u) == wanted["open"], timeout=8000)
                p.wait_for_function(f"w => ({WORDS_JS})().includes(w)", arg=target["must_show"][0], timeout=8000)
                ok = True
            except Exception as e:
                ok = str(e).split("\n")[0]
            check(ok is True, "Enter opens the best place", (ok, p.url, wanted["open"]))
            if sheet["site"] == "hidden":          # the player can take over, to repeat the press that showed a text
                context = browser.new_context(**context_options(store))
                answer_from_store(context, store)
                taken = []
                search.install_panel(context, store, on_open=lambda page, r: taken.append((page, r["state"], r["press"])))
                q = context.new_page()
                q.goto(sheet["start"], wait_until="load")
                q.evaluate("() => { const f = document.createElement('iframe'); f.srcdoc = '<input autofocus>'; document.body.append(f); }")
                q.wait_for_timeout(500)
                q.frames[-1].locator("input").press("Control+Shift+F")
                q.wait_for_timeout(300)
                check(q.evaluate("document.activeElement.localName") == "cerebro-search", "the key works from inside a frame too")
                q.keyboard.type("Bring a ruler")
                q.wait_for_timeout(700)
                q.keyboard.press("Enter")
                q.wait_for_timeout(300)
                check(len(taken) == 1 and taken[0][0] == q and taken[0][2] and q.url == sheet["start"], "the player is told which press to repeat", taken)
            check(not trouble and len(replay.misses) == before, "without an error in the page or a request of its own", (trouble, replay.misses[before:]))
        finally:
            browser.close()


def look_at_the_report(pw):
    browser = pw.chromium.launch(executable_path=os.environ.get("CEREBRO_BROWSER") or None)
    for name, more in (("plain", {}), ("downloads", {"color_scheme": "dark"}), ("soft", {"viewport": {"width": 390, "height": 800}})):
        if name not in SITES:
            continue
        p = browser.new_page(**more)
        asked = []
        p.on("request", lambda r: asked.append(r.url) if r.url.startswith("http") else None)
        p.goto((work / name / "REPORT.html").as_uri())
        wide = p.evaluate("document.documentElement.scrollWidth - innerWidth")
        check(wide <= 0 and not asked, f"the report of {name} fits its window and asks the internet for nothing", (wide, asked))
        p.screenshot(path=str(work / "shots" / f"{name}-report.png"), full_page=True)
    browser.close()


if "--quick" not in sys.argv:
    browser_part(int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 0)
if "--keep" in sys.argv:
    print("Kept in", work)
else:
    shutil.rmtree(work, ignore_errors=True)
print(f"\n{len(fails)} failed" if fails else "\nAll passed")
sys.exit(bool(fails))
