"""Opens the offline copy made by tests/kapow_check.py with no network at all, and uses it like a
person would: every tab, video button, slide-down section, slider, the presentation in its place,
presentation mode, 'Show all' and the numbered result pages must work exactly as on the site.

    python3 tests/kapow_offline.py [OUT_DIR]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "no_internet"))
import no_internet  # noqa: E402,F401 - neither this test nor its browser can leave this computer
from playwright.sync_api import sync_playwright  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/kapow-out").resolve()
off = out / "offline"
fails = []


def check(ok, what):
    print(("  ok   " if ok else "  FAIL ") + what)
    if not ok:
        fails.append(what)


def find(part):
    for f in sorted(off.rglob("index.html")):
        p = f.parent.relative_to(off).as_posix()
        if p.endswith(part):
            return f
    return None


lesson, pm, unit, hub = find("unit/lesson-1"), find("lesson-1/lesson-1"), find("unit"), find("subject-planning")
with sync_playwright() as p:
    kw = {"executable_path": "/usr/bin/google-chrome"} if Path("/usr/bin/google-chrome").exists() else {}
    b = p.chromium.launch(headless=True, **kw)
    ctx = b.new_context(viewport={"width": 1280, "height": 900})
    ctx.route("http*://**/*", lambda r: r.abort())          # no internet at all
    pg = ctx.new_page()
    shown = lambda sel: pg.evaluate("(s) => { const e = document.querySelector(s); if (!e) return null;"
                                    " return getComputedStyle(e).display !== 'none' && e.getBoundingClientRect().height > 0; }", sel)
    pg.goto(lesson.as_uri())
    check(shown('.panel[data-p="0"]') and not shown('.panel[data-p="2"]'), "opens on the Watch tab")
    pg.get_by_role("button", name="Print", exact=True).click()
    check(shown('.panel[data-p="2"]') and not shown('.panel[data-p="0"]'), "Print tab opens (Watch closes)")
    hrefs = pg.eval_on_selector_all('.panel[data-p="2"] a[href]', "els => els.map(e => e.getAttribute('href'))")
    check(any(h.endswith("activity1.pdf") and not h.startswith("http") for h in hrefs), "Print links open the saved PDF")
    pg.get_by_role("button", name="Teacher knowledge").click()
    check(shown('.panel[data-p="3"]') and not shown('.panel[data-p="2"]'), "Teacher knowledge tab opens")
    pg.get_by_role("button", name="Watch").click()
    vsrc = lambda: pg.get_attribute(".player video", "src") or ""
    src0 = vsrc()
    check(src0.endswith(".mp4") and not src0.startswith("http"), f"Watch box plays the saved Teacher video ({src0[-40:]})")
    pg.get_by_role("button", name="Learner video: Print power! 1 3:20").click()
    src1 = vsrc()
    check(src1.endswith(".mp4") and src1 != src0 and "lrn1wst02" in pg.get_attribute(".player video", "data-cerebro-video"),
          f"Learner video button swaps in the saved Learner video ({src1[-40:]})")
    pg.get_by_role("button", name="Teacher video: Print power! 1 3:24").click()
    check(vsrc() == src0, "Teacher video button swaps it back")
    from urllib.parse import unquote
    check(all(Path(lesson.parent, unquote(x)).resolve().stat().st_size > 0 for x in (src0, src1)),
          "both video files are really there")
    pg.locator(".acc h2", has_text="Differentiation").click()
    check(pg.evaluate("() => [...document.querySelectorAll('.acc')].find(a => /Differentiation/.test(a.innerText)).classList.contains('open')"),
          "Differentiation slides down")
    pg.locator(".acc h2", has_text="Differentiation").click()
    check(not pg.evaluate("() => [...document.querySelectorAll('.acc')].find(a => /Differentiation/.test(a.innerText)).classList.contains('open')"),
          "...and back up")
    pg.locator(".side p", has_text="Success criteria").click()
    pg.locator(".side p", has_text="Learning intention").click()
    check(pg.evaluate("() => [...document.querySelectorAll('.side p')].filter(p => p.classList.contains('open')).length") == 2,
          "sidebar parts open on their own (two open at once, like the site)")
    pg.locator(".step h2", has_text="1: Recap").click()
    check(pg.evaluate("() => document.querySelector('.step').classList.contains('closed')"), "lesson-plan step closes")
    tr = lambda: pg.evaluate("() => document.querySelector('.track').style.transform")
    pg.locator(".ex .next").click()
    t1 = tr()
    pg.locator(".ex [role=tab]").nth(2).click()
    t2 = tr()
    pg.locator(".ex .prev").click()
    t3 = tr()
    check("-300" in t1 and "-600" in t2 and "-300" in t3, f"pupils' work slider: Next, dot 3, Previous ({t1} | {t2} | {t3})")
    fsrc = pg.get_attribute(".pres iframe", "src") or ""
    check(fsrc.endswith("view.html") and not fsrc.startswith("http"), f"the presentation sits in its place ({fsrc})")
    fr = pg.frame_locator(".pres iframe")
    img = lambda: pg.frames[-1].evaluate("() => document.getElementById('im').getAttribute('src')") if pg.frames[-1] != pg.main_frame else ""
    deck = next(f for f in pg.frames if f.url.endswith("view.html"))
    first = deck.evaluate("() => document.getElementById('im').getAttribute('src')")
    deck.evaluate("() => [...document.querySelectorAll('.h')].find(h => /next/i.test(h.title)).click()")
    second = deck.evaluate("() => document.getElementById('im').getAttribute('src')")
    check(first.startswith("slide 001") and second.startswith("slide 002"), "the presentation's own arrow turns the page")
    deck.evaluate("() => document.querySelectorAll('.h')[0].click()")
    check(deck.evaluate("() => getComputedStyle(document.getElementById('pop')).display") == "flex",
          "a picture on the slide opens big")
    deck.evaluate("() => document.getElementById('pop').click()")
    check(deck.evaluate("() => getComputedStyle(document.getElementById('pop')).display") == "none", "...and closes")
    ok = deck.evaluate("() => new Promise(r => { const i = document.getElementById('im'); i.complete && i.naturalWidth ? r(true) : (i.onload = () => r(true), i.onerror = () => r(false)); })")
    check(ok, "the slide picture loads with no internet")

    les2 = find("unit/lesson-2")
    pg.goto(les2.as_uri())
    s2 = pg.eval_on_selector_all("iframe", "els => els.map(e => e.getAttribute('src'))")
    check(any("what-is-an-algorithm" in (x or "") and not (x or "").startswith("http") for x in s2),
          "the one-slide page in a frame shows its saved copy")
    pg.goto(pm.as_uri())
    pg.get_by_text("Prepare your lesson", exact=True).click()
    pg.wait_for_timeout(300)
    check(pg.url.endswith("slides.html"), "presentation mode: 'Prepare your lesson' opens the saved slides")

    pg.goto(unit.as_uri())
    check(not shown(".more li.extra"), "unit: extra vocabulary hidden at first")
    pg.get_by_role("button", name="Show all").click()
    check(shown(".more li.extra"), "unit: 'Show all' shows the rest")
    check(pg.inner_text("#all").strip() == "Show less", "unit: the button now says 'Show less', like the site")
    pg.get_by_role("button", name="Show less").click()
    check(not shown(".more li.extra") and pg.inner_text("#all").strip() == "Show all", "unit: 'Show less' hides them again")

    pg.goto(hub.as_uri())
    names = lambda: pg.eval_on_selector_all("#res .card", "els => els.map(e => e.innerText.trim())")
    n1 = names()
    pg.locator("#pager span", has_text="3").click()
    n3 = names()
    links = pg.eval_on_selector_all("#res .card a", "els => els.map(e => e.getAttribute('href'))")
    pg.locator("#pager span", has_text="2").click()
    n2 = names()
    check(any("vocab-display" in x for x in n1) and any("only-on-page-3" in x for x in n3)
          and any("display-s4" in x for x in n2), f"Resources: numbered pages work offline ({len(n1)}, {len(n2)}, {len(n3)} results)")
    check(all(not h.startswith("http") for h in links), "Resources: results open the saved pages")
    b.close()

# The way the launchers open it: a small web server on this computer. The presentation must run as
# itself - its own scripts, data, animation, pictures - with every other address cut off.
import socket
import subprocess
import time
sock = socket.socket()
sock.bind(("127.0.0.1", 0))
port = sock.getsockname()[1]
sock.close()
srv = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"], cwd=str(out),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.0)
try:
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1280, "height": 900})
        mine = f"http://localhost:{port}/"
        blocked = []

        def gate(route):
            u = route.request.url
            if u.startswith(mine):
                return route.continue_()
            blocked.append(u)
            return route.abort()
        ctx.route("**/*", gate)
        pg = ctx.new_page()
        lesson = find("unit/lesson-1")
        pg.goto(mine + lesson.relative_to(out).as_posix())
        fr = None
        for _ in range(80):
            fr = next((f for f in pg.frames if f.url.rstrip("/").endswith("/genially/deck1")), None)
            if fr is not None:
                break
            pg.wait_for_timeout(250)
        check(fr is not None, "served like the launchers do: the presentation runs as itself in its place")
        if fr is not None:
            try:
                fr.wait_for_function("() => document.getElementById('data') && document.getElementById('data').textContent", timeout=8000)
            except Exception:  # noqa: BLE001
                pass
            body = fr.evaluate("() => document.body.textContent")
            check("Page 1 of 4" in body, "  it shows its first page")
            check(fr.evaluate("() => window.__player") == 1, "  its own script runs")
            check(fr.evaluate("() => document.getElementById('data').textContent") == "Ancient art 1 data",
                  "  its data loads (asked for with a changing address)")
            check(fr.evaluate("() => getComputedStyle(document.querySelector('.spin')).animationName") == "cbspin",
                  "  its animation runs")
            for k in range(3):
                fr.locator(".pg.on .next img").first.click()
                pg.wait_for_timeout(300)
            check("Page 4 of 4" in fr.evaluate("() => document.body.textContent"), "  its own arrows turn the pages")
            try:
                fr.wait_for_function("() => document.getElementById('late').naturalWidth > 0", timeout=5000)
                late = True
            except Exception:  # noqa: BLE001
                late = False
            check(late, "  a picture it loads only on page 4 shows")
            snd = fr.evaluate("""() => fetch(window.__deck.sound).then(r => r.status + ' ' + r.headers.get('content-type')).catch(e => 'error')""")
            check(snd.startswith("200"), f"  a sound named only in its data is there ({snd})")
        check(not any("127.0.0.1" in u for u in blocked), f"nothing went to the internet for it ({blocked[:3]})")
        p2 = ctx.new_page()
        p2.goto(mine + lesson.relative_to(out).as_posix())
        pg.wait_for_timeout(500)
        b.close()
finally:
    srv.terminate()
print("RESULT:", "ALL GOOD" if not fails else f"{len(fails)} problem(s)")
sys.exit(1 if fails else 0)
