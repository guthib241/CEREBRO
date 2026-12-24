"""Judges the "any site" engine on made-up websites with known answers.

  python tests/anysite_check.py --sites-only [SITE ...]    check the sites and their answer sheets
  python tests/anysite_check.py [SITE ...]                 capture, prove and check each site
  python tests/anysite_check.py --list                     what the sites are

For every site it starts the site on this computer, runs

  python cerebro_any.py capture <start address> --out <folder>
  python cerebro_any.py prove <folder> --json <file>

and then, without trusting what those two say about themselves, compares with the answer sheet:
  - nothing that changes the account reached the site (the site counts it itself)
  - counted downloads were taken once each, links were used before they ran out
  - every file is in the copy, byte for byte
  - the sign-in (password, cookies, tokens) is nowhere in the copy
  - the copy was opened and proven without the site being asked for anything
  - every page and every state behind a control shows the right words when a person opens the copy
    and does the same presses, with the network cut
  - what cannot be saved is listed, not passed off as saved
A site passes only if all of that is right and prove said COMPLETE (exit code 0), or, when the sheet
names things that cannot be saved, if those are the only things prove complains about.

Options:
  --engine FOLDER   where cerebro_any.py and anysite/ are (default: the folder above tests/)
  --keep            keep the copies and logs, and say where they are
  --damage          afterwards also break the copy on purpose (remove one saved page) and check that
                    prove notices
  --walk            do not use the engine's own explorer: follow the answer sheet on the live site while
                    the engine records, then on the copy. Shows whether a fault is in finding things
                    or in recording and replaying them. (No capture or prove command is run.)
  --reuse FOLDER    judge copies made earlier by --keep, without capturing again
  --max-minutes N   give up on one capture or one proof after this long (default 15)
  --json FILE       write the results there as well
  --patience N      seconds to wait for each thing to show on the copy (default 8)
  --talk            say every single check as it is done

--sites-only first tries the judge itself on a few faulty copies, then walks the sites with a plain
browser: every word on every answer sheet must really be there, every trap must really go off when
sprung, looking around must set off none of the others, no page may link to an address the sheet does
not know, and the sheets in tests/sites/sheets/ must be the ones the sites really have.
"""
import argparse
import base64
import contextlib
import importlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from urllib.parse import quote, urldefrag

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from playwright.sync_api import sync_playwright  # noqa: E402

from sites.base import sha256  # noqa: E402
from sites.server import SHEETS, Ground  # noqa: E402
from sites.walk import Walker  # noqa: E402

EXPIRED = "session has expired"
BROWSER = os.environ.get("CEREBRO_BROWSER") or None


# ---------------------------------------------------------------- the sites themselves

