// The full copy as one file: the recording itself, to be opened with "Open my copy" on another computer, or by the CEREBRO program.
//
//   await fullCopy(copy, zip, {told, stopper}) -> {left_out}      copy: a finished Copy; zip: see zip.js, not closed here
//   await readCopy(file, {told, stopper}) -> {copy: id, name, pages, damaged}      file: a File, in any page of the extension or its background
//   await tidyReading()        remove what was left of a reading that was cut off
//
// The file is an ordinary ZIP file whose name ends in ".cerebro". In it, in this order:
//   cerebro.json         {format: "cerebro-copy", version: 1, made, by, record: {name, start, created, environment, storage, bytes}, lists: {name: rows}, bodies: number}
//   lists/<name>.jsonl   one record in each line, as core/store.js describes them; "id" only so that others in the same file can point at it.
//                        Bytes are written as {"$bytes": base64}. Lists: volatile, pages, presses, exchanges, sockets, frames, refused, losses, notes
//   bodies/<sha256>      pages, pictures, films...; each once, named by the sha256 of what is in it
// anysite/extimport.py reads it into the store of the CEREBRO program.
//
// Values that sign somebody in are never in it: they were taken out when the saving was finished. An answer in which one could not be
// taken out (see "left" of clean() in core/store.js) is not put in; it is listed as not saved instead.
import {fromBase64, toBase64} from '../core/bytes.js';
import {one, soft, web} from '../core/tab.js';
import {openStore} from '../core/store.js';
import {pageName} from '../core/key.js';
import {readZip} from './zip.js';

export const FORMAT = 'cerebro-copy', VERSION = 1;
const LISTS = ['volatile', 'pages', 'presses', 'exchanges', 'sockets', 'frames', 'refused', 'losses', 'notes'];
const NOT_NOTES = new Set(['seal', 'opened']);     // only mean something in the browser that made them
const TIGHT = /^(image\/(?!svg|bmp)|video\/|audio\/|font\/|application\/(zip|pdf|gzip|x-7z|x-rar|font))/;
const stopped = () => Object.assign(new Error('Stopped.'), {stopped: true});
const text = (k, v) => v instanceof Uint8Array ? {$bytes: toBase64(v)} : v;

export async function fullCopy(copy, zip, {told = () => 0, stopper = {}} = {}) {
  const lists = {}, r = copy.record, bodies = new Map(), bad = new Set((r.not_cleaned || []).map(x => x.address)), unsafe = new Set();
  for (const name of LISTS) lists[name] = (await copy.list(name)).map(({copy: c, ...x}) => x);
  lists.notes = lists.notes.filter(n => !NOT_NOTES.has(n.kind));
  for (const x of lists.exchanges) if (bad.has(x.address) && x.body) unsafe.add(x.body);
  for (const x of lists.exchanges) {
    if (unsafe.has(x.body)) {
      lists.losses.push({method: x.method, address: x.address, key: x.key, page: x.page, type: x.type, reason: 'Left out of this file, because a sign-in value could not be taken out of it.', detail: '', time: x.time, times: 1});
      Object.assign(x, {body: null, size: 0, body_state: 'failed', status: 0, headers: []});
    }
    if (x.body) bodies.set(x.body, one(x.headers, 'content-type').toLowerCase());
    if (x.request_body && !bodies.has(x.request_body)) bodies.set(x.request_body, x.request_type || '');
  }
  const all = [...bodies].filter(([sha]) => !unsafe.has(sha)), {name, start, created, environment, storage, bytes} = r;
  const add = (path, data, how) => { if (stopper.stopped) throw stopped(); return zip.add(path, data, how); };
  await add('cerebro.json', JSON.stringify({format: FORMAT, version: VERSION, made: new Date().toISOString(), by: 'CEREBRO ' + chrome.runtime.getManifest().version, record: {name, start, created, environment, storage, bytes},
    lists: Object.fromEntries(LISTS.map(l => [l, lists[l].length])), bodies: all.length}, text, 1), {squeeze: false});
  for (const l of LISTS) await add(`lists/${l}.jsonl`, new Blob(pieces(lists[l])));
  for (let i = 0; i < all.length; i++) {
    const [sha, type] = all[i], f = await copy.file(sha);
    if (!f) throw new Error('A file is missing from the copy, so it can not be put into one file.');
    await add('bodies/' + sha, f, {squeeze: !TIGHT.test(type)});
    told({step: 'Putting the files together', done: i + 1, total: all.length});
  }
  return {left_out: unsafe.size};
}

