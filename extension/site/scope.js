// Which addresses belong to the site and are worth opening, and whether a page is really the one that was asked for.
// Nothing here talks to the browser.
//
//   const where = new Scope(start, {subdomains})
//       where.inside(address)      part of this site?              where.sameOwner(address)   the site, or another part of its name
//       where.addHost(address)     this name is the site too       where.learn(address), where.extra(address)
//                                  why an address of a filtered or sorted list is not worth opening, or ''
//   tidyAddress(address, base)     as it is put on the list, or '' when it is not one of the web
//   family(address)                the address without its numbers: pages that are probably made the same way
//   looksLikeFile(address)         'documents', 'videos', 'audio', 'stream', 'small' or ''
//   retryAfter(text)               seconds, or null
//   whatIsWrong(seen, address, nowAt, status) -> null or {kind, why}
//       kind: "sign-in", "robot", "busy", "missing", "refused" or "error". seen: {title, heading, words, password}
import {downloadish, fileKind} from './gate.js';

const PAGE_PARAM = /^(?:page|p|pg|paged|page_?(?:no|num|number|index)|offset|start|skip|cursor|after|currentpage)$/i;
const SORT_PARAM = /^(?:sort|sort_?by|order|order_?by|dir|direction|sort_?(?:order|dir)|per_?page|page_?size|limit|display|view_?as)$/i;
const SHOWN = /^(?:per_?page|page_?size|limit)/i;
const NO_MATTER = /^(?:utm_\w+|fbclid|gclid|mc_[ce]id|ref|referrer|igshid|_ga)$/i;
const DATE_AT_END = /(?:19|20)\d\d[-/.]?(?:0?[1-9]|1[0-2])(?:[-/.]?(?:0?[1-9]|[12]\d|3[01]))?\/?$/;
const FILE_EXT = /\.(?:txt|csv|tsv|json|xml|ics|vcf|vtt|srt|png|jpe?g|gif|webp|avif|svg|bmp|tiff?|ico|heic|woff2?|ttf|js|css|md|log)$/i;
const TWO_PART = new Set(['co', 'com', 'org', 'net', 'ac', 'gov', 'edu', 'sch', 'ltd', 'me', 'or', 'ne', 'go', 'k12']);
const MOST_DATES = 24;                             // of one calendar whose pages have a date in their address

const url = address => { try { return new URL(address); } catch (e) { return null; } };

// The part of a host name that one owner has: 'www.shop.co.uk' -> 'shop.co.uk'.
export function siteOf(host) {
  host = (host || '').toLowerCase().replace(/\.+$/, '');
  const p = host.split('.');
  if (p.length < 3 || /^[\d.]+$|:/.test(host)) return host;
  return p.slice(p[p.length - 1].length === 2 && TWO_PART.has(p[p.length - 2]) ? -3 : -2).join('.');
}

