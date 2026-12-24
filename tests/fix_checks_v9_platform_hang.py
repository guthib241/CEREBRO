"""Checks that CEREBRO starts on every kind of computer and never waits for something that can't come.

    python tests/fix_checks_v9_platform_hang.py [path/to/cerebro.py]

Everything happens on this computer: no internet, no real website. Takes about half a minute.
"""
import builtins
import contextlib
import http.server
import importlib.util
import io
import os
import re
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here / "no_internet"))
import no_internet  # noqa: E402,F401 - nothing here can leave this computer

prog = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent / "cerebro.py").resolve()
work = Path(tempfile.mkdtemp(prefix="cerebro-v9-"))
os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "private")
sys.argv = [str(prog)]
spec = importlib.util.spec_from_file_location("cerebro", prog)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
fails = []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        fails.append(what)


def section(fn):
    """One group of checks; if it breaks off, that is a FAIL too and the others still run."""
    try:
        fn()
    except BaseException as e:  # noqa: BLE001
        check(False, f"{fn.__name__} broke off: {type(e).__name__}: {str(e)[:200]}")
    finally:
        c.STOP.pending = False
        c.STOP.halt.clear()


def grabber(out, *more):
    """The real thing, with its real options, without starting a run."""
    got = []
    real, sys.argv = c.run_with_retries, [str(prog), "https://site.example/", "--out", str(out), "--no-site-agent", *more]
    c.run_with_retries = got.append
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            c.main()
    finally:
        c.run_with_retries, sys.argv = real, [str(prog)]
    c.LOG_FILE = None
    return c.Grabber(got[0])


# ---------- the files that open the offline copy ----------
def launchers():
    real = Path.write_text

    def on_windows(self, text, *a, **k):           # what Windows does to line ends in text files
        return self.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    for start, want in (("https://site.example/", "offline/index.html"),
                        ("https://site.example/Course%20Home/", "offline/Course%20Home/index.html"),
                        ("https://site.example/cours/fran%C3%A7ais/", "offline/cours/fran%C3%A7ais/index.html")):
        out = work / ("launch" + c.short_hash(start))
        out.mkdir()
        g = c.Grabber.__new__(c.Grabber)
        g.out, g.start, g.host, g.twin, g.offline, g.max_path = out, start, "site.example", "www.site.example", out / "offline", 1000
        Path.write_text = on_windows
        try:
            g.write_launchers()
        finally:
            Path.write_text = real
        bat = (out / "Open website offline (Windows).bat").read_bytes()
        line = next(x for x in bat.decode().splitlines() if x.startswith("start"))
        # cmd: '%%' is a percent sign, '%2' is the second argument (empty), '%C3%' a variable (empty)
        shown = re.sub(r"%%|%\d|%[^%\s\"]*%", lambda m: "%" if m.group(0) == "%%" else "", line)
        check(shown.endswith(f'/{want}"'), f"the Windows file opens the start page {start} ({shown[9:]})")
    check(b"\r\r" not in bat and b"\r\n" in bat, "the Windows file has Windows line ends, once")
    sh = (out / "Open website offline (Mac-Linux).command").read_bytes()
    check(b"\r" not in sh and sh.startswith(b"#!/usr/bin/env bash\n"),
          "the Mac/Linux file made on Windows has no Windows line ends (it couldn't start with them)")


# ---------- a site whose certificate Python can't check ----------
class Quiet(http.server.BaseHTTPRequestHandler):
    hits = []

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")
    do_HEAD = do_GET

    def log_message(self, *a):
        pass


