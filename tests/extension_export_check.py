"""Saves made-up sites with the CEREBRO browser extension, takes the copies out of it as files, and uses those files.

  python tests/extension_export_check.py [PART ...]

The parts: any of the sites in tests/sites (default: the ones in USUAL), and
  zip        the ZIP writer: other programs can read what it makes, with names in many languages, long paths, and files over 4 GB (in small)
  big        a copy with 500 MB of films becomes a file without needing that much memory
  corners    a page with everything on it that is easily forgotten: fonts, masks, drawings, odd titles, sign-in boxes
  stop       giving up in the middle leaves nothing behind

For every site: a person saves it, following its answer sheet. Then the site is switched off, and something else listens at its address
that only counts. Two files are made from the copy and land in the downloads:
  the simple copy   is unpacked and opened by file address in another browser, without any extension, in which every address leads to the
                    one who counts. What must be true: the start page lists and finds every page; every page and state of the answer sheet
                    shows the right words; pictures show; links between pages work; nothing at all is asked of the internet; the page about
                    what is missing names the gaps.
  the full copy     is read into a fresh browser that never saw the site and opened with "Open my copy": the same pages and states, and still
                    nothing reaches the site. It is also read into the store of the CEREBRO program (anysite/extimport.py).
In both, every byte is searched for the password, the session cookie and the tokens.

Options: --port N (uses N and N+1), --talk, --patience SECONDS, --keep
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from playwright.sync_api import Error, sync_playwright  # noqa: E402

from anysite.extimport import NotACopy, read_copy  # noqa: E402
from anysite_check import EXPIRED, find_secrets  # noqa: E402
from extension_core_check import BROWSER, Chrome, Person, Tripwire, follow  # noqa: E402
from sites.server import Ground  # noqa: E402
from sites.walk import Walker, sha256  # noqa: E402

USUAL = ["hidden", "plain", "token", "spa", "pictures", "embed", "traps", "paging", "odds", "video", "soft",
         "live", "worker", "downloads", "strict"]

# What the CEREBRO program itself can not show yet, although everything it needs is in the copy. Told, but not held against the export.
PROGRAM = {
    "live.test/chat": "the program only plays a live connection back when the page's messages are exactly the saved ones",
    "pwa.localhost/": "the program has nothing to give a page that waits for the site's own service worker",
}


class Exporter(Chrome):
    def export(self, what, copy, seconds=400):
        """Make a file of this copy -> (path, what the extension said about it)."""
        got = self.desk.evaluate("m => chrome.runtime.sendMessage(m)", {"what": "export." + what, "copy": copy})
        if got.get("problem"):
            raise RuntimeError(f"export {what}: {got['problem']}")
        end = time.monotonic() + seconds
        while True:
            now = self.desk.evaluate("() => chrome.runtime.sendMessage({what: 'export.state'})")
            if not now["what"]:
                break
            if time.monotonic() > end:
                raise RuntimeError(f"the file was never ready: {json.dumps(now)[:300]}")
            self.desk.wait_for_timeout(200)
        if now["problem"] or not now["last"]:
            raise RuntimeError(f"export {what}: {now['problem'] or 'nothing came of it'}")
        return Path(now["last"]["file"]), now["last"]

    def left_behind(self, before):
        """Windows, tabs and half-made files that should be gone."""
        out = [f"a tab was left open: {u}" for t, u in self.tabs().items() if t not in before]
        n = self.desk.evaluate("""async () => { let n = 0; const root = await navigator.storage.getDirectory();
            for (const f of ['downloads', 'parts']) try { for await (const x of (await root.getDirectoryHandle(f)).keys()) n++; } catch (e) { /* not there */ } return n; }""")
        return out + ([f"{n} half-made files were left in the browser"] if n else [])


def save(chrome, sheet, options, log):
    """A person saves the site. Gives (number of the copy, the tab)."""
    first, number = chrome.new_tab(sheet["start"])
    copy = chrome.ask("begin", tab=number)["copy"]
    w = Person(chrome, sheet, options.patience, log)
    w.give_up_on = EXPIRED
    w.sign_in()
    wrong = []
    follow(chrome, w, sheet, "while saving", wrong)
    first.goto(sheet["start"])
    first.wait_for_timeout(500)
    chrome.ask("finish")
    done = chrome.wait("", 180)
    if done["problem"] or wrong:
        log(f"while saving: {done['problem']} {wrong}")
    return copy


class Reader(Walker):
    """Somebody who opens the unpacked folder by double-click."""

    def __init__(self, context, sheet, folder, files, asked, patience, log):
        super().__init__(context, sheet, patience, log)
        self.folder, self.files, self.asked = folder, files, asked

    def new_page(self):
        page = super().new_page()
        page.on("request", lambda r: None if re.match(r"(file|data|blob|about|chrome-error|chrome|chrome-extension):", r.url) else self.asked.append(r.url))
        return page

    def file_of(self, address):
        u = urlsplit(address)
        plain = u._replace(path=u.path or "/").geturl()
        return self.files.get(address) or self.files.get(plain) or self.files.get(plain.split("#")[0])

    def open(self, page, address):
        f = self.file_of(address)
        if not f:
            raise Error(f"there is no page for {address} in the folder")
        page.goto((self.folder / f).as_uri(), wait_until="load")

    def frame(self, page, host):
        if not host:
            return page
        for f in page.frames:
            if "/parts/" in f.url:
                return f
        raise Error("the page in the frame is not there")

    def do(self, page, step):
        step = dict(step)
        for k in ("press", "opens"):               # links have another address here
            m = re.fullmatch(r"(.*)a\[href(\$?)='([^']*)'\](.*)", step.get(k, ""))
            if m:
                here = next(a for a, f in self.files.items() if unquote(page.url.split("#")[0]).endswith("/" + f))
                to = [Path(f).name for a, f in self.files.items() if (a.endswith(m[3]) if m[2] else a == urljoin(here, m[3]))]
                if not to:
                    raise Error(f"no page for the link {m[3]}")
                page.evaluate("all => document.querySelectorAll('a[href]').forEach(a => { if (all.includes(decodeURIComponent(a.href.split('#')[0].split('/').pop()))) a.dataset.wanted = 1; })", to)
                step[k] = f"{m[1]}a[data-wanted]{m[4]}"
        if "download" in step:                     # the file lies next to the page: the browser shows it, or offers to save it
            got, was = [], page.url
            page.on("download", lambda d: got.append(d.url))
            page.locator(step["download"]).first.click(timeout=self.patience * 1000)
            end = time.monotonic() + self.patience
            while not got and page.url == was and time.monotonic() < end:
                page.wait_for_timeout(100)
            f = Path(unquote(urlsplit(got[0] if got else page.url).path))
            if sha256(f.read_bytes()) != step["sha256"] or f.name != step["name"]:
                raise Error(f"pressing it gives {f.name}, not the file on the answer sheet")
            page.goto(was)
            return page
        if "opens" in step:
            step["press"] = step.pop("opens")
        return super().do(page, step)


def simple(playwright, chrome, copy, sheet, work, options, log, secrets):
    wrong, notes = [], []
    path, said = chrome.export("simple", copy)
    log(f"  {json.dumps(said)}")
    folder = work / f"{sheet['name']}-simple"
    with zipfile.ZipFile(path) as z:
        if z.testzip():
            wrong.append("the ZIP file is damaged")
        z.extractall(folder)
        long = max(z.namelist(), key=len)
        if len(long) > 170:
            wrong.append(f"a path of {len(long)} characters is too long for some computers: {long}")
    tops = list(folder.iterdir())
    if len(tops) != 1:
        wrong.append(f"the ZIP file does not hold one folder but {[t.name for t in tops]}")
    top = tops[0]
    if not (top / "index.html").is_file():
        return wrong + ["there is no index.html"], notes
    wrong += find_secrets(folder, secrets)
    for f in top.rglob("*.html"):
        s = f.read_text("utf-8")
        for bad in re.findall(r"<script(?![^>]*(?:_copy/|cerebro-data))[^>]*>(?!\s*\(function)", s) + re.findall(r"""<(?:img|script|link|iframe|source|video|audio)\b[^>]*(?:src|href|srcset)=["']https?:[^>]*>""", s):
            wrong.append(f"{f.name} still has {bad[:120]}")

    asked = []
    context = playwright.chromium.launch_persistent_context(
        tempfile.mkdtemp(prefix="reader-", dir=work), executable_path=BROWSER, headless=True,
        args=["--no-proxy-server", f"--host-resolver-rules=MAP * 127.0.0.1:{options.port}"])
    try:
        page = context.new_page()
        page.on("request", lambda r: None if re.match(r"(file|data|blob|chrome|chrome-extension):", r.url) else asked.append(r.url))
        page.goto((top / "index.html").as_uri())
        listed = page.evaluate("window.cerebroPages || []")
        if page.locator("#packed").is_visible():
            wrong.append("the start page says that the copy is still packed")
        if page.locator("#list a").count() != said["pages"]:
            wrong.append(f"the start page lists {page.locator('#list a').count()} pages, the extension said {said['pages']}")
        files = {}
        for title, address, f, text in listed:
            files.setdefault(address, unquote(f))
        # every link of the start page, and the search
        for href in page.evaluate("[...document.querySelectorAll('a[href]')].map(a => a.getAttribute('href'))"):
            if not (top / unquote(href)).is_file():
                wrong.append(f"the start page links to {href}, which is not there")
        entry = next((p for p in reversed(sheet["pages"]) if p.get("must_show")), None)
        page.fill("#search", entry["must_show"][-1][:40])
        hits = page.evaluate("[...document.querySelectorAll('#list a')].map(a => a.getAttribute('href'))")
        w = Reader(context, sheet, top, files, asked, min(options.patience, 5), log)
        if w.file_of(entry["address"]) and w.file_of(entry["address"]) not in [unquote(h) for h in hits]:
            wrong.append(f"searching for \"{entry['must_show'][-1][:40]}\" does not find its page")
        if options.shots:
            page.fill("#search", "")
            page.screenshot(path=str(work / f"{sheet['name']}-index.png"))
        page.close()

        # the answer sheet; the addresses of pictures are different here, so only whether they show counts
        sheet = json.loads(json.dumps(sheet).replace("i.src === new URL(i.dataset.src, location).href", "i.naturalWidth > 0"))
        for p in sheet["pages"]:                   # a page that moved on is one file here, with what it ended up showing
            p["moved"] = p.pop("ends_at", None)
        w.sheet = sheet
        pages = {p["address"]: p for p in sheet["pages"]}
        for x in w.look():
            address = x.name.split(" > ")[0]
            state = next((s for s in sheet["states"] if x.kind == "state" and x.name.endswith(" > " + s["id"])), {})
            if x.ok or state.get("held_is_fine"):
                continue
            why = ""
            if not w.file_of(address) and pages.get(address, {}).get("moved"):
                why = "an address that only sends on to another page"
            (notes if why else wrong).append(f"the simple copy, {x.kind} {x.name}: {x.why}" + (f" ({why})" if why else ""))
        # every page by itself: pictures, links, scripts
        followed = 0
        for address, f in files.items():
            page = w.new_page()
            page.goto((top / f).as_uri(), wait_until="load")
            page.evaluate("async () => { for (const i of document.images) { i.loading = 'eager'; } await Promise.race([Promise.all([...document.images].map(i => i.decode().catch(() => 0))), new Promise(r => setTimeout(r, 4000))]); }")
            for src in page.evaluate("[...document.images].filter(i => i.getAttribute('src') && !i.naturalWidth).map(i => i.getAttribute('src'))"):
                wrong.append(f"a picture does not show on {address}: {src[:100]}")
            for href in page.evaluate("[...document.querySelectorAll('a[href]')].map(a => a.href)"):
                u = urlsplit(href)
                if u.scheme == "file" and not Path(unquote(u.path)).is_file():
                    wrong.append(f"{address} links to {unquote(u.path)}, which is not there")
                elif u.scheme not in ("file", "mailto", "tel"):
                    wrong.append(f"{address} links out: {href}")
            link = page.locator("a[href$='.html']:visible, a[href*='.html#']:visible").first
            if link.count():                       # really press one
                to = unquote(link.get_attribute("href"))
                link.click()
                page.wait_for_load_state("load")
                followed += Path(unquote(urlsplit(page.url).path)).name == Path(to.split("#")[0]).name
            away = page.locator("[data-cb-away]:visible").first
            if away.count():
                was = page.url
                away.click()
                page.wait_for_timeout(100)
                if page.url.split("#")[0] != was.split("#")[0]:
                    wrong.append(f"pressing a link to a page that was not saved leads to {page.url}")
            page.close()
        if len(files) > 1 and not followed:
            wrong.append("no link between two pages worked")
        wrong += dict.fromkeys(f"a script failed: {e}" for e in w.script_errors)
        if asked:
            wrong.append(f"{len(asked)} requests to the internet were attempted, first {asked[0]}")

        # what is not there is said
        page = context.new_page()
        page.goto((top / "not in this copy.html").as_uri())
        text = page.inner_text("body")
        for gap in sheet["gaps"]:
            if gap["address"] not in text and not w.file_of(gap["address"]):
                wrong.append(f"the page about what is missing does not name {gap['address']}")
        log("  " + " / ".join(text.split("\n"))[:1500])
        if options.shots:
            for p in [*sheet["pages"]][:3]:
                if w.file_of(p["address"]):
                    page.goto((top / w.file_of(p["address"])).as_uri())
                    page.screenshot(path=str(work / f"{sheet['name']}-{Path(w.file_of(p['address'])).stem}.png"))
    finally:
        context.close()
    return wrong, notes


