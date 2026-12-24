"""Checks of videos, sound and downloads in the any-site engine (anysite/media.py).

    python tests/anysite_media_check.py [--quick] [--port N]        --quick: without the browser part

Uses the made-up video and downloads sites of tests/sites, and one more made here with the harder kinds
of video. Every site is recorded, its server is told to stop answering, and the copy is opened in a
fresh browser without a network. The servers count every request, so "fetched once" is checked with
their numbers, not ours. Nothing on the internet is contacted.
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
work = Path(tempfile.mkdtemp(prefix="anysite_media_"))
os.environ["CEREBRO_PRIVATE_DIR"] = str(work / "private")

from anysite import media  # noqa: E402
from anysite.gate import Gate, Ledger  # noqa: E402
from anysite.media import file_name, files, has_expired, read_dash, read_hls  # noqa: E402
from anysite.recorder import Recorder, recording_options  # noqa: E402
from anysite.replay_core import answer, answer_from_store, context_options  # noqa: E402
from anysite.store import Store  # noqa: E402
from anysite.wire import launch_browser  # noqa: E402
from sites.base import MEDIA, Reply, Site, noise, page as html, sha256  # noqa: E402
from sites.walk import Walker  # noqa: E402

fails = []


def check(ok, what, more=""):
    print(("  ok   " if ok else "  FAIL ") + what + (f"   [{str(more)[:1500]}]" if not ok and more != "" else ""), flush=True)
    if not ok:
        fails.append(what)


# ------------------------------------------------------------------------------------ without a browser
def names():
    print("Names of files")
    a = "https://cdn.test/v/clip.mp4"
    n = file_name
    check(n(a + "?X-Amz-Date=20260101T000000Z&X-Amz-Signature=ab&X-Amz-Expires=60") == n(a + "?X-Amz-Date=20260201T000000Z&X-Amz-Signature=cd&X-Amz-Expires=60"),
          "a file signed anew keeps its name")
    check(n(a + "?until=1790000000&sig=abc") == n(a + "?until=1790000999&sig=def") == n(a), "also when the end time has a name of its own")
    check(n(a + "?exp=1790000000&hmac=1&part=2") != n(a + "?exp=1790000000&hmac=1&part=3"), "other parameters still count")
    check(n("https://c.test/get.php?token=aaa") != n("https://c.test/get.php?token=bbb"), "a code that may say which file is meant stays in")
    check(n("https://c.test/v/master.m3u8?token=aaa") != n("https://c.test/v/master.m3u8?token=bbb"), "so does the code of a list")
    check(n("https://c.test/file-download.php?id=1") != n("https://c.test/file-download.php?id=2"), "two ids, two files")
    check(n("https://c.test/exp=1790000000~acl=/*~hmac=0123456789abcdef01/v/a.ts") == n("https://c.test/exp=1790009999~acl=/*~hmac=fedcba98765432100f/v/a.ts"),
          "a signature inside the path is left out")
    now = int(time.time())
    check(has_expired(a + f"?until={now - 5}&sig=x") and not has_expired(a + f"?until={now + 60}&sig=x") and not has_expired(a + "?expires=1500000000"),
          "a link that has run out is told from one that has not")
    check(has_expired(a + "?X-Amz-Date=20200101T000000Z&X-Amz-Signature=ab&X-Amz-Expires=60"), "the same for the other way of writing it")
    said = media._said_name
    check(said([("Content-Disposition", "attachment; filename=\"x.pdf\"; filename*=UTF-8''Caf%C3%A9%20menu.pdf")]) == "Café menu.pdf",
          "the name the site gives a file is read")
    check(media._safe('a/b:c*?"<>|.pdf ') == "a b c .pdf" and media._safe("con.txt") == "_con.txt", "and made fit for every system", media._safe('a/b:c*?"<>|.pdf '))
    name = lambda addr, title="", shown="", ct="", kind="documents": media._nice_name(  # noqa: E731
        {"kind": kind, "shown": shown, "address": addr, "id": 7}, [("content-type", ct)], title, b"")
    check(name("https://a.test/file-download.php?id=3", "Week 1", ct="application/pdf") == "Week 1.pdf", "an address that says nothing: the page's title")
    check(name("https://a.test/x/Lesson%20plan.docx") == "Lesson plan.docx" and name("https://a.test/9f8e7d6c5b4a/", "Talk", ct="video/mp4") == "Talk.mp4",
          "names from the address, and an ending from the type")
    check(name("https://a.test/hls/master.m3u8", "My talk", kind="stream") == "My talk.mp4", "a video in pieces is called after its page")


MAIN = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a1",NAME="English",DEFAULT=YES,URI="audio/en.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a2",NAME="Loud",URI="audio/loud.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="s",NAME="English",URI="subs/en.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=6000000,RESOLUTION=1920x1080,CODECS="avc1.640028,mp4a.40.2",AUDIO="a2"
v1080.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2500000,RESOLUTION=1280x720,CODECS="hvc1.1.6.L93.B0",AUDIO="a1",SUBTITLES="s"
v720h.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1280x720,CODECS="avc1.64001f,mp4a.40.2",AUDIO="a1",SUBTITLES="s"

v720.m3u8?x=1
#EXT-X-I-FRAME-STREAM-INF:BANDWIDTH=100000,URI="frames.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360,CODECS="avc1.64001e,mp4a.40.2",AUDIO="a1"
v360.m3u8
"""
PIECES = """#EXTM3U
#EXT-X-TARGETDURATION:6
#EXT-X-KEY:METHOD=AES-128,URI="https://keys.test/k1"
#EXT-X-MAP:URI="init.mp4"
#EXTINF:6.0,
a1.m4s
#EXTINF:6.0,
#EXT-X-GAP
gone.m4s
#EXTINF:3.5,
a2.m4s
"""
MPD = """<?xml version="1.0"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" xmlns:cenc="urn:mpeg:cenc:2013" type="static" mediaPresentationDuration="PT0H0M10.5S">
 <BaseURL>https://cdn.test/vid/</BaseURL><BaseURL>https://spare.test/vid/</BaseURL>
 <Period>
  <AdaptationSet mimeType="video/mp4"><SegmentTemplate timescale="1000" duration="4000" startNumber="1" initialization="$RepresentationID$/init.mp4" media="$RepresentationID$/n$Number%03d$.m4s"/>
   <Representation id="hd" bandwidth="5000000" height="1080" codecs="avc1.640028"/><Representation id="sd" bandwidth="1500000" height="720" codecs="avc1.64001f"/>
   <Representation id="ld" bandwidth="500000" height="360" codecs="avc1.64001e"/></AdaptationSet>
  <AdaptationSet mimeType="audio/mp4" lang="en"><SegmentTemplate timescale="100" initialization="a/i.mp4" media="a/$Time$.m4s"><SegmentTimeline><S t="0" d="400" r="1"/><S d="250"/></SegmentTimeline></SegmentTemplate>
   <Representation id="a" bandwidth="96000" codecs="mp4a.40.2"/><Representation id="a_hi" bandwidth="192000" codecs="mp4a.40.2"/></AdaptationSet>
  <AdaptationSet mimeType="text/vtt"><Representation id="t" bandwidth="100"><BaseURL>subs.vtt</BaseURL></Representation></AdaptationSet>
 </Period></MPD>"""