def certificate():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    srv.handle_error = lambda *a: Quiet.hits.append(1)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(here / "no_internet" / "players.pem"))
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"https://127.0.0.1:{srv.server_address[1]}/"
    net = c.Net()
    net.probe = url
    t = threading.Thread(target=quietly(net.wait), daemon=True)
    with contextlib.redirect_stdout(io.StringIO()):
        t.start()
        t.join(8)
        waiting = t.is_alive()
        c.STOP.halt.set()
        t.join(5)
        c.STOP.halt.clear()
    check(not waiting and net.drops == 0, "a certificate that can't be checked is not taken for 'no internet'")
    if waiting:
        srv.shutdown()
        return check(False, "...and a file from there fails at once, in plain words (not tried: it would wait for ever)")
    g = grabber(work / "cert")
    old, c.NET.probe = c.NET.probe, url
    t0, said = time.monotonic(), ""
    try:
        g.download_file(url + "a.pdf", "documents", "", work, url)
    except RuntimeError as e:
        said = str(e)
    c.NET.probe = old
    check("certificate" in said and "Max retries" not in said and time.monotonic() - t0 < 10,
          f"...and a file from there fails at once, in plain words ({said[:60]}...)")
    srv.shutdown()
    # a connection that breaks off in the middle of the greeting IS the connection
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(5)

    def hang_up():
        while True:
            try:
                k, _ = s.accept()
            except OSError:
                return
            k.recv(100)
            k.close()
    threading.Thread(target=hang_up, daemon=True).start()
    check(not c.Net.reachable(f"https://127.0.0.1:{s.getsockname()[1]}/"), "a connection that breaks off still counts as dropped")
    s.close()
    check(not c.Net.reachable("http://127.0.0.1:9/"), "...and so does one where nothing answers")


def quietly(fn, result=None):
    def go():
        try:
            fn()
            if result is not None:
                result.append("returned")
        except KeyboardInterrupt:
            if result is not None:
                result.append("stopped")
    return go


# ---------- free space ----------
def small_drives():
    real = shutil.disk_usage
    sizes = {}
    usage = type(real("/"))
    shutil.disk_usage = lambda p: usage(sizes[str(p)][0], sizes[str(p)][0] - sizes[str(p)][1], sizes[str(p)][1])
    said = io.StringIO()
    try:
        stick, tmp, big = str(work / "stick"), str(work / "memory"), str(work / "big")
        d = c.Disk()
        sizes.update({stick: (2_900_000_000, 2_800_000_000), tmp: (1_000_000_000, 990_000_000), big: (10**12, 10**11)})
        d.watch((stick, 3 * 10**9), (tmp, 2 * 10**9), (big, 3 * 10**9))
        check(d.low() is None, "a small drive that is nearly empty is not called full")
        sizes[stick] = (2_900_000_000, 50_000_000)
        check(d.low() is not None, "...a small drive that really is full still is")
        t = threading.Thread(target=quietly(d.ready), daemon=True)
        with contextlib.redirect_stdout(said):
            t.start()
            time.sleep(1.5)
            c.STOP.halt.set()
            t.join(5)
            c.STOP.halt.clear()
        check(stick in said.getvalue(), "...and the message names the folder on that drive, not just '/'")
        check(not re.search(r"\b0 GB", said.getvalue()), "...with an amount that makes sense")
        sizes[stick], sizes[big] = (2_900_000_000, 2_800_000_000), (10**12, 10**9)
        check(d.low() is not None, "a big drive still keeps its 3 GB")
    finally:
        shutil.disk_usage = real


# ---------- Ctrl+C at the moment a wait begins ----------
def stop_while_waiting():
    def tried(make, gate, what):
        for who in ("the main program", "another agent"):
            x = make()
            res = []
            with contextlib.redirect_stdout(io.StringIO()):
                if who == "the main program":
                    c.STOP.pending = True
                    quietly(x[1], res)()
                    c.STOP.pending = False
                else:
                    c.STOP.halt.set()
                    t = threading.Thread(target=quietly(x[1], res), daemon=True)
                    t.start()
                    t.join(20)
                    c.STOP.halt.clear()
            check(res == ["stopped"] and getattr(x[0], gate).is_set(),
                  f"{what}: stopped in {who}, the others are not left waiting for ever")

    def net():
        n = c.Net()
        n.probe = "http://127.0.0.1:9/"
        return n, n.wait

    def disk():
        d = c.Disk()
        d.watch((work, 10))
        d.low = lambda: (work, 1, 10)
        return d, d.ready
    tried(net, "up", "no internet")
    tried(disk, "ok", "no space")


