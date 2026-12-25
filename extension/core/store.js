// Where copies of websites are kept, all inside this extension: the lists in IndexedDB, and the bodies (pages,
// pictures, films...) as files in the extension's private file storage, each kept once, named by its sha256.
// Every part of the extension may open it (background, side panel, other pages); several at the same time is fine.
//
//   const store = await openStore()
//   store.copies()                       [record], the newest first       store.info(id)     one record
//   store.create({name, start, ...})     a new Copy
//   store.copy(id)                       the Copy with this id (throws when there is none)
//   store.remove(id)                     delete a copy, and every body that no other copy uses -> {freed: bytes}
//   store.room()                         {used, free} in bytes
//   store.setting(name, otherwise)       store.set(name, value)
//   store.tidy()                         remove leftovers of a stop in the middle (called when the browser starts)
//
// A copy's record: {id, name, start, state, created, updated, bytes, environment, storage, ...}
//   state        "saving", "paused" (can be carried on) or "done"
//   environment  viewport {width, height}, scale, user_agent, language, languages, time_zone, colour_scheme,
//                reduced_motion, touch, capture_time (milliseconds)
//   storage      {cookies: [...], origins: [{origin, localStorage, indexedDB}], sessionStorage: {origin: {name: value}}}
//
// See class Copy for what can be done with one. All of it is asynchronous.
import {canonicalKey, addressFamily, pageName, strictKey, variantOf, withoutPasswords} from './key.js';
import {isText, namesASecret, Secrets, secretsInText} from './secrets.js';
import {Sha256, sha256Fast, text, toBase64, utf8} from './bytes.js';

// The disk (or what the browser allows us of it) is full. The message can be shown to the person as it is.
export class StoreFull extends Error {
  constructor() {
    super('There is no room left on this computer, so nothing more can be saved. Everything saved so far is kept. Free some space, or delete a copy you no longer need, then carry on.');
    this.name = 'StoreFull';
  }
}

const plain = e => e && (e.name === 'QuotaExceededError' || /quota|no space|disk.*full/i.test(e.message || '')) ? new StoreFull() : e;
const ask = r => new Promise((yes, no) => { r.onsuccess = () => yes(r.result); r.onerror = () => no(plain(r.error)); });
const done = t => new Promise((yes, no) => { t.oncomplete = () => yes(); t.onabort = t.onerror = () => no(plain(t.error || new Error('The list could not be written.'))); });
const all = (a, b) => IDBKeyRange.bound(a, [...a, []], false, false);

// name: [key, {index: path}]. Every list but the first three belongs to a copy and has its id in "copy".
const LISTS = {
  copies: [{keyPath: 'id'}, {}],
  settings: [{}, {}],
  bodies: [{keyPath: 'sha'}, {}],
  uses: [{keyPath: ['copy', 'sha']}, {sha: 'sha'}],
  pages: [{keyPath: 'id', autoIncrement: true}, {copy: 'copy', address: ['copy', 'address']}],
  exchanges: [{keyPath: 'id', autoIncrement: true}, {copy: 'copy', key: ['copy', 'key'], loose: ['copy', 'loose'], family: ['copy', 'family'], page: ['copy', 'page'], body: ['copy', 'body'], asked: ['copy', 'request_body']}],
  presses: [{keyPath: 'id', autoIncrement: true}, {copy: 'copy', page: ['copy', 'page']}],
  sockets: [{keyPath: 'id', autoIncrement: true}, {copy: 'copy', key: ['copy', 'key']}],
  frames: [{keyPath: 'id', autoIncrement: true}, {copy: 'copy', socket: 'socket'}],
  refused: [{keyPath: ['copy', 'key', 'page', 'reason']}, {copy: 'copy', key: ['copy', 'key']}],
  losses: [{keyPath: ['copy', 'key', 'reason']}, {copy: 'copy', key: ['copy', 'key']}],
  volatile: [{keyPath: ['copy', 'family', 'field']}, {copy: 'copy'}],
  secrets: [{keyPath: ['copy', 'value']}, {copy: 'copy'}],
  notes: [{keyPath: ['copy', 'kind', 'name']}, {copy: 'copy', kind: ['copy', 'kind']}],
};
const OF_A_COPY = Object.keys(LISTS).slice(3);     // "uses" too

let opened = null;

export function openStore() {
  opened ??= (async () => {
    const r = indexedDB.open('cerebro', 1);
    r.onupgradeneeded = () => {
      for (const [name, [key, indexes]] of Object.entries(LISTS)) {
        const s = r.result.createObjectStore(name, key);
        for (const i in indexes) s.createIndex(i, indexes[i]);
      }
    };
    const db = await ask(r), root = await navigator.storage.getDirectory();
    db.onversionchange = () => { db.close(); opened = null; };
    db.onclose = () => { opened = null; };
    return new Store(db, await root.getDirectoryHandle('bodies', {create: true}), await root.getDirectoryHandle('parts', {create: true}));
  })().catch(e => { opened = null; throw plain(e); });
  return opened;
}

