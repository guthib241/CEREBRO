// "Save the whole site". Follows the links from a start page, in tabs of its own in the background, so that the person can go
// on using the browser. The person's own tab is never touched. Each page is opened, made to show everything (reveal.js) and
// left; the safety rules (gate.js) stop whatever would change something.
//
// Messages (every answer may be {problem: a sentence for the person} instead):
//   site.start {tab, copy, pages, bytes, subdomains, steps, name}     the site this tab shows. pages, bytes, steps (how many links away from the
//                      start): null for no limit; left out: 500 pages, 500 MB, any distance. copy: carry on with this one -> {copy}
//   site.pause         stop after the present step; everything is kept               site.stop      finish with what is there
//   site.state -> {phase, why, copy, start, done, todo, failed, files, now, bytes, limits: {pages, bytes, steps, subdomains}, sign_in}
//                      phase: "", "saving", "finishing", "paused" or "done"
//                      why, when paused: "signed_out" (sign in at sign_in, then carry on), "closed", "told", "full", "problem" or "" (the person)
//                      problem: a sentence for the person, when why is "problem"
//                      why, when done: "pages" or "bytes" (that limit was reached), "stopped" or ""
//                      carried_on: it was cut off (the browser was closed, for instance) and went on by itself
//                      now: the address being saved     todo: pages waiting     files: [done, waiting]
//   site.forget        the screens have shown the end
//   site.answer        accepted and does nothing (nothing is asked beforehand)
//   told by itself: {what: "site.changed", state}
// One page and what it links to: steps 1. One page alone, but with its tabs, sections and lists opened: steps 0.
// A finished copy that is only a part of the site has record.partial "pages", "bytes" or "stopped" (core.copies gives it).
// The same from the background: self.cerebroSite = {start, pause, stop, state}
//
// The list of pages is kept with the copy (notes "site-page" and "site-file", settings in "site"), written at every step:
//   todo -> taken -> done      done only when everything about it is stored. A page that was "taken" when all stopped is done again.
//                    failed    with a reason      skipped   not worth opening, with a reason
// Every address goes through offer(): the same site? not dangerous? not the same list in another order?
import {begin, busy, carryOnWith, finish, pause as pauseCore, setNote, state as coreState, take, useGate} from '../core/desk.js';
import {canonicalKey, pageName} from '../core/key.js';
import {openStore} from '../core/store.js';
import {one, pause, send, soft, web} from '../core/tab.js';
import {makeGate, SEPARATE} from './gate.js';
import {countAsk, leaveTab, newShared, NotAPage, PageTrouble, Reveal} from './reveal.js';
import {family, looksLikeFile, retryAfter, Scope, tidyAddress} from './scope.js';

const USUAL = {pages: 500, bytes: 500e6, steps: null, subdomains: false};
const AT_ONCE = 3;                                 // pages open at the same time
const TRIES = 3;
const OFFLINE = 'This computer is not connected to the internet. What is saved is kept. Carry on when it is connected again.', NO_ANSWER = 'The site does not answer any more. What is saved is kept. Check your internet connection, or wait a while, then carry on.',
  TROUBLED = 'The site has trouble of its own right now. What is saved is kept. Wait a while, then carry on.', ROBOT = 'The site wants to check that a person is there. What is saved is kept. Open the site yourself, answer its question, then carry on.';
let run = null, starting = false, ended = {phase: '', why: ''};

class Halt extends Error {}
const net = address => { try { return new URL(address).host; } catch (e) { return ''; } };

// ---------------------------------------------------------------- not too fast

// Pages of one site are opened a moment apart. When the site says it is too busy, nothing is asked until the time it names,
// and everything goes slower from then on.
export class Pace {
  constructor(gap = 200) { this.gap = this.least = gap; this.until = new Map(); this.next = new Map(); this.strikes = 0; this.slowed = 0; this.busyPages = new Set(); this.atOnce = AT_ONCE; }

  rests(address) { return Math.max(0, (this.until.get(net(address)) || 0) - Date.now()); }

  async turn(a) {
    for (let waited = 0, w; (w = this.rests(a.address)) > 0; waited += 250) {
      if (waited > 120_000) return 'The site asked to be left alone for a while.';
      await pause(Math.min(w, 250));
    }
    if (!a.main || !a.nav) return '';
    const host = net(a.address), at = Math.max(Date.now(), this.next.get(host) || 0);
    this.next.set(host, at + this.gap);
    await pause(at - Date.now());
    return '';
  }

  heard(a, status, headers) {
    if (status === 429 || status === 503) {
      const said = retryAfter(one(headers, 'retry-after')), wait = said === null ? Math.min(5 * 2 ** this.strikes, 120) : said + .5, host = net(a.address);
      this.strikes = Math.min(this.strikes + 1, 6); this.slowed++;
      this.until.set(host, Math.max(this.until.get(host) || 0, Date.now() + wait * 1000));
      this.gap = Math.min(5000, this.gap * 2); this.atOnce = Math.max(1, this.atOnce - 1);
      this.busyPages.add(pageName(a.page));
    } else if (status < 400 && a.type === 'document') { this.strikes = 0; this.gap = Math.max(this.least, this.gap * .95); }
  }
}