# ---------- a folder dragged into the window ----------
def dragged_folder():
    copy = work / "My Drive (Ann's)" / "SiteBackup"
    (copy / "_agent_state").mkdir(parents=True)
    (copy / "_agent_state" / "progress.json").write_text("{}")

    def typed(first):
        answers, said = [first], io.StringIO()

        def fake(prompt=""):
            if not answers:
                raise EOFError
            return answers.pop(0)
        old = builtins.input, sys.stdin
        builtins.input, sys.stdin = fake, types.SimpleNamespace(isatty=lambda: True)
        try:
            with contextlib.redirect_stdout(said):
                c.add_videos_only(types.SimpleNamespace(out=str(work / "nope"), url=None))
        except EOFError:
            return "asked again", said.getvalue()
        except SystemExit:
            return "found", said.getvalue()
        finally:
            builtins.input, sys.stdin = old
        return "found", said.getvalue()
    if os.name != "nt":
        mac = re.sub(r"([ ()'])", r"\\\1", str(copy)) + " "
        check(typed(mac)[0] == "found", "a folder dragged in on a Mac (My\\ Drive) is found")
    check(typed(str(copy))[0] == "found" and typed(f'"{copy}"')[0] == "found", "...typed or in quotes too")
    how, said = typed(str(work / "not here"))
    check(how == "asked again" and "not here" in said, "a folder without a copy: it says so before asking again")


# ---------- LIST.csv open in Excel ----------
def excel_open():
    out = work / "excel"
    g = grabber(out)
    page = "https://site.example/"
    g.pages.append({"url": page, "title": "Home", "folder": "site", "parent": None, "offline_files": [], "snaps": {}})
    g.page_index[page] = g.pages[-1]
    a = g.add_item("https://site.example/a.pdf", "documents", page)
    b = g.add_item("https://site.example/b.pdf", "documents", page)
    with contextlib.redirect_stdout(io.StringIO()):
        g.write_list()
    new = g.add_item("https://site.example/new.pdf", "documents", page)
    before = (out / "LIST.csv").read_bytes()
    locked, real_open, real_replace, real_unlink = {"LIST.csv"}, builtins.open, Path.replace, Path.unlink

    def no(p):
        if Path(p).name in locked:
            raise PermissionError(13, "Permission denied", str(p))

    def open_(f, mode="r", *x, **k):
        if isinstance(f, (str, Path)) and re.search("[wax+]", mode):
            no(f)
        return real_open(f, mode, *x, **k)

    def replace(self, target):
        no(target)
        return real_replace(self, target)

    def unlink(self, *x, **k):
        no(self)
        return real_unlink(self, *x, **k)
    said = io.StringIO()
    builtins.open, Path.replace, Path.unlink = open_, replace, unlink
    try:
        with contextlib.redirect_stdout(said):
            try:
                g.write_list()
                ok = True
            except OSError:
                ok = False
            try:
                g.write_reports()
            except OSError:
                pass
    finally:
        builtins.open, Path.replace, Path.unlink = real_open, real_replace, real_unlink
    check(ok, "LIST.csv is open in Excel: the run carries on")
    check("Excel" in said.getvalue(), "...it says to close it in Excel")
    check((out / "files_manifest.csv").exists() and (out / "NOT_SAVED.csv").exists(), "...the other reports are still written")
    check((out / "LIST.csv").read_bytes() == before, "...the open file is left whole")
    beside = out / "LIST (new).csv"
    check(beside.exists() and "new.pdf" in beside.read_text("utf-8-sig"), "...the new list is next to it")
    with contextlib.redirect_stdout(io.StringIO()):
        g.apply_list_edits()
    check(new["status"] == "listed" and a["status"] == "listed", "...a file only the new list has is not taken for one you removed")
    for name in ("LIST.csv", "LIST (new).csv"):       # rows deleted by the user, in whichever list
        if (out / name).exists():
            rows = (out / name).read_text("utf-8-sig").splitlines()
            gone = "b.pdf" if name == "LIST.csv" else "new.pdf"
            (out / name).write_text("\n".join(r for r in rows if gone not in r), "utf-8-sig")
    with contextlib.redirect_stdout(io.StringIO()):
        g.apply_list_edits()
    check([x["status"] for x in (a, b, new)] == ["listed", "skipped", "skipped"], "...and rows you do delete stay out, in either list")
    with contextlib.redirect_stdout(io.StringIO()):
        g.write_list()
    check("new.pdf" in (out / "LIST.csv").read_text("utf-8-sig") and not beside.exists(),
          "Excel closed: LIST.csv is written again and the stand-in is gone")
    # one report that breaks doesn't take the others with it
    (out / "NOT_SAVED.csv").unlink(missing_ok=True)
    g.write_todo = lambda *a, **k: 1 / 0
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            g.write_reports()
        except ZeroDivisionError:
            pass
    check((out / "NOT_SAVED.csv").exists(), "one report that can't be made doesn't stop the others")


