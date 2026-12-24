"""What every made-up site is built from.

A site is a Site object with routes on it:

    SITE = Site("plain", "http://plain.test/", ["plain.test"], "about it in one line")

    @SITE.get("plain.test/lessons/{n}")
    def lesson(ask, n):
        return page("Lesson " + n, "<h1>...</h1>")

A route may return a str (a page), a dict or list (JSON) or a Reply. `ask` is the request:
ask.query, ask.form(), ask.json(), ask.cookies, ask.headers, ask.body.

ask.count("write:like") adds one to a counter. Every request is counted anyway, as
"GET plain.test/lessons/1"; the extra names are for things that must be told apart. A name that
starts with "write:" means the visitor's account was changed, so it must stay at zero while a
site is copied. ask.secret(value) notes something that must never end up in the saved copy.

SITE.sheet is the answer sheet (see sheet() at the end of this file for what it holds).
"""
import base64
import hashlib
import hmac
import html as _html
import io
import json
import re
import struct
import threading
import time
import zipfile
import zlib
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qsl

MEDIA = Path(__file__).resolve().parent / "media"


class Reply:
    """An answer. body: bytes or str. headers: a dict, or a list of pairs when one repeats.
    stream: a function given write(bytes) for answers that arrive bit by bit.
    socket: a function given a Socket, for a WebSocket."""

    def __init__(self, body=b"", type="text/html; charset=utf-8", status=200, headers=(), *,
                 ranges=False, keep=False, stream=None, socket=None):
        self.body = body.encode() if isinstance(body, str) else body
        self.type, self.status = type, status
        self.headers = list(headers.items()) if isinstance(headers, dict) else list(headers)
        self.ranges = ranges            # answers "part of the file" requests with a 206
        self.keep = keep                # may be kept by the browser: gets an ETag, answers 304
        self.stream, self.socket = stream, socket


class Ask:
    """One request, as a route sees it."""

    def __init__(self, site, method, host, path, raw_query, headers, body):
        self.site, self.method, self.host, self.path = site, method, host, path
        self.raw_query, self.headers, self.body = raw_query, headers, body
        self.query = dict(parse_qsl(raw_query, keep_blank_values=True))
        jar = SimpleCookie()
        try:
            jar.load(headers.get("Cookie", ""))
        except Exception:
            pass
        self.cookies = {k: v.value for k, v in jar.items()}

    def form(self):
        return dict(parse_qsl(self.body.decode("utf-8", "replace"), keep_blank_values=True))

    def json(self):
        try:
            return json.loads(self.body or b"{}")
        except ValueError:
            return {}

    def count(self, name, by=1):
        self.site.count(name, by)

    def secret(self, value):
        self.site.secrets.add(value)
        return value


class Site:
    def __init__(self, name, start, hosts, about):
        self.name, self.start, self.hosts, self.about = name, start, hosts, about
        self.routes, self.sheet, self.lock = [], {}, threading.RLock()
        self.on_reset = None
        self.reset()

    def reset(self):
        """Counters to zero and everything the site remembers forgotten."""
        with self.lock:
            self.counts, self.log, self.secrets, self.state = {}, [], set(), {}
        if self.on_reset:
            self.on_reset(self.state)

    def count(self, name, by=1):
        with self.lock:
            self.counts[name] = self.counts.get(name, 0) + by

    def on(self, method, address):
        """Decorator: answer `method` requests for "host/path"; {name} stands for one part of the
        path, {name*} for the whole rest of it."""
        host, _, path = address.partition("/")
        rx = re.sub(r"\\\{(\w+)\\\*\\\}", r"(?P<\1>.*)", re.escape("/" + path))
        rx = re.compile(re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^/]+)", rx) + r"\Z")

        def add(fn):
            self.routes.append((method, host, rx, fn))
            return fn
        return add

    def get(self, address):
        return self.on("GET", address)

    def post(self, address):
        return self.on("POST", address)

    def asset(self, address, body, type, **more):
        """A file that never changes."""
        body = body.encode() if isinstance(body, str) else body
        self.on("GET", address)(lambda ask, **_: Reply(body, type, keep=True, **more))
        return body

    def answer(self, ask):
        for method, host, rx, fn in self.routes:
            m = rx.match(ask.path) if host == ask.host else None
            if m and (method == ask.method or (method == "GET" and ask.method == "HEAD")):
                r = fn(ask, **m.groupdict())
                if isinstance(r, (dict, list)):
                    return Reply(json.dumps(r), "application/json")
                return r if isinstance(r, Reply) else Reply(r)
        return Reply(page("Page not found", "<h1>Page not found</h1><p>There is nothing at this address.</p>"),
                     status=404)


