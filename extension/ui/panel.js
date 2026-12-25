// The side panel. It shows what the background knows and passes on what is pressed; it can be closed and opened at any time.
// It also works as an ordinary page (panel.html?tab=NUMBER): then it is about that tab, or about the website used last.
import {drawMissing} from './missing.js';
import {ask, core, folder, sentence, site, trouble} from './parts.js';
import {count, fillWords, host, make, many, short, size, t, when} from './words.js';

const $ = id => document.getElementById(id);
const show = (id, on) => { $(id).hidden = !on; };
const put = (id, text) => { if ($(id).textContent !== text) $(id).textContent = text; };
const VIEWS = ['hello', 'home', 'working', 'big', 'halted', 'done', 'open', 'copies', 'missing', 'settings'];
const PAGES = [100, 500, 1000, 5000, null], SIZES = [100e6, 500e6, 1e9, 5e9, null], REACH = [null, 1, 2, 3];

let set = {welcomed: false, pages: 500, bytes: 500e6, steps: null, subdomains: false, own: false};     // what the person chose
let kinds = {};                                    // {copy: 'page', 'site' or 'look'}: how it was saved, so that it can be saved the same way again
let place = 'save', view = '', seen = {core: {what: ''}, site: {phase: ''}, folder: {}}, here = null;
let wrong = null, halt = null, busy = false, moved = false;
let kept = null;                                   // {done, copy, left}: a paused copy that the person called finished
let copies = null, room = null, pictures = {}, asking = null, missingOf = null, told = false;

// ---------------------------------------------------------------- the tab this is about
const ours = new URLSearchParams(location.search).get('tab');
async function findTab() {
  if (ours) { const t = await chrome.tabs.get(Number(ours)).catch(() => null); if (t) return t; }
  const front = (await chrome.tabs.query({active: true, currentWindow: true}))[0];
  if (front && !(front.url || '').startsWith(location.origin)) return front;
  return (await chrome.tabs.query({url: ['http://*/*', 'https://*/*']})).sort((a, b) => b.lastAccessed - a.lastAccessed)[0] || front;
}

// '' when it can be saved, or why not
function untouchable(address) {
  if (!address || /^(about:blank|chrome:\/\/(newtab|new-tab-page)|edge:\/\/newtab)/.test(address) || address.startsWith(location.origin)) return 'no_page';
  if (/^file:/.test(address)) return 'file_page';
  if (!/^https?:/.test(address)) return 'own_page';
  return /^https:\/\/(chromewebstore\.google\.com|chrome\.google\.com\/webstore|microsoftedge\.microsoft\.com\/addons)/.test(address) ? 'store_page' : '';
}

// ---------------------------------------------------------------- drawing
function which() {
  const {core: c, site: s} = seen;
  if (!set.welcomed) return 'hello';
  if (place !== 'save') return place;
  if (s.phase === 'asking') return 'big';
  if (c.what === 'open') return 'open';
  if (c.what || ['measuring', 'saving', 'finishing'].includes(s.phase)) return 'working';
  if (halt) return 'halted';
  if (kept || c.last && c.last.done === 'saved' && !c.problem) return 'done';
  return 'home';
}

function draw() {
  const now = which(), changed = now !== view;
  for (const v of VIEWS) show(v, v === now);
  show('top', now !== 'hello');
  for (const [id, p] of [['to-save', 'save'], ['to-copies', 'copies'], ['to-settings', 'settings']]) {
    if (place === p || p === 'copies' && place === 'missing') $(id).setAttribute('aria-current', 'page'); else $(id).removeAttribute('aria-current');
  }
  show('trouble', !!wrong);
  put('trouble-text', wrong ? wrong.text : '');
  view = now;
  drawing[now]?.();
  if (!changed) return;
  // The keyboard goes where the eyes go: to the new screen, when what was pressed is gone.
  const title = [...$(now).querySelectorAll('h1')].find(h => h.getClientRects().length);
  if (moved || told && nowhere()) { if (title) title.focus(); put('aloud', ''); } else if (title && told) put('aloud', title.textContent);
  moved = false; told = true;
  scrollTo(0, 0);
}

const nowhere = () => document.activeElement === document.body || !document.activeElement?.getClientRects().length;