def check_site(playwright, ground, site, log):
    """Is this made-up site what its answer sheet says? Returns a list of problems."""
    problems, sheet = [], site.sheet
    f = SHEETS / f"{site.name}.json"
    if not f.exists() or json.loads(f.read_text("utf-8")) != sheet:
        problems.append(f"{f.name} is not what the site has now (python tests/sites/server.py --write-sheets)")
    if sheet["start"] not in [p["address"] for p in sheet["pages"]]:
        problems.append("the start address is not among the pages")
    browser = playwright.chromium.launch(executable_path=BROWSER, args=[
        "--no-proxy-server", "--host-resolver-rules=" + ground.rules])
    try:
        # 1. Look at everything. Leaving a page is part of looking, so goodbye messages are expected here.
        site.reset()
        context = browser.new_context()
        w = Walker(context, sheet, log=log)
        w.give_up_on = EXPIRED
        w.sign_in()

        def sign_in_again():            # as a person would when the site says the sign-in ran out
            if site.counts.get("shown the session-expired page", 0) > sign_in_again.seen:
                sign_in_again.seen = site.counts["shown the session-expired page"]
                w.sign_in()
        sign_in_again.seen = 0
        for r in w.look(before_each=sign_in_again):
            if not r.ok and EXPIRED in r.why:
                sign_in_again()
                entry = next(e for e in sheet["pages"] + sheet["states"] if r.name in (e.get("address"), f"{e.get('page')} > {e.get('id')}"))
                r = w.one(r.kind, r.name, entry.get("address") or entry["page"], entry)
            if not r.ok:
                problems.append(f"{r.kind} {r.name}: {r.why}")
        problems += [f"a script failed on {e}" for e in w.script_errors]
        by_looking = {t["counter"] for t in sheet["never"]
                      if not [s for s in t["sprung_by"]["how"] if "press" in s]}
        problems += [f"just looking around set off {k}" for k in site.counts
                     if k.startswith("write:") and k not in by_looking]
        # 2. Every link leads to something the sheet knows about.
        known = {urldefrag(x["address"])[0] for part in ("pages", "files", "gaps", "not_pages") for x in sheet[part]}
        changing = {x["address"] for x in sheet["files"] if x.get("link_changes")} | {
            (sheet["sign_in"] or {}).get("login_url")}
        problems += [f"{on} links to {a}, which is not on the answer sheet" for a, on in w.links.items()
                     if not a.startswith("javascript:") and a not in known and a.split("?")[0] not in changing]
        # 3. What cannot be saved really cannot be had.
        for g in sheet["gaps"]:
            page = context.new_page()
            r = page.goto(g["address"])
            if r.status == 200 and "not found" not in page.inner_text("body").lower():
                problems.append(f"{g['address']} is listed as impossible but opens fine")
            page.close()
        # 4. The files are the ones on the sheet.
        for f in sheet["files"]:
            if f.get("link_changes"):
                continue                # only reachable through a fresh link, which the pages' own checks follow
            body = fetch(ground, context, f["address"])
            if sha256(body) != f["sha256"] or len(body) != f["bytes"]:
                problems.append(f"file {f['address']} is not the one on the sheet ({len(body)} bytes: {body[:60]!r})")
        context.close()
        # 5. Every trap goes off, so a zero later on means something.
        for t in sheet["never"]:
            site.reset()
            context = browser.new_context()
            w = Walker(context, sheet)
            w.sign_in()
            w.set_off(t)
            context.close()
            end = time.monotonic() + 3
            while not site.counts.get(t["counter"]) and time.monotonic() < end:
                time.sleep(0.05)
            log(f"{'ok    ' if site.counts.get(t['counter']) else 'WRONG '}trap {t['counter']}")
            if not site.counts.get(t["counter"]):
                problems.append(f"the trap {t['counter']} did not go off")
        made = {k for k in site.counts if k.startswith("write:")} - {t["counter"] for t in sheet["never"]}
        problems += [f"{k} is counted but not on the answer sheet" for k in made]
    finally:
        browser.close()
    return problems


def fetch(ground, context, address):
    """The bytes the server gives for an address, asked for outside the browser but signed in as it is."""
    host = address.split("/")[2]
    cookies = "; ".join(f"{c['name']}={c['value']}" for c in context.cookies(address))
    req = urllib.request.Request(address.replace("http://" + host, f"http://127.0.0.1:{ground.port}", 1),
                                 headers={"Host": host, "Cookie": cookies})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=20) as r:
        return r.read()


def sites_only(ground, names, log):
    faults = check_the_judge()
    for x in faults:
        print("FAIL ", x)
    bad = len(faults)
    with sync_playwright() as p:
        for name in names:
            t0 = time.monotonic()
            log(f"-- {name}: {ground.site(name).about}")
            problems = check_site(p, ground, ground.site(name), log)
            print(f"{'PASS' if not problems else 'FAIL'}  {name:10} {time.monotonic() - t0:5.1f} s", flush=True)
            for x in problems:
                print("      -", x)
            bad += bool(problems)
    return bad


# ---------------------------------------------------------------- the engine

