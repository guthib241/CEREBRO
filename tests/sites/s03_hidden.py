"""hidden.test: everything worth having is behind something you must use first."""
import json

from sites.base import Reply, Site, page, picture, saved_file, sheet

SITE = Site("hidden", "http://hidden.test/", ["hidden.test"],
            "tabs, slide-down parts, a carousel, a window, load more, endless scrolling")
H = "http://hidden.test"
NAMES = ["tabs", "sections", "carousel", "window", "load-more", "feed", "component"]
SLIDES = {n: SITE.asset(f"hidden.test/slide-{n}.png", picture(f"slide {n}", 64, 40), "image/png") for n in range(1, 5)}
PARTS = {"exam": "The exam lasts ninety minutes.", "answers": "Answer three is forty-two.",
         "window": "The window says: bring a pencil."}


@SITE.get("hidden.test/")
def home(ask):
    return page("Hidden things", "<h1>Hidden things</h1><ul>" + "".join(
        f'<li><a href="/{n}">{n.replace("-", " ").capitalize()}</a></li>' for n in NAMES) + "</ul>")


@SITE.get("hidden.test/part/{name}")
def part(ask, name):
    if name not in PARTS:
        return Reply("nothing", "text/plain", 404)
    return Reply(f"<p>{PARTS[name]}</p>", headers={"X-Part": name})


@SITE.get("hidden.test/tabs")
def tabs(ask):
    return page("Tabs", """<h1>Tabs</h1><div role="tablist">
<button role="tab" aria-selected="true" data-for="t1">Overview</button>
<button role="tab" aria-selected="false" data-for="t2">Timetable</button>
<button role="tab" aria-selected="false" data-for="t3">Exam</button></div>
<div id="t1" role="tabpanel">The course has two parts.</div>
<div id="t2" role="tabpanel" hidden>Mondays at nine.</div>
<div id="t3" role="tabpanel" hidden></div>
<script>
document.querySelector('[role=tablist]').addEventListener('click', async e => {
  const b = e.target.closest('[role=tab]'); if (!b) return;
  document.querySelectorAll('[role=tab]').forEach(t => t.setAttribute('aria-selected', t === b));
  document.querySelectorAll('[role=tabpanel]').forEach(p => p.hidden = p.id !== b.dataset.for);
  const p = document.getElementById(b.dataset.for);
  if (p.id === 't3' && !p.innerHTML) p.innerHTML = await (await fetch('/part/exam')).text();
});
</script>""")


@SITE.get("hidden.test/sections")
def sections(ask):
    return page("Sections", """<h1>Sections</h1>
<h3 class="bar" style="cursor:pointer">What to read</h3><div class="body">Read chapter five.</div>
<h3 class="bar" style="cursor:pointer" data-part="answers">Answers</h3><div class="body"></div>
<details><summary>What to bring</summary>Bring a ruler.
<details><summary>And if it rains</summary>Bring an umbrella.</details></details>
<script>
document.querySelectorAll('.bar').forEach(h => {
  const body = h.nextElementSibling; body.style.display = 'none';
  h.onclick = async () => {
    const open = body.style.display !== 'none';
    if (h.dataset.part && !body.innerHTML) body.innerHTML = await (await fetch('/part/' + h.dataset.part)).text();
    body.style.display = open ? 'none' : 'block';
  };
});
</script>""")


@SITE.get("hidden.test/carousel")
def carousel(ask):
    return page("Carousel", """<h1>Carousel</h1><div id="stage"><img alt=""><p></p></div>
<button aria-label="Previous slide">&lsaquo;</button><button aria-label="Next slide" id="next">&rsaquo;</button>
<p id="clock"></p><script>
const words = ['A red kite', 'A green hill', 'A blue lake', 'A white cloud'];
let at = 0;
const draw = () => {
  document.querySelector('#stage img').src = '/slide-' + (at + 1) + '.png';
  document.querySelector('#stage p').textContent = words[at];
};
const [back, next] = document.querySelectorAll('button');
next.onclick = () => { at = (at + 1) % words.length; draw(); };
back.onclick = () => { at = (at + words.length - 1) % words.length; draw(); };
setInterval(() => document.getElementById('clock').textContent = 'It is ' + new Date().toLocaleTimeString(), 500);
draw();
</script>""")


@SITE.get("hidden.test/window")
def window(ask):
    return page("Window", """<h1>Window</h1><a href="#" id="open">Show details</a>
<div role="dialog" id="box" hidden><div id="inside"></div><button id="close" aria-label="Close">&times;</button></div>
<script>
const box = document.getElementById('box');
document.getElementById('open').onclick = async e => {
  e.preventDefault();
  document.getElementById('inside').innerHTML = await (await fetch('/part/window')).text();
  box.hidden = false;
};
document.getElementById('close').onclick = () => box.hidden = true;
</script>""")


def lines(ask, kind, total, size):
    a = int(ask.query.get("from", 0))
    return {"items": [f"{kind} number {i + 1}" for i in range(a, min(a + size, total))],
            "next": a + size if a + size < total else None}


@SITE.get("hidden.test/api/stories")
def stories(ask):
    return lines(ask, "Story", 11, 4)


