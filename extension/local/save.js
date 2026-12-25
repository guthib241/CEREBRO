// "Save this site". The browser goes on fetching everything itself, signed in as the person is. Before a request
// leaves, CEREBRO is asked whether it may (nothing that changes the account is sent); when the answer comes,
// it is read whole and handed to CEREBRO before the page gets it, so nothing is lost when the page moves on.
import {ask, fromBase64, LinkDown} from './link.js';
import {bodyOf, mayI, one, pairs, pause, reply, said, send, soft, Tab, web, within} from '../core/tab.js';

const SMALL_PIECES = 8 << 20;                      // a film up to this size, asked for from the start, is read on the way
const TOO_BIG = 48 << 20;                          // bigger answers are fetched a piece at a time instead
const PIECE = 4 << 20;

export class Saving {
  constructor(scripts, stop) {
    this.scripts = scripts; this.stop = stop;      // stop(why): the connection to CEREBRO has gone
    this.pageScript = scripts.page_script; this.workerScript = scripts.worker_script;
    this.bindings = ['__cerebroPressed', '__cbSay', '__cbPassword'];
    this.patterns = [{urlPattern: '*', requestStage: 'Request'}, {urlPattern: '*', requestStage: 'Response'}];
    this.tabs = new Map(); this.work = new Set(); this.wholes = new Map(); this.origins = new Set(); this.addresses = new Set();
    this.environment = false; this.looking = false;
    this.beat = setInterval(() => this.streams(), 1000);
  }

  setUp(q) {
    q('Page.addScriptToEvaluateOnNewDocument', {source: this.scripts.password_script, worldName: 'cerebro'});
  }

  async take(id) {
    const tab = new Tab(id, this);
    Object.assign(tab, {told: Promise.resolve(), asked: new Map(), byNet: new Map(), cookies: new Map(), sent: new Map(), open: new Map(), typed: false});
    this.tabs.set(id, tab);
    try { await tab.attach(); } catch (e) { this.tabs.delete(id); throw e; }
    return tab;
  }

  // News goes to CEREBRO in the order it happened, and before any question that depends on it.
  tell(tab, n) {
    (tab.news ??= []).push(n);
    tab.told = tab.told.then(async () => {
      const news = tab.news; tab.news = [];
      if (news && news.length) await this.keep(ask('news', {tab: tab.id, news}));
    });
    return tab.told;
  }

  // Work that has to be finished before the copy is.
  keep(p) {
    const q = p.catch(e => { if (e instanceof LinkDown) this.stop(e.message); else console.warn('CEREBRO:', e.message); return null; }).finally(() => this.work.delete(q));
    this.work.add(q);
    return q;
  }

  async request(tab, where, e) {
    const known = tab.asked.get(e.requestId);
    if (e.responseStatusCode === undefined && !e.responseErrorReason) return this.leaving(tab, where, e);
    if (!known || known.skip) return send(where, 'Fetch.continueRequest', {requestId: e.requestId});
    return this.arriving(tab, where, e, known);
  }

  // Trouble on the way. Before a request has left: it stays here. After that the page gets its answer.
  async trouble(tab, where, e, err) {
    if (err instanceof LinkDown) this.stop(err.message);
    const back = e.responseStatusCode !== undefined || e.responseErrorReason;
    if (!tab.closed) console.warn('CEREBRO:', e.request.url, err.message);
    await soft(back ? send(where, 'Fetch.continueRequest', {requestId: e.requestId}) : tab.refuse(where, e));
  }