class Store {
  constructor(db, bodies, parts) {
    this.db = db; this.bodies = bodies; this.parts = parts;
    this.folders = new Map(); this.open = new Map(); this.busy = new Map();
  }

  // One step in the lists: everything in it is written, or nothing. work(list) gives the list by name.
  async step(names, mode, work) {
    const t = this.db.transaction(names, mode, {durability: 'relaxed'}), over = done(t);
    over.catch(() => 0);
    try {
      const out = await work(name => t.objectStore(name), t);
      await over;
      return out;
    } catch (e) {
      try { t.abort(); } catch (x) { /* over already */ }
      throw plain(e);
    }
  }

  get(list, key) { return this.step([list], 'readonly', of => ask(of(list).get(key))); }
  put(list, value, key) { return this.step([list], 'readwrite', of => ask(of(list).put(value, key))); }

  async copies() { return (await this.step(['copies'], 'readonly', of => ask(of('copies').getAll()))).sort((a, b) => b.created - a.created); }
  info(id) { return this.get('copies', id); }

  async create({name = '', start = '', ...more} = {}) {
    const now = Date.now(), record = {id: crypto.randomUUID(), name, start, state: 'saving', created: now, updated: now, bytes: 0, environment: {}, storage: {}, ...more};
    await this.put('copies', record);
    return this.copy(record.id);
  }

  async copy(id) {
    if (!this.open.has(id)) {
      const c = new Copy(this, id);
      this.open.set(id, c.load().then(() => c, e => { this.open.delete(id); throw e; }));
    }
    return this.open.get(id);
  }

  async setting(name, otherwise = null) { return (await this.get('settings', name)) ?? otherwise; }
  set(name, value) { return this.put('settings', value, name); }

  async room() {
    const {usage = 0, quota = 0} = await navigator.storage.estimate();
    return {used: usage, free: Math.max(0, quota - usage)};
  }

  // Nobody may add a body at the moment when unused ones are being removed.
  adding(work) { return navigator.locks.request('cerebro-bodies', {mode: 'shared'}, work); }
  removing(work) { return navigator.locks.request('cerebro-bodies', work); }

  async remove(id) {
    const c = await this.open.get(id)?.catch(() => null);
    if (c) c.gone = true;
    this.open.delete(id);
    return this.removing(async () => {
      const shas = await this.step(['uses'], 'readonly', of => ask(of('uses').getAllKeys(all([id]))));
      await this.step(['copies', ...OF_A_COPY], 'readwrite', async of => {
        of('copies').delete(id);
        for (const list of OF_A_COPY) {
          const s = of(list);
          if (list === 'uses') { s.delete(all([id])); continue; }
          for (const k of await ask(s.index('copy').getAllKeys(id))) s.delete(k);
        }
      });
      return {freed: await this.dropUnused(shas.map(k => k[1]))};
    });
  }

  // Bodies in this list that no copy uses any more go. Only inside removing().
  async dropUnused(shas) {
    let freed = 0;
    const gone = await this.step(['uses', 'bodies'], 'readwrite', async of => {
      const out = [];
      for (const sha of shas) {
        if (await ask(of('uses').index('sha').count(sha))) continue;
        const b = await ask(of('bodies').get(sha));
        if (b) { freed += b.size; of('bodies').delete(sha); }
        out.push(sha);
      }
      return out;
    });
    for (const sha of gone) await (await this.folder(sha)).removeEntry(sha).catch(() => 0);
    return freed;
  }

  async tidy() {
    await this.removing(async () => {
      for await (const name of this.parts.keys()) await this.parts.removeEntry(name).catch(() => 0);
      const known = new Set(await this.step(['bodies'], 'readonly', of => ask(of('bodies').getAllKeys())));
      for await (const f of this.bodies.values())
        for await (const name of f.keys()) if (!known.has(name)) await f.removeEntry(name).catch(() => 0);
    });
  }

  // ---- bodies
  folder(sha) {
    const n = sha.slice(0, 2);
    if (!this.folders.has(n)) this.folders.set(n, this.bodies.getDirectoryHandle(n, {create: true}).catch(e => { this.folders.delete(n); throw plain(e); }));
    return this.folders.get(n);
  }

