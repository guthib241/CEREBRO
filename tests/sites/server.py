"""The one small server behind every made-up site.

  python tests/sites/server.py [--port 18320] [--write-sheets]

It listens on this computer only and answers by host name (plain.test, api.spa.test, ...). Those
names do not exist, so the browser must be told where they are:

  CEREBRO_HOST_RULES="MAP *.test 127.0.0.1:18320, MAP *.localhost 127.0.0.1:18320"

It can also be used as a plain HTTP proxy (http://127.0.0.1:18320), which reaches the same sites.

Control pages, on http://127.0.0.1:18320 itself:
  /sites            the names of all sites
  /sheet/NAME       the answer sheet
  /counts/NAME      how often each address was asked for, and the extra counters
  /log/NAME         every request in order: method, address, status, bytes sent, part asked for
  /secrets/NAME     what the site handed out that must never be saved (sign-in cookies, tokens)
  /reset/NAME       counters to zero, everyone signed out

From Python:
  with Ground(port=0) as g:         # port 0: any free one
      g.rules                       # for CEREBRO_HOST_RULES or --host-resolver-rules
      g.site("plain").counts        # the same as the control pages, without asking over HTTP
"""
import argparse
import base64
import hashlib
import importlib
import json
import socket
import struct
import sys
import threading
import time
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from sites import base  # noqa: E402

SHEETS = HERE / "sheets"
ICON = base.picture("icon", 16, 16)


def load_sites():
    """{name: Site}, in the order of the file names."""
    out = {}
    for f in sorted(HERE.glob("s[0-9][0-9]_*.py")):
        s = importlib.import_module("sites." + f.stem).SITE
        out[s.name] = s
    return out


class Socket:
    """The server's end of a WebSocket: say(text) and hear(), which gives None once it is closed."""

    def __init__(self, conn, rfile):
        self.conn, self.rfile, self.lock = conn, rfile, threading.Lock()

    def say(self, text):
        data = text.encode()
        head = (struct.pack("!BB", 0x81, len(data)) if len(data) < 126
                else struct.pack("!BBH", 0x81, 126, len(data)))
        with self.lock:
            self.conn.sendall(head + data)

    def hear(self):
        while True:
            head = self.rfile.read(2)
            if len(head) < 2:
                return None
            kind, n = head[0] & 15, head[1] & 127
            if n == 126:
                n = struct.unpack("!H", self.rfile.read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self.rfile.read(8))[0]
            mask = self.rfile.read(4) if head[1] & 128 else b"\0\0\0\0"
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(self.rfile.read(n)))
            if kind == 8:
                with self.lock:
                    self.conn.sendall(b"\x88\x00")
                return None
            if kind == 1:
                return data.decode("utf-8", "replace")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    ground = None

    def log_message(self, *a):
        pass

    def any_method(self):
        try:
            self.one_request()
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = any_method

    def one_request(self):
        size = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(size) if size else b""
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        target = self.path
        if target.startswith("http://"):        # asked through us as a proxy
            u = urlsplit(target)
            host, target = u.hostname, (u.path or "/") + ("?" + u.query if u.query else "")
        path, _, query = target.partition("?")
        site = self.ground.by_host.get(host)
        if not site:
            return self.control(path) if host in ("127.0.0.1", "localhost") else self.send(
                base.Reply("This server has no such site.", "text/plain", 421))
        ask = base.Ask(site, self.command, host, path, query, self.headers, body)
        ask.count(f"{self.command} {host}{path}")
        if path == "/favicon.ico":
            reply = base.Reply(ICON, "image/png", keep=True)
        else:
            try:
                reply = site.answer(ask)
            except Exception as e:
                ask.count("server error")
                reply = base.Reply(f"The test site itself failed: {type(e).__name__}: {e}", "text/plain", 500)
        entry = {"at": round(time.time(), 3), "method": self.command, "address": f"http://{host}{target}",
                 "status": reply.status, "bytes": 0, "part": self.headers.get("Range")}
        with site.lock:
            site.log.append(entry)
        if reply.socket:
            return self.talk(reply, entry)
        self.send(reply, entry)

    def send(self, r, entry=None):
        body, status, headers = r.body, r.status, list(r.headers)
        if r.keep:
            tag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'
            headers += [("ETag", tag), ("Cache-Control", "max-age=600")]
            if self.headers.get("If-None-Match") == tag:
                status, body = 304, b""
        elif not any(k.lower() == "cache-control" for k, _ in headers):
            headers.append(("Cache-Control", "no-store"))
        part = self.headers.get("Range")
        if r.ranges and status == 200:
            headers.append(("Accept-Ranges", "bytes"))
            if part and part.startswith("bytes=") and "," not in part:
                a, _, b = part[6:].partition("-")
                size = len(body)
                first, last = (int(a), min(int(b or size - 1), size - 1)) if a else (max(0, size - int(b)), size - 1)
                if first >= size:
                    status, body = 416, b""
                    headers.append(("Content-Range", f"bytes */{size}"))
                else:
                    status, body = 206, body[first:last + 1]
                    headers.append(("Content-Range", f"bytes {first}-{last}/{size}"))
        self.send_response(status)
        if r.type and status not in (204, 304):
            self.send_header("Content-Type", r.type)
        for k, v in headers:
            self.send_header(k, v)
        if r.stream:
            self.send_header("Connection", "close")
            self.close_connection = True
        elif status not in (204, 304):
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if entry is not None:
            entry["status"] = status
        if self.command == "HEAD":
            return

        def write(data):
            self.wfile.write(data)
            self.wfile.flush()
            if entry is not None:
                entry["bytes"] += len(data)
        if r.stream:
            return r.stream(write)
        for i in range(0, len(body), 65536):    # in pieces, so "bytes" is what was really sent
            write(body[i:i + 65536])

    def talk(self, r, entry):
        key = self.headers.get("Sec-WebSocket-Key")
        if not key:
            return self.send(base.Reply("A WebSocket was expected here.", "text/plain", 426), entry)
        entry["status"] = 101
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept.decode())
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        r.socket(Socket(self.connection, self.rfile))

    def control(self, path):
        _, what, name = (path.split("/") + ["", ""])[:3]
        sites = self.ground.sites
        if what == "sites":
            out = {"sites": [{"name": s.name, "start": s.start, "about": s.about} for s in sites.values()],
                   "rules": self.ground.rules}
        elif name not in sites:
            return self.send(base.Reply("Pages here: /sites /sheet/NAME /counts/NAME /log/NAME /secrets/NAME "
                                        "/reset/NAME", "text/plain", 404))
        else:
            s = sites[name]
            if what == "reset":
                s.reset()
            with s.lock:
                out = {"sheet": s.sheet, "counts": dict(s.counts), "log": list(s.log), "secrets": sorted(s.secrets),
                       "reset": {"reset": name}}.get(what)
        self.send(base.Reply(json.dumps(out, indent=1), "application/json",
                             headers={"Date-Asked": formatdate(usegmt=True)}))