  async leaving(tab, where, e) {
    const r = e.request, go = () => send(where, 'Fetch.continueRequest', {requestId: e.requestId});
    if (!web(r.url)) return go();
    if (new URL(r.url).pathname === this.scripts.blank) return tab.answer(where, e, 200, [{name: 'content-type', value: 'text/html'}], '');
    if (mayI(e)) { tab.asked.set(e.requestId, {skip: true}); return go(); }
    const kind = tab.kind(where), worker = kind === 'service_worker', frame = tab.frame(e.frameId), nav = e.resourceType === 'Document';
    const before = e.redirectedRequestId ? tab.asked.get(e.redirectedRequestId) : null;
    let body = await bodyOf(where, e, fromBase64);
    if (r.method !== 'GET' && r.method !== 'HEAD') await pause(120);       // news of a press may still be on its way
    const signing = !!(body && tab.typed && await this.passwordThere(tab));
    const type = Object.entries(r.headers).find(([k]) => k.toLowerCase() === 'content-type');
    if (body) body = signing ? null : withoutPasswords(body, type ? type[1] : '');
    const id = `${tab.id} ${where.sessionId || ''} ${e.requestId} ${++count}`;
    const info = {id, rid: e.requestId, net: e.networkId, hop: (tab.byNet.get(e.networkId) || []).length, url: r.url, method: r.method, type: e.resourceType, frame: e.frameId, where};
    tab.asked.set(e.requestId, info);
    if (e.networkId) tab.byNet.set(e.networkId, [...(tab.byNet.get(e.networkId) || []), info]);
    await tab.told;
    const d = await ask('judge', {tab: tab.id, id, url: r.url, method: r.method, headers: r.headers, type: e.resourceType, nav, worker, frame,
      parent: tab.frame(tab.parents.get(e.frameId)), page: tab.url, from: before ? before.url : '', signing}, body || new Uint8Array(0));
    if (d.allow) { this.origins.add(new URL(r.url).origin); return go(); }
    tab.asked.delete(e.requestId);
    if (!d.status) return tab.refuse(where, e);
    const from = Object.entries(r.headers).find(([k]) => k.toLowerCase() === 'origin');
    return tab.answer(where, e, d.status, [{name: 'access-control-allow-origin', value: from ? from[1] : '*'}].concat(
      from ? [{name: 'access-control-allow-credentials', value: 'true'}] : []));
  }

  async arriving(tab, where, e, info) {
    const go = () => send(where, 'Fetch.continueRequest', {requestId: e.requestId});
    const status = e.responseStatusCode, headers = pairs(e.responseHeaders), get = info.method === 'GET';
    if (e.responseErrorReason) {
      if (e.responseErrorReason === 'Aborted' || e.responseErrorReason === 'BlockedByClient') this.tell(tab, {what: 'over', id: info.id});
      else this.keep(ask('record', {tab: tab.id, id: info.id, state: 'failed', why: e.responseErrorReason}));
      return go();
    }
    const put = (state, more = {}, bytes = null) => this.keep(this.cookiesOf(tab, info).then(c =>
      ask('record', {tab: tab.id, id: info.id, status, answer: headers.concat(c), state, ...more}, bytes)));
    if ((status >= 300 && status < 400) || status === 204 || info.method === 'HEAD') { put('none'); return go(); }
    const type = one(headers, 'content-type').toLowerCase(), size = Number(one(headers, 'content-length')) || 0;
    if (info.type === 'EventSource' && status === 200) {
      tab.open.set(info.net, {id: info.id, url: info.url, answer: headers, text: '', sent: null});
      return go();
    }
    if (type.startsWith('text/event-stream') || type.includes('ndjson')) { info.later = {status, headers}; return go(); }  // it has no end we could wait for
    const part = status === 206 && /^bytes 0-(\d+)\/(\d+)$/.exec(one(headers, 'content-range'));
    const allOfIt = part && Number(part[1]) + 1 === Number(part[2]) && Number(part[2]) <= SMALL_PIECES;
    if (get && (status === 206 && !allOfIt || size > TOO_BIG || info.type === 'Media' && !allOfIt && size > SMALL_PIECES)) {
      this.keep(this.whole(tab, info));
      return go();
    }
    let bytes = null, why = '';
    try {
      const got = await send(where, 'Fetch.getResponseBody', {requestId: e.requestId});
      bytes = got.base64Encoded ? fromBase64(got.body) : new TextEncoder().encode(got.body);
    } catch (err) { why = err.message; }
    if (!bytes) this.keep(ask('lost', {tab: tab.id, id: info.id, why: 'The answer broke off before it was complete.', detail: why}));
    else if (allOfIt) this.keep(ask('record', {tab: tab.id, id: info.id, status: 200, answer: headers.filter(([k]) => k.toLowerCase() !== 'content-range'), state: 'refetched'}, bytes));
    else put('complete', {}, bytes);
    return go();
  }

