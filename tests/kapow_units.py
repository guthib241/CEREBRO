"""Small checks of the rules behind Kapow's videos, with the exact titles a real run showed.

    python tests/kapow_units.py [path/to/cerebro.py]
"""
import importlib.util
import json
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
prog = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent / "cerebro.py").resolve()
sys.path.insert(0, str(here / "no_internet"))
import no_internet  # noqa: E402,F401 - nothing here can leave this computer
sys.argv = [str(prog)]
spec = importlib.util.spec_from_file_location("cerebro", prog)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)

fails = []


def check(ok, what):
    print(("  ok   " if ok else "  FAIL ") + what)
    if not ok:
        fails.append(what)


AJAX = "https://www.kapowinternational.com/wp-admin/admin-ajax.php"
# the Watch box's buttons, as a real run listed them ('Print' made them look like download buttons)
for label in ("Teacher video: Print power! 3:24", "Teacher video: Print power! 3:24 CPD badge",
              "Learner video: Making a print · Watch Learner video: Making a print",
              "Learner video: From drawing to print", "Learner video: Print power! 3:20",
              "play icon Learner video: Print power! 3:20"):
    check(not c.button_gives_file(label, AJAX), f"not a file button: {label}")
for label in ("Download all resources", "Download", "Print", "Download video", "Save as PDF"):
    check(c.button_gives_file(label, AJAX), f"still a file button: {label}")

# a run stopped with them on its list: the next run leaves them out instead of pressing each one
items = c.SafeDict()
for k, label in enumerate(("Teacher video: Print power! 3:24", "Learner video: From drawing to print")):
    items[f"b{k}"] = {"id": f"b{k}", "url": None, "how": "button", "label": label, "status": "failed",
                      "kind": "videos", "tries": 1}
items["pdf"] = {"id": "pdf", "url": None, "how": "button", "label": "Download all resources", "status": "listed",
                "kind": "documents", "tries": 0}
fake = type("G", (), {"items": items})()
c.Grabber.drop_false_buttons(fake)
check(items["b0"]["status"] == "not-a-file" and items["b1"]["status"] == "not-a-file",
      "a stopped run's video buttons are taken off its list")
check(items["pdf"]["status"] == "listed", "...and 'Download all resources' stays")

# Wistia's description of a video, in each form its player gets it
A = [{"type": "original", "url": "https://embed-ssl.wistia.com/deliveries/o.bin", "container": "mov", "height": 2160},
     {"type": "hd_mp4_video", "url": "https://embed-ssl.wistia.com/deliveries/h.bin", "container": "mp4", "height": 1080, "size": 5},
     {"type": "md_mp4_video", "url": "https://embed-ssl.wistia.com/deliveries/m.bin", "container": "mp4", "height": 720},
     {"type": "still_image", "url": "https://embed-ssl.wistia.com/deliveries/s.jpg", "height": 1080}]
media = {"hashedId": "abc123xyz", "name": "Art L5 Teacher - MASTER", "assets": A}
forms = {
    "the JSON it fetches": json.dumps({"media": media}),
    "the iframe's page": "<script>W.iframeInit(" + json.dumps(media) + ", {});</script>",
    "JSONP": "window['wistiajsonp-/embed/medias/abc123xyz.jsonp'] = " + json.dumps({"media": media}) + ";",
}
for name, text in forms.items():
    got = c.wistia_media_in(text).get("abc123xyz") or {}
    check(len(got.get("assets") or []) == 4 and got.get("title") == "Art L5 Teacher - MASTER", f"Wistia's list read from {name}")
check(c.wistia_pick(A, 1080)["url"].endswith("/h.bin"), "best .mp4 up to 1080p picked (not the .mov original)")
check(c.wistia_pick(A, 720)["url"].endswith("/m.bin"), "720p when asked for 720")
check(c.wistia_pick([A[0], A[3]], 1080) is None, "no .mp4 at all: nothing picked")
check(c.is_wistia("https://fast.wistia.net/embed/iframe/abc123xyz") and not c.is_wistia("https://www.kapowinternational.com/"),
      "Wistia addresses told apart")

# addresses in the site's data: whole, even with the narrow space macOS puts in screenshot names
raw = r'{"source_url":"https:\/\/www.kapowinternational.com\/wp-content\/uploads\/2025\/06\/Screenshot-2025-07-16-at-5.29.50\u202fpm-1.png"}'
found = [c.ascii_url(m.group(0)) for m in c.ABS_URL_IN_TEXT.finditer(c.unescape_text(raw))]
check(found == ["https://www.kapowinternational.com/wp-content/uploads/2025/06/Screenshot-2025-07-16-at-5.29.50%E2%80%AFpm-1.png"],
      f"a screenshot's address in the site's data stays whole ({found})")
check([m.group(0) for m in c.ABS_URL_IN_TEXT.finditer("“https://b.com/y.png” and (https://c.com/z.jpg)")] ==
      ["https://b.com/y.png", "https://c.com/z.jpg"], "...and still ends at quotes and brackets")
k = c.KapowAgent.__new__(c.KapowAgent)
alt = k.alt_urls("https://www.kapowinternational.com/wp-content/uploads/2024/08/V2-Instructions_Custom-Image-Slides_-Kapow-Primary.pdf")
check(alt == ["https://www.kapowprimary.com/wp-content/uploads/2024/08/V2-Instructions_Custom-Image-Slides_-Kapow-Primary.pdf"],
      "a missing Kapow upload is looked for on the sister site")
check(k.alt_urls("https://www.kapowinternational.com/subjects/art-design/") == [], "...uploads only")

# free space: a drive that is low is noticed (and one with room is not)
d = c.Disk()
real_usage = c.shutil.disk_usage
c.shutil.disk_usage = lambda p: type(real_usage("/"))(10**12, 10**12 - 10**9, 10**9)      # 1 GB free of 1,000 GB
d.watch(("/", 3 * 10**9))
check(d.low() is not None, "a drive without enough free space is noticed")
c.shutil.disk_usage = real_usage
d.watch(("/", 0))
check(d.low() is None, "...and one with room is not")

print("RESULT:", "ALL GOOD" if not fails else f"{len(fails)} problem(s)")
sys.exit(1 if fails else 0)
