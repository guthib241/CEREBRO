// "Open my copy". Every request of the tab is answered by CEREBRO from the saved copy, at the site's own
// addresses. What is not in the copy is refused and listed. Nothing goes to the real site.
import {ask, askBytes, fromBase64, LinkDown, toBase64} from './link.js';
import {bodyOf, mayI, reply, said, send, soft, Tab, web} from '../core/tab.js';

const text = s => toBase64(new TextEncoder().encode(s));

export class Opening {
  constructor(begin, stop) {
    this.begin = begin; this.stop = stop;
    this.pageScript = begin.page_script; this.workerScript = begin.worker_script;
    this.bindings = ['__cbSay'];
    this.patterns = [{urlPattern: '*', requestStage: 'Request'}];
    this.tabs = new Map(); this.here = null; this.filling = false;
  }

  setUp(q) {
    q('Network.setBypassServiceWorker', {bypass: true});
    const was = this.begin.environment, now = this.here;
    if (!now) return;
    if (was.user_agent && was.user_agent !== now.user_agent || String(was.languages) !== String(now.languages))
      q('Emulation.setUserAgentOverride', {userAgent: was.user_agent || now.user_agent, acceptLanguage: (was.languages || now.languages).join(',')});
    if (was.time_zone && was.time_zone !== now.time_zone) q('Emulation.setTimezoneOverride', {timezoneId: was.time_zone});
    if (was.language && was.language !== now.language) q('Emulation.setLocaleOverride', {locale: was.language});
    const media = [];
    if (was.colour_scheme && was.colour_scheme !== now.colour_scheme) media.push({name: 'prefers-color-scheme', value: was.colour_scheme});
    if (was.reduced_motion && was.reduced_motion !== now.reduced_motion) media.push({name: 'prefers-reduced-motion', value: was.reduced_motion});
    if (media.length) q('Emulation.setEmulatedMedia', {features: media});
    if (was.scale && was.scale !== now.scale) q('Emulation.setDeviceMetricsOverride', {width: 0, height: 0, deviceScaleFactor: was.scale, mobile: false});
  }

  async take(id) {
    const tab = new Tab(id, this);
    this.tabs.set(id, tab);
    try { await tab.attach(); } catch (e) { this.tabs.delete(id); throw e; }
    return tab;
  }

  // Put back what the site kept in the browser. own(origin): is what is there now from an earlier look at the copy?
  // Answers false, with nothing changed, when the person uses the real site in this window.
  async fill(tab, own) {
    const urls = [...new Set([...this.begin.hosts.flatMap(h => ['http://' + h + '/', 'https://' + h + '/']), this.begin.start])];
    const {cookies} = await send(tab.top, 'Network.getCookies', {urls});
    if (cookies.length && !own) return false;
    for (const c of cookies) await soft(send(tab.top, 'Network.deleteCookies', {name: c.name, domain: c.domain, path: c.path}));
    this.filling = true;
    try {
      for (const f of this.begin.fill) {
        await tab.go(f.origin + this.begin.blank, {quiet: 0, most: 10000});
        if (await tab.run(`(${this.begin.fill_script})(${f.have}, ${!!own})`, 30000) === 'in use') return false;
      }
    } finally { this.filling = false; }
    for (const c of this.begin.cookies) {
      const host = c.domain.replace(/^\./, ''), {domain, ...rest} = c;
      await soft(send(tab.top, 'Network.setCookie', {...rest, url: (c.secure ? 'https://' : 'http://') + host + c.path, ...(domain.startsWith('.') ? {domain} : {})}));
    }
    return true;
  }

  async request(tab, where, e) {
    const r = e.request, go = () => send(where, 'Fetch.continueRequest', {requestId: e.requestId});
    if (/^(data|blob|about|filesystem):/i.test(r.url)) return go();
    if (!web(r.url)) return tab.refuse(where, e);
    if (new URL(r.url).pathname === this.begin.blank) return tab.answer(where, e, 200, [{name: 'content-type', value: 'text/html'}], '');
    const low = {};
    for (const k in r.headers) low[k.toLowerCase()] = r.headers[k];
    if (mayI(e)) return tab.answer(where, e, 204, [['access-control-allow-origin', low.origin || '*'], ['access-control-allow-credentials', 'true'],
      ['access-control-allow-methods', low['access-control-request-method']], ['access-control-allow-headers', low['access-control-request-headers'] || '*'],
      ['access-control-allow-private-network', 'true']].map(([name, value]) => ({name, value})));
    const body = await bodyOf(where, e, fromBase64);
    const [a, bytes] = await askBytes('match', {tab: tab.id, method: r.method, url: r.url, headers: r.headers, type: e.resourceType,
      nav: e.resourceType === 'Document', frame: tab.frame(e.frameId), page: tab.url}, body);
    if (a.big) return this.big(tab, where, e, a);
    if (!a.saved && !a.status) return tab.refuse(where, e);
    return tab.answer(where, e, a.status, a.headers.map(([name, value]) => ({name, value})), toBase64(bytes));
  }

  // The browser takes no answer of hundreds of megabytes this way. The simple list hands such a file over.
  async big(tab, where, e, a) {
    if (e.resourceType !== 'Document') return tab.refuse(where, e);
    const {list} = await ask('hello'), to = list + 'file?u=' + encodeURIComponent(e.request.url);
    return tab.answer(where, e, 200, [{name: 'content-type', value: 'text/html; charset=utf-8'}], text(
      `<!doctype html><title>A big file</title><body style="font:17px/1.5 system-ui;max-width:34em;margin:12vh auto;padding:0 1.5em"><h1>This file is in your copy</h1>` +
      `<p>It is big (${Math.round(a.big / 1e6)} MB). <a href="${to.replace(/&/g, '&amp;').replace(/"/g, '&quot;')}" target="_blank" rel="noreferrer">Take it from the copy</a>.</p>`));
  }

  async trouble(tab, where, e, err) {
    await soft(tab.refuse(where, e));
    if (err instanceof LinkDown) this.stop(err.message);
    else if (!tab.closed) console.warn('CEREBRO:', e.request.url, err.message);
  }

  event(tab, where, name, e) {
    if (name !== 'Runtime.bindingCalled' || e.name !== '__cbSay') return;
    let m;
    try { m = JSON.parse(e.payload); } catch (x) { return; }
    const it = `self.__cbWS[${Number(m.id)}]`, opening = 'open' in m;
    tab.talk = (tab.talk || Promise.resolve()).then(async () => {
      const a = await ask('talk', {tab: tab.id, socket: `${where.sessionId || ''} ${e.executionContextId} ${m.id}`, page: tab.url,
        ...(opening ? {what: 'open', url: m.open} : {what: 'say', ...said(m)})}).catch(() => ({saved: false}));
      if (!a.saved) return opening && reply(where, e.executionContextId, `${it}.__go('fail')`);
      if (opening) await reply(where, e.executionContextId, `${it}.__go('open')`);
      for (const d of a.say) await reply(where, e.executionContextId, `${it}.__go('message', ${JSON.stringify(d)})`);
    });
  }

  end() {}
}
