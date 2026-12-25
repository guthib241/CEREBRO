// Saves what a tab shows, while the browser goes on fetching everything itself, signed in as the person is. Before a
// request leaves, the safety rules (gate) are asked; when its answer comes, it is read whole before the page gets it,
// so nothing is lost when the page moves on.
//
//   const cap = new Capture({copy, gate, changed, trouble})
//       copy       a Copy from store.js          gate      the safety rules, see plainGate() below for what it must have
//       changed()  something new was saved       trouble(error)   saving can't go on (a StoreFull, for instance)
//   const tab = await cap.take(tabId)     take over a tab of the browser. Its address is not opened again by itself.
//   await cap.open(tab, address, {how, came_from, referrer, quiet, most})   open an address and wait until the page is
//                                         there and has asked for nothing for a moment -> {address, ok, why}
//   await cap.settled(tab, {quiet, most})          the same wait, after a press for instance; false when it took too long
//   await cap.press(tab, {label, control}, work)   everything asked for during work() and until the page has settled
//                                         belongs to this press -> {number, held: [what the safety rules stopped]}
//   await cap.pageDone(tab)               note the title, and what the site keeps in the browser
//   await cap.fetchFile(tab, address, page)        save a file by its address, without opening it -> sha256 or null
//   await cap.release(tabId)              let go of a tab (waits for its last answers)
//   await cap.finish(note)                wait for everything, take the sign-in values out -> {left: [what still holds one]}
//   cap.stop()                            stop at once, keep what is saved
//   cap.cache(true)                       let the browser use what it has kept from pages saved before (a site with many
//                                         pages goes faster); what is answered that way and not in the copy is fetched
//   cap.tooMuch = size => ''              may be set: a sentence when a file of this size is not wanted any more (a limit)
//   cap.tabs                              Map: tab number -> Tab (core/tab.js), with url, document, pressed, press, visit (a page was asked for), arrivals (pages that came)
import {fromBase64, text, utf8} from './bytes.js';
import {bodyOf, mayI, one, pairs, pause, send, soft, Tab, web, within} from './tab.js';
import {addressFamily, canonicalKey, differingFields, isCredential, graphqlOperations, pageName, requestFields} from './key.js';
import {environment, inject, leaveQuietly, readStorage, recordSockets, sharedAsOwn, speak, watchPassword} from './inpage.js';
import {StoreFull} from './store.js';

const SMALL_FILM = 8 << 20;                        // a film up to this size, asked for from the start, is read on the way
const BIG = 32 << 20;                              // bigger answers are not held in memory
const PIECE = 4 << 20;
const MOST_WAITING = 192 << 20;                    // answers waiting to be written; beyond that the pages have to wait too
const MOST_DATABASE = 20 << 20;
const STREAM = /event-stream|ndjson|jsonl|json-seq|stream\+json|x-mixed-replace|grpc-web/;
const WHOLE_TYPES = /json|javascript|html|xml|css|image\/|font|audio\/|video\/|wasm|pdf|zip/;

export class Capture {
  constructor({copy, gate = plainGate(), changed = () => 0, trouble = () => 0}) {
    this.copy = copy; this.gate = gate; this.changed = changed; this.trouble_ = trouble;
    const common = inject(speak) + inject(leaveQuietly) + inject(sharedAsOwn) + inject(recordSockets);
    this.pageScript = common + (gate.pageScript || ''); this.workerScript = common + (gate.workerScript || '');
    this.bindings = ['__cbSay', '__cbPassword'];
    this.patterns = [{urlPattern: '*', requestStage: 'Request'}];
    this.tabs = new Map(); this.work = new Set(); this.wholes = new Map(); this.loads = new Map();
    this.state = {cookies: new Map(), origins: new Map(), session: {}}; this.count = 0; this.visit = Date.now(); this.waitingBytes = 0;
    this.useCache = false; this.over = false; this.saved = 0; this.last = '';
  }

  setUp(q) {
    q('Page.addScriptToEvaluateOnNewDocument', {source: inject(watchPassword), worldName: 'cerebro'});
    q('Page.setPrerenderingAllowed', {isAllowed: false});
    if (this.useCache) q('Network.setCacheDisabled', {cacheDisabled: false});
  }

  async take(id) {
    const tab = new Tab(id, this);
    Object.assign(tab, {asked: new Map(), byNet: new Map(), cookies: new Map(), sent: new Map(), open: new Map(), streams: new Map(), flying: new Map(), sockets: new Map(),
      typed: false, pressed: null, press: null, held: [], visit: 0, arrivals: 0, document: '', how: '', from: '', line: Promise.resolve(), origins: new Set()});
    this.tabs.set(id, tab);
    try { await tab.attach(); } catch (e) { this.tabs.delete(id); throw e; }
    return tab;
  }

  cache(on) {
    this.useCache = on;
    for (const t of this.tabs.values()) soft(send(t.top, 'Network.setCacheDisabled', {cacheDisabled: !on}));
  }

  // Work that has to be finished before the copy is. It never fails for the one who started it.
  keep(work) {
    const p = Promise.resolve().then(work).catch(e => {
      if (e instanceof StoreFull) { if (!this.over) { this.over = true; this.trouble_(e); } } else if (!this.over) console.warn('CEREBRO:', e);
      return null;
    }).finally(() => this.work.delete(p));
    this.work.add(p);
    return p;
  }