def whole(playwright, chrome, copy, sheet, work, options, log, secrets):
    """The full copy: out of one browser, into another."""
    wrong, notes = [], []
    path, said = chrome.export("full", copy)
    log(f"  {json.dumps(said)}")
    kept = work / f"{sheet['name']}.cerebro"
    shutil.copyfile(path, kept)
    with zipfile.ZipFile(kept) as z:
        z.extractall(work / f"{sheet['name']}-full")
    wrong += find_secrets(work / f"{sheet['name']}-full", secrets)
    before = chrome.ask("copies")["copies"][0]["counts"]
    chrome.close()

    other = Exporter(playwright, work, options.port)
    try:
        got = read_in(other, kept)
        if got.get("problem"):
            return wrong + [f"the file could not be read: {got['problem']}"], notes
        if got["damaged"]:
            wrong.append(f"{got['damaged']} files were damaged on the way")
        after = other.ask("copies")["copies"][0]["counts"]
        for k in ("pages", "exchanges", "presses", "sockets", "refused", "losses"):
            if before[k] != after[k]:
                wrong.append(f"{k}: {before[k]} became {after[k]}")
        shown = other.ask("open", copy=got["copy"])["tab"]
        other.page_of(shown)
        w = Person(other, sheet, options.patience, log)
        follow(other, w, sheet, "on the full copy in another browser", wrong)
        other.ask("close")
        other.wait("", 30)
        # a file that is not a copy, and one that broke off
        (work / "x.cerebro").write_bytes(b"PK nothing of the kind" * 100)
        (work / "y.cerebro").write_bytes(kept.read_bytes()[:-2000])
        for f in ("x", "y"):
            bad = read_in(other, work / f"{f}.cerebro")
            if not bad.get("problem"):
                wrong.append(f"a file that is no copy was taken for one: {bad}")
            log(f"  {bad}")
        # one whose first file is not what its name says
        broken = work / "z.cerebro"
        with zipfile.ZipFile(kept) as a, zipfile.ZipFile(broken, "w") as b:
            first = next(n for n in a.namelist() if n.startswith("bodies/"))
            for n in a.namelist():
                b.writestr(n, b"something else" if n == first else a.read(n))
            b.writestr("../../outside.txt", "x")
        bad = read_in(other, broken)
        if bad.get("damaged") != 1:
            wrong.append(f"a changed file in a copy was not noticed: {bad}")
        else:
            other.ask("delete", copy=bad["copy"])
        if len(other.ask("copies")["copies"]) != 1:
            wrong.append("something was left of a file that could not be read")
    finally:
        other.close()
    w, n = into_the_program(playwright, kept, sheet, work, before, options, log, secrets)
    for f, damaged in (("x", None), ("y", None), ("z", 1)):
        folder = work / f"program-{f}"
        try:
            got = read_copy(work / f"{f}.cerebro", folder)["damaged"]
            shutil.rmtree(folder)
        except NotACopy as e:
            got = None
            log(f"  {e}")
        if got != damaged:
            w.append(f"the CEREBRO program took {f}.cerebro for a copy with {got} damaged files")
        if folder.exists() or (work.parent / "outside.txt").exists() or (work / "outside.txt").exists():
            w.append(f"something was left of {f}.cerebro")
    return wrong + w, notes + n