// ---------------------------------------------------------------- the safety rules of this and of ordinary saving

function siteGate() {
  const link = {pace: new Pace(), shared: newShared()};
  const gate = makeGate({mode: 'explore', heard: (a, status, headers) => link.pace.heard(a, status, headers),
    pace: {turn: async a => { const late = await link.pace.turn(a); if (!late) { countAsk(link.shared, a); link.shared.hosts.add(net(a.address)); } return late; }}});
  return Object.assign(gate, {link});
}
useGate(({by}) => by === 'site' ? siteGate() : makeGate({mode: 'person'}));

// ---------------------------------------------------------------- the list

class Run {
  constructor({copy, capture, tab}, settings) {
    Object.assign(this, {copy, capture, gate: capture.gate, set: settings, start: settings.start});
    this.pace = this.gate.link.pace; this.shared = this.gate.link.shared;
    this.jobs = new Map(); this.raw = new Map(); this.writes = new Set(); this.tabs = new Set([tab]); this.free = [tab]; this.told = new Set();
    this.where = new Scope(this.start, settings); this.halted = null; this.now = new Map(); this.order = 0; this.limit = ''; this.signIn = ''; this.checking = Promise.resolve(); this.lastDone = []; this.streak = 0; this.problem = '';
    for (const h of settings.hosts || []) this.where.hosts.add(h);
    this.shared.opens = u => this.where.inside(u) && !looksLikeFile(u) && this.gate.addressOk(u).allow && !this.where.extra(u);
    this.shared.inside = u => this.where.sameOwner(u);
    capture.tooMuch = size => settings.bytes && size && copy.record.bytes + size > settings.bytes ? 'This file was left out, because it would have gone past the size you chose.' : '';
  }

  write(work) { const p = Promise.resolve(work).catch(e => console.warn('CEREBRO:', e.message)).finally(() => this.writes.delete(p)); this.writes.add(p); }
  key(kind, address) { return kind + ' ' + (kind === 'file' ? canonicalKey('GET', address) : pageName(address)); }
  save(job) { this.write(this.copy.note('site-' + job.kind, this.copy.redact(this.key(job.kind, job.address)), this.copy.cleanJson(job))); }
  put(job, values) { Object.assign(job, values); this.save(job); news(); }

  async load() {
    for (const kind of ['page', 'file']) for (const {value: j} of await this.copy.notes('site-' + kind)) {
      if (j.state === 'taken' || j.state === 'failed' && j.again) Object.assign(j, {state: 'todo', tries: 0, until: 0});
      this.jobs.set(this.key(kind, j.address), j);
      this.order = Math.max(this.order, j.order);
      if (kind === 'page') { this.where.learn(j.address); if (j.state === 'done' && !j.note) this.lastDone.push(j.address); }
    }
  }

  // Everything that was found out up to now is written down.
  async stored() {
    for (let i = 0; i < 3; i++) await Promise.race([Promise.allSettled([...this.capture.work, ...this.writes]), pause(60000)]);
    if (this.capture.over) throw new Halt();
  }

  all(kind, ...states) { return [...this.jobs.values()].filter(j => j.kind === kind && states.includes(j.state)); }

  // An address was found somewhere. The only way onto the list. True when it is new.
  offer(address, source = this.start, how = 'link', depth = 0) {
    address = tidyAddress(address, source);
    if (!address) return false;
    const kind = looksLikeFile(address) ? 'file' : 'page', name = this.key(kind, address), here = this.jobs.get(name);
    if (here) { if (here.state === 'todo' && !this.raw.has(name)) this.raw.set(name, address); return false; }
    if (!(this.where.inside(address) || kind === 'file' && (this.where.sameOwner(address) || this.shared.hosts.has(net(address))))) return false;      // another website
    const d = this.gate.addressOk(address);
    if (!d.allow) { this.refuse(address, `Not opened, because ${d.reason}.`, source); return false; }
    const extra = kind === 'page' && how !== 'start' ? this.where.extra(address) : '';
    if (kind === 'page') this.where.learn(address);
    const far = this.far(kind, depth), reason = extra ? `Not opened: ${extra}.` : far ? 'Not opened: it is further from the start than you chose.' : '';
    const job = {kind, address, source: source === address ? '' : source, how, depth, state: reason ? 'skipped' : 'todo', reason, far, tries: 0, until: 0, order: ++this.order};
    this.jobs.set(name, job); this.raw.set(name, address);
    this.save(job); news();
    return !reason;
  }

  // steps: how many links away from the start. A file belongs to the page it stands on, but for one page alone (0) no files are fetched.
  far(kind, depth) { const s = this.set.steps; return s !== null && (kind === 'file' ? s === 0 : depth > s); }

