// The list of what was not saved, in plain words and sorted by the reason.
import {count, make, many, short, t} from './words.js';

// The parts write their reasons in English. Here each gets its words from _locales; one that is not known here is shown as it was written.
const REASONS = [
  [/did not answer/i, 'why_no_answer'], [/broke off|stopped in the middle|saved whole/i, 'why_broken_off'], [/too big or too unusual/i, 'why_too_odd'],
  [/could not be read/i, 'why_unread'], [/moved on before/i, 'why_moved_on'], [/answer could not be saved/i, 'why_not_kept'],
  [/sign you out/i, 'why_out'], [/part of signing in/i, 'why_signing'], [/would have changed/i, 'why_changes'], [/(might|may) (have )?changed?/i, 'why_may_change'],
  [/told the site what you did/i, 'why_tells'], [/on leaving a page/i, 'why_leaving'], [/nobody could tell/i, 'why_unsure'], [/not needed to show/i, 'why_not_needed'], [/safety check itself/i, 'why_check_failed'],
];
export const why = reason => { const r = REASONS.find(([x]) => x.test(reason)); return r ? t(r[1]) : reason; };

const MOST = 200;

function groups(list) {
  const by = new Map();
  for (const x of list) { const w = why(x.reason); by.set(w, [...by.get(w) || [], x]); }
  return [...by].sort((a, b) => b[1].length - a[1].length).map(([reason, all]) => make('details', {'data-key': reason},
    make('summary', {}, make('span', {}, reason), make('small', {}, many('things', all.length))),
    make('ul', {}, all.slice(0, MOST).map(x => make('li', {title: x.address}, short(x.address),
      make('small', {}, [x.page && t('on_page', short(x.page, 60)), x.times > 1 && t('times', count(x.times))].filter(Boolean).join(', ')))),
    all.length > MOST && make('li', {}, t('and_more', count(all.length - MOST))))));
}

// list: from core.notSaved. asked: what an open copy, or one opened before, did not have.
export function drawMissing(box, list, asked = []) {
  const now = JSON.stringify([list, asked]);
  if (box.dataset.now === String(now.length) + now.slice(-300)) return;
  box.dataset.now = String(now.length) + now.slice(-300);
  const open = new Set([...box.querySelectorAll('details[open]')].map(d => d.dataset.key));
  const lost = list.filter(x => !x.held), held = list.filter(x => x.held), parts = [];
  if (lost.length) parts.push(make('h3', {}, t('missing_lost')), ...groups(lost));
  if (asked.length) parts.push(make('h3', {}, t('missing_asked')), make('p', {class: 'quiet'}, t('missing_asked_hint')), ...groups(asked.map(x => ({...x, reason: t('why_not_in')}))));
  if (held.length) parts.push(make('h3', {}, t('missing_held')), make('p', {class: 'quiet'}, t('missing_held_hint')), ...groups(held));
  box.replaceChildren(...parts.length ? parts : [make('p', {}, t('missing_none'))]);
  for (const d of box.querySelectorAll('details')) d.open = open.has(d.dataset.key);
}
