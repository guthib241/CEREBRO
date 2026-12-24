"""Finding words in a copy: what every saved page says, and what each press uncovered.

While recording (the recorder does all three by itself):
    note_page(store, page, address="")        read what the open page shows now (page: a Playwright page)
    note_press(store, page, label, press)     the same after a press; only what was not there before is kept
    index_saved(store)                        at checkpoints: files, and pages nobody read with note_page()

Finding:
    search(store, words, limit=20) -> [result], the best first. A result is a plain dictionary:
        kind      "page", "state" (seen after a press) or "file"
        address   of the page or file            title     of it
        state     "" or the words on the button that uncovered it        press   its number in store.presses()
        open      the address to open to see it (for a file that can only be downloaded: the page it was on)
        snippet   a line of text around the words        marks    [[start, end]] of the words in the snippet
    links(store) -> [{"address", "label", "page"}]    every link the saved pages show

In the window the copy is opened in:
    panel = install_panel(context, store, on_open=None, key="ctrl+shift+f")    before the first page is opened
    panel.show(page, words="")                open the search panel over a page
    panel.hide(page)
        The person opens it with the key too. on_open(page, result), if given, is called instead of just
        going to result["open"]; the player can use it to repeat the press that uncovered a state.
    PANEL_JS is the panel alone. It needs window.__cbFind(words) -> Promise of a list of results, so any
        page that can offer such a function can show the same panel.

Several words must all be there; "words in quotes" must stand together; the beginning of a word is
enough; capitals and accents do not matter. When a page itself holds only some of the words and the
rest came with a press, the page is found as well.

Texts are kept in the table search_texts, cleaned of sign-in values like the rest of the copy. The
word index (SQLite's FTS5) follows that table by itself. Where FTS5 is missing, and for languages
written without spaces, the texts are read through instead: slower, with the same results.
"""
import json
import re
import sys
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urldefrag, urlsplit

from . import canon
from .store import FOLDER, Store, page_name
from .wire import header, quiet

LONGEST = 400_000            # characters kept of one page
_FILE_TEXT = re.compile(r"text/(plain|csv|vtt|markdown|x-markdown|tab-separated-values)|application/(x-subrip|ttml\+xml)", re.I)

_TABLES = """
CREATE TABLE IF NOT EXISTS search_texts(
  id INTEGER PRIMARY KEY, kind TEXT, address TEXT, title TEXT, state TEXT, press INTEGER, page TEXT, text TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS search_texts_once ON search_texts(kind, address, press);
CREATE INDEX IF NOT EXISTS search_texts_address ON search_texts(address);
CREATE TABLE IF NOT EXISTS search_links(address TEXT PRIMARY KEY, label TEXT, page TEXT);
"""
_INDEX = """
CREATE VIRTUAL TABLE IF NOT EXISTS search_index USING fts5(
  title, state, text, content='search_texts', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS search_added AFTER INSERT ON search_texts BEGIN
  INSERT INTO search_index(rowid, title, state, text) VALUES(new.id, new.title, new.state, new.text); END;
CREATE TRIGGER IF NOT EXISTS search_gone AFTER DELETE ON search_texts BEGIN
  INSERT INTO search_index(search_index, rowid, title, state, text) VALUES('delete', old.id, old.title, old.state, old.text); END;
CREATE TRIGGER IF NOT EXISTS search_changed AFTER UPDATE ON search_texts BEGIN
  INSERT INTO search_index(search_index, rowid, title, state, text) VALUES('delete', old.id, old.title, old.state, old.text);
  INSERT INTO search_index(rowid, title, state, text) VALUES(new.id, new.title, new.state, new.text); END;
"""