  // The body as a File: file.slice(from, to) and file.stream() read only what is asked for. null: not there.
  async file(sha) {
    try { return await (await (await this.folder(sha)).getFileHandle(sha)).getFile(); } catch (e) { if (e.name === 'NotFoundError') return null; throw plain(e); }
  }

  body(sha) { return this.get('bodies', sha); }

  // Write a body that is not there yet. Only inside adding().
  write(bytes, sha, isTextBody) {
    if (!this.busy.has(sha)) this.busy.set(sha, (async () => {
      if (await this.body(sha)) return;
      const h = await (await this.folder(sha)).getFileHandle(sha, {create: true}), w = await h.createWritable();
      try { await w.write(bytes); await w.close(); } catch (e) { await w.abort().catch(() => 0); throw e; }
      await this.put('bodies', {sha, size: bytes.length, text: isTextBody});
    })().catch(e => { throw plain(e); }).finally(() => this.busy.delete(sha)));
    return this.busy.get(sha);
  }
}

// One saved site.
//
//   info()                               its record                 update({...})    change some of it
//   addPage({address, title, how, came_from, document, note})       pages()
//   addExchange({...}) -> id             see below                  exchange(id)     exchanges({after, limit})     each() (one by one)
//   find({method, address, body, contentType, page, nth, document, variant, nearest}) -> {rung, exchange, count}
//   addBody(bytes, contentType) -> sha   bodyWriter()               for a file that comes in pieces: .add(bytes) ... .finish() -> {sha, size}, .drop()
//   file(sha) -> File or null            readBody(sha, from, to) -> Uint8Array        bodySize(sha)
//   addPress({page, control, label, changed, state}) -> id          updatePress(id, {...})       presses(page)
//   addSocket({address, page, protocol}) -> id      addFrame(socket, "in"/"out", text or bytes, ms)      endSocket(id)      sockets(address)
//   refuse({method, address, reason, page, detail, status, press, body, contentType})         refused()        wasRefused({method, address, body, contentType})
//   lose({address, reason, method, page, type, detail})             losses()          foundAgain(address, method)
//   notSaved()                           what a person should be told: [{address, reason, page, times, held}]
//   setStorage(state)                    addSecret(value, why)      noteSecrets(requestHeaders, headers, body)
//   learnVolatile(family, field)         volatileFor(family)
//   note(kind, name, value)   noted(kind, name)   notes(kind)   unnote(kind, name)   countNotes(kind)       any other lists a part needs
//   counts()                             {pages, exchanges, presses, sockets, refused, losses, bytes}
//   clean({final})                       go over everything with the sign-in values known by now -> [{address, what}] that could not be cleaned
//   addRaw(list, record)                 for reading in a copy from elsewhere: a record as exchanges(), pages()... give it, without "id"
//
// An exchange: {id, method, address, key, strict, loose, family, request_headers {}, request_body (sha), request_type, status,
//   headers [[name, value]] in the site's order, body (sha), size, body_state, time, page, visit, type, variant, source, press}
//   type         document, stylesheet, script, image, font, media, xhr, fetch, eventsource, manifest, ping, other
//   body_state   complete, refetched, stream, none, partial, failed
//   source       "site", or "worker" when the site's own service worker made the answer
export class Copy {
  constructor(store, id) { this.store = store; this.id = id; this.learned = new Map(); this.gone = false; this.seals = new Set(); }

  async load() {
    this.record = await this.store.info(this.id);
    if (!this.record) throw new Error('This copy is not there any more.');
    const {secrets, learned, seals} = await this.store.step(['secrets', 'volatile', 'notes'], 'readonly', async of => ({
      secrets: await ask(of('secrets').index('copy').getAll(this.id)), learned: await ask(of('volatile').index('copy').getAll(this.id)),
      seals: await ask(of('notes').index('kind').getAll([this.id, 'seal']))}));
    this.secrets = new Secrets(secrets.map(s => [s.value, s.stand, s.why]));
    this.told = this.secrets.size;                 // how many of them are written down
    for (const v of learned) this.fields(v.family).add(v.field);
    this.seals = new Set(seals.map(s => s.name));
  }

  async info() { return this.record = await this.store.info(this.id); }

  // Always read, change and write in one step: several places change the record.
  change(work) {
    return this.store.step(['copies'], 'readwrite', async of => {
      const r = await ask(of('copies').get(this.id));
      if (!r) throw new Error('This copy is not there any more.');
      work(r);
      r.updated = Date.now();
      of('copies').put(r);
      return this.record = r;
    });
  }

  update(values) { return this.change(r => Object.assign(r, values)); }
  setEnvironment(values) { return this.change(r => { r.environment = {...r.environment, ...values, capture_time: r.environment.capture_time ?? values.capture_time}; }); }

