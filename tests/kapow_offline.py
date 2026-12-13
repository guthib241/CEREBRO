"""Opens the offline copy made by tests/kapow_check.py with no network at all, and uses it like a
person would: every tab, video button, slide-down section, slider, the presentation in its place,
presentation mode, 'Show all' and the numbered result pages must work exactly as on the site.

    python3 tests/kapow_offline.py [OUT_DIR]
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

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
print("RESULT:", "ALL GOOD" if not fails else f"{len(fails)} problem(s)")
sys.exit(1 if fails else 0)
