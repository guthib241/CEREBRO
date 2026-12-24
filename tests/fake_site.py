"""A fake members-only teaching site, with the problems real ones have, on purpose.

  python3 tests/fake_site.py PORT [--subjects 4 --units 3 --lessons 4 --file-kb 60 --mbps 0
                         --outage START,SECONDS --fail 8 --cut 10 --log FILE]

What it has (each one went wrong on a real site once):
  - WordPress-style '/wp-content/uploads/...' logos, arrows and buttons on every page, a
    stylesheet with '/wp-content/...' pictures and a font in it, lazy pictures (data-src)
  - downloads through '/file-download.php?id=...' with the real name in Content-Disposition
  - '/my-account/?tab=1..10' (the same page ten times), '/missing-N' (404 'Page not found')
    and '/old-page-N' (the same 'Page not found' page, but answered with 200)
  - '/go/<lesson>' redirects to the lesson
  - --outage: for SECONDS, starting START seconds after the first request, every connection is
    dropped (like the internet going away); --fail: that share (%) of pages, files and pictures
    answer 503 the first time; --cut: that share of files stop half way the first time
  - --mbps: everything shares one connection of that speed (like home Wi-Fi)
  - a Vimeo film and a Wistia film in every lesson, under the players' real addresses. They are made
    up too: tests/check.py makes the browser ask THIS server for those addresses, so nothing ever
    comes from Vimeo or Wistia. The films are tiny (under 1 KB) but really play.
"""
import argparse
import base64
import hashlib
import io
import json
import re
import ssl
import subprocess
from pathlib import Path
import random
import socket
import threading
import time
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

ap = argparse.ArgumentParser()
ap.add_argument("port", type=int)
ap.add_argument("--subjects", type=int, default=4)
ap.add_argument("--units", type=int, default=3)
ap.add_argument("--lessons", type=int, default=4)
ap.add_argument("--file-kb", type=int, default=60)
ap.add_argument("--mbps", type=float, default=0)
ap.add_argument("--outage", default="")
ap.add_argument("--fail", type=int, default=0)
ap.add_argument("--cut", type=int, default=0)
ap.add_argument("--log", default="/tmp/kapow-requests.log")
ap.add_argument("--session-pages", type=int, default=0, help="a login lasts this many page views (0: forever)")
ap.add_argument("--noisy-buttons", action="store_true",
                help="section headers and video buttons that send progress/analytics requests when pressed (no file)")
ap.add_argument("--decks", action="store_true",
                help="lessons have a real presentation: one slide at a time, '3 / 10' counter, next/previous; "
                     "unit 1's lessons all show the same unit deck")
ap.add_argument("--slider", action="store_true",
                help="every lesson shows the same pupils' artwork slider (Previous / Next, 3 of 8 photos at a time)")
ap.add_argument("--walls", action="store_true", help="lessons link to 'premium' pages that always ask to sign in")
ap.add_argument("--hls", action="store_true", help="lessons play an HLS stream with hls.js (links expire)")
ap.add_argument("--token-ttl", type=float, default=30, help="seconds a stream link works")
A = ap.parse_args()

SUBJECTS = ["Art and design", "Computing", "Science", "History", "Music", "Geography"][:A.subjects]
RES = [("Lesson plan", ".pdf"), ("Activity sheet", ".docx"), ("Presentation", ".pptx")]
LOCK = threading.Lock()
FIRST = [None]
SEEN = {}


def slug(t):
    return t.lower().replace(" ", "-")


def lessons():
    for si, s in enumerate(SUBJECTS):
        for u in range(1, A.units + 1):
            for n in range(1, A.lessons + 1):
                yield si, s, u, n


def lesson_url(s, u, n):
    return f"/subjects/{slug(s)}/unit-{u}/lesson-{n}/"


FILES = {}          # id -> (name, size)
for si, s, u, n in lessons():
    for ri, (r, ext) in enumerate(RES):
        fid = f"{si}{u:02d}{n:02d}{ri}"
        size = int(A.file_kb * 1024 * (0.6 + 0.8 * random.Random(fid).random()))
        FILES[fid] = (f"{s} Y{u} L{n} - {r}{ext}", size)


