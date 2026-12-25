// The words on the screens, all from _locales, and amounts written the way the person's language does.
export const t = (name, ...values) => chrome.i18n.getMessage(name, values.map(String)) || name;

const language = chrome.i18n.getUILanguage();
const plural = new Intl.PluralRules(language), number = new Intl.NumberFormat(language);
export const count = n => number.format(n);
// many('pages', 3) -> "3 pages". A language with more forms than two adds pages_few and so on.
export const many = (name, n) => chrome.i18n.getMessage(`${name}_${plural.select(n)}`, [count(n)]) || t(name + '_other', count(n));

export function size(bytes) {
  const [unit, by] = bytes >= 999.5e6 ? ['gigabyte', 1e9] : bytes >= 999.5e3 ? ['megabyte', 1e6] : ['kilobyte', 1e3], n = bytes / by;
  return new Intl.NumberFormat(language, {style: 'unit', unit, maximumFractionDigits: n < 10 && by > 1e3 ? 1 : 0}).format(bytes && by === 1e3 ? Math.max(1, n) : n);
}

const day = new Intl.DateTimeFormat(language, {dateStyle: 'medium', timeStyle: 'short'});
export const when = time => day.format(new Date(time));

export const host = address => { try { return new URL(address).host; } catch (e) { return ''; } };
// An address as people say it: without http, and not endless.
export function short(address, most = 90) {
  let out = address;
  try { const u = new URL(address); out = u.host + (u.pathname === '/' && !u.search ? '' : u.pathname) + u.search + (/^#[/!]/.test(u.hash) ? u.hash : ''); } catch (e) { /* not an address */ }
  try { out = decodeURI(out); } catch (e) { /* stays as it is */ }
  return out.length > most ? out.slice(0, most - 1) + '…' : out;
}

export function fillWords(root = document) {
  for (const e of root.querySelectorAll('[data-t]')) e.textContent = t(e.dataset.t);
  for (const e of root.querySelectorAll('[data-t-label]')) e.setAttribute('aria-label', t(e.dataset.tLabel));
  document.documentElement.lang = language;
  document.documentElement.dir = chrome.i18n.getMessage('@@bidi_dir');
}

// make('p', {class: 'quiet', on: {click}}, 'text', element, ...)
export function make(tag, how = {}, ...inside) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(how)) {
    if (k === 'on') for (const [name, work] of Object.entries(v)) e.addEventListener(name, work);
    else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? '' : v);
  }
  e.append(...inside.flat().filter(x => x || x === 0));
  return e;
}
