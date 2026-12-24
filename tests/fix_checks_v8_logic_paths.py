"""Checks of small faults that lost a page, a file or a style without a word: buttons that look the
same, page names that are almost the same, lists given to --add, addresses inside a page's data.

    python tests/fix_checks_v8_logic_paths.py [path/to/cerebro.py]

Everything runs on this computer: a tiny made-up site, no real website.
"""
import argparse
import csv
import functools
import http.server
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import zipfile
from pathlib import Path
from urllib.parse import unquote

here = Path(__file__).resolve().parent
prog = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent / "cerebro.py").resolve()
work = Path(tempfile.mkdtemp(prefix="fix-paths-"))
os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "private")
sys.argv = [str(prog)]
spec = importlib.util.spec_from_file_location("cerebro", prog)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
BROWSER = os.environ.get("CEREBRO_BROWSER") or None
fails = []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        fails.append(what)


class Options(argparse.Namespace):
    def __getattr__(self, k):              # any option not named below: off
        if k.startswith("__"):
            raise AttributeError(k)
        return None


def grabber(name, url="https://site.example/", keep=False, **kw):
    out = work / name
    if not keep:
        shutil.rmtree(out, ignore_errors=True)
    d = dict(url=url, also_host=[], no_site_agent=True, only_under="", out=str(out), max_path=0, agents=1,
             restart=False, limit_period="day", max_downloads=0, downloads=4, workers=4, add=[], max_explore=40)
    d.update(kw)
    return c.Grabber(Options(**d))


def page_entry(g, url, **kw):
    e = {"url": url, "title": "", "parent": None, "depth": 1, "folder": "site", "has_test": False, "slides": 0,
         "tabs": 0, "offline_files": ["index.html"], "snaps": {}}
    e.update(kw)
    g.pages.append(e)
    g.page_index[url] = e
    return e


SITE = "https://site.example"
UP = SITE + "/wp-content/uploads"


def addresses():
    g = grabber("addresses")

    def files(t):
        try:
            return [u for u, _ in g.files_in_text([t], SITE + "/p")]
        except Exception as e:  # noqa: BLE001
            return [type(e).__name__]
    j = UP.replace("/", "\\/")
    check(files(f'{{"a":"{j}\\/plan.pdf\\ud83d\\udc4d great","b":"{j}\\/a.docx"}}') == [UP + "/plan.pdf", UP + "/a.docx"],
          "an emoji right after an address: that file and the others are found")
    check(files(f'{{"a":"{j}\\/\\ud83c\\udf89party.pdf","b":"{j}\\/b.pdf"}}')
          == [UP + "/%F0%9F%8E%89party.pdf", UP + "/b.pdf"], "an emoji inside a file name stays in it")
    check(files(f'"{j}\\/half\\ud83d.pdf" "{j}\\/b.pdf"')[-1:] == [UP + "/b.pdf"],
          "half an emoji doesn't lose the other addresses")
    check(files(f'"https://[site/x.pdf" "{UP}/b.pdf"') == [UP + "/b.pdf"], "a broken address doesn't lose the others")
    check(files(f'{{"t":"See {j}\\/a.pdf\\u00a0for the plan"}}') == [UP + "/a.pdf"], "a no-break space ends an address")
    check(files(f"See {UP}/a.pdf\u2013the plan") == [UP + "/a.pdf"], "a dash after a file ends the address")
    check(files(f"{UP}/a.pdf\u00a0{UP}/b.pdf") == [UP + "/a.pdf", UP + "/b.pdf"], "two addresses with a no-break space between")
    check(files(f'"{UP}/Shot at 9.41.12\u202fAM.png.pdf"'.replace(" ", "%20"))
          == [UP + "/Shot%20at%209.41.12%E2%80%AFAM.png.pdf"], "a narrow space inside a file name stays in it")
    check(files(f'"{UP}/one,two.pdf"') == [UP + "/one,two.pdf"], "a comma inside a file name stays in it")


def only_under():
    g = grabber("under", SITE + "/dashboard", only_under="/units/")
    check(g.in_scope(c.normalize(SITE + "/units/")), "--only-under /units/ takes in the page /units/ itself")
    check(g.in_scope(c.normalize(SITE + "/units/year-1/")), "... and the pages under it")
    check(not g.in_scope(c.normalize(SITE + "/units-archive/x")), "... but not /units-archive")