  lose(tab, info, reason, detail = '') {
    return this.copy.lose({address: info.url, reason, method: info.method, page: info.page || tab.url, type: info.type, detail});
  }

  // ---------------------------------------------------------------- requests
  async request(tab, where, e) {
    const known = tab.asked.get(e.requestId);
    if (e.responseStatusCode === undefined && !e.responseErrorReason) return this.leaving(tab, where, e);
    if (!known) return send(where, 'Fetch.continueRequest', {requestId: e.requestId});
    return this.arriving(tab, where, e, known);
  }

  // Trouble on the way. Before a request has left: it stays here. After that the page gets its answer.
  async trouble(tab, where, e, err) {
    const back = e.responseStatusCode !== undefined || e.responseErrorReason;
    if (!tab.closed && !/Invalid InterceptionId|not attached|No tab|closed|Session with given id/i.test(err.message)) console.warn('CEREBRO:', e.request.url, err);
    if (back && !tab.closed && web(e.request.url)) this.keep(() => this.lose(tab, {url: e.request.url, method: e.request.method}, 'The answer could not be saved.', err.message));
    await soft(back ? send(where, 'Fetch.continueRequest', {requestId: e.requestId}) : tab.refuse(where, e));
  }

  async leaving(tab, where, e) {
    const r = e.request, go = more => send(where, 'Fetch.continueRequest', {requestId: e.requestId, ...more});
    if (!web(r.url) || mayI(e)) return go();
    if (this.over) return tab.refuse(where, e);
    const kind = tab.kind(where), worker = kind === 'service_worker', nav = e.resourceType === 'Document', main = nav && (!e.frameId || e.frameId === tab.mainFrame);
    const before = e.redirectedRequestId ? tab.asked.get(e.redirectedRequestId) : null, headers = {};
    for (const k in r.headers) headers[k.toLowerCase()] = r.headers[k];
    const body = r.hasPostData || r.postData || r.postDataEntries ? await bodyOf(where, e, fromBase64) : null;
    const signing = !!(body && tab.typed && await this.passwordThere(tab));
    if (main && !before) { tab.visit = ++this.visit; tab.loading = true; }
    const change = !['GET', 'HEAD'].includes(r.method), ask = () => ({method: r.method, address: r.url, headers, body, contentType: info.contentType, type: info.type, page: info.page, frame: tab.frame(e.frameId), nav, main,
      worker, from: before ? before.url : '', signing, tab: tab.id, loading: !!tab.loading, pressed: tab.pressed ? {label: tab.pressed.label, ago: Date.now() - tab.pressed.at} : null, press: tab.press});
    const info = {id: ++this.count, rid: e.requestId, net: e.networkId, url: r.url, method: r.method, headers, body: signing ? null : body, contentType: headers['content-type'] || '',
      type: kindOf(e.resourceType), frame: e.frameId, where, page: main ? r.url : tab.url || r.url, visit: tab.visit, press: tab.press, first: main || !tab.pressed, worker, signing, hop: (tab.byNet.get(e.networkId) || []).length};
    if (r.hasPostData && !body && !signing) this.keep(() => this.lose(tab, info, 'What the page sent with this request could not be read, so the copy may not find the answer again.'));
    let d;
    try {
      d = await this.gate.judge(ask());
      // News of a press may still be on its way. But a request that is not allowed anyway is stopped at once: when its tab is closed, the
      // browser lets go of everything that is still waiting.
      if (d && d.allow && change) { await pause(60); d = await this.gate.judge(ask()); }
    } catch (err) { d = {allow: false, reason: 'The safety check itself failed, so this was not sent.', detail: err.message}; }
    if (!d || !d.allow) return this.held(tab, where, e, info, d || {});
    info.keep = d.store !== false && !signing;
    tab.asked.set(e.requestId, info);
    if (e.networkId) { tab.byNet.set(e.networkId, [...(tab.byNet.get(e.networkId) || []), info]); tab.flying.set(e.networkId, {at: Date.now(), sid: where.sessionId, visit: tab.visit}); }
    tab.origins.add(new URL(r.url).origin);
    return go({interceptResponse: true});
  }

  // A request the safety rules stopped. The page gets an empty answer when there is a harmless one, else an error.
  async held(tab, where, e, info, d) {
    tab.held.push({method: info.method, address: info.url, reason: d.reason});
    this.keep(() => this.copy.refuse({method: info.method, address: info.url, reason: d.reason || 'This might have changed something on the site.', page: info.page, detail: d.detail || '', status: d.status || 0, press: info.press, body: info.body, contentType: info.contentType}));
    this.changed();
    if (info.type === 'document' && tab.frame(e.frameId) === 'main') tab.loading = false;                     // the page stays where it is
    if (!d.status) return tab.refuse(where, e);
    return tab.answer(where, e, d.status, [{name: 'access-control-allow-origin', value: info.headers.origin || '*'}].concat(info.headers.origin ? [{name: 'access-control-allow-credentials', value: 'true'}] : []));
  }

