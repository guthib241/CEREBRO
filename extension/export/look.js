// What runs inside the pages while the simple copy is made. The pages come from the saved copy, never from the real site, so everything
// may be pressed here. These functions are handed to the browser as text: each may use only what is written inside it.

// In the page's own world, before its first script: nothing may ask, open windows or go on changing by itself.
export function onStage() {
  if (self.__cbStage) return;
  Object.defineProperty(self, '__cbStage', {value: 1});
  if (!self.document) return;
  const tell = o => self.__cbTell && self.__cbTell(o), full = u => { try { return new URL(String(u), document.baseURI).href; } catch (e) { return ''; } };
  self.alert = self.print = () => {}; self.confirm = () => false; self.prompt = () => null;
  self.open = u => { if (u) tell({what: 'opens', url: full(u)}); return null; };
  try { document.requestFullscreen = Element.prototype.requestFullscreen = () => Promise.resolve(); } catch (e) { /* fixed */ }
  const attach = Element.prototype.attachShadow;               // a closed component can be read too
  Element.prototype.attachShadow = function attachShadow(o) { return attach.call(this, {...o, mode: 'open'}); };
  // Clocks, adverts and slides that move on by themselves stand still while the page is looked at.
  // A clock may strike once first, or there would be no time on it.
  const every = self.setInterval, slow = new Map(), born = performance.now();
  self.setInterval = function setInterval(f, ms, ...a) { const id = every.call(self, f, ms, ...a); if (ms >= 300) slow.set(id, performance.now() + Number(ms)); return id; };
  Object.defineProperty(self, '__cbFreeze', {value: async () => {
    const wait = Math.max(0, ...[...slow.values()].filter(t => t < born + 4000).map(t => t - performance.now()).filter(t => t < 1100));
    if (wait > 0) await new Promise(r => setTimeout(r, wait + 20));
    slow.forEach((t, id) => clearInterval(id)); slow.clear();
  }});
}

