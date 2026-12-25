// Makes a page show everything it has before it is left: goes all the way down, opens tabs, sections, lists and windows one
// at a time, follows "load more" and page numbers to their end, chooses each value of a list, starts the players. While it
// does so, capture.js saves what the site answers. Every press goes past the safety rules first (gate.js).
//
//   const look = new Reveal({capture, gate, tab, address, how, from, shared, set, offer, leave, pulse})
//       shared     one object for the whole run (see newShared): what was learned on other pages
//       set        limits, see LIMITS
//       offer(address, source, how)          an address was found                leave(label, why, times)     something was not tried
//       pulse()    called between two steps; it throws when everything must stop
//       spoiled(addresses, press)            a press led to "please sign in", "come back later" or a page that is saved in its own turn: what came of it is taken out
//   const trouble = await look.open()        open the page -> null, or {kind, why} as whatIsWrong gives it. Throws NotAPage.
//   await look.everything(between)           the rest of what is said above. between(): called when all is in sight and nothing is pressed yet
//   look.found                               {title, links, ...}: what stands on the page            look.since    when it was opened last
//   await leaveTab(capture, tab)             away from a page without its sending anything
//
// Every press is written down in the copy with what it changed, so that it can be done again:
//   control   {css, frame, do: "press" / "hover" / "choose", value, after: [the steps that lead to it, in the same form, with times]}
//             css: the place of the element, also inside web components. frame: '' is the page itself, else the frame's address.
//   changed   {answers, texts: [first new words], address, window, held}
//   state     "done", "nothing" (it changed nothing), "again" (only done to get somewhere) or "failed"
//
// Things that change by themselves (a clock, a show of pictures) are found out first and not looked at any more, so they
// never look like the work of a press. A control that gives nothing new twice is not used a third time.
import {describe, QUIET_PAGE} from './gate.js';
import {canonicalKey, pageName} from '../core/key.js';
import {pause, send, soft, web, within} from '../core/tab.js';
import {family, whatIsWrong} from './scope.js';

export const LIMITS = {secondsPerPage: 180, controls: 150, more: 100, dates: 12, values: 60, hovers: 25, linksInApp: 30, depth: 3, scrolls: 400, scrollSeconds: 90, sizes: 150, videoSeconds: 120};
export const newShared = () => ({tally: new Map(), words: new Set(), inApp: new Map(), walked: new Set(), compared: new Map(), asked: new Set(), freshIn: new Map(), sizes: new Set(), players: new Set(), hosts: new Set(), calm: new Map()});
// calm: pages of one kind that did not change by themselves and did not grow. After a few of them the others are not watched for as long.
const CALM = 4;

// The safety rules let this request go: did a press ask for something that was never asked for before?
export function countAsk(shared, a) {
  const k = canonicalKey(a.method, a.address, a.body, a.contentType).replace(/\d{10,}|0\.\d{6,}/g, '0');
  if (shared.asked.has(k)) return;
  if (shared.asked.size < 200000) shared.asked.add(k);
  if (a.press) shared.freshIn.set(a.press, (shared.freshIn.get(a.press) || 0) + 1);
}

export class NotAPage extends Error {}             // message: "file" (it is saved), "held", or what happened
export class PageTrouble extends Error { constructor(trouble) { super(trouble.why); this.trouble = trouble; } }

const L = '(?<![\\p{L}\\p{N}_])', R = '(?![\\p{L}\\p{N}_])', words = (list, more = '') => new RegExp(`${L}(?:${list})${R}${more ? '|' + more : ''}`, 'iu');
const MORE = words('more|older|next|forward|mehr|weiter|suivante?s?|plus|siguiente|más|mas|próxim[oa]|proxim[oa]|mais|successiv[oa]|altr[io]|volgende|meer|nästa|nasta|dalej|więcej|wiecej', '[›»→▶❯⟩]|下一|更多|次へ|다음|ещ[её]|далее');
const BACK = words('prev(?:ious)?|back|earlier|newer|zurück|zuruck|pr[eé]c[eé]dente?|anterior', '[‹«←◀❮]');
const CALENDAR = words('month|week|day|year|today|calendar|monat|woche|jahr|mois|semaine|mes|semana');
const MONTH_YEAR = /\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\.? (?:\d{1,2},? )?(?:19|20)\d\d\b/i;
const NUMBER = /^\d{1,4}$/, zeros = s => s.replace(/\d+/g, '0');

// ---------------------------------------------------------------- inside the page (handed over as text)

