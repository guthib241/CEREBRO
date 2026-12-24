// The small window behind the CEREBRO button. It only shows what background.js knows and passes on what is pressed.
const $ = id => document.getElementById(id);
const say = m => chrome.runtime.sendMessage(m);
const show = (id, on) => { $(id).hidden = !on; };
const many = (n, one, more = one + 's') => `${n} ${n === 1 ? one : more}`;
let askedPrivate = false, busy = false, here = null, wrong = '';

// The tab this is about: the one in front, or, when this page itself was opened as a tab, the web page used last.
async function thisTab() {
  const front = (await chrome.tabs.query({active: true, currentWindow: true}))[0];
  if (front && !(front.url || '').startsWith(location.origin)) return front;
  return (await chrome.tabs.query({url: ['http://*/*', 'https://*/*']})).filter(t => !/^http:\/\/127\.0\.0\.1[:/]/.test(t.url)).sort((a, b) => b.lastAccessed - a.lastAccessed)[0] || front;
}

function rows(id, title, list, line) {
  show(id, list.length);
  $(id).querySelector('summary').textContent = title;
  const ul = $(id).querySelector('ul'), was = ul.dataset.was, now = JSON.stringify(list);
  if (was === now) return;
  ul.dataset.was = now;
  ul.replaceChildren(...list.slice().reverse().map(x => {
    const li = document.createElement('li'), why = document.createElement('span');
    const [a, b] = line(x);
    li.textContent = a; why.textContent = b; li.append(why);
    return li;
  }));
}

const short = address => { try { const u = new URL(address); return u.host + (u.pathname === '/' ? '' : u.pathname) + u.search; } catch (e) { return address; } };

async function draw() {
  const s = await say({what: 'state'}).catch(() => null);
  if (!s) return;
  const c = s.copy, n = c && c.counts;
  $('link').textContent = s.connected ? 'Connected' : 'Not connected';
  $('link').classList.toggle('on', s.connected);
  show('connect', !s.connected);
  if (!s.connected) $('why').textContent = s.known ? (s.why || 'CEREBRO is not running on this computer.') + ' Start it again:' : 'CEREBRO is not connected yet.';
  show('ready', s.connected && !s.what);
  show('saving', s.what === 'saving');
  show('finishing', s.what === 'finishing');
  show('opened', s.what === 'open');
  show('list', s.connected);
  if (c) {
    $('name').textContent = c.name;
    $('amount').textContent = n.pages ? `${many(n.pages, 'page')}, ${(n.bytes / 1e6).toFixed(1)} MB` : 'Nothing saved in it yet.';
    $('list').href = c.list;
    $('n-pages').textContent = n.pages; $('n-files').textContent = n.exchanges; $('n-size').textContent = (n.bytes / 1e6).toFixed(1) + ' MB';
    $('where').textContent = c.last ? short(c.last) : '';
    $('startpage').textContent = n.pages ? short(c.start) : '';
    $('open').disabled = busy || !n.pages;
  }
  if (!s.what) {
    here = await thisTab();
    const good = here && /^https?:/.test(here.url || '') && !/^http:\/\/127\.0\.0\.1[:/]/.test(here.url);
    $('site').textContent = good ? new URL(here.url).host : 'Open the site in this tab first';
    $('save').disabled = busy || !good;
  }
  $('step').textContent = s.note || 'Finishing...';
  if (s.privateAllowed) askedPrivate = false;
  show('private', askedPrivate && !s.what && s.connected);
  const bad = wrong || s.problem;
  show('problem', !!bad); $('problem').textContent = bad;
  const l = s.last;
  show('last', !!l && !s.what && !bad);
  if (l) $('last').textContent = l.done === 'saved' ? 'The copy is written.' + (l.still.length ? ' Do not share it: a sign-in value could not be taken out of ' + l.still.join(', ') : '')
    : `The copy was closed. ${l.answered || 0} requests were answered from it.`;
  if (s.what === 'open' && c && c.open) {
    $('n-answered').textContent = c.open.answered; $('n-missing').textContent = c.open.missing.length;
    show('held', false);
    rows('lost', `Not in the copy (${c.open.missing.length})`, c.open.missing, x => [short(x.address), {document: 'A page', picture: 'A picture', socket: 'A live connection'}[x.kind] || 'Something a page asked for']);
  } else {
    rows('held', `Held back, to be safe (${c ? c.refused.length : 0})`, s.connected ? c.refused : [], x => [short(x.address), x.reason]);
    rows('lost', `Could not be saved (${c ? c.losses.length : 0})`, s.connected ? c.losses : [], x => [short(x.address), x.reason]);
  }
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
  } catch (x) { r = {problem: 'That is not the address CEREBRO shows. Copy all of it, with the part after the # sign.'}; }
  wrong = r.problem || '';
  draw();
});

draw();
setInterval(draw, 1000);
