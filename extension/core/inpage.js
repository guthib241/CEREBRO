// What runs inside the pages and workers of a tab that is being saved or shows a copy. These functions are handed to
// the browser as text (see inject), before a page's first script, so each may use only what is written inside it and
// its arguments. They talk to the extension through __cbSay (one JSON text each time).

export const inject = (f, ...args) => `(${f})(${args.map(a => JSON.stringify(a) ?? 'undefined').join(',').replace(/</g, '\\u003c').replace(/\u2028/g, '\\u2028').replace(/\u2029/g, '\\u2029')});\n`;

// How the parts below talk to the extension. The way out may open a moment later than the page.
export function speak() {
  if (self.__cbTell) return;
  const waiting = [], pump = () => { if (!self.__cbSay) return setTimeout(pump, 10); while (waiting.length) self.__cbSay(waiting.shift()); };
  Object.defineProperty(self, '__cbTell', {value: o => { waiting.push(JSON.stringify(o)); pump(); }});
}

// ---------------------------------------------------------------- while saving

// A page that is being left sends its last messages past every check ("mark as viewed", "time spent"). They change
// things on the site, so the page is not told that it is being left, and its ways to send such a message only say
// what they would have sent. Also: tell when the person presses something.
export function leaveQuietly() {
  if (self.__cbQuiet) return;
  Object.defineProperty(self, '__cbQuiet', {value: 1});
  const plain = self.fetch, held = u => { try { self.__cbTell({what: 'held', url: new URL(String(u && u.url || u), self.document ? document.baseURI : location.href).href}); } catch (e) { /* no address */ } };
  if (plain) self.fetch = function fetch(input, init) {
    try {
      if (init && init.keepalive) init = {...init, keepalive: false};
      else if (self.Request && input instanceof Request && input.keepalive) input = new Request(input, {keepalive: false});
    } catch (e) { return Promise.reject(e); }
    return init === undefined ? plain.call(self, input) : plain.call(self, input, init);
  };
  if (!self.document) return;
  const stop = e => { if (e.type !== 'visibilitychange' || document.visibilityState === 'hidden') e.stopImmediatePropagation(); };
  const may = document.featurePolicy, noUnload = may && may.allowsFeature && !may.allowsFeature('unload');
  for (const t of ['pagehide', 'unload', 'beforeunload', 'visibilitychange', 'freeze'])
    if (t !== 'unload' || !noUnload) try { addEventListener(t, stop, true); } catch (e) { /* not known here */ }
  if (Navigator.prototype.sendBeacon) Navigator.prototype.sendBeacon = function sendBeacon(u) { held(u); return true; };
  if (self.Request) try {
    self.Request = new Proxy(self.Request, {construct(T, a, n) { return Reflect.construct(T, a[1] && a[1].keepalive ? [a[0], {...a[1], keepalive: false}] : a, n); }});
  } catch (e) { /* fixed */ }
  if ('fetchLater' in self) self.fetchLater = u => { held(u); return {activated: false}; };
  try { self.print = () => {}; } catch (e) { /* fixed */ }
  const said = t => {
    const e = t && t.closest && t.closest('button,a,summary,label,input,select,[role],[onclick]') || t;
    if (!e || !e.getAttribute) return '';
    const own = /^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName) && !/^(button|submit|reset)$/.test(e.type);
    return (e.getAttribute('aria-label') || (own ? e.name : e.value || e.innerText) || e.title || '').trim().replace(/\s+/g, ' ').slice(0, 80);
  };
  const pressed = e => { if (e.isTrusted && (e.type !== 'keydown' || ['Enter', ' ', 'Spacebar'].includes(e.key))) self.__cbTell({what: 'pressed', label: said(e.target)}); };
  for (const t of ['pointerdown', 'keydown', 'click', 'change', 'drop']) addEventListener(t, pressed, true);
  addEventListener('click', e => {
    const a = e.target && e.target.closest && e.target.closest('a[ping],area[ping]');
    if (a) { for (const u of a.getAttribute('ping').split(/\s+/).filter(Boolean)) held(u); a.removeAttribute('ping'); }
  }, true);
}

