// Keeps track of what is going on: nothing, a site being saved, or a copy being open. Never both at once.
import {ask, connect, linked, LinkDown} from './link.js';
import {Opening} from './open.js';
import {Saving} from './save.js';
import {pause, send, soft, web} from '../core/tab.js';
import {turn} from '../core/turn.js';

let job = null;                                    // the Saving or Opening that is going on
let what = '';                                     // 'saving', 'finishing' or 'open'
let note = '', problem = '', last = null;          // said in the popup
let known = new Set(), hosts = new Set(), strays = new Set();   // for the browser's own rules, see rules()
let windowId = null, privately = false;
turn.program = () => what;

// Chrome lets a new tab ask for its first page before anyone can take the tab over. So while a site is saved
// or a copy is open, the browser itself stops the first page of every new tab opened from the site's pages;
// then the tab is taken over (or, when it has nothing to do with us, let go) and the page is opened again.
// The tabs of an open copy may not make live connections either: those can't be answered on the way.
let ruling = Promise.resolve();
function rules() {
  ruling = ruling.then(async () => {
    const add = [], everything = ['main_frame', 'sub_frame', 'stylesheet', 'script', 'image', 'font', 'object', 'xmlhttprequest', 'ping', 'csp_report', 'media', 'websocket', 'webtransport', 'webbundle', 'other'];
    const block = (id, condition) => add.push({id, priority: 1, action: {type: 'block'}, condition});
    if (job && hosts.size) block(1, {resourceTypes: ['main_frame'], excludedTabIds: [...known], initiatorDomains: [...hosts].slice(0, 900)});
    if (job && what === 'open' && job.tabs.size) block(2, {resourceTypes: ['websocket', 'webtransport'], tabIds: [...job.tabs.keys()]});
    if (strays.size) block(3, {resourceTypes: everything, tabIds: [...strays]});
    await chrome.declarativeNetRequest.updateSessionRules({removeRuleIds: [1, 2, 3], addRules: add});
  }).catch(e => console.warn('CEREBRO:', e.message));
  return ruling;
}

function badge() {
  if (turn.core()) return;
  const t = {saving: 'REC', finishing: '...', open: 'COPY'}[what] || '';
  chrome.action.setBadgeText({text: t});
  if (t) chrome.action.setBadgeBackgroundColor({color: what === 'open' ? '#2f6f4f' : '#b3261e'});
}

async function start(which, theJob) {
  job = theJob; what = which; problem = ''; last = null; strays.clear();
  known = new Set((await chrome.tabs.query({})).map(t => t.id));
  badge();
}

async function over() {
  if (job) job.end();
  job = null; what = ''; note = ''; hosts.clear();
  badge();
  await rules();
}

// ---- saving

async function save(tabId) {
  if (job) return {problem: what === 'open' ? 'Close the copy first.' : 'A site is being saved already.'};
  if (turn.core()) return {problem: turn.core() === 'open' ? 'Close the copy first.' : 'A site is being saved already.'};
  const tab = await chrome.tabs.get(tabId);
  if (!web(tab.url)) return {problem: 'Open the site you want to save in this tab first, then press the button again.'};
  await start('saving', new Saving(await ask('record-begin', {address: tab.url}), why => broken(why)));
  windowId = tab.windowId;
  try {
    await take(tabId, tab.url);
  } catch (e) {
    await soft(ask('record-end'));
    await over();
    return {problem: 'The browser did not let CEREBRO into this tab. Close its developer tools if they are open, then try again. (' + e.message + ')'};
  }
  return {};
}

// Take over a tab and open its page again, so that everything on it goes past us from the beginning.
async function take(tabId, url, referrer) {
  if (!job || job.tabs.has(tabId)) return;
  const tab = await job.take(tabId);
  known.add(tabId);
  if (web(url)) hosts.add(new URL(url).hostname);
  await rules();
  if (web(url)) await send(tab.top, 'Page.navigate', referrer ? {url, referrer} : {url});
}

