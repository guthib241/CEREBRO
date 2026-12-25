// What the extension is doing at the moment without any other program: nothing, saving, or showing a copy. One thing at a time.
// It lives in the background (background.js loads it). Screens talk to it with messages, see "messages" at the end;
// other parts of the background (extension/site/crawl.js) call these directly:
//
//   begin({tab, name, copy, gate, by, page})    start saving what this tab shows -> {copy, capture, tab}. The page is opened again, so that
//                                        everything on it goes past us. copy: the id of a paused copy to carry on with. gate: safety rules.
//                                        by: who leads: "person" (default), "page" (one page), or a name given to carryOnWith.
//                                        page: false = do not open the page, the caller does it with capture.open
//                                        start: the address the copy begins at, when the tab itself is still empty
//   savePage({tab, name, twice})         save one page and finish -> {copy: id, left}. twice (true): open it a second time to learn what changes
//   finish()                             end the saving -> {copy: id, left}
//   pause(why)                           stop now, keep what is saved; can be carried on later
//   open({copy, address, window})        show a copy in a new tab -> {tab}. window: true = always in a window of its own
//   close()                              close the copy
//   take(tabId, address)                 take one more tab into what is going on
//   carryOnWith(name, work)              work({copy, capture, tab, note}) is called when a saving led by this name was cut off and starts again
//   setNote(name, value)                 something the leader wants to be told again after that (kept outside the background's memory)
//   say(text)                            what is going on, in plain words, for the screens
//   busy()                               "", "saving", "finishing" or "open"
import {Capture, plainGate} from './capture.js';
import {openStore, StoreFull} from './store.js';
import {pause as wait, send, soft, web} from './tab.js';
import {Replay} from './replay.js';
import {turn} from './turn.js';

const NEW_TABS = 11, LIVE = 12, STRAYS = 13;       // numbers of our browser rules; 1 to 3 belong to extension/local
const EVERYTHING = ['main_frame', 'sub_frame', 'stylesheet', 'script', 'image', 'font', 'object', 'xmlhttprequest', 'ping', 'csp_report', 'media', 'websocket', 'webtransport', 'webbundle', 'other'];

let job = null;                                    // {copy, by, tabs (Map), capture or replay, windowId, note}
let what = '', saying = '', problem = '', last = null, awake = null;
let known = new Set(), hosts = new Set(), strays = new Set();
const leaders = new Map();
let makeGate = plainGate;

export const busy = () => what;
turn.core = busy;
export const carryOnWith = (name, work) => leaders.set(name, work);
export const useGate = make => { makeGate = make; };                                         // the safety rules to use when none are given: a function that makes them
export const say = text => { saying = text; news(); };

// ---- the browser's own rules, as in extension/local/local.js: a new tab opened from the site's pages asks for its first page before
// anyone can take it over, so that page is stopped, the tab is taken, and the page opened again.
let ruling = Promise.resolve();
function rules() {
  ruling = ruling.then(async () => {
    const add = [], block = (id, condition) => add.push({id, priority: 1, action: {type: 'block'}, condition});
    if (job && hosts.size) block(NEW_TABS, {resourceTypes: ['main_frame'], excludedTabIds: [...known], initiatorDomains: [...hosts].slice(0, 900)});
    if (job && what === 'open' && job.tabs.size) block(LIVE, {resourceTypes: ['websocket', 'webtransport'], tabIds: [...job.tabs.keys()]});
    if (strays.size) block(STRAYS, {resourceTypes: EVERYTHING, tabIds: [...strays]});
    await chrome.declarativeNetRequest.updateSessionRules({removeRuleIds: [NEW_TABS, LIVE, STRAYS], addRules: add});
  }).catch(e => console.warn('CEREBRO:', e.message));
  return ruling;
}

