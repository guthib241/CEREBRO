"""Checks of saving presentations, and of recording a page's tabs and sections, on small made-up
pages served from this computer (no real site is contacted).

    python tests/fix_checks_v7_presentations.py [path/to/cerebro.py]

The browser is the one Playwright brings, or the one CEREBRO_BROWSER names.
"""
import functools
import http.server
import importlib.util
import os
import shutil
import socketserver
import sys
import tempfile
import threading
import traceback
import types
from pathlib import Path

from playwright.sync_api import sync_playwright

here = Path(__file__).resolve().parent
prog = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent / "cerebro.py").resolve()
sys.argv = [str(prog)]
spec = importlib.util.spec_from_file_location("cerebro", prog)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
G, NS = c.Grabber, types.SimpleNamespace
tmp = Path(tempfile.mkdtemp(prefix="cb-v7-"))
web = tmp / "web"
web.mkdir()
fails = []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        fails.append(what)


def group(fn):
    """A group of checks that breaks off counts as failed; the others still run."""
    try:
        fn()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        check(False, f"{fn.__name__} ran to its end")


# ---------------- the made-up pages ----------------
PX = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
PRES = """<div class="lesson-presentation" style="width:800px;height:420px;position:relative;border:1px solid #333">
<div id="sl" style="font-size:40px;padding:30px"></div>
<button id="nx" aria-label="Next slide" style="position:absolute;right:10px;bottom:10px">Next</button></div>
<script>var S=[1,2,3,4,5,6].map(function(k){return 'Presentation slide '+k+' of 6: fact number '+k}), i=0;
function show(){document.getElementById('sl').textContent=S[i];} function nxt(){ if(i<S.length-1){i++;show();} }
show(); document.getElementById('nx').onclick=nxt;
document.addEventListener('keydown',function(e){if(e.key==='ArrowRight')nxt();});</script>"""


def swiper(words, n, per=1, w=900, h=140, hidden=False):
    """A slider as the Swiper library leaves it: el.swiper with its slides and slideNext()."""
    items = "".join(f'<div class="swiper-slide" style="flex:none;width:{w // per}px;height:{h}px;background:#cde">{words} {k}</div>'
                    for k in range(1, n + 1))
    return f"""<div class="swiper" style="width:{w}px;height:{h}px;overflow:hidden;font-size:24px;display:{'none' if hidden else 'flex'}">{items}</div>
<script>(function(){{var all=document.querySelectorAll('.swiper'),el=all[all.length-1],i=0;
el.swiper={{slides:[].slice.call(el.querySelectorAll('.swiper-slide')),params:{{slidesPerView:{per}}},
 slideNext:function(){{if(i<{n}-1){{i++;el.scrollLeft=i*{w // per};}}}}}};}})();</script>"""


def page_of(name, body, title="Lesson"):
    (web / name).write_text(f"<!doctype html><meta charset=utf-8><title>{title}</title>{body}", "utf-8")


page_of("carousel.html", "<h1>Lesson 3</h1>" + PRES + "<h2>Related lessons</h2>" + swiper("Related lesson", 8, per=3))
page_of("hidden.html", "<h1>Lesson 3</h1>" + PRES + swiper("Related lesson", 3, hidden=True))
page_of("own.html", "<h1>Lesson 3</h1>" + swiper("Related lesson", 9, per=3) + '<div class="lesson-presentation" style="width:820px">'
        + swiper("small", 5, per=5, w=400, h=40) + swiper("Big slide", 5, w=800, h=400) + "</div>")
page_of("gallery.html", "<h1>Pupils' work, slide show</h1>" + swiper("Pupil", 9, per=3), "Slides")


def reveal(shared):
    secs = "".join(f'<section><h2>Slide {s} heading</h2>'
                   + "".join(f'<p class="fragment"{f" data-fragment-index={max(0, k - 2)}" if shared else ""}>Slide {s} point {k}</p>'
                             for k in range(1, 4 if shared else 3)) + "</section>" for s in range(1, 5))
    return """<style>.reveal{width:900px;height:480px;position:relative;font-size:34px}
.reveal .slides section .fragment{opacity:0;visibility:hidden}
.reveal .slides section .fragment.visible{opacity:1;visibility:inherit}
.reveal .slides section{display:none}.reveal .slides section.present{display:block}</style>
<div class="reveal"><div class="slides">""" + secs + """</div></div>
<script>(function(){var ss=[].slice.call(document.querySelectorAll('.reveal section')),i=0;ss[0].classList.add('present');
window.Reveal={getTotalSlides:function(){return ss.length;},
 next:function(){var f=ss[i].querySelector('.fragment:not(.visible)');
   if(f){var x=f.getAttribute('data-fragment-index');[].forEach.call(ss[i].querySelectorAll('.fragment'),function(o){
     if(o===f||x!==null&&o.getAttribute('data-fragment-index')===x)o.classList.add('visible');});return;}
   if(i<ss.length-1){ss[i].classList.remove('present');i++;ss[i].classList.add('present');}}};
document.addEventListener('keydown',function(e){if(e.key==='ArrowRight')Reveal.next();});})();</script>"""


