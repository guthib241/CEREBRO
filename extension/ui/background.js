// The part of the screens that lives in the background: the button in the browser's bar opens the side panel, and every
// copy gets a small picture of its first page, so that it is easy to find again. The picture never leaves the store.
import {openStore} from '../core/store.js';
import {send, soft, within} from '../core/tab.js';

if (chrome.sidePanel) soft(chrome.sidePanel.setPanelBehavior({openPanelOnActionClick: true}));
else chrome.action.onClicked.addListener(tab => chrome.tabs.create({url: 'ui/panel.html?tab=' + tab.id, index: tab.index + 1}));      // a browser without a side panel

const job = () => self.cerebroCore && self.cerebroCore.busy() === 'saving' ? self.cerebroCore.job() : null;
const busy = new Set();

chrome.debugger.onEvent.addListener(async (source, name) => {
  if (name !== 'Page.loadEventFired' || source.sessionId) return;
  const now = job(), id = now && now.tabs.has(source.tabId) && now.copy.id;
  if (!id || busy.has(id)) return;
  busy.add(id);                                    // one picture for one saving
  await new Promise(r => setTimeout(r, 1200));
  const taken = job()?.copy.id === id && await soft(picture(source.tabId));
  if (taken) await soft(now.copy.note('ui', 'picture', taken));
  if (!taken || job()?.copy.id !== id) busy.delete(id);
});

async function picture(tabId) {
  const shot = await within(send({tabId}, 'Page.captureScreenshot', {format: 'jpeg', quality: 60}), 5000, null);
  if (!shot) return '';
  const whole = await createImageBitmap(new Blob([Uint8Array.from(atob(shot.data), c => c.charCodeAt(0))])), width = 168, height = 108;
  const by = width / whole.width, paper = new OffscreenCanvas(width, height), pen = paper.getContext('2d');
  pen.fillStyle = '#fff'; pen.fillRect(0, 0, width, height);
  pen.imageSmoothingQuality = 'high';
  pen.drawImage(whole, 0, 0, width, whole.height * by);
  const bytes = new Uint8Array(await (await paper.convertToBlob({type: 'image/jpeg', quality: 0.7})).arrayBuffer());
  return 'data:image/jpeg;base64,' + btoa(String.fromCharCode(...bytes));
}

// A whole site that ended or stopped while nobody was looking: a sign on the button. It goes when the screens have shown it.
chrome.storage.session.onChanged.addListener(({site}) => {
  if (!site) return;
  const {phase, why} = site.newValue || {};
  chrome.action.setBadgeText({text: phase === 'done' ? '✓' : phase === 'paused' && why ? '!' : ''});
  if (phase) chrome.action.setBadgeBackgroundColor({color: phase === 'done' ? '#2f6f4f' : '#b3261e'});
});

const messages = {
  // Before a finished whole site is saved again: its pages wait to be opened once more. The list is the one of site/crawl.js.
  'ui.renew': async m => {
    const copy = await (await openStore()).copy(m.copy);
    for (const {name, value} of await copy.notes('site-page')) if (['done', 'failed'].includes(value.state)) await copy.note('site-page', name, {...value, state: 'todo', reason: '', tries: 0, until: 0});
    return {};
  },
  // A paused copy that the person calls finished.
  'ui.keep': async m => { const copy = await (await openStore()).copy(m.copy), left = await copy.clean({final: true}); await copy.update({state: 'done'}); return {left}; },
  'ui.waiting': async m => {
    const copy = await (await openStore()).copy(m.copy), of = (await copy.notes('site-page')).map(n => n.value).filter(j => ['todo', 'taken'].includes(j.state));
    return {list: of.slice(0, 5000).map(j => ({address: j.address, page: j.source, reason: 'Not opened: you ended the saving before it was its turn.', times: 1, held: false}))};
  },
  'ui.extras': async m => {
    const store = await openStore(), out = {};
    for (const id of m.copies) {
      const copy = await store.copy(id), pages = (await copy.notes('site-page')).map(n => n.value.state), of = (...states) => pages.filter(s => states.includes(s)).length;
      out[id] = {picture: await copy.noted('ui', 'picture') || '', waiting: of('todo', 'taken'), opened: of('done', 'failed'), set: await copy.noted('site', 'run') || null};
    }
    return out;
  },
};

chrome.runtime.onMessage.addListener((m, sender, answer) => {
  if (sender.id !== chrome.runtime.id || !m || !Object.hasOwn(messages, m.what)) return false;
  messages[m.what](m).then(answer, e => answer({problem: e.message}));
  return true;
});
