"""Do the program (anysite/gate.py) and the extension (extension/site/gate.js) press, open and send the same things?

  python tests/extension_gate_check.py            check that both agree
  python tests/extension_gate_check.py --write    write extension/site/words.js again from anysite/gate.py (after changing a word there)

There is one list of words that are never pressed: the one in anysite/gate.py. The extension's copy of it is written by this
program, and this check fails when somebody changed one side only. Then every label, address, request name, request and socket
message from tests/anysite_gate_check.py is put to both sides, and they must give the same answer. What the extension does on
purpose in another way is in ON_PURPOSE below. Needs Node.
"""
import base64
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import anysite_gate_check as cases  # noqa: E402
from anysite import gate as g  # noqa: E402

FILE = HERE.parent / "extension/site/words.js"
LISTS = ["HARD_WORDS", "SOFT_WORDS", "OTHER_LANGUAGES", "OTHER_SCRIPTS", "ICON_WORDS", "SEGMENT_VERBS", "SEGMENT_AFTER_ID", "WRITE_TOKENS",
         "WRITE_ONLY_POST", "READ_TOKENS", "PROGRESS_TOKENS", "PROGRESS_PAIRS", "OWN_NEVER", "PAGING", "NEVER_PAGING", "DOCUMENT_EXT", "VIDEO_EXT",
         "AUDIO_EXT", "STREAM_EXT", "PAGE_EXT"]
PATTERNS = ["COOKIE_WORDS", "SEGMENT_PHRASES", "RUN_TOGETHER", "FORGERY_PARAM", "ACTION_PARAM", "SIGN_IN_PATH", "KNOWN_READ_ACTIONS", "DOWNLOADISH",
            "FILE_PARAM", "FILE_TYPE", "SECRET_PARAM", "CONNECTION_WORDS"]


def words_js():
    """The text of words.js."""
    out = ["// The words and addresses that the safety rules go by. Written by tests/extension_gate_check.py --write from",
           "// anysite/gate.py, which says what each list is for. Do not change them here: change them there and write this again."]
    say = lambda x: json.dumps(x, ensure_ascii=False)  # noqa: E731

    def rows(items):
        lines, now = [], " "
        for x in items:
            if len(now) + len(x) > 158:
                lines.append(now)
                now = " "
            now += " " + x + ","
        return "\n".join([*lines, now])
    for n in LISTS:
        v = getattr(g, n)
        if isinstance(v, set):
            v = sorted(" ".join(x) if isinstance(x, tuple) else x for x in v)
        out.append(f"export const {n} = [\n{rows(map(say, v))}\n];")
    for n in PATTERNS:
        p = getattr(g, n, None) or getattr(g.Gate, n)
        out.append(f"export const {n} = new RegExp({say(p.pattern)}, {say('i' if p.flags & re.I else '')});")
    out.append("export const KNOWN_READS = [\n" + "\n".join(f"  [new RegExp({say(h.pattern)}, 'i'), new RegExp({say(p.pattern)}, 'i')]," for h, p in g.KNOWN_READS) + "\n];")
    return "\n".join(out) + "\n"


# Files that count toward a download allowance: the program holds them for a separate step. In the extension a press may not
# start a download either, but films and what a page itself shows are let through (there is no allowance to keep).
ON_PURPOSE = {"GET /media/film.mp4?x=1", "GET /live/index.m3u8"}

JS = """(G, c) => {
  const bytes = b => b === null ? null : Uint8Array.from(atob(b), x => x.charCodeAt(0)), out = {};
  const gate = (words) => G.makeGate({mode: 'explore', words});
  const ask = (gate, r) => gate.decide({method: r.method, address: r.address, headers: r.headers, body: bytes(r.body), contentType: r.headers['content-type'] || '', type: r.type,
    page: '', frame: 'main', nav: r.type === 'document', main: r.type === 'document', worker: false, from: '', signing: false, tab: 1, loading: false, pressed: {label: 'x', ago: 1}, press: 1});
  out.controls = c.controls.map(x => gate().mayPress(x)).map(d => [d.allow, d.reason]);
  out.mine = c.controls_mine.map(x => gate(c.mine).mayPress(x).allow);
  out.mine_address = gate(c.mine).addressOk('http://a.test/members/5').allow;
  out.addresses = c.addresses.map(a => G.addressWrites(a));
  out.names = c.names.map(G.nameSays);
  out.graphql = c.graphql.map(t => [...G.graphqlKinds(t)].sort());
  out.requests = c.requests.map(r => ask(gate(), r)).map(d => [d.allow, d.category]);
  out.sockets = c.sockets.map(([m, b]) => gate().judgeSocket({address: 'ws://a.test/ws', data: b ? bytes(m) : m, page: '', tab: 1, loading: false, pressed: {label: 'x', ago: 1}}).allow);
  return out;
}"""