def lists():
    print("Lists of video pieces")
    p = read_hls(MAIN, "https://site.test/v/main.m3u8", 720)
    check(p.lists == ["https://site.test/v/v720.m3u8?x=1", "https://site.test/v/audio/en.m3u8", "https://site.test/v/subs/en.m3u8"],
          "HLS: one quality is chosen, with its sound and subtitles", p.lists)
    check(p.text.count("v720.m3u8?x=1") == 4 and "v1080" not in p.text and "frames.m3u8" not in p.text and "loud" not in p.text and p.height == 720,
          "HLS: every quality on the list leads to the chosen one", p.text)
    check(read_hls(MAIN, "https://site.test/", 480).height == 360 and read_hls(MAIN, "https://site.test/", 100).height == 360,
          "HLS: a lower wish gives a lower quality, or the smallest there is")
    p = read_hls(PIECES, "https://site.test/v/v.m3u8")
    check([(x.what, x.address.rsplit("/", 1)[1]) for x in p.parts] == [("key", "k1"), ("start", "init.mp4"), ("piece", "a1.m4s"), ("piece", "a2.m4s")],
          "HLS: key, start and pieces are found; a gap is left alone", p.parts)
    check(p.live and p.text.rstrip().endswith("#EXT-X-ENDLIST") and not p.protected and not p.simple, "HLS: a broadcast is ended where the copy ends")
    apple = PIECES.replace('URI="https://keys.test/k1"', 'URI="skd://x",KEYFORMAT="com.apple.streamingkeydelivery"').replace("AES-128", "SAMPLE-AES")
    check(read_hls(apple, "https://site.test/v/v.m3u8").protected == media.PROTECTED, "HLS: copy protection is noticed")
    p = read_dash(MPD, "https://site.test/x.mpd", 720)
    got = [x.address.replace("https://cdn.test/vid/", "") for x in p.parts]
    check(got == ["sd/init.mp4", "sd/n001.m4s", "sd/n002.m4s", "sd/n003.m4s", "a/i.mp4", "a/0.m4s", "a/400.m4s", "a/800.m4s", "subs.vtt"],
          "DASH: the pieces of one picture and one sound", got)
    check('id="sd"' in p.text and 'id="hd"' not in p.text and 'id="a_hi"' in p.text and "spare.test" not in p.text and "ns0:" not in p.text and
          read_dash(p.text, "https://site.test/x.mpd", 720).parts[1].address == "https://cdn.test/vid/sd/n001.m4s", "DASH: the list is cut down to them", p.text)
    locked = MPD.replace('<AdaptationSet mimeType="video/mp4">', '<AdaptationSet mimeType="video/mp4"><ContentProtection schemeIdUri="urn:uuid:edef8ba9-79d6-4ace-a3c8-27dcd51d21ed"/>')
    check(read_dash(locked, "https://site.test/x.mpd").protected and not p.protected, "DASH: copy protection is noticed")
    try:
        read_dash('<!DOCTYPE a [<!ENTITY b "c">]>' + MPD, "https://site.test/x.mpd")
        check(False, "a list with traps in it is refused")
    except ValueError:
        check(True, "a list with traps in it is refused")