def read_in(chrome, path):
    chrome.desk.evaluate("() => { const i = document.createElement('input'); i.type = 'file'; i.id = 'file-in'; document.getElementById('file-in')?.remove(); document.body.append(i); }")
    chrome.desk.set_input_files("#file-in", str(path))
    return chrome.desk.evaluate("""async () => { const {readCopy} = await import(chrome.runtime.getURL('export/package.js'));
        return readCopy(document.getElementById('file-in').files[0]).catch(e => ({problem: e.message})); }""")


def into_the_program(playwright, path, sheet, work, counts, options, log, secrets):
    os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "private")
    from anysite import replay_core
    from anysite.store import Store
    wrong, notes, folder = [], [], work / f"{sheet['name']}-program"
    got = read_copy(path, folder)
    with Store(folder) as s:
        n = s.counts()
        for k in ("pages", "exchanges", "presses", "sockets", "refused"):
            if n[k] != counts[k]:
                wrong.append(f"in the CEREBRO program, {k}: {counts[k]} became {n[k]}")
        for p in s.pages():
            if p["how"] != "in-app" and not s.find("GET", p["address"], document=True).exchange:
                wrong.append(f"the CEREBRO program does not find the page {p['address']}")
        if s.check_bodies(deep=True):
            wrong.append("files are missing or damaged in the CEREBRO program")
        browser = playwright.chromium.launch(executable_path=BROWSER, headless=True, args=["--no-proxy-server", f"--host-resolver-rules=MAP * 127.0.0.1:{options.port}"])
        try:
            context = browser.new_context(**replay_core.context_options(s))
            replay_core.answer_from_store(context, s)
            for x in Walker(context, sheet, options.patience, log).look():
                held = any(x.kind == "state" and x.name.endswith(" > " + t["id"]) and t.get("held_is_fine") for t in sheet["states"])
                why = next((v for k, v in PROGRAM.items() if k in x.name), "")
                if not x.ok and not held:
                    (notes if why else wrong).append(f"in the CEREBRO program, {x.kind} {x.name}: {x.why}" + (f" ({why})" if why else ""))
        finally:
            browser.close()
    wrong += find_secrets(folder, secrets)
    if got["damaged"]:
        wrong.append(f"the CEREBRO program found {got['damaged']} damaged files")
    return wrong, notes