// The browser does not let anyone watch a worker that several pages share. So each page gets one of its own, which
// looks the same to the page and can be watched like any other.
export function sharedAsOwn() {
  if (self.__cbShared) return;
  Object.defineProperty(self, '__cbShared', {value: 1});
  if (!self.document) {
    if (!self.DedicatedWorkerGlobalScope) return;
    addEventListener('message', e => {
      if (!e.data || e.data.__cbConnect !== 1) return;
      e.stopImmediatePropagation();
      const c = new MessageEvent('connect', {data: '', ports: e.ports, source: e.ports[0]});
      if (typeof self.onconnect === 'function') self.onconnect(c);
      dispatchEvent(c);
    });
    if (!('onconnect' in self)) self.onconnect = null;
    return;
  }
  if (!self.SharedWorker || !self.Worker) return;
  const W = self.Worker, all = new Map();
  self.SharedWorker = class SharedWorker extends EventTarget {
    constructor(u, o) {
      super();
      const name = typeof o === 'string' ? o : o && o.name || '', key = new URL(u, document.baseURI).href + ' ' + name, c = new MessageChannel();
      this.port = c.port1; this.onerror = null;
      if (!all.has(key)) all.set(key, new W(u, {...(typeof o === 'object' ? o : {}), name}));
      const w = all.get(key);
      w.addEventListener('error', e => { const n = new ErrorEvent('error', {message: e.message}); if (typeof this.onerror === 'function') this.onerror(n); this.dispatchEvent(n); });
      w.postMessage({__cbConnect: 1}, [c.port2]);
    }
  };
}