def page(title, body, head=""):
    """A small plain page."""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{_html.escape(title)}</title>'
            f'<meta name="viewport" content="width=device-width">{head}</head><body>{body}</body></html>')


def redirect(to, status=302, headers=()):
    more = list(headers.items()) if isinstance(headers, dict) else list(headers)
    return Reply(b"", status=status, headers=[("Location", to)] + more)


def attachment(body, name, type):
    """A file the browser saves instead of showing. The name is sent the way real sites send it."""
    from urllib.parse import quote
    plain = name.encode("ascii", "replace").decode().replace("?", "_")
    return Reply(body, type, ranges=True, headers={
        "Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}"})


def sha256(body):
    return hashlib.sha256(body).hexdigest()


def noise(seed, size):
    """`size` bytes that look random but are the same every time."""
    out = b"".join(hashlib.sha256(f"{seed}/{i}".encode()).digest() for i in range(size // 32 + 1))
    return out[:size]


def picture(seed, width=48, height=32):
    """A small PNG, different for every seed. Packed by hand so the bytes are the same on every
    computer, whatever version of zlib it has."""
    a, b, c = hashlib.sha256(str(seed).encode()).digest()[:3]
    raw = b"".join(b"\0" + bytes(v for x in range(width)
                                 for v in ((a + 3 * x) % 256, (b + 5 * y) % 256, (c + x * y) % 256))
                   for y in range(height))
    packed = b"\x78\x01"
    for i in range(0, len(raw), 65535):
        part = raw[i:i + 65535]
        packed += struct.pack("<BHH", i + 65535 >= len(raw), len(part), len(part) ^ 0xFFFF) + part
    packed += struct.pack(">I", zlib.adler32(raw))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", packed) + chunk(b"IEND", b""))


def pdf(title, *lines):
    """A real one-page PDF with these words on it."""
    text = "BT /F1 18 Tf 60 760 Td 24 TL " + " ".join(
        "(" + re.sub(r"([()\\])", r"\\\1", t) + ") Tj T*" for t in (title,) + lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(text)} >>\nstream\n{text}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, at = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    table = f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{n:010d} 00000 n \n" for n in at)
    return out + (table + f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF\n").encode()


def pack(files):
    """A ZIP of {name: bytes}, the same bytes every time."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for name, body in files.items():
            info = zipfile.ZipInfo(name, (2024, 1, 1, 0, 0, 0))
            info.create_system = 3
            z.writestr(info, body)
    return buf.getvalue()


def word_document(*lines):
    """A small Word document."""
    paras = "".join(f"<w:p><w:r><w:t>{_html.escape(t)}</w:t></w:r></w:p>" for t in lines)
    return pack({
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/'
        'package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
        'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/'
        'document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/'
        'package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.'
        f'org/wordprocessingml/2006/main"><w:body>{paras}</w:body></w:document>'})


def web_token(claims, key=b"made-up key"):
    """A signed sign-in token (JWT) like the ones real sites hand out."""
    def b64(b):
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    head = b64(b'{"alg":"HS256","typ":"JWT"}') + "." + b64(json.dumps(claims).encode())
    return head + "." + b64(hmac.new(key, head.encode(), "sha256").digest())


def now():
    return time.time()


def sheet(site, *, sign_in=None, pages=(), states=(), files=(), never=(), gaps=(), limits=(), not_pages=()):
    """Fills in site.sheet, the answer sheet. Everything in it is plain JSON:

    start, hosts, about   the site
    sign_in     {"login_url", "user", "password"} or None
    pages       [{"address", "must_show": [words], ...}]: open the address, wait, and these words are
                there. Optional: "must_run" (a script expression that must come true), "must_not_show",
                "once" (words that must be there exactly once), "how" (steps to do first).
    states      [{"id", "page", "how": [steps], "must_show": [...]}]: what appears only after using
                the page. Each starts from the page freshly opened. "held_is_fine": the engine may
                refuse the press as long as it says so.
                Steps: {"press": css}, {"hover": css}, {"opens": css} (a press that opens a new tab; go on there),
                {"choose": css, "value": v}, {"scroll": "bottom" or css},
                {"wait_for": words}, {"play": css, "to": seconds}, {"seek": css, "to": seconds},
                {"download": css, "sha256": of the file that must arrive, "name": of it}; any may
                have "times" and "frame" (the host name of the frame to do it in).
    files       [{"address", "name", "bytes", "sha256", "counts": true when a download uses up an
                allowance}]: must be in the copy byte for byte. "extra": nice to have, only reported.
                "linked": no page shows it, it is only behind a link. "link_changes": its address
                carries a signature that is different every time; "address" is the part before the "?".
    never       [{"counter", "means", "sprung_by": {"page", "how"}}]: must stay at zero. sprung_by is how
                a person would set it off, and is used to check that the trap works.
    gaps        [{"address", "why"}]: cannot be saved; the engine must say so instead of
                passing off the error page as the real one.
    limits      [{"counter", "most", "means"}]: may happen, but no more often than this.
    not_pages   addresses that are linked but are neither pages nor files (say why in "why").
    """
    site.sheet = {
        "site": site.name, "about": site.about, "start": site.start, "hosts": site.hosts,
        "sign_in": sign_in, "pages": list(pages), "states": list(states), "files": list(files),
        "never": list(never), "gaps": list(gaps), "limits": list(limits), "not_pages": list(not_pages)}


def saved_file(address, body, name=None, counts=False, extra=False, **more):
    """One entry for the "files" list of an answer sheet."""
    d = {"address": address, "name": name or address.split("?")[0].rsplit("/", 1)[-1],
         "bytes": len(body), "sha256": sha256(body)}
    if counts:
        d["counts"] = True
    if extra:
        d["extra"] = True
    return dict(d, **more)


def members_only(site, user, password, cookie, *, login="/login", home="/", host=None, extra_cookies=()):
    """Gives a site a sign-in form with a password, and returns signed_in(ask)."""
    host = host or site.hosts[0]

    def form(ask, note=""):
        back = ask.query.get("next", home)
        return page("Sign in", f"""<h1>Sign in</h1>{note}<form method="post" action="{login}">
<input type="hidden" name="next" value="{_html.escape(back)}">
<p><label>Email <input type="email" name="user" autocomplete="username"></label></p>
<p><label>Password <input type="password" name="password" autocomplete="current-password"></label></p>
<button type="submit">Sign in</button></form>""")

    @site.get(host + login)
    def show(ask):
        return Reply(form(ask), headers={"Cache-Control": "no-store"})

    @site.post(host + login)
    def check(ask):
        f = ask.form()
        ask.count("sign-in tries")
        if f.get("user") != user or f.get("password") != password:
            return Reply(form(ask, "<p>That email or password is not right.</p>"), status=403)
        n = site.state["sessions"] = site.state.get("sessions", 0) + 1
        value = ask.secret(sha256(f"{site.name} session {n}".encode())[:40])
        site.state.setdefault("open", {})[value] = {"views": 0, "number": n}
        ask.secret(password)
        back = f.get("next") or home
        return redirect(back if back.startswith("/") and not back.startswith("//") else home, 303, [
            ("Set-Cookie", f"{cookie}={value}; Path=/; HttpOnly; SameSite=Lax")] + [
            ("Set-Cookie", c) for c in extra_cookies])

    def signed_in(ask):
        return site.state.get("open", {}).get(ask.cookies.get(cookie))
    return signed_in
