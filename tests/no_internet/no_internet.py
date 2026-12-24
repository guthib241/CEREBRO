"""Cuts a test off from the internet: only this computer (127.0.0.1, localhost) can be reached.

A test puts this folder on the PYTHONPATH of the programs it starts (sitecustomize.py then loads
it in each of them), or imports it itself. From then on, whatever the page or the program asks for:
  - Python can't look up or connect to any other computer
  - a browser started with Playwright can't either
  - other programs (ffmpeg) are sent to a proxy that isn't there

CEREBRO_TEST_PLAYERS=127.0.0.1:PORT  the video players' own addresses (PLAYERS below) are answered
                                     by the fake site at that address - in the browser only
CEREBRO_TEST_OUTSIDE=FILE            every outside address Python asked for is noted in this file
"""
import os
import socket

PLAYERS = ("player.vimeo.com", "fast.wistia.com", "fast.wistia.net")
NOWHERE = ("127.0.0.1", 9)              # nothing listens there

for k in [k for k in os.environ if k.lower() in ("http_proxy", "https_proxy", "all_proxy", "ftp_proxy")]:
    del os.environ[k]                   # (a proxy on this computer would be a way out)
os.environ["http_proxy"] = "http://%s:%d" % NOWHERE
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"


def is_here(host):
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    host = (host or "").lower().strip("[]").rstrip(".")
    return host in ("", "localhost", "::1", "0.0.0.0", "::") or host.startswith("127.") or host.endswith(".localhost")


def note(where):
    f = os.environ.get("CEREBRO_TEST_OUTSIDE")
    if f:
        try:
            with open(f, "a", encoding="utf-8") as fh:
                fh.write(f"{where}\n")
        except OSError:
            pass


def only_here(real):
    def look_up(host, *a, **k):
        if not is_here(host):
            note(host if isinstance(host, str) else repr(host))
            raise socket.gaierror(socket.EAI_NONAME, "(test) Name or service not known: there is no internet here")
        return real(host, *a, **k)
    return look_up


def connect_here(real):
    def connect(self, address, *a):
        if isinstance(address, tuple) and (not is_here(address[0]) or address[:2] == NOWHERE):
            note("%s:%s" % address[:2] if address[:2] != NOWHERE else "an address asked for through the proxy")
            raise ConnectionRefusedError(111, "(test) there is no internet here")
        return real(self, address, *a)
    return connect


def browser_args():
    """What keeps a Chromium on this computer - and shows it the fake site's own video players."""
    rules = ["EXCLUDE localhost", "EXCLUDE 127.0.0.1"]
    at = os.environ.get("CEREBRO_TEST_PLAYERS")
    if at:
        rules += [f"MAP {h} {at}" for h in PLAYERS]
    args = ["--no-proxy-server", "--host-resolver-rules=" + ", ".join(rules + ["MAP * ~NOTFOUND"])]
    return args + (["--ignore-certificate-errors"] if at else [])      # (the players' certificate is made up)


def cut_off_browsers():
    try:
        from playwright.sync_api._generated import BrowserType
    except ImportError:
        return

    def wrap(real):
        def launch(self, *a, **k):
            k["args"] = list(k.get("args") or []) + browser_args()
            return real(self, *a, **k)
        return launch
    BrowserType.launch = wrap(BrowserType.launch)
    BrowserType.launch_persistent_context = wrap(BrowserType.launch_persistent_context)


if not getattr(socket, "_cerebro_no_internet", False):
    socket._cerebro_no_internet = True
    socket.getaddrinfo = only_here(socket.getaddrinfo)
    socket.gethostbyname = only_here(socket.gethostbyname)
    socket.gethostbyname_ex = only_here(socket.gethostbyname_ex)
    socket.socket.connect = connect_here(socket.socket.connect)
    socket.socket.connect_ex = connect_here(socket.socket.connect_ex)
    cut_off_browsers()
