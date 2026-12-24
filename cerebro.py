#!/usr/bin/env python3
"""
CEREBRO - a complete offline copy of a website you can log into, in four steps:

  1. MAP       visit every page once - several agents (browsers) side by side, --agents. Read
               the page source, the page as shown and the data it loads (Inspect > Network);
               follow every link; press tabs, section buttons (Watch / Print / Extend ...),
               arrow buttons that hide videos, 'Read more', 'Load more', cards and menus to see
               where they lead; press download and print buttons to see what they give, but
               stop the request before it reaches the site, so mapping never uses your download
               allowance; play the site's own videos for a moment to see their files; note
               every presentation, every Vimeo/YouTube video and every outside website. With no
               download limit to keep to, a page's files start downloading as soon as it's done.
  2. LIST      one list of everything found, with counts (pages, documents by type, ZIP
               packs, presentations, images, videos, outside websites). With --review it
               stops here so you can check it - and remove rows you don't want - first.
  3. DOWNLOAD  everything on the list, several files at once at the connection's full speed
               (--downloads), packs first, within your download allowance. What's left waits
               for the next run. Expired links are refreshed; button files are pressed again.
               Presentations are stepped through slide by slide ('Get started' included),
               and every interactive element on every slide is opened and pictured.
  4. CHECK     every link in the offline website is pointed at the saved page or file - or at
               the live site if it wasn't saved, never at nothing - and a report compares what
               was saved with the list: COMPLETE, or exactly what is missing.

When the internet drops, every agent waits for it to come back and carries on (a download
carries on from where it stopped); pages and files that still fail get one more try at the
end. The login is kept in a private folder on this computer, never in the backup folder.

Every downloaded file goes into Files/<type>/ (PDF, Microsoft documents, Slides, Videos, ZIP
files, Images, Audio, Other), in the website's own order inside each. Progress bars in the
window, CHECKLIST.html (every page and file with a box that ticks itself), and at the end
TO DO BY HAND.html with the exact link of anything it couldn't do.

It remembers what it has done, so nothing is downloaded twice. After an error it carries on by
itself; stop at any time with Ctrl+C and run the same command again to continue where it stopped.
Run `python cerebro.py --help` for all options. See README.md.
"""

import argparse
import base64
import csv
import getpass
import hashlib
import traceback
import zipfile
import gzip
import html as htmllib
import io
import json
import mimetypes
import queue as queue_mod
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import uuid
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, quote, quote_plus, unquote, urldefrag, urlencode, urljoin, urlparse

import requests
from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

try:
    from markdownify import markdownify as html_to_md
except ImportError:  # still works, just plainer text
    html_to_md = None
try:
    from PIL import Image, ImageChops
except ImportError:  # slides are still saved as pictures, just without the PDF
    Image = ImageChops = None

# --------------------------------------------------------------------------- #
# What counts as what
# --------------------------------------------------------------------------- #

DOC_EXT = {".pdf", ".ppt", ".pptx", ".pps", ".ppsx", ".key", ".odp", ".doc", ".docx",
           ".dotx", ".odt", ".rtf", ".txt", ".xls", ".xlsx", ".csv", ".ods", ".epub",
           ".zip", ".rar", ".7z", ".tar", ".gz", ".json", ".xml", ".ipynb", ".md",
           ".srt", ".vtt", ".pub", ".notebook", ".flipchart", ".gslides"}
# Every other kind of file a site may offer is saved too: office files of every make,
# e-books, data, archives and installers, design and 3D files, code and classroom tools.
DOC_EXT |= {
    ".dot", ".docm", ".dotm", ".xlsm", ".xlsb", ".xlt", ".xltx", ".xltm", ".pot", ".potx", ".potm",
    ".pptm", ".ppsm", ".odg", ".odf", ".ott", ".ots", ".otp", ".fodt", ".fods", ".fodp", ".pages",
    ".numbers", ".wpd", ".wps", ".xps", ".oxps", ".one", ".onepkg", ".vsd", ".vsdx", ".mpp", ".djvu",
    ".chm", ".mobi", ".azw", ".azw3", ".fb2", ".tex", ".bib", ".tsv", ".yaml", ".yml", ".sql", ".db",
    ".sqlite", ".mdb", ".accdb", ".sav", ".dta", ".parquet", ".ics", ".vcf", ".kml", ".kmz", ".gpx",
    ".geojson", ".bz2", ".xz", ".zst", ".lz", ".lzma", ".cab", ".iso", ".dmg", ".pkg", ".msi", ".exe",
    ".apk", ".ipa", ".deb", ".rpm", ".jar", ".tgz", ".tbz2", ".psd", ".ai", ".eps", ".indd", ".idml",
    ".sketch", ".fig", ".xd", ".cdr", ".afdesign", ".afphoto", ".xcf", ".kra", ".stl", ".obj", ".fbx",
    ".glb", ".gltf", ".3mf", ".3ds", ".blend", ".dae", ".step", ".stp", ".iges", ".igs", ".dwg", ".dxf",
    ".skp", ".sldprt", ".f3d", ".gcode", ".py", ".r", ".rmd", ".java", ".c", ".cpp", ".h", ".cs",
    ".swift", ".kt", ".go", ".rs", ".rb", ".sh", ".ps1", ".sb", ".sb2", ".sb3", ".hex", ".ino", ".uf2",
    ".pde", ".ggb", ".h5p", ".imscc", ".mbz", ".scorm", ".swf", ".flp", ".gwb", ".nbk", ".apkg", ".mm",
    ".xmind", ".mmap", ".cmap", ".sav", ".spv", ".nb", ".mw", ".mat", ".m", ".gsheet", ".gdoc", ".log"}
IMG_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".tif", ".tiff",
           ".avif", ".ico", ".heic", ".heif", ".jxl", ".jfif", ".pjpeg", ".apng", ".cur", ".emf", ".wmf",
           ".raw", ".cr2", ".nef", ".dng", ".arw", ".orf", ".rw2", ".jp2", ".j2k", ".icns", ".tga",
           ".exr", ".hdr"}
VID_EXT = {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".flv", ".mpg", ".mpeg",
           ".ogv", ".3gp", ".3g2", ".m2ts", ".mts", ".vob", ".f4v", ".rm", ".rmvb", ".asf", ".divx", ".mxf"}
AUD_EXT = {".mp3", ".m4a", ".wav", ".ogg", ".oga", ".aac", ".flac", ".opus", ".wma", ".aiff", ".aif",
           ".aifc", ".amr", ".mid", ".midi", ".caf", ".ape", ".au", ".m4b", ".m4r", ".weba", ".spx"}
STREAM_EXT = {".m3u8", ".mpd"}
SEGMENT_EXT = {".ts", ".m4s", ".aac.ts"}          # pieces of a stream
DESIGN_EXT = {".css", ".js", ".mjs", ".map", ".woff", ".woff2", ".ttf", ".otf", ".eot"}
KIND_WORD = {"documents": "document", "images": "image", "videos": "video",
             "audio": "audio", "slides": "slides"}

COUNTED = {"documents", "videos", "audio", "stream"}      # what counts toward a download limit
# The site telling us the download limit is used up.
LIMIT_HIT = re.compile(
    r"(you('ve| have)|you) (reached|hit|used( up)?|exceeded) (your|the|all( of)? your) "
    r"(\w+ ){0,3}(limit|allowance|quota|downloads)|(?<!time )(?<!size )limit (has been |was )?(reached|exceeded)|"
    r"quota (has been )?(exceeded|reached)|too many downloads|no (more )?downloads? (left|remaining)|"
    r"downloads? remaining:? ?0\b|out of downloads", re.I)
# The site asking for fewer requests at a time: not the download limit, a short wait is enough.
TOO_FAST = re.compile(r"\brate[ -]?limit(ed| (has been |was )?(exceeded|reached))\b|exceeded (the|your) rate[ -]?limit|"
                      r"too many requests", re.I)


class LimitReached(Exception):
    """The site says the download limit is used up."""


# Links the agent never opens, so it can't log you out, buy or change anything.
DANGEROUS = re.compile(
    r"logout|signout|log_out|sign_out|(?<![a-z])(log|sign)-out(?![a-z])|(?<!b)logoff(?!er)|"
    r"(?<![a-z])(log|sign)[-_]?off(?![a-z])|/exit(/|$|\?)|"
    r"/(delete|remove|destroy|unsubscribe|cancel|deactivate|unenrol|unenroll|purchase|"
    r"checkout|cart|pay|billing|subscribe|upgrade|renew|password-reset|reset-password|"
    r"close-account)(/|$|\?|\.)|[?&](action|do|op)=(delete|remove|cancel|log-?out|log-?off|destroy|"
    r"add|mark|complete|toggle|enrol|subscribe|unsubscribe|like|follow|favou?rite|bookmark)([^a-z]|$)|"
    r"[?&](add-to-cart|_wpnonce|sesskey|authenticity_token)=", re.I)

# What is never pressed, anywhere: a button (tab, section, icon ...) that says one of these does
# something to your account. This is the one list: every place that looks for things to press uses
# it (also the scripts that run inside the page), and the gate checks it once more at the press.
NEVER_WORDS = "|".join((
    r"\b(log|sign)[\s-]?(out|off)\b",
    r"\b(delete|remove|destroy|discard|(un)?subscribe|upgrade|renew|buy|pay|purchase|checkout|basket|cart|"
    r"donate|cancel|submit|send|reset|share|invite|assign|upload|edit|rename|duplicate|publish|vote|register|"
    r"redeem|unlock|restore|undo|deactivate|planner|feedback|(un)?favou?rite[ds]?|bookmark(s|ed)?|wish ?list|"
    r"watch ?list|reply|e-?mail|rate|mark|complete[ds]?|done|saved?|finish(ed)?|join)\b",
    r"\b(un)?enroll?(ed)?\b", r"\b(un|dis)?like[ds]?\b", r"\b(un)?follow\b", r"\bmove to\b",
    r"\badd\b(?! (and|or|up)\b)",
    r"\bcopy (link|to|this|it|url|text|code)\b|^copy( all)?$",
    r"\breport (an?|this|it|issue|problem|abuse|error)\b|^report$",
    r"\b(un)?archive (this|it|course|class|lesson)\b|^(un)?archive$",
    r"\bclear (all|my|history|progress|answers?)\b|^clear$",
    r"\b(start|begin|take|retake|resume|attempt) (the |an? |this |your |my )?(quiz|test|exam|assessment|survey)\b",
    r"\b(post|leave|write) (an? |your )?(comment|review)\b",
    r"\b(update|change) (my|your|profile|password|details|plan)\b"))
# The same words where they do nothing: 'Mark making', 'What does it look like', 'Save as PDF'.
NEVER_BUT = "|".join((
    r"\bmark[- ](making|schemes?|sheets?|books?)\b|\b(question|exclamation|punctuation|speech) mark\b",
    r"\b(look|sound|feel|taste|smell|seem|act|move|draw|paint|think|work|be|is|are|was|were)s? like\b",
    r"\blikes? and dislikes?\b", r"\bfollow[- ]?(up|on|the)\b", r"\bwell done\b", r"\badd-?ons?\b",
    r"\b(heart|pulse|breathing|growth|interest|flow|birth|death|unit|exchange) rate\b",
    r"\bsave (it |this )?as (an? )?(pdf|word|powerpoint|excel|docx?|pptx?|xlsx?|zip|csv)\b",
    r"\bsave (to|on) (my |your |this )?(computer|device|desktop|disk)\b|\bsave (the )?(pdf|zip|file)\b",
    r"\bsave the (planet|world|earth)\b|\b(download|print|export) (and|&|or) save\b",
    r"\bsave (and|&|or) (download|print|export)\b",
    r"\b(download|get|print|view|export) (the |an? |your |this )?complete\b",
    r"\bcomplete (pack|set|guide|unit pack|unit plan|lesson pack|resource pack|collection|series|scheme|bundle)\b",
    r"\bdownload (the |an? |your |this )?((weekly|yearly|year|lesson|unit|term|termly) )?planner\b",
    r"\bmove to (the )?(music|beat|rhythm)\b|\bjoin(ing)? (in|the dots)\b",
    r"\b(btn|button|css) reset\b"))
# A section headed by a whole question ('How do I share a lesson with my class?') only opens an answer.
NEVER_ASKS = r"^(how|what|why|where|when|which|who|whose)\b\S*\s+\S+\s+\S+"


class NeverPress:
    """The list above, with a few more words for one place (extra)."""

    def __init__(self, extra=""):
        self.rx = re.compile(NEVER_WORDS, re.I)
        self.but = re.compile(NEVER_BUT, re.I)
        self.asks = re.compile(NEVER_ASKS, re.I)
        self.extra = re.compile(extra, re.I) if extra else None

    def search(self, label):
        t = " ".join((label or "").split())
        hit = None if self.asks.search(t) else self.rx.search(self.but.sub(" ", t).strip())
        return hit or (self.extra.search(t) if self.extra else None)


NEVER_PRESS = NeverPress()
DANGEROUS_BTN = TAB_SKIP = CLICK_SKIP = NEVER_PRESS     # (once lists of their own)

# The same list for the scripts that run inside the page: NEVER(words) says whether it is on it.
# ICON(element) is what a button without words says by its icon and its class names.
NEVER_JS = r"""
      const NEVER = (() => { const W = new RegExp(__WORDS__, 'i'), B = new RegExp(__BUT__, 'gi'), Q = new RegExp(__ASKS__, 'i');
        const SITE = null;
        return s => { const t = String(s || '').replace(/\s+/g, ' ').trim();
          return (!Q.test(t) && W.test(t.replace(B, ' ').trim())) || (!!SITE && SITE.test(t)); }; })();
      const ICON = e => {
        const c = x => typeof x.className === 'string' ? x.className : (x.getAttribute('class') || '');
        const bits = [c(e), e.id || '', e.getAttribute('data-testid') || '', e.getAttribute('data-icon') || '', e.getAttribute('data-action') || ''];
        e.querySelectorAll('svg, i, span, use, img, title').forEach(x => bits.push(c(x), x.getAttribute('data-icon') || '',
            x.getAttribute('data-testid') || '', x.getAttribute('aria-label') || '', x.getAttribute('alt') || '',
            (x.getAttribute('href') || x.getAttribute('xlink:href') || '').slice(0, 80), x.tagName.toLowerCase() === 'title' ? x.textContent : ''));
        let t = bits.join(' ').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[-_.:#\/]+/g, ' ').replace(/\s+/g, ' ').trim();
        if (e.hasAttribute('aria-expanded') || e.hasAttribute('aria-controls')) t = t.replace(/\badd\b/gi, ' ');   // a + that opens a section
        return t; };""".replace("__WORDS__", json.dumps(NEVER_WORDS)).replace(
    "__BUT__", json.dumps(NEVER_BUT)).replace("__ASKS__", json.dumps(NEVER_ASKS))


def with_never(js):
    """A page script with the list in it (at its /*NEVER*/ mark)."""
    return js.replace("/*NEVER*/", NEVER_JS, 1)


# ---- requests: what only reads, and what would change something ----
# A link or a request by GET that changes something all the same: a whole part of the address is a
# doing word, an 'action=' says so, or it carries the site's own 'this changes something' key.
CHANGES_ADDRESS = re.compile(
    r"/(log[-_]?out|log[-_]?off|sign[-_]?out|sign[-_]?off|delete|remove|destroy|(un)?subscribe|cancel|deactivate|"
    r"(un)?enroll?|purchase|checkout|cart|basket|pay|billing|upgrade|renew|add|toggle\w*|complete|completion|(un)?like|vote|"
    r"(un)?follow|join|leave|accept|decline|approve|dismiss|archive|restore|publish|pause|reset|submit|save|update|"
    r"(un)?favou?rite|(un)?bookmark|mark[-_][\w-]+|add[-_]to[-_][\w-]+)(\.(php|aspx?|jsp|do|cgi))?(?=/|\?|$)|"
    r"[?&](action|do|op|cmd|task|method)=([\w-]*[_-])?(delete|remove|cancel|log-?out|log-?off|destroy|complete|mark|add|"
    r"toggle|subscribe|unsubscribe|enroll?|like|vote|follow|save|update|favou?rite|bookmark|submit)([^a-z]|$)|"
    r"[?&](add-to-cart|_wpnonce|sesskey|csrf\w*|xsrf\w*|authenticity_token|_token)=", re.I)
# Requests that are not a GET but only ask for something: known addresses ...
KNOWN_READS = re.compile(
    r"/views/ajax$|/youtubei/v1/(player|next|browse|search|guide)$|/_?m?search$|/queries$|"
    r"firestore\.v1(beta1)?\.Firestore/(Listen|RunQuery|BatchGetDocuments)|:(runQuery|batchGet|listen)$", re.I)
# ... and the words in the name of what is asked for.
READ_WORDS = set("get load loadmore fetch list search msearch filter find query queries paginate pagination browse lookup "
                 "more suggest autocomplete".split())
CHANGE_WORDS = set("save update delete destroy add remove submit complete completed completion mark done view views viewed track "
                   "tracking vote like unlike rate rating send enrol enroll unenrol unenroll order set create edit insert put "
                   "toggle follow unfollow favourite favorite bookmark share assign progress log event events cancel pay buy "
                   "purchase cart checkout subscribe unsubscribe upload publish reset finish start stop register join logout "
                   "signout logoff write mutation statement heartbeat seen visited record".split())
PAGE_FIELDS = re.compile(r"^(page|paged|pageno|page_?num(ber)?|offset|skip|start|cursor|after|before|limit|size|per_?page|"
                         r"page_?size|first|last|count|sort(_?by)?|order(_?by)?|dir|direction|filters?|q|search|draw|length)$", re.I)


def words_of(name):
    """'core_course_get_contents', 'loadMorePosts' -> its words."""
    return set(re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", name or "").lower()))


def request_body(text):
    """What a request sends: its fields (from a form or JSON), or the text itself."""
    text = text or ""
    if text.lstrip()[:1] in ("{", "["):
        try:
            return json.loads(text)
        except ValueError:
            return text
    if "=" in text and "\n" not in text:
        return {k: v[0] if len(v) == 1 else v for k, v in parse_qs(text, keep_blank_values=True).items()}
    return text


def only_reads(url, text):
    """A request that is not a GET, but clearly only asks for something (a search, the next page of a
    list, a GraphQL query). When in doubt: no."""
    try:
        u = urlparse(url)
        if KNOWN_READS.search(u.path):
            return True
        body = request_body(text)
        rows = body if isinstance(body, list) else [body]
        rows = [r for r in rows if isinstance(r, dict)]
        docs = [r["query"] for r in rows if isinstance(r.get("query"), str)
                and re.match(r"\s*(#[^\n]*\n\s*)*(\{|query\b|fragment\b|mutation\b|subscription\b)", r["query"])]
        if docs:                                     # GraphQL says itself whether it changes something
            return len(docs) == len(rows) and not any(re.search(r"\b(mutation|subscription)\b", d) for d in docs)
        path = words_of(" ".join(u.path.split("/")[-2:]))
        if path & CHANGE_WORDS:
            return False
        names = [v for k, v in parse_qs(u.query).items() if NAME_FIELD.match(k)]
        names = [str(x) for v in names for x in v]
        names += [str(v) for r in rows for k, v in r.items() if NAME_FIELD.match(k) and isinstance(v, (str, int))]
        if names:
            return all(words_of(x) & READ_WORDS and not words_of(x) & CHANGE_WORDS for x in names)
        return bool(path & READ_WORDS)
    except Exception:  # noqa: BLE001
        return False


NAME_FIELD = re.compile(r"^(action|method|methodname|op|operation|operationname|cmd|func|function|info|do|task)$", re.I)


def same_question(a, b):
    """Two requests (method, address, body) that differ only in the page, the order or the search words."""
    def plain(x):
        if isinstance(x, dict):
            return {k: plain(v) for k, v in x.items() if not PAGE_FIELDS.match(str(k))}
        return [plain(v) for v in x] if isinstance(x, list) else x
    ua, ub = urlparse(a[1]), urlparse(b[1])
    return (a[0] == b[0] and (ua.netloc, ua.path) == (ub.netloc, ub.path)
            and plain(parse_qs(ua.query)) == plain(parse_qs(ub.query))
            and plain(request_body(a[2])) == plain(request_body(b[2])))


# Put into every page before its own scripts. What a page sends as it is left ('viewed', 'time on
# page', progress) goes out past every guard, so it is silenced here: the page never hears that it is
# left, and its parting messages go nowhere. The sign-in page keeps its own requests. After a press,
# messages over an open connection (a WebSocket) are held as well.
QUIET_LEAVE_JS = r"""(() => {
  const KEY = Symbol.for('cerebro.gate');
  if (window[KEY]) return;
  const gate = {hold: false, held: 0};
  try { Object.defineProperty(window, KEY, {value: gate}); } catch (e) { return; }
  for (const t of ['pagehide', 'unload', 'beforeunload', 'visibilitychange', 'freeze'])
    window.addEventListener(t, e => { e.stopImmediatePropagation(); }, true);
  try { Navigator.prototype.sendBeacon = function () { return true; }; } catch (e) {}
  const signIn = () => { try { return !!document.querySelector('input[type=password]'); } catch (e) { return false; } };
  const f = window.fetch;
  if (f) window.fetch = function (input, init) {
    try {
      const req = typeof Request !== 'undefined' && input instanceof Request ? input : null;
      const m = String((init && init.method) || (req && req.method) || 'GET').toUpperCase();
      const keep = init && 'keepalive' in init ? init.keepalive : !!(req && req.keepalive);
      if (keep && m !== 'GET' && m !== 'HEAD' && !signIn()) return Promise.resolve(new Response(null, {status: 204}));
    } catch (e) {}
    return f.apply(this, arguments);
  };
  try {
    const send = WebSocket.prototype.send;
    WebSocket.prototype.send = function () { if (gate.hold) { gate.held++; return; } return send.apply(this, arguments); };
  } catch (e) {}
})();"""

# Buttons it presses to get files and videos (unless they say something on the list above).
DL_LABEL = re.compile(
    r"download|\.(pdf|docx?|pptx?|xlsx?|zip)\b|\b(pdf|docx?|pptx?|xlsx?|zip|word|powerpoint|"
    r"excel)\b|editable|resource pack|unit pack|lesson pack|all resources|\bexport\b|\bprint(able)?\b|"
    r"get (the )?(file|resource|pack)", re.I)
VIDEO_LABEL = re.compile(
    r"\b(watch|play|view|open)\b[^|]{0,30}\b(video|clip|demo|demonstration|tutorial|film|cpd)\b|"
    r"^\s*(watch|play|▶|►)\s*(now|video)?\s*$", re.I)

# Other services: their links / players are listed, not copied.
THIRD_PARTY = re.compile(
    r"youtube\.com|youtu\.be|youtube-nocookie|vimeo\.com|wistia|loom\.com|vidyard|brightcove|"
    r"jwplayer|kaltura|dailymotion|docs\.google\.com|drive\.google\.com|slideshare|"
    r"speakerdeck|canva\.com|prezi\.com|figma\.com|onedrive|sharepoint|office\.com|"
    r"officeapps\.live\.com|dropbox\.com|padlet|genial\.ly|genially\.com|nearpod|quizlet|kahoot|wordwall",
    re.I)
# Hosts of streaming video players (Vimeo, YouTube ...): their videos stay streamed.
PLAYER_HOSTS = re.compile(
    r"(^|\.)(vimeo\.com|vimeocdn\.com|youtube\.com|youtube-nocookie\.com|youtu\.be|"
    r"googlevideo\.com|ytimg\.com|wistia\.com|wistia\.net|loom\.com|vidyard\.com|"
    r"brightcove\.com|brightcove\.net|jwplayer\.com|jwpcdn\.com|jwplatform\.com|kaltura\.com|"
    r"dailymotion\.com|dmcdn\.net)(:\d+)?$|vod-progressive\.akamaized\.net|vod-adaptive", re.I)

# The same players, looked for anywhere in a page's text (PLAYER_HOSTS only fits a bare host name).
PLAYER_IN_TEXT = re.compile(
    r"vimeo|youtu|wistia|loom\.com|vidyard|brightcove|jwplayer|jwpcdn|jwplatform|kaltura|dailymotion|dmcdn|"
    r"vod-progressive|vod-adaptive", re.I)

# Links that may be a file even though they don't end in .pdf etc.
# What a button that gives a file says on it. Pressing anything else (a section that opens, a video
# player, 'Have ready') can still make the page send a request - progress, analytics - but no file.
FILE_BUTTON_WORDS = re.compile(
    r"download|export|\bsave\b|\bpdf\b|\bprint|\bzip\b|resources?\s+pack|all\s+resources|\bpack\b|"
    r"\bget\b.{0,20}\b(files?|cop(y|ies)|packs?|resources?)\b|worksheet|\bslides?\b|powerpoint|\bpptx?\b|\bdocx?\b|"
    r"\bxlsx?\b|spreadsheet|certificate|\bebook\b|\bepub\b|handout|template", re.I)
TRACKING_REQUEST = re.compile(
    r"track|progress|analytic|\bevents?\b|beacon|collect|xapi|statement|telemetry|metric|heartbeat|"
    r"\blog\b|logging|bookmark|favou?rite|\blike\b|rating|view(ed|s)?\b|watch|played|completion", re.I)
# An address that clearly names a download (DOWNLOADISH below also takes '/media/', '/files/',
# '?resource_id=' - which progress and analytics requests often use too).
STRONG_DOWNLOAD = re.compile(
    r"download|export|getfile|get-file|get_file|fetchfile|"
    r"\.(pdf|docx?|pptx?|xlsx?|csv|zip|rar|7z|epub|mp4|mov|m4v|webm|mp3|m4a|wav)(\?|$)", re.I)


# A button that plays or switches a video: 'Teacher video: Print power! 3:24', 'Play video', 'Watch'.
# It gives no file whatever words its title has ('Print power!' is a video about printing); the
# video itself is saved from its player.
VIDEO_BUTTON = re.compile(r"\bvideos?\b|\bclip\b|\bplay\b|\bwatch\b|(^|\s)\d{1,2}:\d{2}(\s|$)", re.I)
SAYS_FILE = re.compile(r"download|export|\bsave\b|\.(pdf|docx?|pptx?|xlsx?|zip|mp4|mov)\b", re.I)


def video_button(label):
    return bool(label and VIDEO_BUTTON.search(label) and not SAYS_FILE.search(label))


def button_gives_file(label, url):
    """A request a pressed button made: is it the file? Only if the button or the address says so,
    and the address isn't progress / analytics."""
    if video_button(label):
        return False
    pq = urlparse(url or "")
    addr = pq.path + ("?" + pq.query if pq.query else "")
    if TRACKING_REQUEST.search(addr) and not STRONG_DOWNLOAD.search(pq.path):
        return False
    return bool(FILE_BUTTON_WORDS.search(label or "") or STRONG_DOWNLOAD.search(addr))


DOWNLOADISH = re.compile(
    r"/downloads?(/|$|\?)|[?&](download|dl|format|export)=|/export(/|$)|/attachments?(/|$)|"
    r"/files?/|/uploads?/|/storage/|/media/|/documents?/|/wp-content/uploads/|/pack(/|$)|"
    r"/zip(/|$)|/pdf(/|$)|/docx?(/|$)|/pptx?(/|$)|"
    # download scripts: file-download.php?id=..., download.aspx?file=..., getfile?id=...
    r"/[^/?#]*(download|getfile|get-file|get_file|fetchfile|dl)[^/?#]*\.(php|aspx?|jsp|cfm|cgi|ashx)(\?|$)|"
    r"/(get|fetch|serve|open)[-_]?(file|attachment|document|resource)s?(/|$|\?)|"
    r"[?&](file|fileid|file_id|attachment|attachment_id|docid|doc_id|resource_id|asset_id|download_id)=",
    re.I)
# What a page's address ends in (or nothing): everything else with a file ending is a file.
PAGE_EXT = {"", ".html", ".htm", ".shtml", ".xhtml", ".php", ".php3", ".php5", ".asp", ".aspx", ".jsp", ".jspx",
            ".cfm", ".cgi", ".pl", ".do", ".action", ".dll", ".nsf"}

# Network data that is not the site's content (analytics, chat widgets, payments).
NOISE_HOSTS = re.compile(
    r"google-analytics|googletagmanager|doubleclick|googlesyndication|googleadservices|"
    r"facebook|fbcdn|hotjar|segment\.(io|com)|intercom|sentry|clarity\.ms|mixpanel|hubspot|"
    r"hs-analytics|hs-scripts|newrelic|nr-data|fullstory|amplitude|cloudflareinsights|"
    r"bing\.com|linkedin|licdn|tiktok|pinterest|twitter|stripe|recaptcha|heapanalytics|"
    r"crisp\.chat|tawk|zendesk|drift|optimizely|mouseflow|smartlook|posthog", re.I)
# Sign-in data is never written to disk.
SENSITIVE_URL = re.compile(
    r"(^|/)(auth|oauth2?|login|logout|signin|sign-in|signout|sign-out|sso|saml|token|tokens|"
    r"refresh|csrf|password|credentials?)(/|$|\?|\.)|[?&](token|access_token|id_token|code|"
    r"password)=|/(me|whoami|current-?user)(/|$|\?)", re.I)
# The parts of an address that can be a sign-in: their values are blanked in the network log.
SECRET_PARAM = re.compile(
    r"([?&#;](?:[\w.\-\[\]]*token|code|jwt|auth|authorization|session|session[-_]?id|sid|phpsessid|"
    r"jsessionid|api[-_]?key|pw|pwd|pass|passwd|[\w.\-\[\]]*password)=)[^&#;]+", re.I)
# A sent form or message with a password field in it.
PASSWORD_FIELD = re.compile(
    r"passw(or)?d|passwort|passphrase|contrase|mot_?de_?passe|(^|[^a-z])(pwd|pass|pw)[\"'\]\\]*\s*([=:]|\r?\n)", re.I)
SOURCE_TYPES = {"document", "stylesheet", "script", "xhr", "fetch", "font", "manifest",
                "texttrack", "eventsource", "other"}

ABS_URL_IN_TEXT = re.compile("https?://[^\\x00-\\x20\\x7f\"'<>\\\\)\\]\u201c\u201d\u2018\u2019\u00ab\u00bb\u2026\u3000]+")


def ascii_url(u):
    """An address with its non-ASCII letters percent-encoded, as a browser writes it."""
    return re.sub(r"[^\x00-\x7f]", lambda m: quote(m.group(0)), u)


def unescape_text(t):
    """A page's data as text, its escapes undone ('\\/' and '\\u202f'), so the addresses in it are whole."""
    t = t.replace("\\/", "/")
    return re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), t) if "\\u" in t else t
REL_FILE_IN_TEXT = re.compile(
    r"[\"'](/[^\"'\s<>\\]+?\.(?:pdf|docx?|pptx?|xlsx?|zip|csv|mp3|m4a|mp4|epub)"
    r"(?:\?[^\"'\s<>\\]*)?)[\"']", re.I)

TRACKING_PARAMS = re.compile(r"^(utm_.*|fbclid|gclid|mc_.*|_ga)$", re.I)
SIGNATURE_NAMES = {"x-amz-signature", "x-goog-signature", "signature", "sig"}
SIGNING_PARAM = re.compile(
    r"^(x-amz-.*|x-goog-.*|signature|expires|policy|key-pair-id|sig|se|sp|sv|sr|st|spr|srt|ss|"
    r"skoid|sktid|skt|ske|sks|skv|response-.*)$", re.I)
WIN_RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$", re.I)

# url(...) and @import "..." inside stylesheets
NOT_WEB_LINK = re.compile(r"^(data|javascript|mailto|tel|sms|blob|about):", re.I)
ANY_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:")
INDEX_HTML = re.compile(r"(^|/)index\.html$")
LAZY_REAL = re.compile(r'\s(?:data-src|data-lazy-src|data-original)="([^"]+)"', re.I)
SRC_ATTR = re.compile(r'\ssrc="([^"]*)"', re.I)
PLACEHOLDER = re.compile(r"placeholder|blank|lazy|spacer", re.I)
SRCSET_SPLIT = re.compile(r",\s+|,(?=(?:https?:)?/)")
CSS_REF = re.compile(r"""@import\s+(['"])([^'"]+)\1|url\(\s*(['"]?)([^'")]*?)\3\s*\)""", re.I)
FONT_MIME = {".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf",
             ".otf": "font/otf", ".eot": "application/vnd.ms-fontobject"}

# Added to offline pages that had tabs, so the tabs still switch.
TAB_SWITCH = (
    "<script data-sg-tabs>window.__sgTabs=__MAP__;document.addEventListener('click',function(e){"
    "var t=e.target.closest&&e.target.closest('[data-sg-tab]');if(!t)return;"
    "var f=window.__sgTabs[t.getAttribute('data-sg-tab')];if(f){e.preventDefault();"
    "e.stopPropagation();location.href=f;}},true);</script>")

BTN_SCRIPT = (
    "<script data-sg-btns>window.__sgBtns=__MAP__;document.addEventListener('click',function(e){"
    "var t=e.target.closest&&e.target.closest('[data-sg-btn]');if(!t)return;"
    "var f=window.__sgBtns[t.getAttribute('data-sg-btn')];if(!f)return;e.preventDefault();e.stopPropagation();"
    "if(f.length===1){window.open(f[0],'_blank');return;}"
    "var m=document.getElementById('sg-menu');if(m)m.remove();m=document.createElement('div');m.id='sg-menu';"
    "var r=t.getBoundingClientRect();m.style.cssText='position:fixed;z-index:2147483647;background:#fff;"
    "border:1px solid #ccc;border-radius:8px;box-shadow:0 6px 24px rgba(0,0,0,.2);padding:6px;"
    "font:14px system-ui,sans-serif;left:'+Math.max(8,Math.min(r.left,innerWidth-300))+'px;top:'+(r.bottom+4)+'px';"
    "f.forEach(function(u){var a=document.createElement('a');a.href=u;a.target='_blank';"
    "a.textContent=decodeURIComponent(u.split('/').pop());a.style.cssText='display:block;padding:6px 10px;"
    "color:#1a0dab;text-decoration:none';m.appendChild(a);});document.body.appendChild(m);"
    "setTimeout(function(){document.addEventListener('click',function c(ev){if(!m.contains(ev.target)){"
    "m.remove();document.removeEventListener('click',c,true);}},true);},0);},true);</script>")

VIEWER_HTML = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>__TITLE__ - slides</title>
<style>
html,body{margin:0;height:100%;background:#16181d;color:#eee;font-family:system-ui,-apple-system,"Segoe UI",sans-serif}
#top{position:absolute;left:0;right:0;top:0;height:44px;display:flex;align-items:center;gap:16px;padding:0 14px;box-sizing:border-box;font-size:14px}
#top a{color:#9cf;text-decoration:none}#top .t{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;opacity:.85}
#top button{background:#2c313a;color:#eee;border:0;border-radius:6px;padding:6px 10px;cursor:pointer}
#stage{position:absolute;left:0;right:0;top:44px;bottom:118px;display:flex;align-items:center;justify-content:center}
#stage img{max-width:96%;max-height:100%;box-shadow:0 6px 30px rgba(0,0,0,.6);cursor:pointer}
#bar{position:absolute;left:0;right:0;bottom:0;height:118px;display:flex;gap:8px;overflow-x:auto;padding:10px;box-sizing:border-box;background:#0e0f12}
#bar img{height:100%;cursor:pointer;opacity:.5;border:2px solid transparent;border-radius:3px}
#bar img.on{opacity:1;border-color:#4ea1ff}
.nav{position:absolute;top:50%;transform:translateY(-50%);font-size:44px;line-height:1;background:rgba(0,0,0,.35);color:#fff;border:0;border-radius:8px;padding:8px 16px;cursor:pointer}
#prev{left:10px}#next{right:10px}
</style></head><body>
<div id="top"><a href="__BACK__">&larr; Back to the page</a><span class="t">__TITLE__</span><span id="count"></span><button id="fs">Full screen</button></div>
<div id="stage"><img id="main" alt="slide"></div>
<button class="nav" id="prev" title="Previous (left arrow)">&lsaquo;</button><button class="nav" id="next" title="Next (right arrow)">&rsaquo;</button>
<div id="bar"></div>
<script>
var L = __LABELS__, S = __SLIDES__, i = 0, main = document.getElementById('main'), bar = document.getElementById('bar');
S.forEach(function (s, k) { var t = document.createElement('img'); t.src = s; t.loading = 'lazy'; t.onclick = function () { go(k); }; bar.appendChild(t); });
function go(k) {
  i = Math.max(0, Math.min(S.length - 1, k)); main.src = S[i];
  document.getElementById('count').textContent = L[i] || ('Slide ' + (i + 1) + ' of ' + S.length);
  for (var j = 0; j < bar.children.length; j++) bar.children[j].className = j === i ? 'on' : '';
  bar.children[i].scrollIntoView({inline: 'center', block: 'nearest'});
}
document.getElementById('prev').onclick = function () { go(i - 1); };
document.getElementById('next').onclick = function () { go(i + 1); };
main.onclick = function () { go(i + 1); };
document.getElementById('fs').onclick = function () { var d = document.documentElement; if (d.requestFullscreen) d.requestFullscreen(); };
addEventListener('keydown', function (e) {
  if (['ArrowRight', 'PageDown', ' ', 'Enter'].indexOf(e.key) >= 0) { e.preventDefault(); go(i + 1); }
  if (['ArrowLeft', 'PageUp', 'Backspace'].indexOf(e.key) >= 0) { e.preventDefault(); go(i - 1); }
  if (e.key === 'Home') go(0);
  if (e.key === 'End') go(S.length - 1);
});
go(0);
</script></body></html>"""


# --------------------------------------------------------------------------- #
# How it looks in the window
# --------------------------------------------------------------------------- #
# Colour, the CEREBRO wordmark and the summary cards appear only when a person is watching
# a terminal. When the output goes to a file or another program, or NO_COLOR is set, every
# line is plain text exactly as before. The log file is always plain.

# The five colours of the CEREBRO wordmark, one per slice.
TRACTS = [(255, 59, 92), (240, 72, 210), (116, 102, 255), (46, 155, 255), (41, 224, 164)]
STEP_NAMES = ["Map", "List", "Download", "Check"]
STEP_COLOUR = {"MAP": TRACTS[0], "LIST": TRACTS[1], "DOWNLOAD": TRACTS[2], "CHECK": TRACTS[3]}
# Words in colour stay readable on dark and on light windows.
GOOD, BAD, WAIT, GREY = (23, 165, 124), (230, 50, 80), (116, 102, 255), (128, 134, 143)

# The wordmark, drawn in slices like the logo: every row of the letters is one slice.
WORDMARK = {
    "C": [" ######", "##     ", "##     ", "##     ", " ######"],
    "E": ["#######", "##     ", "###### ", "##     ", "#######"],
    "R": ["###### ", "##   ##", "###### ", "##  ## ", "##   ##"],
    "B": ["###### ", "##   ##", "###### ", "##   ##", "###### "],
    "O": [" ##### ", "##   ##", "##   ##", "##   ##", " ##### "],
}


def _colour_codes_work():
    """Windows 10 and later understand colour codes once they are switched on."""
    if os.name != "nt":
        return True
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)                        # this window's output
        mode = ctypes.c_uint32()
        if not k.GetConsoleMode(h, ctypes.byref(mode)):
            return False
        return bool(mode.value & 4 or k.SetConsoleMode(h, mode.value | 4))
    except Exception:  # noqa: BLE001
        return False


class Look:
    """Colours and shapes for the window. With colour off, everything is the plain text."""
    CODE = re.compile(r"\x1b\[[0-9;]*m")

    def __init__(self):
        env = os.environ
        try:
            tty = sys.stdout.isatty()
        except Exception:  # noqa: BLE001
            tty = False
        self.on = not env.get("NO_COLOR") and (bool(env.get("FORCE_COLOR"))
                                                or (tty and env.get("TERM") != "dumb" and _colour_codes_work()))
        try:
            "▀━●○›·—".encode(getattr(sys.stdout, "encoding", None) or "ascii")
        except Exception:  # noqa: BLE001
            self.on = False                            # the window can't show the shapes
        self.true = (env.get("COLORTERM", "").lower() in ("truecolor", "24bit") or os.name == "nt"
                     or env.get("TERM_PROGRAM") in ("iTerm.app", "vscode", "WezTerm", "ghostty", "Hyper"))

    # ---- the pieces ----
    def _fg(self, rgb):
        if self.true:
            return "38;2;%d;%d;%d" % rgb
        lv = (0, 95, 135, 175, 215, 255)               # the nearest of the 256 standard colours
        i = [min(range(6), key=lambda n: abs(lv[n] - c)) for c in rgb]
        return "38;5;%d" % (16 + 36 * i[0] + 6 * i[1] + i[2])

    def paint(self, text, rgb=None, bold=False, dim=False):
        if not self.on or not text:
            return text
        codes = (["1"] if bold else []) + ([self._fg(GREY)] if dim and not rgb else []) + \
                ([self._fg(rgb)] if rgb else [])
        return f"\x1b[{';'.join(codes)}m{text}\x1b[0m" if codes else text

    def width(self, text):
        return len(self.CODE.sub("", text))

    def fit(self, text, width):
        """Cut to what fits on one line, counting only the letters you see."""
        if self.width(text) <= width:
            return text
        out, seen = [], 0
        for piece in re.split(r"(\x1b\[[0-9;]*m)", text):
            if piece.startswith("\x1b["):
                out.append(piece)
            elif seen < width - 1:
                take = piece[:width - 1 - seen]
                out.append(take)
                seen += len(take)
        return "".join(out) + "\u2026\x1b[0m"

    def bar(self, done, total, width, rgb):
        """━━━━━━━━━━━━━━━━━━━━━━ a thin bar: the part done in colour, the rest grey."""
        frac = 0.0 if total <= 0 else min(1.0, max(0.0, done / total))
        n = int(round(frac * width))
        return self.paint("━" * n, rgb) + self.paint("━" * (width - n), (80, 86, 96))

    def stamp(self, hms):
        return self.paint(hms, dim=True)

    # ---- whole blocks ----
    def banner(self, lines=()):
        """The CEREBRO wordmark in five coloured slices, then a few lines under it."""
        cols = shutil.get_terminal_size((80, 20)).columns
        rows = ["  ".join(WORDMARK[ch][r] for ch in "CEREBRO") for r in range(5)]
        print()
        if cols >= len(rows[0]) + 4:
            for r, row in enumerate(rows):
                print("  " + self.paint(row.replace("#", "▀"), TRACTS[r]))
        else:
            print("  " + self.paint("CEREBRO", TRACTS[0], bold=True))
        print()
        for s in lines:
            print("  " + s)
        if lines:
            print()

    def step(self, n, text):
        """● Map ─ ○ List ─ ○ Download ─ ○ Check, then what this step does."""
        parts = []
        for i, name in enumerate(STEP_NAMES, 1):
            col = STEP_COLOUR[name.upper()]
            if i < n:
                parts.append(self.paint("●", col) + " " + self.paint(name, dim=True))
            elif i == n:
                parts.append(self.paint("●", col) + " " + self.paint(name, col, bold=True))
            else:
                parts.append(self.paint("○ " + name, dim=True))
        text = text[:1].upper() + text[1:]
        return ["", "  " + self.paint(" ─ ", dim=True).join(parts), "    " + text, ""]

    def card(self, title, rgb, rows, notes=()):
        """A dot and a title, then label / value rows lined up."""
        out = ["", "  " + self.paint("●", rgb) + " " + self.paint(title, bold=True), ""]
        w = max([len(k) for k, _ in rows] or [0])
        for k, v in rows:
            out.append("    " + self.paint(k.ljust(w), dim=True) + "   " + v)
        if notes:
            out.append("")
            out += ["    " + self.paint(s, dim=True) for s in notes]
        out.append("")
        return out

    def ask(self, prompt, note=""):
        """A question: its number, the question in bold, the help under it, what Enter alone
        gives in grey, then the place to type."""
        m = re.match(r"^(\d+)\.\s+(.*)$", prompt, re.S)
        num, rest = (m.group(1), m.group(2)) if m else ("", prompt)
        rest = re.sub(r"\s+Type (y or n|a number)$", "", rest)
        if " - " in rest:
            title, more = rest.split(" - ", 1)
        else:
            m = re.match(r"^(.*?\?)\s+(.+)$", rest, re.S) or re.match(r"^(.*?)\s+(\(.+\))$", rest, re.S)
            title, more = (m.group(1), m.group(2)) if m else (rest, "")
        if more.startswith("(") and more.endswith(")"):
            more = more[1:-1]
        cols = min(shutil.get_terminal_size((80, 20)).columns, 100) - 8
        head = self.paint(num.rjust(2), TRACTS[(int(num) - 1) % 5], bold=True) if num else "  "
        lines = ["", "  " + head + "  " + self.paint(title[:1].upper() + title[1:], bold=True)]
        if more:
            lines += ["      " + s for s in textwrap.wrap(more[:1].upper() + more[1:], max(cols, 30))]
        if note:
            lines.append("      " + self.paint(note, dim=True))
        return "\n".join(lines) + "\n    " + self.paint("\u203a", TRACTS[2], bold=True) + " "

    def say(self, text, rgb=None):
        """A short answer to what was typed (try again, can't save there ...)."""
        return "      " + self.paint(text.strip(), rgb or BAD)

    # ---- one log line, as the window shows it ----
    def line(self, hms, msg):
        t = self.stamp(hms)
        m = re.match(r"^STEP (\d) of 4 - (\w+): (.*)$", msg)
        if m:
            return self.step(int(m.group(1)), m.group(3))
        m = re.match(r"^MAP \[[^\]]*\]\s+(\d+)%\s+(page \d+ of \d+) found so far · (\d+) files found · (.*)$", msg)
        if m:
            pct, where, files, url = m.groups()
            path = urlparse(url).path or "/"
            nf = int(files)
            return [f"{t}  {self.paint(pct.rjust(3) + '%', dim=True)}  {where}"
                    f"{self.paint(' · ', dim=True)}{nf:,} file{'s' if nf != 1 else ''} so far  "
                    f"{self.paint(path, dim=True)}"]
        m = re.match(r"^  page done \[[^\]]*\]\s+\d+% · (.*)$", msg)
        if m:
            return [f"{t}        {self.paint(chr(0x25cf), GOOD)} {self.paint(m.group(1), dim=True)}"]
        m = re.match(r"^DOWNLOAD \[[^\]]*\]\s+(\d+)%\s+(\d+)/(\d+) (saved|taken from|could not save)(.*)$", msg)
        if m:
            pct, i, n, verb, rest = m.groups()
            col = {"saved": GOOD, "taken from": TRACTS[2], "could not save": BAD}[verb]
            return [f"{t}  {self.paint(pct.rjust(3) + '%', dim=True)}  {i.rjust(len(n))} of {n}  "
                    f"{self.paint(verb, col)}{rest}"]
        if msg.startswith("COMPLETENESS: COMPLETE"):
            return [f"{t}  {self.paint(chr(0x25cf), GOOD)} " + self.paint("Complete", GOOD, bold=True)
                    + self.paint(" — nothing missing.", dim=True)]
        if msg.startswith("COMPLETENESS:"):
            return [f"{t}  {self.paint(chr(0x25cf), WAIT)} " + self.paint("Not complete yet", WAIT, bold=True)
                    + self.paint(" — " + msg.split(" - ", 1)[-1], dim=True)]
        if msg.startswith("The internet is back"):
            return [f"{t}  {self.paint(chr(0x25cf), GOOD)} {msg}"]
        if (msg.startswith(("DOWNLOAD LIMIT:", "Stopped.", "The internet connection dropped"))
                or "still to get. Waiting" in msg or "wait for your next download allowance" in msg):
            return [f"{t}  {self.paint(chr(0x25cf), WAIT)} {self.paint(msg, WAIT)}"]
        if msg.startswith(("Something went wrong", "It stopped and couldn't", "STOPPED")):
            return [f"{t}  {self.paint(chr(0x25cf), BAD)} {self.paint(msg, BAD, bold=True)}"]
        if msg.startswith("  ") or msg.startswith("("):
            return [f"{t}  {self.paint(msg, dim=True)}"]
        return [f"{t}  {msg}"]


LOOK = Look()


# --------------------------------------------------------------------------- #
# The report pages: CHECKLIST.html, LIST summary.html, TO DO BY HAND.html
# --------------------------------------------------------------------------- #
# One look for all three: the computer's own font, light or dark like the computer,
# round status marks instead of emoji, and the five wordmark colours for progress.

REPORT_CSS = """
:root{color-scheme:light dark;--bg:#f5f5f7;--card:#fff;--text:#1d1d1f;--soft:#6e6e73;--line:#e2e2e7;
--track:#e8e8ed;--link:#4f42e0;--ok:#16a37a;--bad:#e2334f;--now:#2e9bff;--hover:rgba(0,0,0,.04);
--t1:#ff3b5c;--t2:#f048d2;--t3:#7466ff;--t4:#2e9bff;--t5:#29e0a4}
@media (prefers-color-scheme:dark){:root{--bg:#000;--card:#1c1c1e;--text:#f5f5f7;--soft:#98989d;--line:#2e2e31;
--track:#2c2c2e;--link:#a49dff;--ok:#29e0a4;--bad:#ff4d6a;--hover:rgba(255,255,255,.06)}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.47 -apple-system,BlinkMacSystemFont,
"SF Pro Text","Segoe UI Variable Text","Segoe UI",system-ui,Roboto,"Helvetica Neue",Arial,sans-serif;
-webkit-font-smoothing:antialiased;font-variant-numeric:tabular-nums}
main{max-width:1000px;margin:0 auto;padding:56px 28px 96px}
h1{font:700 40px/1.08 -apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI Variable Display","Segoe UI",
system-ui,sans-serif;letter-spacing:-.025em;margin:0;overflow-wrap:anywhere}
h2{font-size:21px;font-weight:650;letter-spacing:-.015em;margin:44px 0 12px}
.sub{color:var(--soft);margin:10px 0 0}
a{color:var(--link);text-decoration:none}
a:hover{text-decoration:underline}
.top{display:flex;align-items:flex-end;justify-content:space-between;gap:16px 24px;flex-wrap:wrap;margin:0 0 28px}
.live{font:inherit;font-size:13px;color:var(--soft);background:var(--card);border:0;border-radius:999px;
padding:7px 15px 7px 12px;box-shadow:0 0 0 1px var(--line);cursor:pointer;display:inline-flex;align-items:center;gap:9px}
.live i{width:8px;height:8px;border-radius:50%;background:var(--ok);animation:pulse 2s ease-in-out infinite}
.live.off i{background:var(--soft);animation:none}
@keyframes pulse{50%{opacity:.3}}
.steps{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 16px;padding:0;list-style:none}
.steps li{display:inline-flex;align-items:center;gap:9px;padding:7px 15px 7px 12px;border-radius:999px;
background:var(--card);color:var(--soft);font-size:14px;box-shadow:0 0 0 1px var(--line)}
.steps li i{width:8px;height:8px;border-radius:50%;opacity:.3}
.steps .now{color:var(--text);font-weight:600}
.steps .now i,.steps .done i{opacity:1}
.group{background:var(--card);border-radius:16px;box-shadow:0 0 0 1px var(--line);margin:0 0 22px;overflow:hidden}
.row{display:grid;grid-template-columns:minmax(150px,1.1fr) 2fr minmax(160px,auto);gap:18px;align-items:center;
padding:13px 20px}
.row+.row{border-top:1px solid var(--line)}
.row.big{padding:18px 20px}
.row.big .l{font-weight:600}
.row.part .l{padding-left:14px;color:var(--soft)}
.row .v{text-align:right;color:var(--soft);white-space:nowrap}
.row .v b{color:var(--text);font-weight:600;margin-right:6px}
.meter{display:block;height:6px;border-radius:999px;background:var(--track);overflow:hidden}
.row.big .meter{height:8px}
.meter i{display:block;height:100%;border-radius:inherit;min-width:0}
.key{display:flex;flex-wrap:wrap;gap:6px 18px;color:var(--soft);font-size:13px;margin:26px 0 12px}
.key span{display:inline-flex;align-items:center;gap:7px}
.m{display:inline-block;flex:none;width:16px;height:16px;border-radius:50%;position:relative;vertical-align:-3px}
.m.ok{background:var(--ok)}
.m.ok::after{content:"";position:absolute;left:5.6px;top:3.1px;width:3.4px;height:7.4px;border:solid #fff;
border-width:0 1.8px 1.8px 0;transform:rotate(45deg)}
.m.wait,.m.na{box-shadow:inset 0 0 0 1.5px var(--soft);opacity:.6}
.m.skip{background:var(--soft)}
.m.skip::after,.m.na::after{content:"";position:absolute;left:4.5px;right:4.5px;top:7.2px;height:1.6px;
border-radius:1px;background:#fff}
.m.na::after{background:var(--soft)}
.m.bad{background:var(--bad)}
.m.bad::before,.m.bad::after{content:"";position:absolute;left:7.2px;top:4.2px;width:1.6px;height:7.6px;
border-radius:1px;background:#fff;transform:rotate(45deg)}
.m.bad::after{transform:rotate(-45deg)}
.m.now{box-shadow:inset 0 0 0 1.5px var(--track)}
.m.now::after{content:"";position:absolute;inset:0;border-radius:50%;border:2px solid transparent;
border-top-color:var(--now);border-right-color:var(--now);animation:spin .9s linear infinite}
.m.dir{border-radius:4px;width:16px;height:13px;vertical-align:-2px;box-shadow:inset 0 0 0 1.5px var(--soft);opacity:.6}
@keyframes spin{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){.m.now::after,.live i{animation:none}}
.tree{padding:10px 8px}
.tree summary,.tree .leaf{display:flex;align-items:center;flex-wrap:wrap;gap:6px 10px;padding:7px 12px;
border-radius:10px;list-style:none}
.tree summary{cursor:pointer}
.tree summary::-webkit-details-marker{display:none}
.tree summary::before{content:"";width:6px;height:6px;border:solid var(--soft);border-width:0 1.6px 1.6px 0;
transform:rotate(-45deg);margin:0 3px 0 1px;transition:transform .15s}
.tree details[open]>summary::before{transform:rotate(45deg)}
.tree .leaf{padding-left:30px;border-radius:0}
.tree summary:hover{background:var(--hover)}
.tree details details,.tree details>.leaf,.tree details>ul{margin-left:18px;border-left:1px solid var(--line)}
.tree b{font-weight:600}
.t{color:var(--soft)}
.c{margin-left:auto;color:var(--soft);font-size:13px;white-space:nowrap}
.o{font-size:13px;padding:2px 10px;border-radius:999px;background:rgba(116,102,255,.12)}
.o:hover{text-decoration:none;background:rgba(116,102,255,.2)}
.tree ul{list-style:none;margin:2px 0 8px;padding:0 0 0 26px}
.tree li{display:flex;align-items:center;flex-wrap:wrap;gap:4px 9px;padding:4px 0}
.k{font-size:11.5px;color:var(--soft);padding:1px 8px;border-radius:999px;box-shadow:inset 0 0 0 1px var(--line)}
.note{font-size:13px;color:var(--soft)}
.foot{color:var(--soft);font-size:13px;margin-top:26px}
.tbl{width:100%;border-collapse:collapse}
.tbl th{font-size:12px;font-weight:600;color:var(--soft);text-align:left;padding:13px 20px 9px;
border-bottom:1px solid var(--line)}
.tbl td{padding:11px 20px;border-bottom:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}
.tbl tr:last-child td{border-bottom:0}
.tbl .n{text-align:right;white-space:nowrap}
.tbl .sub td:first-child{padding-left:38px;color:var(--soft)}
.tbl .total td{font-weight:600}
.empty{color:var(--soft)}
.todo{list-style:none;padding:0}
.todo li{display:grid;grid-template-columns:22px 1fr;gap:14px;padding:16px 20px;align-items:start}
.todo li+li{border-top:1px solid var(--line)}
.todo input{width:18px;height:18px;margin:2px 0 0;accent-color:var(--ok);cursor:pointer}
.todo li.done .what{opacity:.45}
.todo .what p{margin:3px 0 0}
.todo .link{font-size:13px;overflow-wrap:anywhere}
@media (max-width:640px){main{padding:34px 16px 64px}h1{font-size:32px}
.row{grid-template-columns:1fr auto;gap:8px 12px}.row .meter{grid-column:1/-1;grid-row:2}.c{margin-left:0}}
"""

# The CEREBRO mark, small: the tab icon of the report pages.
FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512"><defs><clipPath id="sq"><path d="M325.9 10.0c61.6 0 92.4 0 116.0 11.9a110.0 110.0 0 0 1 48.0 48.0c11.9 23.5 11.9 54.3 11.9 116.0L502.0 325.9c0 61.6 0 92.4 -11.9 116.0a110.0 110.0 0 0 1 -48.0 48.0c-23.5 11.9 -54.3 11.9 -116.0 11.9L186.0 502.0c-61.6 0 -92.4 0 -116.0 -11.9a110.0 110.0 0 0 1 -48.0 -48.0c-11.9 -23.5 -11.9 -54.3 -11.9 -116.0L10.0 186.0c0 -61.6 0 -92.4 11.9 -116.0a110.0 110.0 0 0 1 48.0 -48.0c23.5 -11.9 54.3 -11.9 116.0 -11.9Z"/></clipPath><path id="c" d="M224.7 385.9Q177.1 385.9 145.5 372.5Q113.8 359.2 97.9 333.1Q82.1 307.0 82.1 268.4Q82.1 212.0 118.6 181.5Q155.0 151.0 225.0 151.0Q263.9 151.0 293.6 162.7Q323.3 174.4 340.0 195.7Q356.7 217.0 356.7 246.0H291.3Q291.3 231.8 282.9 221.7Q274.5 211.7 259.3 206.2Q244.1 200.8 224.0 200.8Q200.2 200.8 184.1 208.9Q167.9 217.0 159.5 231.1Q151.1 245.3 151.1 264.1V272.4Q151.1 291.2 159.5 305.6Q167.9 319.9 183.9 328.0Q199.9 336.1 223.0 336.1Q244.8 336.1 260.5 331.0Q276.1 325.9 284.6 316.0Q293.0 306.1 293.0 292.2H357.0Q357.0 320.2 340.8 341.4Q324.7 362.5 295.1 374.2Q265.6 385.9 224.7 385.9Z"/><clipPath id="cc"><use href="#c"/></clipPath><clipPath id="k0"><rect x="72.2" y="150.5" width="294.9" height="35.1"/></clipPath><clipPath id="k1"><rect x="72.2" y="200.6" width="294.9" height="35.1"/></clipPath><clipPath id="k2"><rect x="72.2" y="250.8" width="294.9" height="35.1"/></clipPath><clipPath id="k3"><rect x="72.2" y="301.0" width="294.9" height="35.1"/></clipPath><clipPath id="k4"><rect x="72.2" y="351.2" width="294.9" height="35.1"/></clipPath><linearGradient id="rim" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".26"/><stop offset=".45" stop-color="#fff" stop-opacity=".06"/><stop offset="1" stop-color="#fff" stop-opacity=".14"/></linearGradient><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0d0f13"/><stop offset="1" stop-color="#000"/></linearGradient><radialGradient id="haze" cx=".72" cy=".5" r=".55"><stop offset="0" stop-color="#7466FF" stop-opacity=".22"/><stop offset=".55" stop-color="#2E9BFF" stop-opacity=".07"/><stop offset="1" stop-color="#000" stop-opacity="0"/></radialGradient><filter id="glow" x="-10%" y="-10%" width="120%" height="120%" color-interpolation-filters="sRGB"><feGaussianBlur in="SourceGraphic" stdDeviation="5" result="b"/><feColorMatrix in="b" type="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 .9 0" result="g"/><feMerge><feMergeNode in="g"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs><g clip-path="url(#sq)"><rect width="512" height="512" fill="url(#bg)"/><g clip-path="url(#cc)"><path class="gp" pathLength="1" d="M80.2 193.1H359.0" stroke="#FF3B5C" stroke-width="15.6"/><path class="gp" pathLength="1" d="M80.2 243.3H359.0" stroke="#F048D2" stroke-width="15.6"/><path class="gp" pathLength="1" d="M80.2 293.5H359.0" stroke="#2E9BFF" stroke-width="15.6"/><path class="gp" pathLength="1" d="M80.2 343.7H359.0" stroke="#29E0A4" stroke-width="15.6"/></g><use class="sl" href="#c" fill="#E9ECEF" clip-path="url(#k0)"/><use class="sl" href="#c" fill="#E9ECEF" clip-path="url(#k1)"/><use class="sl" href="#c" fill="#E9ECEF" clip-path="url(#k2)"/><use class="sl" href="#c" fill="#E9ECEF" clip-path="url(#k3)"/><use class="sl" href="#c" fill="#E9ECEF" clip-path="url(#k4)"/></g><path d="M325.9 10.0c61.6 0 92.4 0 116.0 11.9a110.0 110.0 0 0 1 48.0 48.0c11.9 23.5 11.9 54.3 11.9 116.0L502.0 325.9c0 61.6 0 92.4 -11.9 116.0a110.0 110.0 0 0 1 -48.0 48.0c-23.5 11.9 -54.3 11.9 -116.0 11.9L186.0 502.0c-61.6 0 -92.4 0 -116.0 -11.9a110.0 110.0 0 0 1 -48.0 -48.0c-11.9 -23.5 -11.9 -54.3 -11.9 -116.0L10.0 186.0c0 -61.6 0 -92.4 11.9 -116.0a110.0 110.0 0 0 1 48.0 -48.0c23.5 -11.9 54.3 -11.9 116.0 -11.9Z" fill="none" stroke="url(#rim)" stroke-width="2"/></svg>"""
FAVICON = "data:image/svg+xml," + quote(FAVICON_SVG, safe=" =:/;,'()")

# CHECKLIST.html keeps your place: open sections and where you scrolled survive the refresh
# every 10 seconds, and the Live button pauses the refresh while you read.
CHECKLIST_JS = """(function () {
  var K = 'cerebro-checklist:' + location.pathname, live = document.body.hasAttribute('data-live');
  var btn = document.getElementById('live');
  function load() { try { return JSON.parse(sessionStorage.getItem(K) || '{}'); } catch (e) { return {}; } }
  function save(extra) {
    try {
      var s = load(), open = {};
      document.querySelectorAll('details[data-k]').forEach(function (d) { open[d.getAttribute('data-k')] = d.open ? 1 : 0; });
      s.open = open; s.y = window.scrollY;
      for (var k in extra || {}) s[k] = extra[k];
      sessionStorage.setItem(K, JSON.stringify(s));
    } catch (e) {}
  }
  var s = load();
  if (s.open) document.querySelectorAll('details[data-k]').forEach(function (d) {
    var k = d.getAttribute('data-k'); if (k in s.open) d.open = !!s.open[k]; });
  if (s.y) window.scrollTo(0, s.y);
  window.addEventListener('pagehide', function () { save(); });
  if (!live || !btn) return;
  var paused = !!s.paused;
  function show() {
    btn.hidden = false; btn.className = 'live' + (paused ? ' off' : '');
    btn.lastChild.textContent = paused ? 'Paused \\u2013 click to update' : 'Live \\u2013 updates every 10 s';
  }
  show();
  btn.onclick = function () { paused = !paused; save({paused: paused}); show(); if (!paused) location.reload(); };
  setInterval(function () { if (!paused) { save(); location.reload(); } }, 10000);
})();"""

# TO DO BY HAND.html remembers the boxes you ticked.
TODO_JS = """(function () {
  var K = 'cerebro-todo:' + location.pathname, done = {};
  try { done = JSON.parse(localStorage.getItem(K) || '{}'); } catch (e) {}
  document.querySelectorAll('.todo input[data-k]').forEach(function (box) {
    var k = box.getAttribute('data-k'), li = box.closest('li');
    box.checked = !!done[k]; li.classList.toggle('done', box.checked);
    box.onchange = function () {
      done[k] = box.checked ? 1 : 0; li.classList.toggle('done', box.checked);
      try { localStorage.setItem(K, JSON.stringify(done)); } catch (e) {}
    };
  });
})();"""


# Traffic that never carries a page's content: video and audio that keep streaming, live
# connections, beacons, and analytics, advertising and chat services. Waiting for a page to
# finish loading doesn't wait for these, or a looping video would hold every page up 15 s.
BACKGROUND_TYPES = {"media", "websocket", "eventsource", "ping", "manifest"}
BACKGROUND_HOSTS = re.compile(
    r"(^|\.)(google-analytics\.com|analytics\.google\.com|googletagmanager\.com|doubleclick\.net|"
    r"googlesyndication\.com|googleadservices\.com|connect\.facebook\.net|hotjar\.(com|io)|clarity\.ms|"
    r"segment\.(io|com)|mixpanel\.com|amplitude\.com|heapanalytics\.com|fullstory\.com|nr-data\.net|"
    r"sentry\.io|browser-intake-datadoghq\.(com|eu)|intercom\.io|intercomcdn\.com|driftt?\.com|"
    r"zdassets\.com|hs-analytics\.net|hs-banner\.com|hsadspixel\.net|bat\.bing\.com|ads-twitter\.com|"
    r"ads\.linkedin\.com|snap\.licdn\.com|ct\.pinterest\.com|quantserve\.com|scorecardresearch\.com|"
    r"crazyegg\.com|mouseflow\.com|smartlook\.(com|cloud)|lr-ingest\.(io|com)|pendo\.io|"
    r"cookielaw\.org|onetrust\.com|plausible\.io|stats\.wp\.com|pixel\.wp\.com)$", re.I)


# The same hosts as a whole address (for the browser, which leaves them out).
TRACKER_URL = re.compile(r"^https?://([^/?#]*\.)?" + BACKGROUND_HOSTS.pattern[len(r"(^|\.)"):-1]
                         + r"(:\d+)?(/|$)", re.I)


def background_request(r):
    """True for a request that never carries the site's content (see above)."""
    try:
        if r.resource_type in BACKGROUND_TYPES:
            return True
        u = urlparse(r.url)
        return (os.path.splitext(u.path.lower())[1] in SEGMENT_EXT
                or bool(BACKGROUND_HOSTS.search(u.hostname or "")))
    except Exception:  # noqa: BLE001
        return False


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #

LOG_FILE = None


def set_log_file(path):
    """Everything shown in the window also goes into this file (to send when asking for help)."""
    global LOG_FILE
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        LOG_FILE = Path(path)
    except OSError:
        LOG_FILE = None


def log(msg, screen=True):
    """A message in the window (above the progress line) and in log.txt. With screen=False
    it goes only into log.txt, because the window shows the same thing as a card."""
    STOP.check()
    hms = time.strftime("%H:%M:%S")
    line = f"{hms} {msg}"
    shown = [line]
    if LOOK.on:
        try:
            shown = LOOK.line(hms, msg)
        except Exception:  # noqa: BLE001
            shown = [line]
    with STATUS.lock:
        STATUS.clear()
        for text in shown if screen else []:
            try:
                print(text, flush=True)
            except UnicodeEncodeError:
                print(text.encode("ascii", "replace").decode(), flush=True)
        if STATUS.tty and STATUS.text:
            sys.stdout.write(STATUS.text)
            sys.stdout.flush()
        if LOG_FILE:
            try:
                with open(LOG_FILE, "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%d')} {line}\n")
            except OSError:
                pass


def log_error(e):
    """The full technical details of an error, into the log file only."""
    if LOG_FILE:
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} ERROR DETAILS:\n")
                f.write("".join(traceback.format_exception(type(e), e, e.__traceback__)) + "\n")
        except OSError:
            pass


def safe_name(text, limit=80):
    text = unquote(text or "").strip()
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    text = text[:limit].rstrip(" .") or "untitled"
    if WIN_RESERVED.match(text):
        text = "_" + text
    return text


def short_hash(s, n=8):
    return hashlib.sha1(s.encode("utf-8", "ignore")).hexdigest()[:n]


def strip_frag(u):
    return urldefrag(u or "")[0]


WRAPPED_FILE = re.compile(r"/[\w.-]*(?:download|getfile|get-file|fetchfile|fetch-file)[\w.-]*\.(?:php|aspx?|jsp|cgi)$", re.I)
WRAP_PARAMS = ("file", "url", "f", "path", "src", "download", "u")


def unwrap_download(url):
    """A download script that names the real file in its address ('file-download.php?file=
    https://site/x.pdf'): the file itself - its real name, and no script in between."""
    try:
        p = urlparse(url or "")
        if not WRAPPED_FILE.search(p.path or ""):
            return url
        for k, v in parse_qsl(p.query, keep_blank_values=False):
            v = v.strip()
            if k.lower() not in WRAP_PARAMS or not v:
                continue
            if v.startswith("/") and not v.startswith("//"):
                v = f"{p.scheme}://{p.netloc}{v}"
            if re.match(r"https?://", v, re.I) and kind_of(v) in ("documents", "images", "videos", "audio"):
                return v
    except ValueError:
        pass
    return url


def normalize(url):
    try:
        url, _ = urldefrag((url or "").strip())
        url = unwrap_download(url)
        p = urlparse(url)
        if p.scheme not in ("http", "https") or not p.netloc:
            return None
        q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
             if not TRACKING_PARAMS.match(k)]
        q.sort()
        path = p.path or "/"
        if len(path) > 1 and path.endswith("/"):
            path = path[:-1]
        return p._replace(netloc=p.netloc.lower(), path=path, query=urlencode(q)).geturl()
    except ValueError:
        return None


def file_key(url):
    """The same file even when its link's temporary signature changes (S3, Google, Azure)."""
    if not url:
        return url
    p = urlparse(url)
    q = parse_qsl(p.query, keep_blank_values=True)
    if {k.lower() for k, _ in q} & SIGNATURE_NAMES:
        q = [(k, v) for k, v in q if not SIGNING_PARAM.match(k)]
        return p._replace(query=urlencode(q)).geturl()
    return url


TOKEN_PART = re.compile(r"(token|expires?|exp|hdnts|hmac|sig|signature|policy|acl|auth|validfrom|validto)[=_~:]", re.I)


def stream_key(url):
    """The same streamed video (.m3u8 / .mpd), even when its link's token changes on every visit."""
    p = urlparse(url or "")
    parts = [x for x in p.path.split("/") if x and not TOKEN_PART.search(x)]
    return "stream:" + p.netloc.lower() + "/" + "/".join(parts)


def place_in_players(txt, rels, captions=None):
    """Saved stream videos go into the page's own players (a <video> that played a stream,
    which offline has nothing to play). What doesn't fit is returned, for the box below."""
    rels = list(rels)

    def rep(m):
        attrs, inner = m.group(1), m.group(2)
        if not rels or "data-cerebro-video" in attrs:
            return m.group(0)
        srcs = re.findall(r'\ssrc="([^"]*)"', attrs, re.I) + re.findall(r'<source\b[^>]*\ssrc="([^"]*)"', inner, re.I)
        if [x for x in srcs if x.strip() and not x.startswith("blob:") and ext_of(x) not in STREAM_EXT]:
            return m.group(0)                    # it plays a saved file already
        keep = "".join(" " + x.group(0).strip() for x in re.finditer(r'\s(?:class|poster|title|aria-label)="[^"]*"', attrs, re.I))
        r = rels.pop(0)
        return (f'<video{keep} controls preload="metadata" playsinline src="{r}" data-cerebro-video="stream" '
                'style="display:block;position:relative;z-index:2147483000;width:100%;max-width:100%;height:auto;'
                'aspect-ratio:16/9;background:#000;border-radius:8px">' + (captions or {}).get(r, "") + '</video>')
    before = len(rels)
    txt = re.sub(r"<video\b([^>]*)>(.*?)</video>", rep, txt, flags=re.I | re.S)
    if len(rels) < before and "data-cerebro-players" not in txt:
        # the players' own buttons and loading layers do nothing offline: out of the way
        txt = txt.replace("</head>", PLAYER_LAYERS_CSS + "</head>", 1) if "</head>" in txt else PLAYER_LAYERS_CSS + txt
    return txt, rels


PLAYER_LAYERS_CSS = ('<style data-cerebro-players>.vjs-big-play-button,.vjs-poster,.vjs-loading-spinner,'
                     '.vjs-control-bar,.vjs-text-track-display,.vjs-error-display,.vjs-modal-dialog,.plyr__poster,'
                     '.plyr__controls,.plyr__control--overlaid,.jw-controls,.jw-preview,.jw-display,.jw-captions,'
                     '.mejs__overlay,.mejs__controls,.fp-ui,.fp-player>.fp-poster{display:none!important}</style>')


def ext_of(url):
    path = urlparse(url).path.lower()
    if path.endswith(".aac.ts"):
        return ".aac.ts"
    return os.path.splitext(path)[1]


def kind_of(url, content_type=""):
    ct = (content_type or "").split(";")[0].strip().lower()
    e = ext_of(url)
    if e in DESIGN_EXT or ct in ("text/css", "text/javascript", "application/javascript") \
            or ct.startswith("font/") or "font-" in ct:
        return None     # page design: handled by the offline copy, not a content file
    if "mpegurl" in ct or "dash+xml" in ct or e in STREAM_EXT:
        return "stream"
    if ct.startswith("video/") or e in VID_EXT:
        return "videos"
    if ct.startswith("audio/") or e in AUD_EXT:
        return "audio"
    if ct.startswith("image/") or e in IMG_EXT:
        return "images"
    if e in DOC_EXT or any(t in ct for t in (
            "pdf", "presentation", "powerpoint", "msword", "wordprocessing",
            "spreadsheet", "excel", "zip", "octet-stream", "epub", "text/csv", "text/calendar",
            "text/vcard", "text/rtf", "model/", "compressed", "x-tar", "x-rar", "x-7z", "x-bzip",
            "x-xz", "msdownload", "diskimage", "x-iso9660", "java-archive", "android.package")):
        return "documents"
    if ct.startswith("application/vnd.") and not re.search(r"[+.](json|xml)\b|api", ct):
        return "documents"            # every other office / vendor file format
    return None


def is_player(url):
    try:
        return bool(PLAYER_HOSTS.search(urlparse(url or "").netloc or ""))
    except ValueError:
        return False


def video_id(url):
    """The id of a Vimeo / YouTube / Wistia / Loom ... video, from any of its links."""
    try:
        u = urlparse(url or "")
    except ValueError:
        return ""
    host, path, q = (u.netloc or "").lower(), u.path or "", parse_qs(u.query or "")
    if "youtu" in host:
        if q.get("v"):
            return q["v"][0]
        m = re.search(r"/(?:embed|shorts|live|v)/([\w-]{6,})", path) or re.search(r"^/([\w-]{6,})$", path)
        return m.group(1) if m else ""
    if "vimeo" in host:
        m = re.search(r"/(\d{5,})", path)
        return m.group(1) if m else ""
    m = re.findall(r"/(?:medias|iframe|embed|share|video|videos|v)/([\w-]{5,})", path)
    m = [x for x in m if x not in ("iframe", "embed", "video", "videos", "medias", "share")]
    if m:
        return m[-1]
    m = re.search(r"/medias/([\w-]{5,})", path)       # Wistia's own script: /embed/medias/<id>.jsonp
    if m:
        return m.group(1)
    bits = [b for b in path.split("/") if b]
    last = re.sub(r"\.(jsonp?|js|html?)$", "", bits[-1]) if bits else ""
    # a bare player address (".../embed/iframe", as a page's script holds it before adding the id) has no video
    return "" if last.lower() in ("iframe", "embed", "video", "videos", "medias", "share", "player", "watch", "v",
                                  "plugin", "playlist") else last


def _plain(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def sha1_file(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def img_diff(a, b):
    """Share of the picture that changed between two screenshots (0 = identical)."""
    if a == b:
        return 0.0
    if Image is None:
        return 1.0
    try:
        ia = Image.open(io.BytesIO(a)).convert("L").resize((160, 100))
        ib = Image.open(io.BytesIO(b)).convert("L").resize((160, 100))
        diff = ImageChops.difference(ia, ib).point(lambda v: 255 if v > 24 else 0)
        return diff.histogram()[255] / 16000.0
    except Exception:  # noqa: BLE001
        return 1.0


# --------------------------------------------------------------------------- #
# The agent
# --------------------------------------------------------------------------- #


# What the mapping step knows. A folder mapped by an older version is mapped again (2: section
# buttons, Print buttons, arrow buttons, 'Get started' presentations and interactive elements).
MAPPER = 2
RUN_KEY = uuid.uuid4().hex          # --limit-period run: this start of the program, until it closes


class SkipFile(Exception):
    """A file deliberately left out (e.g. a tiny image)."""


# Clickable things the agent never tries while exploring a page: the shared list, and what leads
# nowhere (other steps deal with those).
EXPLORE_SKIP = NeverPress(
    r"delete|remove|\bbuy\b|\bpay\b|purchase|unenrol|submit|assign|\brate\b|\bcopy\b|report|print|\bclose\b|dismiss|"
    r"accept|agree|decline|cookie|consent|\bchat\b|\bbegin\b|answer|clear|undo|archive|\bcart\b")

DOC_CATS = ["PDF", "Word", "PowerPoint", "Excel", "ZIP packs", "Other documents"]
SLIDES_CAT = "Presentations"
VIDEO_CAT = "Videos (the site's own)"
CATEGORY_ORDER = DOC_CATS + [SLIDES_CAT, VIDEO_CAT, "Audio", "Images"]
DOC_TYPES = [("PDF", {".pdf"}), ("Word", {".doc", ".docx", ".dotx", ".odt", ".rtf"}),
             ("PowerPoint", {".ppt", ".pptx", ".pps", ".ppsx", ".key", ".odp"}),
             ("Excel", {".xls", ".xlsx", ".csv", ".ods"}),
             ("ZIP packs", {".zip", ".rar", ".7z", ".tar", ".gz"})]
HOW_WORDS = {"link": "link on the page", "page": "on the page",
             "network": "loaded by the page (Inspect > Network)",
             "data": "in the page's data (Inspect > Network)", "button": "download button",
             "button-link": "download button", "page-download": "link that starts a download",
             "slides": "presentation (stepped through slide by slide)"}
STATIC_FILE_EXT = DOC_EXT | VID_EXT | AUD_EXT        # plain files a link can point straight at


def category(it):
    k = it.get("kind")
    if k == "slides":
        return SLIDES_CAT
    if k == "images":
        return "Images"
    if k in ("videos", "stream"):
        return VIDEO_CAT
    if k == "audio":
        return "Audio"
    src = it.get("path") or it.get("name") or urlparse(it.get("url") or "").path or it.get("label") or ""
    e = os.path.splitext(src.lower())[1]
    if not e and it.get("url"):
        m = re.search(r"[?&](?:format|type|ext|filetype)=(\w{2,5})\b", it["url"], re.I)
        e = "." + m.group(1).lower() if m else ""
    if not e:
        lab = (it.get("label") or "").lower()
        for label, words in (("PDF", r"\bpdf\b"), ("Word", r"\bword\b|\bdocx?\b"),
                             ("PowerPoint", r"powerpoint|\bpptx?\b|slides"),
                             ("Excel", r"excel|\bxlsx?\b"), ("ZIP packs", r"\bzip\b|\bpack\b")):
            if re.search(words, lab):
                return label
    for label, exts in DOC_TYPES:
        if e in exts:
            return label
    return "Other documents"


def video_box(rels):
    vids = "".join(f'<video controls src="{r}" style="width:100%;max-height:70vh;margin-bottom:16px;'
                   f'background:#000"></video>' for r in rels)
    return ('<section data-sg-videos style="max-width:1000px;margin:32px auto;padding:16px;'
            'font-family:system-ui,sans-serif;border-top:2px solid #ddd"><h2 style="font-size:18px;'
            'margin:0 0 12px">Videos on this page (saved copy)</h2>' + vids + '</section>')

class NoFileButton(Exception):
    """A button that gives no file: it opens a section or plays a video."""


class SignInAgain(Exception):
    """The site logged us out and needs a person to sign in (a code, a captcha ...)."""


# The username and password: kept in memory only while the agent runs (so it can sign in
# again by itself in the night), never written to a file.
CREDS = {}


def holds_password(body):
    """Does what the browser sent hold a password (a password field, or yours, however written)?"""
    if PASSWORD_FIELD.search(body) or PASSWORD_FIELD.search(unquote(body)):
        return True
    for pw in {CREDS.get("pw"), os.environ.get("SITE_PASS")} - {None, ""}:
        if any(w in body for w in (pw, quote(pw), quote(pw, safe=""), quote_plus(pw), json.dumps(pw)[1:-1])):
            return True
    return False


def _enter(prompt):
    """Wait for Enter. With no keyboard at all (started by a scheduler), carry on."""
    try:
        input(prompt)
    except EOFError:
        print()


# Addresses of a sign-in step: the form, a 2-step code, a check, another site's sign-in.
AUTH_FLOW_PATH = re.compile(
    r"(^|/)(login|log-in|log_in|signin|sign-in|sign_in|logon|auth|authenticate|authorize|oauth2?|sso|saml|"
    r"wp-login\.php|2fa|mfa|otp|verify|verification|two-factor|2-step|challenge|identifier|"
    r"users?/sign_in|account/login|session/new|sessions/new)(/|$|\?|\.)", re.I)


def enter_pressed():
    """Was Enter pressed in this window? Looks without waiting, and leaves nothing behind that
    could swallow the next answer you type."""
    try:
        if os.name == "nt":
            import msvcrt
            hit = False
            while msvcrt.kbhit():
                if msvcrt.getwch() in ("\r", "\n"):
                    hit = True
            return hit
        if not sys.stdin or not sys.stdin.isatty():
            return False
        import select
        ready, _, _ = select.select([sys.stdin], [], [], 0)
        if ready:
            sys.stdin.readline()
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def keep_awake():
    """Stop the computer from going to sleep while the agent works (the screen may still go off)."""
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)   # continuous + system
            return True
        if sys.platform == "darwin":
            subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


NET_HINTS = [
    (r"ERR_NAME_NOT_RESOLVED|getaddrinfo|Name or service not known",
     "the website address can't be found - check it's typed right and that the internet works"),
    (r"ERR_INTERNET_DISCONNECTED|ERR_NETWORK_CHANGED|ERR_NETWORK_IO_SUSPENDED|ERR_ADDRESS_UNREACHABLE",
     "the internet connection dropped"),
    (r"ERR_CONNECTION_(REFUSED|RESET|CLOSED|TIMED_OUT)|ERR_TIMED_OUT|Timeout \d+ms exceeded",
     "the site didn't answer in time"),
    (r"ERR_SSL_PROTOCOL_ERROR|ERR_CERT_",
     "the site's secure connection didn't work - check whether its address starts with http:// or https://"),
    (r"Target page, context or browser has been closed|browser has been closed|has been disconnected",
     "the browser window closed or crashed"),
]


def plain_error(e):
    """An error in plain words."""
    msg = str(e) or e.__class__.__name__
    for rx, words in NET_HINTS:
        if re.search(rx, msg, re.I):
            return words
    return msg.splitlines()[0][:200]


# Errors that pass: the connection dropped or the site was busy for a moment. Those are tried
# again (after the internet is back), never given up on after one go.
TRANSIENT = re.compile(
    r"ERR_INTERNET_DISCONNECTED|ERR_NETWORK_CHANGED|ERR_NETWORK_IO_SUSPENDED|ERR_ADDRESS_UNREACHABLE|"
    r"ERR_NAME_NOT_RESOLVED|ERR_NAME_RESOLUTION_FAILED|ERR_CONNECTION_(REFUSED|RESET|CLOSED|ABORTED|FAILED|"
    r"TIMED_OUT)|ERR_TIMED_OUT|ERR_EMPTY_RESPONSE|ERR_PROXY_CONNECTION_FAILED|ERR_TUNNEL_CONNECTION_FAILED|"
    r"ERR_HTTP2_PROTOCOL_ERROR|ERR_QUIC_PROTOCOL_ERROR|ERR_SOCKET_NOT_CONNECTED|ERR_NETWORK_ACCESS_DENIED|"
    r"ERR_INCOMPLETE_CHUNKED_ENCODING|ERR_CONTENT_LENGTH_MISMATCH|Timeout \d+ms exceeded|timed? ?out|"
    r"Connection (aborted|reset|refused|broken)|RemoteDisconnected|ConnectionError|ChunkedEncodingError|"
    r"IncompleteRead|ProtocolError|Max retries exceeded|NewConnectionError|name resolution|"
    r"Network is unreachable|No route to host|Broken ?pipe|EOF occurred|cut off|"
    r"HTTP (5\d\d|429|408|425)\b", re.I)


def is_transient(e):
    return bool(TRANSIENT.search(f"{e.__class__.__name__}: {e}"))


class Net:
    """The internet connection. When it drops, every agent waits here until it is back,
    then carries on with the page or file it was on - nothing is skipped because of it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.up = threading.Event()
        self.up.set()
        self.probe = None
        self.drops = 0
        self.pause_until = 0.0          # the site asked everyone to slow down (HTTP 429)

    @staticmethod
    def reachable(url):
        try:
            requests.head(url, timeout=8, allow_redirects=False, headers={"User-Agent": "Mozilla/5.0"})
            return True                  # any answer at all: the connection works
        except requests.RequestException:
            return False

    def wait(self):
        """After an error that may be the connection: if the site can't be reached, wait
        (checking now and then) until it can. Returns at once when it can."""
        if not self.up.is_set():
            while not self.up.wait(1.0):
                STOP.check()
            return
        with self.lock:
            if not self.up.is_set() or not self.probe or self.reachable(self.probe):
                return
            self.up.clear()
        self.drops += 1
        since = time.monotonic()
        log("The internet connection dropped. Every agent waits for it to come back - nothing is skipped.")
        pause = 2.0
        try:
            while not self.reachable(self.probe):
                waited = how_long(time.monotonic() - since) if time.monotonic() - since >= 60 else \
                    f"{int(time.monotonic() - since)} s"
                STATUS.show(f"  {LOOK.paint(chr(0x25cf), WAIT)} Waiting for the internet to come back"
                            f"{LOOK.paint('   gone for ' + waited, dim=True)}" if LOOK.on
                            else f"WAITING for the internet to come back (gone for {waited})")
                end = time.monotonic() + pause
                while time.monotonic() < end:
                    STOP.check()
                    time.sleep(0.25)
                pause = min(pause * 1.5, 15.0)
        finally:
            self.up.set()
            STATUS.done()                    # the 'waiting' line goes; the progress line comes back
        gone = time.monotonic() - since
        log(f"The internet is back (it was gone for {int(gone)} s). Carrying on." if gone < 60 else
            f"The internet is back (it was gone for {how_long(gone)}). Carrying on.")

    def slow_down(self, seconds):
        self.pause_until = max(self.pause_until, time.monotonic() + seconds)

    def ready(self):
        """Before each request: wait while the connection is down or the site asked to slow down."""
        DISK.ready()
        while not self.up.wait(1.0):
            STOP.check()
        while time.monotonic() < self.pause_until:
            STOP.check()
            time.sleep(0.25)


NET = Net()


class Disk:
    """Free space on the drives CEREBRO writes to - the website folder's, and the one the browser
    keeps its own files on. When one runs low, every agent waits and says so, and carries on by
    itself once space is freed, instead of failing file after file."""

    def __init__(self):
        self.drives, self.ok, self.lock, self.next = [], threading.Event(), threading.Lock(), 0.0
        self.ok.set()

    def watch(self, *drives):
        """(folder, bytes it must keep free) pairs."""
        self.drives = [(Path(p), need) for p, need in drives]

    def low(self):
        for p, need in self.drives:
            try:
                free = shutil.disk_usage(p).free
            except OSError:
                continue
            if free < need:
                return p, free, need
        return None

    def ready(self):
        while not self.ok.wait(1.0):
            STOP.check()
        if not self.drives or time.monotonic() < self.next:
            return
        with self.lock:
            if time.monotonic() < self.next:
                return
            hit = self.low()
            self.next = time.monotonic() + 10
            if not hit:
                return
            self.ok.clear()
        p, free, need = hit
        where = p.anchor or str(p)
        log(f"The drive {where} is almost full: {free / 1e9:.1f} GB free, CEREBRO keeps at least "
            f"{need / 1e9:.0f} GB free there. Every agent waits - free some space on {where} (empty the "
            "Recycle Bin, move big files) and it carries on by itself. Nothing is skipped.")
        try:
            while True:
                STATUS.show(f"WAITING for space on {where} ({free / 1e9:.1f} GB free)")
                end = time.monotonic() + 15
                while time.monotonic() < end:
                    STOP.check()
                    time.sleep(0.25)
                hit = self.low()
                if not hit:
                    break
                p, free, need = hit
                where = p.anchor or str(p)
        finally:
            STATUS.done()
            self.ok.set()
        log("There is space again. Carrying on.")


DISK = Disk()


class _Quiet:
    """yt-dlp's messages go to the log file only."""

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        if LOG_FILE:
            try:
                with open(LOG_FILE, "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}   (video downloader) {msg}\n")
            except OSError:
                pass


class SourceLinks(HTMLParser):
    """What a page's source code points at: links (with their words), videos, audio, frames
    and files. The same shape the browser's own look at the page gives."""

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.found = {"links": [], "images": [], "videos": [], "audio": [], "frames": [], "files": []}
        self.open_link = None

    def url(self, v):
        v = (v or "").strip()
        if not v or v[0] == "#" or re.match(r"^(javascript|mailto|tel|sms|data|blob|about):", v, re.I):
            return None
        try:
            u = urljoin(self.base, v)
        except ValueError:
            return None
        return u if u.lower().startswith(("http://", "https://")) else None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "base" and a.get("href"):
            self.base = urljoin(self.base, a["href"])
        elif tag in ("a", "area"):
            u = self.url(a.get("href"))
            if u:
                self.open_link = [u, a.get("title") or a.get("aria-label") or "", "download" in a]
                self.found["links"].append(self.open_link)
        elif tag in ("video", "audio", "source", "track"):
            u = self.url(a.get("src") or a.get("data-src"))
            if u:
                k = kind_of(u)
                if re.search(r"\.(vtt|srt)(\?|$)", u, re.I):
                    self.found["files"].append(u)
                elif k in ("videos", "stream") or tag == "video":
                    self.found["videos"].append(u)
                elif k == "audio" or tag == "audio":
                    self.found["audio"].append(u)
        elif tag in ("iframe", "frame", "embed"):
            u = self.url(a.get("src"))
            if u:
                self.found["frames"].append([u, a.get("title") or ""])
        elif tag == "object":
            u = self.url(a.get("data"))
            if u:
                self.found["frames"].append([u, a.get("title") or ""])
        for k in ("data-href", "data-url", "data-link", "data-file", "data-download"):
            v = a.get(k)
            if v and re.search(r"[/.]", v):
                u = self.url(v)
                if u:
                    self.found["links"].append([u, "", False])

    def handle_data(self, data):
        if self.open_link is not None and len(self.open_link[1]) < 200:
            self.open_link[1] = (self.open_link[1] + " " + data).strip()[:200]

    def handle_endtag(self, tag):
        if tag in ("a", "area"):
            self.open_link = None


class SafeDict(dict):
    """A dict several agents can read while others add to it: reading it takes a copy."""

    def values(self):
        return list(dict.values(self))

    def items(self):
        return list(dict.items(self))

    def keys(self):
        return list(dict.keys(self))

    def __iter__(self):
        return iter(list(dict.keys(self)))


class _Agent(threading.local):
    """What one agent (one browser) is busy with right now: its page's network traffic, the
    downloads and dialogs it sees, the button it is pressing. Each agent has its own."""

    def __init__(self):
        self.responses, self.harvested, self.page_rows, self.page_seen = [], 0, [], set()
        self.page_src_saved, self.drop, self.click_mark = False, [], 0
        self.hls_children = set()                  # quality versions of a stream: saved once, as the best
        self.pending_dl, self.dialog_msgs, self.intercepted = [], [], []
        self.guard_page, self.guard_strict, self.current_page = "", False, None
        self.gate_ctx, self.gate_after, self.gate_look, self.gate_take = None, set(), False, False
        self.gate_held, self.gate_said, self.own_posts, self.gate_signing = [], ("", None), [], ""


def default_agents():
    """How many agents (browsers) work side by side unless you say: about one for every two
    processor cores, between 2 and 6."""
    return max(2, min(6, (os.cpu_count() or 2) // 2))


def private_dir():
    """A folder only you can open, outside the backup: the login is kept here, never in the
    folder you share. (CEREBRO_PRIVATE_DIR moves it, e.g. for tests.)"""
    if os.environ.get("CEREBRO_PRIVATE_DIR"):
        return Path(os.environ["CEREBRO_PRIVATE_DIR"])
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "CEREBRO"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "CEREBRO"
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "cerebro"


def how_long(seconds):
    seconds = max(0, int(seconds))
    h, m = divmod(seconds // 60, 60)
    return f"{h} h {m} min" if h else f"{max(m, 1)} min"


def time_left(seconds):
    """about 4 min left"""
    return "less than a minute left" if seconds < 60 else f"about {how_long(seconds + 30)} left"


def took_so_far(start):
    """12 min so far"""
    s = time.monotonic() - (start or time.monotonic())
    return f"{int(s)} s so far" if s < 60 else f"{how_long(s)} so far"


class BrowserGone(Exception):
    """The browser window closed or crashed: start it again and carry on from there."""


# Tests only: a stand-in for Wistia's servers (e.g. http://127.0.0.1:8765/wistia).
WISTIA_HOST = os.environ.get("CEREBRO_WISTIA_HOST", "").rstrip("/")


def is_wistia(url):
    try:
        host = (urlparse(url or "").netloc or "").lower()
    except ValueError:
        return False
    return bool(re.search(r"(^|\.)(wistia\.(com|net)|wi\.st)$", host)) or bool(WISTIA_HOST and (url or "").startswith(WISTIA_HOST))


def wistia_media_in(text):
    """Wistia's description of its videos wherever the player put it: the JSON it fetches
    (/embed/medias/<id>.json, or .jsonp) or the page its iframe loads (W.iframeInit({...})).
    Returns {video id: {"title", "assets": [{url, type, width, height, size, container}]}}."""
    found = {}

    def walk(o, depth=0):
        if depth > 12:
            return
        if isinstance(o, dict):
            hid = o.get("hashedId") or o.get("hashed_id")
            if hid and isinstance(o.get("assets"), list):
                keep = []
                for a in o["assets"]:
                    if isinstance(a, dict) and a.get("url"):
                        keep.append({k: a.get(k) for k in ("url", "type", "width", "height", "size", "container", "ext")})
                found[str(hid)] = {"title": o.get("name") or "", "assets": keep[:40]}
            for v in o.values():
                walk(v, depth + 1)
        elif isinstance(o, list):
            for v in o:
                walk(v, depth + 1)
    s = (text or "").strip()
    try:
        walk(json.loads(s))
        return found
    except ValueError:
        pass
    dec = json.JSONDecoder()
    for m in re.finditer(r"iframeInit\(|\"media\"\s*:|wistiajsonp[^=]{0,200}=\s*", s):
        i = s.find("{", m.end())
        if i < 0:
            continue
        try:
            o, _ = dec.raw_decode(s, i)
        except ValueError:
            continue
        walk(o)
    return found


def wistia_pick(assets, max_h=None):
    """The video file to keep: an .mp4 at the best size up to max_h (Wistia's own renditions first,
    the uploaded original only when it is an .mp4 too)."""
    made, orig = [], []
    for a in assets or []:
        if not isinstance(a, dict) or not a.get("url"):
            continue
        t = (a.get("type") or "").lower()
        cont = (a.get("container") or a.get("ext") or "").lower()
        if re.search(r"still|storyboard|image|hls|audio|caption", t):
            continue
        if t == "original":
            if cont in ("mp4", "m4v") or a["url"].split("?")[0].lower().endswith(".mp4"):
                orig.append(a)
        elif t.endswith("mp4_video") or t in ("iphone_video", "mp4_video") or cont in ("mp4", "m4v"):
            made.append(a)
    good = made or orig
    if not good:
        return None
    fit = [a for a in good if not max_h or (a.get("height") or 0) <= max_h] or good
    return max(fit, key=lambda a: (a.get("height") or 0, a.get("size") or 0))


# The offline copy's service worker: answers a saved presentation's requests (its page, scripts,
# styles, fonts, data, pictures, sounds) from the files saved while CEREBRO went through it, so the
# real presentation runs - animations and all - with no internet. Only when the copy is served
# (the 'Open website offline' launchers); opened as plain files, the picture viewer is shown.
CB_REPLAY_SW_JS = r"""/* CEREBRO: plays saved presentations offline */
const LIST = '/__cb_replay_list', M = new Map(), DECK = new Set();
let loaded = null;
async function listGet() { const c = await caches.open('cb-replay'); const r = await c.match(LIST); return r ? r.json() : []; }
async function listPut(l) { const c = await caches.open('cb-replay'); await c.put(LIST, new Response(JSON.stringify(l))); }
async function add(u) {
  if (M.has(u)) return;
  try { const r = await fetch(u, {cache: 'no-store'}); if (r.ok) M.set(u, await r.json()); } catch (e) {}
}
function ready() { if (!loaded) loaded = listGet().then(l => Promise.all(l.map(add))); return loaded; }
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('message', e => {
  const u = e.data && e.data.cbManifest;
  if (!u) return;
  e.waitUntil((async () => {
    await ready(); await add(u);
    const l = await listGet(); if (!l.includes(u)) { l.push(u); await listPut(l); }
    if (e.source) e.source.postMessage({cbReady: u});
  })());
});
const bare = u => u.split('#')[0], noq = u => bare(u).split('?')[0];
function find(url, alias) {
  const u = bare(url);
  for (const d of M.values()) if (d.files[u]) return [d, d.files[u]];
  for (const d of M.values()) if (d.noq[noq(u)]) return [d, d.noq[noq(u)]];
  const me = self.location.origin;
  if (alias && u.startsWith(me + '/')) {             /* the presentation's own address, served here */
    const rest = u.slice(me.length);
    for (const d of M.values()) {
      const a = d.origin + rest;
      if (d.files[a]) return [d, d.files[a]];
      if (d.noq[noq(a)]) return [d, d.noq[noq(a)]];
    }
  }
  return null;
}
function isStart(url) {
  const u = bare(url), me = self.location.origin;
  for (const d of M.values()) if (u === me + d.path || noq(u) === me + noq(d.path)) return true;
  return false;
}
self.addEventListener('fetch', e => {
  const req = e.request, url = req.url, me = self.location.origin;
  if (url.startsWith(me + '/__cb_replay')) return;
  e.respondWith((async () => {
    await ready();
    const nav = req.mode === 'navigate';
    const alias = DECK.has(e.clientId) || (nav && isStart(url));
    const hit = (req.method === 'GET' || req.method === 'HEAD') ? find(url, alias) : null;
    if (hit) {
      const [d, f] = hit;
      const r = await fetch(f[0]);
      let body = await r.arrayBuffer();
      const ct = f[1] || 'application/octet-stream';
      if (nav && /html/.test(ct)) {                      /* the presentation's page: it shows here */
        if (e.resultingClientId) DECK.add(e.resultingClientId);
        let t = new TextDecoder().decode(body);
        const watch = '<script>setTimeout(function(){if(!/Page \\d+ of \\d+/i.test((document.body&&document.body.textContent)||""))' +
          'location.replace(' + JSON.stringify(d.view + '?pictures') + ');},15000);<\/script>';
        const at = t.search(/<head[^>]*>/i);
        t = at >= 0 ? t.replace(/<head[^>]*>/i, m => m + watch) : watch + t;
        body = new TextEncoder().encode(t);
      }
      return new Response(body, {status: 200, headers: {'Content-Type': ct, 'Access-Control-Allow-Origin': '*'}});
    }
    if (url.startsWith(me + '/')) return fetch(req);
    if (DECK.has(e.clientId)) {                           /* something it never asked for while saved */
      try { return await fetch(req); } catch (x) { return new Response('', {status: 504}); }
    }
    return fetch(req);
  })());
});
"""


class FrameView:
    """A presentation shown inside the lesson page, worked like a window of its own: what it shows
    and its buttons come from its frame; the mouse, the keyboard and the pictures from the page."""

    def __init__(self, page, frame):
        self.page, self.frame = page, frame

    def evaluate(self, *a, **k):
        return self.frame.evaluate(*a, **k)

    def locator(self, *a, **k):
        return self.frame.locator(*a, **k)

    @property
    def mouse(self):
        return self.page.mouse

    @property
    def keyboard(self):
        return self.page.keyboard

    def screenshot(self, **k):
        return self.page.screenshot(**k)

    def wait_for_timeout(self, ms):
        return self.page.wait_for_timeout(ms)


class NotAFile(Exception):
    """What came back is a web page (or nothing), not the file."""


class NotPressed(Exception):
    """A button that is left alone: it would change something, or nobody can tell what it does."""


class NeedBrowser(Exception):
    """The file couldn't be fetched straight over the connection: a browser has to get it."""


# Added to offline pages: cards / 'Read more' buttons open the offline copy of their page.
NAV_SCRIPT = (
    "<script data-sg-nav>window.__sgNav=__MAP__;document.addEventListener('click',function(e){"
    "var t=e.target.closest&&e.target.closest('[data-sg-e]');if(!t)return;"
    "var f=window.__sgNav[t.getAttribute('data-sg-e')];if(f){e.preventDefault();"
    "e.stopPropagation();location.href=f;}},true);</script>")


# Added to offline pages: the presentation's own buttons ('Get started', full screen) open its slide viewer.
DECK_SCRIPT = (
    "<script data-sg-deckjs=\"__K__\">document.addEventListener('click',function(e){"
    "var t=e.target.closest&&e.target.closest('[data-sg-deck]');if(!t)return;"
    "var k='__K__';if(k!=='*'&&t.getAttribute('data-sg-deck')!==k)return;"
    "e.preventDefault();e.stopPropagation();location.href='__VIEWER__';},true);</script>")


# Every downloaded file goes into Files/<type>/<its page's place on the site>/.
TYPE_FOLDERS = ["PDF", "Microsoft documents", "Slides", "Videos", "ZIP files", "Images", "Audio", "Other"]
SLIDE_EXT = {".ppt", ".pptx", ".pps", ".ppsx", ".pot", ".potx", ".odp", ".key", ".pptm", ".ppsm", ".potm",
             ".otp", ".fodp"}
MSDOC_EXT = {".doc", ".docx", ".dot", ".dotx", ".docm", ".rtf", ".odt", ".xls", ".xlsx", ".xlsm", ".xlt",
             ".xltx", ".ods", ".dotm", ".xlsb", ".xltm", ".ots", ".ott", ".fodt", ".fods", ".pages", ".numbers",
             ".wpd", ".wps", ".one", ".onepkg", ".vsd", ".vsdx", ".mpp", ".pub", ".csv", ".tsv"}
ZIP_EXT = {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".zst", ".tbz2", ".cab", ".lz", ".lzma"}
VIDEO_FILE_EXT = VID_EXT | {".avi"}
AUDIO_FILE_EXT = set(AUD_EXT)
IMAGE_FILE_EXT = set(IMG_EXT)


def file_type(kind, name):
    """Which Files/ folder a saved file goes in."""
    e = os.path.splitext((name or "").lower())[1]
    if kind == "slides" or e in SLIDE_EXT:
        return "Slides"
    if e == ".pdf":
        return "Slides" if re.search(r"\bslides?\b|presentation|slide ?deck|powerpoint", name or "", re.I) else "PDF"
    if e in MSDOC_EXT:
        return "Microsoft documents"
    if e in ZIP_EXT:
        return "ZIP files"
    if kind in ("videos", "stream") or e in VIDEO_FILE_EXT:
        return "Videos"
    if kind == "audio" or e in AUDIO_FILE_EXT:
        return "Audio"
    if kind == "images" or e in IMAGE_FILE_EXT:
        return "Images"
    return "Other"


def progress_bar(done, total, width=24):
    """[██████░░░░]  40%"""
    try:
        "\u2588\u2591".encode(sys.stdout.encoding or "ascii")
        full, empty = "\u2588", "\u2591"
    except (UnicodeEncodeError, LookupError):
        full, empty = "#", "-"
    frac = 0.0 if total <= 0 else min(1.0, max(0.0, done / total))
    n = int(round(frac * width))
    return f"[{full * n}{empty * (width - n)}] {int(frac * 100):3d}%"


class Status:
    """The line at the bottom of the window that keeps updating (progress bars). Normal
    messages are printed above it. When the output goes to a file, only messages are written."""

    def __init__(self):
        try:
            self.tty = sys.stdout.isatty()
        except Exception:  # noqa: BLE001
            self.tty = False
        self.text = ""
        self.lock = threading.RLock()        # several agents write to the same window

    def clear(self):
        with self.lock:
            if self.tty and self.text:
                sys.stdout.write("\r\x1b[2K" if LOOK.on else "\r" + " " * len(self.text) + "\r")
                sys.stdout.flush()

    def show(self, text):
        if not self.tty:
            return
        with self.lock:
            self.clear()
            width = max(shutil.get_terminal_size((120, 20)).columns - 1, 40)
            self.text = LOOK.fit(text, width) if LOOK.on else text[:width]
            try:
                sys.stdout.write(self.text)
            except UnicodeEncodeError:
                self.text = self.text.encode("ascii", "replace").decode()
                sys.stdout.write(self.text)
            sys.stdout.flush()

    def note(self, msg):
        log(msg)

    def done(self):
        with self.lock:
            self.clear()
            self.text = ""


STATUS = Status()


def _browser_busy():
    """True while the browser connection is waiting for an answer (its own event loop runs)."""
    try:
        import greenlet
        return greenlet.getcurrent().parent is not None
    except Exception:  # noqa: BLE001
        return False


class Stopper:
    """Ctrl+C. If the browser is busy at that moment, stopping waits for its answer (a second
    or two) - stopping in the middle of it broke the connection, and the program then hung
    instead of saving. Then it stops as always: saves everything, writes the reports, closes."""

    def __init__(self):
        self.pending, self.asked_at = False, 0.0
        self.halt = threading.Event()       # set: every agent stops after what it is doing

    def install(self):
        try:
            signal.signal(signal.SIGINT, self.handler)
        except (ValueError, OSError, AttributeError):
            pass

    def handler(self, signum, frame):
        if not _browser_busy() or (self.pending and time.monotonic() - self.asked_at > 20):
            self.pending = False
            raise KeyboardInterrupt
        if not self.pending:
            self.pending, self.asked_at = True, time.monotonic()
            STATUS.show(f"  {LOOK.paint(chr(0x25cf), WAIT)} Stopping - saving everything and writing the "
                        "reports first" if LOOK.on else "STOPPING - saving everything and writing the reports first...")

    def check(self):
        """Stop here if Ctrl+C was pressed while the browser was busy. The other agents stop
        here too once the run is stopping."""
        if threading.current_thread() is not threading.main_thread():
            if self.halt.is_set() and not _browser_busy():
                raise KeyboardInterrupt
            return
        if self.pending and not _browser_busy():
            self.pending = False
            raise KeyboardInterrupt


STOP = Stopper()


# A Genially presentation, saved: every page as a picture, with its buttons where they were -
# the arrows turn the page, a picture opens big, a gallery dot shows its picture. It sits in the
# lesson page exactly where the presentation was.
GENIALLY_VIEWER_HTML = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>__TITLE__</title><style>
html,body{margin:0;height:100%;background:#000;overflow:hidden;font-family:system-ui,-apple-system,"Segoe UI",sans-serif}
#w{position:absolute;inset:0;display:flex;align-items:center;justify-content:center}
#s{position:relative;width:min(100vw,calc(100vh*__AR__));aspect-ratio:__AR__}
#s>img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;user-select:none;-webkit-user-drag:none}
.h{position:absolute;cursor:pointer;border-radius:6px}
body.show .h{outline:3px solid rgba(255,214,0,.95);background:rgba(255,214,0,.18)}
#ie{position:absolute;right:10px;top:10px;width:34px;height:34px;border-radius:50%;border:0;background:rgba(25,25,25,.72);color:#fff;font-size:16px;cursor:pointer;z-index:5}
#pop{position:absolute;inset:0;background:rgba(0,0,0,.84);display:none;align-items:center;justify-content:center;z-index:9;cursor:zoom-out}
#pop img{max-width:96%;max-height:96%;box-shadow:0 8px 40px #000}
#pop b{position:absolute;right:16px;top:6px;color:#fff;font:400 34px system-ui;cursor:pointer}
</style></head><body><div id="w"><div id="s"><img id="im" alt="__TITLE__"></div></div>
<button id="ie" title="Show interactive elements">&#9757;</button><div id="pop"><img id="pi" alt=""><b title="Close">&times;</b></div>
<script>
var P = __PAGES__, i = 0, s = document.getElementById('s'), im = document.getElementById('im'), pop = document.getElementById('pop');
function go(k) {
  if (k < 0 || k >= P.length) return;
  i = k; im.src = P[i].img;
  [].slice.call(s.querySelectorAll('.h')).forEach(function (h) { h.remove(); });
  (P[i].spots || []).forEach(function (o) {
    var h = document.createElement('div'); h.className = 'h'; h.title = o.label || '';
    h.style.left = (o.x * 100) + '%'; h.style.top = (o.y * 100) + '%';
    h.style.width = (o.w * 100) + '%'; h.style.height = (o.h * 100) + '%';
    h.onclick = function (e) { e.stopPropagation(); act(o); }; s.appendChild(h);
  });
}
function act(o) {
  if (o.kind === 'next') go(i + 1); else if (o.kind === 'prev') go(i - 1); else if (o.kind === 'first') go(0);
  else if (o.kind === 'goto') go((o.page || 1) - 1);
  else if (o.kind === 'state' && o.img) im.src = o.img;
  else if (o.kind === 'pop' && o.img) { document.getElementById('pi').src = o.img; pop.style.display = 'flex'; }
  else if (o.kind === 'link' && o.href) window.open(o.href, '_blank');
}
pop.onclick = function () { pop.style.display = 'none'; };
document.getElementById('ie').onclick = function () { document.body.classList.toggle('show'); };
addEventListener('keydown', function (e) {
  if (pop.style.display === 'flex') { if (e.key === 'Escape') pop.style.display = 'none'; return; }
  if (e.key === 'ArrowRight' || e.key === 'PageDown') go(i + 1);
  if (e.key === 'ArrowLeft' || e.key === 'PageUp') go(i - 1);
  if (e.key === 'Home') go(0);
});
go(0);
</script>
<script>
(function () {                     /* the real presentation, from its saved files - when served over http */
  var L = __LIVE__;
  if (!L || !/^https?:$/.test(location.protocol) || !('serviceWorker' in navigator) || /[?&]pictures\\b/.test(location.search)) return;
  var sw = new URL(L.sw, location.href), man = new URL(L.manifest, location.href).href, gone = false;
  setTimeout(function () { gone = true; }, 8000);           /* too slow: the pictures stay */
  navigator.serviceWorker.register(sw.href, {scope: new URL('./', sw).href}).then(function () {
    return navigator.serviceWorker.ready;
  }).then(function (reg) {
    navigator.serviceWorker.addEventListener('message', function (e) {
      if (e.data && e.data.cbReady === man && !gone) { gone = true; location.replace(new URL(L.path, location.origin).href); }
    });
    (navigator.serviceWorker.controller || reg.active).postMessage({cbManifest: man});
  }).catch(function () {});
})();
</script></body></html>"""

# What makes the offline copy's tabs, slide-down sections, sliders, video buttons and numbered
# pages work: each press puts back exactly what the site's own script changed (recorded live).
LIVE_RUNTIME = (
    "(function(){var D=window.__cbLive||{A:[],G:{}},A=D.A||[],G=D.G||{};"
    "function E(i){return document.querySelector('[data-cbl=\"'+i+'\"]');}"
    "function setA(e,a){if(!e||!a)return;for(var j=0;j<A.length;j++){if(A[j]==='#text'){if(a[j]!==null&&a[j]!==undefined"
    "&&!e.children.length)e.textContent=a[j];}else if(a[j]===null||a[j]===undefined)"
    "e.removeAttribute(A[j]);else e.setAttribute(A[j],a[j]);}}"
    "function T(g,k){return document.querySelectorAll('template[data-cbt=\"'+g+':'+k+'\"]');}"
    "function fill(t){var b=E(t.getAttribute('data-cbb'));if(b)b.innerHTML=t.innerHTML;}"
    "function go(g,k){var o=G[g];if(!o||!(k in o.st))return;T(g,'s').forEach(fill);"
    "for(var id in o.base)setA(E(id),o.base[id]);var s=o.st[k];for(var id2 in s)setA(E(id2),s[id2]);"
    "T(g,k).forEach(fill);o.cur=k;}"
    "document.addEventListener('click',function(e){var t=e.target;if(!t||!t.closest)return;"
    "var c=t.closest('[data-cbc]');if(c){var p=c.getAttribute('data-cbc'),x=p.indexOf(':'),g=p.slice(0,x),"
    "k=p.slice(x+1),o=G[g];if(o){e.preventDefault();e.stopPropagation();e.stopImmediatePropagation();var cur=o.cur||'0',"
    "n=Object.keys(o.st).length;if(k==='t')k=(cur==='1')?'0':'1';"
    "else if(k==='+')k=String((parseInt(cur,10)+1)%n);else if(k==='-')k=String((parseInt(cur,10)-1+n)%n);"
    "go(g,k);return;}}"
    "var f=t.closest('[data-cb-fs]');if(f){var b=f,fr=null;for(var j=0;j<5&&b&&!fr;j++){b=b.parentElement;"
    "fr=b&&b.querySelector('iframe');}if(fr&&fr.requestFullscreen){e.preventDefault();fr.requestFullscreen();}return;}"
    "var op=t.closest('[data-cb-open]');if(op){e.preventDefault();location.href=op.getAttribute('data-cb-open');}"
    "},true);})();")


# --------------------------------------------------------------------------- #
# Site agents: what CEREBRO knows about one site's own way of working
# --------------------------------------------------------------------------- #
GENIALLY_HOST = re.compile(r"(^|\.)(genial\.ly|genially\.com)$", re.I)


def is_genially(url):
    try:
        return bool(GENIALLY_HOST.search((urlparse(url or "").netloc or "").lower()))
    except ValueError:
        return False


class SiteAgent:
    def alt_urls(self, url):
        """Other addresses where the same file may be, when the site's own link is broken."""
        return []

    """A site CEREBRO knows well: how to list every one of its pages, what never to press, what
    to tidy before a page is saved. The general agent does everything else."""
    name = "site"
    HOSTS = re.compile(r"(?!x)x")
    SKIP_URL = None
    SKIP_CLICK = None

    def __init__(self, g):
        self.g = g

    @classmethod
    def matches(cls, url):
        try:
            return bool(cls.HOSTS.search((urlparse(url).netloc or "").lower()))
        except ValueError:
            return False

    def skip_url(self, url):
        return bool(self.SKIP_URL and self.SKIP_URL.search(url or ""))

    def skip_click(self, label):
        return bool(self.SKIP_CLICK and self.SKIP_CLICK.search(label or ""))

    def seed(self):
        return 0

    def prepare(self, page, url, depth):
        return "page"

    def note_decks(self, page, url, kind):
        return False


class KapowAgent(SiteAgent):
    SISTERS = ("www.kapowinternational.com", "www.kapowprimary.com")

    def alt_urls(self, url):
        """Kapow International's pages link some uploads that only Kapow Primary has, at the same
        path (e.g. /wp-content/uploads/2024/08/V2-Instructions_Custom-Image-Slides_-Kapow-Primary.pdf)."""
        try:
            pu = urlparse(url or "")
        except ValueError:
            return []
        sisters = [h.strip() for h in os.environ.get("CEREBRO_KAPOW_SISTERS", "").split(",") if h.strip()] \
            or list(self.SISTERS)                       # (tests name their own two sites)
        here = (pu.netloc or "").lower()
        if "/wp-content/uploads/" not in (pu.path or "") or here not in sisters:
            return []
        return [pu._replace(netloc=h).geturl() for h in sisters if h != here]

    """Kapow Primary / Kapow International (a WordPress site of lesson plans).

    What it knows, from going through the site signed in:
    - Every lesson, presentation-mode page, resource, video, collection, toolkit and FAQ is listed
      by the site's own data address (/wp-json/wp/v2/...), so no page is missed - also the ones
      behind the Resources page's numbered buttons, which have no addresses.
    - Its download links go through 'file-download.php?file=<the real file>': the real file is
      fetched (see unwrap_download).
    - Lessons: tabs (Watch / Have ready / Print / Teacher knowledge - not every lesson has all),
      a Watch box whose 'Teacher video' / 'Learner video' buttons swap one player, slide-down
      sections, 'Show all' buttons, pupils' work sliders: all recorded for the offline copy.
    - Presentations are Genially decks in frames ('Page 1 of 5'); some are one-slide pages of the
      site itself in a frame (visited as pages).
    - Each lesson has a presentation-mode page ('Use presentation mode'): its slides are stepped
      through with 'Start teaching'; the slide chooser (show/hide, 'Add your slide image') is never
      touched - it changes the account.
    - Pop-ups: the cookie banner (necessary cookies only), the 'How to use' tour, the
      'connection check', tips; the live chat and Translate button are left out of the copy.
    - Never followed or pressed: account, subscriptions, invite colleagues, connection test,
      sign up / upgrade, feedback, newsletter, share and copy link.
    """
    name = "Kapow"
    HOSTS = re.compile(r"(^|\.)kapow(international|primary|elementary)?\.(com|co\.uk)$")
    SKIP_URL = re.compile(
        r"/(account|cct|sign-?up|login|log-?out|logout|register|checkout|cart|basket|my-account|"
        r"wp-admin|wp-login\.php|wp-json|feed|xmlrpc\.php|lost-password|reset-password)(/|$|\?|#)|"
        r"[?&](s|add-to-cart|action|tab|subscription-id|redirect_to|replytocom)=|/page/\d+/?$", re.I)
    SKIP_CLICK = re.compile(
        r"send us feedback|copy link|upgrade|add colleagues|invite|add your slide|sign ?up|newsletter|"
        r"translate|ask me anything|live chat|connection test|manage cookie|need help|my invitations|"
        r"\baccount\b|subscription|log ?out|sign ?out", re.I)
    API_TYPES = ("lessons", "featured_documents", "video", "collections", "resource_bank",
                 "subject_toolkit", "faqs", "lesson-themes", "pages", "posts")

    def __init__(self, g):
        super().__init__(g)

    @property
    def pm_pages(self):
        return set(self.g.flags.setdefault("kapow_pm", []))

    def seed(self):
        """Every page the site lists: lessons, presentation-mode pages, resources, videos ..."""
        g = self.g
        base = f"{urlparse(g.start).scheme}://{g.host}/wp-json/wp/v2/"
        added, pm = 0, set(g.flags.setdefault("kapow_pm", []))
        for t in self.API_TYPES:
            for n in range(1, 500):
                STOP.check()
                try:
                    r = g.http.get(f"{base}{t}?per_page=100&page={n}&_fields=link,template",
                                   timeout=60, headers={"User-Agent": g.user_agent})
                except Exception:  # noqa: BLE001
                    break
                if r.status_code >= 400:
                    break
                try:
                    rows = r.json()
                except ValueError:
                    break
                if not isinstance(rows, list) or not rows:
                    break
                for row in rows:
                    link = normalize((row or {}).get("link") or "") if isinstance(row, dict) else None
                    if not link:
                        continue
                    if (row.get("template") or "") == "presentation.php":
                        pm.add(link)
                    if g.in_scope(link) and kind_of(link) is None and g.queue_page(link, None, 1):
                        added += 1
                if len(rows) < 100:
                    break
        g.flags["kapow_pm"] = sorted(pm)
        return added

    SHUT_JS = r"""() => {
      const out = [];
      const vis = e => { const r = e.getBoundingClientRect(); return r.width > 2 && r.height > 2; };
      const mark = (e, what) => { if (e.hasAttribute('data-cb-shut')) return; e.setAttribute('data-cb-shut', String(out.length)); out.push(what); };
      document.querySelectorAll('[data-cb-shut]').forEach(e => e.removeAttribute('data-cb-shut'));
      const lab = e => ((e.innerText || '').trim() || e.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
      // 1. pop-ups: cookies (necessary only), the tour, tips, the connection check
      for (const id of ['CybotCookiebotDialogBodyButtonDecline', 'CybotCookiebotDialogBodyLevelButtonLevelOptinDeclineAll']) {
        const b = document.getElementById(id); if (b && vis(b)) mark(b, 'cookies'); }
      document.querySelectorAll('button, [role=button], a:not([href]), a[href="#"]').forEach(b => {
        if (/^got it!?$/i.test(lab(b)) && vis(b)) mark(b, 'tour'); });
      document.querySelectorAll('[aria-label="Connection check"] button').forEach(b => { if (vis(b)) mark(b, 'connection check'); });
      return out;
    }"""
    PREP_JS = r"""() => {
      const out = {pm: false};
      const lab = e => ((e.innerText || '').trim() || e.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
      document.querySelectorAll('[data-cb-shut]').forEach(e => e.removeAttribute('data-cb-shut'));
      // 2. what never works without the internet: the live chat, the Translate button
      document.querySelectorAll('[aria-label="Chat Widget"], iframe[title*="chat" i]').forEach(e => e.remove());
      document.querySelectorAll('body *').forEach(e => {
        if (e.children.length < 3 && /^translate\s*»?$/i.test((e.innerText || '').trim()) && getComputedStyle(e).position === 'fixed') e.remove(); });
      // 3. 'Download all resources' is a script button dressed as a link to the home page
      document.querySelectorAll('a[href]').forEach(a => {
        const h = (a.getAttribute('href') || '').trim();
        if ((h === '/' || h === '#' || h === '') && /download all/i.test(a.innerText || '')) {
          a.removeAttribute('href'); a.setAttribute('role', 'button'); a.setAttribute('tabindex', '0'); } });
      // 4. 'Make presentation full-screen': offline it shows the saved presentation full screen
      document.querySelectorAll('body *').forEach(e => {
        if (e.children.length < 4 && /^make presentation full-?screen$/i.test(lab(e))) e.setAttribute('data-cb-fs', ''); });
      // 5. presentation mode: 'Prepare your lesson' opens the saved slides offline
      out.pm = /prepare your lesson/i.test(document.body ? document.body.innerText : '') &&
               /presentation mode/i.test(document.body ? document.body.innerText : '');
      if (out.pm) document.querySelectorAll('body *').forEach(e => {
        if (e.children.length < 3 && /^(prepare your lesson|start teaching)$/i.test(lab(e))) e.setAttribute('data-cb-open', 'slides.html'); });
      return out;
    }"""

    def prepare(self, page, url, depth):
        try:
            shut = len(page.evaluate(self.SHUT_JS) or [])
        except Exception:  # noqa: BLE001
            shut = 0
        for k in range(shut):
            try:
                self.g.press(page, page.locator(f'[data-cb-shut="{k}"]').first, how="script",
                             settle=lambda: self.g.calm(page, 300, 40))
            except Exception:  # noqa: BLE001
                continue
        if shut:
            self.g.calm(page, 500, 40)
        try:
            res = page.evaluate(self.PREP_JS) or {}
        except Exception:  # noqa: BLE001
            res = {}
        if res.get("pm") or url in self.pm_pages:
            return "presentation"
        return "page"

    def note_decks(self, page, url, kind):
        if kind == "presentation":
            title = self.g.page_index.get(url, {}).get("title", "")
            it = self.g.add_deck_item(url, None, {"kind": "kapow-pm"}, "presentation mode\n" + title, 0)
            if it is not None:
                it["name"] = f"presentation mode: {title[:60]}"
            return True
        self.g.note_genially(page, url)
        return True

    # ---------- presentation mode: 'Start teaching', then every slide ----------
    PM_COUNTER_JS = r"""() => {
      document.querySelectorAll('[data-cb-pmnext],[data-cb-pmprev]').forEach(e => { e.removeAttribute('data-cb-pmnext'); e.removeAttribute('data-cb-pmprev'); });
      for (const e of document.querySelectorAll('body *')) {
        if (e.children.length) continue;
        const m = (e.textContent || '').trim().match(/^(\d{1,3})\s*\/\s*(\d{1,3})$/);
        if (!m) continue;
        const r = e.getBoundingClientRect(); if (r.width < 4) continue;
        let a = e.previousElementSibling, b = e.nextElementSibling;
        if (a) a.setAttribute('data-cb-pmnext', '');
        if (b) b.setAttribute('data-cb-pmprev', '');
        return [+m[1], +m[2]];
      }
      return null;
    }"""
    PM_MARK_JS = r"""(rx) => {
      const R = new RegExp(rx, 'i');
      document.querySelectorAll('[data-cb-pmstep]').forEach(e => e.removeAttribute('data-cb-pmstep'));
      for (const e of document.querySelectorAll('button, [role=button], a, div, span, p')) {
        if (e.children.length > 3) continue;
        const t = (e.innerText || '').trim();
        if (R.test(t)) { const r = e.getBoundingClientRect(); if (r.width > 4 && r.height > 4) { e.setAttribute('data-cb-pmstep', ''); return true; } }
      }
      return false;
    }"""
    PM_SEES_JS = r"""(rx) => {
      const R = new RegExp(rx, 'i');
      for (const e of document.querySelectorAll('button, [role=button], a, div, span, p')) {
        if (e.children.length > 3 || !R.test((e.innerText || '').trim())) continue;
        const r = e.getBoundingClientRect(); if (r.width > 4 && r.height > 4) return true;
      }
      return false;
    }"""
    PM_OVERLAYS_JS = r"""() => {
      document.querySelectorAll('[data-cb-pmov]').forEach(e => e.removeAttribute('data-cb-pmov'));
      let i = 0;
      document.querySelectorAll('img[alt$=" icon" i]').forEach(e => {
        if (/^(LO|SC|Vocabulary|LI) icon$/i.test(e.getAttribute('alt') || '')) e.setAttribute('data-cb-pmov', String(i++)); });
      return i;
    }"""

    def capture_pm(self, page, ctx, it, folder):
        g = self.g
        url = it["page"]
        page.goto(url, wait_until="domcontentloaded", timeout=90000)
        g.settle(page)
        self.prepare(page, url, 0)
        steps = [r"^prepare your lesson$", r"^go to step 2$", r"^start teaching$"]
        for k, rx in enumerate(steps):               # each button when it is there: a big lesson is slow
            for _ in range(100):                     # (up to 30 s a step)
                try:
                    if page.evaluate(self.PM_COUNTER_JS):
                        break                        # already teaching
                    if page.evaluate(self.PM_MARK_JS, rx):
                        g.press(page, page.locator("[data-cb-pmstep]").first, how="script", look=False)
                        break
                    if any(page.evaluate(self.PM_SEES_JS, later) for later in steps[k + 1:]):
                        break                        # this step is already behind it
                except Exception:  # noqa: BLE001
                    pass
                page.wait_for_timeout(300)
            g.calm(page, 2500, 300)
        cnt = None
        for _ in range(100):
            cnt = page.evaluate(self.PM_COUNTER_JS)
            if cnt:
                break
            page.wait_for_timeout(300)
        if not cnt:
            raise NotAFile("presentation mode didn't start")
        total = min(cnt[1], g.a.max_slides)
        slides, extras = [], []
        for k in range(1, total + 1):
            page.wait_for_timeout(g.a.slide_wait)
            st = g.slide_state(page, page.main_frame, full=True)
            if not st:
                break
            slides.append(st)
            ex = []
            if k == 1 and not g.a.no_hotspots:            # the LI / SC / A-Z overlays
                n = page.evaluate(self.PM_OVERLAYS_JS)
                for j in range(n):
                    try:
                        g.press(page, page.locator(f'[data-cb-pmov="{j}"]').first, look=False, timeout=2000)
                        page.wait_for_timeout(700)
                        shot = page.screenshot(type="jpeg", quality=88)
                        name = page.locator(f'[data-cb-pmov="{j}"]').first.get_attribute("alt") or ""
                        ex.append(("", "", shot, name.replace(" icon", "")))
                        g.press_key(page, "Escape")
                        g.press(page, page.locator(f'[data-cb-pmov="{j}"]').first, look=False, timeout=2000)
                        page.wait_for_timeout(400)
                    except Exception:  # noqa: BLE001
                        continue
            extras.append(ex)
            if k == total:
                break
            moved = False
            for how in ("button", "key"):
                try:
                    page.evaluate(self.PM_COUNTER_JS)
                    if how == "button":
                        g.press(page, page.locator("[data-cb-pmnext]").first, look=False)
                    else:
                        g.press_key(page, "ArrowRight")
                except Exception:  # noqa: BLE001
                    continue
                for _ in range(25):
                    page.wait_for_timeout(200)
                    now = page.evaluate(self.PM_COUNTER_JS)
                    if now and now[0] == k + 1:
                        moved = True
                        break
                if moved:
                    break
            if not moved:
                break
        if not slides:
            raise NotAFile("no slides could be stepped through")
        if not g.reserve_download():
            raise LimitReached()
        title = g.page_index.get(url, {}).get("title", "Presentation mode")
        return g.write_slides(slides, folder, url, f"{title} - presentation mode", 1, extras, it)


SITE_AGENTS = (KapowAgent,)


def site_agent_for(url, g):
    for cls in SITE_AGENTS:
        if cls.matches(url):
            return cls(g)
    return None



class Grabber:
    def __init__(self, args):
        self._w = _Agent()           # what each agent (browser) is busy with: its own copy
        self.a = args
        self.start = normalize(args.url)
        if not self.start:
            sys.exit("Please give the full web address, starting with https://")
        self.host = urlparse(self.start).netloc
        self.twin = self.host[4:] if self.host.startswith("www.") else "www." + self.host
        self.allowed_hosts = {self.host, self.twin} | {h.lower() for h in (args.also_host or [])}
        choice = (getattr(args, "site_agent", None) or "auto").lower()
        if getattr(args, "no_site_agent", False) or choice == "none":
            self.site = None
        elif choice == "auto":
            self.site = site_agent_for(self.start, self)
        else:
            self.site = next((c(self) for c in SITE_AGENTS if c.name.lower() == choice), None)
        if self.site and self.site.SKIP_CLICK:          # what its agent never presses: in the page scripts too
            for name in ("GATE_LABEL_JS", "EXPAND_MARK_JS", "ICON_TOGGLE_JS", "TABS_MARK_JS", "LIVE_FIND_JS"):
                setattr(self, name, getattr(self, name).replace(
                    "SITE = null", f"SITE = new RegExp({json.dumps(self.site.SKIP_CLICK.pattern)}, 'i')", 1))
        self.prefix = args.only_under or ""
        self.out = Path(args.out).expanduser().resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        self.offline = self.out / "offline"
        self.source_dir = self.out / "source"
        self.state_dir = self.out / "_agent_state"     # progress and the log (no login in here)
        self.tmp_dir = self.state_dir / "tmp"
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        # the website's drive keeps room for a few big videos; the system drive (where the browser
        # and the computer keep their own files) is not filled up either
        DISK.watch((self.out, 3 * 10**9), (tempfile.gettempdir(), 2 * 10**9))
        self.state_file = self.state_dir / "progress.json"
        # The login (the site's cookies) is kept in a private folder on this computer, never
        # in the backup folder - that one is often shared, e.g. on Google Drive.
        self.session_file = (private_dir() / "logins"
                             / f"{safe_name(self.host, 60)}-{short_hash(str(self.out), 10)}.json")
        self.move_old_login()
        # working files that can hold the login (cookies, the browser's cache): in the private folder too
        self.private_tmp = private_dir() / "tmp" / short_hash(str(self.out), 10)
        self.sweep_private()
        self.ffmpeg = shutil.which("ffmpeg")
        self.started = time.monotonic()
        self.http = requests.Session()
        self._alt_guard = threading.local()          # (a file tried on a sister site: no further)
        pool = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=64)
        self.http.mount("https://", pool)
        self.http.mount("http://", pool)
        self.user_agent = "Mozilla/5.0"
        self.max_path = args.max_path or (245 if os.name == "nt" else 1000)
        self.asset_fail = set()
        self.source_known = SafeDict()
        self.lock = threading.Lock()        # the download allowance
        self.on_their_way = {}              # downloads going on now: lane (thread) -> the period they count in
        self.qlock = threading.RLock()      # the list of pages to visit, and the list of files
        self.io_lock = threading.Lock()     # saving progress
        self.file_lock = threading.Lock()   # putting a finished file in its place
        self.limit_hit = None       # why downloads stopped in this run, if they did
        self.working = {}            # pages the agents are on right now: url -> [url, parent, depth]
        self.need_signin = None
        self.agent_count = max(1, args.agents or default_agents())
        NET.probe = f"{urlparse(self.start).scheme}://{self.host}/"
        self.load_state()

    def move_old_login(self):
        """Older versions kept the login inside the backup folder: move it out (or remove it)."""
        old = self.state_dir / "login_session.json"
        if not old.exists():
            return
        try:
            if not self.session_file.exists():
                self.session_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(old), str(self.session_file))
                self.lock_down(self.session_file)
            else:
                old.unlink()
            log("Your login is no longer kept in the backup folder: it was moved to a private folder "
                "on this computer.")
        except OSError as e:
            log(f"(couldn't move the old login file out of the backup folder: {e})")

    @staticmethod
    def lock_down(path):
        """Only you can read it (on Windows the folder in AppData is already yours alone)."""
        try:
            os.chmod(path, 0o600)
            os.chmod(path.parent, 0o700)
        except OSError:
            pass

    def save_session(self, ctx):
        """Keep the browser's login so the next run (and every other agent) is signed in."""
        try:
            self.session_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.session_file.with_name(self.session_file.name + f".{uuid.uuid4().hex[:6]}.tmp")
            ctx.storage_state(path=str(tmp))
            self.lock_down(tmp)
            tmp.replace(self.session_file)
        except Exception:  # noqa: BLE001
            pass

    # ---------- progress (so a stopped run can resume) ----------
    def load_state(self):
        s, allowance = {}, {}
        if self.state_file.exists() and not self.a.restart:
            s = json.loads(self.state_file.read_text("utf-8"))
            allowance = s.get("allowance", {})
        elif self.state_file.exists():                 # --restart: the site still counts what it already sent
            try:
                allowance = json.loads(self.state_file.read_text("utf-8")).get("allowance") or {}
            except (OSError, ValueError, AttributeError):
                log("The progress saved before can't be read, so the downloads already made can't be counted.")
        old_version = bool(s) and "phase" not in s
        self.phase = s.get("phase", "map")
        self.queue = s.get("queue", [[self.start, None, 0]]) if not old_version else [[self.start, None, 0]]
        self.seen = set(s.get("seen", [self.start])) if not old_version else {self.start}
        self.pages = s.get("pages", []) if not old_version else []
        self.items = SafeDict(s.get("items", {}))     # everything found: id -> file record
        wrapped = 0
        for it in self.items.values():                 # listed by an earlier version through a
            u = it.get("url")                          # download script: the real file instead
            if u and it.get("status") != "saved":
                real = unwrap_download(u)
                if real != u:
                    it["url"] = normalize(real) or real
                    if it.get("status") == "failed":
                        it["status"] = "listed"
                        it.pop("why", None)
                    wrapped += 1
        if wrapped:
            log(f"{wrapped} file(s) listed through a download script: the real files are fetched instead.")
        whole = sorted(it["url"] for it in self.items.values() if it.get("url") and it.get("status") == "saved")
        cut = gone = 0
        for k, it in list(self.items.items()):
            if it.get("status") != "failed" or not it.get("url"):
                continue
            if re.match(r"HTTP (404|410)\b", it.get("why") or ""):
                u = it["url"]
                if any(w != u and w.startswith(u) and re.match(r"(%E2%80%AF|%C2%A0)", w[len(u):], re.I) for w in whole):
                    self.items.pop(k, None)                  # cut short at a narrow space: the whole one is saved
                    cut += 1
                    continue
                if self.site and self.site.alt_urls(u) and not it.get("alt_tried"):
                    it["alt_tried"] = True                   # one try where the same file may be
                    it["tries"] = min(it.get("tries", 0), 1)
                    it.pop("last_pass", None)
                    continue
                if it.get("tries", 0) < 9:
                    it["tries"] = 9
                    it["why"] = (it.get("why") or "") + " - the site doesn't have this file (its own link to it is broken)"
                    gone += 1
        if cut or gone:
            log(f"Earlier list: {cut} address(es) cut short were dropped (the whole ones are saved); "
                f"{gone} file(s) the site doesn't have are not asked for again.")
        self.hashes = SafeDict(s.get("hashes", {}))   # content fingerprint -> saved file
        self.assets = SafeDict(s.get("assets", {}))   # design files for the offline copy
        self.skipped = s.get("skipped", []) if not old_version else []
        self.embeds = [e for e in s.get("embeds", [])   # videos / files on other services
                       if not (is_player(e.get("embed")) and not video_id(e.get("embed")))]
        for k in [k for k, it in self.items.items()     # a bare player address an earlier version took for a video
                  if it.get("how") == "player" and it.get("status") != "saved" and not video_id(it.get("url"))]:
            self.items.pop(k, None)
        self.outside = SafeDict(s.get("outside", {}))  # outside websites: domain -> links
        self.explored = set(s.get("explored", []))
        self.decks_done = SafeDict(s.get("decks_done", {}))
        self.flags = SafeDict(s.get("flags", {}))
        self.prints = SafeDict(s.get("prints", {}))   # what a page shows -> the first page that showed it
        self.page_tries = SafeDict(s.get("page_tries", {}))
        self.stats = {"buttons": 0, "clicks": 0, "cap_pages": [], "explore_cap_pages": []}
        self.stats.update(s.get("stats", {}) if not old_version else {})
        self.period = self.period_key()
        self.dl_used = allowance.get("used", 0) if allowance.get("period") == self.period else 0
        if old_version:
            self.migrate_old(s)
        elif s and s.get("mapper", 1) < MAPPER:
            self.remap()
        self.page_index = SafeDict()
        for p in self.pages:
            self.page_index[p["url"]] = p
            if p.get("final"):
                self.page_index.setdefault(p["final"], p)
        self.embed_keys = {(e["page"], e["embed"]) for e in self.embeds}
        self.asset_keys = SafeDict()
        for u, rel in self.assets.items():
            n = normalize(u)
            if n:
                self.asset_keys[file_key(n)] = rel
        if any(it.get("status") == "saved" and (it.get("path") or "").replace("\\", "/").startswith("site/")
               for it in self.items.values()):
            self.relayout()
        lost = [it for it in self.items.values() if it.get("status") == "not-a-file" and it.get("url")
                and it["url"] not in self.seen and it["url"] not in self.page_index and not it.get("deck")]
        for it in lost:                          # links that were pages, never visited by older versions
            n = self.canon(it["url"])
            if n not in self.seen and self.in_scope(n):
                self.seen.add(n)
                self.queue.append([n, it.get("page"), 1])
        again = [x for x in self.skipped if x.get("type") == "page" and x["url"] not in self.page_index]
        if again and not self.a.restart:         # pages that couldn't be opened last time: try them again
            queued = {q[0] for q in self.queue}
            for x in again:
                if x["url"] not in queued:
                    self.queue.append([x["url"], x.get("page") or None, x.get("depth", 1)])
            self.skipped = [x for x in self.skipped if x not in again]
            self.flags["retry_pages"] = len(again)
        if s and not old_version and s.get("mapper", 1) >= MAPPER:
            saved_n = sum(1 for it in self.items.values() if it["status"] == "saved")
            log(f"Resuming the {self.phase} step: {len(self.pages)} pages mapped, "
                f"{len(self.queue)} waiting, {len(self.items)} files on the list.")
            if self.flags.get("retry_pages"):
                log(f"{self.flags.pop('retry_pages')} page(s) that couldn't be opened last time are tried again.")
            log(f"It remembers what's done: those {len(self.pages)} pages and {saved_n} saved file(s) "
                "won't be done again.")

    def relayout(self):
        """An earlier version kept files next to each page (site/<page>/documents/ ...). Move
        them into Files/<type>/<page>/ and point the offline website at their new place."""
        site = self.out / "site"
        moves, dir_moves = {}, {}
        for it in list(self.items.values()):
            p = (it.get("path") or "").replace("\\", "/")
            if it.get("status") != "saved" or not p.startswith("site/") or p in moves:
                continue
            src = self.out / p
            if not src.exists():
                continue
            parts = src.relative_to(site).parts
            if it["kind"] == "slides" and re.match(r"^slides( \d+)?$", src.parent.name):
                sdir = src.parent                      # a presentation: move its whole folder
                idx = 1 if sdir.name == "slides" else int(sdir.name.split()[1])
                title = re.sub(r" - all slides$", "", src.stem) if src.suffix.lower() == ".pdf" else "Presentation"
                key = f"{it.get('page')}|{idx}"
                ndir = self.deck_dir(sdir.parent, it.get("page"), idx, title)
                if ndir.exists():
                    continue
                ndir.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(sdir), str(ndir))
                dir_moves[os.path.normcase(str(sdir))] = ndir
                moves[p] = str((ndir / src.name).relative_to(self.out))
                self.flags.setdefault("deck_pdf", {})[key] = moves[p]
                continue
            if len(parts) < 2 or parts[-2] not in ("documents", "images", "videos", "audio"):
                continue
            page_rel = Path(*parts[:-2]) if len(parts) > 2 else Path(".")
            dest = self.unique_path(self.out / "Files" / file_type(it["kind"], src.name) / page_rel / src.name, p)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
            moves[p] = str(dest.relative_to(self.out))
        if not moves:
            return
        for it in self.items.values():                 # every list entry of a moved file
            p = (it.get("path") or "").replace("\\", "/")
            if p in moves:
                it["path"] = moves[p]
        for sha, rel in list(self.hashes.items()):
            if rel.replace("\\", "/") in moves:
                self.hashes[sha] = moves[rel.replace("\\", "/")]
        files = {os.path.normcase(str(self.out / o)): self.out / n for o, n in moves.items()}
        self.fix_offline_links(files, dir_moves)
        for d in sorted(site.rglob("*"), key=lambda x: -len(x.parts)):   # empty old folders
            if d.is_dir() and d.name in ("documents", "images", "videos", "audio") and not any(d.iterdir()):
                d.rmdir()
        log(f"Moved {len(moves)} saved file(s) into the Files folder (one folder for each type).")
        self.save_state()

    def fix_offline_links(self, files, dir_moves):
        """The offline pages pointed at the old places of moved files: point them at the new ones."""
        if not self.offline.exists():
            return
        ref = re.compile(r"""(?:\.\./)+site/[^"'<>\s)]+""")
        for f in self.offline.rglob("*.html"):
            txt = f.read_text("utf-8", errors="replace")
            if "site/" not in txt:
                continue
            here = f.parent

            def sub(m):
                target = os.path.normcase(os.path.normpath(os.path.join(str(here), unquote(m.group(0)))))
                new = files.get(target)
                if new is None:
                    for old_dir, nd in dir_moves.items():
                        if target.startswith(old_dir + os.sep):
                            new = Path(str(nd) + target[len(old_dir):])
                            break
                return self.rel_url(new, here) if new is not None else m.group(0)
            new_txt = ref.sub(sub, txt)
            if new_txt != txt:
                f.write_text(new_txt, "utf-8")

    def remap(self):
        """This folder was mapped by an earlier version, which didn't open section buttons,
        Print buttons, arrow buttons or 'Get started' presentations: map the site again.
        Files already saved are kept and never downloaded again."""
        self.apply_list_edits()                  # rows you deleted from LIST.csv stay out
        for k in [k for k, it in self.items.items()
                  if it["kind"] == "slides" and it["status"] != "saved" and not it.get("deck")]:
            del self.items[k]                    # presentations are found again, the new way
        saved = sum(1 for it in self.items.values() if it["status"] == "saved")
        self.phase = "map"
        self.queue = [[self.start, None, 0]]
        self.seen = {self.start}
        self.pages = []
        self.skipped = []
        self.explored = set()
        self.flags.pop("sitemaps", None)          # read the sitemap again too
        self.stats = {"buttons": 0, "clicks": 0, "cap_pages": [], "explore_cap_pages": []}
        log("This folder was made by an earlier version of the agent. This version also opens "
            "section buttons (Watch, Print ...), Print buttons, arrow buttons that hide videos, and "
            "'Get started' presentations with their interactive elements - so it maps the site "
            f"again first. The {saved} file(s) you already have are kept and not downloaded again; "
            "mapping uses none of your download allowance.")

    def migrate_old(self, s):
        """Progress from the earlier version: keep every file it saved, so nothing is
        downloaded (and counted against your allowance) twice. The site is mapped again."""
        kept = 0
        for key, info in (s.get("files") or {}).items():
            if not key.startswith("http") or not info.get("path") or not (self.out / info["path"]).exists():
                continue
            n = normalize(key)
            if not n:
                continue
            iid = file_key(n)
            self.items[iid] = {"id": iid, "url": n, "kind": info.get("kind") or kind_of(n) or "documents",
                               "how": "link", "page": info.get("page"),
                               "pages": [info["page"]] if info.get("page") else [], "label": "",
                               "name": Path(info["path"]).name, "size": info.get("bytes", 0),
                               "status": "saved", "path": info["path"], "why": "", "tries": 0}
            kept += 1
        for page_url, d in (s.get("btn_done") or {}).items():
            parents = d.get("parents", {})
            for key, paths in (d.get("files") or {}).items():
                if key in parents.values():
                    continue                       # a menu: its files are under its items
                for p in paths[:1]:
                    if not (self.out / p).exists():
                        continue
                    iid = f"button:{page_url}|{key}"
                    self.items[iid] = {"id": iid, "url": None, "kind": kind_of(p) or "documents",
                                       "how": "button", "page": page_url, "pages": [page_url],
                                       "label": key.split("|")[1] if "|" in key else "",
                                       "name": Path(p).name, "size": (self.out / p).stat().st_size,
                                       "status": "saved", "path": p, "why": "", "tries": 0,
                                       "vias": [{"page": page_url, "key": key, "parent": parents.get(key),
                                                 "tab": None, "label": "", "finder": "btn"}]}
                    kept += 1
        log(f"Found progress from the earlier version: keeping the {kept} file(s) it already saved. "
            "The site is mapped again the new way; nothing already saved is downloaded again.")

    def drop_false_buttons(self):
        """Buttons on the list that give no file: a section that opens ('Have ready', 'Teacher
        knowledge'), a video player ('Teacher video: Tone 3:11'). Listed by the earlier version because
        the page sent a request when pressed; pressing each one in step 3 took seconds for nothing.
        A button that really gave a download, or says it gives a file, stays on the list."""
        n = 0
        for it in self.items.values():
            if it["status"] not in ("listed", "failed"):
                continue
            label = it.get("label") or ""
            if it.get("how") == "button" and not it.get("name") and not button_gives_file(label, it.get("post") or ""):
                pass                                   # pressed, the page sent a request, no file
            elif it.get("how") == "button-link" and it.get("url") and kind_of(it["url"]) is None \
                    and not button_gives_file(label, it["url"]):
                pass                                   # pressed, the page read its own data
            else:
                continue
            it.update(status="not-a-file", why="pressing it opens a section or plays a video - it gives no file")
            n += 1
        if n:
            log(f"{n:,} button(s) on the list give no file (sections that open, video players) - left out, "
                "so step 3 doesn't spend time pressing them.")
        return n

    def save_state(self):
        with self.io_lock:
            self._save_state()

    def _save_state(self):
        with self.lock:
            period, used = self.period, self.dl_used     # read once: a download starting now is saved next time
        tmp = self.state_file.with_suffix(".tmp")
        queue = [list(q) for q in list(self.queue)]
        for u, job in list(self.working.items()):   # pages agents are on right now: done again next time
            if u not in self.page_index and not any(q[0] == u for q in queue):
                queue.insert(0, list(job))
        tmp.write_text(json.dumps({
            "mapper": MAPPER, "start_url": self.start, "phase": self.phase, "queue": queue, "seen": sorted(self.seen),
            "pages": self.pages, "items": self.items, "hashes": self.hashes, "assets": self.assets,
            "skipped": self.skipped, "embeds": self.embeds, "outside": self.outside,
            "explored": sorted(self.explored)[-200000:], "decks_done": self.decks_done,
            "flags": self.flags, "stats": self.stats, "prints": self.prints, "page_tries": self.page_tries,
            "allowance": {"period": period, "used": used},
        }), "utf-8")
        tmp.replace(self.state_file)
        self._saved_at, self._saved_used = time.monotonic(), used

    def save_state_soon(self):
        """While mapping: save at most every 10 seconds, but at once after anything that used
        the download allowance. Stopping (Ctrl+C) or an error always saves everything."""
        if (self.dl_used != getattr(self, "_saved_used", None)
                or time.monotonic() - getattr(self, "_saved_at", 0) >= 10):
            self.save_state()

    # ---------- scope ----------
    def in_scope(self, url):
        p = urlparse(url)
        if p.netloc.lower() not in self.allowed_hosts:
            return False
        if self.prefix and not p.path.startswith(self.prefix):
            return False
        if DANGEROUS.search(p.path + ("?" + p.query if p.query else "")):
            return False
        if self.a.skip and re.search(self.a.skip, url, re.I):
            return False
        if self.site and self.site.skip_url(url):
            return False
        return True

    def external(self, url):
        """A link to another service (Google Drive, YouTube, Vimeo ...)."""
        try:
            host = urlparse(url or "").netloc.lower()
        except ValueError:
            return False
        return bool(host) and host not in self.allowed_hosts and bool(THIRD_PARTY.search(host))

    def add_embed(self, page_url, link, title=""):
        key = (page_url, link)
        with self.qlock:
            if not link or key in self.embed_keys:
                return
            if is_player(link) and not video_id(link):       # a player address with no video in it
                return
            self.embed_keys.add(key)
            self.embeds.append({"page": page_url, "embed": link, "title": (title or "").strip()[:200]})

    def add_outside(self, link, page_url, text=""):
        """A link to another website: noted (domain and link), never followed."""
        try:
            host = urlparse(link).netloc.lower()
        except ValueError:
            return
        if not host or host in self.allowed_hosts:
            return
        with self.qlock:
            d = self.outside.setdefault(host, {"links": [], "pages": []})
        if link not in d["links"] and len(d["links"]) < 1000:
            d["links"].append(link)
        if page_url and page_url not in d["pages"] and len(d["pages"]) < 5:
            d["pages"].append(page_url)

    def same_page(self, a, b):
        """Two addresses of one page: a trailing slash, a fragment or www. doesn't make another
        page (a WordPress site adds the slash to every address it sends you to)."""
        na, nb = normalize(a or ""), normalize(b or "")
        if not na or not nb:
            return strip_frag(a or "") == strip_frag(b or "")
        return self.canon(na) == self.canon(nb)

    @staticmethod
    def error_page(page):
        """The browser's own 'This site can't be reached' page instead of the site's page."""
        try:
            if (page.url or "").startswith("chrome-error://"):
                return True
            return bool(page.evaluate("() => !!document.querySelector('#main-frame-error, body.neterror')"))
        except Exception:  # noqa: BLE001
            return False

    def canon(self, n):
        """One address per page: the start page's scheme and host for this site."""
        p = urlparse(n)
        if p.netloc.lower() in (self.host, self.twin):
            return p._replace(scheme=urlparse(self.start).scheme, netloc=self.host).geturl()
        return n

    def queue_page(self, n, parent, depth, late=False):
        """A page to visit. late: found after mapping (a 'file' link that was a page): the run
        goes back to mapping for it."""
        if not n or (self.phase != "map" and not late):
            return False
        n = self.canon(n)
        with self.qlock:
            if n in self.seen or n in self.page_index or not self.in_scope(n):
                return False
            self.seen.add(n)
            self.queue.append([n, parent, depth])
        if getattr(self, "scout_q", None) is not None:
            self.scout_q.put((n, depth))                 # its source is read ahead of the browsers
        if late and self.phase != "map":
            self.flags["late_pages"] = True
        return True

    def note_page(self, new_url, from_url, depth):
        """A click went to another address: put that page on the list to visit."""
        n = normalize(new_url)
        if not n or strip_frag(n) == strip_frag(normalize(from_url) or ""):
            return
        if urlparse(n).netloc.lower() in self.allowed_hosts:
            self.queue_page(n, from_url, depth + 1)
        elif is_player(n) or self.external(n):
            self.add_embed(from_url, n, "")
        else:
            self.add_outside(n, from_url)

    # ---------- folders that mirror the site ----------
    def fit(self, path, limit=None):
        """Windows can't handle very long paths: shorten the rare ones that are too long."""
        limit = limit or self.max_path
        if len(str(path)) <= limit:
            return path
        try:
            rel = path.relative_to(self.out)
        except ValueError:
            return path
        stem, ext = os.path.splitext(rel.parts[-1])
        short = f"{short_hash(str(rel), 10)}_{stem[:40].rstrip(' .')}{ext}"
        return self.out.joinpath(*rel.parts[:2], "_long", short)

    def url_parts(self, url):
        p = urlparse(url)
        parts = [safe_name(s, 60) for s in p.path.split("/") if s]
        if p.netloc.lower() not in (self.host, self.twin):
            parts = [safe_name(p.netloc)] + parts
        if p.query:
            parts = parts or ["_home"]
            parts[-1] = f"{parts[-1]}__{short_hash(p.query)}"
        return parts

    def folder_for(self, url):
        parts = self.url_parts(url) or ["_home"]
        return self.fit(self.out.joinpath("site", *parts), self.max_path - 110)

    def offline_dir(self, url):
        parts = self.url_parts(url)
        return self.fit(self.offline.joinpath(*parts), self.max_path - 40) if parts else self.offline

    def offline_page_path(self, url):
        return self.offline_dir(url) / "index.html"

    @staticmethod
    def rel_url(target, from_dir):
        return quote(os.path.relpath(str(target), str(from_dir)).replace(os.sep, "/"))

    # ---------- login ----------
    def login(self, page, again=False, back_to=None):
        """Sign in, and carry on by itself as soon as it's done - you never have to press Enter:
        1. still signed in from last time? Then it just carries on.
        2. it types your details in (asked once, never saved) and sends them,
        3. then waits until the site shows you're in - also while you type a 2-step code or
           solve a captcha in the browser window. (Enter starts it at once, if you like.)
        Later in a run (again=True) it signs in by itself; only if the site wants something it
        can't do (a code, a captcha) does it need you."""
        mark = len(self.responses)
        try:
            self.login_steps(page, again)
        finally:                                        # what you signed in with is not part of any page
            self.drop.append((mark, len(self.responses)))

    def login_steps(self, page, again):
        target = self.a.login_url or self.start
        if self.has_site_cookies(page.context) and (not self.a.relogin or getattr(self.a, "relogin_auto", False)):
            try:
                if not self.start_shows_sign_in(page):
                    log("Still signed in - carrying on.")
                    if not self.flags.get("signed_in_page"):
                        self.note_signed_in_page(page)
                    self.save_session(page.context)
                    return
            except Exception:  # noqa: BLE001
                pass
        log(f"Opening {target}")
        page._sg_form = None                            # where a sign-in form was seen: nowhere yet
        for attempt in range(1, 5):
            try:
                page.goto(target, wait_until="domcontentloaded", timeout=90000)
                break
            except Exception as e:  # noqa: BLE001
                if attempt == 4 or not is_transient(e):
                    raise
                NET.wait()
                time.sleep(2.0 * attempt)
        self.settle(page)
        if self.a.auto_login and self.sign_in_state(page, target) != "in":
            user = (os.environ.get("SITE_USER") or CREDS.get("user")
                    or input(LOOK.ask("Username or email") if LOOK.on else "Username / email: ").strip())
            pw = (os.environ.get("SITE_PASS") or CREDS.get("pw")
                  or getpass.getpass("      Password (hidden): " if LOOK.on else "Password (hidden): "))
            CREDS.update(user=user, pw=pw)          # memory only, for signing in again by itself
            sent = False
            try:
                self.fill_login(page, user, pw)
                sent = True
            except Exception as e:  # noqa: BLE001
                why = str(e).splitlines()[0][:160] if isinstance(e, RuntimeError) else plain_error(e)
                log(f"  Couldn't sign in by itself: {why}.")
            pw = None
            if self.wait_for_sign_in(page, target, seconds=25 if sent else 3, quiet=True):
                if again and self.start_shows_sign_in(page):
                    pass                            # the site still wants more (a code?)
                else:
                    log("  Signed in." if not again else "  Signed in again by itself.")
                    self.note_signed_in_page(page)
                    self.save_session(page.context)
                    return
        if again and (getattr(self, "hidden_by_choice", False)
                      or threading.current_thread() is not threading.main_thread()):
            raise SignInAgain("the site needs you to sign in again")
        STATUS.done()
        if LOOK.on:
            print("\n  " + LOOK.paint(chr(0x25cf), TRACTS[3]) + " " + LOOK.paint("Sign in", bold=True))
            print("      Finish signing in in the browser window (a 2-step code, a captcha, 'choose")
            print("      account', ...). It carries on by itself as soon as you're in.")
            print("      " + LOOK.paint("(Or press Enter to start now.)", dim=True) + "\n")
        else:
            print("\n" + "=" * 70)
            print("Finish signing in in the browser window (2-step code, captcha, 'choose account', ...).")
            print("It carries on by itself as soon as you're in. (Or press Enter to start now.)")
            print("=" * 70 + "\n")
        if self.wait_for_sign_in(page, target):
            self.note_signed_in_page(page)
        self.save_session(page.context)

    def note_signed_in_page(self, page):
        """A page of the site that shows you signed in - checked later to tell 'signed out' from
        'this one page asks to sign in' (when the start page itself is a sign-in page)."""
        try:
            u = page.url
            if self.in_scope(u) and not AUTH_FLOW_PATH.search(urlparse(u).path or ""):
                self.flags["signed_in_page"] = u
                self.flags["signed_in_sure"] = not self.shows_signed_out(page)
        except Exception:  # noqa: BLE001
            pass

    SIGNIN_JS = r"""() => {
      const vis = e => { const r = e.getBoundingClientRect(); if (r.width < 3 || r.height < 3) return false;
        const s = getComputedStyle(e); return s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity !== 0; };
      const words = e => [e.name, e.id, e.placeholder, e.getAttribute('aria-label'), e.autocomplete].join(' ');
      const inputs = [...document.querySelectorAll('input')].filter(vis);
      const pw = inputs.some(i => i.type === 'password');
      const code = inputs.some(i => /one-time-code/i.test(i.autocomplete || '') ||
        /(^|[-_\s])(otp|2fa|mfa|totp|verification|verify|security[-_\s]?code|auth[-_\s]?code|passcode|one[-_\s]?time)([-_\s]|$)/i.test(words(i)));
      const user = inputs.some(i => /^(email|text|tel)$/i.test(i.type || 'text') &&
        /user|email|login|account|phone|identifier/i.test(words(i) + ' ' + i.type) && !/search/i.test(words(i)));
      const captcha = [...document.querySelectorAll('iframe')].some(f => vis(f) &&
        /recaptcha\/api2\/anchor|hcaptcha|challenges\.cloudflare|arkoselabs|funcaptcha/i.test(f.src || '') &&
        !/size=invisible/i.test(f.src || '') && !f.closest('.grecaptcha-badge'));
      const OUT = /^\s*(log\s?out|sign\s?out|logout|signout|log\s?off|sign\s?off)\s*$/i;
      const logout = [...document.querySelectorAll('a[href], button, [role=button], [role=menuitem]')].some(e =>
        /log-?out|sign-?out|log_out|sign_out|logoff|action=logout/i.test(e.getAttribute('href') || '') ||
        OUT.test((e.textContent || '').slice(0, 40))) ||
        !!document.querySelector('form[action*="logout" i], form[action*="sign_out" i], form[action*="signout" i]');
      const IN = /^\s*((member(s)?|student|teacher|customer)?\s*(log\s?in|sign\s?in|log\s?on)(\s+here)?|account\s+log\s?in)\s*$/i;
      const signin = [...document.querySelectorAll('a[href], button, [role=button]')].some(e => vis(e) &&
        (IN.test((e.textContent || '').slice(0, 60)) || IN.test(e.getAttribute('aria-label') || '') ||
         /(^|\/)(wp-login\.php|log[-_]?in|sign[-_]?in)\/?([?#].*)?$/i.test(e.getAttribute('href') || '')));
      return {pw, code, user, captcha, logout, signin};
    }"""

    def shows_signed_out(self, page):
        """Does this page show you're signed out: a password box, a sign-in address, or a
        'Log in' link and no 'Log out'?"""
        try:
            f = page.main_frame.evaluate(self.SIGNIN_JS) or {}
            return bool(f.get("pw") or AUTH_FLOW_PATH.search(urlparse(page.url).path or "")
                        or (f.get("signin") and not f.get("logout")))
        except Exception:  # noqa: BLE001
            return False

    def sign_in_state(self, page, target):
        """Where the sign-in stands, from what the browser shows (it changes nothing):
        'in' (signed in), 'out' (a sign-in form), 'busy' (a code, a captcha, another site's
        sign-in, a page on its way) or 'unknown'."""
        try:
            f = {"pw": False, "code": False, "user": False, "captcha": False, "logout": False, "signin": False}
            for fr in [page.main_frame] + [x for x in page.frames if x is not page.main_frame][:8]:
                try:
                    got = fr.evaluate(self.SIGNIN_JS) or {}
                except Exception:  # noqa: BLE001
                    if fr is page.main_frame:
                        return "busy"                   # it's loading the next page
                    continue
                for k in f:
                    f[k] = f[k] or bool(got.get(k)) if (k not in ("logout", "signin") or fr is page.main_frame) else f[k]
            u = urlparse(page.url)
        except Exception:  # noqa: BLE001
            return "busy"
        host, path = (u.netloc or "").lower(), u.path or "/"
        if f["pw"]:
            page._sg_form = path
            return "out"
        if f["code"] or (f["captcha"] and (f["user"] or AUTH_FLOW_PATH.search(path))):
            return "busy"
        if host and host not in self.allowed_hosts:
            return "busy"                               # signing in on Google, Microsoft, ...
        if f["logout"]:
            return "in"
        if AUTH_FLOW_PATH.search(path):
            return "out" if f["user"] else "busy"
        tpath, form = urlparse(target).path or "/", getattr(page, "_sg_form", None)
        if path.rstrip("/") != tpath.rstrip("/"):
            if f["signin"] and not (form or self.a.login_url or AUTH_FLOW_PATH.search(tpath)):
                return "unknown"                        # a members' page that sent a visitor to the public
            return "in"                                 # home page - or it left the sign-in page for the site
        if form and form.rstrip("/") != path.rstrip("/") and not f["user"] and not f["signin"]:
            return "in"                                 # back from the sign-in page, where it had sent you
        return "out" if f["user"] else "unknown"

    def wait_for_sign_in(self, page, target, seconds=None, quiet=False):
        """Wait until the browser shows you're signed in, then carry on by itself (True). Enter
        in this window carries on at once. With a time limit (seconds): False when it's not
        done by then."""
        t0, good = time.monotonic(), 0
        limit = seconds
        if limit is None and (self.a.headless or not (sys.stdin and sys.stdin.isatty())):
            limit = 600                                 # nobody can finish it: don't wait forever
        while True:
            if not quiet and enter_pressed():
                STATUS.done()
                log("Starting.")
                return True
            try:
                if page.is_closed():
                    raise BrowserGone("the browser window was closed")
            except BrowserGone:
                raise
            except Exception:  # noqa: BLE001
                pass
            st = self.sign_in_state(page, target)
            good = good + 1 if st == "in" else 0
            if good >= 2:                              # twice in a row: really there
                STATUS.done()
                if not quiet:
                    log("Signed in - starting.")
                return True
            took = time.monotonic() - t0
            if limit is not None and took > limit:
                STATUS.done()
                if not quiet:
                    log("Carrying on (it can't tell whether you're signed in).")
                return False
            if not quiet:
                el = f"{int(took)} s" if took < 60 else how_long(took)
                STATUS.show(f"  {LOOK.paint(chr(0x25cf), TRACTS[3]) if LOOK.on else '*'} waiting for the sign-in"
                            + (LOOK.paint(f"   {el}  ·  carries on by itself", dim=True) if LOOK.on
                               else f" - {el} - carries on by itself"))
            try:
                page.wait_for_timeout(800)
            except Exception:  # noqa: BLE001
                time.sleep(0.8)

    @staticmethod
    def ask_credentials():
        """Carrying on from last time, still signed in: your username and password now, while
        you're here - so if the site signs it out on the way (in the night), it signs in again
        by itself instead of waiting for you. Kept in memory only. Enter skips it."""
        STATUS.done()
        try:
            if LOOK.on:
                print("\n    " + LOOK.paint("Signed in from last time. Your username and password let it sign in "
                                            "again by itself if the site signs it out on the way", dim=True))
                print("    " + LOOK.paint("(kept in memory only, never saved). Press Enter to skip.", dim=True) + "\n")
                user = input(LOOK.ask("Username or email")).strip()
            else:
                print("\nSigned in from last time. Your username and password let it sign in again by itself if")
                print("the site signs it out on the way (kept in memory only, never saved). Press Enter to skip.")
                user = input("Username / email: ").strip()
            if not user:
                return
            pw = getpass.getpass("      Password (hidden): " if LOOK.on else "Password (hidden): ")
            if pw:
                CREDS.update(user=user, pw=pw)
            print()
        except (EOFError, KeyboardInterrupt):
            print()

    def has_site_cookies(self, ctx):
        try:
            return bool(ctx.cookies([self.start]))
        except Exception:  # noqa: BLE001
            return False

    def start_shows_sign_in(self, page):
        """Is the login really gone? Opens the start page, which worked when the run began: a
        sign-in form there (or a redirect to a sign-in address) means signed out."""
        mark = len(self.responses)
        check = self.start
        sp = (urlparse(self.start).path or "/").rstrip("/")
        if AUTH_FLOW_PATH.search(sp) or (self.a.login_url and (urlparse(self.a.login_url).path or "/").rstrip("/") == sp):
            check = self.flags.get("signed_in_page") or self.start    # the start page is a sign-in page
        try:
            page._sg_form = None
            page.goto(check, wait_until="domcontentloaded", timeout=60000)
            self.settle(page)
            if self.sign_in_state(page, check) == "out":
                return True
            u = urlparse(page.url)
            if (u.path or "/").rstrip("/") == (urlparse(check).path or "/").rstrip("/"):
                return False
            good = self.flags.get("signed_in_page")     # sent to a page with a 'Log in' link, and not the
            return bool(AUTH_FLOW_PATH.search(u.path or "")) or (     # one you get when signed in
                self.shows_signed_out(page) and not (good and self.same_page(page.url, good)))
        finally:
            self.drop.append((mark, len(self.responses)))      # not part of any page

    def login_ran_out(self, page):
        """A page was refused, or led to one with a 'Log in' link: has the login run out? Looks
        again at a page that showed you signed in (it presses nothing)."""
        if not self.flags.get("signed_in_sure"):
            return False                                # nothing to compare with
        mark = len(self.responses)
        try:
            page.goto(self.flags["signed_in_page"], wait_until="domcontentloaded", timeout=60000)
            self.settle(page)
            return self.shows_signed_out(page)
        except Exception:  # noqa: BLE001
            return False
        finally:
            self.drop.append((mark, len(self.responses)))      # not part of any page

    def login_wall(self, url, parent, depth):
        """A page that shows a sign-in form although the login works (the start page opens fine):
        it isn't open to your account - another plan or role, the site's own admin pages, a
        'sign in again to change your password' page. Noted, not saved; the run carries on."""
        with self.qlock:
            self.seen.add(url)
            if not any(x.get("type") == "walled" and x["url"] == url for x in self.skipped):
                self.skipped.append({"url": url, "page": parent or "", "type": "walled", "depth": depth,
                                     "why": "the site asks to sign in for this page although you're signed in - "
                                            "it's probably not part of your account (another plan or role, or "
                                            "the site's own admin pages)"})
        log("  this page asks to sign in although you're signed in (not part of your account?) - noted, "
            "carrying on")

    USER_BOX = ("input[type=email], input[autocomplete=username], input[autocomplete=email], "
                "input[name*=user i], input[name*=email i], input[name*=login i], input[name=log], "
                "input[id*=user i], input[id*=email i], input[id*=login i]")
    NOT_SEARCH = (":not([type=search]):not([type=hidden]):not([name*=search i]):not([id*=search i])"
                  ":not([placeholder*=search i]):not([aria-label*=search i])")

    def login_boxes(self, page):
        """The sign-in form: (its password box, its username box) - either may be None."""
        frames = [page.main_frame] + [f for f in page.frames if f is not page.main_frame][:8]
        for fr in frames:
            try:
                pw = fr.locator("input[type=password]:visible").first
                if pw.count():
                    form = pw.locator("xpath=ancestor::form[1]")
                    scope = form if form.count() else fr
                    for sel in (self.USER_BOX, "input[type=text], input[type=tel], input:not([type])"):
                        u = scope.locator(f":is({sel}){self.NOT_SEARCH}:visible").first
                        if u.count():
                            return pw, u
                    return pw, None
            except Exception:  # noqa: BLE001
                continue
        for fr in frames:                               # username first, password on the next step
            try:
                u = fr.locator(f":is({self.USER_BOX}){self.NOT_SEARCH}:visible").first
                if u.count():
                    return None, u
            except Exception:  # noqa: BLE001
                continue
        return None, None

    def find_login_form(self, page, seconds):
        end = time.monotonic() + seconds
        while True:
            pw, user = self.login_boxes(page)
            if pw is not None or user is not None or time.monotonic() > end:
                return pw, user
            page.wait_for_timeout(400)

    def click_sign_in_link(self, page):
        """No form on the page, but a 'Log in' button or link: press it (a sign-in window or page)."""
        rx = re.compile(r"^\s*(log\s?in|sign\s?in|login|signin|member(s)?\s+log\s?in|log\s?in\s+here|"
                        r"sign\s?in\s+here|account\s+log\s?in)\s*$", re.I)
        for role in ("link", "button"):
            try:
                loc = page.get_by_role(role, name=rx)
                for i in range(min(loc.count(), 4)):
                    el = loc.nth(i)
                    if el.is_visible():
                        self.press_sign_in(el)
                        try:
                            page.wait_for_load_state("domcontentloaded", timeout=15000)
                        except Exception:  # noqa: BLE001
                            pass
                        return True
            except Exception:  # noqa: BLE001
                continue
        return False

    def fill_login(self, page, user, pw):
        """Type the username and password into the site's sign-in form and send it. Every step
        waits a few seconds at most, and says plainly what it couldn't do."""
        pw_box, user_box = self.find_login_form(page, 12)
        if pw_box is None and user_box is None and self.click_sign_in_link(page):
            pw_box, user_box = self.find_login_form(page, 12)
        if pw_box is None and user_box is None:
            raise RuntimeError("couldn't find the sign-in form on the page")
        try:
            if pw_box is None:                          # two-step: the username first
                self.press_sign_in(user_box, "fill", user, timeout=8000)
                self.press_sign_in(user_box, "enter")
                end = time.monotonic() + 20
                while time.monotonic() < end:
                    page.wait_for_timeout(500)
                    pw_box, _ = self.login_boxes(page)
                    if pw_box is not None:
                        break
                if pw_box is None:
                    raise RuntimeError("the site didn't ask for a password after the username (a code, or "
                                       "'choose account'?)")
            elif user_box is not None:
                self.press_sign_in(user_box, "fill", user, timeout=8000)
            try:                                        # "remember me": the site keeps you signed in longer
                form = pw_box.locator("xpath=ancestor::form[1]")
                box = form.locator("input[type=checkbox][name*=remember i], input[type=checkbox][id*=remember i], "
                                   "input[type=checkbox][name*=keep i], input[type=checkbox][id*=keep i]").first
                if box.count() and box.is_visible() and not box.is_checked():
                    self.press_sign_in(box, "tick", timeout=3000)
            except Exception:  # noqa: BLE001
                pass
            self.press_sign_in(pw_box, "fill", pw, timeout=8000)
            before = page.url
            page._sg_form = urlparse(before).path or "/"
            self.press_sign_in(pw_box, "enter")
            page.wait_for_timeout(2500)
            try:
                still = page.url == before and pw_box.is_visible()
            except Exception:  # noqa: BLE001
                still = False
            if still:                                   # Enter didn't send it: press the form's button
                form = pw_box.locator("xpath=ancestor::form[1]")
                btn = form.locator("button[type=submit], input[type=submit], button:not([type])").first
                if not btn.count():
                    btn = page.get_by_role("button", name=re.compile(r"log\s?in|sign\s?in|continue|submit|next", re.I)).first
                if btn.count():
                    self.press_sign_in(btn)
        except PWTimeout as e:
            raise RuntimeError("the sign-in form didn't react") from e
        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except PWTimeout:
            pass

    def looks_logged_out(self, page, url):
        if urlparse(page.url).path == urlparse(url).path:
            return False
        try:
            return page.locator("input[type=password]:visible").count() > 0
        except Exception:  # noqa: BLE001
            return False

    def sent_to_public_page(self, page, url):
        """Signed out, some sites show no sign-in form: they send you to their public home page.
        Another address than asked for, with a 'Log in' link - although you were signed in."""
        return (bool(self.flags.get("signed_in_sure")) and not self.same_page(page.url, url)
                and self.shows_signed_out(page))

    # ---------- getting everything onto the page ----------
    def settle(self, page):
        """Wait until the page has finished loading: nothing still on its way for a third of a
        second. Video and audio that keep streaming, live connections, beacons and analytics are
        not counted (they never carry the site's content), so a page with a looping video or a
        chat widget is done in a moment instead of 15 seconds. It never waits longer than
        waiting for the whole network to go quiet would."""
        self.gate_rest()                             # (no pressed page is open any more: the guard is off)
        end = time.monotonic() + 15
        watched = getattr(page, "_sg_net", None) is not None
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return
            if watched:
                if self.net_quiet(page, 0.35):
                    return
                try:
                    page.wait_for_timeout(100)
                except Exception:  # noqa: BLE001
                    return
            else:
                try:
                    page.wait_for_load_state("networkidle", timeout=max(1, min(250, int(left * 1000))))
                    return                                        # the whole network is quiet
                except PWTimeout:
                    pass
                except Exception:  # noqa: BLE001
                    return
            STOP.check()

    def calm(self, page, most_ms, least_ms=100):
        """After a click: wait a moment, then only as long as something is still loading -
        instead of a fixed pause every time."""
        try:
            page.wait_for_timeout(least_ms)
            w = getattr(page, "_sg_net", None)
            if w is None:
                page.wait_for_timeout(max(0, most_ms - least_ms))
                return
            end = time.monotonic() + (most_ms - least_ms) / 1000
            while time.monotonic() < end and (self.loading(page) or time.monotonic() - w[1][0] < 0.15):
                page.wait_for_timeout(50)
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def watch_net(page):
        """Keep count of the page's requests still on their way, leaving out background traffic."""
        busy, mark = {}, [time.monotonic()]
        page._sg_net = (busy, mark)

        def start(r):
            if not background_request(r):
                busy[id(r)] = time.monotonic()
                mark[0] = time.monotonic()

        def end(r):
            if busy.pop(id(r), None) is not None:
                mark[0] = time.monotonic()

        def moved(frame):
            try:
                if frame == page.main_frame:
                    busy.clear()                  # a new page: the old one's requests are gone
            except Exception:  # noqa: BLE001
                pass
        page.on("request", start)
        page.on("requestfinished", end)
        page.on("requestfailed", end)
        page.on("framenavigated", moved)

    @staticmethod
    def loading(page):
        """Is something the page asked for still on its way? A request stopped by the guard, or
        one that became a download, never reports back: after 8 seconds it no longer counts."""
        w = getattr(page, "_sg_net", None)
        if not w:
            return False
        now = time.monotonic()
        for k, t in list(w[0].items()):
            if now - t > 8:
                w[0].pop(k, None)
        return bool(w[0])

    def net_quiet(self, page, quiet_for=0.5):
        """Nothing but background traffic for a moment, and the page itself has loaded."""
        w = getattr(page, "_sg_net", None)
        if not w or self.loading(page) or time.monotonic() - w[1][0] < quiet_for:
            return False
        try:
            return page.evaluate("document.readyState") == "complete"
        except Exception:  # noqa: BLE001
            return False

    SCROLL_JS = """() => {
        let inner = 0;
        window.scrollTo(0, document.body.scrollHeight);
        document.querySelectorAll('*').forEach(el => {
            if (el.scrollHeight > el.clientHeight + 50 && /(auto|scroll)/.test(getComputedStyle(el).overflowY)) {
                el.scrollTop = el.scrollHeight; inner++; }
        });
        return [document.body.scrollHeight, window.innerHeight, inner];
    }"""

    def scroll_everything(self, page):
        """Scroll to the bottom (and inner scroll areas) so lazy content loads. Each step waits
        only while something is loading; a page with nothing to scroll costs no time."""
        try:
            if not page.evaluate("() => !!document.body"):
                return
            last = -1
            for _ in range(60):
                h, view, inner = page.evaluate(self.SCROLL_JS)
                if h <= view + 4 and not inner and last < 0:
                    break                                 # the whole page is in view already
                self.calm(page, 1500, 120)
                h = page.evaluate("() => document.body.scrollHeight")
                if h == last:
                    break
                last = h
            page.evaluate("() => window.scrollTo(0, 0)")
        except Exception:  # noqa: BLE001
            pass

    MORE_MARK_JS = r"""(loadOnly) => {
      document.querySelectorAll('[data-sg-more]').forEach(e => e.removeAttribute('data-sg-more'));
      // with the live parts recorded, 'Show all' / 'View more' are left to the recorder (they open and close)
      const RX = loadOnly ? /^\s*load\s+(more|all)\b|^\s*more\s+(results|resources|items|lessons|units|activities)\s*$/i
                          : /^\s*(load|show|view|see)\s+(more|all)\b|^\s*more\s+(results|resources|items|lessons|units|activities)\s*$|^\s*load all\s*$/i;
      for (const e of document.querySelectorAll('button, [role=button], a')) {
        if (e.tagName === 'A') { const h = (e.getAttribute('href') || '').trim();
                                 if (h && h[0] !== '#' && !/^javascript:/i.test(h)) continue; }
        const t = ((e.innerText || '') + ' ' + (e.getAttribute('aria-label') || '')).trim();
        if (!RX.test(t)) continue;
        const r = e.getBoundingClientRect();
        if (r.width < 2 || r.height < 2 || e.disabled) continue;
        e.setAttribute('data-sg-more', '1');
        return true;
      }
      return false;
    }"""

    def click_load_more(self, page, url, depth=0):
        """'Load more' buttons in resource libraries: press until everything is listed."""
        size = "() => document.body ? document.body.innerHTML.length : 0"
        for _ in range(self.a.max_load_more):
            try:
                if not page.evaluate(self.MORE_MARK_JS, self.live_parts_on()):
                    return
                before = page.evaluate(size)
                self.click_mark = len(self.responses)
                got = self.press(page, page.locator("[data-sg-more]").first, settle=lambda: self.calm(page, 2500, 250))
                if self.note_press(url, depth, "", got):
                    return                            # a link to another page: it's on the list now
                if not self.same_page(page.url, url):
                    self.note_page(page.url, url, depth)
                    self.back_to(page, url)
                    return
                self.scroll_everything(page)
                if page.evaluate(size) == before:
                    return
            except Exception:  # noqa: BLE001
                return

    EXPAND_MARK_JS = with_never(r"""() => { /*NEVER*/
      document.querySelectorAll('[data-sg-x]').forEach(e => e.removeAttribute('data-sg-x'));
      const MORE = /show more|see more|read more|expand|show all|view more/i;
      const BAD = /submit|send|delete|remove|log ?out|sign ?out|buy|pay|purchase|cancel|reset|unenrol|subscribe/i;
      let i = 0;
      for (const e of document.querySelectorAll('[aria-expanded=false], button, [role=button]')) {
        const lab = (e.innerText || '') + ' ' + (e.getAttribute('aria-label') || '');
        if (e.getAttribute('aria-expanded') !== 'false' && !MORE.test(lab)) continue;
        if (BAD.test(lab) || NEVER(e.innerText) || NEVER(e.getAttribute('aria-label')) || NEVER(e.getAttribute('title')) ||
            (!/\p{L}{2,}/u.test(lab) && NEVER(ICON(e)))) continue;
        if (e.closest('header, nav, [role=navigation], [role=menubar], [role=banner], [role=menu], [role=tablist]')
            || e.hasAttribute('aria-haspopup')) continue;
        if (e.tagName === 'A') { const h = (e.getAttribute('href') || '').trim();
                                 if (h && h[0] !== '#' && !/^javascript:/i.test(h)) continue; }
        if (e.tagName === 'BUTTON' && e.closest('form') && (!e.getAttribute('type') || e.type === 'submit')) continue;
        const r = e.getBoundingClientRect();
        if (r.width < 2 || r.height < 2) continue;
        e.setAttribute('data-sg-x', String(i++));
        if (i >= 300) break;
      }
      return i;
    }""")

    def open_hidden_sections(self, page, url=None, depth=0):
        """Open accordions and 'show more' / 'read more' sections - never menus, forms or
        account actions. A 'Read more' that goes to another page is noted as a page."""
        try:
            page.evaluate("() => document.querySelectorAll('details:not([open])')"
                          ".forEach(d => d.open = true)")
            n = page.evaluate(self.EXPAND_MARK_JS)
        except Exception:  # noqa: BLE001
            return
        start = url or page.url
        for i in range(min(n, self.a.max_expand)):
            try:
                el = page.locator(f'[data-sg-x="{i}"]').first
                if el.count() and el.is_visible():
                    self.click_mark = len(self.responses)
                    got = self.press(page, el, timeout=1500, settle=lambda: self.calm(page, 400, 60))
                    self.note_press(start, depth, "", got)
                    if not self.same_page(page.url, start):
                        self.note_page(page.url, start, depth)
                        self.back_to(page, start)
                        return
            except Exception:  # noqa: BLE001
                continue
        self.open_icon_toggles(page, url, depth)

    ICON_TOGGLE_JS = with_never(r"""() => { /*NEVER*/
      document.querySelectorAll('[data-sg-xi]').forEach(e => e.removeAttribute('data-sg-xi'));
      const RX = /chevron|caret|arrow[-_ ]?down|angle[-_ ]?down|expand|accordion|toggle|collaps|disclosure|show[-_ ]?(more|video|content|section)|\bopen\b|plus|drop[-_ ]?down/i;
      const NO = /close|dismiss|remove|delete|menu|hamburger|\bnav|user|account|profile|search|cart|basket|notif|bell|setting|share|like|heart|star|bookmark|favou?rite|left|right|prev|next|back|\bup\b|log ?out|sign|play|pause|volume|mute|full ?-?screen|download|print|edit|copy|interactive|complet|\bdone\b|\bcheck|\bmark|follow|planner|enrol|\bsave/i;
      const descr = e => {
        const bits = [e.getAttribute('aria-label') || '', e.getAttribute('title') || '',
                      typeof e.className === 'string' ? e.className : '', e.getAttribute('data-testid') || '',
                      e.getAttribute('data-icon') || ''];
        e.querySelectorAll('svg, i, span, use, img').forEach(x => bits.push(x.getAttribute('class') || '',
            x.getAttribute('data-icon') || '', x.getAttribute('aria-label') || '',
            x.getAttribute('href') || x.getAttribute('xlink:href') || '', x.getAttribute('alt') || ''));
        return bits.join(' ');
      };
      const hidden = id => { const t = id && document.getElementById(id); if (!t) return false;
                             const r = t.getBoundingClientRect(); return r.height < 2 || !t.innerHTML.trim(); };
      let i = 0;
      for (const e of document.querySelectorAll('button, [role=button], [onclick], [tabindex="0"]')) {
        if (e.getAttribute('aria-expanded') === 'true' || e.hasAttribute('data-sg-tab') || e.hasAttribute('data-sg-x')) continue;
        if (e.closest('header, nav, footer, [role=navigation], [role=menubar], [role=menu], [role=dialog], [data-sg-slides], [data-sg-deckbox], form')) continue;
        if ((e.innerText || '').replace(/[\s⌄▾▼▿⌵˅+›>v]/g, '').length > 0) continue;   // has words: done elsewhere
        const r = e.getBoundingClientRect();
        if (r.width < 8 || r.height < 8 || r.width > 120 || r.height > 120) continue;
        if (e.checkVisibility && !e.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
        const d = descr(e);
        if (NO.test(d) || NEVER(e.getAttribute('aria-label')) || NEVER(e.getAttribute('title')) || NEVER(ICON(e))) continue;
        if (!RX.test(d) && !hidden(e.getAttribute('aria-controls'))) continue;
        e.setAttribute('data-sg-xi', String(i++));
        if (i >= 100) break;
      }
      return i;
    }""")

    def open_icon_toggles(self, page, url=None, depth=0):
        """Round ⌄ / + buttons with no words that open a section (e.g. the one hiding a video).
        If pressing one closes something instead, it is pressed again to open it back up."""
        try:
            n = page.evaluate(self.ICON_TOGGLE_JS)
        except Exception:  # noqa: BLE001
            return
        size = "() => document.body ? document.body.innerText.length : 0"
        start = url or page.url
        for i in range(min(n, self.a.max_expand)):
            try:
                el = page.locator(f'[data-sg-xi="{i}"]').first
                if not el.count() or not el.is_visible():
                    continue
                before = page.evaluate(size)
                self.click_mark = len(self.responses)
                got = self.press(page, el, timeout=1500, settle=lambda: self.calm(page, 600, 150))
                self.note_press(start, depth, "", got)
                if not self.same_page(page.url, start):
                    self.note_page(page.url, start, depth)
                    self.back_to(page, start)
                    return
                if page.evaluate(size) < before - 5:          # it closed something: open it again
                    self.press(page, el, timeout=1500, settle=lambda: page.wait_for_timeout(300))
            except Exception:  # noqa: BLE001
                continue

    def load_everything(self, page, url, depth=0):
        self.scroll_everything(page)
        self.click_load_more(page, url, depth)
        if self.live_parts_on():                     # they are recorded instead, so the copy opens
            page.evaluate("() => 0")                 # them the way the site does
        else:
            self.open_hidden_sections(page, url, depth)
        if not self.same_page(page.url, url):
            self.note_page(page.url, url, depth)
            self.back_to(page, url)
        self.scroll_everything(page)

    def back_to(self, page, url):
        self.drop.append((self.click_mark, len(self.responses)))   # those belong to another page
        try:
            page.go_back(timeout=20000)
            if not self.same_page(page.url, url):
                raise RuntimeError("not back yet")
        except Exception:  # noqa: BLE001
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
            except Exception:  # noqa: BLE001
                pass
        self.settle(page)

    # ---------- reading a page ----------
    COLLECT_JS = r"""() => {
        const abs = u => { try { return new URL(u, document.baseURI).href } catch(e) { return null } };
        const out = {links: [], images: [], videos: [], audio: [], frames: [], files: []};
        document.querySelectorAll('a[href], area[href]').forEach(a => {
            const h = abs(a.getAttribute('href'));
            let t = (a.innerText || a.title || a.getAttribute('aria-label') || '').trim();
            if (t.length < 3) {
                const own = t;
                for (let n = a.parentElement, d = 0; n && d < 5; d++, n = n.parentElement) {
                    const x = (n.innerText || '').replace(/\s+/g, ' ').trim();
                    if (x.length - own.length >= 3) { if (x.length <= 400) t = (own ? own + ' · ' : '') + x.slice(0, 160); break; }
                }
            }
            if (h) out.links.push([h, t.slice(0, 200), a.hasAttribute('download')]);
        });
        document.querySelectorAll('[data-href],[data-url],[data-link],[data-file],[data-download]').forEach(e => {
            const v = e.dataset.href || e.dataset.url || e.dataset.link || e.dataset.file || e.dataset.download;
            const h = v && /[\/.]/.test(v) ? abs(v) : null;
            if (h) out.links.push([h, (e.innerText || '').trim().slice(0, 200), false]);
        });
        const bestSrcset = s => {
            let best = null, bw = -1;
            (s || '').split(',').forEach(p => {
                const [u, w] = p.trim().split(/\s+/);
                const n = parseFloat(w) || 1;
                if (u && n > bw) { bw = n; best = u; }
            });
            return best;
        };
        document.querySelectorAll('img, picture source, image, input[type=image]').forEach(i => {
            [i.currentSrc, i.getAttribute('src'), i.getAttribute('href'),
             i.getAttribute('xlink:href'), i.dataset && (i.dataset.src || i.dataset.original
             || i.dataset.lazySrc), bestSrcset(i.getAttribute('srcset')),
             bestSrcset(i.dataset && i.dataset.srcset)]
              .forEach(u => { const a = u && abs(u); if (a) out.images.push(a); });
        });
        document.querySelectorAll('*').forEach(e => {
            const bg = getComputedStyle(e).backgroundImage;
            if (bg && bg !== 'none') {
                const m = bg.match(/url\(["']?([^"')]+)["']?\)/g) || [];
                m.forEach(x => { const u = abs(x.replace(/^url\(["']?|["']?\)$/g, ''));
                                 if (u) out.images.push(u); });
            }
        });
        document.querySelectorAll('video, video source, video track').forEach(v => {
            [v.currentSrc, v.getAttribute('src'), v.getAttribute('poster'),
             v.dataset && v.dataset.src].forEach(u => { const a = u && abs(u);
                if (a) (/\.(vtt|srt)(\?|$)/i.test(a) ? out.files : out.videos).push(a); });
        });
        document.querySelectorAll('audio, audio source').forEach(v => {
            [v.currentSrc, v.getAttribute('src')].forEach(u => { const a = u && abs(u);
                if (a) out.audio.push(a); });
        });
        document.querySelectorAll('iframe[src], frame[src], embed[src], object[data]').forEach(f => {
            const u = abs(f.getAttribute('src') || f.getAttribute('data'));
            if (u) out.frames.push([u, f.title || f.getAttribute('aria-label') || '']);
        });
        return out;
    }"""

    QUIZ_JS = r"""() => {
        const text = e => (e ? (e.innerText || e.textContent || '').trim().replace(/\s+/g, ' ') : '');
        const labelFor = inp => {
            if (inp.id) { const l = document.querySelector('label[for="' + CSS.escape(inp.id) + '"]');
                          if (l) return text(l); }
            const l = inp.closest('label'); if (l) return text(l);
            return text(inp.parentElement).slice(0, 300) || inp.value || '';
        };
        const groups = {};
        const order = [];
        document.querySelectorAll('input[type=radio], input[type=checkbox]').forEach(inp => {
            const key = inp.name || ('_' + order.length);
            if (!groups[key]) { groups[key] = {inputs: []}; order.push(key); }
            groups[key].inputs.push(inp);
        });
        const qs = [];
        order.forEach(k => {
            const g = groups[k]; const first = g.inputs[0];
            let q = '';
            const fs = first.closest('fieldset');
            if (fs && fs.querySelector('legend')) q = text(fs.querySelector('legend'));
            if (!q) {
                let box = first.parentElement;
                for (let i = 0; i < 6 && box; i++, box = box.parentElement) {
                    if (g.inputs.every(x => box.contains(x))) {
                        const h = box.querySelector('h1,h2,h3,h4,h5,h6,legend,.question,[class*=question],p,strong');
                        if (h && !h.contains(first)) { q = text(h); break; }
                    }
                }
            }
            qs.push({question: q, multiple: first.type === 'checkbox',
                     options: g.inputs.map(i => ({label: labelFor(i), checked: i.checked}))});
        });
        document.querySelectorAll('textarea, input[type=text], input[type=number], select').forEach(inp => {
            if (inp.closest('header, nav, [role=search]')) return;
            const name = (inp.name || '') + (inp.id || '') + (inp.placeholder || '');
            if (/search|email|user|pass|login|filter|sort/i.test(name)) return;
            let q = '';
            if (inp.id) { const l = document.querySelector('label[for="' + CSS.escape(inp.id) + '"]');
                          if (l) q = text(l); }
            if (!q) q = text(inp.closest('label')) || inp.placeholder || inp.name || '';
            const opts = inp.tagName === 'SELECT' ? [...inp.options].map(o => ({label: text(o), checked: o.selected})) : [];
            qs.push({question: q, multiple: false, options: opts, free_text: inp.tagName !== 'SELECT'});
        });
        return qs;
    }"""

    MAIN_HTML_JS = r"""() => {
      const b = document.body || document.documentElement;
      let m = document.querySelector('main, [role=main]');
      if (!m || (m.innerText || '').length < 0.5 * (b.innerText || '').length) m = b;
      const c = m.cloneNode(true);
      c.querySelectorAll('script, style, noscript, template, svg').forEach(e => e.remove());
      return c.outerHTML;
    }"""

    def content_frames(self, page):
        return [fr for fr in page.frames if fr == page.main_frame or not is_player(fr.url)]

    def link_frames(self, page):
        return [fr for fr in page.frames
                if fr == page.main_frame or not (is_player(fr.url) or self.external(fr.url))]

    def frames_markdown(self, page, frames):
        parts = []
        for fr in frames:
            try:
                html = fr.evaluate(self.MAIN_HTML_JS)
            except Exception:  # noqa: BLE001
                continue
            if html_to_md:
                txt = html_to_md(html, heading_style="ATX")
            else:
                try:
                    txt = fr.evaluate("() => document.body ? document.body.innerText : ''")
                except Exception:  # noqa: BLE001
                    txt = ""
            txt = re.sub(r"\n{3,}", "\n\n", txt).strip()
            if txt:
                label = "" if fr == page.main_frame else \
                    f"\n\n---\n## (inside embedded frame: {fr.url})\n\n"
                parts.append(label + txt)
        return "\n".join(parts)

    def extract_quiz(self, frames):
        q = []
        for fr in frames:
            try:
                q += fr.evaluate(self.QUIZ_JS)
            except Exception:  # noqa: BLE001
                pass
        return q

    def collect(self, frames):
        found = {"links": [], "images": [], "videos": [], "audio": [], "frames": [], "files": []}
        for fr in frames:
            try:
                r = fr.evaluate(self.COLLECT_JS)
                for k in found:
                    found[k] += r.get(k, [])
            except Exception:  # noqa: BLE001
                pass
        return found

    def screenshot(self, page, path):
        """The whole page as a picture (JPEG: quick to make and a tenth of the size of a PNG)."""
        if self.a.no_screenshots:
            return
        path = Path(path).with_suffix(".jpg")
        try:
            page.screenshot(path=str(path), full_page=True, timeout=60000, type="jpeg", quality=80)
        except Exception:  # noqa: BLE001
            try:
                page.screenshot(path=str(path), timeout=30000, type="jpeg", quality=80)
            except Exception:  # noqa: BLE001
                pass

    def media_from(self, responses):
        """Files the page loaded in the background (but never from Vimeo/YouTube players)."""
        out = []
        for r in list(responses):
            try:
                if r.status >= 300 and r.status != 304:
                    continue
                ct = r.headers.get("content-type", "")
                k = kind_of(r.url, ct)
                if not k or is_player(r.url):
                    continue
                if k == "documents" and (re.search(r"json|xml|javascript|text/plain", ct)
                                         or ext_of(r.url) in (".json", ".xml")):
                    continue                    # background data: kept in source/ instead
                fu = r.frame.url if r.frame else ""
                if is_player(fu) or self.external(fu):
                    continue
                out.append((r.url, ct))
            except Exception:  # noqa: BLE001
                continue
        return out

    # ---------- the list: everything found, nothing downloaded yet ----------
    def add_item(self, url=None, kind=None, page=None, label="", how="link", iid=None, **extra):
        with self.qlock:                         # several agents add to the list at once
            return self._add_item(url, kind, page, label, how, iid, **extra)

    def _add_item(self, url=None, kind=None, page=None, label="", how="link", iid=None, **extra):
        n = None
        if url:
            n = normalize(url)
            if not n or ext_of(n) in SEGMENT_EXT or is_player(n):
                return None
            iid = file_key(n)
            if (kind or kind_of(n)) == "stream":
                iid = stream_key(n)
                if iid in self.hls_children:     # one quality of a video already on the list
                    return None
                if file_key(n) in self.items:    # listed by an older version
                    iid = file_key(n)
                elif iid in self.items and self.items[iid]["status"] != "saved":
                    self.items[iid]["url"] = n   # the newest link: its token is the freshest
        if not iid:
            return None
        it = self.items.get(iid)
        if it:
            if how in ("link", "page") and it["how"] in ("data", "network"):
                it["how"] = how
            if page and page not in it["pages"] and len(it["pages"]) < 30:
                it["pages"].append(page)
            if label and not it.get("label"):
                it["label"] = label.strip()[:200]
            return it
        if (kind or "") in ("images",) and self.a.no_images:
            return None
        if (kind or "") in ("videos", "stream") and self.a.no_videos:
            return None
        it = {"id": iid, "url": n, "kind": kind or (kind_of(n) if n else None) or "documents",
              "how": how, "page": page, "pages": [page] if page else [],
              "label": (label or "").strip()[:200], "name": "", "size": 0, "status": "listed",
              "path": "", "why": "", "tries": 0}
        it.update(extra)
        if self.phase in ("download", "done"):
            it["late"] = True                 # found after LIST.csv was made (inside a presentation)
        self.items[iid] = it
        return it

    @staticmethod
    def add_via(it, via):
        if it is not None and via and via.get("finder") != "none":
            vias = it.setdefault("vias", [])
            if via not in vias and len(vias) < 20:
                vias.append(via)

    def item_name(self, it):
        if it.get("name"):
            return it["name"]
        if it.get("url"):
            b = unquote(urlparse(it["url"]).path.rsplit("/", 1)[-1])
            if b:
                return b
        return it.get("label") or it["id"][:60]

    def record_found(self, found, url, depth):
        """Put what a page shows on the list: pages to visit, files, other websites."""
        for u in found["images"]:
            self.add_item(u, "images", url, how="page")
        for u in found["videos"]:
            self.add_item(u, kind_of(u) or "videos", url, how="page")
        for u in found["audio"]:
            self.add_item(u, "audio", url, how="page")
        for u in found["files"]:
            self.add_item(u, "documents", url, how="page")
        for href, text, is_dl in found["links"]:
            n = normalize(href)
            if not n:
                continue
            if is_player(n) or self.external(n):
                self.add_embed(url, n, text)
                continue
            k = kind_of(n)
            same_site = urlparse(n).netloc.lower() in self.allowed_hosts
            if is_dl or k:
                self.add_item(n, k or "documents", url, text, how="link")
            elif not same_site:
                self.add_outside(n, url, text)
            elif self.in_scope(n) and not (CHANGES_ADDRESS.search(n) and NEVER_PRESS.search(text)):
                pu = urlparse(n)
                if DOWNLOADISH.search(pu.path + ("?" + pu.query if pu.query else "")):
                    self.add_item(n, "documents", url, text, how="link", maybe_page=True)
                else:
                    self.queue_page(n, url, depth + 1)
        for u, title in found["frames"]:
            n = normalize(u)
            if not n:
                continue
            if is_player(n) or self.external(n):
                self.add_embed(url, n, title)
            elif urlparse(n).netloc.lower() not in self.allowed_hosts:
                self.add_outside(n, url, title)
            else:
                self.queue_page(n, url, depth + 1)

    PLAY_JS = r"""async () => {
      const sleep = ms => new Promise(r => setTimeout(r, ms));
      let n = 0;
      const vids = [...document.querySelectorAll('video')].slice(0, 20);
      for (const v of vids) {              // all at once: each asks for its file within a moment
        try {
          v.muted = true;
          v.scrollIntoView({block: 'center'});
          const p = v.play(); if (p && p.catch) p.catch(() => {});
          n++; await sleep(150);
        } catch (e) {}
      }
      if (vids.length) await sleep(2000);
      vids.forEach(v => { try { v.pause(); } catch (e) {} });
      const RX = /(^|[-_\s])play([-_\s]|$)|^play( video)?$/i;
      const btns = [...document.querySelectorAll('.vjs-big-play-button, .plyr__control--overlaid, [class*=play i], [aria-label*=play i], [title*=play i]')]
        .filter(e => { const r = e.getBoundingClientRect(); if (r.width < 10 || r.height < 10) return false;
          if (e.closest('a[href], form')) return false;
          const lab = [typeof e.className === 'string' ? e.className : '', e.getAttribute('aria-label') || '', e.getAttribute('title') || ''].join(' ');
          return RX.test(lab) && !/playlist|display|replay|autoplay|player-?(wrap|container)/i.test(lab); }).slice(0, 5);
      document.querySelectorAll('[data-cb-play]').forEach(e => e.removeAttribute('data-cb-play'));
      btns.forEach((b, i) => b.setAttribute('data-cb-play', String(i)));
      return [n, btns.length];
    }"""
    PAUSE_JS = r"""() => { document.querySelectorAll('[data-cb-play]').forEach(e => e.removeAttribute('data-cb-play'));
      document.querySelectorAll('video').forEach(v => { try { v.pause(); } catch (e) {} }); }"""

    def play_videos(self, page, url=None, depth=0):
        """Like a video-download browser extension, for the site's OWN videos: play each one
        for a moment so the browser asks for its file, which the network capture then sees.
        Vimeo / YouTube players are left alone - those videos stay streamed."""
        n = 0
        for fr in self.link_frames(page):
            try:
                played, buttons = fr.evaluate(self.PLAY_JS) or (0, 0)
                n += played
                for k in range(buttons):              # a file it asks for is noted, not fetched
                    try:
                        got = self.press(page, fr.locator(f'[data-cb-play="{k}"]').first, how="script",
                                         settle=lambda: page.wait_for_timeout(300 if k < buttons - 1 else 2000))
                        self.note_press(url or self.canon(strip_frag(page.url)), depth, "", got)
                        n += 1
                    except Exception:  # noqa: BLE001
                        continue
                if buttons:
                    fr.evaluate(self.PAUSE_JS)
            except Exception:  # noqa: BLE001
                pass
        if n:
            page.wait_for_timeout(500)

    # ---------- allowance (staying within the site's download limit) ----------
    @staticmethod
    def period_key_for(period):
        if period == "month":
            return time.strftime("%Y-%m")
        if period == "week":
            return time.strftime("%G-W%V")
        if period == "run":
            return RUN_KEY
        return time.strftime("%Y-%m-%d")

    def period_key(self):
        return self.period_key_for(self.a.limit_period)

    def downloads_allowed(self):
        return not self.limit_hit and not (self.a.max_downloads and self.dl_used >= self.a.max_downloads)

    def new_period(self):
        """A new day (week, month) has started: a fresh allowance. (Call it holding self.lock.)"""
        key = self.period_key()
        if key != self.period:
            self.period, self.dl_used = key, 0

    def allowance_back(self):
        """Your own allowance was used up, but there is room again (a new day): carry on."""
        with self.lock:
            self.new_period()
            if self.limit_hit and self.limit_hit == self.allowance_reason() and self.dl_used < self.a.max_downloads:
                self.limit_hit = None
                return True
        return False

    def reserve_download(self):
        """May one more file be downloaded now? Keeps within your allowance. Every download that
        counts takes its unit here, and release_download ends it. When the last unit is taken by
        a file still on its way, this waits: if that one fails, its unit is free again."""
        me = threading.get_ident()
        while True:
            with self.lock:
                if self.limit_hit:
                    return False
                self.new_period()
                if not self.a.max_downloads or self.dl_used < self.a.max_downloads:
                    self.dl_used += 1
                    self.on_their_way[me] = self.period
                    return True
                if all(lane == me for lane in self.on_their_way):
                    self.on_limit(self.allowance_reason())
                    return False
            if STOP.halt.is_set():
                return False
            STOP.check()
            time.sleep(0.2)

    def release_download(self, saved=False):
        """The end of this lane's download. A file that was saved keeps its unit; anything else
        gives it back. A file that took no unit (taken from a pack, an image) changes nothing."""
        with self.lock:
            period = self.on_their_way.pop(threading.get_ident(), None)
            if period == self.period and not saved:       # (yesterday's unit is not taken off today)
                self.dl_used = max(0, self.dl_used - 1)

    def count_downloads(self, n):
        with self.lock:
            self.new_period()
            self.dl_used += n
            if self.a.max_downloads and self.dl_used >= self.a.max_downloads:
                self.on_limit(self.allowance_reason())

    def allowance_reason(self):
        per = {"day": "today", "week": "this week", "month": "this month", "run": "this run"}
        return f"reached your allowance of {self.a.max_downloads} downloads {per.get(self.a.limit_period, '')}".strip()

    def on_limit(self, reason):
        if self.limit_hit:
            return
        self.limit_hit = reason
        log(f"DOWNLOAD LIMIT: {reason}.")
        log("  No more files will be downloaded now (pages, text, slides and the offline copy are "
            "still saved). Run again after your limit resets - it carries on from here.")

    def limit_message(self, text):
        """The words where the site says the download limit is used up, or None."""
        clean = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or ""))
        m = LIMIT_HIT.search(clean)
        return clean[max(0, m.start() - 60): m.end() + 60].strip() if m else None

    @staticmethod
    def peek(r, size=60000):
        try:
            return r.raw.read(size, decode_content=True).decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def page_text(p):
        try:
            return p.evaluate("() => document.body ? document.body.innerText : ''") or ""
        except Exception:  # noqa: BLE001
            return ""

    # ---------- downloads (step 3 only) ----------
    def sync_cookies(self, context):
        jar = requests.cookies.RequestsCookieJar()
        for c in context.cookies():
            jar.set(c["name"], c["value"], domain=c["domain"], path=c["path"], secure=bool(c.get("secure")))
        self.http.cookies = jar               # one swap: downloads in flight keep the old jar

    def file_for(self, url):
        n = normalize(url) if url and url.startswith("http") else None
        it = self.items.get(file_key(n)) if n else None
        return it if it and it.get("status") == "saved" and it.get("path") else None

    def tmp_path(self, name):
        return self.tmp_dir / f"{uuid.uuid4().hex}{Path(name).suffix[:10]}"

    @staticmethod
    def unique_path(path, salt):
        if not path.exists():
            return path
        return path.with_name(f"{path.stem}__{short_hash(salt, 6)}{path.suffix}")

    def pick_name(self, url, resp, label, kind):
        name = ""
        cd = resp.headers.get("content-disposition", "")
        m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)|filename=\"?([^\";]+)", cd, re.I)
        if m:
            name = unquote((m.group(1) or m.group(2)).strip().strip('"'))
        if not name:
            name = unquote(urlparse(url).path.rsplit("/", 1)[-1])
        stem, ext = os.path.splitext(name)
        if not ext or len(ext) > 6:
            ct = resp.headers.get("content-type", "").split(";")[0].strip()
            ext = mimetypes.guess_extension(ct) or ext or ""
        if (not stem or stem.lower() in ("download", "file", "index", "export")) and label and len(label) > 3:
            stem = label
        return safe_name(stem or "file", 90) + ext.lower()

    def type_dir(self, folder, kind, name):
        """Files/<type>/<the page's place on the site>/: every PDF together, every video
        together ... and inside each, the same order as the website."""
        try:
            rel = Path(folder).relative_to(self.out / "site")
        except ValueError:
            rel = Path(Path(folder).name)
        return self.out / "Files" / file_type(kind, name) / rel

    def register_file(self, tmp, folder, kind, name, page_url, sha=None):
        """Move a finished download into place - or drop it if this exact file is already saved."""
        sha = sha or sha1_file(tmp)
        size = tmp.stat().st_size
        with self.file_lock:                  # two agents never pick the same name for two files
            old = self.hashes.get(sha)
            if old and (self.out / old).exists():
                tmp.unlink(missing_ok=True)
                rel = old
            else:
                dest = self.unique_path(self.fit(self.type_dir(folder, kind, name) / name), sha)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(tmp), str(dest))
                rel = str(dest.relative_to(self.out))
                self.hashes[sha] = rel
        return {"path": rel, "kind": kind, "bytes": size, "page": page_url}

    def count_bytes(self, n):
        with self.lock:
            self.bytes_in = getattr(self, "bytes_in", 0) + n

    def speed(self):
        """Bytes a second over the last few seconds (all agents together)."""
        now = time.monotonic()
        with self.lock:
            marks = self.__dict__.setdefault("_speed_marks", [])
            marks.append((now, getattr(self, "bytes_in", 0)))
            while len(marks) > 2 and now - marks[0][0] > 6:
                marks.pop(0)
            (t0, b0), total = marks[0], marks[-1][1]
        return (total - b0) / (now - t0) if now - t0 >= 1 else 0.0

    def download_file(self, url, kind, label, folder, page_url):
        """One file over HTTP, at the connection's full speed. If the connection drops in the
        middle, it waits for it to come back and carries on from where the file stopped; if the
        site is busy (an error 5xx) or asks to slow down, it waits and tries again."""
        headers = {"Referer": page_url or self.start, "User-Agent": self.user_agent}
        tmp, done, size, encoded = None, 0, 0, False
        name = real = None
        digest = hashlib.sha1()
        tries = slow = 0
        while True:
            tries += 1
            NET.ready()
            h = dict(headers)
            if tmp is not None and done:
                h["Range"] = f"bytes={done}-"
            try:
                r = self.http.get(url, headers=h, stream=True, timeout=(20, 120), allow_redirects=True)
            except requests.RequestException as e:
                if tries >= 7:
                    if tmp is not None:
                        tmp.unlink(missing_ok=True)
                    raise RuntimeError(plain_error(e)) from e
                NET.wait()
                time.sleep(min(30.0, 1.5 * tries * tries))
                continue
            with r:
                refusal = self.peek(r) if r.status_code in (400, 401, 403) else ""
                if r.status_code == 429 or (len(refusal) < 4000 and TOO_FAST.search(refusal)):
                    # "slow down": every agent waits, then again
                    slow += 1
                    if slow > 4:
                        self.on_limit(f"the site keeps saying 'too many requests' (HTTP {r.status_code})")
                        raise LimitReached()
                    ra = r.headers.get("retry-after", "")
                    wait = min(int(ra), 120) if ra.isdigit() else 20 * slow
                    log(f"  the site asked to slow down - waiting {wait} s")
                    NET.slow_down(wait)
                    tries -= 1
                    continue
                if (r.status_code >= 500 or r.status_code in (408, 425)) and tries < (3 if r.status_code == 500 else 6):
                    time.sleep(min(30.0, 2.0 * tries * tries))   # the site is busy for a moment
                    continue
                if r.status_code == 416 and tmp is not None and done:
                    break                                   # nothing left to send: it's all here
                if r.status_code >= 400:
                    if tmp is not None:
                        tmp.unlink(missing_ok=True)
                    msg = self.limit_message(refusal or self.peek(r))
                    if msg:
                        self.on_limit(f'the site says "{msg}"')
                        raise LimitReached()
                    if r.status_code in (404, 410) and self.site and not getattr(self._alt_guard, "on", False):
                        for alt in self.site.alt_urls(url):    # the same file where the site's sister has it
                            self._alt_guard.on = True
                            try:
                                res = self.download_file(alt, kind, label, folder, page_url)
                            except (LimitReached, SkipFile):
                                raise
                            except Exception:  # noqa: BLE001
                                continue
                            finally:
                                self._alt_guard.on = False
                            log(f"  {Path(urlparse(url).path).name}: not on this site - saved from "
                                f"{urlparse(alt).netloc}, where the same file is")
                            return res
                    raise RuntimeError(f"HTTP {r.status_code}")
                if tmp is None:                             # the first answer: what is it?
                    ct = r.headers.get("content-type", "")
                    if ct.startswith(("text/html", "application/xhtml")):
                        body = self.peek(r)
                        short = len(re.sub(r"<[^>]+>|\s+", "", body)) < 4000
                        msg = self.limit_message(body) if (kind_of(url) or short) else None
                        if msg:                               # a "limit reached" page instead of the file
                            self.on_limit(f'the site says "{msg}"')
                            raise LimitReached()
                        raise NotAFile("the site sent a web page instead of the file")
                    real = kind_of(r.url, ct) or kind_of(url, ct) or kind or "documents"
                    if real == "stream":
                        r.close()
                        return self.download_stream(url, folder, page_url)
                    size = int(r.headers.get("content-length") or 0)
                    encoded = bool(r.headers.get("content-encoding"))
                    name = self.pick_name(r.url, r, label, real)
                    tmp = self.tmp_path(name)
                    mode = "wb"
                elif r.status_code == 206:
                    mode = "ab"                             # carrying on where it stopped
                else:
                    done, mode = 0, "wb"                    # the site sent all of it again
                    digest = hashlib.sha1()
                try:
                    with open(tmp, mode) as f:
                        for chunk in r.iter_content(1024 * 256):
                            if chunk:
                                f.write(chunk)
                                digest.update(chunk)
                                done += len(chunk)
                                self.count_bytes(len(chunk))
                                if STOP.halt.is_set():
                                    STOP.check()
                except requests.RequestException as e:      # the connection dropped mid-file
                    if tries >= 9:
                        tmp.unlink(missing_ok=True)
                        raise RuntimeError(f"download cut off ({plain_error(e)})") from e
                    NET.wait()
                    time.sleep(min(20.0, 1.0 * tries))
                    continue
            if size and not encoded and done < size:        # it ended early: get the rest
                if tries >= 9:
                    tmp.unlink(missing_ok=True)
                    raise RuntimeError(f"download cut off ({done} of {size} bytes)")
                NET.wait()
                continue
            break
        if real == "images" and done < self.a.min_image_bytes:
            tmp.unlink(missing_ok=True)
            raise SkipFile("tiny image")
        return self.register_file(tmp, folder, real, name, page_url, sha=digest.hexdigest())

    def download_stream(self, url, folder, page_url):
        """HLS (.m3u8) / DASH (.mpd) streams of the site's own videos. Encrypted or DRM
        streams are NOT broken into - they are listed in the report instead."""
        headers = {"Referer": page_url or self.start, "User-Agent": self.user_agent}
        r = self.http.get(url, headers=headers, timeout=60)
        if r.status_code >= 400:
            msg = self.limit_message(r.text[:60000])
            if r.status_code == 429 or msg:
                self.on_limit(f'the site says "{msg}"' if msg else "the site says 'too many requests' (HTTP 429)")
                raise LimitReached()
            raise RuntimeError(f"HTTP {r.status_code}")
        body = r.text
        if "#EXT-X-STREAM-INF" in body:            # master playlist: check the best variant
            best, bw = None, -1
            lines = body.splitlines()
            for i, line in enumerate(lines):
                if line.startswith("#EXT-X-STREAM-INF"):
                    m = re.search(r"BANDWIDTH=(\d+)", line)
                    b = int(m.group(1)) if m else 0
                    if i + 1 < len(lines) and b > bw:
                        bw, best = b, urljoin(r.url, lines[i + 1].strip())
            if best:
                body += "\n" + self.http.get(best, headers=headers, timeout=60).text
        if (re.search(r"#EXT-X-(SESSION-)?KEY:(?!.*METHOD=NONE)", body)
                or "ContentProtection" in body or "cenc:" in body):
            raise RuntimeError("protected/encrypted video stream - can't be saved; "
                               "watch it on the site or ask the owner for the file")
        parts = re.split(r"\s+[|\u2013\u2014-]\s+|\s*\|\s*", (self.page_index.get(page_url) or {}).get("title") or "")
        title = " - ".join(parts[:-1] if len(parts) > 1 else parts).strip()     # without " | Site name"
        name = safe_name(f"{title or 'video'} - video {short_hash(stream_key(url))[:6]}", 110) + ".mp4"
        try:
            yd = self.get_ytdlp()
        except Exception:  # noqa: BLE001
            yd = None
        played_from = [url, r.url] + [urljoin(r.url, m.strip()) for m in re.findall(
            r'^[^#\s<]\S*|(?<=URI=")[^"]+|(?<=<BaseURL>)[^<]+', body, re.M)]
        if yd is not None:
            try:
                f = self.stream_with_ytdlp(yd, url, page_url, played_from)
                res = self.register_file(f, folder, "videos", name, page_url)
                self.keep_captions(f.parent, self.out / res["path"])
                shutil.rmtree(f.parent, ignore_errors=True)
                return res
            except (LimitReached, KeyboardInterrupt):
                raise
            except Exception as e:  # noqa: BLE001
                if re.search(r"\b(401|403|410)\b|DRM", str(e)) or not self.ffmpeg:
                    raise
        if not self.ffmpeg:
            raise RuntimeError("video stream found but ffmpeg is not installed")
        tmp = self.tmp_dir / f"{uuid.uuid4().hex}.mp4"
        cookies = self.ffmpeg_cookies(played_from)
        hdr = f"Referer: {page_url or self.start}\r\nUser-Agent: {self.user_agent}\r\n"
        log("  saving a video stream (this can take a while)")
        p = subprocess.run([self.ffmpeg, "-y", "-loglevel", "error", "-headers", hdr,
                            *(["-cookies", cookies] if cookies else []),
                            "-i", url, "-c", "copy", "-bsf:a", "aac_adtstoasc", str(tmp)],
                           capture_output=True, text=True)
        if p.returncode != 0 or not tmp.exists():
            tmp.unlink(missing_ok=True)
            raise RuntimeError("ffmpeg failed: " + p.stderr[-300:])
        return self.register_file(tmp, folder, "videos", name, page_url)

    def ffmpeg_cookies(self, urls):
        """The cookies as ffmpeg takes them: each one only for the host it belongs to."""
        lines = {}
        for u in urls:
            pu = urlparse(u or "")
            host = re.sub(r":80$" if pu.scheme == "http" else r":443$", "", pu.netloc.rpartition("@")[2])
            if not u.startswith("http") or not host:
                continue
            try:
                got = requests.cookies.get_cookie_header(self.http.cookies, requests.Request("GET", u).prepare())
            except Exception:  # noqa: BLE001
                continue
            for pair in (got or "").split("; "):
                if "=" in pair:
                    lines[f"{pair}; path=/; domain={host};"] = True
        return "\n".join(lines)

    def sweep_private(self):
        """What a stopped run left behind that could hold a login: its cookie files and the browser's
        cache, in the private folder - and in the copy's folder, where older versions had them."""
        shutil.rmtree(self.private_tmp, ignore_errors=True)
        shutil.rmtree(self.tmp_dir / "browser" / "cache", ignore_errors=True)
        old = time.time() - 6 * 3600                    # another copy may be running right now: only
        mine = list(self.tmp_dir.glob("cookies-*.txt"))       # what is old is taken from the others
        for f in mine + list(self.private_tmp.parent.glob("*/cookies-*.txt")):
            try:
                if f in mine or f.stat().st_mtime < old:
                    f.unlink()
            except OSError:
                pass

    def cookies_for(self, urls):
        """The cookies the video downloader needs for these addresses, and no others: those of their
        hosts - for the site's own, all the site's cookies (its player may ask another of its hosts)."""
        hosts = set()
        for u in urls:
            h = (urlparse(u or "").hostname or "").lower()
            if h:
                parts = h.split(".")
                two = len(parts) > 2 and len(parts[-1]) == 2 and re.fullmatch(r"co|com|org|net|ac|edu|gov", parts[-2])
                base = h if re.fullmatch(r"[\d.]+", h) else ".".join(parts[-3 if two else -2:])
                hosts |= {h, base, f"www.{base}"}
        if hosts & {"youtu.be", "youtube-nocookie.com"}:
            hosts |= {"youtube.com", "www.youtube.com"}
        own = {h.split(":")[0].lower() for h in self.allowed_hosts}
        if hosts & own:
            hosts |= own

        def belongs(c):
            d = (c.domain or self.host.split(":")[0]).lower()
            return d.lstrip(".") in hosts or (d.startswith(".") and any(h.endswith(d) for h in hosts))
        return [c for c in self.http.cookies if belongs(c)]

    def cookie_jar(self, *urls):
        """The login for these addresses as a cookie file for the video downloader: in the private
        folder, never in the copy's; deleted right after use."""
        cookies = self.cookies_for(urls)
        if not cookies:
            return None
        jar = self.private_tmp / f"cookies-{uuid.uuid4().hex[:6]}.txt"
        try:
            self.private_tmp.mkdir(parents=True, exist_ok=True)
            with open(os.open(jar, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
                f.write("# Netscape HTTP Cookie File\n")
                for c in cookies:
                    f.write("\t".join([c.domain or self.host, "TRUE" if (c.domain or "").startswith(".") else "FALSE",
                                       c.path or "/", "TRUE" if c.secure else "FALSE", str(int(c.expires or 0)),
                                       c.name, c.value or ""]) + "\n")
            return jar
        except OSError:
            jar.unlink(missing_ok=True)
            return None

    def video_format(self):
        """yt-dlp's choice of quality: the best up to --video-quality (or the very best)."""
        q = str(getattr(self.a, "video_quality", "1080") or "1080").lower().rstrip("p")
        if q in ("best", "max", "0", "all"):
            return "bv*+ba/b" if self.ffmpeg else "b"
        h = int(q) if q.isdigit() else 1080
        return (f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b" if self.ffmpeg else f"b[height<={h}]/b")

    def caption_opts(self):
        """Captions in every language the owner made, as .vtt (what browsers show)."""
        o = {"writesubtitles": True, "subtitleslangs": ["all", "-live_chat"], "subtitlesformat": "vtt/best"}
        if self.ffmpeg:
            o["postprocessors"] = [{"key": "FFmpegSubtitlesConvertor", "format": "vtt"}]
        return o

    @staticmethod
    def keep_captions(work, saved_as):
        """Caption files the video downloader brought: next to the video, same name + .<language>.vtt"""
        for sub in list(work.iterdir()) if work.exists() else []:
            if sub.suffix.lower() in (".vtt", ".srt"):
                dest = saved_as.with_name(saved_as.stem + "".join(sub.suffixes[-2:]))
                try:
                    shutil.move(str(sub), str(dest))
                except OSError:
                    pass

    def tracks_for(self, f, here):
        """<track> tags for a saved video's captions, so the offline player shows them (CC button)."""
        out, first = [], True
        try:
            subs = sorted(x for x in f.parent.iterdir() if x.name.startswith(f.stem + ".") and x.suffix.lower() == ".vtt")
        except OSError:
            return ""
        for x in subs:
            lang = x.name[len(f.stem) + 1:-4] or "en"
            lab = htmllib.escape(lang)
            out.append(f'<track kind="subtitles" src="{self.rel_url(x, here)}" srclang="{lab[:12]}" label="{lab}"'
                       + (' default' if first and lang.lower().startswith("en") else "") + ">")
            first = first and not lang.lower().startswith("en")
        return "".join(out)

    def stream_with_ytdlp(self, yd, url, page_url, parts=()):
        work = self.tmp_dir / f"stream-{uuid.uuid4().hex[:8]}"
        work.mkdir(parents=True, exist_ok=True)
        jar = self.cookie_jar(url, *parts)
        opts = {
            "outtmpl": str(work / "video.%(ext)s"), "quiet": True, "no_warnings": True, "noprogress": True,
            "logger": _Quiet(), "noplaylist": True, "retries": 10, "fragment_retries": 10,
            "concurrent_fragment_downloads": 8,         # several pieces at once: much faster
            "http_headers": {"Referer": page_url or self.start, "User-Agent": self.user_agent},
            "format": self.video_format(), "merge_output_format": "mp4", **self.caption_opts(),
        }
        if self.ffmpeg:
            opts["ffmpeg_location"] = self.ffmpeg
        if jar:
            opts["cookiefile"] = str(jar)
        log("  saving a video stream (this can take a while)")
        try:
            NET.ready()
            with yd.YoutubeDL(opts) as y:
                y.extract_info(url, download=True)
        except Exception as e:  # noqa: BLE001
            shutil.rmtree(work, ignore_errors=True)
            raise RuntimeError(re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")[:300]) from e
        finally:
            if jar:
                jar.unlink(missing_ok=True)
        vids = sorted((f for f in work.iterdir() if f.suffix.lower() in VID_EXT | AUD_EXT | {".ts"}),
                      key=lambda f: f.stat().st_size)
        if not vids:
            shutil.rmtree(work, ignore_errors=True)
            raise RuntimeError("the stream sent no video")
        return vids[-1]

    def wait_downloads(self, page, before, ms):
        waited = 0
        while waited < ms:
            if len(self.pending_dl) > before:
                page.wait_for_timeout(500)
                return True
            page.wait_for_timeout(200)
            waited += 200
        return False

    def save_download(self, dl, folder, page_url):
        name = safe_name(dl.suggested_filename or "download", 120)
        kind = kind_of(name) or "documents"
        if kind == "stream":
            kind = "videos"
        tmp = self.tmp_path(name)
        dl.save_as(str(tmp))
        err = dl.failure()
        try:
            dl.delete()                                  # the browser's own copy: not kept until it closes
        except Exception:  # noqa: BLE001
            pass
        if err:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(err)
        return self.register_file(tmp, folder, kind, name, page_url)

    def browser_fetch(self, ctx, url, folder, page_url):
        """Last try for a file the plain download refused: open it in the logged-in browser."""
        p = ctx.new_page()
        if not getattr(p, "_sg", False):
            p._sg = True
            p.on("download", lambda d: self.pending_dl.append(d))
        try:
            before = len(self.pending_dl)
            resp = None
            try:
                resp = p.goto(url, wait_until="domcontentloaded", timeout=60000)
            except Exception as e:  # noqa: BLE001
                if "Download is starting" not in str(e) and "ERR_ABORTED" not in str(e):
                    raise
            if self.wait_downloads(p, before, 8000):
                return self.save_download(self.pending_dl.pop(), folder, page_url)
            if resp is not None and resp.ok:
                ct = resp.headers.get("content-type", "")
                if ct.startswith(("text/html", "application/xhtml")):
                    msg = self.limit_message(self.page_text(p))
                    if msg:
                        self.on_limit(f'the site says "{msg}"')
                        raise LimitReached()
                else:
                    name = safe_name(unquote(urlparse(url).path.rsplit("/", 1)[-1]) or "file", 90)
                    if not os.path.splitext(name)[1]:
                        name += mimetypes.guess_extension(ct.split(";")[0].strip()) or ""
                    tmp = self.tmp_path(name)
                    tmp.write_bytes(resp.body())
                    return self.register_file(tmp, folder, kind_of(url, ct) or "documents", name, page_url)
        finally:
            try:
                p.close()
            except Exception:  # noqa: BLE001
                pass
        return None

    # ---------- download buttons and menus (step 1: look, don't download) ----------
    BTN_MARK_JS = r"""() => {
      document.querySelectorAll('[data-sg-btn]').forEach(e => e.removeAttribute('data-sg-btn'));
      const out = [], count = {};
      const els = document.querySelectorAll('button, [role=button], [role=menuitem], [role=option], a, input[type=button], [onclick], [data-download], [download]');
      // a button with only an icon: its icon, or the resource line it sits on, says what it does
      const DLHINT = /download|arrow[-_ ]?down|cloud[-_ ]?down|file[-_ ]?down|get[-_ ]?app|save[-_ ]?alt|(^|[^a-z])dl([^a-z]|$)/i;
      const NOHINT = /heart|star|bookmark|favou?rite|(^|[^a-z])like([^a-z]|$)|share|delete|trash|(^|[^a-z])bin([^a-z]|$)|remove|edit|pencil|close|(^|[^a-z])menu([^a-z]|$)|ellipsis|dots|kebab|play|pause|volume|full-?screen|expand|chevron|caret|arrow[-_ ]?(left|right|up)|(^|[^a-z])(plus|minus|info|help|question|search|filter|sort|cog|gear|user|bell|cart|basket|copy|eye|zoom)([^a-z]|$)|setting|account|notif|clipboard|mail|assign|calendar|preview|external/i;
      const RESOURCE = /\b(activity|activities|resource|resources|worksheet|sheet|template|plan|planning|organi[sz]er|quiz|assessment|tracker|tracking|letter|guide|checklist|mapping|progression|presentation|slides|pack|vocabulary|cards|poster|pdf|docx?|pptx?|xlsx?)\b/i;
      const rowText = e => {
        const own = (e.innerText || '').trim();
        for (let n = e.parentElement, d = 0; n && d < 5; d++, n = n.parentElement) {
          const t = (n.innerText || '').replace(/\s+/g, ' ').trim();
          if (t.length - own.length >= 3) return t.length <= 400 ? t.slice(0, 160) : '';
        }
        return '';
      };
      const iconHint = e => {
        const bits = [typeof e.className === 'string' ? e.className : (e.getAttribute('class') || '')];
        for (const a of e.attributes) if (/^data-/.test(a.name) && !/^data-(sg|cb)/.test(a.name)) bits.push(a.name + ' ' + a.value);
        e.querySelectorAll('svg, i, span, img, use, title').forEach(x => bits.push(
          x.getAttribute('class') || '', x.getAttribute('href') || '', x.getAttribute('xlink:href') || '',
          x.getAttribute('alt') || '', x.getAttribute('data-icon') || '', x.tagName.toLowerCase() === 'title' ? x.textContent : ''));
        for (const k of ['aria-labelledby', 'aria-describedby'])
          (e.getAttribute(k) || '').split(/\s+/).forEach(id => { const d = id && document.getElementById(id); if (d) bits.push(d.textContent || ''); });
        return bits.join(' ').replace(/\s+/g, ' ').slice(0, 400);
      };
      let i = 0;
      for (const e of els) {
        const r = e.getBoundingClientRect();
        if (r.width < 4 || r.height < 4) continue;
        if (e.checkVisibility && !e.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
        if (e.disabled || e.getAttribute('aria-disabled') === 'true') continue;
        if (e.hasAttribute('data-sg-tab') || e.getAttribute('role') === 'tab' || e.closest('[role=tablist], [data-cbc]')) continue;
        if (e.tagName === 'A') {
          const h = (e.getAttribute('href') || '').trim();
          if (h && h[0] !== '#' && !/^(javascript:|blob:|data:)/i.test(h)) continue;   // real links are followed directly
        }
        if (e.tagName === 'BUTTON' && e.closest('form') && (!e.getAttribute('type') || e.type === 'submit')) continue;
        if (!['BUTTON', 'A', 'INPUT'].includes(e.tagName) && e.querySelector('button, a, [role=button], input[type=button]')) continue;
        let label = [(e.innerText || e.value || '').trim().slice(0, 120), e.getAttribute('aria-label') || '',
                     e.getAttribute('title') || '', e.getAttribute('download') || '',
                     e.getAttribute('data-download') || ''].join(' ').replace(/\s+/g, ' ').trim();
        let strict = false, icon = false;
        const row = rowText(e);
        if (!label) {
          if (e.closest('header, nav, footer, [role=banner], [role=navigation], [role=contentinfo], [role=dialog], [role=menu]')) continue;
          if (r.width > 120 || r.height > 120) continue;
          const hint = iconHint(e);
          if (DLHINT.test(hint)) label = 'Download';
          else if (!NOHINT.test(hint) && RESOURCE.test(row)) { label = 'Download'; strict = true; }
          else continue;
          icon = true;
        }
        let where = '';
        for (let n = e, d = 0; n && d < 10 && !where; d++, n = n.parentElement) {
          for (let s = n.previousElementSibling; s && !where; s = s.previousElementSibling) {
            if (/^H[1-6]$/.test(s.tagName)) where = s.innerText;
            else if (s.querySelectorAll) { const hs = s.querySelectorAll('h1,h2,h3,h4,h5,h6'); if (hs.length) where = hs[hs.length - 1].innerText; }
          }
        }
        where = (where || '').trim().replace(/\s+/g, ' ').slice(0, 100);
        const base = e.tagName + '|' + label + (icon ? ' (icon)|' + row.slice(0, 100) : '') + '|' + where;
        count[base] = (count[base] || 0) + 1;
        e.setAttribute('data-sg-btn', String(i));
        out.push({i, key: base + '|' + count[base], label, row, strict});
        if (++i >= 600) break;
      }
      return out;
    }"""

    def click_skip(self, label):
        if self.site and self.site.skip_click(label):
            return True
        return bool(NEVER_PRESS.search(label))

    def wanted_button(self, c, tried):
        return (c["key"] not in tried and not self.click_skip(c["label"])
                and bool(DL_LABEL.search(c["label"]) or VIDEO_LABEL.search(c["label"])))

    # ---------- the gate: every press in the whole program goes through here ----------
    # 1. What the button says is read first; if it is on the list (NEVER_WORDS), it is not pressed.
    # 2. While it is pressed the guard stops every request that would change something or fetch a
    #    file, before it leaves; what was stopped is noted instead. Until the page is left, whatever
    #    it still sends because of the press is stopped too, if it would change something.
    # 3. Anything going wrong in here means: not pressed, not sent.
    # tests/fix_checks_v2_never_press.py fails if anything is pressed outside these functions.
    GATE_LABEL_JS = with_never(r"""(e) => { /*NEVER*/
      if (!e || e.nodeType !== 1) return {says: [], icon: '', href: '', submit: false, toggle: false};
      const q = 'a, button, summary, input, label, [role=button], [role=tab], [role=menuitem], [role=option], [role=link], [role=switch], [role=checkbox], [onclick]';
      const b = e.closest(q) || e;
      const says = [], add = t => { t = (t || '').replace(/\s+/g, ' ').trim(); if (t && !says.includes(t)) says.push(t); };
      for (const x of b === e ? [e] : [e, b]) {
        const t = (x.innerText || '').trim();
        if (t.length <= 100 || (x === b && x.matches('a, button, [role=button], [role=menuitem]'))) add(t.slice(0, 100));
        for (const a of ['aria-label', 'title', 'alt', 'data-original-title', 'data-tooltip']) add(x.getAttribute(a));
        if (/^(INPUT)$/.test(x.tagName) && /^(button|submit|image|reset)$/i.test(x.type)) add(x.value);
      }
      const words = says.some(t => /\p{L}{2,}/u.test(t));
      const kind = (b.getAttribute('type') || '').toLowerCase();    // (without a type it may do anything: the guard sees to it)
      return {says, icon: words ? '' : ICON(b),
              href: b.tagName === 'A' ? (b.getAttribute('href') || '') : '',
              submit: !!b.form && b.form.method !== 'dialog' && /^(submit|image|reset)$/.test(kind),
              toggle: !words && (b.matches('[role=switch], [role=checkbox]') || (b.tagName === 'INPUT' && /^(checkbox|radio)$/i.test(b.type)))};
    }""")
    GATE_PRESS_JS = """(e) => { try { e.scrollIntoView({block: 'center'}); } catch (x) {} e.click(); }"""
    GATE_HOLD_JS = """(on) => { const g = window[Symbol.for('cerebro.gate')]; if (g) g.hold = on;
      for (let i = 0; i < window.length; i++) { try { const h = window[i][Symbol.for('cerebro.gate')]; if (h) h.hold = on; } catch (x) {} } }"""

    def never(self, info):
        """Why this button is not pressed ('' = it may be)."""
        for t in info["says"]:
            if NEVER_PRESS.search(t) or (self.site and self.site.skip_click(t)):
                return t
        if info["icon"] and NEVER_PRESS.search(info["icon"]):
            return "an icon: " + info["icon"][:60]
        if info["submit"] and not any(button_gives_file(t, "") for t in info["says"]):
            return "it sends a form"
        if info["toggle"]:
            return "a switch that doesn't say what it does"
        href = info["href"]
        if href and (DANGEROUS.search(href) or (re.match(r"javascript:", href, re.I) and NEVER_PRESS.search(
                re.sub(r"[^A-Za-z]+", " ", re.sub(r"([a-z])([A-Z])", r"\1 \2", href[11:]))))):
            return "its link: " + href[:80]
        return ""

    @staticmethod
    def label_at(tab, at):
        """The element under a point of the window, also inside a frame (None: nothing there)."""
        fr, x0, y0 = tab.main_frame, 0, 0
        for _ in range(6):
            el = fr.evaluate_handle("([x, y]) => document.elementFromPoint(x, y)", [at[0] - x0, at[1] - y0]).as_element()
            inside = el.content_frame() if el else None
            if inside is None:
                return el
            box = el.bounding_box()
            fr, x0, y0 = inside, box["x"], box["y"]
        raise NotPressed("too many frames in each other")

    def gate_on(self, page):
        """The guard is on from here until the page is left. Returns the real window (tab)."""
        tab = page.page if isinstance(page, FrameView) else page
        if self.gate_ctx is not tab.context:
            tab.context.route("**/*", self.guard)
            self.gate_ctx = tab.context
        tab.evaluate(self.GATE_HOLD_JS, not self.gate_take)
        self.gate_after.add(tab)
        return tab

    def gate_rest(self):
        """No pressed page is open any more: the guard is taken off until the next press."""
        self.gate_after = {p for p in self.gate_after if not p.is_closed()}
        self.note_held()
        if self.gate_ctx is None or self.gate_look or self.gate_after:
            return
        try:
            self.gate_ctx.unroute("**/*", self.guard)
        except Exception:  # noqa: BLE001
            pass
        self.gate_ctx = None

    def guard(self, route):
        """Every request a pressed page makes. While the press lasts (gate_look), files and other
        pages are stopped before they reach the site and noted, so mapping never uses your
        allowance. Until the page is left, whatever would change something is stopped."""
        try:
            req = route.request
            u = req.url
            if not u.startswith("http") or TRACKER_URL.search(u):
                return route.fallback()
            tab, main = None, True
            try:
                main, tab = req.frame.parent_frame is None, req.frame.page
            except Exception:  # noqa: BLE001
                pass                                  # a tab that is only just opening, or a worker
            look, take = self.gate_look, self.gate_take
            if not look and tab is not None and tab not in self.gate_after:
                return route.fallback()               # another page's own requests
            nav = req.is_navigation_request()
            method = (req.headers.get("x-http-method-override") or req.method).upper()
            k = kind_of(u)
            if method not in ("GET", "HEAD", "OPTIONS"):
                try:
                    body = req.post_data or ""
                except Exception:  # noqa: BLE001
                    body = "?"                        # not text: a file, or something packed
                if take:                              # the one real download of this button
                    if not CHANGES_ADDRESS.search(urlparse(u).path):
                        return route.fallback()
                elif not nav and (only_reads(u, body) or self.asked_before(method, u, body)):
                    return route.fallback()
                elif not nav and TRACKING_REQUEST.search(urlparse(u).path + "?" + urlparse(u).query) \
                        and not STRONG_DOWNLOAD.search(urlparse(u).path):
                    return route.fulfill(status=200, content_type="application/json", body="{}")   # ('viewed', progress)
                self.gate_held.append(u)
                self.intercepted.append((u, method, nav))
                return route.fulfill(status=204, body="") if nav else route.abort()
            if nav and main:
                changes = bool(CHANGES_ADDRESS.search(u)) and not take
                if look and strip_frag(u) != strip_frag(self.guard_page) \
                        or changes and req.headers.get("referer"):   # (without it: the program itself opens a page)
                    if changes:
                        self.gate_held.append(u)
                    self.intercepted.append((u, method, nav))
                    return route.fulfill(status=204, body="")     # no content: the page stays as it is
                if tab is not None:
                    self.gate_after.discard(tab)      # it is left: what comes now is the next page's own
                return route.fallback()
            if not take and k != "images" and ext_of(u) not in DESIGN_EXT and CHANGES_ADDRESS.search(u) \
                    and req.resource_type not in ("script", "stylesheet", "font"):
                self.gate_held.append(u)
                return route.abort()
            if look:
                if self.guard_strict:
                    held = k in COUNTED or (k is None and bool(DOWNLOADISH.search(u)))
                    if nav and strip_frag(u) != strip_frag(self.guard_page):
                        self.intercepted.append((u, method, nav))
                        return route.fulfill(status=204, body="")
                else:                                 # a tab or a section: only what surely is a file
                    held = (k in COUNTED and k != "stream" and not is_player(u)) or (
                        k is None and req.resource_type in ("xhr", "fetch", "document", "other")
                        and bool(STRONG_DOWNLOAD.search(u)))
                if held:
                    self.intercepted.append((u, method, nav))
                    return route.abort()
            return route.fallback()
        except Exception:  # noqa: BLE001
            try:
                route.abort()                         # in doubt it doesn't leave
            except Exception:  # noqa: BLE001
                pass

    def asked_before(self, method, u, body):
        """Did the page ask the same by itself while it loaded - for another page of the list, say?"""
        pu = urlparse(u)
        return (not TRACKING_REQUEST.search(pu.path + "?" + pu.query) and not CHANGES_ADDRESS.search(u)
                and not words_of(" ".join(pu.path.split("/")[-2:])) & CHANGE_WORDS
                and any(same_question((method, u, body), x) for x in self.own_posts))

    def note_own_post(self, r):
        """What a page sends by itself (nobody pressed anything): see asked_before."""
        try:
            if (r.method in ("GET", "HEAD", "OPTIONS") or self.gate_look or self.gate_after
                    or SENSITIVE_URL.search(r.url) or r.frame.page.url == self.gate_signing):
                return                                # (nothing of a sign-in is remembered)
            self.own_posts = self.own_posts[-40:] + [(r.method, r.url, r.post_data or "")]
        except Exception:  # noqa: BLE001
            pass

    def press(self, page, target, how="mouse", settle=None, look=True, take=False, strict=False, words=True,
              timeout=3000, force=False):
        """The only way anything on a page is pressed. target: a locator, or a point (x, y) of the
        window. how: 'mouse', or 'script' (an element something else covers).
        look: the press is only to see what it does - files and pages it asks for are stopped and
        noted until settle() returns; otherwise only what would change something is stopped.
        take: the real download of this button. strict: frames are stopped as well.
        words=False: don't go by its words (a presentation from another service).
        Returns (stopped requests, browser downloads, new tabs); raises NotPressed if it may not be."""
        self.note_held()                              # what the last press still sent later on
        self.gate_take = take
        tab = self.gate_on(page)
        if isinstance(target, tuple):
            el = self.label_at(tab, target)
            info = el.evaluate(self.GATE_LABEL_JS) if el else None
        else:
            info = target.evaluate(self.GATE_LABEL_JS, timeout=timeout)
        why = self.never(info) if info and words else ""
        if why:
            raise NotPressed(why)
        ctx = tab.context
        before_pages, before_dl = len(ctx.pages), len(self.pending_dl)
        self.intercepted, self.guard_page = [], tab.url
        self.gate_said = (tab.url, info)
        self.gate_look, self.guard_strict = look, strict
        try:
            if isinstance(target, tuple):
                tab.mouse.click(*target)
            elif how == "script":
                target.evaluate(self.GATE_PRESS_JS, timeout=timeout)
            else:
                target.click(timeout=timeout, force=force)
            if settle:
                settle()
        finally:
            self.gate_look = self.guard_strict = False
            self.note_held()
        if not look:
            return [], [], ctx.pages[before_pages:]
        dls = self.pending_dl[before_dl:]
        del self.pending_dl[before_dl:]
        for d in dls:                         # a file made in the browser itself: note its name only
            try:
                d.cancel()
            except Exception:  # noqa: BLE001
                pass
        return list(self.intercepted), dls, ctx.pages[before_pages:]

    def press_key(self, page, key):
        """Escape and the arrows: they close and step. Keys that press a button are not used."""
        if key not in ("Escape", "ArrowLeft", "ArrowRight"):
            raise NotPressed(f"the {key} key")
        self.gate_take = False
        self.gate_on(page).keyboard.press(key)

    def press_sign_in(self, target, how="click", text=None, timeout=5000):
        """Signing in, with what you typed: the one press that is meant to send something. Only
        the sign-in form's own boxes and button come here."""
        self.gate_after.discard(target.page)
        self.gate_signing = target.page.url
        if how == "fill":
            target.fill(text, timeout=timeout)
        elif how == "enter":
            target.press("Enter", timeout=timeout)
        elif how == "tick":
            target.check(timeout=timeout)
        else:
            target.click(timeout=timeout)

    def note_held(self):
        """A press asked the site to change something and was stopped: into the report."""
        held, self.gate_held = self.gate_held, []
        page_url, info = self.gate_said
        label = next(iter((info or {}).get("says") or []), "") or "a button without words"
        held = [u for u in held if not button_gives_file(label, u)]
        rows = getattr(self, "stats", {}).setdefault("held", []) if held and page_url else None
        if rows is None or len(rows) >= 500:
            return
        row = [self.canon(strip_frag(page_url)), label[:100], held[0][:300]]
        if not any(r[:2] == row[:2] for r in rows):
            rows.append(row)
            log(f"  '{label[:50]}' wanted to send something to the site: that was stopped")

    def guarded_click(self, page, ctx, locator, wait_ms, strict=False, least=250):
        """Press a button to see what it gives. Returns (stopped requests, browser downloads, new tabs)."""
        before_pages, before_dl, start = len(ctx.pages), len(self.pending_dl), page.url
        locator.scroll_into_view_if_needed(timeout=2000)

        def settle():
            w = getattr(page, "_sg_net", None)
            clicked = time.monotonic()
            waited = 0
            while waited < wait_ms:
                page.wait_for_timeout(100)
                waited += 100
                if self.intercepted or len(self.pending_dl) > before_dl:
                    page.wait_for_timeout(300)
                    if not self.pending_dl[before_dl:] and all(x[1] != "GET" for x in self.intercepted):
                        page.wait_for_timeout(500)    # it first tells the site something: the file comes after
                    break
                # nothing asked for since the press, no new tab, same address: it did nothing more
                if (w is not None and waited >= least and not self.loading(page) and w[1][0] < clicked
                        and len(ctx.pages) == before_pages and page.url == start):
                    break
                if w is not None and waited >= least + 100 and not self.loading(page) \
                        and time.monotonic() - w[1][0] > 0.3 \
                        and len(ctx.pages) == before_pages and page.url == start:
                    break
        got, dls, new = self.press(page, locator, settle=settle, strict=True)
        if dls or any(m == "GET" and (kind_of(u) or DOWNLOADISH.search(u)) for u, m, _ in got):
            got = [x for x in got if x[1] == "GET"]    # the file itself is known: no need to press for it
        return got, dls, new
    # ---------- the end of the gate ----------

    def note_press(self, url, depth, label, got):
        """What a press on a tab, a section or an arrow asked for: pages and files go on the lists.
        Returns the page's address if it was a link to another page after all."""
        self.record_target(url, depth, {"page": url, "key": label, "label": label, "finder": "none"}, *got)
        return next((n for u, m, nav in got[0] if nav and m == "GET" for n in [normalize(u)]
                     if n and kind_of(n) is None and not DOWNLOADISH.search(n)), None)

    def record_target(self, page_url, depth, via, intercepted, dls, popups):
        """Put what a pressed button would give on the list. Returns how many files."""
        found = 0
        for u, method, nav in intercepted:
            n = normalize(u)
            if not n:
                continue
            if method != "GET":
                # a request the page sent when pressed: a file only if the button or the address says
                # so - opening a section or playing a video also sends some (progress, analytics)
                if via.get("finder") == "none" or not button_gives_file(via.get("label"), n):
                    continue
                it = self.add_item(None, "documents", page_url, via["label"], how="button",
                                   iid=f"button:{page_url}|{via['key']}", post=n)
            elif nav and kind_of(n) is None and CHANGES_ADDRESS.search(n):
                continue                      # pressing it was stopped: it isn't opened as a page either
            elif (nav and urlparse(n).netloc.lower() in self.allowed_hosts and kind_of(n) is None
                  and not DOWNLOADISH.search(n)):
                self.queue_page(n, page_url, depth + 1)          # the button just opens a page
                if via.get("finder") == "explore" and page_url in self.page_index:
                    self.page_index[page_url].setdefault("nav", {})[via["key"]] = self.canon(n)
                continue
            elif nav and urlparse(n).netloc.lower() not in self.allowed_hosts and kind_of(n) is None:
                if is_player(n) or self.external(n):
                    self.add_embed(page_url, n, via["label"])
                else:
                    self.add_outside(n, page_url, via["label"])
                continue
            else:
                if kind_of(n) is None and not button_gives_file(via.get("label"), n):
                    continue                  # the page reading its own data when pressed: no file
                it = self.add_item(n, kind_of(n) or "documents", page_url, via["label"], how="button-link")
            if it:
                self.add_via(it, via)
                old = self.items.get(f"button:{page_url}|{via['key']}")
                if old and old is not it and old.get("status") == "saved" and it["status"] != "saved":
                    it.update(status="saved", path=old["path"], size=old.get("size", 0))
                found += 1
        for d in dls:
            name = safe_name(d.suggested_filename or "download", 120)
            it = self.add_item(None, kind_of(name) or "documents", page_url, via["label"], how="button",
                               iid=f"button:{page_url}|{via['key']}")
            if it:
                if not it.get("name"):
                    it["name"] = name
                self.add_via(it, via)
                found += 1
        for p in popups:
            try:
                u = p.url or ""
                if u.startswith("http"):
                    self.note_page(u, page_url, depth)
                p.close()
            except Exception:  # noqa: BLE001
                pass
        return found

    def discover_buttons(self, page, ctx, url, depth, btn, tab):
        """Press download / video buttons to learn what they give - without downloading."""
        tried, parents = btn["tried"], btn["parents"]
        clicks, found = 0, 0
        start = strip_frag(page.url)
        cap = self.a.max_buttons
        while True:
            try:
                cands = page.evaluate(self.BTN_MARK_JS)
            except Exception:  # noqa: BLE001
                break
            todo = [c for c in cands if self.wanted_button(c, tried)]
            if not todo:
                break
            if len(tried) >= cap:
                if url not in self.stats["cap_pages"]:
                    self.stats["cap_pages"].append(url)
                log(f"  reached the limit of {cap} buttons on this page (see --max-buttons)")
                break
            c = todo[0]
            tried.add(c["key"])
            clicks += 1
            self.stats["buttons"] = self.stats.get("buttons", 0) + 1
            prev = {x["key"] for x in cands}
            row = (c.get("row") or "").strip()
            shown = c["label"] if not row or len(c["label"]) > 30 or row.startswith(c["label"]) else f'{c["label"]} · {row}'
            via = {"page": url, "key": c["key"], "parent": parents.get(c["key"]), "tab": tab,
                   "label": shown[:200], "finder": "btn"}
            if row:
                via["row"] = row[:160]
            is_dl = bool(DL_LABEL.search(c["label"]))
            self.click_mark = len(self.responses)
            try:
                got = self.guarded_click(page, ctx, page.locator(f'[data-sg-btn="{c["i"]}"]').first,
                                         4000 if is_dl else 1500, strict=bool(c.get("strict")),
                                         least=700 if is_dl else 250)
            except Exception:  # noqa: BLE001
                continue
            found += self.record_target(url, depth, via, *got)
            if not is_dl:            # a video window: note the player, list what it shows
                self.note_players(page, url)
                self.record_found(self.collect(self.link_frames(page)), url, depth)
            if strip_frag(page.url) != start:
                self.note_page(page.url, url, depth)
                self.back_to(page, url)
                if tab is not None:
                    self.open_tab(page, url, depth, tab)
                continue
            try:
                now = page.evaluate(self.BTN_MARK_JS)
                opened = [x for x in now if x["key"] not in prev and self.wanted_button(x, tried)]
                for x in opened:     # items of a menu this button opened
                    parents[x["key"]] = parents.get(c["key"], c["key"])
                if not opened:
                    self.press_key(page, "Escape")
            except Exception:  # noqa: BLE001
                pass
        try:
            self.press_key(page, "Escape")
        except Exception:  # noqa: BLE001
            pass
        if clicks:
            log(f"  pressed {clicks} download/video button(s): {found} file(s) put on the list")

    def note_players(self, page, url):
        for fr in page.frames:
            u = fr.url or ""
            if u.startswith("http") and (is_player(u) or self.external(u)):
                title = ""
                try:
                    title = fr.frame_element().get_attribute("title") or ""
                except Exception:  # noqa: BLE001
                    pass
                self.add_embed(url, normalize(u) or u, title)

    # ---------- other clickable things: where do they lead? ----------
    EXPLORE_JS = r"""() => {
      document.querySelectorAll('[data-sg-e]').forEach(e => e.removeAttribute('data-sg-e'));
      const out = [];
      let i = 0;
      const skipTag = /^(A|INPUT|SELECT|TEXTAREA|OPTION|LABEL|SCRIPT|STYLE|SVG|PATH|USE|HTML|BODY|IFRAME|VIDEO|AUDIO|FORM|IMG|SOURCE|TRACK|CANVAS|BR|HR)$/;
      for (const e of document.querySelectorAll('body *')) {
        if (i >= 500) break;
        if (skipTag.test(e.tagName)) continue;
        const role = e.getAttribute('role') || '';
        const st = getComputedStyle(e);
        const clicky = e.tagName === 'BUTTON' || /^(button|link|menuitem)$/.test(role) || e.hasAttribute('onclick') || st.cursor === 'pointer';
        if (!clicky) continue;
        const par = e.parentElement;
        if (e.tagName !== 'BUTTON' && !role && par && getComputedStyle(par).cursor === 'pointer') continue;
        if (e.closest('a[href], form, [role=tablist], [data-sg-tab], [data-cbc]')) continue;
        if (e.querySelector('a[href], input, select, textarea')) continue;
        if (e.disabled || e.getAttribute('aria-disabled') === 'true' || e.getAttribute('aria-expanded') === 'true') continue;
        const r = e.getBoundingClientRect();
        if (r.width < 10 || r.height < 10) continue;
        if (e.checkVisibility && !e.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
        const label = ((e.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 100) || e.getAttribute('aria-label') || e.getAttribute('title') || '').trim();
        if (!/\p{L}{2,}/u.test(label)) continue;          // icons and symbols only: left alone
        const cls = typeof e.className === 'string' ? e.className.trim().slice(0, 60) : '';
        const chrome = !!e.closest('header, nav, footer, aside, [role=banner], [role=navigation], [role=contentinfo]');
        e.setAttribute('data-sg-e', String(i));
        out.push({i, label, chrome, sig: e.tagName + '|' + label + '|' + cls});
        i++;
      }
      return out;
    }"""

    def explore_clicks(self, page, ctx, url, depth):
        """Cards, 'Read more' buttons and menus that aren't links: click each one (with the
        guard on) to see if it goes to another page, then come back."""
        clicks = 0
        size = "() => document.body ? document.body.innerHTML.length : 0"
        while True:
            try:
                cands = page.evaluate(self.EXPLORE_JS)
            except Exception:  # noqa: BLE001
                break
            todo = []
            for c in cands:
                key = c["sig"] if c["chrome"] else f"{url}|{c['sig']}"
                if (key not in self.explored and not EXPLORE_SKIP.search(c["label"])
                        and not DL_LABEL.search(c["label"]) and not VIDEO_LABEL.search(c["label"])):
                    todo.append((c, key))
            if not todo:
                break
            if clicks >= self.a.max_explore:
                if url not in self.stats["explore_cap_pages"]:
                    self.stats["explore_cap_pages"].append(url)
                break
            c, key = todo[0]
            self.explored.add(key)
            clicks += 1
            self.stats["clicks"] = self.stats.get("clicks", 0) + 1
            via = {"page": url, "key": c["sig"], "parent": None, "tab": None, "label": c["label"][:120],
                   "finder": "explore"}
            try:
                before = page.evaluate(size)
            except Exception:  # noqa: BLE001
                before = 0
            self.click_mark = len(self.responses)
            try:
                got = self.guarded_click(page, ctx, page.locator(f'[data-sg-e="{c["i"]}"]').first, 900)
            except Exception:  # noqa: BLE001
                continue
            self.record_target(url, depth, via, *got)
            if not self.same_page(page.url, url):
                self.note_page(page.url, url, depth)
                self.back_to(page, url)
                continue
            try:
                if abs(page.evaluate(size) - before) > 50:      # a window or section opened
                    self.record_found(self.collect(self.link_frames(page)), url, depth)
                self.press_key(page, "Escape")
            except Exception:  # noqa: BLE001
                pass
        if clicks:
            log(f"  tried {clicks} other clickable item(s) to see where they lead")

    # ---------- tabs ----------
    TABS_MARK_JS = with_never(r"""() => { /*NEVER*/
      document.querySelectorAll('[data-sg-tab]').forEach(e => e.removeAttribute('data-sg-tab'));
      const vis = e => { const r = e.getBoundingClientRect();
          return r.width >= 4 && r.height >= 4 && (!e.checkVisibility || e.checkVisibility({visibilityProperty: true})); };
      const realLink = e => { if (e.tagName !== 'A') return false; const h = (e.getAttribute('href') || '').trim();
                              return !!h && h[0] !== '#' && !/^javascript:/i.test(h); };
      const label = e => (e.innerText || e.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ');
      const no = e => NEVER(label(e)) || NEVER(e.getAttribute('aria-label')) || NEVER(e.getAttribute('title'));
      const picked = new Set();
      document.querySelectorAll('[role=tab], [data-toggle=tab], [data-bs-toggle=tab], [data-toggle=pill], [data-bs-toggle=pill], .nav-tabs a, .nav-tabs button, .tabs a[href^="#"], .tabs button')
        .forEach(e => { if (vis(e) && !realLink(e) && !no(e)) picked.add(e); });
      // rows of short buttons where one looks selected: pills, segmented controls, section switchers
      const BAD = /log ?out|sign ?out|delete|remove|submit|share|assign|favou?rite|bookmark|\blike\b|download|print all|e-?mail|\bbuy\b|\bpay\b|edit|copy|full ?-?screen|interactive elements|hotspot/i;
      const ACTIVE = /(^|[-_\s])(active|selected|current|is-active|is-selected|checked|on)([-_\s]|$)/i;
      const cls = e => (typeof e.className === 'string' ? e.className : '') + ' ' +
                       (e.parentElement && typeof e.parentElement.className === 'string' ? e.parentElement.className : '');
      const isActive = e => e.getAttribute('aria-selected') === 'true' || e.getAttribute('aria-pressed') === 'true' ||
          (e.hasAttribute('aria-current') && e.getAttribute('aria-current') !== 'false') || ACTIVE.test(cls(e));
      const groups = new Map();
      document.querySelectorAll('button, [role=button], a[href^="#"], [aria-selected], [aria-pressed]').forEach(e => {
        if (!vis(e) || realLink(e) || picked.has(e)) return;
        if (e.closest('header, footer, form, [role=menu], [role=menubar], [role=dialog], [data-sg-slides], [data-sg-deckbox]')) return;
        const t = label(e);
        if (!t || t.length > 32 || t.split(' ').length > 4) return;
        let p = e.parentElement;
        if (p && p.children.length < 2) p = p.parentElement;
        if (!p) return;
        if (!groups.has(p)) groups.set(p, []);
        groups.get(p).push(e);
      });
      for (const [p, els] of groups) {
        if (els.length < 2 || els.length > 15 || els.some(e => BAD.test(label(e)) || no(e))) continue;
        const tops = els.map(e => e.getBoundingClientRect().top);
        if (Math.max(...tops) - Math.min(...tops) > 120) continue;          // a row (it may wrap)
        let active = els.filter(isActive);
        if (active.length === 0 || active.length === els.length) {           // or: one looks different
          const look = els.map(e => { const st = getComputedStyle(e); return st.backgroundColor + '|' + st.color; });
          const count = {};
          look.forEach(b => count[b] = (count[b] || 0) + 1);
          active = els.filter((e, i) => count[look[i]] === 1);
          if (active.length !== 1 || els.length < 3) continue;
        }
        els.forEach(e => picked.add(e));
      }
      const all = [...picked].sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) ? -1 : 1);
      const out = [];
      let i = 0;
      for (const e of all) {
        e.setAttribute('data-sg-tab', String(i));
        out.push({i, label: label(e).slice(0, 60), anchor: e.tagName === 'A'});
        if (++i >= 25) break;
      }
      return out;
    }""")

    STATE_JS = r"""() => { const t = document.body ? document.body.innerText : ''; let h = 0;
      for (let i = 0; i < t.length; i++) h = (h * 31 + t.charCodeAt(i)) | 0; return t.length + ':' + h; }"""

    def open_tab(self, page, url, depth, k):
        """Click tab k. Returns ("tab", label), ("page", url) if it was really a link, or None."""
        try:
            marks = page.evaluate(self.TABS_MARK_JS)
            if k >= len(marks):
                return None
            label = marks[k]["label"] or f"Tab {k + 1}"
            if self.click_skip(label):
                return None
            before = strip_frag(page.url)
            self.click_mark = len(self.responses)
            got = self.press(page, page.locator(f'[data-sg-tab="{k}"]').first, timeout=2500,
                             settle=lambda: self.calm(page, 1200, 200))
            to = self.note_press(url, depth, label, got)
            if to:                                   # it is a link: that page is visited on its own
                return ("page", self.canon(to)) if self.in_scope(to) else None
            now = strip_frag(page.url)
            if now != before:
                n = normalize(now)
                self.back_to(page, url)
                if n and self.in_scope(n):
                    self.queue_page(n, url, depth + 1)
                    return ("page", self.canon(n))
                return None
            self.open_hidden_sections(page, url, depth)
            return ("tab", label)
        except Exception:  # noqa: BLE001
            return None

    def add_tab_switcher(self, url, tab_files):
        odir = self.offline_dir(url)
        snippet = TAB_SWITCH.replace("__MAP__", json.dumps(tab_files))
        targets = [odir / "index.html"] + [odir / v for v in tab_files.values() if v.startswith("tab_")]
        for f in targets:
            if f.exists():
                self.add_snippet(f, snippet, "data-sg-tabs")

    @staticmethod
    def add_snippet(path, snippet, marker):
        try:
            txt = path.read_text("utf-8")
        except Exception:  # noqa: BLE001
            return
        if marker in txt:
            return
        i = txt.lower().rfind("</body>")
        txt = txt[:i] + snippet + txt[i:] if i >= 0 else txt + snippet
        path.write_text(txt, "utf-8")

    # ---------- presentations (noted in step 1, saved slide by slide in step 3) ----------
    PRESENT_MARK_JS = r"""(arg) => {
      arg = arg || {};
      const nth = arg.nth || 0;
      document.querySelectorAll('[data-sg-present]').forEach(e => e.removeAttribute('data-sg-present'));
      document.querySelectorAll('[data-sg-deckbox]').forEach(e => e.removeAttribute('data-sg-deckbox'));
      if (!document.body) return {n: 0, ids: [], box: false};
      const vis = e => { if (!e) return false; const r = e.getBoundingClientRect();
          return r.width >= 4 && r.height >= 4 && (!e.checkVisibility || e.checkVisibility({visibilityProperty: true, opacityProperty: true})); };
      const ok = e => { if (!vis(e)) return false;
          if (e.tagName === 'A') { const h = (e.getAttribute('href') || '').trim(); if (h && h[0] !== '#' && !/^javascript:/i.test(h)) return false; }
          if (e.tagName === 'BUTTON' && e.closest('form') && (!e.getAttribute('type') || e.type === 'submit')) return false;
          return true; };
      const lab = e => [(e.innerText || '').trim().slice(0, 80), e.getAttribute('aria-label') || '', e.getAttribute('title') || ''].join(' ');
      const RX = /\b(present|presentation mode|presenter mode|slide ?show|classroom mode|whiteboard mode|teach(ing)? mode|(view|play|start|launch|open|begin) (the )?(slides|presentation))\b/i;
      const NOT = /download|\bpdf\b|pptx?|print|share|e-?mail|assign|edit|delete|remove|copy|full ?-?screen|interactive elements|hotspot/i;
      const START = /^\s*(get started|start|begin|let'?s (go|begin|start)|launch|open|view|play|go|enter)\b/i;
      const q = 'button, [role=button], a, [onclick]';
      const cands = [], used = new Set();
      // 1. a presentation shown on the page ('Presentation: ...', 'Interactive presentation') with its start button
      const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      let n;
      while ((n = tw.nextNode())) {
        if (!/interactive presentation|presentation\s*:|slide ?show|slide ?deck/i.test(n.textContent)) continue;
        const pe = n.parentElement;
        if (!vis(pe) || cands.some(c => c.box && c.box.contains(pe))) continue;
        let box = pe, hit = null;
        for (let d = 0; box && box !== document.body && d < 8; d++, box = box.parentElement) {
          for (const e of box.querySelectorAll(q)) {
            const t = (e.innerText || e.getAttribute('aria-label') || '').trim();
            if (!used.has(e) && ok(e) && START.test(t) && !/back|previous|home|exit|close/i.test(t) && !NOT.test(lab(e))) { hit = e; break; }
          }
          if (hit || box.getBoundingClientRect().height > 2500) break;
        }
        if (!hit) continue;
        let deck = hit.parentElement;                  // the presentation itself: the picture around the button
        while (deck && deck !== box && deck.getBoundingClientRect().height < 200) deck = deck.parentElement;
        deck = deck || box;
        const r0 = deck.getBoundingClientRect();       // ...and the frame that stays while the slides change
        for (let up = deck.parentElement; up && up !== document.body; up = up.parentElement) {
          const r = up.getBoundingClientRect();
          if (Math.abs(r.width - r0.width) > 0.06 * r0.width || Math.abs(r.height - r0.height) > 0.06 * r0.height) break;
          if ([...used].some(u => up.contains(u))) break;
          deck = up;
        }
        used.add(hit);
        cands.push({btn: hit, box: deck, card: box});
      }
      // 2. buttons that open a presentation ('Present', 'Presentation mode', 'View slides')
      for (const e of document.querySelectorAll(q)) {
        if (used.has(e) || !ok(e) || !RX.test(lab(e)) || NOT.test(lab(e))) continue;
        if (cands.some(c => c.box && c.card.contains(e))) continue;     // part of a presentation found above
        used.add(e);
        cands.push({btn: e, box: null, card: e});
      }
      cands.sort((a, b) => (a.btn.compareDocumentPosition(b.btn) & Node.DOCUMENT_POSITION_FOLLOWING) ? -1 : 1);
      const near = e => { let p = e.parentElement;
        for (let i = 0; p && i < 3 && (p.innerText || '').trim().length < lab(e).trim().length + 20; i++) p = p.parentElement;
        return p ? (p.innerText || '') : ''; };
      const ids = cands.map(c => (c.box ? (c.box.innerText || '') : lab(c.btn) + '\n@ ' + near(c.btn))
                                  .replace(/[ \t]+/g, ' ').trim().slice(0, 300));
      if (arg.all) {                                   // for the offline copy: which button opens which slides
        cands.forEach((c, i) => c.btn.setAttribute('data-sg-deck', String(i)));
        document.querySelectorAll(q + ', [aria-label], [title]').forEach(e => {
          if (!/full ?-?screen|interactive elements/i.test(lab(e)) || e.hasAttribute('data-sg-deck')) return;
          const r = e.getBoundingClientRect();
          let best = -1, bd = 1e9;
          cands.forEach((c, i) => { const b = (c.box || c.btn).getBoundingClientRect();
            const d = Math.max(0, b.top - r.bottom, r.top - b.bottom) + Math.max(0, b.left - r.right, r.left - b.right);
            if (d < bd) { bd = d; best = i; } });
          if (best >= 0 && bd < 400) e.setAttribute('data-sg-deck', String(best));
        });
        return {n: cands.length, ids};
      }
      document.querySelectorAll('[data-sg-anydeck]').forEach(e => e.removeAttribute('data-sg-anydeck'));
      cands.forEach(c => (c.box || c.btn).setAttribute('data-sg-anydeck', ''));
      const c = cands[nth];
      if (c) {
        c.btn.setAttribute('data-sg-present', '1');
        if (c.box) c.box.setAttribute('data-sg-deckbox', '1');
      }
      return {n: cands.length, ids, box: !!(c && c.box)};
    }"""

    START_MARK_JS = r"""() => {
      document.querySelectorAll('[data-sg-next]').forEach(e => e.removeAttribute('data-sg-next'));
      const root = document.querySelector('[data-sg-slides]') || document.querySelector('[data-sg-deckbox]');
      if (!root) return false;
      const START = /^\s*(get started|start|begin|let'?s (go|begin|start)|launch|open|view|play|go|enter|continue)\b/i;
      for (const e of root.querySelectorAll('button, [role=button], a, [onclick]')) {
        const r = e.getBoundingClientRect();
        if (r.width < 8 || r.height < 8) continue;
        if (e.checkVisibility && !e.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
        if (e.tagName === 'A') { const h = (e.getAttribute('href') || '').trim(); if (h && h[0] !== '#' && !/^javascript:/i.test(h)) continue; }
        const t = (e.innerText || e.getAttribute('aria-label') || '').trim();
        if (START.test(t) && !/back|previous|home|exit|close|full ?-?screen|interactive|download|print|share|quiz|test|exam|video/i.test(t)) {
          e.setAttribute('data-sg-next', '1'); return true; }
      }
      return false;
    }"""

    NEXT_MARK_JS = r"""(back) => {
      document.querySelectorAll('[data-sg-next]').forEach(e => e.removeAttribute('data-sg-next'));
      const NEXT = back
        ? /(^|[^a-z])(prev|previous|back)([^a-z]|$)|chevron[-_ ]?left|arrow[-_ ]?left|caret[-_ ]?left|angle[-_ ]?left|slide[-_ ]?prev|swiper-button-prev|slick-prev|splide__arrow--prev|carousel-control-prev|glide__arrow--left|nav-prev|btn-prev|prev-?btn|prev-?slide/i
        : /(^|[^a-z])(next|forward)([^a-z]|$)|chevron[-_ ]?right|arrow[-_ ]?right|caret[-_ ]?right|angle[-_ ]?right|slide[-_ ]?next|swiper-button-next|slick-next|splide__arrow--next|carousel-control-next|glide__arrow--right|nav-next|btn-next|next-?btn|next-?slide/i;
      const ARROW = back ? /^\s*[‹«←❮〈<]+\s*$/ : /^\s*[›»→❯〉>]+\s*$/;
      const BAD = /(next|previous|back to( the)?) (lesson|unit|page|module|week|topic|chapter|step|section|activity|term|year|question|video|resource|course|dashboard|home|menu|list)|continue|submit|finish|complete|log ?out/i;
      const q = 'button, [role=button], a, [class*=next i], [class*=prev i], [class*=arrow i], [aria-label]';
      const root = document.querySelector('[data-sg-slides]') || document.querySelector('[data-sg-deckbox]');
      const rr = root ? root.getBoundingClientRect() : null;
      const others = root ? [...document.querySelectorAll('[data-sg-anydeck]')].filter(d => d !== root && !d.contains(root) && !root.contains(d)) : [];
      const theirs = e => { if (!others.length) return false;                 // belongs with another presentation
        let a = e; while (a && !a.contains(root)) a = a.parentElement;
        return !!a && others.some(o => a.contains(o)); };
      let best = null, bd = 1e9;
      for (const e of document.querySelectorAll(q)) {
        if (root && !root.contains(e) && theirs(e)) continue;
        const r = e.getBoundingClientRect();
        if (r.width < 8 || r.height < 8) continue;
        if (e.checkVisibility && !e.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
        if (e.disabled || e.getAttribute('aria-disabled') === 'true') continue;
        if (e.tagName === 'A') { const h = (e.getAttribute('href') || '').trim();
                                 if (h && h[0] !== '#' && !/^javascript:/i.test(h)) continue; }
        const clickable = ['BUTTON', 'A'].includes(e.tagName) || e.getAttribute('role') === 'button' || getComputedStyle(e).cursor === 'pointer';
        if (!clickable) continue;
        const cls = typeof e.className === 'string' ? e.className : (e.getAttribute('class') || '');
        const txt = (e.innerText || '').trim().slice(0, 40);
        const lab = [txt, e.getAttribute('aria-label') || '', e.getAttribute('title') || '', cls, e.id || ''].join(' ');
        if (!(NEXT.test(lab) || ARROW.test(txt)) || (BAD.test(lab) && !/go to the (next|previous) page/i.test(lab))) continue;
        let d = 0;                                   // the presentation's own arrows, not another one's
        if (rr && !root.contains(e)) d = 1 + Math.max(0, rr.top - r.bottom, r.top - rr.bottom) + Math.max(0, rr.left - r.right, r.left - rr.right);
        if (d < bd) { bd = d; best = e; }
      }
      if (best && (!rr || bd < 500)) { best.setAttribute('data-sg-next', '1'); return true; }
      return false;
    }"""

    DECK_CONTROLS_JS = r"""() => {
      document.querySelectorAll('[data-sg-ie]').forEach(e => e.removeAttribute('data-sg-ie'));
      const root = document.querySelector('[data-sg-slides]') || document.querySelector('[data-sg-deckbox]');
      const rr = root ? root.getBoundingClientRect() : null;
      const others = root ? [...document.querySelectorAll('[data-sg-anydeck]')].filter(d => d !== root && !d.contains(root) && !root.contains(d)) : [];
      const theirs = e => { if (!others.length) return false;                 // belongs with another presentation
        let a = e; while (a && !a.contains(root)) a = a.parentElement;
        return !!a && others.some(o => a.contains(o)); };
      const desc = e => (e.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean)
          .map(i => { const d = document.getElementById(i); return d ? d.textContent : ''; }).join(' ');
      let best = null, bd = 1e9;
      for (const e of document.querySelectorAll('button, [role=button], [role=switch], [onclick], [aria-label], [title], [data-tooltip]')) {
        const r = e.getBoundingClientRect();
        if (r.width < 6 || r.height < 6) continue;
        if (e.checkVisibility && !e.checkVisibility({visibilityProperty: true})) continue;
        const t = e.querySelector('svg title');
        const lab = [(e.innerText || '').trim().slice(0, 60), e.getAttribute('aria-label') || '', e.getAttribute('title') || '',
                     e.getAttribute('data-tooltip') || '', e.getAttribute('data-original-title') || '', e.getAttribute('data-tip') || '',
                     t ? t.textContent : '', desc(e)].join(' ');
        if (!/interactive elements|interactive items|hotspots?/i.test(lab)) continue;
        if (root && !root.contains(e) && theirs(e)) continue;
        const d = rr ? Math.max(0, rr.top - r.bottom, r.top - rr.bottom) + Math.max(0, rr.left - r.right, r.left - rr.right) : 0;
        if (d < bd || (d === bd && best && best.contains(e))) { bd = d; best = e; }
      }
      if (best && (!rr || bd < 600)) { best.setAttribute('data-sg-ie', '1'); return true; }
      return false;
    }"""

    ICONS_NEAR_DECK_JS = r"""() => {
      document.querySelectorAll('[data-sg-icon]').forEach(e => e.removeAttribute('data-sg-icon'));
      const root = document.querySelector('[data-sg-slides]') || document.querySelector('[data-sg-deckbox]');
      if (!root) return 0;
      const rr = root.getBoundingClientRect();
      const others = root ? [...document.querySelectorAll('[data-sg-anydeck]')].filter(d => d !== root && !d.contains(root) && !root.contains(d)) : [];
      const theirs = e => { if (!others.length) return false;                 // belongs with another presentation
        let a = e; while (a && !a.contains(root)) a = a.parentElement;
        return !!a && others.some(o => a.contains(o)); };
      let i = 0;
      for (const e of document.querySelectorAll('button, [role=button]')) {
        if (i >= 12) break;
        const r = e.getBoundingClientRect();
        if (r.width < 8 || r.height < 8 || r.width > 90 || r.height > 90) continue;
        if ((e.innerText || '').trim().length > 2) continue;               // icon-only buttons
        if (!root.contains(e) && theirs(e)) continue;
        const d = Math.max(0, rr.top - r.bottom, r.top - rr.bottom) + Math.max(0, rr.left - r.right, r.left - rr.right);
        if (d > 200) continue;
        e.setAttribute('data-sg-icon', String(i++));
      }
      return i;
    }"""

    HOTSPOT_JS = r"""(phase) => {
      const root = document.querySelector('[data-sg-slides]') || document.querySelector('[data-sg-deckbox]') || document.body;
      const shown = e => { const r = e.getBoundingClientRect();
        return r.width >= 4 && r.height >= 4 && (!e.checkVisibility || e.checkVisibility({visibilityProperty: true, opacityProperty: true})); };
      const cls = e => typeof e.className === 'string' ? e.className : (e.getAttribute('class') || '');
      if (phase === 'before') {                      // what is on show before the switch is pressed
        root.querySelectorAll('[data-sg-old]').forEach(e => e.removeAttribute('data-sg-old'));
        root.querySelectorAll('*').forEach(e => { if (shown(e)) e.setAttribute('data-sg-old', cls(e)); });
        return 0;
      }
      document.querySelectorAll('[data-sg-hs]').forEach(e => e.removeAttribute('data-sg-hs'));
      const ie = document.querySelector('[data-sg-ie]');
      const W = innerWidth, H = innerHeight, spots = [];
      root.querySelectorAll('*').forEach(e => {
        if (spots.length >= 40 || !shown(e)) return;
        if (ie && (ie.contains(e) || e.contains(ie))) return;
        if (e.getAttribute('role') === 'tooltip' || /tooltip|tippy|popper/i.test(cls(e))) return;
        const r = e.getBoundingClientRect();
        if (r.bottom < 0 || r.top > H || r.right < 0 || r.left > W) return;
        const isNew = !e.hasAttribute('data-sg-old');
        const changed = !isNew && e.getAttribute('data-sg-old') !== cls(e) &&
                        /interact|highlight|hotspot|pulse|marker|reveal|clickable|hint/i.test(cls(e));
        if (!isNew && !changed) return;
        if (isNew && (r.width > 160 || r.height > 160)) return;
        if (changed && (r.width > 700 || r.height > 400)) return;
        if (spots.some(s => s.contains(e))) return;   // one spot each
        spots.push(e);
      });
      spots.forEach((e, i) => e.setAttribute('data-sg-hs', String(i)));
      root.querySelectorAll('[data-sg-old]').forEach(e => e.removeAttribute('data-sg-old'));
      return spots.length;
    }"""

    POPUP_MARK_JS = r"""() => {
      document.querySelectorAll('[data-sg-o]').forEach(e => e.removeAttribute('data-sg-o'));
      if (!document.body) return;
      for (const e of document.body.querySelectorAll('*')) {
        const r = e.getBoundingClientRect();
        if (r.width > 0 && r.height > 0 && (!e.checkVisibility || e.checkVisibility({visibilityProperty: true, opacityProperty: true})))
          e.setAttribute('data-sg-o', '');
      }
    }"""

    POPUP_BOX_JS = r"""() => {
      const root = document.querySelector('[data-sg-slides]') || document.querySelector('[data-sg-deckbox]');
      const boxes = [];
      if (root) boxes.push(root.getBoundingClientRect());
      for (const e of document.body.querySelectorAll('*')) {          // what has just opened
        if (e.hasAttribute('data-sg-o') || (root && root.contains(e))) continue;
        const r = e.getBoundingClientRect();
        if (r.width < 40 || r.height < 20) continue;
        if (e.checkVisibility && !e.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
        boxes.push(r);
      }
      if (!boxes.length) return null;
      const x0 = Math.max(0, Math.min(...boxes.map(b => b.left)) - 8), y0 = Math.max(0, Math.min(...boxes.map(b => b.top)) - 8);
      const x1 = Math.min(innerWidth, Math.max(...boxes.map(b => b.right)) + 8), y1 = Math.min(innerHeight, Math.max(...boxes.map(b => b.bottom)) + 8);
      if (x1 - x0 < 100 || y1 - y0 < 60) return null;
      return {x: x0, y: y0, width: x1 - x0, height: y1 - y0};
    }"""

    CLOSE_NEW_JS = r"""() => {
      const c = [...document.querySelectorAll('button, [role=button], a, [aria-label], [title], [class*=close i]')].find(e => {
        if (e.hasAttribute('data-sg-o')) return false;              // only in what has just opened
        const r = e.getBoundingClientRect();
        if (r.width < 4 || r.height < 4) return false;
        if (e.checkVisibility && !e.checkVisibility({visibilityProperty: true, opacityProperty: true})) return false;
        const lab = [(e.innerText || '').trim().slice(0, 20), e.getAttribute('aria-label') || '', e.getAttribute('title') || '',
                     typeof e.className === 'string' ? e.className : ''].join(' ');
        return /close|dismiss|×|✕|✖/i.test(lab) || /^\s*x\s*$/i.test((e.innerText || '').trim());
      });
      document.querySelectorAll('[data-cb-close]').forEach(e => e.removeAttribute('data-cb-close'));
      if (c) { c.setAttribute('data-cb-close', ''); return true; }
      return false;
    }"""

    SLIDE_STATE_JS = r"""(o) => {
      o = o || {};
      const W = innerWidth, H = innerHeight;
      let root = o.whole ? null : (document.querySelector('[data-sg-slides]') || document.querySelector('[data-sg-deckbox]'));
      if (root) { const r = root.getBoundingClientRect(); if (r.width < 200 || r.height < 120) root = null; }
      const base = root || document.body;
      const inView = r => r.width > 1 && r.height > 1 && r.bottom > 0 && r.right > 0 && r.top < H && r.left < W;
      const shown = el => !el.checkVisibility || el.checkVisibility({visibilityProperty: true, opacityProperty: true});
      const covered = (el, x, y) => { if (o.nocover) return false; const top = document.elementFromPoint(x, y);
        return top && top !== el && !el.contains(top) && !top.contains(el); };
      const texts = [], media = [];
      if (base) {
        const tw = document.createTreeWalker(base, NodeFilter.SHOW_TEXT);
        let n, c = 0;
        while ((n = tw.nextNode()) && c < 3000) {
          const t = n.textContent.replace(/\s+/g, ' ').trim();
          if (!t) continue;
          const el = n.parentElement;
          if (!el || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(el.tagName) || !shown(el)) continue;
          const range = document.createRange(); range.selectNodeContents(n);
          const rc = range.getBoundingClientRect();
          if (!inView(rc)) continue;
          const x = Math.min(Math.max(rc.left + Math.min(rc.width, 40) / 2, 0), W - 1);
          const y = Math.min(Math.max(rc.top + rc.height / 2, 0), H - 1);
          if (covered(el, x, y)) continue;
          texts.push(t); c++;
        }
        base.querySelectorAll('img, video, canvas, svg, iframe').forEach(e => {
          if (!shown(e)) return;
          const r = e.getBoundingClientRect();
          if (!inView(r) || r.width < 48 || r.height < 48) return;
          if (covered(e, Math.min(Math.max(r.left + r.width / 2, 0), W - 1), Math.min(Math.max(r.top + r.height / 2, 0), H - 1))) return;
          media.push((e.currentSrc || e.getAttribute('src') || e.tagName) + '@' + Math.round(r.left) + ',' + Math.round(r.top));
        });
      }
      const uniq = [];
      texts.forEach(t => { if (uniq[uniq.length - 1] !== t) uniq.push(t); });
      return {sig: uniq.join('|').slice(0, 30000) + '#' + media.join('|').slice(0, 10000), text: uniq.join('\n'),
              items: uniq.slice(0, 400).concat(media.slice(0, 100))};
    }"""

    SLIDES_DETECT_JS = r"""() => {
      document.querySelectorAll('[data-sg-slides]').forEach(e => e.removeAttribute('data-sg-slides'));
      const out = {slideshow: false, counter: null, total: null, kind: null};
      const visible = e => { const r = e.getBoundingClientRect();
          return r.width > 30 && r.height > 30 && (!e.checkVisibility || e.checkVisibility({visibilityProperty: true, opacityProperty: true})); };
      let root = null;
      try { if (window.Reveal && Reveal.getTotalSlides) { out.kind = 'reveal'; out.total = Reveal.getTotalSlides(); root = document.querySelector('.reveal'); } } catch (e) {}
      const sel = ['.swiper', '.swiper-container', '.slick-slider', '.splide', '.glide', '.flickity-enabled',
                   '.carousel', '.keen-slider', '.embla', '[aria-roledescription=carousel]', '.reveal', '.impress',
                   '#impress', '[class*=slideshow i]', '[class*=presentation i]', '[class*=slide-deck i]',
                   '[class*=slidedeck i]', '[class*=whiteboard i]', '[id*=slideshow i]', '[id*=presentation i]'];
      // a picture slider (pupils' work, logos, testimonials: several items side by side) is not a presentation
      const gallery = (r0) => {
        const rb = r0.getBoundingClientRect();
        const items = [...r0.querySelectorAll('.slick-slide:not(.slick-cloned), .swiper-slide:not(.swiper-slide-duplicate), '
          + '.splide__slide:not(.splide__slide--clone), .carousel-item, .glide__slide:not(.glide__slide--clone), .flickity-cell, '
          + '.owl-item:not(.cloned), .keen-slider__slide, .embla__slide, figure, li')].filter((e) => {
            const r = e.getBoundingClientRect();
            return visible(e) && r.left >= rb.left - 2 && r.right <= rb.right + 2 && r.width < rb.width * 0.6; });
        return items.length >= 2 && new Set(items.map((e) => Math.round(e.getBoundingClientRect().top / 20))).size === 1;
      };
      if (!root) for (const s of sel) {
        const e = [...document.querySelectorAll(s)].find((x) => visible(x) && !gallery(x));
        if (e) { root = e; out.kind = s; break; }
      }
      const body = (document.body && document.body.innerText) || '';
      const m = body.match(/\bslide\s*(\d{1,3})\s*(?:\/|of)\s*(\d{1,3})\b/i) || body.match(/(?:^|\n)\s*(\d{1,3})\s*\/\s*(\d{1,3})\s*(?:\n|$)/);
      if (m && +m[2] >= 2 && +m[1] >= 1 && +m[1] <= +m[2]) { out.counter = [+m[1], +m[2]]; out.total = out.total || +m[2]; }
      const hint = /present|slides?\b|slideshow|whiteboard|classroom-?mode|deck/i.test(location.pathname + location.search + location.hash);
      if (root) { root.setAttribute('data-sg-slides', '1'); out.slideshow = true; }
      else if (out.counter || hint) out.slideshow = true;
      return out;
    }"""

    API_NEXT_JS = r"""() => {
      try { if (window.Reveal && Reveal.next) { Reveal.next(); return 'reveal'; } } catch (e) {}
      for (const el of document.querySelectorAll('.swiper, .swiper-container')) { if (el.swiper) { el.swiper.slideNext(); return 'swiper'; } }
      try { const $ = window.jQuery; if ($ && $.fn && $.fn.slick) { const s = $('.slick-initialized'); if (s.length) { s.first().slick('slickNext'); return 'slick'; } } } catch (e) {}
      for (const el of document.querySelectorAll('.splide')) { if (el.splide) { el.splide.go('>'); return 'splide'; } }
      try { if (window.Flickity) { const el = document.querySelector('.flickity-enabled'); const f = el && Flickity.data(el); if (f) { f.next(); return 'flickity'; } } } catch (e) {}
      try { if (window.impress) { impress().next(); return 'impress'; } } catch (e) {}
      return null;
    }"""

    # What the slider's own library says: how many slides, and how many it shows at once. Several side by
    # side (pupils' work, testimonials, logos) is a picture slider, not a presentation.
    SLIDE_INFO_JS = r"""() => {
      const out = {total: null, perView: null, lib: null};
      const vis = (e) => { const r = e.getBoundingClientRect(); const st = getComputedStyle(e);
        return r.width > 20 && r.height > 20 && st.visibility !== 'hidden' && st.display !== 'none' && +st.opacity > 0.05; };
      try { if (window.Reveal && Reveal.getTotalSlides) { out.total = Reveal.getTotalSlides(); out.perView = 1; out.lib = 'reveal'; return out; } } catch (e) {}
      for (const el of document.querySelectorAll('.swiper, .swiper-container')) if (el.swiper) {
        const sw = el.swiper; out.lib = 'swiper';
        out.total = [...sw.slides].filter((x) => !x.classList.contains('swiper-slide-duplicate')).length;
        out.perView = sw.params && +sw.params.slidesPerView || null; return out; }
      try { const $ = window.jQuery; if ($ && $.fn && $.fn.slick) { const s = $('.slick-initialized').first();
        if (s.length) { const k = s.slick('getSlick'); out.lib = 'slick'; out.total = k.slideCount; out.perView = k.options.slidesToShow; return out; } } } catch (e) {}
      for (const el of document.querySelectorAll('.splide')) if (el.splide) {
        out.lib = 'splide'; out.total = el.splide.length; out.perView = +el.splide.options.perPage || 1; return out; }
      try { if (window.Flickity) { const el = document.querySelector('.flickity-enabled'); const f = el && Flickity.data(el);
        if (f) { out.lib = 'flickity'; out.total = f.cells.length; return out; } } } catch (e) {}
      try { const $ = window.jQuery; const o = $ && $('.owl-carousel').first().data('owl.carousel');
        if (o) { out.lib = 'owl'; out.total = o._items.length; out.perView = o.settings.items; return out; } } catch (e) {}
      // no library to ask: count the slider's items that are side by side right now
      const root = document.querySelector('[data-sg-slides]') || document.querySelector('[data-sg-deckbox]');
      if (root) {
        const items = [...root.querySelectorAll('.slick-slide:not(.slick-cloned), .swiper-slide:not(.swiper-slide-duplicate), '
          + '.splide__slide:not(.splide__slide--clone), .carousel-item, .glide__slide:not(.glide__slide--clone), .flickity-cell, '
          + '.owl-item:not(.cloned), .keen-slider__slide, .embla__slide, figure, li')].filter(vis);
        const rb = root.getBoundingClientRect();
        const inside = items.filter((e) => { const r = e.getBoundingClientRect();
          return r.left >= rb.left - 2 && r.right <= rb.right + 2 && r.width < rb.width * 0.6; });
        const rows = new Set(inside.map((e) => Math.round(e.getBoundingClientRect().top / 20)));
        if (inside.length >= 2 && rows.size === 1) out.perView = inside.length;
      }
      return out;
    }"""

    FOCUS_JS = r"""() => {
      const a = document.activeElement;
      if (a && a !== document.body && a.blur) a.blur();
      const s = document.querySelector('[data-sg-slides]');
      if (s) s.scrollIntoView({block: 'center'});
      try { window.focus(); } catch (e) {}
    }"""

    def find_slideshow(self, pg):
        frames = [pg.main_frame] + [f for f in pg.frames if f != pg.main_frame
                                    and not is_player(f.url) and not self.external(f.url)]
        for fr in frames:
            try:
                det = fr.evaluate(self.SLIDES_DETECT_JS)
            except Exception:  # noqa: BLE001
                continue
            if det.get("slideshow"):
                return fr, det
        return pg.main_frame, None

    def deck_frames(self, page):
        return [page.main_frame] + [f for f in page.frames if f != page.main_frame
                                    and not is_player(f.url) and not self.external(f.url)]

    @staticmethod
    def frame_for(pg, furl):
        if furl:
            want = strip_frag(furl).split("?")[0]
            for f in pg.frames:
                if f.url == furl or strip_frag(f.url).split("?")[0] == want:
                    return f
        return pg.main_frame

    @staticmethod
    def root_text(fr):
        try:
            return fr.evaluate("""() => { const b = document.querySelector('[data-sg-slides]') ||
                document.querySelector('[data-sg-deckbox]'); return b ? (b.innerText || '').trim().slice(0, 300) : ''; }""")
        except Exception:  # noqa: BLE001
            return ""

    def deck_sig(self, page):
        """Which presentations this view shows ('' = none): tells sections apart."""
        parts = []
        for f in self.deck_frames(page):
            try:
                res = f.evaluate(self.PRESENT_MARK_JS, {"nth": 0})
            except Exception:  # noqa: BLE001
                continue
            parts += res.get("ids") or []
        if not parts:
            fr, det = self.find_slideshow(page)
            if det:
                parts.append(self.root_text(fr) or "slideshow")
        return "\n".join(parts)

    def slides_hint(self, page):
        return bool(self.deck_sig(page))

    def slide_state(self, pg, fr, full=False):
        """What the slide shows now: its text, a fingerprint and a picture - of the presentation
        itself when it can be found on the page, otherwise of the whole window."""
        try:
            st = fr.evaluate(self.SLIDE_STATE_JS, {"whole": bool(full)})
            shot = None
            if not full:
                try:
                    loc = fr.locator("[data-sg-slides], [data-sg-deckbox]").first
                    if loc.count():
                        b = loc.bounding_box()
                        if b and b["width"] >= 300 and 180 <= b["height"] <= 2000:
                            shot = loc.screenshot(type="jpeg", quality=88, timeout=30000, animations="disabled")
                except Exception:  # noqa: BLE001
                    shot = None
            if shot is None:
                shot = pg.screenshot(type="jpeg", quality=88, timeout=30000, animations="disabled")
            return (st["sig"], st["text"], shot)
        except Exception:  # noqa: BLE001
            return None

    def deck_items(self, fr):
        """The slide's own text and pictures, also what is behind a popup."""
        try:
            return set(fr.evaluate(self.SLIDE_STATE_JS, {"nocover": True}).get("items") or [])
        except Exception:  # noqa: BLE001
            return set()

    @staticmethod
    def state_key(st):
        """A slide's words and pictures, without tiny bits such as arrows and hand markers."""
        words = tuple(x.strip() for x in (st[1] or "").splitlines() if len(x.strip()) > 2)
        media = st[0].split("#", 1)[1] if "#" in st[0] else ""
        return words, media

    @classmethod
    def same_slide(cls, a, b):
        if not (a and b):
            return False
        ka, kb = cls.state_key(a), cls.state_key(b)
        if ka[0] or kb[0] or ka[1] or kb[1]:
            return ka == kb
        return img_diff(a[2], b[2]) < 0.02          # nothing but a picture: compare the pictures

    @staticmethod
    def moved_on(old, new, animated=False):
        return new[0] != old[0] or (not animated and img_diff(new[2], old[2]) > 0.04)

    def advance(self, pg, fr, how):
        if how == "api":
            self.gate_on(pg)
            return bool(fr.evaluate(self.API_NEXT_JS))
        if how == "key":
            self.press_key(pg, "ArrowRight")
            return True
        if how in ("button", "start"):              # a 'next' arrow, or 'Get started' on the cover
            if not (fr.evaluate(self.NEXT_MARK_JS, False) if how == "button" else fr.evaluate(self.START_MARK_JS)):
                return False
            self.press(pg, fr.locator("[data-sg-next]").first, look=False)
            return True
        return False

    def to_first_slide(self, pg, fr, det):
        try:
            cnt = (det or {}).get("counter")
            if cnt and cnt[0] > 1:                   # it remembered where it was: back to the start
                for _ in range(min(cnt[0] - 1, self.a.max_slides)):
                    self.press_key(pg, "ArrowLeft")
                    pg.wait_for_timeout(150)
            fr.evaluate(self.FOCUS_JS)
            pg.wait_for_timeout(600)
        except Exception:  # noqa: BLE001
            pass

    def step_slides(self, pg, fr, det, on_slide=None):
        """First pass: from the first slide to the last with the presentation's own controls.
        Returns (slides, how each next slide was reached)."""
        self.to_first_slide(pg, fr, det)
        cur = self.slide_state(pg, fr)
        if not cur:
            return [], []
        slides, methods = [cur], []
        if on_slide:
            on_slide(pg, fr)
        method = None
        start_path = urlparse(pg.url).path
        try:
            info = fr.evaluate(self.SLIDE_INFO_JS) or {}
        except Exception:  # noqa: BLE001
            info = {}
        limit = self.a.max_slides
        if info.get("total") and int(info["total"]) >= 1:
            limit = min(limit, int(info["total"]))         # the library knows how many: exactly those
        seen_keys = {self.state_key(cur)}
        words_seen, media_seen = set(self.state_key(cur)[0]), {self.state_key(cur)[1]}
        stale = 0                                # slides in a row that showed nothing new
        while len(slides) < limit:
            again = self.slide_state(pg, fr)         # moving pictures on this slide: go by its text only
            animated = bool(again) and img_diff(again[2], slides[-1][2]) > 0.01
            moved = None
            for how in ([method] if method else []) + [x for x in ("api", "key", "button", "start") if x != method]:
                try:
                    if not self.advance(pg, fr, how):
                        continue
                except Exception:  # noqa: BLE001
                    continue
                pg.wait_for_timeout(self.a.slide_wait)
                if urlparse(pg.url).path != start_path:
                    moved = "away"
                    break
                new = self.slide_state(pg, fr)
                if new and self.moved_on(slides[-1], new, animated):
                    moved = new
                    if how != "start":
                        method = how
                    methods.append(how)
                    break
            if moved is None or moved == "away":
                break
            if self.same_slide(moved, slides[0]):
                methods.pop()
                break                                    # back at the start: all done
            k = self.state_key(moved)
            if (k[0] or k[1]) and k in seen_keys:        # a slide it had already: it goes round
                methods.pop()
                break
            if not (k[0] or k[1]) and any(img_diff(moved[2], x[2]) < 0.02 for x in slides[-40:]):
                methods.pop()
                break
            new_words = set(k[0]) - words_seen
            stale = 0 if (new_words or k[1] not in media_seen) else stale + 1
            if stale >= 8:                               # the same pictures and captions, only moved
                methods.pop()                            # round: a picture slider - it's all seen
                break
            seen_keys.add(k); words_seen |= set(k[0]); media_seen.add(k[1])
            slides.append(moved)
            if on_slide:
                on_slide(pg, fr)
        return slides, methods

    def open_deck(self, page, ctx, it):
        """Load the page, open the right section and get the presentation ready at its first
        slide. Returns (the page or tab it shows in, its frame, what was detected, new tab)."""
        url = it["page"]
        page.goto(url, wait_until="domcontentloaded", timeout=90000)
        self.settle(page)
        self.load_everything(page, url, 0)
        if it.get("tab") is not None:
            self.open_tab(page, url, 0, it["tab"])
        deck = it.get("deck") or {}
        pg, popup = page, None
        if deck.get("kind") in (None, "page"):
            fr, det = self.find_slideshow(page)
            if det:
                return pg, fr, det, popup
            if deck.get("kind") == "page":
                raise NotAFile("the presentation is not on the page any more")
            deck = {"kind": "button", "n": 0}       # listed by an earlier version of the agent
        fr = self.frame_for(page, deck.get("frame"))
        nth = deck.get("n", 0)
        try:
            res = fr.evaluate(self.PRESENT_MARK_JS, {"nth": nth})
        except Exception:  # noqa: BLE001
            res = None
        if not res or res.get("n", 0) <= nth:
            raise NotAFile("the presentation is not on the page any more")
        if res.get("box"):                           # shown on the page: its cover is slide 1
            fr.evaluate("""() => { document.querySelectorAll('[data-sg-slides]').forEach(e => e.removeAttribute('data-sg-slides'));
                const b = document.querySelector('[data-sg-deckbox]');
                if (b) { b.scrollIntoView({block: 'center'}); b.setAttribute('data-sg-slides', '1'); } }""")
            return pg, fr, {}, popup
        before_pages = len(ctx.pages)
        self.press(page, fr.locator("[data-sg-present]").first, look=False)
        page.wait_for_timeout(2000)
        if len(ctx.pages) > before_pages:
            popup = ctx.pages[-1]
            try:
                popup.wait_for_load_state("domcontentloaded", timeout=20000)
            except Exception:  # noqa: BLE001
                pass
            self.settle(popup)
            pg = popup
        fr, det = self.find_slideshow(pg)
        return pg, fr, (det or {}), popup

    @staticmethod
    def close_page(p):
        if p is not None:
            try:
                p.close()
            except Exception:  # noqa: BLE001
                pass

    def reopen_at(self, page, ctx, it, i, methods, slides):
        """Load the presentation again and step to slide i the way the first pass did."""
        try:
            pg, fr, det, popup = self.open_deck(page, ctx, it)
        except Exception:  # noqa: BLE001
            return None
        self.to_first_slide(pg, fr, det)
        for j in range(i):
            try:
                if not self.advance(pg, fr, methods[j]):
                    break
            except Exception:  # noqa: BLE001
                break
            pg.wait_for_timeout(self.a.slide_wait)
        if self.same_slide(self.slide_state(pg, fr), slides[i]):
            return pg, fr, popup
        self.close_page(popup)
        return None

    def back_to_slide(self, pg, fr, target):
        """An interactive element moved the presentation on: go back to the slide it was on."""
        for how in ("key", "button"):
            try:
                if how == "key":
                    self.press_key(pg, "ArrowLeft")
                else:
                    if not fr.evaluate(self.NEXT_MARK_JS, True):
                        continue
                    self.press(pg, fr.locator("[data-sg-next]").first, look=False)
            except Exception:  # noqa: BLE001
                continue
            pg.wait_for_timeout(self.a.slide_wait)
            if self.same_slide(self.slide_state(pg, fr), target):
                return True
        return False

    def find_toggle(self, pg, fr):
        """The presentation's 'Show interactive elements' button, if it has one.
        Returns the frame it is in (marked data-sg-ie), or None."""
        if self.a.no_hotspots:
            return None
        for f in [fr] + ([pg.main_frame] if pg.main_frame != fr else []):
            try:
                if f.evaluate(self.DECK_CONTROLS_JS):
                    return f
            except Exception:  # noqa: BLE001
                continue
        # no name on it: some show their name only in a tooltip while the mouse is over them
        has = "() => /interactive (elements|items)/i.test(document.body ? document.body.innerText : '')"
        try:
            if not fr.evaluate(has):
                for k in range(fr.evaluate(self.ICONS_NEAR_DECK_JS)):
                    try:
                        fr.locator(f'[data-sg-icon="{k}"]').first.hover(timeout=1500)
                    except Exception:  # noqa: BLE001
                        continue
                    pg.wait_for_timeout(450)
                    if fr.evaluate(has) or (pg.main_frame != fr and pg.main_frame.evaluate(has)):
                        fr.evaluate("(k) => { const e = document.querySelector('[data-sg-icon=\"' + k + '\"]');"
                                    " if (e) e.setAttribute('data-sg-ie', '1'); }", str(k))
                        pg.mouse.move(1, 1)
                        return fr
            pg.mouse.move(1, 1)
        except Exception:  # noqa: BLE001
            pass
        return None

    def spots_on(self, pg, fr, tog):
        """Press 'Show interactive elements'. Returns how many spots it shows (0: none)."""
        for _ in range(2):           # if they were on already, the first press hid them
            try:
                fr.evaluate(self.HOTSPOT_JS, "before")
                self.press(pg, tog.locator("[data-sg-ie]").first, look=False, timeout=2000)
                pg.wait_for_timeout(600)
                n = fr.evaluate(self.HOTSPOT_JS, "after")
            except Exception:  # noqa: BLE001
                return 0
            if n:
                return n
        return 0

    def spots_off(self, pg, fr, tog):
        try:
            fr.evaluate(self.HOTSPOT_JS, "before")
            self.press(pg, tog.locator("[data-sg-ie]").first, look=False, timeout=2000)
            pg.wait_for_timeout(400)
            if fr.evaluate(self.HOTSPOT_JS, "after"):          # that showed them: press once more
                self.press(pg, tog.locator("[data-sg-ie]").first, look=False, timeout=2000)
                pg.wait_for_timeout(400)
        except Exception:  # noqa: BLE001
            pass

    def view_now(self, pg, fr):
        pg.mouse.move(1, 1)
        pg.wait_for_timeout(150)
        return self.slide_state(pg, fr, full=True)

    @classmethod
    def same_view(cls, a, b):
        return cls.same_slide(a, b)

    def close_popup(self, pg, fr, at, base):
        """Close what an interactive element opened, gently: its own close button, the same
        spot again, then Escape. True when the slide looks as it did before."""
        for step in ("button", "again", "escape"):
            try:
                if step == "button":
                    f = next((f for f in [fr] + ([pg.main_frame] if pg.main_frame != fr else [])
                              if f.evaluate(self.CLOSE_NEW_JS)), None)
                    if f is None:
                        continue
                    self.press(pg, f.locator("[data-cb-close]").first, how="script", look=False)
                elif step == "again":
                    self.press(pg, at, look=False)
                else:
                    self.press_key(pg, "Escape")
            except Exception:  # noqa: BLE001
                continue
            pg.wait_for_timeout(450)
            if self.same_view(self.view_now(pg, fr), base):
                return True
        return False

    def note_deck_files(self, found, url):
        """Files, pictures and videos a slide shows: on the list too."""
        before = len(self.items)
        try:
            self.record_found(found, url, 1)
        except Exception:  # noqa: BLE001
            pass
        n = len(self.items) - before
        self.found_in_decks = getattr(self, "found_in_decks", 0) + n
        return n

    def note_intercepted(self, url, intercepted):
        for u, method, nav in intercepted:
            n = normalize(u)
            if not n or method != "GET":
                continue
            if is_player(n) or self.external(n):
                self.add_embed(url, n, "")
            elif kind_of(n) or DOWNLOADISH.search(n):
                before = len(self.items)
                self.add_item(n, kind_of(n) or "documents", url, "from a presentation", how="link")
                self.found_in_decks = getattr(self, "found_in_decks", 0) + len(self.items) - before

    def slide_extras(self, pg, fr, tog, cur, start, url):
        """Open each interactive element on this slide and keep a picture of what it shows.
        Returns (pictures, k, slide): k is None when the slide is done, otherwise the slide
        has to be shown again before element k; slide is where an element took the
        presentation (None if it only got stuck)."""
        n = self.spots_on(pg, fr, tog)
        if not n:
            return [], None, None
        spots = []
        for k in range(min(n, self.a.max_hotspots)):
            try:
                b = fr.locator(f'[data-sg-hs="{k}"]').first.bounding_box()
            except Exception:  # noqa: BLE001
                b = None
            spots.append((b["x"] + b["width"] / 2, b["y"] + b["height"] / 2) if b else None)
        base = self.view_now(pg, fr)
        base_items = self.deck_items(fr)
        pics = []
        held = []
        try:
            for k in range(start, len(spots)):
                at = spots[k]
                if not at or not base:
                    continue
                for f in [fr] + ([pg.main_frame] if pg.main_frame != fr else []):
                    f.evaluate(self.POPUP_MARK_JS)
                try:                          # nothing an element opens may download or leave the page
                    got = self.press(pg, at, strict=True, settle=lambda: pg.wait_for_timeout(900))
                except NotPressed:
                    continue
                held += got[0]
                for p in got[2]:
                    self.close_page(p)
                now = self.view_now(pg, fr)
                if not now or self.same_view(now, base):
                    continue                                  # nothing happened
                items = self.deck_items(fr)
                kept = sum(len(x) for x in base_items & items)
                if base_items and kept < 0.5 * sum(len(x) for x in base_items):
                    return pics, k + 1, self.slide_state(pg, fr)   # it went to another slide
                try:
                    self.note_deck_files(self.collect([fr]), url)
                except Exception:  # noqa: BLE001
                    pass
                shot = now[2]
                if fr == pg.main_frame:              # the presentation and what opened over it
                    try:
                        clip = fr.evaluate(self.POPUP_BOX_JS)
                        if clip:
                            shot = pg.screenshot(clip=clip, type="jpeg", quality=88, animations="disabled")
                    except Exception:  # noqa: BLE001
                        shot = now[2]
                pics.append((now[0], "\n".join(x for x in now[1].splitlines()
                                               if x.strip() and x not in set(base[1].splitlines())), shot, ""))
                if not self.close_popup(pg, fr, at, base):
                    return pics, k + 1, None                  # it won't close: show the slide again
        finally:
            self.note_intercepted(url, held)
        self.spots_off(pg, fr, tog)
        return pics, None, None

    def deck_extras(self, page, ctx, it, slides, methods):
        """Second pass: 'Show interactive elements' on every slide, and open each one."""
        extras = [[] for _ in slides]
        r = self.reopen_at(page, ctx, it, 0, methods, slides)
        if not r:
            return extras
        pg, fr, popup = r
        try:
            tog = self.find_toggle(pg, fr)
            if tog is None:
                return extras
            i, start, budget = 0, 0, 3 * len(slides) + 10
            while i < len(slides) and budget > 0:
                budget -= 1
                pics, k, went = self.slide_extras(pg, fr, tog, slides[i], start, it["page"])
                extras[i] += pics
                if went and not any(self.same_slide(went, s) for s in slides) \
                        and not any(self.same_slide(went, x) for e in extras for x in e):
                    extras[i].append((went[0], went[1], went[2], "goes to another slide"))
                if k is not None:                    # show slide i again, then carry on from element k
                    if not self.back_to_slide(pg, fr, slides[i]):
                        self.close_page(popup)
                        r = self.reopen_at(page, ctx, it, i, methods, slides)
                        if not r:
                            popup = None
                            break
                        pg, fr, popup = r
                        tog = self.find_toggle(pg, fr)
                        if tog is None:
                            break
                    start = k
                    continue
                if i + 1 >= len(slides):
                    break
                try:
                    ok = self.advance(pg, fr, methods[i])
                except Exception:  # noqa: BLE001
                    ok = False
                pg.wait_for_timeout(self.a.slide_wait)
                if not (ok and self.same_slide(self.slide_state(pg, fr), slides[i + 1])):
                    self.close_page(popup)
                    r = self.reopen_at(page, ctx, it, i + 1, methods, slides)
                    if not r:
                        popup = None
                        break
                    pg, fr, popup = r
                    tog = self.find_toggle(pg, fr)
                    if tog is None:
                        break
                i, start = i + 1, 0
        finally:
            self.close_page(popup)
        return extras

    def add_deck_item(self, url, tab, deck, ident, n):
        key = "slides:" + short_hash(url + "\n" + (ident or f"{tab}:{deck.get('n', 0)}:{deck.get('frame')}"), 12)
        it = self.add_item(None, "slides", url, "presentation", how="slides", iid=key)
        if it is not None and it.get("deck") is None:
            it["tab"] = tab
            it["deck"] = deck
            it["slides_expected"] = n
            words = [re.sub(r"^presentation\s*:\s*", "", x.strip(), flags=re.I) for x in (ident or "").splitlines()
                     if x.strip() and not x.startswith("@ ") and not re.search(
                         r"interactive presentation|^(get started|start|begin|launch|open|view|play|present)\b", x.strip(), re.I)]
            title = next((w for w in words if w), "")[:60]
            it["name"] = (f"presentation: {title}" if title else "presentation") + (f" ({n} slides)" if n else "")
        return it

    def note_presentation(self, page, ctx, url, tab):
        """Step 1: which presentations this view shows (nothing is saved yet). The same
        presentation seen from several sections is listed once."""
        found, reload_first = False, False
        for fr in self.deck_frames(page):
            furl = None if fr == page.main_frame else fr.url
            try:
                count = fr.evaluate(self.PRESENT_MARK_JS, {"nth": 0}).get("n", 0)
            except Exception:  # noqa: BLE001
                continue
            for nth in range(min(count, 8)):
                found = True
                try:
                    if reload_first:          # the last one was opened: start from an untouched page
                        page.goto(url, wait_until="domcontentloaded", timeout=90000)
                        self.settle(page)
                        self.load_everything(page, url, 0)
                        if tab is not None:
                            self.open_tab(page, url, 0, tab)
                        fr = self.frame_for(page, furl)
                        reload_first = False
                    res = fr.evaluate(self.PRESENT_MARK_JS, {"nth": nth})
                except Exception:  # noqa: BLE001
                    continue
                ident = (res.get("ids") or [""] * (nth + 1))[nth] if nth < len(res.get("ids") or []) else ""
                if res.get("box"):
                    self.add_deck_item(url, tab, {"kind": "card", "n": nth, "frame": furl}, ident, 0)
                    continue
                n_slides = 0                  # a button opens it: open it once to see what it shows
                try:
                    self.click_mark = len(self.responses)
                    got = self.guarded_click(page, ctx, fr.locator("[data-sg-present]").first, 2000)
                    for p in got[2]:
                        self.close_page(p)
                    reload_first = True
                    dfr, det = self.find_slideshow(page)
                    if det:
                        n_slides = (det.get("counter") or [0, 0])[1] or det.get("total") or 0
                        shown = (dfr.evaluate(self.SLIDE_STATE_JS, {}).get("text") or "")[:300]
                        ident = shown or ident
                except Exception:  # noqa: BLE001
                    pass
                self.add_deck_item(url, tab, {"kind": "button", "n": nth, "frame": furl}, ident, n_slides)
                try:
                    self.press_key(page, "Escape")
                except Exception:  # noqa: BLE001
                    pass
                if not self.same_page(page.url, url):
                    self.back_to(page, url)
        if not found:
            fr, det = self.find_slideshow(page)
            if det:
                ident = self.root_text(fr)
                if not ident:
                    try:
                        ident = (fr.evaluate(self.SLIDE_STATE_JS, {}).get("text") or "")[:300]
                    except Exception:  # noqa: BLE001
                        ident = ""
                n = (det.get("counter") or [0, 0])[1] or det.get("total") or 0
                self.add_deck_item(url, tab, {"kind": "page"}, ident, n)
        if not self.same_page(page.url, url):
            self.back_to(page, url)


    # ---------- the parts of a page that its own script opens and closes ----------
    # Tabs, slide-down sections, 'Show all', picture sliders, video buttons that swap a player,
    # numbered pages filled in by the site's script: each is pressed once on the live page, and
    # what it changed is written down. The offline copy does exactly the same when pressed.
    LIVE_JS = r"""() => {
      if (window.__cb) return true;
      const A = ['class', 'style', 'hidden', 'aria-expanded', 'aria-selected', 'aria-hidden', 'aria-current', 'tabindex', 'open'];
      const cb = window.__cb = {A, n: 0, ng: 0, G: {}};
      const leaf = e => !e.children.length && !/^(SCRIPT|STYLE|TEXTAREA|IFRAME|VIDEO|AUDIO|svg)$/.test(e.tagName);
      const attrs = e => A.map(a => e.getAttribute(a)).concat([leaf(e) ? (e.textContent || '').slice(0, 500) : null]);
      const same = (x, y) => x.length === y.length && x.every((v, i) => v === y[i]);
      const all = () => [...document.body.getElementsByTagName('*')].filter(e => !e.closest('template'));
      const E = i => document.querySelector('[data-cbl="' + i + '"]');
      const setA = (e, a) => { A.forEach((n, j) => a[j] === null ? e.removeAttribute(n) : e.setAttribute(n, a[j]));
                               if (a[A.length] !== null && a[A.length] !== undefined && leaf(e)) e.textContent = a[A.length]; };
      cb.id = e => { let v = e.getAttribute('data-cbl'); if (v === null) { v = String(cb.n++); e.setAttribute('data-cbl', v); } return v; };
      cb.stamp = () => { let h = 0, c = 0; for (const e of document.body.getElementsByTagName('*')) { c++;
          const s = attrs(e).join('|'); for (let i = 0; i < s.length; i += 5) h = (h * 31 + s.charCodeAt(i)) | 0; } return c + ':' + h; };
      cb.grp = g => cb.G[g] || (cb.G[g] = {base: {}, st: {}, boxes: {}, tpl: {}, kind: '', cur0: '0'});
      cb.begin = (g, kind) => {
        const G = cb.grp(g); G.kind = kind;
        G.before = new Map(); for (const e of all()) G.before.set(e, {a: attrs(e), p: e.parentElement});
        G.clone = document.body.cloneNode(true); G.s0 = cb.stamp();
        if (kind !== 'set' && kind !== 'pager' && !G.st['0']) G.st['0'] = {};
        return true;
      };
      const pathOf = e => { const p = []; while (e && e !== document.body) { const par = e.parentElement; if (!par) return null;
          p.unshift([...par.children].indexOf(e)); e = par; } return p; };
      const atPath = (root, p) => { let e = root; for (const i of p) e = e && e.children[i]; return e; };
      const lca = els => { let a = els[0]; while (a && !els.every(x => a.contains(x))) a = a.parentElement; return a; };
      cb.markPager = g => {
        const G = cb.G[g]; if (!G || G.kind !== 'pager') return [];
        const out = [];
        for (const e of document.querySelectorAll('body *')) {
          if (e.children.length || e.closest('template, header, nav, footer')) continue;
          const t = (e.textContent || '').trim();
          if (!/^\d{1,3}$/.test(t)) continue;
          const st = getComputedStyle(e); if (st.cursor !== 'pointer' && e.tagName !== 'BUTTON') continue;
          const sibs = [...(e.parentElement ? e.parentElement.children : [])].filter(x => /^\d{1,3}$/.test((x.textContent || '').trim()));
          if (sibs.length < 2) continue;
          e.setAttribute('data-cbc', g + ':' + t); out.push(t);
        }
        return out;
      };
      cb.rec = (g, k) => {
        const G = cb.grp(g); const out = {changed: 0, structural: false, ids: []};
        if (G.kind === 'pager') cb.markPager(g);
        const now = all(), had = G.before;
        const parents = [];
        for (const [e, v] of had) if (!e.isConnected && v.p && v.p.isConnected) parents.push(v.p);
        for (const e of now) if (!had.has(e) && e.parentElement) parents.push(e.parentElement);
        let box = null;
        if (parents.length) {
          box = lca(parents);
          if (box && box !== document.body && box !== document.documentElement) {
            const bid = cb.id(box), p = pathOf(box);
            if (!(bid in G.boxes) && p) { const c = atPath(G.clone, p); G.boxes[bid] = c ? c.innerHTML : null; }
            G.tpl[k] = {b: bid, h: box.innerHTML};
            out.structural = true;
          } else box = null;
        }
        const st = G.st[k] = G.st[k] || {};
        for (const [e, v] of had) {
          if (!e.isConnected || (box && box.contains(e) && e !== box)) continue;
          const a = attrs(e);
          if (!same(a, v.a)) { const id = cb.id(e); if (!(id in G.base)) G.base[id] = v.a; st[id] = a; out.changed++; out.ids.push(id); }
        }
        if (out.structural) out.changed++;
        return out;
      };
      cb.restore = g => { const G = cb.grp(g);
        for (const bid in G.boxes) { const e = E(bid); if (e && G.boxes[bid] !== null) e.innerHTML = G.boxes[bid]; }
        for (const id in G.base) { const e = E(id); if (e) setA(e, G.base[id]); } return true; };
      cb.isS0 = g => { const G = cb.grp(g);
        for (const id in G.base) { const e = E(id); if (!e || !same(attrs(e), G.base[id])) return false; }
        for (const bid in G.boxes) { const e = E(bid); if (!e || G.boxes[bid] === null) continue;
          const t = document.createElement('template'); t.innerHTML = G.boxes[bid];
          if ((t.content.textContent || '').replace(/\s+/g, '') !== (e.textContent || '').replace(/\s+/g, '')) return false; }
        return true; };
      cb.sameStart = g => cb.stamp() === cb.grp(g).s0;
      cb.setCur = (g, k) => { cb.grp(g).cur0 = k; return true; };
      cb.drop = g => { document.querySelectorAll('[data-cbc^="' + g + ':"]').forEach(e => e.removeAttribute('data-cbc')); delete cb.G[g]; return true; };
      cb.split = g => { const out = [];
        document.querySelectorAll('[data-cbc^="' + g + ':"]').forEach(e => { const g2 = String(cb.ng++);
          e.setAttribute('data-cbc', g2 + ':t'); out.push({g: g2, kind: 'toggle', n: 1, labels: [(e.innerText || '').trim().slice(0, 60)]}); });
        delete cb.G[g]; return out; };
      cb.export = () => { const G = {};
        const tpl = (g, k, b, h) => { const t = document.createElement('template'); t.setAttribute('data-cbt', g + ':' + k);
          t.setAttribute('data-cbb', b); t.innerHTML = h; document.body.appendChild(t); };
        document.querySelectorAll('template[data-cbt]').forEach(t => t.remove());
        for (const g in cb.G) { const o = cb.G[g]; if (!Object.keys(o.st).length) continue;
          G[g] = {kind: o.kind, base: o.base, st: o.st, cur: o.cur0 || '0'};
          for (const bid in o.boxes) if (o.boxes[bid] !== null) tpl(g, 's', bid, o.boxes[bid]);
          for (const k in o.tpl) tpl(g, k, o.tpl[k].b, o.tpl[k].h);
        }
        return {A: A.concat(['#text']), G}; };
      return true;
    }"""

    LIVE_FIND_JS = with_never(r"""() => { /*NEVER*/
      const cb = window.__cb;
      const vis = e => { const r = e.getBoundingClientRect(); return r.width >= 6 && r.height >= 6 && (!e.checkVisibility || e.checkVisibility({visibilityProperty: true})); };
      const lab = e => ((e.innerText || '').trim() || e.getAttribute('aria-label') || e.getAttribute('title') || '').replace(/\s+/g, ' ').trim();
      const realLink = e => { const a = e.closest('a[href]'); if (!a) return false; const h = (a.getAttribute('href') || '').trim();
                              return !!h && h[0] !== '#' && !/^javascript:/i.test(h); };
      const BAD = /log ?out|sign ?(out|up|in)\b|delete|remove|submit|\bsend\b|share|copy|download|print all|upgrade|\bbuy\b|\bpay\b|invite|\badd\b|upload|feedback|subscribe|newsletter|translate|live chat|ask me|full ?-?screen|cookie|\bclose\b|dismiss|\bmenu\b|search|account|dashboard|interactive elements|play video|\bmute\b|captions|settings|\bseek\b|favou?rite|bookmark|assign|\bedit\b/i;
      const OUT = e => !!e.closest('header, nav, footer, [role=banner], [role=navigation], [role=contentinfo], [role=dialog], [role=menu], [role=menubar], form, select, [data-cbc], [data-sg-slides], [aria-label="Chat Widget"], template');
      const ptr = e => { try { return getComputedStyle(e).cursor === 'pointer'; } catch (x) { return false; } };
      const clicky = e => !e.disabled && !realLink(e) && (e.tagName === 'BUTTON' || e.tagName === 'SUMMARY' ||
          /^(button|tab|switch)$/.test(e.getAttribute('role') || '') || e.hasAttribute('aria-expanded') ||
          e.hasAttribute('aria-controls') || e.tagName === 'A' || ptr(e));
      const groups = [], used = new Set();
      document.querySelectorAll('[data-cbc]').forEach(e => used.add(e));
      const take = (kind, ctls, keys) => {
        ctls = ctls.filter(c => !used.has(c));
        if (!ctls.length) return null;
        const g = String(cb.ng++);
        ctls.forEach((c, k) => { used.add(c); c.setAttribute('data-cbc', g + ':' + (keys ? keys[k] : (kind === 'toggle' ? 't' : k))); });
        const o = {g, kind, n: ctls.length, labels: keys || ctls.map(c => lab(c).slice(0, 60))};
        groups.push(o); return o;
      };
      // 1. picture sliders: their dots, and their arrows
      for (const s of document.querySelectorAll('.slick-slider, .swiper, .swiper-container, .splide, .glide, .flickity-enabled, .owl-carousel, [aria-roledescription=carousel]')) {
        if (s.parentElement.closest('[data-cbslider]') || OUT(s) || !vis(s)) continue;
        s.setAttribute('data-cbslider', '');
        let scope = s;
        for (let i = 0; i < 2 && scope.parentElement && scope.parentElement !== document.body; i++) {
          if (scope.parentElement.querySelectorAll('.slick-slider, .swiper, .splide, .glide').length > 1) break;
          scope = scope.parentElement; }
        const dots = [...scope.querySelectorAll('[role=tablist] [role=tab], .slick-dots li > button, .swiper-pagination-bullet, .splide__pagination__page, .glide__bullet, .owl-dot, .flickity-page-dot')]
            .filter(d => !used.has(d) && vis(d));
        const desc = b => (typeof b.className === 'string' ? b.className : '') + ' ' + lab(b) + ' ' + (b.getAttribute('aria-label') || '');
        const arrows = [...scope.querySelectorAll('button, [role=button], .slick-arrow, [class*=prev], [class*=next]')]
            .filter(b => !used.has(b) && !dots.includes(b) && vis(b) && clicky(b) && !b.closest('.slick-slide, .swiper-slide'));
        let prev = arrows.find(b => /prev|left|‹|←|back/i.test(desc(b)));
        let next = arrows.find(b => b !== prev && /next|right|›|→|forward/i.test(desc(b)));
        if (!prev && !next && arrows.length === 2) { prev = arrows[0]; next = arrows[1]; }
        if (dots.length >= 2) {
          const o = take('carousel', dots);
          if (o) { if (prev) { prev.setAttribute('data-cbc', o.g + ':-'); used.add(prev); }
                   if (next) { next.setAttribute('data-cbc', o.g + ':+'); used.add(next); } }
        } else if (prev && next) {
          const o = take('cycle', [next], ['+']);
          if (o) { prev.setAttribute('data-cbc', o.g + ':-'); used.add(prev); }
        }
      }
      // 2. numbered pages the site's script fills in (they have no addresses)
      const byParent = new Map();
      for (const e of document.querySelectorAll('body *')) {
        if (e.children.length || used.has(e) || !/^\d{1,3}$/.test((e.textContent || '').trim())) continue;
        if (!(ptr(e) || e.tagName === 'BUTTON') || realLink(e) || OUT(e) || !vis(e)) continue;
        const p = e.parentElement; if (!byParent.has(p)) byParent.set(p, []); byParent.get(p).push(e);
      }
      for (const [p, els] of byParent) if (els.length >= 2) {
        const o = take('pager', els, els.map(e => (e.textContent || '').trim()));
        if (o) p.setAttribute('data-cbpager', o.g);
      }
      // 3. rows of tabs (also a row of video buttons), and single slide-down sections
      const cands = [];
      for (const e of document.querySelectorAll('button, summary, [role=tab], [role=button], [aria-expanded], [aria-controls], a:not([href]), a[href="#"], a[href=""], h1, h2, h3, h4, h5, h6, p, span, div, li, dt, label')) {
        if (cands.length >= 150) break;
        if (used.has(e) || !clicky(e) || OUT(e) || !vis(e)) continue;
        if (e.closest('[data-cbslider], [data-cbpager], iframe, video, audio')) continue;
        if (e.tagName === 'LABEL' && e.control) continue;
        const par = e.parentElement;
        if (!/^(BUTTON|SUMMARY)$/.test(e.tagName) && !e.getAttribute('role') && par && par !== document.body && ptr(par) && !realLink(par)) continue;
        if (e.querySelector('a[href], input, select, textarea, iframe, video, button')) continue;
        const t = lab(e);
        if (!t || t.length > 90 || BAD.test(t) || NEVER(t) || NEVER(e.getAttribute('aria-label')) || NEVER(e.getAttribute('title'))) continue;
        if (e.getBoundingClientRect().height > 260) continue;          // a whole card, not a button
        cands.push(e);
      }
      const sib = new Map();
      cands.forEach(e => { const p = e.parentElement; if (!sib.has(p)) sib.set(p, []); sib.get(p).push(e); });
      for (const [p, els] of sib) {
        if (els.length >= 2 && els.length <= 12) take('set', els);
        else els.forEach(e => take('toggle', [e]));
      }
      return groups;
    }""")

    def live_parts_on(self):
        return not self.a.no_live_parts and (bool(self.site) or bool(self.a.live_parts))

    def live_settle(self, page, most=2500):
        """After a press: until the page stops changing (a slide-down that animates, a player
        that loads)."""
        self.calm(page, 900, 60)
        end = time.monotonic() + most / 1000
        last = None
        while time.monotonic() < end:
            try:
                s = page.evaluate("() => window.__cb.stamp()")
            except Exception:  # noqa: BLE001
                return
            if s == last:
                return
            last = s
            page.wait_for_timeout(110)

    def record_live_parts(self, page, url, depth):
        try:
            page.evaluate(self.LIVE_JS)
            groups = page.evaluate(self.LIVE_FIND_JS) or []
        except Exception as e:  # noqa: BLE001
            log(f"  couldn't look for tabs and sections: {e}")
            return None
        end = time.monotonic() + max(10, self.a.live_budget)
        kept, queue = 0, list(groups)
        while queue:
            grp = queue.pop(0)
            res = False
            if time.monotonic() < end:
                try:
                    res = self.record_group(page, url, depth, grp, end)
                except Exception as e:  # noqa: BLE001
                    if "another page" in str(e):
                        log(f"  '{(grp.get('labels') or [''])[0][:40]}' goes to another page - noted as a page")
                    res = False
            if isinstance(res, list):          # not tabs after all: each one opens its own part
                queue = res + queue
                continue
            if res:
                kept += 1
            else:
                try:
                    page.evaluate("(g) => window.__cb.drop(g)", grp["g"])
                except Exception:  # noqa: BLE001
                    pass
        if not kept:
            return None
        try:
            data = page.evaluate("() => window.__cb.export()")
        except Exception:  # noqa: BLE001
            return None
        n = len((data or {}).get("G") or {})
        if n:
            log(f"  {n} tab set(s), slide-down section(s), slider(s) and video button(s) recorded - they work offline")
        return data

    def record_group(self, page, url, depth, grp, end):
        g, kind, start = str(grp["g"]), grp["kind"], page.url
        ev = page.evaluate

        def press(k, label=False):
            el = page.locator(f'[data-cbc="{g}:{k}"]').first
            if not el.count():
                return False
            try:
                got = self.press(page, el, how="script",
                                 settle=lambda: self.live_settle(page, 4000 if kind == "pager" else 2500))
            except NotPressed:
                return False
            if self.note_press(url, depth, "", got):
                raise RuntimeError("it went to another page")
            if not self.same_page(page.url, start):
                self.note_page(page.url, start, depth)
                self.back_to(page, start)
                raise RuntimeError("it went to another page")
            return True

        def rec(k):
            return ev("([g, k]) => window.__cb.rec(g, k)", [g, k]) or {}

        def seen():                            # a player or links that only this state shows
            self.note_players(page, url)
            self.note_wistia(page, url)
            self.record_found(self.collect(self.link_frames(page)), url, depth)

        ev("([g, kind]) => window.__cb.begin(g, kind)", [g, kind])
        if kind == "toggle":
            if not press("t"):
                return False
            r = rec("1")
            if not r.get("changed"):
                return False
            seen()
            ev("(g) => window.__cb.restore(g)", g)
            self.live_settle(page, 800)
            return True
        if kind in ("set", "carousel"):
            changed, prev_ids, k0 = 0, None, None
            for k in range(grp["n"]):
                if time.monotonic() > end:
                    break
                if not press(str(k)):
                    continue
                r = rec(str(k))
                ids = set(r.get("ids") or [])
                if kind == "set" and prev_ids and prev_ids <= ids and len(ids) > len(prev_ids) and not r.get("structural"):
                    ev("(g) => window.__cb.restore(g)", g)
                    self.live_settle(page, 800)
                    return ev("(g) => window.__cb.split(g)", g)
                prev_ids = ids
                if r.get("changed"):
                    changed += 1
                    seen()
                    if kind == "set" and time.monotonic() < end:   # parts only this tab shows
                        try:
                            inner = ev(self.LIVE_FIND_JS) or []
                        except Exception:  # noqa: BLE001
                            inner = []
                        for sub in inner:
                            ok = False
                            try:
                                ok = self.record_group(page, url, depth, sub, end)
                            except Exception:  # noqa: BLE001
                                ok = False
                            if isinstance(ok, list):
                                for t in ok:
                                    try:
                                        self.record_group(page, url, depth, t, end)
                                    except Exception:  # noqa: BLE001
                                        pass
                            elif not ok:
                                ev("(g) => window.__cb.drop(g)", sub["g"])
                elif k0 is None:
                    k0 = str(k)
            if k0 is not None:
                press(k0)
            if not ev("(g) => window.__cb.isS0(g)", g):
                ev("(g) => window.__cb.restore(g)", g)
            ev("([g, k]) => window.__cb.setCur(g, k)", [g, k0 or "0"])
            return changed > 0
        if kind == "cycle":
            changed = 0
            for j in range(1, 25):
                if time.monotonic() > end or not press("+"):
                    break
                if ev("(g) => window.__cb.sameStart(g)", g):
                    break
                r = rec(str(j))
                if not r.get("changed"):
                    break
                changed += 1
            ev("(g) => window.__cb.restore(g)", g)
            return changed > 0
        if kind == "pager":
            done, todo, changed, first = set(), list(grp.get("labels") or []), 0, None
            while todo and len(done) < 40 and time.monotonic() < end:
                lab = todo.pop(0)
                if lab in done:
                    continue
                done.add(lab)
                ev("(g) => window.__cb.markPager(g)", g)
                if not press(lab):
                    continue
                r = rec(lab)
                if r.get("changed"):
                    changed += 1
                    seen()
                elif first is None:
                    first = lab
                for l2 in ev("(g) => window.__cb.markPager(g)", g) or []:
                    if l2 not in done and l2 not in todo:
                        todo.append(l2)
            ev("(g) => window.__cb.markPager(g)", g)
            if first:
                press(first)
            if not ev("(g) => window.__cb.isS0(g)", g):
                ev("(g) => window.__cb.restore(g)", g)
            ev("([g, k]) => window.__cb.setCur(g, k)", [g, first or "1"])
            return changed > 0
        return False

    def add_live(self, url, name, data):
        """The recorded parts, and the small script that plays them back, into the offline copy."""
        f = self.offline_dir(url) / name
        if not f.exists():
            return
        blob = json.dumps(data or {"A": [], "G": {}}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        self.add_snippet(f, f"<script data-cb-live>window.__cbLive={blob};{LIVE_RUNTIME}</script>", "data-cb-live")

    # ---------- Genially presentations (in a frame, from genially.com) ----------
    GENIALLY_FRAMES_JS = r"""() => [...document.querySelectorAll('iframe[src]')].map(f => {
        let title = '', e = f;
        for (let d = 0; e && d < 6 && !title; d++, e = e.parentElement) {
          let s = e.previousElementSibling;
          for (let j = 0; s && j < 3 && !title; j++, s = s.previousElementSibling) {
            const h = s.matches('h1,h2,h3,h4,h5,h6') ? s : s.querySelector('h1,h2,h3,h4,h5,h6');
            if (h && /\S/.test(h.innerText || '')) title = h.innerText.trim();
          }
        }
        let u = ''; try { u = new URL(f.getAttribute('src'), document.baseURI).href; } catch (x) {}
        return {src: u, title: title || f.getAttribute('title') || ''};
      })"""
    GENIALLY_STATE_JS = r"""() => {
      const hs = [...document.querySelectorAll('h1, [role=heading][aria-level="1"]')].map(e => (e.textContent || '').trim());
      const h = hs.find(t => /^page\s+\d+\s+of\s+\d+/i.test(t)) || '';
      const m = h.match(/^page\s+(\d+)\s+of\s+(\d+)/i);
      const dlg = [...document.querySelectorAll('[role=dialog]')].filter(d => d.getBoundingClientRect().width > 4);
      const main = document.querySelector('main') || document.body;
      const text = (main.innerText || '').split('\n').map(s => s.trim()).filter(s => s.length > 1).join('\n');
      let hh = 0; const add = t => { for (let i = 0; i < t.length; i++) hh = (hh * 31 + t.charCodeAt(i)) | 0; };
      add(text); for (const e of main.querySelectorAll('[style]')) add(e.getAttribute('style') || '');
      main.querySelectorAll('img').forEach(e => add(e.currentSrc || ''));
      const sig = dlg.length + '|' + hh;
      return {n: m ? +m[1] : 0, total: m ? +m[2] : 0, name: h.replace(/^page\s+\d+\s+of\s+\d+,?\s*/i, '').trim(),
              text, dialogs: dlg.length, dtext: dlg.map(d => d.innerText || '').join('\n').trim(), sig};
    }"""
    GENIALLY_SPOTS_JS = r"""() => {
      document.querySelectorAll('[data-cbg]').forEach(e => e.removeAttribute('data-cbg'));
      const out = []; let i = 0; const W = innerWidth, H = innerHeight;
      const vis = e => { const r = e.getBoundingClientRect(); return r.width >= 4 && r.height >= 4 && r.bottom > 0 && r.right > 0 && r.top < H && r.left < W; };
      const lab = e => (e.getAttribute('aria-label') || e.innerText || '').replace(/\s+/g, ' ').trim();
      const main = document.querySelector('main') || document.body;
      for (const b of main.querySelectorAll('button, [role=button], a[href]')) {
        if (!vis(b) || b.closest('[role=dialog]')) continue;
        const L = lab(b); let kind = 'pop', page = 0;
        const gm = L.match(/go to page (\d+)/i);
        if (gm) { kind = 'goto'; page = +gm[1]; }
        else if (/go to the next page/i.test(L)) kind = 'next';
        else if (/go to the previous page/i.test(L)) kind = 'prev';
        else if (/go to (the )?first page/i.test(L)) kind = 'first';
        else if (/^bullet \d+$/i.test(L)) kind = 'bullet';
        else if (/(bullet \d+\s*){2,}/i.test(L)) continue;          // the row of dots itself
        else if (b.tagName === 'A' && /^https?:/i.test(b.getAttribute('href') || '')) kind = 'link';
        const r = b.getBoundingClientRect();
        b.setAttribute('data-cbg', String(i));
        out.push({i, kind, page, label: L.slice(0, 80), href: b.tagName === 'A' ? b.href : '',
                  x: r.left / W, y: r.top / H, w: r.width / W, h: r.height / H});
        i++;
      }
      return out;
    }"""

    def note_genially(self, page, url):
        """Genially presentations shown in frames: each is listed (once) and stepped through in
        step 3, page by page, in a window of its own."""
        if self.a.no_slides:
            return
        try:
            frames = page.evaluate(self.GENIALLY_FRAMES_JS) or []
        except Exception:  # noqa: BLE001
            return
        seen = set()
        for f in frames:
            fsrc = f.get("src") or ""
            if not fsrc.startswith("http") or fsrc in seen or urlparse(fsrc).netloc.lower() in self.allowed_hosts:
                continue
            seen.add(fsrc)
            n, name = 0, ""
            for fr in page.frames:
                if (fr.url or "").split("?")[0].split("#")[0] == fsrc.split("?")[0].split("#")[0]:
                    try:
                        st = fr.evaluate(self.GENIALLY_STATE_JS) or {}
                        n, name = st.get("total") or 0, st.get("name") or ""
                    except Exception:  # noqa: BLE001
                        pass
                    break
            if not is_genially(fsrc) and not n:      # Genially on a domain of its own: known by its pages
                continue
            title = re.sub(r"^(interactive )?presentation\s*:\s*", "", f.get("title") or "", flags=re.I).strip()
            title = title or re.sub(r"_\d+$", "", name) or "Presentation"
            it = self.add_deck_item(url, None, {"kind": "genially", "frame": fsrc}, f"genially\n{fsrc}", n)
            host = urlparse(fsrc).netloc.lower()
            with self.qlock:                         # where presentations come from (Genially on its own domain too)
                hosts = self.flags.setdefault("deck_hosts", [])
                if host not in hosts:
                    hosts.append(host)
            if it is not None:
                it["name"] = f"presentation: {title[:60]}" + (f" ({n} slides)" if n else "")
                it["deck_title"] = title[:80]

    def g_state(self, pg):
        try:
            return pg.evaluate(self.GENIALLY_STATE_JS) or {}
        except Exception:  # noqa: BLE001
            return {}

    def g_press(self, pg, i, changed):
        """Press a marked Genially button: its picture first, then the button, then by script -
        a see-through layer often lies over its buttons - until changed() says it worked."""
        sel = f'[data-cbg="{i}"]'
        words = self.g_words(pg)
        try:
            pic = pg.locator(f"{sel} img, {sel} svg").count() > 0
        except Exception:  # noqa: BLE001
            pic = False
        def go(what=sel, **k):
            return lambda: self.press(pg, pg.locator(what).first, look=False, words=words, timeout=2000, **k)
        if pic:
            tries = (go(f"{sel} img, {sel} svg"), go(), go(force=True), go(how="script"))
        else:
            tries = (go(how="script"), go(), go(force=True))
        for t in tries:
            try:
                t()
            except Exception:  # noqa: BLE001
                continue
            for _ in range(12):
                pg.wait_for_timeout(120)
                if changed():
                    self.g_top(pg)
                    return True
        self.g_top(pg)
        return False

    def g_words(self, pg):
        """Do the words on a presentation's buttons count? On the site's own pages yes; one from another
        service (Genially) isn't signed in to anything, and its buttons say what the slide is about."""
        fr = pg.frame if isinstance(pg, FrameView) else pg.main_frame
        return urlparse(fr.url or "").netloc.lower() in self.allowed_hosts

    @staticmethod
    def g_top(pg):
        """The presentation fills the window: a click that scrolled it is put back."""
        try:
            pg.evaluate("() => { window.scrollTo(0, 0); document.querySelectorAll('main, body, html').forEach(e => { e.scrollTop = 0; e.scrollLeft = 0; }); }")
        except Exception:  # noqa: BLE001
            pass

    def g_find(self, pg, spot):
        """The same button again after the page was redrawn (its number may have changed)."""
        self.g_top(pg)
        try:
            now = pg.evaluate(self.GENIALLY_SPOTS_JS) or []
        except Exception:  # noqa: BLE001
            return None
        for s in now:
            if s["kind"] == spot["kind"] and s["label"] == spot["label"] and abs(s["x"] - spot["x"]) < 0.02 \
                    and abs(s["y"] - spot["y"]) < 0.02:
                return s["i"]
        return None

    def g_close(self, pg, before):
        for how in ("close", "escape", "again"):
            try:
                if how == "close":
                    self.press(pg, pg.locator('[role=dialog] [aria-label*="close" i], [role=dialog] button').first,
                               look=False, words=self.g_words(pg), timeout=1500, force=True)
                elif how == "escape":
                    self.press_key(pg, "Escape")
                else:
                    self.press(pg, (5, 5), look=False)
            except Exception:  # noqa: BLE001
                continue
            for _ in range(10):
                pg.wait_for_timeout(150)
                st = self.g_state(pg)
                if not st.get("dialogs") and st.get("sig") == before:
                    return True
            if not self.g_state(pg).get("dialogs"):
                return True
        return False

    def g_back(self, pg, n):
        """Back to page n after a button went elsewhere."""
        for _ in range(6):
            st = self.g_state(pg)
            if st.get("n") == n:
                return True
            spots = pg.evaluate(self.GENIALLY_SPOTS_JS) or []
            want = "prev" if st.get("n", 0) > n else "next"
            s = next((x for x in spots if x["kind"] == want), None)
            if not s:
                return False
            cur = st.get("n")
            self.g_press(pg, s["i"], lambda: self.g_state(pg).get("n") != cur)
        return self.g_state(pg).get("n") == n

    def g_extras(self, pg, p, spots):
        """Every picture that opens big, window that opens and gallery dot on one page."""
        ex, out, n = [], [], 0
        base_sig = self.g_state(pg).get("sig")
        for s in spots:
            if s["kind"] in ("next", "prev", "first", "link", "goto"):
                out.append({k: s.get(k) for k in ("kind", "label", "href", "page", "x", "y", "w", "h")})
                continue
            if self.a.no_hotspots or n >= self.a.max_hotspots:
                continue
            i = self.g_find(pg, s)
            if i is None:
                continue
            st0 = self.g_state(pg)
            if not self.g_press(pg, i, lambda: (lambda st: st.get("sig") != st0.get("sig") or st.get("n") != st0.get("n"))(self.g_state(pg))):
                continue
            pg.wait_for_timeout(650)
            st = self.g_state(pg)
            spot = {k: s[k] for k in ("kind", "label", "x", "y", "w", "h")}
            if st.get("n") and st.get("n") != st0.get("n"):           # it goes to another page
                spot.update(kind="goto", page=st["n"])
                out.append(spot)
                if not self.g_back(pg, st0.get("n")):
                    break
                continue
            pg.mouse.move(1, 1)
            self.g_top(pg)
            shot = pg.screenshot(type="jpeg", quality=90)
            ex.append(("", st.get("dtext") or st.get("text") or "", shot, s["label"] or f"element {len(ex) + 1}"))
            spot.update(kind="state" if s["kind"] == "bullet" else "pop", img=len(ex) - 1)
            out.append(spot)
            n += 1
            if s["kind"] != "bullet" and st.get("dialogs"):
                self.g_close(pg, st0.get("sig"))
        first = next((s for s in spots if s["kind"] == "bullet"), None)
        if first is not None:                                          # galleries back to their start
            i = self.g_find(pg, first)
            if i is not None and self.g_state(pg).get("sig") != base_sig:
                self.g_press(pg, i, lambda: self.g_state(pg).get("sig") == base_sig)
        return ex, out

    @staticmethod
    def live_bodies(responses, frame):
        """Everything a presentation's frame loaded (its page, scripts, styles, fonts, data,
        pictures, sounds): (address, content type, bytes), plus the addresses that only came in part."""
        def mine(r):
            try:
                f = r.frame
            except Exception:  # noqa: BLE001
                return False
            while f is not None:
                if f == frame:
                    return True
                f = f.parent_frame
            return False
        out, partial, seen = [], set(), set()
        for r in list(responses):
            try:
                if r.request.method != "GET" or not r.url.startswith("http") or not mine(r):
                    continue
                if r.status == 206:
                    partial.add(r.url.split("#")[0])
                    continue
                if r.status != 200 or r.url in seen:
                    continue
                seen.add(r.url)
                body = r.body()
                ct = (r.headers.get("content-type") or "").split(";")[0].strip() or mimetypes.guess_type(r.url.split("?")[0])[0] or ""
                names = [r.url]
                q = r.request.redirected_from
                while q is not None:                      # the addresses that led here
                    names.append(q.url)
                    q = q.redirected_from
                for u in names:
                    out.append((u.split("#")[0], ct, body))
            except Exception:  # noqa: BLE001
                continue
        doc = (frame.url or "").split("#")[0]
        return {"doc": doc, "files": out, "partial": sorted(partial)}

    LIVE_MEDIA = re.compile(r"\.(png|jpe?g|gif|webp|avif|svg|ico|bmp|mp3|m4a|aac|ogg|oga|wav|mp4|m4v|webm|"
                            r"woff2?|ttf|otf|eot|json|vtt|srt|lottie)$", re.I)

    def save_live(self, live, d, fsrc, page_url):
        """Keep a presentation's own files (shared between presentations, saved once) and a list of
        them next to its viewer; fetch the pictures and sounds its data names that it didn't load
        while it was gone through. Returns what the viewer needs to start it offline."""
        store = self.out / "Files" / "Slides" / "_live"
        files, noq = {}, {}
        texts = []

        def keep(u, ct, body):
            if not body:
                return
            h = hashlib.sha1(body).hexdigest()
            f = store / h[:2] / h
            if not f.exists():
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(body)
            rel = "/" + str(f.relative_to(self.out)).replace(os.sep, "/")
            files.setdefault(u, [rel, ct])
            noq.setdefault(u.split("?")[0], [rel, ct])
            if re.search(r"json|javascript|html|css|xml|text", ct or "") and len(body) < 20_000_000:
                texts.append((ct, body))
        for u, ct, body in live["files"]:
            keep(u, ct, body)
        doc = live["doc"] or fsrc
        if doc not in files and fsrc in files:
            files[doc] = files[fsrc]
        if doc not in files:
            raise RuntimeError("its own page wasn't loaded")
        fam = {".".join((urlparse(u).hostname or "").split(".")[-2:]) for u in files}
        want = list(live.get("partial") or [])
        for ct, body in texts:                          # what its data names but it didn't load
            t = unescape_text(body.decode("utf-8", "replace"))
            data = not re.search(r"javascript|css", ct or "")
            for m in re.finditer(r"https?://[^\s\"'<>()\\`{}|^]+", t):
                u = m.group(0).rstrip(".,;")
                base = u.split("?")[0]
                if u in files or base in noq or not self.LIVE_MEDIA.search(base):
                    continue
                host = urlparse(u).hostname or ""
                if not (data or ".".join(host.split(".")[-2:]) in fam):
                    continue
                want.append(u)
        got = 0
        for u in dict.fromkeys(want):
            if got >= 400 or STOP.halt.is_set():
                break
            try:
                r = self.http.get(u, headers={"Referer": doc, "User-Agent": self.user_agent}, timeout=40)
                if r.status_code == 200 and len(r.content) < 80_000_000:
                    keep(u, (r.headers.get("content-type") or "").split(";")[0].strip(), r.content)
                    got += 1
            except Exception:  # noqa: BLE001
                continue
        pu = urlparse(doc)
        view_rel = "/" + str((d / "view.html").relative_to(self.out)).replace(os.sep, "/")
        man = {"origin": f"{pu.scheme}://{pu.netloc}", "start": doc,
               "path": (pu.path or "/") + ("?" + pu.query if pu.query else ""),
               "view": quote(view_rel), "files": files, "noq": noq}
        (d / "live.json").write_text(json.dumps(man, ensure_ascii=False), "utf-8")
        (self.out / "cb-replay-sw.js").write_text(CB_REPLAY_SW_JS, "utf-8")
        log(f"  kept the presentation's own files ({len(files)}, {got} named in its data) - it runs offline as itself")
        return {"sw": self.rel_url(self.out / "cb-replay-sw.js", d), "manifest": "live.json", "path": man["path"]}

    DECK_FILL_JS = r"""(src) => {
      const base = s => (s || '').split('#')[0];
      const fr = [...document.querySelectorAll('iframe')];
      const f = fr.find(e => base(e.src) === base(src)) || fr.find(e => base(e.src).split('?')[0] === base(src).split('?')[0]);
      if (!f) return false;
      for (let a = f.parentElement; a && a !== document.body; a = a.parentElement) {
        const cs = getComputedStyle(a);       // a 'transform' or 'filter' above would pin it to a box
        if (cs.transform !== 'none' || cs.filter !== 'none' || cs.perspective !== 'none' || /paint|layout|strict|content/.test(cs.contain))
          a.style.setProperty('transform', 'none', 'important'), a.style.setProperty('filter', 'none', 'important'),
          a.style.setProperty('perspective', 'none', 'important'), a.style.setProperty('contain', 'none', 'important');
      }
      f.setAttribute('data-cb-big', '1');
      f.removeAttribute('loading');
      f.style.cssText = 'position:fixed!important;left:0!important;top:0!important;width:100vw!important;' +
        'height:100vh!important;max-width:none!important;max-height:none!important;margin:0!important;' +
        'border:0!important;z-index:2147483647!important;background:#fff!important;display:block!important;' +
        'visibility:visible!important;opacity:1!important;transform:none!important';
      document.documentElement.style.overflow = 'hidden';
      return true;
    }"""

    def deck_in_place(self, page, url, fsrc):
        """Open the lesson page and make its presentation fill the window, as Kapow's 'Make
        presentation full-screen' does: the presentation runs where the site allows it."""
        old = page.viewport_size
        page.set_viewport_size({"width": 1280, "height": 720})
        page.goto(url, wait_until="domcontentloaded", timeout=90000)
        self.settle(page)
        if self.site:
            try:
                self.site.prepare(page, url, 0)
            except Exception:  # noqa: BLE001
                pass
        if not page.evaluate(self.DECK_FILL_JS, fsrc):
            raise RuntimeError("the page no longer shows it")
        fr = None
        for _ in range(60):
            try:
                h = page.locator("iframe[data-cb-big]").first.element_handle(timeout=2000)
                fr = h.content_frame() if h else None
            except Exception:  # noqa: BLE001
                fr = None
            if fr is not None and fr.url and fr.url != "about:blank":
                break
            page.wait_for_timeout(250)
        if fr is None:
            raise RuntimeError("its frame didn't load")
        page.wait_for_timeout(800)                   # it lays itself out for the new size
        return FrameView(page, fr), old

    def capture_genially(self, page, ctx, it, folder):
        """Step 3 for a Genially presentation: make it fill the lesson page (as the site's own
        full-screen button does - it runs where the site allows it) and go through it with its own
        buttons from 'Page 1 of N' to the last page. If it won't run there, it is opened on its own."""
        url = it["page"]
        fsrc = (it.get("deck") or {}).get("frame") or ""
        key = normalize(fsrc) or fsrc
        done = self.flags.setdefault("genially_done", {})
        known = done.get(key)
        if known and (self.out / known["path"]).exists():
            self.flags.setdefault("frame_map", {})[key] = known["view"]
            log("  the same presentation as on another page - saved once, shown here too")
            return {"path": known["path"], "kind": "slides", "bytes": (self.out / known["path"]).stat().st_size,
                    "page": url, "slides": known.get("slides", 0), "same_as": known.get("page")}
        pg, own, old_vp = None, None, None
        seen_resp = []

        def on_resp(r):                              # everything the presentation loads
            seen_resp.append(r)
        try:
            ctx.on("response", on_resp)
        except Exception as e:  # noqa: BLE001
            log(f"  (couldn't watch what the presentation loads: {str(e)[:100]})")
            on_resp = None
        live = None
        try:
            try:                                     # in its place, the way the site shows it
                pg, old_vp = self.deck_in_place(page, url, fsrc)
            except Exception as e:  # noqa: BLE001
                log(f"  (the presentation couldn't be opened in its page: {str(e)[:120]} - opening it on its own)")
                pg = None
            if pg is None:                           # on its own, the size it was made for
                own = pg = ctx.new_page()
                pg.set_viewport_size({"width": 1280, "height": 720})
                pg.goto(fsrc, wait_until="domcontentloaded", timeout=90000, referer=url)
                self.settle(pg)
            st = {}
            for attempt in range(2):
                for _ in range(80):
                    try:
                        st = self.g_state(pg)
                    except Exception:  # noqa: BLE001
                        st = {}
                    if st.get("total"):
                        break
                    pg.wait_for_timeout(250)
                if st.get("total") or own is not None:
                    break
                log("  (the presentation didn't start in its page - opening it on its own)")
                own = pg = ctx.new_page()
                pg.set_viewport_size({"width": 1280, "height": 720})
                pg.goto(fsrc, wait_until="domcontentloaded", timeout=90000, referer=url)
                self.settle(pg)
            if not st.get("total"):
                raise NotAFile("the presentation didn't open")
            total = min(int(st["total"]), self.a.max_slides)
            slides, extras, pages = [], [], []
            for p in range(1, total + 1):
                pg.wait_for_timeout(self.a.slide_wait)
                pg.mouse.move(1, 1)
                self.g_top(pg)
                st = self.g_state(pg)
                shot = pg.screenshot(type="jpeg", quality=90)
                slides.append((f"genially:{st.get('n')}#{len(shot)}", st.get("text") or "", shot))
                try:
                    spots = pg.evaluate(self.GENIALLY_SPOTS_JS) or []
                except Exception:  # noqa: BLE001
                    spots = []
                ex, out = self.g_extras(pg, p, spots)
                extras.append(ex)
                pages.append(out)
                if p >= total:
                    break
                nxt = next((s for s in (pg.evaluate(self.GENIALLY_SPOTS_JS) or []) if s["kind"] == "next"), None)
                if not nxt:
                    log(f"  the presentation ends at page {p} (it says {total})")
                    break
                if not self.g_press(pg, nxt["i"], lambda: (self.g_state(pg).get("n") or 0) > p):
                    log(f"  couldn't get past page {p} of {total}")
                    break
            try:                                     # what it loaded: to run it offline
                live = self.live_bodies(seen_resp, pg.frame if isinstance(pg, FrameView) else pg.main_frame)
            except Exception as e:  # noqa: BLE001
                log(f"  (couldn't keep the presentation's own files: {str(e)[:120]})")
        finally:
            if on_resp is not None:
                try:
                    ctx.remove_listener("response", on_resp)
                except Exception:  # noqa: BLE001
                    pass
            if own is not None:
                self.close_page(own)
            if old_vp:
                try:
                    page.set_viewport_size(old_vp)
                except Exception:  # noqa: BLE001
                    pass
        if not self.reserve_download():
            raise LimitReached()
        title = it.get("deck_title") or re.sub(r"^presentation:\s*|\s*\(\d+ slides\)$", "", it.get("name") or "").strip() \
            or "Presentation"
        ident, decks = f"genially:{key}", self.decks_done.setdefault(url, [])
        if ident not in decks:                           # (a second try keeps its number)
            decks.append(ident)
        deck = decks.index(ident) + 1
        own = f"g:{key}"                                 # its own folder, whenever and however often saved
        res = self.write_slides(slides, folder, url, title, deck, extras, it, inline=True, dir_key=own)
        d = self.deck_dir(folder, url, own, title)
        view = []
        for p, out in enumerate(pages, 1):
            spots = []
            for s in out:
                s = dict(s)
                if "img" in s:
                    s["img"] = f"slide {p:03d} - interactive {s['img'] + 1}.jpg"
                spots.append(s)
            view.append({"img": f"slide {p:03d}.jpg", "spots": spots})
        boot = "null"
        if live:
            try:
                boot = json.dumps(self.save_live(live, d, fsrc, url), ensure_ascii=False).replace("</", "<\\/")
            except Exception as e:  # noqa: BLE001
                log(f"  (couldn't keep the presentation's own files: {str(e)[:120]})")
        html = (GENIALLY_VIEWER_HTML.replace("__TITLE__", htmllib.escape(title)).replace("__AR__", "16/9")
                .replace("__PAGES__", json.dumps(view, ensure_ascii=False).replace("</", "<\\/"))
                .replace("__LIVE__", boot))
        (d / "view.html").write_text(html, "utf-8")
        rel = str((d / "view.html").relative_to(self.out))
        self.flags.setdefault("frame_map", {})[key] = rel
        if res and res.get("path"):
            done[key] = {"path": res["path"], "view": rel, "page": url, "slides": len(slides)}
        return res

    def capture_deck(self, page, ctx, it, folder):
        """Step 3: step through a presentation and save it (counts as one download)."""
        dk = (it.get("deck") or {}).get("kind")
        if dk == "genially":
            return self.capture_genially(page, ctx, it, folder)
        if dk == "kapow-pm" and self.site and hasattr(self.site, "capture_pm"):
            return self.site.capture_pm(page, ctx, it, folder)
        url = it["page"]
        pg, fr, det, popup = self.open_deck(page, ctx, it)
        try:
            info = fr.evaluate(self.SLIDE_INFO_JS) or {}
        except Exception:  # noqa: BLE001
            info = {}
        if (info.get("perView") or 1) >= 2:              # several side by side: pupils' work, logos ...
            self.close_page(popup)
            raise NoFileButton("a picture slider, not a presentation - its pictures are saved with the page")
        try:                                             # the same one, already saved from another page?
            self.to_first_slide(pg, fr, det)
            first = self.slide_state(pg, fr)
            fp = self.deck_print(first)
            known = (self.flags.get("deck_prints") or {}).get(fp) if fp else None
            if known and (self.out / known["path"]).exists():
                self.close_page(popup)
                log("  the same presentation / slider as on another page - saved once, linked here")
                return {"path": known["path"], "kind": "slides", "bytes": (self.out / known["path"]).stat().st_size,
                        "page": url, "slides": known.get("slides", 0), "same_as": known.get("page")}
        except Exception:  # noqa: BLE001
            fp = None

        def on_slide(p, f):
            try:
                self.note_deck_files(self.collect([f]), url)
            except Exception:  # noqa: BLE001
                pass
        try:
            slides, methods = self.step_slides(pg, fr, det, on_slide)
            has_spots = bool(slides) and self.find_toggle(pg, fr) is not None
        finally:
            self.close_page(popup)
        opened = (it.get("deck") or {}).get("kind") == "button"
        if not slides or (len(slides) < 2 and not opened):
            raise NotAFile("no slides could be stepped through")
        ident = (slides[0][1] or slides[0][0])[:500]
        done = self.decks_done.setdefault(url, [])
        if ident in done:                                # saved before: don't count it again
            idx = done.index(ident) + 1
            rel = (self.flags.get("deck_pdf") or {}).get(f"{url}|{idx}")
            pdfs = [self.out / rel] if rel and (self.out / rel).exists() else []
            if not pdfs:                                 # saved by an earlier version
                d = folder / ("slides" if idx == 1 else f"slides {idx}")
                pdfs = sorted(d.glob("*all slides.pdf")) if d.exists() else []
            if pdfs:
                return {"path": str(pdfs[0].relative_to(self.out)), "kind": "slides",
                        "bytes": pdfs[0].stat().st_size, "page": url, "slides": len(slides)}
        known = (self.flags.get("deck_prints") or {}).get(fp) if fp else None
        if known and (self.out / known["path"]).exists():  # another browser saved it a moment ago
            return {"path": known["path"], "kind": "slides", "bytes": (self.out / known["path"]).stat().st_size,
                    "page": url, "slides": known.get("slides", 0), "same_as": known.get("page")}
        if fp:                                           # this browser is on it: the others wait for it
            with self.lock:
                busy = self.flags.setdefault("deck_busy", {})
                if fp in busy and busy[fp] != url:
                    raise RuntimeError("the same presentation is being saved from another page - next round")
                busy[fp] = url
        if not self.reserve_download():                  # a saved presentation counts as one download
            if fp:
                (self.flags.get("deck_busy") or {}).pop(fp, None)
            raise LimitReached()
        extras = [[] for _ in slides]
        if has_spots:
            log(f"  {len(slides)} slides - now opening their interactive elements")
            try:
                extras = self.deck_extras(page, ctx, it, slides, methods)
            except Exception as e:  # noqa: BLE001
                log(f"  couldn't open all interactive elements: {e}")
        if ident not in done:
            done.append(ident)
        deck = done.index(ident) + 1
        title = self.page_index.get(url, {}).get("title", "slides")
        if title and sum(1 for e in self.page_index.values() if e.get("title") == title) > 3:
            slug = [x for x in urlparse(url).path.split("/") if x][-2:]      # many pages share it
            if slug:
                title = f"{title} - {' '.join(slug).replace('-', ' ')}"
        name = re.sub(r"^presentation:\s*", "", it.get("name") or "", flags=re.I)
        name = re.sub(r"\s*\(\d+ slides\)$", "", name).strip()
        if name and name.lower() != "presentation" and not re.fullmatch(
                r"(previous|prev|next|back|forward|slide|slides|carousel|gallery|start|play|[<>«»‹›]+)( slide)?", name, re.I):
            title = name
        try:
            res = self.write_slides(slides, folder, url, title, deck, extras, it)
        except Exception:                                # half written: the next try saves all of it
            (self.flags.get("deck_pdf") or {}).pop(f"{url}|{deck}", None)
            raise
        finally:
            if fp:
                (self.flags.get("deck_busy") or {}).pop(fp, None)
        if fp and res and res.get("path"):
            self.flags.setdefault("deck_prints", {})[fp] = {"path": res["path"], "page": url, "slides": len(slides)}
        return res

    def deck_print(self, st):
        """A presentation's fingerprint: its first slide's words and pictures."""
        if not st:
            return None
        words, media = self.state_key(st)
        if not words and not media:
            return None
        return short_hash("\n".join(words) + "\n" + media, 16)

    def deck_dir(self, folder, url, deck, title):
        """Files/Slides/<the page's place>/<presentation title>/ - one folder per presentation."""
        key = f"{url}|{deck}"
        dirs = self.flags.setdefault("deck_dirs", {})
        for rel, owner in dirs.items():
            if owner == key:
                return self.out / rel
        base = self.fit(self.type_dir(folder, "slides", "") / safe_name(title or "Presentation", 60),
                        self.max_path - 60)
        if str(deck).startswith("g:"):                   # saved by an older version, keyed by its place
            for rel, owner in list(dirs.items()):        # on the page: the same folder, taken over
                if owner.startswith(f"{url}|") and owner[len(url) + 1:].isdigit() and Path(rel).name == base.name:
                    dirs[rel] = key
                    return self.out / rel
        d, n = base, 2
        while str(d.relative_to(self.out)) in dirs:
            d = base.with_name(f"{base.name} ({n})")
            n += 1
        dirs[str(d.relative_to(self.out))] = key
        return d

    def write_slides(self, slides, folder, url, title, deck, extras=None, it=None, inline=False, dir_key=None):
        """Every slide as a picture (plus what its interactive elements show), all the text, one
        PDF of everything, and an offline viewer that the presentation's own buttons open."""
        extras = extras or [[] for _ in slides]
        d = self.deck_dir(folder, url, dir_key or deck, title)
        d.mkdir(parents=True, exist_ok=True)
        pictures, labels = [], []
        n_extra = sum(len(x) for x in extras)
        for i, (_, _, shot) in enumerate(slides, 1):
            p = d / f"slide {i:03d}.jpg"
            p.write_bytes(shot)
            pictures.append(p)
            labels.append(f"Slide {i} of {len(slides)}")
            for j, x in enumerate(extras[i - 1] if i - 1 < len(extras) else [], 1):
                q = d / f"slide {i:03d} - interactive {j}.jpg"
                q.write_bytes(x[2])
                pictures.append(q)
                labels.append(f"Slide {i} of {len(slides)} - interactive element {j}"
                              + (f" ({x[3]})" if len(x) > 3 and x[3] else ""))
        lines = [f"# Slides: {title}" + (f" (set {deck})" if deck > 1 else ""), "",
                 f"Source: {url}", f"Number of slides: {len(slides)}"
                 + (f" (+ {n_extra} pictures of interactive elements)" if n_extra else ""), ""]
        for i, (_, text, _) in enumerate(slides, 1):
            lines += [f"## Slide {i}", "", (text or "").strip() or "(no text - see the picture)", ""]
            for j, x in enumerate(extras[i - 1] if i - 1 < len(extras) else [], 1):
                lines += [f"### Slide {i} - interactive element {j}" + (f" ({x[3]})" if len(x) > 3 and x[3] else ""),
                          "", (x[1] or "").strip() or "(see the picture)", ""]
        (d / "slides text.md").write_text("\n".join(lines), "utf-8")
        pdf = d / f"{safe_name(title, 60)} - all slides.pdf"
        if Image is not None:
            try:
                for i, p in enumerate(pictures):
                    with Image.open(p) as im:
                        im.convert("RGB").save(pdf, "PDF", resolution=110.0, append=i > 0)
            except Exception as e:  # noqa: BLE001
                log(f"  couldn't make the slides PDF: {e}")
        main = pdf if pdf.exists() else d / "slides text.md"
        self.flags.setdefault("deck_pdf", {})[f"{url}|{deck}"] = str(main.relative_to(self.out))
        if not self.a.no_offline:
            odir = self.offline_dir(url)
            odir.mkdir(parents=True, exist_ok=True)
            vname = "slides.html" if deck == 1 else f"slides_{deck}.html"
            info = (it or {}).get("deck") or {}
            tab = (it or {}).get("tab")
            view = "index.html" if tab is None else \
                (self.page_index.get(url, {}).get("tabfiles") or {}).get(str(tab), f"tab_{tab + 1}.html")
            html = (VIEWER_HTML.replace("__TITLE__", htmllib.escape(title))
                    .replace("__BACK__", view if re.match(r"^(index|tab_\d+)\.html$", view) else "index.html")
                    .replace("__SLIDES__", json.dumps([self.rel_url(p, odir) for p in pictures]))
                    .replace("__LABELS__", json.dumps(labels)))
            (odir / vname).write_text(html, "utf-8")
        if not self.a.no_offline and not inline:
            odir = self.offline_dir(url)
            vname = "slides.html" if deck == 1 else f"slides_{deck}.html"
            info = (it or {}).get("deck") or {}
            tab = (it or {}).get("tab")
            view = "index.html" if tab is None else \
                (self.page_index.get(url, {}).get("tabfiles") or {}).get(str(tab), f"tab_{tab + 1}.html")
            btn = (f'<a href="{vname}" data-sg-slides-btn="{vname}" style="position:fixed;right:18px;'
                   f'bottom:{18 + 56 * (deck - 1)}px;z-index:2147483647;background:#1a73e8;color:#fff;'
                   f'font:600 15px system-ui,sans-serif;padding:12px 18px;border-radius:24px;'
                   f'text-decoration:none;box-shadow:0 4px 14px rgba(0,0,0,.3)">'
                   f'&#9654; Slides ({len(slides)})</a>')
            key = "*" if info.get("kind") in (None, "page") or info.get("frame") else str(info.get("n", 0))
            script = DECK_SCRIPT.replace("__K__", key).replace("__VIEWER__", vname)
            for f in odir.glob("*.html"):
                if f.name == "index.html" or f.name.startswith("tab_"):
                    self.add_snippet(f, btn, f'data-sg-slides-btn="{vname}"')
                    if f.name == view or not re.match(r"^(index|tab_\d+)\.html$", view):
                        self.add_snippet(f, script, f'data-sg-deckjs="{key}"')
        log(f"  saved a presentation: {len(slides)} slides"
            + (f" + {n_extra} picture(s) of interactive elements" if n_extra else ""))
        return {"path": str(main.relative_to(self.out)), "kind": "slides",
                "bytes": main.stat().st_size, "page": url, "slides": len(slides)}

    def source_path(self, url, method, post_data, ct):
        p = urlparse(url)
        parts = [safe_name(s, 80) for s in p.path.split("/") if s] or ["index"]
        stem, ext = os.path.splitext(parts[-1])
        if not ext or len(ext) > 8 or not re.match(r"^\.[A-Za-z0-9]+$", ext):
            stem = parts[-1]
            ext = {"application/json": ".json", "text/html": ".html", "text/css": ".css",
                   "application/javascript": ".js", "text/javascript": ".js",
                   "text/plain": ".txt", "application/xml": ".xml", "text/xml": ".xml",
                   "image/svg+xml": ".svg"}.get(ct) or (".json" if "json" in ct else
                                                       mimetypes.guess_extension(ct) or ".data")
        extra = p.query + ("|" + (post_data or "") if method != "GET" else "")
        if extra:
            stem = f"{stem}__{short_hash(extra)}"
        if method != "GET":
            stem = f"{method}_{stem}"
        parts[-1] = stem + ext
        base = self.source_dir / safe_name(p.netloc)
        dest = self.fit(base.joinpath(*parts))

        def clash(d):
            if d.exists() and d.is_dir():
                return True
            for anc in d.parents:
                if anc == base or anc == self.out:
                    break
                if anc.exists() and not anc.is_dir():
                    return True
            return False
        if clash(dest):
            dest = base / "_other" / f"{short_hash(url + extra, 10)}_{parts[-1]}"
        return dest

    def harvest(self, page, url, folder):
        """Inspect > Network: look at what came in since the last look. Saves the page source
        and the site's data files, notes file links found in that data and files the page
        loaded. Done before anything that might change the page, because the browser forgets
        a page's responses once it leaves it."""
        end = len(self.responses)
        for i in range(self.harvested, end):
            if any(a <= i < b for a, b in self.drop):
                continue
            try:
                self.harvest_one(self.responses[i], url, folder, page.main_frame)
            except Exception:  # noqa: BLE001
                continue
        self.harvested = end

    def harvest_one(self, r, page_url, folder, main_frame):
        req = r.request
        u = r.url
        if not u.startswith("http"):
            return
        key = (req.method, u, req.post_data or "")
        if key in self.page_seen:
            return
        self.page_seen.add(key)
        if is_wistia(u) and 200 <= r.status < 300:
            ct0 = (r.headers.get("content-type") or "").lower()
            if re.search(r"json|javascript|html", ct0) or re.search(r"/embed/(medias|iframe)/", u):
                try:
                    got = wistia_media_in(r.text())
                except Exception:  # noqa: BLE001
                    got = {}
                if got:
                    self.flags.setdefault("wistia", {}).update(got)
        self.sniff_stream(r, page_url)
        for mu, ct in self.media_from([r]):                  # a file the page loaded (e.g. a video)
            it = self.add_item(mu, kind_of(mu, ct), page_url, how="network")
            if it is not None and not it.get("size"):
                try:
                    it["size"] = int(r.headers.get("content-length") or 0)
                except Exception:  # noqa: BLE001
                    pass
        if self.a.no_source:
            return
        ct = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
        rtype = req.resource_type
        pu = urlparse(u)
        sensitive = bool(SENSITIVE_URL.search(pu.path + ("?" + pu.query if pu.query else "")))
        if req.method != "GET" and not sensitive:            # a sign-in form, whatever its address
            sensitive = bool(AUTH_FLOW_PATH.search(pu.path)) or holds_password(req.post_data or "")
        row = {"method": req.method, "url": SECRET_PARAM.sub(r"\1[removed]", u), "status": r.status, "type": rtype,
               "content_type": ct}
        if req.method != "GET" and req.post_data and not sensitive:
            row["request_body"] = req.post_data[:20000]
        self.page_rows.append(row)
        wanted = (200 <= r.status < 300 and rtype in SOURCE_TYPES and not sensitive
                  and not NOISE_HOSTS.search(pu.netloc) and not is_player(u)
                  and not ct.startswith(("image/", "video/", "audio/")))
        if not wanted:
            return
        if rtype in ("script", "stylesheet", "font") and key in self.source_known:
            row["saved_as"] = self.source_known[key]
            return
        body = r.body()
        if len(body) > 50_000_000:
            return
        dest = self.source_path(u, req.method, req.post_data, ct)
        data = body
        if "json" in ct and len(body) < 20_000_000:
            try:
                data = json.dumps(json.loads(body), indent=2, ensure_ascii=False).encode("utf-8")
            except Exception:  # noqa: BLE001
                pass
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        row["saved_as"] = str(dest.relative_to(self.out))
        self.source_known[key] = row["saved_as"]
        if rtype == "document" and r.frame == main_frame and not self.page_src_saved:
            (folder / "page - original source.html").write_bytes(body)
            self.page_src_saved = True
        if rtype in ("document", "xhr", "fetch") and len(data) < 20_000_000:
            for fu, k in self.files_in_text([data.decode("utf-8", errors="replace")], page_url):
                self.add_item(fu, k, page_url, how="data")

    STREAM_SNIFF_CT = ("", "text/plain", "application/octet-stream", "binary/octet-stream",
                       "application/x-mpegurl", "audio/mpegurl", "audio/x-mpegurl", "application/xml", "text/xml")

    def sniff_stream(self, r, page_url):
        """Like a stream-catching browser extension: a video playlist (HLS .m3u8 / DASH .mpd)
        the page's player loaded - also one with no telling name - goes on the list, once,
        however many quality versions it has."""
        if self.a.no_videos:
            return
        u = r.url
        if r.status != 200 or r.request.method != "GET" or is_player(u):
            return
        fu = r.frame.url if r.frame else ""
        if is_player(fu) or self.external(fu):
            return
        ct = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
        e = ext_of(u)
        named = e in STREAM_EXT or "mpegurl" in ct or "dash+xml" in ct
        if not named:
            if r.request.resource_type not in ("xhr", "fetch", "other", "media") or ct not in self.STREAM_SNIFF_CT \
                    or (e and e not in (".txt", ".php", ".aspx", ".json", ".xml")):
                return
            try:
                if int(r.headers.get("content-length") or 0) > 3_000_000:
                    return
            except ValueError:
                pass
        try:
            body = r.body()[:3_000_000].decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            return
        head = body.lstrip()[:400]
        if head.startswith("#EXTM3U"):
            if "#EXT-X-STREAM-INF" in body or "#EXT-X-MEDIA:" in body:     # the master: lists the qualities
                lines = body.splitlines()
                for i, line in enumerate(lines):
                    kid = None
                    if line.startswith("#EXT-X-STREAM-INF") and i + 1 < len(lines):
                        kid = lines[i + 1].strip()
                    m = re.search(r'URI="([^"]+)"', line) if line.startswith(("#EXT-X-MEDIA", "#EXT-X-I-FRAME")) else None
                    if m:
                        kid = m.group(1)
                    if kid and not kid.startswith("#"):
                        k = stream_key(urljoin(u, kid))
                        if k != stream_key(u):
                            self.hls_children.add(k)
            elif "#EXTINF" not in body:
                return
            if not named:
                self.add_item(u, "stream", page_url, how="network")
        elif not named and "<MPD" in body[:3000]:
            self.add_item(u, "stream", page_url, how="network")

    def fresh_stream(self, page, it):
        """A stream's link has run out (they often last only minutes): open its page again,
        press play if needed, and take the new link to the same video the moment it shows up."""
        mark = len(self.responses)

        def caught():
            for r in reversed(self.responses[mark:]):
                try:
                    u = r.url
                    if u.startswith("http") and r.status < 400 and it["id"] in (stream_key(u), file_key(normalize(u) or "")):
                        return u
                except Exception:  # noqa: BLE001
                    continue
            return None
        try:
            page.goto(it["page"], wait_until="domcontentloaded", timeout=90000)
            pressed = False
            for step in range(40):                       # up to ~12 s
                u = caught()
                if u:
                    return u
                if step == 6 and not pressed:            # nothing by itself: press play
                    self.play_videos(page)
                    pressed = True
                page.wait_for_timeout(300)
        finally:
            self.drop.append((mark, len(self.responses)))       # not part of any page
        return None

    def files_in_text(self, texts, page_url):
        """File links hidden in the page's data (e.g. a list of resources the page loads)."""
        found = []
        for t in texts:
            t = unescape_text(t)
            for m in ABS_URL_IN_TEXT.finditer(t):
                u = ascii_url(m.group(0).rstrip(".,;"))
                if is_player(u) or self.external(u):
                    if re.search(r"vimeo\.com/(video/)?\d{5,}|watch\?v=|youtu\.be/|/embed/|/file/d/|"
                                 r"/presentation/d/|/document/d/", u):
                        n = normalize(u)
                        if n:
                            self.add_embed(page_url, n, "(found in the page's data)")
                    continue
                k = kind_of(u)
                if k in ("documents", "videos", "audio", "stream"):
                    found.append((u, k))
            for m in REL_FILE_IN_TEXT.finditer(t):
                u = urljoin(page_url, m.group(1))
                found.append((u, kind_of(u) or "documents"))
        return found

    # ---------- offline copy: same look, clickable, no internet needed ----------
    OFFLINE_SCAN_JS = r"""() => {
      const abs = u => { try { return new URL(u, document.baseURI).href } catch (e) { return null } };
      const roots = [document];
      const walk = r => r.querySelectorAll('*').forEach(e => {
          if (e.shadowRoot) { roots.push(e.shadowRoot); walk(e.shadowRoot); } });
      walk(document);
      const assets = new Set(), links = new Set(), media = new Set(), frames = new Set();
      const add = (set, u) => { if (!u) return; const a = abs(String(u).trim());
                                if (a && /^https?:/i.test(a)) set.add(a); };
      const srcset = s => (s || '').split(',').forEach(p => add(assets, p.trim().split(/\s+/)[0]));
      const cssUrls = t => (t.match(/url\(\s*(['"]?)([^'")]+)\1\s*\)/g) || [])
          .forEach(x => add(assets, x.replace(/^url\(\s*['"]?|['"]?\s*\)$/g, '')));
      for (const r of roots) {
        r.querySelectorAll('img, input[type=image]').forEach(e => {
            add(assets, e.currentSrc); add(assets, e.getAttribute('src')); srcset(e.getAttribute('srcset')); });
        r.querySelectorAll('picture source').forEach(e => srcset(e.getAttribute('srcset')));
        r.querySelectorAll('link[href]').forEach(e => {
            const rel = (e.getAttribute('rel') || '').toLowerCase(), as = (e.getAttribute('as') || '').toLowerCase();
            if (/stylesheet|icon/.test(rel) || (/preload|prefetch/.test(rel) && /style|font|image/.test(as)))
                add(assets, e.getAttribute('href')); });
        r.querySelectorAll('image, use').forEach(e => {
            const h = e.getAttribute('href') || e.getAttribute('xlink:href');
            if (h && !h.startsWith('#')) add(assets, h); });
        r.querySelectorAll('[style]').forEach(e => cssUrls(e.getAttribute('style')));
        r.querySelectorAll('[poster]').forEach(e => add(assets, e.getAttribute('poster')));
        r.querySelectorAll('video[src], audio[src], source[src], track[src], embed[src]')
            .forEach(e => add(media, e.getAttribute('src')));
        r.querySelectorAll('object[data]').forEach(e => add(media, e.getAttribute('data')));
        r.querySelectorAll('video, audio').forEach(e => add(media, e.currentSrc));
        r.querySelectorAll('a[href], area[href]').forEach(e => add(links, e.getAttribute('href')));
        r.querySelectorAll('iframe[src], frame[src]').forEach(e => add(frames, e.getAttribute('src')));
      }
      const styles = [];
      document.querySelectorAll('style').forEach((s, i) => {
        s.setAttribute('data-offline-idx', i);
        let t = s.textContent || '';
        try { const rules = s.sheet ? [...s.sheet.cssRules] : [];
              if (rules.length && (!t.trim() || (t.match(/\{/g) || []).length < rules.length))
                  t = rules.map(x => x.cssText).join('\n'); } catch (e) {}
        styles.push(t);
      });
      let adopted = '';
      try { adopted = (document.adoptedStyleSheets || [])
              .map(sh => [...sh.cssRules].map(x => x.cssText).join('\n')).join('\n'); } catch (e) {}
      return {assets: [...assets], links: [...links], media: [...media], frames: [...frames],
              styles, adopted};
    }"""

    OFFLINE_SNAPSHOT_JS = r"""(args) => {
      const M = args.map || {};
      const BASE = document.baseURI;
      const abs = u => { try { return new URL(u, BASE).href } catch (e) { return null } };
      const loc = u => { if (!u) return null; const a = abs(String(u).trim()); if (!a) return null;
          const i = a.indexOf('#'); const base = i >= 0 ? a.slice(0, i) : a, frag = i >= 0 ? a.slice(i) : '';
          return M[base] ? M[base] + frag : null; };

      // 1. note what is shown right now, then copy the page (with web components' insides)
      const live = [document];
      const walk = r => r.querySelectorAll('*').forEach(e => {
          if (e.shadowRoot) { live.push(e.shadowRoot); walk(e.shadowRoot); } });
      walk(document);
      const added = [];
      for (const r of live) {
        r.querySelectorAll('input').forEach(i => { const t = (i.type || '').toLowerCase();
            if (t === 'checkbox' || t === 'radio') { i.checked ? i.setAttribute('checked', '') : i.removeAttribute('checked'); }
            else if (!['password', 'file', 'hidden'].includes(t)) i.setAttribute('value', i.value); });
        r.querySelectorAll('textarea').forEach(t => t.setAttribute('data-sg-text', t.value));
        r.querySelectorAll('option').forEach(o => o.selected ? o.setAttribute('selected', '') : o.removeAttribute('selected'));
        r.querySelectorAll('img, input[type=image], video, audio').forEach(e => { if (e.currentSrc) e.setAttribute('data-sg-cur', e.currentSrc); });
      }
      live.slice(1).forEach(r => { try {
          const t = (r.adoptedStyleSheets || []).map(sh => [...sh.cssRules].map(x => x.cssText).join('\n')).join('\n');
          if (t) { const s = document.createElement('style'); s.textContent = t; r.prepend(s); added.push(s); } } catch (e) {} });
      const root = document.documentElement;
      const doctype = document.doctype ? new XMLSerializer().serializeToString(document.doctype) + '\n' : '';
      let html;
      if (live.length > 1 && root.getHTML) {
        const attrs = [...root.attributes].map(a => ' ' + a.name + '="' +
            a.value.replace(/&/g, '&amp;').replace(/"/g, '&quot;') + '"').join('');
        html = '<html' + attrs + '>' + root.getHTML({serializableShadowRoots: true, shadowRoots: live.slice(1)}) + '</html>';
      } else html = root.outerHTML;
      added.forEach(s => s.remove());
      for (const r of live) r.querySelectorAll('[data-sg-cur],[data-sg-text]').forEach(e => {
          e.removeAttribute('data-sg-cur'); e.removeAttribute('data-sg-text'); });

      // 2. rewrite the copy: it never runs the site's code and never loads anything
      const doc = new DOMParser().parseFromString(html, 'text/html');
      const roots = [doc];
      const twalk = r => r.querySelectorAll('template').forEach(t => { roots.push(t.content); twalk(t.content); });
      twalk(doc);
      doc.querySelectorAll('style[data-offline-idx]').forEach(s => {
          const t = (args.styles || [])[+s.getAttribute('data-offline-idx')];
          if (typeof t === 'string') s.textContent = t;
          s.removeAttribute('data-offline-idx'); });
      if (args.adopted && doc.head) { const s = doc.createElement('style'); s.textContent = args.adopted; doc.head.appendChild(s); }

      const vids = args.videos || [];
      const used = new Set();
      const isLocal = v => v && !/^(https?:|blob:|data:|\/\/)/i.test(v);
      for (const r of roots) {
        r.querySelectorAll('textarea[data-sg-text]').forEach(t => { t.textContent = t.getAttribute('data-sg-text'); t.removeAttribute('data-sg-text'); });
        r.querySelectorAll('script, noscript, base').forEach(e => e.remove());
        r.querySelectorAll('meta[http-equiv]').forEach(m => {
            if (/refresh|content-security-policy|content-type/i.test(m.getAttribute('http-equiv'))) m.remove(); });
        r.querySelectorAll('meta[charset]').forEach(m => m.remove());
        r.querySelectorAll('*').forEach(e => { for (const a of [...e.attributes]) {
            if (/^on/i.test(a.name) || /^data-sg-(dl|next|present|slides|x|more)$/.test(a.name)) e.removeAttribute(a.name);
            else if (/^(href|src|action|formaction)$/i.test(a.name) && /^\s*javascript:/i.test(a.value)) e.setAttribute(a.name, '#'); } });
        r.querySelectorAll('link').forEach(l => { const rel = (l.getAttribute('rel') || '').toLowerCase();
            l.removeAttribute('integrity'); l.removeAttribute('crossorigin');
            if (/stylesheet|icon/.test(rel)) { const v = loc(l.getAttribute('href')); if (v) l.setAttribute('href', v); }
            else if (/preload|prefetch|modulepreload|preconnect|dns-prefetch|manifest/.test(rel)) l.remove(); });
        r.querySelectorAll('img, input[type=image]').forEach(i => {
            const v = loc(i.getAttribute('data-sg-cur')) || loc(i.getAttribute('src'));
            if (v) { i.setAttribute('src', v); i.removeAttribute('srcset'); i.removeAttribute('sizes'); }
            ['data-sg-cur', 'loading', 'decoding', 'crossorigin'].forEach(a => i.removeAttribute(a)); });
        r.querySelectorAll('picture source').forEach(s => s.remove());
        r.querySelectorAll('[poster]').forEach(e => { const v = loc(e.getAttribute('poster')); if (v) e.setAttribute('poster', v); });
        r.querySelectorAll('image, use').forEach(e => ['href', 'xlink:href'].forEach(a => {
            const h = e.getAttribute(a); if (h && !h.startsWith('#')) { const v = loc(h); if (v) e.setAttribute(a, v); } }));
        r.querySelectorAll('[style]').forEach(e => e.setAttribute('style', e.getAttribute('style').replace(
            /url\(\s*(['"]?)([^'")]+)\1\s*\)/g, (m, q, u) => { const v = loc(u); return v ? 'url("' + v + '")' : m; })));
        r.querySelectorAll('video[src], audio[src], source[src], track[src], embed[src], iframe[src], frame[src]')
            .forEach(e => { const v = loc(e.getAttribute('src')); if (v) { e.setAttribute('src', v); used.add(v); } });
        r.querySelectorAll('object[data]').forEach(e => { const v = loc(e.getAttribute('data')); if (v) e.setAttribute('data', v); });
        r.querySelectorAll('a[href], area[href]').forEach(a => { const h = (a.getAttribute('href') || '').trim();
            if (!h || h.startsWith('#') || /^(mailto|tel|sms):/i.test(h)) return;
            const v = loc(h);
            if (v) { a.setAttribute('href', v); a.removeAttribute('target'); }
            else { const x = abs(h); if (x) a.setAttribute('href', x); } });
        r.querySelectorAll('form').forEach(f => { f.setAttribute('action', '#'); f.setAttribute('method', 'get'); });
        r.querySelectorAll('video, audio').forEach(v => {
            v.setAttribute('controls', ''); v.removeAttribute('autoplay');
            const cur = v.getAttribute('data-sg-cur'); v.removeAttribute('data-sg-cur');
            const srcs = [v.getAttribute('src'), ...[...v.querySelectorAll('source')].map(s => s.getAttribute('src'))];
            if (srcs.some(isLocal)) { srcs.filter(isLocal).forEach(s => used.add(s)); return; }
            const pick = loc(cur) || (v.tagName === 'VIDEO' ? vids.find(x => !used.has(x)) : null);
            if (pick) { v.querySelectorAll('source').forEach(s => s.remove()); v.setAttribute('src', pick); used.add(pick); } });
      }
      // saved videos the page shows through a custom player: add them at the end so none is missing
      const left = vids.filter(v => !used.has(v));
      if (left.length && doc.body) {
        const box = doc.createElement('section');
        box.setAttribute('style', 'max-width:1000px;margin:32px auto;padding:16px;font-family:system-ui,sans-serif;border-top:2px solid #ddd');
        const h = doc.createElement('h2'); h.textContent = 'Videos on this page (saved copy)';
        h.setAttribute('style', 'font-size:18px;margin:0 0 12px'); box.appendChild(h);
        left.forEach(v => { const el = doc.createElement('video'); el.setAttribute('controls', '');
            el.setAttribute('src', v); el.setAttribute('style', 'width:100%;max-height:70vh;margin-bottom:16px;background:#000');
            box.appendChild(el); });
        doc.body.appendChild(box);
      }
      if (doc.head) { const meta = doc.createElement('meta'); meta.setAttribute('charset', 'utf-8'); doc.head.prepend(meta); }
      return doctype + doc.documentElement.outerHTML;
    }"""

    def fetch_asset(self, url, referer, depth=0, record=True, quick=False):
        """Save a design file (stylesheet, font, icon, image) for the offline copy."""
        url, _ = urldefrag(url)
        if not url.lower().startswith(("http://", "https://")):
            return None
        n = normalize(url)
        key = file_key(n) if n else None
        info = self.file_for(url)
        if info and ext_of(url) != ".css":
            return self.out / info["path"]
        if url in self.assets:
            return self.out / self.assets[url]
        if key and key in self.asset_keys and ext_of(url) != ".css":
            return self.out / self.asset_keys[key]
        if url in self.asset_fail or depth > 8:
            return None
        if kind_of(url) in COUNTED:          # never a counted download while mapping
            return None
        quick = quick or threading.current_thread().name.startswith("refetch")
        tries_n = 1 if quick else 4
        try:
            for attempt in range(1, tries_n + 1):     # the connection or the site may fail for a moment
                NET.ready()
                try:
                    r = self.http.get(url, headers={"Referer": referer, "User-Agent": self.user_agent},
                                      timeout=(6, 30) if quick else (20, 180))
                except requests.RequestException:
                    if attempt == tries_n:
                        raise
                    NET.wait()
                    time.sleep(attempt * 1.5)
                    continue
                if (r.status_code >= 500 or r.status_code in (408, 425, 429)) and attempt < tries_n:
                    time.sleep(attempt * 2.0)
                    continue
                break
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}")
            ct = r.headers.get("content-type", "").split(";")[0].strip().lower()
            if ct == "text/html" or kind_of(url, ct) in COUNTED:
                self.asset_fail.add(url)
                return None
            p = urlparse(url)
            stem, ext = os.path.splitext(safe_name(p.path.rsplit("/", 1)[-1] or "file", 60))
            if not ext or len(ext) > 6:
                ext = mimetypes.guess_extension(ct) or ext or ""
            is_css = ct == "text/css" or ext.lower() == ".css"
            if is_css:
                ext = ".css"
            dest = self.fit(self.offline / "_assets" / safe_name(p.netloc) / f"{short_hash(url)}_{stem}{ext}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            rel = str(dest.relative_to(self.out))
            self.assets[url] = rel                  # before recursing (@import loops)
            if key:
                self.asset_keys[key] = rel
            if is_css:
                text = r.content.decode("utf-8", errors="replace")
                dest.write_text(self.process_css(text, r.url, dest.parent, depth + 1), "utf-8")
            else:
                dest.write_bytes(r.content)
            return dest
        except Exception as e:  # noqa: BLE001
            if not is_transient(e):           # a passing problem is tried again on the next page
                self.asset_fail.add(url)
            self.assets.pop(url, None)
            if key:
                self.asset_keys.pop(key, None)
            if record:
                with self.qlock:
                    if not any(x.get("type") == "design" and x["url"] == url for x in self.skipped[-500:]):
                        self.skipped.append({"url": url, "page": referer, "type": "design",
                                             "why": "design file (style/font/image): " + str(e)[:200]})
            return None

    def process_css(self, text, base_url, from_dir, depth=0):
        """Point every url(...) / @import in a stylesheet at the saved copy. Fonts go straight
        into the CSS so they also work when a page is opened by double-click."""
        if not text:
            return text
        text = re.sub(r"""@charset\s+["'][^"']*["']\s*;""", "", text, flags=re.I)

        def local(raw):
            raw = (raw or "").strip()
            if not raw or raw.lower().startswith(("data:", "#", "about:", "blob:")):
                return None
            absu = urljoin(base_url, raw)
            frag = urlparse(absu).fragment
            p = self.fetch_asset(absu, base_url, depth)
            if not p or not p.exists():
                return None
            mime = FONT_MIME.get(p.suffix.lower())
            if mime and p.stat().st_size < 8_000_000:
                return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode()
            return self.rel_url(p, from_dir) + (f"#{frag}" if frag else "")

        def sub(m):
            if m.group(2) is not None:
                v = local(m.group(2))
                return f'@import url("{v}")' if v else m.group(0)
            v = local(m.group(4))
            return f'url("{v}")' if v else m.group(0)
        return CSS_REF.sub(sub, text)

    def save_offline(self, page, url, name="index.html"):
        info = page.evaluate(self.OFFLINE_SCAN_JS)
        odir = self.offline_dir(url)
        odir.mkdir(parents=True, exist_ok=True)
        todo = sorted(set(info["assets"]))
        with ThreadPoolExecutor(max_workers=self.a.workers) as ex:
            results = list(ex.map(lambda u: (u, self.fetch_asset(u, url)), todo))
        M = {}
        for u, p in results:
            if p and p.exists():
                M[strip_frag(u)] = self.rel_url(p, odir)
        for u in info["links"] + info["frames"] + info["media"]:
            key = strip_frag(u)
            n = normalize(u)
            if not n or key in M:
                continue
            f = self.file_for(n)
            if f:
                M[key] = self.rel_url(self.out / f["path"], odir)
            elif self.in_scope(n) and kind_of(n) is None:
                M[key] = self.rel_url(self.offline_page_path(self.canon(n)), odir)
        styles = [self.process_css(t, url, odir) for t in info["styles"]]
        adopted = self.process_css(info["adopted"], url, odir) if info["adopted"] else ""
        html_text = page.evaluate(self.OFFLINE_SNAPSHOT_JS,
                                  {"map": M, "styles": styles, "adopted": adopted, "videos": []})
        (odir / name).write_text(html_text, "utf-8")

    def snapshot(self, page, url, name):
        """Save the offline copy of what the page shows now, and remember which mark is which
        download button, so the offline button can open its file once it is downloaded."""
        if self.a.no_offline:
            return None
        keys, ekeys = {}, {}
        try:
            for c in page.evaluate(self.BTN_MARK_JS):
                if self.wanted_button(c, set()) and DL_LABEL.search(c["label"]):
                    keys[str(c["i"])] = c["key"]
            if not self.a.no_explore:
                for c in page.evaluate(self.EXPLORE_JS):
                    ekeys[str(c["i"])] = c["sig"]
            if not self.a.no_slides:
                page.evaluate(self.PRESENT_MARK_JS, {"all": True})
            self.save_offline(page, url, name)
            return (name, keys, ekeys)
        except Exception as e:  # noqa: BLE001
            log(f"  problem making the offline copy ({name}): {e}")
            return None

    @staticmethod
    def add_snap(entry, snap):
        if snap:
            name, keys, ekeys = snap
            if name not in entry["offline_files"]:
                entry["offline_files"].append(name)
            entry["snaps"][name] = keys
            entry.setdefault("esnaps", {})[name] = ekeys

    def write_launchers(self):
        target = self.rel_url(self.offline_page_path(self.start), self.out)
        (self.out / "OPEN WEBSITE OFFLINE.html").write_text(
            '<!DOCTYPE html><meta charset="utf-8"><title>Offline copy</title>'
            f'<meta http-equiv="refresh" content="0; url={target}">'
            f'<p style="font:15px -apple-system,BlinkMacSystemFont,\'Segoe UI\',system-ui,sans-serif;'
            f'margin:40vh 0 0;text-align:center;color:#6e6e73">Opening the offline copy&hellip; '
            f'<a href="{target}">click here if it does not open</a>.</p>', "utf-8")
        (self.out / "Open website offline (Windows).bat").write_text(
            '@echo off\r\ncd /d "%~dp0"\r\n'
            f'start "" "http://localhost:8800/{target}"\r\n'
            'echo Offline website running. Close this window to stop it.\r\n'
            'python -m http.server 8800 --bind 127.0.0.1\r\n', "utf-8")
        sh = self.out / "Open website offline (Mac-Linux).command"
        sh.write_text('#!/usr/bin/env bash\ncd "$(dirname "$0")"\n'
                      f'( sleep 1; open "http://localhost:8800/{target}" 2>/dev/null || '
                      f'xdg-open "http://localhost:8800/{target}" ) &\n'
                      'python3 -m http.server 8800 --bind 127.0.0.1\n', "utf-8")
        try:
            sh.chmod(0o755)
        except Exception:  # noqa: BLE001
            pass

    # ---------- step 1: MAP ----------
    def write_quiz(self, quiz, folder, title, url):
        lines = [f"# Test / quiz: {title}", "", f"Source: {url}", ""]
        for i, q in enumerate(quiz, 1):
            kind = " (choose all that apply)" if q.get("multiple") else ""
            kind = " (written answer)" if q.get("free_text") else kind
            lines.append(f"**{i}. {q.get('question') or '(question text not found - see page text)'}**{kind}")
            for o in q.get("options", []):
                lines.append(f"- {'[x]' if o.get('checked') else '[ ]'} {o.get('label')}")
            lines.append("")
        (folder / "test.md").write_text("\n".join(lines), "utf-8")
        (folder / "test.json").write_text(json.dumps(quiz, indent=2, ensure_ascii=False), "utf-8")

    def read_sitemaps(self):
        """Many sites keep a sitemap listing their pages: add any we'd otherwise miss."""
        base = f"{urlparse(self.start).scheme}://{self.host}"
        maps, seen_maps, added = [base + "/sitemap.xml"], set(), 0
        try:
            r = self.http.get(base + "/robots.txt", timeout=20, headers={"User-Agent": self.user_agent})
            if r.status_code < 400:
                maps += re.findall(r"(?im)^\s*sitemap:\s*(\S+)", r.text)
        except Exception:  # noqa: BLE001
            pass
        while maps and len(seen_maps) < 60:
            m = maps.pop(0)
            if m in seen_maps:
                continue
            seen_maps.add(m)
            try:
                r = self.http.get(m, timeout=30, headers={"User-Agent": self.user_agent})
                if r.status_code >= 400:
                    continue
                body = r.content
                if body[:2] == b"\x1f\x8b":
                    body = gzip.decompress(body)
                text = body.decode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                continue
            for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", text):
                loc = htmllib.unescape(loc)
                if loc.lower().endswith((".xml", ".xml.gz")):
                    maps.append(loc)
                    continue
                n = normalize(loc)
                if n and kind_of(n) is None and self.queue_page(n, None, 1):
                    added += 1
        if added:
            log(f"The site's sitemap lists {added} more page(s) to visit.")

    # ---------- progress you can see: the bars in the window, CHECKLIST.html, TO DO BY HAND ----------
    @staticmethod
    def browser_gone(page):
        try:
            return page.is_closed() or not page.context.browser.is_connected()
        except Exception:  # noqa: BLE001
            return True

    def page_progress(self, pct=0, what=""):
        """One line in the window that keeps updating: all pages, and the page it is on (with
        several agents: how many are busy, and the files saved meanwhile)."""
        STOP.check()
        if self.agent_count > 1:
            now = time.monotonic()
            if now - getattr(self, "_progress_at", 0) < 0.25:
                return
            self._progress_at = now
            done = len(self.pages)
            known = max(done + len(self.queue) + len(self.working), 1)
            got = self.early_note()
            if LOOK.on:
                STATUS.show(f"  {LOOK.bar(done, known, 24, STEP_COLOUR['MAP'])}  {done} of {known} pages"
                            f"{LOOK.paint(f'   {len(self.working)} of {self.agent_count} agents busy', dim=True)}"
                            f"{LOOK.paint(got, dim=True)}{LOOK.paint('   ' + took_so_far(self.started), dim=True)}")
            else:
                STATUS.show(f"ALL PAGES {progress_bar(done, known, 16)} {done}/{known}  |  "
                            f"{len(self.working)} of {self.agent_count} agents busy{got}")
            return
        done = len(self.pages) - (1 if self.current_page in self.page_index else 0)
        known = max(done + len(self.queue) + 1, 1)
        if LOOK.on:
            STATUS.show(f"  {LOOK.bar(done, known, 24, STEP_COLOUR['MAP'])}  {done} of {known} pages"
                        f"{LOOK.paint('   this page ', dim=True)}{LOOK.bar(pct, 100, 8, STEP_COLOUR['MAP'])} "
                        f"{LOOK.paint(what, dim=True)}{LOOK.paint('   ' + took_so_far(self.started), dim=True)}")
            return
        STATUS.show(f"ALL PAGES {progress_bar(done, known, 16)} {done}/{known}  |  THIS PAGE "
                    f"{progress_bar(pct, 100, 16)} {what}")

    def write_checklist(self, final=False):
        """CHECKLIST.html: the whole site as a tree - the main site, its sections, every page
        and every file - each with a box that ticks itself when it is done."""
        if not final and time.monotonic() < getattr(self, "_checklist_next", 0):
            return
        lock = self.__dict__.setdefault("_checklist_lock", threading.Lock())
        if not lock.acquire(blocking=final):
            return                                # another agent is writing it right now
        try:
            took = time.monotonic()
            try:
                tmp = self.out / f"CHECKLIST.{uuid.uuid4().hex[:6]}.tmp"
                tmp.write_text(self.checklist_html(final), "utf-8")
                tmp.replace(self.out / "CHECKLIST.html")
            except Exception as e:  # noqa: BLE001
                log(f"(couldn't update CHECKLIST.html: {e})")
            took = time.monotonic() - took
            self._checklist_next = time.monotonic() + max(5.0, 20 * took)
        finally:
            lock.release()

    FILE_ICON = {"saved": '<i class="m ok"></i>', "listed": '<i class="m wait"></i>',
                 "failed": '<i class="m bad"></i>', "protected": '<i class="m bad"></i>',
                 "skipped": '<i class="m skip"></i>', "not-a-file": '<i class="m na"></i>'}

    def checklist_html(self, final):
        esc = htmllib.escape
        done_pages = {p["url"]: p for p in self.pages}
        waiting = {q[0] for q in self.queue}
        bad_pages = {s["url"]: s.get("why", "") for s in self.skipped if s.get("type", "page") == "page"}
        current = set() if final else set(self.working)
        files_by_page = {}
        for it in self.items.values():
            files_by_page.setdefault(it.get("page") or "", []).append(it)
        root = {"seg": "", "kids": {}, "url": None}
        for u in set(done_pages) | waiting | set(bad_pages) | {u for u in files_by_page if u}:
            pu = urlparse(u)
            segs = [pu.netloc] + [s for s in pu.path.split("/") if s]
            if pu.query:
                segs.append("?" + pu.query)
            node = root
            for s in segs:
                node = node["kids"].setdefault(s, {"seg": s, "kids": {}, "url": None})
            node["url"] = u

        def file_line(it):
            st = it["status"]
            name = esc((Path(it["path"]).name if st == "saved" and it.get("path") else
                        (it.get("label") if it.get("how") in ("button", "button-link") and it.get("label") else
                         self.item_name(it)))[:120])
            why = f' title="{esc(it.get("why") or "")}"' if it.get("why") else ""
            if st == "saved" and it.get("path"):
                name = f'<a href="{quote(it["path"].replace(os.sep, "/"))}">{name}</a>'
            note = {"listed": "waiting", "failed": "will try again", "protected": "protected video",
                    "skipped": "left out by you", "not-a-file": "was a page, not a file"}.get(st, "")
            if st == "saved" and it.get("from_pack"):
                note = "taken from the 'all resources' pack"
            return (f'<li{why}>{self.FILE_ICON.get(st, self.FILE_ICON["listed"])} {name} '
                    f'<span class=k>{esc(category(it))}</span>'
                    + (f' <span class=note>{note}</span>' if note else "") + "</li>")

        def render(node, depth, key=""):
            pd = pt = fs = ft = 0
            parts = []
            u = node["url"]
            if u:
                pt += 1
                if u in done_pages:
                    pd += 1
                files = sorted(files_by_page.get(u, []), key=lambda x: (category(x), self.item_name(x)))
                for it in files:
                    if it["status"] not in ("skipped", "not-a-file"):
                        ft += 1
                        fs += it["status"] == "saved"
                if files:
                    parts.append("<ul>" + "".join(file_line(it) for it in files) + "</ul>")
            for k in sorted(node["kids"]):
                h, s = render(node["kids"][k], depth + 1, key + "/" + k)
                parts.append(h)
                pd, pt, fs, ft = pd + s[0], pt + s[1], fs + s[2], ft + s[3]
            if u in done_pages:
                icon = '<i class="m ok"></i>'
            elif u and u in current:
                icon = '<i class="m now"></i>'
            elif u in bad_pages:
                icon = '<i class="m bad"></i>'
            elif u:
                icon = '<i class="m wait"></i>'
            else:
                icon = '<i class="m ok"></i>' if pt and pd == pt else '<i class="m dir"></i>'
            title = esc((done_pages.get(u) or {}).get("title", "")) if u else ""
            title = f"<span class=t>{title}</span>" if title else ""
            links = ""
            if u:
                links += f' <a class=o href="{esc(u)}" target="_blank">Open on the site</a>'
                if u in done_pages and not self.a.no_offline:
                    off = self.offline_page_path(u)
                    if off.exists():
                        links += f' <a class=o href="{quote(str(off.relative_to(self.out)).replace(os.sep, "/"))}">Offline copy</a>'
                if u in bad_pages:
                    links += f' <span class=note>didn\'t open: {esc(bad_pages[u][:120])}</span>'
            counts = f'<span class=c>{pd:,}/{pt:,} pages &middot; {fs:,}/{ft:,} files</span>'
            head = f'{icon} <b>{esc(node["seg"] or "")}</b> {title} {counts}{links}'
            if not node["kids"] and not parts:
                return f"<div class=leaf>{head}</div>", (pd, pt, fs, ft)
            opened = " open" if depth < 3 else ""
            return (f'<details{opened} data-k="{esc(key)}"><summary>{head}</summary>{"".join(parts)}</details>',
                    (pd, pt, fs, ft))

        body, tot = [], [0, 0, 0, 0]
        for k in sorted(root["kids"]):
            h, s = render(root["kids"][k], 0, k)
            body.append(h)
            tot = [a + b for a, b in zip(tot, s)]
        if files_by_page.get(""):
            body.append('<details data-k="(no page)"><summary><i class="m dir"></i> <b>Files not tied to one page</b>'
                        '</summary><ul>'
                        + "".join(file_line(it) for it in files_by_page[""]) + "</ul></details>")
        wanted = [it for it in self.items.values() if it["status"] not in ("skipped", "not-a-file")]

        def bar(label, done, total, colour="var(--t4)", kind="part"):
            pct = int(100 * done / total) if total else 100
            return (f'<div class="row {kind}"><span class=l>{label}</span><span class=meter><i style="width:{pct}%;'
                    f'background:{colour}"></i></span><span class=v><b>{pct}%</b>{done:,} of {total:,}</span></div>')
        cats = {}
        for it in wanted:
            c = cats.setdefault(category(it), [0, 0])
            c[1] += 1
            c[0] += it["status"] == "saved"
        rows = [bar("Pages mapped", len(self.pages), len(self.pages) + len(self.queue) + len(bad_pages),
                    "var(--t1)", "big"),
                bar("All files saved", sum(c[0] for c in cats.values()), len(wanted), "var(--t3)", "big")]
        rows += [bar(esc(k), v[0], v[1]) for k, v in sorted(cats.items())]
        step = {"map": "1 of 4 - mapping the site", "list": "2 of 4 - making the list",
                "download": "3 of 4 - downloading", "done": "finished"}.get(self.phase, self.phase)
        now = {"map": 1, "list": 2, "download": 3}.get(self.phase, 5)
        steps = "".join(f'<li class="{"done" if i < now else "now" if i == now else ""}">'
                        f'<i style="background:var(--t{i})"></i>{name}</li>'
                        for i, name in enumerate(STEP_NAMES, 1))
        refresh = "" if final else '<noscript><meta http-equiv="refresh" content="10"></noscript>'
        live_attr = "" if final else " data-live"
        live_btn = "" if final else ('<button class=live id=live type=button hidden title="This page refreshes '
                                     'itself every 10 seconds while the agent runs. Click to pause.">'
                                     '<i></i><span></span></button>')
        return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">{refresh}
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Checklist - {esc(self.host)}</title>
<link rel="icon" href="{FAVICON}">
<style>{REPORT_CSS}</style></head><body{live_attr}><main>
<header class=top><div><h1>Checklist</h1>
<p class=sub>{esc(self.host)} &middot; {"finished" if self.phase == "done" else "step " + step} &middot; updated {time.strftime("%d %b %Y %H:%M:%S")}</p></div>
{live_btn}</header>
<ul class=steps>{steps}</ul>
<section class=group>{"".join(rows)}</section>
<p class=key><span><i class="m ok"></i>done</span><span><i class="m wait"></i>waiting</span>
<span><i class="m now"></i>working on it now</span><span><i class="m bad"></i>couldn't (see TO DO BY HAND.html)</span>
<span><i class="m skip"></i>left out by you</span></p>
<section class="group tree">{"".join(body)}</section>
<p class=foot>Vimeo/YouTube videos are listed in streamed_videos.csv (they play online). Other websites: outside_websites.csv.</p>
</main><script>{CHECKLIST_JS}</script></body></html>"""

    def todo_items(self):
        """Only what really needs a person: things the agent tried and could not do."""
        rows = []
        for it in self.items.values():
            if it["status"] == "failed" and it.get("tries", 0) >= 3:
                if it["kind"] == "slides":
                    rows.append(("Presentation", it["page"], self.item_name(it),
                                 "Open the page and go through the presentation. The agent couldn't step "
                                 "through its slides.", it.get("why", "")))
                else:
                    where = self.type_dir(self.folder_for(it["page"]) if it.get("page") else self.out / "site" / "_other",
                                          it["kind"], self.item_name(it))
                    lab = (it.get("label") or "").strip()
                    rows.append(("File", it.get("page") or it.get("url"), self.item_name(it),
                                 (f"Open the page and click '{lab[:80]}'." if lab else "Open the link and download it.")
                                 + f" Save it in: {where.relative_to(self.out)}", it.get("why", "")))
            elif it["kind"] == "slides" and it["status"] == "not-a-file" and it.get("tries", 0) >= 1:
                rows.append(("Presentation", it["page"], self.item_name(it),
                             "Open the page and check the presentation. The agent couldn't step through it.",
                             it.get("why", "")))
        for s in self.skipped:
            if s.get("type", "page") == "page":
                rows.append(("Page", s["url"], s["url"], "This page didn't open. Open it and check it.",
                             s.get("why", "")))
        return rows

    def write_todo(self):
        rows = self.todo_items()
        f = self.out / "TO DO BY HAND.html"
        waiting = sum(1 for it in self.items.values() if it["status"] in ("listed", "failed")
                      and it.get("tries", 0) < 3)
        if not rows:
            f.unlink(missing_ok=True)
            return rows
        esc = htmllib.escape
        items = "".join(
            f'<li><input type=checkbox data-k="{esc(kind + "|" + (link or "") + "|" + name[:150])}" '
            f'aria-label="Done: {esc(name[:150])}"><div class=what><b>{esc(kind)}:</b> {esc(name[:150])}'
            f'<p class=link><a href="{esc(link or "")}" target="_blank">{esc(link or "")}</a></p><p>{esc(what)}</p>'
            + (f'<p class=note>Reason: {esc(why[:200])}</p>' if why else "") + "</div></li>"
            for kind, link, name, what, why in rows)
        f.write_text(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>To do by hand ({len(rows)})</title>
<link rel="icon" href="{FAVICON}">
<style>{REPORT_CSS}</style></head><body><main>
<header class=top><div><h1>To do by hand</h1>
<p class=sub>{len(rows)} thing(s) the agent tried and couldn't do. Each has the link to open.
Tick them off as you go &ndash; this page remembers the ticks.</p></div></header>
<ol class="group todo">{items}</ol>
{f"<p class=foot>{waiting} other file(s) are simply waiting for your next download allowance - the agent gets those by itself.</p>" if waiting else ""}
</main><script>{TODO_JS}</script></body></html>""", "utf-8")
        return rows

    def process_page(self, page, ctx, url, parent, depth, final=None, fp=None, kind="page"):
        quiet = kind == "presentation"           # an app page whose buttons change the account
        raw = (page.title() or "").strip()
        if not re.search(r"\w", raw):
            try:
                raw = page.locator("h1").first.inner_text(timeout=1000)
            except Exception:  # noqa: BLE001
                raw = ""
        title = safe_name(raw or urlparse(url).path.rsplit("/", 1)[-1] or "Home page", 120)
        folder = self.folder_for(url)
        folder.mkdir(parents=True, exist_ok=True)
        entry = {"url": url, "title": title, "parent": parent, "depth": depth,
                 "folder": str(folder.relative_to(self.out)), "has_test": False,
                 "slides": 0, "tabs": 0, "offline_files": [], "snaps": {}}
        if final and final != url:
            entry["final"] = final               # the address it ended up on (a redirect)
        if fp:
            entry["print"] = fp
        with self.qlock:
            self.pages.append(entry)
            self.page_index[url] = entry
            if final and final != url:
                self.page_index.setdefault(final, entry)

        self.page_progress(15, "reading the page")
        # 1. the page as it is shown
        try:
            (folder / "page - as shown.html").write_text(page.content(), "utf-8")
        except Exception as e:  # noqa: BLE001
            log(f"  could not save the page HTML: {e}")
        self.screenshot(page, folder / "screenshot.png")
        tabs = []
        if not self.a.no_tabs and not quiet and not self.live_parts_on():
            try:
                tabs = page.evaluate(self.TABS_MARK_JS)
            except Exception:  # noqa: BLE001
                tabs = []
        md_parts = [self.frames_markdown(page, self.content_frames(page))]
        quiz = self.extract_quiz(self.content_frames(page))
        self.harvest(page, url, folder)
        self.record_found(self.collect(self.link_frames(page)), url, depth)
        if not self.a.no_videos:
            self.play_videos(page, url, depth)
            self.harvest(page, url, folder)

        live = None
        if not quiet and self.live_parts_on():
            self.page_progress(20, "tabs, slide-down sections, sliders and video buttons")
            live = self.record_live_parts(page, url, depth)

        self.page_progress(25, "offline copy")
        # 2. offline copy of this view
        try:
            views = {page.evaluate(self.STATE_JS): "index.html"}
        except Exception:  # noqa: BLE001
            views = {}
        self.add_snap(entry, self.snapshot(page, url, "index.html"))
        if (live or self.site) and not self.a.no_offline:
            self.add_live(url, "index.html", live)

        self.page_progress(30, "download buttons")
        # 3. download buttons, download menus, video buttons: what do they give?
        btn = {"tried": set(), "parents": {}}
        if not self.a.no_buttons and not quiet:
            self.discover_buttons(page, ctx, url, depth, btn, None)
            self.harvest(page, url, folder)

        # 4. every tab
        tab_files, slide_tabs = {}, []
        decks_seen = set()
        if not self.a.no_slides:
            decks_seen.add(self.deck_sig(page))
        seen_text = set(md_parts)
        for k in range(len(tabs)):
            self.page_progress(45 + int(30 * k / max(len(tabs), 1)), f"section {k + 1} of {len(tabs)}")
            res = self.open_tab(page, url, depth, k)
            if not res:
                continue
            if res[0] == "page":
                tab_files[str(k)] = self.rel_url(self.offline_page_path(res[1]), self.offline_dir(url))
                continue
            label = res[1]
            try:
                view = page.evaluate(self.STATE_JS)
            except Exception:  # noqa: BLE001
                view = None
            if view in views:            # nothing new to save: the same view as before
                if k < len(tabs) and not tabs[k].get("anchor"):
                    tab_files[str(k)] = views[view]          # offline, this pill goes back to that view
                continue
            views[view] = f"tab_{k + 1}.html"
            tm = self.frames_markdown(page, [page.main_frame])
            if tm and tm not in seen_text:
                seen_text.add(tm)
                md_parts.append(f"\n\n---\n\n## Tab: {label}\n\n{tm}")
            for q in self.extract_quiz([page.main_frame]):
                if q not in quiz:
                    quiz.append(q)
            self.record_found(self.collect(self.link_frames(page)), url, depth)
            if not self.a.no_videos:
                self.play_videos(page, url, depth)
            self.screenshot(page, folder / f"screenshot - tab {k + 1} {safe_name(label, 40)}.png")
            snap = self.snapshot(page, url, f"tab_{k + 1}.html")
            if snap:
                self.add_snap(entry, snap)
                tab_files[str(k)] = snap[0]
            if not self.a.no_buttons:
                self.discover_buttons(page, ctx, url, depth, btn, k)
            if not self.a.no_slides:
                sig = self.deck_sig(page)
                if sig and sig not in decks_seen:    # a presentation only this section shows
                    decks_seen.add(sig)
                    slide_tabs.append(k)
            self.harvest(page, url, folder)
        entry["tabs"] = sum(1 for v in tab_files.values() if v.startswith("tab_"))
        entry["tabfiles"] = dict(tab_files)
        if tab_files and not self.a.no_offline:
            self.add_tab_switcher(url, tab_files)

        self.page_progress(75, "presentations")
        # 5. presentations: noted now, stepped through and saved in step 3
        if not self.a.no_slides:
            try:
                if tabs:
                    self.open_tab(page, url, depth, 0)
                if self.site and self.site.note_decks(page, url, kind):
                    slide_tabs = []                # the site's agent knows its presentations
                else:
                    self.note_genially(page, url)
                    self.note_presentation(page, ctx, url, None)
                for k in slide_tabs:
                    page.goto(url, wait_until="domcontentloaded", timeout=90000)   # untouched presentation
                    self.settle(page)
                    self.load_everything(page, url, depth)
                    res = self.open_tab(page, url, depth, k)
                    if res and res[0] == "tab":
                        self.note_presentation(page, ctx, url, k)
            except Exception as e:  # noqa: BLE001
                log(f"  problem noting a presentation: {e}")

        # 6. what Inspect shows (the rest of it)
        self.harvest(page, url, folder)

        self.page_progress(85, "other buttons and cards")
        # 7. other clickable things (cards, 'Read more' buttons): where do they lead?
        if not self.a.no_explore and not quiet:
            try:
                first_view = next(iter(views), None)
                try:                                      # nothing changed it: no need to load it again
                    same = (first_view is not None and self.same_page(page.url, url)
                            and page.evaluate(self.STATE_JS) == first_view)
                except Exception:  # noqa: BLE001
                    same = False
                if not same:
                    page.goto(url, wait_until="domcontentloaded", timeout=90000)
                    self.settle(page)
                    self.scroll_everything(page)
                    self.harvested = len(self.responses)  # the reload brings nothing new
                page.evaluate(self.TABS_MARK_JS)          # sections were done already
                self.explore_clicks(page, ctx, url, depth)
                self.harvest(page, url, folder)
            except Exception as e:  # noqa: BLE001
                if is_transient(e):
                    NET.wait()                            # the connection: once more when it's back
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=90000)
                        self.settle(page)
                        self.scroll_everything(page)
                        self.harvested = len(self.responses)
                        page.evaluate(self.TABS_MARK_JS)
                        self.explore_clicks(page, ctx, url, depth)
                        self.harvest(page, url, folder)
                        e = None
                    except Exception as e2:  # noqa: BLE001
                        e = e2
                if e is not None:
                    log(f"  problem trying other clickable items: {plain_error(e) if is_transient(e) else e}")
        self.harvested = max(self.harvested, len(self.responses))   # the reload: already seen
        for d in self.pending_dl:
            try:
                d.cancel()
            except Exception:  # noqa: BLE001
                pass
        self.pending_dl.clear()

        # 8. text, tests and the network log
        if not self.a.no_source:
            (folder / "network log.json").write_text(
                json.dumps(self.page_rows, indent=1, ensure_ascii=False), "utf-8")
        md = f"# {title}\n\nSource: {url}\n\n" + "\n".join(p for p in md_parts if p)
        (folder / f"{safe_name(title, 80)}.md").write_text(md, "utf-8")
        if quiz:
            self.write_quiz(quiz, folder, title, url)
            entry["has_test"] = True

    FINGERPRINT_JS = r"""() => {
      const b = document.body;
      if (!b) return '';
      const text = ((document.title || '') + '\n' + (b.innerText || '')).replace(/\s+/g, ' ').trim();
      const pics = [...document.images].slice(0, 300).map(i => (i.currentSrc || i.src || '').split('?')[0]);
      return text.length < 40 && !pics.length ? '' : text + '\n' + pics.join('\n');
    }"""

    def fingerprint(self, page):
        """What the page shows, in short: two addresses that show exactly the same are one page."""
        try:
            t = page.evaluate(self.FINGERPRINT_JS)
        except Exception:  # noqa: BLE001
            return None
        return hashlib.sha1(t.encode("utf-8", "ignore")).hexdigest() if t else None

    def saved_pages(self):
        """Pages saved (an address that led to a page already saved isn't counted twice)."""
        return sum(1 for p in self.pages if not p.get("same_as"))

    def page_failed(self, url, parent, depth, why):
        """It couldn't be opened, even after trying again: noted, and tried once more at the end."""
        with self.qlock:
            self.page_tries[url] = self.page_tries.get(url, 0) + 1
            self.skipped[:] = [x for x in self.skipped if not (x.get("type") == "page" and x["url"] == url)]
            self.skipped.append({"url": url, "page": parent or "", "why": str(why)[:300], "type": "page",
                                 "depth": depth, "tries": self.page_tries[url]})
        log(f"  could not open: {plain_error(why) if is_transient(why) else str(why).splitlines()[0][:200]}")

    def page_missing(self, url, parent, status):
        """The site says the page isn't there (404): nothing to save, and links to it stay online."""
        with self.qlock:
            if not any(x.get("type") == "missing" and x["url"] == url for x in self.skipped):
                self.skipped.append({"url": url, "page": parent or "", "type": "missing",
                                     "why": f"the site says this page doesn't exist (HTTP {status})"})
        log(f"  this page doesn't exist on the site (HTTP {status}) - nothing to save")

    def page_alias(self, url, parent, depth, other):
        """The same page as one already saved (another address for it): kept once. The offline
        copy's links to this address open that page."""
        first = self.page_index.get(other) or {}
        entry = {"url": url, "title": first.get("title", ""), "parent": parent, "depth": depth,
                 "folder": first.get("folder", ""), "same_as": first.get("same_as") or first.get("url", other),
                 "has_test": False, "slides": 0, "tabs": 0, "offline_files": [], "snaps": {}}
        with self.qlock:
            self.pages.append(entry)
            self.page_index[url] = entry
        log(f"  the same page as {entry['same_as']} - kept once")

    def drop_page(self, url):
        """A page that didn't get finished: forget what was started, so it is done again."""
        with self.qlock:
            e = self.page_index.get(url)
            if e is None or e.get("url") != url:
                return
            self.page_index.pop(url, None)
            if e.get("final") and self.page_index.get(e["final"]) is e:
                self.page_index.pop(e["final"], None)
            try:
                self.pages.remove(e)
            except ValueError:
                pass
            for k in [k for k, v in self.prints.items() if v == url]:
                self.prints.pop(k, None)
            for a in [a for a in self.pages if a.get("same_as") == url]:
                self.pages.remove(a)
                self.page_index.pop(a["url"], None)
                if not any(q[0] == a["url"] for q in self.queue):
                    self.queue.append([a["url"], a.get("parent"), a.get("depth", 1)])

    def requeue(self, url, parent, depth):
        with self.qlock:
            if url not in self.page_index and not any(q[0] == url for q in self.queue):
                self.queue.insert(0, [url, parent, depth])

    def same_as_start(self, resp, url):
        """Some websites answer every address with one page that builds itself in the browser, and
        call that answer an error ('403') for all but the start page. It is the page all the same:
        word for word what the start page sent."""
        try:
            return bool(self.flags.get("start_answer")) and hashlib.sha1(resp.body()).hexdigest() == self.flags["start_answer"]
        except Exception:  # noqa: BLE001
            return False

    def visit(self, page, ctx, url, parent, depth):
        self.responses.clear()
        self.drop, self.click_mark = [], 0
        self.harvested, self.page_rows, self.page_seen, self.page_src_saved = 0, [], set(), False
        resp, asked = None, False
        for attempt in range(1, 5):
            NET.ready()
            self.drop.append((0, len(self.responses)))          # an attempt that failed is not the page
            try:
                resp = page.goto(url, wait_until="domcontentloaded", timeout=90000)
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                if "Download is starting" in msg or "ERR_ABORTED" in msg:     # the link was a file
                    self.wait_downloads(page, 0, 5000)
                    if self.pending_dl:
                        self.link_was_file(url, parent)
                        return
                if is_transient(e) and attempt < 4:
                    NET.wait()                       # the connection: wait until it's back
                    time.sleep(min(20.0, 2.0 * attempt * attempt))
                    continue
                self.page_failed(url, parent, depth, msg)
                return
            status = resp.status if resp is not None else 200
            if status in (404, 410):
                self.page_missing(url, parent, status)
                return
            if status >= 500 or status in (408, 425, 429):
                if attempt < 4:                      # the site is busy: wait a moment, try again
                    ra = (resp.headers.get("retry-after") or "") if resp is not None else ""
                    wait = min(int(ra), 120) if ra.isdigit() else min(30.0, 3.0 * attempt * attempt)
                    if status == 429:
                        NET.slow_down(wait)
                    time.sleep(wait)
                    continue
                self.page_failed(url, parent, depth, f"HTTP {status} (the site had a problem)")
                return
            if status >= 400 and not self.same_as_start(resp, url):    # refused: what it shows is not the page
                self.settle(page)
                if self.looks_logged_out(page, url):
                    break                            # it shows a sign-in form: see below
                if not asked and attempt < 4:
                    asked = True
                    if self.login_ran_out(page):
                        log("  The site logged us out - signing in again.")
                        self.sign_in_again(page, ctx, url, parent, depth)
                        continue
                if attempt < 4:                      # a site's guard often lets you in a moment later
                    time.sleep(2.0 * attempt)
                    continue
                self.page_failed(url, parent, depth, f"HTTP {status} (the site refused to show this page)")
                return
            break
        if resp is not None and resp.status == 200 and url == self.start and "start_answer" not in self.flags:
            try:
                self.flags["start_answer"] = hashlib.sha1(resp.body()).hexdigest()
            except Exception:  # noqa: BLE001
                pass
        ct = (resp.headers.get("content-type") or "") if resp is not None else ""
        if ct and not ct.startswith(("text/html", "application/xhtml", "text/plain")) and kind_of(url, ct):
            self.link_was_shown_file(resp, url, parent, ct)      # a PDF or picture the browser showed
            return
        self.settle(page)
        if self.looks_logged_out(page, url) or self.sent_to_public_page(page, url):   # it shows a sign-in form
            if not self.start_shows_sign_in(page):   # ...but the login works: only this page asks
                self.drop.append((0, len(self.responses)))      # the sign-in page is not this page
                try:
                    resp = page.goto(url, wait_until="domcontentloaded", timeout=90000)
                except Exception:  # noqa: BLE001
                    pass
                self.settle(page)
                if self.looks_logged_out(page, url):
                    self.login_wall(url, parent, depth)
                    return
            else:
                log("  The site logged us out - signing in again.")
                self.sign_in_again(page, ctx, url, parent, depth)
                self.drop.append((0, len(self.responses)))      # the sign-in page is not this page
                try:
                    resp = page.goto(url, wait_until="domcontentloaded", timeout=90000)
                except Exception:  # noqa: BLE001
                    pass
                self.settle(page)
                if self.looks_logged_out(page, url):    # signed in, and this page still asks
                    self.login_wall(url, parent, depth)
                    return
            if resp is not None and resp.status >= 400 and not self.same_as_start(resp, url):
                self.page_failed(url, parent, depth, f"HTTP {resp.status} (the site refused to show this page)")
                return
        final = self.canon(normalize(page.url) or url)
        if strip_frag(final) != strip_frag(url) and self.in_scope(final):   # a redirect: the page is
            with self.qlock:                                                # kept under its own address
                other = self.page_index.get(final)
                busy = final in self.working
                self.seen.add(final)
                if other is None and not busy:
                    self.working[final] = [final, parent, depth]
            if other is not None or busy:
                self.page_alias(url, parent, depth, other["url"] if other else final)
                return
            try:
                self.keep_page(page, ctx, final, parent, depth)
            finally:
                with self.qlock:
                    self.working.pop(final, None)
            if final in self.page_index:
                self.page_alias(url, parent, depth, final)
            return
        self.keep_page(page, ctx, url, parent, depth)

    WISTIA_JS = r"""() => {
      const ids = new Map();
      const add = (id, t) => { if (id && !ids.has(id)) ids.set(id, t || ''); };
      document.querySelectorAll('[class*="wistia_async_"]').forEach(e => {
        const m = String(e.className).match(/wistia_async_([a-z0-9]+)/i);
        if (m) add(m[1], e.getAttribute('aria-label') || e.getAttribute('title'));
      });
      document.querySelectorAll('wistia-player[media-id]').forEach(e => add(e.getAttribute('media-id'), e.getAttribute('aria-label')));
      document.querySelectorAll('script[src*="wistia"]').forEach(s => {
        const m = s.src.match(/medias\/([a-z0-9]+)/i); if (m) add(m[1], '');
      });
      document.querySelectorAll('a[href*="wvideo="], a[href*="wmediaid="]').forEach(a => {
        const m = a.href.match(/(?:wvideo|wmediaid)=([a-z0-9]+)/i); if (m) add(m[1], a.innerText.trim());
      });
      return [...ids.entries()];
    }"""

    def note_wistia(self, page, url):
        """Wistia videos built by its script (no iframe or link on the page): noted as videos."""
        try:
            found = page.evaluate(self.WISTIA_JS)
        except Exception:  # noqa: BLE001
            return
        for vid, title in found or []:
            self.add_embed(url, f"https://fast.wistia.net/embed/iframe/{vid}", title or "")

    def keep_page(self, page, ctx, url, parent, depth):
        """The page is open (at its own address): everything on it, then its copy."""
        self.note_wistia(page, url)
        fp0 = self.fingerprint(page)
        if fp0:                                  # the same as a page already saved? then that's all
            first = self.prints.get("0" + fp0)
            if first and first != url and first in self.page_index:
                self.page_alias(url, parent, depth, first)
                return
        self.load_everything(page, url, depth)
        for attempt in range(1, 4):
            if not self.error_page(page):
                break                       # the connection went while it was open: once it's back,
            NET.wait()                      # load the page again - the browser's error page is not it
            time.sleep(2.0 * attempt)
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=90000)
                self.settle(page)
                self.load_everything(page, url, depth)
            except Exception as e:  # noqa: BLE001
                if attempt == 3 or not is_transient(e):
                    self.page_failed(url, parent, depth, str(e))
                    return
        if self.error_page(page):
            self.page_failed(url, parent, depth, "the page didn't load (the connection dropped)")
            return
        if self.a.delay:
            page.wait_for_timeout(int(self.a.delay * 1000))
        fp = self.fingerprint(page)
        if fp:
            with self.qlock:
                first = self.prints.setdefault(fp, url)
            if first != url and (first in self.page_index or first in self.working):
                self.page_alias(url, parent, depth, first)
                return
        if fp0:
            self.prints.setdefault("0" + fp0, url)
        self.sync_cookies(ctx)
        kind = "page"
        if self.site:
            try:
                kind = self.site.prepare(page, url, depth) or "page"
            except Exception:  # noqa: BLE001
                kind = "page"
        try:
            self.process_page(page, ctx, url, parent, depth, fp=fp, kind=kind)
        except KeyboardInterrupt:
            raise
        except Exception as e:  # noqa: BLE001
            self.drop_page(url)
            if is_transient(e):
                NET.wait()
                self.page_failed(url, parent, depth, str(e))
                return
            log(f"  problem saving this page: {e}")
            with self.qlock:
                self.skipped.append({"url": url, "page": parent or "", "why": str(e)[:300], "type": "page"})

    def sign_in_again(self, page, ctx, url, parent, depth):
        """Logged out in the middle: one agent signs in again (the others wait), then all use
        that login. If it needs you (a code, a captcha), the run pauses for it."""
        lock = self.__dict__.setdefault("_login_lock", threading.Lock())
        with lock:
            try:                                     # another agent may have signed in already
                if self.session_file.exists():
                    state = json.loads(self.session_file.read_text("utf-8"))
                    ctx.add_cookies(state.get("cookies", []))
                    if not self.start_shows_sign_in(page):
                        return
            except Exception:  # noqa: BLE001
                pass
            if threading.current_thread() is not threading.main_thread() and not (
                    self.a.auto_login and (CREDS.get("pw") or os.environ.get("SITE_PASS"))):
                self.requeue(url, parent, depth)
                raise SignInAgain("the site needs you to sign in again")
            try:
                self.login(page, again=True, back_to=url)
            except SignInAgain:
                self.requeue(url, parent, depth)
                raise

    def link_was_shown_file(self, resp, url, parent, ct):
        """A link we opened as a page was a file the browser showed (a PDF, a picture): keep
        that copy - the site already sent it."""
        folder = self.folder_for(parent) if parent else self.out / "site" / "_downloads"
        it = self.add_item(url, kind_of(url, ct) or "documents", parent, how="page-download")
        if it is None or it["status"] == "saved":
            return
        try:
            body = resp.body()
            name = self.pick_name(url, resp, it.get("label", ""), it["kind"])
            tmp = self.tmp_path(name)
            tmp.write_bytes(body)
            info = self.register_file(tmp, folder, it["kind"], name, parent)
            if it["kind"] in COUNTED:
                self.count_downloads(1)
            it.update(status="saved", path=info["path"], size=info["bytes"])
            log(f"  that link was a file: saved {Path(info['path']).name}")
        except Exception as e:  # noqa: BLE001
            it["why"] = str(e)[:200]

    def link_was_file(self, url, parent):
        """A link we opened as a page turned out to be a file. The site has already sent it,
        so keep it (one download, counted) instead of fetching it again later."""
        folder = self.folder_for(parent) if parent else self.out / "site" / "_downloads"
        while self.pending_dl:
            dl = self.pending_dl.pop(0)
            name = safe_name(dl.suggested_filename or "download", 120)
            it = self.add_item(url, kind_of(name) or "documents", parent, how="page-download")
            if it is None or it["status"] == "saved":
                try:
                    dl.cancel()
                except Exception:  # noqa: BLE001
                    pass
                continue
            it["name"] = name
            try:
                info = self.save_download(dl, folder, parent)
                self.count_downloads(1)
                it.update(status="saved", path=info["path"], size=info["bytes"])
                log(f"  that link was a file: saved {Path(info['path']).name}")
            except Exception as e:  # noqa: BLE001
                it["why"] = str(e)[:200]

    # ---------- reading the source ahead of the browsers ----------
    def start_scouts(self):
        """While the agents' browsers work through the pages (opening every tab and button),
        the pages' source code is read straight over the connection, several at once. That
        finds the site's pages and the files they link to within minutes, so the downloads
        don't wait for the browsers. The browsers still visit every page: nothing is left out,
        things are only found sooner."""
        self.scout_q, self.scouted, self.scout_stop = queue_mod.Queue(), set(), threading.Event()
        for u, _, depth in list(self.queue):
            self.scout_q.put((u, depth))
        self.scout_threads = [threading.Thread(target=self.scout_loop, daemon=True, name=f"scout-{i + 1}")
                              for i in range(max(1, self.a.scouts))]
        for t in self.scout_threads:
            t.start()

    def stop_scouts(self):
        self.scout_stop.set()
        for t in self.scout_threads:
            t.join(timeout=10)
        self.scout_q = None

    def scout_loop(self):
        while not self.scout_stop.is_set() and not STOP.halt.is_set():
            try:
                url, depth = self.scout_q.get(timeout=0.5)
            except queue_mod.Empty:
                continue
            if url in self.page_index or url in self.scouted or (
                    self.a.max_depth is not None and depth > self.a.max_depth):
                continue
            try:
                self.scout_one(url, depth)
            except KeyboardInterrupt:
                return
            except Exception as e:  # noqa: BLE001   (the browser visits the page anyway)
                if is_transient(e):
                    NET.wait()

    def scout_one(self, url, depth):
        NET.ready()
        with self.http.get(url, headers={"Referer": self.start, "User-Agent": self.user_agent,
                                         "Accept": "text/html,application/xhtml+xml"},
                           stream=True, timeout=(15, 60), allow_redirects=True) as r:
            if r.status_code == 429:
                ra = r.headers.get("retry-after", "")
                NET.slow_down(min(int(ra), 120) if ra.isdigit() else 20)
                return
            ct = r.headers.get("content-type", "")
            if r.status_code >= 400 or not ct.startswith(("text/html", "application/xhtml")):
                return                                    # not a page: the browser finds out what it is
            if int(r.headers.get("content-length") or 0) > 8_000_000:
                return
            final = normalize(r.url)
            if not final or urlparse(final).netloc.lower() not in self.allowed_hosts:
                return                                    # sent somewhere else (a sign-in service)
            text = r.text
        if (re.search(r"<input[^>]+type=[\"']?password", text, re.I)
                and urlparse(final).path.rstrip("/") != urlparse(url).path.rstrip("/")):
            return                                        # the login page instead: not signed in here
        parser = SourceLinks(r.url)
        try:
            parser.feed(text)
        except Exception:  # noqa: BLE001
            pass
        self.record_found(parser.found, url, depth)
        for fu, k in self.files_in_text([text], url):
            self.add_item(fu, k, url, how="data")
        self.scouted.add(url)

    # ---------- step 1, with several agents side by side ----------
    def map_phase(self, page, ctx):
        early = self.early_downloads_allowed()
        log("STEP 1 of 4 - MAP: visiting every page to find everything. " + (
            "Files start downloading as soon as their page is done." if early else "Nothing is downloaded yet."))
        self.sync_cookies(ctx)
        if not self.a.no_sitemap and not self.flags.get("sitemaps"):
            self.read_sitemaps()
            self.flags["sitemaps"] = True
        if self.site and not self.flags.get("site_seeded"):
            try:
                n = self.site.seed()
                if n:
                    log(f"The {self.site.name} agent: the site lists {n} more page(s) - all of them are visited.")
            except KeyboardInterrupt:
                raise
            except Exception as e:  # noqa: BLE001
                log(f"  couldn't read the site's list of pages: {e}")
            self.flags["site_seeded"] = True
        STOP.halt.clear()
        self.need_signin, self.retried, self.mapped_n = None, set(), 0
        self.save_session(ctx)                       # every agent starts signed in
        threads = []
        if self.agent_count > 1:
            log(f"{self.agent_count} agents work side by side, each in its own browser"
                f" (change it with --agents).")
            for k in range(1, self.agent_count):
                t = threading.Thread(target=self.agent_thread, args=(k, "map"), daemon=True, name=f"agent-{k + 1}")
                t.start()
                threads.append(t)
        scout = not self.a.no_scout and self.a.scouts > 0
        if scout:
            log("  The pages' source code is read ahead of the browsers, so pages and files are found sooner.")
            self.start_scouts()
        if early:
            self.start_early_downloads()
        ok = False
        try:
            self.map_loop(page, ctx)
            ok = True
        finally:
            STOP.halt.set()                         # every agent stops (they're done, or the run is)
            if scout:
                self.stop_scouts()
            if early and not ok:
                self.stop_early_downloads()         # stopping: files on their way stop too
            for t in threads:
                t.join(timeout=None if ok else 30)
            STOP.halt.clear()
            if early and ok:
                self.stop_early_downloads()
        if self.need_signin:
            e, self.need_signin = self.need_signin, None
            raise e
        if self.queue and not (self.a.max_pages and len(self.pages) >= self.a.max_pages):
            return                                   # something stopped it: carry on next time
        self.phase = "list"
        self.save_state()

    def map_loop(self, page, ctx):
        while True:
            job = self.next_page()
            if job is None:
                return
            if job == "wait":                        # the others may still find pages
                self.page_progress()
                time.sleep(0.3)
                continue
            url, parent, depth = job
            try:
                self.map_one(page, ctx, url, parent, depth)
            finally:
                with self.qlock:
                    self.working.pop(url, None)

    def next_page(self):
        with self.qlock:
            if STOP.halt.is_set() or self.need_signin:
                return None
            if self.a.max_pages and len(self.pages) >= self.a.max_pages:
                if not self.working and not self.flags.get("max_pages_said"):
                    self.flags["max_pages_said"] = True
                    log("Reached --max-pages limit.")
                return None if not self.working else "wait"
            while self.queue:
                url, parent, depth = self.queue.pop(0)
                if url in self.page_index or url in self.working or (
                        self.a.max_depth is not None and depth > self.a.max_depth):
                    continue
                self.working[url] = [url, parent, depth]
                return url, parent, depth
            if self.working:
                return "wait"
            # nothing left and nobody busy: one more go at the pages that couldn't be opened
            again = [x for x in self.skipped if x.get("type") == "page" and x["url"] not in self.page_index
                     and x["url"] not in self.retried]
            if not again:
                return None
            self.skipped[:] = [x for x in self.skipped if x not in again]
            for x in again:
                self.retried.add(x["url"])
                self.queue.append([x["url"], x.get("page") or None, x.get("depth", 0)])
        log(f"Trying again {len(again)} page(s) that couldn't be opened before...")
        NET.wait()
        return "wait"

    def map_one(self, page, ctx, url, parent, depth):
        self.current_page = url
        known = len(self.pages) + len(self.queue) + len(self.working)
        log(f"MAP {progress_bar(len(self.pages), known)}  page {len(self.pages) + 1} of {known} found so far"
            f" · {len(self.items)} files found · {url}")
        self.page_progress(5, "opening")
        self.write_checklist()
        before_files = len(self.items)
        try:
            self.visit(page, ctx, url, parent, depth)
        except BaseException:
            self.drop_page(url)
            self.requeue(url, parent, depth)
            raise
        if self.browser_gone(page):            # it closed or crashed on this page: do it again
            with self.qlock:
                self.skipped[:] = [x for x in self.skipped if x.get("url") != url]
            self.drop_page(url)
            self.requeue(url, parent, depth)
            raise BrowserGone("the browser window closed or crashed")
        entry = self.page_index.get(url)
        if entry is not None and not entry.get("same_as") and entry["url"] == url:
            self.page_progress(100, "done")
            STATUS.note(f"  page done {progress_bar(100, 100, 16)} · "
                        f"{max(0, len(self.items) - before_files)} new file(s) found here"
                        + (f" · {urlparse(url).path or '/'}" if self.agent_count > 1 else ""))
        self.current_page = None
        self.write_checklist()
        for p in list(ctx.pages):
            if p is not page:
                try:
                    p.close()
                except Exception:  # noqa: BLE001
                    pass
        try:
            page.goto("about:blank", timeout=10000)
        except Exception:  # noqa: BLE001
            pass
        self.mapped_n += 1
        if self.mapped_n % 10 == 0:
            self.save_session(ctx)
        self.save_state_soon()

    def agent_thread(self, k, job):
        """One more agent: its own (hidden) browser, signed in with the same login, taking
        pages (or files) from the same list as the others."""
        restarts = 0
        try:
            with sync_playwright() as pw:
                while not STOP.halt.is_set():
                    browser = None
                    try:
                        browser, ctx, page = self.open_browser(pw, True, str(self.session_file), self.user_agent)
                        if job == "map":
                            self.map_loop(page, ctx)
                        else:
                            self.browser_download_loop(page, ctx)
                        return
                    except KeyboardInterrupt:
                        return
                    except SignInAgain as e:
                        self.need_signin = e
                        STOP.halt.set()
                        return
                    except Exception as e:  # noqa: BLE001  its browser crashed: a fresh one
                        log_error(e)
                        restarts += 1
                        if restarts > 5:
                            log(f"(agent {k + 1} stopped: {plain_error(e)})")
                            return
                        time.sleep(3)
                    finally:
                        if browser is not None:
                            try:
                                browser.close()
                            except Exception:  # noqa: BLE001
                                pass
        except Exception as e:  # noqa: BLE001
            log_error(e)

    # ---------- step 2: LIST ----------
    def summary(self):
        cats = {c: {"listed": 0, "saved": 0, "bytes": 0, "unknown": 0} for c in CATEGORY_ORDER}
        for it in self.items.values():
            if it["status"] in ("not-a-file", "skipped"):
                continue
            d = cats.setdefault(category(it), {"listed": 0, "saved": 0, "bytes": 0, "unknown": 0})
            d["listed"] += 1
            if it["status"] == "saved":
                d["saved"] += 1
            size = it.get("size") or 0
            if not size and it["kind"] == "images" and it["id"] in self.asset_keys:
                p = self.out / self.asset_keys[it["id"]]
                size = p.stat().st_size if p.exists() else 0
            if size:
                d["bytes"] += size
            elif it["kind"] != "slides":
                d["unknown"] += 1
        return cats

    def counts_text(self):
        cats = self.summary()
        docs = {c: cats[c]["listed"] for c in DOC_CATS if cats[c]["listed"]}
        players = len({e["embed"] for e in self.embeds if is_player(e["embed"])})
        decks = [it for it in self.items.values() if it["kind"] == "slides" and it["status"] != "skipped"]
        slides = sum(it.get("slides_expected") or 0 for it in decks)
        size = sum(d["bytes"] for d in cats.values())
        unknown = sum(d["unknown"] for d in cats.values())
        counted = sum(d["listed"] - d["saved"] for c, d in cats.items() if c != "Images")
        return [
            f"Pages:                  {self.saved_pages():,}",
            f"Documents:              {sum(docs.values()):,}"
            + (f"  ({', '.join(f'{c} {n:,}' for c, n in docs.items())})" if docs else ""),
            f"Presentations:          {len(decks):,}" + (f" (about {slides:,} slides)" if slides else ""),
            f"Images:                 {cats['Images']['listed']:,}",
            f"Videos (site's own):    {cats[VIDEO_CAT]['listed']:,}",
            f"Audio:                  {cats['Audio']['listed']:,}",
            f"Vimeo/YouTube videos:   {players:,} (listed with links, not downloaded)",
            f"Outside websites:       {len(self.outside):,}",
            f"Size known so far:      about {size / 1e9:.2f} GB"
            + (f" (+ {unknown:,} files whose size is known only after download)" if unknown else ""),
            f"Downloads still needed: {counted:,} (these count toward your download allowance; images don't)",
        ]

    def write_list(self, final=False):
        rows = []
        for it in self.items.values():
            if it["status"] == "not-a-file":
                continue
            pg = self.page_index.get(it.get("page") or "", {})
            where = it.get("url") or ("button: " + ((it.get("vias") or [{}])[0].get("label")
                                                     or it.get("label") or ""))
            size = round(it["size"] / 1e6, 2) if it.get("size") else ""
            rows.append([category(it), self.item_name(it), size, HOW_WORDS.get(it["how"], it["how"]),
                         pg.get("title", ""), it.get("page") or "", where, it["status"], it["id"]])
        order = {c: i for i, c in enumerate(CATEGORY_ORDER)}
        rows.sort(key=lambda r: (order.get(r[0], 99), r[5], str(r[1]).lower()))
        with open(self.out / "LIST.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["No", "Type", "File name", "Size (MB)", "How it was found", "Page title",
                        "Page", "Link or button", "Status", "ID"])
            for i, r in enumerate(rows, 1):
                w.writerow([i] + r)
        self.write_summary_html(final)

    def write_summary_html(self, final):
        cats = self.summary()
        esc = htmllib.escape
        decks = [it for it in self.items.values() if it["kind"] == "slides" and it["status"] != "skipped"]
        players = len({e["embed"] for e in self.embeds if is_player(e["embed"])})

        def row(label, listed, saved="", sub=False):
            pad = ' class="sub"' if sub else ""
            sv = f'<td class="n">{saved}</td>' if final else ""
            return f'<tr{pad}><td>{esc(label)}</td><td class="n">{listed}</td>{sv}</tr>'
        dl = sum(cats[c]["listed"] for c in DOC_CATS)
        ds = sum(cats[c]["saved"] for c in DOC_CATS)
        rows = [row("Pages", f"{self.saved_pages():,}", f"{self.saved_pages():,}"),
                row("Documents", f"{dl:,}", f"{ds:,}")]
        rows += [row(c, f"{cats[c]['listed']:,}", f"{cats[c]['saved']:,}", True)
                 for c in DOC_CATS if cats[c]["listed"]]
        slides = sum(it.get("slides_expected") or 0 for it in decks)
        rows += [row("Presentations", f"{len(decks):,}" + (f" (about {slides:,} slides)" if slides else ""),
                     f"{cats[SLIDES_CAT]['saved']:,}"),
                 row("Images", f"{cats['Images']['listed']:,}", f"{cats['Images']['saved']:,}"),
                 row("Videos (the site's own)", f"{cats[VIDEO_CAT]['listed']:,}", f"{cats[VIDEO_CAT]['saved']:,}"),
                 row("Audio", f"{cats['Audio']['listed']:,}", f"{cats['Audio']['saved']:,}"),
                 row("Videos on Vimeo / YouTube (listed with links, not downloaded)", f"{players:,}", "—"),
                 row("Outside websites", f"{len(self.outside):,}", "—")]
        size = sum(d["bytes"] for d in cats.values())
        unknown = sum(d["unknown"] for d in cats.values())
        doms = sorted(self.outside.items(), key=lambda kv: -len(kv[1]["links"]))
        drows = "".join(f'<tr><td>{esc(d)}</td><td class="n">{len(v["links"])}</td>'
                        f'<td>{esc(v["links"][0]) if v["links"] else ""}</td></tr>' for d, v in doms[:500])
        per = {}
        for it in self.items.values():
            if it["status"] not in ("not-a-file", "skipped") and it.get("page"):
                c = per.setdefault(it["page"], {"docs": 0, "img": 0, "vid": 0, "slides": 0})
                cat = category(it)
                c["docs" if cat in DOC_CATS else "img" if cat == "Images" else
                  "slides" if cat == SLIDES_CAT else "vid"] += 1
        prows = []
        for p in [x for x in self.pages if not x.get("same_as")][:3000]:
            c = per.get(p["url"], {"docs": 0, "img": 0, "vid": 0, "slides": 0})
            link = self.rel_url(self.offline_page_path(p["url"]), self.out)
            prows.append(f'<tr><td><a href="{link}">{esc(p["title"])}</a></td><td class="n">{c["docs"]}</td>'
                         f'<td class="n">{c["slides"]}</td><td class="n">{c["vid"]}</td>'
                         f'<td class="n">{c["img"]}</td></tr>')
        allowance = ""
        if self.a.max_downloads:
            allowance = (f"<p class=sub>Download allowance: {self.dl_used} of {self.a.max_downloads} used "
                         f"({'this run' if self.a.limit_period == 'run' else 'this ' + self.a.limit_period}).</p>")
        none = '<tr><td class=empty colspan=5>None found.</td></tr>'
        html = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>LIST summary - {esc(self.host)}</title>
<link rel="icon" href="{FAVICON}">
<style>{REPORT_CSS}</style></head><body><main>
<header class=top><div><h1>Everything found on {esc(self.host)}</h1>
<p class=sub>{time.strftime('%d %b %Y %H:%M')} &middot; {'after downloading' if final else 'before downloading'} &middot;
full details in <b>LIST.csv</b> (opens in Excel)</p>{allowance}</div></header>
<section class=group><table class=tbl><tr><th>What</th><th class="n">On the list</th>{'<th class="n">Saved</th>' if final else ''}</tr>{''.join(rows)}
<tr class=total><td>Size of the files</td><td class="n">about {size / 1e9:.2f} GB{f' + {unknown:,} files of unknown size' if unknown else ''}</td>{'<td></td>' if final else ''}</tr></table></section>
<h2>Outside websites ({len(self.outside)})</h2>
<section class=group><table class=tbl><tr><th>Website</th><th class="n">Links</th><th>Example</th></tr>{drows or none}</table></section>
<h2>Pages ({self.saved_pages()})</h2>
<section class=group><table class=tbl><tr><th>Page (opens the offline copy)</th><th class="n">Documents</th><th class="n">Presentations</th><th class="n">Videos</th><th class="n">Images</th></tr>{''.join(prows) or none}</table></section>
</main></body></html>"""
        (self.out / "LIST summary.html").write_text(html, "utf-8")

    def list_phase(self):
        log("STEP 2 of 4 - LIST: writing the list of everything found.")
        self.write_list()
        STATUS.done()
        if LOOK.on:
            rows = [tuple(x.strip() for x in t.partition(":")[::2]) for t in self.counts_text()]
            for t in LOOK.card(f"Everything found on {self.host}", STEP_COLOUR["LIST"], rows,
                               [f"Full list   {self.out / 'LIST.csv'}",
                                f"Summary     {self.out / 'LIST summary.html'}"])[1:-1]:
                print(t)
        else:
            print("\n" + "=" * 26 + " THE LIST " + "=" * 26)
            print("\n".join(self.counts_text()))
            print(f"Full list: {self.out / 'LIST.csv'}")
            print(f"Summary:   {self.out / 'LIST summary.html'}")
            print("=" * 62 + "\n", flush=True)
        self.phase = "download"
        self.save_state()
        if self.a.review and not self.a.list_only:
            if LOOK.on:
                print("\n  " + LOOK.paint(chr(0x25cf), STEP_COLOUR["LIST"]) + " "
                      + LOOK.paint("The list is ready", bold=True) + LOOK.paint(" - nothing has been downloaded yet.", dim=True))
                print("      Check 'LIST summary.html'. To leave something out, delete its row in LIST.csv")
                print("      and save it (keep the ID column).")
                print("      To stop for now, close this window; running again later starts the download.")
                input("    " + LOOK.paint("\u203a", TRACTS[2], bold=True) + " Press Enter here to start downloading ")
                return
            print("The list is ready - nothing has been downloaded yet.")
            print("Check 'LIST summary.html'. To leave something out, delete its row in LIST.csv")
            print("and save it (keep the ID column). Then press Enter here to start downloading.")
            print("To stop for now, close this window; running again later starts the download.")
            input()

    def apply_list_edits(self):
        """Rows you deleted from LIST.csv are not downloaded."""
        f = self.out / "LIST.csv"
        if not f.exists():
            return
        try:
            with open(f, newline="", encoding="utf-8-sig") as fh:
                rows = list(csv.reader(fh))
        except Exception:  # noqa: BLE001
            return
        if len(rows) < 2:
            return
        head = [h.strip().lower() for h in rows[0]]
        if "id" not in head:
            log("LIST.csv has no ID column any more - downloading everything on the list.")
            return
        col = head.index("id")
        keep = {r[col] for r in rows[1:] if len(r) > col and r[col]}
        n = 0
        for it in self.items.values():
            if it["status"] in ("listed", "failed") and it["id"] not in keep and not it.get("late"):
                it["status"], it["why"] = "skipped", "removed from LIST.csv by you"
                n += 1
        if n:
            log(f"Leaving out {n} file(s) you removed from LIST.csv.")

    # ---------- step 3: DOWNLOAD ----------
    @staticmethod
    def download_order(it):
        cat = category(it)
        if cat == "ZIP packs" or re.search(r"\bpack\b|all resources", it.get("label") or "", re.I):
            return 0
        if cat in DOC_CATS:
            return 1
        return {SLIDES_CAT: 2, VIDEO_CAT: 3, "Audio": 4, "Images": 5}.get(cat, 6)

    def add_extra(self):
        """--add: addresses given by hand, or read from a file of them (a missing-files list made
        in Excel works as it is). Pages not saved yet are visited and saved like the others, files
        are saved (those that failed get a fresh try); what is saved already is left alone."""
        links = []
        for a in self.a.add:
            f = Path(a)
            if not re.match(r"https?://", a, re.I) and f.exists():
                try:
                    if f.suffix.lower() in (".xlsx", ".xlsm"):
                        with zipfile.ZipFile(f) as z:
                            t = "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist()
                                          if n.startswith("xl/") and n.endswith(".xml"))
                        t = htmllib.unescape(t)
                    else:
                        t = f.read_text("utf-8", "replace")
                except (OSError, zipfile.BadZipFile) as e:
                    log(f"--add: couldn't read {f}: {e}")
                    continue
                links += [m.group(0).rstrip(".,;") for m in ABS_URL_IN_TEXT.finditer(unescape_text(t))]
            else:
                links.append(a)
        pages = files = again = known = 0
        for u in dict.fromkeys(links):
            u = ascii_url(u)
            n = normalize(u) or u
            if not n.startswith("http") or is_player(n):
                continue
            kind = kind_of(n)
            if kind and kind != "stream":
                it = next((x for x in self.items.values() if x.get("url") == n), None)
                if it is None:
                    it = self.add_item(n, kind, self.start, Path(urlparse(n).path).name, how="link")
                    files += it is not None
                elif it["status"] in ("failed", "not-a-file"):
                    it["status"], it["tries"] = "listed", 0
                    it.pop("last_pass", None)
                    again += 1
                else:
                    known += 1
                continue
            n = self.canon(n)
            if n in self.page_index or (n.rstrip("/") + "/") in self.page_index or n.rstrip("/") in self.page_index:
                known += 1
                continue
            if urlparse(n).netloc.lower() not in (self.host, self.twin):
                continue
            if not self.in_scope(n):
                log(f"--add: not opened (it could sign you out or change something, or --skip / --only-under "
                    f"leaves it out): {n}")
                continue
            with self.qlock:
                self.seen.discard(n)
                self.seen.add(n)
                self.queue.append([n, None, 1])
            pages += 1
        log(f"--add: {pages} page(s) to visit, {files} new file(s) and {again} to try again; "
            f"{known} already saved.")

    IFRAME_SRC_RX = re.compile(r"<iframe\b[^>]*?\s(?:src|data-src|data-online)\s*=\s*[\"']([^\"']+)[\"']", re.I)

    def decks_catch_up(self):
        """Presentations on the saved pages that aren't on the list (a run that stopped early, or
        one an older version made): read from the pages already saved, and listed now, so this
        run saves them in their lessons. No page is visited again for this."""
        if self.a.no_slides:
            return
        have = {((it.get("deck") or {}).get("frame") or "").split("#")[0] for it in self.items.values()
                if (it.get("deck") or {}).get("kind") == "genially"}
        hosts = set(self.flags.get("deck_hosts") or [])
        added = 0
        for pe in list(self.pages):
            url = pe.get("url")
            if not url:
                continue
            f = self.offline_page_path(url)
            try:
                t = f.read_text("utf-8", "replace") if f.exists() else ""
            except OSError:
                continue
            for m in self.IFRAME_SRC_RX.finditer(t):
                src = htmllib.unescape(m.group(1)).split("#")[0]
                if not src.startswith("http") or src in have or not (
                        is_genially(src) or urlparse(src).netloc.lower() in hosts):
                    continue
                have.add(src)
                hs = re.findall(r"<h[1-6][^>]*>(.*?)</h[1-6]>", t[max(0, m.start() - 2000):m.start()], re.S | re.I)
                title = htmllib.unescape(re.sub(r"<[^>]+>", "", hs[-1])).strip() if hs else ""
                title = re.sub(r"^(interactive )?presentation\s*:\s*", "", title, flags=re.I).strip() or "Presentation"
                it = self.add_deck_item(url, None, {"kind": "genially", "frame": src}, f"genially\n{src}", 0)
                if it is not None and it.get("status") == "listed":
                    it["name"] = f"presentation: {title[:60]}"
                    it["deck_title"] = title[:80]
                    added += 1
        if added:
            log(f"{added} presentation(s) on the saved pages weren't on the list yet (a run that stopped early, "
                "or an older version): they are saved now, each in its lesson.")

    def download_phase(self, page, ctx):
        self.apply_list_edits()
        self.drop_false_buttons()
        self.decks_catch_up()
        self.found_in_decks = 0
        self.allowance_back()                        # (used up while mapping, and it is a new day now)
        for rnd in range(4):
            todo = [it for it in self.items.values()
                    if it["status"] in ("listed", "failed") and it.get("tries", 0) < (3 if rnd == 0 else 1)
                    and not self.video_last(it) and self.in_this_run(it)]   # (streamed videos: at the end)
            todo.sort(key=self.download_order)
            if not todo:
                if rnd == 0:
                    self.phase = "done"
                    return
                break
            if rnd == 0:
                log(f"STEP 3 of 4 - DOWNLOAD: {len(todo)} file(s), {self.a.downloads} at a time "
                    "(as fast as the connection goes) - ZIP packs first.")
                if self.a.max_downloads:
                    left = max(0, self.a.max_downloads - self.dl_used)
                    log(f"Download allowance: {left} of {self.a.max_downloads} left "
                        f"({'this run' if self.a.limit_period == 'run' else 'this ' + self.a.limit_period}).")
            else:
                log(f"{len(todo)} more file(s) were shown inside presentations - getting them too.")
            self.sync_cookies(ctx)
            self.found_in_decks = 0
            self.run_downloads(todo, page, ctx)
            if self.limit_hit or not self.found_in_decks:
                break
        # one more pass over everything that failed (after the connection is back)
        again = [it for it in self.items.values() if it["status"] == "failed" and it.get("tries", 0) < 4
                 and not self.video_last(it) and self.in_this_run(it)
                 and not it.get("last_pass")]
        if again and not self.limit_hit:
            NET.wait()
            log(f"One more try for {len(again)} file(s) that failed before...")
            for it in again:
                it["last_pass"] = True
            self.sync_cookies(ctx)
            self.run_downloads(again, page, ctx)
        left = [it for it in self.items.values() if it["status"] in ("listed", "failed")
                and it.get("tries", 0) < 3 and not self.video_last(it)]
        if self.limit_hit:
            log(f"{len(left)} file(s) wait for your next download allowance. Run again after it "
                "resets - it carries on from here.")
        elif not left and not getattr(self.a, "slides_only", False):
            self.phase = "done"                      # (--slides-only: the other files are for a later run)
        self.save_state()

    @staticmethod
    def is_slide(it):
        return it.get("how") == "slides" or it.get("kind") == "slides"

    def in_this_run(self, it):
        """With --slides-only, step 3 does only the presentations."""
        return not getattr(self.a, "slides_only", False) or self.is_slide(it)

    def redo_slides(self):
        """--redo-slides: every presentation is saved again from the start, with what this version
        does. The copy saved before stays (and the offline pages keep showing it) until the new
        one is in. When the run stops before the end (the allowance, a sign-in, Ctrl+C), the same
        command carries on with the ones still waiting instead of doing all of them again."""
        try:
            version = sha1_file(Path(__file__))[:12]     # (a newer version does all of them again)
        except (OSError, NameError):
            version = f"mapper {MAPPER}"
        if self.flags.get("redo_slides") == version:
            n = sum(1 for it in self.items.values() if self.is_slide(it) and it.get("status") in ("listed", "failed"))
            log(f"--redo-slides: carrying on - {n} presentation(s) still to save again.")
            return
        self.flags["redo_slides"] = version
        n = 0
        for it in self.items.values():
            if not self.is_slide(it) or it.get("status") not in ("saved", "failed"):
                continue
            it["status"], it["tries"] = "listed", 0
            it.pop("last_pass", None)
            it.pop("why", None)
            self.decks_done.pop(it.get("page"), None)
            n += 1
        self.flags.pop("genially_done", None)        # (the same deck on several pages: saved once again)
        if n:
            log(f"--redo-slides: {n} presentation(s) will be saved again from the start.")

    def redo_over(self):
        """The run got to its end: when nothing waits for a next run, --redo-slides is finished,
        and giving it once more later means doing it all once more."""
        if self.flags.get("redo_slides") and not self.limit_hit and not any(
                it["status"] in ("listed", "failed") and it.get("tries", 0) < 3 and self.in_this_run(it)
                and not self.video_last(it) for it in self.items.values()):
            self.flags.pop("redo_slides", None)
            self.a.redo_slides = False

    @staticmethod
    def video_last(it):
        """Streamed videos (the site's own player, Vimeo, YouTube, Wistia ...) are saved in one
        go at the very end, after every page and every other file."""
        return it.get("how") == "player" or it.get("kind") == "stream"

    def videos_left(self):
        """Is a streamed video still to get, one that this run's options allow?"""
        if self.a.no_videos:
            return False
        videos = [it for it in self.items.values() if it.get("kind") == "stream"]
        if not self.a.no_player_videos:
            videos += self.player_items()
        return any(it["status"] in ("listed", "failed") and it.get("tries", 0) < 3 for it in videos)

    def download_streams(self, page, ctx):
        """All the videos the site streams in its own player, together, at the end: a few
        download at once while this browser fetches a fresh link for the next one (stream
        links run out within minutes, so each is taken right before its download)."""
        if self.a.no_videos:
            return
        todo = [it for it in self.items.values() if it.get("kind") == "stream"
                and it["status"] in ("listed", "failed") and it.get("tries", 0) < 3]
        if not todo:
            return
        log(f"Streamed videos from the site's own player: {len(todo)} to save, all together now, 3 at a time.")
        self.sync_cookies(ctx)
        with self.lock:
            self.dl_total = getattr(self, "dl_done", 0) + len(todo)
        self.dl_started = time.monotonic()

        def get(it):
            try:
                return self.download_item(it, None, None)
            except (KeyboardInterrupt, LimitReached, SignInAgain):
                return None
            except Exception as e:  # noqa: BLE001
                log_error(e)
                return None
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="stream") as ex:
            futs = []
            for it in todo:
                STOP.check()
                if self.limit_hit:
                    break
                if it.get("page"):                  # its link from mapping is old by now: a fresh one
                    try:
                        new = self.fresh_stream(page, it)
                        if new:
                            it["url"] = new
                    except Exception as e:  # noqa: BLE001
                        if self.browser_gone(page):
                            raise BrowserGone("the browser window closed or crashed") from e
                futs.append(ex.submit(get, it))
                self.download_progress()
            for f, it in zip(futs, todo):
                while not f.done():
                    self.download_progress()
                    self.save_state_soon()
                    time.sleep(0.3)
                if f.result() == "browser" and it["status"] != "saved":
                    it["status"] = "failed"
                    it["tries"] = it.get("tries", 0) + 1
                    it["why"] = "the stream's link ran out before the video could be saved"
        STATUS.done()
        self.save_state()

    def http_ok(self, it):
        """Can this file be fetched straight over the connection, without a browser?"""
        if self.video_last(it):
            return False
        if not it.get("url") or it["kind"] == "slides" or it["how"] == "button":
            return False
        if it["how"] == "button-link" and it.get("vias") and ext_of(it["url"]) not in STATIC_FILE_EXT:
            return False                       # its button is pressed, like a person would
        return True

    def run_downloads(self, todo, page, ctx):
        """Several files at once (--downloads), straight over the connection, while this
        browser - and more agents when there are many - press the buttons and step through
        the presentations. ZIP packs first, so files inside them aren't downloaded twice."""
        self.dl_total, self.dl_done, self.dl_started = len(todo), 0, time.monotonic()
        packs = [it for it in todo if self.download_order(it) == 0]
        rest = [it for it in todo if self.download_order(it) != 0]
        for batch in (packs, rest):
            batch = [it for it in batch if it["status"] != "saved"]
            if not batch or STOP.halt.is_set():
                continue
            self.browser_q = deque(it for it in batch if not self.http_ok(it))
            http_items = [it for it in batch if self.http_ok(it)]
            threads = []
            extra = min(self.agent_count - 1, len(self.browser_q) // 3)
            if extra > 0:
                self.save_session(ctx)
                for k in range(1, extra + 1):
                    t = threading.Thread(target=self.agent_thread, args=(k, "download"), daemon=True,
                                         name=f"agent-{k + 1}")
                    t.start()
                    threads.append(t)
            pool = ThreadPoolExecutor(max_workers=max(1, self.a.downloads), thread_name_prefix="download")
            futs = [pool.submit(self.http_job, it) for it in http_items]
            ok = False
            try:
                self.browser_download_loop(page, ctx, until=lambda: all(f.done() for f in futs))
                ok = True
            finally:
                if not ok:
                    STOP.halt.set()                    # stopping: the downloads and agents stop too
                pool.shutdown(wait=True, cancel_futures=not ok)
                for t in threads:
                    t.join(timeout=None if ok else 30)
                STOP.halt.clear()
            if self.need_signin:                       # an agent was logged out and needs you
                e, self.need_signin = self.need_signin, None
                raise e
            if self.limit_hit:
                break
        STATUS.done()

    def http_job(self, it):
        """One file, in one of the download lanes."""
        if STOP.halt.is_set() or it["status"] == "saved" or (self.limit_hit and it["kind"] != "images"):
            return
        try:
            if self.download_item(it, None, None) == "browser":
                self.browser_q.append(it)              # a browser has to get this one
        except (KeyboardInterrupt, LimitReached, SignInAgain):
            pass
        except Exception as e:  # noqa: BLE001
            log_error(e)
        finally:
            self.download_progress()
            if self.a.download_delay:
                time.sleep(self.a.download_delay)

    def browser_download_loop(self, page, ctx, until=None):
        """Files that need a browser: buttons to press, presentations to step through."""
        while True:
            STOP.check()
            try:
                it = self.browser_q.popleft()
            except IndexError:
                if until is None or until():
                    if not self.browser_q:            # (lanes may still hand one over)
                        return
                    continue
                self.download_progress()
                if time.monotonic() - getattr(self, "_saved_at", 0) >= 10:
                    self.save_state()                 # (a power cut: the files and the count so far are kept)
                time.sleep(0.2)
                continue
            if it["status"] == "saved" or (self.limit_hit and it["kind"] != "images"):
                continue
            self.download_item(it, page, ctx)
            if self.browser_gone(page):
                if it["status"] != "saved":      # not its fault: try it again after the restart
                    it["status"], it["why"] = "listed", ""
                    it["tries"] = max(0, it.get("tries", 1) - 1)
                raise BrowserGone("the browser window closed or crashed")
            self.write_checklist()
            self.save_state_soon()
            self.download_progress()

    def done_count(self):
        with self.lock:
            self.dl_done = getattr(self, "dl_done", 0) + 1
            return self.dl_done, max(getattr(self, "dl_total", 0), self.dl_done)

    def download_progress(self):
        """One line for all the downloads: files done, the speed, the time left."""
        now = time.monotonic()
        if now - getattr(self, "_dl_progress_at", 0) < 0.25:
            return
        self._dl_progress_at = now
        done, total = getattr(self, "dl_done", 0), max(getattr(self, "dl_total", 0), 1)
        rate = self.speed()
        sp = f"{rate / 1e6:.1f} MB/s" if rate >= 1e5 else ""
        per = (now - self.dl_started) / done if done > 3 else 0
        eta = time_left(per * (total - done)) if per else ""
        if LOOK.on:
            STATUS.show(f"  {LOOK.bar(done, total, 24, STEP_COLOUR['DOWNLOAD'])}  {done} of {total} files"
                        + (LOOK.paint("   " + sp, dim=True) if sp else "")
                        + (LOOK.paint("   " + eta, dim=True) if eta else ""))
        else:
            STATUS.show(f"ALL FILES {progress_bar(done, total, 16)} {done}/{total}" + (f"  |  {sp}" if sp else "")
                        + (f"  |  {eta}" if eta else ""))

    # ---------- downloads while mapping (when nothing has to be checked first) ----------
    def early_downloads_allowed(self):
        """Files start downloading while the site is still being mapped - unless you want to
        check the list first (--review), set a download limit, or only make the list."""
        return (self.a.downloads > 0 and not self.a.max_downloads and not self.a.review
                and not self.a.list_only and not getattr(self.a, "no_early", False))

    def start_early_downloads(self):
        self.early_pool = ThreadPoolExecutor(max_workers=self.a.downloads, thread_name_prefix="early")
        self.early_busy, self.early_stop = {}, threading.Event()
        self.dl_total, self.dl_done, self.dl_started = 0, 0, time.monotonic()
        self.browser_q = deque()
        self.early_thread = threading.Thread(target=self.early_feeder, daemon=True, name="early-downloads")
        self.early_thread.start()

    def early_feeder(self):
        while not self.early_stop.wait(1.0):
            try:
                self.early_feed_once()
            except Exception as e:  # noqa: BLE001
                log_error(e)

    def early_feed_once(self):
        """Files of the pages that are done: ZIP packs first; a page's other files wait until
        its packs are in, so a file that is inside a pack is taken from it, not downloaded."""
        if self.limit_hit or STOP.halt.is_set():
            return
        busy = set(self.working)
        scouted = getattr(self, "scouted", None) or ()
        pack_pages = set()
        for iid, f in list(self.early_busy.items()):
            it = self.items.get(iid)
            if it is not None and not f.done() and self.download_order(it) == 0:
                pack_pages |= set(it.get("pages") or []) | {it.get("page")}
        cands = [it for it in self.items.values()
                 if it["status"] == "listed" and it["id"] not in self.early_busy and self.http_ok(it)
                 and ((it.get("page") in self.page_index and it.get("page") not in busy)
                      or it.get("page") in scouted)]
        cands.sort(key=self.download_order)
        for it in cands:
            pages = set(it.get("pages") or []) | {it.get("page")}
            if self.download_order(it) == 0:
                pack_pages |= pages
            elif pages & pack_pages:
                continue
            self.dl_total += 1
            self.early_busy[it["id"]] = self.early_pool.submit(self.http_job, it)

    def stop_early_downloads(self):
        """Mapping is done: finish the files on their way (the rest go in step 3). When the
        run is stopping, the files on their way stop at once (they carry on next time)."""
        self.early_stop.set()
        self.early_thread.join(timeout=5)
        self.early_pool.shutdown(wait=True, cancel_futures=True)
        for it in list(self.browser_q):                # a browser gets these in step 3
            if it["status"] != "saved":
                it["status"] = "listed"
        self.browser_q = deque()
        STATUS.done()

    def early_note(self):
        if not getattr(self, "early_busy", None):
            return ""
        rate = self.speed()
        return f"   {getattr(self, 'dl_done', 0)} files saved" + (f" · {rate / 1e6:.1f} MB/s" if rate >= 1e5 else "")

    # ---------- files that are already inside a resource pack ----------
    PACK_STOP = {"the", "of", "and", "a", "an", "for", "to", "in", "on", "with", "see", "by", "at", "or",
                 "is", "be", "as", "from", "this", "that", "your", "you", "pdf", "doc", "docx", "ppt",
                 "pptx", "xls", "xlsx", "zip", "file", "download", "print", "copy", "version", "icon"}

    @classmethod
    def name_tokens(cls, s):
        s = unquote(s or "").lower()
        s = re.sub(r"\.(pdf|docx?|pptx?|xlsx?|zip|rtf|odt|txt|png|jpe?g)$", "", s)
        return [t for t in re.findall(r"[a-z0-9]+", s) if t not in cls.PACK_STOP]

    @staticmethod
    def is_pack(it):
        src = (it.get("name") or urlparse(it.get("url") or "").path or "").lower()
        return src.endswith((".zip", ".rar", ".7z")) or bool(
            re.search(r"\b(download|get) all\b|all resources|resource pack|unit pack|lesson pack|\bzip\b",
                      it.get("label") or "", re.I))

    @staticmethod
    def item_ext(it):
        for src in (it.get("name") or "", urlparse(it.get("url") or "").path):
            e = os.path.splitext(src.lower())[1].lstrip(".")
            if e and len(e) <= 5 and e not in ("php", "asp", "aspx", "html", "htm", "jsp", "cfm"):
                return e
        m = re.search(r"[?&](?:format|type|ext|filetype)=(\w{2,5})\b", it.get("url") or "", re.I)
        return m.group(1).lower() if m else ""

    def pack_listing(self, path):
        cache = self.__dict__.setdefault("_packs", {})
        if path not in cache:
            try:
                with zipfile.ZipFile(self.out / path) as zf:
                    cache[path] = [n for n in zf.namelist() if not n.endswith("/") and not n.startswith("__MACOSX")]
            except Exception:  # noqa: BLE001
                cache[path] = []
        return cache[path]

    def take_from_pack(self, it, folder):
        """'Download all resources' already gave this file: take it from that ZIP instead of
        downloading it again (one download for the whole section). Only when the file's name,
        or the line its button sits on, clearly names one file in the pack."""
        pages = set(it.get("pages") or []) | {it.get("page")}
        used = {tuple(x["from_pack"]) for x in self.items.values() if x.get("from_pack")}
        texts = set(self.name_tokens(it.get("label")))
        for v in it.get("vias") or []:
            texts |= set(self.name_tokens(v.get("row") or v.get("label")))
        own = self.name_tokens(it.get("name") or unquote(urlparse(it.get("url") or "").path.rsplit("/", 1)[-1]))
        ext = self.item_ext(it)
        best = None
        for p in self.items.values():
            pp = p.get("path") or ""
            if p["status"] != "saved" or not pp.lower().endswith(".zip"):
                continue
            if not pages & (set(p.get("pages") or []) | {p.get("page")}):
                continue
            for entry in self.pack_listing(pp):
                if (p["id"], entry) in used:
                    continue
                base = entry.rsplit("/", 1)[-1]
                e_ext = os.path.splitext(base.lower())[1].lstrip(".")
                if ext and e_ext and ext != e_ext:
                    continue                          # another format: another file
                words = self.name_tokens(base)
                if not words:
                    continue
                if own and own == words:
                    score = 3.0
                elif len(words) >= 2 or len(words[0]) >= 7:
                    cover = sum(1 for w in words if w in texts) / len(words)
                    score = 1 + cover if cover >= 0.8 else 0
                else:
                    score = 0
                if score and (best is None or score > best[0]):
                    best = (score, p, entry, base)
        if not best:
            return None
        _, p, entry, base = best
        tmp = self.tmp_path(base)
        with zipfile.ZipFile(self.out / p["path"]) as zf, zf.open(entry) as src, open(tmp, "wb") as dst:
            shutil.copyfileobj(src, dst)
        info = self.register_file(tmp, folder, "documents", safe_name(base, 120), it["page"])
        it["from_pack"] = [p["id"], entry]
        info["pack"] = Path(p["path"]).name
        self.stats["from_pack"] = self.stats.get("from_pack", 0) + 1
        return info

    def download_item(self, it, page, ctx, i=None, total=None):
        """One file. With no browser (page None) only straight over the connection: returns
        "browser" when one is needed after all (a button, an expired link, a login page)."""
        folder = self.folder_for(it["page"]) if it.get("page") else self.out / "site" / "_other"
        counted = it["kind"] in COUNTED          # (a presentation is counted when it is saved)
        used_net = True
        it["tries"] = it.get("tries", 0) + 1
        try:
            info = None
            if it["kind"] == "images" and it.get("url"):
                rel = self.asset_keys.get(it["id"])
                if rel and (self.out / rel).exists():          # already here from the offline copy
                    name = self.item_name(it)
                    if not os.path.splitext(name)[1]:
                        name += Path(rel).suffix
                    tmp = self.tmp_path(name)
                    try:
                        os.link(self.out / rel, tmp)           # no extra space where the disk allows it
                    except OSError:
                        shutil.copyfile(self.out / rel, tmp)
                    info = self.register_file(tmp, folder, "images", safe_name(name, 100), it["page"])
                    used_net = False
            if info is None and it["kind"] == "documents" and not self.is_pack(it):
                info = self.take_from_pack(it, folder)       # already inside 'Download all resources'
                if info is not None:
                    used_net = False
                    i, total = self.done_count()
                    log(f"DOWNLOAD {progress_bar(i, total)}  {i}/{total} taken from {info['pack']}: "
                        f"{Path(info['path']).name} (no download needed)")
            if info is None:
                if counted:
                    if not self.reserve_download():
                        it["tries"] -= 1
                        used_net = False
                        return None
                info = self.get_item_http(it, folder) if page is None else self.get_item(it, page, ctx, folder)
            it.update(status="saved", path=info["path"], size=info["bytes"],
                      why=f"taken from {info['pack']}" if info.get("pack") else "")
            if it["kind"] == "slides":
                it["slides"] = info.get("slides", 0)
                pe = self.page_index.get(it["page"])
                if pe:
                    pe["slides"] = pe.get("slides", 0) + info.get("slides", 0)
            if not info.get("pack"):
                i, total = self.done_count()
                log(f"DOWNLOAD {progress_bar(i, total)}  {i}/{total} saved {category(it)}: "
                    f"{Path(info['path']).name} ({info['bytes'] / 1e6:.1f} MB)")
        except NeedBrowser:
            it["tries"] -= 1
            return "browser"
        except LimitReached:
            it["tries"] -= 1
            it["status"] = "listed"
        except SignInAgain:
            it["tries"] -= 1
            it["status"] = "listed"
            raise
        except KeyboardInterrupt:
            it["tries"] -= 1
            raise
        except NoFileButton as e:
            it.update(status="not-a-file", why=str(e))
        except (NotAFile, SkipFile) as e:
            it["status"] = "not-a-file" if isinstance(e, NotAFile) and it.get("maybe_page") else "skipped"
            it["why"] = str(e)
            if it["status"] == "skipped" and isinstance(e, NotAFile):
                it["status"] = "failed"
            if it["status"] == "not-a-file" and it.get("url"):
                self.queue_page(it["url"], it.get("page"), 1, late=True)    # it's a page: map it
        except Exception as e:  # noqa: BLE001
            msg = str(e) or e.__class__.__name__
            it["status"] = "protected" if "protected" in msg else "failed"
            if re.match(r"HTTP (404|410)\b", msg):          # the site doesn't have it: no point asking again
                it["tries"] = max(it.get("tries", 0), 9)
                msg = f"{msg} - the site doesn't have this file (its own link to it is broken)"
            elif re.match(r"HTTP 405\b", msg):              # an address the page sends data to: no file there
                it["tries"] = max(it.get("tries", 0), 9)
                it["status"] = "not-a-file"
                msg = f"{msg} - this address only takes the page's own requests; it is not a file"
            it["why"] = msg[:300]
            i, total = self.done_count()
            log(f"DOWNLOAD {progress_bar(i, total)}  {i}/{total} could not save {self.item_name(it)}: {msg[:140]}")
        finally:
            self.release_download(saved=it["status"] == "saved")    # not saved: its unit is free again
            if used_net and self.a.download_delay and page is not None:
                time.sleep(self.a.download_delay)
        return None

    def get_item_http(self, it, folder):
        """Straight over the connection. A failure a browser could fix (an expired link, the site
        sending its login page, a refusal) goes to a browser; a missing file doesn't."""
        if it["kind"] == "stream":
            try:
                return self.download_stream(it["url"], folder, it["page"])
            except (LimitReached, SkipFile, KeyboardInterrupt):
                raise
            except Exception as e:  # noqa: BLE001
                if it.get("page") and re.search(r"\b(401|403|410)\b|expired|forbidden", str(e), re.I):
                    raise NeedBrowser("the stream's link ran out - a browser catches a fresh one") from e
                raise
        try:
            return self.download_file(it["url"], it["kind"], it.get("label", ""), folder, it["page"])
        except (LimitReached, SkipFile, KeyboardInterrupt):
            raise
        except NotAFile:
            if it.get("maybe_page"):
                raise
            raise NeedBrowser("the site sent a web page instead of the file")
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "protected" in msg or is_transient(e) or re.search(r"HTTP (404|410)\b", msg):
                raise                           # tried again later / not there: no browser helps
            raise NeedBrowser(msg)

    def get_item(self, it, page, ctx, folder):
        """One download, the way that matches how the file was found."""
        if it["kind"] == "slides":
            return self.capture_deck(page, ctx, it, folder)
        if it["how"] == "button":
            return self.press_again(page, ctx, it, folder)
        if it["kind"] == "stream":
            try:
                return self.download_stream(it["url"], folder, it["page"])
            except (LimitReached, SkipFile, KeyboardInterrupt):
                raise
            except Exception as e:  # noqa: BLE001
                if not (it.get("page") and re.search(r"\b(401|403|410)\b|expired|forbidden", str(e), re.I)):
                    raise
                new = self.fresh_stream(page, it)
                if not new:
                    raise
                it["url"] = new
                return self.download_stream(new, folder, it["page"])
        if it["how"] == "button-link" and it.get("vias") and ext_of(it["url"]) not in STATIC_FILE_EXT:
            try:                       # a button's own link: press the button, like a person would
                return self.press_again(page, ctx, it, folder)
            except LimitReached:
                raise
            except Exception:  # noqa: BLE001
                pass
        try:
            return self.download_file(it["url"], it["kind"], it.get("label", ""), folder, it["page"])
        except (LimitReached, SkipFile):
            raise
        except NotAFile:
            if it.get("maybe_page"):
                raise
            return self.refresh_and_get(page, ctx, it, folder, "the site sent a web page instead of the file")
        except Exception as e:  # noqa: BLE001
            if "protected" in str(e) or is_transient(e):
                raise
            return self.refresh_and_get(page, ctx, it, folder, str(e))

    def refresh_and_get(self, page, ctx, it, folder, err):
        """The saved link didn't work: sign in again, find a fresh link, or press the button."""
        if self.session_lost(page):
            log("  The site seems to have logged us out - signing in again.")
            self.login(page, again=True)
            self.sync_cookies(ctx)
            try:
                return self.download_file(it["url"], it["kind"], it.get("label", ""), folder, it["page"])
            except (LimitReached, SkipFile):
                raise
            except Exception:  # noqa: BLE001
                pass
        if it.get("page"):
            new = self.fresh_link(page, it)
            if new and new != it["url"]:
                try:
                    return self.download_file(new, it["kind"], it.get("label", ""), folder, it["page"])
                except (LimitReached, SkipFile):
                    raise
                except Exception:  # noqa: BLE001
                    pass
        for via in (it.get("vias") or [])[:3]:
            try:
                return self.press_again(page, ctx, it, folder, via)
            except LimitReached:
                raise
            except Exception:  # noqa: BLE001
                continue
        info = self.browser_fetch(ctx, it["url"], folder, it["page"])
        if info:
            return info
        raise RuntimeError(err)

    def session_lost(self, page):
        try:
            page.goto(self.start, wait_until="domcontentloaded", timeout=60000)
            self.settle(page)
            return page.locator("input[type=password]:visible").count() > 0
        except Exception:  # noqa: BLE001
            return False

    def fresh_link(self, page, it):
        """Open the file's page again and look for the same file (links can expire)."""
        self.responses.clear()
        page.goto(it["page"], wait_until="domcontentloaded", timeout=90000)
        self.settle(page)
        self.scroll_everything(page)
        self.click_load_more(page, it["page"], 0)
        found = self.collect(self.link_frames(page))
        cands = [h for h, _, _ in found["links"]] + found["images"] + found["videos"] + \
            found["audio"] + found["files"] + [u for u, _ in self.media_from(self.responses)]
        for r in list(self.responses):
            try:
                if "json" in (r.headers.get("content-type") or "") and r.request.resource_type in ("xhr", "fetch"):
                    t = unescape_text(r.body().decode("utf-8", errors="replace"))
                    cands += [ascii_url(m.group(0)) for m in ABS_URL_IN_TEXT.finditer(t)]
                    cands += [urljoin(it["page"], m.group(1)) for m in REL_FILE_IN_TEXT.finditer(t)]
            except Exception:  # noqa: BLE001
                continue
        for u in cands:
            n = normalize(u)
            if n and file_key(n) == it["id"]:
                return n
        return None

    def click_by_key(self, page, key, finder):
        js, attr, field = ((self.EXPLORE_JS, "data-sg-e", "sig") if finder == "explore"
                           else (self.BTN_MARK_JS, "data-sg-btn", "key"))
        for c in page.evaluate(js):
            if c[field] == key:
                el = page.locator(f'[{attr}="{c["i"]}"]').first
                el.scroll_into_view_if_needed(timeout=2000)
                self.press(page, el, look=False, take=True)
                return True
        raise NotAFile("the button is not on the page any more")

    def press_again(self, page, ctx, it, folder, via=None):
        """Press the download button that gives this file - one real download."""
        via = via or (it.get("vias") or [None])[0]
        if not via or via.get("finder") == "none":
            raise RuntimeError("no button known for this file")
        if video_button(it.get("label")) and not it.get("name"):
            raise NoFileButton("it plays or switches a video - the video is saved from its player")
        target = via["page"]
        page.goto(target, wait_until="domcontentloaded", timeout=90000)
        self.settle(page)
        self.load_everything(page, target, 0)
        if self.site:                                 # the page as the site's agent first saw it
            try:
                self.site.prepare(page, target, 0)
            except Exception:  # noqa: BLE001
                pass
        if via.get("tab") is not None:
            self.open_tab(page, target, 0, via["tab"])
        self.pending_dl.clear()
        self.dialog_msgs.clear()
        before_text = self.page_text(page)
        before_pages = len(ctx.pages)
        if via.get("parent"):
            self.click_by_key(page, via["parent"], via.get("finder", "btn"))
            page.wait_for_timeout(1200)
        self.click_by_key(page, via["key"], via.get("finder", "btn"))
        if self.wait_downloads(page, 0, 20000):
            return self.save_download(self.pending_dl.pop(0), folder, it["page"])
        for p in ctx.pages[before_pages:]:            # the file opened in a new tab
            try:
                p.wait_for_load_state("domcontentloaded", timeout=15000)
                u = p.url or ""
                if self.wait_downloads(p, 0, 3000):
                    return self.save_download(self.pending_dl.pop(0), folder, it["page"])
                if u.startswith("http") and (kind_of(u) or DOWNLOADISH.search(u)):
                    return self.download_file(u, it["kind"], it.get("label", ""), folder, it["page"])
            finally:
                try:
                    p.close()
                except Exception:  # noqa: BLE001
                    pass
        old = set(before_text.splitlines())
        new = "\n".join(x for x in self.page_text(page).splitlines() if x.strip() and x not in old)
        msg = self.limit_message(new + "\n" + "\n".join(self.dialog_msgs))
        if msg:
            self.on_limit(f'the site says "{msg}"')
            raise LimitReached()
        if not FILE_BUTTON_WORDS.search(it.get("label") or "") or video_button(it.get("label")):
            raise NoFileButton("pressing it gives no file (it opens a section or plays a video)")
        raise RuntimeError("the button didn't give a file this time")

    # ---------- step 4: CHECK ----------
    @staticmethod
    def insert_before_body(txt, snippet):
        i = txt.lower().rfind("</body>")
        return txt[:i] + snippet + txt[i:] if i >= 0 else txt + snippet

    @classmethod
    def put_block(cls, txt, pattern, block):
        """Replace a block added by an earlier run (it may know fewer files), or add it."""
        rx = re.compile(pattern, re.S)
        if rx.search(txt):
            return rx.sub(lambda m: block, txt, count=1)
        return cls.insert_before_body(txt, block)

    def link_up(self):
        """Point the offline website at the saved files: links, download buttons, videos.
        Runs after every run, so files saved on a later day are linked up too."""
        saved = {iid: it for iid, it in self.items.items() if it["status"] == "saved" and it.get("path")
                 and it.get("how") != "player"}      # (Vimeo / Wistia ...: put in place by attach_streamed)
        if not saved or not self.offline.exists():
            return
        swap = {}           # a link that turned out to be a file -> the file
        for it in saved.values():
            if it.get("url") and urlparse(it["url"]).netloc.lower() in self.allowed_hosts:
                p = self.offline_page_path(self.canon(it["url"]))
                if not p.exists():
                    swap[os.path.normcase(str(p))] = self.out / it["path"]
        attr = re.compile(r'(\s(?:href|src|poster|data)=")([^"]*)(")')
        btn_by_page, vids_by_page = {}, {}
        for it in saved.values():
            for v in it.get("vias") or []:
                for k in (v.get("key"), v.get("parent")):
                    if k:
                        btn_by_page.setdefault(v.get("page"), {}).setdefault(k, []).append(it["path"])
            if it["kind"] in ("videos", "stream"):
                for pg in it.get("pages") or []:
                    vids_by_page.setdefault(pg, []).append(it["path"])
        todo_pages = [e for e in self.pages if not e.get("same_as") and e.get("offline_files")]
        for n_done, entry in enumerate(todo_pages, 1):
            self.check_status("Linking the saved files into the pages", n_done, len(todo_pages))
            odir = self.offline_dir(entry["url"])
            btn_paths = btn_by_page.get(entry["url"], {})
            vids = vids_by_page.get(entry["url"], [])
            for name in entry.get("offline_files") or []:
                f = odir / name
                if not f.exists():
                    continue
                txt = f.read_text("utf-8")

                def rep(m):
                    v = htmllib.unescape(m.group(2))
                    if v.startswith("/"):              # '/static/x.mp4' or '//cdn/x.pdf': the site's address
                        v = urljoin(entry["url"], v)
                    if v.startswith("http"):
                        n = normalize(v)
                        hit = saved.get(file_key(n)) if n else None
                        if hit:
                            frag = urldefrag(v)[1]
                            return (m.group(1) + self.rel_url(self.out / hit["path"], odir)
                                    + (("#" + frag) if frag else "") + m.group(3))
                        return m.group(0)
                    if "index.html" in v:
                        target = os.path.normcase(os.path.normpath(str(odir / unquote(v.split("#")[0]))))
                        new = swap.get(target)
                        if new is not None:
                            return m.group(1) + self.rel_url(new, odir) + m.group(3)
                    return m.group(0)
                new_txt = attr.sub(rep, txt)
                keys = (entry.get("snaps") or {}).get(name) or {}
                mp = {}
                for idx, key in keys.items():
                    paths = list(dict.fromkeys(btn_paths.get(key, [])))
                    if paths:
                        mp[idx] = [self.rel_url(self.out / p, odir) for p in paths]
                if mp:
                    new_txt = self.put_block(new_txt, r"<script data-sg-btns>.*?</script>",
                                             BTN_SCRIPT.replace("__MAP__", json.dumps(mp)))
                nav = entry.get("nav") or {}
                emp = {idx: (self.rel_url(self.offline_page_path(nav[sig]), odir)
                             if self.offline_page_path(nav[sig]).exists() else nav[sig])   # not saved: online
                       for idx, sig in ((entry.get("esnaps") or {}).get(name) or {}).items() if sig in nav}
                if emp:
                    new_txt = self.put_block(new_txt, r"<script data-sg-nav>.*?</script>",
                                             NAV_SCRIPT.replace("__MAP__", json.dumps(emp)))
                rels = [self.rel_url(self.out / p, odir) for p in vids]
                new_txt = re.sub(r"<section data-sg-videos[^>]*>.*?</section>", "", new_txt, flags=re.S)
                left = [r for r in rels if r not in new_txt]
                if left:
                    caps = {self.rel_url(self.out / p, odir): self.tracks_for(self.out / p, odir) for p in vids}
                    new_txt, left = place_in_players(new_txt, left, caps)
                if left:
                    new_txt = self.insert_before_body(new_txt, video_box(left))
                if new_txt != txt:
                    f.write_text(new_txt, "utf-8")
        STATUS.done()

    # Every place a page points somewhere: links, pictures, styles, videos, frames.
    REF_ATTR = re.compile(r'(\s(?:href|src|poster|data|xlink:href|data-src|data-lazy-src|data-original|data-bg|'
                          r'data-background|data-background-image|data-href|data-url|data-file|data-download|'
                          r'data-full|data-large-file|data-medium-file)=")([^"]*)(")', re.I)
    SRCSET_ATTR = re.compile(r'(\s(?:srcset|data-srcset|data-lazy-srcset)=")([^"]*)(")', re.I)
    STYLE_ATTR = re.compile(r'(\sstyle=")([^"]*)(")', re.I)
    STYLE_TAG = re.compile(r"(<style\b[^>]*>)(.*?)(</style>)", re.I | re.S)
    LAZY_IMG = re.compile(r"<img\b[^>]*>", re.I)
    EMBED_ATTRS = ("src", "poster", "data", "xlink:href", "data-src", "data-lazy-src", "data-original",
                   "data-bg", "data-background", "data-background-image")

    def link_index(self):
        """Every address that has a saved copy: pages, files, and the pictures and styles of the look."""
        idx = {}

        def put(u, path, prefer):
            n = normalize(u)
            if not n:
                return
            for k in {file_key(n), file_key(self.canon(n))}:
                if prefer or k not in idx:
                    idx[k] = path
        for u, rel in self.assets.items():
            f = self.out / rel
            if f.exists():
                put(u, f, False)
        for it in self.items.values():
            if it["status"] == "saved" and it.get("path") and it.get("url") and it.get("how") != "player":
                f = self.out / it["path"]                # (player videos: attach_streamed puts them in)
                if f.exists():
                    put(it["url"], f, True)
        for e in self.pages:
            f = self.offline_page_path(self.canon(e.get("same_as") or e["url"]))
            if f.exists():
                put(e["url"], f, True)
                if e.get("final"):
                    put(e["final"], f, True)
        for u, rel in (self.flags.get("frame_map") or {}).items():   # a presentation shown in a frame:
            f = self.out / rel                                         # its saved copy, in the same place
            if f.exists():
                put(u, f, True)
        return idx

    def page_addresses(self):
        """Offline page file -> its address, for every address known (to repair a link that
        points at a page that never got saved)."""
        rev = {}
        known = set(self.seen) | {e["url"] for e in self.pages} | {q[0] for q in self.queue}
        known |= {x["url"] for x in self.skipped if x.get("url") and x.get("type") in ("page", "missing", "walled")}
        for u in known:
            try:
                rev[os.path.normcase(str(self.offline_page_path(self.canon(u))))] = u
            except Exception:  # noqa: BLE001
                continue
        return rev

    def fix_ref(self, value, here, base, idx, rev, missing=None, embed=False):
        """Where one link should point now: the saved copy if there is one, otherwise the live
        site - never at nothing. None: leave it as it is."""
        raw = htmllib.unescape(value).strip()
        if not raw or raw[0] == "#" or NOT_WEB_LINK.match(raw):
            return None
        frag = ""
        if "#" in raw:
            raw, frag = raw.split("#", 1)
            frag = "#" + frag
        low = raw.lower()
        if low.startswith("//"):
            absu = urlparse(self.start).scheme + ":" + raw
        elif low.startswith(("http://", "https://")):
            absu = raw
        elif ANY_SCHEME.match(low):
            return None                                  # some other kind of link
        elif raw.startswith("/"):
            absu = urljoin(base, raw)                    # the site's own '/wp-content/...' style
        else:
            local = os.path.normpath(os.path.join(here, unquote(raw.split("?")[0])))
            ex = getattr(self, "_exists", None)
            if (os.path.normcase(local) in ex) if ex is not None else os.path.exists(local):
                return None                              # a saved copy that is there: fine
            absu = rev.get(os.path.normcase(local))
            if absu is None:
                absu = urljoin(base, INDEX_HTML.sub(r"\1", raw))
        memo = getattr(self, "_ref_memo", None)
        if memo is not None and absu in memo:
            n, hit = memo[absu]
        else:
            n = normalize(absu)
            hit = idx.get(file_key(n)) if n else None
            if hit is None and n:
                hit = idx.get(file_key(self.canon(n)))
            if memo is not None:
                memo[absu] = (n, hit)
        if hit is not None:
            if memo is None:
                return self.rel_url(hit, here) + frag
            rel = memo.get((hit, here))
            if rel is None:
                rel = memo[(hit, here)] = self.rel_url(hit, here)
            return rel + frag
        if embed and missing is not None and n and absu.lower().startswith(("http://", "https://")) \
                and not is_player(absu) and kind_of(absu) not in COUNTED:
            missing.add(absu)                            # a picture or style to fetch again
        return absu + frag if absu.lower().startswith(("http://", "https://")) else None

    def fix_css(self, text, here, base, idx, rev, missing=None):
        def sub(m):
            if m.group(2) is not None:
                v = self.fix_ref(m.group(2), here, base, idx, rev, missing, True)
                return f'@import url("{v}")' if v else m.group(0)
            v = self.fix_ref(m.group(4), here, base, idx, rev, missing, True)
            return f'url("{v}")' if v else m.group(0)
        return CSS_REF.sub(sub, text)

    def fix_html(self, txt, here, base, idx, rev, missing=None):
        esc = lambda v: v.replace("&", "&amp;").replace('"', "&quot;")    # noqa: E731

        def lazy(m):                                     # a picture that loads only when scrolled to
            tag = m.group(0)
            real = LAZY_REAL.search(tag)
            src = SRC_ATTR.search(tag)
            if real and (not src or src.group(1).startswith("data:") or not src.group(1).strip()
                         or PLACEHOLDER.search(src.group(1))):
                tag = (tag[:src.start()] + f' src="{real.group(1)}"' + tag[src.end():] if src
                       else tag[:4] + f' src="{real.group(1)}"' + tag[4:])
            return tag

        def attr(m):
            name = m.group(1).strip().split("=")[0].lower()
            v = self.fix_ref(m.group(2), here, base, idx, rev, missing, name in self.EMBED_ATTRS)
            return m.group(1) + esc(v) + m.group(3) if v is not None else m.group(0)

        def srcset(m):
            parts = SRCSET_SPLIT.split(htmllib.unescape(m.group(2)))
            out = []
            for part in parts:
                bits = part.strip().split(None, 1)
                if not bits:
                    continue
                v = self.fix_ref(bits[0], here, base, idx, rev, missing, True)
                out.append(" ".join([v or bits[0]] + bits[1:]))
            return m.group(1) + esc(", ".join(out)) + m.group(3)

        def style_attr(m):
            css = htmllib.unescape(m.group(2))
            new = self.fix_css(css, here, base, idx, rev, missing)
            return m.group(0) if new == css else m.group(1) + esc(new) + m.group(3)

        def style_tag(m):
            return m.group(1) + self.fix_css(m.group(2), here, base, idx, rev, missing) + m.group(3)
        txt = self.LAZY_IMG.sub(lazy, txt)
        txt = self.REF_ATTR.sub(attr, txt)
        txt = self.SRCSET_ATTR.sub(srcset, txt)
        txt = self.STYLE_ATTR.sub(style_attr, txt)
        return self.STYLE_TAG.sub(style_tag, txt)

    def check_status(self, what, i=None, total=None):
        """Step 4's one status line: what it's doing now and how far it is (no more blank minutes)."""
        now = time.monotonic()
        if total and i is not None and i < total and now - getattr(self, "_check_at", 0) < 0.2:
            return
        self._check_at = now
        if LOOK.on:
            bar = (f"{LOOK.bar(i, max(total, 1), 24, STEP_COLOUR['CHECK'])}  {i:,} of {total:,}   "
                   if total else "")
            STATUS.show(f"  {bar}{LOOK.paint(what, dim=bool(total))}")
        else:
            STATUS.show(f"CHECK {progress_bar(i, total, 16) + f' {i}/{total}  ' if total else ''}{what}")

    def existing_paths(self):
        """Every file and folder of the backup, looked up once - checking each link on the disk
        by itself is slow on Windows and in a synced folder (Google Drive, OneDrive)."""
        found = set()
        skip = {"_agent_state", "source"}
        for root, dirs, files in os.walk(self.out):
            if root == str(self.out):
                dirs[:] = [d for d in dirs if d not in skip]
            found.add(os.path.normcase(os.path.normpath(root)))
            for f in files:
                found.add(os.path.normcase(os.path.join(root, f)))
        return found

    def fetch_again(self, missing):
        """Pictures and styles that failed before: one quick try each, at most a minute and a half
        in all, skipping trackers, hosts that don't answer, and ones that failed twice already
        (remembered from run to run)."""
        tries = self.flags.setdefault("asset_tries", {})
        todo = [u for u in missing if tries.get(u, 0) < 2 and not TRACKER_URL.match(u)
                and not NOISE_HOSTS.search(urlparse(u).netloc)]
        if not todo:
            return 0
        bad_hosts, lock, end = Counter(), threading.Lock(), time.monotonic() + 90
        skipped = 0

        def one(u):
            nonlocal skipped
            host = urlparse(u).netloc.lower()
            if time.monotonic() > end or bad_hosts[host] >= 3:
                with lock:
                    skipped += 1
                return None
            got = self.fetch_asset(u, self.start, record=False, quick=True)
            with lock:
                if got is None:
                    bad_hosts[host] += 1
                    tries[u] = tries.get(u, 0) + 1
                else:
                    tries.pop(u, None)
                    if getattr(self, "_exists", None) is not None:
                        self._exists.add(os.path.normcase(str(got)))
            return got
        got_n = done = 0
        with ThreadPoolExecutor(max_workers=8, thread_name_prefix="refetch") as ex:
            for f in as_completed([ex.submit(one, u) for u in todo]):
                done += 1
                try:
                    got_n += bool(f.result())
                except Exception:  # noqa: BLE001
                    pass
                self.check_status("Fetching pictures and styles that failed before", done, len(todo))
        STATUS.done()
        if skipped:
            log(f"  {skipped} picture(s) / style file(s) left for the next run (their site didn't answer)")
        return got_n

    def relink_offline(self):
        """The last look over the whole offline copy, so it works like the website: every link
        to a saved page opens that page, every saved file and picture comes from the backup
        (also the site's '/wp-content/...' style links), and anything not saved opens the live
        site instead of nothing. Pictures and styles that failed before are fetched again."""
        if not self.offline.exists():
            return
        idx, rev = self.link_index(), self.page_addresses()
        bases = {}
        for e in self.pages:
            if not e.get("same_as"):
                bases[os.path.normcase(str(self.offline_dir(self.canon(e["url"]))))] = e["url"]
        css_base = {os.path.normcase(str(self.out / rel)): u for u, rel in self.assets.items()}
        files = [f for f in self.offline.rglob("*") if f.suffix.lower() in (".html", ".css")]

        def one(f, missing):
            here = str(f.parent)
            if f.suffix.lower() == ".css":
                base = css_base.get(os.path.normcase(str(f)))
            else:
                base = bases.get(os.path.normcase(here)) or rev.get(os.path.normcase(str(f.parent / "index.html")))
            if not base:
                return False
            try:
                txt = f.read_text("utf-8")
            except (OSError, UnicodeDecodeError):
                return False
            new = (self.fix_css(txt, here, base, idx, rev, missing) if f.suffix.lower() == ".css"
                   else self.fix_html(txt, here, base, idx, rev, missing))
            if new != txt:
                f.write_text(new, "utf-8")
            return True
        missing, again = set(), []
        self._exists, self._ref_memo = self.existing_paths(), {}
        try:
            for i, f in enumerate(files, 1):
                m = set()
                if one(f, m) and m:
                    missing |= m
                    again.append(f)
                self.check_status("Checking every link in the offline copy", i, len(files))
            STATUS.done()
            if missing:                                   # pictures and styles that failed before
                got = self.fetch_again(missing)
                if got:
                    log(f"  got {got} picture(s) and style file(s) that couldn't be fetched before")
                    idx, self._ref_memo = self.link_index(), {}
                    for i, f in enumerate(again, 1):
                        one(f, None)
                        self.check_status("Linking the new pictures and styles", i, len(again))
                    STATUS.done()
        finally:
            self._exists = self._ref_memo = None
        log(f"  every link checked in {len(files):,} offline file(s): a saved copy where there is one, "
            "the live site where there isn't")

    # ---------- videos that play from Vimeo, YouTube and the like ----------
    @staticmethod
    def get_ytdlp():
        """yt-dlp, the tool that saves videos from Vimeo, YouTube and 1,000 other players.
        Installed by itself the first time it's needed."""
        try:
            import yt_dlp  # noqa: F401
            return yt_dlp
        except ImportError:
            pass
        log("  Getting the video downloader (yt-dlp) - one time only...")
        for extra in ([], ["--user"], ["--break-system-packages"]):
            r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check",
                                *extra, "yt-dlp"], capture_output=True)
            if r.returncode == 0:
                break
        try:
            import importlib
            importlib.invalidate_caches()
            import yt_dlp  # noqa: F811
            return yt_dlp
        except ImportError:
            log("  (couldn't install yt-dlp - the videos stay as links; see streamed_videos.csv)")
            return None

    def player_items(self):
        """One file on the list for each video that plays from Vimeo, YouTube ... (once per video)."""
        out, seen = [], set()
        for e in self.embeds:
            u = e["embed"]
            if not is_player(u) or ext_of(u) in SEGMENT_EXT:
                continue
            vid = video_id(u)
            key = "player:" + (urlparse(u).netloc.split(".")[-2] if urlparse(u).netloc.count(".") else "") + ":" + (vid or u)
            pe = self.page_index.get(e["page"], {})
            page = pe.get("same_as") or e["page"]
            with self.qlock:
                it = self.items.get(key)
                if it is None:
                    it = {"id": key, "url": u, "kind": "videos", "how": "player", "page": page, "pages": [page],
                          "label": (e.get("title") or "").strip()[:200], "name": "", "size": 0, "status": "listed",
                          "path": "", "why": "", "tries": 0}
                    self.items[key] = it
                elif page not in it["pages"]:
                    it["pages"].append(page)
            if key not in seen:
                seen.add(key)
                out.append(it)
        return out

    def download_players(self):
        """Save the videos that play from Vimeo, YouTube and the like, a few at a time, the
        way the page itself plays them (with the page as the referrer, so videos the site may
        show are let through). Videos with copy protection (DRM) can't be saved and are listed."""
        if self.a.no_player_videos or self.a.no_videos:
            return
        todo = [it for it in self.player_items() if it["status"] in ("listed", "failed") and it.get("tries", 0) < 3]
        if not todo:
            return
        yd = self.get_ytdlp()
        if yd is None and not any(is_wistia(it["url"]) for it in todo):
            return                                  # Wistia videos need no yt-dlp
        log(f"Videos from Vimeo, YouTube, Wistia and the like: {len(todo)} to save, {min(3, len(todo))} at a time.")
        with self.lock:
            self.dl_total = getattr(self, "dl_done", 0) + len(todo)
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="player") as ex:
            list(ex.map(lambda it: self.one_player(yd, it), todo))

    def wistia_save(self, it, work):
        """A Wistia video the way the Wistia downloaders save it: Wistia's list of the video's files
        (the one its player asks for, with the lesson page as the referrer), the best .mp4 from it,
        and its captions. When Wistia won't give the list to anything but its player, the list the
        player itself fetched while CEREBRO had the page open is used instead."""
        vid = video_id(it["url"])
        if not vid:
            raise RuntimeError("no video id in the player's address")
        page = it.get("page") or self.start
        pu = urlparse(page)
        hdr = {"Referer": page, "Origin": f"{pu.scheme}://{pu.netloc}", "User-Agent": self.user_agent,
               "Accept": "application/json, text/plain, */*"}
        api = WISTIA_HOST or "https://fast.wistia.com"
        media, why = None, ""
        try:
            NET.ready()
            r = self.http.get(f"{api}/embed/medias/{vid}.json", headers=hdr, timeout=60)
            if r.status_code == 200:
                media = (wistia_media_in(r.text) or {}).get(vid)
            else:
                why = f"Wistia said {r.status_code} to the video's file list"
        except Exception as e:  # noqa: BLE001
            why = f"Wistia could not be reached ({e})"
        seen = (self.flags.get("wistia") or {}).get(vid)         # what the real player fetched
        q = str(getattr(self.a, "video_quality", "1080") or "1080").lower().rstrip("p")
        max_h = None if q in ("best", "max", "0", "all") else (int(q) if q.isdigit() else 1080)
        best = wistia_pick((media or {}).get("assets"), max_h) or wistia_pick((seen or {}).get("assets"), max_h)
        if not best:
            raise RuntimeError(why or "Wistia listed no .mp4 file for this video")
        dest = work / f"{vid}.mp4"
        part = work / f"{vid}.mp4.part"
        with self.http.get(best["url"], headers={"Referer": page, "User-Agent": self.user_agent},
                           stream=True, timeout=(30, 180)) as r:
            if r.status_code != 200:
                raise RuntimeError(f"Wistia's file server said {r.status_code}")
            with open(part, "wb") as f:
                for chunk in r.iter_content(1024 * 512):
                    if STOP.halt.is_set():
                        raise KeyboardInterrupt
                    f.write(chunk)
        with open(part, "rb") as f:
            head = f.read(16)
        if b"ftyp" not in head[:12] and not head.startswith(b"\x1aE\xdf\xa3"):
            raise RuntimeError("Wistia sent something that isn't a video")
        part.replace(dest)
        try:                                                     # captions, in every language made
            capi = WISTIA_HOST or "https://fast.wistia.com"
            cnet = WISTIA_HOST or "https://fast.wistia.net"
            cj = self.http.get(f"{capi}/embed/captions/{vid}.json", headers=hdr, timeout=30).json()
            for c in (cj or {}).get("captions") or []:
                lang = str((c or {}).get("language") or "").strip()
                if not re.fullmatch(r"[A-Za-z-]{2,12}", lang):
                    continue
                t = self.http.get(f"{cnet}/embed/captions/{vid}.vtt?language={quote(lang)}", headers=hdr, timeout=30)
                if t.status_code == 200 and t.text.lstrip("\ufeff \n").startswith("WEBVTT"):
                    (work / f"{vid}.{lang}.vtt").write_text(t.text, "utf-8")
        except Exception:  # noqa: BLE001
            pass
        return {"id": vid, "title": (media or {}).get("title") or (seen or {}).get("title") or ""}

    def one_player(self, yd, it):
        if STOP.halt.is_set() or self.limit_hit:
            return
        if not self.reserve_download():
            return
        it["tries"] = it.get("tries", 0) + 1
        work = self.tmp_dir / f"player-{uuid.uuid4().hex[:8]}"
        opts = {
            "outtmpl": str(work / "%(id)s.%(ext)s"), "quiet": True, "no_warnings": True, "noprogress": True,
            "logger": _Quiet(),
            "noplaylist": True, "retries": 10, "fragment_retries": 10, "concurrent_fragment_downloads": 4,
            "http_headers": {"Referer": it["page"] or self.start, "User-Agent": self.user_agent},
            "format": self.video_format(),
            "merge_output_format": "mp4", **self.caption_opts(),
        }
        if self.ffmpeg:
            opts["ffmpeg_location"] = self.ffmpeg
        jar = None
        try:
            work.mkdir(parents=True, exist_ok=True)
            info, direct = None, ""
            if is_wistia(it["url"]):
                try:
                    info = self.wistia_save(it, work)
                except LimitReached:
                    raise
                except Exception as e:  # noqa: BLE001
                    direct = str(e)
                    for f in work.iterdir():
                        f.unlink(missing_ok=True)
                    info = None
                if info is None and yd is None:
                    raise RuntimeError(direct or "Wistia gave no video file")
            for attempt in range(1, 4):
                if info is not None:
                    break
                NET.ready()
                jar = jar or self.cookie_jar(it["url"])     # its login, for players that check it
                if jar:
                    opts["cookiefile"] = str(jar)
                try:
                    with yd.YoutubeDL(opts) as y:
                        info = y.extract_info(it["url"], download=True)
                    break
                except Exception as e:  # noqa: BLE001
                    msg = str(e)
                    if re.search(r"DRM|protected", msg, re.I):
                        raise RuntimeError("protected: the video has copy protection (DRM)") from e
                    if attempt < 3 and is_transient(e):
                        NET.wait()
                        time.sleep(3 * attempt)
                        continue
                    raise
            vids = [f for f in work.iterdir() if f.suffix.lower() in VID_EXT | AUD_EXT]
            if not vids:
                raise RuntimeError("the player sent no video file")
            v = max(vids, key=lambda f: f.stat().st_size)
            title = (info or {}).get("title") or it.get("label") or video_id(it["url"]) or "video"
            vid = video_id(it["url"]) or ""
            name = safe_name((title if vid and vid in title else f"{title} {vid}").strip(), 110) + v.suffix.lower()
            folder = self.folder_for(it["page"]) if it.get("page") else self.out / "site" / "_other"
            res = self.register_file(v, folder, "videos", name, it["page"])
            self.keep_captions(work, self.out / res["path"])      # its captions, next to it
            it.update(status="saved", path=res["path"], size=res["bytes"], why="")
            i, total = self.done_count()
            log(f"DOWNLOAD {progress_bar(i, max(total, i))}  {i}/{max(total, i)} saved video: "
                f"{Path(res['path']).name} ({res['bytes'] / 1e6:.1f} MB)")
        except KeyboardInterrupt:
            it["tries"] -= 1
            raise
        except Exception as e:  # noqa: BLE001
            msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")
            it["status"] = "protected" if msg.startswith("protected") else "failed"
            it["why"] = msg[:300]
            low = msg.lower()
            plain = ("it is copy-protected (DRM)" if it["status"] == "protected" or "drm" in low
                     else "the player wants a sign-in or the video is private" if re.search(r"login|private|password|log in|sign in", low)
                     else "the player could not be reached (connection)" if re.search(r"connect|proxy|timed? ?out|resolve|network|unreachable", low)
                     else "the video was removed or is not available" if re.search(r"404|not found|unavailable|removed", low)
                     else "the player refused (details in the log file)")
            what = it.get("label") if (it.get("label") or "(").strip()[:1] not in "(" else f"video {video_id(it['url'])}"
            log(f"  video not saved - {plain}: {what}" + ("  (it will be tried again next run)"
                                                          if it["status"] == "failed" else ""))
            if LOG_FILE:
                try:
                    with open(LOG_FILE, "a", encoding="utf-8") as f:
                        f.write(f"   (video downloader said) {msg[:600]}\n")
                except OSError:
                    pass
        finally:
            self.release_download(saved=it["status"] == "saved")
            if jar:
                jar.unlink(missing_ok=True)
            shutil.rmtree(work, ignore_errors=True)
            self.save_state_soon()

    # ---------- videos you downloaded yourself (Vimeo, YouTube ...) ----------
    def streamed_dir(self):
        return self.out / "Files" / "Videos" / "Streamed videos"

    def streamed_files(self):
        """The video files you put in Files/Videos/Streamed videos (subfolders too)."""
        d = self.streamed_dir()
        try:
            d.mkdir(parents=True, exist_ok=True)
            note = d / "PUT YOUR VIDEOS HERE.txt"
            if not note.exists():
                note.write_text(
                    "Videos that play from Vimeo, YouTube and the like can't be downloaded by CEREBRO.\n"
                    "If you have them as files, put them in this folder, then run CEREBRO again (or\n"
                    "add_videos_windows.bat / add_videos_mac_linux.sh): every page that shows that video\n"
                    "then plays your file, also offline.\n\n"
                    "How it knows which file is which video - name each file one of these ways:\n"
                    "  - its video id, as in streamed_videos.csv (column save_your_file_as), e.g. 123456789.mp4\n"
                    "  - or anything with that id in it, e.g. 'Lesson 3 intro 123456789.mp4'\n"
                    "  - or exactly the video's title (column video_title)\n", "utf-8")
        except OSError:
            pass
        exts = VID_EXT | AUD_EXT
        return [f for f in d.rglob("*") if f.is_file() and f.suffix.lower() in exts] if d.exists() else []

    @staticmethod
    def match_streamed(e, files):
        vid = video_id(e["embed"])
        title = _plain(e.get("title"))
        for f in files:
            stem = f.stem
            if vid and (stem == vid or re.search(rf"(^|[^\w-]){re.escape(vid)}($|[^\w-])", stem)):
                return f
        for f in files:
            if title and _plain(f.stem) == title:
                return f
        return None

    IFRAME_RX = re.compile(r'<iframe\b[^>]*?\s(?:data-)?src="([^"]+)"[^>]*>(?:.*?</iframe>)?', re.I | re.S)
    HREF_RX = re.compile(r'(<a\b[^>]*?\shref=")([^"]+)(")', re.I)
    WISTIA_RX = re.compile(r'(?P<open><(?:div|span|wistia-player)\b)(?P<attrs>[^>]*?(?:wistia_async_(?P<a>[a-z0-9]+)|'
                           r'media-id="(?P<b>[a-z0-9]+)")[^>]*>)', re.I)
    MINE_RX = re.compile(r'(<(?:video|audio) controls preload="metadata" playsinline src=")[^"]*(" data-cerebro-video="[^"]*" '
                         r'data-online=")([^"]*)(")', re.I)

    def attach_streamed(self):
        """Every page that shows a video you put in 'Streamed videos' plays your file instead
        of the online player - also with no internet."""
        files = self.streamed_files()
        players = [e for e in self.embeds if is_player(e["embed"])]
        saved = {video_id(it["url"]): self.out / it["path"] for it in self.items.values()
                 if it.get("how") == "player" and it["status"] == "saved" and it.get("path")
                 and (self.out / it["path"]).exists()}
        if not (files or saved) or not players or not self.offline.exists():
            if players:
                log(f"  {len(players)} video(s) play online only (Vimeo, YouTube ...). Have them as files? Put "
                    "them in Files/Videos/Streamed videos and run again - see streamed_videos.csv.")
            return 0
        by_id, by_title = dict(saved), {}
        for e in players:
            f = self.match_streamed(e, files)
            if f:
                if video_id(e["embed"]):
                    by_id[video_id(e["embed"])] = f
                by_title[_plain(e.get("title"))] = f
        if not by_id and not by_title:
            log(f"  {len(files)} file(s) in Files/Videos/Streamed videos, but none is named after a video in "
                "streamed_videos.csv (its id or its title) - see 'PUT YOUR VIDEOS HERE.txt'.")
            return 0

        by_name = {self.out / it["path"]: it for it in self.items.values()
                   if it.get("how") == "player" and it["status"] == "saved" and it.get("path")}
        by_name = {f.name: (f, video_id(it["url"]), it["url"]) for f, it in by_name.items()}

        def local(url):
            return by_id.get(video_id(url)) if is_player(url) else None
        pages = 0
        pages_html = list(self.offline.rglob("*.html"))
        for n_html, html in enumerate(pages_html, 1):
            self.check_status("Putting the videos in place", n_html, len(pages_html))
            try:
                txt = html.read_text("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if not PLAYER_IN_TEXT.search(txt) and "data-online" not in txt \
                    and not (by_name and "<iframe" in txt and "/Videos/" in txt):
                continue

            def frame(m):
                url = htmllib.unescape(m.group(1))
                f = local(url)
                vid, online = video_id(url), url
                if not f and not is_player(url):         # a frame pointed straight at the file (older copy)
                    hit = by_name.get(unquote(url.split("?")[0].rsplit("/", 1)[-1]))
                    if hit:
                        f, vid, online = hit
                if not f:
                    return m.group(0)
                rel = self.rel_url(f, html.parent)
                kind = "audio" if f.suffix.lower() in AUD_EXT else "video"
                vid, online = htmllib.escape(vid or ""), htmllib.escape(online)
                return (f'<{kind} controls preload="metadata" playsinline src="{rel}" data-cerebro-video="{vid}" '
                        f'data-online="{online}" '
                        'style="display:block;width:100%;max-width:100%;aspect-ratio:16/9;background:#000;'
                        f'border-radius:8px">{self.tracks_for(f, html.parent)}</{kind}>')

            def link(m):
                f = local(htmllib.unescape(m.group(2)))
                return m.group(1) + self.rel_url(f, html.parent) + m.group(3) if f else m.group(0)
            def again(m):                        # a video put in before: the newest copy wins
                f = local(htmllib.unescape(m.group(3)))
                return m.group(1) + self.rel_url(f, html.parent) + m.group(2) + m.group(3) + m.group(4) if f else m.group(0)
            def wistia(m):                       # a player Wistia's script builds: the video goes in front
                vid = m.group("a") or m.group("b")
                f = by_id.get(vid)
                if not f or "data-cerebro-hidden" in m.group(0):
                    return m.group(0)
                rel = self.rel_url(f, html.parent)
                return (f'<video controls preload="metadata" playsinline src="{rel}" data-cerebro-video="{vid}" '
                        f'data-online="https://fast.wistia.net/embed/iframe/{vid}" style="display:block;width:100%;'
                        'max-width:100%;aspect-ratio:16/9;background:#000;border-radius:8px">'
                        + self.tracks_for(f, html.parent) + '</video>' + m.group("open") + ' hidden data-cerebro-hidden="1"' + m.group("attrs"))
            new = self.HREF_RX.sub(link, self.IFRAME_RX.sub(frame, txt))
            new = self.WISTIA_RX.sub(wistia, new)
            new = self.MINE_RX.sub(again, new)
            if new != txt:
                html.write_text(new, "utf-8")
                pages += 1
        STATUS.done()
        log(f"  {len(set(by_id.values()) | set(by_title.values()))} Vimeo / YouTube / Wistia video(s) now play from the "
            f"backup on {pages} page(s) of the offline site")
        return pages

    def zip_contents(self):
        rows, seen = [], set()
        packs = inside = 0
        for it in self.items.values():
            p = it.get("path") or ""
            if it["status"] != "saved" or not p.lower().endswith(".zip") or p in seen:
                continue
            seen.add(p)
            try:
                with zipfile.ZipFile(self.out / p) as z:
                    names = [i for i in z.infolist() if not i.is_dir()]
            except Exception:  # noqa: BLE001
                continue
            packs += 1
            inside += len(names)
            rows += [[p, i.filename, round(i.file_size / 1e6, 3)] for i in names]
        if rows:
            with open(self.out / "ZIP_CONTENTS.csv", "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["zip_pack", "file_inside", "size_MB"])
                w.writerows(rows)
        self.stats["zip_packs"], self.stats["zip_inside"] = packs, inside

    def completeness_check(self):
        waiting = [q[0] for q in self.queue]
        bad_pages = [s for s in self.skipped if s.get("type") == "page" and s["url"] not in self.page_index]
        real = [it for it in self.items.values() if it["status"] != "not-a-file"]

        def by(st):
            return [it for it in real if it["status"] == st]
        saved, failed, listed, protected, skipped = by("saved"), by("failed"), by("listed"), by("protected"), by("skipped")
        broken = sorted({it["path"] for it in saved
                         if not (self.out / it["path"]).exists() or (self.out / it["path"]).stat().st_size == 0})
        no_offline = [] if self.a.no_offline else \
            [p["url"] for p in self.pages if not p.get("same_as") and not self.offline_page_path(p["url"]).exists()]
        cats = self.summary()
        players = {e["embed"] for e in self.embeds if is_player(e["embed"])}
        others = {e["embed"] for e in self.embeds if not is_player(e["embed"])}
        ok = not (waiting or bad_pages or failed or listed or broken or no_offline)
        if ok:
            result = "**RESULT: COMPLETE** - every page and every file on the list has been saved."
        elif listed and (self.limit_hit or self.a.list_only or self.phase != "done"):
            result = ("**RESULT: NOT COMPLETE YET** - " + (
                f"{len(listed)} file(s) wait for your next download allowance ({self.limit_hit}). "
                "Run the same command again after it resets." if self.limit_hit else
                f"{len(listed)} file(s) on the list are not downloaded yet. Run the same command again."))
        else:
            result = ("**RESULT: NOT COMPLETE YET** - run the same command again; it continues and "
                      "retries what is listed below.")
        L = ["# Completeness check", "", result, "",
             "| What | On the list | Saved |", "|---|---:|---:|",
             f"| Pages | {len(self.pages) + len(waiting) + len(bad_pages)} | {len(self.pages)} |"]
        if any(p.get("same_as") for p in self.pages):
            L.append(f"| (of those, other addresses of a page already saved: kept once) | "
                     f"{sum(1 for p in self.pages if p.get('same_as'))} | |")
        for c in CATEGORY_ORDER:
            d = cats.get(c)
            if d and d["listed"]:
                L.append(f"| {c} | {d['listed']} | {d['saved']} |")
        L += ["", "| Also | Count |", "|---|---:|",
              f"| Slides saved (every slide as a picture, plus one PDF per presentation) | "
              f"{sum(p.get('slides', 0) for p in self.pages)} |",
              f"| Download / video buttons pressed while mapping (nothing downloaded) | {self.stats.get('buttons', 0)} |",
              f"| Other clickable items tried while mapping | {self.stats.get('clicks', 0)} |",
              f"| Files inside the ZIP packs (see ZIP_CONTENTS.csv) | {self.stats.get('zip_inside', 0)} "
              f"in {self.stats.get('zip_packs', 0)} pack(s) |",
              f"| Files left out (removed from LIST.csv by you, or tiny images) | {len(skipped)} |",
              f"| Protected videos (only the owner can provide these) | {len(protected)} |",
              f"| Videos streamed from Vimeo / YouTube etc. (listed with links) | {len(players)} |",
              f"| Files and pages on other services (listed with links) | {len(others)} |",
              f"| Outside websites (see outside_websites.csv) | {len(self.outside)} |"]
        if self.a.max_downloads or self.limit_hit:
            L.append(f"| Downloads counted toward your allowance ({self.a.limit_period}) | {self.dl_used}"
                     f"{' of ' + str(self.a.max_downloads) if self.a.max_downloads else ''} |")
        L.append("")

        def section(title, rows):
            if rows:
                L.extend([f"## {title}", ""] + [f"- {r}" for r in rows[:3000]] + [""])
        section("Pages still waiting to be mapped", waiting)
        section("Pages that failed", [f"{s['url']} - {s['why'][:160]}" for s in bad_pages])
        section("Files not downloaded yet" + (" (waiting for your next allowance)" if self.limit_hit else ""),
                [f"{category(it)}: {self.item_name(it)} (on {it.get('page')})" for it in listed])
        section("Files that failed", [f"{self.item_name(it)} (on {it.get('page')}) - {it['why'][:160]}"
                                      for it in failed])
        section("Empty or missing files", broken)
        section("Pages without offline copy", no_offline)
        section("Pages where the button limit was reached (use --max-buttons 300)",
                self.stats.get("cap_pages", []))
        section("Pages where not every clickable item was tried (use --max-explore 300)",
                self.stats.get("explore_cap_pages", []))
        section("Protected videos", [f"{it.get('url')} (on {it.get('page')})" for it in protected])
        (self.out / "COMPLETENESS_CHECK.md").write_text("\n".join(L), "utf-8")
        log("COMPLETENESS: " + ("COMPLETE - nothing missing." if ok else
                                "NOT complete yet - see COMPLETENESS_CHECK.md, then run again."))

    def write_reports(self):
        STATUS.done()
        self.write_checklist(final=True)
        self.todo = self.write_todo()
        self.zip_contents()
        self.write_list(final=True)
        counts = {}
        for it in self.items.values():
            if it["status"] not in ("not-a-file", "skipped") and it.get("page"):
                c = counts.setdefault(it["page"], {})
                c[category(it)] = c.get(category(it), 0) + 1
        kids, roots = {}, []
        for p in self.pages:
            if p.get("same_as"):
                continue
            if p["parent"] and p["parent"] in self.page_index:
                kids.setdefault(p["parent"], []).append(p)
            else:
                roots.append(p)
        lines = ["# Site index", "", f"Website: {self.start}", f"Saved: {time.strftime('%Y-%m-%d %H:%M')}", "",
                 "Open `OPEN WEBSITE OFFLINE.html` to browse the offline copy; `LIST summary.html` "
                 "has all the counts.", "", "## Site structure (by address)", ""]
        for p in sorted((x for x in self.pages if not x.get("same_as")), key=lambda x: x["folder"].lower()):
            depth = max(p["folder"].count(os.sep) - 1, 0)
            rel = quote(p["folder"].replace(os.sep, "/"))
            extra = [f"{n} {k}" for k, n in sorted(counts.get(p["url"], {}).items()) if k != SLIDES_CAT]
            if p.get("slides"):
                extra.append(f"{p['slides']} slides")
            if p.get("tabs"):
                extra.append(f"{p['tabs']} tabs")
            if p.get("has_test"):
                extra.append("test")
            lines.append(f"{'  ' * depth}- [{p['title']}]({rel}/)" + (f" — {', '.join(extra)}" if extra else ""))
        lines += ["", "## Order the pages were found (follows the site's menus)", ""]

        def walk(p, d, seen):
            if p["url"] in seen:
                return
            seen.add(p["url"])
            lines.append(f"{'  ' * d}- {p['title']}  ({p['url']})")
            for c in kids.get(p["url"], []):
                walk(c, d + 1, seen)
        seen = set()
        for r in roots:
            walk(r, 0, seen)
        (self.out / "INDEX.md").write_text("\n".join(lines), "utf-8")

        by_path = {}
        for it in self.items.values():
            if it["status"] == "saved" and it.get("path"):
                by_path.setdefault(it["path"], it)
        with open(self.out / "files_manifest.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["type", "saved_as", "size_MB", "found_on_page", "page_title", "original_link"])
            for path, it in sorted(by_path.items()):
                w.writerow([category(it), path, round((it.get("size") or 0) / 1e6, 2), it.get("page") or "",
                            self.page_index.get(it.get("page") or "", {}).get("title", ""), it.get("url") or ""])
        with open(self.out / "streamed_videos.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["page_title", "page", "video_title", "video_link", "video_id", "save_your_file_as",
                        "in_the_offline_site"])
            have, done = self.streamed_files(), set()
            got = {video_id(it["url"]): it["path"] for it in self.items.values()
                   if it.get("how") == "player" and it["status"] == "saved" and it.get("path")}
            for e in self.embeds:
                pe = self.page_index.get(e["page"], {})
                key = (pe.get("same_as") or e["page"], e["embed"])
                if is_player(e["embed"]) and key not in done:
                    done.add(key)
                    vid = video_id(e["embed"])
                    mine = self.match_streamed(e, have)
                    w.writerow([self.page_index.get(e["page"], {}).get("title", ""), e["page"],
                                e["title"], e["embed"], vid, f"{vid}.mp4" if vid else "",
                                f"yes: {mine.name}" if mine else f"yes: {got[vid]}" if vid in got
                                else "no - online only"])
        with open(self.out / "outside_websites.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["website", "number_of_links", "example_links", "found_on_pages"])
            for d, v in sorted(self.outside.items(), key=lambda kv: -len(kv[1]["links"])):
                w.writerow([d, len(v["links"]), " ".join(v["links"][:3]), " ".join(v["pages"][:3])])
        self.write_not_saved()

    def problems(self):
        """Everything that didn't get saved, by what went wrong."""
        pages_bad = [x for x in self.skipped if x.get("type") == "page" and x["url"] not in self.page_index]
        missing = [x for x in self.skipped if x.get("type") == "missing" and x["url"] not in self.page_index]
        failed = [it for it in self.items.values() if it["status"] == "failed"]
        waiting = [it for it in self.items.values() if it["status"] == "listed"]
        protected = [it for it in self.items.values() if it["status"] == "protected"]
        design = [x for x in self.skipped if x.get("type") == "design" and x["url"] not in self.assets]
        return pages_bad, missing, failed, waiting, protected, design

    def walled_pages(self):
        return [x for x in self.skipped if x.get("type") == "walled" and x["url"] not in self.page_index]

    def write_not_saved(self):
        """NOT_SAVED.md: one short summary first - what was saved, what wasn't and why - then
        the lists, kept short; every single address is in NOT_SAVED.csv."""
        pages_bad, missing, failed, waiting, protected, design = self.problems()
        same = [p for p in self.pages if p.get("same_as")]
        real_pages = len(self.pages) - len(same)
        saved_files = sum(1 for it in self.items.values() if it["status"] == "saved")
        vids = ([e for e in self.embeds if is_player(e["embed"])] if (self.a.no_player_videos or self.a.no_videos)
                else [it for it in self.player_items() if it["status"] != "saved"])
        other = [e for e in self.embeds if not is_player(e["embed"])]
        n = lambda x: f"{x:,}"           # noqa: E731
        rep = ["# What was saved, and what wasn't", "",
               "| | Saved | Not saved |", "|---|---:|---:|",
               f"| Pages | {n(real_pages)} | {n(len(pages_bad))} |",
               f"| Files | {n(saved_files)} | {n(len(failed) + len(waiting) + len(protected))} |", ""]
        notes = []
        if same:
            notes.append(f"- {n(len(same))} address(es) led to a page that was already saved (a redirect, or "
                         "the same page under another address - like one 'Page not found' page behind many "
                         "links): kept once, and links to them open that copy.")
        if missing:
            notes.append(f"- {n(len(missing))} link(s) point at pages the site doesn't have (it answers "
                         "'not found'): nothing to save; offline, those links go to the live site.")
        walled = self.walled_pages()
        if walled:
            notes.append(f"- {n(len(walled))} page(s) ask to sign in although you're signed in - they're probably "
                         "not part of your account (another plan or role, or the site's own admin pages). "
                         "Offline, those links go to the live site. Listed in NOT_SAVED.csv.")
        if NET.drops:
            notes.append(f"- The internet connection dropped {NET.drops} time(s) during the run. Every agent "
                         "waited for it to come back and carried on - nothing was skipped because of it.")
        if design:
            notes.append(f"- {n(len(design))} picture(s) or style file(s) for the look couldn't be fetched; "
                         "offline, those come from the live site when you're online.")
        if vids:
            notes.append(f"- {n(len(vids))} video(s) from Vimeo / YouTube / Wistia couldn't be saved (copy "
                         "protection, or the player refused) - they play online only; see streamed_videos.csv.")
        if other:
            notes.append(f"- {n(len(other))} link(s) to files and pages on other services are kept as links.")
        if self.outside:
            notes.append(f"- {n(len(self.outside))} outside website(s) are linked, not copied - see "
                         "outside_websites.csv.")
        if not (pages_bad or failed or waiting or protected):
            rep += ["**Every page and every file found was saved.**", ""]
        else:
            rep += ["Run the same command again to try what wasn't saved once more - it only does "
                    "what's missing.", ""]
        rep += notes + ([""] if notes else [])

        def section(title, rows, total):
            if not rows:
                return
            rep.extend([f"## {title} ({n(total)})", ""] + [f"- {r}" for r in rows[:100]])
            if total > 100:
                rep.append(f"- ... and {n(total - 100)} more in NOT_SAVED.csv")
            rep.append("")
        section("Pages that couldn't be opened", [f"{x['url']} - {plain_error(x.get('why', ''))}"
                                                  + (f" (tried {x['tries'] * 4} times)" if x.get("tries") else "")
                                                  for x in pages_bad], len(pages_bad))
        section("Files that couldn't be saved", [f"{self.item_name(it)} - {(it.get('why') or '')[:160]}"
                                                 f"  \n  {it.get('url') or 'button on ' + str(it.get('page'))}"
                                                 for it in failed], len(failed))
        section("Files waiting for the next run" + (" (download allowance)" if self.limit_hit else ""),
                [f"{self.item_name(it)} ({it.get('url') or 'button'})" for it in waiting], len(waiting))
        held = self.stats.get("held") or []
        section("Buttons that wanted to send something to the site (stopped, so nothing on your account changed)",
                [f"'{label}' on {pg}" for pg, label, _ in held], len(held))
        section("Protected videos (only the site's owner can provide these)",
                [f"{it.get('url')} (on {it.get('page')})" for it in protected], len(protected))
        (self.out / "NOT_SAVED.md").write_text("\n".join(rep), "utf-8")
        with open(self.out / "NOT_SAVED.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["what", "address", "found_on_page", "reason", "tries"])
            for x in pages_bad:
                w.writerow(["page", x["url"], x.get("page", ""), x.get("why", ""), (x.get("tries") or 1) * 4])
            for x in missing:
                w.writerow(["page not on the site", x["url"], x.get("page", ""), x.get("why", ""), 1])
            for x in self.walled_pages():
                w.writerow(["page not open to your account", x["url"], x.get("page", ""), x.get("why", ""), 1])
            for it in failed + protected:
                w.writerow(["file", it.get("url") or "", it.get("page") or "", it.get("why", ""), it.get("tries", 0)])
            for it in waiting:
                w.writerow(["file (waiting)", it.get("url") or "", it.get("page") or "", it.get("why", ""),
                            it.get("tries", 0)])
            for x in design:
                w.writerow(["design file", x["url"], x.get("page", ""), x.get("why", ""), 1])
            for p_ in same:
                w.writerow(["same page as another", p_["url"], p_.get("parent") or "", "kept once: " + p_["same_as"], 0])

    # ---------- main ----------
    def open_browser(self, pw, headless, state=None, ua=None):
        """A browser with everything the agent listens to. Returns (browser, context, page)."""
        own = {"executable_path": os.environ["CEREBRO_BROWSER"]} if os.environ.get("CEREBRO_BROWSER") else {}
        keep = self.tmp_dir / "browser"                  # the browser's downloads: on the website's drive, not
        keep.mkdir(parents=True, exist_ok=True)          # the system drive. Its cache can hold the login, so
        self.private_tmp.mkdir(parents=True, exist_ok=True)      # that is in the private folder, and kept small
        try:
            os.chmod(self.private_tmp, 0o700)
        except OSError:
            pass
        browser = pw.chromium.launch(
            headless=headless, downloads_path=str(keep / "downloads"),
            args=["--mute-audio", "--autoplay-policy=no-user-gesture-required",
                  f"--disk-cache-dir={self.private_tmp / 'browser'}", "--disk-cache-size=268435456", "--media-cache-size=268435456",
                                     # a hidden or covered window works at full speed
                                     "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
                                     "--disable-backgrounding-occluded-windows"],
            handle_sigint=False, **own)   # Ctrl+C: the program finishes its reports, then closes the browser
        ctx_args = {"viewport": {"width": 1400, "height": 900}, "accept_downloads": True}
        if state:
            ctx_args["storage_state"] = state
        if ua:
            ctx_args["user_agent"] = ua
        ctx = browser.new_context(**ctx_args)
        page = ctx.new_page()
        self.user_agent = page.evaluate("navigator.userAgent")
        if headless and "HeadlessChrome" in self.user_agent:
            ctx.close()                         # look like the normal browser: some sites turn hidden ones away
            ctx_args["user_agent"] = self.user_agent.replace("HeadlessChrome", "Chrome")
            ctx = browser.new_context(**ctx_args)
            page = ctx.new_page()
            self.user_agent = ctx_args["user_agent"]
        ctx.add_init_script("window.print = function () {};")   # no print dialogs
        ctx.add_init_script(QUIET_LEAVE_JS)                     # nothing sent as a page is left
        if not getattr(self.a, "keep_trackers", False):         # analytics, ads, chat widgets: never
            def no_tracker(route):                              # part of the site's content
                try:
                    route.abort()
                except Exception:  # noqa: BLE001
                    pass
            ctx.route(TRACKER_URL, no_tracker)

        def on_dialog(d):
            msg = d.message or ""
            self.dialog_msgs.append(msg)
            try:
                if d.type == "beforeunload":
                    d.accept()
                elif (d.type == "confirm" and re.search(r"download", msg, re.I)
                      and (self.gate_take or not NEVER_PRESS.search(msg)) and not
                      re.search(r"delete|remove|cancel|purchase|\bpay|\bbuy|subscribe|upgrade", msg, re.I)):
                    d.accept()                      # "Download this resource?"
                else:
                    d.dismiss()
            except Exception:  # noqa: BLE001
                pass

        def on_page(p):
            if p is page or getattr(p, "_sg", False):
                return
            p._sg = True
            self.watch_net(p)
            p.on("dialog", on_dialog)
            p.on("response", lambda r: self.responses.append(r))
            p.on("request", self.note_own_post)
            p.on("download", lambda d: self.pending_dl.append(d))
        page._sg = True
        self.watch_net(page)
        page.on("response", lambda r: self.responses.append(r))
        page.on("request", self.note_own_post)
        page.on("download", lambda d: self.pending_dl.append(d))
        page.on("dialog", on_dialog)
        ctx.on("page", on_page)
        return browser, ctx, page

    def wait_for_allowance(self):
        """The download limit is used up: wait until it resets, then carry on (True), or
        False when waiting makes no sense."""
        import datetime as dt
        if self.allowance_back():                   # the new day started while the last files came in
            log("A fresh allowance has started: carrying on with the downloads.")
            return True
        reason = str(self.limit_hit or "")
        now = dt.datetime.now()
        if reason.startswith("the site"):
            nxt = now + dt.timedelta(hours=1)       # the site's own counter: try again every hour
        elif self.a.limit_period == "day":
            nxt = (now + dt.timedelta(days=1)).replace(hour=0, minute=10, second=0, microsecond=0)
        elif self.a.limit_period == "week":
            nxt = (now + dt.timedelta(days=7 - now.weekday())).replace(hour=0, minute=10, second=0, microsecond=0)
        elif self.a.limit_period == "month":
            nxt = (now.replace(day=28) + dt.timedelta(days=4)).replace(day=1, hour=0, minute=10, second=0,
                                                                       microsecond=0)
        else:
            return False
        wait = (nxt - now).total_seconds()
        left_n = sum(1 for it in self.items.values() if it["status"] in ("listed", "failed") and it.get("tries", 0) < 3)
        log(f"{left_n} file(s) still to get. Waiting for the download limit to reset: carrying on at "
            f"{nxt.strftime('%H:%M')} (in {how_long(wait)}). Leave the computer on; press Ctrl+C to stop instead.")
        self.save_state()
        self.write_checklist(final=True)
        end = time.time() + wait
        while time.time() < end:
            if LOOK.on:
                STATUS.show(f"  {LOOK.paint(chr(0x25cf), WAIT)} Waiting for the download limit to reset"
                            f"{LOOK.paint('   carrying on in ' + how_long(end - time.time()), dim=True)}")
            else:
                STATUS.show(f"WAITING for the download limit to reset - carrying on in {how_long(end - time.time())}")
            time.sleep(min(30.0, max(1.0, end - time.time())))
        STATUS.done()
        with self.lock:
            self.new_period()
            self.limit_hit = None
        log("Carrying on with the downloads.")
        return True

    def run(self):
        with sync_playwright() as pw:
            resuming = self.session_file.exists() and not self.a.restart and bool(self.pages or self.items)
            need_login = not resuming or self.a.relogin
            hide = bool(getattr(self.a, "hide_browser", False)) and not self.a.headless
            self.hidden_by_choice = hide
            if (not need_login and self.a.auto_login and not (os.environ.get("SITE_PASS") or CREDS.get("pw"))
                    and sys.stdin and sys.stdin.isatty()):
                self.ask_credentials()
            browser, ctx, page = self.open_browser(
                pw, self.a.headless or (hide and not need_login), str(self.session_file) if resuming else None)
            if need_login:
                self.login(page)
                if hide:                            # signed in: from now on, hidden
                    self.save_session(ctx)
                    ua = self.user_agent
                    try:
                        browser.close()
                    except Exception:  # noqa: BLE001
                        pass
                    log("Signed in. The browser now works hidden, so it keeps going when you close the "
                        "Remote Desktop window or the screen goes off. Progress: the bars here, and CHECKLIST.html.")
                    browser, ctx, page = self.open_browser(pw, True, str(self.session_file), ua)
            elif hide:
                log("Working with a hidden browser, signed in from last time.")
            if getattr(self.a, "add", None):
                self.add_extra()                     # pages and files given by hand
            if self.pages:
                self.decks_catch_up()                # presentations on saved pages, not listed yet
            if getattr(self.a, "redo_slides", False):
                self.redo_slides()
            if self.queue and self.phase != "map":
                self.phase = "map"                   # pages still waiting: map them first
            if self.phase == "done" and any(it["status"] in ("listed", "failed") and it.get("tries", 0) < 3
                                            and self.in_this_run(it) for it in self.items.values()):
                self.phase = "download"
            try:
                for _ in range(4):
                    if self.phase == "map":
                        self.map_phase(page, ctx)
                    if self.phase == "list":
                        self.list_phase()
                    if self.phase == "download" and not self.a.list_only:
                        self.download_phase(page, ctx)
                        while getattr(self.a, "keep_going", False) and self.limit_hit and self.phase != "done":
                            if not self.wait_for_allowance():
                                break
                            self.download_phase(page, ctx)
                    if not (self.flags.pop("late_pages", False) and self.queue) or self.a.list_only:
                        if self.phase in ("download", "done") and not self.a.list_only and not self.limit_hit \
                                and not getattr(self.a, "slides_only", False):
                            self.download_streams(page, ctx)    # all streamed videos together, at the end
                            self.download_players()     # Vimeo, YouTube, Wistia: also on a later run
                            while getattr(self.a, "keep_going", False) and self.limit_hit and self.videos_left():
                                if not self.wait_for_allowance():
                                    break
                                self.download_streams(page, ctx)
                                self.download_players()
                            if self.phase == "download" and not self.limit_hit and not any(
                                    it["status"] in ("listed", "failed") and it.get("tries", 0) < 3
                                    for it in self.items.values()):
                                self.phase = "done"
                        break
                    log(f"{len(self.queue)} link(s) that looked like files were pages - mapping those too.")
                    self.phase = "map"
                self.redo_over()
            except KeyboardInterrupt:
                self.stopped = True
                log("Stopped. Run the same command again to continue where it left off.")
            except SignInAgain:
                self.signing_in_again = True            # back in a moment: the last step waits
                raise
            finally:
                try:
                    self.save_state()
                    try:
                        self.save_session(ctx)
                    except Exception:  # noqa: BLE001
                        pass
                    try:                                # the last step needs no browser: no idle,
                        browser.close()                 # blank window while it works
                    except Exception:  # noqa: BLE001
                        pass
                    if getattr(self, "signing_in_again", False):
                        log("Progress saved - it carries on from here once you're signed in again.")
                    else:
                        if not self.a.no_offline:
                            log("STEP 4 of 4 - CHECK: linking the offline copy to the saved files.")
                            self.link_up()
                            self.relink_offline()
                            self.attach_streamed()
                            self.write_launchers()
                        self.check_status("Writing the checklist and the reports")
                        self.write_reports()
                        self.completeness_check()
                        STATUS.done()
                    self.save_state()
                except KeyboardInterrupt:
                    pass
                except Exception as e:  # noqa: BLE001
                    log(f"(problem writing the reports: {e})")
                shutil.rmtree(self.tmp_dir, ignore_errors=True)
                try:
                    browser.close()
                except Exception:  # noqa: BLE001
                    pass
                shutil.rmtree(self.private_tmp, ignore_errors=True)
        saved = {it["path"]: it for it in self.items.values() if it["status"] == "saved" and it.get("path")}
        total = sum(it.get("size") or 0 for it in saved.values()) / 1e9
        wanted = [it for it in self.items.values() if it["status"] not in ("skipped", "not-a-file")]
        done_n = sum(1 for it in wanted if it["status"] == "saved")
        left = sum(1 for it in wanted if it["status"] in ("listed", "failed"))
        pages_bad = self.problems()[0]
        lines = [f"ALL OF IT {progress_bar(done_n, len(wanted))}  {done_n} of {len(wanted)} files saved"
                 + (f" · {left} still to get (run again)" if left else "")
                 + (f" · {len(pages_bad)} page(s) not saved (see NOT_SAVED.md)" if pages_bad else ""),
                 f"Pages: {self.saved_pages()} · files saved: {len(saved)} ({total:.2f} GB) · "
                 f"everything is in: {self.out}",
                 f"Checklist of every page and file: {self.out / 'CHECKLIST.html'}"]
        todo = getattr(self, "todo", None) or []
        if todo:
            lines.append(f"TO DO BY HAND: {len(todo)} thing(s) the agent couldn't do - links in "
                         f"'{self.out / 'TO DO BY HAND.html'}':")
            lines += [f"  {n}. {kind}: {name[:70]} - {link}"
                      for n, (kind, link, name, what, why) in enumerate(todo[:10], 1)]
            if len(todo) > 10:
                lines.append(f"  ... and {len(todo) - 10} more in the file.")
        for line in lines:
            log(line, screen=not LOOK.on)
        if LOOK.on:
            self.show_card(done_n, len(wanted), left, total, todo)
        if not getattr(self, "stopped", False):
            DONE.update(out=self.out, session=self.session_file, state_dir=self.state_dir,
                        complete=not left and not self.queue)
        self.upload()

    def show_card(self, done_n, wanted, left, gb, todo):
        """The end, in the window: what was saved, what is left, and where it all is."""
        stopped = getattr(self, "stopped", False)
        title, col = (("Paused", WAIT) if stopped else ("Finished for now", WAIT) if left
                      else ("Finished", GOOD))
        size = ("" if not done_n else "under 1 MB" if gb < 0.001 else f"{gb * 1000:.0f} MB" if gb < 1
                else f"{gb:.2f} GB")
        rows = [("Pages", f"{self.saved_pages():,}"),
                ("Files saved", f"{done_n:,} of {wanted:,}" + (LOOK.paint(f"   {size}", dim=True) if size else ""))]
        if left:
            rows.append(("Still to get", f"{left:,}" + LOOK.paint("   run it again to carry on", dim=True)))
        if todo:
            rows.append(("To do by hand", f"{len(todo):,}" + LOOK.paint("   see TO DO BY HAND.html", dim=True)))
        pages_bad = self.problems()[0]
        if pages_bad:
            rows.append(("Pages not saved", f"{len(pages_bad):,}" + LOOK.paint("   see NOT_SAVED.md", dim=True)))
        rows += [("", ""), ("Saved in", str(self.out))]
        if (self.out / "OPEN WEBSITE OFFLINE.html").exists():
            rows.append(("Open it", "OPEN WEBSITE OFFLINE.html"))
        rows.append(("Checklist", "CHECKLIST.html"))
        card = LOOK.card(title, col, rows, [f"{kind}: {name[:70]}" for kind, link, name, what, why in todo[:5]])
        card[3:3] = ["    " + LOOK.bar(done_n, max(wanted, 1), 36, GOOD if not left else WAIT)
                     + f"  {int(100 * done_n / wanted) if wanted else 100}%", ""]
        for t in card[:-1]:
            print(t)

    def upload(self):
        if self.a.rclone:
            rc = shutil.which("rclone")
            if not rc:
                log("rclone is not installed - skipping upload (see README).")
                return
            log(f"Uploading to Google Drive ({self.a.rclone}) ...")
            subprocess.run([rc, "copy", str(self.out), self.a.rclone, "--progress",
                            "--exclude", "_agent_state/**"])
            log("Upload finished.")


def _per_agent(name):
    return property(lambda self: getattr(self._w, name), lambda self, v: setattr(self._w, name, v))


for _name in ("responses", "harvested", "page_rows", "page_seen", "page_src_saved", "drop", "click_mark",
              "pending_dl", "dialog_msgs", "intercepted", "guard_page", "guard_strict", "current_page", "hls_children", "gate_ctx",
              "gate_after", "gate_look", "gate_take", "gate_held", "gate_said", "own_posts", "gate_signing"):
    setattr(Grabber, _name, _per_agent(_name))


ANSWERS_FILE = "my_answers.json"
DONE = {}                 # filled in when a run gets to the end (not stopped): where it saved


def _clean(text):
    """What was typed, without spaces or quotes around it (Explorer's 'Copy as path' adds quotes)."""
    return (text or "").strip().strip('"').strip("'").strip()


def _ask(prompt):
    try:
        return input(prompt)
    except EOFError:
        return ""


def suggest_folder():
    """A good place to save: the Google Drive folder if there is one."""
    home = Path.home()
    if os.name == "nt":
        for letter in "GHIJKLMNOPQRSTUVWXYZDEF":
            d = Path(f"{letter}:/My Drive")
            try:
                if d.is_dir():
                    return str(d / "SiteBackup")
            except OSError:
                continue
    for d in sorted((home / "Library" / "CloudStorage").glob("GoogleDrive-*/My Drive")) + \
            [home / "Google Drive" / "My Drive", home / "My Drive"]:
        try:
            if d.is_dir():
                return str(d / "SiteBackup")
        except OSError:
            continue
    docs = home / "Documents"
    return str((docs if docs.is_dir() else home) / "SiteBackup")


def _say(text):
    """A short answer to what was typed: try again, can't save there ..."""
    return LOOK.say(text) if LOOK.on else "   " + text


def ask_url(prompt, required, default=None):
    while True:
        extra = f" [just Enter = {default}]" if default else ""
        q = (LOOK.ask(prompt, f"Press Enter for {default}" if default else "") if LOOK.on
             else prompt + extra + "\n   > ")
        a = _clean(_ask(q))
        if not a:
            if default:
                return default
            if not required:
                return ""
            print(_say("Please type the website address."))
            continue
        if not re.match(r"^https?://", a, re.I):
            a = "https://" + a.lstrip("/")
        host = urlparse(a).netloc
        if host and ("." in host or host.split(":")[0] in ("localhost", "127.0.0.1")):
            return a
        print(_say("That doesn't look like a website address. It should look like "
                   "https://www.yoursite.com/dashboard - try again."))


def ask_folder(prompt, default):
    while True:
        q = LOOK.ask(prompt, f"Press Enter for {default}") if LOOK.on else f"{prompt}\n   [just Enter = {default}]\n   > "
        a = _clean(_ask(q)) or default
        p = Path(os.path.expandvars(os.path.expanduser(a)))
        try:
            p.mkdir(parents=True, exist_ok=True)
            t = p / ".write-test"
            t.write_text("ok", "utf-8")
            t.unlink()
            return str(p)
        except OSError as e:
            print(_say(f"Can't save in that folder ({e.strerror or e})."))
            if os.name == "nt" and re.match(r"^[A-Za-z]:", a):
                print(_say("If it's your Google Drive: check Google Drive for desktop is running, and open "
                           "'This PC' to see which letter your Drive has."))
            print(_say("Try again."))


def ask_number(prompt, default=0):
    while True:
        extra = f" [just Enter = {default or 'no limit'}]"
        q = (LOOK.ask(prompt, f"Type a number - press Enter for {default or 'no limit'}") if LOOK.on
             else prompt + extra + "\n   > ")
        a = _clean(_ask(q))
        if not a:
            return int(default or 0)
        a = re.sub(r"\D+$", "", a.replace(",", ""))       # "20 files" -> 20
        if a.isdigit():
            return int(a)
        print(_say("Please type just a number, like 20 - or press Enter if there is no limit."))


def ask_agents(prompt, default):
    """1 to 12; Enter keeps the default."""
    while True:
        n = ask_number(prompt, default)
        if 1 <= n <= 12:
            return n
        print(_say("Please type a number from 1 to 12."))


def ask_yes_no(prompt, default=False):
    while True:
        q = (LOOK.ask(prompt, f"Type y or n - press Enter for {'yes' if default else 'no'}") if LOOK.on
             else prompt + f" [just Enter = {'y' if default else 'n'}]\n   > ")
        a = _clean(_ask(q)).lower()
        if not a:
            return default
        if a in ("y", "yes", "ha", "haan"):
            return True
        if a in ("n", "no", "nahi"):
            return False
        print(_say("Please type y or n."))


def show_answers(a, title=""):
    rows = [("Website", a.get("url")),
            ("Login page", a.get("login_url") or "(same website)"),
            ("Save to", a.get("out")),
            ("Download limit", str(a["max_downloads"]) + " files a day" if a.get("max_downloads") else "no limit"),
            ("Stop after the list", "yes" if a.get("review") else "no"),
            ("Hidden browser", "yes, after you log in" if a.get("hide_browser", True) else "no"),
            ("Wait for the limit", "yes, and carry on by itself" if a.get("keep_going", True) else "no"),
            ("Agents at once", str(a.get("agents") or default_agents()))]
    if LOOK.on:
        for t in LOOK.card(title or "Your answers", TRACTS[2], rows)[:-1]:
            print(t)
        return
    if title:
        print(title + ":")
    for k, v in rows:
        print(f"   {k + ':':<22}{v}")


def ask_questions(args):
    """Started with no website address (double-click): ask in plain words, check every
    answer, and remember the answers for next time. The password is never kept."""
    memo = Path(__file__).resolve().with_name(ANSWERS_FILE)
    old = {}
    try:
        old = json.loads(memo.read_text("utf-8"))
    except (OSError, ValueError):
        old = {}
    line = "=" * 70
    if LOOK.on:
        LOOK.banner([LOOK.paint("Makes a copy of your website that works without internet.", dim=True)])
    else:
        print(line)
        print("  CEREBRO - makes a copy of your website that works without internet")
        print(line)
    if old.get("url") and old.get("out"):
        show_answers(old, "Your answers from last time")
        if not ask_yes_no("Use them again? (Type n to change them)" if LOOK.on else "Use them again? (n = change them)",
                          default=True):
            old_defaults = old
        else:
            ans = old
            old_defaults = None
    else:
        old_defaults = {}
    if old_defaults is not None:
        if not LOOK.on:
            print()
        ans = {}
        ans["url"] = ask_url("1. Website address - the page you see after you log in, for example "
                             "https://www.yoursite.com/dashboard", True, old_defaults.get("url"))
        ans["login_url"] = ask_url("2. Login page address - just press Enter if it's on the same website",
                                   False, old_defaults.get("login_url") or None)
        ans["out"] = ask_folder("3. Folder to save everything in (inside your Google Drive is best)",
                                old_defaults.get("out") or suggest_folder())
        ans["max_downloads"] = ask_number("4. Download limit - how many files may you download per day?"
                                          " Type a number", old_defaults.get("max_downloads", 0))
        ans["review"] = ask_yes_no("5. Stop after making the list, so you can check it before downloading?"
                                   " Type y or n", bool(old_defaults.get("review", False)))
        ans["hide_browser"] = ask_yes_no("6. Hide the browser after you log in? Best for Remote Desktop and for "
                                         "running all night: it keeps working when you close the Remote Desktop "
                                         "window. Type y or n", bool(old_defaults.get("hide_browser", True)))
        ans["keep_going"] = ask_yes_no("7. When the download limit is used up, wait for it to reset and carry on "
                                       "by itself? (the computer must stay on) Type y or n",
                                       bool(old_defaults.get("keep_going", True)))
        ans["agents"] = ask_agents("8. How many agents should work at the same time? Each one is a hidden "
                                   "browser: more is faster, but needs a stronger computer. Type a number "
                                   "from 1 to 12", old_defaults.get("agents") or default_agents())
        try:
            memo.write_text(json.dumps(ans, indent=1), "utf-8")
        except OSError:
            pass
    else:
        try:                                   # it may have been made on another computer
            Path(ans["out"]).mkdir(parents=True, exist_ok=True)
        except OSError as e:
            print(_say(f"Can't save in {ans['out']} ({e.strerror or e})."))
            ans["out"] = ask_folder("Folder to save everything in", suggest_folder())
            try:
                memo.write_text(json.dumps(ans, indent=1), "utf-8")
            except OSError:
                pass
    if not LOOK.on:
        print()
    show_answers(ans, "Starting with")
    if LOOK.on:
        print("\n    " + LOOK.paint("Next it asks for your username and password (the password stays hidden "
                                    "as you type).", dim=True) + "\n")
    else:
        print("Next it asks for your username and password (the password stays hidden as you type).")
        print(line)
    args.url = ans["url"]
    args.login_url = ans.get("login_url") or None
    args.out = ans["out"]
    args.max_downloads = int(ans.get("max_downloads") or 0)
    args.review = bool(ans.get("review"))
    args.hide_browser = bool(ans.get("hide_browser", True))
    args.keep_going = bool(ans.get("keep_going", True))
    args.agents = args.agents or int(ans.get("agents") or 0)
    args.auto_login = True


def offer_to_open(out):
    """The copy is ready: open it with one key."""
    target = next((p for p in (out / "OPEN WEBSITE OFFLINE.html", out / "CHECKLIST.html") if p.exists()), None)
    if target is None:
        return
    what = "the offline copy of the website" if target.name.startswith("OPEN") else "the checklist"
    try:
        if ask_yes_no(f"Open {what} now?", default=True):
            import webbrowser
            webbrowser.open(target.as_uri())
    except (KeyboardInterrupt, EOFError):
        pass


def offer_to_forget(args):
    """At the end of a finished run: delete the login (the site's cookies) from this computer,
    and CEREBRO's working files for this copy, if you want - your choice each time."""
    sess = DONE.get("session")
    talk = sys.stdin.isatty() and not args.keep_login
    if sess and Path(sess).exists() and not args.keep_login:
        if args.forget_login or (talk and ask_yes_no(
                "Delete your login from this computer now (the cookies that keep CEREBRO signed in)? "
                "You'd sign in again next time. Type y or n", default=bool(DONE.get("complete")))):
            try:
                Path(sess).unlink()
                print(_say("Your login is deleted from this computer."))
            except OSError as e:
                print(_say(f"Couldn't delete the login ({e.strerror or e})."))
    state = DONE.get("state_dir")
    if talk and state and Path(state).exists() and DONE.get("complete") and ask_yes_no(
            "Also delete CEREBRO's working files for this copy (its progress notes and log)? The copy "
            "itself stays. Keep them if you'll update the copy later: then only new things are fetched. "
            "Type y or n", default=False):
        global LOG_FILE
        LOG_FILE = None
        shutil.rmtree(state, ignore_errors=True)
        print(_say("Done: only the copy itself is left in the folder."))


def wait_to_close(asked):
    """Started by double-clicking the program itself: keep the window open to read it."""
    if asked and not os.environ.get("CEREBRO_STARTER"):
        try:
            input("\n    " + LOOK.paint("\u203a", TRACTS[2], bold=True) + " Press Enter to close this window "
                  if LOOK.on else "\nPress Enter to close this window...")
        except (EOFError, KeyboardInterrupt):
            pass


def main():
    ap = argparse.ArgumentParser(
        description="Make a complete offline copy of a website you can log into: several agents "
                    "map it side by side, list everything, and download it at your connection's full speed.")
    ap.add_argument("url", nargs="?", help="Start page, e.g. https://example.com/dashboard "
                    "(leave it out and it asks its questions)")
    ap.add_argument("--out", default="SiteBackup",
                    help="Where to save. Point it inside your Google Drive folder, "
                         "e.g. 'G:/My Drive/SiteBackup'.")
    ap.add_argument("--login-url", help="Login page, if different from the start page")
    ap.add_argument("--auto-login", action="store_true",
                    help="Type the username/password in for you. It asks for them here "
                         "(password hidden) or reads SITE_USER / SITE_PASS.")
    ap.add_argument("--hide-browser", action="store_true",
                    help="After you sign in, work with a hidden browser (best for Remote Desktop and overnight)")
    ap.add_argument("--keep-going", action="store_true",
                    help="When the download limit is used up, wait for it to reset and carry on by itself")
    ap.add_argument("--review", action="store_true",
                    help="Stop after making the list, so you can check it before downloading")
    ap.add_argument("--list-only", action="store_true",
                    help="Only map the site and make the list (download later)")
    ap.add_argument("--max-downloads", type=int, default=0,
                    help="Your download allowance: the most files to download per --limit-period "
                         "(0 = the site has no limit). The rest wait for the next run.")
    ap.add_argument("--limit-period", choices=["day", "week", "month", "run"], default="day",
                    help="How often your allowance resets (default: day)")
    ap.add_argument("--agents", type=int, default=0,
                    help="How many agents (browsers) work side by side. More is faster but needs a "
                         "stronger computer. Default: about one for every two processor cores (2-6)")
    ap.add_argument("--downloads", type=int, default=6,
                    help="How many files download at the same time (default 6: fills most connections)")
    ap.add_argument("--download-delay", type=float, default=0.0,
                    help="Seconds each download lane waits after a file (default 0 - full speed)")
    ap.add_argument("--forget-login", action="store_true",
                    help="At the end, delete the saved login from this computer without asking")
    ap.add_argument("--keep-login", action="store_true",
                    help="At the end, keep the saved login without asking (for the next run)")
    ap.add_argument("--no-early", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--video-quality", default="1080", metavar="HEIGHT",
                    help="Highest video quality to save: 720, 1080 (the default: smaller files, faster), 1440, "
                         "2160, or best for the highest the owner made available (up to 4K / 8K)")
    ap.add_argument("--no-player-videos", action="store_true",
                    help="Don't save videos that play from Vimeo, YouTube and the like (they stay as links)")
    ap.add_argument("--add-videos", action="store_true",
                    help="Only put the video files from Files/Videos/Streamed videos into the offline site "
                         "(no browser, no sign-in). Give --out with your backup folder")
    ap.add_argument("--no-scout", action="store_true",
                    help="Don't read the pages' source code ahead of the browsers")
    ap.add_argument("--scouts", type=int, default=4, help="Pages whose source is read at the same time (default 4)")
    ap.add_argument("--keep-trackers", action="store_true",
                    help="Let pages load their analytics, ads and chat widgets (left out by default: faster)")
    ap.add_argument("--rclone", help="After finishing, upload with rclone, e.g. gdrive:SiteBackup")
    ap.add_argument("--only-under", help="Only pages whose address starts with this, e.g. /courses/")
    ap.add_argument("--also-host", action="append",
                    help="Extra domain to treat as part of the site (repeatable)")
    ap.add_argument("--skip", help="Regex of addresses to leave out")
    ap.add_argument("--max-pages", type=int, default=0, help="0 = no limit (default)")
    ap.add_argument("--max-depth", type=int, default=None)
    ap.add_argument("--delay", type=float, default=0.0,
                    help="Extra seconds to wait on each page while mapping (default 0: it waits until "
                         "the page has loaded)")
    ap.add_argument("--workers", type=int, default=8, help="Design files fetched at the same time, per agent")
    ap.add_argument("--max-expand", type=int, default=150,
                    help="Max accordions / 'show more' sections opened per page")
    ap.add_argument("--max-load-more", type=int, default=100,
                    help="Max presses of 'Load more' per page")
    ap.add_argument("--max-buttons", type=int, default=150,
                    help="Max download/video buttons pressed per page while mapping")
    ap.add_argument("--max-explore", type=int, default=80,
                    help="Max other clickable items (cards, 'Read more' buttons) tried per page")
    ap.add_argument("--max-slides", type=int, default=300, help="Max slides per presentation")
    ap.add_argument("--max-hotspots", type=int, default=10,
                    help="Most interactive elements opened per slide")
    ap.add_argument("--no-hotspots", action="store_true",
                    help="Don't open the interactive elements on slides")
    ap.add_argument("--slide-wait", type=int, default=900,
                    help="Milliseconds to wait after moving to the next slide")
    ap.add_argument("--min-image-bytes", type=int, default=0,
                    help="Skip images smaller than this (e.g. 3000 to drop tiny icons)")
    ap.add_argument("--max-path", type=int, default=0, help=argparse.SUPPRESS)
    ap.add_argument("--no-images", action="store_true")
    ap.add_argument("--no-videos", action="store_true")
    ap.add_argument("--no-screenshots", action="store_true")
    ap.add_argument("--no-offline", action="store_true",
                    help="Don't build the clickable offline copy of the website")
    ap.add_argument("--no-buttons", action="store_true", help="Don't press download / video buttons")
    ap.add_argument("--no-explore", action="store_true",
                    help="Don't try cards / 'Read more' buttons that aren't links")
    ap.add_argument("--no-tabs", action="store_true", help="Don't open tabs on pages")
    ap.add_argument("--no-slides", action="store_true", help="Don't save presentations")
    ap.add_argument("--add", action="append", default=[], metavar="ADDRESS_OR_FILE",
                    help="More to save on a run: a page or file address, or a file of addresses (a .txt or "
                         ".csv, or an Excel list such as a missing-files list). Pages are visited and saved "
                         "like the others, files are saved; what is saved already is skipped. Can be given more than once")
    ap.add_argument("--slides-only", action="store_true",
                    help="Step 3 does only the presentations (slide decks, presentation mode) - on a folder "
                         "made before, nothing else is fetched again; the offline pages then show them")
    ap.add_argument("--redo-slides", action="store_true",
                    help="Save every presentation again from the start, with what this version does (the "
                         "copy saved before stays until the new one is in)")
    ap.add_argument("--site-agent", default="auto",
                    help="Which site's own agent to use: auto (by the address), kapow, or none")
    ap.add_argument("--no-site-agent", action="store_true",
                    help="Don't use what CEREBRO knows about this particular site (e.g. Kapow)")
    ap.add_argument("--live-parts", action="store_true",
                    help="On any site: record tabs, slide-down sections, sliders and video buttons so they "
                         "work in the offline copy (on by itself for sites CEREBRO knows)")
    ap.add_argument("--no-live-parts", action="store_true",
                    help="Don't record tabs, slide-down sections, sliders and video buttons")
    ap.add_argument("--live-budget", type=int, default=150,
                    help="Most seconds spent recording one page's tabs, sections and sliders")
    ap.add_argument("--no-sitemap", action="store_true", help="Don't read the site's sitemap")
    ap.add_argument("--no-source", action="store_true",
                    help="Don't save page source / background data (Inspect > Network)")
    ap.add_argument("--headless", action="store_true",
                    help="Hide the browser window (only after a first run that saved the login)")
    ap.add_argument("--restart", action="store_true", help="Ignore saved progress, start over")
    ap.add_argument("--relogin", action="store_true", help="Log in again when resuming")
    args = ap.parse_args()
    STOP.install()
    if args.add_videos:
        add_videos_only(args)
        return
    asked = not args.url
    if asked:
        try:
            ask_questions(args)
        except KeyboardInterrupt:
            print("\nStopped.")
            return
    if LOOK.on and not asked:
        LOOK.banner([LOOK.paint("Website  ", dim=True) + str(args.url),
                     LOOK.paint("Save to  ", dim=True) + str(Path(args.out).expanduser().resolve())])
    set_log_file(Path(args.out) / "_agent_state" / "log.txt")
    log(f"CEREBRO started: {args.url} -> {args.out}", screen=not LOOK.on)
    if keep_awake():
        log("The computer won't go to sleep while the agent works.")
    try:
        run_with_retries(args)
        if asked and DONE.get("out") and LOOK.on and sys.stdin.isatty():
            offer_to_open(DONE["out"])
        if DONE.get("out"):
            offer_to_forget(args)
    finally:
        STATUS.done()
        wait_to_close(asked)


def add_videos_only(args):
    """Put your own copies of streamed videos into an existing offline site - nothing else."""
    out = Path(args.out).expanduser().resolve()
    while not (out / "_agent_state" / "progress.json").exists():
        if not sys.stdin.isatty():
            sys.exit(f"No CEREBRO copy in {out}. Give the backup folder with --out.")
        given = input(_say("Drag your backup folder (the one with OPEN WEBSITE OFFLINE.html) here and press Enter: "))
        out = Path(given.strip().strip('"').strip("'")).expanduser().resolve()
    s = json.loads((out / "_agent_state" / "progress.json").read_text("utf-8"))
    args.out = str(out)
    args.url = args.url or s.get("start_url") or (s.get("pages") or [{}])[0].get("url")
    if not args.url:
        sys.exit("This copy doesn't say which website it is - run CEREBRO normally once.")
    set_log_file(out / "_agent_state" / "log.txt")
    g = Grabber(args)
    n = g.attach_streamed()
    g.write_reports()
    print(_say(f"Done: {n} page(s) now play your video files. Open 'OPEN WEBSITE OFFLINE.html' to see them."
               if n else "Nothing changed - see the line above."))
    wait_to_close(True)


def run_with_retries(args):
    """Run; after an error, carry on by itself from where it stopped (up to 5 times in a row
    without getting further)."""
    fails = 0
    while True:
        g, before = None, None
        try:
            g = Grabber(args)
            before = (len(g.pages), sum(1 for it in g.items.values() if it["status"] == "saved"))
            g.run()
            return
        except KeyboardInterrupt:
            STATUS.done()
            log("Stopped. Run it again to continue where it left off.")
            return
        except SignInAgain:
            STATUS.done()
            log("The site wants you to sign in again - opening the browser window for that.")
            args.relogin, args.relogin_auto = True, True
            continue
        except Exception as e:  # noqa: BLE001
            STATUS.done()
            log_error(e)
            after = before
            try:
                s = json.loads(g.state_file.read_text("utf-8"))
                after = (len(s.get("pages", [])), sum(1 for it in s.get("items", {}).values()
                                                      if it.get("status") == "saved"))
            except Exception:  # noqa: BLE001
                pass
            fails = 1 if (after is not None and after != before) else fails + 1   # it got further: count afresh
            if fails > 5 or g is None:
                log(f"It stopped and couldn't carry on by itself: {plain_error(e)}")
                if LOG_FILE:
                    log(f"The details are in {LOG_FILE} - send that file to get it fixed. "
                        "Everything so far is kept: run it again to continue.")
                sys.exit(1)
            log(f"Something went wrong: {plain_error(e)}")
            if isinstance(e, BrowserGone):
                log("(If you closed the browser window yourself to stop, press Ctrl+C here.)")
            log(f"Everything so far is kept. Carrying on from where it stopped in 30 seconds "
                f"(try {fails} of 5). Press Ctrl+C to stop instead.")
            args.restart = False                             # never start over by itself
            args.relogin = args.relogin_auto = False
            try:
                time.sleep(30)
            except KeyboardInterrupt:
                log("Stopped. Run it again to continue where it left off.")
                return


if __name__ == "__main__":
    main()