  async arriving(tab, where, e, info) {
    const status = e.responseStatusCode, headers = pairs(e.responseHeaders), kept = !!status && !!this.gate.keepsBack?.({address: info.url, type: info.type}, status, headers);
    const go = () => kept ? tab.answer(where, e, 204, []) : send(where, 'Fetch.continueRequest', {requestId: e.requestId});
    if ((kept || status === 204 || status === 205) && info.type === 'document' && tab.frame(info.frame) === 'main') tab.loading = false;      // the page stays where it is
    if (e.responseErrorReason) {
      if (!['Aborted', 'BlockedByClient'].includes(e.responseErrorReason)) this.keep(async () => {
        await this.lose(tab, info, 'The site did not answer.', e.responseErrorReason);
        if (info.keep) await this.copy.addExchange({...this.rowOf(info), status: 0, headers: [], body_state: 'failed'});
      });
      return go();
    }
    if (status >= 300 && status < 400 || status === 204 || status === 205 || info.method === 'HEAD') { tab.flying.delete(info.net); this.put(tab, info, status, headers, null, 'none'); return go(); }
    const type = one(headers, 'content-type').toLowerCase(), said = one(headers, 'content-length'), size = Number(said) || 0, get = info.method === 'GET', data = ['xhr', 'fetch'].includes(info.type);
    if (info.type === 'eventsource' && status === 200) {
      tab.flying.delete(info.net);
      tab.open.set(info.net, {info, headers, text: '', written: null, number: null});
      return go();
    }
    // An answer without an end we could wait for, or too big to hold: the page gets it as it comes, and so do we.
    if (STREAM.test(type) || data && !said && !WHOLE_TYPES.test(type) || size > BIG && !['document', 'media', 'other'].includes(info.type)) {
      if (STREAM.test(type)) tab.flying.delete(info.net);
      return this.alongside(tab, where, e, info, status, headers);
    }
    const part = status === 206 && /^bytes 0-(\d+)\/(\d+)$/.exec(one(headers, 'content-range')), allOfIt = part && Number(part[1]) + 1 === Number(part[2]) && Number(part[2]) <= SMALL_FILM;
    if (get && (status === 206 && !allOfIt || size > BIG || info.type === 'media' && !allOfIt && size > SMALL_FILM)) {
      this.keep(() => this.whole(tab, info));
      return go();
    }
    let bytes = null, why = '';
    try {
      const got = await send(where, 'Fetch.getResponseBody', {requestId: e.requestId});
      bytes = got.base64Encoded ? fromBase64(got.body) : utf8(got.body);
    } catch (err) { why = err.message; }
    if (!bytes) this.keep(() => this.lose(tab, info, 'The answer broke off before it was complete.', why));
    else if (allOfIt) this.put(tab, info, 200, headers.filter(([k]) => !/^content-(range|length)$/i.test(k)), bytes, 'refetched');
    else this.put(tab, info, status, headers, bytes, 'complete');
    while (this.waitingBytes > MOST_WAITING && !this.over) await pause(20);
    tab.flying.delete(info.net);                   // it is here; the browser does not always say so for a frame's page
    return go();
  }

  rowOf(info) {
    return {method: info.method, address: info.url, request_headers: info.headers, request_body: info.body, request_type: info.contentType, page: info.page, type: info.type, visit: info.visit, press: info.press};
  }

  // Write an answer down, after the page has been let on.
  put(tab, info, status, headers, bytes, state, more = {}) {
    this.waitingBytes += bytes ? bytes.length : 0;
    return this.keep(async () => {
      try {
        const all = headers.concat(await this.cookiesOf(tab, info));
        if (!info.keep) {                          // signing in: the page got the answer, the copy does not
          await this.copy.noteSecrets(info.headers, all, bytes);
          return void await this.copy.refuse({method: info.method, address: info.url, reason: 'Part of signing in. It worked, and was not kept.', page: info.page});
        }
        const id = await this.copy.addExchange({...this.rowOf(info), status, headers: all, body: bytes, body_state: state, ...more});
        if (['complete', 'refetched'].includes(state)) await this.copy.foundAgain(info.url, info.method);
        this.noteSaved(info, id, status, all);
        return id;
      } finally { this.waitingBytes -= bytes ? bytes.length : 0; }
    });
  }

  noteSaved(info, id, status, headers) {
    this.saved++; this.last = info.url;
    this.timeInIt(info);
    if (this.gate.sawAnswer) this.gate.sawAnswer({method: info.method, address: info.url, body: info.body, contentType: info.contentType, type: info.type, page: info.page}, status, headers);
    if (info.first && !info.worker && (!info.body || info.body.length < 100_000)) {        // for learn()
      const page = this.pageOf(info), loads = this.loads.get(page) || this.loads.set(page, new Map()).get(page);
      if (loads.size < 2 || loads.has(info.visit)) loads.set(info.visit, [...(loads.get(info.visit) || []), {method: info.method, address: info.url, body: info.body, type: info.contentType, id}]);
    }
    this.changed();
  }

  // A value that is the present time says nothing about what is asked for (?_=1735120000123).
  timeInIt(info) {
    if (info.type === 'document' || info.body && info.body.length > 100_000) return;
    const now = Date.now(), fields = requestFields(info.url, info.body, info.contentType);
    for (const f in fields) {
      const m = /^"?(1\d{9})(\d{3})?/.exec(fields[f]);
      if (m && Math.abs(Number(m[1]) * 1000 - now) < 90_000 && !isCredential(f.slice(2))) this.keep(() => this.copy.learnVolatile(addressFamily(info.method, info.url), f));
    }
  }

