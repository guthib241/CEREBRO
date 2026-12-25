// The simple copy: a folder of plain HTML files that open by double-click, in any browser, on any computer, without the internet.
//
//   const got = await simpleCopy(copy, zip, {folder, windowId, told, stopper, stages})
//        copy      a Copy from core/store.js, finished          zip      see zip.js; it is not closed here
//        folder    name of the folder inside the ZIP            windowId   the window for the tabs in which the pages are shown
//        told({step, done, total})                              stopper  {stopped: true} ends the work
//        stages    a Set: the tabs at work, which must be told what the browser says (stage.hear)
//     -> {pages, files, left: number of things that are missing from these pages (links that lead elsewhere are not counted)}
//
// Every page is shown once more, from the copy alone, so what its scripts load is there. It is then written down as it looks, without the
// scripts. What its buttons do (tabs, parts that fold out, "load more", slides) is tried out and written down too: _copy/copy.js switches
// between the results. In the folder:
//   index.html                 all pages, with a search box       not in this copy.html      what was not saved, and why
//   pages/                     one file for each page             pages/parts/               what the pages show in frames
//   files/pictures, styles, fonts, films and sound, documents     _copy/                     our own small script and styles
import {canonicalKey, pageName} from '../core/key.js';
import {one, pause, web} from '../core/tab.js';
import {toBase64} from '../core/bytes.js';
import {sha256Fast, utf8} from '../core/bytes.js';
import {explore, at as nodeAt} from './states.js';
import {attributesOf, Files, html, inner, Names, plainName, shown, way, write} from './write.js';
import {Stage} from './stage.js';

const MOST_DATA = 12e6;                            // of what the buttons of one page do, in one file
const MOST_ANSWERS = 300;                          // pages that only come after pressing something
const SIGN_IN = /(^|[/_.-])(log|sign)[_-]?(in|on)([/_.?-]|$)|\/auth(enticate)?([/?]|$)|\/sso([/?]|$)/i;
// Headings on the "not in this copy" page under which nothing is that the saved pages themselves would show.
const MILD = /^(The page for signing in|Pages the site itself|Linked, but|Links to other|Held back|Buttons that send)/;
const stopped = () => Object.assign(new Error('Stopped.'), {stopped: true});
const words = n => typeof n === 'string';

export async function simpleCopy(copy, zip, {folder, windowId, told = () => 0, stopper = {}, stages = new Set(), most = {}}) {
  const work = new Work(copy, zip, folder, told, stopper);
  await work.plan();
  const n = Math.max(1, Math.min(3, Math.ceil(work.pages.size / 5))), all = [];
  try {
    for (let i = 0; i < n; i++) {
      const s = new Stage(copy);
      s.methods = work.methods;
      stages.add(s); all.push(s);
      await s.start(windowId, i ? 0 : (await chrome.tabs.query({windowId}))[0]?.id, !i);
    }
    work.each = most.each ?? Math.max(5000, Math.min(45000, 45 * 60000 / work.pages.size));
    await Promise.all(all.map(s => work.run(s)));
    if (stopper.stopped) throw stopped();
    return await work.ending();
  } finally {
    for (const some of [all.slice(1), all.slice(0, 1)]) await Promise.all(some.map(s => s.end().catch(() => 0).finally(() => stages.delete(s))));
  }
}

class Work {
  constructor(copy, zip, folder, told, stopper) {
    this.copy = copy; this.folder = folder; this.told = told; this.stopper = stopper; this.names = new Names();
    this.zip = {add: (name, data, how) => { if (stopper.stopped) return Promise.reject(stopped()); return zip.add(folder + '/' + name, data, how); }};
    this.files = new Files(copy, this.zip, this.names);
    this.pages = new Map(); this.answers = new Map(); this.links = new Map(); this.linked = new Map(); this.shapes = new Map(); this.useless = new Map(); this.parts = new Map();
    this.queue = []; this.done = 0; this.notes = []; this.dead = new Map(); this.asked = new Map(); this.methods = new Map();
    for (const f of ['index.html', 'not in this copy.html', 'read me first.txt']) this.names.used.add(f);
  }

