// Keeps sign-in values out of a copy (a copy is something people share). The same policy as anysite/privacy.py.
//
//   namesASecret(name)                is a value of this name a sign-in value? ("access_token", "csrf")
//   secretsInText(text)               [[value, field name]] of sign-in values that a site's answer hands out
//   isText(bytes, contentType)        is this a body in which a sign-in value could be read and changed?
//   new Secrets(known)                knows the secrets of one copy and swaps them for harmless ones
//     .add(value, why, password)      remember one; false when it is too short to be swapped everywhere, or known
//     .clean(bytes or text)           the same thing when nothing was found (===), else a changed one
//     .stillIn(bytes or text)         what kinds of sign-in values are in it
//     .note(requestHeaders, headers, body)   remember those of a request and its answer; gives {asked, headers} that may be kept
//     .dump(), .size
//
// A secret is swapped for a made-up value of the SAME LENGTH, the same one everywhere, so the site's own code keeps
// working on the copy. Values under 16 characters are ordinary words too often to be swapped everywhere; a password
// may be shorter (8), when it is clearly not a word. The list itself stays inside the extension, is never exported,
// and is thrown away when the copy is finished.
import {text, toBase64, utf8} from './bytes.js';

const SHORTEST = 16;
const NAMES = '(?:access|refresh|id|auth|session|csrf|xsrf|bearer|api|security|user|login|oauth|remember|' +
  'request[_-]?verification|authenticity|csrfmiddleware)[_-]?token|token|jwt|bearer|sess(?:ion)?[_-]?(?:id|key)?|' +
  'sesskey|csrf|xsrf|_csrf|client[_-]?secret|password|passwd|pwd|secret';
const NAME = new RegExp(`^(?:${NAMES})$`, 'i');
const JSON_FIELD = new RegExp(`\\\\?"_?(${NAMES})\\\\?"\\s*:\\s*\\\\?"([^"\\\\\\s<>]{${SHORTEST},8000})\\\\?"`, 'gi');
const SECRET_HEADER = /token|auth|secret|session|csrf|xsrf|api-?key|password|signature|credential/i;
const NEVER_KEPT = new Set(['cookie', 'authorization', 'proxy-authorization', 'x-api-key']);
const ALNUM = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';

export const namesASecret = name => NAME.test((name || '').replace(/^[_ ]+|[_ ]+$/g, ''));