  pageOf(info) { return pageName(info.page); }

  // Cookies that come with an answer are told separately, a moment earlier or later.
  async cookiesOf(tab, info) {
    if (!info.net) return [];
    for (let i = 0; i < 12; i++) {
      const c = (tab.cookies.get(info.net) || [])[info.hop];
      if (c) return c;
      await pause(25);
    }
    return [];
  }

  // The page gets this answer as it comes, and the browser gives us the same pieces.
  async alongside(tab, where, e, info, status, headers) {
    const s = {info, status, headers, late: [], ready: false, line: Promise.resolve()};
    s.add = bytes => { s.line = s.line.then(async () => { s.writer ??= await this.copy.bodyWriter(); await s.writer.add(bytes); }); s.line.catch(() => 0); };
    tab.streams.set(info.net, s);
    await send(where, 'Fetch.continueRequest', {requestId: e.requestId});
    for (let i = 0; i < 40 && !s.ready && !s.ended; i++) {
      try {
        const {bufferedData} = await send(where, 'Network.streamResourceContent', {requestId: info.net});
        if (bufferedData) s.add(fromBase64(bufferedData));
        s.ready = true;
        for (const b of s.late) s.add(b);
      } catch (err) { await pause(50); }
    }
  }

  // The end of such an answer, or of our waiting for it.
  endStream(tab, where, net, failed, stopped = false) {
    const s = tab.streams.get(net);
    if (!s) return;
    tab.streams.delete(net); s.ended = true;
    this.keep(async () => {
      if (!s.ready && !s.writer) {                 // it was over before we could ask for the pieces
        const g = failed ? null : await soft(send(where, 'Network.getResponseBody', {requestId: net}));
        if (g) return this.put(tab, s.info, s.status, s.headers, g.base64Encoded ? fromBase64(g.body) : utf8(g.body), 'complete');
        return this.lose(tab, s.info, 'The answer broke off before it was complete.');
      }
      await s.line;
      const {sha} = s.writer ? await s.writer.finish(one(s.headers, 'content-type')) : {sha: await this.copy.addBody(new Uint8Array(0))};
      const endless = STREAM.test(one(s.headers, 'content-type').toLowerCase());
      if (failed && !endless) await this.lose(tab, s.info, 'The answer broke off before it was complete.');
      await this.put(tab, s.info, s.status, s.headers, null, failed || stopped ? endless ? 'stream' : 'partial' : 'complete', {body_sha: sha});
    });
  }

  // A film or another big file: fetched whole by the browser itself, with the person's sign-in, a piece at a time.
  async whole(tab, info) {
    if (this.wholes.has(info.url)) return this.wholes.get(info.url);
    const job = (async () => {
      let why = '';
      for (const [where, frameId] of [[info.where, info.frame], [tab.top, tab.mainFrame]]) {
        const w = await this.copy.bodyWriter();
        try {
          const {resource: r} = await send(where, 'Network.loadNetworkResource', {frameId, url: info.url, options: {disableCache: true, includeCredentials: true}});
          if (!r.success || r.httpStatusCode !== 200) { why = r.netErrorName || 'answer ' + r.httpStatusCode; await w.drop(); continue; }
          const much = this.tooMuch?.(Number(one(Object.entries(r.headers || {}), 'content-length')) || 0);
          if (much) { if (r.stream) soft(send(where, 'IO.close', {handle: r.stream})); await w.drop(); await this.lose(tab, info, much); this.wholes.delete(info.url); return null; }
          for (let end = !r.stream; !end;) {
            const c = await send(where, 'IO.read', {handle: r.stream, size: PIECE});
            const bytes = c.base64Encoded ? fromBase64(c.data) : utf8(c.data);
            if (bytes.length) await w.add(bytes);
            end = c.eof;
          }
          if (r.stream) soft(send(where, 'IO.close', {handle: r.stream}));
          const headers = Object.entries(r.headers || {}).filter(([k]) => k.toLowerCase() !== 'set-cookie'), want = one(headers, 'content-length'), {sha, size} = await w.finish(one(headers, 'content-type'));
          const short = /^\d+$/.test(want) && !one(headers, 'content-encoding') && size < Number(want);
          if (short) await this.lose(tab, info, 'The site stopped in the middle of the file.', `${size} of ${want} bytes`);
          const id = await this.copy.addExchange({...this.rowOf(info), request_headers: {...info.headers, range: undefined}, status: 200, headers, body_sha: sha, body_state: short ? 'partial' : 'refetched'});
          if (!short) await this.copy.foundAgain(info.url);
          this.noteSaved(info, id, 200, headers);
          return sha;
        } catch (err) {
          await w.drop();
          if (err instanceof StoreFull) throw err;
          why = err.message;
        }
      }
      this.wholes.delete(info.url);
      await this.lose(tab, info, 'The file could not be saved whole.', why);
      return null;
    })();
    this.wholes.set(info.url, job);
    return job;
  }

  async fetchFile(tab, address, page = tab.url) {
    const d = await this.gate.judge({method: 'GET', address, headers: {}, body: null, contentType: '', type: 'other', page, frame: 'main', nav: false, main: false, worker: false, from: '', signing: false, tab: tab.id, loading: false, pressed: null, press: null});
    if (!d.allow) { await this.copy.refuse({address, reason: d.reason, page}); return null; }
    return this.keep(() => this.whole(tab, {url: address, method: 'GET', headers: {}, body: null, contentType: '', type: 'other', page, visit: tab.visit, press: null, where: tab.top, frame: tab.mainFrame, keep: true}));
  }