def bodies():
    print("Named files and joined pieces")
    with Store(work / "bodies") as s:
        one, two = noise("one", 6_000_000), noise("two", 70_000)
        a, b = s.add_body(one), s.add_body(two)
        whole = s.join_bodies([a, b])
        check(whole == sha256(one + two) and s.read_body(a) == one and s.read_body(b, 5, 15) == two[5:15] and s.read_body(b) == two,
              "joined pieces can still be read one by one")
        place = s.name_body(whole, "Files/Videos/A talk.mp4")
        stored = sum(f.stat().st_size for f in s.save.rglob("*") if f.is_file())
        check(place == "Files/Videos/A talk.mp4" and stored == len(one + two) == s.counts()["bytes"], "a named file is moved, not copied", (place, stored))
        check(b"".join(s.iter_body(b)) == two and Path(s.body_path(b)).read_bytes() == two and not s.check_bodies(deep=True), "and still read from there")
        pdf = s.add_body(noise("pdf", 9000))
        (s.save / "Files/PDF").mkdir()
        (s.save / "Files/PDF/x.pdf").write_bytes(b"the person's own")
        check(s.name_body(pdf, "Files/PDF/x.pdf") == "Files/PDF/x (2).pdf", "a name that is taken gets a number")
        os.replace(s.save / "Files/PDF/x (2).pdf", s.save / "Files/renamed by me.pdf")
        check(s.read_body(pdf) == noise("pdf", 9000) and s.body_place(pdf) == "Files/renamed by me.pdf", "a file the person renamed is found again")
        text = s.add_body(b"Name,Mark\nAda,9\n", "text/csv")
        check(s.name_body(text, "Files/a.csv") == "", "text waits until it is cleaned of sign-in values")
        s.add_exchange("GET", "https://a.test/m.csv", 200, [("content-type", "text/csv")], None, body_sha=text)
        s.checkpoint()
        check(s.name_body(text, "Files/a.csv") == "Files/a.csv", "and gets its name afterwards")
        s.checkpoint()
    with Store(work / "bodies") as s:
        check(not s.check_bodies(deep=True), "all of it is there after opening the copy again")


# ------------------------------------------------------------------------------------ a site with harder videos
S = Site("streams", "http://streams.localhost/", ["streams.localhost", "cdn.streams.localhost"], "videos in pieces of every kind")
H, C = "http://streams.localhost", "http://cdn.streams.localhost"
CORS = {"Access-Control-Allow-Origin": "*"}
KEY = hashlib.sha256(b"video").digest()[:16]
PART = {n: (MEDIA / n).read_bytes() for n in (f"{q}_{x}" for q in ("low", "high") for x in ("init.mp4", "0.m4s", "1.m4s", "2.m4s"))}
SECRET_PARTS = {}                                  # the same pieces, encrypted (filled in with the browser's help)
CODECS = 'avc1.42c00b,mp4a.40.2'
BIG = noise("a big download", 70 << 20)

PLAYER = """
const say = t => document.getElementById('t').textContent = t, get = async (u, o) => { const r = await fetch(u, o); if (!r.ok) throw Error(u + ' ' + r.status); return r; };
const at = l => Object.fromEntries([...l.matchAll(/([A-Z-]+)=("[^"]*"|[^,]*)/g)].map(m => [m[1], m[2].replace(/"/g, '')]));
async function feed(v, codecs, parts) {
  const ms = new MediaSource(); v.src = URL.createObjectURL(ms); await new Promise(r => ms.addEventListener('sourceopen', r, {once: true}));
  const b = ms.addSourceBuffer('video/mp4; codecs="' + codecs + '"');
  for (const p of parts) { b.appendBuffer(await p()); await new Promise((ok, no) => { b.onupdateend = ok; b.onerror = () => no(Error('bad piece')); }); }
  ms.endOfStream(); say('Ready: ' + Math.round(v.duration) + ' seconds'); }
async function hls(v, u) {
  let text = await (await get(u)).text(), codecs = '%C', lines = text.split('\\n'), best = null, sound = null;
  lines.forEach((l, i) => { if (l.startsWith('#EXT-X-STREAM-INF')) { const a = at(l); if (!best || +a.BANDWIDTH >= +best.BANDWIDTH) best = {...a, u: lines[i + 1]}; }
    if (l.startsWith('#EXT-X-MEDIA') && at(l).URI) sound = at(l).URI; });
  if (sound) { const su = new URL(sound, u).href; for (const l of (await (await get(su)).text()).split('\\n')) if (l && l[0] !== '#') await get(new URL(l, su)); }
  if (best) { u = new URL(best.u, u).href; text = await (await get(u)).text(); }
  while (!text.includes('#EXT-X-ENDLIST')) { say('Live'); await new Promise(r => setTimeout(r, 700)); text = await (await get(u)).text(); }
  const parts = []; let key = null, range = null, n = 0, from = 0;
  for (const l of text.split('\\n')) {
    if (l.startsWith('#EXT-X-KEY')) { const k = await (await get(new URL(at(l).URI, u))).arrayBuffer(); key = await crypto.subtle.importKey('raw', k, 'AES-CBC', false, ['decrypt']); }
    const load = (a, r) => async () => (await get(new URL(a, u), r ? {headers: {Range: 'bytes=' + r[1] + '-' + (r[1] + r[0] - 1)}} : {})).arrayBuffer();
    if (l.startsWith('#EXT-X-MAP')) { const a = at(l), r = a.BYTERANGE && a.BYTERANGE.split('@').map(Number); parts.push(load(a.URI, r)); if (r) from = r[1] + r[0]; }
    if (l.startsWith('#EXT-X-BYTERANGE')) { const r = l.slice(17).split('@').map(Number); range = [r[0], r.length > 1 ? r[1] : from]; from = range[1] + range[0]; }
    if (l && l[0] !== '#') { const g = load(l, range), iv = new Uint8Array(16); iv[15] = n++; range = null;
      parts.push(key ? async () => crypto.subtle.decrypt({name: 'AES-CBC', iv}, key, await g()) : g); } }
  await feed(v, codecs, parts); }
async function dash(v, u) {
  const d = new DOMParser().parseFromString(await (await get(u)).text(), 'text/xml'), set = d.querySelector('AdaptationSet[mimeType^=video]'), t = set.querySelector('SegmentTemplate');
  const reps = [...set.querySelectorAll('Representation')].sort((a, b) => b.getAttribute('bandwidth') - a.getAttribute('bandwidth')), id = reps[0].id;
  if (d.querySelector('ContentProtection')) { await get(new URL(t.getAttribute('initialization').replace('$RepresentationID$', id), u)); return; }
  const f = (n, x) => async () => (await get(new URL(t.getAttribute(n).replace('$RepresentationID$', id).replace('$Number$', x), u))).arrayBuffer();
  await feed(v, '%C', [f('initialization'), ...[0, 1, 2].map(i => f('media', i))]); }
const go = f => f().catch(e => say('It failed: ' + e.message));
""".replace("%C", CODECS)