  refuse(address, reason, page) {
    const k = address + '\n' + reason;
    if (this.told.has(k)) return;
    this.told.add(k);
    this.write(this.copy.refuse({address, reason, page}));
  }

  // What the safety rules kept from being pressed, and the files that a press would have downloaded.
  collect() {
    for (const r of this.gate.refused) this.refuse(r.page || this.start, `Needs the live site: "${r.label}" was not pressed, because ${r.reason}.`, r.page);
    for (const f of this.gate.files.values()) this.offerFile(f.address, f.page);
    this.gate.files.clear();
  }

  offerFile(address, source) {
    const name = this.key('file', address);
    if (this.jobs.has(name)) return;
    const job = {kind: 'file', address, source, how: 'press', depth: 0, state: 'todo', reason: '', tries: 0, until: 0, order: ++this.order};
    this.jobs.set(name, job); this.raw.set(name, address); this.save(job);
  }

  // The next thing to do, or null. Files first: their links may run out. Then what is nearest to the start.
  next() {
    if (this.pace.rests(this.start) > 0 || this.now.size >= this.pace.atOnce) return null;
    this.limit = '';
    if (this.set.bytes && this.copy.record.bytes >= this.set.bytes) { this.limit = 'bytes'; return null; }
    const now = Date.now();
    let best = null, pages = 0, waits = false;
    for (const j of this.jobs.values()) {
      if (j.kind === 'page' && ['taken', 'done', 'failed'].includes(j.state)) pages++;
      if (j.state !== 'todo') continue;
      if (j.kind === 'page') waits = true;
      if (j.until > now || j.kind === 'file' && this.beingOpened(j.source)) continue;      // the page it stands on will fetch it
      if (!best || (j.kind === 'file') > (best.kind === 'file') || j.kind === best.kind && (j.depth - best.depth || j.order - best.order) < 0) best = j;
    }
    if (this.set.pages && pages >= this.set.pages) { if (waits) this.limit = 'pages'; if (!best || best.kind === 'page') return this.files(now); }
    return best;
  }
  files(now) { return this.all('file', 'todo').find(j => j.until <= now && !this.beingOpened(j.source)) || null; }
  beingOpened(address) { return web(address) && this.jobs.get(this.key('page', address))?.state === 'taken'; }

  over() { return !this.now.size && (this.limit === 'bytes' || !this.all('file', 'todo').length && (this.limit === 'pages' || !this.all('page', 'todo').length)); }

  halt(how, why = '', problem = '') { if (!this.halted) { this.halted = {how, why}; this.problem = problem; } news(); }
  pulse(tab) {
    if (this.halted || this.capture.over || busy() !== 'saving') throw new Halt();
    if (tab && (tab.crashed || tab.closed)) throw new Error('The page went away.');
  }

  later(job, reason, seconds = 0, counts = true) { this.put(job, {state: 'todo', reason, until: Date.now() + seconds * 1000, tries: job.tries + (counts ? 1 : 0)}); }

  fail(job, reason, again = false) {
    this.put(job, {state: 'failed', reason, again});
    this.write(this.copy.lose({address: job.address, reason, page: job.source, type: job.kind === 'page' ? 'page' : 'other'}));
  }

  // ---------------------------------------------------------------- tabs of our own
  async newTab() {
    const t = await chrome.tabs.create({url: 'about:blank', active: false, ...(this.set.windowId ? {windowId: this.set.windowId} : {})}).catch(() => chrome.tabs.create({url: 'about:blank', active: false}));
    let tab;
    try { tab = await take(t.id, ''); if (!tab) throw new Halt(); await prepare(tab, this.lent); } catch (e) { await soft(chrome.tabs.remove(t.id)); throw e; }
    this.tabs.add(tab);
    setNote('tabs', [...this.tabs].map(x => x.id));
    return tab;
  }

  async drop(tab) {
    this.tabs.delete(tab);
    this.capture.tabs.delete(tab.id);
    await tab.detach();
    await soft(chrome.tabs.remove(tab.id));
  }

  async worker() {
    let tab = this.free.pop() || null;
    try {
      while (!this.halted && !this.capture.over && busy() === 'saving') {
        const job = this.next();
        if (!job) { if (this.over()) break; await pause(200); continue; }
        this.now.set(job, true);
        this.put(job, {state: 'taken'});
        try {
          if (tab && (tab.closed || tab.crashed)) { const old = tab; tab = null; await this.drop(old); }
          tab ??= await this.newTab();
          await this.one(tab, {...job, address: this.raw.get(this.key(job.kind, job.address)) || job.address}, job);
        } catch (e) { await this.trouble(job, tab, e); }
        try { if (tab && !tab.closed && !tab.crashed) await leaveTab(this.capture, tab); await this.strays(); } catch (e) { console.warn('CEREBRO:', e.message); }
        this.now.delete(job);
        news();
      }
    } finally { if (tab) this.free.push(tab); }
  }