// In a world of our own beside the page's scripts, which can not change anything here.
//
//   __cbLook.snap() -> text   the page as it is now: {url, base, title, standard, sheets, root: node}
//        node: a text, or {t: tag, a: attributes, c: [children], s: [children of its shadow], n: 'svg' or 'math', h: 1 (not shown at all),
//                          k: a control {kind: 'press', 'choose', 'hover' or 'link', label, options, last: 1 (try it after the others)},
//                          m: 1 (a window in front of everything), css, now (address of the picture shown), data (its bytes as an address),
//                          frame (number of the frame in it), film: 1 (played by the site's own player)}
//   .at(path)   the element at a path: numbers of children, "s3" for the fourth child in a shadow
//   .press(path, kind, value)    .still(quiet, most)    .through(most, from)   .clear()
export function looker() {
  if (self.__cbLook) return;
  const frames = new WeakMap(), L = self.__cbLook = {frames, last: performance.now()}, watched = new WeakSet();
  const eye = new MutationObserver(() => { L.last = performance.now(); });
  const watch = r => { if (!watched.has(r)) { watched.add(r); eye.observe(r, {subtree: true, childList: true, attributes: true, characterData: true}); } };
  const SKIP = /^(script|noscript|template|base)$/, wait = ms => new Promise(r => setTimeout(r, ms));
  watch(document);

  // The children that count. Pieces of text next to each other are one.
  const kids = n => {
    const out = [];
    for (const c of n.childNodes) {
      if (c.nodeType === 3 || c.nodeType === 4) { if (typeof out[out.length - 1] === 'string') out[out.length - 1] += c.data; else out.push(c.data); }
      else if (c.nodeType === 1 && !SKIP.test(c.localName)) out.push(c);
    }
    return out;
  };
  L.at = path => {
    let e = document.documentElement;
    for (const p of path.split('/').filter(Boolean)) { e = e && (p[0] === 's' ? e.shadowRoot && kids(e.shadowRoot)[+p.slice(1)] : kids(e)[+p]); if (!e || typeof e === 'string') return null; }
    return e;
  };

  const rules = sheet => { try { return [...sheet.cssRules].map(r => r.cssText).join('\n'); } catch (e) { return ''; } };
  // Styles that a script wrote are not in the text of their element.
  const styleText = e => {
    const said = e.textContent;
    if (!e.sheet) return said;
    let n = 0, now = 0;
    try { now = e.sheet.cssRules.length; const s = new CSSStyleSheet(); s.replaceSync(said); n = s.cssRules.length; } catch (x) { return said; }
    return now > n ? rules(e.sheet) : said;
  };

  const PRESS = 'button,summary,[role=button],[role=tab],[role=switch],[role=menuitem],[role=menuitemcheckbox],[role=menuitemradio],[role=option],[role=radio],[role=checkbox],[role=treeitem],[onclick],[aria-expanded],[aria-controls],' +
    '[data-toggle],[data-bs-toggle],input[type=button],input[type=submit],input[type=image],input[type=checkbox],input[type=radio]';
  const REVEALS = /\b(more|next|show|expand|open|view|all|older|newer|read|see|details)\b|mehr|weiter|suivant|plus|más|siguiente|altro|mais/i;
  const label = e => (e.getAttribute('aria-label') || (/^(input|select)$/.test(e.localName) ? e.value : e.innerText || e.textContent) || e.title || e.name || '').trim().replace(/\s+/g, ' ').slice(0, 60);
  const control = (e, cs, hand) => {
    if (e.disabled || e.getAttribute('aria-disabled') === 'true' || cs.visibility === 'hidden' || cs.pointerEvents === 'none') return null;
    const tag = e.localName, link = tag === 'a' && e.hasAttribute('href') ? e.getAttribute('href').trim() : null, k = {label: '', kind: 'press'};
    if (tag === 'select') { if (e.multiple || e.options.length < 2 || e.options.length > 40) return null; k.kind = 'choose'; k.options = [...e.options].filter(o => !o.disabled && !o.selected).map(o => o.value); k.now = e.value; }
    else if (link && !/^(#|javascript:)/i.test(link)) { if (!e.matches(PRESS) && !REVEALS.test(label(e)) && !e.hasAttribute('data-remote')) return null; k.kind = 'link'; }
    else if (tag === 'a' || e.matches(PRESS)) { /* a button of some kind */ }
    else if (e.matches('[tabindex="0"],[aria-haspopup]') && cs.cursor !== 'pointer') k.kind = 'hover';
    else if (!hand || cs.cursor !== 'pointer' || tag === 'label' || tag === 'option' || e.closest('label')) return null;
    const r = e.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return null;
    k.label = label(e);
    if (link) k.href = e.href;
    if (e.type === 'submit' && e.form || k.kind === 'link') k.last = 1;
    k.like = tag + '.' + e.className + (tag === 'a' ? '' : ' ' + (e.getAttribute('role') || ''));
    return k;
  };

  let blobs = null;
  const inside = async u => {                                  // the bytes behind an address that only this page knows
    const b = await (await fetch(u)).blob();
    if (b.size > 30e6) return '';
    return new Promise((y, n) => { const r = new FileReader(); r.onload = () => y(r.result); r.onerror = n; r.readAsDataURL(b); });
  };
  const drawn = e => { try { const c = e.localName === 'canvas' ? e : Object.assign(document.createElement('canvas'), {width: e.naturalWidth, height: e.naturalHeight}); if (c !== e) c.getContext('2d').drawImage(e, 0, 0); return c.width && c.height ? c.toDataURL() : ''; } catch (x) { return ''; } };

  const node = (e, gone, parentHand) => {
    const n = {t: e.localName, a: {}, c: []}, tag = n.t, ns = e.namespaceURI;
    if (ns === 'http://www.w3.org/2000/svg') n.n = 'svg'; else if (ns === 'http://www.w3.org/1998/Math/MathML') n.n = 'math';
    for (const {name, value} of e.attributes) n.a[name] = value;
    const cs = gone ? null : getComputedStyle(e);
    if (gone || cs.display === 'none') { gone = true; n.h = 1; }
    if (tag === 'style') { n.css = styleText(e); return n; }
    if (tag === 'input') {
      const kind = (e.type || '').toLowerCase();
      if (/^(checkbox|radio)$/.test(kind)) { delete n.a.checked; if (e.checked) n.a.checked = ''; }
      else if (/^(password|hidden|file)$/.test(kind)) delete n.a.value;
      else if (e.value) n.a.value = e.value; else delete n.a.value;
    }
    if (tag === 'textarea') { n.c = [e.value]; return n; }
    if (tag === 'option') { delete n.a.selected; if (e.selected) n.a.selected = ''; }
    if (tag === 'img') { if (e.currentSrc) n.now = e.currentSrc; if (e.src.startsWith('blob:')) blobs.push([n, e]); }
    if (tag === 'canvas') { n.data = drawn(e); n.w = e.width; n.height = e.height; }
    if (tag === 'video' || tag === 'audio') { if (e.currentSrc) n.now = e.currentSrc; if (/^(blob|mediasource):/.test(e.currentSrc) || e.srcObject) n.film = 1; }
    if (tag === 'iframe' || tag === 'frame') { const f = frames.get(e); if (f) n.frame = f; return n; }
    if (!gone) {
      try { if (e.matches(':modal,:popover-open') || e.getAttribute('aria-modal') === 'true') n.m = e.matches(':modal') ? 2 : e.matches(':popover-open') ? 3 : 1; } catch (x) { /* an old browser */ }
      const k = control(e, cs, !parentHand);
      if (k) n.k = k;
    }
    const hand = cs && cs.cursor === 'pointer', shut = tag === 'details' && !e.open;
    let first = shut;
    n.c = kids(e).map(c => {
      if (typeof c === 'string') return c;
      if (first && c.localName === 'summary') { first = false; return node(c, gone, hand); }
      return node(c, gone || shut, hand);
    });
    if (e.shadowRoot) {
      watch(e.shadowRoot);
      n.s = kids(e.shadowRoot).map(c => typeof c === 'string' ? c : node(c, gone, hand));
      n.sheets = [...e.shadowRoot.adoptedStyleSheets || []].map(rules).filter(Boolean);
    }
    return n;
  };

  L.snap = async () => {
    blobs = [];
    const root = node(document.documentElement, false, false);
    await Promise.all(blobs.map(async ([n, e]) => { n.data = await inside(e.src).catch(() => '') || drawn(e); }));
    return JSON.stringify({url: location.href, base: document.baseURI, title: document.title, standard: document.compatMode === 'CSS1Compat', sheets: [...document.adoptedStyleSheets || []].map(rules).filter(Boolean), root});
  };

  const fire = (e, type, Kind, more) => e.dispatchEvent(new Kind(type, {bubbles: !/enter|leave/.test(type), cancelable: true, composed: true, view: window, button: 0, detail: 1, ...more}));
  L.press = (path, kind, value) => {
    const e = L.at(path);
    if (!e) return false;
    L.last = performance.now();
    if (kind === 'choose') {
      if (![...e.options].some(o => o.value === value)) return false;
      e.value = value;
      fire(e, 'input', Event); fire(e, 'change', Event);
      return true;
    }
    const a = e.closest('a[target],form[target]'), r = e.getBoundingClientRect(), at = {clientX: r.x + r.width / 2, clientY: r.y + r.height / 2};
    if (a) a.removeAttribute('target');
    if (e.form && e.form.target) e.form.removeAttribute('target');
    const mouse = {pointerType: 'mouse', pointerId: 1, isPrimary: true, ...at};
    fire(e, 'pointerover', PointerEvent, mouse); fire(e, 'pointerenter', PointerEvent, mouse); fire(e, 'mouseover', MouseEvent, at); fire(e, 'mouseenter', MouseEvent, at); fire(e, 'mousemove', MouseEvent, at);
    if (kind === 'hover') return true;
    fire(e, 'pointerdown', PointerEvent, {...mouse, buttons: 1}); fire(e, 'mousedown', MouseEvent, {...at, buttons: 1});
    fire(e, 'pointerup', PointerEvent, mouse); fire(e, 'mouseup', MouseEvent, at);
    if (e.click) e.click(); else fire(e, 'click', MouseEvent, at);
    return true;
  };

  // Until nothing on the page has changed for a moment.
  L.still = async (quiet, most) => {
    const end = performance.now() + most;
    while (performance.now() < end) { const left = quiet - (performance.now() - L.last); if (left <= 0) return true; await wait(Math.min(left + 5, 100)); }
    return false;
  };

  // Many pictures, and the next part of a long list, come only when somebody scrolls to them. Parts that scroll by themselves are done too.
  // from: where it was scrolled to already. The answer: how high the page was at the end, or 0 when nothing had to be scrolled.
  L.through = async (most, from = 0) => {
    const end = performance.now() + most, top = document.scrollingElement || document.documentElement;
    const all = [top, ...[...document.querySelectorAll('body *')].filter(e => (e.scrollHeight > e.clientHeight + 80 && e.clientHeight > 100 || e.scrollWidth > e.clientWidth + 80 && e.clientWidth > 100) && /auto|scroll/.test(getComputedStyle(e).overflow)).slice(0, 8)];
    let moved = false;
    for (const e of all) {
      const y = e.scrollTop, x = e.scrollLeft, high = () => e.scrollHeight - e.clientHeight, step = Math.max(200, e.clientHeight * 0.85);
      for (let at = e === top ? Math.max(0, from - 2 * e.clientHeight) : 0, tries = 0; performance.now() < end;) {
        if (at < high()) { at = Math.min(at + step, high()); e.scrollTop = at; moved = true; tries = 0; await wait(60); continue; }
        if (!moved || ++tries > 6) break;                      // at the end: is there more on its way?
        await wait(60);
      }
      for (let at = 0; e !== top && at < e.scrollWidth - e.clientWidth && performance.now() < end;) { at += Math.max(100, e.clientWidth * 0.85); e.scrollLeft = at; moved = true; await wait(60); }
      e.scrollTop = y; e.scrollLeft = x;
    }
    return moved ? top.scrollHeight : 0;
  };
  L.high = () => (document.scrollingElement || document.documentElement).scrollHeight;

  // What this page wrote into the tab's own storage must not follow us to the next one.
  L.clear = () => { try { sessionStorage.clear(); } catch (e) { /* it has none */ } };
}