LONG = SITE + "/blog/the-complete-guide-to-teaching-fractions-in-upper-key-stage-two-part-"
CUT = "the-complete-guide-to-teaching-fractions-in-upper-key-stage-"


def names():
    g = grabber("names")
    check(g.offline_page_path(LONG + "1") != g.offline_page_path(LONG + "2")
          and g.folder_for(LONG + "1") != g.folder_for(LONG + "2"), "long names that differ only at the end: two folders")
    check(g.offline_page_path(SITE + "/a/What%3F") != g.offline_page_path(SITE + "/a/What"), "'What?' and 'What': two folders")
    check(g.offline_page_path(SITE + "/a/lesson-1") == g.offline / "a" / "lesson-1" / "index.html",
          "a short, plain name stays as it is")
    check(max(map(len, g.url_parts(LONG + "1"))) <= 60, "names are no longer than before")

    # a copy an earlier version began: it had no codes in its folder names
    g = grabber("earlier")
    alone = SITE + "/blog/another-very-long-title-that-was-saved-by-the-earlier-version-of-this"
    waiting = SITE + "/blog/a-very-long-title-that-was-still-waiting-when-the-earlier-version-stopped"
    for u in (SITE, alone, LONG + "1", LONG + "2"):
        page_entry(g, u)
        g.seen.add(u)
    g.seen.add(waiting)
    g.queue = [[waiting, None, 1]]
    g.explored = {LONG + "1|BUTTON|More|x", alone + "|BUTTON|More|x"}
    for n, (u, kind) in enumerate(((LONG + "1", "slides"), (alone, "slides"), (LONG + "1", "documents"))):
        g.items[str(n)] = {"id": str(n), "url": None, "kind": kind, "how": "button", "page": u, "pages": [u],
                           "label": "", "status": "saved", "path": "x", "tries": 1}
    g.flags.pop("old_names", None)
    g.save_state()
    was = c.safe_name(alone.rsplit("/", 1)[-1], 60)
    f = g.offline / "blog" / was / "index.html"
    f.parent.mkdir(parents=True)
    f.write_text("<p>saved</p>", "utf-8")
    g = grabber("earlier", keep=True)
    check(g.offline_page_path(alone) == f, "a page an earlier version saved keeps its folder")
    check({q[0] for q in g.queue} == {waiting, LONG + "1", LONG + "2"} and LONG + "1" not in g.page_index
          and alone in g.page_index, "two pages it saved over each other are visited again (only those)")
    check(g.explored == {alone + "|BUTTON|More|x"}, "... and their buttons are tried again")
    check([g.items[k]["status"] for k in "012"] == ["listed", "saved", "saved"],
          "... their presentations get their place in the new folder; no file is downloaded again")
    here_ = str(g.offline_dir(SITE))
    old = "blog/" + c.safe_name(waiting.rsplit("/", 1)[-1], 60) + "/index.html"
    check(g.fix_ref(old, here_, SITE, {}, g.page_addresses()) == waiting,
          "a link it made to a page not saved yet still knows its address")
    f2 = g.offline_page_path(waiting)
    f2.parent.mkdir(parents=True)
    f2.write_text("<p>now saved</p>", "utf-8")
    page_entry(g, waiting)
    now = g.fix_ref(old, here_, SITE, g.link_index(), g.page_addresses())
    check(now and (Path(here_) / now).resolve() == f2.resolve(), "... and opens it once it is saved")
    g.save_state()
    g = grabber("earlier", keep=True)
    check(g.offline_page_path(alone) == f and not any(q[0] == alone for q in g.queue), "the same on every later run")
    g = grabber("earlier2")
    page_entry(g, SITE + "/a/What%3F")
    g.flags.pop("old_names", None)
    g.save_state()
    g = grabber("earlier2", keep=True)
    check(g.offline_page_path(SITE + "/a/What%3F") != g.offline_page_path(SITE + "/a/What"),
          "a new page never lands in a folder an earlier version gave to another page")


