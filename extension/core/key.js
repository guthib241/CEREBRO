// One way to give a web request a name, used both when a site is saved and when its copy is opened.
// This is the twin of anysite/canon.py: for the same request both must give the same name, letter for
// letter. tests/key_cases.json holds the proof, read by a Python check and a JavaScript check.
// Change one side only together with the other, and add a case.
//
//   canonicalKey(method, address, body, contentType, volatile)   the name of a request
//   strictKey(method, address, body, contentType, volatile)      the same, sign-in values kept in
//   normalAddress(address)               the address written one standard way (no #part, tidy parameters)
//   addressFamily(method, address)       the request without its parameters: what "volatile" is learned for
//   bodyKey(body, contentType)           the name of a request's body
//   requestFields(address, body, contentType)   every named value: {"q:page": "2", "b:user.id": "7"}
//   differingFields(a, b)                the names whose values differ between two such objects (null: another shape)
//   isCredential(name)                   is this parameter a sign-in value (token, signature, ...)?
//   graphqlOperations(body)              [[kind, name]] of the GraphQL operations in a body, or []
//   pageName(address), variantOf(headers), withoutPasswords(body, contentType)      as in anysite/store.py
//
// body: a Uint8Array, a text, or null. volatile: a Set (or list) of field names as requestFields() gives them.
import {sha256, text, utf8} from './bytes.js';

const CRED_NAMES = new Set(['accesstoken', 'idtoken', 'refreshtoken', 'authtoken', 'apitoken', 'sessiontoken', 'securitytoken',
  'oauthtoken', 'bearertoken', 'csrftoken', 'xsrftoken', 'requestverificationtoken', 'authenticitytoken',
  'csrfmiddlewaretoken', 'formtoken', 'usertoken', 'token', 'jwt', 'bearer', 'auth', 'authorization',
  'authkey', 'sesskey', 'sessionid', 'sessid', 'sid', 'phpsessid', 'jsessionid', 'aspsessionid', 'csrf', 'xsrf',
  'wpnonce', 'ajaxnonce', 'nonce', 'password', 'passwd', 'pwd', 'clientsecret', 'codeverifier', 'signature', 'sig',
  'hmac', 'keypairid', 'googleaccessid', 'awsaccesskeyid']);
const CRED_PREFIX = /^x-(amz|goog|oss|ms)-/;
const WITH_SIGNATURE = new Set(['expires', 'expiry', 'exp', 'policy', 'hash', 'hdnts', 'hdnea', 'se', 'sp', 'sv', 'sr', 'st', 'spr',
  'skoid', 'sktid', 'skt', 'ske', 'sks', 'skv', 'ts', 'e']);
const SIGNATURES = new Set(['signature', 'sig', 'xamzsignature', 'xgoogsignature', 'hmac', 'hdnts', 'hdnea']);

const bytesOf = s => new Set(utf8(s));
const UNRESERVED = bytesOf('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~');
const PATH_SAFE = new Set([...UNRESERVED, ...bytesOf("/:@!$&'()*+,;=|")]);
const QUERY_SAFE = new Set([...UNRESERVED, ...bytesOf("/:@!$'()*,;?|")]);
const WS = '\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000';   // what Python calls white space
const strip = s => s.replace(new RegExp(`^[${WS}]+|[${WS}]+$`, 'g'), '');
const hex2 = b => '%' + b.toString(16).toUpperCase().padStart(2, '0');

const squash = name => name.toLowerCase().replace(/[^a-z0-9]/g, '');

export function isCredential(name) {
  const low = name.toLowerCase(), parts = low.replace(/^[[\].]+|[[\].]+$/g, '').split(/[.[\]]+/);
  return CRED_PREFIX.test(low) || CRED_NAMES.has(squash(parts[parts.length - 1] || low));
}

// A test 'leave this parameter out?' for the parameters of one request.
function dropper(names, keep) {
  const signed = names.some(n => SIGNATURES.has(squash(n)));
  return name => !keep && (isCredential(name) || signed && WITH_SIGNATURE.has(squash(name)));
}

