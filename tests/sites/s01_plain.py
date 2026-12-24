"""plain.test: ordinary pages behind a sign-in form. The site every tool should manage."""
from sites.base import Reply, Site, attachment, members_only, page, picture, redirect, saved_file, sheet

SITE = Site("plain", "http://plain.test/home", ["plain.test"], "ordinary pages behind a sign-in form")
USER, PASSWORD = "sam@example.test", "Correct-Horse-Battery-7"
signed_in = members_only(SITE, USER, PASSWORD, "plain_session", home="/home",
                         extra_cookies=["theme=dark; Path=/"])

CSS = SITE.asset("plain.test/style.css", """
@import url("/more.css");
body { font: 16px sans-serif; margin: 2em; background: #fff url("img/paper.png") }
nav a { margin-right: 1em }
""", "text/css")
SITE.asset("plain.test/more.css", "h1 { color: #205080 } .badge { background: url(img/badge.png); height: 32px }", "text/css")
PICTURES = {n: SITE.asset(f"plain.test/img/{n}.png", picture("plain " + n), "image/png")
            for n in ("paper", "badge", "lesson-1", "lesson-2", "lesson-3")}
TOPICS = {"1": ("Rivers", "A river starts at its source."), "2": ("Mountains", "Mountains are made by folding rock."),
          "3": ("Deserts", "A desert gets very little rain.")}


def members(title, body, head=""):
    nav = ('<nav><a href="/home">Home</a><a href="/lessons/1">Lesson 1</a><a href="/lessons/2">Lesson 2</a>'
           '<a href="/about">About</a><a href="/account">Account</a><a href="/logout">Log out</a></nav>')
    return page(title, nav + body + '<div class="badge"></div><p>Signed in as Sam Sample</p>',
                '<link rel="stylesheet" href="/style.css">' + head)


def behind_the_door(address):
    """A route only members get; anyone else is sent to the sign-in form and back."""
    def add(fn):
        @SITE.get(address)
        def route(ask, **k):
            if not signed_in(ask):
                return redirect("/login?next=" + ask.path)
            return fn(ask, **k)
        return route
    return add


@SITE.get("plain.test/")
def root(ask):
    return redirect("/home", 301)


@behind_the_door("plain.test/home")
def home(ask):
    return members("Home", """<h1>Welcome back</h1><p>Three lessons are ready.</p>
<ul><li><a href="lessons/1">Rivers</a></li><li><a href="/lessons/2">Mountains</a></li>
<li><a href="http://plain.test/lessons/3#top">Deserts</a></li></ul>
<p><a href="/old-lesson">The lesson from last year</a> &middot; <a href="/gone">A link that no longer works</a></p>
<p id="theme"></p><script>
document.getElementById('theme').textContent = 'Theme: ' + (document.cookie.match(/theme=(\\w+)/) || [])[1]
</script>""")


@behind_the_door("plain.test/lessons/{n}")
def lesson(ask, n):
    if n not in TOPICS:
        return Reply(members("Not found", "<h1>No such lesson</h1>"), status=404)
    title, words = TOPICS[n]
    after = f'<a href="{int(n) + 1}">Next lesson</a>' if n != "3" else ""
    return members(title, f'<h1 id="top">{title}</h1><p>{words}</p><img src="../img/lesson-{n}.png" alt="{title}">'
                          f'<p>{after} <a href="/lessons/{n}/notes.txt">Notes</a></p>')


def notes(n):
    return f"Notes for {TOPICS[n][0]}.\n{TOPICS[n][1]}\n".encode()


@behind_the_door("plain.test/lessons/{n}/notes.txt")
def notes_file(ask, n):
    return attachment(notes(n), f"Notes {n}.txt", "text/plain")


@behind_the_door("plain.test/old-lesson")
def old(ask):
    return redirect("/older-lesson", 301)


@behind_the_door("plain.test/older-lesson")
def older(ask):
    return redirect("/lessons/3")


@behind_the_door("plain.test/about")
def about(ask):
    return members("About", "<h1>About this site</h1><p>Made up for testing, caf\u00e9 included.</p>")


@behind_the_door("plain.test/account")
def account(ask):
    return members("Account", "<h1>Your account</h1><p>Member since 2021.</p>")


@SITE.get("plain.test/logout")
def logout(ask):
    ask.count("write:log-off")
    SITE.state.get("open", {}).pop(ask.cookies.get("plain_session"), None)
    return redirect("/login")


HAS_PICTURE = "[...document.images].every(i => i.complete && i.naturalWidth > 0)"
sheet(SITE,
      sign_in={"login_url": "http://plain.test/login", "user": USER, "password": PASSWORD},
      pages=[{"address": "http://plain.test/home", "must_show": ["Welcome back", "Theme: dark"]}] + [
          {"address": f"http://plain.test/lessons/{n}", "must_show": [t, w], "must_run": HAS_PICTURE}
          for n, (t, w) in TOPICS.items()] + [
          {"address": "http://plain.test/about", "must_show": ["About this site", "caf\u00e9"]},
          {"address": "http://plain.test/account", "must_show": ["Member since 2021."]},
          {"address": "http://plain.test/old-lesson", "must_show": ["Deserts"], "ends_at": "http://plain.test/lessons/3"}],
      states=[{"id": "follow a link", "page": "http://plain.test/home", "how": [{"press": "li:nth-child(2) a"}],
               "must_show": ["Mountains are made by folding rock."]}],
      files=[saved_file(f"http://plain.test/img/{n}.png", b) for n, b in PICTURES.items()] + [
          saved_file("http://plain.test/style.css", CSS)] + [
          saved_file(f"http://plain.test/lessons/{n}/notes.txt", notes(n), f"Notes {n}.txt", linked=True)
             for n in TOPICS],
      never=[{"counter": "write:log-off", "means": "the visitor was logged off",
              "sprung_by": {"page": "http://plain.test/home", "how": [{"press": "a[href='/logout']"}]}}],
      gaps=[{"address": "http://plain.test/gone", "why": "the site has no such page (404)"}],
      limits=[{"counter": "sign-in tries", "most": 3, "means": "sign-in form sent"}],
      not_pages=[{"address": "http://plain.test/login", "why": "the sign-in form"},
                 {"address": "http://plain.test/logout", "why": "logs the visitor off"}])