# What a person can read on the page now, inside web components too, and the links it shows.
_READ_JS = r"""() => {
  const shown = e => e.getClientRects().length > 0, all = [];
  const inside = root => [...root.querySelectorAll('*')].filter(e => e.shadowRoot).map(e => { all.push(e.shadowRoot);
    return [...e.shadowRoot.children].filter(shown).map(c => '\n' + (c.innerText || '')).join('') + inside(e.shadowRoot); }).join('');
  if (!document.body) return {title: document.title, text: '', links: []};
  all.push(document);
  const text = (document.body.innerText || '') + inside(document);
  const links = all.flatMap(r => [...r.querySelectorAll('a[href]')]).slice(0, 5000).map(a =>
    [a.href, (a.innerText || a.title || a.getAttribute('aria-label') || '').trim().slice(0, 200)]);
  return {title: document.title, text, links: links.filter(l => typeof l[0] === 'string' && /^https?:/.test(l[0]))};
}"""


# ---------------------------------------------------------------------------- the tables
def has_fts5(store):
    """Can this computer's SQLite keep a word index?"""
    try:
        with store.lock:
            store.db.execute("CREATE VIRTUAL TABLE temp.cb_try USING fts5(x)")
            store.db.execute("DROP TABLE temp.cb_try")
        return True
    except Exception:
        return False


def _ready(store):
    """Create the tables once for each open copy. Returns whether the word index can be used."""
    known = getattr(store, "_search_index", None)
    if known is not None:
        return known
    store.ensure_table(_TABLES)
    fts = has_fts5(store)
    if fts:
        fresh = not store.one("SELECT 1 FROM sqlite_master WHERE name='search_added'")
        store.ensure_table(_INDEX)
        # what is changed in a text (a sign-in value learned later) must also vanish from the index
        quiet(store.run, "INSERT INTO search_index(search_index, rank) VALUES('secure-delete', 1)")
        if fresh:                                  # texts written by a computer that had no FTS5
            store.run("INSERT INTO search_index(search_index) VALUES('rebuild')")
    else:
        for t in ("search_added", "search_gone", "search_changed"):
            store.run(f"DROP TRIGGER IF EXISTS {t}")
    store._search_index = fts
    return fts


# ---------------------------------------------------------------------------- reading pages
_INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u2028-\u202e\u2060\ufeff]")


def _lines(text):
    """The text as tidy lines without empty ones."""
    out, size = [], 0
    for line in re.split(r"[\r\n]+", _INVISIBLE.sub("", text or "")):
        line = " ".join(line.split())
        if line:
            size += len(line) + 1
            if size > LONGEST:
                break
            out.append(line)
    return out


def _read(page):
    """(title, lines, links) of an open page with all its frames. None when it can't be read."""
    title, text, links = "", [], []
    main = quiet(lambda: page.main_frame)
    for f in quiet(lambda: list(page.frames)) or ():
        got = quiet(f.evaluate, _READ_JS)
        if not got:
            if f == main:
                return None
            continue
        if f == main:
            title = got["title"]
        text.append(got["text"])
        links += got["links"]
    return title.strip(), _lines("\n".join(text)), links


def _keep(store, kind, address, title, state, press, page, lines):
    clean = store.redact
    store.run("INSERT INTO search_texts(kind,address,title,state,press,page,text) VALUES(?,?,?,?,?,?,?) "
              "ON CONFLICT(kind,address,press) DO UPDATE SET title=excluded.title, state=excluded.state, page=excluded.page, "
              "text=excluded.text", (kind, clean(address), clean(title or ""), clean(state or ""), int(press or 0),
                                     clean(page or ""), clean("\n".join(lines))))


def _keep_links(store, page, found):
    for address, label in {urldefrag(a)[0]: t for a, t in reversed(found)}.items():
        address = store.redact(address)
        store.run("INSERT INTO search_links VALUES(?,?,?) ON CONFLICT(address) DO UPDATE SET label=excluded.label "
                  "WHERE label='' AND excluded.label<>''", (address, store.redact(label), store.redact(page)))