  list(name) { return this.store.step([name], 'readonly', of => ask(of(name).index('copy').getAll(this.id))); }
  async add(name, value) { return this.store.put(name, {copy: this.id, ...value}); }
  fix(name, key, work) {
    return this.store.step([name], 'readwrite', async of => { const x = await ask(of(name).get(key)); if (x) { work(x); of(name).put(x); } return x; });
  }

  // ---- sign-in values
  async addSecret(value, why = 'sign-in value', password = false) {
    const fresh = this.secrets.add(value, why, password);
    if (fresh) await this.tellSecrets();
    return fresh;
  }

  async tellSecrets() {
    if (this.told === this.secrets.size) return;
    const fresh = this.secrets.dump().slice(this.told);
    this.told = this.secrets.size;
    await this.store.step(['secrets'], 'readwrite', of => { for (const [value, stand, why] of fresh) of('secrets').put({copy: this.id, value, stand, why}); });
  }

  async noteSecrets(requestHeaders, headers, body = null) {
    const out = this.secrets.note(requestHeaders, headers, body);
    await this.tellSecrets();
    return out;
  }

  redact(data) { return this.secrets.clean(data); }
  cleanJson(value) { const s = JSON.stringify(value), c = this.redact(s); return c === s ? value : JSON.parse(c); }

  // ---- bodies
  async addBody(bytes, contentType = '') {
    if (typeof bytes === 'string') bytes = utf8(bytes);
    const t = isText(bytes, contentType), seen = t ? this.secrets.size : -1;
    let left = false;
    if (t) {
      this.noteSeals(bytes, contentType);
      const c = this.redact(bytes);
      if (c !== bytes) { if (await this.sealed(bytes)) left = true; else bytes = c; }
    }
    const sha = await sha256Fast(bytes);
    await this.store.adding(async () => { await this.store.write(bytes, sha, t); await this.use(sha, bytes.length, seen, left); });
    return sha;
  }

  // This copy uses this body. seen: how many sign-in values were known when it was last cleaned; -1 when it is not text.
  use(sha, size, seen, left = false) {
    return this.store.step(['uses', 'copies'], 'readwrite', async of => {
      const was = await ask(of('uses').get([this.id, sha]));
      if (was) { if (was.seen !== seen) of('uses').put({...was, seen: Math.min(was.seen, seen)}); return; }
      of('uses').put({copy: this.id, sha, size, seen, left});
      const r = await ask(of('copies').get(this.id));
      if (!r) throw new Error('This copy is not there any more.');
      r.bytes = (r.bytes || 0) + size;
      of('copies').put(r);
      this.record.bytes = r.bytes;
    });
  }

  // Every integrity value a page mentions: files that the browser checks byte by byte may not be changed.
  noteSeals(bytes, contentType) {
    if (!/html|javascript|json|^$/.test(contentType)) return;
    for (const [s] of text(bytes).matchAll(/sha(?:256|384|512)-[A-Za-z0-9+/]{40,}={0,2}/g)) if (!this.seals.has(s)) { this.seals.add(s); this.note('seal', s, 1).catch(() => 0); }
  }

  async sealed(bytes) {
    if (!this.seals.size) return false;
    for (const n of ['256', '384', '512']) if (this.seals.has(`sha${n}-` + toBase64(new Uint8Array(await crypto.subtle.digest('SHA-' + n, bytes))))) return true;
    return false;
  }

  async bodyWriter() {
    const name = crypto.randomUUID(), h = await this.store.parts.getFileHandle(name, {create: true}).catch(e => { throw plain(e); });
    const w = await h.createWritable(), sum = new Sha256(), copy = this, head = [];
    let size = 0;
    const drop = async () => { await w.abort().catch(() => 0); await copy.store.parts.removeEntry(name).catch(() => 0); };
    return {
      get size() { return size; },
      async add(bytes) {
        sum.add(bytes); size += bytes.length;
        if (size < 5_000_000) head.push(bytes); else head.length = 0;
        try { await w.write(bytes); } catch (e) { await drop(); throw plain(e); }
      },
      async finish(contentType = '') {
        try { await w.close(); } catch (e) { await drop(); throw plain(e); }
        if (size < 5_000_000) {                    // small enough to be text with a sign-in value in it
          const bytes = new Uint8Array(await (await h.getFile()).arrayBuffer()), sha = await copy.addBody(bytes, contentType);
          await copy.store.parts.removeEntry(name).catch(() => 0);
          return {sha, size};
        }
        const sha = sum.hex();
        await copy.store.adding(async () => {
          if (await copy.store.body(sha)) await copy.store.parts.removeEntry(name).catch(() => 0);
          else { await h.move(await copy.store.folder(sha), sha); await copy.store.put('bodies', {sha, size, text: false}); }
          await copy.use(sha, size, -1);
        });
        return {sha, size};
      },
      drop,
    };
  }

