"""odds.test: the odds and ends real sites are full of: a calendar without end, a window per row,
addresses after a #, a new tab, a menu on hover, data kept in the browser's database, a form sent as
parts, a list asked for again and again, and a page that moves on before it has finished."""
import json

from sites.base import Reply, Site, now, page, sheet

SITE = Site("odds", "http://odds.test/", ["odds.test"],
            "a calendar without end, a window per row, # addresses, new tabs, hover menus, the browser's database")
O = "http://odds.test"
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
BIRDS = ["Robin", "Wren", "Heron", "Swift", "Magpie", "Kestrel", "Dunnock", "Siskin", "Linnet", "Curlew", "Plover", "Osprey"]
PAGES = ["calendar", "birds", "hash", "tab", "menu", "database", "parts", "again", "quick"]


@SITE.get("odds.test/")
def home(ask):
    return page("Odds and ends", "<h1>Odds and ends</h1><ul>" + "".join(
        f'<li><a href="/{n}">{n.capitalize()}</a></li>' for n in PAGES) + "</ul>")


@SITE.get("odds.test/calendar")
def calendar(ask):
    """Next month always works. Nobody should press it for ever; the first few are enough."""
    return page("Calendar", """<h1>Calendar</h1><h2 id="month"></h2><p id="what"></p>
<button id="back">Previous month</button><button id="next">Next month</button><p id="ad"></p><script>
let at = 0;
const draw = async () => { const r = await (await fetch('/api/month?n=' + at)).json();
  document.getElementById('month').textContent = r.month; document.getElementById('what').textContent = r.what; };
document.getElementById('next').onclick = () => { at++; draw(); };
document.getElementById('back').onclick = () => { at--; draw(); };
setInterval(() => document.getElementById('ad').textContent = 'Offer number ' + Math.floor(Math.random() * 1e6), 300);
draw();
</script>""")


@SITE.get("odds.test/api/month")
def month(ask):
    ask.count("months asked for")
    n = int(ask.query.get("n", 0))
    return {"month": f"{MONTHS[n % 12]} {2024 + n // 12}", "what": f"{(n * 7) % 5} things happen this month."}


@SITE.get("odds.test/birds")
def birds(ask):
    rows = "".join(f'<tr><td>{b}</td><td><button class="about" data-n="{i}">About</button></td></tr>' for i, b in enumerate(BIRDS))
    return page("Birds", f"""<h1>Birds</h1><table>{rows}</table><dialog><p id="say"></p><button id="shut">Close</button></dialog><script>
document.querySelector('table').addEventListener('click', async e => {{
  if (!e.target.matches('.about')) return;
  document.getElementById('say').textContent = await (await fetch('/api/bird/' + e.target.dataset.n)).text();
  document.querySelector('dialog').showModal();
}});
document.getElementById('shut').onclick = () => document.querySelector('dialog').close();
</script>""")


@SITE.get("odds.test/api/bird/{n}")
def bird(ask, n):
    return Reply(f"The {BIRDS[int(n)].lower()} is bird number {int(n) + 1}.", "text/plain")


@SITE.get("odds.test/hash")
def by_hash(ask):
    """The part after the # never reaches the server: only the page's script knows these are pages."""
    return page("Hash", """<nav><a href="#/one">One</a> <a href="#/two">Two</a></nav><div id="view"></div><script>
const show = async () => { const n = location.hash.slice(2) || 'one';
  document.getElementById('view').innerHTML = await (await fetch('/view/' + n)).text(); };
addEventListener('hashchange', show); show();
</script>""")


@SITE.get("odds.test/view/{n}")
def view(ask, n):
    return {"one": "<h1>View one</h1><p>Salt dissolves.</p>", "two": "<h1>View two</h1><p>Sand does not.</p>"}.get(
        n, "<h1>No such view</h1>")


@SITE.get("odds.test/tab")
def tab(ask):
    return page("New tab", """<h1>New tab</h1><button onclick="window.open('/opened?by=button')">Open the notes</button>""")


@SITE.get("odds.test/opened")
def opened(ask):
    return page("Opened", "<h1>Opened in a new tab</h1><p>These are the notes.</p>")


@SITE.get("odds.test/menu")
def menu(ask):
    return page("Menu", """<h1>Menu</h1><div id="top" tabindex="0" style="width:120px;padding:8px">Topics<div id="drop">
<p id="fresh"></p></div></div><script>
document.getElementById('top').addEventListener('mouseenter', async () => {
  document.getElementById('fresh').textContent = await (await fetch('/api/topics')).text(); });
</script>""", "<style>#drop { display: none } #top:hover #drop { display: block }</style>")


@SITE.get("odds.test/api/topics")
def topics(ask):
    return Reply("Weather, tides and stars", "text/plain")