# ---------- too old a Python ----------
def old_python():
    r = subprocess.run([sys.executable, "-c", "import sys, runpy; sys.version_info = (3, 8, 10, 'final', 0); p = sys.argv[1]; "
                        "sys.argv = [p, '--help']; runpy.run_path(p, run_name='__main__')", str(prog)],
                       capture_output=True, text=True, timeout=120)
    check(r.returncode != 0 and "too old" in r.stderr and "Traceback" not in r.stderr,
          "Python 3.8: a plain message at the start, not a crash after mapping")
    for name in ("start_windows.bat", "add_videos_windows.bat"):
        t = (prog.parent / name).read_text("utf-8")
        tests = re.findall(r'-c "import sys([^"]*)"', t)
        check(tests and all("(3, 10)" in x for x in tests), f"{name} only takes Python 3.10 or newer")


# ---------- start_mac_linux.sh on a computer that keeps its Python to itself ----------
FAKE_PYTHON = r"""#!/bin/bash
# plays python3 of a computer that doesn't let programs add parts to it (Homebrew, Debian, Ubuntu)
me="$0"; case "$me" in *.venv*) mine=.venv/parts;; *) mine="$SHIM/parts";; esac
echo "$(case "$me" in *.venv*) echo venv;; *) echo system;; esac) $*" >> "$SHIM/calls"
case "$1 $2" in
  "-c "*version_info*) exit "${TOO_OLD:-0}";;
  "-c "*import*) [ -e "$mine" ];;
  "-m pip") [ "$3" = --version ] && exit 0
     case "$me" in *.venv*) [ -z "$NO_NET" ] && touch .venv/parts;; *) echo "error: externally-managed-environment" >&2; exit 1;; esac;;
  "-m venv") [ -n "$NO_VENV" ] && exit 1; mkdir -p .venv/bin; cp "$SHIM/python3" .venv/bin/python;;
  "-m playwright") [ -e "$mine" ];;
  "cerebro.py "*) [ -e "$mine" ] && echo "CEREBRO RUNS";;
  *) exit 0;;
esac
"""


