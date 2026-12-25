// Finds out what the buttons of a page do, by pressing them on the copy, so that a page without the site's scripts can still do it.
//
//   const got = await explore(stage, reload, {until, skip, told})
//        reload()       shows the page again from the beginning
//        until          the time (Date.now()) at which to stop trying
//        skip(control)  true: do not try this one     told(control, useful)   what came of it
//   got = {base: snapshot, sets: [set], more: [styles that came later], tried, unfinished}
//   set = {roots: [{path, kind}], states: [snapshot...], keys: [Map of controls...], go: Map of key -> {number of the state: what happens}}
//        A set is a group of places on the page that change together: the tabs of one tab bar, one accordion, one slide show. Its places
//        (roots) are each changed in their attributes ("a"), their children ("c") or the children in their shadow ("s"); its first state is the page as it
//        opened. Sets do not touch each other, so any mix of them gives a right page.
//        what happens: a number (the state it leads to), {address, answer} (another page), or {lost: address} (this was not saved).
//   The first set has no roots: buttons that only lead to other pages, or to nothing that was saved.
//
// A path is made of numbers of children; "s3" is a child in a shadow, "f" goes into the page of a frame. See look.js.
const MOST_STATES = 90, MOST_PRESSES = 160, LONGEST = 40;
// Pressing these on the copy does no harm, but shows nothing worth keeping either.
const POINTLESS = /^(log|sign)[ -]?(out|off|in|up)\b|^(delete|remove|unsubscribe|buy|add to (cart|basket)|like|follow|share|print|send|submit|save)\b/i;

const words = n => typeof n === 'string';
const sameAttributes = (a, b) => { const x = Object.keys(a); return x.length === Object.keys(b).length && x.every(k => a[k] === b[k]); };
const under = (path, root) => root === '' || path === root || path.startsWith(root + '/');

// Where b is not as a: "path|kind". What is not shown in either is not looked at. still: paths that change by themselves.
export function differences(a, b, still = new Set()) {
  const out = new Set();
  const lists = (x, y, path, kind) => {
    if (x.length !== y.length || x.some((c, i) => words(c) ? c !== y[i] : words(y[i]) || c.t !== y[i].t)) return void out.add(path + '|' + kind);
    x.forEach((c, i) => { if (!words(c)) go(c, y[i], (path ? path + '/' : '') + (kind === 's' ? 's' : '') + i); });
  };
  const above = path => { const last = path.split('/').pop(); return path.slice(0, path.length - last.length).replace(/\/$/, '') + (last[0] === 's' ? '|s' : '|c'); };
  const go = (x, y, path) => {
    if (still.has(path) || x.h && y.h) return;
    if (!sameAttributes(x.a, y.a) || x.m !== y.m) out.add(path + '|a');
    if (x.data !== y.data || !!x.f !== !!y.f) out.add(above(path));
    if (x.f && y.f) go(x.f.root, y.f.root, path + '/f');
    lists(x.c, y.c, path, 'c');
    if (x.s || y.s) { if (!x.s !== !y.s) out.add(above(path)); else lists(x.s, y.s, path, 's'); }
  };
  go(a, b, '');
  return out;
}

export function at(root, path) {
  let n = root;
  for (const p of path.split('/').filter(Boolean)) { n = n && (p === 'f' ? n.f && n.f.root : p[0] === 's' ? n.s && n.s[+p.slice(1)] : n.c[+p]); if (!n) return null; }
  return n;
}

// Only what can be seen, as one text.
const seen = n => words(n) ? n : n.h ? 0 : [n.t, n.a, n.m, n.c.map(seen), n.s && n.s.map(seen), n.f && seen(n.f.root), n.data];

function short(s) {                                            // a short name for a long text
  let a = 0xdeadbeef, b = 0x41c6ce57;
  for (let i = 0; i < s.length; i++) { const c = s.charCodeAt(i); a = Math.imul(a ^ c, 2654435761); b = Math.imul(b ^ c, 1597334677); }
  return s.length + '-' + (a >>> 0).toString(36) + (b >>> 0).toString(36);
}