  file(sha) { return this.store.file(sha); }
  async bodySize(sha) { return (await this.store.body(sha))?.size ?? 0; }

  async readBody(sha, from = 0, to = undefined) {
    if (!sha) return new Uint8Array(0);
    const f = await this.file(sha);
    if (!f) throw new Error('A file is missing from the copy.');
    return new Uint8Array(await (from || to !== undefined ? f.slice(from, to) : f).arrayBuffer());
  }

  // ---- exchanges
  // {method, address, status, headers, body (bytes) or body_sha, request_headers, request_body (bytes), request_type, page, type,
  //  body_state, visit, source, press, time}. Sign-in values are taken out here, and those the answer hands out are remembered.
  async addExchange(x) {
    const {asked, headers} = await this.noteSecrets(x.request_headers, x.headers, x.body || null);
    const type = (headers.find(([k]) => k.toLowerCase() === 'content-type') || [])[1] || '';
    let body = x.body_sha || null, ask_ = null, bytes = null;
    if (x.body && !body) body = await this.addBody(x.body, type);
    if (x.request_body && x.request_body.length) {
      bytes = this.redact(withoutPasswords(x.request_body, x.request_type || ''));
      ask_ = await this.addBody(bytes, x.request_type || 'text/plain');
    }
    const address = this.redact(x.address), row = {method: x.method.toUpperCase(), address, request_headers: this.cleanJson(asked), request_body: ask_, request_type: x.request_type || '',
      status: x.status || 0, headers: this.cleanJson(headers), body, size: body ? await this.bodySize(body) : 0, body_state: x.body_state || 'complete', time: x.time || Date.now(),
      page: this.redact(pageName(x.page || '')), visit: x.visit || 0, type: x.type || 'other', variant: variantOf(x.request_headers), source: x.source || 'site', press: x.press ?? null};
    this.names(row, bytes);
    return this.add('exchanges', row);
  }

  names(row, requestBody) {
    const a = [row.method, row.address, requestBody, row.request_type];
    row.family = addressFamily(row.method, row.address);
    row.key = canonicalKey(...a); row.strict = strictKey(...a); row.loose = canonicalKey(...a, this.fields(row.family));
  }

  exchange(id) { return this.store.get('exchanges', id); }
  // Another body for an exchange that was still growing (a live stream). The one it had goes when nothing else uses it.
  async replaceBody(id, bytes, contentType = '') {
    const sha = await this.addBody(bytes, contentType), size = await this.bodySize(sha);
    let was = null;
    await this.fix('exchanges', id, x => { was = x.body; Object.assign(x, {body: sha, size}); });
    if (!was || was === sha) return;
    const others = await this.store.step(['exchanges'], 'readonly', async of => await ask(of('exchanges').index('body').count([this.id, was])) + await ask(of('exchanges').index('asked').count([this.id, was])));
    if (others) return;
    await this.store.removing(async () => {
      await this.store.step(['uses', 'copies'], 'readwrite', async of => {
        const u = await ask(of('uses').get([this.id, was])), r = await ask(of('copies').get(this.id));
        of('uses').delete([this.id, was]);
        if (u && r) of('copies').put({...r, bytes: Math.max(0, r.bytes - u.size)});
      });
      await this.store.dropUnused([was]);
    });
  }

  updateExchange(id, values) { return this.fix('exchanges', id, x => Object.assign(x, values)); }

  // Up to limit of them in the order they were saved, after the one with this id.
  exchanges({after = 0, limit = 500} = {}) {
    return this.store.step(['exchanges'], 'readonly', of => ask(of('exchanges').index('copy').getAllKeys(this.id)).then(keys => {
      const mine = keys.filter(k => k > after).slice(0, limit);
      return Promise.all(mine.map(k => ask(of('exchanges').get(k))));
    }));
  }

  async *each() {
    for (let after = 0; ;) {
      const some = await this.exchanges({after});
      yield* some;
      if (some.length < 500) return;
      after = some[some.length - 1].id;
    }
  }

