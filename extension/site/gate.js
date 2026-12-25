// The safety rules. While CEREBRO saves a site it lets pages talk to the site, and in an automatic run it also presses
// things, inside the person's own signed-in browser. These rules make sure that nothing it does changes the person's account.
// When they are not sure, the answer is no; when something goes wrong inside them, the answer is no as well.
// This is the twin of anysite/gate.py; the words are in words.js; tests/extension_gate_check.py compares the two.
//
//   const gate = makeGate({mode, words, pace, heard, held})
//       mode     "person": a person presses things and CEREBRO only saves.   "explore": CEREBRO presses things itself
//       words    {never: [words], allow: [labels], never_address: [patterns], read_address: [patterns]}, for one site
//       pace     {turn(asked)}: waited for before a request is let go (see Pace in crawl.js)
//       heard(asked, status, headers)     what came back for a request            held(asked, decision)     a request that was stopped
//
//   Controls:   gate.mayPress(what) -> {allow, reason}     what: as describe() below gives it, in the page
//               gate.addressOk(address, base) -> {allow, reason}     before an address is opened or put on a list
//               gate.refused     [{page, find, label, reason, times}]: what was not pressed; "needs the live site"
//   Requests:   gate.judge(asked), judgeSocket, sawAnswer, pressed, navigated, pageScript, workerScript: as core/capture.js wants them
//               gate.files       Map address -> {address, page, label, method}: files that a press would have downloaded
//               gate.kept        Set: addresses that turned out to be a file when they were opened; it is saved
//               gate.expect(address)     let this one through when CEREBRO fetches it, although its address looks like a file
//               gate.keepsBack(asked, status, headers) -> true     the page must not get this answer (a download would begin; it is saved all the same)
//
// How a request is judged. It is the page's own when nothing was pressed since its page was opened and the page is still
// busy with itself; everything else counts as caused by a press.
//   - The page's own: reads go, and so do its POSTs, because pages do not show without them. Not sent: reports about the
//     person ("viewed", "completed", counting), deletions and other plain changes, whatever is called an upload.
//   - Caused by a press: a GET goes unless its address says it changes something. Anything else is held unless there is
//     proof that it only reads.
// What it can't do: some sites note a visit just because a page was opened. No program can prevent that.
import * as W from './words.js';

const set = list => new Set(list);
// A word stands alone when no letter or digit touches it, in any alphabet.
const alone = words => words.length ? new RegExp(`(?<![\\p{L}\\p{N}_])(?:${words.join('|')})(?![\\p{L}\\p{N}_])`, 'iu') : /(?!)/;
const HARD = alone(W.HARD_WORDS), SOFT = alone([...W.SOFT_WORDS, ...W.OTHER_LANGUAGES]), SCRIPTS = new RegExp(W.OTHER_SCRIPTS.join('|'));
const ICONS = set(W.ICON_WORDS), VERBS = set(W.SEGMENT_VERBS), AFTER_ID = set(W.SEGMENT_AFTER_ID), WRITE = set(W.WRITE_TOKENS), WRITE_POST = set(W.WRITE_ONLY_POST),
  READ = set(W.READ_TOKENS), PROGRESS = set(W.PROGRESS_TOKENS), PAIRS = set(W.PROGRESS_PAIRS), OWN_NEVER = set(W.OWN_NEVER), PAGING = set(W.PAGING), NEVER_PAGING = set(W.NEVER_PAGING),
  DOCUMENTS = set(W.DOCUMENT_EXT), VIDEOS = set(W.VIDEO_EXT), SOUNDS = set(W.AUDIO_EXT), STREAMS = set(W.STREAM_EXT), PAGES = set(W.PAGE_EXT);
const SHAPES = 'heart star like favourite favorite fav bookmark thumb thumbs'.split(' ');
const escape = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const unquote = s => { try { return decodeURIComponent(s); } catch (e) { return s; } };
const params = u => [...u.searchParams];
const urlOf = (address, base) => { try { return new URL(address, base); } catch (e) { return null; } };
const noPart = address => address.split('#')[0];
const any = (list, all) => { for (const x of list) if (all.has(x)) return true; return false; };

// ---------------------------------------------------------------- what names say