def watch(title, start, extra=""):
    return html(title, f'<h1>{title}</h1><video id="v" muted controls width="320"></video><p id="t">Getting ready</p>{extra}<script src="/player.js"></script>'
                       f"<script>const v = document.getElementById('v'); {start}</script>")


S.asset("streams.localhost/player.js", PLAYER, "text/javascript")
S.get("streams.localhost/")(lambda ask: html("Videos", "<h1>Videos</h1>"))
S.get("streams.localhost/secret")(lambda ask: watch("A secret talk", f"go(() => hls(v, '{C}/secret/main.m3u8?token=' + Math.random().toString(36).slice(2)))"))
S.get("streams.localhost/onefile")(lambda ask: watch("All in one file", f"go(() => hls(v, '{C}/onefile/main.m3u8'))"))
S.get("streams.localhost/dash")(lambda ask: watch("In the other format", f"go(() => dash(v, '{C}/dash/talk.mpd'))"))
S.get("streams.localhost/locked")(lambda ask: watch("Protected film", f"go(() => dash(v, '{C}/locked/film.mpd'))"))
S.get("streams.localhost/apple")(lambda ask: watch("Protected show", f"go(() => hls(v, '{C}/apple/main.m3u8'))"))
S.get("streams.localhost/live")(lambda ask: watch("Going out now", f"go(() => hls(v, '{C}/live/now.m3u8'))"))
S.get("streams.localhost/broken")(lambda ask: watch("With a hole", f"go(() => hls(v, '{C}/broken/main.m3u8'))"))
S.get("streams.localhost/click")(lambda ask: watch(
    "Press to play", f"document.getElementById('go').onclick = e => {{ if (e.isTrusted) {{ e.target.remove(); go(() => hls(v, '{C}/click/main.m3u8')).then(() => v.play()); }} }}",
    '<button id="go" aria-label="Play video">&#9654;</button>'))
S.get("streams.localhost/film")(lambda ask: html("A signed film", '<h1>A signed film</h1><script>fetch("/film-link").then(r => r.json()).then(j => {'
                                                 'const v = document.createElement("video"); v.id = "v"; v.muted = true; v.src = j.url; document.body.append(v); });</script>'))
S.get("streams.localhost/big")(lambda ask: html("Big", '<h1>Big</h1><a id="b" href="/files/everything.zip">Everything</a>'))
S.get("streams.localhost/files/everything.zip")(lambda ask: Reply(BIG, "application/zip", ranges=True, headers={"Content-Disposition": 'attachment; filename="everything.zip"'}))


@S.get("streams.localhost/film-link")
def film_link(ask):
    n = S.state["n"] = S.state.get("n", 0) + 1
    return {"url": f"{C}/film/{hashlib.md5(b'film').hexdigest()}.mp4?until={int(time.time()) + 30}&sig={n:024x}"}


