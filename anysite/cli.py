"""The commands of cerebro_any.py. Every module of this package that has a function
register_cli(subparsers) adds its own; nothing has to be listed here.

    main(argv=None) -> exit code

In a module:
    def register_cli(subparsers):
        p = subparsers.add_parser("prove", help="check a copy with the network cut")
        p.add_argument("folder", metavar="DIR")
        p.set_defaults(run=my_function)          # my_function(args) -> exit code (None counts as 0)
"""
import argparse
import importlib
import re
import sys
from pathlib import Path

from .store import NewerCopy, main_info


def add_commands(subparsers):
    """Ask every module for its commands. A broken module costs only its own commands."""
    broken = []
    for f in sorted(Path(__file__).parent.glob("*.py")):
        try:
            if f.stem in ("cli", "__init__") or not re.search(r"^def register_cli\(", f.read_text("utf-8"), re.M):
                continue
            importlib.import_module(f"{__package__}.{f.stem}").register_cli(subparsers)
        except Exception as e:
            broken.append(f"{f.name}: {type(e).__name__}: {e}")
    return broken


def _capture_one(args):
    from playwright.sync_api import sync_playwright
    from .recorder import Recorder, recording_options
    from .store import Store
    from .wire import launch_browser
    with Store(args.out) as store, sync_playwright() as pw:
        browser = launch_browser(pw, headless=not args.headed)
        context = browser.new_context(**recording_options(ignore_https_errors=args.any_certificate))
        rec = Recorder(context, store, verify=not args.any_certificate)
        page = context.new_page()
        failed = None
        try:
            page.goto(args.address, wait_until="load", timeout=args.wait * 1000)
        except Exception as e:
            failed = str(e).splitlines()[0]
        rec.wait_quiet(page, quiet_ms=1000, timeout_ms=args.wait * 1000)
        title = page.title() if not failed else ""
        rec.on_page(page.url, title, "start")
        if args.twice and not failed:
            rec.learn_volatile(page.url)
        left = rec.close()
        context.close()
        browser.close()
        n = store.counts()
        if failed:
            print(f"The page could not be opened: {failed}")
            return 1
        print(f"Saved \"{title or args.address}\": {n['exchanges']} requests, {n['bodies']} files, "
              f"{n['bytes'] / 1e6:.1f} MB, into {store.save}")
        for x in store.losses():
            print(f"  Not saved: {x['address']} - {x['reason']}")
        for address, what in left:
            print(f"  Warning: {address} still holds a sign-in value ({what}). Do not share this copy.")
        return 0


def _info(args):
    if not (Path(args.folder) / "_capture").is_dir():
        print(f"There is no recorded site in {args.folder}.")
        return 1
    print(main_info(args.folder))
    return 0


def _own_commands(subparsers):
    p = subparsers.add_parser("capture-one", help="save one page as it loads (for testing)")
    p.add_argument("address", metavar="URL")
    p.add_argument("--out", metavar="DIR", required=True, help="the folder to save into")
    p.add_argument("--headed", action="store_true", help="show the browser window")
    p.add_argument("--twice", action="store_true", help="open the page again to learn which parameters change by themselves")
    p.add_argument("--wait", type=int, default=60, metavar="SECONDS", help="how long to wait for the page")
    p.add_argument("--any-certificate", action="store_true", help="accept a home-made certificate")
    p.set_defaults(run=_capture_one)
    p = subparsers.add_parser("info", help="what is in a copy")
    p.add_argument("folder", metavar="DIR")
    p.set_defaults(run=_info)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cerebro_any.py", description="Make a complete offline copy of a website you can "
                                     "open, and use it without the internet.")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    _own_commands(sub)
    for problem in add_commands(sub):
        print(f"Some commands are not available ({problem})", file=sys.stderr)
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2
    run = getattr(args, "run", None) or getattr(args, "func", None)
    try:
        return int(run(args) or 0)
    except NewerCopy as e:
        print(e)
        return 3
    except KeyboardInterrupt:
        print("\nStopped. What was saved so far is kept.")
        return 130
