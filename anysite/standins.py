"""Small scripts that stand in for parts of the browser on a copy, where the real part would need the
live site. They run before the site's own code; the site's code itself is not changed.

    STREAMS_JS                       live event streams (EventSource): plays a recorded stream with the pauses it
                                     had, then keeps still. Works in pages and in workers.
    service_worker_js(workers)       navigator.serviceWorker for sites that had a worker of their own, which
                                     never runs on a copy. workers: {origin: address of its script}
    CLOCK_MORE_JS                    the parts of the browser's clock that "Date" does not cover; runs after the
                                     clock itself (it asks the page's Date what time it is)
    later_js(milliseconds)           moves the browser's own clock, for trying a copy "in 400 days". Runs before
                                     everything else.
    workers_of(store) -> {origin: address}     the sites in a copy that had a worker of their own

The recorder writes how long after the start each event came as a comment in the stream (": +250"), and
": end 900" when the site itself ended it. Such lines are allowed in a stream, and every reader skips them.
"""
import json
from urllib.parse import urlsplit

AGAIN = ";again=1"                                 # in the Accept header: this stream is being reconnected

STREAMS_JS = """(() => { if (!self.EventSource || self.__cbStreams) return; Object.defineProperty(self, '__cbStreams', {value: 1});
  const get = self.fetch, sleep = ms => new Promise(r => setTimeout(r, ms)), T = performance.now.bind(performance);
  class EventSource extends EventTarget {
    #open = true;
    constructor(u, o) { super();
      try { this.url = new URL(u, self.document ? document.baseURI : location.href).href; }
      catch (e) { throw new DOMException("Cannot open an EventSource to '" + u + "'.", 'SyntaxError'); }
      this.withCredentials = !!(o && o.withCredentials); this.readyState = 0; this.onopen = this.onmessage = this.onerror = null;
      this.#run(); }
    #say(e) { if (!this.#open) return; const f = this['on' + e.type];
      if (typeof f === 'function') try { f.call(this, e); } catch (x) { setTimeout(() => { throw x; }); }
      this.dispatchEvent(e); }
    async #run() {
      for (let again = ''; this.#open; again = '%s') {
        let r, text = '';
        try { r = await get(this.url, {headers: {accept: 'text/event-stream' + again}, cache: 'no-store',
                                       credentials: this.withCredentials ? 'include' : 'same-origin'}); text = await r.text(); } catch (e) {}
        if (!this.#open) return;
        if (!r || r.status !== 200) { this.readyState = 2; this.#say(new Event('error')); this.#open = false; return; }
        this.readyState = 1; this.#say(new Event('open'));
        const start = T(), origin = new URL(this.url).origin; let id = '', name = '', data = [], retry = 3000, ended = -1;
        for (const line of text.split(/\\r\\n|\\n|\\r/)) {
          if (!this.#open) return;
          const at = /^: (\\+|end )(\\d+)$/.exec(line);
          if (at) { const wait = +at[2] - (T() - start); if (wait > 4) await sleep(wait); if (at[1] !== '+') ended = +at[2]; continue; }
          if (!line) { if (data.length) this.#say(new MessageEvent(name || 'message', {data: data.join('\\n'), lastEventId: id, origin})); name = ''; data = []; continue; }
          const m = /^([^:]*)(?:: ?(.*))?$/.exec(line), v = m[2] || '';
          if (m[1] === 'data') data.push(v); else if (m[1] === 'event') name = v; else if (m[1] === 'id') id = v;
          else if (m[1] === 'retry' && /^\\d+$/.test(v)) retry = +v;
        }
        if (ended < 0 || !this.#open) return;      // still open when the recording stopped: nothing more comes
        this.readyState = 0; this.#say(new Event('error')); await sleep(retry);
      } }
    close() { this.#open = false; this.readyState = 2; }
  }
  for (const [k, v] of [['CONNECTING', 0], ['OPEN', 1], ['CLOSED', 2]]) { EventSource[k] = v; EventSource.prototype[k] = v; }
  self.EventSource = EventSource; })();""" % AGAIN