// Goes through everything on the page, web components included, giving each element a place and a shape (the place without numbers).
function helpers() {
  const tidy = s => (s || '').replace(/\s+/g, ' ').trim();
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'HEAD', 'LINK', 'META']);
  const seen = e => !!e.getClientRects().length && getComputedStyle(e).visibility === 'visible';
  const count = new Map();
  for (const e of document.querySelectorAll('[id]')) count.set(e.id, (count.get(e.id) || 0) + 1);
  const walk = (root, base, shape, visit, inside) => {
    const kids = [...root.children], total = {}, at = {};
    for (const k of kids) total[k.localName] = (total[k.localName] || 0) + 1;
    for (const k of kids) {
      const n = k.localName; at[n] = (at[n] || 0) + 1;
      if (SKIP.has(k.tagName) || n.includes(':')) continue;
      const plain = k.id && k.id.length < 60 && !/[:\s]|\d{3,}/.test(k.id) && !(root.getRootNode() instanceof ShadowRoot) && count.get(k.id) === 1;
      const step = CSS.escape(n), join = base ? root instanceof ShadowRoot ? ' ' : ' > ' : '';
      const css = plain ? '#' + CSS.escape(k.id) : base + join + step + (total[n] > 1 ? `:nth-of-type(${at[n]})` : ''), form = plain ? '#' + k.id.replace(/\d+/g, '0') : shape + join + step;
      const now = visit(k, css, form, inside);
      if (n === 'svg') continue;
      if (k.shadowRoot) walk(k.shadowRoot, css, form, visit, now);
      walk(k, css, form, visit, now);
    }
  };
  const all = (visit, start) => { if (document.body) walk(document.body, 'body', 'body', visit, start); };
  const labelOf = e => {
    const l = e.labels && e.labels.length ? tidy([...e.labels].map(x => x.innerText).join(' ')) : '';
    return (tidy(e.getAttribute('aria-label')) || (/^(INPUT|SELECT|TEXTAREA)$/.test(e.tagName) ? l || tidy(e.value) || tidy(e.name) : tidy(e.innerText || e.textContent)) || tidy(e.title) || l).slice(0, 80);
  };
  return {tidy, seen, all, labelOf};
}

function readWords({tidy, seen, all}) {
  const out = [];
  all((e, css) => {
    if (out.length > 6000) return;
    let t = '';
    for (const n of e.childNodes) if (n.nodeType === 3) t += n.data;
    t = e.tagName === 'IMG' ? e.currentSrc && !e.currentSrc.startsWith('data:') ? 'picture ' + e.currentSrc : '' : tidy(t);
    if (t && e.tagName !== 'OPTION' && seen(e)) out.push([css, t.slice(0, 300)]);
  });
  return out;
}