  async trouble(job, tab, e) {
    if (!navigator.onLine) this.halt('pause', 'problem', OFFLINE);
    if (e instanceof Halt || this.capture.over || this.halted) return this.later(job, '', 0, false);
    const why = tab && tab.crashed ? 'The page made the browser stop working on it.' : tab && tab.closed ? 'Its tab was closed.' : e instanceof NotAPage ? e.message : 'It could not be opened.';
    console.warn('CEREBRO:', job.address, e.message);
    if (job.tries + 1 < TRIES) return this.later(job, why, 2 * 3 ** job.tries);
    this.fail(job, why, true);
    if (e instanceof NotAPage) await this.everywhere(tab, NO_ANSWER);
  }

  // Several pages in a row failed. Is it the whole site? A page that was in order before says it. Then all stops here, instead of page after
  // page being given up; those that failed are tried again when the person carries on.
  everywhere(tab, problem) {
    this.streak++; this.lately = problem;
    if (this.streak < 4 || !tab || tab.closed) return;
    return this.checking = this.checking.catch(() => 0).then(async () => {
      if (this.halted || this.streak < 4) return;
      const from = Date.now(), address = this.lastDone[this.lastDone.length - 1] || this.start, bad = await this.opens(tab, address);
      await this.forget(tab, from, [address, tab.url], true);
      if (bad && bad.kind !== 'missing') this.halt('pause', 'problem', problem); else this.streak = 0;
    });
  }

  // Can this page be opened now? null, or {kind}
  opens(tab, address) { return new Reveal({capture: this.capture, gate: this.gate, tab, address, shared: this.shared}).open().catch(e => ({kind: e.message})); }

  // A tab that a page opened for itself. Its address goes on the list, and it is closed.
  async strays() {
    for (const [id, t] of this.capture.tabs) if (![...this.tabs].some(x => x.id === id)) {
      if (web(t.url)) this.offer(t.url, this.start, 'window', 1);
      await leaveTab(this.capture, t);
      this.capture.tabs.delete(id);
      await t.detach();
      await soft(chrome.tabs.remove(id));
    }
  }

  one(tab, job, kept) { return job.kind === 'file' ? this.file(tab, job, kept) : this.page(tab, job, kept); }

  // ---------------------------------------------------------------- one page
  async page(tab, job, kept) {
    const since = Date.now(), pulse = () => this.pulse(tab), depth = job.depth + 1;
    const look = new Reveal({capture: this.capture, gate: this.gate, tab, address: job.address, how: job.how, from: job.source, shared: this.shared, set: this.set.reveal, pulse,
      offer: (address, source, how) => this.offer(address, source, how, depth), leave: (label, why) => this.refuse(job.address, `${label}: ${why}.`, job.address), spoiled: (addresses, press) => this.wipe(since, addresses, {everything: true, press})});
    this.now.set(kept, true);
    this.pace.busyPages.delete(pageName(job.address));
    let trouble, stage = 'open';
    try {
      trouble = await look.open();
      if (trouble) return await this.wrong(tab, job, kept, trouble, since);
      const at = tab.url;
      kept.title = look.found.title.slice(0, 200);
      if (job.how === 'start' && !this.where.inside(at)) {                  // example.com that is really www.example.com or a school's own part
        this.where.addHost(at);
        this.set.hosts = [...this.where.hosts];
        this.write(this.copy.note('site', 'run', this.set));
      }
      if (!this.where.inside(at)) { await this.forget(tab, since, [job.address, at], true); return this.put(kept, {state: 'skipped', reason: 'It leads to another website.'}); }
      if (pageName(at) !== pageName(job.address)) {
        this.offer(at, job.address, 'leads to', job.depth);
        look.gather();
        await this.capture.pageDone(tab);
        await this.copy.addPage({address: job.address, title: look.found.title, how: job.how, came_from: job.source, document: at, note: 'It leads to ' + pageName(at)});
        return await this.done(job, kept, 'It leads to ' + pageName(at));
      }
      stage = 'look';
      await look.everything(() => this.filesHere(tab, job));
      await this.capture.pageDone(tab);
      this.collect();
      await this.filesHere(tab, job);                                       // those that a press asked for
      this.pulse(tab);                                                      // still there? What a closed tab did not say must not pass for "nothing"
    } catch (e) {
      if (e instanceof PageTrouble) return await this.wrong(tab, job, kept, e.trouble, look.since);
      if (e instanceof NotAPage && stage === 'open') return this.notAPage(tab, job, kept, e);
      throw e;
    }
    if (this.pace.busyPages.delete(pageName(job.address)) && job.tries + 1 < TRIES) return this.later(kept, 'The site was too busy for a part of this page.', 1);
    await this.done(job, kept);
  }

  async done(job, kept, note = '') {
    await this.stored();
    if (job.kind === 'page' && !note) { await this.capture.learn(); this.lastDone.push(job.address); if (this.lastDone.length > 50) this.lastDone.shift(); }
    this.streak = 0;
    await this.copy.foundAgain(job.address);
    if (job.kind === 'file') await this.fetched(job.address);
    this.put(kept, {state: 'done', reason: '', note});
    await this.stored();
  }