class Bucket:
    """One shared connection of a set speed."""

    def __init__(self, mbps):
        self.rate = mbps * 1e6 / 8
        self.lock = threading.Lock()
        self.t = time.monotonic()
        self.tokens = 0.0

    def take(self, n):
        if not self.rate:
            return
        with self.lock:
            now = time.monotonic()
            self.tokens = min(self.rate * 0.2, self.tokens + (now - self.t) * self.rate)
            self.t = now
            self.tokens -= n
            wait = -self.tokens / self.rate if self.tokens < 0 else 0.0
        if wait > 0:
            time.sleep(wait)


BUCKET = Bucket(A.mbps)


def unlucky(key, pct):
    return pct and int(hashlib.md5(key.encode()).hexdigest(), 16) % 100 < pct


def outage_now():
    if not A.outage or FIRST[0] is None:
        return False
    start, dur = (float(x) for x in A.outage.split(","))
    t = time.monotonic() - FIRST[0]
    return start <= t < start + dur


def head(title):
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{title} | Kapow-like</title>
<link rel="stylesheet" href="/wp-content/themes/kapow/style.css">
<link rel="icon" href="/wp-content/uploads/2023/05/favicon.png"></head><body>
<header><a href="/dashboard"><img class="logo" src="/wp-content/uploads/2023/05/Logo-white.svg" alt="Kapow"></a>
<nav>""" + "".join(f'<a href="/subjects/{slug(s)}/"><img src="/wp-content/uploads/icons/arrow-right.svg" alt="">{s}</a>'
                  for s in SUBJECTS) + """<a href="/my-account/?tab=1">My account</a><a href="/logout">Log out</a></nav></header><main>"""


FOOT = """</main><footer><img src="/wp-content/uploads/2023/05/footer-logo.svg" alt=""><a href="/missing-1">Help</a>
<a href="/old-page-1">Old resources</a></footer></body></html>"""


# A film of one second, 32 x 18 dots (VP9 in an .mp4: every browser plays it)
TINY_MP4 = base64.b64decode("""
AAAAHGZ0eXBpc29tAAACAGlzb21pc28ybXA0MQAAAvZtb292AAAAbG12aGQAAAAAAAAAAAAAAAAAAAPoAAAD6AABAAABAAAAAAAA
AAAAAAAAAQAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACAAACRXRy
YWsAAABcdGtoZAAAAAMAAAAAAAAAAAAAAAEAAAAAAAAD6AAAAAAAAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAEAAAAAAAAA
AAAAAAAAAEAAAAAAIAAAABIAAAAAACRlZHRzAAAAHGVsc3QAAAAAAAAAAQAAA+gAAAAAAAEAAAAAAb1tZGlhAAAAIG1kaGQAAAAA
AAAAAAAAAAAAAEAAAABAAFXEAAAAAAAtaGRscgAAAAAAAAAAdmlkZQAAAAAAAAAAAAAAAFZpZGVvSGFuZGxlcgAAAAFobWluZgAA
ABR2bWhkAAAAAQAAAAAAAAAAAAAAJGRpbmYAAAAcZHJlZgAAAAAAAAABAAAADHVybCAAAAABAAABKHN0YmwAAACoc3RzZAAAAAAA
AAABAAAAmHZwMDkAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAAAIAASAEgAAABIAAAAAAAAAAEPTGF2YyBsaWJ2cHgtdnA5AAAAAAAA
AAAAAAAAAAAAAAAY//8AAAAUdnBjQwEAAAAACoICAgIAAAAAAApmaWVsAQAAAAAQcGFzcAAAAAEAAAABAAAAFGJ0cnQAAAAAAAAT
iAAAAaAAAAAYc3R0cwAAAAAAAAABAAAAAgAAIAAAAAAUc3RzcwAAAAAAAAABAAAAAQAAABxzdHNjAAAAAAAAAAEAAAABAAAAAgAA
AAEAAAAcc3RzegAAAAAAAAAAAAAAAgAAACUAAAAPAAAAFHN0Y28AAAAAAAAAAQAAAyIAAAA9dWR0YQAAADVtZXRhAAAAAAAAACFo
ZGxyAAAAAAAAAABtZGlyYXBwbAAAAAAAAAAAAAAAAAhpbHN0AAAACGZyZWUAAAA8bWRhdIJJg0IAAfABFgA4JBwYQgAAMGAAABDf
97F/////2VEf//8EAACGAECSnABJQAADIAAAQ0A=""")
VIDEO_STATS = {"vimeo": 0, "wistia": 0, "refused": 0}