def a_site(playwright, name, work, options, log):
    ground = Ground(options.port)
    ground.start()
    site = ground.site(name)
    sheet = {**json.loads(json.dumps(site.sheet)), "name": name}
    site.reset()
    chrome = Exporter(playwright, work, options.port)
    wrong, notes = [], []
    if options.talk:
        for worker in chrome.context.service_workers:
            worker.on("console", lambda m: log("  background: " + m.text))
    try:
        copy = save(chrome, sheet, options, log)
        door = sheet["sign_in"]
        secrets = set(site.secrets) | ({door["password"]} if door else set())
        if door and len(secrets) < 2:
            wrong.append("the check does not know the sign-in values it has to look for")
        ground.stop()
        tabs = chrome.tabs()
        with Tripwire(options.port) as wire:
            w, n = simple(playwright, chrome, copy, sheet, work, options, log, secrets)
            wrong, notes = wrong + w, notes + n
            wrong += chrome.left_behind(tabs)
            if not options.simple:
                w, n = whole(playwright, chrome, copy, sheet, work, options, log, secrets)
                wrong, notes = wrong + w, notes + n
            if wire.asked:
                wrong.append(f"{len(wire.asked)} requests left for the site, first {wire.asked[0]}")
    finally:
        try:
            chrome.close()
        except Error:
            pass
        ground.stop()
    return wrong, notes


