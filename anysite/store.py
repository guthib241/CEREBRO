"""Where a recorded site is kept: every request with its answer, the pages, presses, sockets, the
browser's own settings, and an honest list of what was not saved.

    s = Store(save_folder)                 open or start the copy in this folder
    s.add_exchange(method, address, status, headers, body, ...) -> number     one request and its answer
    s.find(method, address, body=None, content_type="", ...) -> Answer        look an answer up
    s.add_body(data) / s.add_body_file(path) -> sha256       keep a body (each is kept once)
    s.read_body(sha, start=0, end=None) -> bytes             any part of it, without loading the rest
    s.body_size(sha), s.body_path(sha), s.iter_body(sha, start, end)
    s.name_body(sha, "Files/PDF/Guide.pdf")  give a body a name people can find; it stays part of the copy
    s.body_place(sha) -> "Files/..."         where it was put, or ""
    s.join_bodies([sha, ...]) -> sha         the pieces of a video as one file; each piece can still be read
    s.before_snapshot                        functions to call when everything is clean, before a snapshot
    s.add_page(address, title, how)         s.pages()        pages that were opened
    s.add_press(page, control, label, ...)  s.presses(page)  buttons that were pressed
    s.add_socket(address, page) -> number   s.add_frame(socket, direction, data, ms)   s.sockets(address)
    s.set_environment({...})                s.environment()  window size, language, time zone, time...
    s.set_storage({...})                    s.storage()      cookies, localStorage, IndexedDB
    s.refuse(...)                           s.refused()      held back by the safety gate
    s.lose(address, reason, ...)            s.losses()       not saved, and why
    s.learn_volatile(family, field)         s.volatile_for(family)
    s.note_secrets(request_headers, headers, body)     remember the sign-in values in an answer that is not kept
    s.add_secret(value, why)                a sign-in value that must never reach the save folder
    s.ensure_table("CREATE TABLE IF NOT EXISTS ...")   for other modules' own tables; then s.run / s.rows
    s.checkpoint(final=False)               write the state into the save folder, in one step
    s.close()
    s.forget()                              remove this computer's private part (sign-in values included)

Two places on disk:
  the private folder (CEREBRO's own, on this computer)  the working database, sign-in values, and text
                                                        answers not yet cleaned of sign-in values
  <save folder>/_capture/   capture.sqlite (a finished snapshot, replaced in one step, never open while
                            it is being synced), bodies/ (named by their sha256), copy.json
Opening a copy on another computer reads the snapshot into that computer's private folder.
All methods may be called from several threads.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import uuid
from collections import namedtuple
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import canon
from .privacy import Redactor, names_a_secret, secrets_in_text

SCHEMA = 1
FOLDER = "_capture"

# rung: "exact", "loose" (parameters learned to be volatile left out), "nearest" (only when asked for),
# or "miss". exchange is the row found (or None); count says how many answers were candidates.
Answer = namedtuple("Answer", "rung exchange count")

_TABLES = """
CREATE TABLE IF NOT EXISTS meta(name TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS places(sha TEXT PRIMARY KEY, place TEXT);
CREATE TABLE IF NOT EXISTS parts(sha TEXT PRIMARY KEY, whole TEXT, start INTEGER);
CREATE TABLE IF NOT EXISTS exchanges(
  id INTEGER PRIMARY KEY, method TEXT, address TEXT, family TEXT, key TEXT, strict TEXT, loose TEXT,
  request_headers TEXT, request_body TEXT, request_type TEXT,
  status INTEGER, headers TEXT, body TEXT, size INTEGER, body_state TEXT,
  time REAL, page TEXT, visit INTEGER, resource_type TEXT, variant TEXT, source TEXT, press INTEGER);
CREATE INDEX IF NOT EXISTS ex_key ON exchanges(key);
CREATE INDEX IF NOT EXISTS ex_loose ON exchanges(loose);
CREATE INDEX IF NOT EXISTS ex_family ON exchanges(family);
CREATE INDEX IF NOT EXISTS ex_page ON exchanges(page);
CREATE TABLE IF NOT EXISTS bodies(sha TEXT PRIMARY KEY, size INTEGER, text INTEGER, saved INTEGER, scrubbed INTEGER);
CREATE TABLE IF NOT EXISTS pages(
  id INTEGER PRIMARY KEY, address TEXT UNIQUE, title TEXT, how TEXT, came_from TEXT, document TEXT,
  first_seen REAL, last_seen REAL, note TEXT);
CREATE TABLE IF NOT EXISTS presses(
  id INTEGER PRIMARY KEY, page TEXT, control TEXT, label TEXT, changed TEXT, visit INTEGER, time REAL, state TEXT);
CREATE TABLE IF NOT EXISTS sockets(
  id INTEGER PRIMARY KEY, address TEXT, key TEXT, page TEXT, protocol TEXT, time REAL, visit INTEGER, state TEXT);
CREATE INDEX IF NOT EXISTS so_key ON sockets(key);
CREATE TABLE IF NOT EXISTS frames(
  id INTEGER PRIMARY KEY, socket INTEGER, direction TEXT, kind TEXT, data BLOB, ms INTEGER);
CREATE INDEX IF NOT EXISTS fr_socket ON frames(socket);
CREATE TABLE IF NOT EXISTS refused(
  id INTEGER PRIMARY KEY, method TEXT, address TEXT, key TEXT, page TEXT, reason TEXT, detail TEXT, press INTEGER,
  time REAL, times INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS re_once ON refused(key, page, reason);
CREATE TABLE IF NOT EXISTS losses(
  id INTEGER PRIMARY KEY, method TEXT, address TEXT, key TEXT, page TEXT, resource_type TEXT, reason TEXT,
  detail TEXT, time REAL, times INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS lo_once ON losses(key, reason);
CREATE TABLE IF NOT EXISTS volatile(family TEXT, field TEXT, same_answer INTEGER, seen INTEGER, PRIMARY KEY(family, field));
"""

# Request headers that make one address give different answers (a whole page, or only a piece of it).
_VARIANT = ("x-inertia", "x-inertia-partial-data", "x-inertia-partial-component", "hx-request", "hx-target",
            "turbo-frame", "x-pjax", "x-pjax-container", "rsc", "next-router-prefetch", "x-livewire", "x-up-target",
            "x-method-override", "x-http-method-override", "soapaction", "x-amz-target", "next-action")
_SECRET_HEADER = re.compile(r"token|auth|secret|session|csrf|xsrf|api-?key|password|signature|credential", re.I)
_NEVER_KEPT = {"cookie", "authorization", "proxy-authorization", "x-api-key"}


class NewerCopy(Exception):
    """The folder was written by a newer CEREBRO than this one."""


def private_dir():
    """CEREBRO's own folder on this computer, outside every copy (the same one cerebro.py uses)."""
    if os.environ.get("CEREBRO_PRIVATE_DIR"):
        return Path(os.environ["CEREBRO_PRIVATE_DIR"])
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "CEREBRO"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "CEREBRO"
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "cerebro"


def variant_of(request_headers):
    """The headers of a request that choose which form of the answer the site sends, as one string."""
    low = {k.lower(): v for k, v in (request_headers or {}).items()}
    return "&".join(f"{h}={low[h]}" for h in _VARIANT if low.get(h))


def _replace(src, dst):
    """Put a finished file in place in one step; a virus scanner or sync program may hold it a moment."""
    for i in range(20):
        try:
            return os.replace(src, dst)
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.25)


def _sha_of_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _is_text(data, content_type):
    ct = (content_type or "").lower()
    if re.match(r"(image/(?!svg)|video/|audio/|font/|application/(pdf|zip|wasm|octet-stream|x-protobuf|grpc))", ct):
        return False
    if len(data) > 30_000_000 or b"\0" in data[:4096]:
        return False
    if re.search(r"text|json|xml|javascript|ecmascript|html|svg|form-urlencoded|mpegurl|graphql", ct):
        return True
    try:
        data[:4096].decode("utf-8")
        return True
    except UnicodeDecodeError as e:
        return e.start > 4090


class Store:
    def __init__(self, save_folder):
        self.save = Path(save_folder).expanduser().resolve()
        self.folder = self.save / FOLDER
        self.lock = threading.RLock()
        note = self._folder_note()
        self.id = note.get("id") or self._unfinished() or uuid.uuid4().hex
        self.private = self._private_for(self.id)
        self.private.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.private, 0o700)
        except OSError:
            pass
        self._name_file().write_text(self.id, "utf-8")
        self._import(note)
        self.db = sqlite3.connect(self.private / "work.sqlite", check_same_thread=False, timeout=60,
                                  isolation_level=None)
        self.db.row_factory = sqlite3.Row
        for p in ("journal_mode=WAL", "synchronous=NORMAL", "secure_delete=ON", "temp_store=MEMORY"):
            self.db.execute("PRAGMA " + p)
        self.db.executescript(_TABLES)
        found = int(self.get_meta("schema") or SCHEMA)
        if found > SCHEMA:
            self.db.close()
            raise NewerCopy(self._too_new(found))
        self.set_meta("schema", SCHEMA)
        self.set_meta("id", self.id)
        self._volatile = {}
        for r in self.rows("SELECT family, field FROM volatile"):
            self._volatile.setdefault(r["family"], set()).add(r["field"])
        self.redactor = Redactor(self._read_secrets())
        self._new_secrets = False
        self.before_snapshot, self._not_found = [], set()
        self.closed = False

    # ------------------------------------------------------------------ opening and saving
    def _too_new(self, found):
        return (f"The copy in {self.save} was made by a newer version of CEREBRO (its format is {found}, this "
                f"program knows {SCHEMA}). Nothing was changed. Update CEREBRO, then open it again.")

    def _folder_note(self):
        try:
            note = json.loads((self.folder / "copy.json").read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        if int(note.get("schema") or 0) > SCHEMA:
            raise NewerCopy(self._too_new(note["schema"]))
        return note

    def _private_for(self, number):
        return private_dir() / "captures" / hashlib.sha256(f"{number}|{self.save}".encode()).hexdigest()[:32]

    def _name_file(self):
        return private_dir() / "captures" / (hashlib.sha256(str(self.save).encode()).hexdigest()[:32] + ".id")

    def _unfinished(self):
        """The id of a recording into this folder that stopped before its first snapshot. (One that had
        a snapshot, in a folder that has none now, was deleted by the person: start afresh.)"""
        try:
            number = self._name_file().read_text("utf-8").strip()
            db = sqlite3.connect((self._private_for(number) / "work.sqlite").as_uri() + "?mode=ro", uri=True)
            try:
                row = db.execute("SELECT value FROM meta WHERE name='snapshot'").fetchone()
            finally:
                db.close()
            return None if row else number
        except (OSError, sqlite3.Error):
            return None

    def forget(self):
        """Remove what this computer keeps about this copy: the working database and the sign-in
        values. The save folder stays, as it was at the last checkpoint."""
        self.close()
        shutil.rmtree(self.private, ignore_errors=True)
        self._name_file().unlink(missing_ok=True)

    def _import(self, note):
        """Take over the snapshot in the save folder when it is newer than what this computer has."""
        snap, work = self.folder / "capture.sqlite", self.private / "work.sqlite"
        if not snap.is_file():
            return
        have = -1
        if work.is_file():
            try:
                db = sqlite3.connect(work)
                row = db.execute("SELECT value FROM meta WHERE name='snapshot'").fetchone()
                have = int(row[0]) if row else 0
                db.close()
            except (sqlite3.Error, ValueError):
                have = -1
        if have >= int(note.get("snapshot") or 0):
            return
        fresh = self.private / "work.new"
        shutil.copyfile(snap, fresh)
        db = sqlite3.connect(fresh)
        try:
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("damaged")
        except sqlite3.DatabaseError as e:
            db.close()
            fresh.unlink()
            if have >= 0:
                return                             # keep working with this computer's own state
            raise RuntimeError(f"The saved index {snap} is damaged ({e}). If the folder is synced, wait until "
                               "syncing has finished and try again.") from None
        db.close()
        for old in ("work.sqlite-wal", "work.sqlite-shm"):
            (self.private / old).unlink(missing_ok=True)
        _replace(fresh, work)

    def _read_secrets(self):
        try:
            return json.loads((self.private / "secrets.json").read_text("utf-8"))
        except (OSError, ValueError):
            return []

    def _write_secrets(self):
        tmp = self.private / "secrets.part"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.redactor.dump(), f)
        _replace(tmp, self.private / "secrets.json")

    def run(self, sql, args=()):
        """Change something in the database; gives back the cursor (.lastrowid, .rowcount)."""
        with self.lock:
            return self.db.execute(sql, args)

    def rows(self, sql, args=()):
        """Read from the database: a list of rows (row["name"])."""
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        got = self.rows(sql, args)
        return got[0][0] if got else None

    def ensure_table(self, sql):
        """Other modules: create your own table (CREATE TABLE IF NOT EXISTS ...). It is saved with the
        copy like the rest. Name it after your module, and never put sign-in values in it."""
        with self.lock:
            self.db.executescript(sql)

    def get_meta(self, name, default=None):
        got = self.rows("SELECT value FROM meta WHERE name=?", (name,))
        return got[0][0] if got else default

    def set_meta(self, name, value):
        self.run("INSERT OR REPLACE INTO meta VALUES(?,?)", (name, str(value)))

    def checkpoint(self, final=False):
        """Clean everything recorded so far of sign-in values, move it into the save folder and replace
        the snapshot there. final=True also goes over what was already saved, with every sign-in value
        learned since. Returns what could not be cleaned: [(address, what)]."""
        with self.lock:
            self._write_secrets()
            left = self._scrub(everything=final or self._new_secrets)
            self._new_secrets = False
            for f in self.before_snapshot:
                f()
            number = int(self.get_meta("snapshot") or 0) + 1
            self.set_meta("snapshot", number)
            self.set_meta("saved_at", time.time())
            self.set_meta("not_cleaned", json.dumps(left))
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.private / "snapshot.part"
            tmp.unlink(missing_ok=True)
            self.db.execute("VACUUM INTO ?", (str(tmp),))
            near = self.folder / ".capture.part"   # same disk as the target, so the last step is one step
            shutil.copyfile(tmp, near)
            tmp.unlink()
            _replace(near, self.folder / "capture.sqlite")
            note = self.folder / ".copy.part"
            note.write_text(json.dumps({"id": self.id, "schema": SCHEMA, "snapshot": number,
                                        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                        "what": "A recorded website. Open it with CEREBRO."}, indent=1), "utf-8")
            _replace(note, self.folder / "copy.json")
            return left

    def close(self):
        if not self.closed:
            self.closed = True
            shutil.rmtree(self.private / "pieces", ignore_errors=True)
            with self.lock:
                self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    # ------------------------------------------------------------------ sign-in values
    def add_secret(self, value, why="sign-in value", password=False):
        """A sign-in value (cookie, token, password) that must never reach the save folder."""
        with self.lock:
            if self.redactor.add(value, why, password=password):
                self._new_secrets = True
                self._write_secrets()
                return True
            return False

    def redact(self, data):
        """Text or bytes with every known sign-in value swapped for a harmless one of the same length."""
        with self.lock:
            return self.redactor.clean(data)

    def _scrub(self, everything):
        """Clean bodies and rows. Text bodies wait in the private folder until this has gone over them."""
        left, seals, swapped = [], None, {}
        rows = self.rows("SELECT sha, saved FROM bodies WHERE text=1" + ("" if everything else " AND saved=0"))
        for r in rows:
            path = self.body_path(r["sha"])
            if path is None:
                continue
            data = path.read_bytes()
            clean = self.redactor.clean(data)
            if clean is not data and clean != data:
                if seals is None:
                    seals = self._seals()
                if any(f"{n}-" + base64.b64encode(hashlib.new(n, data).digest()).decode() in seals for n in ("sha256", "sha384", "sha512")):
                    clean = data                   # the page checks this file byte by byte: leave it alone, say so
                    left.append((self._address_of(r["sha"]), ", ".join(self.redactor.still_in(data))))
            if clean != data:
                new = hashlib.sha256(clean).hexdigest()
                self._put_file(clean, new, saved=True)
                self.run("INSERT OR IGNORE INTO bodies VALUES(?,?,1,1,1)", (new, len(clean)))
                self.run("UPDATE bodies SET saved=1 WHERE sha=?", (new,))
                swapped[r["sha"]] = new
                self.run("UPDATE exchanges SET body=? WHERE body=?", (new, r["sha"]))
                self.run("UPDATE exchanges SET request_body=? WHERE request_body=?", (new, r["sha"]))
                self.run("DELETE FROM bodies WHERE sha=?", (r["sha"],))
                self.run("DELETE FROM places WHERE sha=?", (r["sha"],))
                path.unlink(missing_ok=True)
            elif not r["saved"]:
                self._put_file(data, r["sha"], saved=True)
                self.run("UPDATE bodies SET saved=1 WHERE sha=?", (r["sha"],))
                self._path(r["sha"], False).unlink(missing_ok=True)
        if len(self.redactor):
            self._scrub_rows(swapped)
        return left

    def _scrub_rows(self, swapped):
        clean = self.redactor.clean
        for r in self.rows("SELECT id, method, address, request_headers, headers, request_body, request_type "
                           "FROM exchanges"):
            new = (clean(r["address"]), clean(r["request_headers"]), clean(r["headers"]))
            if new != (r["address"], r["request_headers"], r["headers"]) or r["request_body"] in swapped.values():
                self.run("UPDATE exchanges SET address=?, request_headers=?, headers=? WHERE id=?", (*new, r["id"]))
                self._rename(r["id"], r["method"], new[0], r["request_body"], r["request_type"])
        done = {"exchanges", "bodies", "meta", "volatile", "places", "parts"}
        for t in self.rows("SELECT name FROM sqlite_master WHERE type='table' AND sql NOT LIKE '%VIRTUAL%' "
                           "AND name NOT LIKE 'sqlite_%'"):
            if t["name"] in done or re.search(r"_(data|idx|content|docsize|config)$", t["name"]):
                continue
            for r in self.rows(f'SELECT rowid AS _row, * FROM "{t["name"]}"'):
                for col in r.keys():
                    v = r[col]
                    if col != "_row" and isinstance(v, (str, bytes)) and len(v) >= 8 and clean(v) != v:
                        self.run(f'UPDATE OR REPLACE "{t["name"]}" SET "{col}"=? WHERE rowid=?', (clean(v), r["_row"]))
        for r in self.rows("SELECT name, value FROM meta"):
            if clean(r["value"]) != r["value"]:
                self.set_meta(r["name"], clean(r["value"]))

    def _seals(self):
        """Every integrity value a saved page mentions: files the browser checks byte by byte."""
        out = set()
        for r in self.rows("SELECT sha FROM bodies WHERE text=1"):
            p = self.body_path(r["sha"])
            if p:
                out.update(m.decode() for m in re.findall(rb"sha(?:256|384|512)-[A-Za-z0-9+/]{40,}={0,2}", p.read_bytes()))
        return out

    def _address_of(self, sha):
        return self.one("SELECT address FROM exchanges WHERE body=?", (sha,)) or sha

    # ------------------------------------------------------------------ bodies
    def _path(self, sha, saved):
        return (self.folder if saved else self.private) / "bodies" / sha[:2] / sha

    def body_path(self, sha):
        """The file a body is in, or None."""
        p, start = self._where(sha)
        if p is None or not self._part(sha)[0]:
            return p
        out = self.private / "pieces" / sha        # one piece of a joined video, taken out for whoever needs a file
        if not out.is_file():
            out.parent.mkdir(exist_ok=True)
            tmp = out.with_name(f"{sha}.{threading.get_ident()}")
            with open(p, "rb") as f, open(tmp, "wb") as g:
                f.seek(start)
                g.write(f.read(self.body_size(sha)))
            _replace(tmp, out)
        return out

    def _where(self, sha):
        """(file, where in it the body starts), or (None, 0) when the body is missing."""
        for saved in (True, False):
            p = self._path(sha, saved)
            if p.is_file():
                return p, 0
        place, size = self.body_place(sha), self.body_size(sha)
        p = self.save / place if place else None
        if p and p.is_file() and p.stat().st_size == size:
            return p, 0
        p, start = self._part(sha)
        if p or size is None or sha in self._not_found:
            return p, start
        for q in sorted((self.save / "Files").rglob("*")):      # the person has moved or renamed it
            if q.is_file() and q.stat().st_size == size and _sha_of_file(q) == sha:
                self.run("INSERT OR REPLACE INTO places VALUES(?,?)", (sha, q.relative_to(self.save).as_posix()))
                return q, 0
        self._not_found.add(sha)
        return None, 0

    def body_place(self, sha):
        return self.one("SELECT place FROM places WHERE sha=?", (sha,)) or ""

    def _part(self, sha):
        """(file, start) for a body that is one piece of a joined file, else (None, 0)."""
        r = self.rows("SELECT whole, start FROM parts WHERE sha=?", (sha,))
        p = self._where(r[0]["whole"])[0] if r and r[0]["whole"] != sha else None
        return (p, r[0]["start"]) if p else (None, 0)

    def has_body(self, sha):
        """Is the body really there? (Cheaper than body_path() for a piece of a joined video.)"""
        return self._where(sha)[0] is not None

    def name_body(self, sha, place):
        """Move a body to a name people can find ("Files/PDF/Guide.pdf", inside the save folder). It is
        still the same body, kept once. A name that is taken gets a number. Returns the place, or ""
        when the body is not ready for the save folder yet."""
        with self.lock:
            p = self._path(sha, True)
            if not p.is_file():
                return self.body_place(sha) if self._where(sha)[0] else ""
            if not self.one("SELECT saved FROM bodies WHERE sha=?", (sha,)):
                return ""
            to = self.save / place
            to.parent.mkdir(parents=True, exist_ok=True)
            n = 1
            while to.exists():
                n += 1
                to = (self.save / place).with_name(f"{Path(place).stem} ({n}){Path(place).suffix}")
            place = to.relative_to(self.save).as_posix()
            self.run("INSERT OR REPLACE INTO places VALUES(?,?)", (sha, place))
            self._not_found.discard(sha)
            _replace(p, to)
            return place

    def join_bodies(self, shas):
        """Make one file of these bodies, one after the other, and keep only that. Each of them can
        still be read as before. Returns the sha256 of the joined file."""
        path, digest = self.scratch(), hashlib.sha256()
        with open(path, "wb") as f:
            for sha in shas:
                for block in self.iter_body(sha):
                    f.write(block)
                    digest.update(block)
        whole = self.add_body_file(path, digest.hexdigest())
        with self.lock:
            at = 0
            for sha in shas:
                if sha != whole and not self.one("SELECT 1 FROM parts WHERE sha=?", (sha,)):
                    self.run("INSERT INTO parts VALUES(?,?,?)", (sha, whole, at))
                    for saved in (True, False):
                        self._path(sha, saved).unlink(missing_ok=True)
                at += self.body_size(sha)
        return whole

    def _put_file(self, data, sha, saved):
        p = self._path(sha, saved)
        if p.is_file() and p.stat().st_size == len(data):
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f".{sha[:12]}.{threading.get_ident()}.part")
        with open(tmp, "wb") as f:
            f.write(data)
        _replace(tmp, p)

    def add_body(self, data, content_type=""):
        """Keep a body; returns its sha256. Text first waits in the private folder, see checkpoint()."""
        data = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        with self.lock:
            if self.one("SELECT 1 FROM bodies WHERE sha=?", (sha,)) and self.has_body(sha):
                return sha
            text = _is_text(data, content_type)
            self._put_file(data, sha, saved=not text)
            self.run("INSERT OR REPLACE INTO bodies VALUES(?,?,?,?,0)", (sha, len(data), int(text), int(not text)))
        return sha

    def add_body_file(self, path, sha=None):
        """Keep a (big) finished file as a body, without loading it. The file is moved."""
        path = Path(path)
        sha = sha or _sha_of_file(path)
        size = path.stat().st_size
        with self.lock:
            if self.one("SELECT 1 FROM bodies WHERE sha=?", (sha,)) and self.has_body(sha):
                path.unlink()
                return sha
            if size < 5_000_000:                   # small enough to be text with a sign-in value in it
                self.add_body(path.read_bytes())
                path.unlink()
                return sha
            to = self._path(sha, True)
            to.parent.mkdir(parents=True, exist_ok=True)
            part = to.with_name(f".{sha[:12]}.part")
            shutil.move(str(path), str(part))
            _replace(part, to)
            self.run("INSERT OR REPLACE INTO bodies VALUES(?,?,0,1,0)", (sha, size))
        return sha

    def scratch(self, name=""):
        """A path in the private folder for a file that is still being written."""
        d = self.private / "scratch"
        d.mkdir(exist_ok=True)
        return d / f"{uuid.uuid4().hex}{name}"

    def body_size(self, sha):
        return self.one("SELECT size FROM bodies WHERE sha=?", (sha,))

    def read_body(self, sha, start=0, end=None):
        """The bytes from start up to (not including) end; the rest of the file is not read."""
        if not sha:
            return b""
        for again in (True, False):
            p, shift = self._where(sha)
            if p is None:
                raise FileNotFoundError(f"body {sha} is missing from the copy")
            if self._part(sha)[0]:
                size = self.body_size(sha)
                end = size if end is None else min(end, size)
            try:
                with open(p, "rb") as f:
                    f.seek(shift + start)
                    return f.read() if end is None else f.read(max(0, end - start))
            except FileNotFoundError:              # it was just given a name, or joined with others
                if not again:
                    raise

    def iter_body(self, sha, start=0, end=None, block=1 << 20):
        """The same in blocks, for sending a big file on."""
        size = self.body_size(sha) or 0
        end = size if end is None else min(end, size)
        while start < end:
            data = self.read_body(sha, start, min(end, start + block))
            if not data:
                return
            yield data
            start += len(data)

    def check_bodies(self, deep=False):
        """[sha] of bodies that are missing or cut short (deep: or whose content has changed)."""
        bad = []
        for r in self.rows("SELECT sha, size FROM bodies"):
            p, start = self._where(r["sha"])
            size = p.stat().st_size if p else -1
            if size < start + r["size"] or size != r["size"] and not self._part(r["sha"])[0]:
                bad.append(r["sha"])
            elif deep:
                h = hashlib.sha256()
                for block in self.iter_body(r["sha"]):
                    h.update(block)
                if h.hexdigest() != r["sha"]:
                    bad.append(r["sha"])
        return bad

    # ------------------------------------------------------------------ exchanges
    def note_secrets(self, request_headers, headers, body=None):
        """Remember the sign-in values in a request and its answer. Returns the request's headers as a
        dict, and the answer's headers without the cookies that scripts cannot see. Call this also for
        an answer that is itself not kept (signing in)."""
        rh = {str(k).lower(): str(v) for k, v in (request_headers or {}).items()}
        auth = re.sub(r"^\w+\s+", "", rh.get("authorization", ""))
        if auth:
            self.add_secret(auth, "Authorization header")
        for k, v in rh.items():
            if k not in _NEVER_KEPT and _SECRET_HEADER.search(k):
                self.add_secret(v, k + " header")
        kept = []
        for k, v in headers or ():
            if k.lower() == "set-cookie":
                name, _, rest = v.partition("=")
                if re.search(r";\s*httponly", rest, re.I):
                    self.add_secret(rest.split(";")[0], "cookie")
                    self.add_secret(unquote(rest.split(";")[0]), "cookie")
                    continue                       # the page's code cannot see it, so it is not needed offline
                if names_a_secret(name):
                    self.add_secret(rest.split(";")[0], "cookie")
            kept.append([k, v])
        answer_type = next((v for k, v in kept if k.lower() == "content-type"), "")
        if body and len(body) < 5_000_000 and _is_text(body, answer_type) and not re.search(r"javascript|css|svg", answer_type):
            for value, name in secrets_in_text(body.decode("utf-8", "replace")):
                self.add_secret(value, name)
        return rh, kept

    def add_exchange(self, method, address, status, headers=(), body=None, *, body_sha=None, request_headers=None,
                     request_body=None, content_type="", page="", resource_type="", body_state="complete", visit=0,
                     source="site", press=None, when=None):
        """One request and its answer.
        headers           [(name, value)] in the order the site sent them
        body / body_sha   the answer's bytes, or a body already kept
        content_type      of the REQUEST body
        body_state        complete, refetched, stream, none, partial, failed, missing
        source            "site", or "worker" when the site's own service worker made the answer
        Sign-in values in headers are left out, and those the answer hands out are remembered."""
        rh, kept = self.note_secrets(request_headers, headers, body)
        if body is not None and body_sha is None:
            body_sha = self.add_body(body, next((v for k, v in kept if k.lower() == "content-type"), ""))
        rb = None
        if request_body:
            request_body = _without_passwords(request_body, content_type)
            rb = self.add_body(request_body, content_type or "text/plain")
        safe = {k: ("[left out]" if k in _NEVER_KEPT or _SECRET_HEADER.search(k) else v) for k, v in rh.items()}
        with self.lock:
            address = self.redactor.clean(address)
            cur = self.run(
                "INSERT INTO exchanges(method,address,request_headers,request_body,request_type,status,headers,body,size,"
                "body_state,time,page,visit,resource_type,variant,source,press) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (method.upper(), address, self.redactor.clean(json.dumps(safe)), rb, content_type, int(status or 0),
                 self.redactor.clean(json.dumps(kept)), body_sha, self.body_size(body_sha) if body_sha else 0, body_state,
                 when or time.time(), page_name(page), int(visit or 0), resource_type, variant_of(rh), source, press))
            self._rename(cur.lastrowid, method, address, rb, content_type, request_body)
            return cur.lastrowid

    def _rename(self, number, method, address, request_sha, content_type, request_body=None):
        """Work out an exchange's names again (its address, its body or what is volatile has changed)."""
        if request_body is None and request_sha:
            request_body = self.read_body(request_sha)
        request_body = self.redactor.clean(request_body) if request_body else request_body
        family = canon.address_family(method, address)
        a = (method, address, request_body, content_type or "")
        self.run("UPDATE exchanges SET family=?, key=?, strict=?, loose=? WHERE id=?",
                 (family, canon.canonical_key(*a), canon.strict_key(*a),
                  canon.canonical_key(*a, volatile=self._volatile.get(family, ())), number))

    def update_exchange(self, number, **fields):
        """Change columns of an exchange that is still growing (an event stream)."""
        names = ", ".join(f"{k}=?" for k in fields)
        self.run(f"UPDATE exchanges SET {names} WHERE id=?", (*fields.values(), number))

    def exchange(self, number):
        got = self.rows("SELECT * FROM exchanges WHERE id=?", (number,))
        return Exchange(got[0]) if got else None

    def exchanges(self, where="1", args=()):
        """Exchanges in the order they were recorded; where is SQL, e.g. ("page=?", (address,))."""
        return [Exchange(r) for r in self.rows(f"SELECT * FROM exchanges WHERE {where} ORDER BY id", args)]

    def find(self, method, address, body=None, content_type="", *, page=None, nth=0, document=None, variant="",
             nearest=False):
        """The recorded answer to a request, and the rung of the ladder that gave it.
          exact    the same request (sign-in values aside)
          loose    the same but for parameters learned to change on every load; only when every
                   candidate has the very same body
          nearest  only with nearest=True: candidates differ, the first recorded one is given. Count it
                   as approximate.
          miss     not in the copy
        page, nth  the page asking and how many times it already asked: a request repeated with
                   different answers is answered in the recorded order and stays on the last one
        document   True when a page is being opened, False when it is anything else"""
        method = method.upper()
        address = self.redact(address)
        if body:
            body = self.redact(_without_passwords(body, content_type))
        a = (method, address, body, content_type)
        key = canon.canonical_key(*a)
        rows = self._candidates("key=?", (key,), document, variant)
        if not rows and method == "HEAD":
            got = self.find("GET", address, page=page, nth=nth, variant=variant, nearest=nearest)
            if got.exchange:
                return got
        if rows:
            strict = canon.strict_key(*a)
            same = [r for r in rows if r["strict"] == strict]
            if same or len({(r["body"], r["status"]) for r in rows}) == 1:
                return Answer("exact", Exchange(self._pick(same or rows, page, nth, document)), len(rows))
            if nearest:
                return Answer("nearest", Exchange(self._pick(rows, page, nth, document)), len(rows))
            return Answer("miss", None, len(rows))
        family = canon.address_family(method, address)
        volatile = self._volatile.get(family)
        if volatile:
            rows = self._candidates("loose=?", (canon.canonical_key(*a, volatile=volatile),), document, variant)
            if rows:
                if len({(r["body"], r["status"]) for r in rows}) == 1:
                    return Answer("loose", Exchange(self._pick(rows, page, nth, document)), len(rows))
                if nearest:
                    return Answer("nearest", Exchange(self._pick(rows, page, nth, document)), len(rows))
        return Answer("miss", None, len(rows))

    def _candidates(self, where, args, document, variant):
        rows = self.rows(f"SELECT * FROM exchanges WHERE {where} ORDER BY id", args)
        for better in (lambda r: r["body_state"] not in ("failed", "missing"),
                       lambda r: r["variant"] == variant,
                       lambda r: r["status"] < 400,   # a "sign in again" before the real answer is no use offline
                       lambda r: r["source"] == "worker",   # what the page really received
                       lambda r: document is None or (r["resource_type"] == "document") == document):
            good = [r for r in rows if better(r)]
            rows = good or rows
        return rows

    @staticmethod
    def _pick(rows, page, nth, document):
        if document:
            return rows[-1]
        if page:
            mine = [r for r in rows if r["page"] == page_name(page)]
            rows = mine or rows
        last = rows[-1]["visit"]
        rows = [r for r in rows if r["visit"] == last]
        return rows[min(max(nth, 0), len(rows) - 1)]

    # ------------------------------------------------------------------ volatile parameters
    def learn_volatile(self, family, field, same_answer=True):
        """A parameter (as canon.request_fields names it) that changes on every load of a page."""
        with self.lock:
            self.run("INSERT INTO volatile VALUES(?,?,?,1) ON CONFLICT(family, field) DO UPDATE SET seen=seen+1, "
                     "same_answer=min(same_answer, excluded.same_answer)", (family, field, int(same_answer)))
            have = self._volatile.setdefault(family, set())
            if field in have:
                return
            have.add(field)
            for r in self.rows("SELECT id, method, address, request_body, request_type FROM exchanges WHERE family=?",
                               (family,)):
                self._rename(r["id"], r["method"], r["address"], r["request_body"], r["request_type"])

    def volatile_for(self, family):
        return set(self._volatile.get(family, ()))

    # ------------------------------------------------------------------ pages, presses, sockets
    def add_page(self, address, title="", how="", came_from="", document="", note=""):
        """A page that was opened. how: "start", "link", "press", "in-app" (the site changed the address
        itself, without loading a page), "person". document: the page that was really loaded for it."""
        a, now = page_name(address), time.time()
        with self.lock:
            self.run("INSERT INTO pages(address,title,how,came_from,document,first_seen,last_seen,note) "
                     "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(address) DO UPDATE SET last_seen=excluded.last_seen, "
                     "title=CASE WHEN excluded.title<>'' THEN excluded.title ELSE title END, "
                     "note=CASE WHEN excluded.note<>'' THEN excluded.note ELSE note END, "
                     "how=CASE WHEN excluded.how<>'' AND (how='' OR how='in-app') THEN excluded.how ELSE how END, "
                     "document=CASE WHEN document='' THEN excluded.document ELSE document END",
                     (self.redact(a), title or "", how or "", self.redact(page_name(came_from)),
                      self.redact(page_name(document)), now, now, note or ""))
            return self.one("SELECT id FROM pages WHERE address=?", (self.redact(a),))

    def pages(self):
        return [dict(r) for r in self.rows("SELECT * FROM pages ORDER BY id")]

    def add_press(self, page, control, label="", changed="", visit=0, state="done"):
        """A press. control: how to find it again (anything JSON can hold). changed: what it did."""
        return self.run("INSERT INTO presses(page,control,label,changed,visit,time,state) VALUES(?,?,?,?,?,?,?)",
                        (self.redact(page_name(page)), _json(control), label or "", _json(changed), int(visit or 0),
                         time.time(), state)).lastrowid

    def update_press(self, number, changed=None, state=None):
        if changed is not None:
            self.run("UPDATE presses SET changed=? WHERE id=?", (_json(changed), number))
        if state is not None:
            self.run("UPDATE presses SET state=? WHERE id=?", (state, number))

    def presses(self, page=None):
        rows = self.rows("SELECT * FROM presses" + (" WHERE page=?" if page else "") + " ORDER BY id",
                         (page_name(page),) if page else ())
        return [{**dict(r), "control": _unjson(r["control"]), "changed": _unjson(r["changed"])} for r in rows]

    def add_socket(self, address, page="", protocol="", visit=0):
        return self.run("INSERT INTO sockets(address,key,page,protocol,time,visit,state) VALUES(?,?,?,?,?,?,'open')",
                        (self.redact(address), canon.canonical_key("SOCKET", self.redact(address)),
                         self.redact(page_name(page)), protocol or "", time.time(), int(visit or 0))).lastrowid

    def add_frame(self, socket, direction, data, ms=0):
        """One message. direction: "out" (page to site) or "in"."""
        kind = "text" if isinstance(data, str) else "bytes"
        self.run("INSERT INTO frames(socket,direction,kind,data,ms) VALUES(?,?,?,?,?)",
                 (socket, direction, kind, self.redact(data if kind == "text" else bytes(data)), int(ms)))

    def end_socket(self, socket, state="closed"):
        self.run("UPDATE sockets SET state=? WHERE id=?", (state, socket))

    def sockets(self, address=None):
        """Recorded sockets, each with its "frames": [(direction, data, ms)]."""
        if address:
            rows = self.rows("SELECT * FROM sockets WHERE key=? ORDER BY id",
                             (canon.canonical_key("SOCKET", self.redact(address)),))
        else:
            rows = self.rows("SELECT * FROM sockets ORDER BY id")
        return [{**dict(r), "frames": [(f["direction"], f["data"], f["ms"]) for f in self.rows(
            "SELECT * FROM frames WHERE socket=? ORDER BY id", (r["id"],))]} for r in rows]

    # ------------------------------------------------------------------ settings and browser storage
    def set_environment(self, values):
        self.set_meta("environment", json.dumps({**self.environment(), **values}))

    def environment(self):
        """viewport {width, height}, scale, user_agent, language, languages, time_zone, colour_scheme,
        reduced_motion, touch, capture_time (milliseconds)"""
        return json.loads(self.get_meta("environment") or "{}")

    def set_storage(self, state):
        """The browser's storage, in the form Playwright's storage_state() gives it, plus
        "sessionStorage": {origin: {name: value}}. HttpOnly cookies are dropped here, with their
        values remembered as sign-in values."""
        state = json.loads(json.dumps(state))
        cookies = []
        for c in state.get("cookies") or []:
            if c.get("httpOnly") or names_a_secret(c.get("name")):
                self.add_secret(c.get("value"), "cookie")
                self.add_secret(unquote(c.get("value") or ""), "cookie")
            if not c.get("httpOnly"):
                cookies.append(c)
        state["cookies"] = cookies
        pairs = [(i.get("name"), i.get("value")) for o in state.get("origins") or [] for i in o.get("localStorage") or []]
        pairs += [kv for o in (state.get("sessionStorage") or {}).values() for kv in o.items()]
        for name, value in pairs:
            if names_a_secret(re.split(r"[:./]", str(name))[-1]):
                self.add_secret(str(value).strip('"'), str(name))
            for v, n in secrets_in_text(str(value)):
                self.add_secret(v, n)
        self.set_meta("storage", self.redact(json.dumps(state)))

    def storage(self):
        return json.loads(self.get_meta("storage") or "{}")

    # ------------------------------------------------------------------ what is not in the copy
    def refuse(self, method, address, reason, page="", detail="", press=None, body=None, content_type=""):
        """Something the safety gate held back. The same thing twice is listed once, with a count."""
        key = canon.canonical_key(method, self.redact(address), body and self.redact(body), content_type)
        self.run("INSERT INTO refused(method,address,key,page,reason,detail,press,time,times) VALUES(?,?,?,?,?,?,?,?,1) "
                 "ON CONFLICT(key, page, reason) DO UPDATE SET times=times+1",
                 (method.upper(), self.redact(address), key, self.redact(page_name(page)), reason, self.redact(detail or ""),
                  press, time.time()))

    def refused(self):
        return [dict(r) for r in self.rows("SELECT * FROM refused ORDER BY id")]

    def was_refused(self, method, address, body=None, content_type=""):
        """Did the safety gate hold this request during capture? (Then it is not a gap in the copy.)"""
        key = canon.canonical_key(method, self.redact(address), body and self.redact(body), content_type)
        return bool(self.one("SELECT 1 FROM refused WHERE key=?", (key,)))

    def lose(self, address, reason, method="GET", page="", resource_type="", detail=""):
        """Something that should have been saved and was not. reason: a short plain sentence."""
        address = self.redact(address)
        self.run("INSERT INTO losses(method,address,key,page,resource_type,reason,detail,time,times) "
                 "VALUES(?,?,?,?,?,?,?,?,1) ON CONFLICT(key, reason) DO UPDATE SET times=times+1",
                 (method.upper(), address, canon.canonical_key(method, address), self.redact(page_name(page)),
                  resource_type, reason, self.redact(str(detail or "")[:500]), time.time()))

    def found_again(self, address, method="GET"):
        """Something lost before has been saved after all."""
        self.run("DELETE FROM losses WHERE key=?", (canon.canonical_key(method, self.redact(address)),))

    def losses(self):
        return [dict(r) for r in self.rows("SELECT * FROM losses ORDER BY id")]

    def counts(self):
        """The numbers "info" shows."""
        n = {t: self.one(f"SELECT count(*) FROM {t}") for t in
             ("pages", "exchanges", "presses", "sockets", "refused", "losses", "volatile")}
        n["bodies"], n["bytes"] = self.rows("SELECT count(*), coalesce(sum(size),0) FROM bodies "
                                            "WHERE sha NOT IN (SELECT sha FROM parts)")[0]
        return n