def tiny_video(vid):
    """The tiny film, a different file for every video (its id sits in a part players skip)."""
    tag = (vid * 8).encode()
    return TINY_MP4 + (len(tag) + 8).to_bytes(4, "big") + b"free" + tag


def wistia_media(vid):
    """Wistia's description of a video, as its own script fetches it: the first upload, two .mp4 sizes, a still."""
    d = f"http://127.0.0.1:{A.port}/wistia/deliveries/{vid}"
    return {"media": {"hashedId": vid, "name": f"Teacher film {vid}", "assets": [
        {"type": "original", "url": d + "-orig.bin", "container": "mov", "width": 3840, "height": 2160, "size": 9000},
        {"type": "hd_mp4_video", "url": d + "-1080.bin", "container": "mp4", "width": 1920, "height": 1080, "size": 900},
        {"type": "md_mp4_video", "url": d + "-720.bin", "container": "mp4", "width": 1280, "height": 720, "size": 800},
        {"type": "still_image", "url": d + ".jpg", "width": 1920, "height": 1080}]}}


# Enough of hls.js for the test when the real one isn't in /tmp/hlsjs: it asks for the list of
# qualities, one quality's list of pieces and its first piece, as a player does.
TINY_HLS_JS = b"""function Hls(){}
Hls.isSupported=function(){return true};
Hls.prototype.attachMedia=function(){};
Hls.prototype.loadSource=function(u){
  var line=function(t){return t.split('\\n').filter(function(l){return l&&l[0]!='#'})[0]};
  fetch(u).then(function(r){return r.text()}).then(function(t){var v=new URL(line(t),new URL(u,location.href));
    return fetch(v).then(function(r){return r.text()}).then(function(p){return fetch(new URL(line(p),v))})}).catch(function(){});
};"""

HLS_LOCK = threading.Lock()
SESS, LOGINS, LOGOUTS = {}, [0], [0]


def hls_dir(vid):
    """A real 2-quality HLS stream for one lesson video (made once, with ffmpeg)."""
    d = Path("/tmp/kapow-hls") / vid
    with HLS_LOCK:
        if not (d / "done").exists():
            d.mkdir(parents=True, exist_ok=True)
            f = 200 + int(hashlib.md5(vid.encode()).hexdigest(), 16) % 900
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=15",
                            "-f", "lavfi", "-i", f"sine=frequency={f}", "-t", "6",
                            "-filter_complex", "[0:v]split=2[a][b];[b]scale=160:90[b2]",
                            "-map", "[a]", "-map", "1:a", "-map", "[b2]", "-map", "1:a",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:v:0", "300k", "-b:v:1", "100k",
                            "-f", "hls", "-hls_time", "2", "-hls_playlist_type", "vod",
                            "-var_stream_map", "v:0,a:0 v:1,a:1", "-hls_segment_filename", str(d / "v%v/seg%d.ts"),
                            "-master_pl_name", "master.m3u8", str(d / "v%v/index.m3u8")], check=True)
            (d / "done").write_text("ok")
    return d


def hls_player(si, u, n):
    vid = f"h{si}{u}{n}"
    t = int(time.time())
    src = f"/media/hls/{vid}/master.m3u8?token={t}" if n % 2 else f"/api/stream/{vid}?token={t}"
    return f"""<div class="video-js vjs-fluid"><video id="hv" class="vjs-tech" muted playsinline poster="/wp-content/uploads/lessons/{si}-{u}-{n}.png"></video>
<div class="vjs-big-play-button" aria-label="Play"></div></div>
<script src="/static/hls.min.js"></script>
<script>var h=new Hls();h.loadSource("{src}");h.attachMedia(document.getElementById("hv"));</script>"""