class Ground(ThreadingHTTPServer):
    """All the sites on one port. Use it with "with", or call start() and stop()."""
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(self, port=0):
        self.sites = load_sites()
        self.by_host = {h: s for s in self.sites.values() for h in s.hosts}
        super().__init__(("127.0.0.1", port), type("H", (Handler,), {"ground": self}))
        self.port = self.server_address[1]
        self.rules = ", ".join(f"MAP *.{end} 127.0.0.1:{self.port}" for end in ("test", "localhost"))

    def site(self, name):
        return self.sites[name]

    def start(self):
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
        return self

    def stop(self):
        self.shutdown()
        self.server_close()

    def __enter__(self):
        return self.start()

    def __exit__(self, *a):
        self.stop()

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, socket.timeout)):
            super().handle_error(request, client_address)


def write_sheets():
    SHEETS.mkdir(exist_ok=True)
    for s in load_sites().values():
        (SHEETS / f"{s.name}.json").write_text(json.dumps(s.sheet, indent=1, ensure_ascii=False) + "\n", "utf-8")
        print("wrote", SHEETS / f"{s.name}.json")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Serves the made-up test sites on this computer.")
    ap.add_argument("--port", type=int, default=18320)
    ap.add_argument("--write-sheets", action="store_true", help="write the answer sheets to sheets/ and stop")
    A = ap.parse_args()
    if A.write_sheets:
        write_sheets()
        sys.exit()
    g = Ground(A.port)
    for s in g.sites.values():
        print(f"{s.name:10} {s.start:32} {s.about}")
    print(f'\nCEREBRO_HOST_RULES="{g.rules}"\nControl pages: http://127.0.0.1:{g.port}/sites', flush=True)
    try:
        g.serve_forever()
    except KeyboardInterrupt:
        pass