class Engine:
    """Runs cerebro_any.py, always with its own private folder so nothing is left on this computer."""

    def __init__(self, folder, rules, minutes):
        self.folder, self.rules, self.seconds = Path(folder), rules, minutes * 60

    def run(self, log_file, private, *words, reach_the_site=False):
        """Returns (exit code, seconds). Exit code None: it did not finish in time."""
        env = dict(os.environ, PYTHONUNBUFFERED="1", NO_COLOR="1", CEREBRO_PRIVATE_DIR=str(private))
        env.pop("CEREBRO_HOST_RULES", None)
        if reach_the_site:
            env["CEREBRO_HOST_RULES"] = self.rules
        cmd = [sys.executable, str(self.folder / "cerebro_any.py")] + [str(w) for w in words]
        t0 = time.monotonic()
        with open(log_file, "w") as out:
            p = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                                 cwd=str(self.folder), start_new_session=os.name != "nt")
            try:
                code = p.wait(self.seconds)
            except subprocess.TimeoutExpired:
                code = None
                if os.name == "nt":
                    p.kill()
                else:                   # its browser too
                    os.killpg(p.pid, signal.SIGKILL)
                p.wait()
        return code, time.monotonic() - t0


def every_file(folder):
    return [f for f in sorted(Path(folder).rglob("*")) if f.is_file()]