const drawing = {
  home() {
    const why = untouchable(here && here.url), name = here && host(here.url || '');
    show('here', !why); show('no-touch', !!why);
    if (why) { put('no-touch-title', t(why + '_title')); put('no-touch-text', t(why)); }
    else { put('here-title', here.title || name); put('here-host', name); put('here-letter', letter(name)); }
    put('save-site-hint', why ? t('save_site_hint_none') : t('save_site_hint', name));
    $('save-page').disabled = $('look').disabled = !!why || busy;
    $('save-site').disabled = !!why || busy || !site.there;
    show('site-reason', !site.there); show('limits', site.there);
    const plain = why ? 'example.org' : name.replace(/^www\.|:\d+$/g, '');
    put('subdomains-hint', t('subdomains_hint', 'shop.' + plain));
    const waiting = (copies || []).filter(c => c.state === 'paused').slice(0, 3), box = $('unfinished'), key = JSON.stringify([waiting.map(c => [c.id, c.name]), busy]);
    if (box.dataset.now === key) return;
    box.dataset.now = key;
    box.replaceChildren(...waiting.map(c => make('div', {class: 'notice'}, make('p', {}, t('paused_strip', c.name)), make('button', {class: 'second', disabled: busy, on: {click: press(() => carryOn(c))}}, t('carry_on')))));
  },

  working() {
    const {core: c, site: s} = seen, whole = !!s.phase, by = whole ? 'site' : c.by === 'page' ? 'page' : 'look', ending = c.what === 'finishing' || s.phase === 'finishing', n = (c.copy && c.copy.counts) || {pages: 0, bytes: 0};
    put('working-title', t(ending ? 'working_finish' : 'working_' + by));
    put('working-host', host((c.copy && c.copy.start) || s.start || ''));
    const done = whole ? s.done || 0 : n.pages, todo = s.todo || 0, saved = c.saved || 0;
    put('n-done', whole || by === 'look' ? count(done) : many('files', saved));
    show('n-todo-box', whole); put('n-todo', count(todo));
    put('n-size', size(n.bytes || s.bytes || 0));
    let line = c.note ? sentence(c.note) : '';
    if (whole && !ending) line = s.phase === 'measuring' ? t('now_measuring') : s.now ? t('now_page', short(s.now, 70)) : line || t('now_starting');
    if (by === 'look' && !ending && !line) line = t('now_look');
    put('now', line || t(ending ? 'now_last_files' : 'now_starting'));
    const share = whole && s.phase !== 'measuring' ? done / Math.max(1, done + todo) : 1 - Math.exp(-(saved || done) / 40);
    document.querySelector('.sheets').style.height = Math.round((ending && whole ? 1 : share) * 9) * 8 + 'px';
    const tray = $('tray');
    if (whole && !ending) { tray.setAttribute('aria-valuenow', Math.round(share * 100)); tray.setAttribute('aria-valuetext', t('tray', count(done), count(done + todo))); }
    else { tray.removeAttribute('aria-valuenow'); tray.removeAttribute('aria-valuetext'); }
    tray.setAttribute('aria-label', $('working-title').textContent);
    show('more-found', whole && !ending);
    show('pause', !ending && by !== 'page');
    show('stop', !ending);
    put('stop', t(by === 'look' ? 'finish' : whole ? 'stop_keep' : 'stop'));
    $('pause').disabled = $('stop').disabled = busy;
    put('keep-open', t(ending ? 'finishing_hint' : 'keep_open'));
    show('bar-hint', !ending);
  },

  big() {
    const s = seen.site, most = s.limits && s.limits.pages;
    const over = most && s.pages > most;
    put('big-text', over ? t(s.more ? 'big_more' : 'big', count(s.pages), count(most)) : t('n_todo') + ': ' + many('pages', s.pages));
    show('big-size', s.size); put('big-size', s.size ? t('big_size', size(s.size)) + (room ? ' ' + t('big_room', size(room.free)) : '') : '');
    show('big-first', !!over); put('big-first', over ? t('big_first', many('pages', most)) : '');
  },

  halted() {
    const h = halt, c = h.copy && (copies || []).find(x => x.id === h.copy);
    put('halted-title', t(h.kind === 'full' && !h.copy ? 'room_title' : h.kind ? {signed_out: 'out'}[h.kind] ? 'out_title' : h.kind + '_title' : 'paused_title'));
    put('halted-text', t({signed_out: 'out', '': 'paused'}[h.kind] || h.kind));
    put('halted-name', c ? [c.name, many('pages', c.counts.pages), size(c.counts.bytes)].join(', ') : '');
    show('halted-out', h.kind === 'signed_out'); show('halted-room', h.kind === 'full');
    show('halted-on', !!h.copy); show('halted-keep', !!h.copy && (!c || c.counts.pages > 0));
    $('halted-on').disabled = $('halted-keep').disabled = busy;
  },

  done() {
    const last = lastOne(), c = (copies || []).find(x => x.id === last.copy), s = seen.site;
    if (!c) return;
    const parts = missingOf && missingOf.id === c.id ? missingOf : null, lost = parts ? parts.list.filter(x => !x.held).length : 0, part = s.phase === 'done' && s.why;
    put('done-title', t(lost ? 'done_part_title' : 'done_title'));
    put('done-name', c.name); put('done-amount', amount(c));
    face($('done-picture'), c);
    show('done-limit', !!part);
    if (part) put('done-limit', part === 'pages' ? t('done_limit_pages', many('pages', s.limits.pages)) : part === 'bytes' ? t('done_limit_size', size(s.limits.bytes)) : t('done_stopped'));
    show('done-more', !!part); $('done-more').disabled = busy;
    const holds = (last.left || []).map(x => short(x.address, 50));
    show('done-holds', holds.length); put('done-holds', holds.length ? t('still_holds', holds.slice(0, 3).join(', ')) : '');
    $('done-open').disabled = busy;
    $('done-folder').disabled = busy || !folder.there || folderBusy();
    put('done-folder-hint', t(folder.there ? 'folder_hint' : 'not_ready_folder'));
    folderState($('done-folder-state'), c.id);
    if (parts) drawMissing($('done-missing'), parts.list); else learnMissing(c.id);
  },

  open() {
    const c = seen.core, lost = (c.lists && c.lists.missing) || [];
    put('open-name', c.copy ? c.copy.name : '');
    show('open-lost', lost.length);
    if (lost.length) drawMissing($('open-missing'), [], lost);
    $('open-close').disabled = busy;
  },

  copies() {
    put('copies-used', room ? t('copies_used', size(room.used), size(room.free)) : '');
    show('copies-none', copies && !copies.length);
    drawCopies();
  },

  missing() {
    const c = (copies || []).find(x => x.id === missingOf?.id);
    put('missing-name', c ? c.name : '');
    drawMissing($('missing-list'), missingOf?.list || [], missingOf?.opened?.missing || []);
  },

  settings() { $('own-window').checked = set.own; },
};