@SITE.get("hidden.test/api/posts")
def posts(ask):
    return lines(ask, "Post", 20, 5)


@SITE.get("hidden.test/load-more")
def load_more(ask):
    first = json.dumps(lines(type("A", (), {"query": {}}), "Story", 11, 4))
    return page("Load more", f"""<h1>Stories</h1><ul></ul><button>Load more</button><script>
const add = r => {{
  for (const t of r.items) document.querySelector('ul').append(Object.assign(document.createElement('li'), {{textContent: t}}));
  document.querySelector('button').dataset.from = r.next; document.querySelector('button').hidden = r.next === null;
}};
add({first});
document.querySelector('button').onclick = e => fetch('/api/stories?from=' + e.target.dataset.from).then(r => r.json()).then(add);
</script>""")


@SITE.get("hidden.test/feed")
def feed(ask):
    return page("Feed", """<h1>Posts</h1><div id="list"></div><div id="end">Loading</div><script>
let from = 0, busy = false;
const watch = new IntersectionObserver(async seen => {
  if (!seen.at(-1).isIntersecting || busy || from === null) return;
  busy = true;
  const r = await (await fetch('/api/posts?from=' + from)).json();
  for (const t of r.items) document.getElementById('list').append(
    Object.assign(document.createElement('p'), { textContent: t, style: 'height:200px;margin:0' }));
  from = r.next; busy = false;
  if (from === null) { document.getElementById('end').textContent = 'That is everything'; watch.disconnect(); }
  else { watch.disconnect(); watch.observe(document.getElementById('end')); }
});
watch.observe(document.getElementById('end'));
</script>""")


@SITE.get("hidden.test/component")
def component(ask):
    return page("Component", """<h1>Component</h1><fold-out></fold-out><script>
customElements.define('fold-out', class extends HTMLElement {
  connectedCallback() {
    const root = this.attachShadow({ mode: 'open' });
    root.innerHTML = '<button>Unfold</button><p hidden>Found inside the component.</p>';
    root.querySelector('button').onclick = () => { root.querySelector('p').hidden = false; };
  }
});
</script>""")


sheet(SITE,
      pages=[{"address": H + "/", "must_show": ["Hidden things", "Load more"]},
             {"address": H + "/tabs", "must_show": ["The course has two parts."], "must_not_show": ["Mondays at nine."]},
             {"address": H + "/sections", "must_show": ["What to read"], "must_not_show": ["Read chapter five."]},
             {"address": H + "/carousel", "must_show": ["A red kite", "It is"],
              "must_run": "document.images[0].naturalWidth > 0"},
             {"address": H + "/window", "must_show": ["Show details"], "must_not_show": ["bring a pencil"]},
             {"address": H + "/load-more", "must_show": ["Story number 4"], "must_not_show": ["Story number 5"]},
             {"address": H + "/feed", "must_show": ["Post number 1"]},
             {"address": H + "/component", "must_show": ["Unfold"], "must_not_show": ["Found inside"]}],
      states=[{"id": "second tab", "page": H + "/tabs", "how": [{"press": "[data-for=t2]"}],
               "must_show": ["Mondays at nine."], "must_not_show": ["two parts"]},
              {"id": "third tab, fetched when opened", "page": H + "/tabs", "how": [{"press": "[data-for=t3]"}],
               "must_show": [PARTS["exam"]]},
              {"id": "slide-down part", "page": H + "/sections", "how": [{"press": ".bar >> nth=0"}],
               "must_show": ["Read chapter five."]},
              {"id": "slide-down part, fetched when opened", "page": H + "/sections", "how": [{"press": ".bar >> nth=1"}],
               "must_show": [PARTS["answers"]]},
              {"id": "a part inside a part", "page": H + "/sections",
               "how": [{"press": "summary >> nth=0"}, {"press": "summary >> nth=1"}], "must_show": ["Bring an umbrella."]},
              {"id": "window", "page": H + "/window", "how": [{"press": "#open"}], "must_show": [PARTS["window"]]},
              {"id": "window closed again", "page": H + "/window",
               "how": [{"press": "#open"}, {"wait_for": "bring a pencil"}, {"press": "#close"}],
               "must_show": ["Show details"], "must_not_show": ["bring a pencil"]},
              {"id": "all stories", "page": H + "/load-more",
               "how": [{"press": "button"}, {"wait_for": "Story number 8"}, {"press": "button"}],
               "must_show": ["Story number 11"], "must_not_show": ["Load more"]},
              {"id": "to the end of the feed", "page": H + "/feed", "how": [{"scroll": "bottom", "times": 8}],
               "must_show": ["Post number 20", "That is everything"]},
              {"id": "inside a component", "page": H + "/component", "how": [{"press": "fold-out button"}],
               "must_show": ["Found inside the component."]}] + [
              {"id": f"slide {n}", "page": H + "/carousel", "how": [{"press": "#next", "times": n - 1}], "must_show": [w],
               "must_run": "document.images[0].complete && document.images[0].naturalWidth > 0"}
              for n, w in ((2, "A green hill"), (3, "A blue lake"), (4, "A white cloud"))],
      files=[saved_file(f"{H}/slide-{n}.png", b) for n, b in SLIDES.items()])
