// The only script in this copy. It belongs to CEREBRO, not to the saved site, and never uses the internet.
// It switches between the ways a page was seen (tabs, parts that fold out, "load more", slides), and says so when something was not saved.
(function () {
  'use strict';
  var info = document.getElementById('cerebro-data'), data = {sets: [], names: []}, now = [], i;
  try { data = JSON.parse(info.textContent); } catch (e) { /* nothing to switch */ }
  var sets = data.sets;
  for (i = 0; i < sets.length; i++) now.push(0);

  // The insides of the site's own parts, in browsers that do not build them by themselves.
  function build(root) {
    var all = root.querySelectorAll('template[shadowrootmode]'), i, host;
    for (i = 0; i < all.length; i++) {
      host = all[i].parentNode;
      if (!host || !host.attachShadow) continue;
      try { (host.shadowRoot || host.attachShadow({mode: 'open'})).appendChild(all[i].content); } catch (e) { continue; }
      host.removeChild(all[i]);
      build(host.shadowRoot);
    }
  }

  // Everything that fits, inside those parts too.
  function find(selector, root, out) {
    out = out || []; root = root || document;
    var all = root.querySelectorAll('*'), i;
    for (i = 0; i < all.length; i++) { if (all[i].matches(selector)) out.push(all[i]); if (all[i].shadowRoot) find(selector, all[i].shadowRoot, out); }
    return out;
  }

  function dress(e, attributes) {
    var i, n, old = [];
    for (i = 0; i < e.attributes.length; i++) old.push(e.attributes[i].name);
    for (i = 0; i < old.length; i++) if (old[i] !== 'data-cb-r' && !(old[i] in attributes)) e.removeAttribute(old[i]);
    for (n in attributes) if (e.getAttribute(n) !== attributes[n]) try { e.setAttribute(n, attributes[n]); } catch (x) { /* a name that is not allowed */ }
    if (e.tagName === 'INPUT') { if (/^(checkbox|radio)$/.test(e.type)) e.checked = 'checked' in attributes; else if ('value' in attributes) e.value = attributes.value; }
    if (e.tagName === 'OPTION') e.selected = 'selected' in attributes;
  }

  function show(set, state) {
    var s = sets[set], i, e, v;
    if (!s || now[set] === state) return;
    now[set] = state;
    for (i = 0; i < s.roots.length; i++) {
      v = s.states[state] && s.states[state][i];
      if (!s.roots[i] || v === 0) continue;
      e = find('[data-cb-r~="' + set + '.' + i + '"]')[0];
      if (!e) continue;
      if (s.roots[i] === 'a') dress(e, v);
      else if (s.roots[i] === 's') { if (!e.shadowRoot) e.attachShadow({mode: 'open'}); e.shadowRoot.innerHTML = v; build(e.shadowRoot); }
      else { e.innerHTML = v; build(e); }
    }
  }

  // A page and the pages in its frames change together.
  function pass(m, but) { for (var i = 0; i < window.frames.length; i++) if (window.frames[i] !== but) try { window.frames[i].postMessage(m, '*'); } catch (e) { /* gone */ } }
  function change(set, state) {
    var m = {cerebro: 'show', set: set, state: state};
    show(set, state);
    if (window.parent !== window) { m.up = 1; window.parent.postMessage(m, '*'); }
    pass({cerebro: 'show', set: set, state: state});
  }
  window.addEventListener('message', function (e) {
    var m = e.data;
    if (!m || m.cerebro !== 'show' || typeof m.set !== 'number' || typeof m.state !== 'number') return;
    show(m.set, m.state);
    if (m.up && window.parent !== window) window.parent.postMessage(m, '*');
    pass({cerebro: 'show', set: m.set, state: m.state}, m.up ? e.source : null);
  });

  // ---- a small message, and the way back to the list of pages
  var box = null;
  function corner() {
    if (box) return box;
    var host = document.createElement('div'), root = host;
    host.setAttribute('data-cb-own', '');
    document.documentElement.appendChild(host);
    if (host.attachShadow) root = host.attachShadow({mode: 'open'});
    root.innerHTML = '<style>:host{all:initial}div,a{font:14px/1.45 system-ui,sans-serif;position:fixed;z-index:2147483647;box-sizing:border-box}a{right:12px;bottom:12px;background:#1d2b26;color:#fff;border-radius:99px;padding:7px 14px;text-decoration:none;opacity:.55}a:hover,a:focus{opacity:1;outline:2px solid #7fd1ae}' +
      'div{left:50%;bottom:20px;transform:translateX(-50%);max-width:min(36em,92vw);background:#1d2b26;color:#fff;border-radius:10px;padding:12px 16px;box-shadow:0 6px 24px rgba(0,0,0,.35);overflow-wrap:anywhere}div[hidden]{display:none}@media print{a,div{display:none}}</style><a>All pages</a><div role="status" hidden></div>';
    box = {link: root.querySelector('a'), say: root.querySelector('div'), timer: 0};
    if (window.parent !== window) box.link.style.display = 'none'; else box.link.href = data.home || '#';
    return box;
  }
  function say(words, address) {
    var b = corner();
    b.say.textContent = words + (address ? ' ' : '');
    if (address) { var c = document.createElement('span'); c.textContent = address; c.style.cssText = 'opacity:.8;user-select:all'; b.say.appendChild(c); }
    b.say.hidden = false;
    clearTimeout(b.timer);
    b.timer = setTimeout(function () { b.say.hidden = true; }, 7000);
  }

  // What a control does in the state the page is in; when that was never tried, what it did most often elsewhere.
  function leads(ways, state) {
    if (state in ways) return ways[state];
    var n, count = {}, best = null, k;
    for (n in ways) { k = JSON.stringify(ways[n]); count[k] = (count[k] || 0) + 1; if (typeof ways[n] !== 'object' && (best === null || count[k] > count[JSON.stringify(best)])) best = ways[n]; }
    return best;
  }
  function act(e, value) {
    var at = e.getAttribute('data-cb-n').split('.'), set = +at[0], does = sets[set] && sets[set].go[+at[1]], to;
    if (!does) return;
    if (does.pick && !(value in does.pick) && now[set] !== 0) to = 0;
    else to = leads(does.pick ? does.pick[value] || {} : does.to, now[set]);
    if (typeof to === 'number') change(set, to);
    else if (typeof to === 'string') location.href = to;
    else if (to) say('What comes after this was not saved.', to.lost);
  }

  function line(e) {
    if (e.composedPath) return e.composedPath();
    var out = [], n = e.target;
    for (; n; n = n.parentNode || n.host) out.push(n);
    return out;
  }
  document.addEventListener('click', function (e) {
    var all = line(e), i, n;
    for (i = 0; i < all.length; i++) {
      n = all[i];
      if (!n.getAttribute || n.tagName === 'SELECT') continue;
      if (n.getAttribute('data-cb-away') !== null) { e.preventDefault(); return say('This page is not in the copy:', n.getAttribute('data-cb-away')); }
      if (n.getAttribute('data-cb-n') !== null) {
        if (n.tagName !== 'INPUT' && n.tagName !== 'SUMMARY' || /^(submit|image)$/.test(n.type)) e.preventDefault();
        return act(n);
      }
      if (n.tagName === 'A' && n.getAttribute('href')) { if (n.getAttribute('href') === '#') e.preventDefault(); return; }
    }
  });
  document.addEventListener('mouseover', function (e) {
    var all = line(e), i, at, does;
    for (i = 0; i < all.length; i++) {
      at = all[i].getAttribute && all[i].getAttribute('data-cb-n');
      if (!at) continue;
      at = at.split('.'); does = sets[+at[0]] && sets[+at[0]].go[+at[1]];
      if (does && does.hover) act(all[i]);
      return;
    }
  });
  document.addEventListener('change', function (e) { var n = line(e)[0]; if (n.tagName === 'SELECT' && n.getAttribute('data-cb-n')) act(n, n.value); });
  document.addEventListener('submit', function (e) { e.preventDefault(); say('Forms and search boxes do not work in this copy.'); });

  build(document);
  (data.names || []).forEach(function (n) { try { if (!customElements.get(n)) customElements.define(n, class extends HTMLElement {}); } catch (e) { /* not a name for one */ } });
  if (window.parent === window) corner();
})();
