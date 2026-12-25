// "Open my copy", without any other program. Every request of the tab, its frames and its workers is answered from the
// copy, at the site's own addresses, before it can leave. What is not in the copy is refused and listed. Nothing goes
// to the real site, and what the person has open or keeps on the real site is not touched (see ownStorage in inpage.js).
//
//   const r = new Replay({copy, nearest, changed})     nearest (true): when an answer was saved several times with different
//                                                      contents, give the first one and list it, instead of refusing
//   await r.ready()                                    read what is needed from the copy first
//   const tab = await r.take(tabId)                    from now on the tab gets everything from the copy
//   await r.fill(tab)                                  put the site's databases back (once, before the first page)
//   await send(tab.top, 'Page.navigate', {url})        r.startFor(address) says which page to begin with
//   r.summary()     {answered, missing, held, quiet, approximate, failed}     numbers
//   r.lists         the same names -> [{method, address, page, type, what, why, times}]
//        missing   asked for and not in the copy (what: page, picture, data, connection or file)
//        held      the safety rules had stopped it while saving        failed   the real site gave no answer either
//        quiet     counting and advertising; got an empty answer        approximate   answered with a similar one
//   r.hosts         names of the sites in the copy
//   r.kept          [[address of the tab, address]] where the copy left databases; r.sweep(tab) takes them away
import {fromBase64, toBase64, utf8} from './bytes.js';
import {bodyOf, mayI, one, reply, send, soft, Tab, web, within} from './tab.js';
import {canonicalKey, pageName, variantOf} from './key.js';
import {kindOf} from './capture.js';
import {environment, fillDatabases, forget, inject, noServiceWorker, ownStorage, playSockets, setClock, sharedAsOwn, speak, staysHere} from './inpage.js';

const BLANK = '/__cerebro_blank';
const PIECE = 4 << 20;                             // of a film
const BIGGEST = 64 << 20;                          // the browser takes no bigger answer at once
const NOT_SENT = new Set(['content-encoding', 'content-length', 'transfer-encoding', 'connection', 'keep-alive', 'trailer', 'upgrade', 'alt-svc', 'strict-transport-security', 'public-key-pins',
  'nel', 'report-to', 'reporting-endpoints', 'speculation-rules', 'set-cookie', 'set-cookie2', 'clear-site-data', 'content-range', 'accept-ranges']);

// Counting and advertising services: nothing the person sees depends on them. As in anysite/replay_core.py.
const STATISTICS = new RegExp('(^|\\.)(google-analytics|googletagmanager|googleadservices|googlesyndication|doubleclick|analytics|hotjar|segment|' +
  'mixpanel|amplitude|fullstory|clarity|newrelic|nr-data|sentry|bugsnag|datadoghq|browser-intake-datadoghq|heapanalytics|' +
  'heap|matomo|plausible|scorecardresearch|quantserve|criteo|taboola|outbrain|adsrvr|adnxs|rubiconproject|pubmatic|' +
  'optimizely|crazyegg|mouseflow|posthog|rollbar|logrocket|chartbeat|parsely|permutive|onetrust|cookielaw|bat\\.bing|' +
  'px\\.ads\\.linkedin|snap\\.licdn|connect\\.facebook)\\.(com|net|io|org|eu|ms|co)$', 'i');
const STATISTICS_PATH = /\/(collect|beacon|pixel|telemetry|analytics|heartbeat|metrics|rum|csp-report|log-?events?)(\/|$|\?|\.)/i;

export function whatIsMissing(method, address, type, headers = {}) {
  const purpose = (headers['sec-purpose'] || '') + (headers.purpose || '') + (headers['x-moz'] || '');
  let u;
  try { u = new URL(address); } catch (e) { u = {hostname: '', pathname: ''}; }
  if (['ping', 'beacon', 'prefetch', 'preflight'].includes(type) || purpose.includes('prefetch')) return 'quiet';
  if (type === 'document') return 'page';
  if (STATISTICS.test(u.hostname) || ['fetch', 'xhr', 'image', 'other'].includes(type) && STATISTICS_PATH.test(u.pathname) || u.pathname.endsWith('/favicon.ico')) return 'quiet';
  if (type === 'image') return 'picture';
  return ['fetch', 'xhr', 'eventsource'].includes(type) || !['GET', 'HEAD'].includes(method) ? 'data' : 'file';
}

