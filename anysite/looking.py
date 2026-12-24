"""What the explorer sees on a page: its words, its controls, its links, and whether the page is
really the one that was asked for. Nothing here presses anything (that is explorer.py).

    INIT_JS                      add to the browser context before the first page: remembers which
                                 elements have their own click and mouse-over handlers
    ask(frame, script, arg)      run a script in a frame, never waiting longer than a few seconds
    frames_of(page)              [(name, frame)]: the page and the visible frames in it
    words_on(page)               {place: text} of everything that can be read on it now
    controls_on(page)            Found(controls, links, sizes, players, title, heading, words, password)
    what_is_wrong(found, address, now_at, status, sign_in_page="")
                                 None, or Trouble(kind, why); kind: sign-in, missing, refused, busy, error

A control is a Control: css (a selector Playwright understands, also inside web components), frame
(name of the frame it is in, "" for the page itself), label, kind, shape (its place without the
numbers, the same for all rows of a list), do ("press", "hover" or "choose"), values (of a list to
choose from).
"""
import asyncio
import re
from collections import namedtuple
from dataclasses import dataclass, field
from urllib.parse import urlsplit

INIT_JS = r"""(() => {
  if (self.__cbHeard) return;
  const heard = new WeakMap(); Object.defineProperty(self, '__cbHeard', {value: heard});
  const add = EventTarget.prototype.addEventListener, wanted = /^(click|mousedown|mouseup|pointerdown|pointerup|touchstart|touchend|mouseenter|mouseover|pointerenter|pointerover)$/;
  EventTarget.prototype.addEventListener = function (type) {
    try { if (wanted.test(type) && this instanceof Element) { if (!heard.has(this)) heard.set(this, new Set()); heard.get(this).add(type); } } catch (e) {}
    return add.apply(this, arguments);
  };
})();"""

# Walks through everything on the page, web components included, giving each element a place (a CSS
# selector) and a shape (the same without numbers).
_WALK = r"""
  const tidy = s => (s || '').replace(/\s+/g, ' ').trim();
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'HEAD', 'LINK', 'META']);
  const seen = e => { if (!e.getClientRects().length) return false; const s = getComputedStyle(e); return s.visibility === 'visible'; };
  const count = new Map();
  for (const e of document.querySelectorAll('[id]')) count.set(e.id, (count.get(e.id) || 0) + 1);
  const walk = (root, base, shape, visit, inside) => {
    const kids = [...root.children], total = {}, at = {};
    for (const k of kids) total[k.localName] = (total[k.localName] || 0) + 1;
    for (const k of kids) {
      const n = k.localName; at[n] = (at[n] || 0) + 1;
      if (SKIP.has(k.tagName) || n.includes(':')) continue;
      const plain = k.id && k.id.length < 60 && !/[:\s]|\d{3,}/.test(k.id) && !(root.getRootNode() instanceof ShadowRoot) && count.get(k.id) === 1;
      const step = CSS.escape(n), join = base ? (root instanceof ShadowRoot ? ' ' : ' > ') : '';
      const css = plain ? '#' + CSS.escape(k.id) : base + join + step + (total[n] > 1 ? `:nth-of-type(${at[n]})` : '');
      const form = plain ? '#' + k.id.replace(/\d+/g, '0') : shape + join + step;
      const now = visit(k, css, form, inside);
      if (k.localName === 'svg') continue;
      if (k.shadowRoot) walk(k.shadowRoot, css, form, visit, now);
      walk(k, css, form, visit, now);
    }
  };
"""

WORDS_JS = "() => {" + _WALK + r"""
  const out = [];
  if (document.body) walk(document.body, 'body', 'body', (e, css) => {
    if (out.length > 6000) return;
    let t = ''; for (const n of e.childNodes) if (n.nodeType === 3) t += n.data;
    t = tidy(t);
    if (e.tagName === 'IMG') t = e.currentSrc && !e.currentSrc.startsWith('data:') ? 'picture ' + e.currentSrc : '';
    if (t && e.tagName !== 'OPTION' && seen(e)) out.push([css, t.slice(0, 300)]);
  });
  return out;
}"""

