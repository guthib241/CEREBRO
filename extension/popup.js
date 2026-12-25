// The window for the CEREBRO program on this computer. It only shows what extension/local knows and passes on what is pressed.
import {fillWords, many, short, size, t} from './ui/words.js';
import {drawMissing} from './ui/missing.js';

const $ = id => document.getElementById(id);
const say = m => chrome.runtime.sendMessage(m);
const show = (id, on) => { $(id).hidden = !on; };
let askedPrivate = false, busy = false, here = null, wrong = '';

// The tab this is about: the one in front, or, when this page itself was opened as a tab, the web page used last.
async function thisTab() {
  const front = (await chrome.tabs.query({active: true, currentWindow: true}))[0];
  if (front && !(front.url || '').startsWith(location.origin)) return front;
  return (await chrome.tabs.query({url: ['http://*/*', 'https://*/*']})).filter(t => !/^http:\/\/127\.0\.0\.1[:/]/.test(t.url)).sort((a, b) => b.lastAccessed - a.lastAccessed)[0] || front;
}

async function draw() {
  const s = await say({what: 'state'}).catch(() => null);
  if (!s) return;
  const c = s.copy, n = c && c.counts;
  $('link').textContent = t(s.connected ? 'program_on' : 'program_off');
  $('link').classList.toggle('on', s.connected);
  show('connect', !s.connected);
  if (!s.connected) $('why').textContent = t(s.known ? 'p_again' : 'program_text');
  show('ready', s.connected && !s.what);
  show('saving', s.what === 'saving');
  show('finishing', s.what === 'finishing');
  show('opened', s.what === 'open');
  show('list', s.connected);
  if (c) {
    $('name').textContent = c.name;
    $('amount').textContent = n.pages ? `${many('pages', n.pages)}, ${size(n.bytes)}` : t('p_empty');
    $('list').href = c.list;
    $('n-pages').textContent = many('pages', n.pages); $('n-files').textContent = many('files', n.exchanges); $('n-size').textContent = size(n.bytes);
    $('where').textContent = c.last ? short(c.last) : '';
    $('startpage').textContent = n.pages ? short(c.start) : '';
    $('open').disabled = busy || !n.pages;
  }
  if (!s.what) {
    here = await thisTab();
    const good = here && /^https?:/.test(here.url || '') && !/^http:\/\/127\.0\.0\.1[:/]/.test(here.url);
    $('site').textContent = good ? new URL(here.url).host : t('no_page_title');
    $('save').disabled = busy || !good;
  }
  $('step').textContent = s.note || t('working_finish');
  if (s.privateAllowed) askedPrivate = false;
  show('private', askedPrivate && !s.what && s.connected);
  const bad = wrong || s.problem;
  show('problem', !!bad); $('problem').textContent = bad;
  const l = s.last;
  show('last', !!l && !s.what && !bad);
  if (l) $('last').textContent = l.done === 'saved' ? [t('p_written'), l.still.length ? t('still_holds', l.still.join(', ')) : ''].join(' ') : t('copy_closed');
  const open = s.what === 'open' && c && c.open, list = open || !s.connected || !c ? [] : [...c.losses, ...c.refused.map(x => ({...x, held: true}))], asked = open ? c.open.missing : [];
  show('missing', list.length + asked.length);
  if (list.length + asked.length) drawMissing($('missing-list'), list, asked, !!open);
}

function press(id, does) {
  $(id).addEventListener('click', async () => {
    busy = true; wrong = ''; $(id).disabled = true;
    await say({what: 'forget'});
    try {
      const r = await does() || {};
      if (r.need === 'private') askedPrivate = true;
      wrong = r.problem || '';
    } catch (e) { wrong = e.message; }
    busy = false; $(id).disabled = false;
    draw();
  });
}

press('save', () => say({what: 'save', tab: here.id}));
press('finish', () => say({what: 'finish'}));
press('open', () => say({what: 'open'}));
press('here', () => say({what: 'open', here: true}));
press('close', () => say({what: 'close'}));
press('settings', () => chrome.tabs.create({url: 'chrome://extensions/?id=' + chrome.runtime.id}).then(() => ({})));
$('list').addEventListener('click', e => { e.preventDefault(); chrome.tabs.create({url: $('list').href}); });
$('paste').addEventListener('submit', async e => {
  e.preventDefault();
  let r;
  try {
    const u = new URL($('address').value.trim());
    r = await say({what: 'connect', address: u.origin, token: u.hash.slice(1)});
  } catch (x) { r = {problem: t('p_not_address')}; }
  wrong = r.problem || '';
  draw();
});

fillWords();
draw();
setInterval(draw, 1000);