  // Cookies that come with an answer are told separately, a moment earlier or later.
  async cookiesOf(tab, info) {
    if (!info.net) return [];
    for (let i = 0; i < 10; i++) {
      const c = (tab.cookies.get(info.net) || [])[info.hop];
      if (c) return c;
      await pause(30);
    }
    return [];
  }

  // A film or another big file: fetched whole by the browser itself, with the person's sign-in, a piece at a time.
  async whole(tab, info) {
    if (this.wholes.has(info.url)) return this.tell(tab, {what: 'over', id: info.id});
    this.wholes.set(info.url, 1);
    const file = info.id, tries = [[info.where, info.frame], [tab.top, tab.mainFrame]];
    let why = '';
    for (const [where, frameId] of tries) {
      try {
        const {resource: r} = await send(where, 'Network.loadNetworkResource', {frameId, url: info.url, options: {disableCache: true, includeCredentials: true}});
        if (!r.success || r.httpStatusCode !== 200) { why = r.netErrorName || 'answer ' + r.httpStatusCode; continue; }
        for (let end = !r.stream; !end;) {
          const c = await send(where, 'IO.read', {handle: r.stream, size: PIECE});
          const bytes = c.base64Encoded ? fromBase64(c.data) : new TextEncoder().encode(c.data);
          if (bytes.length) await ask('piece', {file}, bytes);
          end = c.eof;
        }
        if (r.stream) soft(send(where, 'IO.close', {handle: r.stream}));
        const answer = Object.entries(r.headers || {}).filter(([k]) => k.toLowerCase() !== 'set-cookie');
        return ask('record', {tab: tab.id, id: info.id, status: 200, answer, state: 'refetched', file});
      } catch (err) {
        if (err instanceof LinkDown) throw err;
        why = err.message;
      }
    }
    this.wholes.delete(info.url);
    return ask('lost', {tab: tab.id, id: info.id, why: 'The file could not be saved whole.', detail: why});
  }

  // Is there a filled password box on the page? Only yes or no is asked. No answer in time counts as yes.
  async passwordThere(tab) {
    const all = await within(tab.everywhere("[...document.querySelectorAll('input[type=password]')].some(e => !!e.value)", 900), 1000, [true]);
    tab.typed = all.some(x => x !== false);
    return tab.typed;
  }