LABEL_JS = r"""e => { const t = s => (s || '').replace(/\s+/g, ' ').trim();
  const l = e.labels && e.labels.length ? t([...e.labels].map(x => x.innerText).join(' ')) : '';
  return (t(e.getAttribute('aria-label')) || (/^(INPUT|SELECT|TEXTAREA)$/.test(e.tagName) ? l || t(e.value) || t(e.name) : t(e.innerText || e.textContent)) || t(e.title) || l).slice(0, 80); }"""

CONTROLS_JS = "() => {" + _WALK + "const labelOf = " + LABEL_JS + r""";
  const ROLES = /^(button|tab|menuitem|menuitemradio|menuitemcheckbox|option|switch|treeitem|link|checkbox|radio|combobox)$/;
  const NATIVE = 'a[href],button,input,select,summary,textarea,[role=button],[role=tab],[role=link]';
  const heard = self.__cbHeard, has = (e, rx) => { const h = heard && heard.get(e); return !!h && [...h].some(t => rx.test(t)); };
  const CLICK = /click|down|up|touch/, OVER = /enter|over/;
  const framework = e => { for (const k of Object.keys(e)) {
      if (k.startsWith('__reactProps$') || k.startsWith('__reactEventHandlers$')) { const p = e[k] || {}; return [!!(p.onClick || p.onMouseDown || p.onPointerDown), !!(p.onMouseEnter || p.onMouseOver || p.onPointerEnter)]; }
      if (k === '_vei') { const v = e[k] || {}; return [!!(v.onClick || v.onMousedown), !!(v.onMouseenter || v.onMouseover)]; } }
    return [false, false]; };
  const byStyle = new Set();
  let budget = 300;
  for (const sheet of document.styleSheets) { let rules; try { rules = sheet.cssRules; } catch (e) { continue; }
    const go = list => { for (const r of list) { if (budget <= 0) return;
      if (r.selectorText && r.selectorText.includes(':hover')) for (const s of r.selectorText.split(',')) {
        const m = s.match(/^(.*?):hover(.*)$/); if (!m) continue;
        if (!/^\s*[\s>+~]\s*\S/.test(m[2]) && !(r.style && r.style.backgroundImage && r.style.backgroundImage !== 'none')) continue;
        budget--; try { for (const e of [...document.querySelectorAll(m[1].trim() || '*')].slice(0, 40)) byStyle.add(e); } catch (e) {} }
      if (r.cssRules) go(r.cssRules); } };
    go(rules); }
  const controls = [], links = [], sizes = new Set(); let players = 0, password = false;
  if (document.body) walk(document.body, 'body', 'body', (e, css, shape, inside) => {
    const n = e.localName, role = (e.getAttribute('role') || '').toLowerCase(), type = (e.type || '') + '';
    if (n === 'video' || n === 'audio') players++;
    if (n === 'img' || n === 'source') for (const p of (e.getAttribute('srcset') || '').split(/,\s+/)) { const u = p.trim().split(/\s+/)[0]; if (u && !u.startsWith('data:')) try { sizes.add(new URL(u, document.baseURI).href); } catch (x) {} }
    if (n === 'video' && e.poster) sizes.add(e.poster);
    if (n === 'iframe' || n === 'option') return inside;
    const shown = seen(e);
    if (n === 'input' && type === 'password' && shown) password = true;
    let kind = '';
    if (n === 'a' || n === 'area') {
      const raw = e.getAttribute('href') ?? e.getAttribute('xlink:href');
      if (raw !== null) {
        if (!/^\s*(#(?![\/!])|javascript:|$)/i.test(raw)) {
          let u = ''; try { u = new URL(raw, document.baseURI).href; } catch (x) {}
          if (u) links.push({url: u, css, shape, label: labelOf(e), shown, target: e.target || '', rel: e.rel || '', download: e.hasAttribute('download')});
          return true;
        }
        kind = 'link';
      }
    }
    const [fc, fo] = framework(e);
    const style = shown ? getComputedStyle(e) : null, up = e.parentElement;
    const pointer = !!style && style.cursor === 'pointer' && !(up && getComputedStyle(up).cursor === 'pointer');
    if (n === 'button' || n === 'summary' || n === 'select') kind = n;
    else if (n === 'input') { if (/^(button|submit|image|checkbox|radio|reset)$/.test(type)) kind = type; else return inside; }
    else if (n === 'textarea') return inside;
    else if (n === 'label') { const c = e.control; if (c && !seen(c) && /^(checkbox|radio)$/.test(c.type)) kind = c.type; }
    else if (ROLES.test(role)) kind = role;
    else if (!kind && !inside && (e.onclick || fc || has(e, CLICK) || pointer)) {
      const inner = e.querySelectorAll(NATIVE).length;
      if (!inner || (pointer && inner < 3)) kind = 'element';
    }
    const over = !!(e.onmouseenter || e.onmouseover || fo || has(e, OVER) || byStyle.has(e));
    if (!shown || !(kind || over)) return inside || !!kind;
    const b = e.getBoundingClientRect(); if (b.width < 3 || b.height < 3) return inside || !!kind;
    const base = {css, shape, label: labelOf(e), kind: kind || 'element', off: !!e.disabled || e.getAttribute('aria-disabled') === 'true',
                  toggles: n === 'summary' || e.hasAttribute('aria-expanded') || /^(checkbox|switch|menuitemcheckbox)$/.test(kind),
                  chosen: e.getAttribute('aria-selected') === 'true' || (type === 'radio' && e.checked)};
    if (over && b.height < innerHeight * .8) controls.push({...base, do: 'hover'});
    if (kind === 'select') controls.push({...base, do: 'choose', values: [...e.options].filter(o => !o.disabled).map(o => o.value).slice(0, 400), at: e.value});
    else if (kind) controls.push({...base, do: 'press'});
    return inside || !!kind;
  }, false);
  const h = document.querySelector('h1,h2,[role=heading]');
  return {controls, links, sizes: [...sizes].slice(0, 300), players, password, title: tidy(document.title), heading: h ? tidy(h.innerText).slice(0, 200) : '',
          words: tidy(document.body ? document.body.innerText : '').slice(0, 4000)};
}"""

