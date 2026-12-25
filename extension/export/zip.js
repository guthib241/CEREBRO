// Writes and reads ZIP files without any library. Writing goes straight to a file, a piece at a time, so a big copy needs little memory.
//
//   const zip = new Zip(await fileHandle.createWritable())
//   await zip.add('pages/Rivers.html', data, {squeeze, time})    data: text, bytes, or a Blob/File (read a piece at a time)
//                                                                squeeze: false = put it in as it is (pictures, films: they do not get smaller)
//   await zip.finish()  -> size                                  or: await zip.drop() to give up
//   zip.names           what is in it already
//
//   const got = await readZip(file)                 file: a Blob or File. Only the list at its end is read now.
//   got.names()         got.has(name)               got.size(name)
//   await got.bytes(name)     got.stream(name)      checked against the file's own checksum; throws when it is damaged
//
// add() may be called from several places at once; the files are written one after the other. Names are kept as they are, in UTF-8.
// Files and archives over 4 GB, and more than 65535 files, use the ZIP64 form that every current program can read.
import {utf8} from './../core/bytes.js';

const TABLES = (() => {
  const t = Array.from({length: 4}, () => new Uint32Array(256));
  for (let i = 0; i < 256; i++) { let c = i; for (let k = 0; k < 8; k++) c = c & 1 ? c >>> 1 ^ 0xedb88320 : c >>> 1; t[0][i] = c; }
  for (let i = 0; i < 256; i++) for (let k = 1; k < 4; k++) t[k][i] = t[k - 1][i] >>> 8 ^ t[0][t[k - 1][i] & 255];
  return t;
})();

// The checksum of a ZIP file. was: that of what came before.
export function crc32(b, was = 0) {
  const [t0, t1, t2, t3] = TABLES, end = b.length - 3;
  let c = ~was, i = 0;
  for (; i < end; i += 4) {
    c ^= b[i] | b[i + 1] << 8 | b[i + 2] << 16 | b[i + 3] << 24;
    c = t3[c & 255] ^ t2[c >>> 8 & 255] ^ t1[c >>> 16 & 255] ^ t0[c >>> 24];
  }
  for (; i < b.length; i++) c = c >>> 8 ^ t0[(c ^ b[i]) & 255];
  return ~c >>> 0;
}

const MOST = 0xffffffff, SMALL = 4 << 20, PIECE = 1 << 20;
const REAL = {small: SMALL, most: MOST, many: 0xffff};

// Little numbers after each other: [[size in bytes, value]...]
function pack(...all) {
  const out = new Uint8Array(all.reduce((n, [s]) => n + s, 0)), v = new DataView(out.buffer);
  let at = 0;
  for (const [s, x] of all) {
    if (s === 2) v.setUint16(at, x, true); else if (s === 4) v.setUint32(at, x, true); else v.setBigUint64(at, BigInt(x), true);
    at += s;
  }
  return out;
}

const dos = t => [(t.getHours() << 11 | t.getMinutes() << 5 | t.getSeconds() >> 1) & 0xffff, (Math.max(0, t.getFullYear() - 1980) << 9 | t.getMonth() + 1 << 5 | t.getDate()) & 0xffff];
const squeezed = async bytes => new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(new CompressionStream('deflate-raw'))).arrayBuffer());

export class Zip {
  constructor(out, limits = {}) {
    this.out = out; this.limits = {...REAL, ...limits}; this.at = 0; this.list = []; this.names = new Set();
    this.waiting = []; this.held = 0; this.line = Promise.resolve(); this.over = false;
  }

  add(name, data, {squeeze = true, time = new Date()} = {}) {
    name = name.normalize('NFC');
    if (this.names.has(name)) return Promise.reject(new Error('This name is in the ZIP file already: ' + name));
    if (!name || /^\/|\\|(^|\/)\.\.?(\/|$)|\0/.test(name)) return Promise.reject(new Error('This name can not be used in a ZIP file: ' + name));
    this.names.add(name);
    const work = this.line.then(() => this.one(name, typeof data === 'string' ? utf8(data) : data, squeeze, time));
    this.line = work.catch(() => 0);
    return work;
  }