async function finish() {
  if (what !== 'saving') return {problem: 'No site is being saved.'};
  what = 'finishing'; badge();
  const saving = job;
  try {
    const out = await saving.finish(t => { note = t; }, windowId);
    last = {done: 'saved', still: out.still_holds};
  } catch (e) {
    problem = 'The copy could not be finished: ' + e.message;
  }
  for (const t of saving.tabs.values()) await t.detach();
  await over();
  return {};
}

// CEREBRO has gone away in the middle.
async function broken(why) {
  if (!job || what === 'finishing') return;
  const was = what, tabs = [...job.tabs.values()];
  job.tabs.clear();
  problem = why + (was === 'saving' ? ' The saving was stopped. What was saved before is kept.' : ' The copy was closed.');
  if (was === 'open') { for (const t of tabs) strays.add(t.id); await rules(); }
  for (const t of tabs) { await t.detach(); if (was === 'open') await soft(chrome.tabs.remove(t.id)); }
  await over();
}

// ---- opening the copy

async function open(address, inThisWindow) {
  if (job && what !== 'open' || turn.core()) return {problem: turn.core() === 'open' ? 'Close the copy first.' : 'Finish saving first.'};
  if (job) await close();
  const allowed = await chrome.extension.isAllowedIncognitoAccess();
  if (!allowed && !inThisWindow) return {need: 'private'};
  const begin = await ask('open-begin', {address: address || ''});
  const {filled = []} = await chrome.storage.session.get('filled'), space = allowed ? 'private ' : 'plain ';
  const v = begin.environment.viewport || {}, size = v.width ? {width: Math.min(v.width + 16, 3000), height: Math.min(v.height + 90, 3000)} : {};
  const w = await chrome.windows.create({url: 'about:blank', incognito: allowed, ...size});
  await start('open', new Opening(begin, why => broken(why)));
  privately = allowed;
  for (const h of begin.hosts) hosts.add(h);
  try {
    const id = w.tabs[0].id, first = await job.take(id);
    known.add(id);
    await rules();
    const now = await first.run(begin.environment_script);
    if (now && v.width) {                          // the same room for the page as when it was saved, or the site asks for other pictures
      const real = await chrome.windows.get(w.id);
      await soft(chrome.windows.update(w.id, {width: real.width + v.width - now.viewport.width, height: real.height + v.height - now.viewport.height}));
    }
    job.here = now;
    if (now) await Promise.allSettled((() => { const all = []; job.setUp((m, p) => all.push(send(first.top, m, p))); return all; })());
    if (!await job.fill(first, filled.includes(space + begin.start))) {
      await close();
      return {problem: allowed ? 'You are using the real site in a private window. Close all private windows, then open the copy again.' :
        'You use the real site in this browser, and the copy would get mixed up with it. Let CEREBRO use private windows (see below), then open the copy again.', need: allowed ? '' : 'private'};
    }
    await chrome.storage.session.set({filled: [...new Set([...filled, space + begin.start])]});
    await send(first.top, 'Page.navigate', {url: begin.start});
  } catch (e) {
    await close();
    return {problem: 'The copy could not be opened: ' + e.message};
  }
  return {};
}

async function close() {
  if (what !== 'open') return {};
  const opening = job, tabs = [...opening.tabs.values()];
  opening.tabs.clear();
  for (const t of tabs) strays.add(t.id);          // from here on these tabs reach nothing at all
  await rules();
  for (const t of tabs) await soft(send(t.top, 'Page.stopLoading'));
  await tidy(opening);
  for (const t of tabs) { await t.detach(); await soft(chrome.tabs.remove(t.id)); }
  last = {done: 'closed', ...await ask('open-end').catch(() => ({}))};
  strays.clear();
  await over();
  return {};
}

// What the copy left behind in an ordinary window is taken away again, or the real site would find it later.
// (A private window forgets by itself.)
async function tidy(opening) {
  if (privately) return;
  let made = null;
  try {
    made = await chrome.tabs.create({url: 'about:blank', active: false});
    const at = {tabId: made.id};
    await chrome.debugger.attach(at, '1.3');
    const {cookies} = await send(at, 'Network.getCookies', {urls: opening.begin.hosts.flatMap(h => ['http://' + h + '/', 'https://' + h + '/'])});
    for (const c of cookies) await soft(send(at, 'Network.deleteCookies', {name: c.name, domain: c.domain, path: c.path}));
    const origins = new Set([...opening.begin.fill.map(f => f.origin), ...opening.begin.hosts.flatMap(h => ['http://' + h, 'https://' + h])]);
    for (const origin of origins) await soft(send(at, 'Storage.clearDataForOrigin', {origin, storageTypes: 'all'}));
    await soft(chrome.debugger.detach(at));
  } catch (e) { console.warn('CEREBRO:', e.message); }
  if (made) await soft(chrome.tabs.remove(made.id));
}

