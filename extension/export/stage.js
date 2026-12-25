// A tab in which the pages of a copy are shown one after the other, to be looked at. Everything comes from the copy (core/replay.js).
//
//   const s = new Stage(copy); await s.start(windowId)      a tab of its own; hear(source, name, event) must be told what the browser says
//   await s.show(page)            page: {address, answer}   answer: what to give for that address (a page that came after pressing something)
//                                 -> {ok, url}
//   await s.snap() -> snapshot    see look.js; the pages in its frames are in their nodes as "f"
//   await s.press(path, kind, value) -> {moved: null or {address, answer}, lost: address or ''}
//   await s.end()                 s.methods: address -> how a button asked for something that is not in the copy
import {fromBase64, sha256Fast, utf8} from '../core/bytes.js';
import {inject} from '../core/inpage.js';
import {Replay} from '../core/replay.js';
import {bodyOf, one, pause, send, soft, web, within} from '../core/tab.js';
import {looker, onStage} from './look.js';

const FILE = 'cerebro: a file';
const LOOK = `(${looker})()`;

export class Stage extends Replay {
  constructor(copy) {
    super({copy, nearest: true});
    this.worlds = new Map(); this.arriving = false; this.answer = null; this.moved = null; this.trail = []; this.firstJar = null; this.held = null; this.methods = new Map();
  }

  get pageScript() { return this.before + inject(onStage) + this.storageScript() + this.after; }

  // first: only one of the tabs puts the site's databases back, and takes them away at the end.
  async start(windowId, tabId = 0, first = true) {
    await this.ready();
    if (!first) this.databases = [];
    this.firstJar = JSON.stringify(this.jar);
    this.tabId = tabId || (await chrome.tabs.create({windowId, url: 'about:blank', active: false})).id;
    this.tab = await this.take(this.tabId);
    const size = this.environment.viewport || {width: 1280, height: 800};
    await soft(send(this.tab.top, 'Emulation.setDeviceMetricsOverride', {width: size.width, height: size.height, deviceScaleFactor: this.environment.scale || 1, mobile: false}));
    await soft(send(this.tab.top, 'Emulation.setFocusEmulationEnabled', {enabled: true}));      // a tab in the background is drawn too
    // The browser draws nothing in a tab that nobody can see, and then lists that grow while somebody scrolls stand still. Somebody watches: us.
    await soft(send(this.tab.top, 'Page.startScreencast', {format: 'jpeg', quality: 1, maxWidth: 16, maxHeight: 16}));
    await soft(send(this.tab.top, 'Page.setDownloadBehavior', {behavior: 'deny'}));
    this.arriving = true;
    await this.fill(this.tab);
    this.arriving = false;
  }

  hear(source, name, e) {
    if (name === 'Page.javascriptDialogOpening') return void soft(send(source, 'Page.handleJavaScriptDialog', {accept: false}));
    if (name === 'Page.screencastFrame') return void soft(send(source, 'Page.screencastFrameAck', {sessionId: e.sessionId}));
    this.tab?.hear(source, name, e);
  }

  // ---------------------------------------------------------------- requests
  // Once a page is there, it may not be left: where it wanted to go is noted, and it stays as it is.
  async request(tab, where, e) {
    const r = e.request, main = e.resourceType === 'Document' && (!e.frameId || e.frameId === tab.mainFrame);
    if (!main || !web(r.url)) return super.request(tab, where, e);
    if (this.arriving) {
      if (!this.answer) return super.request(tab, where, e);
      const a = this.answer;
      this.answer = null;
      return tab.answer(where, e, a.status, a.headers.filter(([k]) => /^(content-type|content-security-policy)$/i.test(k)).map(([name, value]) => ({name, value})), a.b64);
    }
    const body = r.hasPostData || r.postData || r.postDataEntries ? await bodyOf(where, e, fromBase64) : null, low = {};
    for (const k in r.headers) low[k.toLowerCase()] = r.headers[k];
    this.moved = {address: r.url, answer: null};
    if (!['GET', 'HEAD'].includes(r.method)) {
      const a = await this.answerTo({method: r.method, address: r.url, headers: low, body, type: 'document', page: tab.url, tab: tab.id}), to = a && a.status >= 300 && a.status < 400 && one(a.headers, 'location');
      if (to) this.moved = {address: new URL(to, r.url).href, answer: null};
      else if (!a || a.status >= 400 || !a.bytes || !/html/.test(one([...a.headers, ...(a.own || [])], 'content-type'))) this.moved = {address: r.url, answer: null, lost: true};
      else this.moved.answer = {status: 200, headers: a.headers, bytes: a.bytes, sha: await sha256Fast(a.bytes)};
    }
    return tab.answer(where, e, 204, []);
  }