const nameOf = (tree, roots) => roots.size ? short(JSON.stringify([...roots].sort().map(r => { const [p, k] = r.split('|'), n = at(tree, p); return [r, !n ? 0 : k === 'a' ? [n.a, n.m] : (k === 's' ? n.s || [] : n.c).map(seen)]; }))) : '';

// The controls that somebody can reach now: when a window lies in front of everything, only those in it.
export function controls(root) {
  let all = [], window = null;
  const go = (n, path) => {
    if (words(n) || n.h) return;
    if (n.m && n.m !== 3) window = path;
    if (n.k) for (const value of n.k.kind === 'choose' ? n.k.options : ['']) all.push({...n.k, path, value, key: path + (n.k.kind === 'choose' ? '=' + value : '')});
    if (n.f) go(n.f.root, path + '/f');
    n.c.forEach((c, i) => go(c, (path ? path + '/' : '') + i));
    if (n.s) n.s.forEach((c, i) => go(c, (path ? path + '/' : '') + 's' + i));
  };
  go(root, '');
  if (window !== null) all = all.filter(c => under(c.path, window));
  return new Map(all.map(c => [c.key, c]));
}

// Everything in the heads of the pages that gives styles, for those that a script adds later.
function styles(root, path = '', out = new Map()) {
  for (const n of at(root, '0')?.c || []) if (!words(n) && (n.t === 'style' || n.t === 'link')) { const list = out.get(path) || out.set(path, []).get(path); list.push(n); }
  const deeper = (n, p) => { if (words(n)) return; if (n.f) styles(n.f.root, p + '/f', out); n.c.forEach((c, i) => deeper(c, (p ? p + '/' : '') + i)); };
  if (root.c[1]) deeper(root.c[1], path ? path + '/1' : '1');
  return out;
}
const styleName = n => JSON.stringify([n.t, n.a.href, n.a.media, n.css]);