@S.get("cdn.streams.localhost/{path*}")
def cdn(ask, path):
    folder, _, name = path.partition("/")
    text = lambda t: Reply("#EXTM3U\n#EXT-X-VERSION:7\n#EXT-X-TARGETDURATION:2\n" + t, "application/vnd.apple.mpegurl", headers=CORS)  # noqa: E731
    pieces = "".join(f"#EXTINF:2.0,\nhigh_{i}.m4s\n" for i in range(3))
    vod = '#EXT-X-MAP:URI="high_init.mp4"\n' + pieces + "#EXT-X-ENDLIST\n"
    if folder == "film":
        return Reply((MEDIA / "clip.mp4").read_bytes(), "video/mp4", ranges=True, headers=CORS)
    if path == "secret/main.m3u8":
        code = ask.query["token"]
        return text(f'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="English",DEFAULT=YES,URI="sound.m3u8?token={code}"\n'
                    f'#EXT-X-STREAM-INF:BANDWIDTH=9000000,RESOLUTION=1920x1080,CODECS="{CODECS}",AUDIO="a"\nhuge.m3u8?token={code}\n'
                    f'#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=1280x720,CODECS="{CODECS}",AUDIO="a"\nhd.m3u8?token={code}\n')
    if path == "secret/hd.m3u8":
        code = ask.query["token"]
        return text('#EXT-X-MAP:URI="high_init.mp4"\n#EXT-X-KEY:METHOD=AES-128,URI="key?id=5"\n' + "".join(
            f"#EXTINF:2.0,\nenc_{i}.bin.ts?token={code}\n" for i in range(3)) + "#EXT-X-ENDLIST\n")
    if path == "secret/sound.m3u8":
        return text('#EXT-X-MAP:URI="low_init.mp4"\n' + pieces.replace("high", "low") + "#EXT-X-ENDLIST\n")
    if path == "secret/key":
        return Reply(KEY, "application/octet-stream", headers=CORS)
    if name.startswith("enc_"):
        return Reply(SECRET_PARTS[int(name[4])], "video/mp2t", headers=CORS)
    if path == "onefile/main.m3u8":
        sizes = [len(PART["high_init.mp4"])] + [len(PART[f"high_{i}.m4s"]) for i in range(3)]
        return text(f'#EXT-X-MAP:URI="all.mp4",BYTERANGE="{sizes[0]}@0"\n#EXT-X-BYTERANGE:{sizes[1]}@{sizes[0]}\n#EXTINF:2.0,\nall.mp4\n'
                    f"#EXT-X-BYTERANGE:{sizes[2]}\n#EXTINF:2.0,\nall.mp4\n#EXT-X-BYTERANGE:{sizes[3]}\n#EXTINF:2.0,\nall.mp4\n#EXT-X-ENDLIST\n")
    if path == "onefile/all.mp4":
        return Reply(b"".join(PART["high_" + x] for x in ("init.mp4", "0.m4s", "1.m4s", "2.m4s")), "video/mp4", ranges=True, headers=CORS)
    if path in ("dash/talk.mpd", "locked/film.mpd"):
        lock = '<ContentProtection schemeIdUri="urn:uuid:edef8ba9-79d6-4ace-a3c8-27dcd51d21ed"/>' if folder == "locked" else ""
        return Reply(f'<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT6S"><Period>'
                     f'<AdaptationSet mimeType="video/mp4">{lock}<SegmentTemplate duration="2" startNumber="0" initialization="$RepresentationID$_init.mp4" media="$RepresentationID$_$Number$.m4s"/>'
                     f'<Representation id="huge" bandwidth="9000000" height="1080" codecs="{CODECS}"/><Representation id="high" bandwidth="90000" height="90" codecs="{CODECS}"/>'
                     f'<Representation id="low" bandwidth="45000" height="54" codecs="{CODECS}"/></AdaptationSet></Period></MPD>', "application/dash+xml", headers=CORS)
    if path == "apple/main.m3u8":
        return text('#EXT-X-KEY:METHOD=SAMPLE-AES,URI="skd://film",KEYFORMAT="com.apple.streamingkeydelivery",KEYFORMATVERSIONS="1"\n' + vod)
    if path == "live/now.m3u8":
        return text('#EXT-X-MAP:URI="high_init.mp4"\n' + pieces)
    if path == "broken/main.m3u8":
        return text(vod.replace("high_2", "missing_2"))
    if path == "click/main.m3u8":
        return text(vod)
    if name in PART and folder != "secret" or name.startswith("low") or name == "high_init.mp4":
        return Reply(PART[name], "video/mp4", headers=CORS)
    return Reply("no such piece", "text/plain", 404, CORS)


# ------------------------------------------------------------------------------------ with a browser
def gone(ground, name):
    """From now on the site answers nothing, and says how often it was still asked."""
    site = ground.site(name)
    before = sum(v for k, v in site.counts.items() if k.startswith(("GET", "POST", "HEAD")))
    return lambda: sum(v for k, v in site.counts.items() if k.startswith(("GET", "POST", "HEAD"))) - before


class Live:
    """A recording with the gate and the ledger in place."""

    def __init__(self, pw, folder, ledger, mode="explore", **more):
        self.store, self.browser = Store(folder), launch_browser(pw)
        self.context = self.browser.new_context(**recording_options())
        self.gate = Gate(self.context, mode=mode, ledger=ledger)
        self.rec = Recorder(self.context, self.store, gate=self.gate)
        for k, v in more.items():
            setattr(self.rec.media, k, v)

    def visit(self, address, do=None, play=False, note=True):
        page = self.context.new_page()
        page.goto(address)
        self.rec.wait_quiet(page)
        got = do(page) if do else None
        if play:
            got = self.rec.media.start_playback(page)
        self.rec.wait_quiet(page)
        if note:
            self.rec.on_page(page.url, page.title())
        self.gate.leave(page)
        page.close()
        return got

    def close(self):
        self.rec.close()
        for p in self.context.pages:
            self.gate.leave(p)
        self.context.close()
        self.browser.close()
        self.store.close()


