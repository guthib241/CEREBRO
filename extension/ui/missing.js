// The list of what was not saved, in plain words and sorted by the reason.
import {count, make, many, short, t} from './words.js';

// The parts write their reasons in English. Here each gets its words from _locales; one that is not known here is shown as it was written.
// The third value is where it belongs, when that is not what "held" says: "limit" for what was not reached.
const REASONS = [
  [/number of pages you chose/i, 'why_limit_pages', 'limit'], [/size you chose/i, 'why_limit_size', 'limit'], [/further from the start/i, 'why_far', 'limit'], [/ended the saving before/i, 'why_stopped', 'limit'],
  [/^Needs the live site: "(.*?)" was not pressed/i, 'why_not_pressed'], [/^(.+?): .*(without an end|still go on|not tried|very many|stopped going down|than CEREBRO follows|seconds came)/i, 'why_endless', 'limit'], [/^Not opened, because/i, 'why_not_opened'],
  [/sent a file to/i, 'why_sends'], [/did not give the file/i, 'why_no_file', 'lost'], [/sign[- ]in for this page|asks to sign in|sign-in (page|form)|no longer signed in/i, 'why_sign_in'], [/a person is there/i, 'why_robot'], [/too busy|left alone for a while/i, 'why_too_busy'],
  [/no such page/i, 'why_no_page'], [/account may not open/i, 'why_not_yours'], [/problem of its own|something went wrong with this page|did not give this page|sent no page|could not be opened/i, 'why_site_trouble'], [/page stopped working|stop working on it/i, 'why_page_stopped'],
  [/was damaged/i, 'why_damaged'], [/your list for this site/i, 'why_list'],
  [/did not answer/i, 'why_no_answer'], [/broke off|stopped in the middle|saved whole/i, 'why_broken_off'], [/too big or too unusual/i, 'why_too_odd'],
  [/could not be read/i, 'why_unread'], [/moved on before/i, 'why_moved_on'], [/answer could not be saved/i, 'why_not_kept'],
  [/sign(ed)? you out/i, 'why_out'], [/part of signing in/i, 'why_signing'], [/would have (reported or )?changed/i, 'why_changes'], [/(might|may) (have )?change/i, 'why_may_change'],
  [/told the site what you did|report to the site/i, 'why_tells'], [/on leaving a page/i, 'why_leaving'], [/nobody could tell|nothing showed/i, 'why_unsure'], [/not needed to show/i, 'why_not_needed'], [/safety check/i, 'why_check_failed'],
];
function why(x) {
  for (const [about, name, where] of REASONS) { const got = about.exec(x.reason); if (got) return {...x, why: t(name), where: where || (x.held ? 'held' : 'lost'), label: got[1] && /not_pressed|endless/.test(name) ? got[1] : ''}; }
  return {...x, why: x.reason, where: x.held ? 'held' : 'lost', label: ''};
}

const MOST = 200;

function groups(list) {
  const by = new Map();
  for (const x of list) by.set(x.why, [...by.get(x.why) || [], x]);
  return [...by].sort((a, b) => b[1].length - a[1].length).map(([reason, all]) => make('details', {'data-key': reason},
    make('summary', {}, make('span', {}, reason), make('small', {}, many('things', all.length))),
    make('ul', {}, all.slice(0, MOST).map(x => make('li', {title: x.address}, x.label || short(x.address),
      make('small', {}, [x.page && (x.label || x.page !== x.address) && t('on_page', short(x.page, 60)), x.times > 1 && t('times', count(x.times))].filter(Boolean).join(', ')))),
    all.length > MOST && make('li', {}, t('and_more', count(all.length - MOST))))));
}

// How many things are missing that should be there. A link of the website that leads nowhere is not one of them.
export const lostOf = list => list.map(why).filter(x => x.where === 'lost' && x.why !== t('why_no_page')).length;

// list: from core.notSaved. asked: what an open copy, or one opened before, did not have. open: it is open now, and the screen has its own title for that.
export function drawMissing(box, list, asked = [], open_now = false) {
  const now = JSON.stringify([list, asked]);
  if (box.dataset.now === String(now.length) + now.slice(-300)) return;
  box.dataset.now = String(now.length) + now.slice(-300);
  const open = new Set([...box.querySelectorAll('details[open]')].map(d => d.dataset.key));
  const all = list.map(why), [lost, limit, held] = ['lost', 'limit', 'held'].map(w => all.filter(x => x.where === w)), parts = [];
  if (lost.length) parts.push(make('h3', {}, t('missing_lost')), ...groups(lost));
  if (asked.length) parts.push(!open_now && make('h3', {}, t('missing_asked')), make('p', {class: 'quiet'}, t('missing_asked_hint')), ...groups(asked.map(x => ({...x, why: t('why_not_in')}))));
  if (limit.length) parts.push(make('h3', {}, t('missing_limit')), make('p', {class: 'quiet'}, t('missing_limit_hint')), ...groups(limit));
  if (held.length) parts.push(make('h3', {}, t('missing_held')), make('p', {class: 'quiet'}, t('missing_held_hint')), ...groups(held));
  box.replaceChildren(...parts.length ? parts.filter(Boolean) : [make('p', {}, t('missing_none'))]);
  for (const d of box.querySelectorAll('details')) d.open = open.has(d.dataset.key);
}