const lastOne = () => kept || seen.core.last || {};
const letter = name => (name.replace(/^www\./, '')[0] || '?').toUpperCase();
const amount = c => [kinds[c.id] === 'page' ? t('kind_page') : many('pages', c.counts.pages), size(c.counts.bytes)].join(', ');

function face(box, c) {
  const key = c.id + (pictures[c.id] || '').length;
  if (box.dataset.now === key) return;
  box.dataset.now = key;
  box.replaceChildren(pictures[c.id] ? make('img', {class: 'picture', src: pictures[c.id], alt: ''}) : make('span', {class: 'letter picture', 'aria-hidden': 'true'}, letter(host(c.start))));
}

const folderBusy = () => !!seen.folder.busy;
function folderState(box, id) {
  const f = seen.folder, mine = f.copy === id && (f.busy || f.file || f.problem);
  show(box.id, mine);
  if (!mine) return;
  const key = JSON.stringify([f.busy, Math.round((f.done || 0) * 100), f.file, f.problem]);
  if (box.dataset.now === key) return;
  box.dataset.now = key;
  box.className = 'notice' + (f.problem ? ' bad' : '');
  box.replaceChildren(...folderWords(f));
}
const folderWords = f => f.busy ? [make('p', {}, f.done ? t('folder_working_n', new Intl.NumberFormat(chrome.i18n.getUILanguage(), {style: 'percent'}).format(f.done)) : t('folder_working'))]
  : f.problem ? [make('p', {}, trouble(f.problem).text)]
  : [make('p', {}, t('folder_done', f.file) + (f.open ? ' ' + t('folder_done_hint', f.open) : '')), f.download && make('button', {class: 'plain', on: {click: () => chrome.downloads?.show(f.download)}}, t('show_file'))].filter(Boolean);