Trouble = namedtuple("Trouble", "kind why")


@dataclass(eq=False)                # two controls are the same only if they are the same object
class Control:
    css: str
    shape: str
    label: str
    kind: str
    do: str
    frame: str = ""
    off: bool = False
    toggles: bool = False
    chosen: bool = False
    values: list = field(default_factory=list)
    at: str = ""                     # of a list: the value it has; of an ordinary link: where it leads

    @property
    def name(self):
        return f"{self.do}|{self.frame}|{self.css}|{self.label}"

    @property
    def looks(self):
        """The same for every row of a list, and for the same button on other pages."""
        return f"{self.do}|{self.frame}|{re.sub(r'[0-9]+', '0', self.shape)}|{re.sub(r'[0-9]+', '0', self.label)}"


@dataclass
class Found:
    controls: list = field(default_factory=list)
    links: list = field(default_factory=list)
    sizes: list = field(default_factory=list)
    players: int = 0
    title: str = ""
    heading: str = ""
    words: str = ""
    password: bool = False


def ask(frame, script, arg=None, seconds=15):
    """Run a script in a page or frame and give its answer, or None. (Playwright alone would wait for
    ever for a frame that never gets a page.)"""
    try:
        return frame._sync(asyncio.wait_for(frame._impl_obj.evaluate(script, arg), seconds))
    except Exception:                              # the page moved on, or the frame has gone
        return None


def frames_of(page):
    """[(name, frame)]. The name of a frame stays the same when the page is opened again."""
    out, names = [("", page.main_frame)], {}
    for f in page.frames[1:]:
        if len(out) > 12 or f.is_detached() or not f.url.startswith(("http", "about:srcdoc", "blob:")):
            continue
        p = urlsplit(f.url)
        name = f"{p.scheme}://{p.netloc}{p.path}" if p.netloc else f.url[:40]
        names[name] = names.get(name, 0) + 1
        out.append((name if names[name] == 1 else f"{name} #{names[name]}", f))
    return out


def words_on(page):
    out = {}
    for name, f in frames_of(page):
        for css, text in ask(f, WORDS_JS) or ():
            out[f"{name}|{css}"] = text
    return out


def controls_on(page):
    out = Found()
    for name, f in frames_of(page):
        got = ask(f, CONTROLS_JS)
        if not got:
            continue
        out.controls += [Control(frame=name, **c) for c in got["controls"]]
        out.links += [dict(x, frame=name) for x in got["links"]]
        out.sizes += got["sizes"]
        out.players += got["players"]
        if not name:
            out.title, out.heading, out.words, out.password = got["title"], got["heading"], got["words"], got["password"]
    return out