// 'btnMarkComplete2' -> ['btn', 'mark', 'complete']: the words a program's name is made of.
export const wordsOf = name => (String(name ?? '').replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2').match(/[A-Za-z]+/g) || []).map(w => w.toLowerCase());

function signsOut(segment) {
  const w = wordsOf(segment);
  return w.some(x => ['logout', 'logoff', 'signout', 'signoff'].includes(x)) || w.some((x, i) => (x === 'log' || x === 'sign') && ['out', 'off'].includes(w[i + 1])) || /^(?:log|sign)(?:out|off)/i.test(segment);
}

// Do the words of a request's name say that it changes something?
function writes(name) {
  const w = wordsOf(name);
  return any(w, WRITE) || signsOut(String(name ?? '')) || w.some(x => W.RUN_TOGETHER.test(x));
}

// 'read', 'write' or '' (can't tell) for the name of a request: 'get_lessons', 'markDone', 'x7'.
export function nameSays(name) {
  name = String(name ?? '');
  if (W.KNOWN_READ_ACTIONS.test(name)) return 'read';
  const w = wordsOf(name);
  if (writes(name) || any(w, WRITE_POST)) return 'write';
  return any(w, READ) ? 'read' : '';
}

const looksLikeId = s => /^(?:\d+|[0-9a-f-]{8,}|[\w-]*\d[\w-]*)$/i.test(s || '');
const signOutAddress = u => u.pathname.split('/').some(s => s && signsOut(s)) || params(u).some(([k, v]) => signsOut(k) || W.ACTION_PARAM.test(k) && signsOut(v));

// A link to one file that the site signed and that runs out: such a link only shows the file, whatever else it carries.
const signedFile = u => !!fileKind(u.href) && params(u).some(([k]) => /^(?:(?:x-\w+-)?signature|sig)$/i.test(k)) && params(u).some(([k]) => /^(?:(?:x-\w+-)?expires|exp|se)$/i.test(k));

// Why opening this address in the ordinary way would change something, or ''.
export function addressWrites(address) {
  const u = new URL(address);
  if (signOutAddress(u)) return 'it signs you out';
  const parts = u.pathname.split('/').filter(Boolean).map(unquote);
  for (let i = 0; i < parts.length; i++) {
    const bare = parts[i].replace(/\.\w{2,5}$/, ''), low = bare.toLowerCase();
    if (VERBS.has(low) || W.SEGMENT_PHRASES.test(bare) || W.RUN_TOGETHER.test(low)) return `its address says '${bare}'`;
    if (AFTER_ID.has(low) && i && looksLikeId(parts[i - 1])) return `its address says '${bare}'`;
    // 'markComplete' and 'delete_item' are names in a program; 'Save-the-planet' is a title
    if ((/[a-z][A-Z]/.test(bare) || bare.includes('_') && bare === low) && !bare.includes('-') && !/(?:^|\/)wiki\//i.test(u.pathname) && WRITE.has(wordsOf(bare)[0])) return `its address says '${bare}'`;
  }
  for (const [k, v] of params(u)) {
    if (W.FORGERY_PARAM.test(k) && !(k.toLowerCase() === 'nonce' && signedFile(u))) return `it carries a one-time code ('${k}') that sites add to links that change something`;
    if (W.ACTION_PARAM.test(k) && v && writes(v) && !W.KNOWN_READ_ACTIONS.test(v)) return `it asks for '${v.slice(0, 60)}'`;
    const w = wordsOf(k);
    if (w.length === 1 && (VERBS.has(w[0]) && !['cart', 'basket'].includes(w[0]) || ['mark', 'done', 'completed', 'toggle'].includes(w[0]))) return `its address says '${k}'`;
  }
  return '';
}

const ending = u => (/\.[^./]*$/.exec(u.pathname.split('/').pop().toLowerCase().replace(/^\.+/, '')) || [''])[0];

// 'documents', 'videos', 'audio' or 'stream' when the address is that of a file, else ''.
export function fileKind(address, type = '') {
  const u = urlOf(address), e = u ? ending(u) : '';
  for (const [kind, all] of [['documents', DOCUMENTS], ['videos', VIDEOS], ['audio', SOUNDS], ['stream', STREAMS]]) if (all.has(e)) return kind;
  return type === 'media' ? 'videos' : '';
}

// Does the address say "download" without a file ending?
export function downloadish(address, opened = true) {
  const u = urlOf(address);
  if (!u || !PAGES.has(ending(u))) return false;
  const there = u.pathname + u.search;
  return W.DOWNLOADISH.test(there) || opened && W.FILE_PARAM.test(there);
}

// ---------------------------------------------------------------- what a request says

const flatten = (value, name = '', out = new Map()) => {
  if (value && typeof value === 'object' && Object.keys(value).length) for (const k of Object.keys(value)) flatten(value[k], name ? `${name}.${k}` : k, out);
  else out.set(name, value && typeof value === 'object' ? JSON.stringify(value) : value);
  return out;
};

// What a request sends: kind is none, json, form, multipart, graphql or other.
class Body {
  constructor(raw, contentType = '') {
    this.raw = raw && raw.length ? raw : null; this.kind = this.raw ? 'other' : 'none'; this.data = {}; this.files = false;
    if (!this.raw || raw.length > 4_000_000) return;
    const type = contentType.toLowerCase();
    if (type.includes('multipart/form-data')) {
      const mark = /boundary="?([^";]+)"?/i.exec(contentType);
      if (!mark) return;
      this.kind = 'multipart';
      const all = new TextDecoder().decode(raw);
      for (const part of all.split('--' + mark[1]).slice(1, -1)) {
        const at = part.indexOf('\r\n\r\n'), head = at < 0 ? part : part.slice(0, at), name = /name="([^"]*)"/.exec(head);
        if (/filename\*?=/i.test(head)) this.files = true;
        if (name) this.data[name[1]] = at < 0 ? '' : part.slice(at + 4, -2);
      }
      return;
    }
    let text;
    try { text = new TextDecoder('utf-8', {fatal: true}).decode(raw); } catch (e) { return; }
    if (type.includes('application/graphql') && !type.includes('json')) { this.kind = 'graphql'; this.data = {query: text}; return; }
    if (/^\s*[{[]/.test(text)) try { this.data = JSON.parse(text); this.kind = 'json'; return; } catch (e) { this.data = {}; }
    if (type.includes('x-www-form-urlencoded') || /^[\w[\]$.%+:*-]+=[^\s]*$/.test(text)) { this.kind = 'form'; this.data = Object.fromEntries(new URLSearchParams(text)); }
  }
  get(name) { return this.data && !Array.isArray(this.data) && Object.hasOwn(this.data, name) ? this.data[name] : undefined; }
  get rows() { return Array.isArray(this.data) ? this.data : [this.data]; }
  get name() { return this.known ??= this.raw ? [...this.raw.subarray(0, 200_000)].reduce((h, b) => Math.imul(h, 31) + b | 0, this.raw.length) + ' ' + this.raw.length : ''; }
}