class Copy:
    """The copy, with the network cut."""

    def __init__(self, pw, folder):
        self.store, self.browser = Store(folder), launch_browser(pw, offline=True)
        self.context = self.browser.new_context(**context_options(self.store))
        self.replay = answer_from_store(self.context, self.store)

    def shows(self, address, words, run=None):
        page = self.context.new_page()
        try:
            page.goto(address)
            page.wait_for_function("w => document.body.innerText.includes(w)", arg=words, timeout=20000)
            return bool(page.evaluate(run)) if run else True
        except Exception as e:
            return f"{str(e).splitlines()[0]}; it shows {page.evaluate('document.body.innerText')[:150]!r}"
        finally:
            page.close()

    def close(self):
        self.context.close()
        self.browser.close()
        self.store.close()


JUMP = """async () => { const v = document.querySelector('video'); v.currentTime = 4.5; for (let i = 0; i < 100 && (v.seeking || v.readyState < 2); i++)
  await new Promise(r => setTimeout(r, 50)); return !v.seeking && v.readyState >= 2 && Math.abs(v.currentTime - 4.5) < 0.3; }"""


def video_site(pw, ground):
    print("The video site: pages are looked at first, the videos are fetched afterwards")
    site, folder, ledger = ground.site("video"), work / "video", Ledger(work / "video.ledger", 10, "run")
    site.reset()
    live = Live(pw, folder, ledger)
    for a in ("/", "/file", "/pieces"):
        live.visit("http://video.test" + a, play=a != "/")
    asked = sum(v for k, v in site.counts.items() if k.startswith("GET cdn."))
    check(asked == 0 and ledger.used() == 0, "looking at the pages fetches no video", dict(site.counts))
    held = live.rec.media.held()
    check(sorted(h["kind"] for h in held) == ["stream", "videos"], "both videos are on the list", held)
    got = live.rec.media.save_held()
    check(got["saved"] == 2 and not got["failed"], "both are saved", (got, live.store.losses()))
    check(live.rec.media.save_held(held) == {"saved": 0, "already": 2, "failed": 0, "waiting": 0, "protected": 0}, "asking again fetches nothing",
          live.store.losses())
    for a in ("/file", "/pieces"):
        live.visit("http://video.test" + a, play=True)
    counts = {k: v for k, v in site.counts.items() if k.startswith("GET cdn.")}
    check(counts and max(counts.values()) == 1, "nothing is fetched twice, not even when the pages are opened again", counts)
    check(site.counts.get("expired or unsigned link", 0) == 0, "no link is used after it ran out")
    check(ledger.used() == 2 and not ledger.entries("reserved"), "the ledger counts two files", ledger.entries())
    live.close()
    still = gone(ground, "video")
    copy = Copy(pw, folder)
    seen = Walker(copy.context, site.sheet).look()
    check(all(r.ok for r in seen) and len(seen) == 7, "the copy: both videos play and can be moved through, to the end", [r for r in seen if not r.ok])
    check(not copy.replay.misses and still() == 0, "nothing is missing and nobody asked the site", copy.replay.misses)
    there = {f["place"]: f for f in files(copy.store)}
    check(set(there) == {"Files/Videos/file/clip.mp4", "Files/Videos/pieces/In pieces.mp4"}, "both are ordinary files as well", list(there))
    joined = b"".join(PART["high_" + x] for x in ("init.mp4", "0.m4s", "1.m4s", "2.m4s"))
    check((folder / "Files/Videos/pieces/In pieces.mp4").read_bytes() == joined, "the pieces fit together as one video")
    size = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file() and f.name != "capture.sqlite")
    check(size < 3_062_860 + len(joined) + 60_000, "and nothing is stored twice", size)
    row = copy.store.one("SELECT body FROM exchanges WHERE address LIKE '%clip.mp4'")
    want = copy.store.read_body(row)
    r = answer(copy.store, "GET", "http://cdn.video.test/clip.mp4", {"range": "bytes=3000000-3000099"}, resource_type="media")
    check(r.status == 206 and r.body == want[3000000:3000100] and ("content-range", f"bytes 3000000-3000099/{len(want)}") in r.headers,
          "a part of the file is answered as a part", r.headers)
    check(answer(copy.store, "GET", "http://cdn.video.test/clip.mp4", {"range": "bytes=99999999-"}).status == 416, "a part that does not exist is refused")
    copy.close()


