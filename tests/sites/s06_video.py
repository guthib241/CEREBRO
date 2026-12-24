"""video.test: a video in one file that can only play if parts of the file can be asked for (its
index is at the very end), and a video sent in pieces (HLS) to a small player of the site's own."""
import hashlib
import hmac
import struct

from sites.base import MEDIA, Reply, Site, noise, now, page, saved_file, sheet

SITE = Site("video", "http://video.test/", ["video.test", "cdn.video.test"],
            "one video file that needs byte ranges, one HLS stream with links that expire")
V, C = "http://video.test", "http://cdn.video.test"
LINK_LASTS = 60


def with_filler(mp4, size):
    """The same video with `size` bytes of filler between the pictures and the index, so that the
    browser has to jump to the end of the file before it can start."""
    at = 0
    while mp4[at + 4:at + 8] != b"moov":
        at += struct.unpack(">I", mp4[at:at + 4])[0]
    return mp4[:at] + struct.pack(">I", size + 8) + b"free" + noise("video filler", size) + mp4[at:]


CLIP = with_filler((MEDIA / "clip.mp4").read_bytes(), 3_000_000)
WORDS = "WEBVTT\n\n00:00.000 --> 00:04.000\nThe caption for the first half.\n\n00:04.000 --> 00:08.000\nAnd for the second half.\n"
CORS = {"Access-Control-Allow-Origin": V}


@SITE.get("cdn.video.test/clip.mp4")
def clip(ask):
    if not ask.headers.get("Range", "bytes=0-").startswith("bytes=0-"):
        ask.count("clip: jumped to a later part")
    return Reply(CLIP, "video/mp4", ranges=True, headers=CORS)


SITE.asset("video.test/captions.vtt", WORDS, "text/vtt")


@SITE.get("video.test/")
def home(ask):
    return page("Video", '<h1>Video</h1><p><a href="/file">In one file</a> <a href="/pieces">In pieces</a></p>')


@SITE.get("video.test/file")
def one_file(ask):
    return page("In one file", f"""<h1>In one file</h1><video id="v" controls muted preload="metadata" width="320" src="{C}/clip.mp4">
<track kind="captions" src="/captions.vtt" srclang="en" label="English" default></video><p id="t"></p><script>
const v = document.getElementById('v');
v.ondurationchange = () => document.getElementById('t').textContent = 'Lasts ' + Math.round(v.duration) + ' seconds';
</script>""")


def signature(path, until):
    return hmac.new(b"video key", f"{path}{until}".encode(), hashlib.sha256).hexdigest()[:24]


def signed(path):
    until = int(now()) + LINK_LASTS
    return f"{path}?until={until}&sig={signature(path, until)}"


@SITE.get("video.test/api/stream")
def stream(ask):
    return {"master": C + signed("/hls/master.m3u8")}


def allowed(ask):
    until = ask.query.get("until", "0")
    ok = until.isdigit() and int(until) > now() and ask.query.get("sig") == signature(ask.path, int(until))
    if not ok:
        ask.count("expired or unsigned link")
    return ok


@SITE.get("cdn.video.test/hls/{name}")
def hls(ask, name):
    if not allowed(ask):
        return Reply("This link has expired.", "text/plain", 403, CORS)
    if name == "master.m3u8":
        text = ("#EXTM3U\n#EXT-X-VERSION:7\n"
                f'#EXT-X-STREAM-INF:BANDWIDTH=45000,RESOLUTION=96x54,CODECS="avc1.42c00a,mp4a.40.2"\n{signed("/hls/low.m3u8")}\n'
                f'#EXT-X-STREAM-INF:BANDWIDTH=90000,RESOLUTION=160x90,CODECS="avc1.42c00b,mp4a.40.2"\n{signed("/hls/high.m3u8")}\n')
        return Reply(text, "application/vnd.apple.mpegurl", headers=CORS)
    f = MEDIA / name
    if name not in PIECES:
        return Reply("no such piece", "text/plain", 404, CORS)
    if name.endswith(".m3u8"):
        out = [signed("/hls/" + x) if x and not x.startswith("#") else
               x.replace(name[:-5] + "_init.mp4", signed(f"/hls/{name[:-5]}_init.mp4")) for x in f.read_text().split("\n")]
        return Reply("\n".join(out), "application/vnd.apple.mpegurl", headers=CORS)
    return Reply(f.read_bytes(), "video/mp4", headers=CORS)