# ---------------------------------------------------------------- is this the page that was asked for?

SIGN_IN_ADDRESS = re.compile(r"/(?:log-?in|sign-?in|users/sign_in|session/new|wp-login\.php|sso|account/login|auth/login)(?:[/.?]|$)", re.I)
EXPIRED = re.compile(
    r"(?:session|sign-?in|login|log-?in) (?:has |is |was )?(?:now )?(?:expired|timed out|ended|no longer valid)|expired session|"
    r"(?:have|has) been (?:signed|logged) (?:out|off)|"
    r"(?:please |must |need to |have to )(?:sign|log) ?in(?: again| to (?:continue|view|see|access|go on))|"
    r"not (?:signed|logged) in|"
    r"sitzung ist abgelaufen|session a expir|sesi[oó]n ha (?:expirado|caducado)|sessie is verlopen", re.I)
MISSING = re.compile(
    r"\b404\b|\bnot found\b|page (?:does ?n.t|does not) exist|no longer (?:available|exists)|(?:could ?n.t|could not|cannot|can.t) find (?:that|this|the|your) page|"
    r"page (?:is )?(?:unavailable|missing)|nothing (?:was )?found here|seite nicht gefunden|page introuvable|p[aá]gina no encontrada|pagina niet gevonden", re.I)
REFUSED = re.compile(r"\b403\b|access (?:is )?denied|forbidden|not authori[sz]ed|(?:do not|don.t) have (?:permission|access)|not allowed to (?:view|see|open)", re.I)
BROKEN = re.compile(r"\b50[0-4]\b|internal server error|something went wrong|service (?:is )?unavailable|technical (?:difficulties|problem|error)|"
                    r"unexpected error|(?:try|come) (?:again|back) later|bad gateway", re.I)
ROBOT = re.compile(r"are you (?:a )?(?:human|robot)|verify (?:that )?you are human|unusual traffic|checking your browser|captcha", re.I)


def what_is_wrong(found, address, now_at, status, sign_in_page=""):
    """A site often says "that didn't work" with an ordinary answer. Only short pages, and what stands
    in the title or the heading, count: a long article may be about error messages."""
    asked, at = urlsplit(address), urlsplit(now_at or address)
    head = f"{found.title} | {found.heading}"
    short = found.words if len(found.words) < 700 else ""
    door = urlsplit(sign_in_page)
    at_door = lambda p: bool(sign_in_page and (p.netloc, p.path.rstrip("/")) == (door.netloc, door.path.rstrip("/"))  # noqa: E731
                             or SIGN_IN_ADDRESS.search(p.path + ("?" + p.query if p.query else "")))
    if status == 401:
        return Trouble("sign-in", "the site asks to sign in (401)")
    if at_door(at) and not at_door(asked):
        return Trouble("sign-in", "the site sent us to its sign-in page")
    if ROBOT.search(head) or (short and ROBOT.search(short) and len(short) < 400):
        return Trouble("robot", "the site wants to check that a person is there")
    if status in (429, 503):
        return Trouble("busy", f"the site is too busy ({status})")
    if status in (404, 410):
        return Trouble("missing", f"the site has no such page ({status})")
    if status == 403:
        return Trouble("refused", "this account may not open it (403)")
    if status and status >= 500:
        return Trouble("error", f"the site failed ({status})")
    if status and status >= 400:
        return Trouble("refused", f"the site refused it ({status})")
    if not at_door(asked):
        if found.password and len(found.words) < 1500 and (short or EXPIRED.search(head)):
            return Trouble("sign-in", "the site shows its sign-in form instead of the page")
        if EXPIRED.search(head) or (short and EXPIRED.search(short) and len(short) < 400):
            return Trouble("sign-in", "the site says the sign-in has run out")
    if len(found.words) < 1500:
        if MISSING.search(head):
            return Trouble("missing", "the site says there is no such page")
        if REFUSED.search(head):
            return Trouble("refused", "the site says this account may not open it")
        if BROKEN.search(head) and short:
            return Trouble("error", "the site says that something went wrong")
    return None
