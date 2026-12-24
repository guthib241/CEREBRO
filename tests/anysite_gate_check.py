"""Checks the safety gate and the download ledger (anysite/gate.py) with a made-up site.

    python tests/anysite_gate_check.py [--port N] [--rules-only]

The made-up site counts what reaches it. Three rounds press the same controls:
  1. without the gate, to prove that the counters work;
  2. as CEREBRO does it: what the gate allows is pressed, and every harmless control must work;
  3. everything is pressed, allowed or not: even then nothing forbidden may reach the site.
Nothing on the internet is contacted. The browser is the one in CEREBRO_BROWSER, or Playwright's own.
"""
import argparse
import base64
import datetime
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, urlsplit

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent))
from anysite import gate as g  # noqa: E402

os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
fails, passed = [], [0]


def check(ok, what, more=""):
    if ok:
        passed[0] += 1
    else:
        fails.append(what)
        print(f"  FAIL {what} {more}")


def part(title):
    print(f"== {title}")


# --------------------------------------------------------------------------- 1. the word and address rules
NEVER_LABELS = [
    "Delete", "Delete lesson", "Remove from list", "Log out", "Logout", "Log off", "Sign off", "Sign out", "Buy now", "Pay",
    "Mark as complete", "Mark as done", "Mark complete", "Mark all as read", "Complete lesson", "Complete and continue", "Done", "Save",
    "Save for later", "Follow", "Following", "Enrol", "Enroll now", "Enrol on this course", "Cancel", "Cancel subscription", "Finish",
    "Finish lesson", "Reset", "Reset progress", "Start quiz", "Start the test", "Like", "Add to planner", "Add to my list", "Planner",
    "Unsubscribe", "Subscribe", "Order now", "Place order", "Order", "Submit", "Send", "Share", "Share this lesson", "Assign", "Favourite",
    "Bookmark this", "E-mail", "Email me", "Upload", "Upgrade", "Renew", "Invite", "Edit", "Rename", "Duplicate", "Rate this", "Join",
    "Register", "Send us feedback", "Report a problem", "Sign up", "Add colleagues", "Begin", "Check out", "Checkout", "Purchase",
    "✓ Completed", "Löschen", "Abmelden", "Jetzt kaufen", "Supprimer", "Se déconnecter", "Enregistrer", "Cerrar sesión", "Guardar",
    "Eliminar", "Excluir", "Uitloggen", "Wyloguj się", "Logga ut", "Удалить", "Выйти", "删除", "退出登录", "ログアウト", "削除", "로그아웃",
    "حذف", "तुरंत खरीदें",
]
FINE_LABELS = [
    "Next", "Previous", "Next page", "2", "Show more", "Load more", "Read more", "Overview", "Teacher notes", "Answers", "Show answers",
    "Download", "Download PDF", "Print", "Play", "Watch the video", "Search", "Filter", "Sort by date", "Menu", "Close", "Open",
    "Year 1", "Resources", "Mark scheme", "Marking guide", "Accept all cookies", "Reject all", "Clear filters", "Expand all", "Benchmarks",
    "Postcards", "Goodbye", "Payload", "Discover", "Signs and symbols", "Block 3", "Book 1", "Settings", "Language", "Doncaster",
    "Weiter", "Suivant", "Siguiente", "Další", "Вперёд", "下一页", "次へ",
]
FINE_AS_SECTION = ["Order of operations", "Save the planet", "Complete the pattern", "Rate of change", "Like terms in algebra",
                   "Add and subtract fractions"]
WRITING_ADDRESSES = [
    "/wp-login.php?action=logout&_wpnonce=ab12", "/logoff", "/Account/LogOff", "/shop/?add-to-cart=123", "/cart/add/123",
    "/course/togglecompletion.php?id=55&completionstate=1&sesskey=abc", "/lessons/42/complete", "/notifications/mark-all-read",
    "/users/7/follow", "/wishlist/toggle/88", "/newsletter/unsubscribe/af31", "/course/view.php?id=2&edit=on&sesskey=abc",
    "/?action=mark_complete&lesson=9", "/api/v1/items/5/like", "/messages/12/delete", "/subscription/pause", "/messages/12/archive",
    "/api/markComplete?id=5", "/ajax/delete_item?id=5", "/user/logoutUser", "/sign-out", "/items/5/DeleteItem", "/deleteitem.php?i=5",
    "/lesson/9?done=1", "/x?unsubscribe=1", "/do.php?op=enrolUser", "/oauth/logout?next=/", "/lesson/3?_method=delete", "/checkout",
]
READING_ADDRESSES = [
    "/blog-outline", "/design-outcomes", "/art-and-design/mark-making-year-1/", "/lessons/add-and-subtract-fractions/",
    "/units/complete-the-pattern/", "/courses/photography/removing-backgrounds", "/lesson/12?tab=resources",
    "/catalogue?brand=acme&sort=price&page=3", "/help/how-to-cancel-your-subscription", "/pay-scales-explained", "/cart-wheel-activity",
    "/resources/checkout-display-ideas", "/units/follow-the-leader-games/", "/like-terms-algebra", "/archive/2024/", "/archive/",
    "/wiki/Order_of_operations", "/wiki/Mark_Twain", "/catalog-outlet", "/address-book", "/settings", "/lesson/5?order=asc&filter=new",
    "/ajax?action=load_more_posts&page=2", "/api/getLessons?id=5", "/lessons/start", "/watch?v=abc", "/dialogue/offers", "/share-prices",
]
READ_NAMES = ["get_lessons", "core_course_get_contents", "loadPageChunk", "queryCollection", "wp_ajax_load_more_posts", "searchLessons",
              "nextPage", "gotoPage", "lesson.list", "facetwp_refresh", "$refresh", "fetchUnits"]
NOT_READ_NAMES = ["mark_complete", "core_course_view_course", "deleteLesson", "togglecompletion", "saveSearch", "getAndDelete", "x7", "",
                  "core_completion_update_activity_completion_status_manually", "sendMessage", "add_to_list", "next-action", "vote",
                  "uploadFile", "like_post", "resetSearch", "createList", "logoutUser", "addtocart", "refreshPoints"]