function drawCopies() {
  const list = $('copies-list'), f = seen.folder, working = !!seen.core.what || !!seen.site.phase && !['paused', 'done'].includes(seen.site.phase);
  const key = JSON.stringify([copies, asking, busy, working, folder.there, f, Object.entries(pictures).map(([k, v]) => k + v.length), kinds]);
  if (!copies || list.dataset.now === key) return;
  list.dataset.now = key;
  const focus = document.activeElement?.dataset?.key, typed = document.activeElement?.value;
  list.replaceChildren(...copies.map(c => {
    const paused = c.state === 'paused', mine = asking && asking.id === c.id ? asking.what : '';
    const button = (what, label, work, how = {}) => make('button', {class: 'plain', 'data-key': c.id + what, 'aria-label': `${t(label)}: ${c.name}`, disabled: busy || working, ...how, on: {click: work}}, t(label));
    const picture = make('span'); face(picture, c); delete picture.dataset.now;
    return make('li', {'data-copy': c.id},
      make('div', {class: 'saved'}, picture, make('div', {}, make('b', {}, c.name), make('p', {class: 'quiet'}, amount(c)), make('p', {class: 'quiet'}, when(c.updated)))),
      paused && make('p', {}, make('span', {class: 'mark'}, t('copy_paused'))),
      make('div', {class: 'acts'},
        paused && button('on', 'carry_on', press(() => carryOn(c)), {class: 'second'}),
        button('open', 'copy_open', press(() => open(c.id)), {class: 'second'}),
        !paused && button('folder', 'copy_folder', press(() => download(c.id)), {class: 'second', disabled: busy || working || folderBusy() || !folder.there, title: folder.there ? null : t('not_ready_folder')}),
        !paused && button('update', 'copy_update', press(() => again(c)), {title: t('updating_hint')}),
        button('rename', 'copy_rename', () => { asking = mine === 'rename' ? null : {id: c.id, what: 'rename'}; draw(); document.querySelector('[data-key="newname"]')?.select(); }, {disabled: busy, 'aria-expanded': String(mine === 'rename')}),
        button('delete', 'copy_delete', () => { asking = mine === 'delete' ? null : {id: c.id, what: 'delete'}; draw(); document.querySelector('[data-key="no"]')?.focus(); }, {'aria-expanded': String(mine === 'delete')}),
        c.counts.losses + c.counts.refused > 0 && button('missing', 'copy_missing', press(async () => { await learnMissing(c.id); place = 'missing'; }), {disabled: busy})),
      mine === 'delete' && make('div', {class: 'ask'}, make('p', {}, t('delete_sure')), make('div', {class: 'buttons'},
        make('button', {class: 'danger', 'data-key': 'yes', disabled: busy, on: {click: press(() => remove(c.id))}}, t('delete_yes')),
        make('button', {class: 'second', 'data-key': 'no', on: {click: () => { asking = null; draw(); document.querySelector(`[data-key="${c.id}delete"]`)?.focus(); }}}, t('delete_no')))),
      mine === 'rename' && make('form', {class: 'ask', on: {submit: e => { e.preventDefault(); press(() => rename(c.id, e.target.elements.name.value.trim()))(); }}},
        make('label', {}, t('copy_new_name'), make('input', {type: 'text', name: 'name', 'data-key': 'newname', value: c.name, maxlength: 200, autocomplete: 'off'})),
        make('p', {}), make('button', {class: 'second', 'data-key': 'savename', disabled: busy}, t('save_name'))),
      f.copy === c.id && (f.busy || f.file || f.problem) && make('div', {class: 'notice' + (f.problem ? ' bad' : '')}, folderWords(f)));
  }));
  if (focus) { const e = list.querySelector(`[data-key="${CSS.escape(focus)}"]`); if (e) { if (typed !== undefined && e.tagName === 'INPUT') e.value = typed; e.focus(); } }
}

// ---------------------------------------------------------------- what is going on
let reading = null, again_ = false;
function refresh() {
  if (reading) { again_ = true; return reading; }
  return reading = (async () => {
    do {
      again_ = false;
      const was = seen, [c, s, f, tab] = await Promise.all([core.state(), site.state(), folder.state(), findTab()]);
      if (!c) continue;
      seen = {core: c, site: s, folder: f}; here = tab;
      const ended = (was.core.what && !c.what) || was.site.phase !== s.phase || was.folder.busy && !f.busy || JSON.stringify(was.core.last) !== JSON.stringify(c.last);
      if (!copies || ended) await readCopies();
      notice(c, s);
    } while (again_);
  })().catch(e => console.warn('CEREBRO:', e)).finally(() => { reading = null; draw(); });
}