  // "A file. It is fetched separately." need not be told any more.
  fetched(address) {
    const key = canonicalKey('GET', this.copy.redact(address));
    return this.copy.store.step(['refused'], 'readwrite', of => new Promise((yes, no) => {
      const r = of('refused').index('key').openCursor(IDBKeyRange.only([this.copy.id, key]));
      r.onerror = () => no(r.error);
      r.onsuccess = () => { const c = r.result; if (!c) return yes(); if (c.value.reason === SEPARATE) c.delete(); c.continue(); };
    }));
  }

  async notAPage(tab, job, kept, e) {
    this.collect();
    if (e.message === 'file') return this.done(job, kept, 'A file');
    if (e.message === 'held') return this.put(kept, {state: 'skipped', reason: 'The safety check held it.'});
    throw e;
  }

  async wrong(tab, job, kept, trouble, since) {
    if (trouble.kind === 'sign-in') return this.wall(tab, job, kept, trouble, since);
    if (['busy', 'error'].includes(trouble.kind)) {
      await this.forget(tab, since, [job.address, tab.url]);
      if (job.tries + 1 < TRIES + 1) return this.later(kept, trouble.why, Math.max(2 * 3 ** job.tries, this.pace.rests(job.address) / 1000 + .5));
      this.fail(kept, trouble.why, true);
      return this.everywhere(tab, TROUBLED);
    }
    if (trouble.kind === 'robot') { await this.forget(tab, since, [job.address, tab.url]); this.fail(kept, trouble.why, true); return this.everywhere(tab, ROBOT); }
    await this.stored();
    this.fail(kept, trouble.why);                                           // "no such page" is saved as the site says it, and listed
  }

  // ---------------------------------------------------------------- "please sign in"
  // Is it only this page, or has the sign-in run out? A page that was in order before says it. When it has run out, all stops
  // and the person is asked to sign in; the wall itself is not kept as if it were the page.
  wall(tab, job, kept, trouble, since) {
    const at = tab.url;
    return this.checking = this.checking.catch(() => 0).then(async () => {
      await this.forget(tab, since, [job.address, at], true);
      if (this.halted) return this.later(kept, '', 0, false);
      const like = this.lastDone.filter(a => family(a) === family(job.address)).pop(), some = [...new Set([like, this.lastDone[this.lastDone.length - 1]])].filter(a => a && a !== job.address);
      for (const address of some) {
        const from = Date.now(), bad = await this.opens(tab, address), now = tab.url;
        await this.forget(tab, from, [address, now], true);
        if (bad && bad.kind === 'sign-in') return this.signedOut(kept, at);
        if (!bad && address === like) break;
      }
      if (!some.length) return this.signedOut(kept, at);
      if (job.tries < 1) return this.later(kept, trouble.why, 1);
      this.fail(kept, 'The site asks to sign in for this page, although other pages open.', true);
    });
  }

  signedOut(kept, at) {
    this.signIn = web(at) ? pageName(at) : this.start;
    this.later(kept, '', 0, false);
    this.halt('pause', 'signed_out');
  }

  // Take out what a visit left in the copy: a wall, or "come back later", is not the page. everything: its row in the list of pages too.
  async forget(tab, since, addresses, everything = false) {
    await leaveTab(this.capture, tab);
    await pause(100);
    await this.wipe(since, addresses, {everything});
  }

  // press: only what this press asked for, and no row of a page that somebody is opening or has saved.
  async wipe(since, addresses, {everything = false, press = null} = {}) {
    await this.stored();
    const names = new Set(addresses.filter(web).map(a => this.copy.redact(pageName(a))));
    await this.copy.store.step(['exchanges', 'pages'], 'readwrite', async of => {
      const mine = await new Promise((yes, no) => {
        const out = [], r = of('exchanges').index('copy').openCursor(IDBKeyRange.only(this.copy.id), 'prev');
        r.onerror = () => no(r.error);
        r.onsuccess = () => { const c = r.result; if (!c || c.value.time < since) return yes(out); out.push(c.value); c.continue(); };
      });
      for (const x of mine) if (names.has(x.page) && (press === null || x.press === press) && (x.type === 'document' || x.status === 401 || x.status === 403 || x.status === 429)) of('exchanges').delete(x.id);
      if (!everything) return;
      const taken = press === null ? new Set() : new Set(this.all('page', 'taken', 'done').map(j => this.copy.redact(pageName(j.address))));
      for (const name of names) if (!taken.has(name)) {
        const get = of('pages').index('address').get([this.copy.id, name]);
        await new Promise((yes, no) => { get.onerror = () => no(get.error); get.onsuccess = () => { if (get.result && get.result.first_seen >= since) of('pages').delete(get.result.id); yes(); }; });
      }
    });
  }