def requests():
    """The requests that anysite_gate_check.py puts to the gate, taken from there by listening."""
    got = []

    class Listening(g.Gate):
        def judge(self, request):
            d = super().judge(request)
            if hasattr(request, "post_data_buffer"):
                got.append((request, d, self))
            return d
    cases.g.Gate, plain = Listening, g.Gate
    try:
        cases.rules()
    finally:
        cases.g.Gate = plain
    # those of a gate that had learned or expected something before are about that gate, not about the rules
    fresh, used = [], set()
    for r, d, gate in got:
        if id(gate) not in used and not gate._sign_in and not gate._expected and not gate.evidence.hashes:
            fresh.append((r, d))
        used.add(id(gate))
    return fresh


def in_node(data):
    node = shutil.which("node")
    if not node:
        return None
    code = (f"const G = await import({json.dumps((HERE.parent / 'extension/site/gate.js').as_uri())}); let s = ''; for await (const d of process.stdin) s += d;"
            f"process.stdout.write(JSON.stringify(({JS})(G, JSON.parse(s))));")
    r = subprocess.run([node, "--input-type=module", "-e", code], input=json.dumps(data), capture_output=True, text=True, encoding="utf-8", timeout=120)
    if r.returncode:
        raise RuntimeError(r.stderr[-3000:])
    return json.loads(r.stdout)


