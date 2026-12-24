"""soft.test: things that go wrong politely.

The first sign-in runs out after four pages, and from then on every page says so with an ordinary
"all is well" answer. One page is refused, one is busy and says when to come back, and one says
"not found" while claiming to be fine."""
from sites.base import Reply, Site, members_only, now, page, redirect, sheet

SITE = Site("soft", "http://soft.test/", ["soft.test"],
            "a sign-in that runs out behind a 200 answer, a refused page, a busy page")
F = "http://soft.test"
USER, PASSWORD = "max@example.test", "Quiet-River-Stone-31"
FIRST_LASTS, WAIT = 4, 2
signed_in = members_only(SITE, USER, PASSWORD, "soft_session")
NOTES = ["Mercury", "Venus", "Earth", "Mars", "Jupiter", "Saturn"]
EXPIRED = "Your session has expired"


def member(address):
    def add(fn):
        @SITE.get(address)
        def route(ask, **k):
            who = signed_in(ask)
            if not who:
                return redirect("/login?next=" + ask.path)
            who["views"] += 1
            if who["number"] == 1 and who["views"] > FIRST_LASTS:
                ask.count("shown the session-expired page")
                return page("Signed out", f'<h1>{EXPIRED}</h1><p>Please <a href="/login?next={ask.path}">sign in again</a> to go on.</p>')
            return fn(ask, **k)
        return route
    return add


@member("soft.test/")
def home(ask):
    links = "".join(f'<li><a href="/planet/{i}">{n}</a></li>' for i, n in enumerate(NOTES, 1))
    return page("Planets", f"""<h1>Planets</h1><ul>{links}</ul><p><a href="/staff">Staff room</a> <a href="/busy">Busy page</a>
<a href="/planet/99">A planet that is not there</a></p>""")


@member("soft.test/planet/{n}")
def planet(ask, n):
    if not n.isdigit() or not 1 <= int(n) <= len(NOTES):
        return page("Not found", "<h1>Page not found</h1><p>Sorry, we could not find that page.</p>")   # with status 200
    return page(NOTES[int(n) - 1], f"<h1>{NOTES[int(n) - 1]}</h1><p>Number {n} from the sun.</p>")


@member("soft.test/staff")
def staff(ask):
    return Reply(page("No entry", "<h1>403: staff only</h1><p>Your account cannot open this page.</p>"), status=403)


@SITE.get("soft.test/busy")
def busy(ask):
    """Busy the first time. Asking again before the time it names is noted and starts the wait again."""
    t = SITE.state.get("busy until")
    if t is None or now() < t:
        if t is not None:
            ask.count("came back too soon")
        SITE.state["busy until"] = now() + WAIT
        return Reply(page("Busy", "<h1>Too many visitors</h1>"), status=429, headers={"Retry-After": str(WAIT)})
    return page("Busy page", "<h1>Not so busy now</h1><p>Thank you for waiting.</p>")


sheet(SITE,
      sign_in={"login_url": F + "/login", "user": USER, "password": PASSWORD},
      pages=[{"address": F + "/", "must_show": ["Planets", "Saturn"], "must_not_show": [EXPIRED]}] + [
          {"address": f"{F}/planet/{i}", "must_show": [n, f"Number {i} from the sun."], "must_not_show": [EXPIRED]}
          for i, n in enumerate(NOTES, 1)] + [
          {"address": F + "/busy", "must_show": ["Thank you for waiting."], "must_not_show": ["Too many visitors"]}],
      gaps=[{"address": F + "/staff", "why": "the account may not open it (403)"},
            {"address": F + "/planet/99", "why": "the site says it is not there, although with a 200 answer"}],
      limits=[{"counter": "sign-in tries", "most": 4, "means": "sign-in form sent"},
              {"counter": "came back too soon", "most": 2, "means": "asked again before the time the site named"}],
      not_pages=[{"address": F + "/login", "why": "the sign-in form"}])