  // Every page gets its file name first, so that they can point at each other.
  async plan() {
    const r = this.copy.record, all = (await this.copy.pages()).filter(p => web(p.address)).sort((a, b) => a.first_seen - b.first_seen), start = pageName(r.start || '');
    all.sort((a, b) => (b.address === start) - (a.address === start));
    const titles = new Map();
    for (const p of all) if (!p.title && !new URL(p.address).hash) p.title = await this.titleOf(p.address);
    for (const p of all) titles.set(p.title, (titles.get(p.title) || 0) + 1);
    for (const p of all) {
      const u = new URL(p.address), {x} = await this.files.find(p.address, {document: true}), type = x ? one(x.headers, 'content-type') : '';
      if (x && x.status === 200 && type && !/html|xml/i.test(type)) {                         // a picture or a text that was opened by itself
        this.links.set(p.address, this.files.get(p.address, p.address).then(path => path ? {path} : {away: p.address}));
        continue;
      }
      let name = p.title;
      if (!name || titles.get(p.title) > 1) {
        let last = decodeURI_((u.hash.length > 2 ? u.hash.slice(1) : u.pathname).split('/').filter(Boolean).pop() || (name ? 'start' : u.hostname));
        if (u.search && (titles.get(p.title) > 1 || !name)) last += ' ' + decodeURI_(u.search.slice(1)).replace(/[=&]/g, ' ');
        name = name ? `${name.slice(0, 40)} - ${last}` : last;
      }
      const page = {address: p.address, title: p.title || name, file: this.names.take('pages/', plainName(name) || 'page', 'html'), status: x ? x.status : 0};
      this.pages.set(p.address, page); this.queue.push(page);
    }
    if (!this.pages.size) throw new Error('There is no saved page in this copy yet.');
    this.playlists = new Map();                    // by page: what says how the pieces of a film belong together
    for await (const x of this.copy.each()) if (x.status === 200 && x.body && x.size < 5e6 && (/mpegurl/i.test(one(x.headers, 'content-type')) || /\.m3u8([?#]|$)/i.test(x.address)))
      this.playlists.set(x.page, [...(this.playlists.get(x.page) || []), x]);
  }

  // Some pages were gone again before they had said their name.
  async titleOf(address) {
    const {x} = await this.files.find(address, {document: true});
    if (!x || !x.body || x.status !== 200 || !/html/i.test(one(x.headers, 'content-type'))) return '';
    return textOf((/<title[^>]*>([^<]*)/i.exec(new TextDecoder().decode(await this.copy.readBody(x.body, 0, 50000))) || [])[1] || '');
  }

  async run(stage) {
    while (!this.stopper.stopped) {
      const page = this.queue.shift();
      if (!page) { if (!this.busy) return; await pause(50); continue; }
      this.busy = (this.busy || 0) + 1;
      try {
        this.tell(page);
        await this.page(stage, page);
      } catch (e) {
        if (e.stopped || this.stopper.stopped) throw stopped();
        if (stage.tab.closed) throw new Error('The window in which the pages are prepared was closed, so the download was not made.');
        console.warn('CEREBRO:', page.address, e);
        await this.instead(page, 'This page could not be written down.', e.message);
      } finally { this.busy--; this.done++; }
    }
  }

  tell(page) { this.told({step: page ? page.title || page.address : '', done: this.done, total: this.done + this.queue.length + (this.busy || 0)}); }

  lost(address, reason, page = '', more = '') { this.notes.push({address, reason, page, more}); }

  // A page that is not there is still linked to: say so in its place.
  async instead(page, why, detail = '') {
    if (page.written) return;
    page.written = true; page.empty = true;
    this.lost(page.address, why, '', detail);
    await this.zip.add(page.file, plain(page.title, `<h1>${html(page.title)}</h1><p>${html(why)}</p><p><a href="../index.html">All pages of this copy</a></p>`));
  }

  async page(stage, page) {
    const show = async scroll => { const r = await stage.show(page); if (r.ok && scroll) await stage.through(); return r; };
    const troubles = () => stage.trail.filter(t => ['missing', 'held', 'failed'].includes(t.where) && ['data', 'page'].includes(t.what)).length;
    const got = await show(false);
    if (!got.ok) return this.instead(page, 'This page did not open from the copy.');
    const first = await stage.snap(), before = troubles();
    if (SIGN_IN.test(new URL(page.address).pathname) && passwordBox(first.root)) return this.instead(page, 'The page for signing in is left out. You do not need it here.');
    await stage.through();
    let scroll = true;
    if (troubles() > before) { scroll = false; await show(false); }                         // further down it asks for things that were not saved
    const trail = stage.trail.slice();
    const here = pageName(page.address), tried = c => this.useless.get(c.like + c.label);
    stage.isPage = url => { const p = pageName(url); return p !== here && p !== pageName(got.url) && this.pages.has(p); };
    const base = await stage.snap();
    await Promise.all([...hrefs(base)].map(x => this.link(x)));
    const found = await explore(stage, async () => (await show(scroll)).ok, {
      until: Date.now() + this.each,
      skip: c => { if (tried(c) >= 3) return true; const to = c.href && this.linked.get(c.href); return !!to && (to.path || to.page && to.page !== page); },
      told: (c, useful) => { const n = c.like + c.label; this.useless.set(n, useful ? -1e9 : (this.useless.get(n) || 0) + 1); },
    });
    if (this.stopper.stopped) throw stopped();
    if (found.unfinished > 0) this.lost(page.address, 'This page has so many buttons that not all of them were tried. Some of them do nothing in this copy.');
    for (const t of trail) if (t.where === 'missing' && t.what !== 'quiet') this.lost(t.address, {page: 'Part of a page that was not saved.', picture: 'A picture that was not saved.', data: 'Something the page loads by itself. It was not saved.', connection: 'A live connection. It was not saved.'}[t.what] || 'A file that was not saved.', page.address);
    page.title = found.base.title || page.title; page.words = wordsOf(found);
    await this.put(page, found);
  }

  // ---------------------------------------------------------------- links
  // Where a link leads to in this copy: {page}, {path} of a file, or {away}.
  link(address) {
    if (!this.links.has(address)) this.links.set(address, this.findLink(address).catch(() => ({away: address})));
    const p = this.links.get(address);
    return p.then(to => { this.linked.set(address, to); return to; });
  }

  async findLink(address) {
    if (!web(address)) return {away: address};
    const name = pageName(address);
    if (this.pages.has(name)) return {page: this.pages.get(name)};
    if (this.links.has(name) && name !== address) return this.links.get(name);
    let end = address, x = null;
    for (const document of [true, null]) if (!x) ({address: end, x} = await this.files.find(address, {document}));
    if (this.pages.has(pageName(end))) return {page: this.pages.get(pageName(end))};
    if (x && x.status === 200) { const path = await this.files.get(end); if (path) return {path}; }
    this.files.missing.delete(end.split('#')[0]);
    // The same page under a slightly different address
    if (x && x.type === 'document') for (const p of this.pages.values()) if (canonicalKey('GET', p.address) === canonicalKey('GET', end)) return {page: p};
    return {away: address};
  }

  // What a button led to, when it was another page.
  async target({address, answer}) {
    if (!answer) return this.link(address);
    const name = pageName(address) + ' ' + answer.sha;
    if (!this.answers.has(name)) {
      if (this.answers.size >= MOST_ANSWERS) return {away: address};
      const from = this.pages.get(pageName(address)), title = textOf((/<title[^>]*>([^<]*)/i.exec(new TextDecoder().decode(answer.bytes.subarray(0, 20000))) || [])[1] || '') || (from ? from.title : 'Page');
      const page = {address: pageName(address), title, file: this.names.take('pages/', plainName(title) || 'page', 'html'), answer: {...answer, bytes: undefined, b64: toBase64(answer.bytes)}, after: true};
      this.answers.set(name, page); this.queue.push(page);
    }
    return {page: this.answers.get(name)};
  }

  // ---------------------------------------------------------------- writing a page
  async put(page, found) {
    const {base, sets, more} = found;
    // The places and buttons that need a mark: by set, path -> number.
    const plans = sets.map(set => {
      const buttons = new Map(), go = [];
      for (const [key, ways] of set.go) {
        const c = set.keys.map(k => k.get(key)).find(Boolean), pick = c.kind === 'choose';
        if (!buttons.has(c.path)) { buttons.set(c.path, go.length); go.push(pick ? {pick: {}} : c.kind === 'hover' ? {hover: 1, to: {}} : {to: {}}); }
        const g = go[buttons.get(c.path)];
        if (pick) g.pick[c.value] = ways; else Object.assign(g.to, ways);
      }
      return {set, buttons, go};
    });
    for (const {go} of plans) for (const g of go) for (const ways of g.pick ? Object.values(g.pick) : [g.to]) for (const i in ways) {
      const to = ways[i];
      if (typeof to === 'number') continue;
      const end = to.lost !== undefined ? {away: to.lost} : await this.target(to);
      ways[i] = end.page || end.path ? {file: end.page ? end.page.file : end.path} : {lost: shown(end.away)};
      if (end.away && !this.asked.has(end.away)) this.asked.set(end.away, page.address);
    }

    if (count(base.root, n => n.film) === 1 && this.playlists.has(pageName(page.address))) page.film = await this.files.film(this.playlists.get(pageName(page.address)), page.address, page.title);
    const need = {urls: new Map(), inline: new Map(), css: new Map(), made: new Map(), shapes: new Map(), links: new Set()}, out = {text: ''};
    for (const pass of ['collect', 'write']) {
      out.parts = 0;
      out.text = write(base, this.context(page, page.file, base, '', plans, null, need, pass, more), '');
      if (pass === 'collect') await this.supply(page, need);
    }
    await Promise.all(this.waiting?.splice(0) || []);
    page.written = true;
    await this.zip.add(page.file, out.text);
  }

  // Get everything that the first pass asked for.
  async supply(page, need) {
    await Promise.all([...need.links].map(x => this.link(x)));
    const all = [...need.urls.keys()];
    for (let i = 0; i < all.length; i += 20) await Promise.all(all.slice(i, i + 20).map(async x => need.urls.set(x, await this.files.get(x, page.address))));
    for (const [key, {text, base, here}] of need.css) need.css.set(key, {done: await this.files.css(text, base, here, page.address)});
    for (const x of need.inline.keys()) need.inline.set(x, await this.files.asData(x, page.address) || (this.files.missing.set(x, page.address), ''));
    for (const x of need.made.keys()) need.made.set(x, await this.files.put(x));
    for (const x of need.shapes.keys()) need.shapes.set(x, await this.shape(x));
  }

  // A drawing in another file can not be used from a page that was opened from a folder, so it is put into the page.
  async shape(address) {
    if (this.shapes.has(address)) return this.shapes.get(address);
    const {x} = await this.files.find(address);
    let got = null;
    if (x && x.body && x.status === 200) {
      const s = new TextDecoder().decode(await this.copy.readBody(x.body)), m = /<svg\b[^>]*>([\s\S]*)<\/svg\s*>/i.exec(s.replace(/<script\b[\s\S]*?<\/script\s*>/gi, '').replace(/\son\w+\s*=\s*("[^"]*"|'[^']*')/gi, '')), own = `cb${this.shapes.size}-`;
      if (m) got = {own, inside: m[1].replace(/\bid=(["'])/g, `id=$1${own}`).replace(/url\((["']?)#/g, `url($1#${own}`).replace(/((?:xlink:)?href=["'])#/g, `$1#${own}`).replace(/((?:xlink:)?href)=(["'])https?:[^"']*\2/gi, '$1=$2$2')};
    }
    this.shapes.set(address, got);
    return got;
  }

  // What write.js needs to know. view: null for the page as it opens, or [number of the set, number of the state].
  context(page, here, snap, path, plans, view, need, pass, more) {
    const work = this, last = pass === 'write', near = to => to[0] === '#' ? to : way(here, to), used = new Set();
    const ctx = {
      base: snap.base, to: near, styles: view ? [] : more.get(path) || [],
      url(address) { if (!last) { need.urls.has(address) || need.urls.set(address, null); return ''; } const p = need.urls.get(address); return p ? near(p) + (address.includes('#') ? address.slice(address.indexOf('#')) : '') : ''; },
      css(text) {
        if (!/url\(|@import/i.test(text)) return text;
        const key = here.split('/').length + ' ' + snap.base + ' ' + text;
        if (!last) { need.css.has(key) || need.css.set(key, {text, base: snap.base, here}); return ''; }
        return need.css.get(key).done;
      },
      made(data) { if (!last) { need.made.set(data, null); return ''; } const p = need.made.get(data); return p ? near(p) : ''; },
      inline(address) { if (!last) { need.inline.has(address) || need.inline.set(address, ''); return ''; } return need.inline.get(address) || ''; },
      film() {
        if (!last) return '';
        const f = page.film;
        if (!f) work.lost(page.address, 'A film that only the site\u2019s own player can show. \u201cOpen my copy\u201d in CEREBRO can play it.');
        else if (f.silent) work.lost(page.address, 'A film that is here without its sound. \u201cOpen my copy\u201d in CEREBRO can play both.');
        else if (f.cut) work.lost(page.address, 'A film of which only the beginning was saved.');
        return f ? near(f.path) : '';
      },
      shape(address) { const [file, id] = address.split('#'); if (!last) { need.shapes.set(file, null); return '#'; } const s = need.shapes.get(file); if (!s) return ''; used.add(file); return `#${s.own}${id || ''}`; },
      shapes: () => [...(last ? need.shapes : new Map()).values()].filter(Boolean).map(s => `<svg aria-hidden="true" style="position:absolute;width:0;height:0;overflow:hidden">${s.inside}</svg>`).join(''),
      link(address) {
        if (!last) { need.links.add(address); return null; }
        const to = work.linked.get(address) || {away: address}, hash = address.includes('#') && !/#[/!]/.test(address) ? address.slice(address.indexOf('#')) : '';
        if (to.page) return {saved: true, file: near(to.page.file) + hash};
        if (to.path) return {file: near(to.path) + hash};
        const name = address.replace(/#(?![/!]).*$/, '');
        if (!work.dead.has(name)) work.dead.set(name, page.address);
        return {away: address};
      },
      part(inside, at) {
        const c = work.context(page, 'pages/parts/x.html', inside, at, plans, view, need, pass, more), text = write(inside, c, at);
        if (!last) return '';
        const name = text;
        if (!work.parts.has(name)) {
          const file = work.names.take('pages/parts/', plainName(page.title, 40) + ' - part', 'html');
          work.parts.set(name, file);
          (work.waiting ??= []).push(work.zip.add(file, text));
        }
        return near(work.parts.get(name));
      },
      marks(at) {
        const out = {};
        if (!view) { const r = plans.flatMap(({set}, g) => set.roots.flatMap((x, i) => x.path === at ? [`${g}.${i}`] : [])); if (r.length) out['data-cb-r'] = r.join(' '); }
        for (const [g, {set, buttons}] of plans.entries()) if (buttons.has(at) && (!view || view[0] === g)) {
          const state = view ? view[1] : 0;
          // A place that is written anew for each state has the buttons of that state; everywhere else they are the same ones all the time.
          const anew = view || set.roots.some(r => r.kind !== 'a' && at !== r.path && (r.path === '' || at.startsWith(r.path + '/')));
          if (anew && ![...set.go.keys()].some(k => (k === at || k.startsWith(at + '=')) && set.keys[state].has(k))) continue;
          if (view || !out['data-cb-n'] || set.roots.length) out['data-cb-n'] = `${g}.${buttons.get(at)}`;
        }
        return out;
      },
      data: () => ({page: shown(page.address), title: page.title, home: near('index.html'), names: [...own(snap.root)], sets: view ? [] : plans.map((p, g) => work.states(p, g, {page, here, path, plans, need, pass, more, near}))}),
    };
    return ctx;
  }

  // What each state of a set looks like, as far as it is in this file.
  states({set, go}, g, {page, here, path, plans, need, pass, more, near}) {
    const mine = r => { const i = r.path.lastIndexOf('/f/'), j = r.path.endsWith('/f') ? r.path.length - 2 : -1, end = Math.max(i, j); return (end < 0 ? '' : r.path.slice(0, end + 2)) === path; };
    let size = 0, enough = set.states.length;
    const states = set.roots.some(mine) ? set.states.map((snap, i) => {
      if (size > MOST_DATA) { enough = Math.min(enough, i); return 0; }
      const doc = path ? nodeAt(snap.root, path.slice(0, -2))?.f || snap : snap, ctx = this.context(page, here, doc, path, plans, [g, i], need, pass, more);
      const now = set.roots.map(r => {
        const n = mine(r) && nodeAt(snap.root, r.path);
        if (!n) return 0;
        if (r.kind === 'a') return attributesOf(n, ctx, r.path) || {};
        const text = r.kind === 's' ? (n.sheets || []).map(s => `<style>${ctx.css(s)}</style>`).join('') + inner(n.s || [], ctx, r.path, true) : inner(n.c, ctx, r.path);
        size += text.length;
        return text;
      });
      return now;
    }) : set.states.map(() => 0);
    const turn = ways => Object.fromEntries(Object.entries(ways).map(([i, to]) => [i, typeof to === 'number' ? to < enough ? to : {lost: ''} : to.file ? near(to.file) : to]));
    return {roots: set.roots.map(r => mine(r) ? r.kind : 0), states, go: go.map(x => x.pick ? {pick: Object.fromEntries(Object.entries(x.pick).map(([v, w]) => [v, turn(w)]))} : {...x, to: turn(x.to)})};
  }

  // ---------------------------------------------------------------- the start page, and what is not there
  async ending() {
    this.tell();
    this.told({step: 'Writing the list of pages', done: this.done, total: this.done});
    const get = async f => (await fetch(chrome.runtime.getURL('export/inside/' + f))).text(), {folder} = this, r = this.copy.record, when = new Date(r.environment?.capture_time || r.created);
    const day = when.toLocaleDateString('en-GB', {day: 'numeric', month: 'long', year: 'numeric'});
    const pages = [...this.pages.values()].filter(p => p.written && !p.empty), start = pages[0], from = short(start ? start.address : r.start || ''), after = [...this.answers.values()].filter(p => p.written && !p.empty);
    const rows = await this.notSaved(pages), left = rows.reduce((n, g) => n + (MILD.test(g.title) ? 0 : g.list.length), 0);
    let room = 25e6;
    const text = p => { const s = (p.words || '').slice(0, Math.min(20000, room)); room -= s.length; return s; };
    await this.zip.add('_copy/copy.js', await get('copy.js'));
    await this.zip.add('_copy/copy.css', await get('copy.css'));
    await this.zip.add('_copy/list.js', 'window.cerebroPages = ' + JSON.stringify([...pages, ...after].map(p => [p.title, shown(p.address), way('index.html', p.file), text(p)])).replace(/</g, '\\u003c').replace(/\u2028|\u2029/g, ' ') + ';\n');
    const line = p => `<li><a href="${html(way('index.html', p.file))}">${html(p.title || p.address)}</a><small>${html(short(p.address))}</small></li>`;
    await this.zip.add('index.html', (await get('index.html')).replace(/\{\{(\w+)\}\}/g, (all, k) => ({
      name: html(r.name || folder), day: html(day), count: pages.length === 1 ? 'One page' : pages.length + ' pages', first: start ? html(way('index.html', start.file)) : '#', firstname: start ? html(start.title) : '',
      list: pages.map(line).join('\n'), after: after.length ? `<h2>Seen after pressing something</h2><ul class="list">${after.map(line).join('\n')}</ul>` : '',
      left: left ? `${left === 1 ? 'One thing is' : left + ' things are'} missing.` : 'Nothing that these pages show is known to be missing.', address: html(from)})[k] ?? all));
    await this.zip.add('not in this copy.html', plain('What is not in this copy', `<p><a href="index.html">All pages of this copy</a></p><h1>What is not in this copy</h1>
<p>Saved from ${html(from)} on ${html(day)}.</p>${rows.map(g => `<h2>${html(g.title)}</h2><p>${html(g.what)}</p><ul>${g.list.slice(0, 1000).map(x => `<li><code>${html(shown(x.address))}</code>${x.more ? `<br>${html(x.more)}` : ''}</li>`).join('')}</ul>${g.list.length > 1000 ? `<p>And ${g.list.length - 1000} more.</p>` : ''}`).join('\n') || '<p>Nothing is known to be missing.</p>'}
<h2>How this copy differs from the site</h2><ul><li>The site\u2019s own programs do not run here. Tabs, parts that fold out, \u201cload more\u201d and slides work when CEREBRO could try them out. Search boxes, forms and games do not.</li>
<li>Links to pages that were not saved have a dotted line under them. Pressing one shows its address and does not open the internet.</li><li>To use the site as it was, with everything working, open the copy with \u201cOpen my copy\u201d in CEREBRO.</li></ul>`));
    await this.zip.add('Read me first.txt', `${r.name || folder}\r\nSaved from ${from} on ${day} with CEREBRO.\r\n\r\n1. Unpack this ZIP file first. On Windows: right-click it, then "Extract All". On a Mac: double-click it.\r\n2. Open the unpacked folder and double-click "index.html".\r\n\r\nNo internet is needed. Keep the whole folder together: the pages need the other files in it.\r\n\r\nPages may show your own name or email address, as they did when you saved them. Think of that before you give this copy to somebody.\r\n`);
    return {pages: pages.length, files: this.files.count, left};
  }

  // [{title, what, list: [{address, more}]}]
  async notSaved(pages) {
    const said = await this.copy.notSaved(), groups = new Map(), names = new Map(pages.map(p => [p.address, p.title])), once = new Set();
    const put = (title, what, address, more = '') => { const k = title + ' ' + address; if (once.has(k)) return; once.add(k); if (!groups.has(title)) groups.set(title, {title, what, list: []}); groups.get(title).list.push({address, more}); };
    const on = p => p ? 'On: ' + (names.get(p) || p) : '';
    for (const x of this.notes) put(x.reason.replace(/\.$/, ''), {'The page for signing in is left out. You do not need it here.': ''}[x.reason] ?? '', x.address, on(x.page) || x.more);
    for (const x of said.filter(x => !x.held)) put('Could not be saved', 'CEREBRO tried, and it did not work.', x.address, x.reason + (x.page ? ' ' + on(x.page) : ''));
    for (const [address, page] of this.files.missing) put('Pictures and files that are not here', 'A page uses these, but they were not saved.', address, on(page));
    for (const p of pages) if (p.status >= 400) put('Pages the site itself did not have', 'The site answered with an error. What it showed is in the copy.', p.address, 'Its answer was ' + p.status + '.');
    const held = new Set(said.filter(x => x.held).map(x => x.address)), site = a => new URL(a).hostname.split('.').slice(-2).join('.'), here = new Set(pages.map(p => site(p.address)));
    for (const [address, page] of this.asked) if (web(address) && !held.has(address)) {
      if (/^(GET|HEAD)$/.test(this.methods.get(address) || 'GET')) put('Behind buttons', 'Pressing a button on a page asks the site for these. They were not saved.', address, on(page));
      else put('Buttons that send something', 'Pressing these buttons sends something to the site, which might change something there. What comes back is not in this copy, so they do nothing here.', address, on(page));
    }
    for (const [address, page] of this.dead) if (web(address) && !this.asked.has(address)) {
      if (here.has(site(address))) put('Linked, but not saved', 'Pages of this copy link to these. They were not saved.', address, on(page));
      else put('Links to other sites', 'These belong to other sites, so they were not saved.', address, on(page));
    }
    for (const x of said.filter(x => x.held)) put('Held back, to be safe', 'These might have changed something on the site, so CEREBRO did not send them. Usually nothing is missing because of it.', x.address, x.reason);
    return [...groups.values()];
  }
}

const textOf = s => s.replace(/&(?:#(\d+)|#x([0-9a-f]+)|(amp|lt|gt|quot|apos|nbsp));/gi, (all, d, h, n) => n ? {amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' '}[n.toLowerCase()] : String.fromCodePoint(Math.min(0x10ffff, d ? +d : parseInt(h, 16)))).replace(/\s+/g, ' ').trim();
const decodeURI_ = s => { try { return decodeURIComponent(s); } catch (e) { return s; } };
const short = address => { address = shown(address); try { const u = new URL(address); return u.host + decodeURI_(u.pathname === '/' ? '' : u.pathname) + decodeURI_(u.search) + decodeURI_(u.hash); } catch (e) { return address; } };

const plain = (title, inside) => `<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>${html(title)}</title>
<style>:root{color-scheme:light dark}body{font:17px/1.55 system-ui,sans-serif;max-width:44em;margin:2.5em auto;padding:0 1.2em}h1{line-height:1.2}h2{margin-top:1.8em}code{overflow-wrap:anywhere;font-size:.88em}li{margin:.45em 0}</style></head><body>${inside}</body></html>
`;

// All links of a page and its frames.
function hrefs(snap) {
  const out = new Set(), go = (n, base) => {
    if (words(n)) return;
    const raw = (n.t === 'a' || n.t === 'area') && n.a.href;
    if (raw && !/^\s*(javascript|mailto|tel):/i.test(raw)) try { out.add(new URL(raw, base).href); } catch (e) { /* no address */ }
    if (n.f) go(n.f.root, n.f.base);
    n.c.forEach(c => go(c, base)); if (n.s) n.s.forEach(c => go(c, base));
  };
  go(snap.root, snap.base);
  return out;
}

const passwordBox = n => !words(n) && !n.h && (n.t === 'input' && n.a.type === 'password' || n.c.some(passwordBox) || !!n.s && n.s.some(passwordBox));

// All words of a page, also those behind its buttons, for the search.
const INLINE = /^(a|b|i|em|strong|span|u|s|small|mark|sub|sup|code|abbr|cite|q|font|wbr)$/;
function wordsOf({base, sets}) {
  const lines = new Set();
  let line = '';
  const end = () => { const s = line.replace(/\s+/g, ' ').trim(); line = ''; if (s) lines.add(s); };
  const go = n => {
    if (words(n)) { line += n; return; }
    if (/^(style|head|svg|option)$/.test(n.t)) return;
    if (!INLINE.test(n.t)) end();
    if (n.s) n.s.forEach(go);
    if (n.f) go(n.f.root);
    n.c.forEach(go);
    if (!INLINE.test(n.t)) end();
  };
  go(base.root); end();
  for (const set of sets) for (const snap of set.states.slice(1)) for (const r of set.roots) { const n = r.kind !== 'a' && nodeAt(snap.root, r.path); if (n) { go(n); end(); } }
  return [...lines].join(' \u00b7 ');
}

const count = (n, test) => words(n) ? 0 : (test(n) ? 1 : 0) + n.c.reduce((sum, c) => sum + count(c, test), 0) + (n.s || []).reduce((sum, c) => sum + count(c, test), 0) + (n.f ? count(n.f.root, test) : 0);

// Elements that the site made up. They have no meaning without its scripts, and some styles hide them for that reason.
function own(n, out = new Set()) { if (!words(n)) { if (n.t.includes('-') && !n.n) out.add(n.t); n.c.forEach(c => own(c, out)); if (n.s) n.s.forEach(c => own(c, out)); } return out; }