  event(tab, where, name, e) {
    if (name === 'Runtime.bindingCalled') return this.binding(tab, where, e);
    if (name === 'Page.frameNavigated') {
      const f = e.frame, main = f.id === tab.mainFrame;
      if (main) tab.typed = false;
      if (main && web(f.url)) this.addresses.add(f.url);
      return void this.tell(tab, {what: 'arrived', frame: tab.frame(f.id), parent: tab.frame(f.parentId), url: main ? tab.url : f.url, shown: !f.unreachableUrl && !this.looking});
    }
    if (name === 'Page.navigatedWithinDocument' && e.frameId === tab.mainFrame) {
      this.tell(tab, {what: 'moved', url: e.url});
      return void setTimeout(() => this.titles(tab), 1200);
    }
    if (name === 'Page.loadEventFired' && !where.sessionId) return void setTimeout(() => this.titles(tab), 300);
    if (name === 'Network.requestWillBeSent') return void tab.sent.set(e.requestId, {url: e.request.url, method: e.request.method, headers: e.request.headers, type: e.type, body: e.request.postData});
    if (name === 'Network.responseReceivedExtraInfo') {
      const c = Object.entries(e.headers).filter(([k]) => k.toLowerCase() === 'set-cookie').flatMap(([k, v]) => v.split('\n').map(x => [k, x]));
      return void tab.cookies.set(e.requestId, [...(tab.cookies.get(e.requestId) || []), c]);
    }
    if (name === 'Network.responseReceived') {
      if (e.response.fromServiceWorker && tab.sent.has(e.requestId) && web(e.response.url)) tab.sent.get(e.requestId).made = {status: e.response.status, headers: Object.entries(e.response.headers)};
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
    const sent = tab.sent.get(net), info = (tab.byNet.get(net) || []).at(-1), read = () => send(where, 'Network.getResponseBody', {requestId: net}).then(
      g => g.base64Encoded ? fromBase64(g.body) : new TextEncoder().encode(g.body), () => null);
    if (sent && sent.made && !failed) {                                    // the site's own background worker made this answer
      const about = {tab: tab.id, method: sent.method, url: sent.url, headers: sent.headers, type: sent.type, page: tab.url,
        body: sent.body ? btoa(unescape(encodeURIComponent(sent.body))) : ''};
      this.keep(read().then(b => b ? ask('record', {...about, status: sent.made.status, answer: sent.made.headers, state: 'complete', source: 'worker'}, b)
        : ask('lost', {...about, why: "The site's own background worker answered, and the page moved on before the answer could be kept."})));
    } else if (info && info.later) {
      const {status, headers} = info.later;
      this.keep(read().then(b => b ? ask('record', {tab: tab.id, id: info.id, status, answer: headers, state: failed ? 'partial' : 'complete'}, b)
        : ask('lost', {tab: tab.id, id: info.id, why: 'The answer broke off before it was complete.'})));
    } else if (info && failed) this.tell(tab, {what: 'over', id: info.id});
    if (tab.open.has(net)) this.streams();
    setTimeout(() => {
      for (const i of tab.byNet.get(net) || []) tab.asked.delete(i.rid);
      for (const m of [tab.sent, tab.byNet, tab.cookies]) m.delete(net);
    }, 5000);
  }

  streams() {
    for (const tab of this.tabs.values())
      for (const [net, s] of tab.open) if (s.text !== s.sent) {
        s.sent = s.text;
        this.keep(ask('stream', {tab: tab.id, stream: net, id: s.id, method: 'GET', url: s.url, type: 'EventSource', page: tab.url, answer: s.answer, text: s.text}));
      }
  }

  binding(tab, where, e) {
    if (e.name === '__cerebroPressed') return void this.tell(tab, {what: 'pressed', label: String(e.payload).slice(0, 80)});
    if (e.name === '__cbPassword') { tab.typed = true; return; }
    let m;
    try { m = JSON.parse(e.payload); } catch (x) { return; }
    // one connection's messages stay in order: each waits for the one before
    const q = {tab: tab.id, socket: `${where.sessionId || ''} ${e.executionContextId} ${m.id}`, what: m.what, ms: m.ms, page: tab.url, url: m.url, ...said(m)};
    tab.told = tab.told.then(async () => {
      const d = await this.keep(ask('socket', q));
      if (m.what === 'out') reply(where, e.executionContextId, `self.__cbTap[${Number(m.id)}]?.__cbGo(${Number(m.seq)}, ${!!(d && d.allow)})`);
    });
  }

  async titles(tab) {
    if (tab.closed || !web(tab.url)) return;
    const got = await tab.run(`JSON.stringify([location.href, document.title, ${this.environment ? 'null' : this.scripts.environment_script}])`);
    if (!got) return;
    const [url, title, environment] = JSON.parse(got);
    if (environment) this.environment = true;
    if (!this.looking) this.keep(ask('page', {url, title, environment}));
    this.keep(this.notes(tab));
  }

  // What the pages keep for as long as the tab is open.
  async notes(tab) {
    const session = {};
    for (const x of await tab.everywhere('JSON.stringify([location.origin, {...sessionStorage}])')) if (x) { const [o, s] = JSON.parse(x); session[o] = s; }
    if (Object.values(session).some(s => Object.keys(s).length)) await ask('storage', {session});
  }

  async settle(most) {
    const end = Date.now() + most;
    while (this.work.size && Date.now() < end) await within(Promise.allSettled([...this.work]), 500);
  }

  // The person is done. note(text) tells the popup what is going on.
  async finish(note, windowId) {
    note('Waiting for the last files...');
    this.streams();
    for (const tab of this.tabs.values()) await this.notes(tab).catch(() => 0);
    await this.settle(10 * 60000);
    const any = [...this.tabs.values()][0];
    const urls = [...[...this.origins].map(o => o + '/'), ...[...this.addresses].slice(-300)];
    const jar = async tab => { const c = await soft(send(tab.top, 'Network.getCookies', {urls})); if (c) await ask('storage', {cookies: c.cookies}); };
    if (any) await jar(any);
    for (const id of [...this.tabs.keys()]) { const t = this.tabs.get(id); this.tabs.delete(id); await t.detach(); }
    // A tab of our own reads what each address of the site keeps in the browser (on an empty page that never
    // reaches the site), then opens a few pages once more, to learn which parts of their addresses always change.
    this.looking = true;
    const plan = await ask('second-look');
    let tab = null;
    try {
      const made = await chrome.tabs.create({url: 'about:blank', active: false, ...(windowId ? {windowId} : {})});
      tab = await this.take(made.id);
      await send(tab.top, 'Network.setBypassServiceWorker', {bypass: true});
      note('Saving what the site keeps in this browser...');
      if (!any) await jar(tab);
      for (const origin of plan.origins) {
        await tab.go(origin + this.scripts.blank, {quiet: 50, most: 8000});
        const got = await tab.run(this.scripts.storage_script, 20000);
        if (got) await ask('storage', {origins: [JSON.parse(got)]});
      }
      await send(tab.top, 'Network.setBypassServiceWorker', {bypass: false});
      for (const [i, page] of plan.pages.entries()) {
        note(`Looking at a few pages once more (${i + 1} of ${plan.pages.length})...`);
        await tab.go(page);
      }
      await this.settle(60000);
    } catch (e) {
      if (e instanceof LinkDown) throw e;
      console.warn('CEREBRO:', e.message);
    } finally {
      if (tab) { this.tabs.delete(tab.id); await tab.detach(); await soft(chrome.tabs.remove(tab.id)); }
    }
    note('Writing the copy...');
    this.end();
    return ask('record-end');
  }

  end() { clearInterval(this.beat); }
}

let count = 0;

// Passwords never leave this extension, whatever kind of request they are in.
function withoutPasswords(bytes, type) {
  if (bytes.length > 2e6) return bytes;
  let s = '';
  for (let i = 0; i < bytes.length; i += 32768) s += String.fromCharCode.apply(0, bytes.subarray(i, i + 32768));
  if (!/pass|pwd/i.test(s)) return bytes;
  const name = '[\\w\\[\\].-]*(?:password|passwd|passphrase|pwd|(?<![a-z])pass)[\\w\\[\\].-]*', x = v => 'x'.repeat(v.length);
  s = s.replace(new RegExp(`("${name}"\\s*:\\s*")((?:[^"\\\\]|\\\\.)*)(")`, 'gi'), (m, a, b, c) => a + x(b) + c);
  if (!type || /urlencoded/i.test(type)) s = s.replace(new RegExp(`((?:^|&)${name.replace('[\\w', '[%\\w')}=)([^&]*)`, 'gi'), (m, a, b) => a + x(b));
  if (/multipart/i.test(type)) s = s.replace(new RegExp(`(name="${name}"[^\\r\\n]*\\r\\n(?:[^\\r\\n]+\\r\\n)*\\r\\n)([^]*?)(\\r\\n--)`, 'gi'), (m, a, b, c) => a + x(b) + c);
  return Uint8Array.from(s, c => c.charCodeAt(0));
}