function tidy(s, safe) {
  let out = '';
  const src = utf8(s);
  for (let i = 0; i < src.length; i++) {
    if (src[i] === 0x25 && i + 2 < src.length) {
      const h = String.fromCharCode(src[i + 1], src[i + 2]);
      if (/^[0-9A-Fa-f]{2}$/.test(h)) {
        const b = parseInt(h, 16);
        out += UNRESERVED.has(b) ? String.fromCharCode(b) : hex2(b);
        i += 2;
        continue;
      }
    }
    out += safe.has(src[i]) ? String.fromCharCode(src[i]) : hex2(src[i]);
  }
  return out;
}

// ---- JSON the way Python reads and writes it: numbers keep their value however long they are, 1.0 and 1 stay
// two things, names are ordered by code point, and everything beyond plain ASCII is written as \uXXXX.

class Num { constructor(s) { this.s = s; } }

function pythonNumber(s) {
  if (/^-?\d+$/.test(s)) return s === '-0' ? '0' : s;
  const x = Number(s);
  if (!isFinite(x)) return x > 0 ? 'Infinity' : '-Infinity';
  if (x === 0) return Object.is(x, -0) ? '-0.0' : '0.0';
  const [m, e] = x.toExponential().split('e'), n = Number(e), sign = m[0] === '-' ? '-' : '', digits = m.replace(/[-.]/g, '');
  if (n < -4 || n >= 16) return `${m}e${n < 0 ? '-' : '+'}${String(Math.abs(n)).padStart(2, '0')}`;
  if (n < 0) return `${sign}0.${'0'.repeat(-n - 1)}${digits}`;
  return digits.length <= n + 1 ? `${sign}${digits.padEnd(n + 1, '0')}.0` : `${sign}${digits.slice(0, n + 1)}.${digits.slice(n + 1)}`;
}

function parse(s) {
  let i = 0;
  const bad = () => { throw new SyntaxError('not JSON'); };
  const space = () => { while (s[i] === ' ' || s[i] === '\n' || s[i] === '\t' || s[i] === '\r') i++; };
  const string = () => {
    const from = i++;
    for (; ; i++) {
      if (i >= s.length) bad();
      if (s[i] === '\\') i++; else if (s[i] === '"') break;
    }
    return JSON.parse(s.slice(from, ++i));
  };
  const number = /-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][-+]?\d+)?/y;
  const words = [['true', true], ['false', false], ['null', null], ['NaN', new Num('NaN')], ['Infinity', new Num('Infinity')], ['-Infinity', new Num('-Infinity')]];
  const value = depth => {
    if (depth > 900) bad();
    space();
    const c = s[i];
    if (c === '"') return string();
    if (c === '{') {
      const out = new Map();
      i++; space();
      if (s[i] === '}') { i++; return out; }
      for (; ;) {
        space();
        if (s[i] !== '"') bad();
        const k = string();
        space();
        if (s[i++] !== ':') bad();
        out.set(k, value(depth + 1));
        space();
        if (s[i] === ',') { i++; continue; }
        if (s[i++] === '}') return out;
        bad();
      }
    }
    if (c === '[') {
      const out = [];
      i++; space();
      if (s[i] === ']') { i++; return out; }
      for (; ;) {
        out.push(value(depth + 1));
        space();
        if (s[i] === ',') { i++; continue; }
        if (s[i++] === ']') return out;
        bad();
      }
    }
    for (const [w, v] of words) if (s.startsWith(w, i)) { i += w.length; return v; }
    number.lastIndex = i;
    const m = number.exec(s);
    if (!m) bad();
    i += m[0].length;
    return new Num(pythonNumber(m[0]));
  };
  const out = value(0);
  space();
  if (i < s.length) bad();
  return out;
}

const isMap = v => v instanceof Map, isBox = v => isMap(v) || Array.isArray(v);