  // The saved answer to a request, and how it was found:
  //   exact    the same request (sign-in values aside)
  //   loose    the same but for parameters learned to change on every load; only when every candidate is the same answer
  //   nearest  only with nearest: true. Candidates differ, the first saved one is given; count it as approximate
  //   miss     not in the copy
  // page, nth: the page asking and how many times it asked before: a request repeated with different answers is answered in
  // the saved order and stays on the last one. document: true when a page is being opened, false when it is anything else.
  async find({method = 'GET', address, body = null, contentType = '', page = '', nth = 0, document = null, variant = '', nearest = false}) {
    method = method.toUpperCase(); address = this.redact(address);
    if (body && body.length) body = this.redact(withoutPasswords(body, contentType));
    const a = [method, address, body, contentType], by = (index, key) => this.store.step(['exchanges'], 'readonly', of => ask(of('exchanges').index(index).getAll([this.id, key])));
    const alike = rows => new Set(rows.map(r => r.body + ' ' + r.status)).size === 1, pick = rows => choose(rows, pageName(page), nth, document);
    let rows = candidates(await by('key', canonicalKey(...a)), document, variant);
    if (!rows.length && method === 'HEAD') {
      const got = await this.find({address, page, nth, variant, nearest});
      if (got.exchange) return got;
    }
    if (rows.length) {
      const strict = strictKey(...a), same = rows.filter(r => r.strict === strict);
      if (same.length || alike(rows)) return {rung: 'exact', exchange: pick(same.length ? same : rows), count: rows.length};
      return nearest ? {rung: 'nearest', exchange: pick(rows), count: rows.length} : {rung: 'miss', exchange: null, count: rows.length};
    }
    const learned = this.learned.get(addressFamily(method, address));
    if (learned && learned.size) {
      rows = candidates(await by('loose', canonicalKey(...a, learned)), document, variant);
      if (rows.length && alike(rows)) return {rung: 'loose', exchange: pick(rows), count: rows.length};
      if (rows.length && nearest) return {rung: 'nearest', exchange: pick(rows), count: rows.length};
    }
    return {rung: 'miss', exchange: null, count: rows.length};
  }

  // ---- parameters that change on every load of a page
  fields(family) { if (!this.learned.has(family)) this.learned.set(family, new Set()); return this.learned.get(family); }
  volatileFor(family) { return new Set(this.learned.get(family)); }

  async learnVolatile(family, field) {
    if (this.fields(family).has(field)) return;
    this.fields(family).add(field);
    await this.add('volatile', {family, field});
    for (const r of await this.store.step(['exchanges'], 'readonly', of => ask(of('exchanges').index('family').getAll([this.id, family])))) {
      this.names(r, r.request_body ? await this.readBody(r.request_body) : null);
      await this.store.put('exchanges', r);
    }
  }

  // ---- pages, presses, sockets
  // how: "start", "link", "press", "in-app" (the site changed the address itself, without loading a page), "person".
  // document: the page that was really loaded for it.
  addPage({address, title = '', how = '', came_from = '', document = '', note = ''}) {
    const name = this.redact(pageName(address)), now = Date.now(), doc = this.redact(pageName(document)), from = this.redact(pageName(came_from));
    title = this.redact(title);
    return this.store.step(['pages'], 'readwrite', async of => {
      const x = await ask(of('pages').index('address').get([this.id, name]));
      if (!x) return ask(of('pages').add({copy: this.id, address: name, title, how, came_from: from, document: doc, first_seen: now, last_seen: now, note}));
      Object.assign(x, {last_seen: now, title: title || x.title, note: note || x.note, how: how && (!x.how || x.how === 'in-app') ? how : x.how, document: x.document || doc});
      return ask(of('pages').put(x));
    });
  }

  pages() { return this.list('pages'); }
  page(address) { return this.store.step(['pages'], 'readonly', of => ask(of('pages').index('address').get([this.id, this.redact(pageName(address))]))); }
  addPress({page = '', control = '', label = '', changed = '', visit = 0, state = 'done'}) { return this.add('presses', {page: this.redact(pageName(page)), control, label, changed, visit, time: Date.now(), state}); }
  updatePress(id, values) { return this.fix('presses', id, x => Object.assign(x, values)); }
  async presses(page = '') { const name = this.redact(pageName(page)); return (await this.list('presses')).filter(p => !page || p.page === name); }

  addSocket({address, page = '', protocol = '', visit = 0}) {
    address = this.redact(address);
    return this.add('sockets', {address, key: canonicalKey('SOCKET', address), page: this.redact(pageName(page)), protocol, time: Date.now(), visit, state: 'open'});
  }

  addFrame(socket, direction, data, ms = 0) { return this.add('frames', {socket, direction, data: this.redact(data), ms: Math.round(ms)}); }
  endSocket(id) { return this.fix('sockets', id, x => { x.state = 'closed'; }); }

  // Saved live connections, each with its "frames": [[direction, text or bytes, ms]].
  async sockets(address = '') {
    const key = address && canonicalKey('SOCKET', this.redact(address)), rows = (await this.list('sockets')).filter(s => !address || s.key === key);
    for (const s of rows) s.frames = (await this.store.step(['frames'], 'readonly', of => ask(of('frames').index('socket').getAll(s.id)))).map(f => [f.direction, f.data, f.ms]);
    return rows;
  }