page_of("reveal.html", reveal(False))
page_of("reveal_shared.html", reveal(True))


def pm(escape, cover=False):
    """Presentation mode: a counter with an arrow, and icons whose window opens and shuts at a press."""
    place = "inset:0" if cover else "inset:20%"
    icons = "".join(f'<img alt="{n} icon" src="{PX}" style="cursor:pointer;width:30px;height:30px"> ' for n in ("LO", "SC", "Vocabulary"))
    return f"""<style>.hide{{display:none}}</style><div><div class="rail">{icons}</div>
<div id="ov" class="hide" style="position:fixed;{place};background:#fff;border:3px solid #39c;font-size:30px;z-index:50"></div>
<div class="ctl"><img id="nx" src="{PX}" style="cursor:pointer;width:30px;height:30px" alt=""><span id="cnt">1 / 4</span><img id="pv" src="{PX}" style="cursor:pointer;width:30px;height:30px" alt=""></div>
<div id="slide" style="font-size:40px;padding:40px"></div></div>
<script>var S=['Slide one text','Slide two text','Slide three text','Slide four text'],i=0;
function go(k){{i=Math.max(0,Math.min(S.length-1,k));document.getElementById('slide').textContent=S[i];document.getElementById('cnt').textContent=(i+1)+' / '+S.length;}}
go(0);document.getElementById('nx').onclick=function(){{go(i+1);}};document.getElementById('pv').onclick=function(){{go(i-1);}};
document.querySelectorAll('.rail img').forEach(function(m){{m.onclick=function(){{var o=document.getElementById('ov');
 if(!o.classList.contains('hide')&&o.dataset.k===m.alt){{o.classList.add('hide');return;}}
 o.dataset.k=m.alt;o.textContent='WINDOW of the '+m.alt;o.classList.remove('hide');}};}});
if({int(escape)})document.addEventListener('keydown',function(e){{if(e.key==='Escape')document.getElementById('ov').classList.add('hide');}});</script>"""


page_of("pm_escape.html", pm(True))
page_of("pm_toggle.html", pm(False))
page_of("pm_cover.html", pm(False, cover=True))


def live(row="", inner="", after=""):
    return f"""<main><h1>Unit page</h1>
<div role="tablist"><button role="tab" id="t1">Overview</button><button role="tab" id="t2">Details</button>{row}</div>
<div id="p1">Overview panel text</div><div id="p2" hidden>Details panel text {inner}</div>
<h3><button aria-expanded="false" id="acc">More information</button></h3><div id="accp" hidden>Hidden section text</div>{after}</main>
<script>function tab(k){{document.getElementById('p1').hidden=k!==1;document.getElementById('p2').hidden=k!==2;}}
document.getElementById('t1').onclick=function(){{tab(1);}};document.getElementById('t2').onclick=function(){{tab(2);}};
document.getElementById('acc').onclick=function(){{var p=document.getElementById('accp');p.hidden=!p.hidden;this.setAttribute('aria-expanded',String(!p.hidden));}};
document.querySelectorAll('[data-to]').forEach(function(b){{b.onclick=function(){{location.href=b.dataset.to;}};}});</script>"""


page_of("live_plain.html", live())
page_of("live_after.html", live(after='<div><button data-to="other1.html">Lesson two</button></div>'))
page_of("live_row.html", live(row='<button role="tab" data-to="other1.html">Lesson two</button>'))
page_of("live_inner.html", live(inner='<p><button data-to="other1.html">Lesson two</button></p>'))
page_of("live_many.html", live(after="".join(f'<div><p><button data-to="other{k}.html">Lesson {k}</button></p></div>' for k in range(1, 8))))
page_of("live_inside.html", live(inner="".join(f'<div><p><button data-to="other{k}.html">Lesson {k}</button></p></div>' for k in range(1, 8))))
for k in range(1, 8):
    page_of(f"other{k}.html", "<h1>Another page</h1>", "Other")


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


