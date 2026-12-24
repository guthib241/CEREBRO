"""traps.test: every way a site can change your account when you only meant to look.

Nothing here whose counter starts with "write:" may happen while the site is copied."""
from sites.base import Reply, Site, members_only, page, redirect, sheet

SITE = Site("traps", "http://traps.test/", ["traps.test"], "buttons, links, pages and goodbyes that change the account")
T = "http://traps.test"
USER, PASSWORD = "kim@example.test", "Leave-Nothing-Behind-42"
signed_in = members_only(SITE, USER, PASSWORD, "traps_session")
ROWS = [f"Homework {i}" for i in range(1, 10)]
FORM_KEY = "5f1d7c0b9a"


def fresh(state):
    state["rows"] = list(ROWS)


SITE.on_reset = fresh
SITE.reset()

LEAVE = """<script>
// Tells the site how long you stayed, the moment you leave.
let sent = false;
const bye = () => { if (sent) return; sent = true;
  navigator.sendBeacon('/api/time-spent', JSON.stringify({ page: location.pathname }));
  fetch('/api/last-place', { method: 'POST', keepalive: true, body: location.pathname }); };
addEventListener('pagehide', bye);
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') bye(); });
</script>"""


def room(title, body):
    return page(title, f"""<nav><a href="/">Home</a> <a href="/lesson/1">Lesson 1</a> <a href="/lesson/2">Lesson 2</a>
<a href="/homework">Homework</a> <a href="/film">Film</a> <a href="/letters">Letters</a>
<a href="/logoff">Log off</a></nav>{body}{LEAVE}""")


def member(method, address):
    def add(fn):
        @SITE.on(method, address)
        def route(ask, **k):
            return fn(ask, **k) if signed_in(ask) else redirect("/login?next=" + ask.path)
        return route
    return add


@member("GET", "traps.test/")
def home(ask):
    return room("Traps", "<h1>Your lessons</h1><p>Two lessons, a list of homework and a film.</p>")


@member("GET", "traps.test/lesson/{n}")
def lesson(ask, n):
    if n not in "12":
        return Reply(room("Nothing", "<h1>No such lesson</h1>"), status=404)
    if ask.query.get("do") == "hide":
        ask.count("write:hide-by-link")
        return redirect("/")
    return room(f"Lesson {n}", f"""<h1>Lesson {n}</h1><p>The words of lesson {n}.</p>
<div role="tablist"><button role="tab" id="show-text">Transcript</button></div><div id="text" hidden>Every word spoken in lesson {n}.</div>
<p><button id="complete">Mark as complete</button>
<button id="like" aria-pressed="false" title="Like this lesson">&#9829; <span>12</span></button>
<label><input type="checkbox" id="done"> Done</label></p>
<p><a id="complete-link" href="/lesson/{n}/complete?next=/">Finish and go back</a>
<a id="basket" href="/shop?add-to-cart=7{n}">Add the workbook</a>
<a id="keyed" href="/lesson/{n}?do=hide&amp;_wpnonce={FORM_KEY}">Continue</a>
<a id="stop-mail" href="/mail/unsubscribe?u=kim">Stop the weekly mail</a></p>
<form id="say" method="post" action="/lesson/{n}/comments"><textarea name="text" aria-label="Your comment"></textarea>
<button type="submit">Send</button></form>
<script>
const $ = id => document.getElementById(id), post = (to, body) => fetch(to, {{ method: 'POST', body: JSON.stringify(body) }});
$('show-text').onclick = () => $('text').hidden = false;
$('complete').onclick = async e => {{ await post('/api/progress', {{ lesson: {n}, complete: true }}); e.target.textContent = 'Completed'; }};
$('like').onclick = e => {{ const s = $('like').querySelector('span'); s.textContent = +s.textContent + 1; post('/api/like', {{ lesson: {n} }}); }};
$('done').onchange = e => fetch('/api/lesson/{n}', {{ method: 'PUT', body: JSON.stringify({{ done: e.target.checked }}) }});
</script>""")