def deck(si, u, n):
    """A lesson presentation: one slide at a time. Every slide repeats the lesson title and footer."""
    shared = u == 1
    name = f"Unit {u} introduction" if shared else f"Lesson {n} slides"
    total = 10 if shared else 7
    slides = "".join(
        f'<div class="pslide" style="{"" if k == 0 else "display:none"};width:640px;height:360px;background:#eef;padding:20px">'
        f'<p class="ptitle">Art and design - {name}</p><h2>{name}: slide {k + 1}</h2>'
        f'<p>{["Warm up", "Look closely", "Talk about it", "Try it", "Shading", "Tone", "Texture", "Share", "Review", "Next time"][k]}'
        f' - part {k + 1} of this presentation.</p><p class="pfoot">Kapow-like Primary - presentation</p></div>' for k in range(total))
    return f"""<section class="presentation" aria-label="Presentation">{slides}
<div class="pctrl"><button type="button" class="pprev" aria-label="Previous slide">&lsaquo;</button>
<span class="pcount">1 / {total}</span><button type="button" class="pnext" aria-label="Next slide">&rsaquo;</button></div>
<script>(function(){{var s=document.currentScript.parentElement,f=[...s.querySelectorAll('.pslide')],i=0;
function show(){{f.forEach(function(e,k){{e.style.display=k===i?'':'none'}});s.querySelector('.pcount').textContent=(i+1)+' / '+f.length;}}
s.querySelector('.pnext').onclick=function(){{if(i<f.length-1){{i++;show()}}}};s.querySelector('.pprev').onclick=function(){{if(i>0){{i--;show()}}}};}})();</script></section>"""


SCHOOLS = ["Gledhow Primary School", "Sayes Court Primary School", "Oakfield Primary", "Hillside Academy"]
SLIDER = ("""<section class="gallery-slider slick-slider"><h3>Pupils' work</h3><button type="button" class="slick-prev" aria-label="Previous">Previous</button>
<div class="slick-track" style="display:flex;gap:16px">""" + "".join(
    f'<figure class="slide" data-i="{k}" style="margin:0;width:180px;{"" if k < 3 else "display:none"}">'
    f'<img src="/wp-content/uploads/gallery/work-{k}.png" width="180" height="200" alt="Pupil artwork {k}">'
    f'<figcaption>{SCHOOLS[k % 4]}</figcaption></figure>' for k in range(8))
    + """</div><button type="button" class="slick-next" aria-label="Next">Next</button>
<script>(function(){var s=document.currentScript.parentElement,f=[...s.querySelectorAll('figure')],o=0;
function show(){f.forEach(function(e,k){e.style.display=((k-o+8)%8)<3?'':'none';});
var t=s.querySelector('.slick-track');f.slice().sort(function(a,b){return ((a.dataset.i-o+8)%8)-((b.dataset.i-o+8)%8)}).forEach(function(e){t.appendChild(e)});}
s.querySelector('.slick-next').onclick=function(){o=(o+1)%8;show()};s.querySelector('.slick-prev').onclick=function(){o=(o+7)%8;show()};})();</script></section>""")


def noisy(si, u, n):
    """Like many lesson sites: opening a section or a video player saves progress / sends analytics -
    to addresses that look a bit like downloads (?resource_id=, /media/) - and gives no file."""
    rid = f"{si}{u}{n}"
    sec = lambda k, title: (f'<div class="acc"><button type="button" aria-expanded="false" onclick="fetch(\'/wp-admin/admin-ajax.php'
                            f'?action=lesson_progress&resource_id={rid}{k}\',{{method:\'POST\',body:\'x=1\'}});'
                            f'this.setAttribute(\'aria-expanded\',this.nextElementSibling.hidden);'
                            f'this.nextElementSibling.hidden=!this.nextElementSibling.hidden">{title}</button>'
                            f'<div hidden><p>{title} for this lesson.</p></div></div>')
    vid = lambda k, title: (f'<button type="button" class="resource-download video" data-download="video" onclick="'
                            f'fetch(\'/wp-json/kapow/v1/media/{rid}{k}?resource_id={rid}{k}\',{{method:\'POST\'}});'
                            f'fetch(\'/wp-json/kapow/v1/media/{rid}{k}/meta?attachment_id={rid}{k}\')">'
                            f'<i class="icon-download"></i> {title}</button>')
    return (sec(1, "Have ready") + sec(2, "Teacher knowledge") + sec(3, "Cautions") + sec(4, "1: Recap and recall")
            + vid(5, f"Teacher video: Tone {n}:11") + vid(6, f"Learner video: Shading {n}:45"))