  // Is there a filled password box on the page? Only yes or no is asked. No answer in time counts as yes.
  async passwordThere(tab) {
    const seen = await within(tab.everywhere("[...document.querySelectorAll('input[type=password]')].some(e => !!e.value)", 900), 1000, [true]);
    return tab.typed = seen.some(x => x !== false);
  }

  // ---------------------------------------------------------------- what the browser tells
  event(tab, where, name, e) {
    if (name === 'Runtime.bindingCalled') return this.binding(tab, where, e);
    if (name === 'Target.detachedFromTarget') { for (const [net, f] of tab.flying) if (f.sid === e.sessionId) tab.flying.delete(net); return; }
    if (name === 'Page.frameNavigated') {
      if (!e.frame.parentId) for (const [net, f] of tab.flying) if (f.visit !== tab.visit) tab.flying.delete(net);          // the page that asked is gone
      const f = e.frame, main = f.id === tab.mainFrame;
      this.gate.navigated?.({tab: tab.id, frame: tab.frame(f.id), main, address: f.url});
      if (!main) return;
      tab.arrivals++;
      Object.assign(tab, {typed: false, pressed: null, document: f.url, loading: true});
      if (!web(f.url) || f.unreachableUrl) return;
      const how = tab.how || (tab.first ? 'person' : 'start'), from = tab.from;
      tab.first = true; tab.how = tab.from = '';
      return void this.keep(() => this.copy.addPage({address: tab.url, how, came_from: from, document: f.url})).then(() => this.changed());
    }
    if (name === 'Page.navigatedWithinDocument') {                          // the site's own script changed the address
      if (e.frameId !== tab.mainFrame || !web(e.url)) return;
      if (pageName(e.url) !== pageName(tab.document)) this.keep(() => this.copy.addPage({address: e.url, how: 'in-app', came_from: tab.document, document: tab.document}));
      return void setTimeout(() => this.title(tab), 1200);
    }
    if (name === 'Page.loadEventFired' && !where.sessionId) {
      setTimeout(() => { tab.loading = false; this.title(tab); }, 300);
      // The person may close this tab, or go to another site, before the end.
      return void setTimeout(() => { if (!tab.remembering) { tab.remembering = true; this.keep(() => this.remember(tab)).then(() => setTimeout(() => { tab.remembering = false; }, 8000)); } }, 1500);
    }
    if (name === 'Network.requestWillBeSent') return void tab.sent.set(e.requestId, {url: e.request.url, method: e.request.method, headers: e.request.headers, type: e.type, body: e.request.postData});
    if (name === 'Network.responseReceivedExtraInfo') {
      const c = Object.entries(e.headers).filter(([k]) => k.toLowerCase() === 'set-cookie').flatMap(([k, v]) => v.split('\n').map(x => [k, x]));
      return void tab.cookies.set(e.requestId, [...(tab.cookies.get(e.requestId) || []), c]);
    }
    if (name === 'Network.responseReceived') {
      const s = tab.sent.get(e.requestId);
      if (e.response.fromServiceWorker && s && web(e.response.url)) s.made = {status: e.response.status, headers: Object.entries(e.response.headers)};
      return;
    }
    if (name === 'Network.requestServedFromCache') {
      const s = tab.sent.get(e.requestId);
      if (this.useCache && s && web(s.url) && s.method === 'GET') this.keep(() => this.fromCache(tab, where, s));
      return;
    }
    if (name === 'Network.dataReceived') {
      const s = tab.streams.get(e.requestId);
      if (s && e.data) { if (s.ready) s.add(fromBase64(e.data)); else s.late.push(fromBase64(e.data)); }
      return;
    }
    if (name === 'Network.eventSourceMessageReceived' && tab.open.has(e.requestId)) {
      const t = [];
      if (e.eventId) t.push('id: ' + e.eventId);
      if (e.eventName && e.eventName !== 'message') t.push('event: ' + e.eventName);
      tab.open.get(e.requestId).text += [...t, ...e.data.split('\n').map(x => 'data: ' + x)].join('\n') + '\n\n';
      return;
    }
    if (name === 'Network.loadingFinished' || name === 'Network.loadingFailed') return this.finished(tab, where, e.requestId, name === 'Network.loadingFailed');
  }

  finished(tab, where, net, failed) {
    const sent = tab.sent.get(net);
    tab.flying.delete(net); tab.lastBusy = Date.now();
    if (sent && sent.made && !failed) {                                     // the site's own background worker made this answer
      const info = {url: sent.url, method: sent.method, headers: sent.headers, body: sent.body ? utf8(sent.body) : null, contentType: '', type: kindOf(sent.type), page: tab.url, visit: tab.visit, press: tab.press, keep: true, worker: true};
      for (const k in sent.headers) if (k.toLowerCase() === 'content-type') info.contentType = sent.headers[k];
      this.keep(async () => {
        const g = await soft(send(where, 'Network.getResponseBody', {requestId: net}));
        if (g) await this.put(tab, info, sent.made.status, sent.made.headers, g.base64Encoded ? fromBase64(g.body) : utf8(g.body), 'complete', {source: 'worker'});
        else await this.lose(tab, info, "The site's own background worker answered, and the page moved on before the answer could be kept.");
      });
    }
    this.endStream(tab, where, net, failed);
    if (tab.open.has(net)) { this.writeLive(tab, tab.open.get(net)); tab.open.delete(net); }
    setTimeout(() => {
      for (const i of tab.byNet.get(net) || []) tab.asked.delete(i.rid);
      for (const m of [tab.sent, tab.byNet, tab.cookies]) m.delete(net);
    }, 5000);
  }