  // ---- what is not in the copy
  count1(list, key, value) {
    return this.store.step([list], 'readwrite', async of => { const x = await ask(of(list).get(key)); of(list).put(x ? {...x, times: x.times + 1} : value); });
  }

  // Something the safety rules held back. The same thing twice is listed once, with a count.
  refuse({method = 'GET', address, reason, page = '', detail = '', status = 0, press = null, body = null, contentType = ''}) {
    address = this.redact(address); page = this.redact(pageName(page)); method = method.toUpperCase();
    const key = canonicalKey(method, address, body && this.redact(withoutPasswords(body, contentType)), contentType);
    return this.count1('refused', [this.id, key, page, reason], {copy: this.id, method, address, key, page, reason, detail: this.redact(detail), status, press, time: Date.now(), times: 1});
  }

  refused() { return this.list('refused'); }

  // The record of it, or null. status: what the page got instead of an answer (0: an error).
  async wasRefused({method = 'GET', address, body = null, contentType = ''}) {
    const key = canonicalKey(method, this.redact(address), body && body.length ? this.redact(withoutPasswords(body, contentType)) : null, contentType);
    return (await this.store.step(['refused'], 'readonly', of => ask(of('refused').index('key').get([this.id, key])))) || null;
  }

  // Something that should have been saved and was not. reason: a short plain sentence for the person.
  lose({address, reason, method = 'GET', page = '', type = '', detail = ''}) {
    address = this.redact(address); method = method.toUpperCase();
    const key = canonicalKey(method, address);
    return this.count1('losses', [this.id, key, reason], {copy: this.id, method, address, key, page: this.redact(pageName(page)), type, reason, detail: this.redact(String(detail).slice(0, 500)), time: Date.now(), times: 1});
  }

  losses() { return this.list('losses'); }

  foundAgain(address, method = 'GET') {
    const key = canonicalKey(method, this.redact(address));
    return this.store.step(['losses'], 'readwrite', async of => { for (const k of await ask(of('losses').index('key').getAllKeys([this.id, key]))) of('losses').delete(k); });
  }

  async notSaved() {
    const row = held => ({address, reason, page, times, time, method}) => ({address, reason, page, times, time, method, held});
    return [...(await this.losses()).map(row(false)), ...(await this.refused()).map(row(true))].sort((a, b) => a.time - b.time);
  }

  // ---- what the site keeps in the browser. HttpOnly cookies are dropped here; their values are remembered as sign-in values.
  async setStorage(state) {
    const seen = (name, value) => {
      if (namesASecret(String(name).split(/[:./]/).pop())) this.secrets.add(String(value).replace(/^"+|"+$/g, ''), String(name));
      for (const [v, n] of secretsInText(String(value))) this.secrets.add(v, n);
    };
    const cookies = (state.cookies || []).filter(c => { if (c.httpOnly || namesASecret(c.name)) this.secrets.cookie(c.value); return !c.httpOnly; });
    for (const o of state.origins || []) for (const {name, value} of o.localStorage || []) seen(name, value);
    for (const o of Object.values(state.sessionStorage || {})) for (const name in o) seen(name, o[name]);
    await this.tellSecrets();
    const storage = this.cleanJson({...state, cookies});
    return this.change(r => { r.storage = storage; });
  }

  // ---- small lists that other parts keep with a copy (a waiting line of pages, settings of a run...)
  note(kind, name, value) { return this.store.put('notes', {copy: this.id, kind, name, value}); }
  async noted(kind, name) { return (await this.store.get('notes', [this.id, kind, name]))?.value; }
  unnote(kind, name) { return this.store.step(['notes'], 'readwrite', of => ask(of('notes').delete([this.id, kind, name]))); }
  async notes(kind) { return (await this.store.step(['notes'], 'readonly', of => ask(of('notes').index('kind').getAll([this.id, kind])))).map(({name, value}) => ({name, value})); }
  countNotes(kind) { return this.store.step(['notes'], 'readonly', of => ask(of('notes').index('kind').count([this.id, kind]))); }

  counts() {
    const lists = ['pages', 'exchanges', 'presses', 'sockets', 'refused', 'losses'];
    return this.store.step([...lists, 'copies'], 'readonly', async of => {
      const n = await Promise.all(lists.map(l => ask(of(l).index('copy').count(this.id))));
      return {...Object.fromEntries(lists.map((l, i) => [l, n[i]])), bytes: (await ask(of('copies').get(this.id)))?.bytes || 0};
    });
  }

