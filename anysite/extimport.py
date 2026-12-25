"""Reads a ".cerebro" file, a full copy made by the CEREBRO browser extension, into a save folder.

    read_copy(file, folder, told=None) -> {"name", "start", "pages", "exchanges", "damaged"}
    python cerebro_any.py import FILE [--out DIR]

The file is an ordinary ZIP file; what is in it is described at the top of extension/export/package.js.
It may come from somebody else, so nothing in it is trusted: no name from it is used as a path, every
body has to be what its sha256 says, and the folder must not hold a copy yet. When the reading fails,
nothing is left behind.
"""
import base64
import hashlib
import json
import re
import shutil
import sqlite3
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path

from . import canon
from .store import FOLDER, Store, page_name

FORMAT, VERSION = "cerebro-copy", 1
_SHA = re.compile(r"[0-9a-f]{64}$")
_WEB = re.compile(r"https?://", re.I)
_LONGEST_LINE = 200_000_000
_BROKEN = (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError)


class NotACopy(Exception):
    """The file cannot be read. The message can be shown to the person as it is."""


def _damaged():
    return NotACopy("This file is damaged or not complete. Copy or download it again.")


def _text(x, most=1_000_000):
    return x[:most] if isinstance(x, str) else ""


def _number(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) < 1e15 else 0


def _seconds(x):
    return _number(x) / 1000                       # the extension counts in milliseconds


def _whole(x):
    return int(_number(x))


def _thing(x):
    return x if isinstance(x, dict) else {}


def _pairs(x):
    return [[p[0], p[1]] for p in x if isinstance(p, list) and len(p) == 2 and all(isinstance(s, str) for s in p)] if isinstance(x, list) else []


def _sha(x):
    return x if isinstance(x, str) and _SHA.match(x) else None


def _json(x):
    return x if isinstance(x, str) else json.dumps(x)


def _bytes_back(x):
    if len(x) == 1 and isinstance(x.get("$bytes"), str):
        return base64.b64decode(x["$bytes"])
    return x


def _rows(z, names, name):
    """The records of one list. A line that makes no sense means that the file is damaged."""
    path = f"lists/{name}.jsonl"
    if path not in names:
        return
    with z.open(path) as f:
        while line := f.readline(_LONGEST_LINE):
            if line.strip():
                try:
                    row = json.loads(line, object_hook=_bytes_back)
                except ValueError:
                    raise _damaged() from None
                if isinstance(row, dict):
                    yield row


def _about(z):
    try:
        about = json.loads(z.read("cerebro.json"))
    except (KeyError, ValueError):
        about = None
    if not isinstance(about, dict) or about.get("format") != FORMAT:
        raise NotACopy('This is not a CEREBRO copy. Choose the file whose name ends in ".cerebro".')
    if not isinstance(about.get("version"), int) or about["version"] > VERSION:
        raise NotACopy("This copy was made by a newer version of CEREBRO. Update CEREBRO, then open the file again.")
    return about


@contextmanager
def _one_step(store):
    with store.lock:
        store.run("BEGIN")
        try:
            yield
        except BaseException:
            store.run("ROLLBACK")
            raise
        store.run("COMMIT")


def read_copy(path, folder, told=None):
    """Read the file into this folder, which must not hold a copy yet. told(done, total) hears how far it is."""
    folder = Path(folder).expanduser()
    if (folder / FOLDER).exists():
        raise NotACopy(f"There is a copy in {folder} already. Choose another folder.")
    was_there = folder.exists()
    try:
        z = zipfile.ZipFile(path)
    except FileNotFoundError:
        raise NotACopy(f"There is no file {path}.") from None
    except (zipfile.BadZipFile, OSError):
        raise NotACopy('This is not a CEREBRO copy, or it is not complete. Choose the file whose name ends in ".cerebro".') from None
    with z:
        about = _about(z)
        sizes = {i.filename: i.file_size for i in z.infolist()}
        need, near = sum(sizes.values()), next(p for p in (folder.absolute(), *folder.absolute().parents) if p.exists())
        if need > shutil.disk_usage(near).free:
            raise NotACopy(f"There is not enough room on this computer for this copy. It needs {need / 1e6:.0f} MB.")
        store = Store(folder)
        try:
            got = _fill(store, z, about, sizes, told or (lambda done, total: None))
            store.checkpoint(final=True)
            store.close()
            return got
        except BaseException as e:
            store.forget()
            shutil.rmtree(folder / FOLDER, ignore_errors=True)
            if not was_there:
                try:
                    folder.rmdir()
                except OSError:
                    pass
            if isinstance(e, (*_BROKEN, sqlite3.Error, ValueError, TypeError, RecursionError)):
                raise _damaged() from e
            raise