def lesson_page(si, s, u, n):
    links = "".join(
        f'<li><a class="btn" href="/file-download.php?id={si}{u:02d}{n:02d}{ri}">'
        f'<img src="/wp-content/uploads/icons/download.svg" alt="">Download {r}</a></li>'
        for ri, (r, ext) in enumerate(RES))
    nxt = lesson_url(s, u, n + 1) if n < A.lessons else f"/subjects/{slug(s)}/unit-{u}/"
    return head(f"{s} Y{u} lesson {n}") + f"""
<h1>{s}: unit {u}, lesson {n}</h1>
<div role="tablist"><button role="tab" aria-selected="true" aria-controls="p1">Learning</button>
<button role="tab" aria-selected="false" aria-controls="p2" onclick="document.getElementById('p1').hidden=true;document.getElementById('p2').hidden=false">Resources</button></div>
<section id="p1"><p>In this lesson pupils explore {s.lower()} through hands-on activities, unit {u} lesson {n}.</p>
<img class="hero" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" data-src="/wp-content/uploads/lessons/{si}-{u}-{n}.png" alt="Lesson picture"></section>
<iframe src="https://player.vimeo.com/video/{900000000 + si * 1000 + u * 10 + n}?h=abc" title="Lesson {n} video" width="640" height="360"></iframe>
<script src="https://fast.wistia.com/embed/medias/wst{si}{u}{n}abcd.jsonp" async></script>
<div class="wistia_responsive_padding"><div class="wistia_embed wistia_async_wst{si}{u}{n}abcd videoFoam=true" style="height:200px"><div class="wistia_swatch">loading</div></div></div>
{hls_player(si, u, n) if A.hls else ""}
{noisy(si, u, n) if A.noisy_buttons else ""}
{SLIDER if A.slider else ""}
{deck(si, u, n) if A.decks else ""}
<section id="p2" hidden><ul class="res">{links}</ul></section>
<ul class="res-visible">{links}</ul>
<p><a href="{nxt}">Next <img src="/wp-content/uploads/icons/arrow-right.svg" alt=""></a>
<a href="/go/{si}-{u}-{n}">Short link to this lesson</a>
<a href="/my-account/?tab={(n % 10) + 1}">Saved lessons</a>{f' <a href="/premium/{si}-{u}-{n}/">Premium extension pack</a>' if A.walls else ""} <a href="/missing-{(n % 10) + 1}">Teacher guide</a>
<a href="/old-page-{(u % 10) + 1}">Archived version</a></p>""" + FOOT


def unit_page(si, s, u):
    items = "".join(f'<li><a href="{lesson_url(s, u, n)}">Lesson {n}</a></li>' for n in range(1, A.lessons + 1))
    return head(f"{s} unit {u}") + f"""<h1>{s} unit {u}</h1><ul>{items}</ul>
<p><a class="btn" href="/file-download.php?id=pack-{si}-{u}">Download all resources (ZIP)</a></p>""" + FOOT


def subject_page(si, s):
    items = "".join(f'<li><a href="/subjects/{slug(s)}/unit-{u}/">Unit {u}</a></li>' for u in range(1, A.units + 1))
    return head(s) + f"<h1>{s}</h1><ul>{items}</ul>" + FOOT


NOT_FOUND = head("Page not found") + "<h1>Page not found</h1><p>Sorry, we couldn't find that page.</p>" + FOOT


def svg(label, colour):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="120" height="40"><rect width="120" height="40" '
            f'rx="8" fill="{colour}"/><text x="60" y="26" font-size="14" text-anchor="middle" '
            f'fill="#fff">{label}</text></svg>').encode()