function pieces(rows) {
  const out = [];
  for (let i = 0; i < rows.length; i += 500) out.push(rows.slice(i, i + 500).map(x => JSON.stringify(x, text) + '\n').join(''));
  return out;
}

// ---------------------------------------------------------------- reading one
const wrong = () => new Error('This is not a CEREBRO copy. Choose the file whose name ends in ".cerebro".');
const s = (x, most = 1e6) => typeof x === 'string' ? x.slice(0, most) : '', n = x => Number.isFinite(x) ? x : 0, list = x => Array.isArray(x) ? x : [], thing = x => x && typeof x === 'object' && !Array.isArray(x) ? x : {};
const pairsOf = x => list(x).filter(p => Array.isArray(p) && typeof p[0] === 'string' && typeof p[1] === 'string').map(([k, v]) => [k, v]);
const isSha = x => typeof x === 'string' && /^[0-9a-f]{64}$/.test(x);

export async function readCopy(file, {told = () => 0, stopper = {}} = {}) {
  let zip, about;
  try {
    zip = await readZip(file);
    if (!zip.has('cerebro.json') || zip.size('cerebro.json') > 200e6) throw wrong();
    about = JSON.parse(new TextDecoder().decode(await zip.bytes('cerebro.json')));
  } catch (e) { throw file.size > 100 && /damaged/.test(e.message) && /\.cerebro$/i.test(file.name || '') ? e : wrong(); }
  if (about.format !== FORMAT) throw wrong();
  if (!(about.version <= VERSION)) throw new Error('This copy was made by a newer version of CEREBRO. Update CEREBRO, then open the file again.');
  const store = await openStore(), was = thing(about.record), {free} = await store.room(), need = zip.names().reduce((sum, x) => sum + zip.size(x), 0);
  if (need > free) throw new Error(`There is not enough room on this computer for this copy. It needs ${Math.ceil(need / 1e6)} MB.`);
  if (was.start && !web(was.start)) throw wrong();
  const reading = 'cerebro-reading ' + crypto.randomUUID();
  // While this is held, tidyReading() knows that somebody is at work.
  return navigator.locks.request(reading, async () => {
    const copy = await store.create({name: s(was.name, 200) || 'A copy', start: s(was.start), state: 'reading', reading, created: n(was.created) || Date.now(), from_file: true, environment: thing(was.environment), storage: thing(was.storage)});
    try {
      return await fill(copy, zip, about, told, stopper);
    } catch (e) {
      await store.remove(copy.id).catch(() => 0);
      throw e;
    }
  });
}