// ---- what the browser tells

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
  if (!tab || source.sessionId) return;
  tab.closed = true;
  if (what === 'open') {
    if (reason !== 'target_closed') { strays.add(tab.id); await rules(); await soft(chrome.tabs.remove(tab.id)); }
    job?.tabs.delete(tab.id);
    if (job && !job.tabs.size) await close();
  } else if (what === 'saving') {
    job.tabs.delete(tab.id);
    if (!job.tabs.size) {
      if (reason !== 'target_closed') note = 'Finishing, because the browser was told to stop...';
      await finish();
    }
  }
});

chrome.tabs.onCreated.addListener(async t => {
  if (!job || what === 'finishing') return;
  await pause(500);                                // a tab opened from one of ours is announced below, by then
  if (!job || known.has(t.id)) return;
  known.add(t.id);
  if (job.tabs.has(t.openerTabId)) return void soft(take(t.id));
  await rules();
});

chrome.webNavigation.onCreatedNavigationTarget.addListener(async n => {
  if (!job || what === 'finishing') return;
  const from = job.tabs.get(n.sourceTabId);
  if (from) return void soft(take(n.tabId, n.url, from.url));
  if (hosts.has(web(n.url) ? new URL((await soft(chrome.tabs.get(n.sourceTabId)))?.url || 'http://x.invalid').hostname : '')) {
    known.add(n.tabId);                            // the person's own tab, stopped by our rule: let it go on
    await rules();
    await soft(chrome.tabs.update(n.tabId, {url: n.url}));
  }
});

// ---- the popup, and the page that CEREBRO opens in the browser

async function state() {
  const out = {what, note, problem, last, connected: false, privateAllowed: await chrome.extension.isAllowedIncognitoAccess()};
  try {
    if (await linked()) Object.assign(out, {connected: true, copy: await ask('state')});
  } catch (e) {
    out.why = e.message;
    out.known = true;
  }
  return out;
}

const does = {
  state, save: m => save(m.tab), finish: () => { finish(); return {}; }, close, open: m => open(m.address, m.here),
  connect: async m => { const hello = await connect(m.address, m.token); problem = ''; return {ok: true, name: hello.name}; },
  forget: async () => { problem = ''; last = null; return {}; },
};

function serve(names, m, answer) {
  if (!m || !names.includes(m.what)) return false;
  Promise.resolve().then(() => does[m.what](m)).then(answer, e => answer({problem: e.message}));
  return true;                                     // the answer comes later
}

chrome.runtime.onMessage.addListener((m, sender, answer) => sender.id === chrome.runtime.id && serve(Object.keys(does), m, answer));
chrome.runtime.onMessageExternal.addListener((m, sender, answer) => {
  // Only the page that CEREBRO's own server shows: it may hand over the connection to itself, and open a page.
  (async () => {
    const link = await linked();
    if (m && m.what === 'connect' ? sender.origin !== m.address : !link || sender.origin !== link.address) return answer({problem: 'Not allowed.'});
    if (!serve(['connect', 'open'], m, r => answer(r && r.need === 'private' ? {...r, problem: r.problem ||
      'CEREBRO needs to be allowed in private windows first. Press the CEREBRO button at the top of the browser, then Settings, then Open its window: it shows how.'} : r))) answer({problem: 'Not allowed.'});
  })();
  return true;
});

chrome.runtime.onStartup.addListener(rules);
chrome.runtime.onInstalled.addListener(rules);
badge();
self.cerebro = {take: (id, url) => take(id, url), busy: () => what, tabs: () => (job ? [...job.tabs.keys()] : []), work: () => job && job.work ? job.work.size : 0};
