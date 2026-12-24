"""pwa.localhost: a site with its own service worker, which makes up some answers by itself.

Its name ends in .localhost because browsers only allow service workers on https or on localhost."""
from sites.base import Reply, Site, page, picture, saved_file, sheet

SITE = Site("worker", "http://pwa.localhost/", ["pwa.localhost"], "a site with its own service worker")
W = "http://pwa.localhost"
BADGE = SITE.asset("pwa.localhost/badge.png", picture("pwa badge"), "image/png")

SITE.asset("pwa.localhost/sw.js", """
const KEEP = 'v1', LIST = ['/offline.html', '/badge.png'];
self.addEventListener('install', e => e.waitUntil(caches.open(KEEP).then(c => c.addAll(LIST)).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (u.pathname === '/made-up.json')          // this address does not exist on the server
    return e.respondWith(new Response(JSON.stringify({ words: 'Written by the worker itself' }),
      { headers: { 'content-type': 'application/json' } }));
  if (u.pathname === '/mixed.json')            // half from the server, half from the worker
    return e.respondWith(fetch('/server-half.json').then(r => r.json()).then(j => new Response(
      JSON.stringify({ words: j.words + ' plus the worker' }), { headers: { 'content-type': 'application/json' } })));
  if (LIST.includes(u.pathname)) return e.respondWith(caches.match(e.request).then(r => r || fetch(e.request)));
});
""", "text/javascript")


@SITE.get("pwa.localhost/")
def home(ask):
    return page("Worker", """<h1>Worker</h1><p id="made">Waiting for the worker</p><p id="mixed"></p><img src="/badge.png" alt="">
<p><a href="/fresh">Start again without it</a> <a href="/offline.html">Offline page</a></p><script>
(async () => {
  await navigator.serviceWorker.register('/sw.js');
  await navigator.serviceWorker.ready;
  if (!navigator.serviceWorker.controller && !sessionStorage.again) { sessionStorage.again = 1; return location.reload(); }
  for (const id of ['made', 'mixed']) {
    const r = await fetch(id === 'made' ? '/made-up.json' : '/mixed.json');
    document.getElementById(id).textContent = r.ok ? (await r.json()).words : 'The worker did not answer';
  }
})();
</script>""")


@SITE.get("pwa.localhost/server-half.json")
def half(ask):
    return {"words": "From the server"}


@SITE.get("pwa.localhost/offline.html")
def offline(ask):
    return page("Offline page", "<h1>You seem to be offline</h1><p>This page is kept by the worker.</p>")


@SITE.get("pwa.localhost/fresh")
def fresh(ask):
    """The common "remove every worker" page. A copy that relies on a worker of its own dies here."""
    return page("Start again", """<h1>Start again</h1><p id="n">Looking</p><script>
navigator.serviceWorker.getRegistrations().then(async all => {
  for (const r of all) await r.unregister();
  document.getElementById('n').textContent = 'All workers removed';
});
</script><p><a href="/">Back</a></p>""")


sheet(SITE,
      pages=[{"address": W + "/", "must_show": ["Written by the worker itself", "From the server plus the worker"],
              "must_not_show": ["did not answer"], "must_run": "document.images[0].naturalWidth > 0"},
             {"address": W + "/offline.html", "must_show": ["You seem to be offline"]},
             {"address": W + "/fresh", "must_show": ["All workers removed"]}],
      states=[{"id": "back after removing the workers", "page": W + "/fresh",
               "how": [{"wait_for": "All workers removed"}, {"press": "a"}], "must_show": ["Written by the worker itself"]}],
      files=[saved_file(W + "/badge.png", BADGE)])