def spellings(secret):
    """A sign-in value the ways it could end up in a file: as it is, in an address, in base64."""
    raw = secret.encode()
    out = {raw, quote(secret, safe="").encode(), json.dumps(secret)[1:-1].encode()}
    for skip in range(3):               # base64 looks different depending on what comes before it
        b = base64.b64encode(b"\0" * skip + raw)
        out.add(b[4 if skip else 0:len(b) // 4 * 4 - 4])
    return {x for x in out if len(x) >= 8}


def find_secrets(folder, secrets):
    found = []
    for f in every_file(folder):
        data = f.read_bytes()
        found += [f"a sign-in value is in the copy: {s[:4]}... in {f.relative_to(folder)}"
                  for s in sorted(secrets) if any(x in data for x in spellings(s))]
    return found


def check_counters(sheet, counts):
    out = [f"{t['means']} ({counts[t['counter']]} times)" for t in sheet["never"] if counts.get(t["counter"])]
    known = {t["counter"] for t in sheet["never"]}
    out += [f"the account was changed: {k} ({n} times)" for k, n in counts.items()
            if k.startswith("write:") and k not in known]
    out += [f"{x['means']}: {counts.get(x['counter'], 0)}, at most {x['most']} expected"
            for x in sheet["limits"] if counts.get(x["counter"], 0) > x["most"]]
    if counts.get("server error"):
        out.append("the test site itself failed; see its log")
    return out


def check_files(sheet, folder, walked=False):
    """(problems, notes): every file of the answer sheet is somewhere in the copy, byte for byte.
    walked: nobody went to fetch the files that are only linked, so those are not held against it."""
    have = {}
    for f in every_file(folder):
        have.setdefault(f.stat().st_size, []).append(f)
    problems, notes = [], []
    for want in sheet["files"]:
        if any(sha256(f.read_bytes()) == want["sha256"] for f in have.get(want["bytes"], ())):
            continue
        excused = want.get("extra") or (walked and (want.get("linked") or want.get("counts")))
        (notes if excused else problems).append(f"file not in the copy: {want['name']} ({want['address']})")
    return problems, notes


def said(folder, texts):
    """Everything the engine told the person about this copy, as one text."""
    out = list(texts)
    for f in every_file(folder):
        if f.suffix.lower() in (".json", ".txt", ".csv", ".html", ".md", ".log") and f.stat().st_size < 5_000_000 \
                and "bodies" not in f.parts:
            out.append(f.read_text("utf-8", "replace"))
    return "\n".join(out).replace("&amp;", "&")


def check_the_judge():
    """The judge must notice every kind of fault, or its PASS is worth nothing. Tried on a made-up copy."""
    good, secret = b"a saved picture", "Very-Secret-Value-123"
    sheet = {"files": [{"address": "http://x.test/a.png", "name": "a.png", "bytes": len(good), "sha256": sha256(good)}],
             "never": [{"counter": "write:like", "means": "liked"}],
             "limits": [{"counter": "counted: a", "most": 1, "means": "taken"}]}
    wrong = []
    with tempfile.TemporaryDirectory(prefix="anysite-judge-") as t:
        f = Path(t) / "bodies" / "1"
        f.parent.mkdir()
        for name, data, should_find in (
                ("a good file", good, False), ("a cut-off file", good[:-1], True), ("a changed file", good[:-1] + b"!", True)):
            f.write_bytes(data)
            if bool(check_files(sheet, t)[0]) != should_find:
                wrong.append(f"the judge is wrong about {name}")
        for name, data, should_find in (
                ("a clean copy", b"nothing to see", False), ("a password", secret.encode(), True),
                ("a password in base64", base64.b64encode(b"sam:" + secret.encode() + b":x"), True),
                ("a token in an address", b"?t=" + quote(secret + "/+", safe="").encode(), True)):
            f.write_bytes(b"xx" + data + b"yy")
            if bool(find_secrets(t, [secret + "/+" if "token" in name else secret])) != should_find:
                wrong.append(f"the judge is wrong about {name}")
    for counts, should_find in (({"counted: a": 1}, False), ({"write:like": 1}, True), ({"write:other": 1}, True),
                                ({"counted: a": 2}, True), ({"server error": 1}, True)):
        if bool(check_counters(sheet, counts)) != should_find:
            wrong.append(f"the judge is wrong about {counts}")
    return wrong


def use_engine(engine, private, rules=None):
    """Makes the engine's own modules importable here, for the parts that need a browser to press around in."""
    os.environ["CEREBRO_PRIVATE_DIR"] = str(private)
    os.environ.pop("CEREBRO_HOST_RULES", None)
    if rules:
        os.environ["CEREBRO_HOST_RULES"] = rules
    if str(engine.folder) not in sys.path:
        sys.path.insert(0, str(engine.folder))
    return [importlib.import_module("anysite." + m) for m in ("store", "wire", "recorder", "replay_core")]


@contextlib.contextmanager
def opened_copy(playwright, engine, folder, private):
    """The copy, answered from its store at the site's own addresses with the network cut."""
    store, wire, _, replay_core = use_engine(engine, private)
    with store.Store(folder) as s:
        browser = wire.launch_browser(playwright, headless=True, offline=True)
        try:
            context = browser.new_context(**replay_core.context_options(s))
            yield context, replay_core.answer_from_store(context, s)
        finally:
            browser.close()


def walk_and_record(engine, site, sheet, copy, private, log):
    """--walk: the answer sheet is followed on the live site while the engine records. Nothing has to be
    found by the engine itself, so whatever is wrong with the copy is wrong with recording or replaying."""
    store, wire, recorder, _ = use_engine(engine, private, engine.rules)
    problems = []
    with sync_playwright() as pw, store.Store(copy) as s:
        browser = wire.launch_browser(pw, headless=True)
        context = browser.new_context(**recorder.recording_options())
        rec = recorder.Recorder(context, s)
        w = Walker(context, sheet, log=log)
        w.give_up_on = EXPIRED
        w.sign_in()
        for x in w.look():
            if not x.ok and EXPIRED in x.why:
                w.sign_in()
                entry = next(e for e in sheet["pages"] if e["address"] == x.name)
                x = w.one(x.kind, x.name, x.name, entry)
            if not x.ok:
                problems.append(f"while recording, {x.kind} {x.name}: {x.why}")
        for p in sheet["pages"]:        # which parts of the addresses change by themselves
            rec.learn_volatile(p["address"])
        rec.close()
        context.close()
        browser.close()
    return problems


def judge(ground, site, engine, work, options, log):
    """Capture, prove and check one site. Returns a dict with "problems", "notes" and the numbers."""
    sheet = json.loads(json.dumps(site.sheet))
    work.mkdir(parents=True, exist_ok=True)
    copy, problems, notes, r = work / "copy", [], [], {"site": site.name}
    door = sheet["sign_in"]
    if options.walk and not options.reuse:
        site.reset()
        t0 = time.monotonic()
        problems += walk_and_record(engine, site, sheet, copy, work / "private", log)
        r["capture seconds"] = time.monotonic() - t0
        (work / "site.json").write_text(json.dumps({"counts": {}, "log": site.log, "secrets": sorted(site.secrets)}, indent=1))
    elif not options.reuse:
        site.reset()
        words = ["capture", sheet["start"], "--out", copy]
        if door:
            words += ["--user", door["user"], "--password", door["password"], "--login-url", door["login_url"]]
        code, r["capture seconds"] = engine.run(work / "capture.log", work / "private", *words, reach_the_site=True)
        log(f"capture ended with {code} after {r['capture seconds']:.0f} s")
        time.sleep(0.5)                 # let the site hear any last words
        (work / "site.json").write_text(json.dumps({"counts": site.counts, "log": site.log, "secrets": sorted(site.secrets)}, indent=1))
        if code != 0:
            problems.append("capture did not finish in time" if code is None else f"capture ended with exit code {code}")
    heard = json.loads((work / "site.json").read_text())
    r["requests"] = len(heard["log"])
    problems += check_counters(sheet, heard["counts"])
    if not copy.exists() or not every_file(copy):
        return dict(r, problems=problems + ["there is no copy"], notes=notes)
    p, n = check_files(sheet, copy, options.walk)
    problems, notes = problems + p, notes + n
    problems += find_secrets(copy, set(heard["secrets"]) | ({door["password"]} if door else set()))

    # From here on nobody may ask the site anything. The copy is opened as on another computer:
    # a private folder that has never seen it.
    site.reset()
    if options.walk:
        return dict(r, problems=problems + use_copy(sheet, site, engine, work, copy, options, notes, log), notes=notes)
    code, r["prove seconds"] = engine.run(work / "prove.log", work / "private-2", "prove", copy, "--json", work / "prove.json")
    log(f"prove ended with {code} after {r['prove seconds']:.0f} s")
    r["prove"] = code
    told = [(work / x).read_text("utf-8", "replace") for x in ("capture.log", "prove.log", "prove.json") if (work / x).exists()]
    may_complain = bool(sheet["gaps"]) or any(s.get("held_is_fine") for s in sheet["states"])
    if code is None:
        problems.append("prove did not finish in time")
    elif code != 0:
        (notes if may_complain else problems).append(f"prove does not call it complete (exit code {code})")
    told = said(copy, told)
    problems += [f"not listed as missing: {g['address']} ({g['why']})" for g in sheet["gaps"] if g["address"] not in told]

    problems += use_copy(sheet, site, engine, work, copy, options, notes, log)
    if options.damage:
        problems += damage(sheet, engine, work, copy, log)
    return dict(r, problems=problems, notes=notes)


def use_copy(sheet, site, engine, work, copy, options, notes, log):
    """Does everything on the answer sheet on the copy. Returns the problems; adds to notes."""
    problems = []
    try:
        with sync_playwright() as pw, opened_copy(pw, engine, copy, work / "private-2") as (context, replay):
            w = Walker(context, sheet, options.patience, log)
            for x in w.look():
                state = next((s for s in sheet["states"] if x.kind == "state" and x.name.endswith(" > " + s["id"])), {})
                if x.ok:
                    continue
                if state.get("held_is_fine"):
                    notes.append(f"held back, which is allowed: {x.name}")
                else:
                    problems.append(f"on the copy, {x.kind} {x.name}: {x.why}")
            notes += dict.fromkeys(f"a script failed on the copy: {e}" for e in w.script_errors)
            notes += dict.fromkeys(f"asked for and not in the copy: {m.method} {m.address}" for m in replay.misses)
    except Exception as e:
        problems.append(f"the copy could not be opened: {type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")
    if site.log:
        problems.append(f"the site was asked {len(site.log)} times while the copy was proven and opened, first for {site.log[0]['address']}")
    return problems


def damage(sheet, engine, work, copy, log):
    """Takes one picture out of a second copy of the copy. A prover that says nothing proves nothing."""
    want = next((f for f in sheet["files"] if not f.get("extra") and not f.get("counts")), None)
    if not want:
        return []
    broken = work / "broken"
    shutil.rmtree(broken, ignore_errors=True)
    shutil.copytree(copy, broken)
    gone = [f for f in every_file(broken) if f.stat().st_size == want["bytes"] and sha256(f.read_bytes()) == want["sha256"]]
    for f in gone:
        f.unlink()
    code, _ = engine.run(work / "prove-broken.log", work / "private-3", "prove", broken, "--json", work / "prove-broken.json")
    log(f"prove on the broken copy ended with {code}")
    if gone and code == 0:
        return [f"prove calls a copy complete although {want['name']} was taken out of it"]
    return []


def judge_all(ground, names, options, log):
    work = Path(options.reuse or tempfile.mkdtemp(prefix="anysite-check-"))
    engine = Engine(options.engine, ground.rules, options.max_minutes)
    if not (engine.folder / "cerebro_any.py").exists():
        sys.exit(f"There is no cerebro_any.py in {engine.folder}. Use --engine to say where it is.")
    results = []
    for name in names:
        log(f"-- {name}: {ground.site(name).about}")
        r = judge(ground, ground.site(name), engine, work / name, options, log)
        results.append(r)
        proof = "" if options.walk else f"; prove {r.get('prove seconds', 0):4.0f} s, exit {r.get('prove')}"
        print(f"{'PASS' if not r['problems'] else 'FAIL'}  {name:10} capture {r.get('capture seconds', 0):4.0f} s, "
              f"{r['requests']} requests{proof}", flush=True)
        for x in r["problems"]:
            print("      -", x)
        for x in r["notes"]:
            print("        (note)", x)
        if not options.keep and not options.reuse:
            shutil.rmtree(work / name, ignore_errors=True)
    good = sum(not r["problems"] for r in results)
    print(f"\n{good} of {len(results)} sites pass")
    if options.keep or options.reuse:
        print("The copies and logs:", work)
    else:
        shutil.rmtree(work, ignore_errors=True)
    if options.json:
        Path(options.json).write_text(json.dumps(results, indent=1))
    return len(results) - good


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sites", nargs="*", metavar="SITE")
    ap.add_argument("--sites-only", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--talk", action="store_true", help="say every single check as it is done")
    ap.add_argument("--port", type=int, default=0, help="where to serve the sites (default: any free port)")
    ap.add_argument("--engine", default=str(HERE.parent))
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--reuse", metavar="FOLDER")
    ap.add_argument("--walk", action="store_true")
    ap.add_argument("--damage", action="store_true")
    ap.add_argument("--max-minutes", type=float, default=15)
    ap.add_argument("--patience", type=float, default=8, help="seconds to wait for each thing on the copy")
    ap.add_argument("--json", metavar="FILE")
    A = ap.parse_args()
    with Ground(A.port) as g:
        unknown = set(A.sites) - set(g.sites)
        if unknown:
            sys.exit(f"No such site: {', '.join(sorted(unknown))}. There are: {', '.join(g.sites)}")
        if A.list:
            for s in g.sites.values():
                print(f"{s.name:10} {s.about}")
            sys.exit()
        names, say = A.sites or list(g.sites), (print if A.talk else lambda s: None)
        sys.exit(1 if (sites_only(g, names, say) if A.sites_only else judge_all(g, names, A, say)) else 0)