function readControls({tidy, seen, all, labelOf}) {
  const ROLES = /^(button|tab|menuitem|menuitemradio|menuitemcheckbox|option|switch|treeitem|link|checkbox|radio|combobox)$/, NATIVE = 'a[href],button,input,select,summary,textarea,[role=button],[role=tab],[role=link]';
  const heard = self.__cbHeard, has = (e, rx) => { const h = heard && heard.get(e); return !!h && [...h].some(t => rx.test(t)); }, CLICK = /click|down|up|touch/, OVER = /enter|over/;
  const framework = e => {
    for (const k of Object.keys(e)) {
      if (k.startsWith('__reactProps$') || k.startsWith('__reactEventHandlers$')) { const p = e[k] || {}; return [!!(p.onClick || p.onMouseDown || p.onPointerDown), !!(p.onMouseEnter || p.onMouseOver || p.onPointerEnter)]; }
      if (k === '_vei') { const v = e[k] || {}; return [!!(v.onClick || v.onMousedown), !!(v.onMouseenter || v.onMouseover)]; }
    }
    return [false, false];
  };
  const controls = [], links = [], sizes = new Set();
  let players = 0, password = false, budget = 4000;
  const size = (u, base) => { if (u && !/^(data|blob|about):|^#/i.test(u.trim())) try { sizes.add(new URL(u.trim(), base).href.split('#')[0]); } catch (x) { /* no address */ } };
  // pictures that the page's styles name: for pointing at something, for a dark or a narrow screen
  const styles = (list, base) => { for (const r of list) {
    if (budget-- <= 0) return;
    const text = r.style && r.style.cssText || '';
    if (text.includes('url(')) for (const m of text.matchAll(/url\(\s*(?:"([^"]*)"|'([^']*)'|([^)]*))\s*\)/g)) size(m[1] || m[2] || m[3], base);
    if (r.cssRules) styles(r.cssRules, base);
  } };
  for (const sheet of document.styleSheets) { let rules; try { rules = sheet.cssRules; } catch (e) { continue; } styles(rules, sheet.href || document.baseURI); }
  all((e, css, shape, inside) => {
    const n = e.localName, role = (e.getAttribute('role') || '').toLowerCase(), type = String(e.type || '');
    if (n === 'video' || n === 'audio') players++;
    if (n === 'img' || n === 'source') for (const p of (e.getAttribute('srcset') || '').split(/,\s+/)) size(p.trim().split(/\s+/)[0], document.baseURI);
    if (n === 'video' && e.poster) size(e.poster, document.baseURI);
    if (n === 'iframe' || n === 'option') return inside;
    const shown = seen(e);
    if (n === 'input' && type === 'password' && shown) password = true;
    let kind = '';
    if (n === 'a' || n === 'area') {
      const raw = e.getAttribute('href') ?? e.getAttribute('xlink:href');
      if (raw !== null) {
        if (!/^\s*(#(?![/!])|javascript:|$)/i.test(raw)) {
          let u = ''; try { u = new URL(raw, document.baseURI).href; } catch (x) { /* no address */ }
          if (u) links.push({url: u, css, shape, label: labelOf(e), shown, target: e.target || '', rel: e.rel || '', download: e.hasAttribute('download')});
          return true;
        }
        kind = 'link';
      }
    }
    const [fc, fo] = framework(e), style = shown ? getComputedStyle(e) : null, up = e.parentElement, pointer = !!style && style.cursor === 'pointer' && !(up && getComputedStyle(up).cursor === 'pointer');
    if (n === 'button' || n === 'summary' || n === 'select') kind = n;
    else if (n === 'input') { if (/^(button|submit|image|checkbox|radio|reset)$/.test(type)) kind = type; else return inside; }
    else if (n === 'textarea') return inside;
    else if (n === 'label') { const c = e.control; if (c && !seen(c) && /^(checkbox|radio)$/.test(c.type)) kind = c.type; }
    else if (ROLES.test(role)) kind = role;
    else if (!kind && !inside && (e.onclick || fc || has(e, CLICK) || pointer)) { const inner = e.querySelectorAll(NATIVE).length; if (!inner || pointer && inner < 3) kind = 'element'; }
    const over = !!(e.onmouseenter || e.onmouseover || fo || has(e, OVER));
    if (!shown || !(kind || over)) return inside || !!kind;
    const b = e.getBoundingClientRect();
    if (b.width < 3 || b.height < 3) return inside || !!kind;
    const base = {css, shape, label: labelOf(e), kind: kind || 'element', off: !!e.disabled || e.getAttribute('aria-disabled') === 'true',
      toggles: n === 'summary' || e.hasAttribute('aria-expanded') || /^(checkbox|switch|menuitemcheckbox)$/.test(kind), chosen: e.getAttribute('aria-selected') === 'true' || type === 'radio' && e.checked};
    if (over && b.height < innerHeight * .8) controls.push({...base, do: 'hover'});
    if (kind === 'select') controls.push({...base, do: 'choose', values: [...e.options].filter(o => !o.disabled).map(o => o.value).slice(0, 400), at: e.value});
    else if (kind) controls.push({...base, do: 'press'});
    return inside || !!kind;
  }, false);
  const h = document.querySelector('h1,h2,[role=heading]'), nav = performance.getEntriesByType('navigation')[0];
  return {controls: controls.slice(0, 3000), links: links.slice(0, 20000), sizes: [...sizes].slice(0, 500), players, password, title: tidy(document.title), heading: h ? tidy(h.innerText).slice(0, 200) : '',
    words: tidy(document.body ? document.body.innerText : '').slice(0, 4000), status: nav && nav.responseStatus || 0};
}

// Finds the control again and keeps it for useIt.
function findIt({seen, all, labelOf}, describe, css) {
  let e = null;
  try { all((x, place) => { if (place === css) { e = x; throw 0; } }); } catch (x) { if (x !== 0) throw x; }
  if (!e) return null;
  Object.defineProperty(self, '__cbAt', {value: e, configurable: true});
  return {usable: seen(e) && !e.disabled, label: labelOf(e), about: describe(e)};
}

function useIt(_, how, value) {
  const e = self.__cbAt;
  if (!e || !e.isConnected) return false;
  e.scrollIntoView({block: 'center', behavior: 'instant'});
  const b = e.getBoundingClientRect(), at = {bubbles: true, cancelable: true, composed: true, view: self, clientX: b.x + b.width / 2, clientY: b.y + b.height / 2, button: 0, detail: 1};
  const say = (type, more = {}) => e.dispatchEvent(new (type.startsWith('pointer') ? PointerEvent : MouseEvent)(type, {...at, pointerId: 1, isPrimary: true, pointerType: 'mouse', ...more}));
  if (how === 'choose') {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(e, value);
    for (const t of ['input', 'change']) e.dispatchEvent(new Event(t, {bubbles: true, composed: true}));
    return true;
  }
  if (how === 'away') { for (const t of ['pointerout', 'mouseout']) say(t); for (const t of ['pointerleave', 'mouseleave']) say(t, {bubbles: false}); return true; }
  for (const t of ['pointerover', 'mouseover']) say(t);
  for (const t of ['pointerenter', 'mouseenter']) say(t, {bubbles: false});
  for (const t of ['pointermove', 'mousemove']) say(t);
  if (how === 'hover') return true;
  say('pointerdown', {buttons: 1}); say('mousedown', {buttons: 1});
  if (e.focus) e.focus({preventScroll: true});
  say('pointerup'); say('mouseup');
  if (e.click) e.click(); else say('click');
  return true;
}

async function scrollStep(_, step) {
  const boxes = [document.scrollingElement || document.documentElement];
  for (const e of document.querySelectorAll('div,main,section,ul,ol,aside,article,tbody'))
    if (boxes.length < 6 && e.clientHeight > 150 && e.scrollHeight > e.clientHeight + 60 && /auto|scroll/.test(getComputedStyle(e).overflowY)) boxes.push(e);
  let left = 0, tall = 0, at = 0;
  for (const b of boxes) {
    const h = b.clientHeight || innerHeight, to = step === 'top' ? 0 : step === 'nudge' ? b.scrollTop - 200 : b.scrollTop + Math.max(100, h * .8);
    b.scrollTo({top: to, behavior: 'instant'});
    tall += b.scrollHeight; at += b.scrollTop;
    if (b.scrollTop + h < b.scrollHeight - 4) left++;
  }
  // Only what was really drawn counts as seen, so the page gets the time to draw. What still waits at the end is told to come.
  await Promise.race([new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 0)))), new Promise(r => setTimeout(r, 1000))]);
  if (step === 'top') for (const e of document.querySelectorAll('img[loading=lazy],iframe[loading=lazy]')) if (e.localName === 'iframe' || !e.complete) e.loading = 'eager';
  return [left, tall, at];
}

// Starts every player for a moment. One that gets its film in pieces is moved along until all of them have come.
async function playAll(_, ms) {
  const all = [], wait = t => new Promise(r => setTimeout(r, t)), find = r => { for (const e of r.querySelectorAll('*')) { if (e.localName === 'video' || e.localName === 'audio') all.push(e); if (e.shadowRoot) find(e.shadowRoot); } };
  find(document);
  const until = Date.now() + ms, short = [];
  await Promise.all(all.slice(0, 12).map(async m => {
    const muted = m.muted, was = m.currentTime, soon = Date.now() + 4000;
    try {
      m.muted = true; m.play().catch(() => 0);
      while (Date.now() < soon && !(m.currentTime > .3) && !m.error) await wait(100);
      m.pause();
      if (/^blob:/.test(m.currentSrc) && Number.isFinite(m.duration)) {
        const end = () => { for (let i = 0; i < m.buffered.length; i++) if (m.buffered.start(i) <= m.currentTime + .3 && m.buffered.end(i) >= m.currentTime) return m.buffered.end(i); return m.currentTime; };
        let still = 0;
        while (Date.now() < until && end() < m.duration - .5 && still < 40) { const e = end(); m.currentTime = Math.max(m.currentTime, e - .1); await wait(200); still = end() > e ? 0 : still + 1; }
        if (end() < m.duration - .5) short.push([Math.round(end()), Math.round(m.duration)]);
      }
      m.currentTime = was; m.muted = muted;
    } catch (e) { /* it can't be played here */ }
  }));
  return {players: all.length, short};
}

const script = (f, args, first = '') => `(${f})((${helpers})()${first ? ', ' + first : ''}${args.map(a => ', ' + (JSON.stringify(a) ?? 'undefined')).join('')})`;

// ---------------------------------------------------------------- leaving

export async function leaveTab(capture, tab) {
  if (tab.closed || !web(tab.url)) return;
  await tab.everywhere(QUIET_PAGE, 2000);
  const end = Date.now() + 4000;
  while (tab.waiting && Date.now() < end && !tab.closed) await pause(20);
  await within(soft(send(tab.top, 'Page.navigate', {url: 'about:blank'})), 8000);
  const gone = Date.now() + 3000;
  while (web(tab.url) && Date.now() < gone && !tab.closed) await pause(20);
}

// ---------------------------------------------------------------- one page

export class Reveal {
  constructor({capture, gate, tab, address, how = 'link', from = '', shared = newShared(), set = {}, offer = () => 0, leave = () => 0, pulse = () => 0, spoiled = () => 0}) {
    Object.assign(this, {capture, gate, tab, address, how, from, shared, offer, leave, pulse, spoiled, set: {...LIMITS, ...set}});
    this.state = []; this.places = new Set(); this.texts = new Set(); this.known = new Set(); this.rest = new Map();
    this.opened = this.presses = this.hovers = this.appLinks = 0; this.restless = this.scrolled = this.moreLinks = this.calm = this.grew = false; this.end = 0; this.why = ''; this.found = null;
  }

  // ---- asking the page
  async frames() {
    const all = [...this.tab.contexts.values()].filter(c => c.frame), main = all.find(c => c.frame === this.tab.mainFrame), out = main ? [['', main]] : [], names = new Map();
    for (const c of all) {
      if (c === main || out.length > 12) continue;
      const here = await this.ask(c, 'location.href', 1500);
      if (!here) continue;
      const name = here.split(/[?#]/)[0], n = (names.get(name) || 0) + 1;
      names.set(name, n);
      out.push([n === 1 ? name : `${name} #${n}`, c]);
    }
    return out;
  }

  async ask(c, expression, ms = 15000) {
    const r = await within(soft(send(c.where, 'Runtime.evaluate', {expression, contextId: c.id, returnByValue: true, awaitPromise: true})), ms, null);
    return r && r.result && !r.exceptionDetails ? r.result.value ?? null : null;
  }

  async words() {
    const out = new Map();
    for (const [name, c] of await this.frames()) for (const [css, t] of await this.ask(c, script(readWords, [])) || []) out.set(`${name}|${css}`, t);
    return out;
  }

  async controls() {
    const out = {controls: [], links: [], sizes: [], players: 0, title: '', heading: '', words: '', password: false, status: 0, read: false};
    for (const [name, c] of await this.frames()) {
      const got = await this.ask(c, script(readControls, []));
      if (!got) continue;
      out.controls.push(...got.controls.map(x => ({...x, frame: name}))); out.links.push(...got.links.map(x => ({...x, frame: name}))); out.sizes.push(...got.sizes);
      out.players += got.players;
      if (!name) Object.assign(out, {title: got.title, heading: got.heading, words: got.words, password: got.password, status: got.status, read: true});
    }
    return this.found = out;
  }

  // ---- opening
  async open() {
    this.pulse();
    const {tab, capture} = this, page = this.address.split('#')[0];
    await leaveTab(capture, tab);
    this.gate.kept.delete(page);
    const loads = tab.loads;
    this.since = Date.now();
    let got = await capture.open(tab, this.address, {how: this.how, came_from: this.from, quiet: 400, most: this.restless ? 5000 : 15000});
    if (!got.ok && !tab.closed && web(tab.url) && tab.loads === loads) got = {...got, ok: await capture.settled(tab, {quiet: 400, most: 45000, after: loads})};       // slow, not restless
    if (tab.closed) throw new Error('The tab was closed.');
    if (this.gate.kept.has(page)) throw new NotAPage('file');
    if (!web(tab.url)) throw new NotAPage(tab.held.some(h => h.address.split('#')[0] === page) ? 'held' : /^net::/.test(got.why) ? 'The site did not answer.' : 'The site sent no page.');
    this.restless = !got.ok;
    this.calm = (this.shared.calm.get(family(this.address)) || 0) >= CALM;
    this.before = await this.steady(this.opened > 0 || this.calm);
    this.opened++;
    for (let i = 0; i < 10 && !(await this.controls()).read && !tab.closed; i++) await pause(300);
    if (!this.found.read) throw new NotAPage('The page could not be read.');       // never "done" with nothing seen
    const trouble = whatIsWrong(this.found, this.address, tab.url, this.found.status);
    this.state = []; this.rest = new Map([[key([]), [[], this.sum(this.before)]]]);
    return trouble;
  }

  moving(place) { for (const m of this.places) if (place === m || place.startsWith(m + ' ')) return true; return false; }
  sum(all) { return [...all].filter(([k]) => !this.moving(k)).map(([k, t]) => k + '\n' + t).join('\n'); }

  // The words on the page once they no longer change. Places that keep changing by themselves are remembered.
  async steady(quick = false) {
    let last = await this.words(), same = 0;
    const changing = new Map();
    for (let i = 0; i < 10; i++) {
      await pause(quick ? 200 : 300);
      const now = await this.words(), moved = [...new Set([...last.keys(), ...now.keys()])].filter(k => last.get(k) !== now.get(k) && !this.moving(k));
      last = now;
      for (const k of moved) changing.set(k, (changing.get(k) || 0) + 1);
      same = moved.length ? 0 : same + 1;
      if (same >= 2 && i >= 3 || quick && same) break;
    }
    for (const [k, n] of changing) if (n >= 2) this.places.add(k);
    for (const t of last.values()) this.texts.add(t);
    return last;
  }

  gather(found = this.found) {
    const here = web(this.tab.url) ? this.tab.url : this.address;
    for (const x of found.links) if (!/\blogout\b/.test(x.rel)) this.offer(x.url, here, 'link');
  }

  // ---- the whole page
  async everything(between = () => 0) {
    this.gather();
    await this.scroll();
    if (!(await this.controls()).read) throw new NotAPage('The page could not be read.');
    this.gather();
    await this.otherSizes();
    await this.play();
    await between();
    await this.useControls();
    await this.secondLook();
  }

  // All the way down, a screen at a time. The end is only believed after a few tries: some lists need a moment, or a small move back.
  async scroll() {
    const {capture, tab, set} = this, end = Date.now() + set.scrollSeconds * 1000, all = await this.frames();
    let still = 0, tall = 0, far = -1, n = 0;
    for (; n < set.scrolls; n++) {
      this.pulse();
      let left = 0, height = 0, at = 0;
      for (const [, c] of all) { const got = await this.ask(c, script(scrollStep, [still === 2 ? 'nudge' : 'down']), 3000); if (got) { left += got[0]; height += got[1]; at += got[2]; } }
      await pause(40);
      if (!left || still) await capture.settled(tab, {quiet: 150, most: this.restless ? 600 : 5000});
      still = at > far + 4 || height > tall ? 0 : still + 1;
      if (n && height > tall) this.grew = true;
      tall = Math.max(tall, height); far = Math.max(far, at);
      if (still >= (this.calm && !this.grew ? 2 : 4) || n === 0 && !left && this.restless) break;
      if (Date.now() > end) { this.leave('The end of a long page', 'the page is so long that CEREBRO stopped going down'); break; }
    }
    if (n >= set.scrolls) this.leave('The end of a long page', 'the page goes on without an end');
    for (const [, c] of all) await this.ask(c, script(scrollStep, ['top']), 3000);
    this.scrolled = true;
    const kind = family(this.address);
    this.shared.calm.set(kind, this.grew || this.places.size || this.restless ? -1000 : (this.shared.calm.get(kind) || 0) + 1);
    await capture.settled(tab, {quiet: 300, most: this.restless ? 600 : 5000});
    this.before = await this.steady(true);
    this.rest.set(key([]), [[], this.sum(this.before)]);
  }

  // The same pictures in the sizes another screen would ask for, and those that show when something is pointed at.
  async otherSizes() {
    let n = 0;
    for (const u of new Set(this.found.sizes)) {
      if (this.shared.sizes.has(u) || !this.wanted(u)) continue;
      if (n >= this.set.sizes) { this.leave('More sizes of the pictures', 'there are very many of them'); break; }
      this.shared.sizes.add(u);
      if ((await this.capture.copy.find({address: u})).exchange) continue;
      n++; this.pulse();
      await this.capture.fetchFile(this.tab, u);
    }
  }
  wanted(u) { return web(u) && (this.shared.hosts.has(new URL(u).host) || this.shared.inside?.(u)); }

  async play() {
    if (!this.found.players) return;
    for (const [, c] of await this.frames()) {
      const got = await this.ask(c, script(playAll, [this.set.videoSeconds * 1000]), (this.set.videoSeconds + 15) * 1000);
      for (const [at, all] of got ? got.short : []) this.leave('A video', `only the first ${at} of ${all} seconds came`);
    }
    await this.capture.settled(this.tab, {quiet: 300, most: 10000});
  }

  // Two loads of one page ask for the same things; a value that differs says nothing (capture.learn finds it). So a page of
  // every kind that asks for data is opened twice.
  async secondLook() {
    const kind = family(this.address), n = this.shared.compared.get(kind) || 0;
    const asks = [...(this.capture.loads.get(pageName(this.address)) || new Map()).values()].some(run => run.some(x => x.body || x.address.includes('?') && pageName(x.address) !== pageName(this.address)));
    if (n >= 2 || !asks) return;
    this.shared.compared.set(kind, n + 1);
    if (this.opened > 1) return;
    const trouble = await this.open();
    if (trouble) throw new PageTrouble(trouble);
  }

  // ---------------------------------------------------------------- the controls
  async useControls() {
    const todo = [], reasons = new Map();
    this.lineUp(this.found.controls, [], 1, null, todo);
    this.links = this.found.links;
    todo.push(...this.linksInApp());
    this.end = Date.now() + this.set.secondsPerPage * 1000;
    while (todo.length) {
      const step = todo.shift(), c = step.control;
      let why = this.notWorth(c);
      if (!why) {
        this.pulse();
        why = await this.use(step, todo);
      }
      if (this.moreLinks) { this.moreLinks = false; todo.push(...this.linksInApp()); }
      if (why && why !== '-') reasons.set(why, [...(reasons.get(why) || []), c.label || c.kind]);
    }
    for (const [why, labels] of reasons) { const some = [...new Set(labels.map(x => x.slice(0, 40)))]; this.leave(some.slice(0, 8).join(', ') + (some.length > 8 ? ' ...' : ''), why, labels.length); }
  }

  lineUp(controls, chain, depth, top, todo, front = false) {
    const fresh = [];
    for (const c of controls) {
      const name = nameOf(c);
      if (this.known.has(name)) continue;
      this.known.add(name);
      if (!c.off && !c.chosen) fresh.push({control: c, chain, depth, top: top || c});
    }
    fresh.sort((a, b) => (a.control.do === 'hover') - (b.control.do === 'hover'));
    if (front) todo.unshift(...fresh); else todo.push(...fresh);
    return fresh.length;
  }

  // Does the site's script open its links itself, without loading a page? Then what it asks for on the way may differ from
  // what the page asks for when it is opened directly, so each link is used once.
  linksInApp() {
    const kind = family(this.address), {inApp, walked} = this.shared, out = [], families = new Set(), no = [...inApp.values()].filter(x => x === false).length;
    if (inApp.get(kind) === false || no >= 5 && ![...inApp.values()].includes(true)) return out;
    for (const x of this.links) {
      if (!x.shown || x.target === '_blank' || x.download || !web(x.url)) continue;
      const to = pageName(x.url);
      if (to === pageName(this.address) || walked.has(to) || families.has(family(to)) && inApp.get(kind) === undefined || !this.shared.opens?.(x.url)) continue;
      families.add(family(to));
      out.push({control: {...x, kind: 'link', do: 'press', at: x.url}, chain: [], depth: 1, top: null});
    }
    return out.slice(0, inApp.get(kind) ? this.set.linksInApp : 2);
  }

  notWorth(c) {
    const {tally, inApp, walked} = this.shared;
    if (c.kind === 'link' && c.at) return inApp.get(family(this.address)) === false || walked.has(pageName(c.at)) || this.appLinks >= this.set.linksInApp || Date.now() > this.end ? '-' : '';
    if (Date.now() > this.end) return 'there was no time left for this page';
    if (this.presses >= this.set.controls) return 'there are too many buttons on this page';
    if (c.do === 'hover' && this.hovers >= this.set.hovers) return '-';
    const [gave, nothing] = tally.get(looks(c)) || [0, 0], [rowGave, rowNothing] = tally.get(row(c)) || [0, 0];
    return nothing >= (gave ? 4 : 2) || rowNothing >= 8 && !rowGave ? '-' : '';
  }

  // Bring the page into the state after these steps.
  async goTo(chain) {
    if (this.state && key(this.state) === key(chain)) return true;
    if (!this.state || this.state.length) {
      const trouble = await this.open();
      if (trouble && ['sign-in', 'busy', 'error'].includes(trouble.kind)) throw new PageTrouble(trouble);
    }
    for (let i = 0; i < chain.length; i++) {
      const [c, value, times] = chain[i];
      for (let n = 0; n < times; n++) if (!await this.act(c, value, chain.slice(0, i), true)) { this.state = null; return false; }
    }
    this.state = chain;
    this.rest.set(key(chain), [chain, this.sum(await this.words())]);
    return true;
  }

  // The control on the page as it is now, or null.
  async handle(c) {
    const look = async css => { const f = (await this.frames()).find(([n]) => n === c.frame); if (!f) return null; const got = await this.ask(f[1], script(findIt, [css], String(describe)), 5000); return got && got.usable ? {...got, where: f[1]} : null; };
    const h = await look(c.css);
    if (h && (c.toggles || h.label === c.label)) return h;
    const was = this.found, now = await this.controls(), same = now.controls.filter(x => x.do === c.do && x.frame === c.frame && x.label === c.label && looks(x) === looks(c));      // it has moved
    this.found = was;
    if (same.length === 1) { c.css = same[0].css; return look(c.css); }
    return h && (!c.label || MORE.test(c.label)) ? look(c.css) : null;
  }

  // Do one thing with one control, and see what comes of it -> "changed" (see the top), or null: it could not be done, or may not be.
  async act(c, value = null, chain = [], again = false) {
    const {tab, capture, gate} = this;
    this.why = '';
    let h = await this.handle(c);
    if (!h && this.state && !this.state.length) {                           // it may appear only further down
      for (const [, f] of await this.frames()) for (let i = 0; i < 12; i++) await this.ask(f, script(scrollStep, ['down']), 2000);
      await pause(300);
      h = await this.handle(c);
    }
    if (!h) return null;
    if (c.do !== 'hover') {
      const d = gate.mayPress({...h.about, page: tab.url, find: c.css});
      if (!d.allow) { this.why = '-'; return null; }                        // it is on the gate's own list
    }
    const control = {css: c.css, frame: c.frame, do: c.do, ...(value !== null ? {value} : {})};
    if (chain.length) control.after = chain.map(([k, x, n]) => ({css: k.css, frame: k.frame, do: k.do, ...(x !== null ? {value: x} : {}), ...(n > 1 ? {times: n} : {})}));
    const before = await this.words(), was = tab.url, {arrivals, visit} = tab, loads = tab.loads, {freshIn} = this.shared;
    const {number, held} = await capture.press(tab, {label: c.label, control}, () => this.ask(h.where, script(useIt, [c.do, value]), 5000), {quiet: 250, most: this.restless ? 2500 : 12000});
    if (tab.closed || tab.crashed) throw new Error('The page stopped working.');
    if (tab.visit !== visit) await capture.settled(tab, {quiet: 400, most: 20000, after: web(tab.url) && tab.loads === loads && tab.loading ? loads : undefined});
    const newPage = tab.arrivals !== arrivals, fresh = freshIn.get(number) || 0, after = await this.settledWords(), changed = {};
    freshIn.delete(number);
    if (fresh) changed.answers = fresh;
    if (newPage && web(tab.url)) {
      const was = this.found, seen = await this.controls(), bad = whatIsWrong(seen, c.at || tab.url, tab.url, seen.status);
      this.found = was;
      if (bad && ['sign-in', 'busy', 'error', 'robot'].includes(bad.kind)) await this.spoiled([c.at || '', tab.url], number);
    }
    const went = await this.wentTo();
    if (went.length) { changed.window = went[0]; for (const u of went) this.offer(u, this.address, 'window'); }
    if (pageName(tab.url) !== pageName(was)) changed.address = pageName(tab.url);
    const texts = [...new Set([...after].filter(([k, t]) => !this.texts.has(t) && !this.moving(k)).map(([, t]) => t))];
    if (texts.length) changed.texts = texts.filter(t => !t.startsWith('picture ')).slice(0, 8);
    for (const t of texts) this.texts.add(t);
    c.new = texts.filter(t => !this.shared.words.has(t)).length;
    for (const t of texts) if (this.shared.words.size < 200000) this.shared.words.add(t);
    c.number = number; c.sum = this.sum(after); c.moved = c.sum !== this.sum(before); c.newPage = newPage;
    if (held.length) changed.held = true;
    await capture.copy.updatePress(number, {changed: capture.copy.cleanJson(changed), state: !(Object.keys(changed).length || c.moved) ? 'nothing' : again ? 'again' : 'done'});
    return changed;
  }

  async settledWords() {
    let last = await this.words(), now = last;
    for (let i = 0; i < 8; i++) {
      await pause(120);
      now = await this.words();
      if (this.sum(now) === this.sum(last) && !this.tab.waiting) break;
      last = now;
    }
    return now;
  }

  // Windows that the page wanted to open (they are not opened, see gate.js).
  async wentTo() {
    const all = await this.tab.everywhere('self.__cbOpened ? __cbOpened.splice(0) : []', 1500);
    return [...new Set(all.flat().filter(Boolean))];
  }

  // Use a control and follow up what it gives -> why it was not used, or ''.
  async use(step, todo) {
    const c = step.control, {set} = this;
    if (c.kind === 'tab' && !step.chain.length && this.state && this.state.length && this.state.length < 6 && this.state.every(([k]) => k.kind === 'tab' && k.frame === c.frame)) step.chain = this.state;      // from one tab straight to the next
    if (!await this.goTo(step.chain)) return 'the way to it could not be found again';
    if (c.do === 'choose') return this.choose(step, todo);
    this.presses++;
    if (c.do === 'hover') this.hovers++;
    const first = await this.act(c, null, step.chain);
    if (!first) return this.why || 'it could not be used';
    if (c.kind === 'link' && c.at) return this.usedLink(c);
    this.judge(c, first);
    if (await this.gone(first)) return '';
    let chain = [...step.chain, [c, null, 1]], times = 1, dull = 0, last = first;
    this.whereNow(c, chain);
    if (NUMBER.test(c.label || '')) return this.numbers(step, todo);
    const goingOn = c.do === 'press' && (MORE.test(c.label || '') || BACK.test(c.label || '')), fresh = goingOn ? 0 : await this.appeared(step, chain, todo);
    if (c.do === 'hover') {
      const f = (await this.frames()).find(([n]) => n === c.frame);
      if (f) await this.ask(f[1], script(useIt, ['away', null]), 2000);
      if (c.moved && !fresh) { await pause(150); c.sum = this.sum(await this.words()); this.whereNow(c, chain); }
      return '';
    }
    if (fresh || !c.moved || first.held || key(this.state || [0]) === key(step.chain)) return '';
    // once more: either it closes again what it opened, or it goes on to the next one
    const date = CALENDAR.test(c.label || '') || (first.texts || []).some(t => MONTH_YEAR.test(t)), most = date ? set.dates : set.more;
    let ended = false;
    while (times < most && Date.now() < this.end) {
      this.pulse();
      last = await this.act(c, null, [...step.chain, [c, null, times]]);
      if (!last) { ended = true; break; }                                    // it is gone, or switched off: the end
      times++;
      if (!goingOn) this.presses++;
      chain = [...step.chain, [c, null, times]];
      if (await this.gone(last)) return '';
      this.whereNow(c, chain);
      ended = last.held || !goingOn && this.state && key(this.state) === key(step.chain);
      dull = last.answers || c.new ? 0 : dull + 1;
      if (ended || dull >= 2 || c.toggles || !c.moved) { ended = true; break; }
    }
    if (!ended && times > 1) this.leave(c.label.slice(0, 60) || 'A button', date ? 'a calendar goes on without an end; the first pages of it are saved' : `it was pressed ${times} times and could still go on`);
    if (times > 1 && this.state) await this.appeared(step, this.state, todo);
    return '';
  }

  // Keep count of controls that gave something, here and on other pages.
  judge(c, changed) {
    const good = changed.answers || changed.window || changed.address || c.new;
    for (const k of [looks(c), row(c)]) { const [gave, nothing] = this.shared.tally.get(k) || [0, 0]; this.shared.tally.set(k, good ? [gave + 1, 0] : [gave, nothing + 1]); }
  }

  // Did the press lead to another page?
  async gone(changed) {
    if (!changed.address) return false;
    this.offer(this.tab.url, this.address, 'press');
    this.gather(await this.controls());
    this.state = null;
    return true;
  }

  // Which known state is the page in after a press?
  whereNow(c, chain) {
    if (c.newPage) this.rest.clear();                                       // a new document: nothing of before can be relied on
    for (const [state, sum] of this.rest.values()) if (sum === c.sum) { this.state = state; return; }
    this.state = chain;
    this.rest.set(key(chain), [chain, c.sum]);
  }

  // Controls and links that were not there before the press.
  async appeared(step, chain, todo) {
    const found = await this.controls();
    this.gather(found);
    if (step.depth >= this.set.depth) return 0;
    let {controls} = found;
    if (step.control.do === 'choose' || ['checkbox', 'radio', 'switch'].includes(step.control.kind)) {      // pages of a filtered list hold what the whole list holds
      const goesOn = x => NUMBER.test(x.label) || MORE.test(x.label) || BACK.test(x.label);
      for (const x of controls.filter(goesOn)) this.known.add(nameOf(x));
      controls = controls.filter(x => !goesOn(x));
    }
    return this.lineUp(controls, chain, step.depth + 1, step.top, todo, true);
  }

  // Page numbers: 2, 3, 4 ... one after the other, also those that only appear on the way.
  async numbers(step, todo) {
    const c = step.control, at = Number(c.label);
    let chain = this.state || [...step.chain, [c, null, 1]], n = at + 1;
    for (; n < at + this.set.more; n++) {
      if (Date.now() > this.end) return 'there was no time left for this page';
      await this.appeared(step, chain, todo);
      const x = this.found.controls.find(y => y.label === String(n) && y.kind === c.kind && y.frame === c.frame && y.do === 'press' && y.shape === c.shape && !y.off);
      if (!x) break;
      this.known.add(nameOf(x));
      for (let i = todo.length; i--;) { const y = todo[i].control; if (y.label === x.label && y.shape === x.shape && y.frame === x.frame) todo.splice(i, 1); }
      this.pulse();
      const got = await this.act(x, null, chain);
      if (!got || await this.gone(got)) break;
      chain = [...chain, [x, null, 1]];
      this.whereNow(x, chain);
      this.state = chain;
      if (!(got.answers || x.new || x.moved)) break;
    }
    if (n >= at + this.set.more) this.leave('Page numbers', 'there are more of them than CEREBRO follows');
    return '';
  }

  // Each single value of a list once; never combinations, which would only show the same things again.
  async choose(step, todo) {
    const c = step.control, values = c.values.filter(x => x !== c.at);
    let nothing = 0;
    for (let n = 0; n < values.length; n++) {
      if (n >= this.set.values || Date.now() > this.end) { this.leave(c.label.slice(0, 60) || 'A list to choose from', `${values.length - n} of its choices were not tried`); break; }
      this.pulse();
      this.presses++;
      const got = await this.act(c, values[n], step.chain);
      if (!got) return this.why || 'it could not be used';
      const chain = [...step.chain, [c, values[n], 1]];
      if (await this.gone(got)) { if (!await this.goTo(step.chain)) return 'the way to it could not be found again'; continue; }
      if (c.moved) await this.appeared({...step, depth: this.set.depth - 1}, chain, todo);
      nothing = got.answers || c.new ? 0 : nothing + 1;
      this.state = chain;
      if (got.held || nothing >= 5) break;
    }
    if (!values.length) return '';
    const got = await this.act(c, c.at, step.chain, true);
    this.state = null;
    if (got) for (const [state, sum] of this.rest.values()) if (sum === c.sum) this.state = state;
    return '';
  }

  // A link was pressed. Did the site's script open it itself?
  async usedLink(c) {
    const kind = family(this.address), {inApp, walked} = this.shared, here = this.tab.url;
    this.appLinks++;
    walked.add(pageName(c.at));
    if (c.newPage || !web(here)) {
      if (inApp.get(kind) === undefined) inApp.set(kind, false);
      if (web(here)) this.offer(here, this.address, 'link');
      await leaveTab(this.capture, this.tab);
      await this.spoiled([c.at, here], c.number);
    }
    else if (pageName(here) !== pageName(this.address)) {
      if (!inApp.get(kind)) this.moreLinks = true;                          // now it is known: the other links of this page as well
      inApp.set(kind, true);
      this.offer(here, this.address, 'in-app');
      this.gather(await this.controls());
    }
    this.state = null;
    return '';
  }
}

const key = chain => chain.map(([c, value, times]) => `${nameOf(c)}=${value}*${times}`).join(' > ');
const nameOf = c => `${c.do}|${c.frame}|${c.css}|${c.label}`;
const looks = c => `${c.do}|${c.frame}|${zeros(c.shape)}|${zeros(c.label)}`;                     // the same for every row of a list, and for the same button on other pages
const row = c => `row|${c.do}${c.frame}${zeros(c.shape)}`;
