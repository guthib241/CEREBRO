"""The small window next to the site in Show-me mode. It is a window of the program's own: it lives in a
separate browser context, so the site can neither see it nor reach it, and nothing is put into the site's pages.

    panel = Panel(browser, headless=False)       opens it, at the right-hand side of the screen
    panel.beside(page)                           puts the site's window to the left of it
    panel.draw({...})                            shows a state (see showme.py: ShowMe.state); only changes are sent
    panel.clicks                                 what was pressed since: a list of (action, value), take them out with pop(0)
    panel.wait(ms)                               lets the browser work for a moment
    panel.closed                                 the person has closed it
    panel.close()

Everything it shows is set as plain text, so words that come from a site cannot do anything here.
"""
import json
import time

from .wire import quiet

WIDTH = 380

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>CEREBRO</title>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<style>
  :root { color-scheme: light dark; --ink: #1d2327; --soft: #5c666d; --line: #d9dee1; --back: #f6f7f7; --card: #fff;
          --main: #0b6e63; --on-main: #fff; --warn: #8a4b00; --warn-back: #fdf1dd; }
  @media (prefers-color-scheme: dark) { :root { --ink: #e8ecee; --soft: #a3adb3; --line: #3a4247; --back: #1a1e21;
          --card: #24292d; --main: #5cc7b8; --on-main: #08211d; --warn: #f3c276; --warn-back: #3a2c14; } }
  * { box-sizing: border-box; }
  html, body { height: 100%; margin: 0; }
  body { display: flex; flex-direction: column; font: 15px/1.45 system-ui, "Segoe UI", sans-serif; color: var(--ink); background: var(--back); }
  main { flex: 1; overflow: auto; padding: 14px 16px; }
  footer { padding: 12px 16px; border-top: 1px solid var(--line); background: var(--card); }
  h1 { font-size: 17px; margin: 0; } h2 { font-size: 15px; margin: 20px 0 6px; }
  p { margin: 4px 0; } .soft { color: var(--soft); } .small { font-size: 13px; }
  .wrap { overflow-wrap: anywhere; }
  dl { display: grid; grid-template-columns: 1fr auto; gap: 3px 12px; margin: 10px 0 0; } dd { margin: 0; font-variant-numeric: tabular-nums; text-align: right; }
  ul { list-style: none; margin: 0; padding: 0; } li { padding: 7px 0; border-top: 1px solid var(--line); } li:first-child { border-top: 0; }
  button { font: inherit; color: inherit; background: var(--card); border: 1px solid var(--soft); border-radius: 6px; padding: 7px 12px; cursor: pointer; }
  button:hover { border-color: var(--ink); } button:focus-visible { outline: 3px solid var(--main); outline-offset: 2px; }
  button.main { background: var(--main); border-color: var(--main); color: var(--on-main); font-weight: 600; }
  button.link { border: 0; background: none; padding: 0; text-align: left; text-decoration: underline; }
  button:disabled { opacity: .55; cursor: default; }
  #question { background: var(--warn-back); border: 1px solid var(--warn); border-radius: 8px; padding: 12px; margin: 12px 0; }
  #question h2 { margin: 0 0 4px; color: var(--warn); } #question button { display: block; width: 100%; margin-top: 8px; text-align: left; }
  #note { margin: 10px 0; } footer button { width: 100%; }
</style>
<main>
  <h1 id="title"></h1><p id="site" class="soft small wrap"></p>
  <p id="note" role="status"></p>
  <section id="question" role="alertdialog" aria-labelledby="ask" hidden><h2 id="ask"></h2><p id="about" class="wrap"></p>
    <p id="detail" class="small soft wrap"></p><div id="choices"></div></section>
  <dl id="saved"></dl>
  <section id="here"><h2>This page</h2><p id="name" class="wrap"></p><p id="state" class="small soft"></p><ul id="missed"></ul>
    <p><button id="signin" class="link small" hidden>Sign in in a separate window</button></p></section>
  <section id="flagged"><h2>Presses that need the live site</h2><ul></ul></section>
  <section id="gaps"><h2>Pages with something missing</h2><ul></ul></section>
</main>
<footer><button id="done" class="main"></button></footer>
</html>"""

DRAW_JS = r"""s => {
  const $ = id => document.getElementById(id), text = (e, t) => { t = t || ''; if (e.textContent !== t) e.textContent = t; };
  const tell = (what, value) => window.cerebroPanel(what, value === undefined ? '' : String(value));
  const make = (tag, t, cls) => { const e = document.createElement(tag); if (t) e.textContent = t; if (cls) e.className = cls; return e; };
  const list = (ul, rows, row) => { const key = JSON.stringify(rows); if (ul.dataset.key === key) return; ul.dataset.key = key;
    ul.replaceChildren(...rows.map(r => { const li = make('li'); row(li, r); return li; })); };
  text($('title'), s.title); text($('site'), s.site); text($('note'), s.note);
  const q = s.question; $('question').hidden = !q;
  if (q && $('question').dataset.id !== String(q.id)) {
    $('question').dataset.id = q.id; text($('ask'), q.title); text($('about'), q.text); text($('detail'), q.detail);
    $('choices').replaceChildren(...q.choices.map(([id, label]) => { const b = make('button', label);
      b.dataset.choice = id; b.onclick = () => { $('question').hidden = true; tell('answer', q.id + ':' + id); }; return b; }));
    $('question').scrollIntoView();
  }
  if (!q) delete $('question').dataset.id;
  const saved = JSON.stringify(s.saved);
  if ($('saved').dataset.key !== saved) { $('saved').dataset.key = saved;
    $('saved').replaceChildren(...s.saved.flatMap(([a, b]) => [make('dt', a), make('dd', b)])); }
  $('here').hidden = !s.here; if (s.here) { text($('name'), s.here.name); text($('state'), s.here.state); $('signin').hidden = !s.here.signin;
    list($('missed'), s.here.missed, (li, m) => { li.append(make('p', (m.saved ? '✓ ' : '') + m.what, 'wrap'), make('p', m.why, 'small soft wrap')); }); }
  $('flagged').hidden = !s.flagged.length;
  list($('flagged').querySelector('ul'), s.flagged, (li, f) => { li.append(make('p', f.label, 'wrap'), make('p', f.why, 'small soft wrap')); });
  $('gaps').hidden = !s.gaps.length;
  list($('gaps').querySelector('ul'), s.gaps, (li, g) => { const b = make('button', (g.saved ? '✓ ' : '') + g.name, 'link wrap');
    b.dataset.open = g.address; b.onclick = () => tell('open', g.address); li.append(b, make('p', g.why, 'small soft wrap')); });
  text($('done'), s.done || 'Done'); $('done').disabled = !!s.busy;
  $('done').onclick = () => { $('done').disabled = true; tell('done'); }; $('signin').onclick = () => tell('signin');
}"""


class Panel:
    def __init__(self, browser, headless=False):
        self.headless, self.clicks, self.closed, self.last = headless, [], False, None
        self.context = browser.new_context(no_viewport=True, service_workers="block")
        self.context.route("**/*", lambda route: route.abort())
        self.context.expose_binding("cerebroPanel", lambda source, what, value: self.clicks.append((what, value)))
        first = self.context.new_page()
        self.page = first
        if not headless:                           # a window without tabs, which may also be narrower
            try:
                with first.expect_popup(timeout=5000) as p:
                    first.evaluate(f"void window.open('about:blank', 'cerebro', 'popup,width={WIDTH},height=800')")
                self.page = p.value
                first.close()
            except Exception:
                self.page = first                  # an ordinary window will do
        self.page.set_content(PAGE)
        self.page.once("close", lambda *_: setattr(self, "closed", True))

    def _place(self, page, left, width, height):
        cdp = page.context.new_cdp_session(page)
        try:
            number = cdp.send("Browser.getWindowForTarget")["windowId"]
            cdp.send("Browser.setWindowBounds", {"windowId": number, "bounds": {"windowState": "normal"}})
            cdp.send("Browser.setWindowBounds", {"windowId": number, "bounds": {
                "left": int(left), "top": 0, "width": int(width), "height": int(height)}})
        finally:
            quiet(cdp.detach)

    def beside(self, page):
        """The site at the left, the panel at the right."""
        if self.headless or self.closed:
            return
        size = quiet(self.page.evaluate, "() => [screen.availWidth, screen.availHeight, screen.availLeft || 0]") or [1360, 800, 0]
        wide = max(500, size[0] - WIDTH)
        quiet(self._place, page, size[2], wide, size[1])
        quiet(self._place, self.page, size[2] + min(wide, size[0] - WIDTH), WIDTH, size[1])

    def draw(self, state):
        now = json.dumps(state)
        if self.closed or now == self.last:
            return
        self.last = now
        quiet(self.page.evaluate, DRAW_JS, state)

    def call(self):
        """There is a question: come to the front."""
        if not self.closed and not self.headless:
            quiet(self.page.bring_to_front)

    def wait(self, ms):
        if self.closed or quiet(self.page.wait_for_timeout, ms) is None and self.page.is_closed():
            self.closed = True
            time.sleep(ms / 1000)

    def close(self):
        quiet(self.context.close)