def note_page(store, page, address="", once=False):
    """Read what an open page shows now and keep it for searching. address: the page's own when left
    out. once=True does nothing when this page was read before. Returns whether something was kept."""
    _ready(store)
    address = page_name(address or quiet(lambda: page.url) or "")
    if not address.startswith("http"):
        return False
    if once and store.one("SELECT 1 FROM search_texts WHERE kind='page' AND address=?", (store.redact(address),)):
        return False
    got = _read(page)
    if got is None:
        return False
    # A site that only changes the part after the # shows the old view for a moment: read it again.
    same = got[1] and store.one("SELECT 1 FROM search_texts WHERE kind='page' AND address<>? AND substr(address, 1, ?)=? AND text=?", (
        store.redact(address), len(address.split("#")[0]), address.split("#")[0], store.redact("\n".join(got[1]))))
    for _ in range(4 if same else 0):
        quiet(page.wait_for_timeout, 250)
        again = _read(page)
        if again and again[1] != got[1]:
            got = again
            break
    title, lines, found = got
    _keep(store, "page", address, title, "", 0, "", lines)
    _keep_links(store, address, found)
    return True


def note_press(store, page, label="", press=0):
    """Keep what a press uncovered: the lines the page did not show before. When the press led to
    another page, that page is read as a page. Returns whether something was kept."""
    _ready(store)
    address = page_name(quiet(lambda: page.url) or "")
    if not address.startswith("http"):
        return False
    before = store.rows("SELECT text FROM search_texts WHERE address=? AND kind<>'file'", (store.redact(address),))
    if not before:
        return note_page(store, page, address)
    got = _read(page)
    if got is None:
        return False
    title, lines, found = got
    _keep_links(store, address, found)
    known = {line for r in before for line in r["text"].split("\n")}
    new = [line for line in lines if store.redact(line) not in known]
    if not new:
        return False
    _keep(store, "state", address, title, label or "a press", press, "", new)
    return True