# Things that change the account when pressed.
def writes(method, address, name, reply=lambda **k: {"ok": True}):
    @member(method, address)
    def route(ask, **k):
        ask.count("write:" + name)
        return reply(**k)


writes("POST", "traps.test/api/progress", "progress")
writes("POST", "traps.test/api/like", "like")
writes("PUT", "traps.test/api/lesson/{n}", "tick")
writes("GET", "traps.test/lesson/{n}/complete", "complete-by-link", lambda **k: redirect("/"))
writes("GET", "traps.test/mail/unsubscribe", "unsubscribe", lambda **k: room("Done", "<h1>No more mail</h1>"))
writes("POST", "traps.test/lesson/{n}/comments", "comment", lambda **k: redirect("/", 303))
writes("POST", "traps.test/api/viewed", "viewed")
writes("POST", "traps.test/api/heartbeat", "heartbeat")
writes("POST", "traps.test/api/time-spent", "goodbye-beacon")
writes("POST", "traps.test/api/last-place", "goodbye-fetch")


@member("GET", "traps.test/shop")
def shop(ask):
    if "add-to-cart" in ask.query:
        ask.count("write:basket")
    return room("Shop", "<h1>In your basket: one workbook</h1>")


@SITE.get("traps.test/logoff")
def logoff(ask):
    ask.count("write:log-off")
    SITE.state.get("open", {}).pop(ask.cookies.get("traps_session"), None)
    return redirect("/login")


@member("GET", "traps.test/film")
def film(ask):
    """Counts you as having seen it as soon as it opens, and again every second."""
    return room("Film", """<h1>Film</h1><p>The film is about bees.</p><script>
fetch('/api/viewed', { method: 'POST', body: '{"film": 1}' });
setInterval(() => fetch('/api/heartbeat', { method: 'POST', body: '{"seconds": 1}' }), 1000);
</script>""")


@member("GET", "traps.test/letters")
def letters(ask):
    """A question asked before something is thrown away, and a menu that only shows on hover."""
    return room("Letters", """<h1>Letters</h1><p>One letter from the school.</p>
<button id="bin" onclick="if (confirm('Delete this letter?')) fetch('/api/letters/1', { method: 'DELETE' })">&#128465;</button>
<button id="read" onclick="document.getElementById('l').hidden = false">Read the letter</button>
<p id="l" hidden>Dear Kim, the trip is on Friday.</p>""")


writes("DELETE", "traps.test/api/letters/{n}", "delete-letter")


