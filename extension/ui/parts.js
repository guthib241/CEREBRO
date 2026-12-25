// The only place where the screens call the other parts of the extension, so that a changed name is changed here and nowhere else.
// Every call is a message to the background. A part that is not there yet does not answer at all; then its buttons say so.
import {t} from './words.js';

// What the parts say went wrong, as a kind the screens know: {kind, text}
const TROUBLE = [
  [/no room left/i, 'full'], [/tab was closed/i, 'closed'], [/told to stop/i, 'told'], [/cut off/i, 'cut'],
  [/did not let CEREBRO into/i, 'no_touch'], [/no tab with id/i, 'tab_gone'], [/being saved (already|right now)/i, 'busy'], [/close the copy first/i, 'close_first'], [/page did not open/i, 'not_opened'],
];
export function trouble(text) {
  if (!text) return null;
  const kind = (TROUBLE.find(([x]) => x.test(text)) || [])[1] || '';
  return {kind, text: ['full', 'closed', 'told', 'cut'].includes(kind) ? t(kind) : kind ? t(kind) : text};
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
  notSaved: copy => ask('core.notSaved', {copy}),
  pictures: copies => ask('ui.pictures', {copies}),
};

// What core says it is doing, as one of our own sentences.
const NOTES = [[/^opening the page/i, 'now_opening'], [/looking at the whole page/i, 'now_scrolling'], [/second time/i, 'now_twice'], [/last files/i, 'now_last_files'], [/sign-in out of/i, 'now_cleaning'], [/told to stop/i, 'now_ending'], [/carrying on/i, 'now_carrying_on']];
export const sentence = note => { const n = NOTES.find(([x]) => x.test(note)); return n ? t(n[1]) : note; };

// ---- extension/site
//   site.start {tab, copy, pages, bytes, subdomains, steps}     pages, bytes, steps: null for no limit. copy: go on with this one -> {copy}
//   site.pause, site.stop (finish with what is there), site.answer {go: 'first', 'all' or 'cancel'} (after "asking")
//   site.state -> {phase, copy, start, done, todo, now, bytes, limits: {pages, bytes}, why, pages, more, size}
//       phase   '', 'measuring', 'asking', 'saving', 'finishing', 'paused', 'done'
//       why     when paused: 'signed_out', 'closed', 'full', 'told', 'cut' or ''. When done: 'pages' or 'bytes' (a limit), 'stopped' or ''
//       pages, more, size     when asking: how many pages the site has, whether there are more than that, a guess of their size
//   told by itself: {what: 'site.changed'}
export const site = {
  there: true,
  async state() { const s = await ask('site.state'); this.there = !!s; return s && s.phase !== undefined ? s : {phase: ''}; },
  start: (tab, limits, copy) => ask('site.start', {tab, copy, ...limits}),
  pause: () => ask('site.pause'), stop: () => ask('site.stop'), answer: go => ask('site.answer', {go}), forget() { return this.there ? ask('site.forget') : null; },
};

// ---- extension/export
//   export.folder {copy} -> {started}      export.state -> {copy, busy, done (0 to 1), file, open, problem, download}
export const folder = {
  there: true,
  async state() { const s = await ask('export.state'); this.there = !!s; return s || {}; },
  start: copy => ask('export.folder', {copy}),
};
