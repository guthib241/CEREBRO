// The background has no way to give a file an address that the browser can download from. This page, which nobody sees, does it.
chrome.runtime.onMessage.addListener((m, sender, answer) => {
  if (sender.id !== chrome.runtime.id || !m || m.what !== 'export.link') return false;
  (async () => {
    const folder = await (await navigator.storage.getDirectory()).getDirectoryHandle('downloads');
    return {url: URL.createObjectURL(await (await folder.getFileHandle(m.file)).getFile())};
  })().then(answer, e => answer({problem: e.message}));
  return true;
});
