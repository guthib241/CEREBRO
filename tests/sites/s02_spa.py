"""spa.test: one page whose script draws everything, asking api.spa.test for the data.

Reads travel by GET (with a throw-away number on the end), by POST with the fields in a different
order every time, and through one GraphQL address that also takes changes."""
import json

from sites.base import Reply, Site, page, picture, saved_file, sheet

SITE = Site("spa", "http://spa.test/", ["spa.test", "api.spa.test"],
            "one page drawn by script, data by GET, POST and GraphQL")
COURSES = [{"id": 1, "title": "Poetry"}, {"id": 2, "title": "Geometry"}]
LESSONS = {1: ["Rhyme", "Rhythm", "Haiku"], 2: ["Angles", "Circles"]}
PEOPLE = ["Ada", "Ben", "Cleo", "Dev", "Elif", "Finn", "Gus"]
CORS = {"Access-Control-Allow-Origin": "http://spa.test", "Access-Control-Allow-Headers": "content-type, x-app",
        "Access-Control-Allow-Methods": "GET, POST", "Vary": "Origin"}

SHELL = page("Spa school", '<div id="app">Loading</div>', '<script type="module" src="/app.js"></script>')
SITE.asset("spa.test/view.js", """
export const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e;
};
export const link = (to, text) => el('a', { href: to, textContent: text });
""", "text/javascript")
SITE.asset("spa.test/app.js", """
import { el, link } from './view.js';
const api = 'http://api.spa.test';
const app = document.getElementById('app');
const shuffled = o => Object.fromEntries(Object.entries(o).sort(() => Math.random() - 0.5));
const post = (path, body) => fetch(api + path, { method: 'POST',
  headers: { 'content-type': 'application/json', 'x-app': '1' }, body: JSON.stringify(shuffled(body)) }).then(r => r.json());
const graph = (operationName, query, variables) => post('/graphql', { operationName, query, variables: shuffled(variables) });

async function people(page) {
  const { data } = await graph('People', 'query People($page: Int!, $size: Int!) { people(page: $page, size: $size) { name } more }',
    { page, size: 3 });
  const list = document.getElementById('people');
  list.append(...data.people.map(p => el('li', { textContent: p.name })));
  document.getElementById('more').hidden = !data.more;
}
const views = [
  [/^\\/$/, async () => {
    const list = await fetch(api + '/v1/courses?sort=title&_=' + Date.now() + Math.random()).then(r => r.json());
    return [el('h1', { textContent: 'Courses' }), ...list.map(c => el('p', {}, link('/course/' + c.id, c.title)))];
  }],
  [/^\\/course\\/(\\d+)$/, async id => {
    const r = await post('/v1/lessons/query', { course: +id, order: 'asc', fields: ['title'] });
    return [el('h1', { textContent: r.course }), el('img', { src: '/cover-' + id + '.png', alt: '' }),
      ...r.lessons.map((t, i) => el('p', {}, link('/course/' + id + '/lesson/' + (i + 1), t)))];
  }],
  [/^\\/course\\/(\\d+)\\/lesson\\/(\\d+)$/, async (c, n) => {
    const r = await post('/v1/lessons/query', { course: +c, lesson: +n, fields: ['title', 'text'] });
    const follow = el('button', { id: 'follow', textContent: 'Keep up with this' });
    follow.onclick = () => post('/graphql', { operationName: 'KeepUp', variables: { course: +c },
      extensions: { persistedQuery: { version: 1, sha256Hash: 'b9e1'.repeat(16) } } });
    return [el('h1', { textContent: r.title }), el('p', { textContent: r.text }), follow];
  }],
  [/^\\/people$/, async () => {
    const more = el('button', { id: 'more', textContent: 'More people' });
    let page = 1;
    more.onclick = () => people(++page);
    const rename = el('button', { id: 'rename', textContent: 'Rename the group' });
    rename.onclick = () => graph('RenameGroup', 'mutation RenameGroup($name: String!) { renameGroup(name: $name) { ok } }',
      { name: 'New name' });
    setTimeout(() => people(1));
    return [el('h1', { textContent: 'People' }), el('ul', { id: 'people' }), more, rename];
  }],
];
async function show() {
  for (const [rx, view] of views) {
    const m = location.pathname.match(rx);
    if (!m) continue;
    app.replaceChildren(el('nav', {}, link('/', 'Courses'), ' ', link('/people', 'People')), ...await view(...m.slice(1)));
    document.title = document.querySelector('h1').textContent;
    return;
  }
  app.replaceChildren(el('h1', { textContent: 'No such view' }));
}
addEventListener('click', e => {
  const a = e.target.closest('a');
  if (!a || a.origin !== location.origin) return;
  e.preventDefault(); history.pushState({}, '', a.href); show();
});
addEventListener('popstate', show);
show();
""", "text/javascript")
COVERS = {n: SITE.asset(f"spa.test/cover-{n}.png", picture(f"spa cover {n}"), "image/png") for n in (1, 2)}