function badge() {
  const t = {saving: 'REC', finishing: '...', open: 'COPY'}[what] || '';
  if (turn.program()) return;
  chrome.action.setBadgeText({text: t});
  if (t) chrome.action.setBadgeBackgroundColor({color: what === 'open' ? '#2f6f4f' : '#b3261e'});
}

// Tell the screens, but not for every single file.
let telling = null;
function news() {
  telling ??= setTimeout(async () => { telling = null; soft(chrome.runtime.sendMessage({what: 'core.changed', state: await state(false)})); }, 400);
}

// Written down outside the memory of the background, which the browser may stop at any time.
function remember() {
  return chrome.storage.session.set({core: job && {what, copy: job.copy.id, by: job.by, tabs: [...job.tabs.keys()], start: job.start, notes: job.notes}});
}

export function setNote(name, value) { if (job) { job.notes[name] = value; return remember(); } }

function free() {
  if (turn.program()) throw new Error('CEREBRO is busy with the copy on your computer. Finish that first.');
  if (what === 'open') throw new Error('Close the copy first.');
  if (what) throw new Error('A site is being saved already.');
}

async function start(which, theJob) {
  job = {tabs: new Map(), notes: {}, by: 'person', ...theJob}; what = which; problem = ''; saying = ''; last = null; strays.clear(); hosts.clear();
  known = new Set((await chrome.tabs.query({})).map(t => t.id));
  // The debugger keeps the background going while a tab is attached; this does it for the moments before and after.
  awake = setInterval(() => chrome.runtime.getPlatformInfo(), 20000);
  badge(); news();
}

async function over() {
  clearInterval(awake);
  job = null; what = ''; saying = ''; hosts.clear();
  await chrome.storage.session.remove('core');
  badge(); news();
  await rules();
}

const blocked = e => new Error('The browser did not let CEREBRO into this tab. Close its developer tools if they are open, then try again. (' + e.message + ')');

// ---------------------------------------------------------------- saving
export async function begin({tab: tabId, name = '', copy: id = '', gate = null, by = 'person', page = true, notes = {}, start: from = ''}) {
  await ready;
  free();
  const t = await chrome.tabs.get(tabId);
  const store = await openStore();
  let copy = id ? await store.copy(id) : null;
  const url = web(from) ? from : web(t.url) ? t.url : copy ? copy.record.start : '';
  if (!url) throw new Error('Open the site you want to save in this tab first, then press the button again.');
  if ((await store.room()).free < 50e6) throw new StoreFull();
  what = 'saving';                                 // from here on nobody else can begin
  try {
    if (copy) await copy.update({state: 'saving'});
    else copy = await store.create({name: name || new URL(url).hostname, start: url});
  } catch (e) { what = ''; throw e; }
  const capture = new Capture({copy, gate: gate || makeGate({copy, start: url, by}), changed: news, trouble: e => pause(e.message)});
  await start('saving', {copy, capture, by, tabs: capture.tabs, windowId: t.windowId, start: url, notes});
  let tab;
  try {
    tab = await adopt(tabId, url);
  } catch (e) {
    capture.stop();
    if (id) await copy.update({state: 'paused'}); else await store.remove(copy.id);
    await over();
    throw blocked(e);
  }
  if (page) { tab.how = id ? 'person' : 'start'; await send(tab.top, 'Page.navigate', {url}); }
  return {copy, capture, tab};
}

// Take over a tab. address: noted as one of the site's.
async function adopt(tabId, address) {
  const tab = await (job.capture || job.replay).take(tabId);
  known.add(tabId);
  if (web(address)) hosts.add(new URL(address).hostname);
  await rules();
  await remember();
  return tab;
}

export async function take(tabId, address, referrer) {
  if (!job || job.tabs.has(tabId)) return job && job.tabs.get(tabId);
  const tab = await adopt(tabId, address);
  if (web(address)) await send(tab.top, 'Page.navigate', referrer ? {url: address, referrer} : {url: address});
  return tab;
}