  async fromCache(tab, where, s) {
    const got = await this.copy.find({address: s.url});
    if (!got.exchange) await this.whole(tab, {url: s.url, method: 'GET', headers: s.headers, body: null, contentType: '', type: kindOf(s.type), page: tab.url, visit: tab.visit, press: tab.press, where, frame: tab.mainFrame, keep: true});
  }

  // What an open event stream has said so far (the page keeps it open, so there is no end to wait for).
  writeLive(tab, s) {
    if (s.text === s.written) return;
    const said = s.written = s.text;
    s.line = (s.line || Promise.resolve()).then(() => this.keep(async () => {
      if (s.number) return this.copy.replaceBody(s.number, utf8(said), 'text/event-stream');
      s.number = await this.put(tab, s.info, 200, [['content-type', 'text/event-stream'], ...s.headers.filter(([k]) => /^access-control-/i.test(k))], utf8(said), 'stream');
    }));
    this.keep(() => s.line);
  }

  binding(tab, where, e) {
    if (e.name === '__cbPassword') { tab.typed = true; return; }
    let m;
    try { m = JSON.parse(e.payload); } catch (x) { return; }
    if (m.what === 'pressed') { tab.pressed = {label: String(m.label || '').slice(0, 80), at: Date.now()}; return void this.gate.pressed?.({tab: tab.id, label: tab.pressed.label}); }
    if (m.what === 'held') {
      if (!web(m.url)) return;
      tab.held.push({method: 'POST', address: m.url, reason: 'A message to the site on leaving a page.'});
      return void this.keep(() => this.copy.refuse({method: 'POST', address: m.url, reason: 'A message to the site on leaving a page. It was not sent.', page: tab.url}));
    }
    if (!['open', 'in', 'out', 'close'].includes(m.what)) return;
    const key = `${where.sessionId || ''} ${e.executionContextId} ${m.id}`, data = 'text' in m ? m.text : fromBase64(m.b64 || ''), page = tab.url;
    tab.line = tab.line.then(() => this.keep(async () => {                  // one connection's messages stay in order
      const s = tab.sockets.get(key);
      if (m.what === 'open') return void tab.sockets.set(key, {address: m.url, id: await this.copy.addSocket({address: m.url, page, visit: tab.visit})});
      let ok = !!s && !this.over;
      if (m.what === 'out' && ok) {
        let d;
        try { d = this.gate.judgeSocket ? await this.gate.judgeSocket({address: s.address, data, page, tab: tab.id, loading: !!tab.loading, pressed: tab.pressed ? {label: tab.pressed.label, ago: Date.now() - tab.pressed.at} : null}) : {allow: true}; } catch (err) { d = {allow: false, reason: 'The safety check itself failed, so this was not sent.'}; }
        ok = d.allow;
        if (!ok) { tab.held.push({method: 'SOCKET', address: s.address, reason: d.reason}); await this.copy.refuse({method: 'SOCKET', address: s.address, reason: d.reason, page, detail: typeof data === 'string' ? data.slice(0, 200) : ''}); }
      }
      if (m.what === 'out') soft(send(where, 'Runtime.evaluate', {contextId: e.executionContextId, expression: `self.__cbTap[${Number(m.id)}]?.__cbGo(${Number(m.seq)}, ${ok})`}));
      if (!s) return;
      if (m.what === 'close') { tab.sockets.delete(key); return void await this.copy.endSocket(s.id); }
      if (ok || m.what === 'in') await this.copy.addFrame(s.id, m.what, data, m.ms);
    }));
  }

  // ---------------------------------------------------------------- pages
  async title(tab) {
    if (tab.closed || !web(tab.url)) return;
    const known = this.copy.record.environment?.capture_time && this.environment, got = await tab.run(`JSON.stringify([location.href, document.title, ${known ? 'null' : `(${environment})()`}])`);
    if (!got) return;
    const [address, title, env] = JSON.parse(got);
    if (env && !this.environment) { this.environment = true; await this.keep(() => this.copy.setEnvironment(env)); }
    if (web(address)) await this.keep(() => this.copy.addPage({address, title: (title || '').slice(0, 300)}));
  }

  async pageDone(tab) {
    await this.title(tab);
    for (const s of tab.open.values()) this.writeLive(tab, s);
    await this.remember(tab);
  }