  // ---------------------------------------------------------------- files
  // Those found on this page are fetched while it is still open, so that the site sees where the question comes from.
  async filesHere(tab, job) {
    for (const f of this.all('file', 'todo').filter(x => pageName(x.source) === pageName(job.address) && x.until <= Date.now())) {
      this.pulse(tab);
      if (!web(tab.url)) return;                                            // a press led away from the page: they come in their own turn
      if (f.state !== 'todo') continue;                                     // another tab has taken it in the meantime
      if (this.set.bytes && this.copy.record.bytes >= this.set.bytes) return;
      this.put(f, {state: 'taken'});
      try { await this.file(tab, {...f, address: this.raw.get(this.key('file', f.address)) || f.address}, f, true); } catch (e) { await this.trouble(f, tab, e); }
    }
  }

  async file(tab, job, kept, here = false) {
    const saved = async () => { const x = (await this.copy.find({address: job.address})).exchange; return x && x.status === 200 && x.body && ['complete', 'refetched'].includes(x.body_state) ? x : null; };
    if (await saved()) return this.done(job, kept);
    if (!here) {                                                            // from the page it was found on: a site may ask where one comes from
      const got = await this.capture.open(tab, web(job.source) ? job.source : this.start, {how: '', quiet: 200, most: 20000});
      if (!web(tab.url)) throw new Error(got.why);
    }
    this.gate.expect(job.address);
    const sha = await this.capture.fetchFile(tab, job.address, job.source || this.start), x = sha && await saved();
    if (!sha) {
      const no = await this.copy.wasRefused({address: job.address});
      if (no && no.reason !== SEPARATE) return this.put(kept, {state: 'skipped', reason: 'The safety check held it.'});
      if (this.capture.tooMuch && this.set.bytes && this.copy.record.bytes >= this.set.bytes || job.tries + 1 >= TRIES) return this.put(kept, {state: 'failed', reason: 'The site did not give the file.', again: true});
      return this.later(kept, 'The site did not give the file.', 3 ** job.tries);
    }
    const page = x && /html/i.test(one(x.headers, 'content-type')) && !/^\s*attachment/i.test(one(x.headers, 'content-disposition'));
    if (page && this.where.inside(job.address)) {                           // its address only sounded like a file
      const name = this.key('page', job.address);
      if (!this.jobs.has(name)) { const p = {...job, kind: 'page', state: 'todo', tries: 0, until: 0, order: ++this.order}; this.jobs.set(name, p); this.raw.set(name, job.address); this.save(p); }
    }
    await this.done(job, kept, page ? 'A page' : '');
  }
}

// ---------------------------------------------------------------- beginning and ending

// A tab nobody looks at is put to sleep by the browser: no pictures that load on being seen, no animations, slow clocks. This keeps it awake.
async function prepare(tab, lent) {
  await soft(send(tab.top, 'Emulation.setFocusEmulationEnabled', {enabled: true}));
  await soft(send(tab.top, 'Inspector.enable'));
  await soft(send(tab.top, 'Page.setWebLifecycleState', {state: 'active'}));
  await soft(chrome.tabs.update(tab.id, {autoDiscardable: false, muted: true}));
  if (lent) await soft(send(tab.top, 'Page.addScriptToEvaluateOnNewDocument', {source: `(() => { const [origin, all] = ${JSON.stringify(lent).replace(/</g, '\\u003c')}; try { if (self === top && location.origin === origin && !sessionStorage.length) for (const k in all) sessionStorage.setItem(k, all[k]); } catch (e) {} })()`}));
}

// Some sites remember who is signed in only for one tab. Then the tabs of our own need to be told. Kept in memory only.
async function borrow(id) {
  const t = id && await soft(chrome.tabs.get(id));
  if (!t || !web(t.url)) return null;
  const where = {tabId: id};
  try {
    await chrome.debugger.attach(where, '1.3');
    const r = await Promise.race([send(where, 'Runtime.evaluate', {expression: 'JSON.stringify([location.origin, {...sessionStorage}])', returnByValue: true}), pause(3000)]), got = r && r.result && r.result.value && JSON.parse(r.result.value);
    return got && Object.keys(got[1]).length ? got : null;
  } catch (e) { return null; } finally { await soft(chrome.debugger.detach(where)); }
}

chrome.debugger.onEvent.addListener((source, name, e) => {
  // The gate answers the page's own questions with "No"; what is left is "Leave this page?", and we do.
  if (name === 'Page.javascriptDialogOpening' && run && run.capture.tabs.has(source.tabId)) return void soft(send(source, 'Page.handleJavaScriptDialog', {accept: e.type === 'beforeunload'}));
  if (name !== 'Inspector.targetCrashed' || !run || source.sessionId) return;
  const tab = run.capture.tabs.get(source.tabId);
  if (tab) { tab.crashed = true; tab.flying.clear(); tab.detach(); }      // letting go ends everything that still waits for an answer from it
});

const limit = (v, usual) => v === undefined ? usual : v === null || !(Number(v) > 0) ? null : Number(v);