// The JSON object or list in a text, or null. Objects are Maps.
function loads(s) {
  s = strip(s);
  if (!s || !'{['.includes(s[0]) || !'}]'.includes(s[s.length - 1])) return null;
  try { return parse(s); } catch (e) { return null; }
}

function byCodePoint(a, b) {
  const x = [...a], y = [...b];
  for (let i = 0; i < x.length && i < y.length; i++) if (x[i] !== y[i]) return x[i].codePointAt(0) - y[i].codePointAt(0);
  return x.length - y.length;
}

const quoted = s => JSON.stringify(s).replace(/[\x7f-\uffff]/g, c => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));

function dump(v) {
  if (v === null) return 'null';
  if (v instanceof Num) return v.s;
  if (typeof v === 'string') return quoted(v);
  if (Array.isArray(v)) return '[' + v.map(dump).join(',') + ']';
  if (isMap(v)) return '{' + [...v.keys()].sort(byCodePoint).map(k => quoted(k) + ':' + dump(v.get(k))).join(',') + '}';
  return String(v);
}

// ---- addresses

function decoded(s) {
  const src = utf8(s.replace(/\+/g, ' '));
  if (!s.includes('%')) return text(src);
  const out = [];
  for (let i = 0; i < src.length; i++) {
    const h = src[i] === 0x25 ? String.fromCharCode(src[i + 1], src[i + 2]) : '';
    if (/^[0-9A-Fa-f]{2}$/.test(h)) { out.push(parseInt(h, 16)); i += 2; } else out.push(src[i]);
  }
  return text(Uint8Array.from(out));
}

// [[name, value or null]] of a query string or form body, in order, decoded.
function pairs(query) {
  return query.split('&').filter(Boolean).map(part => {
    const at = part.indexOf('=');
    return at < 0 ? [decoded(part), null] : [decoded(part.slice(0, at)), decoded(part.slice(at + 1))];
  });
}

const quote = s => Array.from(utf8(s), b => QUERY_SAFE.has(b) ? String.fromCharCode(b) : hex2(b)).join('');

function queryKey(list, drop, volatile, prefix = 'q:') {
  const keep = [];
  for (let [n, v] of list) {
    if (drop(n) || volatile.has(prefix + n)) continue;
    const j = v ? loads(v) : null;
    if (j !== null) v = dump(clean(j, drop, volatile, prefix + n + '.'));
    keep.push([quote(n), quote(n) + (v === null ? '' : '=' + quote(v))]);
  }
  return keep.sort((a, b) => a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0).map(x => x[1]).join('&');
}

const PORTS = {http: 80, ws: 80, https: 443, wss: 443};