NAMES = ["plain.txt", "Übung – Größe.html", "日本語のページ.html", "العربية/صفحة.html", "emoji 🙂.txt", "e\u0301 accent.txt", "deep/" * 60 + "end.txt", "x" * 240 + ".txt"]


def zip_part(playwright, name, work, options, log):
    """Every ZIP reader at hand has to agree with what was written, also in the form for very big files."""
    wrong = []
    chrome = Exporter(playwright, work, options.port)
    make = """async (S, [names, limits]) => {
      const {Zip, readZip} = await import(chrome.runtime.getURL('export/zip.js')), root = await navigator.storage.getDirectory(), h = await root.getFileHandle('try.zip', {create: true});
      const z = new Zip(await h.createWritable(), limits), big = new Uint8Array(9e6).map((x, i) => i * i >> 7), text = 'The same words again. '.repeat(400000);
      const all = names.map((n, i) => z.add(n, 'Text ' + i + ' of ' + n, {}));
      all.push(z.add('big/noise.bin', new Blob([big]), {squeeze: false}), z.add('big/words.txt', new Blob([text])), z.add('empty.txt', ''), z.add('small.bin', big.slice(0, 5000), {squeeze: false}));
      await Promise.all(all);
      let said = '';
      for (const n of ['../up.txt', '/top.txt', names[0]]) await z.add(n, 'x').then(() => { said += 'took ' + n + '; '; }, () => 0);
      const size = await z.finish(), f = await h.getFile(), r = await readZip(f);
      if (size !== f.size) said += `size ${size} but the file has ${f.size}; `;
      if (r.names().length !== names.length + 4) said += 'its own reader finds ' + r.names().length + ' files; ';
      if (new TextDecoder().decode(await r.bytes(names[2].normalize('NFC'))) !== 'Text 2 of ' + names[2]) said += 'its own reader reads something else; ';
      if (new TextDecoder().decode(await r.bytes('big/words.txt')) !== text) said += 'its own reader reads the long text wrong; ';
      const broken = new Uint8Array(await f.arrayBuffer()); broken[3000] ^= 255;
      let found = 0; const b = await readZip(new Blob([broken])); for (const n of b.names()) await b.bytes(n).catch(() => found++);
      if (!found) said += 'a changed byte was not noticed; ';
      const a = document.createElement('a'); a.href = URL.createObjectURL(f); a.download = 'try.zip'; a.id = 'a'; document.getElementById('a')?.remove(); document.body.append(a);
      return said; }"""
    try:
        for how, limits in (("as usual", {}), ("in the form for more than 4 GB", {"small": 1000, "most": 100_000, "many": 5})):
            said = chrome.run(make, [NAMES, limits])
            if said:
                wrong.append(f"{how}: {said}")
            with chrome.desk.expect_download() as d:
                chrome.desk.evaluate("document.getElementById('a').click()")
            path = work / "try.zip"
            shutil.copyfile(d.value.path(), path)
            import unicodedata
            want = {unicodedata.normalize("NFC", n) for n in NAMES} | {"big/noise.bin", "big/words.txt", "empty.txt", "small.bin"}
            with zipfile.ZipFile(path) as z:
                if z.testzip() or set(z.namelist()) != want:
                    wrong.append(f"{how}: Python reads it differently: {sorted(set(z.namelist()) ^ want)[:3]}")
                if z.read("big/noise.bin")[:4] != bytes((i * i >> 7) & 255 for i in range(4)) or len(z.read("big/words.txt")) != 8_800_000:
                    wrong.append(f"{how}: the big files are not what was put in")
            for tool in (["unzip", "-tq"], ["7z", "t"], ["bsdtar", "-tf"]):
                if shutil.which(tool[0]):
                    r = subprocess.run([*tool, str(path)], capture_output=True, text=True)
                    log(f"  {tool[0]}: {r.returncode}")
                    if r.returncode:
                        wrong.append(f"{how}: {tool[0]} says {(r.stdout + r.stderr)[-300:]}")
    finally:
        chrome.close()
    return wrong, []


