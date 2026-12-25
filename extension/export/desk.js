// Turns a copy into a file in the Downloads folder. One at a time, and not while a site is being saved or a copy is open.
// Messages for the screens (chrome.runtime.sendMessage); a failure comes back as {problem: plain sentence}:
//
//   export.simple {copy}     a ZIP with a folder of pages that open by double-click      export.full {copy}    the full copy as one ".cerebro" file
//                            both -> {} at once; how it goes is in the state
//   export.state             -> {what: '', 'simple' or 'full', copy, name, step, done, total, problem, last}
//                            last: {what, copy, name, file, bytes, pages, left (things that are not in it), left_out, download (number)}
//   export.stop              give up                  export.show    show the finished file in its folder
//   export.forget            forget "last" and "problem"
//   Told by itself: {what: 'export.changed', state}
//
// To open a ".cerebro" file, a screen calls readCopy(file) from export/package.js itself: a file can not be sent in a message.
// The words for the screens are in export/words.js.
import {openStore, StoreFull} from '../core/store.js';
import {pause, soft} from '../core/tab.js';
import {turn} from '../core/turn.js';
import {fullCopy, tidyReading} from './package.js';
import {plainName} from './write.js';
import {simpleCopy} from './simple.js';
import {Zip} from './zip.js';

let job = null, problem = '', last = null, telling = null;
turn.download = () => job ? job.what : '';

export const state = () => ({what: job ? job.what : '', copy: job ? job.copy : '', name: job ? job.name : '', step: job ? job.step : '', done: job ? job.done : 0, total: job ? job.total : 0, problem, last});
function news() { telling ??= setTimeout(() => { telling = null; soft(chrome.runtime.sendMessage({what: 'export.changed', state: state()})); }, 300); }

const folder = async () => (await navigator.storage.getDirectory()).getDirectoryHandle('downloads', {create: true});

chrome.debugger.onEvent.addListener((source, name, e) => { if (job) for (const s of job.stages) if (s.tabId === source.tabId) s.hear(source, name, e); });
chrome.debugger.onDetach.addListener((source, reason) => {
  if (!job || source.sessionId || job.over) return;
  for (const s of job.stages) if (s.tabId === source.tabId && s.tab && !s.closed) {
    s.tab.closed = true;                           // nothing is let through any more; the tab goes, before it can ask the real site
    if (reason !== 'target_closed') soft(chrome.tabs.remove(source.tabId));
    job.why = 'The window in which the pages are prepared was closed, so the download was not made.';
    job.stopper.stopped = true;
  }
});

export async function make(what, id) {
  if (job) throw new Error('Another download is being prepared. Wait until it is ready, or stop it first.');
  if (turn.program()) throw new Error('CEREBRO is busy with the copy on your computer. Finish that first.');
  if (turn.core()) throw new Error(turn.core() === 'open' ? 'Close the copy first.' : 'Finish saving first.');
  problem = ''; last = null;
  const now = job = {what, copy: id, name: '', step: 'Getting ready', done: 0, total: 0, stopper: {}, stages: new Set(), over: false, why: '', awake: setInterval(() => chrome.runtime.getPlatformInfo(), 20000)};
  news();
  const file = crypto.randomUUID();
  let windowId = 0, zip = null;
  try {
    const store = await openStore(), copy = await store.copy(id), dir = await folder();
    if (copy.record.state === 'reading') throw new Error('This copy is still being read from its file.');
    now.name = copy.record.name;
    if (copy.record.state !== 'done') await copy.clean({final: true});
    if ((await store.room()).free < (copy.record.bytes || 0) + 50e6) throw new StoreFull();
    const handle = await dir.getFileHandle(file, {create: true}), name = plainName(copy.record.name, 80) || 'Website', told = x => { Object.assign(now, x); news(); };
    zip = new Zip(await handle.createWritable());
    let got;
    if (what === 'simple') {
      const size = copy.record.environment?.viewport || {width: 1280, height: 800};
      windowId = (await chrome.windows.create({url: 'about:blank', focused: false, width: Math.min(size.width + 16, 1600), height: Math.min(size.height + 90, 1000)})).id;
      await chrome.storage.session.set({export: {windowId}});
      got = await simpleCopy(copy, zip, {folder: name, windowId, told, stopper: now.stopper, stages: now.stages});
    } else got = await fullCopy(copy, zip, {told, stopper: now.stopper});
    if (now.stopper.stopped) throw Object.assign(new Error('Stopped.'), {stopped: true});
    const bytes = await zip.finish();
    zip = null;
    told({step: 'Putting it into your Downloads folder'});
    const done = await hand(file, what === 'simple' ? `${name} - offline copy.zip` : `${name}.cerebro`);
    last = {what, copy: id, name: now.name, bytes, ...got, ...done};
  } catch (e) {
    if (zip) await soft(zip.drop());
    if (!(e.stopped && !now.why)) { problem = now.why || (e instanceof StoreFull ? 'There is not enough room on this computer to make this file. Free some space, then try again.' : 'The file could not be made: ' + e.message); console.warn('CEREBRO:', e); }
  } finally {
    now.over = true;
    clearInterval(now.awake);
    if (windowId) await soft(chrome.windows.remove(windowId));
    await soft(chrome.storage.session.remove('export'));
    await soft(folder().then(d => d.removeEntry(file)));
    job = null; news();
  }
  if (problem) throw new Error(problem);
  return last;
}