export function tidyAddress(address, base) {
  let u;
  try { u = new URL(String(address || '').trim(), base || undefined); } catch (e) { return ''; }
  if (!/^https?:$/.test(u.protocol) || u.href.length > 4000) return '';
  u.username = u.password = '';
  if (!/^#[/!]/.test(u.hash)) u.hash = '';
  return u.href.replace(/#$/, '');
}

export function family(address) {
  const u = url(address);
  if (!u) return address;
  const path = u.pathname.split('/').map(s => /^(?:\d+|[0-9a-f-]{16,}|\w*\d{3,}\w*)$/.test(s) ? '0' : s.replace(/\d+/g, '0')).join('/'), names = [...new Set(u.searchParams.keys())].sort();
  return u.host + path + (names.length ? '?' + names.join('&') : '') + (u.hash ? '#' + u.hash.slice(1).replace(/\d+/g, '0') : '');
}

export function looksLikeFile(address) {
  const u = url(address);
  return !u ? '' : fileKind(address) || (FILE_EXT.test(u.pathname) ? 'small' : downloadish(address, false) ? 'documents' : '');
}

export function retryAfter(value) {
  value = String(value || '').trim();
  if (/^\d+(\.\d+)?$/.test(value)) return Number(value);
  const at = value ? Date.parse(value) : NaN;
  return Number.isNaN(at) ? null : Math.max(0, (at - Date.now()) / 1000);
}

export class Scope {
  constructor(start, {subdomains = false} = {}) {
    this.hosts = new Set(); this.subdomains = subdomains; this.seen = new Map(); this.dates = new Map();
    this.addHost(start);
  }

  addHost(address) {
    const h = url(address)?.hostname || '';
    if (!h) return;
    this.hosts.add(h);
    if (h.includes('.') && !/^[\d.]+$/.test(h)) this.hosts.add(h.startsWith('www.') ? h.slice(4) : 'www.' + h);
    this.sites = new Set([...this.hosts].map(siteOf));
  }

  sameOwner(address) { return this.sites.has(siteOf(url(address)?.hostname)); }
  inside(address) { return this.hosts.has(url(address)?.hostname) || this.subdomains && this.sameOwner(address); }

  split(address) {
    const u = url(address), pairs = new Map();
    for (const [k, v] of u.searchParams) if (!NO_MATTER.test(k)) pairs.set(k + '=' + v, [k, v]);
    return {place: u.host + u.pathname, path: u.pathname, pairs, name: [...pairs.keys()].sort().join('&')};
  }

  learn(address) {
    const s = this.split(address), known = this.seen.get(s.place) || this.seen.set(s.place, new Map()).get(s.place);
    known.set(s.name, s.pairs);
  }

  // Lists are followed to their end in their own order, and each single filter is opened once. Everything else would be
  // the same things again in another order.
  extra(address) {
    const s = this.split(address), known = this.seen.get(s.place) || new Map(), all = [...s.pairs.values()];
    if (all.length && known.size > 1) {
      const sort = all.filter(([k, v]) => SORT_PARAM.test(k) && !/^\d+$/.test(v) || SHOWN.test(k)), rest1 = all.filter(x => !sort.includes(x));
      if (sort.length && known.has(rest1.map(([k, v]) => k + '=' + v).sort().join('&'))) return 'the same list, only sorted or shown in another way';
      const pages = all.filter(([k]) => PAGE_PARAM.test(k)), rest = rest1.filter(x => !pages.includes(x));
      if (known.has('') && rest.length) {
        const names = new Set(rest.map(([k]) => k)), alone = new Set([...known.values()].filter(m => m.size && new Set([...m.values()].map(([k]) => k)).size === 1).map(m => [...m.values()][0][0]).filter(k => names.has(k)));
        if (names.size > 1 && alone.size > 1) return 'several filters at once';
        const values = new Set([...known.values()].flatMap(m => [...m].filter(([, [k]]) => names.has(k)).map(([x]) => x)));
        if (pages.length && alone.size === names.size && values.size > 1 && !pages.every(([, v]) => ['0', '1', ''].includes(v))) return 'further pages of a filtered list';
      }
    }
    if (DATE_AT_END.test(s.path) || all.some(([, v]) => DATE_AT_END.test(v))) {
      const key = s.place.replace(DATE_AT_END, '') + '?' + all.map(([k]) => k).sort().join('&'), dates = this.dates.get(key) || this.dates.set(key, new Set()).get(key);
      if (!dates.has(address) && dates.size >= MOST_DATES) return 'a calendar without an end';
      dates.add(address);
    }
    return '';
  }
}

// ---------------------------------------------------------------- is this the page that was asked for?

const SIGN_IN_ADDRESS = /\/(?:log-?in|sign-?in|users\/sign_in|session\/new|wp-login\.php|sso|account\/login|auth\/login)(?:[/.?]|$)/i;
const EXPIRED = new RegExp('(?:session|sign-?in|login|log-?in) (?:has |is |was )?(?:now )?(?:expired|timed out|ended|no longer valid)|expired session|' +
  '(?:have|has) been (?:signed|logged) (?:out|off)|(?:please |must |need to |have to )(?:sign|log) ?in(?: again| to (?:continue|view|see|access|go on))|not (?:signed|logged) in|' +
  'sitzung ist abgelaufen|session a expir|sesi[oó]n ha (?:expirado|caducado)|sessie is verlopen', 'i');
const MISSING = /\b404\b|\bnot found\b|page (?:does ?n.t|does not) exist|no longer (?:available|exists)|(?:could ?n.t|could not|cannot|can.t) find (?:that|this|the|your) page|page (?:is )?(?:unavailable|missing)|nothing (?:was )?found here|seite nicht gefunden|page introuvable|p[aá]gina no encontrada|pagina niet gevonden/i;
const REFUSED = /\b403\b|access (?:is )?denied|forbidden|not authori[sz]ed|(?:do not|don.t) have (?:permission|access)|not allowed to (?:view|see|open)/i;
const BROKEN = /\b50[0-4]\b|internal server error|something went wrong|service (?:is )?unavailable|technical (?:difficulties|problem|error)|unexpected error|(?:try|come) (?:again|back) later|bad gateway/i;
const ROBOT = /are you (?:a )?(?:human|robot)|verify (?:that )?you are human|unusual traffic|checking your browser|captcha/i;

export const isDoor = address => { const u = url(address); return !!u && SIGN_IN_ADDRESS.test(u.pathname + u.search); };

// A site often says "that didn't work" with an ordinary answer. Only short pages, and what stands in the title or the
// heading, count: a long article may be about error messages.
export function whatIsWrong(seen, address, nowAt, status = 0) {
  const s = {title: '', heading: '', words: '', password: false, ...seen}, head = `${s.title} | ${s.heading}`, n = s.words.length, short = n < 700 ? s.words : '', wrong = (kind, why) => ({kind, why});
  if (status === 401) return wrong('sign-in', 'The site asks to sign in.');
  if (isDoor(nowAt) && !isDoor(address)) return wrong('sign-in', 'The site sent us to its sign-in page.');
  if (ROBOT.test(head) || n < 400 && ROBOT.test(short)) return wrong('robot', 'The site wants to check that a person is there. Open this page yourself while CEREBRO is saving what you look at.');
  if (status === 429 || status === 503) return wrong('busy', 'The site was too busy.');
  if (status === 404 || status === 410) return wrong('missing', 'The site has no such page.');
  if (status === 403) return wrong('refused', 'Your account may not open this page.');
  if (status >= 500) return wrong('error', `The site had a problem of its own with this page (${status}).`);
  if (status >= 400) return wrong('refused', `The site did not give this page (${status}).`);
  if (!isDoor(address)) {
    if (s.password && n < 1500 && (short || EXPIRED.test(head))) return wrong('sign-in', 'The site shows its sign-in form instead of the page.');
    if (EXPIRED.test(head) || n < 400 && EXPIRED.test(short)) return wrong('sign-in', 'The site says that you are no longer signed in.');
  }
  if (n < 1500) {
    if (MISSING.test(head)) return wrong('missing', 'The site says there is no such page.');
    if (REFUSED.test(head)) return wrong('refused', 'The site says your account may not open this page.');
    if (BROKEN.test(head) && short) return wrong('error', 'The site says that something went wrong with this page.');
  }
  return null;
}