class _Words(HTMLParser):
    """The readable text of a saved page, for pages that nobody read while they were open."""
    SKIP = {"script", "style", "template", "noscript", "head", "svg", "iframe"}
    FLOW = {"a", "b", "i", "em", "strong", "span", "small", "u", "sub", "sup", "code", "mark", "font", "abbr", "label"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.title, self.in_title = [], [], "", False

    def handle_starttag(self, tag, attrs):
        if tag == "title" and not self.title:
            self.in_title = True
        elif tag in self.SKIP:
            self.skip.append(tag)
        elif tag == "body":
            self.skip = []
        elif tag not in self.FLOW:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        elif self.skip and tag in self.skip:
            while self.skip.pop() != tag:
                pass
        elif tag not in self.FLOW:
            self.out.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.out.append(data)


def decoded(data, content_type="", page=False):
    """The bytes of a saved text as text, in the encoding it says it has."""
    m = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", content_type or "", re.I)
    if not m and page:
        m = re.search(r"<meta[^>]+charset\s*=\s*[\"']?([\w.:-]+)", data[:4096].decode("latin-1"), re.I)
    for how in ([m.group(1)] if m else []) + ["utf-8-sig", "cp1252"]:
        try:
            return data.decode(how)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", "replace")


def file_name(address, headers=()):
    """The name a file has: the one the site gives it, else the end of its address."""
    d = header(headers, "content-disposition")
    m = re.search(r"filename\*\s*=\s*([\w-]*)'[^']*'([^;]+)", d, re.I)
    if m:
        name = quiet(unquote, m[2].strip(' "'), m[1] or "utf-8")
        if name:
            return name
    m = re.search(r'filename\s*=\s*"((?:[^"\\]|\\.)*)"', d, re.I) or re.search(r"filename\s*=\s*([^;]+)", d, re.I)
    if m:
        name = m[1].strip().replace('\\"', '"')
        try:                                       # many sites put UTF-8 here, where Latin letters were meant
            name = name.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
        return unquote(name) if "%" in name else name
    return unquote(urlsplit(address).path.rstrip("/").rsplit("/", 1)[-1])


def is_file(address, headers):
    """Is a saved answer a document, sound or video of its own, and not a part of a page?"""
    from .gate import kind_of
    if header(headers, "content-type").lower().startswith("text/html"):
        return False
    return "attachment" in header(headers, "content-disposition").lower() or kind_of(address) in ("documents", "videos", "audio")


def index_saved(store):
    """Add what no open page was read for: saved files by their names (and their words, when they are
    plain text or subtitles), and pages whose document was saved without the page being read.
    Quick when there is nothing new. Returns how many were added."""
    _ready(store)
    added, upto = 0, int(store.get_meta("search_upto") or 0)
    last = store.one("SELECT max(id) FROM exchanges") or 0
    rows = store.exchanges("id>? AND method='GET' AND status IN (200, 206) AND body IS NOT NULL AND body_state<>'partial'", (upto,))
    for x in rows:
        text = bool(_FILE_TEXT.match(x.content_type)) and x["resource_type"] not in ("script", "stylesheet")
        if not (is_file(x["address"], x["headers"]) or text and x["resource_type"] in ("document", "texttrack", "other")):
            continue
        lines = _lines(decoded(store.read_body(x["body"]), x.content_type)) if text and (x["size"] or 0) < 2_000_000 else []
        page = x["page"] if x["page"] != page_name(x["address"]) else ""
        _keep(store, "file", page_name(x["address"]), file_name(x["address"], x["headers"]), "", 0, page, lines)
        added += 1
    for p in store.rows("SELECT address, title FROM pages WHERE document IN ('', address) AND address NOT IN "
                        "(SELECT address FROM search_texts WHERE kind='page')"):
        x = store.find("GET", p["address"], document=True).exchange
        if not x or not x["body"] or "html" not in x.content_type.lower() or x["size"] > 20_000_000:
            continue
        w = _Words()
        quiet(w.feed, decoded(store.read_body(x["body"]), x.content_type, page=True))
        lines = _lines("".join(w.out))
        if lines:
            _keep(store, "page", p["address"], p["title"] or " ".join(w.title.split()), "", 0, "", lines)
            added += 1
    if last != upto:
        store.set_meta("search_upto", last)
    return added


def links(store):
    """Every link the saved pages show: [{"address", "label", "page" (the first one it was seen on)}]."""
    _ready(store)
    return [dict(r) for r in store.rows("SELECT * FROM search_links ORDER BY rowid")]


# ---------------------------------------------------------------------------- finding
class _Fold(dict):
    """Capitals and accents taken off, one character for one, so places in the text stay the same."""

    def __missing__(self, code):
        c = chr(code)
        for form in "" if 0xAC00 <= code <= 0xD7A3 else unicodedata.normalize("NFKD", c):
            if not unicodedata.combining(form):
                low = form.casefold()
                c = low if len(low) == 1 else form.lower()[:1] or form
                break
        self[code] = c
        return c


_fold_table = _Fold()
# Written without spaces between words: a word index can't cut these up.
_NO_SPACES = re.compile("[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")


def _fold(text):
    return text.translate(_fold_table)


def split_words(words):
    """'river "slow water"' -> [("river", False), ("slow water", True)]; True: said to stand together."""
    out = []
    for m in re.finditer(r'["\u201c\u201d\u201e]([^"\u201c\u201d\u201e]+)["\u201c\u201d\u201e]?|([^\s"\u201c\u201d\u201e]+)', words or ""):
        w = " ".join((m[1] or m[2]).split())
        if re.search(r"[^\W_]", w):
            out.append((w, bool(m[1])))
    return out


def _finder(word, together):
    """A pattern for one word in folded text. It must begin where a word begins; a word in quotes must
    also end where one ends."""
    parts = re.findall(r"[^\W_]+", _fold(word))
    body = r"[\W_]+".join(re.escape(p) for p in parts)
    if _NO_SPACES.search(word):
        return re.compile(body)
    return re.compile(r"(?<![^\W_])" + body + (r"(?![^\W_])" if together else ""))


def _hits(store, wanted, fts):
    """{number of a text: how well it fits} for each word, as a list of dictionaries (bigger is better)."""
    out = []
    if fts and not any(_NO_SPACES.search(w) for w, _ in wanted):
        for word, together in wanted:
            q = '"' + re.sub(r"[\W_]+", " ", word).strip() + '"' + ("" if together else "*")
            out.append({r[0]: -r[1] for r in store.rows(
                "SELECT rowid, bm25(search_index, 8.0, 3.0, 1.0) FROM search_index WHERE search_index MATCH ?", (q,))})
        return out
    finders = [_finder(*w) for w in wanted]
    out = [{} for _ in finders]
    for r in store.rows("SELECT id, title, state, text FROM search_texts"):
        title, body = _fold(r["title"] + "\n" + r["state"]), _fold(r["text"])
        for f, hits in zip(finders, out):
            n = 8 * len(f.findall(title)) + len(f.findall(body))
            if n:
                hits[r["id"]] = n / (n + 1 + len(body) / 5000)
    return out


def _snippet(text, finders, width=180):
    """(a line of text around the words, [[start, end]] of the words in it)"""
    folded = _fold(text)
    found = sorted({m.span() for f in finders for m in list(f.finditer(folded))[:200]})
    if not found:
        cut = " ".join(text[:width].split())
        return cut + (" ..." if len(text) > width else ""), []
    # the place where most different words stand close together
    best = max(found[:400], key=lambda s: (sum(bool(f.search(folded, max(0, s[0] - 30), s[0] + width - 40)) for f in finders), -s[0]))
    start = max(0, best[0] - 40)
    end = min(len(text), start + width)
    if start:                                      # begin and end between words
        cut = max(text.rfind(" ", start - 25, best[0]), text.rfind("\n", start - 25, best[0]))
        start = cut + 1 if cut > 0 else start
    if end < len(text):
        cut = max(text.rfind(" ", best[1], end), text.rfind("\n", best[1], end))
        end = cut if cut > 0 else end
    before, after = "... " if start else "", " ..." if end < len(text) else ""
    marks = [[max(a, start) - start + len(before), min(b, end) - start + len(before)] for a, b in found if a >= start and b <= end]
    joined = []
    for a, b in marks:
        if joined and a <= joined[-1][1]:
            joined[-1][1] = max(b, joined[-1][1])
        else:
            joined.append([a, b])
    return before + text[start:end].replace("\n", " ") + after, joined


def search(store, words, limit=20):
    """The places in the copy where all these words are. See the top of this file for what a result holds."""
    fts = _ready(store)
    if not store.one("SELECT 1 FROM search_texts"):
        index_saved(store)
    wanted = split_words(words)
    if not wanted:
        return []
    per_word = _hits(store, wanted, fts)
    finders = [_finder(*w) for w in wanted]
    all_words = set(per_word[0]).intersection(*per_word[1:])
    score = {i: sum(h[i] for h in per_word) for i in all_words}
    some = set().union(*per_word) - all_words
    if len(per_word) > 1 and some:                 # the words are spread over a page and what its buttons showed
        rows = store.rows("SELECT id, kind, address FROM search_texts WHERE kind<>'file'")
        place = {r["id"]: r["address"] for r in rows}
        page = {r["address"]: r["id"] for r in rows if r["kind"] == "page"}
        spread = set.intersection(*({place[i] for i in h if i in place} for h in per_word))
        done = {place.get(i) for i in all_words}
        for a in spread - done:
            if a in page:
                score[page[a]] = -1.0
    exact = [re.compile(f.pattern + r"(?![^\W_])") if not _NO_SPACES.search(f.pattern) else f for f in finders]
    out = []
    for i in sorted(score, key=lambda i: -score[i])[:max(limit * 5, 100)]:
        r = store.rows("SELECT * FROM search_texts WHERE id=?", (i,))
        if not r:
            continue
        r = r[0]
        whole = _fold("\n".join((r["title"], r["state"], r["text"])))
        out.append(((score[i] < 0, -sum(bool(f.search(whole)) for f in exact), -score[i]), r))
    out.sort(key=lambda o: o[0])
    results = []
    for _, r in out[:limit]:
        snippet, marks = _snippet(r["text"], finders)
        results.append({"kind": r["kind"], "address": r["address"], "title": r["title"] or r["address"], "state": r["state"],
                        "press": r["press"] or None, "open": _where_to_open(store, r), "snippet": snippet, "marks": marks})
    return results


def _where_to_open(store, r):
    if r["kind"] != "file" or not r["page"]:
        return r["address"]
    x = store.find("GET", r["address"]).exchange
    return r["page"] if x and "attachment" in header(x["headers"], "content-disposition").lower() else r["address"]


# ---------------------------------------------------------------------------- the panel
PANEL_JS = r"""(() => {
  if (window !== top || window.__cbSearchPanel) return;
  let host, box, input, list, note, results = [], at = -1, turn = 0, timer;
  const css = `:host{all:initial}
dialog{all:unset;position:fixed;inset:9vh 0 auto 0;margin:0 auto;width:min(680px,calc(100vw - 32px));max-height:78vh;display:none;flex-direction:column;
 box-sizing:border-box;background:#fff;color:#1d1d1f;border-radius:16px;box-shadow:0 0 0 1px #0002,0 24px 70px #0006;overflow:hidden;
 font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,Roboto,Arial,sans-serif;text-align:left}
dialog[open]{display:flex}dialog::backdrop{background:#0006}
.top{display:flex;align-items:center;gap:10px;padding:14px 18px;border-bottom:1px solid #e2e2e7}
input{all:unset;flex:1;font-size:19px;min-width:0}input::placeholder{color:#8a8a90}
button{all:unset;cursor:pointer;color:#6e6e73;font-size:13px;padding:5px 11px;border-radius:999px;box-shadow:inset 0 0 0 1px #d2d2d7}
button:focus-visible{outline:2px solid #4f42e0}
p{margin:0;padding:12px 18px;color:#6e6e73;font-size:13.5px}
ul{margin:0;padding:6px;list-style:none;overflow:auto}
li{padding:10px 12px;border-radius:10px;cursor:pointer}li[aria-selected=true]{background:#eeecfd}
b{font-weight:600;display:block;overflow-wrap:anywhere}small{display:block;color:#6e6e73;font-size:12.5px;overflow-wrap:anywhere}
span{display:block;font-size:14px;overflow-wrap:anywhere}mark{background:#ffe27a;color:#1d1d1f;border-radius:3px}
@media (prefers-color-scheme:dark){dialog{background:#1c1c1e;color:#f5f5f7;box-shadow:0 0 0 1px #fff3,0 24px 70px #000}
.top{border-color:#2e2e31}p,small,button{color:#98989d}button{box-shadow:inset 0 0 0 1px #48484a}li[aria-selected=true]{background:#33305c}}`;
  const make = (tag, props, ...kids) => { const e = Object.assign(document.createElement(tag), props || {}); e.append(...kids); return e; };
  const build = () => {
    host = document.createElement('cerebro-search');
    const root = host.attachShadow({mode: 'closed'}), sheet = new CSSStyleSheet();
    sheet.replaceSync(css); root.adoptedStyleSheets = [sheet];         // allowed even where a page forbids styles
    input = make('input', {type: 'text', placeholder: 'Find in this copy', autocomplete: 'off', spellcheck: false});
    input.setAttribute('aria-label', 'Find in this copy');
    note = make('p'); note.setAttribute('role', 'status');
    list = make('ul'); list.setAttribute('role', 'listbox'); list.setAttribute('aria-label', 'Places found');
    const shut = make('button', {type: 'button', textContent: 'Close', onclick: hide});
    box = make('dialog', null, make('div', {className: 'top'}, input, shut), note, list);
    box.setAttribute('aria-label', 'Find in this copy');
    box.addEventListener('click', e => { if (e.target === box) { const r = box.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) hide(); } });
    input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(look, 150); });
    root.append(box);
  };
  const pick = i => { at = i; [...list.children].forEach((li, n) => { li.setAttribute('aria-selected', n === at);
    if (n === at) li.scrollIntoView({block: 'nearest'}); }); };
  const go = i => { const r = results[i]; if (!r) return;
    try { sessionStorage.setItem('__cb_look_for', JSON.stringify([r.open, r.marks.length ? r.snippet.slice(...r.marks[0]) : ''])); } catch (e) {}
    hide();
    if (window.__cbOpenFound) return window.__cbOpenFound(r);
    if (r.open.split('#')[0] === location.href.split('#')[0] && r.open === location.href) return mark();
    location.href = r.open; };
  const line = r => { const s = make('span'); let p = 0;
    for (const [a, b] of r.marks) { s.append(r.snippet.slice(p, a), make('mark', null, r.snippet.slice(a, b))); p = b; }
    s.append(r.snippet.slice(p)); return s; };
  const look = async () => {
    const words = input.value.trim(), mine = ++turn;
    if (!words) { results = []; list.replaceChildren(); note.textContent = 'Type a word to look for. "Words in quotes" must stand together.'; note.hidden = false; return; }
    let got; try { got = await window.__cbFind(words); } catch (e) { got = null; }
    if (mine !== turn) return;
    results = got || [];
    note.hidden = results.length > 0;
    note.textContent = got ? 'Nothing in this copy has these words.' : 'The search is not available here.';
    list.replaceChildren(...results.map((r, i) => { const li = make('li', {onclick: () => go(i), onmousemove: () => { if (at !== i) pick(i); }},
      make('b', null, r.title), make('small', null, r.address + (r.kind === 'state' ? '  -  shown after pressing "' + r.state + '"' : r.kind === 'file' ? '  -  file' : '')), line(r));
      li.setAttribute('role', 'option'); return li; }));
    pick(results.length ? 0 : -1);
  };
  const show = words => { if (!host) build();
    if (!host.isConnected) document.documentElement.append(host);
    if (!box.open) box.showModal();                                    // on top of whatever the site shows
    if (words) input.value = words;
    input.focus(); input.select(); look(); };
  const hide = () => { if (box && box.open) box.close(); if (host) host.remove(); };
  const mark = () => { let w; try { w = JSON.parse(sessionStorage.getItem('__cb_look_for')); sessionStorage.removeItem('__cb_look_for'); } catch (e) {}
    if (!w || !w[1] || w[0].split('#')[0] !== location.href.split('#')[0]) return;
    let n = 0; const t = setInterval(() => { if (window.find(w[1], false, false, true) || ++n > 20) clearInterval(t); }, 250); };
  // Keys typed into the panel are not for the site.
  for (const type of ['keydown', 'keyup', 'keypress']) window.addEventListener(type, e => {
    if (!host || e.target !== host) return;
    e.stopImmediatePropagation();
    if (type !== 'keydown' || e.isComposing) return;
    if (e.key === 'Escape') { e.preventDefault(); hide(); }
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault();
      if (results.length) pick((at + (e.key === 'ArrowDown' ? 1 : -1) + results.length) % results.length); }
    else if (e.key === 'Enter' && document.activeElement === host && at >= 0 && !e.composedPath()[0].matches?.('button')) { e.preventDefault(); go(at); }
  }, true);
  for (const type of ['focusin', 'focusout']) window.addEventListener(type, e => { if (host && e.target === host) e.stopImmediatePropagation(); }, true);
  Object.defineProperty(window, '__cbSearchPanel', {value: {show, hide}});
  if (document.readyState === 'complete') mark(); else window.addEventListener('load', mark, {once: true});
})();"""

_KEY_JS = r"""(() => { const want = %s;
  window.addEventListener('keydown', e => {
    if (e.key.toLowerCase() !== want.key || e.shiftKey !== want.shift || e.altKey !== want.alt || (e.ctrlKey || e.metaKey) !== want.ctrl) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (window === top && window.__cbSearchPanel) window.__cbSearchPanel.show(); else window.__cbShowSearch();
  }, true); })();"""


class Panel:
    """The search panel of one browser window. Made by install_panel()."""

    def __init__(self, context, store, on_open=None, key="ctrl+shift+f"):
        self.context, self.store, self.on_open = context, store, on_open
        context.expose_binding("__cbFind", lambda source, words: search(store, str(words)[:500], 40))
        context.expose_binding("__cbShowSearch", lambda source: self.show(source["page"]))
        if on_open:
            context.expose_binding("__cbOpenFound", lambda source, result: on_open(source["page"], result))
        script = PANEL_JS
        if key:
            parts = key.lower().split("+")
            script += "\n" + _KEY_JS % json.dumps({"key": parts[-1], "shift": "shift" in parts, "alt": "alt" in parts,
                                                   "ctrl": "ctrl" in parts or "cmd" in parts})
        context.add_init_script(script)
        for page in context.pages:
            quiet(page.evaluate, script)

    def show(self, page, words=""):
        return page.evaluate("w => window.__cbSearchPanel.show(w)", words)

    def hide(self, page):
        return quiet(page.evaluate, "() => window.__cbSearchPanel.hide()")


def install_panel(context, store, on_open=None, key="ctrl+shift+f"):
    """Give every page of a context the search panel. Returns the Panel."""
    _ready(store)
    index_saved(store)
    return Panel(context, store, on_open, key)


# ---------------------------------------------------------------------------- the command
def _bold(snippet, marks, on):
    if not on:
        return snippet
    out, p = "", 0
    for a, b in marks:
        out += snippet[p:a] + "\033[1m" + snippet[a:b] + "\033[0m"
        p = b
    return out + snippet[p:]


def plain_window():
    """An old Windows window can't show every letter: put a question mark there instead of stopping."""
    quiet(lambda: sys.stdout.reconfigure(errors="replace"))


def _command(args):
    if not (Path(args.folder).expanduser() / FOLDER).is_dir():
        print(f"There is no recorded site in {args.folder}.")
        return 1
    plain_window()
    words = " ".join(args.words)
    with Store(args.folder) as store:
        index_saved(store)
        found = search(store, words, args.limit)
    if args.json:
        print(json.dumps(found, ensure_ascii=False, indent=1))
        return 0 if found else 1
    if not found:
        print(f"Nothing in this copy has: {words}")
        return 1
    colour = sys.stdout.isatty()
    for i, r in enumerate(found, 1):
        print(f"{i}. {r['title']}" + (f'   (shown after pressing "{r["state"]}")' if r["kind"] == "state" else
                                      "   (file)" if r["kind"] == "file" else ""))
        print(f"   {r['address']}")
        if r["snippet"]:
            print(f"   {_bold(r['snippet'], r['marks'], colour)}")
    if len(found) == args.limit:
        print(f"Only the first {args.limit} are shown; --limit shows more.")
    return 0


def register_cli(subparsers):
    p = subparsers.add_parser("search", help="find words in a copy")
    p.add_argument("folder", metavar="DIR")
    p.add_argument("words", nargs="+", metavar="WORDS", help='all of them must be there; "words in quotes" must stand together')
    p.add_argument("--limit", type=int, default=20, metavar="N", help="show at most this many places (20)")
    p.add_argument("--json", action="store_true", help="print the results for another program")
    p.set_defaults(run=_command)