_SERVICE_WORKER_JS = """(() => { if (!self.Navigator || !('serviceWorker' in navigator) || self.__cbNoWorker) return;
  Object.defineProperty(self, '__cbNoWorker', {value: 1});
  const known = %s[location.origin] || '';
  const made = (o, more) => Object.assign(o, more);
  const worker = u => made(new EventTarget(), {scriptURL: u, state: 'activated', onstatechange: null, onerror: null, postMessage() {}});
  const reg = u => { const r = made(new EventTarget(), {scope: new URL('./', u).href, active: worker(u), installing: null, waiting: null,
      onupdatefound: null, updateViaCache: 'imports', update: async () => r, unregister: async () => { gone = true; return true; },
      showNotification: async () => {}, getNotifications: async () => [],
      navigationPreload: {enable: async () => {}, disable: async () => {}, setHeaderValue: async () => {}, getState: async () => ({enabled: false, headerValue: 'true'})},
      pushManager: {getSubscription: async () => null, permissionState: async () => 'denied', subscribe: async () => { throw new DOMException('Not on a copy', 'NotAllowedError'); }},
      sync: {register: async () => {}, getTags: async () => []}}); return r; };
  let now = known ? reg(known) : null, gone = false, tell; const ready = new Promise(r => { tell = r; }); if (now) tell(now);
  const box = made(new EventTarget(), {oncontrollerchange: null, onmessage: null, onmessageerror: null, ready, startMessages() {},
    async register(u) { u = new URL(u, document.baseURI).href; if (!now || now.active.scriptURL !== u) now = reg(u); gone = false; tell(now); return now; },
    async getRegistration() { return now && !gone ? now : undefined; }, async getRegistrations() { return now && !gone ? [now] : []; }});
  Object.defineProperty(box, 'controller', {get: () => known && now ? now.active : null});
  Object.defineProperty(Navigator.prototype, 'serviceWorker', {configurable: true, enumerable: true, get: () => box});
})();"""


def service_worker_js(workers):
    return _SERVICE_WORKER_JS % json.dumps(workers).replace("<", "\\u003c")


def workers_of(store):
    out = {}
    for r in store.rows("SELECT address FROM exchanges WHERE request_headers LIKE '%\"service-worker\": \"script\"%' AND status=200"):
        p = urlsplit(r["address"])
        out[f"{p.scheme}://{p.netloc}"] = r["address"]
    for r in store.rows("SELECT DISTINCT address FROM exchanges WHERE source='worker'"):
        p = urlsplit(r["address"])
        out.setdefault(f"{p.scheme}://{p.netloc}", f"{p.scheme}://{p.netloc}/sw.js")
    return out


CLOCK_MORE_JS = """(() => { if (self.__cbClockMore) return; Object.defineProperty(self, '__cbClockMore', {value: 1});
  const now = () => Date.now();
  try { const P = Intl.DateTimeFormat.prototype, f = Object.getOwnPropertyDescriptor(P, 'format').get, parts = P.formatToParts;
    Object.defineProperty(P, 'format', {configurable: true, get() { const g = f.call(this); return d => g(d === undefined ? now() : d); }});
    P.formatToParts = function formatToParts(d) { return parts.call(this, d === undefined ? now() : d); }; } catch (e) {}
  try { const N = self.Temporal && Temporal.Now; if (N) { const zone = N.timeZoneId.bind(N), at = () => Temporal.Instant.fromEpochMilliseconds(now());
    const z = t => at().toZonedDateTimeISO(t === undefined ? zone() : t);
    Object.assign(N, {instant: at, zonedDateTimeISO: z, plainDateTimeISO: t => z(t).toPlainDateTime(), plainDateISO: t => z(t).toPlainDate(),
      plainTimeISO: t => z(t).toPlainTime()}); } } catch (e) {}
  try { const C = self.CookieStore && CookieStore.prototype, set = C && C.set;
    if (set) C.set = function (a, v) { if (a && typeof a === 'object' && a.expires > now()) { a = {...a}; delete a.expires; } return v === undefined ? set.call(this, a) : set.call(this, a, v); }; } catch (e) {}
})();"""

_LATER_JS = """(() => { if (self.__cbLater) return; Object.defineProperty(self, '__cbLater', {value: 1});
  const R = Date, more = %d, now = () => R.now() + more;
  class D extends R { constructor(...a) { a.length ? super(...a) : super(now()); } static now() { return now(); } }
  Object.defineProperty(D, 'name', {value: 'Date'}); const F = new Proxy(D, {apply: () => new D().toString()});
  D.prototype.constructor = F; self.Date = F;
  try { const T = performance.timeOrigin; Object.defineProperty(performance, 'timeOrigin', {configurable: true, get: () => T + more}); } catch (e) {}
})();"""


def later_js(milliseconds):
    return _LATER_JS % int(milliseconds)