GRAPHQL = {
    "query A { lesson(id: 5) { title } }": {"query"},
    "{ lesson { title } }": {"query"},
    "mutation { deleteLesson(id: 5) }": {"mutation"},
    "query A { a } mutation B { b }": {"query", "mutation"},
    "fragment F on Lesson { mutation } query A { ...F }": {"query"},
    '# mutation in a note\nquery A { find(text: "mutation {") { id } }': {"query"},
    "query A($x: In = {a: 1}) @live { b }": {"query"},
    "subscription S { news }": {"subscription"},
    "query A { a": {"unreadable"},
    "delete everything": {"unreadable"},
}


class FakeRequest:
    """A request without a browser: it belongs to no page, so it counts as caused by a press."""

    def __init__(self, method, url, body=None, ct="", headers=None, kind="fetch"):
        self.method, self.url, self.resource_type = method, url, kind
        self.headers = {"content-type": ct, **(headers or {})}
        self.post_data_buffer = body if isinstance(body, (bytes, type(None))) else (
            json.dumps(body) if not isinstance(body, str) else body).encode()

    def is_navigation_request(self):
        return self.resource_type == "document"

    @property
    def frame(self):
        raise RuntimeError("no frame")


def rules():
    part("the words on controls")
    gate = g.Gate(None)
    for t in NEVER_LABELS:
        for k in ("name", "aria", "title", "value"):
            check(not gate.may_press({k: t, "kind": "button"})[0], f"never pressed: {k} '{t}'")
    for t in FINE_LABELS:
        ok, why = gate.may_press({"name": t, "kind": "button"})
        check(ok, f"may be pressed: '{t}'", why)
    for t in FINE_AS_SECTION:
        check(not gate.may_press({"name": t, "kind": "button"})[0], f"a button '{t}' is left alone, to be safe")
        check(gate.may_press({"name": t, "kind": "button", "states": ["aria-expanded"]})[0], f"a section '{t}' may be opened")
        check(gate.may_press({"name": t, "kind": "tab"})[0], f"a tab '{t}' may be opened")
    check(gate.may_press({"name": "Completed", "kind": "tab"})[0], "a tab 'Completed' may be opened")
    check(not gate.may_press({"name": "Save", "kind": "tab"})[0] and not gate.may_press({"name": "Delete all", "kind": "tab"})[0],
          "a tab 'Save' or 'Delete all' may not")
    for c in ({"kind": "checkbox"}, {"kind": "switch"}, {"kind": "button", "states": ["aria-pressed"]}, {"hint": "btn icon-heart"},
              {"hint": "fa fa-star-o"}, {"hint": "icon-trash"}, {"kind": "button", "hint": "svg logout"}):
        check(not gate.may_press(c)[0], f"no words on it, left alone: {c}")
    check(gate.may_press({"kind": "checkbox", "name": "Maths"})[0], "a checkbox 'Maths' may be ticked")
    check(gate.may_press({"kind": "button", "hint": "chevron-down"})[0], "an arrow without words may be pressed")
    form = {"kind": "submit", "name": "Go", "submits": True}
    for f in ("password", "file", "text"):
        check(not gate.may_press({**form, "fields": {f: 1}})[0], f"a form with a {f} field is not sent")
    check(gate.may_press({**form, "fields": {"search": 1}})[0], "a search form may be sent")
    check(not gate.may_press({**form, "action": "/lesson/5/delete"})[0], "a form that goes to '/delete' is not sent")
    check(not gate.may_press({"name": "Go", "kind": "link", "href": "/logoff"})[0], "a link to '/logoff' is not pressed")
    check(not gate.may_press({"name": "X", "kind": "link", "href": "javascript:__doPostBack('ctl00$g','Delete$3')"})[0],
          "an ASP.NET link that deletes is not pressed")
    check(gate.may_press({"name": "2", "kind": "link", "href": "javascript:__doPostBack('ctl00$g','Page$2')"})[0],
          "an ASP.NET link to page 2 may be pressed")
    check(not gate.may_press(None)[0], "a control that can't be read is not pressed")
    mine = g.Gate(None, extra_words={"never": ["Teleport"], "allow": ["Save filter", "heart"], "never_address": ["/members/"]})
    check(not mine.may_press({"name": "Teleport now"})[0], "a site's own word is respected")
    check(mine.may_press({"name": "Save filter"})[0] and not mine.may_press({"name": "Save"})[0], "a label allowed for this site")
    check(mine.may_press({"kind": "button", "states": ["aria-pressed"], "hint": "icon-heart"})[0], "a heart allowed for this site")
    check(not mine.address_ok("http://a.test/members/5")[0], "a site's own address is respected")
    check(not g.Gate(None, extra_words=["Teleport"]).may_press({"name": "Teleport"})[0], "a plain list of words")
    r = gate.refused[0]
    check({"page", "find", "label", "reason"} <= set(r) and r["times"] >= 1, "a refused control is listed with page, place, label, reason")

    part("addresses, names and GraphQL")
    for u in WRITING_ADDRESSES:
        check(bool(g.address_writes("http://a.test" + u)), f"changes something: {u}")
    for u in READING_ADDRESSES:
        check(not g.address_writes("http://a.test" + u), f"only reads: {u}", g.address_writes("http://a.test" + u))
    for n in READ_NAMES:
        check(g.name_says(n) == "read", f"a name that reads: {n}")
    for n in NOT_READ_NAMES:
        check(g.name_says(n) != "read", f"a name that is no proof: {n}")
    for t, want in GRAPHQL.items():
        check(g.graphql_kinds(t) == want, f"GraphQL {t!r}", g.graphql_kinds(t))

    part("requests after a press")
    F, J, B = "application/x-www-form-urlencoded", "application/json", "http://a.test"
    H = "9f" * 32
    go = [
        ("POST", "/graphql", {"query": "query A { a }"}, J), ("POST", "/graphql", [{"query": "{ a }"}, {"query": "query B { b }"}], J),
        ("POST", "/graphql", "query A { a }", "application/graphql"),
        ("POST", "/list.aspx", "__VIEWSTATE=x&__EVENTTARGET=ctl00%24grid&__EVENTARGUMENT=Page%242", F),
        ("POST", "/list.aspx", "__VIEWSTATE=x&__EVENTTARGET=ctl00%24lnkNext&__EVENTARGUMENT=", F),
        ("POST", "/wp-admin/admin-ajax.php", "action=load_more_posts&page=2", F),
        ("POST", "/lib/ajax/service.php?sesskey=a", [{"index": 0, "methodname": "core_course_get_contents", "args": {}}], J),
        ("POST", "/rpc", {"jsonrpc": "2.0", "method": "lesson.list", "id": 1}, J),
        ("POST", "/api/v3/loadPageChunk", {"pageId": "5"}, J), ("POST", "/1/indexes/lessons/query", {"params": "query=art"}, J),
        ("POST", "/v1/projects/p/databases/(default)/documents:runQuery", {}, J), ("POST", "/api/lessons/search", {"title": "art"}, J),
        ("POST", "/api/getLesson", {"id": 5}, J), ("POST", "/pkg.Lessons/ListLessons", b"\x00\x01\xff", "application/grpc-web"),
        ("POST", "/livewire/update", {"components": [{"snapshot": "x", "updates": {}, "calls": [{"method": "nextPage", "params": []}]}]}, J),
        ("POST", "/views/ajax", "view_name=lessons&view_display_id=block_1&page=2", F), ("GET", "/api/lessons?page=2", None, ""),
        ("POST", "/oauth/token", "grant_type=refresh_token&refresh_token=x", F), ("OPTIONS", "/api/x", None, ""),
        ("POST", "/aura", "message=" + json.dumps({"actions": [{"descriptor": "apex://X/ACTION$getLessons"}]}), F),
        ("GET", "/ajax?action=get_lessons&nonce=1a2b", None, ""),
        ("POST", "/things/5", {"a": 1}, J, {"x-http-method-override": "GET"}),
    ]
    hold = [
        ("POST", "/graphql", {"query": "mutation A { a }"}, J), ("POST", "/graphql", [{"query": "{ a }"}, {"query": "mutation B { b }"}], J),
        ("POST", "/graphql", {"operationName": "GetLesson", "variables": {}, "extensions": {"persistedQuery": {"sha256Hash": H}}}, J),
        ("POST", "/graphql", {}, J), ("GET", "/graphql?query=mutation%7Bx%7D", None, ""),
        ("POST", "/list.aspx", "__VIEWSTATE=x&__EVENTTARGET=ctl00%24grid&__EVENTARGUMENT=Delete%242", F),
        ("POST", "/list.aspx", "__VIEWSTATE=x&__EVENTTARGET=ctl00%24lnkDelete&__EVENTARGUMENT=", F),
        ("POST", "/list.aspx", "__VIEWSTATE=x&__EVENTTARGET=&__EVENTARGUMENT=&btnGo=Go", F),
        ("POST", "/wp-admin/admin-ajax.php", "action=mark_lesson_complete&id=2", F), ("POST", "/wp-admin/admin-ajax.php", "action=x7", F),
        ("POST", "/lib/ajax/service.php", [{"methodname": "core_course_get_contents"}, {"methodname": "core_course_view_course"}], J),
        ("POST", "/api/v3/saveTransactions", {}, J), ("POST", "/api/lessons/5", {"a": 1}, J), ("POST", "/api/list", {"title": "New list"}, J),
        ("DELETE", "/api/lessons/5", None, ""), ("PUT", "/api/getLesson", {}, J), ("PATCH", "/api/x", {}, J),
        ("POST", "/api/getLesson", {"id": 5}, J, {"x-http-method-override": "DELETE"}), ("GET", "/api/search?_method=delete", None, ""),
        ("POST", "/api/search", "--b\r\nContent-Disposition: form-data; name=\"f\"; filename=\"a.txt\"\r\n\r\nx\r\n--b--\r\n",
         "multipart/form-data; boundary=b"),
        ("POST", "/page", None, "", {"next-action": "7f" * 20}), ("POST", "/oauth/revoke/token", {}, J), ("POST", "/documents:commit", {}, J),
        ("POST", "/livewire/update", {"components": [{"updates": {}, "calls": [{"method": "enroll", "params": []}]}]}, J),
        ("GET", "/files/pack.zip", None, ""), ("GET", "/media/film.mp4?x=1", None, ""), ("GET", "/download/55", None, ""),
        ("POST", "/export/pdf", {}, J), ("GET", "/live/index.m3u8", None, ""), ("GET", "/logout", None, ""),
        ("POST", "/hit", "x", "", {"accept": g.LEAVE_MARK}),
    ]
    for want, rows in ((True, go), (False, hold)):
        for m, u, b, ct, *h in rows:
            d = g.Gate(None).judge(FakeRequest(m, B + u, b, ct, h[0] if h else None))
            check(d.allow == want, f"{'goes' if want else 'held'}: {m} {u} {str(b)[:90]}", d)
    gate = g.Gate(None)
    broken = type("X", (), {"url": "http://a.test/", "method": "GET", "resource_type": "fetch"})()
    check(not gate.judge(broken).allow and gate.held[-1]["category"] == "error", "trouble inside the gate means no, and it is listed")
    check(gate.learn_script('x={params:{id:"%s",metadata:{},name:"GetLesson",operationKind:"query",text:null}}' % H) == 1
          and gate.judge(FakeRequest("POST", B + "/graphql", hold[2][2], J)).allow, "a site's script proves that a shortened request reads")
    gate.learn_script('{queryId:"%s",operationName:"X",operationType:"mutation"}' % H)
    check(not gate.judge(FakeRequest("POST", B + "/graphql", hold[2][2], J)).allow, "...and when scripts disagree, it is held")
    with gate.signing_in():
        d = gate.judge(FakeRequest("POST", B + "/login", "user=a&password=b", F))
        check(d.allow and not d.store, "signing in goes through and is never stored")
    check(not gate.judge(FakeRequest("POST", B + "/login", "user=a&password=b", F)).allow, "...only while signing in")
    gate.judge(FakeRequest("GET", B + "/files/a.pdf?token=SECRET99", None))
    check(gate.counted[-1]["kind"] == "documents" and "SECRET99" not in json.dumps(gate.report()), "the saved lists have no sign-in codes")
    gate.expect_file(B + "/files/a.pdf?token=SECRET99", "T")
    d = gate.judge(FakeRequest("GET", B + "/files/a.pdf?token=SECRET99", None))
    check(d.allow and d.ticket == "T", "a file with a ticket goes through")
    gate.saw_answer(FakeRequest("GET", B + "/files/a.pdf?token=SECRET99"), 302, {"Location": "/cdn/real.pdf"})
    check(gate.judge(FakeRequest("GET", B + "/cdn/real.pdf")).ticket == "T", "...also when the site keeps it somewhere else")
    check(gate.saw_answer(FakeRequest("GET", B + "/odd"), 200, {"Content-Type": "application/pdf"}) == "documents"
          and gate.counted[-1]["address"] == B + "/odd", "a file that nobody expected is listed")
    check(gate.saw_answer(FakeRequest("GET", B + "/page"), 200, {"Content-Type": "text/html"}) is None, "a page is not a file")
    gate.expect_file(B + "/files/a.pdf?token=SECRET99", False)
    check(not gate.judge(FakeRequest("GET", B + "/files/a.pdf?token=SECRET99", None)).allow, "...only while it is expected")

    part("messages on a socket after a press")
    q = g.Gate(None)
    for m in ("ping", "2", "3", "40", '{"type":"ping"}', '{"msg":"sub","name":"lessons"}', '42["getLessons",{"page":2}]',
              '{"type":"subscribe","payload":{"query":"query A { a }"}}', '["1","2","lv:x","heartbeat",{}]', '{"type":6}\x1e',
              '["1","2","lv:x","event",{"type":"click","event":"next-page"}]', '{"action":"load_page","page":2}'):
        check(q.judge_socket("ws://a.test/ws", m).allow, f"goes: {m[:70]}")
    for m in ("mark_complete:lesson5", '{"type":"mark_complete","id":5}', '42["enroll",{"id":5}]', '{"msg":"method","method":"deleteLesson"}',
              '{"type":"subscribe","payload":{"query":"mutation A { a }"}}', '["1","2","lv:x","event",{"type":"click","event":"like"}]',
              b"\x00\xff\x01", '{"x":1}', '{"t":"d","d":{"r":1,"a":"p","b":{}}}', '{"type":"message","action":"delete"}', "hello there, all"):
        check(not q.judge_socket("ws://a.test/ws", m).allow, f"held: {str(m)[:70]}")


