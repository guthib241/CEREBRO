// The way to CEREBRO on this computer: every question is sent to its small server on 127.0.0.1, with the
// token that proves it is us. The token is kept in the browser's memory only and is gone when it closes.

export class LinkDown extends Error {}

let where = null;                                  // {address, token}

export async function linked() {
  where ??= (await chrome.storage.session.get('link')).link || null;
  return where;
}

export async function connect(address, token) {
  const u = new URL(address);
  if (u.protocol !== 'http:' || u.hostname !== '127.0.0.1' || !token) throw new LinkDown('That is not an address of CEREBRO on this computer.');
  const before = await linked();
  where = {address: u.origin, token};
  try {
    const hello = await ask('hello');
    await chrome.storage.session.set({link: where});
    return hello;
  } catch (e) {
    where = before;
    throw e;
  }
}

async function post(name, type, body) {
  if (!await linked()) throw new LinkDown('Not connected to CEREBRO yet.');
  let r;
  try {
    r = await fetch(where.address + '/api/' + name, {method: 'POST', body, credentials: 'omit', cache: 'no-store',
      headers: {'content-type': type, 'x-cerebro-token': where.token}});
  } catch (e) {
    throw new LinkDown('CEREBRO is not running on this computer.');
  }
  if (r.status === 401 || r.status === 403) throw new LinkDown((await r.json().catch(() => ({}))).problem || 'CEREBRO did not accept the connection.');
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).problem || 'CEREBRO answered ' + r.status);
  return r;
}

// A question with a JSON answer; bytes (a Uint8Array) may go with it.
export async function ask(name, question = {}, bytes = null) {
  return (await (bytes ? post(name, 'application/octet-stream', pack(question, bytes)) : post(name, 'application/json', JSON.stringify(question)))).json();
}

// A question whose answer brings bytes: [answer, Uint8Array].
export async function askBytes(name, question, bytes) {
  const r = await post(name, 'application/octet-stream', pack(question, bytes || new Uint8Array(0)));
  const all = new Uint8Array(await r.arrayBuffer()), n = new DataView(all.buffer).getUint32(0);
  return [JSON.parse(new TextDecoder().decode(all.subarray(4, 4 + n))), all.subarray(4 + n)];
}

function pack(question, bytes) {
  const head = new TextEncoder().encode(JSON.stringify(question)), size = new Uint8Array(4);
  new DataView(size.buffer).setUint32(0, head.length);
  return new Blob([size, head, bytes]);
}

export function fromBase64(text) {
  if (Uint8Array.fromBase64) return Uint8Array.fromBase64(text);
  const s = atob(text), out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}

export function toBase64(bytes) {
  if (bytes.toBase64) return bytes.toBase64();
  let s = '';
  for (let i = 0; i < bytes.length; i += 32768) s += String.fromCharCode.apply(0, bytes.subarray(i, i + 32768));
  return btoa(s);
}