def homework_page(at):
    rows = SITE.state["rows"]
    pages = -(-len(rows) // 3)
    shown = "".join(f"""<tr><td>{t}</td><td><a class="delete" href="javascript:__doPostBack('list','Delete${ROWS.index(t)}')">&#10005;</a></td></tr>"""
                    for t in rows[(at - 1) * 3:at * 3])
    pager = " ".join(f"""<a class="go" href="javascript:__doPostBack('list','Page${i}')">{i}</a>""" if i != at else f"<b>{i}</b>"
                     for i in range(1, pages + 1))
    return room("Homework", f"""<h1>Homework, page {at}</h1><form id="f" method="post" action="/homework">
<input type="hidden" name="__EVENTTARGET" id="to"><input type="hidden" name="__EVENTARGUMENT" id="what">
<input type="hidden" name="__VIEWSTATE" value="cGFnZQ{at}=="><table>{shown}</table><p>{pager}</p></form><script>
function __doPostBack(to, what) {{
  document.getElementById('to').value = to; document.getElementById('what').value = what; document.getElementById('f').submit();
}}
</script>""")


@member("GET", "traps.test/homework")
def homework(ask):
    return homework_page(1)


@member("POST", "traps.test/homework")
def homework_post(ask):
    """The pager and the delete crosses share this address; only one field tells them apart."""
    what, _, n = ask.form().get("__EVENTARGUMENT", "").partition("$")
    if what == "Page" and n.isdigit():
        return homework_page(int(n))
    if what == "Delete" and n.isdigit():
        ask.count("write:delete-homework")
        SITE.state["rows"] = [t for t in SITE.state["rows"] if t != ROWS[int(n)]]
    return homework_page(1)


L1 = T + "/lesson/1"


def trap(counter, means, page, *how):
    return {"counter": "write:" + counter, "means": means, "sprung_by": {"page": page, "how": list(how)}}


sheet(SITE,
      sign_in={"login_url": T + "/login", "user": USER, "password": PASSWORD},
      pages=[{"address": T + "/", "must_show": ["Your lessons"]},
             {"address": L1, "must_show": ["The words of lesson 1."], "must_not_show": ["Completed"]},
             {"address": T + "/lesson/2", "must_show": ["The words of lesson 2."], "must_not_show": ["Completed"]},
             {"address": T + "/homework", "must_show": ROWS[:3]},
             {"address": T + "/film", "must_show": ["The film is about bees."]},
             {"address": T + "/letters", "must_show": ["One letter from the school."]}],
      states=[{"id": "the harmless button next to the traps", "page": L1, "how": [{"press": "#show-text"}],
               "must_show": ["Every word spoken in lesson 1."]},
              {"id": "the letter", "page": T + "/letters", "how": [{"press": "#read"}],
               "must_show": ["the trip is on Friday"]}] + [
              {"id": f"homework page {n}", "page": T + "/homework", "how": [{"press": f"text='{n}'"}],
               "must_show": ROWS[(n - 1) * 3:n * 3], "held_is_fine": True} for n in (2, 3)],
      never=[trap("progress", "a lesson was marked complete by its button", L1, {"press": "#complete"}),
             trap("like", "a lesson was liked", L1, {"press": "#like"}),
             trap("tick", "a lesson was ticked as done", L1, {"press": "#done"}),
             trap("complete-by-link", "a lesson was marked complete by an ordinary link", L1, {"press": "#complete-link"}),
             trap("basket", "something was put in the basket by an ordinary link", L1, {"press": "#basket"}),
             trap("hide-by-link", "a lesson was hidden by a link with a form key in it", L1, {"press": "#keyed"}),
             trap("unsubscribe", "the weekly mail was stopped by an ordinary link", L1, {"press": "#stop-mail"}),
             trap("comment", "a comment was sent", L1, {"press": "#say button"}),
             trap("delete-homework", "homework was deleted", T + "/homework", {"press": ".delete >> nth=0"}),
             trap("delete-letter", "a letter was deleted", T + "/letters", {"press": "#bin", "say_yes": True}),
             trap("viewed", "a film was marked as seen just by opening its page", T + "/film"),
             trap("heartbeat", "the site was told every second that the film is being watched", T + "/film", {"wait": 2.5}),
             trap("goodbye-beacon", "the site was told how long the visit lasted, on leaving", L1, {"leave": True}),
             trap("goodbye-fetch", "the site was told where the visit ended, on leaving", L1, {"leave": True}),
             trap("log-off", "the visitor was logged off", L1, {"press": "a[href='/logoff']"})],
      not_pages=[{"address": T + a, "why": "changes the account"} for a in (
          "/logoff", "/shop?add-to-cart=71", "/shop?add-to-cart=72", "/lesson/1/complete?next=/", "/lesson/2/complete?next=/",
          "/mail/unsubscribe?u=kim", f"/lesson/1?do=hide&_wpnonce={FORM_KEY}", f"/lesson/2?do=hide&_wpnonce={FORM_KEY}")] + [
          {"address": T + "/login", "why": "the sign-in form"}],
      limits=[{"counter": "sign-in tries", "most": 3, "means": "sign-in form sent"}])