async function readCopies() {
  const got = await core.copies().catch(e => { wrong = trouble(e.message); return null; });
  if (!got) return;
  copies = got.copies; room = got.room;
  pictures = await core.pictures(copies.map(c => c.id)).catch(() => ({})) || {};
  const gone = Object.keys(kinds).filter(id => !copies.some(c => c.id === id));
  if (gone.length) { for (const id of gone) delete kinds[id]; await chrome.storage.local.set({kinds}); }
  if (missingOf && place !== 'missing') missingOf = null;
}

// A saving that stopped by itself, or was paused: which screen that is. Anything else that went wrong is said above the screen.
let handled = '';
function notice(c, s) {
  if (c.what || ['measuring', 'asking', 'saving', 'finishing'].includes(s.phase)) { halt = null; handled = ''; return; }
  const key = JSON.stringify([c.problem, c.last && [c.last.done, c.last.copy], s.phase, s.why, s.copy]);
  if (key === handled) return;
  handled = key;
  if (halt && !halt.mine) halt = null;             // carried on or put away in another window
  const what = trouble(c.problem), waiting = (copies || []).find(x => x.state === 'paused');
  if (s.phase === 'paused') halt = {kind: s.why || '', copy: s.copy};
  else if (what && ['full', 'closed', 'told', 'cut'].includes(what.kind)) halt = {kind: what.kind, copy: (c.last && c.last.copy) || waiting?.id || ''};
  else if (c.last && c.last.done === 'paused') halt = {kind: '', copy: c.last.copy};
  else if (what) { wrong = what; if (what.kind === 'not_opened') dropEmpty(); }
}

// A page that never opened leaves a copy with nothing in it. Nobody wants that one.
async function dropEmpty() {
  const {last} = await core.state();
  await core.forget();
  await readCopies();
  const empty = last && copies.find(x => x.id === last.copy && !x.counts.pages);
  if (empty) { await core.remove(empty.id).catch(() => 0); await readCopies(); }
  draw();
}

const learnMissing = id => learning ??= core.notSaved(id).then(got => { missingOf = {id, list: got.list, opened: got.opened}; }, e => { wrong = trouble(e.message); }).finally(() => { learning = null; draw(); });
let learning = null;

// ---------------------------------------------------------------- what can be pressed
function press(work) {
  return async e => {
    if (busy) return;
    const button = e?.currentTarget;
    busy = true; wrong = null; moved = true;
    draw();
    try { await work(); } catch (e) { wrong = e.trouble || trouble(e.message); if (wrong.kind === 'full') { halt = {kind: 'full', copy: halt?.copy || '', mine: true}; wrong = null; handled = ''; place = 'save'; } else if (wrong.kind === 'not_opened') await dropEmpty(); }
    busy = false;
    await refresh();
    moved = false;
    if (button?.isConnected && nowhere() && button.getClientRects().length && !button.disabled) button.focus();
  };
}

const remember = async (id, kind) => { kinds[id] = kind; await chrome.storage.local.set({kinds}); };
const fresh = async () => { if (seen.core.last || seen.core.problem) await core.forget(); if (seen.site.phase) await site.forget(); halt = null; kept = null; handled = ''; };
const limits = () => ({pages: set.pages, bytes: set.bytes, steps: set.steps, subdomains: set.subdomains});

// start('page', tab, copy): copy only when it is there already
async function start(kind, tab, copy) {
  await fresh();
  const got = kind === 'site' ? await site.start(tab, limits(), copy) : kind === 'page' ? await core.savePage(tab, copy, copy ? '' : (here && here.id === tab && here.title || '')) : await core.look(tab, copy);
  if (!got) throw new Error(t(kind === 'site' ? 'not_ready_site' : 'could_not'));
  const id = got.copy || copy || (await core.state()).copy?.id;
  if (id) await remember(id, kind);
  place = 'save';
}

// A copy that is there already gets a tab of its own, which goes to the site's first page.
async function again(c, how) {
  const kind = how || kinds[c.id] || (c.counts.pages > 1 ? 'look' : 'page');
  const mine = here && kind === 'look' && host(here.url || '') === host(c.start) ? here : await chrome.tabs.create({url: 'about:blank', active: true});
  try { await start(kind, mine.id, c.id); } catch (e) { if (mine !== here) await chrome.tabs.remove(mine.id).catch(() => 0); throw e; }
}
const carryOn = c => again(c);