PIECES = [f.name for f in sorted(MEDIA.iterdir()) if f.name.startswith(("low", "high"))]


@SITE.get("video.test/pieces")
def pieces(ask):
    return page("In pieces", """<h1>In pieces</h1><video id="v" controls muted width="320"></video><p id="t">Getting ready</p>
<script src="/mini-hls.js"></script>""")


SITE.asset("video.test/mini-hls.js", """
// A very small HLS player: picks a quality, feeds the pieces to the browser in order.
(async () => {
  const v = document.getElementById('v'), say = t => document.getElementById('t').textContent = t;
  const text = u => fetch(u).then(r => { if (!r.ok) throw Error(r.status); return r.text(); });
  const bytes = u => fetch(u).then(r => { if (!r.ok) throw Error(r.status); return r.arrayBuffer(); });
  try {
    const master = (await (await fetch('/api/stream')).json()).master;
    const list = (await text(master)).split('\\n'), kinds = [];
    list.forEach((l, i) => { if (l.startsWith('#EXT-X-STREAM-INF')) kinds.push({
      need: +l.match(/BANDWIDTH=(\\d+)/)[1], codecs: l.match(/CODECS="([^"]+)"/)[1], url: new URL(list[i + 1], master).href }); });
    // Fast connections get the sharp picture, as in every real player.
    const t0 = performance.now(), probe = await text(kinds[0].url), speed = probe.length * 8000 / (performance.now() - t0);
    const pick = speed > kinds[1].need / 100 ? kinds[1] : kinds[0];
    const media = (await text(pick.url)).split('\\n');
    const init = new URL(media.find(l => l.startsWith('#EXT-X-MAP')).match(/URI="([^"]+)"/)[1], pick.url).href;
    const parts = media.filter(l => l && !l.startsWith('#')).map(l => new URL(l, pick.url).href);
    const source = new MediaSource(); v.src = URL.createObjectURL(source);
    await new Promise(r => source.addEventListener('sourceopen', r, { once: true }));
    const buffer = source.addSourceBuffer('video/mp4; codecs="' + pick.codecs + '"');
    const add = b => new Promise((ok, no) => { buffer.addEventListener('updateend', ok, { once: true });
      buffer.addEventListener('error', no, { once: true }); buffer.appendBuffer(b); });
    await add(await bytes(init));
    for (const p of parts) await add(await bytes(p));
    source.endOfStream();
    say('Ready: ' + Math.round(v.duration) + ' seconds in ' + parts.length + ' pieces');
  } catch (e) { say('The video could not be loaded: ' + e.message); }
})();
""", "text/javascript")

sheet(SITE,
      pages=[{"address": V + "/", "must_show": ["In one file", "In pieces"]},
             {"address": V + "/file", "must_show": ["Lasts 8 seconds"]},
             {"address": V + "/pieces", "must_show": ["Ready: 6 seconds in 3 pieces"], "must_not_show": ["could not be loaded"]}],
      states=[{"id": "the file plays", "page": V + "/file", "how": [{"play": "#v", "to": 1}], "must_show": ["In one file"]},
              {"id": "jump to the end of the file", "page": V + "/file", "how": [{"seek": "#v", "to": 7}],
               "must_show": ["In one file"]},
              {"id": "the captions are there", "page": V + "/file", "how": [], "must_show": ["In one file"],
               "must_run": "document.getElementById('v').textTracks[0]?.cues?.length === 2"},
              {"id": "the pieces play to the end", "page": V + "/pieces", "must_show": ["Ready:"],
               "how": [{"wait_for": "Ready:"}, {"seek": "#v", "to": 4.5}, {"play": "#v", "to": 5.5}]}],
      files=[saved_file(C + "/clip.mp4", CLIP), saved_file(V + "/captions.vtt", WORDS.encode())],
      limits=[{"counter": "expired or unsigned link", "most": 0, "means": "a link used after it ran out"}])