export async function start({tab: id, copy: which = '', name = '', address = '', reveal, again = false, ...more} = {}) {
  if (run || starting) throw new Error('A site is being saved already.');
  starting = true;
  let mine = null;
  try {
    const t = id ? await soft(chrome.tabs.get(id)) : null, old = which ? await (await openStore()).copy(which) : null, was = old && await old.noted('site', 'run') || {};
    const from = was.start || (old ? old.record.start : web(address) ? tidyAddress(address) : t && web(t.url) ? tidyAddress(t.url) : '');
    if (!from) throw new Error('Open the site you want to save in this tab first, then press the button again.');
    if (busy()) throw new Error(busy() === 'open' ? 'Close the copy first.' : 'A site is being saved already.');
    const set = {...USUAL, ...was, start: from, windowId: t ? t.windowId : undefined, reveal: reveal || was.reveal};
    for (const k of ['pages', 'bytes']) set[k] = limit(more[k], set[k]);
    if (more.steps !== undefined) set.steps = more.steps === null ? null : Number(more.steps);
    if (more.subdomains !== undefined) set.subdomains = !!more.subdomains;
    const lent = await borrow(id);
    mine = await chrome.tabs.create({url: 'about:blank', active: false, ...(t ? {windowId: t.windowId} : {})});
    const begun = await begin({tab: mine.id, name, copy: which, by: 'site', page: false, start: from});
    ended = {phase: '', why: ''};
    await lead(begun, set, lent, again);
    return {copy: begun.copy.id};
  } catch (e) { if (mine && !run) await soft(chrome.tabs.remove(mine.id)); throw e; } finally { starting = false; }
}

async function lead(begun, set, lent = null, again = false) {
  set.going = true;                                // until it ends in some way; see afterRestart()
  const r = run = new Run(begun, set);
  r.lent = lent; r.again = again;
  setNote('tabs', [begun.tab.id]);
  await r.copy.note('site', 'run', set);
  await prepare(begun.tab, lent);
  await r.load();
  for (const j of r.jobs.values()) if (j.far && j.state === 'skipped' && !r.far(j.kind, j.depth)) Object.assign(j, {state: 'todo', reason: '', far: false});
  r.offer(set.start, '', 'start');
  news();
  work(r).catch(e => console.warn('CEREBRO:', e));
}

async function work(r) {
  let problem = '';
  try {
    r.capture.cache(true);
    await Promise.all(Array.from({length: AT_ONCE}, () => r.worker()));
    if (r.streak && !r.halted && !r.capture.over) {                         // the last pages failed: that may be the site, and not the end
      const tab = r.free.find(t => !t.closed);
      r.streak = 4;
      if (tab) await r.everywhere(tab, r.lately);
      r.streak = 0;
    }
    r.collect();
    for (const f of r.all('file', 'done')) await r.fetched(f.address);
    await Promise.allSettled([...r.writes]);
  } catch (e) { problem = e.message; console.warn('CEREBRO:', e); }
  if (!r.halted && !problem && !r.capture.over && !r.all('page', 'done').length) problem = (r.all('page', 'failed', 'skipped')[0] || {}).reason || 'Not one page could be opened.';      // never "done" with nothing in it
  const how = r.halted ? r.halted.how : r.capture.over || busy() !== 'saving' ? 'cut' : problem ? 'pause' : 'finish', copy = r.copy.id, limits = limitsOf(r.set), numbers = () => count(r);
  problem ||= r.problem;
  let why = r.halted ? r.halted.why : problem ? 'problem' : '';
  if (how === 'pause' && busy() === 'saving') await pauseCore('');
  else if (how === 'cut') {
    for (let i = 0; i < 300 && busy(); i++) await pause(100);
    const said = (await coreState(false)).problem;
    why = /no room/i.test(said) ? 'full' : /told to stop/i.test(said) ? 'told' : /tab was closed/i.test(said) ? 'closed' : '';
  } else if (busy() === 'saving') {
    why = how === 'stop' ? 'stopped' : r.limit;
    r.finishing = true; news();
    const reason = {pages: 'Not opened: the number of pages you chose was reached.', bytes: 'Not opened: the size you chose was reached.', stopped: 'Not opened: you ended the saving before it was its turn.'}[why];
    const not = [...reason ? [...r.all('page', 'todo'), ...r.all('file', 'todo')] : [], ...[...r.all('page', 'skipped'), ...r.all('file', 'skipped')].filter(j => !/safety check/.test(j.reason))];
    for (const j of not.slice(0, 2000)) await r.copy.lose({address: j.address, reason: j.state === 'todo' ? reason : j.reason, page: j.source, type: j.kind === 'page' ? 'page' : 'other'});
    await soft(r.copy.update({partial: why}));                              // '', 'pages', 'bytes' or 'stopped': the screens can say later that it is only a part of the site
    try { await finish(); } catch (e) { why = 'problem'; problem = e.message; }
  }
  const done = ['finish', 'stop'].includes(how) && why !== 'problem' && (await coreState(false)).last?.done !== 'paused';
  ended = {phase: done ? 'done' : 'paused', why, copy, start: r.start, now: '', limits, sign_in: r.signIn, problem: why === 'problem' ? problem : '', ...numbers()};
  for (const t of r.tabs) await soft(chrome.tabs.remove(t.id));
  run = null;
  await chrome.storage.session.set({site: ended});
  news();
  // When the browser is closed, its tabs go first. If we are still here in a moment, it was the person who closed ours.
  if (why === 'closed') await pause(5000);
  if (!run || run.copy.id !== copy) await soft(r.copy.note('site', 'run', {...r.set, going: false}));
}