  // A PDF inside a page is shown by a part of the browser that throws every debugger out of the tab, so the page gets an empty one instead.
  // The real file goes into the ZIP all the same.
  async answerTo(asked) {
    const a = await super.answerTo(asked);
    return a && ['document', 'other'].includes(asked.type) && /^application\/(x-)?pdf/i.test(one([...a.headers, ...(a.own || [])], 'content-type')) ? {status: 200, headers: [['content-type', 'text/html']], bytes: utf8(`<title>${FILE}</title>`)} : a;
  }

  list(where, method, address, page, type, what, why) {
    super.list(where, method, address, page, type, what, why);
    this.trail.push({where, method, address, type, what});
  }

  event(tab, where, name, e) {
    if (name === 'Runtime.bindingCalled' && e.name === '__cbSay' && e.payload.includes('"opens"')) {
      try { const m = JSON.parse(e.payload); if (m.what === 'opens') { if (web(m.url)) this.moved = {address: m.url, answer: null}; return; } } catch (x) { /* another message */ }
    }
    return super.event(tab, where, name, e);
  }

  // ---------------------------------------------------------------- pages
  // Every page is seen as somebody sees it who opens it first: nothing pressed on another page has an effect here.
  async fresh() {
    await Promise.all(this.views().map(f => this.look(f, '__cbLook.clear()', 1000)));
    this.jar = JSON.parse(this.firstJar);
    for (const s of this.scripts.values()) s.done.then(() => s.identifier && soft(send(this.tab.top, 'Page.removeScriptToEvaluateOnNewDocument', {identifier: s.identifier})));
    this.scripts.clear(); this.asked.clear();
  }

  async show({address, answer = null}) {
    await this.letGo();
    await this.fresh();
    await soft(send(this.tab.top, 'Page.navigate', {url: 'about:blank'}));
    this.worlds.clear(); this.trail = []; this.moved = null; this.answer = answer; this.arriving = true;
    const before = this.tab.loads, r = await soft(send(this.tab.top, 'Page.navigate', {url: address})), end = Date.now() + 25000;
    if (!r || r.errorText && r.errorText !== 'net::ERR_ABORTED') { this.arriving = false; return {ok: false, url: address}; }
    while (!this.tab.closed && Date.now() < end && this.tab.loads === before) await pause(25);
    await this.settle(250, 12000, 400);              // some pages ask the same thing again until they like the answer
    await this.tab.everywhere('self.__cbFreeze && __cbFreeze()', 2500);
    await this.settle(100, 3000);
    this.arriving = false;
    return {ok: !this.tab.closed && web(this.tab.url), url: this.tab.url};
  }

  views() {
    const main = this.tab.mainFrame, all = [{id: main, where: this.tab.top}], known = new Map([[main, this.tab.top]]), here = [...this.tab.contexts.values()];
    // Frames in frames: the outer ones first.
    for (let more = true, left = [...this.tab.parents]; more;) {
      more = false;
      left = left.filter(([id, up]) => {
        if (!known.has(up)) return true;
        const c = here.find(x => x.frame === id), f = {id, up, where: c ? c.where : known.get(up), above: known.get(up)};
        known.set(id, f.where); all.push(f); more = true;
        return false;
      });
    }
    return all;
  }

  // Run something in our own world of a frame, which is made when it is not there (yet, or not any more).
  async look(f, expression, ms = 10000) {
    for (let i = 0; i < 2; i++) {
      let id = this.worlds.get(f.id);
      if (!id) {
        const w = await within(soft(send(f.where, 'Page.createIsolatedWorld', {frameId: f.id, worldName: 'cerebro-export'})), 3000, null);
        if (!w) return null;
        this.worlds.set(f.id, id = w.executionContextId);
        await soft(send(f.where, 'Runtime.evaluate', {expression: LOOK, contextId: id}));
      }
      const r = await within(soft(send(f.where, 'Runtime.evaluate', {expression, contextId: id, returnByValue: true, awaitPromise: true})), ms, null);
      if (r && r.result && !r.exceptionDetails) return r.result.value;
      if (r && r.exceptionDetails) console.warn('CEREBRO:', r.exceptionDetails.exception?.description || r.exceptionDetails.text);
      this.worlds.delete(f.id);
    }
    return null;
  }

  // Until nothing is asked for and nothing changes any more.
  async settle(quiet, most, net = Math.min(quiet, 120)) {
    const end = Date.now() + most;
    while (!this.tab.closed && Date.now() < end) {
      if (this.tab.waiting || Date.now() - this.tab.lastBusy < net) { await pause(15); continue; }
      const asked = this.tab.lastBusy;
      await Promise.all(this.views().map(f => this.look(f, `__cbLook.still(${quiet}, ${Math.max(50, end - Date.now())})`, end - Date.now() + 500)));
      if (!this.tab.waiting && this.tab.lastBusy === asked) return true;
    }
    return false;
  }