def downloads_site(pw, ground):
    print("The downloads site: every file counts")
    site, folder, ledger = ground.site("downloads"), work / "downloads", Ledger(work / "downloads.ledger", 8, "day")
    site.reset()
    d = "http://downloads.test"
    live = Live(pw, folder, ledger)
    links = []

    def look(page):
        links.extend({"address": a, "page": page.url, "label": t} for a, t in page.evaluate("[...document.links].map(a => [a.href, a.innerText])")
                     if "/again" not in a)

    def press(css):
        def do(page):
            look(page)
            live.rec.note_press(page, {"css": css}, page.inner_text(css))
            page.click(css, no_wait_after=True)
            page.wait_for_timeout(500)
            live.rec.press_done()
        return do
    live.visit(d + "/", press("#marks"))
    live.visit(d + "/again", press("button"))
    check(site.counts.get("counted downloads", 0) == 0, "pressing a download button fetches nothing yet", dict(site.counts))
    got = live.rec.media.save_held(links + live.gate.counted)
    n = site.counts.get("counted downloads", 0)
    check(got["saved"] == 5 and got["already"] == 0 or got["saved"] + got["already"] == len(links + live.gate.counted), "all five files are saved", (got, live.store.losses()))
    check(n == 5 == ledger.used(), "the site counted five downloads, and so did the ledger", (n, ledger.used(), ledger.entries()))
    check(all(v == 1 for k, v in site.counts.items() if k.startswith("counted: ")), "each of them once", dict(site.counts))
    live.visit(d + "/docs/guide.pdf", note=False)
    live.close()
    live = Live(pw, folder, ledger)
    got = live.rec.media.save_held(links)
    check(got["already"] == len(links) and site.counts["counted downloads"] == 5 == ledger.used(), "another run knows them all", (got, site.counts))
    live.close()
    still = gone(ground, "downloads")
    copy = Copy(pw, folder)
    seen = Walker(copy.context, site.sheet).look()
    check(all(r.ok for r in seen) and still() == 0, "the copy hands the files out again, under their names", [r for r in seen if not r.ok])
    place = {f["name"]: f["place"] for f in files(copy.store)}
    want = {f["name"]: f["sha256"] for f in site.sheet["files"]}
    check({n: sha256((folder / p).read_bytes()) for n, p in place.items() if p} == want, "all are under Files/ with their own names", place)
    check(not [r for r in copy.store.refused() if r["detail"] == "counted"], "none is still listed as held back", copy.store.refused())
    copy.close()
    with zipfile.ZipFile(folder / place["unit-1.zip"]) as z:
        check(z.testzip() is None, "the pack opens")

    print("The downloads site: the allowance runs out")
    site.reset()
    ledger = Ledger(work / "small.ledger", 2, "day")
    live = Live(pw, work / "small", ledger)
    got = live.rec.media.save_held([x for x in links if x["page"] == d + "/"])
    check(got["saved"] == 2 and got["waiting"] == 2 and site.counts["counted downloads"] == 2, "two are fetched and the others wait", (got, site.counts))
    ledger.set_allowance(100)
    site.counts["counted downloads"] = 8             # used up by somebody else: the site sends a page now
    got = live.rec.media.save_held([x for x in links if x["page"] == d + "/"])
    check(got["already"] == 2 and got["waiting"] == 2 and ledger.used() == 2 and ledger.remaining() == 0,
          "the site's own 'limit reached' page is not taken for a file, and nothing more is asked", (got, ledger.used(), ledger.remaining(), live.store.losses()))
    live.close()


