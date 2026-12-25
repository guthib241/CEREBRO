// Turns the pages as they were seen (look.js) into plain files that need no internet and no script of the site.
//
//   const files = new Files(copy, zip)           the pictures, styles, fonts... of the copy, each put into the ZIP once, under a name one can read
//     await files.get(address, from) -> path in the ZIP, or null (then files.missing has it)
//     await files.put(data address, name) -> path        await files.asData(address) -> the file as a data address, or null
//     await files.film(playlists, name) -> {path, silent} or null       a film that came in pieces, as one file
//   write(snapshot, ctx) -> text of a whole HTML file       inner(nodes, ctx, path) -> text of a part of one
//     ctx: {here: path of the file, url(address, kind) -> path or '', link(address) -> {file}, {away} or null, part(snapshot, path) -> path,
//           inline(address) -> the file as a data address, film(node) -> path of a film that came in pieces, or '',
//           marks(path, node) -> attributes, styles: more styles for the head, data: what the small script needs}
//   Both are run twice: the first time url() and link() only collect what is needed, then it is fetched, then the text is made.
import {one, web} from '../core/tab.js';
import {fromBase64, sha256Fast, text, utf8} from '../core/bytes.js';

const KINDS = [[/^image\//, 'pictures'], [/^text\/css/, 'styles'], [/font|opentype|truetype/, 'fonts'], [/^(video|audio)\/|mpegurl/, 'films and sound']];
const ENDINGS = {'text/css': 'css', 'image/jpeg': 'jpg', 'image/png': 'png', 'image/gif': 'gif', 'image/webp': 'webp', 'image/avif': 'avif', 'image/svg+xml': 'svg', 'image/x-icon': 'ico', 'image/vnd.microsoft.icon': 'ico', 'image/bmp': 'bmp',
  'font/woff2': 'woff2', 'font/woff': 'woff', 'application/font-woff': 'woff', 'application/x-font-woff': 'woff', 'font/ttf': 'ttf', 'font/otf': 'otf', 'application/x-font-ttf': 'ttf', 'application/vnd.ms-fontobject': 'eot',
  'video/mp4': 'mp4', 'video/webm': 'webm', 'audio/mpeg': 'mp3', 'audio/mp4': 'm4a', 'audio/ogg': 'ogg', 'audio/wav': 'wav', 'text/vtt': 'vtt', 'application/pdf': 'pdf', 'text/plain': 'txt', 'text/csv': 'csv', 'application/json': 'json',
  'application/zip': 'zip', 'application/xml': 'xml', 'text/xml': 'xml'};
const TIGHT = /^(image\/(?!svg|bmp)|video\/|audio\/|font\/|application\/(zip|pdf|x-7z|x-rar|gzip|font))/;
const EMBED = 3_000_000;                           // fonts up to this size travel inside their style file, see css()

const safely = f => { try { return f(); } catch (e) { return ''; } };

// A name that every computer takes: no signs that Windows refuses, not too long, no name of a device.
export function plainName(s, most = 60) {
  s = String(s || '').normalize('NFC').replace(/[\p{Cc}\p{Cf}\u2028\u2029]/gu, ' ').replace(/[\\/:*?"<>|#%]/g, ' ').replace(/\s+/g, ' ').trim().replace(/^\.+/, '');
  s = [...s].slice(0, most).join('');
  while (utf8(s).length > most * 2.5) s = [...s].slice(0, -1).join('');
  s = s.replace(/[. ]+$/, '');
  return /^(con|prn|aux|nul|com\d|lpt\d)(\.|$)/i.test(s) ? '_' + s : s;
}

// Names that differ only in capitals are the same file on many computers.
export class Names {
  constructor() { this.used = new Set(); }
  take(folder, name, ending = '') {
    for (let i = 1; ; i++) {
      const full = `${folder}${name || 'file'}${i > 1 ? ` (${i})` : ''}${ending && '.' + ending}`, low = full.toLowerCase();
      if (!this.used.has(low)) { this.used.add(low); return full; }
    }
  }
}

// The way from one file of the ZIP to another, as an address.
export function way(from, to) {
  const a = from.split('/').slice(0, -1), b = to.split('/');
  while (a.length && b.length > 1 && a[0] === b[0]) { a.shift(); b.shift(); }
  return '../'.repeat(a.length) + b.map(encodeURIComponent).join('/');
}

export class Files {
  constructor(copy, zip, names = new Names()) {
    this.copy = copy; this.zip = zip; this.names = names; this.known = new Map(); this.bodies = new Map(); this.missing = new Map(); this.count = 0; this.bytes = 0;
  }

  // The saved answer behind an address, after what it sends on to.
  async find(address, how = {}) {
    let to = address;
    for (let i = 0; i < 6; i++) {
      const {exchange: x} = await this.copy.find({address: to, nearest: true, ...how});
      if (!x) return {address: to, x: null};
      const next = x.status >= 300 && x.status < 400 && one(x.headers, 'location');
      if (!next) return {address: to, x};
      to = safely(() => new URL(next, to).href);
      if (!web(to)) break;
    }
    return {address: to, x: null};
  }

  get(address, page = '') {
    address = address.split('#')[0];
    if (!this.known.has(address)) this.known.set(address, this.fetch(address, page).catch(e => { if (e.stopped) throw e; console.warn('CEREBRO:', address, e.message); return null; }).then(path => { if (!path) this.missing.set(address, page); return path; }));
    return this.known.get(address);
  }

  async fetch(address, page) {
    const {x, address: end} = await this.find(address);
    if (!x || !x.body || x.status < 200 || x.status >= 300 || ['failed', 'partial', 'none'].includes(x.body_state)) return null;
    const type = one(x.headers, 'content-type').toLowerCase().split(';')[0].trim();
    if (/html/.test(type) && !/attachment/i.test(one(x.headers, 'content-disposition'))) return null;       // a page is not a file
    if (this.bodies.has(x.body)) return this.bodies.get(x.body);
    const [name, ending] = this.nameOf(x, end, type), folder = `files/${(KINDS.find(([t]) => t.test(type)) || [0, 'documents'])[1]}/`;
    const path = this.names.take(folder, name, ending);
    this.bodies.set(x.body, path);
    if (type === 'text/css' || ending === 'css') {
      this.count++;
      await this.zip.add(path, await this.css(this.decode(await this.copy.readBody(x.body), one(x.headers, 'content-type')), end, path, page));
      return path;
    }
    let data = await this.copy.file(x.body);
    if (!data) throw new Error('A file is missing from the copy.');
    if (/svg|xhtml|^text\/html/.test(type) && data.size < 20e6) data = utf8(harmless(await data.text()));
    this.count++; this.bytes += data.size ?? data.length;
    await this.zip.add(path, data, {squeeze: !TIGHT.test(type)});
    return path;
  }

  nameOf(x, address, type) {
    const said = /filename\*=(?:[\w-]+'[\w-]*')([^;]+)|filename="?([^";]+)/i.exec(one(x.headers, 'content-disposition')), last = new URL(address).pathname.split('/').filter(Boolean).pop() || '';
    const full = said ? safely(() => decodeURIComponent(said[1] || said[2])) || said[2] : safely(() => decodeURIComponent(last)) || last;
    const m = /^(.*)\.([a-z0-9]{1,8})$/i.exec(full), want = ENDINGS[type];
    // Browsers go by the ending when a file is opened from a folder, so it has to be the right one.
    const right = m && want && (m[2].toLowerCase() === want || want === 'jpg' && /^jpe?g$/i.test(m[2]) || want === 'mp4' && /^m4v$/i.test(m[2]) || want === 'txt' && !/^(html?|xhtml|svg|php|aspx?)$/i.test(m[2]));
    return [plainName(m && (right || !want || /^(html?|php\d?|aspx?|jsp|cgi)$/i.test(m[2]) || Object.values(ENDINGS).includes(m[2].toLowerCase())) ? m[1] : full) || 'file', m && (right || !want) ? m[2].toLowerCase() : want || ''];
  }

  decode(bytes, type) {
    const set = /charset\s*=\s*"?([\w-]+)/i.exec(type) || /^@charset "([\w-]+)"/.exec(text(bytes.subarray(0, 60)));
    try { return new TextDecoder(set ? set[1] : 'utf-8').decode(bytes); } catch (e) { return text(bytes); }
  }

  // A picture that was made on the page.
  async put(data, name = 'picture') {
    const m = /^data:([^;,]*)[^,]*,/.exec(data);
    if (!m) return null;
    const body = data.slice(m[0].length), bytes = /;base64,$/i.test(m[0]) ? fromBase64(body) : utf8(decodeURIComponent(body)), sha = await sha256Fast(bytes);
    if (this.bodies.has(sha)) return this.bodies.get(sha);
    const path = this.names.take(`files/${(KINDS.find(([t]) => t.test(m[1])) || [0, 'pictures'])[1]}/`, plainName(name), ENDINGS[m[1]] || 'png');
    this.bodies.set(sha, path);
    this.count++;
    await this.zip.add(path, bytes, {squeeze: false});
    return path;
  }

  // A film that the site's player put together from pieces (a "playlist" says which). Pieces in the form that browsers play as they are
  // are simply put behind each other. rows: the saved playlists of the page.
  async film(rows, page, name) {
    let best = null, sound = false;
    for (const x of rows) {
      const s = text(await this.copy.readBody(x.body)), full = u => safely(() => new URL(u, x.address).href), map = /#EXT-X-MAP:.*?URI="([^"]+)"([^\r\n]*)/.exec(s);
      if (!/#EXTINF/.test(s) || !map || /BYTERANGE/i.test(s) || /#EXT-X-KEY:(?!METHOD=NONE)/.test(s) || (s.match(/#EXT-X-MAP/g) || []).length > 1) continue;
      const pieces = [];
      for (const u of [map[1], ...s.split(/\r?\n/).map(l => l.trim()).filter(l => l && l[0] !== '#')]) {
        const {x: got} = await this.find(full(u)), f = got && got.body && got.status === 200 && got.body_state !== 'partial' ? await this.copy.file(got.body) : null;
        if (!f) break;
        pieces.push(f);
      }
      const all = 1 + (s.match(/#EXTINF/g) || []).length;
      if (pieces.length < 2) continue;
      const head = text(new Uint8Array(await pieces[0].slice(0, 1e6).arrayBuffer())), film = {pieces, size: pieces.reduce((n, f) => n + f.size, 0), sound: head.includes('soun'), cut: pieces.length < all};
      if (!head.includes('vide')) { sound = true; continue; }
      if (!best || best.cut && !film.cut || best.cut === film.cut && film.size > best.size) best = film;
    }
    if (!best) return null;
    const path = this.names.take('files/films and sound/', plainName(name) || 'film', 'mp4');
    this.count++; this.bytes += best.size;
    await this.zip.add(path, new Blob(best.pieces), {squeeze: false});
    return {path, silent: sound && !best.sound, cut: best.cut};
  }

  async asData(address, page) {
    const {x} = await this.find(address);
    if (!x || !x.body || x.status !== 200 || x.size > EMBED) return null;
    const type = one(x.headers, 'content-type').split(';')[0].trim() || 'application/octet-stream', {toBase64} = await import('../core/bytes.js');
    let bytes = await this.copy.readBody(x.body);
    if (/svg/.test(type)) bytes = utf8(harmless(text(bytes)));
    this.missing.delete(address);
    return `data:${type};base64,${toBase64(bytes)}`;
  }

  // A style sheet with every address in it pointing into the folder. base: what its addresses are relative to; here: the file it is going to be in.
  async css(s, base, here, page) {
    const parts = cut(s), out = [];
    for (const p of parts) {
      if (typeof p === 'string') { out.push(p); continue; }
      const full = safely(() => new URL(p.address, base).href);
      if (/^(data:|#)/i.test(p.address) || !p.address) { out.push(p.was); continue; }
      let to = null;
      if (web(full)) {
        // A page that is opened from a folder may not take fonts and masks from another file in every browser, so these are put inside.
        if (p.inside) to = await this.asData(full, page);
        if (!to) { const path = await this.get(full, page); to = path && way(here, path) + (p.inside && full.includes('#') ? full.slice(full.indexOf('#')) : ''); }
      }
      out.push(p.import ? to ? `@import url("${to}")` : '@import url("data:text/css,")' : to ? `url("${to}")` : 'url("data:,")');
    }
    return out.join('').replace(/^\ufeff?@charset [^;]*;/, '');
  }
}

// A style sheet in pieces: texts, and the addresses in it {was, address, import, inside}.
function cut(s) {
  const out = [], rx = /\/\*[\s\S]*?\*\/|@import\s+(?:url\(\s*)?(?:"([^"]*)"|'([^']*)'|([^\s"';)]+))\s*\)?|(@font-face\s*\{)|\}|url\(\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|((?:[^\s"'()\\]|\\.)*))\s*\)|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'/gi;
  let at = 0, font = false;
  for (const m of s.matchAll(rx)) {
    if (m[4]) { font = true; continue; }
    if (m[0] === '}') { font = false; continue; }
    const imported = /^@import/i.test(m[0]);
    if (!imported && !/^url\(/i.test(m[0])) continue;
    const raw = (m[1] ?? m[2] ?? m[3] ?? m[5] ?? m[6] ?? m[7] ?? '').replace(/\\([0-9a-f]{1,6})\s?/gi, (x, h) => safely(() => String.fromCodePoint(parseInt(h, 16)))).replace(/\\(.)/g, '$1').trim();
    out.push(s.slice(at, m.index));
    const before = s.slice(Math.max(0, m.index - 300), m.index), property = /(?:^|[{;])\s*([\w-]+)\s*:[^;{}]*$/.exec(before);
    out.push({was: m[0], address: raw, import: imported, inside: font || !!property && /mask|clip-path|filter|shape-outside/i.test(property[1])});
    at = m.index + m[0].length;
  }
  out.push(s.slice(at));
  return out;
}

// A drawing or page kept as a file of its own: without scripts, and without anything it would fetch.
const harmless = s => s.replace(/<script\b[\s\S]*?(<\/script\s*>|\/>|$)/gi, '').replace(/\son\w+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi, '').replace(/<(iframe|object|embed|link|base|meta\s+http-equiv)\b[^>]*>/gi, '').replace(/((?:xlink:)?href|src)\s*=\s*(["'])\s*(?:https?:)?\/\/[^"']*\2/gi, '$1=$2$2');

// ---------------------------------------------------------------- pages
// An address as people may read it: without the values that open a door for whoever has the link.
export const shown = address => String(address).replace(/([?&#](?:[\w.%-]*(?:token|signature|secret|passw|credential|session|api[-_]?key|hmac|ticket|auth(?!or))[\w.%-]*|sig|sid|nonce|key-pair-id)=)[^&#]+/gi, '$1...');
export const html = s => String(s).replace(/[&<>"\u00a0]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', '\u00a0': '&nbsp;'})[c]);
const VOID = /^(area|br|col|embed|hr|img|input|source|track|wbr|link|meta)$/, NO_CHILDREN = /^(area|br|col|embed|hr|img|input|source|track|wbr|link|meta|iframe|canvas|object|applet)$/;
const LEFT_OUT = /^(on.*|integrity|crossorigin|nonce|ping|srcdoc|sandbox|csp|allow|is|action|formaction|method|formmethod|formtarget|target|http-equiv|referrerpolicy|attributionsrc|fetchpriority|imagesrcset|imagesizes|background|dynsrc|lowsrc|longdesc|manifest|profile|cite|codebase|archive|classid|data-cb-.*)$/i;
const ADDRESS = /^(src|href|xlink:href|poster|data|srcset)$/;
const POLICY = "default-src 'self' file: data: blob:; script-src 'self' file:; style-src 'self' file: data: 'unsafe-inline'; connect-src 'none'; form-action 'none'; base-uri 'none'";
const LOST_FILM = 'This film is not in the simple copy: it only plays with the site\u2019s own player. "Open my copy" in CEREBRO can show it.';

const attributes = a => Object.entries(a).map(([k, v]) => /[\s"'<>/=\0]/.test(k) ? '' : v === '' ? ' ' + k : ` ${k}="${html(v)}"`).join('');

// "a.png 1x, b.png 2x"
export function choices(s) {
  const out = [];
  for (let rest = s.trim(); rest;) {
    const m = /^,*\s*(\S+)/.exec(rest);
    if (!m) break;
    let address = m[1], more = '';
    rest = rest.slice(m[0].length);
    if (address.endsWith(',') && !address.startsWith('data:')) address = address.replace(/,+$/, '');
    else { const e = /^\s*([^,(]*(?:\([^)]*\)[^,]*)?),?\s*/.exec(rest); more = e[1].trim(); rest = rest.slice(e[0].length); }
    out.push([address, more]);
  }
  return out;
}

// What an element's attributes become. Used for whole pages, and for places on them that change.
export function attributesOf(n, ctx, path) {
  const out = {}, a = n.a, tag = n.t, full = x => safely(() => new URL(x, ctx.base).href);
  for (const k in a) if (!LEFT_OUT.test(k) && !ADDRESS.test(k)) out[k] = k === 'style' ? ctx.css(a[k]) : a[k];
  const file = (x, kind) => x && web(full(x)) ? ctx.url(full(x), kind) : /^data:/i.test(x || '') ? x : '';
  if (tag === 'a' || tag === 'area') {
    const raw = a.href ?? a['xlink:href'];
    if (raw !== undefined) {
      const to = /^\s*(javascript:|$)/i.test(raw) ? null : /^\s*#/.test(raw) && !/^\s*#[/!]/.test(raw) ? {file: raw.trim()} : /^\s*(mailto|tel):/i.test(raw) ? {file: raw.trim()} : ctx.link(full(raw));
      if (!to) out.href = '#';
      else if (to.file) { out.href = to.file; if (!to.saved && a.download === undefined) delete out.download; }
      else { out.href = '#not-in-this-copy'; out['data-cb-away'] = shown(to.away || raw); out.title = 'This page is not in the copy'; }
    }
  } else if (tag === 'img' || tag === 'source' || n.n === 'svg' && tag === 'image') {
    const later = a['data-src'] || a['data-original'] || a['data-lazy-src'] || a['data-lazy'], raw = a.src ?? a.href ?? a['xlink:href'], empty = !raw || /^data:/i.test(raw) && raw.length < 600 && later;
    let src = n.data && tag === 'img' ? ctx.made(n.data) : '';
    src ||= (empty ? file(later, 'picture') : '') || file(raw, 'picture') || (n.now && n.now !== full(raw || '') ? file(n.now, 'picture') : '');
    const set = choices(a.srcset || '').map(([x, w]) => [file(x, 'picture'), w]).filter(([x]) => x && !/^data:/.test(x));
    if (n.n === 'svg') { if (src) out.href = src; } else if (src) out.src = src; else if (raw && tag === 'img') { out['data-cb-gone'] = ''; if (!out.alt) out.alt = 'A picture that was not saved'; }
    if (set.length && !n.data) out.srcset = set.map(([x, w]) => x.replace(/,/g, '%2C') + (w ? ' ' + w : '')).join(', '); else delete out.sizes;
    if (tag === 'source' && !src && !set.length) return null;
  } else if (tag === 'video' || tag === 'audio') {
    const src = n.film ? ctx.film(n) : file(a.src, 'film');
    if (src) out.src = src;
    const poster = file(a.poster, 'picture');
    if (poster) out.poster = poster;
    out.controls = '';
    delete out.autoplay;
  } else if (tag === 'track') { const src = a.src && web(full(a.src)) ? ctx.inline(full(a.src)) : file(a.src); if (!src) return null; out.src = src; }
  else if (tag === 'input' && a.src) { const src = file(a.src, 'picture'); if (src) out.src = src; }
  else if (tag === 'object' || tag === 'embed') { const src = file(a.data || a.src, 'file'); if (src) out[tag === 'object' ? 'data' : 'src'] = src; }
  else if (n.n === 'svg' && (a.href || a['xlink:href'])) { const raw = a.href || a['xlink:href']; if (raw[0] === '#') out.href = raw; else if (tag === 'use') out.href = ctx.shape(full(raw)); else if (tag === 'feImage') out.href = file(raw, 'picture'); }
  if (n.m) out['data-cb-front'] = String(n.m);
  Object.assign(out, ctx.marks(path, n));
  return out;
}

export function inner(list, ctx, path, shadow = false) {
  return list.map((c, i) => typeof c === 'string' ? html(c) : element(c, ctx, (path ? path + '/' : '') + (shadow ? 's' : '') + i)).join('');
}

function element(n, ctx, path) {
  const tag = n.t;
  if (tag === 'link') {
    const rel = (n.a.rel || '').toLowerCase();
    const to = /stylesheet|icon/.test(rel) && !/alternate/.test(rel) && n.a.disabled === undefined && n.a.href ? ctx.url(safely(() => new URL(n.a.href, ctx.base).href), 'style') : '';
    return to ? `<link rel="${/icon/.test(rel) ? 'icon' : 'stylesheet'}" href="${html(to)}"${n.a.media ? ` media="${html(n.a.media)}"` : ''}>` : '';
  }
  if (tag === 'meta') return /^(viewport|description|author|theme-color|color-scheme)$/i.test(n.a.name || '') ? `<meta${attributes({name: n.a.name, content: n.a.content || ''})}>` : '';
  if (tag === 'style') return `<style${n.a.media ? ` media="${html(n.a.media)}"` : ''}>${sheet(ctx.css(n.css || ''))}</style>`;
  if (tag === 'title' && !n.n) return `<title>${html(n.c.filter(x => typeof x === 'string').join(''))}</title>`;
  if (/^(frameset|frame|applet|portal|fencedframe)$/.test(tag) && !n.f) return '';
  const a = attributesOf(n, ctx, path);
  if (!a) return '';
  if (tag === 'canvas') {
    const src = n.data && ctx.made(n.data);
    return src ? `<img${attributes({...a, src, width: String(n.w), height: String(n.height), alt: a['aria-label'] || a.alt || ''})}>` : `<span${attributes(a)}></span>`;
  }
  if (tag === 'iframe' || tag === 'frame') {
    delete a.loading;
    const src = n.f ? ctx.part(n.f, path + '/f') : n.a.src ? ctx.url(safely(() => new URL(n.a.src, ctx.base).href), 'file') : '';
    return `<iframe${attributes({...a, src: src || 'data:text/html,'})}></iframe>`;
  }
  if (VOID.test(tag) && !n.n) return `<${tag}${attributes(a)}>`;
  let inside = '';
  if (n.s) inside += `<template shadowrootmode="open">${(n.sheets || []).map(s => `<style>${sheet(ctx.css(s))}</style>`).join('')}${inner(n.s, ctx, path, true)}</template>`;
  inside += inner(n.c, ctx, path);
  if (/^(pre|textarea|listing)$/.test(tag) && inside[0] === '\n') inside = '\n' + inside;
  const film = n.film && !a.src && /^(video|audio)$/.test(tag);
  return `<${tag}${attributes(a)}>${inside}</${tag}>${film ? `<p class="cb-film">${html(LOST_FILM)}</p>` : ''}`;
}

const sheet = s => s.replace(/<\/(style)/gi, '<\\/$1');

// path: where this page is inside the one it belongs to ('' for the page itself).
export function write(snap, ctx, path = '') {
  const child = i => (path ? path + '/' : '') + i;
  const [head, ...rest] = snap.root.c.filter(c => typeof c !== 'string' && /^(head|body|frameset)$/.test(c.t)), at = snap.root.c.indexOf(head);
  const hasHead = head && head.t === 'head', body = hasHead ? rest[0] : head;
  const title = hasHead && head.c.some(c => c.t === 'title') ? '' : `<title>${html(snap.title || '')}</title>`;
  const top = `<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${html(POLICY)}"><meta name="referrer" content="no-referrer">` + title
    + (hasHead ? inner(head.c, ctx, child(at)) : '') + (ctx.styles || []).map(n => element(n, ctx, '')).join('') + snap.sheets.map(s => `<style>${sheet(ctx.css(s))}</style>`).join('')
    + `<link rel="stylesheet" href="${html(ctx.to('_copy/copy.css'))}">`;
  const main = body ? element(body.t === 'frameset' ? {...body, t: 'body', a: {}} : body, ctx, child(snap.root.c.indexOf(body))) : '<body></body>', shapes = ctx.shapes ? ctx.shapes() : '';
  // The small script comes last, so that everything it works on is there.
  const end = `${shapes}<script type="application/json" id="cerebro-data">${JSON.stringify(ctx.data()).replace(/</g, '\\u003c')}</script><script src="${html(ctx.to('_copy/copy.js'))}"></script>`;
  return `${snap.standard ? '<!DOCTYPE html>\n' : ''}<html${attributes(attributesOf(snap.root, ctx, path))}><head>${top}</head>${main.replace(/<\/body>$/, () => end + '</body>')}</html>\n`;
}