export async function savePage({tab: tabId, name = '', twice = true, gate = null, copy: id = ''}) {
  const {copy, capture, tab} = await begin({tab: tabId, name, gate, copy: id, by: 'page', page: false, notes: {twice}});
  return onePage(copy, capture, tab, job.start, twice);
}

async function onePage(copy, capture, tab, url, twice) {
  say('Opening the page...');
  const got = await capture.open(tab, url, {how: 'start'});
  if (!got.ok && !web(tab.url) || job?.copy !== copy) { await finish(); throw new Error('The page did not open. ' + (got.why || '')); }
  await wholePage(tab, capture);
  await capture.pageDone(tab);
  if (twice && job?.copy === copy && what === 'saving') {
    say('Looking at it a second time...');
    await capture.open(tab, tab.document || url, {how: 'start'});
  }
  return finish();
}

// Many pictures come only when somebody scrolls to them.
async function wholePage(tab, capture) {
  say('Looking at the whole page...');
  await tab.run(`(async () => { const wait = ms => new Promise(r => setTimeout(r, ms)), y = scrollY, end = Date.now() + 15000;
    for (let at = 0; at < document.documentElement.scrollHeight && Date.now() < end; at += innerHeight * 0.8) { scrollTo(0, at); await wait(120); } scrollTo(0, y); })()`, 20000);
  await capture.settled(tab, {quiet: 500, most: 15000});
}

let finishing = null;
export function finish() {
  if (what === 'finishing') return finishing;
  if (what !== 'saving') return Promise.reject(new Error('No site is being saved.'));
  what = 'finishing'; badge(); news();
  const {capture, copy} = job;
  return finishing = (async () => {
    await remember();
    try {
      const {left} = await capture.finish(say);
      await copy.update({state: 'done'});
      last = {done: 'saved', copy: copy.id, left};
      return {copy: copy.id, left};
    } catch (e) {
      capture.stop();
      await soft(copy.update({state: 'paused'}));
      problem = e instanceof StoreFull ? e.message : 'The copy could not be finished: ' + e.message + ' What was saved is kept.';
      throw new Error(problem);
    } finally { await over(); }
  })();
}

export async function pause(why = '') {
  if (what !== 'saving') return {};
  what = 'finishing';
  const {capture, copy} = job;
  await capture.drain(15000);
  capture.stop();
  await soft(copy.update({state: 'paused'}));
  await over();
  problem = why; last = {done: 'paused', copy: copy.id};
  news();
  return {copy: copy.id};
}

// ---------------------------------------------------------------- showing a copy
export async function open({copy: id, address = '', window: own = false}) {
  await ready;
  if (what === 'open') await close();
  free();
  what = 'open';
  let t = null, replay;
  try {
    const store = await openStore(), copy = await store.copy(id);
    if (copy.record.state !== 'done') await copy.clean({final: true});
    replay = await new Replay({copy, changed: k => { if (k === 'kept') leftBehind(replay); news(); }}).ready();
    const url = replay.startFor(address), size = copy.record.environment?.viewport;
    t = await chrome.tabs.create({url: 'about:blank'});
    await start('open', {copy, replay, tabs: replay.tabs, windowId: t.windowId, start: url});
    for (const h of replay.hosts) hosts.add(h);
    const tab = await adopt(t.id, url);
    const now = replay.here && replay.here.viewport;
    // the same room for the page as when it was saved, or the site asks for other pictures
    if (size && now && (own || Math.abs(now.width - size.width) > 40)) {
      const w = await chrome.windows.create({tabId: t.id, width: Math.min(size.width + 16, 3000), height: Math.min(size.height + 90, 3000)});
      const real = await tab.run('[innerWidth, innerHeight]');
      if (real) await soft(chrome.windows.update(w.id, {width: w.width + size.width - real[0], height: w.height + size.height - real[1]}));
      job.windowId = w.id;
    }
    await replay.fill(tab, url);
    await send(tab.top, 'Page.navigate', {url});
    return {tab: t.id, address: url};
  } catch (e) {
    if (job) await close(); else { what = ''; if (t) await soft(chrome.tabs.remove(t.id)); }
    throw new Error('The copy could not be opened: ' + e.message);
  }
}