export function secretsInText(s) {
  const out = [...s.matchAll(JSON_FIELD)].map(m => [m[2], m[1]]);
  if (s.slice(0, 2000).includes('<')) {
    for (const [tag] of s.matchAll(/<(?:meta|input)\b[^>]*>/gi)) {
      const name = /\bname\s*=\s*["']?([^"'\s>]+)/i.exec(tag), value = /\b(?:content|value)\s*=\s*["']([^"']+)["']/i.exec(tag);
      if (!name || !value || value[1].length < SHORTEST || value[1].includes(' ')) continue;
      const n = name[1].toLowerCase().replace(/[^a-z]/g, '');
      if (n.includes('csrf') || n.includes('xsrf') || ['authenticitytoken', 'requestverificationtoken', 'sesskey'].includes(n)) out.push([value[1], name[1]]);
    }
  }
  return out;
}

export function isText(bytes, contentType = '') {
  const ct = contentType.toLowerCase(), head = bytes.subarray(0, 4096);
  if (/^(image\/(?!svg)|video\/|audio\/|font\/|application\/(pdf|zip|wasm|octet-stream|x-protobuf|grpc))/.test(ct)) return false;
  if (bytes.length > 30_000_000 || head.includes(0)) return false;
  if (/text|json|xml|javascript|ecmascript|html|svg|form-urlencoded|mpegurl|graphql/.test(ct)) return true;
  try { new TextDecoder('utf-8', {fatal: true}).decode(head, {stream: true}); return true; } catch (e) { return false; }
}

function isJwt(v) {
  const p = v.split('.');
  if (p.length !== 3 || !p[0].startsWith('eyJ')) return false;
  try { JSON.parse(atob(p[0].replace(/-/g, '+').replace(/_/g, '/'))); return true; } catch (e) { return false; }
}

// A harmless value of the same length and look, in every spelling: only letters and digits change. Of a signed token (JWT) only the signature is swapped: without it
// the token opens nothing, and the site's code can still read the rest.
function standIn(value) {
  const at = isJwt(value) ? value.lastIndexOf('.') + 1 : 0, dice = crypto.getRandomValues(new Uint32Array(value.length));
  return value.slice(0, at) + value.slice(at).split('').map((c, i) => /[A-Za-z0-9]/.test(c) ? ALNUM[dice[i] % 62] : c).join('');
}

const quote = s => encodeURIComponent(s).replace(/[!'()*]/g, c => '%' + c.charCodeAt(0).toString(16).toUpperCase());

// The ways one value can be written in an address, a header, a script or a data file.
function spellings(value) {
  const j = JSON.stringify(value).slice(1, -1), b = toBase64(utf8(value));
  const all = [value, quote(value), quote(value).replace(/%20/g, '+'), j, j.replace(/\//g, '\\/'), b.replace(/=+$/, ''),
    b.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')];
  return all;
}

const RUN = /[A-Za-z0-9_-]{12,}/g;

export class Secrets {
  constructor(known = []) {
    this.known = new Map(); this.stands = new Set(); this.pairs = [];
    for (const [value, stand, why] of known) this.put(value, stand, why);
  }

  get size() { return this.known.size; }

  dump() { return [...this.known].map(([v, [s, w]]) => [v, s, w]); }

  add(value, why = '', password = false) {
    value = String(value ?? '').trim().toWellFormed();
    if (this.known.has(value) || this.stands.has(value)) return false;
    const wordlike = /^(\p{L}+|\p{Nd}+)$/u.test(value);
    if (value.length < (password && !wordlike ? 8 : SHORTEST) || /\s/.test(value) && !password) return false;
    this.put(value, standIn(value), why);
    return true;
  }

  put(value, stand, why) {
    this.known.set(value, [stand, why]); this.stands.add(stand);
    const a = spellings(value), b = spellings(stand), seen = new Set();
    a.forEach((x, i) => {
      if (seen.has(x) || x === b[i]) return;
      seen.add(x);
      const runs = (x.match(RUN) || []).sort((p, q) => q.length - p.length);
      this.pairs.push({was: x, run: runs[0] || '', now: b[i], why});
    });
    this.pairs.sort((p, q) => q.was.length - p.was.length);        // the longest first: a token may hold another one
  }

  // Only the long unbroken runs of letters and digits are searched first, which keeps this fast on a big site.
  hits(s) {
    if (!this.pairs.length) return [];
    const hay = [...new Set(s.match(RUN) || [])].join('\n');
    return this.pairs.filter(p => (p.run ? hay.includes(p.run) : true) && s.includes(p.was));
  }

  clean(data) {
    if (!data || !data.length || !this.pairs.length) return data;
    if (typeof data === 'string') {
      for (const p of this.hits(data)) data = data.replaceAll(p.was, () => p.now);
      return data;
    }
    let out = data;
    for (const p of this.hits(text(data))) {
      if (out === data) out = data.slice();
      overwrite(out, utf8(p.was), utf8(p.now));
    }
    return out;
  }

  stillIn(data) {
    return [...new Set(this.hits(typeof data === 'string' ? data : text(data)).map(p => p.why || 'sign-in value'))].sort();
  }

  // Remember the sign-in values in a request and its answer. Gives back the request's headers as they may be kept,
  // and the answer's headers without the cookies that scripts cannot see. Used also for an answer that is not kept.
  note(requestHeaders, headers, body = null) {
    const asked = {};
    for (const k in requestHeaders || {}) {
      const n = k.toLowerCase(), v = String(requestHeaders[k]);
      if (n === 'authorization') this.add(v.replace(/^\w+\s+/, ''), 'Authorization header');
      else if (!NEVER_KEPT.has(n) && SECRET_HEADER.test(n)) this.add(v, n + ' header');
      asked[n] = NEVER_KEPT.has(n) || SECRET_HEADER.test(n) ? '[left out]' : v;
    }
    const kept = [];
    for (const [k, v] of headers || []) {
      if (k.toLowerCase() === 'set-cookie') {
        const at = v.indexOf('='), name = v.slice(0, at), rest = v.slice(at + 1), value = rest.split(';')[0];
        if (/;\s*httponly/i.test(rest)) { this.cookie(value); continue; }      // the page's code cannot see it, so it is not needed offline
        if (namesASecret(name)) this.cookie(value);
      }
      kept.push([k, v]);
    }
    const type = (kept.find(([k]) => k.toLowerCase() === 'content-type') || [])[1] || '';
    if (body && body.length && body.length < 5_000_000 && !/javascript|css|svg/.test(type) && isText(body, type))
      for (const [value, name] of secretsInText(text(body))) this.add(value, name);
    return {asked, headers: kept};
  }

  cookie(value) {
    this.add(value, 'cookie');
    try { this.add(decodeURIComponent(value), 'cookie'); } catch (e) { /* not written that way */ }
  }
}

function overwrite(bytes, was, now) {
  if (was.length !== now.length) return;           // cannot happen: a stand-in is as long as what it stands for, in every spelling
  for (let i = bytes.indexOf(was[0]); i >= 0 && i + was.length <= bytes.length; i = bytes.indexOf(was[0], i + 1)) {
    let n = 1;
    while (n < was.length && bytes[i + n] === was[n]) n++;
    if (n === was.length) { bytes.set(now, i); i += n - 1; }
  }
}