  // What the site keeps in the browser: cookies, and the storage of every address on the page.
  async remember(tab) {
    if (tab.closed) return;
    const read = `(${readStorage})(${MOST_DATABASE})`;
    for (const x of await tab.everywhere(read, 15000)) {
      if (!x) continue;
      const {origin, left, sessionStorage, ...rest} = JSON.parse(x);
      if (rest.localStorage.length || rest.indexedDB.length) this.state.origins.set(origin, {origin, ...rest});
      if (sessionStorage.length) this.state.session[origin] = Object.fromEntries(sessionStorage.map(i => [i.name, i.value]));
      for (const what of left) await this.keep(() => this.copy.lose({address: origin + '/', reason: 'A part of what the site keeps in the browser was too big or too unusual to save.', page: tab.url, detail: what}));
    }
    const c = await soft(send(tab.top, 'Network.getCookies', {urls: [...new Set([tab.url, ...[...tab.origins].map(o => o + '/')])].filter(web)}));
    for (const x of c ? c.cookies : []) this.state.cookies.set(`${x.name} ${x.domain} ${x.path}`, {name: x.name, value: x.value, domain: x.domain, path: x.path, httpOnly: !!x.httpOnly, secure: !!x.secure, sameSite: x.sameSite || 'Lax', expires: -1});
    const state = {cookies: [...this.state.cookies.values()], origins: [...this.state.origins.values()], sessionStorage: this.state.session}, now = JSON.stringify(state);
    if (now === this.remembered) return;
    this.remembered = now;
    await this.keep(async () => {
      const old = this.copy.record.storage || {}, have = new Set(state.origins.map(o => o.origin)), names = new Set(this.state.cookies.keys());
      await this.copy.setStorage({cookies: [...state.cookies, ...(old.cookies || []).filter(x => !names.has(`${x.name} ${x.domain} ${x.path}`))],
        origins: [...state.origins, ...(old.origins || []).filter(o => !have.has(o.origin))], sessionStorage: {...(old.sessionStorage || {}), ...state.sessionStorage}});
    });
  }

  async open(tab, address, {how = 'link', came_from = '', referrer, quiet = 700, most = 45000} = {}) {
    Object.assign(tab, {how, from: came_from, held: [], pressed: null, loading: true});
    const before = tab.loads, r = await soft(send(tab.top, 'Page.navigate', referrer ? {url: address, referrer} : {url: address}));
    if (!r) return {address, ok: false, why: 'The tab was closed.'};
    if (r.errorText && r.errorText !== 'net::ERR_ABORTED') return {address, ok: false, why: r.errorText};
    const ok = await this.settled(tab, {quiet, most, after: r.loaderId && !r.errorText ? before : undefined});
    tab.loading = false;
    return {address: tab.url, ok: ok && !tab.closed, why: tab.closed ? 'The tab was closed.' : ok ? '' : 'The page never became quiet.'};
  }

  // after: a number of finished loads that must be passed first.
  async settled(tab, {quiet = 700, most = 20000, after} = {}) {
    const end = Date.now() + most, busy = () => tab.waiting || [...tab.flying.values()].some(f => Date.now() - f.at < 20000);
    while (!tab.closed && Date.now() < end) {
      if ((after === undefined || tab.loads > after) && !busy() && Date.now() - tab.lastBusy >= quiet) return true;
      await pause(40);
    }
    return false;
  }

  async press(tab, {label = '', control = ''}, work, wait = {}) {
    const number = tab.press = await this.copy.addPress({page: tab.url, label, control, visit: tab.visit, state: 'started'});
    tab.held = [];
    this.gate.pressed?.({tab: tab.id, label});
    tab.pressed = {label, at: Date.now()};
    try {
      await work();
      await pause(60);
      await this.settled(tab, {quiet: 400, most: 15000, ...wait});
    } finally { tab.press = null; }
    await this.copy.updatePress(number, {state: 'done', held: tab.held.length});
    return {number, held: tab.held};
  }

  // ---------------------------------------------------------------- learning what changes on every load
  // Pages that were opened twice: an address or question that differs between the two only in some values, while the page is
  // the same, says that those values mean nothing.
  async learn() {
    for (const [page, loads] of this.loads) {
      if (loads.size < 2) continue;
      this.loads.delete(page);
      const groups = new Map(), sides = [...loads.values()];
      sides.forEach((run, i) => { for (const x of run) { const f = addressFamily(x.method, x.address), g = groups.get(f) || groups.set(f, [[], []]).get(f); g[i].push({...x, key: canonicalKey(x.method, x.address, x.body, x.type)}); } });
      for (const [family, [a, b]] of groups) {
        const ka = new Set(a.map(x => x.key)), kb = new Set(b.map(x => x.key)), right = b.filter(x => !ka.has(x.key));
        for (const x of a.filter(y => !kb.has(y.key))) {
          const fx = requestFields(x.address, x.body, x.type), options = right.map(y => [differingFields(fx, requestFields(y.address, y.body, y.type)), y]).filter(([d]) => d && d.length && !d.includes('b:')).sort((p, q) => p[0].length - q[0].length);
          if (!options.length) continue;
          right.splice(right.indexOf(options[0][1]), 1);
          for (const field of options[0][0]) if (!isCredential(field.slice(2))) await this.copy.learnVolatile(family, field);
        }
      }
    }
  }

  // ---------------------------------------------------------------- the end
  async drain(most = 60000) {
    const end = Date.now() + most;
    while (this.work.size && Date.now() < end) await within(Promise.allSettled([...this.work]), 500);
    return !this.work.size;
  }