def add_lists():
    def add(name, data, suffix):
        f = work / (name + suffix)
        f.write_bytes(data)
        g = grabber("add-" + name, add=[str(f)])
        g.add_extra()
        return sorted(i["url"] for i in g.items.values()), sorted(q[0] for q in g.queue if q[0] != g.start)
    rows = [["what", "address", "found_on_page", "reason", "tries"],
            ["file", UP + "/list.pdf", SITE + "/unit/lesson-1", "HTTP 503", 3],
            ["page", SITE + "/unit/hidden", "", "timed out", 4],
            ["file", UP + "/one,two.docx", "", "HTTP 500", 3]]
    want = ([UP + "/list.pdf", UP + "/one,two.docx"], [SITE + "/unit/hidden", SITE + "/unit/lesson-1"])
    for name, sep in (("comma", ","), ("semicolon", ";"), ("tab", "\t")):
        b = io.StringIO()
        csv.writer(b, delimiter=sep).writerows(rows)
        check(add(name, b.getvalue().encode("utf-8-sig"), ".csv") == want, f"--add reads every address of a table ({name})")
    check(add("text", f"{UP}/a.pdf,{UP}/b.pdf\n{SITE}/unit/x\n{UP}/one,two.pdf\n".encode(), ".txt")
          == ([UP + "/a.pdf", UP + "/b.pdf", UP + "/one,two.pdf"], [SITE + "/unit/x"]), "--add reads a plain list")
    b = io.BytesIO()
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("xl/sharedStrings.xml", f"<sst><si><t>{UP}/typed.pdf</t></si><si><t>Open</t></si></sst>")
        z.writestr("xl/worksheets/_rels/sheet1.xml.rels", f'<Relationships xmlns="http://schemas.openxmlformats.org/'
                   f'package/2006/relationships"><Relationship Id="r1" Type="{rel}" Target="{UP}/behind.pdf" '
                   'TargetMode="External"/></Relationships>')
    check(add("excel", b.getvalue(), ".xlsx") == ([UP + "/behind.pdf", UP + "/typed.pdf"], []),
          "--add reads an Excel list, also the address behind a word like 'Open'")


def snippets():
    ok = []
    for n in (0, 1, 3, 7, 10, 14):
        f = work / "dots.html"
        f.write_text("<html><body><p>" + "\u0130" * n + "</p></body></html>", "utf-8")
        c.Grabber.add_snippet(f, "<script>1</script>", "data-x")
        ok.append(f.read_text("utf-8").endswith("</p><script>1</script></body></html>"))
        t = "<p>" + "\u0130" * n + "</p></BODY ></html>"
        ok.append(c.Grabber.insert_before_body(t, "<b>").endswith("</p><b></BODY ></html>"))
    check(all(ok), "a script added to a page lands right before </body>, whatever letters the page has")
    check(c.Grabber.insert_before_body("<p>x", "<b>") == "<p>x<b>", "... and at the end of a page without one")


def slides_only():
    check(not grabber("slides", slides_only=True).early_downloads_allowed(),
          "--slides-only: ordinary files are not fetched while mapping either")
    check(grabber("slides2").early_downloads_allowed(), "... without it they are, as before")


CARD = '<div class="card"><h3>{n}</h3><button class="btn" onclick="location.href=\'lesson{n}.html\'">Read more</button></div>'
FOLD = ('<div><button class="f" aria-expanded="false" onclick="this.setAttribute(\'aria-expanded\', \'true\');'
        'const a = document.createElement(\'a\'); a.href = \'fold{n}.html\'; a.textContent = \'{n}\'.repeat(80);'
        'this.parentElement.append(a)">Show</button></div>')