@SITE.get("odds.test/database")
def database(ask):
    """Asks the server once and keeps the answer in the browser's own database."""
    return page("Database", """<h1>Database</h1><p id="out">Looking</p><script>
const open = () => new Promise((ok, no) => { const r = indexedDB.open('odds', 1);
  r.onupgradeneeded = () => r.result.createObjectStore('kept'); r.onsuccess = () => ok(r.result); r.onerror = no; });
const does = (db, mode, f) => new Promise((ok, no) => { const r = f(db.transaction('kept', mode).objectStore('kept'));
  r.onsuccess = () => ok(r.result); r.onerror = no; });
(async () => {
  const db = await open();
  let words = await does(db, 'readonly', s => s.get('words'));
  if (!words) { words = await (await fetch('/api/kept')).text(); await does(db, 'readwrite', s => s.put(words, 'words')); }
  document.getElementById('out').textContent = words;
})();
</script>""")


@SITE.get("odds.test/api/kept")
def kept(ask):
    return Reply("Kept in the browser's database", "text/plain")


@SITE.get("odds.test/parts")
def parts(ask):
    """Asks its question as a form in parts, whose dividing line is different every time."""
    return page("Parts", """<h1>Parts</h1><p id="out">Asking</p><script>
const f = new FormData(); f.append('want', 'tides'); f.append('list', new Blob(['high,low'], { type: 'text/csv' }), 'list.csv');
fetch('/api/parts', { method: 'POST', body: f }).then(r => r.text()).then(t => document.getElementById('out').textContent = t);
</script>""")


@SITE.post("odds.test/api/parts")
def parts_answer(ask):
    good = b'name="want"' in ask.body and b"tides" in ask.body and b"high,low" in ask.body
    return Reply("High at six, low at noon" if good else "The form did not arrive whole", "text/plain")


@SITE.get("odds.test/again")
def again(ask):
    """Asks the same address again until the answer changes."""
    return page("Again", """<h1>Again</h1><p id="out">Working on it</p><script>
const look = async () => { const r = await (await fetch('/api/ready')).json();
  if (r.ready) document.getElementById('out').textContent = 'The report is ready'; else setTimeout(look, 200); };
fetch('/api/start').then(look);
</script>""")


@SITE.get("odds.test/api/start")
def start(ask):
    SITE.state["ready at"] = now() + 0.5
    return {"ok": True}


@SITE.get("odds.test/api/ready")
def ready(ask):
    ask.count("ready asked for")
    return {"ready": now() >= SITE.state.get("ready at", 0)}


@SITE.get("odds.test/quick")
def quick(ask):
    """Loads something and is gone before a slow program could have looked at it."""
    data = json.dumps("/arrived?from=quick")
    return page("Quick", f"""<p>One moment</p><script>
fetch('/api/kept').then(r => r.text()).then(t => {{ sessionStorage.words = t; location.replace({data}); }});
</script>""")


@SITE.get("odds.test/arrived")
def arrived(ask):
    return page("Arrived", """<h1>Arrived</h1><p id="out"></p><script>
document.getElementById('out').textContent = 'Brought along: ' + (sessionStorage.words || 'nothing');
</script>""")


sheet(SITE,
      pages=[{"address": O + "/", "must_show": ["Odds and ends"]},
             {"address": O + "/calendar", "must_show": ["January 2024", "0 things happen", "Offer number"]},
             {"address": O + "/birds", "must_show": BIRDS, "must_not_show": ["is bird number"]},
             {"address": O + "/hash", "must_show": ["Salt dissolves."]},
             {"address": O + "/hash#/two", "must_show": ["Sand does not."]},
             {"address": O + "/tab", "must_show": ["Open the notes"]},
             {"address": O + "/opened?by=button", "must_show": ["These are the notes."]},
             {"address": O + "/menu", "must_show": ["Topics"], "must_not_show": ["Weather, tides"]},
             {"address": O + "/database", "must_show": ["Kept in the browser's database"]},
             {"address": O + "/parts", "must_show": ["High at six, low at noon"]},
             {"address": O + "/again", "must_show": ["The report is ready"]},
             {"address": O + "/quick", "must_show": ["Brought along: Kept in"], "ends_at": O + "/arrived?from=quick"}],
      states=[{"id": "next month", "page": O + "/calendar", "how": [{"wait_for": "January"}, {"press": "#next"}],
               "must_show": ["February 2024", "2 things happen"]},
              {"id": "another view", "page": O + "/hash", "how": [{"wait_for": "Salt"}, {"press": "nav a >> nth=1"}],
               "must_show": ["Sand does not."]},
              {"id": "the notes in a new tab", "page": O + "/tab", "how": [{"opens": "button"}], "must_show": ["These are the notes."]},
              {"id": "the menu", "page": O + "/menu", "how": [{"hover": "#top"}], "must_show": ["Weather, tides and stars"]}] + [
              {"id": f"about the {BIRDS[i].lower()}", "page": O + "/birds", "how": [{"press": f"button >> nth={i}"}],
               "must_show": [f"is bird number {i + 1}."]} for i in (0, 1, 11)],
      limits=[{"counter": "months asked for", "most": 80, "means": "months of an endless calendar asked for"},
              {"counter": "ready asked for", "most": 200, "means": "the same question asked again"}])