  addRaw(list, record) {
    if (!OF_A_COPY.includes(list) || list === 'secrets') throw new Error('No such list: ' + list);
    const {id, ...rest} = record;
    return this.add(list, rest);
  }

  // Go over what was saved before a sign-in value was known. final: the copy is finished, so the list of sign-in values goes.
  async clean({final = false} = {}) {
    const known = this.secrets.size, old = known ? (await this.store.step(['uses'], 'readonly', of => ask(of('uses').getAll(all([this.id]))))).filter(u => u.seen >= 0 && (u.seen < known || u.left)) : [];
    const left = [], unused = [];
    for (const u of old) {
      const bytes = await this.readBody(u.sha), c = this.redact(bytes);
      if (c !== bytes && await this.sealed(bytes)) {
        const row = await this.store.step(['exchanges'], 'readonly', of => ask(of('exchanges').index('body').get([this.id, u.sha])));
        left.push({address: row ? row.address : '', what: this.secrets.stillIn(bytes).join(', ')});
        continue;
      }
      if (c !== bytes) {
        const sha = await sha256Fast(c);
        await this.store.adding(async () => { await this.store.write(c, sha, true); await this.use(sha, c.length, known); });
        await this.store.step(['exchanges', 'uses', 'copies'], 'readwrite', async of => {
          for (const r of await ask(of('exchanges').index('body').getAll([this.id, u.sha]))) of('exchanges').put({...r, body: sha});
          for (const r of await ask(of('exchanges').index('asked').getAll([this.id, u.sha]))) of('exchanges').put({...r, request_body: sha});
          of('uses').delete([this.id, u.sha]);
          const r = await ask(of('copies').get(this.id));
          of('copies').put({...r, bytes: Math.max(0, r.bytes - u.size)});
        });
        unused.push(u.sha);
      } else await this.store.put('uses', {...u, seen: known});
    }
    if (unused.length) await this.store.removing(() => this.store.dropUnused(unused));
    if (known && known !== this.cleaned) await this.cleanLists(unused.length > 0);
    this.cleaned = known;
    if (final) {
      await this.store.step(['secrets'], 'readwrite', async of => { for (const k of await ask(of('secrets').index('copy').getAllKeys(this.id))) of('secrets').delete(k); });
      this.secrets = new Secrets(); this.told = 0; this.cleaned = 0;
      await this.store.step(['uses'], 'readwrite', async of => { for (const u of await ask(of('uses').getAll(all([this.id])))) if (u.seen > 0) of('uses').put({...u, seen: 0}); });
      await this.update({not_cleaned: left});
    }
    return left;
  }

  async cleanLists(bodiesChanged) {
    for (const list of ['exchanges', 'pages', 'presses', 'sockets', 'frames', 'refused', 'losses', 'notes']) {
      const keys = await this.store.step([list], 'readonly', of => ask(of(list).index('copy').getAllKeys(this.id)));
      for (const k of keys) {
        const x = await this.store.get(list, k);
        if (!x) continue;
        const {copy, ...rest} = x, s = JSON.stringify(rest), c = this.redact(s);
        let out = x;
        if (c !== s) out = {...x, ...JSON.parse(c), ...(x.data instanceof Uint8Array ? {data: this.redact(x.data)} : {})};
        if (out === x && !(bodiesChanged && list === 'exchanges' && x.request_body)) continue;
        if (list === 'exchanges') this.names(out, out.request_body ? await this.readBody(out.request_body) : null);
        if (out.key && list !== 'exchanges') out.key = list === 'sockets' ? canonicalKey('SOCKET', out.address) : c !== s ? this.redact(x.key) : x.key;
        await this.store.step([list], 'readwrite', of => {
          if (typeof k !== 'number') of(list).delete(k);
          of(list).put(out);
        });
      }
    }
    await this.change(r => { for (const k of ['name', 'start', 'environment', 'storage']) if (r[k]) r[k] = this.cleanJson(r[k]); });
  }
}

function candidates(rows, document, variant) {
  for (const better of [r => r.body_state !== 'failed', r => r.variant === variant,
    r => r.status < 400,                           // a "sign in again" before the real answer is no use offline
    r => r.source === 'worker',                    // what the page really received
    r => document === null || (r.type === 'document') === document]) {
    const good = rows.filter(better);
    if (good.length) rows = good;
  }
  return rows;
}

function choose(rows, page, nth, document) {
  if (document) return rows[rows.length - 1];
  if (page) { const mine = rows.filter(r => r.page === page); if (mine.length) rows = mine; }
  const last = rows[rows.length - 1].visit;
  rows = rows.filter(r => r.visit === last);
  return rows[Math.min(Math.max(nth, 0), rows.length - 1)];
}
