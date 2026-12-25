// One browser tab that CEREBRO has taken over through the browser's debugger, with its frames and workers.
// What is done with the requests is decided in capture.js and replay.js (or extension/local).

export const send = (where, method, params) => chrome.debugger.sendCommand(where, method, params || {});
export const soft = p => p.catch(() => null);      // the page may be gone by now
export const pause = ms => new Promise(r => setTimeout(r, ms));
export const within = (p, ms, otherwise) => Promise.race([p, pause(ms).then(() => otherwise)]);
export const web = url => /^https?:\/\//i.test(url || '');

export class Tab {
  // job: {pageScript, workerScript, bindings, request(tab, where, event), event(tab, where, name, event), setUp(tab, where, kind)}
  constructor(id, job) {
    this.id = id; this.job = job; this.top = {tabId: id};
    this.url = ''; this.mainFrame = ''; this.parents = new Map(); this.kinds = new Map(); this.contexts = new Map();
    this.ends = new Map(); this.waiting = 0; this.lastBusy = Date.now(); this.loads = 0; this.closed = false;
  }

  // A tab that was made a moment ago, or is just changing to another page, can't be taken over yet: try again.
  async attach() {
    for (let i = 0; ; i++) {
      await chrome.debugger.attach(this.top, '1.3');
      try { return await this.begin(); } catch (e) {
        if (i >= 20 || !/active page/i.test(e.message)) throw e;
        await soft(chrome.debugger.detach(this.top));
        await pause(100);
      }
    }
  }

  async begin() {
    const tree = await send(this.top, 'Page.getFrameTree');
    const note = t => { if (t.frame.parentId) this.parents.set(t.frame.id, t.frame.parentId); (t.childFrames || []).forEach(note); };
    note(tree.frameTree);
    this.mainFrame = tree.frameTree.frame.id; this.url = tree.frameTree.frame.url;
    await Promise.all(this.prepare(this.top, 'page'));
  }

  async detach() {
    this.closed = true;
    await soft(chrome.debugger.detach(this.top));
  }

  // Every command is sent at once and in this order: a frame or worker that was stopped before its first line
  // answers some of them only after it has been let go.
  prepare(where, kind) {
    const all = [], q = (m, p) => all.push(send(where, m, p).catch(e => { if (kind === 'page') throw e; }));
    const worker = kind.includes('worker');
    q('Runtime.enable');
    for (const name of this.job.bindings) q('Runtime.addBinding', {name});
    q('Network.enable', {maxTotalBufferSize: 200 << 20, maxResourceBufferSize: 100 << 20});
    if (worker) {
      q('Runtime.evaluate', {expression: this.job.workerScript});
      if (kind === 'service_worker') q('Fetch.enable', {patterns: this.job.patterns});
    } else {
      q('Page.enable');
      q('Page.addScriptToEvaluateOnNewDocument', {source: this.job.pageScript});
      q('Network.setCacheDisabled', {cacheDisabled: true});
      if (this.job.setUp) this.job.setUp(q, kind);
      q('Fetch.enable', {patterns: this.job.patterns});
    }
    q('Target.setAutoAttach', {autoAttach: true, waitForDebuggerOnStart: true, flatten: true});
    if (kind !== 'page') q('Runtime.runIfWaitingForDebugger');
    return all;
  }