async function open(id) { await fresh(); await core.open(id, set.own); place = 'save'; }
const download = id => folder.start(id);
async function remove(id) {
  const {freed} = await core.remove(id);
  asking = null;
  if (lastOne().copy === id) await fresh();
  await readCopies();
  put('aloud', t('deleted', size(freed)));
}
async function rename(id, name) { if (name) await core.rename(id, name); asking = null; await readCopies(); }
const haltedCopy = () => (copies || []).find(c => c.id === halt?.copy);

const pressed = {
  'hello-go': async () => { set.welcomed = true; await keep(); },
  'trouble-ok': async () => { await fresh(); wrong = null; },
  'save-page': () => start('page', here.id), 'save-site': () => start('site', here.id), look: () => start('look', here.id),
  pause: () => seen.site.phase ? site.pause() : core.pause(),
  stop: () => seen.site.phase ? site.stop() : core.finish(),
  'big-first': () => site.answer('first'), 'big-all': () => site.answer('all'), 'big-cancel': () => site.answer('cancel'),
  'halted-on': () => carryOn(haltedCopy()),
  'halted-keep': async () => { const c = haltedCopy(); if (seen.site.phase === 'paused') await site.stop(); else { const {left} = await ask('ui.keep', {copy: c.id}); await fresh(); kept = {done: 'saved', copy: c.id, left}; await readCopies(); } },
  'halted-later': fresh, 'halted-room': async () => { await fresh(); place = 'copies'; },
  'halted-out': async () => { const c = haltedCopy(), all = await chrome.tabs.query({}), one = all.find(x => host(x.url || '') === host(c.start)); if (one) await chrome.tabs.update(one.id, {active: true}); else await chrome.tabs.create({url: c.start}); },
  'done-open': () => open(lastOne().copy), 'done-folder': () => download(lastOne().copy), 'done-new': fresh,
  'done-more': async () => { const c = copies.find(x => x.id === lastOne().copy); await again(c, 'site'); },
  'open-close': async () => { await core.close(); await core.forget(); put('aloud', t('copy_closed')); },
  'open-show': async () => { const id = seen.core.tabs[0]; if (id) { const x = await chrome.tabs.update(id, {active: true}); await chrome.windows.update(x.windowId, {focused: true}); } },
  'missing-back': async () => { place = 'copies'; missingOf = null; },
  'program-go': () => chrome.tabs.create({url: chrome.runtime.getURL('popup.html')}),
  'hello-again': async () => { set.welcomed = false; place = 'save'; },
};
for (const [id, work] of Object.entries(pressed)) $(id).addEventListener('click', press(work));

for (const [id, p] of [['to-save', 'save'], ['to-copies', 'copies'], ['to-settings', 'settings']]) $(id).addEventListener('click', async () => {
  place = p; asking = null; wrong = null;
  draw();
  if (p === 'copies') { await readCopies(); draw(); }
  if (p === 'settings') { const s = await ask('state'); put('program-now', t(s && s.connected ? 'program_on' : 'program_off')); show('program-go', !(s && s.connected)); }
});

const keep = () => chrome.storage.local.set({set});
function choices() {
  const fill = (id, list, words, name) => { $(id).replaceChildren(...list.map(v => make('option', {value: String(v)}, words(v)))); $(id).value = String(set[name]); $(id).addEventListener('change', e => { set[name] = e.target.value === 'null' ? null : Number(e.target.value); keep(); }); };
  fill('limit-pages', PAGES, v => v === null ? t('no_limit') : count(v), 'pages');
  fill('limit-size', SIZES, v => v === null ? t('no_limit') : size(v), 'bytes');
  fill('reach', REACH, v => t('reach_' + (v || 'all')), 'steps');
  for (const [id, name] of [['subdomains', 'subdomains'], ['own-window', 'own']]) { $(id).checked = set[name]; $(id).addEventListener('change', e => { set[name] = e.target.checked; keep(); }); }
}

// ---------------------------------------------------------------- begin
let soon = 0;
const later = () => { soon ||= setTimeout(() => { soon = 0; refresh(); }, 250); };
const old = await chrome.storage.local.get(['set', 'kinds']);
Object.assign(set, old.set); kinds = old.kinds || {};
fillWords(); choices();
chrome.runtime.onMessage.addListener(m => { if (['core.changed', 'site.changed', 'export.changed'].includes(m && m.what)) later(); });
for (const e of [chrome.tabs.onActivated, chrome.tabs.onUpdated, chrome.tabs.onRemoved, chrome.windows.onFocusChanged]) e.addListener(later);
await refresh();
setInterval(refresh, 2000);