def harder(pw, ground):
    print("Harder videos: the person presses play (Show me), and the ledger is asked by the gate")
    folder, ledger = work / "streams", Ledger(work / "streams.ledger", 0, "run")
    b = launch_browser(pw)
    page = b.new_page()
    page.goto(H + "/")
    for i in range(3):
        SECRET_PARTS[i] = base64.b64decode(page.evaluate("""async ([k, d, n]) => { const b = s => Uint8Array.from(atob(s), c => c.charCodeAt(0)), iv = new Uint8Array(16); iv[15] = n;
          const key = await crypto.subtle.importKey('raw', b(k), 'AES-CBC', false, ['encrypt']); const o = new Uint8Array(await crypto.subtle.encrypt({name: 'AES-CBC', iv}, key, b(d)));
          let s = ''; for (const c of o) s += String.fromCharCode(c); return btoa(s); }""", [base64.b64encode(KEY).decode(), base64.b64encode(PART[f"high_{i}.m4s"]).decode(), i]))
    b.close()
    S.reset()
    live = Live(pw, folder, ledger, mode="show", join="always")
    ready = lambda page: page.wait_for_function("document.body.innerText.includes('Ready: 6 seconds')", timeout=30000) and True  # noqa: E731
    for round_ in (1, 2):
        for name in ("secret", "onefile", "dash", "live"):
            try:
                live.visit(f"{H}/{name}", ready)
            except Exception as e:
                check(False, f"{name} plays while it is recorded ({round_})", str(e).splitlines()[0])
    got = live.visit(H + "/click", play=True)
    check(got["started"] == 1 and got["pressed"] == ["Play video"], "a player that waits for a real press is started", got)
    live.visit(H + "/film", play=True)
    live.visit(H + "/film", play=True)
    for name in ("locked", "apple", "broken"):
        live.visit(f"{H}/{name}")
    live.rec.media.finish()
    cdn_ = {k.replace("GET cdn.streams.localhost/", ""): v for k, v in S.counts.items() if k.startswith("GET cdn.")}
    lists_ = {"secret/main.m3u8", "secret/hd.m3u8", "secret/sound.m3u8"}       # small, and named by a code each time
    twice = {k: v for k, v in cdn_.items() if v > 1 and k not in lists_ and not k.startswith("broken")}
    check(not twice, "no video or piece is fetched twice, also with a new code in its address", twice)
    check(not [k for k in cdn_ if "huge" in k or "low" in k and not k.startswith("secret")], "only the chosen quality is fetched", cdn_)
    check(not [k for k in cdn_ if k.startswith(("locked/", "apple/")) and not k.endswith(("mpd", "m3u8"))], "nothing of a protected video is fetched", cdn_)
    states = {f["address"].split("/")[3]: f for f in files(live.store)}
    check({k: v["state"] for k, v in states.items()} == {"secret": "complete", "onefile": "complete", "dash": "complete", "live": "live", "click": "complete",
                                                         "film": "complete", "locked": "protected", "apple": "protected", "broken": "partial"},
          "each video is what it should be", {k: v["state"] for k, v in states.items()})
    lost = {x["address"].split("/")[3]: x["reason"] for x in live.store.losses()}
    check(lost.get("locked") == lost.get("apple") == media.PROTECTED and "pieces of this video" in lost.get("broken", "") and "live broadcast" in lost.get("live", ""),
          "what is not whole is on the list, in words", lost)
    paid = sorted(e["address"].split("/")[3] for e in ledger.entries("committed"))
    back = {e["address"].split("/")[3]: e["why"] for e in ledger.entries("refunded")}
    check(paid == ["dash", "film", "onefile", "secret"] and not ledger.entries("reserved") and set(back) == {"live", "click", "locked", "apple", "broken"} and
          back["live"] == back["click"] == "the same file was saved before",       # they are made of the pieces of "dash"
          "one ticket for each video, and none for what did not come or was there before", [(e["address"], e["state"], e["why"]) for e in ledger.entries()])
    live.visit(H + "/big", lambda page: (page.click("#b", no_wait_after=True), page.wait_for_timeout(500), live.rec.wait_quiet(page)))
    live.close()
    still = gone(ground, "streams")
    copy = Copy(pw, folder)
    for name in ("secret", "onefile", "dash", "live"):
        check((r := copy.shows(f"{H}/{name}", "Ready: 6 seconds", JUMP)) is True, f"the copy plays '{name}' and jumps to its end", r)
    page = copy.context.new_page()
    page.goto(H + "/click")
    page.click("#go")
    try:
        page.wait_for_function("document.querySelector('video').currentTime > 0.5", timeout=20000)
        check(True, "the copy plays 'click' after its button is pressed")
    except Exception as e:
        check(False, "the copy plays 'click' after its button is pressed", e)
    page.goto(H + "/film")
    page.wait_for_selector("#v")
    check(page.evaluate(JUMP.replace("4.5", "7")), "the signed film can be moved to near its end")
    check(copy.shows(H + "/locked", "Protected film") is True and not copy.replay.misses, "a protected video is held back in the copy too, not a gap", copy.replay.misses)
    page.goto(H + "/big")
    page.click("#b")
    page.wait_for_function("document.body.innerText.includes('This file is in the copy')", timeout=20000)
    place = next(f["place"] for f in files(copy.store) if f["name"] == "everything.zip")
    check(place in page.inner_text("body") and (folder / place).stat().st_size == len(BIG), "a very big download: the copy says where the file is", place)
    check(still() == 0, "nobody asked the site")
    film = next(f for f in files(copy.store) if "/film/" in f["address"])
    check(film["place"] == "Files/Videos/film/A signed film.mp4", "a file with a meaningless name is called after its page", film)
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        import subprocess
        f = folder / next(f["place"] for f in files(copy.store) if "/secret/" in f["address"])
        out = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:format=duration", "-of", "json", str(f)],
                                        capture_output=True, text=True).stdout or "{}") if f.is_file() else {}
        check(sorted(s["codec_type"] for s in out.get("streams", [])) == ["audio", "video"] and abs(float(out["format"]["duration"]) - 6) < 0.5,
              "picture and sound that came apart, and scrambled, are one video file (join='always')", (str(f), out))
    copy.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--only", default="", help="video, downloads or streams")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    os.environ.pop("CEREBRO_HOST_RULES", None)
    names()
    lists()
    bodies()
    if not a.quick:
        from playwright.sync_api import sync_playwright
        from sites.server import Ground
        with Ground(a.port) as ground:
            ground.sites["streams"] = S
            ground.by_host.update({h: S for h in S.hosts})
            os.environ["CEREBRO_HOST_RULES"] = ground.rules
            with sync_playwright() as pw:
                for name, run in (("video", video_site), ("downloads", downloads_site), ("streams", harder)):
                    if a.only in ("", name):
                        try:
                            run(pw, ground)
                        except Exception as e:
                            import traceback
                            check(False, f"the {name} part ran to its end", "".join(traceback.format_exception(e))[-1500:])
    if a.keep:
        print("Kept in", work)
    else:
        shutil.rmtree(work, ignore_errors=True)
    print("\n" + (f"{len(fails)} FAILED:\n  " + "\n  ".join(fails) if fails else "All good."))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