CORNERS = {      # address after http://odd.test: (type, what is there)
    "/": ("text/html", """<!doctype html><html><head><title>CON</title><base href="/deep/er/"><meta http-equiv="refresh" content="900;url=http://away.test/">
<link rel="stylesheet" href="../main.css"><link rel="preconnect" href="http://away.test/"><style>@import "http://odd.test/more.css"; #mask{width:9px;height:9px;mask-image:url(/drop.svg)}</style></head>
<body onload="document.title='x'" background="http://away.test/back.png"><h1 id="word">Straße &amp; 日本</h1><p id="more">More</p><div id="mask">m</div><svg id="drawing" width="20" height="20"><use href="/sprite.svg#dot"></use></svg>
<img id="set" srcset="/a,b.png 1x, /big.png 2x" sizes="10px"><picture><source srcset="/gone.webp" type="image/webp"><img id="pic" src="/a,b.png"></picture><img id="lost" src="/lost.png" alt="Lost">
<a id="one" href="/one?x=1#part">One</a><a id="two" href="javascript:alert(1)" onclick="alert(2)">Two</a><a id="away" href="http://away.test/x?token=abcdef123">Away</a><a id="mail" href="mailto:a@b.test">Mail</a><a id="here" href="#mask">Here</a>
<form action="http://away.test/send"><input name="q"><input type="password" value="letmein-please"><button id="send">Send</button></form><canvas id="drawn" width="30" height="20"></canvas>
<object id="paper" data="/words.pdf"></object><iframe id="paper2" src="/words.pdf"></iframe><iframe srcdoc="&lt;p&gt;Inside a frame&lt;script&gt;document.body.append('made by a script')&lt;/script&gt;"></iframe>
<script>const c = document.getElementById('drawn').getContext('2d'); c.fillStyle = 'rgb(200,0,0)'; c.fillRect(0, 0, 30, 20);
const s = new CSSStyleSheet(); s.replaceSync('#more{color:rgb(1,2,3)}'); document.adoptedStyleSheets = [s]; const t = document.createElement('style'); document.head.append(t); t.sheet.insertRule('#word{letter-spacing:7px}');
document.body.insertAdjacentHTML('beforeend', '<p id="said">Said by a script &lt;/script&gt; </p>');</script></body></html>"""),
    "/one?x=1": ("text/html", "<!doctype html><title>" + "A very long title that goes on and on " * 9 + "</title><p id=part>Page one"),
    "/one?x=2": ("text/html", "<!doctype html><title>日本語: \"ページ\"? / 二</title><p>Page two"),
    "/one?x=3": ("text/html", "<!doctype html><title>日本語: \"ページ\"? / 二</title><p>Page three"),
    "/up/../UPPER": ("text/html", "<!doctype html><title></script><script>alert(1)</script></title><p>Page four"),
    "/deep/main.css": ("text/css", "@charset \"utf-8\"; @font-face{font-family:Own;src:url('../own.ttf') format('truetype')} #word{font-family:Own;background:url( \"/a,b.png\" )} /* url(/not-this.png) */"),
    "/more.css": ("text/css", "#more{font-weight:700;background:url(http://away.test/never.png)}"),
    "/drop.svg": ("image/svg+xml", '<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><script>alert(1)</script><circle cx="4" cy="4" r="4"/></svg>'),
    "/sprite.svg": ("image/svg+xml", '<svg xmlns="http://www.w3.org/2000/svg"><symbol id="dot" viewBox="0 0 10 10"><rect width="10" height="10" fill="green"/></symbol></svg>'),
}