export async function explore(stage, reload, {until = Date.now() + 40000, skip = () => false, told = () => 0} = {}) {
  let snap = await stage.snap();
  const still = new Set(), first = controls(snap.root), more = new Map();
  const S0 = {n: 0, snap, name: '', roots: new Set(), controls: first, go: new Map()}, states = [S0], byName = new Map([['', S0]]), have = new Set([...styles(snap.root)].flatMap(([p, l]) => l.map(n => p + styleName(n))));
  const got = {base: snap, sets: [], more, tried: 0, unfinished: 0};
  if (![...first.values()].some(c => !skip(c))) { got.sets = sets(states); return got; }

  // What changes without anybody pressing anything is left out of everything that follows.
  const notice = other => { for (const r of differences(snap.root, other.root, still)) { const [p, k] = r.split('|'); if (k !== 'a' || p) still.add(p); } };
  await stage.freeze();
  await new Promise(r => setTimeout(r, 380));
  notice(await stage.snap());
  // A place inside a restless one is restless too, but the page as a whole never is.
  still.delete(''); still.delete('1');

  let here = S0;
  const over = () => stage.tab.closed || Date.now() > until || states.length > MOST_STATES || got.tried > MOST_PRESSES;
  const look = async () => {
    const now = await stage.snap(), roots = differences(snap.root, now.root, still), name = nameOf(now.root, roots);
    let s = byName.get(name);
    if (!s) {
      s = {n: states.length, snap: now, name, roots, controls: controls(now.root), go: new Map()};
      states.push(s); byName.set(name, s);
      for (const [p, l] of styles(now.root)) for (const n of l) if (!have.has(p + styleName(n))) { have.add(p + styleName(n)); more.set(p, [...(more.get(p) || []), n]); }
    }
    return s;
  };
  // From where the page is to another state of it, by what is known already; else from the beginning again.
  const way = (from, to) => {
    const came = new Map([[from, null]]);
    for (const s of came.keys()) { if (s === to) break; for (const [key, e] of s.go) if (e.to && !e.guess && !came.has(e.to)) came.set(e.to, [s, key]); }
    if (!came.has(to)) return null;
    const out = [];
    for (let s = to; came.get(s); s = came.get(s)[0]) out.unshift([came.get(s)[0], came.get(s)[1]]);
    return out;
  };
  const go = async to => {
    for (let i = 0; i < 2; i++) {
      if (here === to) return true;
      let steps = here && way(here, to);
      if (steps && steps.length > 6) steps = null;             // quicker from the beginning
      if (!steps) {
        if (!await reload()) return false;
        await stage.freeze();
        here = await look();
        if (here !== S0 && !i) { notice(here.snap); here = await look(); }
        if (here !== S0) { here = null; continue; }                      // it does not open the same way twice
        steps = way(S0, to);
        if (!steps) return false;
      }
      let ok = true;
      for (const [s, key] of steps) { const c = s.controls.get(key), r = await stage.press(c.path, c.kind, c.value); if (!r || r.moved) { ok = false; break; } }
      here = steps.length ? ok ? await look() : null : here;
    }
    return here === to;
  };
  const attempt = async (s, key) => {
    const c = s.controls.get(key), before = stage.tab.url;
    got.tried++;
    const r = await stage.press(c.path, c.kind, c.value);
    let e;
    if (!r) e = {none: 1};
    else {
      const now = await look();
      if (r.moved && !r.lost) e = {page: r.moved};
      else if (r.lost) e = {lost: r.lost};
      else if (c.kind !== 'hover' && stage.tab.url !== before && stage.isPage && stage.isPage(stage.tab.url)) { e = {page: {address: stage.tab.url, answer: null}}; here = null; s.go.set(key, e); told(c, true); return e; }
      else e = now === s ? {none: 1} : {to: now};
      here = e.to || now === s ? now : null;                 // something was not in the copy, or the page is half on its way: begin again
      if (!e.to && now !== s && !now.go.size && now === states[states.length - 1]) { states.pop(); byName.delete(now.name); }
    }
    s.go.set(key, e);
    told(c, !!(e.to || e.page));
    return e;
  };

  // First each control by itself, on the page as it opened, and what it leads to.
  const reach = s => [...s.roots].map(r => r.split('|')[0]);
  const order = [...first.values()].filter(c => !skip(c) && !POINTLESS.test(c.label)).sort((a, b) => (a.last || 0) - (b.last || 0));
  got.unfinished = order.length;
  const looks = new Map();                                     // twenty hearts in a row: when four do nothing, the others won't either
  for (const c of order) {
    if (over()) break;
    got.unfinished--;
    if ((looks.get(c.like) || 0) >= 4) continue;
    if (!await go(S0)) { if (here === null && !stage.tab.closed) continue; break; }
    const e = await attempt(S0, c.key);
    looks.set(c.like, e.to || e.page ? -1000 : (looks.get(c.like) || 0) + 1);
    if (!e.to || e.to === S0) continue;
    for (let line = [[e.to, 1]]; line.length && !over();) {
      const [s, deep] = line.pop();
      if (deep > LONGEST) continue;
      for (const [key, d] of s.controls) {
        if (over()) break;
        const again = d.path === c.path && d.kind === c.kind, fresh = !first.has(key), touched = reach(s).some(p => under(d.path, p));
        if (s.go.has(key) || !again && !fresh && !touched || skip(d) || POINTLESS.test(d.label)) continue;
        if (settled(key)) { s.go.set(key, {to: settled(key), guess: 1}); continue; }
        if (!await go(s)) break;
        const known = states.length, f = await attempt(s, key);
        if (f.to && states.length > known) line.push([f.to, deep + 1]);
      }
    }
  }

  // A control that led to the same place from two others leads there from everywhere (the head of a tab, for instance).
  function settled(key) {
    let to = null, from = 0;
    for (const s of states) {
      const e = s.go.get(key), leads = e && !e.guess && (e.to || e.none && s);
      if (!e || e.guess) continue;
      if (!leads || to && leads !== to) return null;
      to = leads; if (e.to) from++;
    }
    return from >= 2 ? to : null;
  }

  // Then what is left between the places that belong together.
  for (let again = true; again && !over();) {
    again = false;
    for (const set of sets(states)) {
      if (!set.roots.length) continue;
      const keys = [...set.go.keys()].filter(k => Object.values(set.go.get(k)).some(x => typeof x === 'number'));
      for (const s of set.from) for (const key of keys) {
        if (over()) break;
        if (!s.controls.has(key) || s.go.has(key)) continue;
        const to = settled(key);
        if (to && to !== s) { s.go.set(key, {to, guess: 1}); continue; }
        if (!await go(s)) continue;
        await attempt(s, key);
        again = true;
      }
    }
  }
  got.sets = sets(states);
  return got;
}