  // Many small pieces are written as one.
  async write(bytes) {
    this.waiting.push(bytes); this.held += bytes.length; this.at += bytes.length;
    if (this.held >= PIECE) await this.flush();
  }

  async flush() {
    if (!this.held) return;
    const all = this.waiting; this.waiting = []; this.held = 0;
    await this.out.write(new Blob(all));
  }

  head(e, sizes) {
    const big = e.big ? pack([2, 1], [2, 16], [8, sizes ? e.size : 0], [8, sizes ? e.packed : 0]) : new Uint8Array(0);
    return [pack([4, 0x04034b50], [2, e.big ? 45 : 20], [2, 0x0800], [2, e.method], [2, e.time[0]], [2, e.time[1]], [4, sizes ? e.crc : 0],
      [4, e.big ? MOST : sizes ? e.packed : 0], [4, e.big ? MOST : sizes ? e.size : 0], [2, e.name.length], [2, big.length]), e.name, big];
  }

  async one(name, data, squeeze, time) {
    if (this.over) throw new Error('This ZIP file is closed.');
    const e = {name: utf8(name), at: this.at, time: dos(time), method: 0, crc: 0, size: 0, packed: 0, big: false}, length = data.size ?? data.length;
    if (e.name.length > 0xffff) throw new Error('This name is too long: ' + name.slice(0, 100));
    if (length <= this.limits.small) {
      const bytes = data instanceof Uint8Array ? data : new Uint8Array(await data.arrayBuffer());
      const less = squeeze && bytes.length > 60 ? await squeezed(bytes) : bytes;
      Object.assign(e, {crc: crc32(bytes), size: bytes.length, packed: bytes.length});
      if (less.length < bytes.length) Object.assign(e, {method: 8, packed: less.length});
      for (const b of this.head(e, true)) await this.write(b);
      await this.write(e.method ? less : bytes);
    } else {
      // Too big to hold: the sizes are filled in afterwards. The packed form can be a little bigger than the file.
      e.big = length + length / 1000 + 1000 > this.limits.most; e.method = squeeze ? 8 : 0;
      for (const b of this.head(e, false)) await this.write(b);
      const from = this.at;
      let s = (data instanceof Blob ? data : new Blob([data])).stream().pipeThrough(new TransformStream({transform: (b, to) => { e.crc = crc32(b, e.crc); e.size += b.length; to.enqueue(b); }}));
      if (e.method) s = s.pipeThrough(new CompressionStream('deflate-raw'));
      for (const r = s.getReader(); ;) { const {done, value} = await r.read(); if (done) break; await this.write(value); }
      e.packed = this.at - from;
      await this.flush();
      await this.out.write({type: 'write', position: e.at, data: new Blob(this.head(e, true))});
      await this.out.seek(this.at);
    }
    this.list.push(e);
  }

  async finish() {
    await this.line;
    this.over = true;
    const from = this.at, {most, many} = this.limits;
    for (const e of this.list) {
      const more = [e.size, e.packed, e.at].map(x => x >= most || e.big), extra = more.some(Boolean) ? pack([2, 1], [2, 24], [8, e.size], [8, e.packed], [8, e.at]) : new Uint8Array(0), wide = extra.length > 0;
      await this.write(pack([4, 0x02014b50], [2, 0x0300 | (wide ? 45 : 20)], [2, wide ? 45 : 20], [2, 0x0800], [2, e.method], [2, e.time[0]], [2, e.time[1]], [4, e.crc], [4, wide ? MOST : e.packed], [4, wide ? MOST : e.size],
        [2, e.name.length], [2, extra.length], [2, 0], [2, 0], [2, 0], [4, 0o100644 * 65536], [4, wide ? MOST : e.at]));
      await this.write(e.name); await this.write(extra);
    }
    const size = this.at - from, n = this.list.length, wide = n >= many || from >= most || size >= most;
    if (wide) {
      const at = this.at;
      await this.write(pack([4, 0x06064b50], [8, 44], [2, 0x0300 | 45], [2, 45], [4, 0], [4, 0], [8, n], [8, n], [8, size], [8, from]));
      await this.write(pack([4, 0x07064b50], [4, 0], [8, at], [4, 1]));
    }
    await this.write(pack([4, 0x06054b50], [2, 0], [2, 0], [2, wide ? 0xffff : n], [2, wide ? 0xffff : n], [4, wide ? MOST : size], [4, wide ? MOST : from], [2, 0]));
    await this.flush();
    await this.out.close();
    return this.at;
  }