// What a copy put into the browser's databases under a name of its own is taken away when it is closed, or when the browser starts next.
async function leftBehind(replay) {
  const store = await openStore(), all = await store.setting('left behind', {});
  if (replay.kept.length) all[replay.mark] = replay.kept; else delete all[replay.mark];
  await store.set('left behind', all);
}

export async function close() {
  if (what !== 'open' || !job || job.closing) return {};
  job.closing = true;
  const {replay, copy} = job, tabs = [...replay.tabs.values()], [first, ...more] = tabs;
  let made = null;
  try {
    if (replay.kept.length) {
      let tab = first;
      if (!tab) { made = await chrome.tabs.create({url: 'about:blank', active: false}); tab = await adopt(made.id, ''); }
      await soft(replay.sweep(tab));
      await leftBehind(replay);
    }
  } catch (e) { console.warn('CEREBRO:', e.message); }
  replay.stop();                                   // from here on these tabs get nothing at all
  for (const t of tabs) strays.add(t.id);
  await rules();
  for (const t of [...more, first].filter(Boolean)) { await soft(send(t.top, 'Page.stopLoading')); await soft(chrome.tabs.remove(t.id)); }
  if (made) await soft(chrome.tabs.remove(made.id));
  last = {done: 'closed', copy: copy.id, ...replay.summary(), lists: replay.lists};
  await soft(copy.note('opened', 'last', {time: Date.now(), ...replay.summary(), missing: replay.lists.missing.slice(0, 1000)}));
  strays.clear();
  await over();
  return last;
}

// ---------------------------------------------------------------- what the browser tells
chrome.debugger.onEvent.addListener((source, name, e) => {
  const tab = job && job.tabs.get(source.tabId);
  if (!tab) return;
  tab.hear(source, name, e);
  if (name === 'Page.frameNavigated' && what === 'saving' && web(e.frame.url)) {
    const h = new URL(e.frame.url).hostname;
    if (!hosts.has(h)) { hosts.add(h); rules(); }
  }
});

chrome.debugger.onDetach.addListener(async (source, reason) => {
  const tab = job && job.tabs.get(source.tabId);
  if (!tab || source.sessionId || tab.closed) return;
  tab.closed = true;
  if (what === 'open' && !job.closing) {
    if (reason !== 'target_closed') { strays.add(tab.id); await rules(); await soft(chrome.tabs.remove(tab.id)); }
    job?.tabs.delete(tab.id);
    if (job && !job.tabs.size) await close(); else await remember();
  } else if (what === 'saving') {
    if (job.by === 'person') job.tabs.delete(tab.id);
    if ([...job.tabs.values()].some(t => !t.closed)) return void remember();
    if (job.by === 'person') { if (reason !== 'target_closed') say('Finishing, because the browser was told to stop...'); await soft(finish()); }
    else await pause(reason === 'target_closed' ? 'The tab was closed, so the saving stopped. What is saved is kept, and you can carry on.' : 'The browser was told to stop. What is saved is kept, and you can carry on.');
  }
});

chrome.tabs.onCreated.addListener(async t => {
  if (!job || what === 'finishing') return;
  await wait(500);                                 // a tab opened from one of ours is announced below, by then
  if (!job || known.has(t.id)) return;
  known.add(t.id);
  if (job.tabs.has(t.openerTabId)) return void soft(take(t.id));
  await rules();
});

