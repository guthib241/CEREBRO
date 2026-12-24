"""Video, sound, big files and downloads, while recording and in the copy.

The recorder makes one of these for itself: rec.media (Recorder(..., media=False) leaves it out). While
pages are browsed it does this without being asked:
  - A video sent in pieces (HLS or DASH): one quality is chosen, the list of pieces is rewritten to that
    quality before the page sees it, and every piece, start piece and key is fetched at once, in the
    background, because such addresses often stop working after a minute.
  - A file is fetched once. The same file asked for again, also under an address that was signed
    anew, is answered from the copy, and the download ledger is not asked twice.
  - A copy-protected (DRM) video is put on the list of what was not saved. Nothing of it is fetched.
  - At every checkpoint the documents, videos and sound files get names in <save folder>/Files/. They are
    moved there, not copied: the copy reads them from there, also after somebody renamed them.

What others call:
    rec.media.save_held(items=None, progress=print) -> {"saved": n, "already": n, "failed": n, "waiting": n,
                                      "protected": n}
        The Download step. Fetches what the gate held back as counted files (items: entries of
        gate.counted; None: all of them, also those of an earlier run). Every file is paid for in the
        ledger first. "waiting": the allowance is used up. Call it once, after the pages were explored
        and before rec.close(), with nothing being pressed.
    rec.media.save(address, kind="", page="", label="") -> one of those five words      one file
    rec.media.start_playback(page, seconds=2, press=True) -> {"players", "started", "pressed", "unknown"}
        Starts every player on the page without sound, so that it asks for its video, and stops it
        again. press=True also presses the play button of players that wait for a real press (after
        asking the gate). page: a Playwright page that has settled.
    rec.media.finish(timeout=None) -> True when nothing is left        waits for the pieces under way
        (rec.close() calls it)
    rec.media.under_way() -> number of videos still being fetched
    files(store) -> [{"name", "place", "address", "page", "kind", "size", "state", "note"}]
        Everything a person would call a file, saved or not. place: "Files/PDF/Guide.pdf", or "" when it
        only plays inside the copy. state: complete, partial, live or protected.
    rec.media.quality = 720                 the highest picture to choose: the best one at or below it is
                                            taken, or the smallest there is
    rec.media.join = "free"                 which videos in pieces also become one ordinary file (see Media)

Made to be tried on their own:
    read_hls(text, address, height) and read_dash(text, address, height) -> Plan
    file_name(address) -> the name a file is remembered by (its address without signatures)

In the copy nothing here is needed: the pieces are ordinary recorded answers, and parts of a file are
read from it as they are asked for (recorder.part_answer).
"""
import concurrent.futures
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit, urlunsplit

from . import canon
from .wire import header, quiet

QUALITY = 720
THREADS = 4                                        # pieces fetched at the same time
KEEP_FREE = 500 << 20                              # never fill the disk further than this

TABLE = """
CREATE TABLE IF NOT EXISTS media_files(
  id INTEGER PRIMARY KEY, name TEXT UNIQUE, address TEXT, kind TEXT, exchange INTEGER, size INTEGER, page TEXT,
  state TEXT, stream INTEGER, note TEXT, shown TEXT, whole TEXT, time REAL);
CREATE INDEX IF NOT EXISTS me_stream ON media_files(stream);
"""
# kind: documents, videos, audio, images; stream (a video in pieces: its list), list, piece, and locked (a
# folder with pieces of a protected video). state: complete, coming, partial, live, protected.
FILES = ("documents", "videos", "audio", "images", "stream")

_LIST_NAME = re.compile(r"\.(m3u8?|mpd)$", re.I)
_VIDEO_NAME = re.compile(r"\.(mp4|m4v|mov|webm|mkv|avi|wmv|flv|mpe?g|ogv|3gp|f4v)$", re.I)
_AUDIO_NAME = re.compile(r"\.(mp3|m4a|wav|og[ga]|aac|flac|opus|wma|weba|m4b)$", re.I)
_PIECE_NAME = re.compile(r"\.(ts|m4s|cmfv|cmfa|cmft|m4f|frag|ism[va]?)$", re.I)
_DOCUMENT_NAME = re.compile(r"\.(pdf|docx?|docm|dotx?|rtf|od[tps]|pages|wpd|pp[ts]x?|pptm|ppsx|potx?|key|xls[xmb]?|numbers|csv|zip|rar|"
                            r"7z|tar|gz|tgz|epub|mobi|azw3?|djvu|psd|ai|indd|stl|ggb|h5p|imscc|mbz|notebook|flipchart|exe|dmg|"
                            r"pkg|msi|apk|iso)$", re.I)
_DOCUMENT_TYPE = re.compile(r"application/(pdf|zip|x-zip|x-rar|vnd\.rar|x-7z|epub|msword|rtf|x-tar|gzip|"
                            r"vnd\.(ms-(excel|powerpoint|word)|openxml|oasis))", re.I)