// {scheme, host, path, query}, or null for an address that is not a web address or can't be taken apart.
function split(address) {
  const m = /^([a-z][a-z0-9+.-]*):(?:\/\/([^/?#]*))?([^?#]*)(?:\?([^#]*))?/is.exec(address.replace(/^[\0-\x20]+/, '').replace(/[\t\r\n]/g, ''));
  if (!m || !(m[1].toLowerCase() in PORTS)) return null;
  const scheme = m[1].toLowerCase(), net = (m[2] || '').replace(/^.*@/s, ''), h = /^(\[[^\]]*\]|[^:]*)(?::(.*))?$/s.exec(net);
  if (!h) return null;
  let host = h[1].replace(/^\[|\]$/g, '').toLowerCase().replace(/\.+$/, '');
  if (/[^\x00-\x7f]/.test(host)) { try { host = new URL('http://' + host).hostname; } catch (e) { /* stays as it is */ } }
  if (host.includes(':')) host = `[${host}]`;
  const port = /^\d+$/.test(h[2] || '') && Number(h[2]) <= 65535 ? Number(h[2]) : 0;
  if (port && port !== PORTS[scheme]) host += ':' + port;
  return {scheme, host, path: m[3], query: m[4] || ''};
}

const NO_DROP = () => false, NONE = new Set();
const asSet = v => v instanceof Set ? v : new Set(v || []);

export function normalAddress(address, drop = NO_DROP, volatile = NONE) {
  const p = split(strip(address));
  if (!p) return strip(address).split('#')[0];
  const q = queryKey(pairs(p.query), drop, asSet(volatile));
  return `${p.scheme}://${p.host}${tidy(p.path || '/', PATH_SAFE)}` + (q ? '?' + q : '');
}

export const addressFamily = (method, address) => `${method.toUpperCase()} ${normalAddress(address).split('?')[0]}`;

// A JSON value without sign-in values and without learned volatile fields.
function clean(v, drop, volatile, path = 'b:') {
  if (isMap(v)) {
    const out = new Map();
    for (const [k, x] of v) if (!(drop(k) && !isBox(x) || volatile.has(path + k))) out.set(k, clean(x, drop, volatile, `${path}${k}.`));
    return out;
  }
  if (Array.isArray(v)) return volatile.has(path + '[]') ? [] : v.map(x => clean(x, drop, volatile, path + '[].'));
  return v;
}

// ---- upload bodies

const latin = bytes => { let s = ''; for (let i = 0; i < bytes.length; i += 32768) s += String.fromCharCode.apply(0, bytes.subarray(i, i + 32768)); return s; };
const unlatin = s => Uint8Array.from(s, c => c.charCodeAt(0));

// [[field name, file name, value bytes]]: the random separator line the browser makes up is used and forgotten.
export function multipartParts(body, contentType) {
  const raw = latin(body), m = /boundary="?([^";,]+)"?/i.exec(contentType || '');
  const mark = m ? '--' + strip(m[1]).replace(/[^\x00-\xff]/g, '?') : raw.split('\r\n')[0];
  if (!mark.startsWith('--')) return null;
  const pieces = ('\r\n' + raw).split('\r\n' + mark), out = [];
  if (pieces.length < 2) return null;
  for (const piece of pieces.slice(1)) {
    if (piece.startsWith('--')) break;
    const at = piece.indexOf('\r\n\r\n');
    if (at < 0) continue;
    const head = text(unlatin(piece.slice(0, at)));
    const name = new RegExp(`[;${WS}]name="((?:[^"\\\\]|\\\\[^\\n])*)"|[;${WS}]name=([^;${WS}]+)`, 'i').exec(head), file = /filename="((?:[^"\\]|\\[^\n])*)"/i.exec(head);
    out.push([name ? name[1] || name[2] || '' : '', file ? file[1] : '', unlatin(piece.slice(at + 4))]);
  }
  return out;
}

// ---- GraphQL

function graphqlItems(value) {
  const good = [];
  for (const it of Array.isArray(value) ? value : [value]) {
    if (!isMap(it)) return [];
    const q = it.get('query'), ext = isMap(it.get('extensions')) ? it.get('extensions') : new Map(), kept = ext.get('persistedQuery');
    const full = v => v !== undefined && v !== null && v !== '' && v !== false && !(v instanceof Num && /^-?0(\.0)?$/.test(v.s)) && !(isBox(v) && !(v.size ?? v.length));
    const hash = [isMap(kept) ? kept.get('sha256Hash') : null, it.get('doc_id'), it.get('documentId'), it.get('queryId')].find(full);
    const looks = typeof q === 'string' && new RegExp(`^[${WS}]*(#[^\\n]*\\n[${WS}]*)*(query|mutation|subscription|fragment|\\{)`).test(q);
    if (!(looks || hash !== undefined && (it.has('variables') || it.has('operationName') || ext.size) || full(it.get('operationName')) && it.has('variables'))) return [];
    good.push([it, looks ? q : '', hash === undefined ? '' : hash instanceof Num ? hash.s : typeof hash === 'string' ? hash : dump(hash)]);
  }
  return good;
}