def _keep_body(store, z, sha, content_type):
    """Take one body out of the file. False: it is not what it should be."""
    part, h = store.scratch(".part"), hashlib.sha256()
    try:
        with z.open("bodies/" + sha) as f, open(part, "wb") as out:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
                out.write(block)
        if h.hexdigest() != sha:
            return False
        if part.stat().st_size < 5_000_000:
            store.add_body(part.read_bytes(), content_type)
        else:
            store.add_body_file(part, sha)
        return True
    except _BROKEN:
        return False
    finally:
        part.unlink(missing_ok=True)


def _fill(store, z, about, names, told):
    was = _thing(about.get("record"))
    for v in _rows(z, names, "volatile"):
        if _text(v.get("family")) and _text(v.get("field")):
            store.learn_volatile(v["family"], v["field"])

    # The files first: nothing in the lists may point at one that is not there.
    types = {}
    for x in _rows(z, names, "exchanges"):
        if _sha(x.get("body")):
            types[x["body"]] = next((v for k, v in _pairs(x.get("headers")) if k.lower() == "content-type"), "")
        if _sha(x.get("request_body")):
            types.setdefault(x["request_body"], _text(x.get("request_type")) or "text/plain")
    have, damaged = set(), 0
    for i, (sha, kind) in enumerate(types.items()):
        if "bodies/" + sha in names and _keep_body(store, z, sha, kind):
            have.add(sha)
        else:
            damaged += 1
        told(i + 1, len(types))

    presses, sockets = {}, {}
    with _one_step(store):
        for x in _rows(z, names, "pages"):
            if _WEB.match(_text(x.get("address"))):
                store.run("INSERT OR IGNORE INTO pages(address,title,how,came_from,document,first_seen,last_seen,note) VALUES(?,?,?,?,?,?,?,?)",
                          (page_name(_text(x["address"])), _text(x.get("title"), 1000), _text(x.get("how"), 20), page_name(_text(x.get("came_from"))),
                           page_name(_text(x.get("document"))), _seconds(x.get("first_seen")), _seconds(x.get("last_seen")), _text(x.get("note"), 1000)))
        for x in _rows(z, names, "presses"):
            presses[_whole(x.get("id"))] = store.run(
                "INSERT INTO presses(page,control,label,changed,visit,time,state) VALUES(?,?,?,?,?,?,?)",
                (page_name(_text(x.get("page"))), _json(x.get("control") or ""), _text(x.get("label"), 1000), _json(x.get("changed") or ""),
                 _whole(x.get("visit")), _seconds(x.get("time")), _text(x.get("state"), 20))).lastrowid
        for x in _rows(z, names, "exchanges"):
            _exchange(store, x, have, presses)
        for x in _rows(z, names, "sockets"):
            address = _text(x.get("address"))
            sockets[_whole(x.get("id"))] = store.run(
                "INSERT INTO sockets(address,key,page,protocol,time,visit,state) VALUES(?,?,?,?,?,?,?)",
                (address, canon.canonical_key("SOCKET", address), page_name(_text(x.get("page"))), _text(x.get("protocol"), 500),
                 _seconds(x.get("time")), _whole(x.get("visit")), _text(x.get("state"), 20))).lastrowid
        for x in _rows(z, names, "frames"):
            data, socket = x.get("data"), sockets.get(_whole(x.get("socket")))
            if socket and isinstance(data, (str, bytes)):
                store.run("INSERT INTO frames(socket,direction,kind,data,ms) VALUES(?,?,?,?,?)",
                          (socket, "out" if x.get("direction") == "out" else "in", "text" if isinstance(data, str) else "bytes", data, _whole(x.get("ms"))))
        for x in _rows(z, names, "refused"):
            store.run("INSERT OR IGNORE INTO refused(method,address,key,page,reason,detail,press,time,times) VALUES(?,?,?,?,?,?,?,?,?)",
                      (_text(x.get("method"), 20), _text(x.get("address")), _text(x.get("key")), page_name(_text(x.get("page"))), _text(x.get("reason"), 1000),
                       _text(x.get("detail"), 1000), presses.get(x.get("press") if isinstance(x.get("press"), int) else None),
                       _seconds(x.get("time")), _whole(x.get("times")) or 1))
        for x in _rows(z, names, "losses"):
            store.run("INSERT OR IGNORE INTO losses(method,address,key,page,resource_type,reason,detail,time,times) VALUES(?,?,?,?,?,?,?,?,?)",
                      (_text(x.get("method"), 20), _text(x.get("address")), _text(x.get("key")), page_name(_text(x.get("page"))), _text(x.get("type"), 20),
                       _text(x.get("reason"), 1000), _text(x.get("detail"), 1000), _seconds(x.get("time")), _whole(x.get("times")) or 1))
        store.set_meta("environment", json.dumps(_thing(was.get("environment"))))
        store.set_meta("storage", json.dumps(_thing(was.get("storage"))))
        store.set_meta("name", _text(was.get("name"), 200))
    n = store.counts()
    return {"name": _text(was.get("name"), 200), "start": _text(was.get("start")), "pages": n["pages"], "exchanges": n["exchanges"], "damaged": damaged}