  hear(source, name, e) {
    const where = source.sessionId ? {tabId: this.id, sessionId: source.sessionId} : this.top, sid = source.sessionId || '';
    if (name === 'Target.attachedToTarget') {
      const kind = e.targetInfo.type;
      this.kinds.set(e.sessionId, kind);
      this.prepare({tabId: this.id, sessionId: e.sessionId}, kind);
      return;
    }
    if (name === 'Target.detachedFromTarget') {
      this.kinds.delete(e.sessionId);
      for (const [k, end] of this.ends) if (end.sid === e.sessionId) end();
      for (const k of [...this.contexts.keys()]) if (k.startsWith(e.sessionId + ' ')) this.contexts.delete(k);
      this.job.event(this, where, name, e);
      return;
    }
    if (name === 'Runtime.executionContextCreated') {
      const c = e.context;
      if (c.auxData && c.auxData.isDefault && web(c.origin)) this.contexts.set(sid + ' ' + c.id, {where, id: c.id, origin: c.origin, frame: c.auxData.frameId});
      return;
    }
    if (name === 'Runtime.executionContextDestroyed') return void this.contexts.delete(sid + ' ' + e.executionContextId);
    if (name === 'Runtime.executionContextsCleared') {
      for (const k of [...this.contexts.keys()]) if (k.startsWith(sid + ' ')) this.contexts.delete(k);
      return;
    }
    if (name === 'Page.frameAttached') this.parents.set(e.frameId, e.parentFrameId);
    if (name === 'Page.frameNavigated' && e.frame.id === this.mainFrame) this.url = e.frame.url + (e.frame.urlFragment || '');
    if (name === 'Page.navigatedWithinDocument' && e.frameId === this.mainFrame) this.url = e.url;
    if (name === 'Page.loadEventFired' && !sid) this.loads++;
    if (name === 'Fetch.requestPaused') {
      this.waiting++;
      // When the page or frame that asked goes away, the browser may never answer what we ask about its request.
      const over = new Promise(end => { end.sid = sid; end.net = e.networkId; this.ends.set(e, end); });
      Promise.race([over, this.job.request(this, where, e).catch(err => this.job.trouble(this, where, e, err))]).finally(() => { this.ends.delete(e); this.waiting--; this.lastBusy = Date.now(); });
      return;
    }
    if (name === 'Network.loadingFailed') for (const end of this.ends.values()) if (end.net === e.requestId) end();
    this.job.event(this, where, name, e);
  }

  kind(where) { return where.sessionId ? this.kinds.get(where.sessionId) || '' : 'page'; }

  frame(id) { return !id || id === this.mainFrame ? 'main' : id; }

  // Run something in every web page and frame of this tab; answers that take too long are left out.
  async everywhere(expression, ms = 1500) {
    const all = [...this.contexts.values()].map(c => within(soft(send(c.where, 'Runtime.evaluate', {expression, contextId: c.id, returnByValue: true,
      awaitPromise: true})), ms, null));
    return (await Promise.all(all)).map(r => r && r.result && !r.exceptionDetails ? r.result.value : null);
  }

  async run(expression, ms = 5000) {
    const r = await within(soft(send(this.top, 'Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true})), ms, null);
    return r && r.result && !r.exceptionDetails ? r.result.value : null;
  }

  // Open an address and wait until the page has arrived and has asked for nothing for a moment.
  async go(url, {quiet = 800, most = 25000, referrer} = {}) {
    const before = this.loads, end = Date.now() + most;
    await send(this.top, 'Page.navigate', referrer ? {url, referrer} : {url});
    while (!this.closed && Date.now() < end && (this.loads === before || this.waiting || Date.now() - this.lastBusy < quiet)) await pause(40);
  }

  answer(where, e, status, headers, body) {
    return send(where, 'Fetch.fulfillRequest', {requestId: e.requestId, responseCode: status, responsePhrase: status === 200 ? 'OK' : 'Answered',
      responseHeaders: headers, body: body || ''});
  }

  refuse(where, e) { return send(where, 'Fetch.failRequest', {requestId: e.requestId, errorReason: 'BlockedByClient'}); }
}

export async function bodyOf(where, e, toBytes) {
  const r = e.request, parts = (r.postDataEntries || []).map(x => x.bytes);
  if (parts.length && parts.every(x => x !== undefined)) {
    const all = parts.map(toBytes), out = new Uint8Array(all.reduce((n, a) => n + a.length, 0));
    let at = 0;
    for (const a of all) { out.set(a, at); at += a.length; }
    return out;
  }
  let text = r.postData;
  if (text === undefined && r.hasPostData && e.networkId) text = ((await within(soft(send(where, 'Network.getRequestPostData', {requestId: e.networkId})), 2000, null)) || {}).postData;
  return text === undefined ? null : new TextEncoder().encode(text);
}

export const pairs = headers => (headers || []).map(h => [h.name, h.value]);
export const one = (list, name) => (list.find(([k]) => k.toLowerCase() === name) || [])[1] || '';

// A browser asks "may I?" before some requests to another address. The question itself is never part of a copy.
export const mayI = e => e.request.method === 'OPTIONS' && Object.keys(e.request.headers).some(k => k.toLowerCase() === 'access-control-request-method');
export const said = m => 'text' in m ? {text: m.text} : {b64: m.b64 || ''};
export const reply = (where, context, code) => soft(send(where, 'Runtime.evaluate', {expression: code, contextId: context}));