chrome.webNavigation.onCreatedNavigationTarget.addListener(async n => {
  if (!job || what === 'finishing') return;
  const from = job.tabs.get(n.sourceTabId);
  if (from) return void take(n.tabId, n.url, from.url).catch(e => console.warn("CEREBRO:", e.message));
  if (hosts.has(web(n.url) ? new URL((await soft(chrome.tabs.get(n.sourceTabId)))?.url || 'http://x.invalid').hostname : '')) {
    known.add(n.tabId);                            // the person's own tab, stopped by our rule: let it go on
    await rules();
    await soft(chrome.tabs.update(n.tabId, {url: n.url}));
  }
});

// ---------------------------------------------------------------- after the background was stopped
// The tabs may still be attached, with requests waiting for an answer that nobody is going to give. Letting go of them would send those
// requests to the site unseen. So first the browser stops everything these tabs ask for, then they are emptied, then let go.
async function wake() {
  const {core: was} = await chrome.storage.session.get('core');
  if (!was) return;
  problem = '';
  const here = [];
  for (const id of was.tabs) { const t = await soft(chrome.tabs.get(id)); if (t) here.push({id, url: web(t.url) ? t.url : web(t.pendingUrl) ? t.pendingUrl : was.start}); }
  for (const t of here) strays.add(t.id);
  await rules();
  for (const t of here) {
    await soft(chrome.debugger.attach({tabId: t.id}, '1.3'));                                // attached already, or let go of in the meantime
    await soft(send({tabId: t.id}, 'Page.navigate', {url: 'about:blank'}));
    await soft(chrome.debugger.detach({tabId: t.id}));
  }
  strays.clear();
  await rules();
  await chrome.storage.session.remove('core');
  return {was, here};
}

async function goOn({was, here}) {
  const store = await openStore(), copy = await store.copy(was.copy).catch(() => null);
  if (!copy) return;
  if (was.what === 'open') {
    for (const t of here.slice(1)) await soft(chrome.tabs.remove(t.id));
    await open({copy: was.copy, address: here[0]?.url});
    if (here[0]) await soft(chrome.tabs.remove(here[0].id));
    return;
  }
  await copy.update({state: 'paused'});
  if (was.what === 'finishing') { await copy.clean({final: true}); await copy.update({state: 'done'}); last = {done: 'saved', copy: copy.id, left: []}; return; }
  if (!here.length) return;
  const [first, ...more] = here, lead = leaders.get(was.by);
  if (was.by !== 'person' && was.by !== 'page' && !lead) return;
  await soft(chrome.tabs.update(first.id, {url: 'about:blank'}));
  const begun = await begin({tab: first.id, copy: copy.id, by: was.by, page: false, notes: was.notes});
  job.start = was.start; job.cutOff = true;
  await remember();
  if (was.by === 'page') return void await onePage(begun.copy, begun.capture, begun.tab, was.start, was.notes.twice !== false);
  if (lead) return void await lead({...begun, notes: was.notes, address: first.url});
  begun.tab.how = 'person';
  await send(begun.tab.top, 'Page.navigate', {url: first.url});
  for (const t of more) await soft(take(t.id, t.url));
}

// When the browser itself was closed in the middle: those copies wait to be carried on. Their list of sign-in values is not kept lying about.
async function afterStart() {
  const store = await openStore();
  for (const r of await store.copies()) if (r.state === 'saving' && r.id !== job?.copy.id) await soft((async () => { await (await store.copy(r.id)).clean({final: true}); await (await store.copy(r.id)).update({state: 'paused'}); })());
  const old = await store.setting('left behind', {});
  if (!Object.keys(old).length || what) return;
  await store.tidy();
  // Databases a copy left behind when the browser was closed over it: an empty page of that site, answered by us, takes them away.
  const t = await chrome.tabs.create({url: 'about:blank', active: false});
  try {
    const empty = {info: async () => ({created: Date.now()}), pages: async () => [], each: async function* () {}, sockets: async () => [], find: async () => ({}), wasRefused: async () => false};
    for (const [mark, kept] of Object.entries(old)) {
      if (what) return;
      const r = await new Replay({copy: empty}).ready();
      r.mark = mark; r.kept = kept;
      sweeping = r;
      await r.sweep(await r.take(t.id));
      await leftBehind(r);
      r.stop();
      await r.tabs.get(t.id).detach();
    }
  } finally { sweeping = null; await soft(chrome.tabs.remove(t.id)); }
}
let sweeping = null;
chrome.debugger.onEvent.addListener((source, name, e) => { const t = sweeping && sweeping.tabs.get(source.tabId); if (t) t.hear(source, name, e); });