const html = s => s.replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`);
const screen = (title, inside) => `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>${title}</title>
<style>body{font:17px/1.5 system-ui,sans-serif;max-width:34em;margin:12vh auto;padding:0 1.5em;color:#222}code{background:#f2f2f2;padding:.1em .3em;overflow-wrap:anywhere}
a{color:#1a5fb4}@media(prefers-color-scheme:dark){body{background:#181818;color:#ddd}code{background:#333}a{color:#8ab4f8}}</style><h1>${title}</h1>${inside}`;
const notSaved = address => screen('This page is not in your copy', `<p>It was not saved, so there is nothing to show here. Nothing was sent to the real site.</p><p><a href="javascript:history.back()">Go back</a></p><p><code>${html(address)}</code></p>`);

// A file too big to hand over at once: this page fetches it from the copy in pieces and puts it together.
const bigFile = (size, name) => screen('This file is in your copy', `<p id="p">It is big (${Math.round(size / 1e6)} MB). <a id="a" href="#">Take it from the copy</a></p><script>
document.getElementById('a').onclick = async e => {
  if (e.target.dataset.ready) return;
  e.preventDefault();
  const p = document.getElementById('p'), parts = [], size = ${size}, step = 32 << 20;
  try {
    for (let at = 0; at < size; at += step) {
      p.textContent = 'Working on it... ' + Math.round(100 * at / size) + '%';
      const r = await fetch(location.href, {headers: {range: 'bytes=' + at + '-' + (Math.min(at + step, size) - 1)}});
      if (r.status !== 206) throw 0;
      parts.push(await r.blob());
    }
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob(parts)); a.download = ${JSON.stringify(name).replace(/</g, '\\u003c')}; a.textContent = 'Put it in your downloads folder'; a.dataset.ready = 1;
    p.replaceChildren(a); a.click();
  } catch (x) { p.textContent = 'It could not be put together. There may be too little room on this computer.'; }
};</script>`);

export class Replay {
  constructor({copy, nearest = true, changed = () => 0}) {
    this.copy = copy; this.nearest = nearest; this.changed = changed; this.closed = false;
    this.bindings = ['__cbSay']; this.patterns = [{urlPattern: '*', requestStage: 'Request'}];
    this.tabs = new Map(); this.asked = new Map(); this.visit = new Map(); this.talks = new Map(); this.here = null;
    this.lists = {missing: [], held: [], quiet: [], approximate: [], failed: []}; this.answered = 0;
    this.mark = 'cerebro-' + crypto.randomUUID().slice(0, 8) + '|'; this.kept = []; this.opened = Date.now();
    this.jar = {seq: 0, cookies: []}; this.scripts = new Map();
  }

  async ready() {
    const r = await this.copy.info(), state = r.storage || {};
    this.environment = r.environment || {}; this.at = this.environment.capture_time || r.created;
    this.pages = await this.copy.pages(); this.start = r.start;
    this.jar.cookies = (state.cookies || []).filter(c => !c.httpOnly).map(c => ({name: c.name, value: c.value, domain: c.domain.replace(/^\./, ''), host: !c.domain.startsWith('.'), path: c.path || '/', secure: !!c.secure}));
    this.origins = (state.origins || []).filter(o => web(o.origin));
    this.databases = this.origins.filter(o => o.indexedDB && o.indexedDB.length);
    const have = {}, spot = o => have[o] ??= {local: [], session: []};
    for (const o of this.origins) spot(o.origin).local = o.localStorage || [];
    for (const [o, x] of Object.entries(state.sessionStorage || {})) spot(o).session = Object.entries(x).map(([name, value]) => ({name, value}));
    let worker = false;
    this.hosts = new Set(); this.documents = new Map();
    for await (const x of this.copy.each()) {
      if (x.source === 'worker') worker = true;
      if (x.type !== 'document' || !web(x.address)) continue;
      const u = new URL(x.address);
      this.hosts.add(u.hostname);
      if (x.status === 200 && x.page === pageName(x.address)) { if (!this.documents.has(u.origin)) this.documents.set(u.origin, new Set()); this.documents.get(u.origin).add(x.body); }
    }
    const clock = inject(setClock, this.at, this.opened);
    this.before = inject(speak);
    this.after = inject(function (have) { const h = have[self.origin] || {}; if (self.__cbFill) self.__cbFill(h); }, have) + inject(sharedAsOwn) + clock + inject(noServiceWorker, worker) + inject(staysHere) + inject(playSockets);
    this.workerAfter = inject(sharedAsOwn) + clock + inject(staysHere) + inject(playSockets);
    return this;
  }

  storageScript() { return inject(ownStorage, this.mark, this.jar); }
  get pageScript() { return this.before + this.storageScript() + this.after; }
  get workerScript() { return this.before + this.storageScript() + this.workerAfter; }

  // The page to show first: the one asked for when it is in the copy, else the one the saving began with.
  startFor(wanted = '') {
    const name = wanted && pageName(wanted);
    if (name && (this.pages.some(p => p.address === name) || this.documentHas(name))) return wanted;
    if (this.start) return this.start;
    for (const how of ['start', 'person', 'link', '']) for (const p of this.pages) if (!how || p.how === how) return p.address;
    throw new Error('There is no saved page in this copy yet.');
  }

  documentHas(name) { return this.entry(name) !== null; }

  // For an address the site's own script makes up (a "page" that was never loaded as one): the page that was really loaded
  // and then showed it. null when the site does not work that way.
  entry(address) {
    const name = pageName(address), row = this.pages.find(p => p.address === name && p.document && p.document !== name);
    if (row) return row.document;
    let u;
    try { u = new URL(address); } catch (e) { return null; }
    const routes = this.pages.filter(p => p.how === 'in-app' && p.document && p.address.toLowerCase().startsWith(u.origin + '/')), first = u.pathname.split('/').filter(Boolean)[0];
    if (!routes.length) return null;
    for (const r of routes) if (first && new URL(r.address).pathname.split('/').filter(Boolean)[0] === first) return r.document;
    return this.documents.get(u.origin)?.size === 1 ? routes[0].document : null;
  }

  setUp(q, kind) {
    q('Network.setBypassServiceWorker', {bypass: true});
    if (kind === 'page') q('Page.setPrerenderingAllowed', {isAllowed: false});
    const was = this.environment, now = this.here;
    if (!now) return;
    if (was.user_agent && was.user_agent !== now.user_agent || was.languages && String(was.languages) !== String(now.languages))
      q('Emulation.setUserAgentOverride', {userAgent: was.user_agent || now.user_agent, acceptLanguage: (was.languages || now.languages).join(',')});
    if (was.time_zone && was.time_zone !== now.time_zone) q('Emulation.setTimezoneOverride', {timezoneId: was.time_zone});
    if (was.language && was.language !== now.language) q('Emulation.setLocaleOverride', {locale: was.language});
    const media = [];
    if (was.colour_scheme && was.colour_scheme !== now.colour_scheme) media.push({name: 'prefers-color-scheme', value: was.colour_scheme});
    if (was.reduced_motion && was.reduced_motion !== now.reduced_motion) media.push({name: 'prefers-reduced-motion', value: was.reduced_motion});
    if (media.length) q('Emulation.setEmulatedMedia', {features: media});
    if (kind === 'page' && was.scale && was.scale !== now.scale) q('Emulation.setDeviceMetricsOverride', {width: 0, height: 0, deviceScaleFactor: was.scale, mobile: false});
  }

  async take(id) {
    const tab = new Tab(id, this);
    this.tabs.set(id, tab);
    try {
      await tab.attach();
      if (!this.here) {
        this.here = await tab.run(`(${environment})()`);
        if (this.here) await Promise.allSettled((() => { const all = []; this.setUp((m, p) => all.push(send(tab.top, m, p)), 'page'); return all; })());
      }
    } catch (e) { this.tabs.delete(id); await tab.detach(); throw e; }
    return tab;
  }

  // Databases belong to a site inside the site of the tab, so they are put back from frames on an empty page.
  async frames(tab, top, origins) {
    this.showing = origins.filter(o => o !== top);
    await tab.go(top + BLANK, {quiet: 100, most: 15000});
    return origins.map(o => [o, [...tab.contexts.values()].find(c => c.origin === o)]);
  }

  async inFrame(c, work, ms = 60000) {
    let timer;
    const r = await Promise.race([soft(send(c.where, 'Runtime.evaluate', {contextId: c.id, awaitPromise: true, returnByValue: true, expression: work})), new Promise(y => { timer = setTimeout(y, ms, null); })]);
    clearTimeout(timer);
    return r && !r.exceptionDetails ? r.result.value : null;
  }

  async fill(tab, start = this.startFor()) {
    if (!this.databases.length) return;
    const top = new URL(start).origin;
    for (const [o, c] of await this.frames(tab, top, this.databases.map(x => x.origin))) {
      const done = c && await this.inFrame(c, `(${fillDatabases})(${JSON.stringify(this.databases.find(x => x.origin === o).indexedDB)})`);
      this.keptAt(top, o);
      if (done !== 'filled') this.list('missing', 'GET', o + '/', start, 'other', 'data', 'What the site kept in the browser could not be put back whole.');
    }
  }

  keptAt(top, origin) {
    if (this.kept.some(([a, b]) => a === top && b === origin)) return;
    this.kept.push([top, origin]);
    this.changed('kept');
  }

  // Take the copy's databases away again, from a tab of this copy.
  async sweep(tab) {
    const byTop = new Map();
    for (const [top, o] of this.kept) byTop.set(top, [...(byTop.get(top) || []), o]);
    for (const [top, all] of byTop) for (const [, c] of await this.frames(tab, top, all)) if (c) await this.inFrame(c, `(${forget})(${JSON.stringify(this.mark)})`, 10000);
    this.kept = [];
  }

  // ---------------------------------------------------------------- requests
  async request(tab, where, e) {
    const r = e.request;
    if (/^(data|blob|about|filesystem):/i.test(r.url)) return send(where, 'Fetch.continueRequest', {requestId: e.requestId});
    if (!web(r.url) || this.closed) return tab.refuse(where, e);
    const u = new URL(r.url), low = {}, nav = e.resourceType === 'Document', main = nav && (!e.frameId || e.frameId === tab.mainFrame);
    if (u.pathname === BLANK) return tab.answer(where, e, 200, [{name: 'content-type', value: 'text/html'}],
      toBase64(utf8('<!doctype html><title>CEREBRO</title>' + (main ? (this.showing || []).map(o => `<iframe src="${html(o + BLANK)}" hidden></iframe>`).join('') : ''))));
    for (const k in r.headers) low[k.toLowerCase()] = r.headers[k];
    if (mayI(e)) return tab.answer(where, e, 204, [['access-control-allow-origin', low.origin || '*'], ['access-control-allow-credentials', 'true'], ['access-control-allow-methods', low['access-control-request-method']],
      ['access-control-allow-headers', low['access-control-request-headers'] || '*'], ['access-control-allow-private-network', 'true']].map(([name, value]) => ({name, value})));
    if (main) this.visit.set(tab.id, (this.visit.get(tab.id) || 0) + 1);
    // While a page is being opened the browser may keep this waiting, so it is not waited for very long.
    if (nav) await within(this.scripts.get(`${tab.id} ${where.sessionId || ''}`)?.done, 250);
    const body = r.hasPostData || r.postData || r.postDataEntries ? await bodyOf(where, e, fromBase64) : null;
    const a = await this.answerTo({method: r.method, address: r.url, headers: low, body, type: kindOf(e.resourceType), page: main ? r.url : tab.url || r.url, tab: tab.id});
    if (!a) return tab.refuse(where, e);
    // A cookie that comes with a page has to be there when its first script runs: it travels in a header that the page can read.
    if (this.takeCookies(r.url, a.headers) && nav) (a.own ||= []).push(['server-timing', `cbjar;desc="${toBase64(utf8(JSON.stringify(this.jar)))}"`]);
    const lines = a.headers.filter(([k, v]) => !NOT_SENT.has(k.toLowerCase()) && !/[\r\n\0]/.test(v)).map(([name, value]) => ({name, value})).concat((a.own || []).map(([name, value]) => ({name, value})));
    return tab.answer(where, e, a.status, lines, a.bytes && a.bytes.length ? toBase64(a.bytes) : '');
  }

  // {status, headers, bytes, own (headers of ours)}, or null: refuse it.
  async answerTo({method, address, headers, body, type, page, tab}) {
    method = method.toUpperCase();
    const contentType = headers['content-type'] || '', document = type ? type === 'document' : null, times = `${tab} ${this.visit.get(tab) || 0} ${canonicalKey(method, address, body, contentType)}`;
    const nth = headers.range ? 0 : this.asked.get(times) || 0, about = [method, address, page, type];
    this.asked.set(times, nth + 1);
    let got = await this.copy.find({method, address, body, contentType, page, nth, document, variant: variantOf(headers), nearest: this.nearest}), x = got.exchange;
    if (!x && document && method === 'GET') {
      const entry = this.entry(address);
      if (entry) x = (got = await this.copy.find({address: entry, document: true, nearest: this.nearest})).exchange;
    }
    if (!x) return this.missed(method, address, headers, body, type, page);
    if (!x.status || x.body_state === 'failed') { this.list('failed', ...about, 'failed', 'The real site did not answer this either.'); return null; }
    this.answered++;
    if (got.rung === 'nearest') this.list('approximate', ...about, 'approximate', 'Answered with a similar one.');
    this.changed('answered');
    if (type === 'eventsource' && nth) return {status: 204, headers: []};                   // it was played already: stop asking again
    const has = x.body && method !== 'HEAD' && ![204, 205, 304].includes(x.status) && !(x.status >= 300 && x.status < 400);
    if (!has) return {status: x.status, headers: x.headers};
    if (x.status === 200 && headers.range) return this.part(x, headers.range, type === 'media');
    if (x.size > BIGGEST) {
      if (document) return {status: 200, headers: [], own: [['content-type', 'text/html; charset=utf-8']], bytes: utf8(bigFile(x.size, nameOf(x)))};
      if (type === 'media') return this.part(x, 'bytes=0-', true);
      this.list('missing', ...about, 'file', 'This is in the copy, but too big for a page to get in one piece.');
      return null;
    }
    return {status: x.status, headers: x.headers, own: x.status === 200 && method === 'GET' ? [['accept-ranges', 'bytes']] : [], bytes: await this.copy.readBody(x.body)};
  }

  async part(x, wants, media) {
    const m = /^\s*bytes=(\d*)-(\d*)\s*$/.exec(wants), size = x.size;
    if (!m || !m[1] && !m[2]) return size > BIGGEST ? null : {status: 200, headers: x.headers, own: [['accept-ranges', 'bytes']], bytes: await this.copy.readBody(x.body)};
    let from = m[1] ? Number(m[1]) : Math.max(0, size - Number(m[2])), to = m[1] && m[2] ? Math.min(Number(m[2]) + 1, size) : size;
    to = Math.min(to, from + (media ? PIECE : BIGGEST));                                     // a player asks again for the next piece
    if (from >= size || to <= from) return {status: 416, headers: [], own: [['content-range', `bytes */${size}`]]};
    return {status: 206, headers: x.headers, own: [['accept-ranges', 'bytes'], ['content-range', `bytes ${from}-${to - 1}/${size}`]], bytes: await this.copy.readBody(x.body, from, to)};
  }

  async missed(method, address, headers, body, type, page) {
    const what = whatIsMissing(method, address, type, headers);
    const empty = {status: 204, headers: [], own: [['access-control-allow-origin', headers.origin || '*'], ['access-control-allow-credentials', 'true']]};
    const was = await this.copy.wasRefused({method, address, body, contentType: headers['content-type'] || ''});
    if (was) {
      this.list('held', method, address, page, type, what, 'The safety rules had stopped this while saving, because it might have changed something on the site.');
      return was.status ? {...empty, status: was.status} : null;
    }
    if (what === 'quiet') {
      this.list('quiet', method, address, page, type, what, '');
      return empty;
    }
    this.list('missing', method, address, page, type, what, 'This is not in the copy.');
    return what === 'page' ? {status: 404, headers: [], own: [['content-type', 'text/html; charset=utf-8'], ['x-cerebro', 'not-saved']], bytes: utf8(notSaved(address))} : null;
  }

  list(where, method, address, page, type, what, why) {
    const all = this.lists[where], was = all.find(m => m.method === method && m.address === address && m.why === why);
    if (was) was.times++;
    else if (all.length < 5000) all.push({method, address, page, type, what, why, times: 1});
    this.changed(where);
  }

  summary() { return {answered: this.answered, ...Object.fromEntries(Object.entries(this.lists).map(([k, v]) => [k, v.length]))}; }

  // Something went wrong while answering: it is refused, never let through.
  async trouble(tab, where, e, err) {
    await soft(tab.refuse(where, e));
    if (tab.closed || /Invalid InterceptionId|not attached|No tab|closed|Session with given id/i.test(err.message)) return;
    console.warn('CEREBRO:', e.request.url, err);
    this.list('missing', e.request.method, e.request.url, tab.url, kindOf(e.resourceType), 'file', 'The copy could not give this: ' + err.message);
  }

  // ---------------------------------------------------------------- cookies of the copy
  now() { return this.at + Math.min(Date.now() - this.opened, 900000); }

  takeCookies(address, headers) {
    const u = new URL(address), host = u.hostname;
    let changed = false;
    for (const [k, v] of headers) if (k.toLowerCase() === 'set-cookie') for (const line of v.split('\n')) {
      const [first, ...rest] = line.split(';'), at = first.indexOf('='), c = {name: at < 0 ? '' : first.slice(0, at).trim(), value: first.slice(at + 1).trim(), domain: host, host: true, secure: false, path: u.pathname.replace(/\/[^/]*$/, '') || '/'};
      let gone = false, hidden = false, bad = false;
      for (const a of rest) {
        const i = a.indexOf('='), n = (i < 0 ? a : a.slice(0, i)).trim().toLowerCase(), x = i < 0 ? '' : a.slice(i + 1).trim();
        if (n === 'httponly') hidden = true;
        if (n === 'secure') c.secure = true;
        if (n === 'path' && x.startsWith('/')) c.path = x;
        if (n === 'domain' && x) { const d = x.replace(/^\./, '').toLowerCase(); if (host !== d && !host.endsWith('.' + d)) bad = true; c.domain = d; c.host = false; }
        if (n === 'max-age' && /^-?\d+$/.test(x) && Number(x) <= 0) gone = true;
        if (n === 'expires' && Date.parse(x) <= this.at) gone = true;                         // other end dates never come on the copy
      }
      if (hidden || bad) continue;
      const was = this.jar.cookies.find(x => x.name === c.name && x.domain === c.domain && x.path === c.path);
      if (gone ? !was : was && was.value === c.value) continue;                               // nothing new
      this.jar.cookies = this.jar.cookies.filter(x => !(x.name === c.name && x.domain === c.domain && x.path === c.path)).concat(gone ? [] : [c]);
      changed = true;
    }
    if (changed) { this.jar.seq = Math.max(this.jar.seq + 1, this.now()); this.spread(); }
    return changed;
  }

  // Tell every open page of the copy about the cookies as they are now, and every page that comes next in these tabs.
  spread() {
    const code = `self.__cbJar && self.__cbJar(${JSON.stringify(this.jar)})`;
    for (const t of this.tabs.values()) {
      const all = new Map([['', t.top]]);
      for (const c of t.contexts.values()) { soft(send(c.where, 'Runtime.evaluate', {contextId: c.id, expression: code})); all.set(c.where.sessionId || '', c.where); }
      for (const [sid, where] of all) {
        const name = `${t.id} ${sid}`, was = this.scripts.get(name);
        const now = {done: soft(send(where, 'Page.addScriptToEvaluateOnNewDocument', {source: code + ';'})).then(r => { now.identifier = r && r.identifier; })};
        this.scripts.set(name, now);
        if (was) was.done.then(() => was.identifier && soft(send(where, 'Page.removeScriptToEvaluateOnNewDocument', {identifier: was.identifier})));
      }
    }
  }

  // ---------------------------------------------------------------- live connections, and news from the pages
  event(tab, where, name, e) {
    if (name !== 'Runtime.bindingCalled' || e.name !== '__cbSay') return;
    let m;
    try { m = JSON.parse(e.payload); } catch (x) { return; }
    if (m.what === 'kept') {
      const c = [...tab.contexts.values()].find(c => c.id === e.executionContextId && (c.where.sessionId || '') === (where.sessionId || ''));
      if (web(tab.url)) this.keptAt(new URL(tab.url).origin, c ? c.origin : new URL(tab.url).origin);
      return;
    }
    if (m.what === 'cookie' && m.cookie) {
      const c = m.cookie;
      this.jar.cookies = this.jar.cookies.filter(x => !(x.name === c.name && x.domain === c.domain && x.path === c.path)).concat(m.gone ? [] : [c]);
      this.jar.seq = Math.max(this.jar.seq + 1, Number(m.seq) || 0);
      return this.spread();
    }
    if (m.what !== 'open' && m.what !== 'say') return;
    const it = `self.__cbWS[${Number(m.id)}]`, key = `${tab.id} ${where.sessionId || ''} ${e.executionContextId} ${m.id}`;
    const push = d => reply(where, e.executionContextId, `${it}.__go('message', ${JSON.stringify(typeof d === 'string' ? {text: d} : {b64: toBase64(d)})})`);
    tab.talk = (tab.talk || Promise.resolve()).then(async () => {
      if (m.what === 'open') {
        const talk = await this.talkFor(m.url, tab.url);
        if (!talk) return reply(where, e.executionContextId, `${it}.__go('fail')`);
        this.talks.set(key, talk);
        await reply(where, e.executionContextId, `${it}.__go('open')`);
        for (const d of talk.opening()) await push(d);
        return;
      }
      const talk = this.talks.get(key), data = 'text' in m ? m.text : fromBase64(m.b64 || '');
      if (!talk) return;
      const out = talk.reply(data);
      if (!out) this.list('missing', 'SOCKET', talk.address, tab.url, 'websocket', 'connection', 'A message that was not sent while saving: ' + (typeof data === 'string' ? data.slice(0, 120) : data.length + ' bytes'));
      for (const d of out || []) await push(d);
    }).catch(err => console.warn('CEREBRO:', err));
  }

  async talkFor(address, page) {
    const all = await this.copy.sockets(address);
    if (!all.length) {
      const held = await this.copy.wasRefused({method: 'SOCKET', address});
      this.list(held ? 'held' : 'missing', 'SOCKET', address, page, 'websocket', 'connection', held ? 'The safety rules had stopped this while saving.' : 'This is not in the copy.');
      return null;
    }
    const mine = all.filter(s => s.page === pageName(page)), from = mine.length ? mine : all, key = 'socket ' + page + ' ' + address, n = this.asked.get(key) || 0;
    this.asked.set(key, n + 1); this.answered++;
    return new Talk(address, from[Math.min(n, from.length - 1)].frames, from.map(s => s.frames));
  }

  stop() { this.closed = true; }
}

function nameOf(x) {
  const m = /filename\*?=(?:UTF-8'')?"?([^";]+)/i.exec(one(x.headers, 'content-disposition')), safe = s => { try { return decodeURIComponent(s); } catch (e) { return s; } };
  return safe(m ? m[1] : new URL(x.address).pathname.split('/').pop() || 'file').replace(/[\\/:*?"<>|\0-\x1f]/g, '_');
}

// A saved live conversation. Each message of the page is looked up among the saved ones, and what the site sent after that one
// is sent again. Two messages are the same when they differ only in the time, or in a number the page made up for this message;
// the answer then gets the number that the page used now.
const MADE_UP = /^(id|_id|uuid|guid|nonce|seq|ref|cid|(req|request|msg|message|client|correlation|trace|call|tx)[_-]?(id|no|number|uuid)?)$/i;
const UUID = /^[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}$/i, TIME = /^1\d{9}(\d{3})?(\.\d+)?$|^\d{4}-\d\d-\d\dT\d\d:\d\d/;

// [[name, saved, now]] of what differs, or null when these are two different messages.
function differences(a, b, name = '') {
  if (a === b) return [];
  if (a && b && typeof a === 'object' && typeof b === 'object') {
    const ka = Object.keys(a), out = [];
    if (Array.isArray(a) !== Array.isArray(b) || ka.length !== Object.keys(b).length) return null;
    for (const k of ka) { const d = Object.hasOwn(b, k) ? differences(a[k], b[k], Array.isArray(a) ? name : k) : null; if (!d) return null; out.push(...d); }
    return out;
  }
  if (typeof a !== typeof b || typeof a !== 'string' && typeof a !== 'number') return null;
  const s = String(a), t = String(b);
  return MADE_UP.test(name) || UUID.test(s) && UUID.test(t) || TIME.test(s) && TIME.test(t) ? [[name, a, b]] : null;
}

const parsed = s => { try { return typeof s === 'string' && /^[[{]/.test(s) ? JSON.parse(s) : null; } catch (e) { return null; } };

export class Talk {
  constructor(address, frames, others = []) { this.address = address; this.frames = frames; this.others = others; this.used = new Set(); }

  static after(frames, i, changed = []) {
    const out = [], ids = changed.filter(([n, a]) => MADE_UP.test(n) || UUID.test(String(a)));
    const put = (v, name) => {
      if (Array.isArray(v)) return v.map(x => put(x, name));
      if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, put(x, k)]));
      const d = ids.find(([, a]) => a === v);
      return d && (MADE_UP.test(name) || UUID.test(String(v))) ? d[2] : v;
    };
    for (const [direction, data] of frames.slice(i)) {
      if (direction === 'out') break;
      const j = ids.length ? parsed(data) : null;
      out.push(j ? JSON.stringify(put(j, '')) : data);
    }
    return out;
  }

  // null: another message.
  static compare(a, b) {
    if (typeof a !== typeof b) return null;
    if (typeof a !== 'string') return a.length === b.length && a.every((x, i) => x === b[i]) ? [] : null;
    if (a === b) return [];
    const x = parsed(a), y = parsed(b);
    return x && y ? differences(x, y) : null;
  }

  opening() { return Talk.after(this.frames, 0); }

  reply(data) {
    const look = (frames, fits) => {               // the message that differs least
      let best = null;
      for (let i = 0; i < frames.length; i++) {
        if (frames[i][0] !== 'out' || !fits(i)) continue;
        const d = Talk.compare(frames[i][1], data);
        if (d && (!best || d.length < best.d.length)) best = {i, d, frames};
      }
      return best;
    };
    let got = look(this.frames, i => !this.used.has(i)) || look(this.frames, () => true);  // a message sent twice gets its second answer, then the last
    if (got) this.used.add(got.i);
    for (const f of this.others) got ||= look(f, () => true);
    return got && Talk.after(got.frames, got.i + 1, got.d);
  }
}