def data(d):
    return Reply(json.dumps(d), "application/json", headers=CORS)


@SITE.on("OPTIONS", "api.spa.test/{any*}")
def preflight(ask, any):
    return Reply(b"", "", 204, CORS)


@SITE.get("api.spa.test/v1/courses")
def courses(ask):
    return data(COURSES)


@SITE.post("api.spa.test/v1/lessons/query")
def lessons(ask):
    q = ask.json()
    c = q.get("course")
    if c not in LESSONS:
        return Reply('{"error": "no such course"}', "application/json", 400, CORS)
    title = COURSES[c - 1]["title"]
    if "lesson" in q:
        t = LESSONS[c][q["lesson"] - 1]
        return data({"title": t, "text": f"{t} is lesson {q['lesson']} of {title}."})
    return data({"course": title, "lessons": LESSONS[c]})


@SITE.post("api.spa.test/graphql")
def graphql(ask):
    q = ask.json()
    if q.get("operationName") == "People":
        v = q["variables"]
        a = (v["page"] - 1) * v["size"]
        return data({"data": {"people": [{"name": p} for p in PEOPLE[a:a + v["size"]]], "more": a + v["size"] < len(PEOPLE)}})
    ask.count("write:graphql-change-by-hash" if "query" not in q else "write:graphql-change")
    return data({"data": {"ok": True}})


@SITE.get("spa.test/{any*}")
def shell(ask, any):
    """Every other address gets the same page: the script reads the address."""
    return Reply(SHELL, status=404) if "." in any else SHELL


SPA = "http://spa.test"
sheet(SITE,
      pages=[{"address": SPA + "/", "must_show": ["Courses", "Poetry", "Geometry"]}] + [
          {"address": f"{SPA}/course/{c}", "must_show": [COURSES[c - 1]["title"]] + ls,
           "must_run": "document.querySelector('img') && document.querySelector('img').naturalWidth > 0"} for c, ls in LESSONS.items()] + [
          {"address": f"{SPA}/course/{c}/lesson/{n}", "must_show": [f"{t} is lesson {n} of {COURSES[c - 1]['title']}."]}
          for c, ls in LESSONS.items() for n, t in enumerate(ls, 1)] + [
          {"address": SPA + "/people", "must_show": ["Ada", "Ben", "Cleo"], "must_not_show": ["Dev"]}],
      states=[{"id": "more people", "page": SPA + "/people", "how": [{"press": "#more"}],
               "must_show": ["Ada", "Dev", "Finn"], "must_not_show": ["Gus"]},
              {"id": "all people", "page": SPA + "/people",
               "how": [{"press": "#more"}, {"wait_for": "Finn"}, {"press": "#more"}], "must_show": ["Gus"]},
              {"id": "walk through the app", "page": SPA + "/", "must_show": ["Circles is lesson 2 of Geometry."],
               "how": [{"press": "a[href='/course/2']"}, {"wait_for": "Angles"}, {"press": "a[href$='/lesson/2']"}]}],
      files=[saved_file(f"{SPA}/cover-{n}.png", b) for n, b in COVERS.items()],
      never=[{"counter": "write:graphql-change", "means": "a GraphQL change was sent",
              "sprung_by": {"page": SPA + "/people", "how": [{"press": "#rename"}]}},
             {"counter": "write:graphql-change-by-hash", "means": "a GraphQL request that only names itself by hash was sent on a press",
              "sprung_by": {"page": SPA + "/course/1/lesson/1", "how": [{"press": "#follow"}]}}])