def starter():
    bash = shutil.which("bash")
    if os.name == "nt" or not bash:
        return print("(start_mac_linux.sh: not checked on this computer)")
    n = [0]

    def run(script="start_mac_linux.sh", again=None, **env):
        n[0] += 1
        box = again or work / f"starter{n[0]}"
        shim = box / "shim"
        if not again:
            (box / "app").mkdir(parents=True)
            shim.mkdir()
            for f in ("start_mac_linux.sh", "add_videos_mac_linux.sh"):
                shutil.copy(prog.parent / f, box / "app" / f)
            for name in ["python3"] + [f"python3.{k}" for k in range(10, 15)]:
                (shim / name).write_text(FAKE_PYTHON)
                (shim / name).chmod(0o755)
            for name in ("ffmpeg", "brew", "apt-get"):
                (shim / name).write_text("#!/bin/sh\nexit 0\n")
                (shim / name).chmod(0o755)
        if env.pop("parts", None):
            (shim / "parts").touch()
        (shim / "calls").write_text("")
        r = subprocess.run([bash, str(box / "app" / script), "x"], input="\n\n", capture_output=True, text=True, timeout=60,
                           env={"PATH": f"{shim}:/usr/bin:/bin", "SHIM": str(shim), "HOME": str(box), **env})
        return box, r.stdout + r.stderr, r.returncode, (shim / "calls").read_text()
    box, said, code, calls = run()
    check("CEREBRO RUNS" in said and code == 0 and "venv cerebro.py" in calls,
          "a Python that lets nobody add parts to it: they go into .venv and CEREBRO runs from there")
    _, said, code, calls = run(again=box)
    check("CEREBRO RUNS" in said and "pip install" not in calls, "...the second time nothing is fetched again")
    _, said, code, calls = run("add_videos_mac_linux.sh", again=box)
    check("CEREBRO RUNS" in said and "venv cerebro.py" in calls, "...and add_videos_mac_linux.sh uses the same parts")
    _, said, code, calls = run(parts=1)
    check("CEREBRO RUNS" in said and "venv" not in calls.replace("-m venv", ""), "parts that are there already are used as they are")
    for what, env in (("no internet", {"NO_NET": "1"}), ("no .venv possible", {"NO_VENV": "1"})):
        _, said, code, calls = run(**env)
        check(code != 0 and "cerebro.py" not in calls and "Couldn't get the parts" in said, f"{what}: it stops and says why")
    _, said, code, calls = run(TOO_OLD="1")
    check(code != 0 and "older than" in said and "cerebro.py" not in calls, "too old a Python: it stops and says so")
    check(all(os.stat(prog.parent / f).st_mode & stat.S_IXUSR for f in ("start_mac_linux.sh", "add_videos_mac_linux.sh")),
          "both starters can still be started")


# ---------- the tests themselves: no internet ----------
def tests_stay_here():
    note = work / "outside.txt"
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(here / "no_internet"), str(here / "fake_ytdlp")]),
               CEREBRO_TEST_OUTSIDE=str(note), HTTPS_PROXY="http://127.0.0.1:1", CEREBRO_TEST_PLAYERS="127.0.0.1:1")
    code = """
import os, requests, urllib.request, yt_dlp
for go in (lambda: requests.get("https://example.com/", timeout=5), lambda: requests.get("http://1.1.1.1/", timeout=5),
           lambda: urllib.request.urlopen("https://player.vimeo.com/video/1", timeout=5),
           lambda: yt_dlp.YoutubeDL({}).extract_info("https://player.vimeo.com/video/1")):
    try:
        go(); print("REACHED")
    except Exception as e:
        print("stopped")
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    own = {"executable_path": os.environ["CEREBRO_BROWSER"]} if os.environ.get("CEREBRO_BROWSER") else {}
    b = p.chromium.launch(headless=True, **own)
    for u in ("https://example.com/", "http://93.184.216.34/", "https://player.vimeo.com/video/1"):
        try:
            b.new_page().goto(u, timeout=15000); print("REACHED")
        except Exception as e:
            print("stopped")
    b.close()
"""
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=180)
    check(r.stdout.split() == ["stopped"] * 7, f"a program and a browser started by the tests can't leave this computer "
          f"({r.stdout.split()} {r.stderr[-200:]})")
    check(note.exists() and "example.com" in note.read_text(), "...and what they asked for is noted")
    for f in ("check.py", "kapow_check.py", "kapow_resume.py", "kapow_offline.py", "kapow_units.py"):
        check("no_internet" in (here / f).read_text("utf-8"), f"tests/{f} is cut off from the internet")


try:
    for fn in (launchers, certificate, small_drives, stop_while_waiting, dragged_folder, excel_open, old_python, starter,
               tests_stay_here):
        section(fn)
finally:
    shutil.rmtree(work, ignore_errors=True)
print("RESULT:", "ALL GOOD" if not fails else f"{len(fails)} problem(s)")
sys.exit(1 if fails else 0)