def corners(playwright, name, work, options, log):
    """A page with everything on it that is easily forgotten, and titles that make bad file names."""
    from sites.base import picture
    wrong = []
    font = next(Path("/usr/share/fonts").rglob("*.ttf"), None)
    things = {a: (t, x.encode()) for a, (t, x) in CORNERS.items()}
    things.update({"/a,b.png": ("image/png", picture("a", 30, 20)), "/big.png": ("image/png", picture("big", 60, 40)), "/words.pdf": ("application/pdf", b"%PDF-1.4 nothing")})
    if font:
        things["/own.ttf"] = ("font/ttf", font.read_bytes())
    chrome = Exporter(playwright, work, options.port)
    try:
        import base64
        copy = chrome.run("""async (S, things) => {
          const {fromBase64} = await import(chrome.runtime.getURL('core/bytes.js')), c = await S.create({name: 'Odd: <b>"things"</b>', start: 'http://odd.test/'});
          for (const [a, type, data] of things) {
            const address = new URL(a, 'http://odd.test').href, html = type === 'text/html';
            await c.addExchange({method: 'GET', address, status: 200, headers: [['content-type', type + (/^text/.test(type) ? '; charset=utf-8' : '')]], body: fromBase64(data), page: html ? address : 'http://odd.test/', type: html ? 'document' : 'other'});
            if (html) await c.addPage({address, title: '', how: 'link', document: address});
          }
          await c.update({state: 'done'});
          return c.id; }""", [[a, t, base64.b64encode(b).decode()] for a, (t, b) in things.items()])
        with Tripwire(options.port) as wire:
            path, said = chrome.export("simple", copy)
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            z.extractall(work / "corners")
        log("  " + "\n        ".join(names))
        top = next((work / "corners").iterdir())
        for n in names:
            for part in n.split("/"):
                if re.search(r'[<>:"|?*\x00-\x1f]|[. ]$', part) or re.match(r"(con|nul|aux|prn)(\.|$)", part, re.I) or len(part.encode()) > 200:
                    wrong.append(f"not every computer takes the name {part!r}")
        if len({n.lower() for n in names}) != len(names):
            wrong.append("two files differ only in capitals")
        context = playwright.chromium.launch_persistent_context(tempfile.mkdtemp(dir=work), executable_path=BROWSER, headless=True,
                                                                args=["--no-proxy-server", f"--host-resolver-rules=MAP * 127.0.0.1:{options.port}"])
        with Tripwire(options.port) as wire2:
            page, asked, talk = context.new_page(), [], []
            page.on("request", lambda r: None if re.match(r"(file|data|blob|about|chrome|chrome-extension):", r.url) else asked.append(r.url))
            page.on("dialog", lambda d: (talk.append(d.message), d.dismiss()))
            page.goto((top / "index.html").as_uri())
            files = {a: f for _, a, f, _ in page.evaluate("cerebroPages")}
            if page.locator("#list a").count() != 5 or page.locator("b").count() != 1:
                wrong.append("the start page took a title for a part of the page, or left a page out")
            page.goto((top / unquote(files["http://odd.test/"])).as_uri())
            page.wait_for_timeout(300)
            got = page.evaluate("""async () => { const e = id => document.getElementById(id), css = id => getComputedStyle(e(id)); await document.fonts.ready;
              const px = i => { const c = document.createElement('canvas'); c.width = c.height = 1; c.getContext('2d').drawImage(i, 0, 0); return 1; };
              return {word: e('word').textContent, spacing: css('word').letterSpacing, font: [...document.fonts].map(f => f.family + ' ' + f.status).join(), back: css('word').backgroundImage.slice(0, 9), bold: css('more').fontWeight, colour: css('more').color,
                mask: css('mask').maskImage.slice(0, 18), drawing: e('drawing').querySelector('use').getBBox().width, set: e('set').naturalWidth, pic: e('pic').naturalWidth, drawn: [e('drawn').localName, e('drawn').naturalWidth], lost: e('lost').getAttribute('alt'),
                mail: e('mail').href, here: e('here').getAttribute('href'), one: e('one').getAttribute('href').split('#')[1], away: e('away').dataset.cbAway, said: e('said').textContent.trim(), title: document.title, papers: [e('paper').getAttribute('data'), e('paper2').getAttribute('src')].map(x => x.endsWith('/documents/words.pdf')), password: document.querySelector('[type=password]').value,
                frame: document.querySelector('iframe:not([id])').getAttribute('src').startsWith('parts/'), refresh: document.querySelectorAll('meta[http-equiv=refresh], base, body[background], [onclick], [onload]').length}; }""")
            want = {"word": "Straße & 日本", "spacing": "7px", "font": "Own loaded" if font else "Own unloaded", "back": 'url("file', "bold": "700", "colour": "rgb(1, 2, 3)", "mask": 'url("data:image/sv', "drawing": 20, "set": 30, "pic": 30,
                    "drawn": ["img", 30], "lost": "Lost", "mail": "mailto:a@b.test", "here": "#mask", "one": "part", "away": "http://away.test/x?token=...", "said": "Said by a script </script>", "title": "x", "papers": [True, True], "password": "", "frame": True, "refresh": 0}
            wrong += [f"{k}: {got[k]!r} instead of {v!r}" for k, v in want.items() if got[k] != v]
            inside = next(f for f in page.frames if "/parts/" in f.url)
            if "Inside a frame" not in inside.inner_text("body") or "made by a script" not in inside.inner_text("body"):
                wrong.append("the page in the frame is not as it was")
            for what in ("two", "away", "send"):
                page.click("#" + what)
            if options.shots:
                page.screenshot(path=str(work / "corners.png"))
            page.click("#one")
            if "Page one" not in page.inner_text("body"):
                wrong.append("the link to page one does not work")
            if talk or asked or wire.asked or wire2.asked:
                wrong.append(f"something got out: {talk} {asked[:3]} {wire.asked[:3]} {wire2.asked[:3]}")
            text = (top / "not in this copy.html").read_text("utf-8")
            for a in ("http://odd.test/lost.png", "http://away.test/never.png"):
                if a not in text:
                    wrong.append(f"{a} is not on the page about what is missing")
            if b"letmein" in b"".join(f.read_bytes() for f in top.rglob("*.html")):
                wrong.append("a password that stood on the page is in the copy")
        context.close()
    finally:
        chrome.close()
    return wrong, []


def stop(playwright, name, work, options, log):
    """Giving up in the middle, closing the window that is at work, and what may not be done meanwhile."""
    wrong = []
    ground = Ground(options.port)
    ground.start()
    ground.site("paging").reset()
    chrome = Exporter(playwright, work, options.port)
    try:
        copy = save(chrome, {**json.loads(json.dumps(ground.site("paging").sheet)), "name": "paging"}, options, log)
        ground.stop()
        tabs = chrome.tabs()
        send = lambda what, **more: chrome.desk.evaluate("m => chrome.runtime.sendMessage(m)", {"what": what, **more})  # noqa: E731

        def begin(what="simple"):
            send("export." + what, copy=copy)
            end = time.monotonic() + 60
            while (now := send("export.state"))["what"] and not now["done"] and time.monotonic() < end:
                chrome.desk.wait_for_timeout(50)
            if not now["what"]:
                wrong.append(f"it was over before it could be stopped: {now}")

        def over():
            end = time.monotonic() + 30
            while (now := send("export.state"))["what"]:
                if time.monotonic() > end:
                    wrong.append("it did not stop")
                    break
                chrome.desk.wait_for_timeout(50)
            return now

        with Tripwire(options.port) as wire:
            begin()
            for what, more in (("export.full", {"copy": copy}), ("core.open", {"copy": copy}), ("core.delete", {"copy": copy})):
                if not send(what, **more).get("problem"):
                    wrong.append(f"{what} was allowed while a file is being made")
            send("export.stop")
            now = over()
            if now["problem"] or now["last"]:
                wrong.append(f"after stopping: {now}")
            wrong += chrome.left_behind(tabs)
            begin()
            window = chrome.desk.evaluate("""async before => { const t = (await chrome.tabs.query({})).find(t => !before.includes(t.id)); return t.windowId; }""", list(tabs))
            chrome.desk.evaluate("id => chrome.windows.remove(id)", window)
            now = over()
            if "was closed" not in now["problem"] or now["last"]:
                wrong.append(f"after the window was closed: {now}")
            wrong += chrome.left_behind(tabs)
            path, said = chrome.export("simple", copy)
            if said["pages"] != 26:
                wrong.append(f"the next one has {said['pages']} pages")
            wrong += chrome.left_behind(tabs)
            if wire.asked:
                wrong.append(f"{len(wire.asked)} requests left for the site, first {wire.asked[0]}")
    finally:
        chrome.close()
        ground.stop()
    return wrong, []