// Sort the states into sets whose places have nothing to do with each other.
function sets(states) {
  const [S0, ...rest] = states, groups = [], covers = (a, b) => { const [p, k] = a.split('|'), [q] = b.split('|'); if (a === b) return true; if (k === 'a' || p === q && k !== 'a' || !under(q, p)) return false; const next = q.slice(p ? p.length + 1 : 0); return (next[0] === 's') === (k === 's'); };
  const together = (a, b) => { for (const x of a) for (const y of b) if (x.split('|')[0] === y.split('|')[0] || covers(x, y) || covers(y, x)) return true; return false; };
  for (const s of rest) {
    const mine = groups.filter(g => together(g.roots, s.roots)), g = {roots: new Set(s.roots), from: [s]};
    for (const m of mine) { groups.splice(groups.indexOf(m), 1); m.roots.forEach(r => g.roots.add(r)); g.from.unshift(...m.from); }
    groups.push(g);
  }
  // Two groups may have grown together through a third.
  for (let i = 0; i < groups.length; i++) for (let j = i + 1; j < groups.length; j++) if (together(groups[i].roots, groups[j].roots)) {
    groups[j].roots.forEach(r => groups[i].roots.add(r)); groups[i].from.push(...groups[j].from); groups.splice(j, 1); j = i;
  }
  const out = [{roots: [], from: [S0]}, ...groups.map(g => ({roots: [...g.roots].filter(r => ![...g.roots].some(x => x !== r && covers(x, r))).sort().map(r => { const [path, kind] = r.split('|'); return {path, kind}; }), from: [S0, ...g.from.sort((a, b) => a.n - b.n)]}))];
  const setOf = new Map();
  out.forEach((g, i) => g.from.forEach(s => { if (s !== S0) setOf.set(s, i); }));
  for (const g of out) { g.go = new Map(); g.states = g.from.map(s => s.snap); g.keys = g.from.map(s => s.controls); }
  for (const s of states) for (const [key, e] of s.go) {
    if (e.none) continue;
    const g = out[s !== S0 ? setOf.get(s) : e.to && e.to !== S0 ? setOf.get(e.to) : 0], i = g.from.indexOf(s), is = e.to ? g.from.indexOf(e.to) : e.page || {lost: e.lost};
    if (is === -1) continue;
    if (!g.go.has(key)) g.go.set(key, {});
    g.go.get(key)[i] = is;
  }
  // What led from the opened page to something not saved belongs to its set, when it has one.
  const [none, ...real] = out;
  for (const [key, x] of none.go) { const g = real.find(g => g.go.has(key)); if (g && !(0 in g.go.get(key))) { g.go.get(key)[0] = x[0]; none.go.delete(key); } }
  return out;
}
