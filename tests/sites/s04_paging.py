"""paging.test: a list in numbered pages, once as ordinary links and once filled in by script with a filter."""
from sites.base import Site, page, sheet

SITE = Site("paging", "http://paging.test/", ["paging.test"], "numbered pages and a filter")
P = "http://paging.test"
COLOURS = ["red", "green", "blue"]
THINGS = [(f"Thing {i + 1:02d}", COLOURS[i % 3]) for i in range(20)]


@SITE.get("paging.test/")
def home(ask):
    return page("Paging", '<h1>Paging</h1><p><a href="/list">Catalogue</a> <a href="/table">Table</a></p>')


@SITE.get("paging.test/list")
def catalogue(ask):
    n = max(1, min(4, int(ask.query.get("page", 1))))
    items = "".join(f'<li><a href="/thing/{t[-2:]}">{t}</a></li>' for t, _ in THINGS[(n - 1) * 5:n * 5])
    links = " ".join(f'<a href="?page={i}">{i}</a>' if i != n else f"<b>{i}</b>" for i in range(1, 5))
    more = f' <a rel="next" href="?page={n + 1}">Next</a>' if n < 4 else ""
    return page(f"Catalogue {n}", f"<h1>Catalogue, page {n} of 4</h1><ul>{items}</ul><p>{links}{more}</p>")


@SITE.get("paging.test/thing/{n}")
def thing(ask, n):
    t = dict(THINGS).get("Thing " + n)
    if not t:
        return page("Nothing", "<h1>No such thing</h1>")
    return page("Thing " + n, f"<h1>Thing {n}</h1><p>This one is {t}.</p>")


@SITE.get("paging.test/api/things")
def api(ask):
    ask.count("list asked for")
    want, n = ask.query.get("colour", ""), int(ask.query.get("page", 1))
    all_ = [t for t in THINGS if want in ("", t[1])]
    return {"rows": [{"name": a, "colour": b} for a, b in all_[(n - 1) * 5:n * 5]], "pages": -(-len(all_) // 5)}


@SITE.get("paging.test/table")
def table(ask):
    options = "".join(f'<option value="{c}">{c.capitalize()}</option>' for c in COLOURS)
    return page("Table", f"""<h1>Table</h1><label>Colour <select id="colour"><option value="">All</option>{options}</select></label>
<table><tbody></tbody></table><p id="pager"></p><script>
let page = 1;
const colour = document.getElementById('colour');
async function draw() {{
  const r = await (await fetch('/api/things?' + new URLSearchParams({{ colour: colour.value, page }}))).json();
  document.querySelector('tbody').replaceChildren(...r.rows.map(x => {{
    const tr = document.createElement('tr'); tr.insertCell().textContent = x.name; tr.insertCell().textContent = x.colour; return tr; }}));
  document.getElementById('pager').replaceChildren(...Array.from({{ length: r.pages }}, (_, i) => {{
    const b = document.createElement('button'); b.textContent = i + 1; b.disabled = i + 1 === page;
    b.onclick = () => {{ page = i + 1; draw(); }}; return b; }}));
}}
colour.onchange = () => {{ page = 1; draw(); }};
draw();
</script>""")


def names(rows):
    return [t for t, _ in rows]


sheet(SITE,
      pages=[{"address": P + "/", "must_show": ["Catalogue"]},
             {"address": P + "/list", "must_show": ["page 1 of 4"] + names(THINGS[:5]), "must_not_show": ["Thing 06"]},
             {"address": P + "/table", "must_show": names(THINGS[:5]), "must_not_show": ["Thing 06"]}] + [
          {"address": f"{P}/list?page={n}", "must_show": [f"page {n} of 4"] + names(THINGS[(n - 1) * 5:n * 5])}
          for n in (2, 3, 4)] + [
          {"address": f"{P}/thing/{t[-2:]}", "must_show": [t, f"This one is {c}."]} for t, c in THINGS],
      states=[{"id": f"table page {n}", "page": P + "/table",
               "how": [{"wait_for": "Thing 01"}, {"press": f"#pager button >> nth={n - 1}"}],
               "must_show": names(THINGS[(n - 1) * 5:n * 5]), "must_not_show": ["Thing 01"]} for n in (2, 3, 4)] + [
              {"id": f"only {c}", "page": P + "/table", "how": [{"wait_for": "Thing 01"}, {"choose": "#colour", "value": c}],
               "must_show": names([t for t in THINGS if t[1] == c][:5]),
               "must_not_show": names([t for t in THINGS if t[1] != c][:2])} for c in COLOURS] + [
              {"id": "back to all", "page": P + "/table",
               "how": [{"wait_for": "Thing 01"}, {"choose": "#colour", "value": "red"}, {"wait_for": "Thing 13"},
                       {"choose": "#colour", "value": ""}], "must_show": names(THINGS[:5])}],
      not_pages=[{"address": P + "/list?page=1", "why": "the same list as /list"}],
      limits=[{"counter": "list asked for", "most": 60, "means": "the table's data asked for"}])