def png(seed, w=64, h=64):
    import struct
    import zlib
    rng = random.Random(seed)
    c = bytes([rng.randrange(256) for _ in range(3)])
    raw = b"".join(b"\x00" + c * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


CSS = b"""body{font-family:'Kapow',sans-serif;background:#fff url(/wp-content/uploads/2023/05/bg-pattern.png) repeat}
@font-face{font-family:'Kapow';src:url(/wp-content/themes/kapow/fonts/kapow.woff2) format('woff2')}
header{background:#1d2b64 url("/wp-content/uploads/2023/05/header-wave.svg") no-repeat}
.btn{display:inline-block;padding:6px 10px;border-radius:6px;background:#ff3b5c;color:#fff}
.logo{height:40px}nav a{margin:0 6px}"""


def file_body(fid, size):
    rng = random.Random(fid)
    name = FILES[fid][0]
    start = b"%PDF-1.4\n" if name.endswith(".pdf") else b"PK\x03\x04"
    block = bytes(rng.randrange(256) for _ in range(4096))
    reps = size // len(block) + 1
    return (start + block * reps)[:size]


def pack_body(si, u):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(f"{SUBJECTS[si]} unit {u} overview.pdf", b"%PDF-1.4\n" + b"x" * 5000)
        z.writestr(f"{SUBJECTS[si]} unit {u} vocabulary.pdf", b"%PDF-1.4\n" + b"y" * 3000)
    return out.getvalue()


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def note(self, code):
        with LOCK, open(A.log, "a") as f:
            f.write(f"{time.time():.3f} {self.command} {self.path} {code} {self.headers.get('Range', '')}\n")

    def sid(self):
        m = re.search(r"(?:^|;\s*)sid=([\w-]+)", self.headers.get("Cookie") or "")
        return m.group(1) if m else ""

    def logged_in(self):
        sid = self.sid()
        if sid == "ok":
            return not A.session_pages
        with LOCK:
            return sid in SESS

    def count_view(self):
        """A page view on this login; past --session-pages the login is gone (like a site that
        signs you out after a while)."""
        sid = self.sid()
        with LOCK:
            if sid in SESS:
                SESS[sid] += 1
                if A.session_pages and SESS[sid] > A.session_pages:
                    del SESS[sid]
                    LOGOUTS[0] += 1

    def send(self, code, body=b"", ctype="text/html; charset=utf-8", headers=None, cut=False):
        self.note(code)
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        end = len(body) // 2 if cut else len(body)
        for i in range(0, end, 65536):
            piece = body[i:min(i + 65536, end)]
            BUCKET.take(len(piece))
            self.wfile.write(piece)
        if cut:
            self.wfile.flush()
            self.close_connection = True
            self.connection.shutdown(2)

    def first_time(self, key):
        with LOCK:
            SEEN[key] = SEEN.get(key, 0) + 1
            return SEEN[key] == 1

    def do_HEAD(self):
        self.do_GET()

    def video_player(self, path):
        """Vimeo's and Wistia's servers, as the page's players and CEREBRO see them. As on the real
        ones, the films are only for the site they are embedded on (the referrer)."""
        cors = {"Access-Control-Allow-Origin": "*"}
        from_site = (self.headers.get("Referer") or "").startswith(f"http://127.0.0.1:{A.port}/")
        m = re.match(r"^/video/(\d+)$", path)                                 # Vimeo's player
        if m:
            return self.send(200, f"""<!doctype html><title>Film {m.group(1)}</title><body style="margin:0;background:#000">
<video src="/film/{m.group(1)}.mp4" controls muted style="width:100%;height:100%"></video></body>""")
        m = re.match(r"^/(vimeo-files|film)/(\d+)\.mp4$", path)                # ...and its film
        if m:
            if m.group(1) == "vimeo-files" and not from_site:
                VIDEO_STATS["refused"] += 1
                return self.send(403, "not on this website", "text/plain")
            VIDEO_STATS["vimeo"] += m.group(1) == "vimeo-files" and self.command == "GET"
            return self.send(200, tiny_video(m.group(2)), "video/mp4")
        m = re.match(r"^(?:/wistia)?/embed/medias/(\w+)\.(jsonp?)$", path)       # Wistia's list of a video's files
        if m:
            text = json.dumps(wistia_media(m.group(1)))
            if m.group(2) == "jsonp":
                return self.send(200, f'window["wistiajsonp-/embed/medias/{m.group(1)}.jsonp"] = {text};',
                                 "application/javascript", cors)
            if not from_site:
                VIDEO_STATS["refused"] += 1
                return self.send(403, '{"error":"not allowed on this website"}', "application/json", cors)
            return self.send(200, text, "application/json", cors)
        m = re.match(r"^/wistia/deliveries/(\w+-(?:1080|720|orig))\.bin$", path)
        if m:
            VIDEO_STATS["wistia"] += self.command == "GET"
            return self.send(200, tiny_video(m.group(1)), "application/octet-stream", cors)
        m = re.match(r"^/wistia/embed/captions/(\w+)\.(json|vtt)$", path)
        if m and m.group(2) == "json":
            return self.send(200, '{"captions":[{"language":"eng"}]}', "application/json", cors)
        if m:
            return self.send(200, f"WEBVTT\n\n00:00.000 --> 00:01.000\nFilm {m.group(1)}\n", "text/vtt", cors)
        return self.send(404, "no", "text/plain", cors)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        if urlparse(self.path).path == "/login":
            sid = uuid.uuid4().hex
            with LOCK:
                SESS[sid] = 0
                LOGINS[0] += 1
            return self.send(303, b"", headers={"Location": "/dashboard", "Set-Cookie": f"sid={sid}; Path=/"})
        self.send(204)

    def do_GET(self):
        with LOCK:
            if FIRST[0] is None:
                FIRST[0] = time.monotonic()
        if outage_now():                         # the internet is gone: nothing comes back
            self.note("DROP")
            self.close_connection = True
            try:
                self.connection.shutdown(2)
            except OSError:
                pass
            return
        u = urlparse(self.path)
        path, q = u.path, parse_qs(u.query)
        if re.search(r"vimeo|wistia", self.headers.get("Host") or "") or path.startswith(("/wistia/", "/vimeo-files/")):
            return self.video_player(path)
        if path.startswith("/wp-content/"):
            if self.command == "GET" and unlucky(path, A.fail) and self.first_time(path):
                return self.send(503, "busy")
            if path.endswith(".css"):
                return self.send(200, CSS, "text/css")
            if path.endswith(".svg"):
                name = path.rsplit("/", 1)[-1].split(".")[0]
                return self.send(200, svg(name[:10], "#%06x" % (int(hashlib.md5(name.encode()).hexdigest(), 16) % 0xffffff)),
                                 "image/svg+xml")
            if path.endswith(".png"):
                return self.send(200, png(path), "image/png")
            if path.endswith(".woff2"):
                return self.send(200, b"wOF2" + b"\0" * 2000, "font/woff2")
            return self.send(404, "no")
        if path == "/login":
            return self.send(200, """<!doctype html><title>Log in</title><form method=post action=/login>
<input name=user type=text placeholder=Email><input name=pass type=password><button>Log in</button></form>""")
        if path == "/logout":
            return self.send(303, b"", headers={"Location": "/login", "Set-Cookie": "sid=; Path=/; Max-Age=0"})
        if path.startswith(("/premium/", "/wp-admin")):       # never open to this account
            return self.send(302, b"", headers={"Location": "/login?redirect_to=" + quote(path)})
        if path == "/_stats":
            return self.send(200, f"logins={LOGINS[0]} logouts={LOGOUTS[0]} " + " ".join(
                f"{k}={v}" for k, v in VIDEO_STATS.items()), "text/plain")
        if not self.logged_in():
            return self.send(302, b"", headers={"Location": "/login"})
        if not path.startswith(("/file-download.php", "/media/", "/api/", "/static/")):
            self.count_view()
        if path == "/file-download.php":
            fid = (q.get("id") or [""])[0]
            if fid.startswith("pack-"):
                _, si, u = fid.split("-")
                body = pack_body(int(si), int(u))
                name = f"{SUBJECTS[int(si)]} unit {u} - all resources.zip"
            elif fid in FILES:
                name, size = FILES[fid]
                body = file_body(fid, size)
            else:
                return self.send(404, NOT_FOUND)
            key = "dl" + fid
            if self.command == "GET" and unlucky(key, A.fail) and self.first_time(key):
                return self.send(503, "The server is busy")
            hdr = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "Accept-Ranges": "bytes"}
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                start = int(rng[6:].split("-")[0] or 0)
                hdr["Content-Range"] = f"bytes {start}-{len(body) - 1}/{len(body)}"
                return self.send(206, body[start:], "application/octet-stream", hdr)
            cut = self.command == "GET" and len(body) > 100000 and unlucky("cut" + fid, A.cut) and self.first_time("cut" + fid)
            return self.send(200, body, "application/octet-stream", hdr, cut=cut)
        if path == "/static/hls.min.js":
            real = Path("/tmp/hlsjs/package/dist/hls.min.js")
            return self.send(200, real.read_bytes() if real.exists() else TINY_HLS_JS, "application/javascript")
        m = re.match(r"^/(?:media/hls/(\w+)/master\.m3u8|api/stream/(\w+))$", path)
        if m:
            vid = m.group(1) or m.group(2)
            t = float((q.get("token") or ["0"])[0])
            if time.time() - t > A.token_ttl:
                return self.send(403, "link expired")
            body = (hls_dir(vid) / "master.m3u8").read_text()
            body = re.sub(r"^(v\d+/index\.m3u8)$", lambda x: f"/media/hls/{vid}/{x.group(1)}", body, flags=re.M)
            body = body.replace("#EXT-X-STREAM-INF:", "#EXT-X-STREAM-INF:SUBTITLES=\"subs\",")
            body = body.replace("#EXTM3U", "#EXTM3U\n#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID=\"subs\",NAME=\"English\","
                                f"LANGUAGE=\"en\",DEFAULT=YES,AUTOSELECT=YES,URI=\"/media/hls/{vid}/subs/index.m3u8\"", 1)
            return self.send(200, body, "application/vnd.apple.mpegurl" if m.group(1) else "text/plain")
        m = re.match(r"^/media/hls/(\w+)/subs/(index\.m3u8|en\.vtt)$", path)
        if m:
            if m.group(2) == "en.vtt":
                return self.send(200, f"WEBVTT\n\n00:00:00.000 --> 00:00:05.000\nLesson video {m.group(1)}: captions work\n", "text/vtt")
            return self.send(200, "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:6\n#EXT-X-PLAYLIST-TYPE:VOD\n"
                             "#EXTINF:6.0,\nen.vtt\n#EXT-X-ENDLIST\n", "application/vnd.apple.mpegurl")
        m = re.match(r"^/media/hls/(\w+)/(v\d+/[\w.]+)$", path)
        if m:
            f = hls_dir(m.group(1)) / m.group(2)
            if not f.exists():
                return self.send(404, "no")
            return self.send(200, f.read_bytes(), "application/vnd.apple.mpegurl" if f.suffix == ".m3u8" else "video/mp2t")
        if not path.endswith("/") and "." not in path.rsplit("/", 1)[-1] and path not in ("/dashboard", "/login") \
                and not path.startswith(("/missing-", "/old-page-", "/go/")):
            loc = path + "/" + ("?" + u.query if u.query else "")     # like WordPress: add the slash
            return self.send(301, b"", headers={"Location": loc})
        if path.startswith("/missing-"):
            return self.send(404, NOT_FOUND)
        if path.startswith("/old-page-"):
            return self.send(200, NOT_FOUND)
        if path.startswith("/go/"):
            si, u, n = (int(x) for x in path[4:].split("-"))
            return self.send(301, b"", headers={"Location": lesson_url(SUBJECTS[si], u, n)})
        if self.command == "GET" and path not in ("/dashboard",) and unlucky("page" + path, A.fail) \
                and self.first_time("page" + path):
            return self.send(503, "busy")
        if path == "/my-account/":
            return self.send(200, head("My account") + "<h1>My account</h1><p>Your saved lessons and settings.</p>" + FOOT)
        if path in ("/", "/dashboard"):
            body = head("Dashboard") + "<h1>Welcome back</h1><ul>" + "".join(
                f'<li><a href="/subjects/{slug(s)}/">{s}</a></li>' for s in SUBJECTS) + "</ul>" + (
                '<p><a href="/wp-admin/">Site admin</a></p>' if A.walls else "") + FOOT
            return self.send(200, body)
        parts = [p for p in path.split("/") if p]
        names = {slug(s): (i, s) for i, s in enumerate(SUBJECTS)}
        if len(parts) >= 2 and parts[0] == "subjects" and parts[1] in names:
            si, s = names[parts[1]]
            if len(parts) == 2:
                return self.send(200, subject_page(si, s))
            u = int(parts[2].split("-")[1])
            if len(parts) == 3:
                return self.send(200, unit_page(si, s, u))
            n = int(parts[3].split("-")[1])
            if n <= A.lessons:
                return self.send(200, lesson_page(si, s, u, n))
        return self.send(404, NOT_FOUND)


class Server(ThreadingHTTPServer):
    """http, and on the same port https for the video players' addresses (which are https on real
    pages) - with a made-up certificate that the test's browser is told to accept."""
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(Path(__file__).resolve().parent / "no_internet" / "players.pem")

    def finish_request(self, request, address):
        if request.recv(1, socket.MSG_PEEK) != b"\x16":          # (the first byte of a secure connection)
            return super().finish_request(request, address)
        with self.tls.wrap_socket(request, server_side=True) as secure:
            super().finish_request(secure, address)


ThreadingHTTPServer.daemon_threads = True
ThreadingHTTPServer.handle_error = lambda self, request, address: None   # dropped connections: on purpose
print(f"{len(FILES)} files, {sum(s for _, s in FILES.values()) / 1e6:.1f} MB, "
      f"{len(SUBJECTS) * (1 + A.units * (1 + A.lessons)) + 1} pages", flush=True)
Server(("127.0.0.1", A.port), H).serve_forever()