class Exchange(dict):
    """A recorded request and its answer: a dict of the table's columns, with headers as a list."""

    def __init__(self, row):
        super().__init__(dict(row))
        self["headers"] = [tuple(h) for h in json.loads(self["headers"] or "[]")]
        self["request_headers"] = json.loads(self["request_headers"] or "{}")

    @property
    def content_type(self):
        return next((v for k, v in self["headers"] if k.lower() == "content-type"), "")


def page_name(address):
    """How a page is named: its address without the #part, unless the #part is the site's own way of
    naming pages (#/lesson/3)."""
    if not address:
        return ""
    base, _, frag = address.partition("#")
    try:
        if urlsplit(base).scheme in ("http", "https"):
            base = canon.normal_address(base)
    except ValueError:
        pass
    return base + ("#" + frag if frag[:1] in ("/", "!") else "")


def _without_passwords(body, content_type):
    """A request body with the values of password fields blanked, however short they are."""
    raw = body.encode("utf-8") if isinstance(body, str) else bytes(body)
    if len(raw) > 2_000_000 or not re.search(rb"pass|pwd", raw, re.I):
        return raw
    name = rb'[\w\[\].-]*(?:password|passwd|passphrase|pwd|(?<![a-z])pass)[\w\[\].-]*'
    raw = re.sub(rb'("' + name + rb'"\s*:\s*")((?:[^"\\]|\\.)*)(")', lambda m: m[1] + b"x" * len(m[2]) + m[3], raw, flags=re.I)
    if "urlencoded" in (content_type or "").lower() or not content_type:
        raw = re.sub(rb"((?:^|&)" + name.replace(rb"[\w", rb"[%\w") + rb"=)([^&]*)", lambda m: m[1] + b"x" * len(m[2]), raw, flags=re.I)
    if "multipart" in (content_type or "").lower():
        raw = re.sub(rb'(name="' + name + rb'"[^\r\n]*\r\n(?:[^\r\n]+\r\n)*\r\n)(.*?)(\r\n--)',
                     lambda m: m[1] + b"x" * len(m[2]) + m[3], raw, flags=re.I | re.S)
    return raw


def _json(value):
    return value if isinstance(value, str) else json.dumps(value)


def _unjson(text):
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return text


def main_info(folder):
    """The text "info DIR" prints."""
    s = Store(folder)
    try:
        n, env = s.counts(), s.environment()
        when = env.get("capture_time")
        lines = [f"The copy in {s.save}",
                 f"  Recorded:            {time.strftime('%Y-%m-%d %H:%M', time.localtime(when / 1000)) if when else 'not yet'}",
                 f"  Pages opened:        {n['pages']}",
                 f"  Requests answered:   {n['exchanges']}",
                 f"  Files:               {n['bodies']} ({n['bytes'] / 1e6:.1f} MB)",
                 f"  Buttons pressed:     {n['presses']}",
                 f"  Live connections:    {n['sockets']}",
                 f"  Held back (safety):  {n['refused']}",
                 f"  Not saved:           {n['losses']}"]
        for x in s.losses()[:20]:
            lines.append(f"    - {x['address']}: {x['reason']}")
        return "\n".join(lines)
    finally:
        s.close()