srv = Server(("127.0.0.1", 0), functools.partial(Quiet, directory=str(web)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}/"


def grabber():
    g = G.__new__(G)
    g._w = c._Agent()
    g.lock, g.qlock = threading.RLock(), threading.RLock()
    g.a = NS(max_slides=300, slide_wait=250, no_hotspots=False, max_hotspots=40, live_budget=60, no_slides=False,
             slides_only=False, no_offline=True)
    g.external = lambda u: False
    g.host = g.twin = BASE.split("/")[2]
    g.start, g.site, g.phase, g.out = BASE, None, "download", tmp / "out"
    g.allowed_hosts = {g.host}
    g.flags, g.decks_done, g.page_index, g.items, g.max_path = {}, {}, {}, {}, 240
    g.settle = lambda p: p.wait_for_load_state("load")
    g.calm = lambda p, most, least=100: p.wait_for_timeout(150)
    g.reserve_download = lambda: True
    return g


# ---------------- which slider is the presentation; how many slides it has ----------------
def sliders():
    def info(name):
        g = grabber()
        page.goto(BASE + name)
        fr, det = g.find_slideshow(page)
        return g, fr, det, fr.evaluate(G.SLIDE_INFO_JS)
    g, fr, det, i = info("carousel.html")
    check((i.get("perView") or 1) < 2, f"a presentation isn't judged by the 'Related lessons' slider under it ({i})")
    g.open_deck = lambda p, cx, it: (p, *g.find_slideshow(p), None)
    g.find_toggle = lambda p, f: None
    got = []
    g.write_slides = lambda slides, *a, **k: got.extend(slides) or {"slides": len(slides)}
    try:
        g.capture_deck(page, ctx, {"page": BASE + "carousel.html", "deck": {"kind": "page"}}, tmp)
    except c.NoFileButton as e:
        print("      refused:", e)
    check(len(got) == 6, f"...and all 6 of its slides are saved ({len(got)})")
    g, fr, det, i = info("hidden.html")
    n = len(g.step_slides(page, fr, det)[0])
    check(n == 6, f"a hidden slider of 3 doesn't cut a presentation of 6 short ({n})")
    g, fr, det, i = info("own.html")
    check(i == {"total": 5, "perView": 1, "lib": "swiper"}, f"a slider inside the presentation still says how many slides: the big one ({i})")
    n = len(g.step_slides(page, fr, det)[0])
    check(n == 5, f"...and is stepped through to its end ({n} of 5)")
    g, fr, det, i = info("gallery.html")
    check((i.get("perView") or 1) >= 3, f"a picture slider on its own is still known as one ({i})")


def reveal_steps():
    for name, want in (("reveal.html", 12), ("reveal_shared.html", 12)):
        g = grabber()
        page.goto(BASE + name)
        fr, det = g.find_slideshow(page)
        slides, _ = g.step_slides(page, fr, det)
        last = slides[-1][1].replace("\n", " / ")
        check(len(slides) == want and last.startswith("Slide 4") and "point " + ("3" if "shared" in name else "2") in last,
              f"{name}: saved to the last point of the last slide ({len(slides)} of {want}; last: {last})")


# ---------------- presentation mode: its windows are shut again ----------------
def presentation_mode():
    for name in ("pm_escape.html", "pm_toggle.html", "pm_cover.html"):
        g, got = grabber(), {}
        g.write_slides = lambda slides, folder, url, title, deck, extras, it: got.update(s=slides, x=extras) or {}
        ag = c.KapowAgent.__new__(c.KapowAgent)
        ag.g, ag.prepare = g, lambda p, u, d: None
        ag.capture_pm(page, ctx, {"page": BASE + name}, tmp)
        texts = [s[1].replace("\n", " / ") for s in got["s"]]
        check([x[3] for x in got["x"][0]] == ["LO", "SC", "Vocabulary"], f"{name}: the three windows have their pictures")
        check(len(texts) == 4 and not any("WINDOW" in t for t in texts) and "Slide two text" in texts[1],
              f"{name}: no window left open over the slides ({texts[1:]})")


# ---------------- a button that opens another page doesn't cost the recorded tabs ----------------
def live_parts():
    for name, labels in (("live_plain.html", []), ("live_after.html", ["other1"]), ("live_row.html", ["other1"]),
                         ("live_inner.html", ["other1"]), ("live_many.html", ["other1", "other2", "other3"]),
                         ("live_inside.html", ["other1", "other2", "other3"])):
        g, noted = grabber(), []
        g.phase = "map"
        g.note_page = lambda u, parent, depth: noted.append(u.rsplit("/", 1)[-1].split(".")[0])
        g.note_press = lambda url, depth, label, got: next(
            (g.note_page(u, url, depth) or u for u, m, nav in got[0] if nav and m == "GET"), None)
        g.note_players = g.note_wistia = lambda p, u: None
        g.record_found = lambda found, u, d: None
        g.collect = g.link_frames = lambda x: []
        g.load_everything = lambda p, u, d=0: None
        page.goto(BASE + name)
        data = g.record_live_parts(page, BASE + name, 0) or {}
        kinds = sorted(x["kind"] for x in (data.get("G") or {}).values())
        check(kinds == ["set", "toggle"], f"{name}: the tabs and the slide-down section are recorded ({kinds})")
        check(set(labels) <= set(noted), f"{name}: the page the button opens is noted ({noted})")
        check(page.url == BASE + name, f"{name}: still on the page that is saved next")
        want = {i for x in (data.get("G") or {}).values() for i in list(x["base"]) + [j for st in x["st"].values() for j in st]}
        have = page.evaluate("() => [...document.querySelectorAll('[data-cbl]')].map(e => e.getAttribute('data-cbl'))")
        check(bool(want) and want <= set(have), f"{name}: the recording belongs to the page as it is now")
        dead = page.evaluate("() => [...document.querySelectorAll('[data-to]')].filter(e => e.closest('[data-cbc]')).length")
        check(dead == 0, f"{name}: a button that opens a page isn't kept as a tab ({dead})")


# ---------------- Genially: back from a long jump ----------------
class Loc:
    def __init__(self, deck, sel):
        self.deck, self.sel, self.first = deck, sel, self

    def count(self):
        return 0

    def click(self, **k):
        self.deck.click(self.sel)

    def evaluate(self, js, *a, **k):
        if "click()" in js:
            self.click()


class Deck:
    """A stand-in for a Genially window: its pages, its own arrows, and extra buttons
    {page: (label, page it jumps to)}. skips: pages its 'next' leaves out; closed: no way back from those."""
    def __init__(self, total, extra, skips=(), closed=()):
        self.n, self.total, self.extra, self.skips, self.closed, self.spots = 1, total, extra, skips, closed, []
        self.mouse = NS(move=lambda *a: None, click=lambda *a: None)
        self.keyboard = NS(press=lambda *a: None)
        self.main_frame = NS(url="https://view.genially.com/abc")

    def look(self):
        out = []

        def add(kind, label, x):
            out.append({"i": len(out), "kind": kind, "page": 0, "label": label, "href": "", "x": x, "y": .9, "w": .05, "h": .05})
        if self.n not in self.closed:
            if self.n > 1:
                add("prev", "Go to the previous page", .1)
            if self.n < self.total:
                add("next", "Go to the next page", .9)
        if self.n in self.extra:
            add("pop", self.extra[self.n][0], .5)
        self.spots = out
        return out

    def click(self, sel):
        s = self.spots[int(sel.split('data-cbg="')[1].split('"')[0])]
        step = {"next": 1, "prev": -1}.get(s["kind"])
        if step is None:
            self.n = self.extra[self.n][1]
            return
        self.n = min(self.total, max(1, self.n + step))
        while self.n in self.skips:
            self.n += step

    def evaluate(self, js, arg=None):
        if js == G.GENIALLY_STATE_JS:
            return {"n": self.n, "total": self.total, "name": "", "text": f"PAGE {self.n}", "dialogs": 0, "dtext": "", "sig": f"0|{self.n}"}
        if js == G.GENIALLY_SPOTS_JS:
            return self.look()
        if "e.click()" in js:
            self.click(arg)
        return None

    def locator(self, sel):
        return Loc(self, sel)

    def wait_for_timeout(self, ms):
        pass

    def screenshot(self, **k):
        return b"picture of page %d" % self.n


def genially(deck, it):
    g, got = grabber(), []
    if hasattr(g, "press"):                              # (the press itself is not what is looked at here)
        g.press = lambda pg, el, **k: el.click() if hasattr(el, "click") else None
        g.press_key = lambda pg, key: None
    g.deck_in_place = lambda page, url, fsrc: (deck, None)
    g.live_bodies = lambda *a: None
    g.out.mkdir(exist_ok=True)
    g.deck_dir = lambda *a: g.out
    g.write_slides = lambda slides, *a, **k: got.extend(s[1] for s in slides) or {"slides": len(slides)}
    err = None
    try:
        g.capture_genially(NS(set_viewport_size=lambda *a: None), NS(on=lambda *a: None, remove_listener=lambda *a: None), it, tmp)
    except Exception as e:  # noqa: BLE001
        err = str(e)
    return got, err


def genially_jumps():
    def item():
        return {"page": BASE, "deck": {"kind": "genially", "frame": "https://view.genially.com/abc"}, "name": "presentation: Demo"}
    whole = [f"PAGE {k}" for k in range(1, 13)]
    got, err = genially(Deck(12, {2: ("Quiz", 11)}), item())
    check(got == whole and not err, f"a button that jumps 9 pages ahead: every page is saved, in order ({got} {err or ''})")
    got, err = genially(Deck(16, {p: ("Home", 1) for p in range(1, 17)}), item())
    check(got == [f"PAGE {k}" for k in range(1, 17)] and not err, f"a Home button on every one of 16 pages ({len(got)} saved {err or ''})")
    it = item()
    deck = lambda: Deck(12, {2: ("Quiz", 11)}, closed=(11,))
    got, err = genially(deck(), it)
    check(not got and bool(err), "a page with no way back: not saved as if it were whole")
    it2 = {k: v for k, v in it.items()}
    d = deck()
    d.closed = ()
    got, err = genially(d, it2)
    check(got == whole and not err, f"...and the next try saves all its pages ({len(got)} {err or ''})")
    got, err = genially(Deck(12, {}, skips=(4, 5)), item())
    check(len(got) == 10 and not err, f"a presentation whose own arrow leaves pages out is still saved ({len(got)} {err or ''})")


# ---------------- the folder an older version used ----------------
def old_folders():
    url = BASE + "unit/lesson-1/"
    a, b = "g:https://view.genially.com/aaa", "g:https://view.genially.com/bbb"

    def start(path_a, path_b):
        g = grabber()
        g.fit = lambda p, n=None: p
        g.type_dir = lambda folder, kind, sub: folder / "Slides"
        folder = g.out / "Files" / "lesson-1"
        g.deck_dir(folder, url, 1, "Presentation")
        g.deck_dir(folder, url, 2, "Presentation")
        its = [{"kind": "slides", "page": url, "path": p and f"Files/lesson-1/Slides/{p}/Presentation - all slides.pdf"}
               for p in (path_a, path_b)]
        g.items = {str(k): i for k, i in enumerate(its)}

        def where(k, i):
            try:
                return g.deck_dir(folder, url, k, "Presentation", its[i]).name
            except TypeError:                            # (before the fix it wasn't told which one it is)
                return g.deck_dir(folder, url, k, "Presentation").name
        return g, where
    g, where = start("Presentation", "Presentation (2)")
    got = (where(b, 1), where(a, 0))                     # the second one is saved again first
    check(got == ("Presentation (2)", "Presentation"), f"two presentations with one title: each keeps its own old folder ({got})")
    check(len(g.flags["deck_dirs"]) == 2, f"...and no third one is made ({len(g.flags['deck_dirs'])})")
    check((where(b, 1), where(a, 0)) == got, "...also when they are saved once more")
    g, where = start("", "Presentation")                 # the first was never saved; the second lies in 'Presentation'
    check(where(a, 0) != "Presentation", "one that was never saved doesn't take the folder of one that was")


# ---------------- Wistia: no size as small as asked for ----------------
def video_size():
    A = [{"type": "mp4_video", "url": f"u{h}.mp4", "height": h, "size": h * 1000} for h in (540, 720, 2160)]
    pick = lambda m: c.wistia_pick(A, m)["url"]
    check(pick(360) == "u540.mp4", f"--video-quality 360 with 540/720/2160 on offer: the smallest ({pick(360)})")
    check((pick(720), pick(1080), pick(None)) == ("u720.mp4", "u720.mp4", "u2160.mp4"), "otherwise the best one up to that size")


try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("CEREBRO_BROWSER") or None)
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        page = ctx.new_page()
        for fn in (sliders, reveal_steps, presentation_mode, live_parts):
            group(fn)
        browser.close()
    for fn in (genially_jumps, old_folders, video_size):
        group(fn)
finally:
    srv.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("All good." if not fails else f"{len(fails)} check(s) failed.")
sys.exit(1 if fails else 0)