  async drop() { this.over = true; await this.line; await this.out.abort().catch(() => 0); }
}

const damaged = () => new Error('This file is damaged or not complete. Copy or download it again.');

export async function readZip(file) {
  const view = async (from, to) => new DataView(await file.slice(from, to).arrayBuffer()), tail = await view(Math.max(0, file.size - 66000), file.size);
  let e = tail.byteLength - 22;
  while (e >= 0 && tail.getUint32(e, true) !== 0x06054b50) e--;
  if (e < 0) throw damaged();
  let n = tail.getUint16(e + 10, true), size = tail.getUint32(e + 12, true), from = tail.getUint32(e + 16, true);
  const base = file.size - tail.byteLength, whole = x => { const v = Number(x); if (!Number.isSafeInteger(v) || v > file.size) throw damaged(); return v; };
  if (e >= 20 && tail.getUint32(e - 20, true) === 0x07064b50) {
    const at = whole(tail.getBigUint64(e - 12, true)), w = await view(at, at + 56);
    if (w.byteLength < 56 || w.getUint32(0, true) !== 0x06064b50) throw damaged();
    n = whole(w.getBigUint64(32, true)); size = whole(w.getBigUint64(40, true)); from = whole(w.getBigUint64(48, true));
  }
  if (from + size > base + e) throw damaged();
  const v = await view(from, from + size), all = new Map(), read = new TextDecoder();
  for (let at = 0, i = 0; i < n; i++) {
    if (at + 46 > v.byteLength || v.getUint32(at, true) !== 0x02014b50) throw damaged();
    const names = v.getUint16(at + 28, true), extra = v.getUint16(at + 30, true), note = v.getUint16(at + 32, true);
    if (at + 46 + names + extra > v.byteLength) throw damaged();
    const x = {method: v.getUint16(at + 10, true), crc: v.getUint32(at + 16, true), packed: v.getUint32(at + 20, true), size: v.getUint32(at + 24, true), at: v.getUint32(at + 42, true)};
    const name = read.decode(new Uint8Array(v.buffer, at + 46, names));
    for (let p = at + 46 + names, end = p + extra; p + 4 <= end;) {
      const id = v.getUint16(p, true), long = v.getUint16(p + 2, true);
      if (id === 1) { let q = p + 4; for (const k of ['size', 'packed', 'at']) if (x[k] === MOST && q + 8 <= p + 4 + long) { x[k] = Number(v.getBigUint64(q, true)); q += 8; } }
      p += 4 + long;
    }
    all.set(name, x);
    at += 46 + names + extra + note;
  }
  const stream = name => {
    const x = all.get(name);
    if (!x || x.method && x.method !== 8) throw damaged();
    let crc = 0, size = 0;
    const start = async () => {
      const h = await view(x.at, x.at + 30);
      if (h.byteLength < 30 || h.getUint32(0, true) !== 0x04034b50) throw damaged();
      const from = x.at + 30 + h.getUint16(26, true) + h.getUint16(28, true), raw = file.slice(from, from + x.packed);
      return (x.method ? raw.stream().pipeThrough(new DecompressionStream('deflate-raw')) : raw.stream()).getReader();
    };
    let r = null;
    return new ReadableStream({
      async pull(to) {
        try {
          r ??= await start();
          const {done, value} = await r.read();
          if (done) { if (crc !== x.crc || size !== x.size) throw damaged(); return to.close(); }
          crc = crc32(value, crc); size += value.length;
          if (size > x.size) throw damaged();      // more than it says it holds
          to.enqueue(value);
        } catch (err) { throw /damaged/.test(err.message) ? err : damaged(); }
      },
      cancel() { r?.cancel().catch(() => 0); },
    });
  };
  return {names: () => [...all.keys()], has: name => all.has(name), size: name => all.get(name)?.size ?? 0, stream, bytes: async name => new Uint8Array(await new Response(stream(name)).arrayBuffer())};
}