// The browser was closed in the middle of a run (or the extension got a new version): it goes on by itself, in tabs of its own, where it was.
let restarting = null;
async function afterRestart() {
  const store = await openStore();
  for (const c of await store.copies()) {
    const copy = c.state === 'done' ? null : await soft(store.copy(c.id)), was = copy && await copy.noted('site', 'run');
    if (!was || !was.going) continue;
    for (let i = 0; i < 240 && ((await store.info(c.id)).state === 'saving' || busy() || !(await chrome.windows.getAll()).length); i++) await pause(250);
    if (busy() || run || starting) return;
    // tabs of ours that the browser opened again: they are muted, in the background, and show a page that was being saved
    const open = new Set((await copy.notes('site-page')).filter(x => x.value.state === 'taken').map(x => x.value.address));
    for (const t of await chrome.tabs.query({active: false, muted: true})) if (web(t.url) && open.has(copy.redact(pageName(t.url)))) await soft(chrome.tabs.remove(t.id));
    return void await start({copy: c.id, again: true});
  }
}
const restarted = () => { restarting ??= afterRestart().catch(e => { ended = {phase: 'paused', why: 'problem', problem: e.message}; news(); }); };
chrome.runtime.onStartup.addListener(restarted);
chrome.runtime.onInstalled.addListener(({reason}) => { if (reason !== 'chrome_update') restarted(); });

// The background was stopped in the middle, and core has begun again with the first of our tabs.
carryOnWith('site', async begun => {
  for (const id of begun.notes.tabs || []) if (id !== begun.tab.id) await soft(chrome.tabs.remove(id));
  await lead(begun, {...USUAL, start: begun.copy.record.start, ...await begun.copy.noted('site', 'run')}, null, true);
});

const settled = async () => { while (run) await pause(50); };
export async function pauseSite() { if (run) { run.halt('pause'); await Promise.race([settled(), pause(1500)]); } return {}; }

export async function stopSite() {
  if (run) { run.halt('stop'); return {}; }
  const {copy, phase} = ended;
  if (phase !== 'paused' || busy()) return {};
  const c = await (await openStore()).copy(copy), left = await c.clean({final: true});
  await c.update({state: 'done', partial: 'stopped'});
  ended = {...ended, phase: 'done', why: 'stopped'};
  await chrome.storage.session.set({site: ended});
  news();
  return {left};
}

// ---------------------------------------------------------------- for the screens
const limitsOf = ({pages, bytes, steps, subdomains}) => ({pages, bytes, steps, subdomains});
function count(r) {
  const n = {done: 0, todo: 0, failed: 0, files: [0, 0], bytes: r.copy.record.bytes || 0, slowed: r.pace.slowed};
  for (const j of r.jobs.values()) {
    if (j.kind === 'file') { if (j.state === 'done') n.files[0]++; else if (['todo', 'taken'].includes(j.state)) n.files[1]++; continue; }
    if (j.state === 'done') n.done++; else if (j.state === 'failed') n.failed++; else if (['todo', 'taken'].includes(j.state)) n.todo++;
  }
  return n;
}

export function state() {
  if (!run) return ended;
  const last = [...run.now.keys()].pop();
  return {phase: run.finishing || run.halted?.how === 'stop' ? 'finishing' : 'saving', why: '', copy: run.copy.id, start: run.start, now: last ? run.copy.redact(last.address) : '', limits: limitsOf(run.set), sign_in: '', carried_on: run.again, resting: Math.ceil(run.pace.rests(run.start) / 1000), ...count(run)};
}

let telling = null;
function news() { telling ??= setTimeout(() => { telling = null; soft(chrome.runtime.sendMessage({what: 'site.changed', state: state()})); }, 400); }

const remembered = chrome.storage.session.get('site').then(({site}) => { if (site && !run && !ended.phase) ended = site; });
const messages = {
  'site.start': m => start(m),
  'site.pause': () => pauseSite(),
  'site.stop': () => stopSite(),
  'site.state': async () => { await remembered; return state(); },
  'site.forget': async () => { if (!run) { ended = {phase: '', why: ''}; await chrome.storage.session.remove('site'); } return {}; },
  'site.answer': () => ({}),
};
chrome.runtime.onMessage.addListener((m, sender, answer) => {
  if (sender.id !== chrome.runtime.id || !m || !Object.hasOwn(messages, m.what)) return false;
  Promise.resolve().then(() => messages[m.what](m)).then(answer, e => answer({problem: e.message}));
  return true;
});

self.cerebroSite = {start, pause: pauseSite, stop: stopSite, state, run: () => run};