const woken = wake().catch(e => console.warn('CEREBRO:', e));
const ready = woken.then(() => 0);
// Other parts say carryOnWith() while they load, so this waits until everything is loaded.
woken.then(async cut => {
  await wait(0);
  if (cut) { say('Carrying on where it was cut off...'); await goOn(cut).catch(e => { problem = 'The saving was cut off and could not go on by itself: ' + e.message + ' What was saved is kept.'; news(); }); }
  await afterStart();
}).catch(e => console.warn('CEREBRO:', e));

// ---------------------------------------------------------------- messages
const about = async (copy, store) => ({...copy, storage: undefined, environment: undefined, not_cleaned: (copy.not_cleaned || []).length, counts: await (await store.copy(copy.id)).counts()});

// lists: with everything that is not in the copy that is open; what is told by itself (core.changed) has only the numbers.
export async function state(lists = true) {
  const now = job, out = {what, note: saying, problem, last, by: now ? now.by : '', copy: null, tabs: now ? [...now.tabs.keys()] : []};
  if (now) {                                       // it may be over by the time the numbers are counted
    const {id, name, start: from} = now.copy.record;
    out.copy = {id, name, start: from, counts: await soft(now.copy.counts())};
    if (now.capture) Object.assign(out, {saved: now.capture.saved, last_address: now.capture.last, carried_on: !!now.cutOff});
    if (now.replay) Object.assign(out, {shown: now.replay.summary()}, lists ? {lists: now.replay.lists} : {});
  }
  return out;
}

const messages = {
  'core.state': () => state(),
  'core.savePage': m => { const done = savePage(m); return Promise.race([done.then(r => ({...r})), wait(1500).then(() => { done.catch(e => { problem = e.message; news(); }); return {started: true}; })]); },
  'core.begin': async m => { const {copy} = await begin({tab: m.tab, name: m.name, copy: m.copy}); return {copy: copy.id}; },
  'core.finish': () => { finish().catch(() => 0); return {}; },
  'core.pause': () => pause(),
  'core.open': m => open(m),
  'core.close': () => close(),
  'core.copies': async () => { const store = await openStore(); return {copies: await Promise.all((await store.copies()).map(c => about(c, store))), room: await store.room()}; },
  'core.delete': async m => { if (job && job.copy.id === m.copy) throw new Error(what === 'open' ? 'Close the copy first.' : 'This copy is being saved right now.'); return (await openStore()).remove(m.copy); },
  'core.rename': async m => { await (await (await openStore()).copy(m.copy)).update({name: String(m.name).slice(0, 200)}); return {}; },
  'core.notSaved': async m => { const c = await (await openStore()).copy(m.copy); return {list: await c.notSaved(), opened: (await c.noted('opened', 'last')) || null}; },
  'core.pages': async m => ({pages: await (await (await openStore()).copy(m.copy)).pages()}),
  'core.forget': () => { problem = ''; last = null; return {}; },
};

chrome.runtime.onMessage.addListener((m, sender, answer) => {
  if (sender.id !== chrome.runtime.id || !m || !Object.hasOwn(messages, m.what)) return false;
  Promise.resolve().then(() => messages[m.what](m)).then(answer, e => answer({problem: e.message}));
  return true;                                     // the answer comes later
});

self.cerebroCore = {state, begin, savePage, finish, pause, open, close, take, busy, openStore, job: () => job};