// Every message for a live connection first asks whether it may be sent, and everything said is written down.
export function recordSockets() {
  const N = self.WebSocket;
  if (!N || self.__cbTap) return;
  const all = {}, t0 = Date.now(), say = o => self.__cbTell(o);
  Object.defineProperty(self, '__cbTap', {value: all});
  let n = 0;
  const b64 = b => { let s = ''; for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode.apply(0, b.subarray(i, i + 8192)); return btoa(s); };
  const tell = (more, d) => {
    if (typeof d === 'string') return say({...more, text: d});
    if (d && d.arrayBuffer) return d.arrayBuffer().then(x => tell(more, x));
    say({...more, b64: b64(ArrayBuffer.isView(d) ? new Uint8Array(d.buffer, d.byteOffset, d.byteLength) : new Uint8Array(d))});
  };
  self.WebSocket = class WebSocket extends N {
    #id = ++n; #seq = 0; #line = []; #bye = null;
    constructor(u, p) {
      super(u, p === undefined ? [] : p); all[this.#id] = this;
      say({what: 'open', id: this.#id, url: this.url});
      this.addEventListener('message', e => tell({what: 'in', id: this.#id, ms: Date.now() - t0}, e.data));
      this.addEventListener('close', () => { say({what: 'close', id: this.#id}); delete all[this.#id]; });
    }
    send(d) {
      if (this.readyState !== 1) return super.send(d);
      const seq = ++this.#seq; this.#line.push({seq, d}); tell({what: 'out', id: this.#id, seq, ms: Date.now() - t0}, d);
    }
    close(...a) { if (this.#line.length && this.readyState === 1) this.#bye = a; else super.close(...a); }
    __cbGo(seq, ok) {
      const x = this.#line.find(y => y.seq === seq); if (x) x.ok = ok;
      while (this.#line.length && 'ok' in this.#line[0]) { const y = this.#line.shift(); if (y.ok && this.readyState === 1) super.send(y.d); }
      if (!this.#line.length && this.#bye) super.close(...this.#bye);
    }
  };
}

// Runs apart from the page's own scripts: says only THAT a password is being typed, never what it is.
export function watchPassword() {
  if (self.__cbPw) return;
  self.__cbPw = 1;
  const look = e => { const f = e.composedPath ? e.composedPath()[0] : e.target; if (f && f.type === 'password' && f.value) try { self.__cbPassword('typed'); } catch (x) { /* going away */ } };
  for (const t of ['input', 'change', 'focusout']) addEventListener(t, look, true);
}

export function environment() {
  return {viewport: {width: innerWidth, height: innerHeight}, scale: devicePixelRatio, user_agent: navigator.userAgent, language: navigator.language,
    languages: [...navigator.languages], time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    colour_scheme: matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light',
    reduced_motion: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'reduce' : 'no-preference', touch: navigator.maxTouchPoints > 0, capture_time: Date.now()};
}

// Everything a site keeps in the browser under its own address: localStorage, sessionStorage, IndexedDB. most: databases
// bigger than this many bytes are left out, and named in "left".
export async function readStorage(most) {
  const kinds = {i8: 'Int8Array', ui8: 'Uint8Array', ui8c: 'Uint8ClampedArray', i16: 'Int16Array', ui16: 'Uint16Array', i32: 'Int32Array',
    ui32: 'Uint32Array', f32: 'Float32Array', f64: 'Float64Array', bi64: 'BigInt64Array', bui64: 'BigUint64Array'};
  const b64 = b => { let s = ''; for (const c of b) s += String.fromCharCode(c); return btoa(s); };
  const ask = r => new Promise((y, n) => { r.onsuccess = () => y(r.result); r.onerror = () => n(r.error); });
  const plain = v => v === null || ['string', 'boolean'].includes(typeof v) || (typeof v === 'number' && isFinite(v) && !Object.is(v, -0)) ||
    (Array.isArray(v) ? v.every(plain) : typeof v === 'object' && Object.getPrototypeOf(v) === Object.prototype && Object.values(v).every(plain));
  const left = new Set(), items = s => { try { return Object.keys(s()).map(name => ({name, value: s().getItem(name)})); } catch (e) { return []; } };
  const pack = (v, c) => {
    if (v === undefined) return {v: 'undefined'};
    if (v === null) return {v: 'null'};
    if (typeof v === 'number' && (!isFinite(v) || Object.is(v, -0))) return {v: Object.is(v, -0) ? '-0' : String(v)};
    if (['string', 'number', 'boolean'].includes(typeof v)) return v;
    if (typeof v === 'bigint') return {bi: String(v)};
    if (v instanceof Date) return {d: v.toJSON()};
    if (v instanceof RegExp) return {r: {p: v.source, f: v.flags}};
    if (v instanceof ArrayBuffer) return {ab: {b: b64(new Uint8Array(v))}};
    for (const k in kinds) if (v instanceof self[kinds[k]]) return {ta: {b: b64(new Uint8Array(v.buffer, v.byteOffset, v.byteLength)), k}};
    if (c.seen.has(v)) return {ref: c.seen.get(v)};
    const id = ++c.n; c.seen.set(v, id);
    if (Array.isArray(v)) return {a: v.map(x => pack(x, c)), id};
    if (Object.getPrototypeOf(v) !== Object.prototype) c.odd = true;
    return {o: Object.keys(v).map(k => ({k, v: pack(v[k], c)})), id};
  };
  const out = {origin: location.origin, localStorage: items(() => localStorage), sessionStorage: items(() => sessionStorage), indexedDB: []};
  let size = 0;
  try {
    for (const {name, version} of await indexedDB.databases()) {
      const db = await ask(indexedDB.open(name)), stores = [];
      try {
        for (const s of db.objectStoreNames) {
          const st = db.transaction(s).objectStore(s), records = [], path = p => typeof p === 'string' ? {keyPath: p} : Array.isArray(p) ? {keyPathArray: p} : {};
          const indexes = [...st.indexNames].map(i => { const x = st.index(i); return {name: x.name, multiEntry: x.multiEntry, unique: x.unique, ...path(x.keyPath)}; });
          const about = {name: s, records, autoIncrement: st.autoIncrement, ...path(st.keyPath), indexes}, byKey = st.keyPath !== null;
          for (let r = await ask(st.openCursor()); r; r = await new Promise((y, n) => { r.request.onsuccess = () => y(r.request.result); r.request.onerror = () => n(r.request.error); r.continue(); })) {
            const x = {}, c = {seen: new Map(), n: 0};
            if (!byKey) { if (plain(r.primaryKey)) x.key = r.primaryKey; else x.keyEncoded = pack(r.primaryKey, c); }
            if (plain(r.value)) x.value = r.value; else x.valueEncoded = pack(r.value, c);
            if (c.odd) { left.add(name + ' / ' + s); continue; }
            size += JSON.stringify(x).length;
            if (size > most) { left.add(name + ' / ' + s); break; }
            records.push(x);
          }
          stores.push(about);
        }
      } finally { db.close(); }
      out.indexedDB.push({name, version, stores});
    }
  } catch (e) { left.add(String(e)); }
  out.left = [...left];
  return JSON.stringify(out);
}

// ---------------------------------------------------------------- on the copy

// The clock starts at the time of the saving and ticks. at: that time; opened: when the copy was opened (real time).
// After a quarter of an hour a new page starts again at that point, so that nothing on the copy ever runs out.
export function setClock(at, opened) {
  if (self.__cbClock) return;
  Object.defineProperty(self, '__cbClock', {value: 1});
  const R = Date, off = at - opened + Math.min(0, 900000 - (R.now() - opened)), now = () => R.now() + off;
  class D extends R { constructor(...a) { if (a.length) super(...a); else super(now()); } static now() { return now(); } }
  Object.defineProperty(D, 'name', {value: 'Date'});
  const F = new Proxy(D, {apply: () => new D().toString()});
  D.prototype.constructor = F; self.Date = F;
  try { const T = performance.timeOrigin; Object.defineProperty(performance, 'timeOrigin', {get: () => T + off}); } catch (e) { /* fixed */ }
  try { const f = Object.getOwnPropertyDescriptor(Intl.DateTimeFormat.prototype, 'format').get;
    Object.defineProperty(Intl.DateTimeFormat.prototype, 'format', {configurable: true, get() { const g = f.call(this); return d => g(d === undefined ? now() : d); }}); } catch (e) { /* fixed */ }
}

// The copy has its own cookies and storage. The person may use the real site in the same browser: what the copy keeps
// must never mix with that. So everything goes into this tab's own sessionStorage, which the browser forgets with the
// tab, and databases get another name. mark: that name's beginning. jar: {seq, cookies: [{name, value, domain, path, secure, host}]}.
export function ownStorage(mark, jar) {
  if (self.__cbOwn) return;
  Object.defineProperty(self, '__cbOwn', {value: 1});
  const patch = (o, k, v) => { try { Object.defineProperty(o, k, {configurable: true, ...v}); } catch (e) { /* fixed */ } };
  const strip = n => n.startsWith(mark) ? n.slice(mark.length) : n, tell = o => self.__cbTell(o);
  if (self.IDBFactory) {
    const I = IDBFactory.prototype, {open, deleteDatabase, databases} = I, name = Object.getOwnPropertyDescriptor(IDBDatabase.prototype, 'name').get;
    patch(I, 'open', {writable: true, value: function (n, ...v) { tell({what: 'kept'}); return open.call(this, mark + n, ...v); }});
    patch(I, 'deleteDatabase', {writable: true, value: function (n) { return deleteDatabase.call(this, mark + n); }});
    if (databases) patch(I, 'databases', {writable: true, value: async function () { return (await databases.call(this)).filter(d => d.name.startsWith(mark)).map(d => ({...d, name: strip(d.name)})); }});
    patch(IDBDatabase.prototype, 'name', {get() { return strip(name.call(this)); }});
  }
  if (self.CacheStorage) {
    const C = CacheStorage.prototype, {open, has, delete: gone, keys} = C;
    patch(C, 'open', {writable: true, value: function (n) { tell({what: 'kept'}); return open.call(this, mark + n); }});
    patch(C, 'has', {writable: true, value: function (n) { return has.call(this, mark + n); }});
    patch(C, 'delete', {writable: true, value: function (n) { return gone.call(this, mark + n); }});
    patch(C, 'keys', {writable: true, value: async function () { return (await keys.call(this)).filter(n => n.startsWith(mark)).map(strip); }});
    patch(C, 'match', {writable: true, value: async function (r, o) {
      for (const n of o && o.cacheName ? [o.cacheName] : await this.keys()) { const m = await (await this.open(n)).match(r, o); if (m) return m; } }});
  }
  if (self.StorageManager && StorageManager.prototype.getDirectory) {
    const get = StorageManager.prototype.getDirectory;
    patch(StorageManager.prototype, 'getDirectory', {writable: true, value: async function () { tell({what: 'kept'}); return (await get.call(this)).getDirectoryHandle(mark, {create: true}); }});
  }
  if (self.LockManager) {
    const {request, query} = LockManager.prototype;
    patch(LockManager.prototype, 'request', {writable: true, value: function (n, ...a) { return request.call(this, mark + n, ...a); }});
    patch(LockManager.prototype, 'query', {writable: true, value: async function () { const q = await query.call(this), f = l => l.filter(x => x.name.startsWith(mark)).map(x => ({...x, name: strip(x.name)}));
      return {held: f(q.held), pending: f(q.pending)}; }});
  }
  if (self.BroadcastChannel) {
    const B = self.BroadcastChannel, name = Object.getOwnPropertyDescriptor(B.prototype, 'name').get;
    self.BroadcastChannel = class BroadcastChannel extends B { constructor(n) { super(mark + n); } get name() { return strip(name.call(this)); } };
  }
  if (!self.document) return;

  let real = null;
  try { real = self.sessionStorage; real.length; } catch (e) { real = null; }          // a page shut in a sandbox has none
  const P = Storage.prototype, N = {getItem: P.getItem, setItem: P.setItem, removeItem: P.removeItem, clear: P.clear, key: P.key}, size = Object.getOwnPropertyDescriptor(P, 'length').get, views = new WeakMap();
  const read = k => real ? N.getItem.call(real, k) : null, write = (k, v) => N.setItem.call(real, k, v);
  if (real) {
    const view = first => {
      const keys = () => { const out = []; for (let i = 0, n = size.call(real); i < n; i++) { const k = N.key.call(real, i); if (k.startsWith(first)) out.push(k.slice(first.length)); } return out; };
      const v = {getItem: k => read(first + k), setItem: (k, x) => write(first + k, x), removeItem: k => N.removeItem.call(real, first + k), clear: () => keys().forEach(v.removeItem), key: i => keys()[i] ?? null, keys};
      const p = new Proxy(Object.create(P), {
        get: (t, k) => typeof k === 'symbol' || k in P ? (k === 'length' ? keys().length : P[k]) : v.getItem(k) ?? undefined,
        set: (t, k, x) => { if (typeof k === 'symbol') return false; v.setItem(k, String(x)); return true; },
        has: (t, k) => k in P || typeof k === 'string' && v.getItem(k) !== null,
        deleteProperty: (t, k) => { v.removeItem(String(k)); return true; },
        ownKeys: keys,
        getOwnPropertyDescriptor: (t, k) => { const x = typeof k === 'string' ? v.getItem(k) : null; return x === null ? undefined : {value: x, writable: true, enumerable: true, configurable: true}; },
        defineProperty: (t, k, d) => { v.setItem(String(k), String(d.value)); return true; },
      });
      views.set(p, v);
      return p;
    };
    const local = view('L|'), session = view('S|');
    for (const k of ['getItem', 'setItem', 'removeItem', 'clear', 'key']) patch(P, k, {writable: true, enumerable: true, value: {[k](...a) {
      const v = views.get(this); if (v && a.length < (k === 'setItem' ? 2 : k === 'clear' ? 0 : 1)) throw new TypeError('Not enough arguments');
      return v ? v[k](...(k === 'key' ? a : a.map(String))) : N[k].apply(this, a); }}[k]});
    patch(P, 'length', {enumerable: true, get() { const v = views.get(this); return v ? v.keys().length : size.call(this); }});
    patch(self, 'localStorage', {enumerable: true, get: () => local}); patch(self, 'sessionStorage', {enumerable: true, get: () => session});
    addEventListener('storage', e => {             // the other frames of this tab are told by the browser, under the names used here
      if (!e.isTrusted || e.key === null) return;
      e.stopImmediatePropagation();
      if (!/^[LS]\|/.test(e.key)) return;
      const n = new StorageEvent('storage', {key: e.key.slice(2), oldValue: e.oldValue, newValue: e.newValue, url: e.url});
      Object.defineProperty(n, 'storageArea', {value: e.key[0] === 'L' ? local : session});
      dispatchEvent(n);
    }, true);
    Object.defineProperty(self, '__cbFill', {value: have => {                             // what the site had kept, the first time an address is opened in this tab
      if (read('F|')) return;
      write('F|', '1');
      for (const [k, list] of [['L|', have.local], ['S|', have.session]]) for (const {name, value} of list || []) try { write(k + name, value); } catch (e) { /* full */ }
    }});
  }
  const fresh = () => { if (real) try { const s = JSON.parse(read('C|') || 'null'); if (s && s.seq > jar.seq) jar = s; } catch (e) { /* not ours */ } return jar; };
  try {
    for (const t of performance.getEntriesByType('navigation')[0].serverTiming || []) if (t.name === 'cbjar') {
      const j = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(t.description), c => c.charCodeAt(0))));
      if (j.seq > jar.seq) jar = j;
    }
  } catch (e) { /* none */ }
  const host = () => { try { return new URL(self.origin).hostname; } catch (e) { return location.hostname; } }, path = () => /^https?:/.test(location.protocol) ? location.pathname : '/', stamp = () => performance.timeOrigin + performance.now();
  const mine = c => (c.host ? host() === c.domain : host() === c.domain || host().endsWith('.' + c.domain)) && (!c.secure || self.isSecureContext) &&
    (path() === c.path || path().startsWith(c.path.endsWith('/') ? c.path : c.path + '/'));
  const put = line => {
    const [first, ...rest] = String(line).split(';'), at = first.indexOf('='), c = {name: at < 0 ? '' : first.slice(0, at).trim(), value: first.slice(at + 1).trim(), domain: host(), host: true, secure: false,
      path: path().replace(/\/[^/]*$/, '') || '/'};
    let over = false, age = null;
    for (const a of rest) {
      const i = a.indexOf('='), k = (i < 0 ? a : a.slice(0, i)).trim().toLowerCase(), v = i < 0 ? '' : a.slice(i + 1).trim();
      if (k === 'domain' && v) { const d = v.replace(/^\./, '').toLowerCase(); if (host() !== d && !host().endsWith('.' + d)) return; c.domain = d; c.host = false; }
      if (k === 'path' && v.startsWith('/')) c.path = v;
      if (k === 'secure') c.secure = true;
      if (k === 'max-age' && /^-?\d+$/.test(v)) age = Number(v);
      if (k === 'expires' && Date.parse(v) <= Date.now()) over = true;
    }
    change(c, age === null ? over : age <= 0);
  };
  const change = (c, gone) => {
    fresh();
    const cookies = jar.cookies.filter(x => !(x.name === c.name && x.domain === c.domain && x.path === c.path));
    if (!gone) cookies.push(c);
    jar = {seq: Math.max(stamp(), jar.seq + 1), cookies};
    keep();
    tell({what: 'cookie', cookie: c, gone, seq: jar.seq});
  };
  const keep = () => { if (real) try { write('C|', JSON.stringify(jar)); } catch (e) { /* full */ } };
  const visible = () => fresh().cookies.filter(mine).sort((a, b) => b.path.length - a.path.length);
  patch(Document.prototype, 'cookie', {enumerable: true, get() { return visible().map(c => c.name ? c.name + '=' + c.value : c.value).join('; '); }, set(v) { put(v); }});
  Object.defineProperty(self, '__cbJar', {value: j => { if (j.seq > jar.seq) { jar = j; keep(); } }});
  if (self.CookieStore) {
    const C = CookieStore.prototype, out = c => ({name: c.name, value: c.value}), which = n => typeof n === 'string' ? n : n && n.name;
    patch(C, 'getAll', {writable: true, value: async n => visible().filter(c => which(n) === undefined || c.name === which(n)).map(out)});
    patch(C, 'get', {writable: true, value: async n => visible().filter(c => c.name === which(n)).map(out)[0] ?? null});
    patch(C, 'set', {writable: true, value: async (n, v) => { const o = typeof n === 'object' ? n : {name: n, value: v};
      put(`${o.name}=${o.value}; path=${o.path || '/'}${o.domain ? '; domain=' + o.domain : ''}${o.expires ? '; expires=' + new Date(o.expires).toUTCString() : ''}`); }});
    patch(C, 'delete', {writable: true, value: async n => put(`${which(n)}=; path=${n && n.path || '/'}${n && n.domain ? '; domain=' + n.domain : ''}; max-age=0`)});
  }
}

// The site's own background worker never runs on the copy, but sites wait for it, so they are told that it does.
// was: did the site have one when it was saved?
export function noServiceWorker(was) {
  try {
    if (!navigator.serviceWorker || self.__cbSW) return;
    Object.defineProperty(self, '__cbSW', {value: 1});
    const E = () => new EventTarget(), worker = Object.assign(E(), {state: 'activated', scriptURL: '', postMessage() {}, onstatechange: null});
    const reg = Object.assign(E(), {active: worker, installing: null, waiting: null, scope: location.origin + '/', updateViaCache: 'imports',
      update: async () => reg, unregister: async () => true, getNotifications: async () => [], showNotification: async () => {}});
    const put = (k, v) => Object.defineProperty(ServiceWorkerContainer.prototype, k, {configurable: true, ...v});
    put('register', {value: async u => { try { worker.scriptURL = new URL(u, document.baseURI).href; } catch (e) { /* no address */ } return reg; }});
    put('ready', {get: () => Promise.resolve(reg)}); put('controller', {get: () => was ? worker : null});
    put('getRegistration', {value: async () => was ? reg : undefined}); put('getRegistrations', {value: async () => was ? [reg] : []});
    put('startMessages', {value() {}});
  } catch (e) { /* none here */ }
}

// Nothing of a copy may leave past the debugger: messages on leaving, live connections of other kinds.
export function staysHere() {
  if (self.__cbStays) return;
  Object.defineProperty(self, '__cbStays', {value: 1});
  if (self.Navigator && Navigator.prototype.sendBeacon) Navigator.prototype.sendBeacon = function sendBeacon() { return true; };
  const f = self.fetch;
  if (f) self.fetch = function fetch(a, o) {
    const m = String(o && o.method || a && a.method || 'GET').toUpperCase();
    if ((o && o.keepalive || a && a.keepalive) && m !== 'GET' && m !== 'HEAD') return Promise.resolve(new Response(null, {status: 204}));
    return f.apply(this, arguments);
  };
  if ('fetchLater' in self) self.fetchLater = () => ({activated: false});
  for (const k of ['RTCPeerConnection', 'webkitRTCPeerConnection', 'WebTransport']) if (k in self) try { Object.defineProperty(self, k, {configurable: true, writable: true, value: undefined}); } catch (e) { /* fixed */ }
}

// Live connections are played back by the extension.
export function playSockets() {
  if (self.__cbWS || !self.WebSocket) return;
  const all = {}, say = o => self.__cbTell(o);
  Object.defineProperty(self, '__cbWS', {value: all});
  let n = 0;
  class WebSocket extends EventTarget {
    constructor(u, p) {
      super();
      Object.assign(this, {url: String(new URL(u, location.href)).replace(/^http/, 'ws'), readyState: 0, binaryType: 'blob', protocol: [].concat(p || [])[0] || '', extensions: '', bufferedAmount: 0,
        onopen: null, onmessage: null, onerror: null, onclose: null});
      Object.defineProperty(this, '__cb', {value: ++n}); all[n] = this;
      say({what: 'open', id: n, url: this.url});
    }
    __go(what, a) {
      if (what === 'open') { this.readyState = 1; return this.__fire(new Event('open')); }
      if (what === 'fail') { this.readyState = 3; this.__fire(new Event('error')); return this.__fire(new CloseEvent('close', {code: 1006})); }
      let d = a.text;
      if (d === undefined) { d = Uint8Array.from(atob(a.b64), c => c.charCodeAt(0)).buffer; if (this.binaryType === 'blob') d = new Blob([d]); }
      if (this.readyState === 1) this.__fire(new MessageEvent('message', {data: d, origin: new URL(this.url).origin}));
    }
    __fire(e) { const f = this['on' + e.type]; if (typeof f === 'function') f.call(this, e); this.dispatchEvent(e); }
    send(d) {
      if (this.readyState === 0) throw new DOMException('not open', 'InvalidStateError');
      if (this.readyState > 1) return;
      if (typeof d === 'string') return say({what: 'say', id: this.__cb, text: d});
      const b64 = b => { let s = ''; for (const c of b) s += String.fromCharCode(c); say({what: 'say', id: this.__cb, b64: btoa(s)}); };
      if (d instanceof Blob) return void d.arrayBuffer().then(x => b64(new Uint8Array(x)));
      b64(ArrayBuffer.isView(d) ? new Uint8Array(d.buffer, d.byteOffset, d.byteLength) : new Uint8Array(d));
    }
    close(code) { if (this.readyState > 1) return; this.readyState = 3; setTimeout(() => this.__fire(new CloseEvent('close', {code: code || 1000, wasClean: true})), 0); }
  }
  for (const [k, v] of [['CONNECTING', 0], ['OPEN', 1], ['CLOSING', 2], ['CLOSED', 3]]) for (const o of [WebSocket, WebSocket.prototype]) Object.defineProperty(o, k, {value: v, enumerable: true});
  self.WebSocket = WebSocket;
}

// Puts one address's databases back, on an empty page of that address, before the copy is shown.
export async function fillDatabases(list) {
  const kinds = {i8: Int8Array, ui8: Uint8Array, ui8c: Uint8ClampedArray, i16: Int16Array, ui16: Uint16Array, i32: Int32Array, ui32: Uint32Array,
    f32: Float32Array, f64: Float64Array, bi64: BigInt64Array, bui64: BigUint64Array};
  const ask = r => new Promise((y, n) => { r.onsuccess = () => y(r.result); r.onerror = () => n(r.error); r.onblocked = () => n(new Error('in use')); });
  const bytes = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
  const open = (v, refs) => {
    if (v === undefined || v === null || typeof v !== 'object') return v;
    if ('ref' in v) return refs[v.ref];
    if ('v' in v) return {undefined: undefined, null: null, NaN, Infinity, '-Infinity': -Infinity, '-0': -0}[v.v];
    if ('d' in v) return new Date(v.d);
    if ('bi' in v) return BigInt(v.bi);
    if ('r' in v) return new RegExp(v.r.p, v.r.f);
    if ('ta' in v) return new kinds[v.ta.k](bytes(v.ta.b).buffer);
    if ('ab' in v) return bytes(v.ab.b).buffer;
    if ('a' in v) { const a = refs[v.id] = []; for (const x of v.a) a.push(open(x, refs)); return a; }
    if ('o' in v) { const o = refs[v.id] = {}; for (const {k, v: x} of v.o) if (k !== '__proto__') o[k] = open(x, refs); return o; }
    return v;
  };
  if (!self.__cbOwn) return 'not ready';           // these would be the person's own databases
  for (const d of await indexedDB.databases()) await ask(indexedDB.deleteDatabase(d.name)).catch(() => 0);
  for (const d of list) {
    const r = indexedDB.open(d.name, d.version);
    r.onupgradeneeded = () => { for (const s of d.stores) {
      const st = r.result.createObjectStore(s.name, {autoIncrement: s.autoIncrement, keyPath: s.keyPathArray ?? s.keyPath ?? null});
      for (const i of s.indexes) st.createIndex(i.name, i.keyPathArray ?? i.keyPath, {unique: i.unique, multiEntry: i.multiEntry}); } };
    const db = await ask(r);
    for (const s of d.stores) if (s.records.length) {
      const st = db.transaction(s.name, 'readwrite').objectStore(s.name);
      for (const x of s.records) await ask(st.add('value' in x ? x.value : open(x.valueEncoded, {}), 'key' in x ? x.key : open(x.keyEncoded, {})));
    }
    db.close();
  }
  return 'filled';
}

// Takes away what the copy kept outside its tab: only what carries the copy's own mark, whatever else is there.
export async function forget(mark) {
  const own = !!self.__cbOwn, ask = r => new Promise(y => { r.onsuccess = r.onerror = r.onblocked = () => y(); }), ours = n => own || n.startsWith(mark);
  try { for (const d of await indexedDB.databases()) if (ours(d.name)) await ask(indexedDB.deleteDatabase(d.name)); } catch (e) { /* none */ }
  try { for (const n of await caches.keys()) if (ours(n)) await caches.delete(n); } catch (e) { /* none */ }
  try { const d = await navigator.storage.getDirectory(); if (own) for await (const n of d.keys()) await d.removeEntry(n, {recursive: true}); } catch (e) { /* none */ }
  return own;
}