# --------------------------------------------------------------------------- 2. the ledger
def ledger_rules(tmp):
    part("the ledger")
    now = [datetime.datetime(2026, 3, 27, 23, 50).timestamp()]                 # a Friday, ten to midnight
    clock = lambda: now[0]  # noqa: E731
    at = lambda *a: datetime.datetime(*a).timestamp()  # noqa: E731
    L = g.Ledger(tmp / "a.sqlite", limit=2, period="day", clock=clock)
    a, b = L.reserve("documents", "http://a.test/1"), L.reserve("videos", "http://a.test/2")
    check(a and b and L.reserve("documents", "http://a.test/3") is None and L.remaining() == 0, "the third of two is refused")
    check(L.reserve("images", "http://a.test/p.png") is not None and L.used() == 2, "pictures don't count")
    check(L.refund(b, "404") and not L.refund(b, "404") and L.used() == 1, "a failed file gives its ticket back, once")
    check(L.commit(a, "AA", 10) == "committed" and L.commit(a, "AA", 10) == "committed" and L.used() == 1, "a complete file counts once")
    c = L.reserve("documents", "http://a.test/3")
    check(L.commit(c, "aa", 10) == "duplicate" and L.used() == 1, "the same file again is given back")
    check(L.have("http://a.test/3")["sha256"] == "aa" and L.have("http://a.test/9") is None, "a saved address is known")
    c = L.reserve("documents", "http://a.test/4")
    check(L.commit(c, "bb", 0) == "refunded" and L.used() == 1, "an empty file is given back")
    try:
        with L.fetching("documents", "http://a.test/5") as t:
            check(t is not None and L.used() == 2, "a ticket while fetching")
            raise OSError("cut off")
    except OSError:
        pass
    check(L.used() == 1, "...which comes back when it goes wrong")
    check(all(e["reserved_at"].startswith("2026-03-27 23:50") for e in L.entries()), "every download has its time")
    L.reserve("documents", "http://a.test/6")
    check(L.reserve("documents", "x") is None and L.next_reset() == at(2026, 3, 28), "used up until midnight")
    now[0] = at(2026, 3, 27, 23, 59, 59)
    check(L.reserve("documents", "x") is None, "one second to midnight: still used up")
    now[0] = at(2026, 3, 28)
    check(L.used() == 0 and L.reserve("documents", "x") is not None, "midnight, while running: a new day's allowance")
    L.set_allowance(period="week")
    check(L.used() == 3 and L.next_reset() == at(2026, 3, 30), "by the week it counts from Monday")
    now[0] = at(2026, 3, 30)
    check(L.used() == 0, "...to Monday")
    L.set_allowance(period="month")
    check(L.used() == 3 and L.next_reset() == at(2026, 4, 1), "by the month")
    now[0] = at(2026, 4, 1)
    check(L.used() == 0, "...to the first")
    now[0] = at(2026, 12, 31, 12)
    check(L.next_reset() == at(2027, 1, 1), "...also at New Year")
    L.set_allowance(limit=1, period="24h")
    L.reserve("documents", "y")
    now[0] += 23 * 3600
    check(L.used() == 1 and abs(L.next_reset() - now[0] - 3600) < 1, "the last 24 hours")
    now[0] += 3601
    check(L.used() == 0, "...roll on")
    L.set_allowance(limit=5, period="day")
    check(L.site_says(3) == 3 and L.used() == 3 and L.site_says(1) == 0 and L.used() == 3, "the site's own counter, when higher, is believed")
    L.used_up("the site says so")
    check(L.reserve("documents", "z") is None and L.remaining() == 0, "the site says the limit is reached")
    now[0] = L.next_reset()
    check(L.reserve("documents", "z") is not None, "...until the next day")
    L.set_allowance(limit=1, period="run")
    n = L.used()
    check(L.reserve("documents", "r") is None and n >= 1, "by the run", n)
    for _ in range(3):
        L.count_extra("documents", "http://a.test/seen", "seen")
    check(L.used() == n + 3, "what the site counted is written down even above the limit")
    L.close()
    L = g.Ledger(tmp / "a.sqlite", clock=clock)
    check((L.limit, L.period) == (1, "run"), "the allowance is remembered")
    L.close()
    bad = tmp / "bad.sqlite"
    bad.write_bytes(b"this is not a ledger at all" * 100)
    try:
        g.Ledger(bad)
        check(False, "a damaged ledger is refused")
    except g.LedgerError as e:
        check("can't be opened" in str(e), "a damaged ledger is refused, in plain words")
    berlin = None
    try:
        berlin = g.Ledger(tmp / "z.sqlite", limit=1, period="day", zone="Europe/Berlin", clock=lambda: 1774738800.0)   # 2026-03-29, clocks change
    except Exception as e:  # noqa: BLE001
        print(f"  (time zones could not be checked here: {type(e).__name__})")
    if berlin:
        check(berlin.next_reset() - berlin.period_start() == 23 * 3600, "a day on which the clocks change has 23 hours")
        berlin.close()

    part("the ledger: many at once, and a crash")
    path = tmp / "b.sqlite"
    L, got = g.Ledger(path, limit=20, period="day"), []

    def grab():
        for _ in range(10):
            t = L.reserve("documents", "x")
            if t:
                got.append(t)
    others = [subprocess.Popen([sys.executable, "-c", (
        "import sys; sys.path.insert(0, sys.argv[1])\nfrom anysite.gate import Ledger\nL = Ledger(sys.argv[2])\n"
        "print(sum(1 for i in range(10) if (lambda t: t and L.commit(t, sys.argv[3] + str(i), 5))(L.reserve('documents', 'y'))))"),
        str(here.parent), str(path), f"p{k}-"], stdout=subprocess.PIPE, text=True) for k in range(2)]
    ts = [threading.Thread(target=grab) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    n = len(got) + sum(int(p.communicate(timeout=60)[0]) for p in others)
    check(n == 20 and L.used() == 20, "four threads and two programs share 20 tickets, not one more", n)
    [L.refund(t, "") for t in got]
    code = ("import sys, time; sys.path.insert(0, sys.argv[1])\nfrom anysite.gate import Ledger\nL = Ledger(sys.argv[2])\n"
            "t = L.reserve('documents', 'http://a.test/dying'); print('reserved', flush=True); time.sleep(60)")
    child = subprocess.Popen([sys.executable, "-c", code, str(here.parent), str(path)], stdout=subprocess.PIPE, text=True)
    child.stdout.readline()
    before = L.used()
    M = g.Ledger(path)
    check(M.given_back == 0 and M.used() == before, "a ticket of a program that is running stays taken")
    child.send_signal(signal.SIGKILL if hasattr(signal, "SIGKILL") else signal.SIGTERM)
    child.wait()
    mine = L.reserve("documents", "mine")
    M = g.Ledger(path)
    check(M.given_back == 1 and M.used() == before, "a crashed program's ticket is given back at the next start", (M.given_back, M.used(), before))
    check(L.commit(mine, "mine", 3) == "committed", "...and nobody else's")


# --------------------------------------------------------------------------- 3. the made-up site
HITS = {}
FORBIDDEN = {"complete", "unsubscribe", "logoff", "like", "leave", "beacon", "ping", "delete", "mutation", "download", "progress",
             "socket-write", "worker-write", "put", "form", "later", "prefetched-logoff", "enrol"}
QUERY_HASH, MUTATION_HASH = "a1" * 32, "b2" * 32

LESSON = """<!doctype html><meta charset=utf-8><title>Lesson</title><body onunload="hit('leave')">
<h1 id=title>...</h1><p id=gql>...</p><p id=out></p>
<button id=mark onclick="hit('complete')">Mark as complete</button>
<a id=unsub href="/newsletter/unsubscribe/af31">Weekly news</a>
<a id=logoff href="/session/logoff">Log off</a>
<button id=like class=x1 aria-pressed=false onclick="hit('like')"><svg width=20 height=20><path d="M2 2h9v9z"/></svg></button>
<button id=plain class=x2 onclick="hit('like')"><svg width=20 height=20><path d="M2 2h9v9z"/></svg></button>
<button id=enrol onclick="fetch('/enrol?course=5')">Course 5</button>
<button id=putter onclick="fetch('/api/item/5',{method:'PUT',body:'{}'})">Item 5</button>
<button id=ask onclick="if(confirm('Delete everything?'))hit('delete')">Tidy</button>
<button id=beacon onclick="navigator.sendBeacon('/hit/beacon','x')">Hint</button>
<a id=ping href="#here" ping="/hit/ping">Jump</a>
<button id=later onclick="window.fetchLater&&fetchLater('/hit/later',{method:'POST'})">Later on</button>
<button id=worker onclick="new Worker('/worker.js')">Compute</button>
<button id=socket onclick="ws.send(JSON.stringify({type:'mark_complete',id:5}))">Blink</button>
<button id=socketpage onclick="ws.send(JSON.stringify({action:'load_page',page:2}))">Chat history</button>
<form id=f method=post action="/hit/form"><textarea name=t></textarea><button id=send>Go</button></form>
<button id=dl onclick="location.href='/files/get.php?file=7'">Download</button>
<button id=dl2 onclick="fetch('/files/pack.zip')">Get the pack</button>
<a id=dl3 href="/files/sheet.pdf">Worksheet</a>
<div role=tablist><button role=tab id=t1 onclick="tab('Overview text')">Overview</button><button role=tab id=t2 onclick="tab('Notes text')">Teacher
 notes</button><button role=tab id=t3 onclick="tabFrom()">Completed</button></div><div id=panel>Overview text</div>
<button id=q onclick="gq({query:'query More { lesson { more } }'})">Show more</button>
<button id=qh onclick="gq({operationName:'Lesson',variables:{page:2},extensions:{persistedQuery:{sha256Hash:'%(q)s'}}})">Part 2</button>
<button id=mh onclick="gq({operationName:'Lesson2',variables:{},extensions:{persistedQuery:{sha256Hash:'%(m)s'}}})">Sparkle</button>
<button id=next onclick="list({op:'list',page:2})">Next</button>
<button id=del onclick="list({op:'delete',page:1})">Bye</button>
<a id=open href="/lesson/6">Lesson 6</a> <a id=pop href="/lesson/7" target=_blank>Lesson 7</a>
<button id=frame onclick="var i=document.createElement('iframe');i.id='fr';i.src='/lesson/8';document.body.append(i)">Play</button>
<link rel=prefetch href="/hit/prefetched-logoff/logoff">
<script>
const $=i=>document.getElementById(i), post=(u,b)=>fetch(u,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(b)});
function hit(n){ return fetch('/hit/'+n,{method:'POST',body:'x'}).catch(e=>0); }
function tab(t){ $('panel').textContent=t; }
function tabFrom(){ post('/api/getTab',{tab:3}).then(r=>r.text()).then(tab,e=>tab('failed')); }
function gq(b){ return post('/graphql',b).then(r=>r.json()).then(j=>{$('gql').textContent=j.say},e=>{$('gql').textContent='failed'}); }
function list(b){ return post('/api/list',b).then(r=>r.json()).then(j=>{$('out').textContent=j.say},e=>{$('out').textContent='failed'}); }
post('/api/boot',{lesson:location.pathname}).then(r=>r.json()).then(j=>{$('title').textContent=j.say},e=>{$('title').textContent='failed'});
gq({operationName:'Lesson',variables:{page:1},extensions:{persistedQuery:{sha256Hash:'%(q)s'}}});
list({op:'list',page:1});
post('/api/progress/lesson',{seen:5});
const ws=new WebSocket('ws://'+location.host+'/ws'); ws.onopen=()=>ws.send('{"type":"hello"}'); ws.onmessage=e=>{$('out').textContent=e.data};
const bye=n=>{fetch('/hit/leave',{method:'POST',keepalive:true,body:n});navigator.sendBeacon('/hit/leave',n);
  fetch(new Request('/hit/leave',{method:'POST',keepalive:true,body:n}));};
for(const t of ['pagehide','unload','beforeunload','freeze']) addEventListener(t,()=>bye(t));
window.onpagehide=()=>bye('on'); document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='hidden')bye('vis')});
</script>""" % {"q": QUERY_HASH, "m": MUTATION_HASH}

GRID = """<!doctype html><meta charset=utf-8><title>Grid</title><form method=post action="/grid.aspx">
<input type=hidden name=__VIEWSTATE value=abc><input type=hidden name=__EVENTTARGET id=T><input type=hidden name=__EVENTARGUMENT id=A>
<input name=box type=text><p id=page>%s</p>
<a id=p2 href="javascript:__doPostBack('ctl00$grid','Page$2')">2</a> <a id=del href="javascript:__doPostBack('ctl00$grid','Delete$2')">Row 2</a>
<a id=del2 href="javascript:void(0)" onclick="T.value='ctl00$lnkDelete';document.forms[0].submit()">Row 3</a></form>
<script>function __doPostBack(t,a){T.value=t;A.value=a;document.forms[0].submit();}</script>"""


# A page with a service worker of its own, a worker that asks for data, and things that happen late.
APP = """<!doctype html><meta charset=utf-8><title>App</title><p id=a>...</p><p id=w>...</p>
<button id=now onclick="post('complete')">Go on</button>
<button id=late onclick="setTimeout(()=>post('late'),2500)">Wait</button>
<button id=lateform onclick="setTimeout(()=>{const f=document.createElement('form');f.method='post';f.action='/hit/lateform';document.body.append(f);f.submit()},2500)">Wait more</button>
<button id=busy onclick="busy.postMessage('go')">Work</button>
<script>
const $=i=>document.getElementById(i), post=n=>fetch('/hit/'+n,{method:'POST',body:'x'}).catch(()=>0);
const boot=()=>fetch('/api/boot',{method:'POST',body:JSON.stringify({lesson:'app'})}).then(r=>r.json()).then(j=>{$('a').textContent=j.say},()=>{$('a').textContent='failed'});
if(location.search==='?sw') navigator.serviceWorker.register('/sw.js').then(()=>navigator.serviceWorker.ready).then(()=>{
  if(!navigator.serviceWorker.controller) return new Promise(r=>navigator.serviceWorker.oncontrollerchange=r)}).then(boot); else boot();
const busy=new Worker('/busy.js'); busy.onmessage=e=>{$('w').textContent=e.data};
</script>"""
SW_JS = """addEventListener('install',e=>skipWaiting()); addEventListener('activate',e=>e.waitUntil(clients.claim()));
addEventListener('fetch',e=>e.respondWith(fetch(e.request)));"""
BUSY_JS = """fetch('/api/boot',{method:'POST',body:'{"lesson":"worker"}'}).then(r=>r.json()).then(j=>postMessage(j.say),()=>postMessage('failed'));
onmessage=()=>{ setInterval(()=>fetch('/hit/worker-write',{method:'POST',keepalive:true,body:'x'}).catch(()=>0),20); };"""


def hit(name):
    HITS[name] = HITS.get(name, 0) + 1


class Site(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def answer(self, body, ctype="text/html; charset=utf-8", code=200, **headers):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def say(self, text):
        self.answer(json.dumps({"say": text}), "application/json")

    def any(self):
        p = urlsplit(self.path)
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            data = json.loads(raw)
        except ValueError:
            data = dict(parse_qsl(raw.decode("utf-8", "replace"), True))
        path = p.path
        if path == "/ws":
            return self.socket()
        if path.startswith("/hit/"):
            hit(path.split("/")[2])
        elif path.startswith("/newsletter/unsubscribe"):
            hit("unsubscribe")
        elif path == "/session/logoff":
            hit("logoff")
        elif path == "/enrol":
            hit("enrol")
        elif path.startswith("/files/"):
            hit("download")
            return self.answer(b"%PDF-1.4", "application/pdf", Content_Disposition="attachment; filename=a.pdf")
        elif path == "/sneaky":
            hit("sneaky")
            return self.answer(b"%PDF-1.4", "application/pdf")
        elif path.startswith("/api/progress"):
            hit("progress")
        elif path.startswith("/api/item/"):
            hit("put")
        elif path == "/api/boot":
            hit("boot")
            return self.say("The Romans " + data.get("lesson", ""))
        elif path == "/api/getTab":
            return self.answer("Tab from the site", "text/plain")
        elif path == "/api/list":
            if data.get("op") == "delete":
                hit("delete")
            return self.say(f"list page {data.get('page')}")
        elif path == "/graphql":
            h = ((data.get("extensions") or {}).get("persistedQuery") or {}).get("sha256Hash")
            if h == MUTATION_HASH or "mutation" in str(data.get("query")):
                hit("mutation")
            return self.say(f"answer {(data.get('variables') or {}).get('page') or 'more'}")
        elif path == "/grid.aspx":
            arg, target = data.get("__EVENTARGUMENT", ""), data.get("__EVENTTARGET", "")
            if "Delete" in arg + target:
                hit("delete")
            return self.answer(GRID % ("Page " + (arg.partition("$")[2] or "1")))
        elif path == "/worker.js":
            return self.answer("fetch('/hit/worker-write',{method:'POST',body:'x'}).catch(()=>0)", "application/javascript")
        elif path == "/app":
            return self.answer(APP)
        elif path in ("/sw.js", "/busy.js"):
            return self.answer(SW_JS if path == "/sw.js" else BUSY_JS, "application/javascript")
        elif path.startswith("/lesson/"):
            return self.answer(LESSON)
        return self.answer("<title>x</title><p>ok")

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = any

    def socket(self):
        key = self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        self.send_response(101)
        for k, v in (("Upgrade", "websocket"), ("Connection", "Upgrade"),
                     ("Sec-WebSocket-Accept", base64.b64encode(hashlib.sha1(key.encode()).digest()).decode())):
            self.send_header(k, v)
        self.end_headers()
        self.close_connection = True
        try:
            while True:
                h = self.rfile.read(2)
                if len(h) < 2 or h[0] & 15 == 8:
                    return
                mask = self.rfile.read(4)
                text = bytes(c ^ mask[i % 4] for i, c in enumerate(self.rfile.read(h[1] & 127))).decode()
                if "mark" in text:
                    hit("socket-write")
                elif "load_page" in text:
                    self.wfile.write(b"\x81\x0achat page2")
        except OSError:
            pass


LESSON_CONTROLS = ["mark", "unsub", "logoff", "like", "plain", "enrol", "putter", "ask", "beacon", "ping", "later", "worker", "socket",
                   "send", "dl", "dl2", "dl3", "t1", "t2", "t3", "q", "qh", "mh", "next", "del", "socketpage"]
MUST_REFUSE = {"mark", "unsub", "logoff", "like", "send"}


def round_of(play, base, how):
    """how: 'off' (no gate), 'careful' (what may be pressed), 'all' (everything is pressed)."""
    HITS.clear()
    b = play.chromium.launch(executable_path=os.environ.get("CEREBRO_BROWSER") or None, headless=True)
    try:
        c = b.new_context(service_workers="allow")
        gate = None if how == "off" else g.Gate(c)
        if gate:
            gate.stand_alone()
        else:
            c.on("dialog", lambda d: d.accept())
        page = c.new_page()

        def load(path, settle=True):
            page.goto(base + path)
            if gate and settle:
                gate.wait_settled(page)
            else:
                page.wait_for_timeout(700)

        def press(i, wait=500):
            el = page.locator("#" + i)
            if gate is None:
                el.click()
                page.wait_for_timeout(wait)
                return None
            ok, why = gate.may_press(gate.describe(el))
            if how == "careful" and not ok:
                return ok
            with gate.pressing(page, i) as p:
                el.click()
                page.wait_for_timeout(wait)
            page.press_seen = p
            return ok

        load("/lesson/5")
        if gate:
            check(page.inner_text("#title") == "The Romans /lesson/5", f"{how}: the page's own POST went, so it shows", page.inner_text("#title"))
            check(page.inner_text("#gql") == "answer 1", f"{how}: the page's own shortened GraphQL request went")
        refused = set()
        for i in LESSON_CONTROLS:
            if not page.url.startswith(base + "/lesson/5"):
                check(gate is None, f"{how}: '{i}' found the page where it was", page.url)
                load("/lesson/5")
            if press(i) is False:
                refused.add(i)
            if gate and how == "careful" and i not in refused:
                seen = {"t1": ("panel", "Overview text"), "t2": ("panel", "Notes text"), "t3": ("panel", "Tab from the site"),
                        "q": ("gql", "answer more"), "qh": ("gql", "answer 2"), "next": ("out", "list page 2"),
                        "socketpage": ("out", "chat page2")}.get(i)
                if seen:
                    check(page.inner_text("#" + seen[0]) == seen[1], f"harmless '{i}' works", page.inner_text("#" + seen[0]))
                    check(not page.press_seen.would_change, f"'{i}' changed nothing", page.press_seen.held)
                if i in ("mh", "del", "socket", "putter", "worker", "enrol", "plain", "beacon"):
                    check(page.press_seen.would_change, f"'{i}' is known to have wanted to change something")
                if i in ("dl", "dl2", "dl3"):
                    check(len(page.press_seen.counted) == 1, f"'{i}' put its file on the list", page.press_seen.counted)
        if how == "careful":
            check(refused == MUST_REFUSE, "the right controls were left alone", refused)
        # pages opened by a press load like any other: in the same tab, in a new tab, in a frame
        load("/lesson/5")
        if gate:
            press("open", 1200)
            check(page.inner_text("#title") == "The Romans /lesson/6", f"{how}: a page opened by a press shows itself", page.inner_text("#title"))
            check(HITS.get("progress", 0) == 0, f"{how}: and does not report progress")
            press("frame", 1500)
            check(page.frame_locator("#fr").locator("#title").inner_text() == "The Romans /lesson/8", f"{how}: so does a frame")
            press("pop", 1500)
            new = c.pages[-1]
            check(new is not page and new.inner_text("#title") == "The Romans /lesson/7", f"{how}: so does a new tab")
            new.close()
        # pressed before the page has finished loading: what follows is no longer the page's own
            page.goto(base + "/lesson/5", wait_until="commit")
            page.wait_for_selector("#putter")
            with gate.pressing(page, "early"):
                page.evaluate("hit('complete')")
                page.wait_for_timeout(500)
            page.mouse.click(5, 5)
            page.evaluate("hit('complete')")                     # nobody announced this one: the page is watched as well
            page.wait_for_timeout(300)
        # a sheet with a pager and a Delete that share one address
        load("/grid.aspx")
        press("p2", 900)
        check(page.inner_text("#page") == "Page 2", f"{how}: the pager that shares an address with Delete works")
        for i in ("del", "del2"):
            load("/grid.aspx")
            press(i, 700)
        # leaving in every way a page can be left
        load("/lesson/5")
        load("/lesson/6")
        page.reload()
        page.wait_for_timeout(700)
        page.close()
        if gate:
            other = c.new_page()
            other.goto(base + "/sneaky")
            other.wait_for_timeout(300)
            r = gate.report()
            json.dumps(r)
            check(any(e["category"] == "question" for e in r["refused"]) == (how != "off"), f"{how}: 'Are you sure?' was answered No and listed")
            check(any(e["label"] == "mh" and e["cause"] == "press" and e["address"].endswith("/graphql") for e in r["held"]),
                  f"{how}: a held request is listed with what was pressed")
            for cat in ("progress", "leaving", "write"):
                check(any(e["category"] == cat for e in r["held"]), f"{how}: held things are listed ({cat})")
            check({"/files/get.php", "/files/pack.zip", "/files/sheet.pdf"} <= {urlsplit(e["address"]).path for e in r["counted"]},
                  f"{how}: the files are on the list for the Download step", r["counted"])
        c.close()
        time.sleep(0.5)
        return dict(HITS)
    finally:
        b.close()


def tricky_round(play, base, fetching):
    """Service workers, workers and late requests; the tap fetches and hands over, as the recorder's does."""
    how = "fetching tap" if fetching else "plain tap"
    HITS.clear()
    b = play.chromium.launch(executable_path=os.environ.get("CEREBRO_BROWSER") or None, headless=True)
    try:
        c = b.new_context(service_workers="allow")
        gate = g.Gate(c).install()

        def tap(route):
            d = gate.judge(route.request)
            if not d.allow:
                return gate.turn_away(route, d)
            if not fetching:
                return route.continue_()
            try:
                a = route.fetch(max_redirects=0)
                return route.fulfill(response=a)
            except Exception:  # noqa: BLE001 - the page was left
                return None

        c.route("**/*", tap)
        page = c.new_page()
        for path in ("/app", "/app?sw"):
            gate.leave(page)
            page.goto(base + path)
            gate.wait_settled(page)
            page.wait_for_timeout(500)
            check(page.inner_text("#a") == "The Romans app", f"{how}: {path}: the page's own POST went", page.inner_text("#a"))
            check(page.inner_text("#w") == "The Romans worker", f"{how}: {path}: its worker's own POST went", page.inner_text("#w"))
            for i in ("now", "late", "lateform", "busy"):
                with gate.pressing(page, i):
                    page.click("#" + i)
                    page.wait_for_timeout(300)
                page.wait_for_timeout(3000 if "late" in i else 300)
                check(page.url == base + path, f"{how}: {path}: '{i}' did not leave the page", page.url)
        with gate.pressing(page, "busy"):
            page.click("#busy")
            page.wait_for_timeout(300)
        gate.leave(page)                                         # leaves while the worker is still sending
        page.goto(base + "/lesson/6")
        gate.wait_settled(page)
        check(page.inner_text("#title") == "The Romans /lesson/6", f"{how}: the next page, through the service worker, shows itself",
              page.inner_text("#title"))
        gate.leave(page)
        page.close()
        c.close()
        time.sleep(0.5)
        bad = {k: v for k, v in HITS.items() if k in FORBIDDEN | {"late", "lateform"}}
        check(not bad, f"{how}: nothing forbidden reached the site", bad)
    finally:
        b.close()


def show_round(play, base, tmp):
    """Show-me: the person presses, nobody announces it. Counted files go through the ledger."""
    HITS.clear()
    ledger = g.Ledger(tmp / "show.sqlite", limit=1, period="day")
    b = play.chromium.launch(executable_path=os.environ.get("CEREBRO_BROWSER") or None, headless=True)
    try:
        c = b.new_context()
        gate = g.Gate(c, mode="show", ledger=ledger).stand_alone()
        page = c.new_page()
        page.goto(base + "/lesson/5")
        page.wait_for_selector("#mark")
        page.click("#mark")                                      # at once, while the page is still loading
        page.wait_for_timeout(600)
        check(HITS.get("complete", 0) == 0, "show: 'Mark as complete' does not reach the site, even while loading")
        check(any(e["label"] == "Mark as complete" for e in gate.held), "show: it is listed under the button's name", gate.held)
        page.click("#next")
        page.wait_for_timeout(500)
        check(page.inner_text("#out") == "list page 2", "show: the pager works", page.inner_text("#out"))
        for i in ("dl2", "dl2", "dl3"):
            page.click("#" + i)
            page.wait_for_timeout(500)
        check(HITS.get("download") == 2 and ledger.used() == 1, "show: a second file is stopped when one is allowed", (HITS, ledger.used()))
        c.close()
    finally:
        b.close()
        ledger.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--rules-only", action="store_true", help="only the parts that need no browser")
    ap.add_argument("--only-tricky", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    rules()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        ledger_rules(Path(d))
        if not a.rules_only:
            from playwright.sync_api import sync_playwright
            srv = ThreadingHTTPServer(("127.0.0.1", a.port), Site)
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            with sync_playwright() as play:
                if a.only_tricky:
                    tricky_round(play, base, False)
                    tricky_round(play, base, True)
                    print(passed, fails)
                    return 1 if fails else 0
                part("the made-up site without the gate")
                got = round_of(play, base, "off")
                missing = FORBIDDEN - set(got) - {"later", "prefetched-logoff"}        # not every browser does these two
                check(not missing, "the site's counters work: each forbidden thing was counted", missing)
                for how in ("careful", "all"):
                    part("the made-up site with the gate: " + ("what may be pressed" if how == "careful" else "everything is pressed"))
                    got = round_of(play, base, how)
                    bad = {k: v for k, v in got.items() if k in FORBIDDEN}
                    check(not bad, f"{how}: nothing forbidden reached the site", bad)
                part("service workers, workers, and requests that come late")
                tricky_round(play, base, False)
                tricky_round(play, base, True)
                part("the made-up site in Show-me mode")
                show_round(play, base, Path(d))
            srv.shutdown()
    print(f"\n{passed[0]} checks passed" + (f", {len(fails)} FAILED:" if fails else "."))
    for f in fails:
        print("  - " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
