"""A small copy of how Kapow's pages are built, to test CEREBRO's Kapow agent without the real site.

    python3 tests/kapow_site.py PORT

The site is http://localhost:PORT/ ; its Genially-style presentation comes from
http://127.0.0.1:PORT/genially/... (another host, like view.genially.com). What must never be
pressed or visited is counted at http://localhost:PORT/_stats.
"""
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
SITE = f"http://localhost:{PORT}"
DECK = f"http://127.0.0.1:{PORT}"
STATS = {"wrapper": 0, "account": 0, "cct": 0, "feedback": 0, "toggle_slide": 0, "signup": 0, "views": 0,
         "wistia_refused": 0, "deck_alone": 0, "gone": 0, "cut_short": 0, "sister_missing": 0}
LOCK = threading.Lock()

PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360f8cfc0f01f0005000201a5f6b16f0000000049454e44ae426082")
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
ZIP = bytes.fromhex("504b0506000000000000000000000000000000000000")
MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 64

def zip_of(name):
    import io
    import zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(name.replace(".zip", ".txt"), name)
    return b.getvalue()


HEAD = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{title} | Kapow Test</title>
<style>
body{{font-family:sans-serif;margin:0}} main{{max-width:900px;margin:0 auto;padding:20px}}
.hide{{display:none}} .tabs button.on{{background:#333;color:#fff}}
.acc h2,.step h2,.side p{{cursor:pointer}} .acc .body{{display:none}} .acc.open .body{{display:block}}
.step.closed .body{{display:none}} .side .panel{{display:none}} .side p.open + .panel{{display:block}}
.ex{{position:relative}} .slick-slider{{overflow:hidden;width:300px}} .track{{display:flex}} .track a{{flex:0 0 300px}}
.track img{{width:300px;height:100px;display:block}} .fs{{cursor:pointer}}
#cookie{{position:fixed;bottom:0;left:0;right:0;background:#eee;padding:20px;z-index:99}}
.more li.extra{{display:none}} .more.all li.extra{{display:list-item}} .pager span{{cursor:pointer;margin:4px}}
.card{{cursor:pointer;border:1px solid #ccc;padding:8px;margin:4px}}
</style></head><body>
<header role="banner"><a href="/">Home</a> <a href="/dashboard/">My Dashboard</a>
<span id="dl" style="cursor:pointer">Download</span></header>
<div id="cookie">We use cookies <button id="CybotCookiebotDialogBodyButtonDecline">Use necessary cookies only</button>
<button onclick="this.parentElement.remove()">Allow all</button></div>
<div role="region" aria-label="Connection check" style="position:fixed;right:0;top:40px;background:#def;padding:10px;z-index:98">
Before you explore, let's check. <button onclick="this.parentElement.remove()">x</button></div>
"""
TAIL = """<div role="region" aria-label="Chat Widget"><iframe src="about:blank" title="live chat"></iframe></div>
<footer role="contentinfo"><a href="/cct/">Run our connection test</a> <a href="/sign-up/">Upgrade</a></footer>
<script>
document.getElementById('CybotCookiebotDialogBodyButtonDecline').onclick = function () { document.getElementById('cookie').remove(); };
document.getElementById('dl').onclick = function () { var a = document.createElement('a'); a.href = '/files/lesson-pack.zip';
  a.download = 'lesson-pack.zip'; document.body.appendChild(a); a.click(); a.remove(); };
</script></body></html>"""


WISTIA = "https://fast.wistia.net/embed/iframe/"
WHOST = f"{DECK}/wistia"          # stands in for Wistia's servers (CEREBRO_WISTIA_HOST in the test)


def lesson(n):
    wrap = lambda f: "/wp-content/themes/SoBold/inc/file-download.php?file=" + quote(f"{SITE}/wp-content/uploads/{f}", safe="")
    nxt = f'<a href="/unit/lesson-{n + 1}/">Next Lesson</a>' if n == 1 else '<a href="/unit/lesson-1/">Previous Lesson</a>'
    return HEAD.format(title=f"Lesson {n}: Exploring art") + f"""<main>
<h1>Lesson {n}: Exploring art</h1>
<div class="acc" id="lo"><h2>Learning objectives</h2><div class="body"><p>E.01 Encounter art from different times.</p></div></div>
<h2>Before the lesson</h2>
<div class="tabs"><button class="on" data-t="0">Watch</button><button data-t="1">Have ready</button><button data-t="2">Print</button><button data-t="3">Teacher knowledge</button></div>
<div class="panels">
 <div class="panel" data-p="0"><div class="vids"><span>Watch</span><button class="on" data-v="tch{n}wst01">Teacher video: Print power! {n} 3:24 <img alt="CPD badge" src="/g/cpd.png" width="16"></button><button data-v="lrn{n}wst02">Learner video: Print power! {n} 3:20</button></div>
  <div class="player"><iframe src="{WISTIA}tch{n}wst01" title="Art Y3 L{n} Teacher Video" width="320" height="180"></iframe></div></div>
 <div class="panel hide" data-p="1"><ul><li>Aprons.</li><li><em>Presentation: Ancient art.</em></li></ul></div>
 <div class="panel hide" data-p="2"><p><strong>Activity: Ancient art and patterns.</strong> <a href="{wrap(f'activity{n}.pdf')}">icon download</a></p>
  <p><strong>Resource: Unit vocabulary.</strong> <a href="{wrap('vocab.pdf')}">icon download</a></p>
  <a href="/" id="dlall">Download all resources</a></div>
 <div class="panel hide" data-p="3"><p>Prepare a colour wash before the lesson ({n}).</p></div>
</div>
<h2>Lesson plan</h2>
<div class="step"><h2>1: Recap and recall</h2><div class="body"><p>Check learners can recall prints.</p></div></div>
<div class="step"><h2>2: Attention grabber</h2><div class="body"><h2>Learner video: Art {n}</h2>
 <iframe src="{WISTIA}lrn{n}wst02" title="Art Y3 L{n} Pupil Video" width="320" height="180"></iframe>
 {'<h4>Presentation: What is an algorithm?</h4><iframe src="/slides/what-is-an-algorithm/" width="540" height="304" title="slide"></iframe>' if n == 2 else ''}</div></div>
<div class="step"><h2>3: Main event</h2><div class="body"><h4>Presentation: Ancient art {n}</h4>
 <div class="pres"><iframe src="{DECK}/genially/deck{n}" width="540" height="304" title="deck"></iframe>
 <span class="fs">Make presentation full-screen</span></div></div></div>
<div class="side"><p>Learning intention</p><div class="panel">To explore patterns.</div><p>Success criteria</p><div class="panel">I can discuss art.</div><p>Vocabulary</p><div class="panel">ancient, pattern</div></div>
<div class="acc"><h2>Differentiation</h2><div class="body"><p>Learners needing support could circle pictures.</p></div></div>
<div class="acc"><h2>Vocabulary definitions</h2><div class="body"><p>papyrus: a riverside plant used to make paper.</p></div></div>
<h2>From Kapow's library</h2>
<p><img src="/wp-content/uploads/2025/06/Screenshot-2025-07-16-at-5.29.50%E2%80%AFpm-1.png" alt="screenshot" width="40">
 <img src="/wp-content/uploads/2024/12/gone-black.svg" alt="" width="16">
 <a href="/wp-content/uploads/2024/08/V2-Instructions_Custom-Image-Slides_-Kapow-Primary.pdf">Custom image slides: instructions</a></p>
<script>fetch('/wp-json/kapow/v1/lesson-data?l={n}').then(function (r) {{ return r.json(); }});</script>
<h2>Example work</h2>
<div class="ex"><button class="prev">Previous</button><div class="slick-slider"><div class="track">
 <a href="/wp-content/uploads/work1.png"><img src="/wp-content/uploads/work1.png" alt="work 1"></a>
 <a href="/wp-content/uploads/work2.png"><img src="/wp-content/uploads/work2.png" alt="work 2"></a>
 <a href="/wp-content/uploads/work3.png"><img src="/wp-content/uploads/work3.png" alt="work 3"></a></div></div>
 <button class="next">Next</button><div role="tablist"><button role="tab" aria-selected="true">1</button><button role="tab">2</button><button role="tab">3</button></div></div>
<p><button id="feedback">Send us feedback</button></p>
<p><a href="/unit/lesson-{n}/lesson-{n}/">Use presentation mode</a> {nxt}</p>
</main>
<script>
document.querySelectorAll('.tabs button').forEach(function (b) {{ b.onclick = function () {{
  document.querySelectorAll('.tabs button').forEach(function (x) {{ x.classList.toggle('on', x === b); }});
  document.querySelectorAll('.panel[data-p]').forEach(function (p) {{ p.classList.toggle('hide', p.dataset.p !== b.dataset.t); }}); }}; }});
document.querySelectorAll('.vids button').forEach(function (b) {{ b.onclick = function () {{
  fetch('/wp-admin/admin-ajax.php', {{method: 'POST', body: 'action=kapow_video_view&video=' + b.dataset.v}});
  document.querySelectorAll('.vids button').forEach(function (x) {{ x.classList.toggle('on', x === b); }});
  document.querySelector('.player').innerHTML = '<iframe src="{WISTIA}' + b.dataset.v + '" title="' + b.textContent + '" width="320" height="180"></iframe><p class="views">' + (b.dataset.v.indexOf('tch') === 0 ? 7181 : 22143) + ' views</p>'; }}; }});
if ({n} === 2) fetch('{WHOST}/embed/medias/lrn2wst02.json').then(function (r) {{ return r.text(); }});
document.querySelectorAll('.acc h2').forEach(function (h) {{ h.onclick = function () {{ h.parentElement.classList.toggle('open'); }}; }});
document.querySelectorAll('.step h2').forEach(function (h) {{ h.onclick = function () {{ h.parentElement.classList.toggle('closed'); }}; }});
document.querySelectorAll('.side p').forEach(function (p) {{ p.onclick = function () {{ p.classList.toggle('open'); }}; }});
var cur = 0, dots = document.querySelectorAll('[role=tab]'), track = document.querySelector('.track');
function to(i) {{ cur = (i + 3) % 3; track.style.transform = 'translateX(' + (-300 * cur) + 'px)';
  dots.forEach(function (d, k) {{ d.setAttribute('aria-selected', k === cur ? 'true' : 'false'); }}); }}
dots.forEach(function (d, k) {{ d.onclick = function () {{ to(k); }}; }});
document.querySelector('.ex .prev').onclick = function () {{ to(cur - 1); }};
document.querySelector('.ex .next').onclick = function () {{ to(cur + 1); }};
document.getElementById('dlall').onclick = function (e) {{ e.preventDefault(); var a = document.createElement('a');
  a.href = '/files/all-resources-{n}.zip'; a.download = 'all-resources-{n}.zip'; document.body.appendChild(a); a.click(); a.remove(); }};
document.getElementById('feedback').onclick = function () {{ fetch('/feedback', {{method: 'POST'}}); }};
document.querySelector('.fs').onclick = function () {{ var f = document.querySelector('.pres iframe'); if (f.requestFullscreen) f.requestFullscreen(); }};
</script>""" + TAIL


def deck(n):
    total = 4
    pics = "".join(f'<button class="pic" style="left:{120 + 230 * k}px" data-big="Picture {k + 1} big"><img src="/g/p{k + 1}.png" alt=""></button>'
                   for k in range(3))
    bullets = "".join(f'<button aria-label="Bullet {k + 1}" style="width:14px;height:14px;margin:4px;border-radius:50%"></button>' for k in range(3))
    nxt = '<button class="next" aria-label="Go to the next page"><img src="/g/arrow.png" alt=""></button>'
    prv = '<button class="prev" aria-label="Go to the previous page"><img src="/g/arrow.png" alt=""></button>'
    home = "Go to first page" if str(n) == "1" else "Go to page 1"      # both labels are on the real site
    first = f'<button class="first" aria-label="{home}"><img src="/g/home.png" alt=""></button>'
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Deck {n}</title><style>
html,body{{margin:0;background:#000;height:100%}} main{{position:relative;width:100vw;height:56.25vw;max-height:100vh;background:#f0f4f8;font:28px sans-serif}}
.pg{{position:absolute;inset:0;display:none;padding:30px;box-sizing:border-box}} .pg.on{{display:block}}
.next,.prev,.first{{position:absolute;bottom:20px;width:70px;height:70px;border:0;border-radius:50%;background:#345}}
.next{{right:20px}} .prev{{left:20px}} .first{{left:110px}} .start{{right:20px;width:200px;border-radius:12px;background:#fd0;font-size:22px}}
button img{{width:32px;height:32px;position:relative;z-index:9}}
.veil{{position:absolute;inset:0;z-index:4}}
.pic{{position:absolute;top:190px;width:200px;height:140px;border:0;z-index:6;background:#c84}}
.strip{{position:absolute;top:360px;left:120px;font-size:20px}}
.sr{{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}}
[role=dialog]{{position:fixed;inset:8%;background:#111;color:#fff;z-index:20;display:flex;align-items:center;justify-content:center;font-size:60px}}
</style><link rel="stylesheet" href="/genially/static/player.css"></head><body data-n="{n}">
<script>if (window.top === window) document.write('<p id="nope" style="color:#fff">This creation is not available here</p><plaintext>');</script>
<nav><button aria-label="Show interactive elements">&#9757;</button></nav>
<h1 class="sr" id="h">Page 1 of {total}, Ancient art {n}</h1><p class="sr" id="h2">Page 1 of {total}</p>
<main>
<div class="pg on" data-n="1"><h2>Ancient art {n}</h2><p>Interactive presentation</p><span class="spin">&#10022;</span><p id="data"></p>
 <button class="next start" aria-label="Get started, Go to the next page"><img src="/g/arrow.png" alt=""> Get started</button></div>
<div class="pg" data-n="2"><h2>1 Ancient art</h2><p>Click to enlarge the image.</p>{pics}
 <div class="strip" style="transform:translateX(0px)">gallery picture 1</div>
 <div role="button" aria-label="Bullet 1 Bullet 2 Bullet 3" style="position:absolute;top:420px;left:400px">{bullets}</div>{prv}{nxt}</div>
<div class="pg" data-n="3"><h2>2 Tombs</h2><ul><li>We have learnt a lot from their paintings.</li></ul>
 <button class="pic" style="left:500px" aria-label="Open window that expands the element, Play an audio clip with title click.mp3" data-big="A tomb, big"><img src="/g/p4.png" alt=""></button>{first}{prv}{nxt}</div>
<div class="pg" data-n="4"><h2>4 Sideways</h2><p>Ancient Egyptians always painted figures sideways.</p><img id="late" alt="" width="60">{first}{prv}</div>
</main>
<div class="veil"></div>
<script>
var n = 1, T = {total};
function show(k) {{ n = k; document.querySelectorAll('.pg').forEach(function (p) {{ p.classList.toggle('on', +p.dataset.n === k); }});
  document.getElementById('h').textContent = 'Page ' + k + ' of ' + T + ', Ancient art {n}' + (k > 1 ? '_' + k : '');
  document.getElementById('h2').textContent = 'Page ' + k + ' of ' + T; }}
document.addEventListener('click', function (e) {{
  var b = e.target.closest('button'); if (!b) return;
  var d = b.closest('[role=dialog]'); if (d) {{ if (/close/i.test(b.getAttribute('aria-label') || '')) d.remove(); return; }}
  var L = b.getAttribute('aria-label') || '';
  if (/go to the next page/i.test(L)) show(Math.min(T, n + 1));
  else if (/go to the previous page/i.test(L)) show(Math.max(1, n - 1));
  else if (/first page|go to page 1\b/i.test(L)) show(1);
  else if (/^Bullet (\\d)$/.test(L)) {{ var k = +L.slice(7); var s = document.querySelector('.pg.on .strip');
    s.style.transform = 'translateX(' + (-10 * (k - 1)) + 'px)'; s.textContent = 'gallery picture ' + k; }}
  else if (b.dataset.big) {{ var x = document.createElement('div'); x.setAttribute('role', 'dialog');
    x.innerHTML = '<button aria-label="Close">x</button><span>' + b.dataset.big + '</span>'; document.body.appendChild(x); }}
}});
</script>
<script src="/genially/static/player.js"></script></body></html>"""


def pm_page(n):
    return HEAD.format(title=f"Lesson {n}: presentation mode") + f"""<main>
<div id="start"><h1>Lesson {n}: Exploring art</h1><span id="prep" style="cursor:pointer">Prepare your lesson</span>
 <p><a href="#">Need help</a> with presentation mode?</p></div>
<div id="step1" class="hide"><h2>Choose what to show your class</h2><span id="go2" style="cursor:pointer">Go to step 2</span>
 <div class="card" data-s="li">Learning intention</div><div class="card" data-s="video">Learner video</div>
 <div class="card" data-s="add">Add your slide image</div>
 <div id="tour">How to use. Click on the slide to show or hide it. <span style="cursor:pointer" onclick="this.parentElement.remove()">Got it</span></div></div>
<div id="step2" class="hide"><h2>Pre-lesson checklist</h2><span id="teach" style="cursor:pointer">Start teaching</span></div>
<div id="show" class="hide"><div class="rail"><img alt="LO icon" src="/g/lo.png" style="cursor:pointer;width:30px;height:30px">
 <img alt="SC icon" src="/g/sc.png" style="cursor:pointer;width:30px;height:30px"><img alt="Vocabulary icon" src="/g/az.png" style="cursor:pointer;width:30px;height:30px"></div>
 <div id="ov" class="hide" style="position:fixed;inset:20%;background:#fff;border:3px solid #39c;font-size:30px;z-index:50"></div><div class="ctl"><img id="nx" src="/g/arrow.png" style="cursor:pointer;width:30px;height:30px" alt="">
 <span id="cnt">1 / 4</span><img id="pv" src="/g/arrow.png" style="cursor:pointer;width:30px;height:30px" alt=""></div>
 <div id="slide" style="font-size:40px;padding:40px"></div></div>
</main>
<script>
var S = ['Sunday 13 December 2026', 'Learning intention: To explore the patterns of art {n}.',
         'Questions: What patterns did you notice?', 'Evaluation: How did you do?'], i = 0;
function go(k) {{ i = Math.max(0, Math.min(S.length - 1, k)); document.getElementById('slide').textContent = S[i];
  document.getElementById('cnt').textContent = (i + 1) + ' / ' + S.length; }}
document.getElementById('prep').onclick = function () {{ document.getElementById('start').classList.add('hide');
  setTimeout(function () {{ document.getElementById('step1').classList.remove('hide'); }}, 4000); }};   /* slow, like a big lesson */
document.getElementById('go2').onclick = function () {{ document.getElementById('step1').classList.add('hide');
  setTimeout(function () {{ document.getElementById('step2').classList.remove('hide'); }}, 3500); }};
document.getElementById('teach').onclick = function () {{ document.getElementById('step2').classList.add('hide'); document.getElementById('show').classList.remove('hide'); go(0); }};
document.getElementById('nx').onclick = function () {{ go(i + 1); }};
document.getElementById('pv').onclick = function () {{ go(i - 1); }};
var OV = {{'LO icon': 'Learning intention: To explore the patterns.', 'SC icon': 'I can discuss art.', 'Vocabulary icon': 'ancient, pattern, papyrus'}};
document.querySelectorAll('.rail img').forEach(function (m) {{ m.onclick = function () {{ var o = document.getElementById('ov');
  if (!o.classList.contains('hide') && o.dataset.k === m.alt) {{ o.classList.add('hide'); return; }}
  o.dataset.k = m.alt; o.textContent = OV[m.alt]; o.classList.remove('hide'); }}; }});
document.addEventListener('keydown', function (e) {{ if (e.key === 'Escape') document.getElementById('ov').classList.add('hide'); }});
document.querySelectorAll('.card').forEach(function (c) {{ c.onclick = function () {{ fetch('/toggle-slide', {{method: 'POST'}}); c.classList.toggle('off'); }}; }});
</script>""" + TAIL


def unit():
    return HEAD.format(title="Unit 4: Ancient scrolls") + """<main><h1>Ancient scrolls</h1>
<h2>Lessons</h2><ul><li><a href="/unit/lesson-1/">Lesson 1: Exploring art</a></li><li><a href="/unit/lesson-2/">Lesson 2: Designing scrolls</a></li></ul>
<h2>Key vocabulary</h2><ul class="more"><li>ancient</li><li>pattern</li><li class="extra">papyrus</li><li class="extra">scroll</li></ul>
<button id="all">Show all</button>
<h2>Related content</h2><div role="tablist"><span role="tab" aria-selected="true">Resources</span></div>
<div class="card">Vocabulary display <a href="/featured_documents/vocab-display/">View</a></div>
</main><script>document.getElementById('all').onclick = function () { document.querySelector('.more').classList.toggle('all');
  this.textContent = document.querySelector('.more').classList.contains('all') ? 'Show less' : 'Show all'; };</script>""" + TAIL


def doc(slug):
    return HEAD.format(title=f"Featured {slug}") + f"""<main><h1>Vocabulary display: {slug}</h1>
<p>A display version of the unit vocabulary.</p><a href="/wp-content/uploads/{slug}.jpg">Download</a> <a href="/subject-planning/">Back</a></main>""" + TAIL


def hub():
    return HEAD.format(title="Resources") + """<main><h1>Resources</h1><div id="res"></div>
<div class="pager" id="pager"></div></main>
<script>
function load(p) { fetch('/api/hub?page=' + p).then(function (r) { return r.text(); }).then(function (h) {
  document.getElementById('res').innerHTML = h;
  var pg = document.getElementById('pager'); pg.innerHTML = '';
  [1, 2, 3].forEach(function (k) { var s = document.createElement('span'); s.textContent = k; if (k === p) s.className = 'on';
    s.onclick = function () { load(k); }; pg.appendChild(s); }); }); }
load(1);
</script>""" + TAIL


HUB = {1: ["vocab-display", "long-term-plan"], 2: ["display-s4", "display-s5"], 3: ["only-on-page-3"]}


def home():
    return HEAD.format(title="Dashboard") + """<main><h1>Welcome</h1>
<p><a href="/unit/">Art and design: Ancient scrolls</a> | <a href="/subject-planning/">Resources</a></p>
<p><a href="/account/?tab=subscriptions&amp;subscription-id=abc">Add colleagues</a> <a href="/cct/">Run our connection test</a></p>
</main>""" + TAIL


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ct="text/html; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def player(self, p):
        """The presentation player's own files, the way Genially's player loads them: a script and a
        style sheet, a font, and the presentation's data (fetched with a changing address)."""
        if p == "/genially/static/player.css":
            return self.send(200, "@font-face{font-family:cbf;src:url(/genially/static/font.woff2)} h2{font-family:cbf,sans-serif}"
                             " .spin.go{display:inline-block;animation:cbspin 1s linear infinite}"
                             " @keyframes cbspin{to{transform:rotate(360deg)}}", "text/css")
        if p == "/genially/static/font.woff2":
            return self.send(200, b"wOF2" + b"\0" * 64, "font/woff2")
        if p == "/genially/static/player.js":
            return self.send(200, """window.__player = 1;
document.querySelector('.spin').classList.add('go');
fetch('/genially/api/deck' + document.body.dataset.n + '.json?t=' + Date.now()).then(function (r) { return r.json(); })
  .then(function (j) { window.__deck = j; document.getElementById('data').textContent = j.title; });
var _show = show;
show = function (k) { _show(k); if (k === 4 && window.__deck) document.getElementById('late').src = window.__deck.late; };
""", "text/javascript")
        m = re.match(r"/genially/api/deck(\d+)\.json$", p)
        if m:
            n = m.group(1)
            return self.send(200, json.dumps({"title": f"Ancient art {n} data", "late": f"{DECK}/g/deck{n}-late.png",
                                              "sound": f"{DECK}/g/deck{n}-sound.mp3"}), "application/json")
        return self.send(404, "no", "text/plain")

    def wistia(self, p, q):
        """Wistia, as its downloaders see it: the video's file list (only for the site it is embedded
        on - and lrn2wst02's only for its own player in a browser), the files, the captions."""
        cors = {"Access-Control-Allow-Origin": "*"}
        m = re.match(r"/wistia/embed/medias/(\w+)\.json$", p)
        if m:
            vid = m.group(1)
            ok = (self.headers.get("Referer") or "").startswith(SITE)
            if vid == "lrn2wst02" and not self.headers.get("Sec-Fetch-Mode"):
                ok = False
            if not ok:
                self.count("wistia_refused")
                return self.send(403, '{"error":"not allowed on this domain"}', "application/json", cors)
            d = f"{DECK}/wistia/deliveries/"
            media = {"media": {"hashedId": vid, "name": f"Art Cambridge Stage 4 {vid} - MASTER", "assets": [
                {"type": "original", "url": d + vid + "-orig.bin", "container": "mov", "width": 3840, "height": 2160, "size": 9e8},
                {"type": "hd_mp4_video", "url": d + vid + "-1080.bin", "container": "mp4", "width": 1920, "height": 1080, "size": 5e7},
                {"type": "md_mp4_video", "url": d + vid + "-720.bin", "container": "mp4", "width": 1280, "height": 720, "size": 2e7},
                {"type": "still_image", "url": d + vid + ".jpg", "width": 1920, "height": 1080}]}}
            return self.send(200, json.dumps(media), "application/json", cors)
        m = re.match(r"/wistia/deliveries/([\w-]+)\.bin$", p)
        if m:
            return self.send(200, b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + m.group(1).encode() * 50,
                             "application/octet-stream", cors)
        m = re.match(r"/wistia/embed/captions/(\w+)\.(json|vtt)$", p)
        if m and m.group(2) == "json":
            return self.send(200, '{"captions":[{"language":"eng"}]}', "application/json", cors)
        if m:
            return self.send(200, f"WEBVTT\n\n00:00.000 --> 00:02.000\n{m.group(1)} {q.get('language', [''])[0]}\n",
                             "text/vtt", cors)
        return self.send(404, "no", "text/plain", cors)

    def count(self, k):
        with LOCK:
            STATS[k] += 1

    def do_POST(self):
        p = urlparse(self.path).path
        if p == "/login":
            n = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(n)
            return self.send(302, b"", extra={"Location": "/dashboard/", "Set-Cookie": "kapow_session=1; Path=/"})
        if p == "/feedback":
            self.count("feedback")
        elif p == "/toggle-slide":
            self.count("toggle_slide")
        elif p == "/wp-admin/admin-ajax.php":
            self.count("views")
        self.send(200, "{}", "application/json")

    def do_GET(self):
        u = urlparse(self.path)
        p, q = u.path, parse_qs(u.query)
        host = (self.headers.get("Host") or "").split(":")[0]
        if p.startswith("/genially/static/") or p.startswith("/genially/api/"):
            return self.player(p)
        if p.startswith("/genially/"):
            if self.headers.get("Sec-Fetch-Dest") == "document":
                self.count("deck_alone")          # opened as a page of its own, not in the lesson
            return self.send(200, deck(p.rsplit("deck", 1)[-1] or "1"))
        if p.startswith("/wistia/"):
            return self.wistia(p, q)
        if p.startswith("/g/"):
            if p.endswith(".mp3"):
                return self.send(200, b"ID3" + p.encode() * 20, "audio/mpeg")
            return self.send(200, PNG + p.encode(), "image/png")
        if p == "/login":
            return self.send(200, """<!DOCTYPE html><html><head><title>Log in | Kapow Test</title></head><body>
<form method="post" action="/login"><label>Email <input type="email" name="user"></label>
<label>Password <input type="password" name="pw"></label><button type="submit">Log in</button></form></body></html>""")
        if p == "/_stats":
            return self.send(200, json.dumps(STATS), "application/json")
        if p.startswith("/account"):
            self.count("account")
            return self.send(200, HEAD.format(title="Account") + "<main>account</main>" + TAIL)
        if p.startswith("/cct"):
            self.count("cct")
            return self.send(200, HEAD.format(title="Connection test") + "<main>test</main>" + TAIL)
        if p.startswith("/sign-up"):
            self.count("signup")
            return self.send(200, HEAD.format(title="Pricing") + "<main>pricing</main>" + TAIL)
        if p.endswith("file-download.php"):
            self.count("wrapper")
            return self.send(200, PDF, "application/pdf", {"Content-Disposition": "attachment"})
        if p.startswith("/wp-json/wp/v2/"):
            t = p.rsplit("/", 1)[-1]
            page = int((q.get("page") or ["1"])[0])
            rows = {"lessons": [{"link": f"{SITE}/unit/lesson-1/", "template": "lesson-plan.php"},
                                {"link": f"{SITE}/unit/lesson-1/lesson-1/", "template": "presentation.php"},
                                {"link": f"{SITE}/unit/lesson-2/", "template": "lesson-plan.php"},
                                {"link": f"{SITE}/unit/lesson-2/lesson-2/", "template": "presentation.php"}],
                    "featured_documents": [{"link": f"{SITE}/featured_documents/{s}/", "template": ""}
                                           for s in ("vocab-display", "long-term-plan", "display-s4", "display-s5")],
                    }.get(t, [])
            if page > 1:
                return self.send(400, json.dumps({"code": "rest_post_invalid_page_number"}), "application/json")
            return self.send(200, json.dumps(rows), "application/json")
        if p == "/api/hub":
            k = int((q.get("page") or ["1"])[0])
            return self.send(200, "".join(f'<div class="card">{s} <a href="/featured_documents/{s}/">View</a></div>'
                                          for s in HUB.get(k, [])))
        if p.startswith("/player/"):
            v = p.rsplit("/", 1)[-1]
            return self.send(200, f'<!DOCTYPE html><html><body><video src="/files/{v}.mp4" controls width="300"></video></body></html>')
        if p.startswith("/files/"):
            name = p.rsplit("/", 1)[-1]
            if name.endswith(".mp4"):
                return self.send(200, MP4 + name.encode(), "video/mp4")
            return self.send(200, zip_of(name), "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})
        if p.startswith("/wp-json/kapow/v1/lesson-data"):
            return self.send(200, '{"library":[{"image":"' + SITE.replace("/", "\\/") +
                             '\\/wp-content\\/uploads\\/2025\\/06\\/Screenshot-2025-07-16-at-5.29.50\\u202fpm-1.png"}]}',
                             "application/json")
        if p.startswith("/wp-content/uploads/"):
            if p.endswith("/gone-black.svg"):
                if not self.headers.get("Sec-Fetch-Dest"):
                    self.count("gone")              # asked for as a file to save (not the page showing it)
                return self.send(404, "Not found", "text/plain")
            if p.endswith("/Screenshot-2025-07-16-at-5.29.50"):
                self.count("cut_short")
                return self.send(404, "Not found", "text/plain")
            if p.endswith("-Kapow-Primary.pdf") and host == "localhost":
                self.count("sister_missing")
                return self.send(404, "Not found", "text/plain")
            if p.endswith(".pdf"):
                return self.send(200, PDF + b"%" + p.encode() + b"\n", "application/pdf")
            return self.send(200, PNG + p.encode(), "image/png" if p.endswith(".png") else "image/jpeg")
        pages = {"/": home(), "/dashboard/": home(), "/unit/": unit(), "/subject-planning/": hub(),
                 "/unit/lesson-1/": lesson(1), "/unit/lesson-2/": lesson(2),
                 "/unit/lesson-1/lesson-1/": pm_page(1), "/unit/lesson-2/lesson-2/": pm_page(2)}
        if p.rstrip("/") == "/unit/hidden-lesson":      # linked from nowhere (a run never reaches it)
            return self.send(200, HEAD.format(title="Hidden lesson") + """<main><h1>Hidden lesson</h1>
<p>Only a missing-files list knows this page.</p><a href="/wp-content/uploads/hidden-sheet.pdf">Activity: Hidden sheet</a></main>""" + TAIL)
        if p.rstrip("/") == "/slides/what-is-an-algorithm":
            return self.send(200, HEAD.format(title="What is an algorithm?") + """<main><img src="/wp-content/uploads/robots.png" alt="Children at a table">
<h2>What is an algorithm?</h2><ul><li>Is 'write your name' a good algorithm to give a robot?</li></ul></main>""" + TAIL)
        if p.startswith("/featured_documents/"):
            return self.send(200, doc(p.strip("/").rsplit("/", 1)[-1]))
        if p in pages:
            return self.send(200, pages[p])
        if p + "/" in pages:
            return self.send(301, b"", extra={"Location": p + "/"})
        return self.send(404, HEAD.format(title="Not found") + "<main>Not found</main>" + TAIL)


if __name__ == "__main__":
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