  async release(id) {
    const tab = this.tabs.get(id);
    if (!tab) return;
    for (const s of tab.open.values()) this.writeLive(tab, s);
    for (const net of [...tab.streams.keys()]) this.endStream(tab, tab.top, net, false, true);
    await this.drain();
    this.tabs.delete(id);
    await tab.detach();
  }

  async finish(note = () => 0) {
    note('Waiting for the last files...');
    for (const tab of this.tabs.values()) await within(this.pageDone(tab), 20000);
    for (const tab of this.tabs.values()) for (const net of [...tab.streams.keys()]) this.endStream(tab, tab.top, net, false, true);
    await this.drain(10 * 60000);
    for (const id of [...this.tabs.keys()]) await this.release(id);
    note('Taking your sign-in out of the copy...');
    await this.learn();
    for (const x of await this.copy.losses()) {    // a page that is only there as "no such page" stays on the list, and so does one that a whole-site run gave up ("page")
      const got = (await this.copy.find({method: x.method, address: x.address})).exchange;
      if (got && x.type !== 'page' && (got.status < 400 || x.type !== 'document')) await this.copy.foundAgain(x.address, x.method);
    }
    const left = await this.copy.clean({final: true});
    this.stop();
    return {left};
  }

  stop() {
    this.over = true;
    for (const tab of this.tabs.values()) tab.detach();
    this.tabs.clear();
  }
}

const KINDS = {preflight: 'preflight', signedexchange: 'other', cspviolationreport: 'ping', fedcm: 'other', prefetch: 'prefetch', '': 'other'};
export const kindOf = browserName => { const low = (browserName || '').toLowerCase(); return KINDS[low] || low; };

// The simplest safety rules: enough for saving a page while a person looks at it. The full ones (extension/site/gate.js)
// have the same shape:
//   judge(asked) -> {allow, reason, status, store}     may this request be sent? asked: {method, address, headers {lower case}, body (bytes),
//        contentType, type, page, frame ("main" or a number), nav (a page or frame is opened), main (the tab itself), worker, from (redirected by),
//        signing (the sign-in form was just filled in), tab, loading (the page is still loading), pressed ({label, ago (ms)} or null: since the page was opened), press}
//        reason: a plain sentence for the person. status: answer the page with this empty answer instead of an error.
//        store: false = let it go, but keep nothing of it (signing in)
//   optional: judgeSocket({address, data, page, tab, loading, pressed}) -> {allow, reason}, sawAnswer(asked, status, headers), pressed({tab, label}),
//        keepsBack({address, type}, status, headers) -> true: the answer is saved, but the page does not get it (a download would begin),
//        navigated({tab, frame, main, address}), pageScript and workerScript (text, run before a page's first script)
// judge may be asynchronous, but every request waits for it; it may be asked twice about the same one. When it fails, nothing is sent.
export function plainGate() {
  const OUT = /(^|[/_.-])(log|sign)[_-]?(out|off)([/_.?-]|$)/i, WRITES = /(^|[/_.-])(delete|remove|destroy|unsubscribe|deactivate|cancel|purchase|checkout|buy)([/_.?-]|$)/i;
  const READS = /(^|[/_.-])(search|query|queries|list|lists|find|filter|lookup|get|load|loadmore|more|fetch|read|page|suggest|autocomplete)([/_.?-]|$)/i, STATS = /(^|[/_.-])(progress|complete|completed|viewed|track|tracking|heartbeat|beacon|collect|events?|telemetry|like|vote|follow)([/_.?-]|$)/i;
  const no = (reason, status) => ({allow: false, reason, status}), yes = {allow: true};
  return {
    judge(a) {
      const u = new URL(a.address), path = u.pathname + u.search.slice(0, 200);
      if (OUT.test(u.pathname)) return no('This would sign you out.');
      if (a.method === 'GET' || a.method === 'HEAD' || a.method === 'OPTIONS') return a.nav && WRITES.test(u.pathname) ? no('This address may change something on the site.') : yes;
      if (a.signing) return {allow: true, store: false};
      if (a.type === 'ping' || a.type === 'beacon') return no('A message to the site that is not needed to show the page.', 204);
      if (['PUT', 'PATCH', 'DELETE'].includes(a.method)) return no('This would have changed something on the site.');
      const ops = a.body ? graphqlOperations(a.body) : [];
      if (ops.length) return ops.every(([k]) => k === 'query') || !a.pressed && ops.every(([k]) => k !== 'mutation') ? yes : no('This would have changed something on the site.');
      if (a.nav && a.contentType.includes('urlencoded') && a.body && /^(Page|Sort)\$/i.test(new URLSearchParams(text(a.body)).get('__EVENTARGUMENT') || '')) return yes;     // another page of a list
      if (STATS.test(u.pathname) || WRITES.test(u.pathname)) return no('This would have told the site what you did.', 204);
      if (!a.pressed || READS.test(path)) return yes;
      return no('Nobody could tell whether this only reads something or changes it, so it was not sent.');
    },
    judgeSocket(a) {
      if (!a.pressed) return yes;
      const s = typeof a.data === 'string' ? a.data : '';
      return /"(type|event|action|op|method|cmd|command)"\s*:\s*"[^"]*(history|join|subscribe|sub|get|list|load|fetch|query|read|ping|pong|hello|init)/i.test(s) || s.length < 3 ? yes : no('This message might have changed something on the site.');
    },
  };
}