// The kinds of operation in a GraphQL text: query, mutation ... Empty: it is not GraphQL.
export function graphqlKinds(text) {
  const s = String(text ?? '').replace(/"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|#[^\n]*/g, ' '), kinds = new Set();
  let depth = 0, word = null;
  for (const [t] of s.matchAll(/[A-Za-z_]\w*|[{}()]/g)) {
    if (t === '{' || t === '(') {
      if (!depth && t === '{') { kinds.add(word || 'query'); word = null; }
      depth++;
    } else if (t === '}' || t === ')') {
      if (--depth < 0) return new Set(['unreadable']);
    } else if (!depth && word === null) word = ['query', 'mutation', 'subscription', 'fragment'].includes(t) ? t : 'unreadable';
  }
  if (depth || word) return new Set(['unreadable']);
  kinds.delete('fragment');
  return kinds;
}
const onlyAsks = kinds => kinds.size > 0 && [...kinds].every(k => k === 'query' || k === 'subscription');

function hashOf(row) {
  let ext = row.extensions;
  if (typeof ext === 'string') try { ext = JSON.parse(ext); } catch (e) { ext = null; }
  if (ext && typeof ext.persistedQuery === 'object' && ext.persistedQuery) return ext.persistedQuery.sha256Hash;
  return 'variables' in row ? row.doc_id || row.queryId || row.documentId || row.query_hash : undefined;
}
const isRow = x => !!x && typeof x === 'object' && !Array.isArray(x);

// The names a request gives itself: 'action', 'method', 'methodname' ...
function namesIn(u, headers, body) {
  const out = params(u).filter(([k, v]) => W.ACTION_PARAM.test(k) && v).map(([, v]) => v), calls = [];
  if (headers['x-amz-target']) out.push(headers['x-amz-target'].split('.').pop());
  if (headers['next-action']) out.push('next-action');
  for (const row of body.rows) if (isRow(row)) for (const [k, v] of Object.entries(row)) if (W.ACTION_PARAM.test(k) && typeof v === 'string' && v) out.push(v);
  const message = body.get('message');                                     // Salesforce
  if (typeof message === 'string' && message.includes('descriptor')) { const d = [...message.matchAll(/"descriptor"\s*:\s*"([^"]+)"/g)].map(m => m[1].split('$').pop()); out.push(...d.length ? d : ['?']); }
  const parts = body.get('components'), updates = body.get('updates');     // Livewire
  for (const c of Array.isArray(parts) ? parts : []) if (isRow(c)) {
    for (const x of c.calls || []) if (isRow(x)) calls.push(x.method);
    for (const k of Object.keys(c.updates || {})) calls.push(pagingName('?.' + k) ? 'search' : 'set');
  }
  if (Array.isArray(updates) && body.get('fingerprint')) for (const x of updates) { const p = isRow(x) && x.payload || {}; calls.push(p.method || (pagingName('?.' + p.name) ? 'search' : 'set')); }
  return [...out, ...calls.map(c => String(c || '?'))];
}

function operationsIn(body) {
  const out = [];
  for (const row of body.rows) if (isRow(row)) {
    out.push(String(row.operationName || ''));
    for (const m of String(row.query || '').matchAll(/\bmutation\s+(\w+)|\bmutation\b[^{]*\{\s*(?:\w+\s*:\s*)?(\w+)/g)) out.push(m[1] || m[2]);
    for (const m of String(row.query || '').matchAll(/\bmutation\b[^{]*\{\s*(?:\w+\s*:\s*)?(\w+)/g)) out.push(m[1]);
  }
  return out.filter(Boolean);
}

function pagingName(path) {
  const parts = path.split(/[.[\]]+/).filter(x => x && !/^\d+$/.test(x)).slice(1), last = parts[parts.length - 1];
  if (!last || NEVER_PAGING.has(last.toLowerCase())) return false;
  return parts.some(x => {
    const w = wordsOf(x), end = w[w.length - 1];
    return PAGING.has(x.toLowerCase().replace(/[_-]/g, '')) || PAGING.has(end) && !['start', 'first', 'last', 'index', 'number'].includes(end) && !any(w, WRITE);
  });
}

// ASP.NET pages send everything to one address; the name of the control says what it is.
function postback(target, argument) {
  if (writes(target) || writes(argument.split('$')[0])) return 'write';
  if (/^(?:Page|Sort|Select|Expand|Collapse)\$/.test(argument)) return 'read';
  const last = target.split(/[$:]/).reverse().find(s => s && !/^ctl\d+$/.test(s)) || '';
  return wordsOf(last).some(w => READ.has(w) || ['page', 'tab', 'tabs', 'sorting', 'expand', 'collapse', 'next', 'prev', 'previous'].includes(w)) ? 'read' : '';
}

function framework(body) {
  const f = body.data && !Array.isArray(body.data) ? body.data : {};
  if ('__VIEWSTATE' in f || '__EVENTTARGET' in f) {
    if (Object.entries(f).some(([k, v]) => v && wordsOf(k).includes('password'))) return 'write';
    const t = f.__EVENTTARGET || '', a = f.__EVENTARGUMENT || '';
    if (t && postback(t, a) === 'read') return 'read';
    return /^(?:Page|Sort)\$?\w*$/.test(a) && t ? 'read' : 'write';
  }
  if ('javax.faces.ViewState' in f || 'jakarta.faces.ViewState' in f) {
    const src = f['javax.faces.source'] || f['jakarta.faces.source'] || '';
    return src && Object.keys(f).some(k => /_(?:pagination|sorting|filtering|scrolling|tabChange|contentLoad|rppDD)$/.test(k)) && !writes(src) ? 'read' : 'write';
  }
  return '';
}

// The last part of an address that is a name and not a number or an id.
function lastName(path) {
  for (const s of path.split(/[/:]/).filter(Boolean).map(unquote).reverse()) { const bare = s.replace(/\.\w{2,5}$/, ''); if (!looksLikeId(bare) || !/\d/.test(bare)) return bare; }
  return '';
}
const CONTENT = set(['title', 'name', 'text', 'content', 'description', 'body', 'note', 'message', 'comment']);

function pathSays(path, body) {
  const last = lastName(path);
  if (path.split(/[/:]/).filter(Boolean).map(unquote).some(p => !p.includes('-') && writes(p)) || writes(last)) return 'write';
  const w = wordsOf(last);
  if (['search', 'query', 'filter', 'autocomplete', 'suggest'].includes(w[w.length - 1])) return 'read';
  // POST /api/list with a title in it makes a new list
  if ([...flatten(body.data).keys()].some(k => CONTENT.has(wordsOf(k.split('.').pop()).pop()))) return '';
  return READ.has(w[0]) ? 'read' : '';
}

// What a message on a live connection is called. null: it only keeps the connection going. []: can't tell.
function socketNames(message) {
  let m = message.replace(/^[\x1e\n\r ]+|[\x1e\n\r ]+$/g, ''), data;
  if (/^(?:|[0-3]|40.*|2probe|ping|pong|heartbeat|o|h)$/is.test(m)) return null;
  m = m.replace(/^42\d*(?:\/[^,[]*,)?\d*(?=\[)/, '');                      // Socket.IO: 42["event",{...}]
  try { data = JSON.parse(m.split('\x1e')[0]); } catch (e) { return /^[\w:.$ -]{1,80}$/.test(m) ? [m.slice(0, 80)] : []; }
  if (Array.isArray(data)) {
    if (data.length === 5 && typeof data[3] === 'string') {                // Phoenix [ref, ref, topic, event, payload]
      const event = data[3], load = isRow(data[4]) ? data[4] : {};
      if (W.CONNECTION_WORDS.test(event)) return null;
      return [event === 'event' ? String(load.event || event) : event === 'live_patch' ? 'goto' : event];
    }
    data = isRow(data[0]) ? data[0] : {event: data.length ? data[0] : ''};
  }
  if (!isRow(data)) return [];
  if (data.protocol || data.type === 6) return null;                       // SignalR says hello and stays awake
  if (typeof data.t === 'string' && isRow(data.d) && 'a' in data.d) return ['q', 'g', 'n', 's', 'auth', 'gauth', 'unauth'].includes(data.d.a) ? null : ['write'];      // Firebase
  if (data.msg === 'method') return [String(data.method || '?')];          // Meteor
  if (isRow(data.payload) && typeof data.payload.query === 'string') return [onlyAsks(graphqlKinds(data.payload.query)) ? 'query' : 'mutation'];
  const names = NAMES.map(k => data[k]).filter(x => typeof x === 'string' && x);
  if (names.length && W.CONNECTION_WORDS.test(names[0]) && !names.slice(1).some(n => nameSays(n) === 'write' && !W.CONNECTION_WORDS.test(n))) return null;
  return names;
}

// A message that asks for what was said before: {"type": "history", "before": 1}.
const NAMES = ['target', 'method', 'action', 'event', 'command', 'cmd', 'op', 'type', 'msg', 'name'], WHERE = set(['before', 'after', 'cursor', 'offset', 'limit', 'page', 'until', 'since']);
function asksForOlder(message) {
  let data;
  try { data = JSON.parse(message); } catch (e) { return false; }
  if (!isRow(data)) return false;
  const named = NAMES.map(k => data[k]).filter(Boolean).map(String), fields = [...flatten(data).keys()].map(k => wordsOf(k.replace(/\.\d+(?=\.|$)/g, '')).pop()).filter(Boolean);
  return named.length === 1 && ['history', 'older', 'earlier'].includes(wordsOf(named[0]).pop()) && !writes(named[0]) && any(fields, WHERE) && !fields.some(f => f !== 'name' && CONTENT.has(f) || f === 'value');
}

// ---------------------------------------------------------------- the rules

const SIGNS_OUT = 'This would have signed you out.', CHANGES = 'This would have changed something on the site.', REPORT = 'A report to the site about what you looked at. The page does not need it.',
  UNSURE = 'Nothing showed whether this only reads something or changes it, so it was not sent.', CHECK_FAILED = 'The safety check itself failed, so this was not sent.';
export const SEPARATE = 'A file. It is fetched separately.';
const no = (reason, category = 'write', more = {}) => ({allow: false, reason, category, ...more});
const yes = (category = 'read', more = {}) => ({allow: true, reason: '', category, ...more});
const LONGEST_LOAD = 60_000, QUIET = 5000;

export function makeGate({mode = 'person', words = {}, pace = null, heard = null, held = null} = {}) {
  const explore = mode === 'explore', never = alone((words.never || []).map(escape)), allowed = new Set((words.allow || []).map(w => w.toLowerCase().split(/\s+/).join(' ')));
  const neverAddress = (words.never_address || []).map(r => new RegExp(r, 'i')), reads = (words.read_address || []).map(r => new RegExp(r, 'i'));
  const exact = new Set(), shapes = new Map(), hashes = new Map(), gets = new Set(), tabs = new Map(), expected = new Set(), refused = new Map(), files = new Map(), kept = new Set();
  const listed = (all, address) => all.some(r => r.test(address));

  // ---- controls
  function addressWhy(address, base) {
    if (/^\s*javascript:/i.test(address)) {
      const m = /__doPostBack\(\s*'([^']*)'\s*,\s*'([^']*)'/.exec(unquote(address));
      return m && postback(m[1], m[2]) === 'write' ? 'what it runs has a name that says it changes something' : '';
    }
    const u = new URL(address, base || 'http://x.invalid/');
    if (!/^https?:$/.test(u.protocol)) return '';
    if (listed(neverAddress, u.href)) return "this site's list says never to open its address";
    return listed(reads, u.href) && !signOutAddress(u) ? '' : addressWrites(u.href);
  }

  function whyNot(c) {
    const get = k => String(c[k] ?? '').trim().replace(/\s+/g, ' '), said = ['name', 'aria', 'title', 'value', 'label'].map(k => get(k).slice(0, 200)).filter(Boolean);
    const kind = get('kind').toLowerCase(), states = new Set(c.states || []), fields = c.fields || {};
    for (const t of said) { const m = never.exec(t); if (m) return `it says '${m[0]}', which this site's list says never to press`; }
    const may = said.some(t => allowed.has(t.toLowerCase()));
    for (const t of said) { const m = HARD.exec(t); if (m && !(may && !signsOut(m[0]))) return `it says '${m[0]}'`; }
    const opens = ['tab', 'summary', 'treeitem'].includes(kind) || states.has('aria-expanded'), cookies = said.some(t => W.COOKIE_WORDS.test(t));
    for (const t of may ? [] : said) {
      let m = t.length <= 80 ? SOFT.exec(t) : null;
      if (m && !(cookies && ['accept', 'agree', 'decline', 'reject', 'confirm'].includes(m[0].toLowerCase()))) {
        // a tab 'Completed', a section 'Save the planet': it opens something. 'Save' on its own does not
        const tab = kind === 'tab', low = t.toLowerCase();
        if (!opens || t.split(' ').length < 3 && !(tab && low !== m[0].toLowerCase() || tab && low.endsWith('ed'))) return `it says '${m[0]}'`;
      }
      m = t.length <= 80 ? SCRIPTS.exec(t) : null;
      if (m && !opens) return `it says '${m[0]}'`;
    }
    for (const k of ['href', 'action']) {
      if (!get(k) || k === 'action' && c.submits === false) continue;
      const why = addressWhy(get(k), get('base') || get('page'));
      if (why) return why;
    }
    if (/\b(?:delete|destroy|log_?out|sign_?out|unsubscribe|purchase|markComplete|markAs\w+)\w*\s*\(/i.test(get('script'))) return 'what it runs has a name that says it changes something';
    if (kind === 'file' || fields.file && c.submits) return 'it sends a file';
    if (kind === 'reset') return 'it empties a form';
    if (c.submits && fields.password) return 'it sends a form with a password';
    if (c.submits && fields.text) return 'it sends a form that somebody writes in';
    const hint = new Set(wordsOf(get('hint'))), toggle = ['checkbox', 'switch', 'menuitemcheckbox'].includes(kind) || states.has('aria-pressed') || states.has('aria-checked') || SHAPES.some(x => hint.has(x));
    if (!said.some(t => /[\p{L}\p{N}_]/u.test(t)) && !may) {
      if (toggle) return any(hint, allowed) ? '' : 'it is a switch, a star or a heart with no words on it';
      const picture = [...hint].filter(x => ICONS.has(x)).sort()[0];
      if (picture && !opens) return `it has no words, and its picture is '${picture}'`;
    }
    return '';
  }

  function mayPress(c) {
    let why;
    try { why = whyNot(c); } catch (e) { why = 'it could not be checked'; }
    if (!why) return {allow: true, reason: ''};
    const about = c && typeof c === 'object' ? c : {}, label = String(['name', 'aria', 'label', 'title', 'value'].map(k => about[k]).find(Boolean) || '').slice(0, 200) || '(no words on it)';
    note(about.page, about.find, label, why);
    return {allow: false, reason: why};
  }

  function note(page = '', find = '', label = '', reason = '') {
    const key = [page, find, label, reason].join('\n'), was = refused.get(key);
    if (was) was.times++; else if (refused.size < 5000) refused.set(key, {page, find, label, reason, times: 1});
  }

  function addressOk(address, base = '') {
    let why;
    try { why = addressWhy(address, base); } catch (e) { why = 'the address could not be read'; }
    return {allow: !why, reason: why};
  }

  // ---- whose request is it
  const tabOf = id => tabs.get(id) || tabs.set(id, {main: 0, frames: new Map(), last: 0}).get(id);

  function own(a, now) {
    const t = tabOf(a.tab), last = t.last, at = a.pressed ? now - a.pressed.ago : -1;
    t.last = now;
    if (a.main && a.nav) return !a.pressed;                                // opened by CEREBRO or by the person, not by a press
    const since = a.frame && a.frame !== 'main' && t.frames.get(a.frame) || t.main || (a.pressed ? 0 : now);
    if (since <= at || now - since > LONGEST_LOAD) return false;
    return !!a.loading || now - Math.max(since, last) < QUIET;
  }

  // ---- requests
  function decide(a) {
    const u = new URL(a.address);
    if (!/^https?:$/.test(u.protocol)) return yes();
    const method = (a.method || 'GET').toUpperCase(), headers = a.headers || {}, body = new Body(a.body, a.contentType), address = noPart(a.address);
    const theirs = ['x-http-method-override', 'x-http-method', 'x-method-override'].map(h => headers[h]).concat(params(u).filter(([k]) => k.toLowerCase() === '_method').map(([, v]) => v),
      ['form', 'multipart'].includes(body.kind) ? [body.get('_method')] : []).filter(Boolean).map(s => String(s).toUpperCase());
    const real = theirs.find(s => !['GET', 'HEAD', 'OPTIONS'].includes(s)) || (theirs.length && method === 'POST' ? 'GET' : method), reading = ['GET', 'HEAD', 'OPTIONS'].includes(real);
    const mine = own(a, Date.now()), stay = {status: a.nav ? 204 : 0}, d = judged();       // 204: the page stays where it is
    return {...d, own: mine};

    function judged() {
      if (method === 'OPTIONS') return yes();
      if (signOutAddress(u)) return no(SIGNS_OUT, 'write', stay);
      if (a.signing && !explore) return yes('sign-in', {store: false});
      if (listed(neverAddress, a.address)) return no("Your list for this site says never to open this address.", 'write', stay);
      if (a.type === 'ping' || a.type === 'beacon') return no(REPORT, 'leaving', {status: 204});
      const f = file();
      if (f) return f;
      if (reading && ['GET', 'HEAD'].includes(method)) return get();
      // everything below sends something to the site
      if (['refresh_token', 'client_credentials'].includes(body.get('grant_type')) || W.SIGN_IN_PATH.test(u.pathname) && !u.pathname.split('/').some(writes)) return yes('sign-in', {store: false});
      if (body.files && !mine) return no('This would have sent a file to the site.', 'write', stay);
      if (listed(reads, a.address)) return yes();
      const names = namesIn(u, headers, body), gql = graphql(u, body);
      if (reading && gql === null && !names.some(writes)) return get();    // a GET that travels as a POST, and says so
      if (mine) return ownPost(names, gql);
      if (['DELETE', 'PUT', 'PATCH'].includes(real)) return no(CHANGES, 'write', stay);
      if (exact.has(`${method} ${address} ${body.name}`)) return yes();    // the page sent exactly this by itself while loading
      if (gql !== null) return gql === 'read' ? yes() : no(gql === 'write' ? CHANGES : UNSURE, 'write', stay);
      const form = framework(body);
      if (form) return form === 'read' ? yes() : no(CHANGES, 'write', stay);
      if (anotherPage(method, u, body)) return yes();
      const said = new Set(names.map(nameSays));
      if (said.has('write')) return no(CHANGES, 'write', {...stay, detail: names.find(n => nameSays(n) === 'write').slice(0, 60)});
      if (names.length) return said.size === 1 && said.has('read') ? yes() : no(UNSURE, 'write', stay);
      if (W.KNOWN_READS.some(([h, p]) => h.test(u.host) && p.test(u.pathname))) return yes();
      return pathSays(u.pathname, body) === 'read' && !addressWrites(a.address) ? yes() : no(UNSURE, 'write', stay);
    }

    // A press may not start a download: the file is put on a list and fetched once, into the copy.
    function file() {
      if (!explore || expected.has(address) && !a.nav && !a.pressed || ['image', 'stylesheet', 'script', 'font', 'manifest', 'texttrack', 'websocket', 'media'].includes(a.type)) return null;
      const kind = fileKind(a.address), page = !mine && (a.nav || !kind) && downloadish(a.address, a.nav);
      if (!page && !(kind === 'documents' && !mine) && !(kind && a.nav)) return null;
      if (method !== 'GET') return no('The site makes this file only when asked in a way that could change something.', 'file', stay);
      if (!files.has(address)) files.set(address, {address, page: a.page, label: a.pressed ? a.pressed.label : '', method});
      return no(SEPARATE, 'file', stay);
    }

    function get() {
      if (graphql(u, new Body(null)) === 'write') return no(CHANGES, 'write', stay);
      let why = listed(reads, a.address) ? '' : addressWrites(a.address);
      if (why && mine && !a.nav && !((headers.purpose || '') + (headers['sec-purpose'] || '')).includes('prefetch') && a.type !== 'prefetch') why = '';       // part of the page: any visit asks for it
      if (why && !a.nav && gets.has(address)) why = '';
      if (why && !a.nav && why.includes('one-time code')) {                // '?action=get_lessons&nonce=1a2b': the name is clear
        const names = params(u).filter(([k]) => W.ACTION_PARAM.test(k)).map(([, v]) => v);
        if (names.length && names.every(n => nameSays(n) === 'read')) why = '';
      }
      return why ? no(why === 'it signs you out' ? SIGNS_OUT : 'This address may change something on the site.', 'write', {...stay, detail: why}) : yes(mine ? 'own' : 'read');
    }

    // Something a page sends by itself while loading. Pages don't show without it, so it goes - unless it is a report
    // about the person or plainly changes something.
    function ownPost(names, gql) {
      const last = lastName(u.pathname);
      const inner = any(wordsOf(last), READ) ? [] : u.pathname.split('/').filter(Boolean).map(unquote).filter(x => x !== last && wordsOf(x).length <= 2 && wordsOf(x).some(w => PROGRESS.has(w) && w !== 'complete'));      // '/api/progress/lesson', not '/progress/get'
      const all = [last, ...inner, ...names, ...(gql !== null && gql !== 'read' ? operationsIn(body) : [])];
      for (let i = 0; i < all.length; i++) {
        const n = all[i], w = wordsOf(n), changes = any(w, OWN_NEVER);
        if (n.includes('-') && w.length > 3) continue;                     // a title: '/making-progress-in-maths/'
        if (any(w, READ) && !changes) continue;                            // 'getProgress' asks, it does not report
        const report = any(w, PROGRESS) || w.some((x, k) => PAIRS.has(x + ' ' + w[k + 1])) || w.length === 1 && w[0] === 'collect' || w.includes('view') && (w.length === 1 || i > 0);
        if (report && gql !== 'read') return no(REPORT, 'progress', {status: 204});
        if ((changes || w.some(x => W.RUN_TOGETHER.test(x))) && gql !== 'read' && real !== 'GET') return no(CHANGES, 'write', {...stay, detail: n.slice(0, 60)});
      }
      if (real === 'DELETE') return no(CHANGES, 'write', stay);
      if (gql !== 'read' && /xapi/i.test(a.address)) return no(REPORT, 'progress', {status: 204});
      for (const row of body.rows) if (isRow(row)) {                       // asking the same again changes nothing new
        const h = hashOf(row), kinds = typeof row.query === 'string' ? graphqlKinds(row.query) : new Set();
        if (h && !kinds.has('mutation') && !hashes.has(String(h)) && !writes(row.operationName)) hashes.set(String(h), 'query');
      }
      return yes('own');
    }
  }

  // null: it isn't GraphQL. 'read', 'write', or 'unsure' for one that only names a number.
  function graphql(u, body) {
    const q = Object.fromEntries(u.searchParams), here = /(?:^|\/)(?:graphql|gql|graphiql)(?:\/|$|\.)/i.test(u.pathname), kinds = new Set();
    const rows = body.kind === 'none' ? [q] : [...body.rows, ...(here && q.query ? [q] : [])];
    for (const row of rows) {
      if (!isRow(row)) { if (here) kinds.add('unsure'); continue; }
      const text = row.query || row.mutation;
      if (typeof text === 'string' && (here || body.kind === 'graphql' || /^(?:\s*(?:#[^\n]*\n\s*)*(?:query|mutation|subscription|fragment)\b[^=]*\{|\s*\{\s*\w+[\s\S]*\}\s*$)/.test(text))) {
        const k = graphqlKinds(text);
        kinds.add(onlyAsks(k) ? 'read' : k.has('mutation') ? 'write' : 'unsure');
        continue;
      }
      const h = hashOf(row);
      if (h || here) { const known = h && hashes.get(String(h)); kinds.add(known === 'query' ? 'read' : known === 'mutation' ? 'write' : 'unsure'); }
    }
    if (body.kind === 'none' && !here) kinds.delete('unsure');
    return kinds.has('write') ? 'write' : kinds.has('unsure') ? 'unsure' : kinds.size ? 'read' : null;
  }

  // ---- what the site's pages sent by themselves while loading
  const shapeOf = (u, body) => flatten({'?': Object.fromEntries(u.searchParams), body: body.data});
  function learn(a, d) {
    const method = a.method.toUpperCase(), address = noPart(a.address);
    if (method === 'GET' || method === 'HEAD') { if (gets.size < 20000) gets.add(address); return; }
    const u = new URL(a.address), body = new Body(a.body, a.contentType);
    if (d.category !== 'own' || namesIn(u, a.headers, body).some(writes)) return;
    exact.add(`${method} ${address} ${body.name}`);
    if (!['json', 'form', 'multipart', 'none'].includes(body.kind)) return;
    const key = `${method} ${u.origin}${u.pathname}`, rows = shapes.get(key) || shapes.set(key, []).get(key);
    if (rows.length < 200) rows.push(shapeOf(u, body));
  }

  // The page sent this itself, only with another page number, order or search word.
  function anotherPage(method, u, body) {
    if (!['json', 'form', 'multipart', 'none'].includes(body.kind) || body.files) return false;
    const now = shapeOf(u, body);
    return (shapes.get(`${method} ${u.origin}${u.pathname}`) || []).some(old => [...new Set([...old.keys(), ...now.keys()])].every(k => old.has(k) && now.has(k) && old.get(k) === now.get(k) || pagingName(k)));
  }

  return {
    mode, explore, files, kept, decide, mayPress, addressOk, note, pageScript: explore ? `(${behave})();\n` : '', workerScript: '',
    get refused() { return [...refused.values()]; },
    expect: address => expected.add(noPart(address)),

    async judge(a) {
      let d;
      try { d = decide(a); } catch (e) { d = no(CHECK_FAILED, 'error', {detail: e.message}); }
      if (d.allow) {
        if (d.own && ['own', 'read'].includes(d.category)) learn(a, d);
        if (pace) { const late = await pace.turn(a); if (late) d = no(late, 'busy'); }
      }
      if (!d.allow && held) held(a, d);
      return d;
    },

    judgeSocket(a) {
      let d;
      try {
        let m = a.data;
        const mine = !a.pressed && own({...a, frame: 'main'}, Date.now());
        if (typeof m !== 'string') try { m = new TextDecoder('utf-8', {fatal: true}).decode(m); } catch (e) { m = null; }
        const said = m === null ? [] : socketNames(m);
        if (said === null) d = yes();
        else if (mine) d = said.some(n => { const w = wordsOf(n); return !any(w, READ) && (any(w, PROGRESS) || any(w, OWN_NEVER)); }) ? no('This message would have reported or changed something on the site.') : yes('own');
        else d = said.length && (said.every(n => nameSays(n) === 'read') || asksForOlder(m)) ? yes() : no('Nothing showed that this message only reads something, so it was not sent.');
      } catch (e) { d = no(CHECK_FAILED, 'error', {detail: e.message}); }
      if (!d.allow && held) held({...a, method: 'SOCKET'}, d);
      return d;
    },

    sawAnswer(a, status, headers) { if (heard) heard(a, status, headers); },
    pressed() { /* every request brings the news of a press with it */ },
    navigated({tab, frame, main}) {
      const t = tabOf(tab);
      if (main) { t.main = Date.now(); t.frames.clear(); t.last = Date.now(); } else t.frames.set(frame, Date.now());
    },

    // In an automatic run nothing may land in the person's downloads folder. The answer is saved; the page does not get it.
    keepsBack(a, status, headers) {
      if (!explore || a.type !== 'document' || status !== 200) return false;
      const one = name => (headers.find(([k]) => k.toLowerCase() === name) || [])[1] || '', type = one('content-type').toLowerCase();
      const file = /^\s*attachment/i.test(one('content-disposition')) || !!type && !/^(?:text\/|image\/|application\/(?:xhtml|xml|json|javascript|ecmascript)|multipart\/x-mixed)|\+(?:xml|json)\b/.test(type);
      if (file) kept.add(noPart(a.address));
      return file;
    },
  };
}

// ---------------------------------------------------------------- inside the pages of an automatic run (handed over as text)

// Nobody sits in front of these pages. Questions are answered "No", a new window only says where it would have gone, and
// nothing is put on the person's clipboard, printed, shared or asked for. self.__cbAsked is what was asked, self.__cbOpened the windows.
function behave() {
  if (self.__cbAsked || !self.document) return;
  const asked = [], opened = [], hide = (o, k, value) => { try { Object.defineProperty(o, k, {value, configurable: true, writable: true}); } catch (e) { /* fixed */ } };
  hide(self, '__cbAsked', asked); hide(self, '__cbOpened', opened);
  self.alert = () => {};
  self.confirm = t => { asked.push(String(t ?? '').slice(0, 200)); return false; };
  self.prompt = t => { asked.push(String(t ?? '').slice(0, 200)); return null; };
  const went = u => { try { const a = new URL(String(u || ''), document.baseURI).href; if (/^https?:/.test(a)) opened.push(a); } catch (e) { /* no address */ } };
  self.open = u => {
    if (u) went(u);
    const place = {get href() { return 'about:blank'; }, set href(x) { went(x); }, assign: went, replace: went, toString: () => 'about:blank'};
    const w = {closed: false, opener: self, close() { w.closed = true; }, focus() {}, blur() {}, postMessage() {}, addEventListener() {}, removeEventListener() {}, document: document.implementation.createHTMLDocument('')};
    Object.defineProperty(w, 'location', {get: () => place, set: went});
    return w;
  };
  const C = self.Clipboard && Clipboard.prototype, nothing = () => Promise.resolve(), refuse = () => Promise.reject(new DOMException('Not now', 'NotAllowedError'));
  if (C) { hide(C, 'writeText', nothing); hide(C, 'write', nothing); hide(C, 'read', refuse); hide(C, 'readText', refuse); }
  const run = Document.prototype.execCommand;
  hide(Document.prototype, 'execCommand', function (name, ...more) { return /^(copy|cut|paste)$/i.test(name) ? true : run.call(this, name, ...more); });
  if (navigator.share) hide(Navigator.prototype, 'share', refuse);
  if (self.Notification) hide(Notification, 'requestPermission', () => Promise.resolve('denied'));
  if (self.MediaDevices) { hide(MediaDevices.prototype, 'getUserMedia', refuse); hide(MediaDevices.prototype, 'getDisplayMedia', refuse); }
  if (self.Geolocation) { const none = (ok, bad) => { if (bad) setTimeout(() => bad({code: 1, message: 'Not now'}), 0); return 0; }; hide(Geolocation.prototype, 'getCurrentPosition', none); hide(Geolocation.prototype, 'watchPosition', none); }
  if (self.CredentialsContainer) { hide(CredentialsContainer.prototype, 'get', () => Promise.resolve(null)); hide(CredentialsContainer.prototype, 'create', refuse); }
  for (const k of ['showOpenFilePicker', 'showSaveFilePicker', 'showDirectoryPicker']) if (self[k]) self[k] = refuse;
  // Which elements listen for the mouse themselves: reveal.js tries those too.
  const all = new WeakMap(), add = EventTarget.prototype.addEventListener, wanted = /^(click|mousedown|mouseup|pointerdown|pointerup|touchstart|touchend|mouseenter|mouseover|pointerenter|pointerover)$/;
  hide(self, '__cbHeard', all);
  EventTarget.prototype.addEventListener = function (type) {
    try { if (wanted.test(type) && this instanceof Element) { if (!all.has(this)) all.set(this, new Set()); all.get(this).add(type); } } catch (e) { /* not ours */ }
    return add.apply(this, arguments);
  };
}

// Before a page is left: it can't send anything any more. A request that is still being judged when its page goes away is let
// go by the browser itself, so there must be none.
export const QUIET_PAGE = `(() => { const never = () => new Promise(() => 0); self.fetch = never; try { XMLHttpRequest.prototype.send = function () {}; WebSocket.prototype.send = function () {}; } catch (e) {}
  if (self.document) { Navigator.prototype.sendBeacon = () => true; HTMLFormElement.prototype.submit = HTMLFormElement.prototype.requestSubmit = function () {}; addEventListener('submit', e => e.preventDefault(), true); }
  for (let i = setTimeout(() => 0) + 1; i-- > 0 && i > 0;) { clearTimeout(i); if (i > 100000) break; } })()`;

// What a control says and does, for mayPress(). Runs in the page.
export function describe(e) {
  const t = s => (s || '').trim().replace(/\s+/g, ' ');
  const tag = e.tagName.toLowerCase(), role = (e.getAttribute('role') || '').toLowerCase(), type = (e.getAttribute('type') || '').toLowerCase(), root = e.getRootNode();
  const by = t((e.getAttribute('aria-labelledby') || '').split(/\s+/).map(i => { const n = i && (root.getElementById ? root.getElementById(i) : null); return n ? n.textContent : ''; }).join(' '));
  const lab = e.labels && e.labels.length ? t([...e.labels].map(l => l.innerText).join(' ')) : '', kind = tag === 'input' ? type || 'text' : tag === 'label' && e.control ? e.control.type : role || (tag === 'a' ? 'link' : tag);
  const form = e.form || e.closest('form'), fields = {password: 0, file: 0, text: 0, search: 0};
  if (form) for (const f of form.elements) {
    if (f.disabled) continue;
    const ft = (f.type || '').toLowerCase();
    if (ft === 'password' || ft === 'file') fields[ft]++;
    else if (ft === 'textarea' || ['text', 'email', 'tel', 'url', 'number', 'search', 'date'].includes(ft)) fields[ft === 'search' || form.getAttribute('role') === 'search' || /^(q|s|query|search|keywords?|term|find)$|search/i.test(f.name + ' ' + f.id) ? 'search' : 'text']++;
  }
  if (form && form.querySelector('[contenteditable=""],[contenteditable=true]')) fields.text++;
  const hint = [e.id, typeof e.className === 'string' ? e.className : '', e.getAttribute('data-testid'), e.getAttribute('data-action'), e.getAttribute('name')];
  for (const i of [...e.querySelectorAll('i,svg,use,img,span[class]')].slice(0, 8))
    hint.push(i.getAttribute('class'), i.getAttribute('data-icon'), i.getAttribute('alt'), (i.getAttribute('href') || i.getAttribute('xlink:href') || '').split('#').pop(), i.querySelector('title') ? i.querySelector('title').textContent : '');
  const submits = !!form && (tag === 'button' && (!type || type === 'submit') || tag === 'input' && (type === 'submit' || type === 'image')), link = tag === 'a' || tag === 'area' ? e : e.closest('a[href]');
  const words = t(e.innerText || (tag === 'input' ? '' : e.textContent));
  return {name: words || lab || by, aria: t(e.getAttribute('aria-label')) || by, title: t(e.title || (e.querySelector('svg title') || {}).textContent), label: lab,
    value: tag === 'input' && ['submit', 'button', 'reset', 'image'].includes(type) || tag === 'button' ? t(e.value) || t(e.getAttribute('alt')) : '',
    href: link && link.getAttribute('href') ? link.getAttribute('href') : '', base: document.baseURI,
    action: submits ? e.getAttribute('formaction') || form.getAttribute('action') || '' : '', method: submits ? (e.getAttribute('formmethod') || form.getAttribute('method') || 'get').toLowerCase() : '',
    kind, submits, fields, states: ['aria-expanded', 'aria-pressed', 'aria-checked', 'aria-haspopup', 'aria-controls'].filter(a => e.hasAttribute(a)), hint: t(hint.filter(Boolean).join(' ')).slice(0, 400),
    script: t(e.getAttribute('onclick')).slice(0, 300), page: location.href};
}