def big(playwright, name, work, options, log):
    """500 MB in five films."""
    chrome = Exporter(playwright, work, options.port)
    try:
        copy = chrome.run("""async S => {
          const c = await S.create({name: 'Big films', start: 'http://big.test/'}), page = 'http://big.test/';
          let films = '';
          for (let i = 0; i < 5; i++) {
            const w = await c.bodyWriter(), piece = new Uint8Array(1 << 20);
            for (let k = 0; k < 100; k++) { for (let j = 0; j < 65536; j += 4) piece[j] = Math.random() * 256; piece[5] = i; piece[9] = k; await w.add(piece.slice()); }
            const {sha} = await w.finish('video/mp4');
            await c.addExchange({method: 'GET', address: page + i + '.mp4', status: 200, headers: [['content-type', 'video/mp4']], body_sha: sha, page, type: 'media', body_state: 'refetched'});
            films += `<video src="/${i}.mp4"></video>`;
          }
          await c.addExchange({method: 'GET', address: page, status: 200, headers: [['content-type', 'text/html']], body: new TextEncoder().encode('<!doctype html><title>Films</title><h1>Five films</h1>' + films), page, type: 'document'});
          await c.addPage({address: page, title: 'Films', how: 'start', document: page});
          await c.update({state: 'done'});
          return c.id; }""")

        def memory():
            total = 0
            for d in Path("/proc").iterdir():
                if d.name.isdigit():
                    try:
                        if chrome.profile.encode() in (d / "cmdline").read_bytes() or b"--type=" in (d / "cmdline").read_bytes() and chrome.profile.split("/")[-1].encode() in (d / "environ").read_bytes():
                            total += int(re.search(r"RssAnon:\s+(\d+)", (d / "status").read_text())[1])
                    except (OSError, TypeError):
                        pass
            return total / 1000
        wrong, notes = [], []
        for what in ("full", "simple"):
            before = most = memory()
            chrome.desk.evaluate("m => chrome.runtime.sendMessage(m)", {"what": "export." + what, "copy": copy})
            began = time.monotonic()
            while True:
                most = max(most, memory())
                now = chrome.desk.evaluate("() => chrome.runtime.sendMessage({what: 'export.state'})")
                if not now["what"]:
                    break
                chrome.desk.wait_for_timeout(100)
            if now["problem"]:
                wrong.append(f"{what}: {now['problem']}")
                continue
            path = Path(now["last"]["file"])
            notes.append(f"{what}: {path.stat().st_size / 1e6:.0f} MB in {time.monotonic() - began:.0f} s; the browser needed {most - before:.0f} MB more memory than before")
            if path.stat().st_size < 500e6:
                wrong.append(f"{what}: the file has only {path.stat().st_size} bytes")
            with zipfile.ZipFile(path) as z:
                if z.testzip():
                    wrong.append(f"{what}: the file is damaged")
            if most - before > 250:
                wrong.append(f"{what}: it needed {most - before:.0f} MB of memory")
        return wrong, notes
    finally:
        chrome.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("parts", nargs="*", metavar="PART")
    ap.add_argument("--port", type=int, default=18830)
    ap.add_argument("--talk", action="store_true")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--shots", action="store_true", help="also keep pictures of the pages (with --keep)")
    ap.add_argument("--simple", action="store_true", help="only the simple copy")
    ap.add_argument("--patience", type=float, default=12)
    options = ap.parse_args()
    log = (lambda s: print("     ", s, flush=True)) if options.talk else (lambda s: None)
    does = {"zip": zip_part, "corners": corners, "big": big, "stop": stop}
    work, bad = Path(tempfile.mkdtemp(prefix="export-check-")), 0
    try:
        for part in options.parts or [*does, *USUAL]:
            began = time.monotonic()
            try:
                with sync_playwright() as p:
                    wrong, notes = does.get(part, a_site)(p, part, work, options, log)
            except Exception as e:
                wrong, notes = [f"the check itself stopped: {type(e).__name__}: {str(e)[:800]}"], []
            print(f"{'FAIL' if wrong else 'PASS'}  {part:12} {time.monotonic() - began:5.0f} s", flush=True)
            for x in wrong:
                print("      -", x)
            for x in dict.fromkeys(notes):
                print("        (note)", x)
            bad += bool(wrong)
    finally:
        if options.keep:
            print("kept:", work)
        else:
            shutil.rmtree(work, ignore_errors=True)
    print("ALL PASS" if not bad else f"{bad} FAILED")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