def main():
    if "--write" in sys.argv:
        FILE.write_text(words_js(), "utf-8")
        print("wrote", FILE)
    wrong = []
    if FILE.read_text("utf-8") != words_js():
        wrong.append("extension/site/words.js is not what anysite/gate.py has now (run this with --write)")

    # ---- controls: every label in every place it can stand, on every kind of control
    form = {"kind": "submit", "name": "Go", "submits": True}
    controls = [{k: t, "kind": kind, **({"states": s} if s else {})}
                for t in cases.NEVER_LABELS + cases.FINE_LABELS + cases.FINE_AS_SECTION + ["Completed", "Delete all", "Save all of it now", "Done", "Mark"]
                for k in ("name", "aria", "title", "value", "label") for kind, s in (("button", ()), ("tab", ()), ("summary", ()), ("button", ["aria-expanded"]))]
    controls += [{"kind": k, "name": n, "hint": h, "states": s} for k in ("button", "checkbox", "switch", "radio", "element") for n in ("", "Maths")
                 for h in ("", "btn icon-heart", "fa fa-star-o", "icon-trash", "svg logout", "chevron-down", "btnMarkComplete") for s in ([], ["aria-pressed"], ["aria-checked"], ["aria-expanded"])]
    controls += [{**form, "fields": {f: 1}} for f in ("password", "file", "text", "search")] + [{"kind": "file"}, {"kind": "reset", "name": "Clear"}]
    controls += [{**form, "action": "/lesson/5/delete"}, {**form, "submits": False, "action": "/lesson/5/delete"}, {"name": "Go", "kind": "link", "href": "/logoff"},
                 {"name": "X", "kind": "link", "href": "javascript:__doPostBack('ctl00$g','Delete$3')"}, {"name": "2", "kind": "link", "href": "javascript:__doPostBack('ctl00$g','Page$2')"},
                 {"name": "Go", "script": "deleteItem(5)"}, {"name": "Go", "script": "show(5)"}, {"name": "Go", "script": "obj.markAsRead()"}, None]
    mine = {"never": ["Teleport"], "allow": ["Save filter", "heart"], "never_address": ["/members/"]}
    controls_mine = [{"name": n} for n in ("Teleport now", "Save filter", "Save", "Next")] + [{"kind": "button", "states": ["aria-pressed"], "hint": "icon-heart"}]
    addresses = ["http://a.test" + a for a in cases.WRITING_ADDRESSES + cases.READING_ADDRESSES] + [
        "http://files.a.test/handout.pdf?Expires=1798221021&Nonce=3&Signature=636cf1", "http://files.a.test/handout.pdf?Nonce=3", "http://a.test/hide?Expires=1798221021&Nonce=3&Signature=636cf1",
        "http://a.test/lesson/1?do=hide&_wpnonce=5f1d7c0b9a", "http://a.test/lesson/1/complete?next=/", "http://a.test/mail/unsubscribe?u=kim", "http://a.test/caf%C3%A9/%C3%A9t%C3%A9"]
    names = cases.READ_NAMES + cases.NOT_READ_NAMES
    print("the program's own check of its rules:")
    asked = requests()
    sockets = ["ping", "2", "3", "40", '{"type":"ping"}', '{"msg":"sub","name":"lessons"}', '42["getLessons",{"page":2}]', '{"type":6}\x1e', '{"type":"subscribe","payload":{"query":"query A { a }"}}',
               '["1","2","lv:x","heartbeat",{}]', '["1","2","lv:x","event",{"type":"click","event":"next-page"}]', '{"action":"load_page","page":2}', "mark_complete:lesson5",
               '{"type":"mark_complete","id":5}', '42["enroll",{"id":5}]', '{"msg":"method","method":"deleteLesson"}', '{"type":"subscribe","payload":{"query":"mutation A { a }"}}',
               '["1","2","lv:x","event",{"type":"click","event":"like"}]', b"\x00\xff\x01", '{"x":1}', '{"t":"d","d":{"r":1,"a":"p","b":{}}}', '{"t":"d","d":{"r":1,"a":"q","b":{}}}',
               '{"type":"message","action":"delete"}', "hello there, all", '{"type":"history","before":1}', '{"type":"load_older","room":"a","limit":20}', '{"type":"history"}',
               '{"type":"clear_history","before":1}', '{"type":"history","before":1,"text":"hello"}', '{"type":"wave","before":1}']
    got = in_node({
        "controls": controls, "mine": mine, "controls_mine": controls_mine, "addresses": addresses, "names": names, "graphql": list(cases.GRAPHQL),
        "requests": [{"method": r.method, "address": r.url, "headers": {k.lower(): v for k, v in r.headers.items()}, "type": r.resource_type,
                      "body": None if r.post_data_buffer is None else base64.b64encode(r.post_data_buffer).decode()} for r, _ in asked],
        "sockets": [[base64.b64encode(m).decode(), True] if isinstance(m, bytes) else [m, False] for m in sockets]})
    if got is None:
        print("There is no Node on this computer, so the extension's side was not checked.")
        return 1

    n = 0

    def same(what, theirs, ours):
        nonlocal n
        n += 1
        if theirs != ours:
            wrong.append(f"{what}: the program says {theirs}, the extension {ours}")
    for c, d in zip(controls, got["controls"]):
        ok, why = g.Gate(None).may_press(c)
        same(f"control {c}", [ok, "" if ok or c is None else why], [d[0], "" if d[0] or c is None else d[1]])
    for c, ok in zip(controls_mine, got["mine"]):
        same(f"control {c} with a list of its own", g.Gate(None, extra_words=mine).may_press(c)[0], ok)
    same("an address of its own", False, got["mine_address"])
    for a, why in zip(addresses, got["addresses"]):
        same(f"address {a}", g.address_writes(a), why)
    for x, d in zip(names, got["names"]):
        same(f"name {x}", g.name_says(x), d)
    for t, d in zip(cases.GRAPHQL, got["graphql"]):
        same(f"GraphQL {t}", sorted(g.graphql_kinds(t)), d)
    for (r, d), (allow, category) in zip(asked, got["requests"]):
        if f"{r.method} {r.url[13:]}" not in ON_PURPOSE:
            same(f"{r.method} {r.url} {str(r.post_data_buffer)[:90]}", d.allow, allow)
    for m, ok in zip(sockets, got["sockets"]):
        same(f"message {str(m)[:80]}", g.Gate(None).judge_socket("ws://a.test/ws", m).allow, ok)
    for x in cases.fails:
        wrong.append(f"the program's own check: {x}")
    for x in wrong[:60]:
        print("  -", x)
    print(f"{'FAIL' if wrong else 'PASS'}  {n} questions put to both sides ({len(asked)} of them requests)" + (f", {len(wrong)} answered differently" if wrong else ""))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