  // Down to the end of the page and back. When more came at the end, and it took its time, once more from there.
  async through(most = 15000) {
    const end = Date.now() + most;
    await Promise.all(this.views().map(async f => {
      for (let from = 0; Date.now() < end && !this.tab.closed;) {
        const high = await this.look(f, `__cbLook.through(${end - Date.now()}, ${from})`, end - Date.now() + 1000);
        if (!high) return;
        await this.settle(200, 6000);
        if (await this.look(f, '__cbLook.high()', 1000) <= high) return;
        from = high;
      }
    }));
  }

  async snap() {
    const all = this.views(), got = new Map();
    // Which frame is in which box of the page above it.
    await Promise.all(all.filter(f => f.up).map(async f => {
      const o = await soft(send(f.above, 'DOM.getFrameOwner', {frameId: f.id}));
      if (!o) { f.gone = true; return; }
      const up = all.find(x => x.id === f.up);
      if (!this.worlds.has(up.id)) await this.look(up, '1');
      const n = await soft(send(f.above, 'DOM.resolveNode', {backendNodeId: o.backendNodeId, executionContextId: this.worlds.get(up.id)}));
      if (n) await soft(send(f.above, 'Runtime.callFunctionOn', {objectId: n.object.objectId, functionDeclaration: 'function(id) { __cbLook.frames.set(this, id); }', arguments: [{value: f.id}]}));
    }));
    await Promise.all(all.filter(f => !f.gone).map(async f => { const s = await this.look(f, '__cbLook.snap()', 20000); if (s) got.set(f.id, JSON.parse(s)); }));
    const main = got.get(this.tab.mainFrame);
    if (!main) throw new Error('The page could not be read.');
    const put = n => {
      if (typeof n === 'string') return;
      if (n.frame) { const id = n.frame; n.f = got.get(id); delete n.frame; if (n.f && n.f.title === FILE) { delete n.f; return; } if (n.f) { got.delete(id); put(n.f.root); } }
      n.c.forEach(put); if (n.s) n.s.forEach(put);
    };
    put(main.root);
    return main;
  }

  async press(path, kind = 'press', value = '') {
    this.moved = null; this.trail = [];
    await this.letGo();
    let f = this.views()[0], at = path;
    for (let i; (i = at.search(/\/f(\/|$)/)) >= 0;) {
      const id = await this.look(f, `(() => { const e = __cbLook.at(${JSON.stringify(at.slice(0, i))}); return e && __cbLook.frames.get(e) || ''; })()`), next = this.views().find(x => x.id === id);
      if (!next) return null;
      f = next; at = at.slice(i + 2);
    }
    if (kind === 'hover') await this.hold(f, at);
    if (!await this.look(f, `__cbLook.press(${JSON.stringify(at)}, ${JSON.stringify(kind)}, ${JSON.stringify(value)})`)) return null;
    await this.settle(130, 5000);
    const lost = this.trail.find(t => ['missing', 'held', 'failed'].includes(t.where) && ['data', 'page', 'connection'].includes(t.what));
    if (lost) this.methods.set(lost.address, lost.method);
    if (this.moved && this.moved.lost) this.methods.set(this.moved.address, 'POST');
    return {moved: this.moved, lost: this.moved && this.moved.lost ? this.moved.address : lost ? lost.address : ''};
  }

  // The browser is told to draw this place as if the mouse were on it, until something else is pressed.
  async hold(f, path) {
    const ask = (m, p) => soft(send(f.where, m, p));
    await ask('DOM.enable'); await ask('CSS.enable'); await ask('DOM.getDocument', {depth: 0});
    await this.look(f, '1');
    const e = await ask('Runtime.evaluate', {expression: `__cbLook.at(${JSON.stringify(path)})`, contextId: this.worlds.get(f.id)}), n = e && e.result.objectId && await ask('DOM.requestNode', {objectId: e.result.objectId});
    if (n && n.nodeId) { await ask('CSS.forcePseudoState', {nodeId: n.nodeId, forcedPseudoClasses: ['hover']}); this.held = {where: f.where, nodeId: n.nodeId}; }
    else await ask('CSS.disable').then(() => ask('DOM.disable'));
  }

  async letGo() {
    if (!this.held) return;
    const {where, nodeId} = this.held;
    this.held = null;
    await soft(send(where, 'CSS.forcePseudoState', {nodeId, forcedPseudoClasses: []})); await soft(send(where, 'CSS.disable')); await soft(send(where, 'DOM.disable'));
  }

  async end() {
    if (!this.tab) return;
    this.arriving = true;
    await within(soft(this.sweep(this.tab)), 20000);
    this.stop();
    await soft(send(this.tab.top, 'Page.navigate', {url: 'about:blank'}));
    await soft(chrome.tabs.remove(this.tabId));
    await this.tab.detach();
  }
}