PAGES = {
    "unit.html": "<title>Unit</title><main>" + "".join(CARD.format(n=n) for n in range(1, 6)) + "</main>",
    "folds.html": "<title>Folds</title><main>" + "".join(FOLD.format(n=n) for n in range(1, 6)) + "</main>",
    "dead.html": "<title>Dead</title><main>" + '<p><button class="d">Nothing here</button></p>' * 20 + "</main>",
    "redraw.html": "<title>Redraw</title><main id=m></main><script>let k = 0; function draw() { k++; "
                   "document.getElementById('m').innerHTML = '<p>' + 'x'.repeat(100 * k) + '</p>' + "
                   "'<p><button class=r onclick=draw()>Next bit</button></p>'.repeat(3); } draw()</script>",
    "style.css": "p{color:red}",
}
PAGES.update({f"lesson{n}.html": f"<title>Lesson {n}</title><h1>Lesson {n}</h1>" for n in range(1, 6)})


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def with_a_site():
    root = work / "www"
    root.mkdir()
    for name, body in PAGES.items():
        (root / name).write_text(body if name.endswith(".css") else f"<!DOCTYPE html><html><body>{body}</body></html>", "utf-8")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(root)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/"
    try:
        # a style file that failed on every page while mapping
        g = grabber("style", base + "p")
        page_entry(g, base + "p")
        f = g.offline_page_path(base + "p")
        f.parent.mkdir(parents=True)
        f.write_text(f'<html><head><link rel="stylesheet" href="{base}style.css"></head><body></body></html>', "utf-8")
        g.relink_offline()
        m = re.search(r'<link[^>]*href="([^"]+)"', f.read_text("utf-8"))
        check(not m.group(1).startswith("http") and "color:red" in (f.parent / unquote(m.group(1))).read_text("utf-8"),
              "a style file that was never saved is fetched in step 4, and the page uses it")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            br = pw.chromium.launch(executable_path=BROWSER, headless=True)
            try:
                with_a_browser(br.new_context(), base)
            finally:
                br.close()
    finally:
        srv.shutdown()


def explore(ctx, base, name):
    g = grabber(name, base + name + ".html")
    g.responses, g.pending_dl = [], []
    entry = page_entry(g, g.start, offline_files=[])
    page = ctx.new_page()
    page.goto(g.start)
    g.add_snap(entry, g.snapshot(page, g.start, "index.html"))      # as in a run: the copy first, then the presses
    g.explore_clicks(page, ctx, g.start, 0)
    page.close()
    return g, entry


def with_a_browser(ctx, base):
    g, entry = explore(ctx, base, "unit")
    got = {q[0].rsplit("/", 1)[-1] for q in g.queue}
    check(got >= {f"lesson{n}.html" for n in range(1, 6)}, "five 'Read more' buttons: all five pages are found")
    it = g.add_item(base + "x.pdf", "documents", g.start, "x", how="link")
    (g.out / "x.pdf").write_bytes(b"%PDF-1.4")
    it.update(status="saved", path="x.pdf")
    g.link_up()
    f = g.offline_page_path(g.start)
    m = re.search(r"window\.__sgNav=(\{.*?\});", f.read_text("utf-8")) if f.exists() else None
    nav = json.loads(m.group(1)) if m else {}
    check([str(nav.get(str(n))).rsplit("/", 1)[-1] for n in range(5)] == [f"lesson{n}.html" for n in range(1, 6)],
          "... and in the offline copy each one opens its own page")
    g, _ = explore(ctx, base, "folds")
    got = {q[0].rsplit("/", 1)[-1] for q in g.queue}
    check(got >= {f"fold{n}.html" for n in range(1, 6)}, "five sections that open: each is opened, once"
          if g.stats.get("clicks") == 5 else f"five sections took {g.stats.get('clicks')} presses, found {sorted(got)}")
    check(g.stats.get("clicks") == 5, "... with five presses")
    g, _ = explore(ctx, base, "dead")
    check(g.stats.get("clicks") == 3, "twenty buttons that do nothing: three are tried, not twenty")
    g, _ = explore(ctx, base, "redraw")
    check((g.stats.get("clicks") or 0) <= 6, "buttons the page draws anew after every press don't go on for ever")


try:
    for part in (addresses, only_under, names, add_lists, snippets, slides_only, with_a_site):
        try:
            part()
        except Exception as e:  # noqa: BLE001
            check(False, f"{part.__name__}: stopped by {type(e).__name__}: {str(e)[:200]}")
finally:
    shutil.rmtree(work, ignore_errors=True)
print(f"\n{len(fails)} failed" if fails else "\nAll passed")
sys.exit(1 if fails else 0)