def _exchange(store, x, have, presses):
    address = _text(x.get("address"))
    if not _WEB.match(address):
        return
    body, asked = _sha(x.get("body")), _sha(x.get("request_body"))
    ok, method = body is None or body in have, _text(x.get("method"), 20).upper() or "GET"
    if not ok:
        store.lose(address, "This was damaged in the file that the copy came in.", method, _text(x.get("page")), _text(x.get("type"), 20))
        body = None
    asked = asked if asked in have else None
    request_type, page = _text(x.get("request_type"), 500), page_name(_text(x.get("page")))
    headers = {k: v for k, v in _thing(x.get("request_headers")).items() if isinstance(v, str)}
    press = x.get("press")
    number = store.run(
        "INSERT INTO exchanges(method,address,request_headers,request_body,request_type,status,headers,body,size,body_state,time,page,visit,"
        "resource_type,variant,source,press) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (method, address, json.dumps(headers), asked, request_type, _whole(x.get("status")) if ok else 0, json.dumps(_pairs(x.get("headers"))), body,
         store.body_size(body) if body else 0, _text(x.get("body_state"), 20) if ok else "failed", _seconds(x.get("time")), page, _whole(x.get("visit")),
         _text(x.get("type"), 20), _text(x.get("variant"), 5000), "worker" if x.get("source") == "worker" else "site",
         presses.get(press) if isinstance(press, int) else None)).lastrowid
    store._rename(number, method, address, asked, request_type)


# ---------------------------------------------------------------------------- the command
def _free_folder(name):
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name).strip(" .")[:80] or "copy"
    for i in range(1, 1000):
        folder = Path(base if i == 1 else f"{base} ({i})")
        if not folder.exists():
            return folder
    raise NotACopy("Choose a folder for the copy with --out.")


def _import(args):
    try:
        folder = Path(args.out) if args.out else _free_folder(Path(args.file).stem)
        got = read_copy(args.file, folder)
    except NotACopy as e:
        print(e)
        return 1
    print(f'Read the copy "{got["name"]}" into {folder}: {got["pages"]} pages, {got["exchanges"]} requests.')
    if got["damaged"]:
        print(f"{got['damaged']} files in it were damaged and are missing now.")
    return 0


def register_cli(subparsers):
    p = subparsers.add_parser("import", help='read a copy made by the browser extension (a file whose name ends in ".cerebro")')
    p.add_argument("file", metavar="FILE")
    p.add_argument("--out", metavar="DIR", help="the folder to put it in (default: a new one here, named after the file)")
    p.set_defaults(run=_import)