// Hand the finished file to the browser's own downloads, and wait until it is there.
async function hand(file, name) {
  if (!await chrome.offscreen.hasDocument()) await chrome.offscreen.createDocument({url: 'export/link.html', reasons: ['BLOBS'], justification: 'Hands the finished file to your Downloads folder.'});
  try {
    let got = null;
    for (let i = 0; i < 50 && !got; i++) got = await chrome.runtime.sendMessage({what: 'export.link', file}).catch(() => null) || (await pause(100), null);
    if (!got || !got.url) throw new Error(got && got.problem || 'The browser did not take the file.');
    const id = await chrome.downloads.download({url: got.url, filename: name, conflictAction: 'uniquify', saveAs: false});
    for (;;) {
      const [d] = await chrome.downloads.search({id});
      if (!d || d.state === 'interrupted') throw new Error(/NO_SPACE/.test(d && d.error || '') ? 'There is not enough room in your Downloads folder.' : 'The browser did not finish the download.');
      if (d.state === 'complete') return {download: id, file: d.filename};
      if (job && job.stopper.stopped) { await soft(chrome.downloads.cancel(id)); throw Object.assign(new Error('Stopped.'), {stopped: true}); }
      await pause(150);
    }
  } finally { await soft(chrome.offscreen.closeDocument()); }
}

export function stop() { if (job) { job.stopper.stopped = true; job.step = 'Stopping'; news(); } }

// The background was stopped in the middle: nobody answers the tabs any more, so they go at once.
(async () => {
  const {export: was} = await chrome.storage.session.get('export');
  if (was) { await soft(chrome.windows.remove(was.windowId)); await chrome.storage.session.remove('export'); problem = 'Making the download was cut off. Please start it again.'; news(); }
  if (job) return;
  const d = await folder();
  for await (const name of d.keys()) if (!job) await soft(d.removeEntry(name));
  await tidyReading();
})().catch(e => console.warn('CEREBRO:', e));

const start = what => m => {
  const work = make(what, m.copy);
  work.catch(() => 0);
  // What is wrong from the start is said at once.
  return Promise.race([work.then(() => ({})), pause(300).then(() => ({}))]);
};
const messages = {
  'export.simple': start('simple'), 'export.full': start('full'), 'export.state': () => state(), 'export.stop': () => { stop(); return {}; },
  'export.show': () => { if (last) chrome.downloads.show(last.download); return {}; }, 'export.forget': () => { problem = ''; last = null; return {}; },
};
chrome.runtime.onMessage.addListener((m, sender, answer) => {
  if (sender.id !== chrome.runtime.id || !m || !Object.hasOwn(messages, m.what)) return false;
  Promise.resolve().then(() => messages[m.what](m)).then(answer, e => answer({problem: e.message}));
  return true;
});

self.cerebroExport = {make, state, stop};