_NOT_A_FILE = re.compile(r"text/html|javascript|ecmascript|json|text/css|xhtml|text/event-stream|wasm", re.I)
_ENDINGS = {"application/pdf": ".pdf", "application/zip": ".zip", "text/csv": ".csv", "text/plain": ".txt", "video/mp4": ".mp4",
            "video/webm": ".webm", "video/quicktime": ".mov", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/ogg": ".ogg",
            "audio/wav": ".wav", "audio/x-wav": ".wav", "application/msword": ".doc", "application/rtf": ".rtf",
            "application/epub+zip": ".epub", "image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif",
            "image/webp": ".webp", "image/svg+xml": ".svg", "text/calendar": ".ics",
            "application/vnd.ms-excel": ".xls", "application/vnd.ms-powerpoint": ".ppt",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx"}
# A page sent in place of a file, because the site's limit is reached.
_LIMIT_PAGE = re.compile(r"(limit|allowance|quota)\s+(has been\s+|is\s+|was\s+)?(reached|exceeded|used)|(reached|exceeded|used)\b.{0,40}"
                         r"\b(limit|allowance|quota|today's downloads)|too many downloads", re.I | re.S)

PROTECTED = "This video is copy-protected (DRM). It can't be saved."


# ------------------------------------------------------------------------------------ the name of a file

_SIGNS = re.compile(r"^(x-(amz|goog|oss|ms|cos)-.*|.*signature|sig|hmac|hdnts|hdnea|policy|key-pair-id)$", re.I)
_SIGNED_PATH = re.compile(r"/(?:hdn\w+=)?(?:exp|st)=\d+~[^?]*?hmac=[0-9a-f]{16,}(?=/)|/[^/]*(?:hmac|sig|signature)=[0-9a-zA-Z_%-]{16,}[^/]*(?=/)")
_ANY_NAME = re.compile(r"^(file|download|document|doc|video|audio|media|index|master|playlist|manifest|stream|get|view|open|serve|"
                       r"fetch)?$", re.I)


def _moment(value):
    """The time in seconds that a parameter stands for, or None when it is not a time of these years."""
    if re.fullmatch(r"\d{10}|\d{13}", value or ""):
        t = int(value) / (1000 if len(value) == 13 else 1)
        return t if 1.4e9 < t < 4e9 else None
    if re.fullmatch(r"\d{8}T\d{6}Z", value or ""):
        return quiet(lambda: datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp())
    return None


def _pairs(address):
    try:
        return parse_qsl(urlsplit(address).query, True)
    except ValueError:
        return []


def is_signed(address):
    """Does the address carry a signature or a code? Then it may stop working after a while."""
    return any(_SIGNS.match(n) or canon.is_credential(n) for n, _ in _pairs(address)) or bool(_SIGNED_PATH.search(address))


def has_expired(address):
    """Does the address itself say that its time is over?"""
    pairs, now = {n.lower(): v for n, v in _pairs(address)}, time.time()
    if not is_signed(address):
        return False
    for start, lasts in (("x-amz-date", "x-amz-expires"), ("x-goog-date", "x-goog-expires")):
        if start in pairs:
            return (_moment(pairs[start]) or now) + float(re.sub(r"\D", "", pairs.get(lasts, "")) or 1e9) < now
    ends = [t for n, v in pairs.items() if (t := _moment(v)) and not re.search(r"start|begin|issued|from|^st$|^iat$|^nbf$|date", n)]
    ends += [int(t) for t in re.findall(r"[/~?&]exp(?:ires)?=(\d{10})(?!\d)", address)]
    return any(t < now for t in ends)


def file_name(address, volatile=()):
    """The name a file is remembered by: its address without what is different every time it is signed.
    Two files must never share a name, so a code that may itself say which file is meant stays in."""
    pairs = _pairs(address)
    signed = any(_SIGNS.match(n) for n, _ in pairs)
    path = quiet(lambda: urlsplit(address).path) or ""
    base, ending = os.path.splitext(path.rsplit("/", 1)[-1])
    says_which = bool(ending) and not _ANY_NAME.match(base) and bool(
        _VIDEO_NAME.search(path) or _AUDIO_NAME.search(path) or _PIECE_NAME.search(path) or _DOCUMENT_NAME.search(path))
    drop = {n for n, v in pairs if _SIGNS.match(n) or (signed and (_moment(v) or n.lower() in ("expires", "expiry", "exp", "e", "se", "st")))
            or (canon.is_credential(n) and (signed or says_which))}
    return _SIGNED_PATH.sub("/~", canon.normal_address(address, drop.__contains__, frozenset(volatile)))


def _folder(name):
    return name.partition("?")[0].rsplit("/", 1)[0]


# ------------------------------------------------------------------------------------ lists of pieces

class Part:
    """One thing to fetch for a video. what: "piece", "start" (what a player needs first) or "key"."""
    __slots__ = ("address", "what", "track")

    def __init__(self, address, what="piece", track=""):
        self.address, self.what, self.track = address, what, track

    def __repr__(self):
        return f"<{self.what} {self.address}>"


class Plan:
    """What a list says.
    text       the list as the copy keeps it (one quality, ended)
    parts      [Part] to fetch                    lists   [address] of more lists to read (HLS)
    live       a broadcast that is still going    protected  why it can't be saved, or ""
    height     of the chosen picture (0: not said)    seconds  how long it plays
    simple     the pieces one after the other are an ordinary video file
    tracks     {track: "video" | "audio" | "text"}    folders  where protected pieces are"""

    def __init__(self):
        self.text, self.parts, self.lists, self.live, self.protected = "", [], [], False, ""
        self.height, self.seconds, self.simple, self.tracks, self.folders = 0, 0.0, False, {}, set()

    def add(self, address, what="piece", track=""):
        self.parts.append(Part(address, what, track))


def list_kind(address, content_type, body):
    """'hls', 'dash' or '' - by what is in it, because sites call these lists all sorts of things."""
    start = bytes(body[:3000]).lstrip(b"\xef\xbb\xbf \t\r\n")
    if start.startswith(b"#EXTM3U"):
        return "hls" if b"#EXT-X-" in body or b"#EXTINF" in body else ""
    if (start.startswith(b"<?xml") or start.startswith(b"<MPD") or start.startswith(b"<!--")) and re.search(rb"<(\w+:)?MPD[\s>]", start):
        return "dash"
    return ""


def _playable(codecs):
    """Can every browser play it? (HEVC and Dolby Vision often can't be shown.)"""
    return not re.search(r"\b(hvc1|hev1|dvh1|dvhe|ec-3|ac-3|ac-4)", codecs or "", re.I)


def choose(options, height):
    """The best picture at or below a height. options: [(height or 0, bits per second, codecs, thing)]."""
    most_bits = {240: 5e5, 360: 9e5, 480: 1.6e6, 720: 4e6, 1080: 8e6}.get(height, height * 6000)
    good = [o for o in options if _playable(o[2])] or list(options)
    fits = [o for o in good if (o[0] and o[0] <= height + 8) or (not o[0] and o[1] <= most_bits)]
    if fits:
        return max(fits, key=lambda o: (o[0], o[1]))[3]
    return min(good, key=lambda o: (o[0], o[1]))[3]


def _attributes(line):
    return {k: v.strip('"') for k, v in re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)', line.partition(":")[2])}


_LIVE_ONLY = re.compile(r"#EXT-X-(PART|PART-INF|PRELOAD-HINT|SERVER-CONTROL|RENDITION-REPORT|SKIP)\b")


def _key_lock(a):
    """Why a key can't be had, or "" for the ordinary kind that the site hands to every viewer."""
    kind = a.get("KEYFORMAT", "identity").lower()
    return PROTECTED if a.get("METHOD", "NONE") != "NONE" and (kind != "identity" or a.get("URI", "").lower().startswith("skd:")) else ""


def read_hls(text, address, height=QUALITY):
    """Read an HLS list. The main list names qualities (Plan.lists: what to read next), the others pieces."""
    plan, lines = Plan(), text.replace("\r\n", "\n").split("\n")
    words = {}
    for line in lines:
        if line.startswith("#EXT-X-DEFINE"):
            a = _attributes(line)
            if "NAME" in a:
                words[a["NAME"]] = a.get("VALUE", "")
            elif "QUERYPARAM" in a:
                words[a["QUERYPARAM"]] = dict(_pairs(address)).get(a["QUERYPARAM"], "")

    def full(uri):
        return urljoin(address, re.sub(r"\{\$([\w-]+)\}", lambda m: words.get(m[1], m[0]), uri.strip()))

    if any(x.startswith("#EXT-X-STREAM-INF") for x in lines):
        return _read_main(plan, lines, height, full)
    out, keys, starts, length, gap, whole_files, broken, files = [], [], set(), 0.0, False, False, False, []
    ended = any(x.startswith("#EXT-X-ENDLIST") for x in lines)
    locks = {_key_lock(_attributes(x)) for x in lines if x.startswith("#EXT-X-KEY")} - {""}
    open_keys = any(x.startswith("#EXT-X-KEY") and not _key_lock(_attributes(x)) and "METHOD=NONE" not in x for x in lines)
    for line in lines:
        if line.startswith("#"):
            if _LIVE_ONLY.match(line):
                continue
            a = _attributes(line)
            if line.startswith("#EXTINF:"):
                length = float((re.match(r"[\d.]+", line[8:].strip()) or ["0"])[0])
            elif line.startswith("#EXT-X-BYTERANGE"):
                whole_files = True
            elif line.startswith("#EXT-X-GAP"):
                gap = True
            elif line.startswith("#EXT-X-DISCONTINUITY") and "SEQUENCE" not in line:
                broken = True
            elif line.startswith("#EXT-X-MAP") and a.get("URI"):
                u = full(a["URI"])
                whole_files = whole_files or "BYTERANGE" in a
                if u not in starts:
                    starts.add(u)
                    plan.add(u, "start")
            elif line.startswith("#EXT-X-KEY") and a.get("METHOD", "NONE") != "NONE" and not _key_lock(a) and a.get("URI"):
                u = full(a["URI"])
                if u not in keys and u.startswith("http"):
                    keys.append(u)
                    plan.add(u, "key")
        elif line.strip():
            u = full(line)
            if not gap and u not in files:         # pieces may be parts of one file: that is fetched once, whole
                files.append(u)
                plan.add(u)
            plan.seconds += length
            length, gap = 0.0, False
        out.append(line)
    plan.live = not ended
    if plan.live:                                  # a broadcast: the copy ends where the recording did
        while out and not out[-1].strip():
            out.pop()
        out += ["#EXT-X-ENDLIST", ""]
    plan.text = "\n".join(out)
    if locks and not open_keys:
        plan.protected, plan.folders = PROTECTED, {_folder(file_name(p.address)) for p in plan.parts}
    if any(re.search(r"\.(web)?vtt$", urlsplit(u).path, re.I) for u in files):
        plan.tracks[""] = "text"
    one_file = whole_files and len({*files, *starts}) == 1
    plan.simple = bool(files) and not open_keys and not broken and (one_file or not whole_files and len(starts) <= 1)
    return plan


def _read_main(plan, lines, height, full):
    options, i = [], 0
    while i < len(lines):
        if lines[i].startswith("#EXT-X-STREAM-INF"):
            a, j = _attributes(lines[i]), i + 1
            while j < len(lines) and (not lines[j].strip() or lines[j].startswith("#")):
                j += 1
            if j < len(lines):
                tall = re.match(r"\d+x(\d+)", a.get("RESOLUTION", ""))
                bits = int(re.sub(r"\D", "", a.get("BANDWIDTH", "")) or 0)
                options.append((int(tall[1]) if tall else 0, bits, a.get("CODECS", ""), (lines[i], lines[j], a, int(tall[1]) if tall else 0)))
        i += 1
    if not options:
        return plan
    with_picture = [o for o in options if o[0] or re.search(r"avc|hvc|hev|vp0?9|av01|dvh", o[2])] or options
    info, uri, a, plan.height = choose(with_picture, height)
    groups = {a[k] for k in ("AUDIO", "VIDEO", "SUBTITLES") if a.get(k)}
    out, skip = [], False
    for line in lines:
        b = _attributes(line) if line.startswith("#EXT-X-") else {}
        if line.startswith("#EXT-X-STREAM-INF"):
            # Every quality stays on the list and leads to the one that is saved: some players count them.
            out += [info, uri]
            skip = True
            continue
        if skip and line.strip() and not line.startswith("#"):
            skip = False
            continue
        if line.startswith(("#EXT-X-I-FRAME-STREAM-INF", "#EXT-X-CONTENT-STEERING")):
            continue
        if line.startswith("#EXT-X-MEDIA:") and b.get("TYPE") != "CLOSED-CAPTIONS":
            if b.get("GROUP-ID") not in groups:
                continue
            if b.get("URI"):
                plan.lists.append(full(b["URI"]))
                plan.tracks[full(b["URI"])] = {"AUDIO": "audio", "SUBTITLES": "text"}.get(b["TYPE"], "video")
        if line.startswith("#EXT-X-SESSION-KEY"):
            if _key_lock(b):
                plan.protected = PROTECTED
            elif b.get("URI"):
                plan.add(full(b["URI"]), "key")
        out.append(line)
    plan.lists.insert(0, full(uri))
    plan.tracks.setdefault(full(uri), "video")
    plan.text = "\n".join(out)
    return plan


def _seconds(text):
    """'PT1H2M3.5S' in seconds."""
    m = re.fullmatch(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?)?", text or "")
    if not m:
        return 0.0
    y, mo, d, h, mi, s = (float(x or 0) for x in m.groups())
    return ((y * 365 + mo * 30 + d) * 24 + h) * 3600 + mi * 60 + s


def read_dash(text, address, height=QUALITY):
    """Read a DASH list (MPD): one picture and one sound of each language stay in it."""
    plan = Plan()
    data = text.encode("utf-8") if isinstance(text, str) else text
    if re.search(rb"<!DOCTYPE|<!ENTITY", data[:100000], re.I):
        raise ValueError("the list has parts that no video list needs")
    root = ET.fromstring(data)
    ns = root.tag.partition("}")[0] + "}" if root.tag.startswith("{") else ""
    for prefix, uri in re.findall(rb'xmlns(?::([\w.-]+))?="([^"]+)"', data):
        quiet(ET.register_namespace, prefix.decode(), uri.decode())
    plan.live = root.get("type") == "dynamic"

    def kids(e, tag):
        return e.findall(ns + tag)

    def base(e, before):
        found = kids(e, "BaseURL")
        for extra in found[1:]:                    # other servers with the same files
            e.remove(extra)
        return urljoin(before, (found[0].text or "").strip()) if found else before

    top = base(root, address)
    periods = kids(root, "Period")
    whole = _seconds(root.get("mediaPresentationDuration"))
    plan.seconds = whole or sum(_seconds(p.get("duration")) for p in periods)
    clock = 0.0
    for n, period in enumerate(periods):
        here = base(period, top)
        start = _seconds(period.get("start")) if period.get("start") else clock
        length = _seconds(period.get("duration"))
        if not length:
            after = periods[n + 1].get("start") if n + 1 < len(periods) else None
            length = (_seconds(after) if after else whole) - start
        clock = start + length
        pictures, sets = [], kids(period, "AdaptationSet")
        for s in sets:
            for r in kids(s, "Representation"):
                kind = _dash_kind(s, r)
                if kind == "video" and not any("trickmode" in (x.get("schemeIdUri") or "") for x in
                                               kids(s, "EssentialProperty") + kids(s, "SupplementalProperty")):
                    pictures.append((int(r.get("height") or s.get("height") or 0), int(r.get("bandwidth") or 0),
                                     r.get("codecs") or s.get("codecs") or "", (s, r)))
        chosen = choose(pictures, height) if pictures else (None, None)
        plan.height = max(plan.height, int((chosen[1] is not None and (chosen[1].get("height") or chosen[0].get("height"))) or 0))
        for s in sets:
            reps = kids(s, "Representation")
            kind = _dash_kind(s, reps[0]) if reps else ""
            if kind == "video":
                keep = chosen[1] if s is chosen[0] else None
            elif kind == "audio":
                keep = choose([(0, int(r.get("bandwidth") or 0), r.get("codecs") or s.get("codecs") or "", r) for r in reps], 10 ** 6)
            else:
                keep = reps[0] if reps else None
            if keep is None:
                period.remove(s)
                continue
            for r in reps:
                if r is not keep and kind != "text":
                    s.remove(r)
            where = base(s, here)
            for r in kids(s, "Representation"):
                track = f"{n}/{r.get('id')}"
                plan.tracks[track] = kind or "other"
                place, before = base(r, where), len(plan.parts)
                if kids(s, "ContentProtection") or kids(r, "ContentProtection"):
                    plan.protected = PROTECTED
                _dash_parts(plan, [period, s, r], ns, r, place, length, track)
                if plan.protected:
                    plan.folders.update(_folder(file_name(p.address)) for p in plan.parts[before:])
    plan.simple = len(periods) == 1                # as long as picture and sound are not kept apart
    plan.text = ET.tostring(root, encoding="unicode", xml_declaration=False)
    plan.text = '<?xml version="1.0" encoding="UTF-8"?>\n' + plan.text
    return plan


def _dash_kind(s, r):
    kind = (s.get("contentType") or "").lower() or (s.get("mimeType") or r.get("mimeType") or "").lower()
    codecs = r.get("codecs") or s.get("codecs") or ""
    if kind.startswith(("text", "application/ttml")) or re.search(r"stpp|wvtt", codecs):
        return "text"
    kind = kind.partition("/")[0]
    return kind if kind in ("video", "audio", "image") else "video" if r.get("width") or s.get("width") else "other"


def _dash_parts(plan, levels, ns, rep, place, length, track):
    """The addresses of one track."""
    def nearest(tag):
        """The attributes and children of this element, with what the levels above it say filled in."""
        found, kids = {}, {}
        for e in levels:
            for t in e.findall(ns + tag):
                found.update(t.attrib)
                kids.update({c.tag.replace(ns, ""): c for c in t})
                if tag == "SegmentList" and t.findall(ns + "SegmentURL"):
                    kids["urls"] = t.findall(ns + "SegmentURL")
        return found, kids

    def fill(pattern, number=0, when=0):
        values = {"RepresentationID": rep.get("id") or "", "Bandwidth": rep.get("bandwidth") or "0", "Number": number, "Time": when}

        def put(m):
            if not m[1]:
                return "$"
            v = values.get(m[1], m[0])
            return m[2] % int(v) if m[2] else str(v)
        return urljoin(place, re.sub(r"\$(\w*)(%0?\d*[dxXo])?\$", put, pattern))

    a, kids = nearest("SegmentTemplate")
    if a.get("media"):
        if a.get("initialization"):
            plan.add(fill(a["initialization"]), "start", track)
        scale, number = float(a.get("timescale") or 1), int(a.get("startNumber") or 1)
        last = int(a["endNumber"]) if a.get("endNumber") else None
        line = kids.get("SegmentTimeline")
        if line is not None:
            when, marks = 0, line.findall(ns + "S")
            for i, m in enumerate(marks):
                when = int(m.get("t") or when)
                d, again = int(m.get("d") or 0), int(m.get("r") or 0)
                if again < 0:
                    end = int(marks[i + 1].get("t")) if i + 1 < len(marks) and marks[i + 1].get("t") else (
                        length * scale + int(a.get("presentationTimeOffset") or 0))
                    again = max(0, math.ceil((end - when) / d) - 1) if d else 0
                for _ in range(min(again + 1, 200000)):
                    plan.add(fill(a["media"], number, when), "piece", track)
                    when += d
                    number += 1
        elif a.get("duration") and not plan.live:
            d = float(a["duration"])
            count = last - number + 1 if last else math.ceil(round(length * scale / d, 3)) if d else 0
            for k in range(min(max(count, 0), 200000)):
                plan.add(fill(a["media"], number + k, int(k * d)), "piece", track)
        return
    a, kids = nearest("SegmentList")
    if kids:
        first, urls = kids.get("Initialization"), []
        if first is not None and first.get("sourceURL"):
            plan.add(urljoin(place, first.get("sourceURL")), "start", track)
        for u in kids.get("urls", []):
            to = urljoin(place, u.get("media")) if u.get("media") else place
            if to not in urls:
                urls.append(to)
                plan.add(to, "piece", track)
        return
    plan.add(place, "piece", track)                # one file, read in parts


# ------------------------------------------------------------------------------------ while recording

class Stream:
    """A video sent in pieces, while its pieces are being fetched."""

    def __init__(self, row, name, address, page, ticket):
        self.row, self.name, self.address, self.page, self.ticket = row, name, address, page, ticket
        self.plans, self.left, self.missing, self.shas, self.size = {}, 0, [], {}, 0
        self.live, self.seconds, self.lock, self.state, self.identity = False, 0.0, threading.Lock(), "coming", ""
        self.renewed, self.done = {}, threading.Event()


class Media:
    def __init__(self, recorder, quality=QUALITY, threads=THREADS, join="free"):
        """quality: the highest picture to save. join: which videos in pieces also become one ordinary video
        file under Files/: "free" (those that need no extra room on the disk), "always" (the others too,
        put together by ffmpeg when it is installed, which takes their size a second time) or "never"."""
        self.rec, self.store, self.context = recorder, recorder.store, recorder.context
        self.gate, self.quality, self.join = recorder.gate, quality, join
        self.ledger = getattr(self.gate, "ledger", None)
        self.store.ensure_table(TABLE)
        self.store.run("UPDATE media_files SET state='partial' WHERE state='coming'")     # the last run was stopped
        self.pool = concurrent.futures.ThreadPoolExecutor(threads, thread_name_prefix="piece")
        self.now = concurrent.futures.ThreadPoolExecutor(2, thread_name_prefix="piece-now")
        self.coming, self.streams, self.jobs = {}, {}, {}   # name -> future; row -> Stream; name -> how to fetch it
        self.asking = {}                           # name -> the request for it that is under way
        self.tries, self.aliases, self.wanted, self.lock = {}, set(), {}, threading.RLock()
        self.visiting, self.stopped = None, ""
        self.store.before_snapshot.append(self.name_files)

    # ---- the table
    def name_of(self, address):
        return self.store.redact(file_name(address))

    def _row(self, name):
        got = self.store.rows("SELECT * FROM media_files WHERE name=?", (name,))
        return dict(got[0]) if got else None

    def _put(self, name, **columns):
        """Add a file to the table, or change it. Returns its number."""
        for k in ("address", "note", "shown"):
            if columns.get(k):
                columns[k] = self.store.redact(columns[k])
        with self.store.lock:
            self.store.run("INSERT OR IGNORE INTO media_files(name,time,note,shown,page) VALUES(?,?,'','','')", (name, time.time()))
            if columns:
                self.store.run(f"UPDATE media_files SET {', '.join(k + '=?' for k in columns)} WHERE name=?",
                               (*columns.values(), name))
            return self.store.one("SELECT id FROM media_files WHERE name=?", (name,))

    # ---- what the recorder asks
    def known(self, asked, page=None):
        """Before the gate is asked: the answer to a request for something that is saved already (or on
        its way), (None,) to refuse it, or None: ask the site."""
        if asked.method not in ("GET", "HEAD") or asked.resource_type in ("image", "stylesheet", "script", "font", "eventsource"):
            return None
        name = self.name_of(asked.address)
        self._wait_for(name)
        row = self._row(name) or self._row_like(asked.address)
        if row and row["kind"] in ("stream", "list") and is_signed(asked.address) and not self._same_list(row, asked.address):
            row = None                             # another code in the same address may stand for another video
        if row and row["state"] in ("complete", "coming", "live", "protected") and row["exchange"]:
            x = self.store.exchange(row["exchange"])
            if x and x["body"] and self.store.has_body(x["body"]):
                self._alias(asked, page, x)
                if row["state"] == "protected":
                    return None if row["kind"] not in ("stream", "list") else (200, x["headers"], self.store.read_body(x["body"]))
                return self._give(asked, x)
        if self._locked(asked, name):
            self.store.refuse(asked.method, asked.address, PROTECTED, asked.page, "protected", asked.press)
            return (None,)
        if self.wanted or self.visiting:
            self._want(asked, name)
        if asked.method == "GET" and (_guess_kind(asked.address, asked.resource_type, "") or
                                      _DOCUMENT_NAME.search(urlsplit(asked.address).path)):
            self.asking[name] = asked
        return None

    def answered(self, asked):
        """The recorder has dealt with a request that known() did not answer."""
        for name in [n for n, a in self.asking.items() if a is asked]:
            del self.asking[name]

    def _row_like(self, address):
        """A saved file whose address differs only in parameters that were learned to say nothing."""
        family = canon.address_family("GET", address)
        volatile = self.store.volatile_for(family)
        if volatile:
            want = file_name(address, volatile)
            for r in self.store.rows("SELECT * FROM media_files WHERE substr(name,1,?)=? AND exchange IS NOT NULL",
                                     (len(family) - 4, self.store.redact(family[4:]))):
                if file_name(r["address"], volatile) == want:
                    return dict(r)
        return None

    def _same_list(self, row, address):
        """May the list saved for one signed address answer another one?"""
        a, b = ({n: v for n, v in _pairs(x) if canon.is_credential(n) and not _SIGNS.match(n)} for x in (row["address"], address))
        return a == b

    def _give(self, asked, x):
        from .recorder import part_answer
        if asked.method == "HEAD":
            return 200, x["headers"] + [("content-length", str(x["size"]))], b""
        return part_answer(self.store, x["headers"], x["body"], x["size"], asked.headers.get("range", ""), asked.resource_type == "media")

    def _alias(self, asked, page, x):
        """The same file under a newly signed address: the copy must know that address too."""
        self._remember(asked.address, x, asked.page, asked.resource_type, self.rec.visits.get(page, 0), asked.press)

    def _remember(self, address, x, page, resource_type, visit, press=None):
        key = canon.strict_key("GET", address)
        if key in self.aliases or key == x["strict"]:
            return
        self.aliases.add(key)
        if self.store.one("SELECT 1 FROM exchanges WHERE strict=? AND body=?", (key, x["body"])):
            return
        self.store.add_exchange("GET", address, 200, x["headers"], None, body_sha=x["body"], request_headers={}, page=page,
                                resource_type=resource_type, body_state=x["body_state"], visit=visit, press=press)
        fields = canon.differing_fields(canon.request_fields(x["address"]), canon.request_fields(address)) or []
        for f in fields:                           # the file is the same, so what differs says nothing about it
            if not canon.is_credential(f[2:]):
                self.store.learn_volatile(canon.address_family("GET", address), f, True)

    def _locked(self, asked, name):
        path = urlsplit(name).path
        if _LIST_NAME.search(path) or not (_PIECE_NAME.search(path) or _VIDEO_NAME.search(path) or _AUDIO_NAME.search(path)
                                           or asked.resource_type in ("media", "fetch", "xhr")):
            return False
        r = self._row("locked " + _folder(name))
        return bool(r) and not self._row(name)

    def _wait_for(self, name):
        """The page asks for something that is being fetched: put it first, and wait."""
        with self.lock:
            f = self.coming.get(name)
            if f is not None and f.cancel():
                f = self.coming[name] = self.now.submit(self._fetch_part, *self.jobs[name])
        if f is not None:
            quiet(self.rec._wait, f)
        while name in self.asking and not self.rec.closed:       # another player asked for the same file just now
            self.rec._pause(0.05)

    def whole_file(self, asked):
        """Should this be fetched whole, straight to disk? None: the recorder's own rules."""
        path = urlsplit(asked.address).path
        if _LIST_NAME.search(path) or "mpegurl" in asked.headers.get("accept", "").lower():
            return False
        if asked.resource_type == "media" and not os.path.splitext(path)[1]:
            row = self._row(self.name_of(asked.address))
            return not (row and row["kind"] in ("stream", "list"))
        return None

    def room(self):
        """Stops with a clear message before the disk is full."""
        for folder in (self.store.private, self.store.save if self.store.save.exists() else self.store.save.parent):
            free = quiet(lambda folder=folder: shutil.disk_usage(folder).free)
            if free is not None and free < KEEP_FREE:
                raise OSError(f"The disk is almost full ({free >> 20} MB left in {folder}).")

    def came(self, asked, page, status, headers, body):
        """An ordinary answer has arrived and is about to be kept and given to the page. When it is a list
        of video pieces, the rest of the video is fetched and the body is changed. Returns the body."""
        if status != 200 or not body or not asked.keep or len(body) > 20 << 20:
            return body
        kind = list_kind(asked.address, header(headers, "content-type"), body)
        if not kind:
            return body
        try:
            return self._list(asked, page, kind, headers, body)
        except Exception as e:
            self.store.lose(asked.address, "The list of pieces of this video could not be read, so only what was played is saved.",
                            asked.method, asked.page, asked.resource_type, f"{type(e).__name__}: {str(e)[:200]}")
            return body

    def kept(self, asked, page, number, status, headers, good):
        """An answer has been kept as exchange `number`."""
        stream = getattr(asked, "stream", None)
        if stream is not None:
            if stream is not True:
                self._put(stream.name, exchange=number)
            else:
                self._put(self.name_of(asked.address), exchange=number)
            self.aliases.add(canon.strict_key("GET", asked.address))
            return
        if not good or asked.method != "GET":
            return
        x = self.store.exchange(number)
        kind = self.kind_of_file(asked, headers, x)
        if kind:
            self._put(self.name_of(asked.address), address=asked.address, kind=kind, exchange=number, size=x["size"], page=x["page"],
                      state="complete", shown=_said_name(headers))
            self.aliases.add(x["strict"])

    def is_file(self, asked, headers):
        """False when a page came although a file was asked for (a sign-in page, 'limit reached')."""
        return not re.match(r"text/html|application/xhtml", header(headers, "content-type"), re.I) or \
            "attachment" in header(headers, "content-disposition").lower()

    def kind_of_file(self, asked, headers, x):
        """documents, videos, audio, images, or "" for what is only part of the page."""
        ct, path = header(headers, "content-type").lower(), urlsplit(asked.address).path
        said = header(headers, "content-disposition").lower()
        if not x["size"] or asked.resource_type in ("image", "stylesheet", "script", "font", "ping", "manifest", "texttrack"):
            return ""
        attached = "attachment" in said and (asked.navigation or asked.resource_type in ("document", "other", "media", "") or
                                             not _NOT_A_FILE.search(ct))
        if ct.startswith(("text/html", "application/xhtml")) and not attached:
            return ""
        name = _said_name(headers) or path
        if ct.startswith(("video/", "audio/")) or _VIDEO_NAME.search(name) or _AUDIO_NAME.search(name):
            if _PIECE_NAME.search(path) or self.store.read_body(x["body"], 4, 8) in (b"moof", b"styp", b"sidx"):
                return ""                          # a piece of a video, no use on its own
            return "audio" if ct.startswith("audio/") or _AUDIO_NAME.search(name) else "videos"
        if attached and ct.startswith("image/"):
            return "images"
        if attached or _DOCUMENT_TYPE.match(ct) or (_DOCUMENT_NAME.search(path) and not _NOT_A_FILE.search(ct)):
            return "documents"
        return ""

    # ---- a video in pieces
    def _list(self, asked, page, kind, headers, body):
        name, text = self.name_of(asked.address), body.decode("utf-8", "replace")
        ticket, asked.ticket = asked.ticket, None
        plan = read_hls(text, asked.address, self.quality) if kind == "hls" else read_dash(body, asked.address, self.quality)
        if kind == "hls" and not plan.lists and not plan.parts:
            asked.ticket = ticket
            return body
        old = self._row(name)
        if old and old["kind"] == "list" and old["stream"] and not is_signed(asked.address):
            name += " alone"                       # a list of one quality that a main list has led to before
        stream = Stream(0, name, asked.address, asked.page, ticket)
        stream.headers = self._headers_for(asked)
        stream.kind, stream.asked, stream.visit = kind, asked, self.rec.visits.get(page, 0)
        stream.plans[asked.address] = plan
        lists = {}
        if not plan.protected:
            for to in dict.fromkeys(plan.lists):
                got = self._read_list(stream, to)
                if got is None:
                    if plan.tracks.get(to) == "video":
                        self._settle(stream, why="the list of pieces could not be fetched")
                        return body
                    continue
                lists[to] = got
                stream.plans[to] = got[0]
                plan.protected = plan.protected or got[0].protected
                plan.folders |= got[0].folders
        stream.live = any(p.live for p in stream.plans.values())
        stream.seconds = max(p.seconds for p in stream.plans.values())
        stream.identity = self._identity(stream)
        if plan.protected:
            return self._protected(stream, plan, name, asked, body)
        twin = self.store.rows("SELECT * FROM media_files WHERE kind='stream' AND shown=? AND state IN ('complete','coming','live') AND name<>?",
                               (stream.identity, name))
        x = self.store.exchange(twin[0]["exchange"]) if twin else None
        if x and x["body"] and self.store.has_body(x["body"]):
            # the very same video under an address that could not be recognised
            self._give_back(ticket, "the same video was saved before")
            self._put(name, address=asked.address, kind="list", state="complete", stream=twin[0]["id"], page=asked.page)
            asked.stream = True
            self._hide_loss(asked.address)
            return self.store.read_body(x["body"])
        gate_holds = getattr(self.gate, "counted_files", "") == "hold"
        if ticket is None and gate_holds and self.ledger is not None and self.ledger.remaining() == 0:
            self.store.lose(asked.address, "This video waits: the download allowance is used up.", "GET", asked.page, asked.resource_type)
            return body
        if self.tries.get(name, 0) >= 3:
            self._give_back(ticket, "it failed several times before")
            return body
        self.tries[name] = self.tries.get(name, 0) + 1
        stream.row = self._put(name, address=asked.address, kind="stream", state="coming", page=asked.page, shown=stream.identity,
                               note=f"{plan.height} lines" if plan.height else "", size=0)
        asked.stream = stream
        self.streams[stream.row] = stream
        for to, (p, answer) in lists.items():
            number = self.store.add_exchange("GET", to, 200, answer, p.text.encode("utf-8"), request_headers=stream.headers, page=asked.page,
                                             resource_type=asked.resource_type, body_state="refetched", visit=stream.visit)
            self._put(self.name_of(to), address=to, kind="list", state="complete", stream=stream.row, exchange=number, page=asked.page)
        self._start(stream)
        return plan.text.encode("utf-8")

    def _protected(self, stream, plan, name, asked, body):
        self._give_back(stream.ticket, "the video is copy-protected")
        self.store.lose(asked.address, PROTECTED, "GET", asked.page, asked.resource_type)
        self._put(name, address=asked.address, kind="stream", state="protected", page=asked.page, note=PROTECTED, size=0)
        for folder in plan.folders | {_folder(self.name_of(u)) for u in plan.lists}:
            self._put("locked " + self.store.redact(folder), kind="locked", state="protected", page=asked.page)
        stream.state = "protected"
        asked.stream = stream
        return body

    def _headers_for(self, asked):
        h = {k: v for k, v in self.rec._headers_for_site(asked).items() if k not in ("cookie", "accept") and not k.startswith("sec-fetch")}
        env = self.store.environment()
        if env.get("user_agent"):
            h.setdefault("user-agent", env["user_agent"])
        if asked.page:
            h.setdefault("referer", _origin(asked.page) + "/")
        return {**h, "accept": "*/*"}

    def _headers_to(self, stream, address):
        """The headers for one piece: a sign-in header only goes to the server it was meant for."""
        h, same = dict(stream.headers), _origin(address) == _origin(stream.address)
        if not same:
            h = {k: v for k, v in h.items() if not re.search(r"auth|token|key|csrf|xsrf|cookie", k)}
        if stream.page and _origin(address) != _origin(stream.page):
            h.setdefault("origin", _origin(stream.page))
        if address.startswith("https:"):
            h.update({"sec-fetch-dest": "empty", "sec-fetch-mode": "cors",
                      "sec-fetch-site": "same-origin" if _origin(address) == _origin(stream.page) else "cross-site"})
        h["cookie"] = _cookie_line(stream.cookies, address)
        return h

    def _read_list(self, stream, address, again=False):
        """Fetch one more list of an HLS video: (Plan, headers), or None."""
        if not hasattr(stream, "cookies"):
            stream.cookies = quiet(self.context.cookies) or []
        f = self.pool.submit(self._bytes, stream, address)
        try:
            status, headers, body = f.result() if again else self.rec._wait(f)
        except Exception as e:
            status, headers, body = 0, [], str(e).encode()
        if status != 200 or list_kind(address, "", body) != "hls":
            if not again:
                self.store.lose(address, f"A list of video pieces could not be fetched (answer {status})." if status else
                                "A list of video pieces could not be fetched.", "GET", stream.page, "media", "" if status else body.decode("utf-8", "replace")[:200])
            return None
        return read_hls(body.decode("utf-8", "replace"), address, self.quality), headers

    def _bytes(self, stream, address):
        """In a thread: a small answer, following redirects."""
        status, headers, sha, _size, _whole = self._download(stream, address)
        return status, headers, self.store.read_body(sha) if sha else b""

    def _identity(self, stream):
        """The same video has the same identity, whatever its addresses are signed with today."""
        rows = [f"{p.what} {file_name(p.address)}" for plan in stream.plans.values() for p in plan.parts]
        return "id " + hashlib.sha256("\n".join(rows).encode()).hexdigest()

    def _start(self, stream):
        if not hasattr(stream, "cookies"):
            stream.cookies = quiet(self.context.cookies) or []
        todo, seen = [], set()
        for of, plan in stream.plans.items():
            for part in plan.parts:
                name = self.name_of(part.address)
                if name not in seen:
                    seen.add(name)
                    todo.append((name, part, of))
        stream.left = len(todo)
        if not todo:
            self._finish(stream)
            return stream.done.set()
        # what every player asks for first comes first
        todo.sort(key=lambda t: t[1].what == "piece")
        with self.lock:
            for name, part, of in todo:
                if name in self.coming:            # another video uses the same piece
                    self._after(stream, name, part, of)
                    continue
                self.jobs[name] = (stream, name, part, of)
                self.coming[name] = self.pool.submit(self._fetch_part, stream, name, part, of)

    def _after(self, *job):
        """Do this job once the same piece has been fetched for another video."""
        def go(future):
            with self.lock:
                other = self.coming.get(job[1])
            if future.cancelled() and other is not None and other is not future:
                return other.add_done_callback(go) # it was only put first
            quiet(self.now.submit, self._fetch_part, *job)
        self.coming[job[1]].add_done_callback(go)

    def _fetch_part(self, stream, name, part, of):
        """In a thread: one piece."""
        problem = ""
        try:
            row = self._row(name)
            x = self.store.exchange(row["exchange"]) if row and row["state"] == "complete" and row["exchange"] else None
            if x and x["body"] and self.store.has_body(x["body"]):
                self._remember(part.address, x, stream.page, stream.asked.resource_type, stream.visit)
                sha, size = x["body"], x["size"]
            else:
                status, headers, sha, size, whole = self._download(stream, part.address)
                if status in (401, 403, 404, 410):
                    fresh = self._renew(stream, part, of)
                    if fresh:
                        status, headers, sha, size, whole = self._download(stream, fresh)
                if status != 200 or not sha or not whole:
                    problem = f"answer {status}" if status != 200 else "it stopped in the middle"
                elif part.what == "start" and re.search(rb"enc[va]|pssh", self.store.read_body(sha, 0, 200000)) and stream.kind == "dash":
                    problem = PROTECTED
                else:
                    number = self.store.add_exchange(
                        "GET", part.address, 200, headers, None, body_sha=sha, request_headers=stream.headers, page=stream.page,
                        resource_type=stream.asked.resource_type, body_state="refetched", visit=stream.visit)
                    self._put(name, address=part.address, kind="piece", state="complete", stream=stream.row, exchange=number, size=size,
                              page=stream.page)
                    self.aliases.add(canon.strict_key("GET", part.address))
                    self._hide_loss(part.address)
            if not problem:
                with stream.lock:
                    stream.shas[name] = sha
                    stream.size += size
        except Exception as e:
            problem = str(e).split("\n")[0][:200] or type(e).__name__
            if isinstance(e, OSError) and "disk is almost full" in problem:
                self.stopped = problem
        finally:
            with self.lock:
                self.coming.pop(name, None)
            with stream.lock:
                if problem:
                    stream.missing.append((part, problem))
                stream.left -= 1
                last = stream.left == 0
            if last:
                try:
                    self._finish(stream)
                finally:
                    stream.done.set()

    def _renew(self, stream, part, of):
        """The address of a piece has run out: read its list again and take the new one."""
        if of not in stream.plans or stream.kind != "hls" or not is_signed(part.address):
            return ""
        with stream.lock:
            new = stream.renewed.get(of)
            if new is None or time.time() - new[0] > 20:
                got = None if new is False else self._try_list(stream, of)
                new = stream.renewed[of] = (time.time(), got) if got else (time.time(), None)
        if not new[1]:
            return ""
        same = [p.address for p in new[1].parts if file_name(p.address) == file_name(part.address)]
        return same[0] if same and same[0] != part.address else ""

    def _try_list(self, stream, address):
        try:
            status, _h, body = self._bytes(stream, address)
            return read_hls(body.decode("utf-8", "replace"), address, self.quality) if status == 200 else None
        except Exception:
            return None

    def _download(self, stream, address):
        """In a thread: (status, headers, sha, size, arrived whole). Redirects on the way are kept too."""
        self.room()
        if self.stopped:
            raise OSError(self.stopped)
        waited = 0
        for _ in range(12):
            status, headers, path, digest, size, whole = self.rec._download(address, self._headers_to(stream, address))
            if 300 <= status < 400 and header(headers, "location"):
                to = urljoin(address, header(headers, "location"))
                self.store.add_exchange("GET", address, status, headers, None, request_headers=stream.headers, page=stream.page,
                                        resource_type=stream.asked.resource_type, body_state="none", visit=stream.visit)
                address = to
                continue
            if status != 200:
                if path is not None:
                    path.unlink(missing_ok=True)
                if (status == 429 or status >= 500) and waited < 3 and not self.rec.closed:
                    waited += 1
                    after = header(headers, "retry-after")
                    time.sleep(min(float(after) if after.isdigit() else 2 * waited, 60))
                    continue
                return status, headers, None, 0, True
            return status, headers, self.store.add_body_file(path, digest), size, whole
        return 508, [], None, 0, True

    def _finish(self, stream):
        """Every piece has been fetched or given up."""
        if stream.missing:
            names = {file_name(p.address) for p, _ in stream.missing}
            whys = list(dict.fromkeys(w for _, w in stream.missing))
            if PROTECTED in whys:
                stream.state = "protected"
                self.store.lose(stream.address, PROTECTED, "GET", stream.page, "media")
            else:
                stream.state = "partial"
                all_ = len(names) + len(stream.shas)
                self.store.lose(stream.address, f"{len(names)} of the {all_} pieces of this video could not be saved.", "GET", stream.page, "media",
                                "; ".join(whys)[:400])
            self._put(stream.name, state=stream.state, size=stream.size, note=f"{len(names)} pieces are missing" if stream.state == "partial" else PROTECTED)
            self._settle(stream, why=f"{len(names)} pieces are missing")
            return
        stream.state = "live" if stream.live else "complete"
        self.store.run("DELETE FROM losses WHERE key=? AND reason LIKE '%pieces of this video could not be saved.'",
                       (canon.canonical_key("GET", self.store.redact(stream.address)),))
        if stream.live:
            self.store.lose(stream.address, "This is a live broadcast. Only a part of it is in the copy.", "GET", stream.page, "media",
                            f"{stream.seconds:.0f} seconds" if stream.seconds else "")
        self._put(stream.name, state=stream.state, size=stream.size)
        digest = hashlib.sha256("".join(sorted(stream.shas.values())).encode()).hexdigest()
        self._settle(stream, digest, stream.size)
        try:
            whole = self._one_file(stream)
            if whole:
                self._put(stream.name, whole=whole)
        except Exception as e:
            self._put(stream.name, note=f"It plays in the copy. A single video file could not be made: {str(e)[:150]}")

    def _settle(self, stream, sha=None, size=0, why=""):
        ticket, stream.ticket = stream.ticket, None
        if ticket is not None and self.ledger is not None:
            quiet(self.ledger.commit, ticket, sha, size) if sha else quiet(self.ledger.refund, ticket, why)

    def _give_back(self, ticket, why):
        if ticket is not None and self.ledger is not None:
            quiet(self.ledger.refund, ticket, why)

    def _hide_loss(self, address):
        self.store.found_again(address)

    # ---- one ordinary video file made of the pieces
    def _one_file(self, stream):
        """The sha256 of a video file people can open, or ""."""
        if self.join == "never":
            return ""
        tracks = {}                                # (list, track) -> [sha] in playing order
        kinds = {}
        main = stream.plans[stream.address]
        for of, plan in stream.plans.items():
            for part in plan.parts:
                if part.what != "key":
                    tracks.setdefault((of, part.track), []).append(stream.shas[self.name_of(part.address)])
                    kinds[(of, part.track)] = plan.tracks.get(part.track) or main.tracks.get(of) or "video"
        moving = {k: v for k, v in tracks.items() if kinds[k] in ("video", "audio")}
        if len(moving) == 1:
            (of, _t), shas = next(iter(moving.items()))
            if stream.plans[of].simple:
                return shas[0] if len(set(shas)) == 1 else self.store.join_bodies(shas)
        if self.join != "always" or not shutil.which("ffmpeg"):
            self._put(stream.name, note="It plays in the copy. Its pieces don't fit together as one ordinary video file.")
            return ""
        return self._with_ffmpeg(stream, moving, kinds)

    def _with_ffmpeg(self, stream, moving, kinds):
        work = self.store.scratch("-join")
        work.mkdir()
        try:
            inputs, seen = [], set()
            for (of, track), shas in moving.items():
                if kinds[(of, track)] in seen:
                    continue                       # the first picture and the first sound
                seen.add(kinds[(of, track)])
                plan = stream.plans[of]
                if stream.kind == "hls":
                    f, text = work / f"{len(inputs)}.m3u8", plan.text
                    for i, part in enumerate(plan.parts):
                        local = work / f"{len(inputs)}-{i}{os.path.splitext(urlsplit(part.address).path)[1] or '.ts'}"
                        with open(local, "wb") as g:
                            for block in self.store.iter_body(stream.shas[self.name_of(part.address)]):
                                g.write(block)
                        text = "\n".join(_point_to(line, part.address, of, local.name) for line in text.split("\n"))
                    f.write_text(text, "utf-8")
                else:
                    f = work / f"{len(inputs)}.mp4"
                    with open(f, "wb") as g:
                        for sha in shas:
                            for block in self.store.iter_body(sha):
                                g.write(block)
                inputs.append(f)
            out = work / "video.mp4"
            words = ["ffmpeg", "-v", "error", "-nostdin", "-y"]
            for f in inputs:
                words += (["-allowed_extensions", "ALL", "-protocol_whitelist", "file,crypto,data"] if f.suffix == ".m3u8" else []) + ["-i", f.name]
            for i in range(len(inputs)):
                words += ["-map", str(i) if len(inputs) == 1 else f"{i}:{'v' if i == 0 else 'a'}?"]
            r = subprocess.run(words + ["-c", "copy", "-movflags", "+faststart", out.name], cwd=work, capture_output=True, text=True, timeout=3600)
            if r.returncode or not out.is_file() or not out.stat().st_size:
                raise RuntimeError(r.stderr.strip().split("\n")[-1][:150] or "ffmpeg failed")
            return self.store.add_body_file(out)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    # ---- waiting
    def under_way(self):
        return sum(not s.done.is_set() for s in self.streams.values())

    def finish(self, timeout=None, progress=None):
        """Wait until every video under way is complete. After `timeout` seconds the rest is given up."""
        end, told, before = time.monotonic() + timeout if timeout is not None else None, 0, self.stopped
        while self.under_way():
            if end is not None and time.monotonic() > end:
                end, self.stopped = None, "The recording was stopped before this was fetched."
            if progress and time.monotonic() - told > 10:
                told = time.monotonic()
                progress(f"Fetching video pieces: {sum(s.left for s in self.streams.values())} to go")
            self.rec._pause(0.05)
        in_time, self.stopped = self.stopped == before, before
        return in_time

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.now.shutdown(wait=False, cancel_futures=True)

    # ---- the Download step
    def held(self):
        """What the gate held back as counted files and is not saved yet: [{"address", "kind", "page", "label"}]."""
        out, seen = [], set()
        entries = [dict(e) for e in getattr(self.gate, "counted", None) or []]
        entries += [{"address": r["address"], "page": r["page"], "method": r["method"], "kind": ""}
                    for r in self.store.refused() if r["detail"] == "counted"]
        for e in entries:
            name = self.name_of(e["address"])
            row = self._row(name)
            if name in seen or e.get("method", "GET") != "GET" or (row and row["state"] in ("complete", "live", "protected")):
                continue
            seen.add(name)
            out.append({"address": e["address"], "kind": e.get("kind") or _guess_kind(e["address"]), "page": e.get("page") or "",
                        "label": e.get("label") or ""})
        return out

    def save_held(self, items=None, progress=None):
        """The Download step: see the top of this file."""
        say = progress or (lambda text: None)
        items = [dict(i) for i in (self.held() if items is None else items)]
        count = {"saved": 0, "already": 0, "failed": 0, "waiting": 0, "protected": 0}
        for i in items:
            i.setdefault("kind", _guess_kind(i["address"]))
            i["name"], i["result"] = self.name_of(i["address"]), ""
        # Videos in pieces, and links that run out, are asked for by their page once more, with fresh links.
        by_page = {}
        for i in items:
            if i.get("page", "").startswith("http") and (i["kind"] == "stream" or is_signed(i["address"])):
                by_page.setdefault(i["page"], []).append(i)
        for address, mine in by_page.items():
            say(f"Opening {address} again for {len(mine)} file{'s' * (len(mine) > 1)}")
            self._visit(address, mine)
        for n, i in enumerate(items):
            if not i["result"]:
                say(f"File {n + 1} of {len(items)}: {i.get('label') or i['address']}")
                i["result"] = self.save(i["address"], i["kind"], i.get("page", ""), i.get("label", ""))
        self.finish(progress=progress)
        for i in items:
            row = self._row(i["name"])
            if i["result"] == "saved":
                i["result"] = {"complete": "saved", "live": "saved", "protected": "protected"}.get(row and row["state"], "failed")
            if i["result"] in ("saved", "already"):
                self._let_go(i["address"])
            count[i["result"] or "failed"] += 1
        return count

    def _let_go(self, address):
        """It is saved: take it off the list of what was held back."""
        self.store.run("DELETE FROM refused WHERE key=? AND detail='counted'", (canon.canonical_key("GET", self.store.redact(address)),))
        self._hide_loss(address)

    def save(self, address, kind="", page="", label=""):
        """Save one file by its address: "saved", "already", "failed", "waiting" or "protected"."""
        from .recorder import Asked
        name, kind = self.name_of(address), kind or _guess_kind(address)
        row = self._row(name)
        if row and row["state"] in ("complete", "live") and row["exchange"]:
            x = self.store.exchange(row["exchange"])
            if x and x["body"] and self.store.has_body(x["body"]):
                self._remember(address, x, page, "document", 0)
                return "already"
        if row and row["state"] == "protected":
            return "protected"
        if has_expired(address):
            self.store.lose(address, "The link to this file ran out before it could be fetched.", "GET", page, "media")
            return "failed"
        ticket = None
        if self.ledger is not None:
            ticket = self.ledger.reserve(kind, name)
            if ticket is None:
                self.store.lose(address, "This file waits: the download allowance is used up.", "GET", page, "media")
                return "waiting"
        if self.gate is not None and hasattr(self.gate, "expect_file"):
            self.gate.expect_file(address, ticket)
        env = self.store.environment()
        headers = {"user-agent": env["user_agent"]} if env.get("user_agent") else {}
        headers["accept"] = "*/*"
        if page:
            headers["referer"] = page
        try:
            if kind == "stream" or _LIST_NAME.search(urlsplit(address).path):
                asked = Asked("GET", address, headers, None, "fetch", page, self.rec.press)
                got, hops = self.rec._answer(asked, None), 0
                if got not in (None, "browser") and 300 <= got[0] < 400 and header(got[1], "location"):
                    got = self.rec._follow(asked, None, urljoin(address, header(got[1], "location")), got[0])
                ok = bool(got) and got != "browser" and got[0] == 200
                row = self._row(name)
                result = "protected" if row and row["state"] == "protected" else "saved" if ok else "failed"
            else:
                # judged, paid for and kept like everything else; the limit page of a site is told from a file
                sha = self.rec.fetch_whole(address, headers, page, "media" if kind in ("videos", "audio") else "document")
                result = "saved" if sha else "failed"
                if sha and not self._row(name):
                    result = self._not_the_file(address, sha, page)
            if result == "saved":
                self.store.run("DELETE FROM losses WHERE key=?", (canon.canonical_key("GET", self.store.redact(address)),))
        finally:
            if ticket is not None:                 # does nothing when the file has been paid for
                if not any(s.ticket is ticket for s in self.streams.values()):
                    self.ledger.refund(ticket, "the file did not come")
            if self.gate is not None and hasattr(self.gate, "expect_file"):
                self.gate.expect_file(address, False)
        return result

    def _not_the_file(self, address, sha, page):
        """The site sent something else than a file. Either that is what the link is for, or it is a
        message in place of the file."""
        rows = self.store.rows("SELECT id, headers FROM exchanges WHERE body=? ORDER BY id DESC LIMIT 1", (sha,))
        kind = header([tuple(h) for h in json.loads(rows[0]["headers"])], "content-type") if rows else ""
        if not re.match(r"text/html|application/xhtml", kind, re.I):
            return "saved"
        words = re.sub(r"<[^>]+>", " ", self.store.read_body(sha, 0, 200000).decode("utf-8", "replace"))
        self.store.update_exchange(rows[0]["id"], body_state="missing")
        if _LIMIT_PAGE.search(words):
            if self.ledger is not None:
                self.ledger.used_up("the site says so: " + " ".join(words.split())[:150])
            self.store.lose(address, "This file waits: the site says that the download limit is reached.", "GET", page, "document")
            return "waiting"
        self.store.lose(address, "The site sent a page in place of this file.", "GET", page, "document", " ".join(words.split())[:200])
        return "failed"

    def _visit(self, address, items):
        """Open a page again, this time letting it have the files that were held back."""
        self.wanted = {i["name"]: i for i in items}
        self.visiting = [i for i in items]
        page = self.context.new_page()
        expected = self.expected = []
        try:
            quiet(page.goto, address, wait_until="load", timeout=60000)
            self.rec.wait_quiet(page, quiet_ms=800, timeout_ms=30000)
            if any(i["kind"] in ("stream", "videos", "audio") and not i["result"] for i in items):
                quiet(self.start_playback, page)
                self.rec.wait_quiet(page, quiet_ms=800, timeout_ms=15000)
            left = {n: i for n, i in self.wanted.items() if not i["result"]}
            if left:                               # a link on the page: it carries a fresh signature now
                for f in page.frames:
                    for a in quiet(f.evaluate, "() => [...document.querySelectorAll('a[href],[data-href],[data-url]')].map("
                                   "a => a.href || new URL(a.dataset.href || a.dataset.url, location.href).href)") or []:
                        i = left.pop(self.name_of(a), None) if a.startswith("http") else None
                        if i:
                            i["result"] = self.save(a, i["kind"], address, i.get("label", ""))
        finally:
            self.wanted, self.visiting = {}, None
            if hasattr(self.gate, "leave"):
                quiet(self.gate.leave, page)
            quiet(page.close)
            for a, ticket in expected:
                quiet(self.gate.expect_file, a, False)
                if ticket is not None and not any(s.ticket is ticket for s in self.streams.values()):
                    quiet(self.ledger.refund, ticket, "the file did not come")

    def _want(self, asked, name):
        """During the Download step: is this one of the files we came for? Then it is paid for here, and
        the gate is told to let it through."""
        i = self.wanted.get(name)
        if i is None:
            kind = _guess_kind(asked.address, asked.resource_type, "")
            i = next((x for x in self.visiting or [] if not x["result"] and kind and x["kind"] == kind and
                      (kind == "stream" or is_signed(x["address"]))), None)
            if i is None or (kind == "stream" and not _LIST_NAME.search(urlsplit(asked.address).path)):
                return
        if i["result"]:
            return
        ticket = None
        if self.ledger is not None:
            ticket = self.ledger.reserve(i["kind"], name)
            if ticket is None:
                i["result"] = "waiting"
                self.store.lose(asked.address, "This file waits: the download allowance is used up.", "GET", asked.page, "media")
                return
        i["result"], i["name"] = "saved", name
        self.expected.append((asked.address, ticket))
        if self.gate is not None and hasattr(self.gate, "expect_file"):
            self.gate.expect_file(asked.address, ticket)

    # ---- players
    def start_playback(self, page, seconds=2, press=True):
        """See the top of this file."""
        out = {"players": 0, "started": 0, "pressed": [], "unknown": 0}
        found = self._play(page, seconds)
        if press and not any(m["moved"] for m in found):
            for frame in list(page.frames):
                label = self._press_play(page, frame)
                if label:
                    out["pressed"].append(label)
            if out["pressed"]:
                self.rec.wait_quiet(page, quiet_ms=500, timeout_ms=10000)
                found = self._play(page, seconds)
        out["players"], out["started"] = len(found), sum(m["moved"] for m in found)
        self.rec.wait_quiet(page, quiet_ms=300, timeout_ms=10000)
        from .store import page_name
        here = page_name(page.url)
        streams = any(isinstance(m["src"], str) and m["src"].startswith("blob:") for m in found if m["moved"])
        if streams and not self.store.one("SELECT 1 FROM media_files WHERE page=? AND kind IN ('stream','list','videos','audio')", (here,)):
            out["unknown"] = 1
            self.store.lose(page.url, "A video on this page is sent in a way CEREBRO does not know. Only the part that played "
                            "while recording is in the copy.", "GET", page.url, "media")
        return out

    def _play(self, page, seconds):
        found = []
        for frame in list(page.frames):
            got = quiet(frame.evaluate, _PLAY_JS, int(seconds * 1000))
            found += got or []
        return found

    def _press_play(self, page, frame):
        """Press the play button of a player that waits for a real press. Returns its label, or ""."""
        for find in [*map(frame.locator, _PLAY_BUTTONS), frame.get_by_role("button", name=_PLAY_WORDS)]:
            for b in (quiet(find.all) or [])[:3]:
                if not quiet(b.is_visible):
                    continue
                label = quiet(b.evaluate, "e => (e.getAttribute('aria-label') || e.title || e.innerText || 'Play').trim().slice(0, 60)") or "Play"
                if self.gate is not None and hasattr(self.gate, "describe"):
                    said = quiet(self.gate.describe, b)
                    ok = quiet(self.gate.may_press, said) if said else None
                    if not ok or not ok[0]:
                        continue
                before = page.url
                if hasattr(self.gate, "pressing"):
                    try:
                        with self.gate.pressing(page, label):
                            b.click(timeout=3000, no_wait_after=True)
                            page.wait_for_timeout(400)
                    except Exception:
                        continue
                else:
                    try:
                        b.click(timeout=3000, no_wait_after=True)
                    except Exception:
                        continue
                    page.wait_for_timeout(400)
                if page.url == before:
                    return label
                quiet(page.go_back)
        return ""

    # ---- names people can find
    def name_files(self):
        """Give every document, video and sound file a name under Files/. The store calls this before each
        snapshot."""
        titles = None
        for r in self.store.rows("SELECT * FROM media_files WHERE kind IN ('documents','videos','audio','images','stream') "
                                 "AND state IN ('complete','live') ORDER BY id"):
            x = self.store.exchange(r["exchange"]) if r["exchange"] else None
            sha = r["whole"] if r["kind"] == "stream" else x and x["body"]
            if not sha or self.store.body_place(sha):
                continue
            if titles is None:
                titles = {p["address"]: p["title"] for p in self.store.pages()}
            headers = x["headers"] if x else []
            name = _nice_name(r, headers, titles.get(r["page"], ""), self.store.read_body(sha, 0, 12) if r["kind"] == "stream" else b"")
            quiet(self.store.name_body, sha, "/".join(["Files", _type_folder(r["kind"], name), *_page_folders(r["page"]), name]))


# Plays every player without sound for a moment, also inside web components, then stops it again.
_PLAY_JS = """async ms => {
  const all = root => [...root.querySelectorAll('*')].flatMap(e => (e.matches('video,audio') ? [e] : []).concat(e.shadowRoot ? all(e.shadowRoot) : []));
  return Promise.all(all(document).slice(0, 30).map(async m => {
    const was = {muted: m.muted, paused: m.paused, at: m.currentTime};
    m.muted = true; let why = '';
    if (m.preload === 'none') m.preload = 'auto';
    try { await Promise.race([m.play(), new Promise(r => setTimeout(r, ms * 3))]); } catch (e) { why = e.name; }
    const end = Date.now() + ms * 3;
    while (Date.now() < end && !(m.currentTime > was.at + 0.2) && !m.ended && !m.error && why !== 'NotSupportedError') await new Promise(r => setTimeout(r, 50));
    const moved = m.currentTime > was.at + 0.05 || m.ended;
    if (moved) await new Promise(r => setTimeout(r, Math.min(ms, 1000)));
    if (was.paused) { m.pause(); try { m.currentTime = was.at; } catch (e) {} }
    m.muted = was.muted;
    return {src: m.currentSrc || m.src || '', moved, why: why || (m.error && m.error.message) || '', length: m.duration || 0};
  }));
}"""
_PLAY_BUTTONS = [".vjs-big-play-button", ".plyr__control--overlaid", ".jw-display-icon-display", ".jw-icon-display", ".mejs__overlay-button",
                 ".w-big-play-button", ".ytp-large-play-button", ".fp-play", ".shaka-play-button", "media-play-button",
                 "button[aria-label^='play' i]", "[role=button][aria-label^='play' i]", "button[title^='play' i]",
                 "button[class*='play' i]:not([class*='playlist' i]):not([class*='display' i])", "[role=button][class*='play' i]:not([class*='playlist' i])",
                 "[data-testid*='play' i]:not([data-testid*='playlist' i])", "[class~='play']", "[class*='play-button' i]", "[class*='playbutton' i]",
                 "[class*='play_button' i]", "[id*='play-button' i]"]
_PLAY_WORDS = re.compile(r"^\W*(play|watch|listen|start (the )?video)\b", re.I)


# ------------------------------------------------------------------------------------ small helpers

def _origin(address):
    p = urlsplit(address)
    return f"{p.scheme}://{p.netloc}"


def _cookie_line(cookies, address):
    """The cookies a browser would send to this address. (The browser itself can't be asked from a thread.)"""
    p = urlsplit(address)
    host, path, out = (p.hostname or "").lower(), p.path or "/", []
    for c in cookies:
        d, at = c["domain"].lower(), c.get("path") or "/"
        if not (host == d.lstrip(".") or (d.startswith(".") and host.endswith(d))):
            continue
        if not (path == at or path.startswith(at if at.endswith("/") else at + "/")) or (c.get("secure") and p.scheme != "https"):
            continue
        out.append(f"{c['name']}={c['value']}")
    return "; ".join(out)


def _point_to(line, address, of, local):
    """One line of an HLS list with an address in it, leading to a file beside the list."""
    if line.startswith("#"):
        return re.sub(r'URI="([^"]*)"', lambda m: f'URI="{local}"' if urljoin(of, m[1]) == address else m[0], line)
    return local if line.strip() and urljoin(of, line.strip()) == address else line


def _guess_kind(address, resource_type="", other="documents"):
    path = quiet(lambda: urlsplit(address).path) or ""
    if _LIST_NAME.search(path) or _PIECE_NAME.search(path):
        return "stream"
    if _AUDIO_NAME.search(path):
        return "audio"
    if _VIDEO_NAME.search(path) or resource_type == "media":
        return "videos"
    return other


def _said_name(headers):
    """The file name in a Content-Disposition header, or ""."""
    line = header(headers, "content-disposition")
    m = re.search(r"filename\*\s*=\s*([\w-]*)'[^']*'([^;]+)", line, re.I)
    if m:
        return unquote(m[2].strip().strip('"'), encoding=m[1] or "utf-8", errors="replace")
    m = re.search(r'filename\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([^;]+))', line, re.I)
    if not m:
        return ""
    name = re.sub(r"\\(.)", r"\1", m[1]) if m[1] is not None else m[2].strip()
    try:                                           # many sites send UTF-8 where only plain letters are allowed
        name = name.encode("latin-1").decode("utf-8")
    except UnicodeError:
        pass
    return unquote(name) if "%" in name else name


def _safe(text, limit=80):
    """Text that can be a file name on Windows, macOS and Linux."""
    t = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', " ", str(text or ""))
    t = " ".join(t.split()).strip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", t):
        t = "_" + t
    return t[:limit].strip(" .")


def _nice_name(row, headers, title, start):
    """The name of a file: what the site calls it, else its address when that says something, else the
    title of its page."""
    ct = header(headers, "content-type").split(";")[0].strip().lower()
    said = "" if row["kind"] == "stream" else row["shown"]
    path = urlsplit(row["address"]).path
    if row["kind"] == "stream":
        ending = ".ts" if start[:1] == b"G" else ".webm" if start[:4] == b"\x1aE\xdf\xa3" else ".mp4"
        base = re.sub(r"\.\w+$", "", path.rsplit("/", 1)[-1])
        if _ANY_NAME.match(base) or re.fullmatch(r"(master|playlist|index|manifest|chunklist|stream|media|prog_index|video)[\w-]*", base, re.I):
            base = ""
    else:
        base, ending = os.path.splitext(said or unquote(path.rsplit("/", 1)[-1]))
        if not re.fullmatch(r"\.\w{1,9}", ending) or (not said and re.fullmatch(r"\.(php\d?|aspx?|jsp|cgi|do|cfm|ashx)", ending, re.I)):
            base, ending = base + ending if said else base, ""
        ending = ending or _ENDINGS.get(ct, "")
    opaque = not said and (re.fullmatch(r"[0-9a-f-]{8,}|\d+|[A-Za-z0-9_-]{24,}", base or "") and not re.fullmatch(r"[a-z]+(-[a-z]+)+", base)
                           or _ANY_NAME.match(base or "") or re.search(r"download|getfile|attachment", base or "", re.I))
    if not base or opaque:
        base = title or base
    stem = _safe(unquote(base) if "%" in base else base) or _safe(title) or f"file {row['id']}"
    return stem + ending


def _type_folder(kind, name):
    """The same folders as the rest of CEREBRO uses."""
    e = os.path.splitext(name)[1].lower()
    if e in (".ppt", ".pptx", ".pptm", ".pps", ".ppsx", ".pot", ".potx", ".odp", ".key"):
        return "Slides"
    if e == ".pdf":
        return "PDF"
    if e in (".doc", ".docx", ".docm", ".dot", ".dotx", ".rtf", ".xls", ".xlsx", ".xlsm", ".xlsb", ".csv"):
        return "Microsoft documents"
    if e in (".zip", ".rar", ".7z", ".tar", ".gz", ".tgz"):
        return "ZIP files"
    return {"videos": "Videos", "stream": "Videos", "audio": "Audio", "images": "Images"}.get(kind, "Other")


def _page_folders(page):
    """Folders after the page the file was found on: lessons/week 1."""
    try:
        parts = [_safe(unquote(p), 40) for p in urlsplit(page or "").path.split("/")]
    except ValueError:
        return []
    return [re.sub(r"\.(html?|php|aspx?|jsp)$", "", p, flags=re.I) for p in parts if p][:3]


def files(store):
    """Everything in the copy that a person would call a file, and the videos that could not be saved."""
    store.ensure_table(TABLE)
    out = []
    for r in store.rows("SELECT * FROM media_files WHERE kind IN ('documents','videos','audio','images','stream') ORDER BY id"):
        x = store.exchange(r["exchange"]) if r["exchange"] else None
        sha = r["whole"] if r["kind"] == "stream" else x and x["body"]
        place = store.body_place(sha) if sha else ""
        title = store.one("SELECT title FROM pages WHERE address=?", (r["page"],)) or ""
        said = "" if r["kind"] == "stream" else r["shown"]
        out.append({"name": said or place.rsplit("/", 1)[-1] or title or urlsplit(r["address"]).path.rsplit("/", 1)[-1],
                    "place": place, "address": r["address"], "page": r["page"], "size": r["size"] or 0, "state": r["state"],
                    "kind": "videos" if r["kind"] == "stream" else r["kind"], "note": r["note"] or ""})
    return out


def _files_command(args):
    from .store import FOLDER, Store
    if not (Path(args.folder) / FOLDER).is_dir():
        print(f"There is no recorded site in {args.folder}.")
        return 1
    with Store(args.folder) as store:
        found = files(store)
    if not found:
        print("There are no documents, videos or sound files in this copy.")
    for f in found:
        size = f"{f['size'] / 1e6:.1f} MB"
        if f["state"] == "protected":
            print(f"  NOT SAVED  {f['name']}: {f['note']}")
        elif f["state"] in ("partial", "coming"):
            print(f"  NOT WHOLE  {f['name']}: {f['note'] or 'it was not finished'}")
        else:
            print(f"  {size:>10}  {f['place'] or f['name'] + ' (inside the copy)'}" + ("  (part of a live broadcast)" if f["state"] == "live" else ""))
    return 0


def register_cli(subparsers):
    p = subparsers.add_parser("files", help="the documents, videos and sound files in a copy, and where they are")
    p.add_argument("folder", metavar="DIR")
    p.set_defaults(run=_files_command)