const graphqlText = q => strip(q.replace(/#[^\n]*/g, ' ').replace(new RegExp(`[${WS}]+`, 'g'), ' '));

export function graphqlOperations(body) {
  const value = body && body.length ? loads(typeof body === 'string' ? body : text(body)) : null, out = [];
  for (const [it, q] of value === null ? [] : graphqlItems(value)) {
    const name = typeof it.get('operationName') === 'string' ? it.get('operationName') : '';
    const found = [...graphqlText(q).matchAll(/\b(query|mutation|subscription)\b\s*([A-Za-z_]\w*)?\s*[({@]/g)].map(m => [m[1], m[2] || '']);
    const kinds = new Map(found.map(([k, n]) => [n, k]));
    let kind = kinds.get(name) || (found.length ? found[0][0] : strip(q).startsWith('{') ? 'query' : '');
    if (found.some(([k]) => k === 'mutation') && !kinds.has(name)) kind = 'mutation';
    out.push([kind, name || (found.length ? found[0][1] : '')]);
  }
  return out;
}

// ---- body

const FORM = new RegExp(`^[\\p{L}\\p{N}_.%[\\]~+-]+=[^${WS}]*$`, 'u');

function utf8OrNull(raw) {
  try { return new TextDecoder('utf-8', {fatal: true, ignoreBOM: true}).decode(raw); } catch (e) { return null; }
}

export function bodyKey(body, contentType = '', drop = dropper([], false), volatile = NONE) {
  if (body === null || body === undefined || body.length === 0) return '';
  const raw = typeof body === 'string' ? utf8(body) : body, ct = (contentType || '').toLowerCase(), sha = s => sha256(utf8(s));
  if (ct.includes('multipart/')) {
    const parts = multipartParts(raw, contentType);
    if (parts) {
      const rows = parts.filter(([n]) => !drop(n) && !volatile.has('b:' + n)).map(([n, f, v]) => [n, f, sha256(v)]);
      return 'form:' + sha(dump(rows.sort((a, b) => byCodePoint(a[0], b[0]) || byCodePoint(a[1], b[1]) || byCodePoint(a[2], b[2]))));
    }
  }
  const s = raw.length < 20_000_000 ? utf8OrNull(raw) : null, value = s ? loads(s) : null;
  if (value !== null) {
    const ops = graphqlItems(value);
    if (ops.length) {
      const or = (v, other) => v === undefined || v === null || v === '' || v === false || v instanceof Num && /^-?0(\.0)?$/.test(v.s) || isBox(v) && !(v.size ?? v.length) ? other : v;
      return 'graphql:' + sha(dump(ops.map(([it, q, h]) => [or(it.get('operationName'), ''),
        clean(or(it.get('variables'), new Map()), drop, volatile, 'b:variables.'), h || sha(graphqlText(q))])));
    }
    return 'json:' + sha(dump(clean(value, drop, volatile)));
  }
  if (s !== null && (ct.includes('x-www-form-urlencoded') || !ct && FORM.test(s))) return 'form:' + sha(queryKey(pairs(s), drop, volatile, 'b:'));
  return 'raw:' + sha256(raw);
}

function key(method, address, body, contentType, volatile, keep) {
  const p = address.includes('?') ? split(address) : null, names = p ? pairs(p.query).map(x => x[0]) : [];
  if (body && body.length && (contentType || '').toLowerCase().includes('x-www-form-urlencoded')) names.push(...pairs(typeof body === 'string' ? body : text(body)).map(x => x[0]));
  const drop = dropper(names, keep), learned = asSet(volatile), b = bodyKey(body, contentType, drop, learned);
  return `${method.toUpperCase()} ${normalAddress(address, drop, learned)}${b ? ' ' + b : ''}`;
}

export const canonicalKey = (method, address, body = null, contentType = '', volatile = NONE) => key(method, address, body, contentType, volatile, false);
export const strictKey = (method, address, body = null, contentType = '', volatile = NONE) => key(method, address, body, contentType, volatile, true);

// ---- learning what is volatile

export function requestFields(address, body = null, contentType = '') {
  const out = {};
  const walk = (v, path) => {
    if (isMap(v) && v.size) for (const [k, x] of v) walk(x, isBox(x) ? `${path}${k}.` : path + k);
    else if (Array.isArray(v) && v.length) for (const x of v) walk(x, isBox(x) ? path + '[].' : path + '[]');
    else { const n = path.replace(/\.+$/, ''); out[n] = strip((n in out ? out[n] : '') + '\n' + dump(v)); }
  };
  const put = (prefix, list) => {
    for (const [n, v] of list) {
      const j = v ? loads(v) : null;
      if (j !== null) walk(j, `${prefix}${n}.`);
      else out[prefix + n] = prefix + n in out ? out[prefix + n] + '\n' + (v || '') : v || '';
    }
  };
  const p = split(address);
  if (p) put('q:', pairs(p.query));
  if (body && body.length) {
    const ct = (contentType || '').toLowerCase(), raw = typeof body === 'string' ? utf8(body) : body, parts = ct.includes('multipart/') ? multipartParts(raw, contentType) : null;
    if (parts) for (const [n, , v] of parts) out['b:' + n] = sha256(v);
    else {
      const value = loads(text(raw));
      if (value !== null) walk(value, 'b:');
      else if (ct.includes('x-www-form-urlencoded')) put('b:', pairs(text(raw)));
      else out['b:'] = sha256(raw);
    }
  }
  return out;
}

export function differingFields(a, b) {
  const x = Object.keys(a), y = Object.keys(b);
  if (x.length !== y.length || x.some(k => !(k in b))) return null;
  return x.filter(k => a[k] !== b[k]).sort(byCodePoint);
}

// ---- names of pages and forms of an answer (anysite/store.py)

// A page's address without the #part, unless the #part is the site's own way of naming pages (#/lesson/3).
export function pageName(address) {
  if (!address) return '';
  const at = address.indexOf('#'), base = at < 0 ? address : address.slice(0, at), part = at < 0 ? '' : address.slice(at + 1);
  return (/^https?:/i.test(base) ? normalAddress(base) : base) + (/^[/!]/.test(part) ? '#' + part : '');
}

const VARIANT = ['x-inertia', 'x-inertia-partial-data', 'x-inertia-partial-component', 'hx-request', 'hx-target', 'turbo-frame', 'x-pjax',
  'x-pjax-container', 'rsc', 'next-router-prefetch', 'x-livewire', 'x-up-target', 'x-method-override', 'x-http-method-override',
  'soapaction', 'x-amz-target', 'next-action'];

// The request headers that choose which form of the answer the site sends, as one text.
export function variantOf(headers) {
  const low = {};
  for (const k in headers || {}) low[k.toLowerCase()] = headers[k];
  return VARIANT.filter(h => low[h]).map(h => `${h}=${low[h]}`).join('&');
}

// A request body with the values of password fields blanked, however short they are.
export function withoutPasswords(body, contentType = '') {
  const raw = typeof body === 'string' ? utf8(body) : body;
  if (!raw || raw.length > 2_000_000) return raw;
  let s = latin(raw);
  if (!/pass|pwd/i.test(s)) return raw;
  const name = '[\\w\\[\\].-]*(?:password|passwd|passphrase|pwd|(?<![a-z])pass)[\\w\\[\\].-]*', x = v => 'x'.repeat(v.length);
  s = s.replace(new RegExp(`("${name}"\\s*:\\s*")((?:[^"\\\\]|\\\\.)*)(")`, 'gi'), (m, a, b, c) => a + x(b) + c);
  if (!contentType || /urlencoded/i.test(contentType)) s = s.replace(new RegExp(`((?:^|&)${name.replace('[\\w', '[%\\w')}=)([^&]*)`, 'gi'), (m, a, b) => a + x(b));
  if (/multipart/i.test(contentType)) s = s.replace(new RegExp(`(name="${name}"[^\\r\\n]*\\r\\n(?:[^\\r\\n]+\\r\\n)*\\r\\n)([^]*?)(\\r\\n--)`, 'gi'), (m, a, b, c) => a + x(b) + c);
  return unlatin(s);
}

