// The only place where the screens call the other parts of the extension, so that a changed name is changed here and nowhere else.
// Every call is a message to the background. A part that is not there yet does not answer at all; then its buttons say so.
import {t} from './words.js';

// What the parts say went wrong, as a kind the screens know: {kind, text}
const TROUBLE = [
  [/no room left/i, 'full'], [/tab was closed/i, 'closed'], [/told to stop/i, 'told'], [/download was cut off/i, 'cut_download'], [/cut off/i, 'cut'], [/download is being prepared/i, 'busy_download'],
  [/did not let CEREBRO into/i, 'no_touch'], [/no tab with id/i, 'tab_gone'], [/being saved (already|right now)/i, 'busy'], [/close the copy first/i, 'close_first'], [/page did not open/i, 'not_opened'],
];
export function trouble(text) {
  if (!text) return null;
  const kind = (TROUBLE.find(([x]) => x.test(text)) || [])[1] || '';
  return {kind, text: kind ? t(kind) : text};
}

export async function ask(what, more = {}) {
  const got = await chrome.runtime.sendMessage({what, ...more}).catch(e => ({problem: e.message}));
  if (got && got.problem && !/\.state$/.test(what)) throw Object.assign(new Error(got.problem), {trouble: trouble(got.problem)});
  return got;
}

// ---- extension/core
export const core = {
  state: () => ask('core.state'),
  savePage: (tab, copy, name) => ask('core.savePage', {tab, copy, name}),
  look: (tab, copy) => ask('core.begin', {tab, copy}),
  finish: () => ask('core.finish'), pause: () => ask('core.pause'), forget: () => ask('core.forget'), close: () => ask('core.close'),
  open: (copy, own) => ask('core.open', {copy, window: own}),
  copies: () => ask('core.copies'), remove: copy => ask('core.delete', {copy}), rename: (copy, name) => ask('core.rename', {copy, name}),
  // With the pages that were found and never had their turn, because a paused saving was called finished: nobody else puts those on the list.
  async notSaved(copy) {
    const got = await ask('core.notSaved', {copy}), more = await ask('ui.waiting', {copy}).catch(() => null), there = new Set(got.list.map(x => x.address));
    return {...got, list: [...got.list, ...(more ? more.list : []).filter(x => !there.has(x.address))]};
  },
  // {copy: {picture, waiting: pages that were found and not saved, set: what was chosen for a whole site, opened: pages it has had}}
  extras: copies => ask('ui.extras', {copies}),
};

// What core says it is doing, as one of our own sentences.
const NOTES = [[/^opening the page/i, 'now_opening'], [/looking at the whole page/i, 'now_scrolling'], [/second time/i, 'now_twice'], [/last files/i, 'now_last_files'], [/sign-in out of/i, 'now_cleaning'], [/told to stop/i, 'now_ending'], [/carrying on/i, 'now_carrying_on']];
export const sentence = note => { const n = NOTES.find(([x]) => x.test(note)); return n ? t(n[1]) : note; };

// ---- extension/site, see the top of site/crawl.js
export const site = {
  there: true,
  async state() { const s = await ask('site.state'); this.there = !!s; return s && s.phase !== undefined ? s : {phase: ''}; },
  start: (tab, limits, copy, name) => ask('site.start', {tab, copy, name, ...limits}),
  pause: () => ask('site.pause'), stop: () => ask('site.stop'), forget: () => ask('site.forget'),
  // A finished copy: everything in it is to be looked at once more.
  renew: copy => ask('ui.renew', {copy}),
};

// ---- extension/export, see the top of export/desk.js
export const folder = {
  there: true,
  // -> {copy, busy, done (0 to 1), full, file, left_out, problem}
  async state() {
    const s = await ask('export.state');
    this.there = !!s;
    if (!s) return {};
    const l = s.last || {}, now = s.what ? {copy: s.copy, busy: true, full: s.what === 'full', done: s.total ? s.done / s.total : 0} : {copy: l.copy, full: l.what === 'full', file: (l.file || '').split(/[\\/]/).pop(), left_out: l.left_out || 0};
    return {...now, problem: s.problem || ''};
  },
  start: (copy, full) => ask(full ? 'export.full' : 'export.simple', {copy}), stop: () => ask('export.stop'), show: () => ask('export.show'), forget: () => ask('export.forget'),
  async read(file) { const {readCopy} = await import('../export/package.js'); return readCopy(file); },
};