async function fill(copy, zip, about, told, stopper) {
  const rows = async function* (name) {
    const path = `lists/${name}.jsonl`;
    if (!zip.has(path)) return;
    const r = zip.stream(path).pipeThrough(new TextDecoderStream()).getReader();
    let left = '';
    for (;;) {
      const {done, value} = await r.read(), all = (left + (value || '')).split('\n');
      left = done ? '' : all.pop();
      for (const line of all) if (line) { if (stopper.stopped) throw stopped(); yield JSON.parse(line, (k, v) => v && typeof v === 'object' && typeof v.$bytes === 'string' ? fromBase64(v.$bytes) : v); }
      if (done) return;
    }
  };
  for await (const v of rows('volatile')) if (s(v.family) && s(v.field)) await copy.learnVolatile(s(v.family), s(v.field));

  // The files first: nothing in the lists may point at one that is not there.
  const types = new Map();
  for await (const x of rows('exchanges')) { if (isSha(x.body)) types.set(x.body, one(pairsOf(x.headers), 'content-type')); if (isSha(x.request_body) && !types.has(x.request_body)) types.set(x.request_body, s(x.request_type) || 'text/plain'); }
  const have = new Map(), all = [...types.keys()].filter(sha => zip.has('bodies/' + sha));
  let damaged = types.size - all.length;
  for (const [i, sha] of all.entries()) {
    if (stopper.stopped) throw stopped();
    const w = await copy.bodyWriter();
    try {
      for (const r = zip.stream('bodies/' + sha).getReader(); ;) { const {done, value} = await r.read(); if (done) break; await w.add(value); }
      const got = await w.finish(types.get(sha));
      if (got.sha !== sha) damaged++; else have.set(sha, got.size);
    } catch (e) { await w.drop(); if (!/damaged/.test(e.message)) throw e; damaged++; }
    told({step: 'Reading the files', done: i + 1, total: all.length});
  }

  told({step: 'Reading the lists', done: all.length, total: all.length});
  const presses = new Map(), sockets = new Map(), page = x => ({page: pageName(s(x.page))});
  let pages = 0;
  for await (const x of rows('pages')) if (web(x.address)) { pages++; await copy.addRaw('pages', {address: pageName(s(x.address)), title: s(x.title, 1000), how: s(x.how, 20), came_from: s(x.came_from), document: s(x.document), first_seen: n(x.first_seen), last_seen: n(x.last_seen), note: s(x.note, 1000)}); }
  for await (const x of rows('presses')) presses.set(x.id, await copy.addRaw('presses', {...page(x), control: x.control ?? '', label: s(x.label, 1000), changed: x.changed ?? '', visit: n(x.visit), time: n(x.time), state: s(x.state, 20)}));
  for await (const x of rows('exchanges')) {
    if (!web(x.address)) continue;
    const ok = !isSha(x.body) || have.has(x.body), asked = isSha(x.request_body) && have.has(x.request_body) ? x.request_body : null;
    const row = {method: s(x.method, 20).toUpperCase() || 'GET', address: s(x.address), request_headers: Object.fromEntries(Object.entries(thing(x.request_headers)).filter(([, v]) => typeof v === 'string')), request_body: asked, request_type: s(x.request_type, 500),
      status: ok ? n(x.status) : 0, headers: pairsOf(x.headers), body: ok && isSha(x.body) ? x.body : null, size: ok && x.body ? have.get(x.body) : 0, body_state: ok ? s(x.body_state, 20) : 'failed', time: n(x.time), ...page(x), visit: n(x.visit), type: s(x.type, 20), variant: s(x.variant, 5000),
      source: x.source === 'worker' ? 'worker' : 'site', press: presses.get(x.press) ?? null};
    copy.names(row, asked ? await copy.readBody(asked) : null);
    await copy.addRaw('exchanges', row);
    if (!ok) await copy.lose({address: row.address, method: row.method, page: row.page, type: row.type, reason: 'This was damaged in the file that the copy came in.'});
  }
  for await (const x of rows('sockets')) sockets.set(x.id, await copy.addRaw('sockets', {address: s(x.address), key: s(x.key), ...page(x), protocol: s(x.protocol, 500), time: n(x.time), visit: n(x.visit), state: s(x.state, 20)}));
  for await (const x of rows('frames')) if (sockets.has(x.socket)) await copy.addRaw('frames', {socket: sockets.get(x.socket), direction: x.direction === 'out' ? 'out' : 'in', data: x.data instanceof Uint8Array ? x.data : s(x.data, 1e8), ms: n(x.ms)});
  for (const l of ['refused', 'losses']) for await (const x of rows(l)) await copy.addRaw(l, {method: s(x.method, 20), address: s(x.address), key: s(x.key), ...page(x), reason: s(x.reason, 1000), detail: s(x.detail, 1000), time: n(x.time), times: n(x.times) || 1, ...(l === 'refused' ? {status: n(x.status), press: presses.get(x.press) ?? null} : {type: s(x.type, 20)})});
  for await (const x of rows('notes')) if (!NOT_NOTES.has(x.kind) && (typeof x.name === 'string' || typeof x.name === 'number')) await copy.note(s(x.kind, 100), x.name, x.value);
  const {reading, ...record} = await copy.info();
  await copy.update({...record, state: 'done', reading: ''});
  return {copy: copy.id, name: record.name, pages, damaged};
}

export async function tidyReading() {
  const store = await openStore();
  for (const r of await store.copies()) if (r.state === 'reading' && r.reading) await navigator.locks.request(r.reading, {ifAvailable: true}, async free => { if (free) await soft(store.remove(r.id)); });
}
