#!/usr/bin/env python3
"""
CEREBRO - a complete offline copy of a website you can log into, in four steps:

  1. MAP       visit every page once. Read the page source, the page as shown and the data
               it loads (Inspect > Network); follow every link; press tabs, section
               buttons (Watch / Print / Extend ...), arrow buttons that hide videos, 'Read
               more', 'Load more', cards and menus to see where they lead; press download
               and print buttons to see what they give, but stop the request before it
               reaches the site, so
               mapping never uses your download allowance; play the site's own videos for
               a moment to see their files; note every presentation, every Vimeo/YouTube
               video and every outside website. Nothing is downloaded in this step.
  2. LIST      one list of everything found, with counts (pages, documents by type, ZIP
               packs, presentations, images, videos, outside websites). With --review it
               stops here so you can check it - and remove rows you don't want - first.
  3. DOWNLOAD  everything on the list, one file at a time with a pause between files,
               packs first, within your download allowance. What's left waits for the next
               run. Expired links are refreshed; button files are pressed again.
               Presentations are stepped through slide by slide ('Get started' included),
               and every interactive element on every slide is opened and pictured.
  4. CHECK     the offline website is linked up to the saved files, and a report compares
               what was saved with the list: COMPLETE, or exactly what is missing.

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
import os
import re
import shutil
import signal
import subprocess
import sys
import textwrap
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urldefrag, urlencode, urljoin, urlparse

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
IMG_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".tif", ".tiff",
           ".avif", ".ico", ".heic"}
VID_EXT = {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".flv", ".mpg", ".mpeg"}
AUD_EXT = {".mp3", ".m4a", ".wav", ".ogg", ".oga", ".aac", ".flac", ".opus"}
STREAM_EXT = {".m3u8", ".mpd"}
SEGMENT_EXT = {".ts", ".m4s", ".aac.ts"}          # pieces of a stream
DESIGN_EXT = {".css", ".js", ".mjs", ".map", ".woff", ".woff2", ".ttf", ".otf", ".eot"}
KIND_WORD = {"documents": "document", "images": "image", "videos": "video",
             "audio": "audio", "slides": "slides"}

COUNTED = {"documents", "videos", "audio", "stream"}      # what counts toward a download limit
# The site telling us the download limit is used up.
LIMIT_HIT = re.compile(
    r"(you('ve| have)|you) (reached|hit|used( up)?|exceeded) (your|the|all( of)? your) "
    r"(\w+ ){0,3}(limit|allowance|quota|downloads)|limit (has been |was )?(reached|exceeded)|"
    r"quota (has been )?(exceeded|reached)|too many downloads|no (more )?downloads? (left|remaining)|"
    r"downloads? remaining:? ?0\b|out of downloads", re.I)


class LimitReached(Exception):
    """The site says the download limit is used up."""


# Links the agent never opens, so it can't log you out, buy or change anything.
DANGEROUS = re.compile(
    r"log-?out|sign-?out|log_out|sign_out|/exit(/|$|\?)|"
    r"/(delete|remove|destroy|unsubscribe|cancel|deactivate|unenrol|unenroll|purchase|"
    r"checkout|cart|pay|billing|subscribe|upgrade|renew|password-reset|reset-password|"
    r"close-account)(/|$|\?|\.)|[?&](action|do|op)=(delete|remove|cancel|logout|destroy)", re.I)
# Buttons it never presses while opening hidden sections.
DANGEROUS_BTN = re.compile(
    r"submit|\bsend\b|delete|remove|log ?out|sign ?out|\bbuy\b|\bpay\b|purchase|cancel|"
    r"finish|reset|start (quiz|test|exam|assessment)|begin|unenrol|\bsave\b|mark as|assign|"
    r"share|invite|upload|subscribe|upgrade|renew", re.I)
TAB_SKIP = re.compile(r"log ?out|sign ?out|delete|remove|submit", re.I)
# Buttons it presses to get files and videos ...
DL_LABEL = re.compile(
    r"download|\.(pdf|docx?|pptx?|xlsx?|zip)\b|\b(pdf|docx?|pptx?|xlsx?|zip|word|powerpoint|"
    r"excel)\b|editable|resource pack|unit pack|lesson pack|all resources|\bexport\b|\bprint(able)?\b|"
    r"get (the )?(file|resource|pack)", re.I)
VIDEO_LABEL = re.compile(
    r"\b(watch|play|view|open)\b[^|]{0,30}\b(video|clip|demo|demonstration|tutorial|film|cpd)\b|"
    r"^\s*(watch|play|▶|►)\s*(now|video)?\s*$", re.I)
# ... unless the label says it does something to your account.
CLICK_SKIP = re.compile(
    r"delete|remove|log ?out|sign ?out|\bbuy\b|\bpay\b|purchase|cancel|unenrol|submit|"
    r"\bsend\b|reset|\bshare\b|e-?mail|invite|assign|favou?rite|bookmark|\blike\b|\brate\b|"
    r"follow|upload|\bedit\b|rename|duplicate|copy to|move to|\bmark\b|complete (lesson|unit|"
    r"activity|task)|subscribe|upgrade|feedback|report a", re.I)

# Other services: their links / players are listed, not copied.
THIRD_PARTY = re.compile(
    r"youtube\.com|youtu\.be|youtube-nocookie|vimeo\.com|wistia|loom\.com|vidyard|brightcove|"
    r"jwplayer|kaltura|dailymotion|docs\.google\.com|drive\.google\.com|slideshare|"
    r"speakerdeck|canva\.com|prezi\.com|figma\.com|onedrive|sharepoint|office\.com|"
    r"officeapps\.live\.com|dropbox\.com|padlet|genial\.ly|nearpod|quizlet|kahoot|wordwall",
    re.I)
# Hosts of streaming video players (Vimeo, YouTube ...): their videos stay streamed.
PLAYER_HOSTS = re.compile(
    r"(^|\.)(vimeo\.com|vimeocdn\.com|youtube\.com|youtube-nocookie\.com|youtu\.be|"
    r"googlevideo\.com|ytimg\.com|wistia\.com|wistia\.net|loom\.com|vidyard\.com|"
    r"brightcove\.com|brightcove\.net|jwplayer\.com|jwpcdn\.com|jwplatform\.com|kaltura\.com|"
    r"dailymotion\.com|dmcdn\.net)(:\d+)?$|vod-progressive\.akamaized\.net|vod-adaptive", re.I)

# Links that may be a file even though they don't end in .pdf etc.
DOWNLOADISH = re.compile(
    r"/downloads?(/|$|\?)|[?&](download|dl|format|export)=|/export(/|$)|/attachments?(/|$)|"
    r"/files?/|/uploads?/|/storage/|/media/|/documents?/|/wp-content/uploads/|/pack(/|$)|"
    r"/zip(/|$)|/pdf(/|$)|/docx?(/|$)|/pptx?(/|$)", re.I)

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
SOURCE_TYPES = {"document", "stylesheet", "script", "xhr", "fetch", "font", "manifest",
                "texttrack", "eventsource", "other"}

ABS_URL_IN_TEXT = re.compile(r"https?://[^\s\"'<>\\)\]]+")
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
        if (msg.startswith(("DOWNLOAD LIMIT:", "Stopped.")) or "still to get. Waiting" in msg
                or "wait for your next download allowance" in msg):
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
    STATUS.clear()
    hms = time.strftime("%H:%M:%S")
    line = f"{hms} {msg}"
    shown = [line]
    if LOOK.on:
        try:
            shown = LOOK.line(hms, msg)
        except Exception:  # noqa: BLE001
            shown = [line]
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


def normalize(url):
    try:
        url, _ = urldefrag((url or "").strip())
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
            "spreadsheet", "excel", "zip", "octet-stream", "epub", "text/csv")):
        return "documents"
    return None


def is_player(url):
    try:
        return bool(PLAYER_HOSTS.search(urlparse(url or "").netloc or ""))
    except ValueError:
        return False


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


class SkipFile(Exception):
    """A file deliberately left out (e.g. a tiny image)."""


# Clickable things the agent never tries while exploring a page.
EXPLORE_SKIP = re.compile(
    r"delete|remove|log ?out|sign ?out|\bbuy\b|\bpay\b|purchase|cancel|unenrol|submit|\bsend\b|"
    r"reset|\bshare\b|e-?mail|invite|assign|favou?rite|bookmark|\blike\b|\brate\b|follow|upload|"
    r"\bedit\b|rename|duplicate|\bcopy\b|move to|\bmark\b|complete|subscribe|upgrade|feedback|"
    r"report|print|\bclose\b|dismiss|accept|agree|decline|cookie|consent|\bchat\b|\bsave\b|"
    r"start (quiz|test|exam|assessment)|\bbegin\b|finish|answer|vote|\bjoin\b|enrol|register|"
    r"add to|clear|undo|restore|archive|unlock|checkout|basket|\bcart\b", re.I)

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

class SignInAgain(Exception):
    """The site logged us out and needs a person to sign in (a code, a captcha ...)."""


# The username and password: kept in memory only while the agent runs (so it can sign in
# again by itself in the night), never written to a file.
CREDS = {}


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


class NotAFile(Exception):
    """What came back is a web page (or nothing), not the file."""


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
SLIDE_EXT = {".ppt", ".pptx", ".pps", ".ppsx", ".pot", ".potx", ".odp", ".key"}
MSDOC_EXT = {".doc", ".docx", ".dot", ".dotx", ".docm", ".rtf", ".odt", ".xls", ".xlsx", ".xlsm", ".xlt",
             ".xltx", ".ods"}
ZIP_EXT = {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz"}
VIDEO_FILE_EXT = {".mp4", ".m4v", ".mov", ".webm", ".avi", ".mkv", ".wmv", ".mpg", ".mpeg", ".ogv", ".3gp"}
AUDIO_FILE_EXT = {".mp3", ".m4a", ".wav", ".ogg", ".oga", ".aac", ".flac", ".wma", ".opus"}
IMAGE_FILE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".tif", ".tiff", ".avif", ".ico",
                  ".heic"}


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

    def clear(self):
        if self.tty and self.text:
            sys.stdout.write("\r\x1b[2K" if LOOK.on else "\r" + " " * len(self.text) + "\r")
            sys.stdout.flush()

    def show(self, text):
        if not self.tty:
            return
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
        """Stop here if Ctrl+C was pressed while the browser was busy."""
        if self.pending and not _browser_busy():
            self.pending = False
            raise KeyboardInterrupt


STOP = Stopper()


class Grabber:
    def __init__(self, args):
        self.a = args
        self.start = normalize(args.url)
        if not self.start:
            sys.exit("Please give the full web address, starting with https://")
        self.host = urlparse(self.start).netloc
        self.twin = self.host[4:] if self.host.startswith("www.") else "www." + self.host
        self.allowed_hosts = {self.host, self.twin} | {h.lower() for h in (args.also_host or [])}
        self.prefix = args.only_under or ""
        self.out = Path(args.out).expanduser().resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        self.offline = self.out / "offline"
        self.source_dir = self.out / "source"
        self.state_dir = self.out / "_agent_state"     # private: login session + progress
        self.tmp_dir = self.state_dir / "tmp"
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.state_dir / "progress.json"
        self.session_file = self.state_dir / "login_session.json"
        self.ffmpeg = shutil.which("ffmpeg")
        self.started = time.monotonic()
        self.http = requests.Session()
        self.user_agent = "Mozilla/5.0"
        self.max_path = args.max_path or (245 if os.name == "nt" else 1000)
        self.asset_fail = set()
        self.source_known = {}
        self.responses = []
        self.pending_dl = []
        self.dialog_msgs = []
        self.intercepted = []
        self.guard_page = ""
        self.drop, self.click_mark = [], 0
        self.harvested, self.page_rows, self.page_seen, self.page_src_saved = 0, [], set(), False
        self.lock = threading.Lock()
        self.limit_hit = None       # why downloads stopped in this run, if they did
        self.load_state()

    # ---------- progress (so a stopped run can resume) ----------
    def load_state(self):
        s = {}
        if self.state_file.exists() and not self.a.restart:
            s = json.loads(self.state_file.read_text("utf-8"))
        old_version = bool(s) and "phase" not in s
        self.phase = s.get("phase", "map")
        self.queue = s.get("queue", [[self.start, None, 0]]) if not old_version else [[self.start, None, 0]]
        self.seen = set(s.get("seen", [self.start])) if not old_version else {self.start}
        self.pages = s.get("pages", []) if not old_version else []
        self.items = s.get("items", {})          # everything found: id -> file record
        self.hashes = s.get("hashes", {})        # content fingerprint -> saved file
        self.assets = s.get("assets", {})        # design files for the offline copy
        self.skipped = s.get("skipped", []) if not old_version else []
        self.embeds = s.get("embeds", [])        # videos / files on other services
        self.outside = s.get("outside", {})      # outside websites: domain -> links
        self.explored = set(s.get("explored", []))
        self.decks_done = s.get("decks_done", {})
        self.flags = s.get("flags", {})
        self.stats = {"buttons": 0, "clicks": 0, "cap_pages": [], "explore_cap_pages": []}
        self.stats.update(s.get("stats", {}) if not old_version else {})
        allowance = s.get("allowance", {})
        self.period = self.period_key()
        self.dl_used = allowance.get("used", 0) if allowance.get("period") == self.period else 0
        if old_version:
            self.migrate_old(s)
        elif s and s.get("mapper", 1) < MAPPER:
            self.remap()
        self.page_index = {p["url"]: p for p in self.pages}
        self.embed_keys = {(e["page"], e["embed"]) for e in self.embeds}
        self.asset_keys = {}
        for u, rel in self.assets.items():
            n = normalize(u)
            if n:
                self.asset_keys[file_key(n)] = rel
        if any(it.get("status") == "saved" and (it.get("path") or "").replace("\\", "/").startswith("site/")
               for it in self.items.values()):
            self.relayout()
        if s and not old_version and s.get("mapper", 1) >= MAPPER:
            saved_n = sum(1 for it in self.items.values() if it["status"] == "saved")
            log(f"Resuming the {self.phase} step: {len(self.pages)} pages mapped, "
                f"{len(self.queue)} waiting, {len(self.items)} files on the list.")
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

    def save_state(self):
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "mapper": MAPPER, "phase": self.phase, "queue": self.queue, "seen": sorted(self.seen),
            "pages": self.pages, "items": self.items, "hashes": self.hashes, "assets": self.assets,
            "skipped": self.skipped, "embeds": self.embeds, "outside": self.outside,
            "explored": sorted(self.explored)[-200000:], "decks_done": self.decks_done,
            "flags": self.flags, "stats": self.stats,
            "allowance": {"period": self.period, "used": self.dl_used},
        }), "utf-8")
        tmp.replace(self.state_file)
        self._saved_at, self._saved_used = time.monotonic(), self.dl_used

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
        if not link or key in self.embed_keys:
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
        d = self.outside.setdefault(host, {"links": [], "pages": []})
        if link not in d["links"] and len(d["links"]) < 1000:
            d["links"].append(link)
        if page_url and page_url not in d["pages"] and len(d["pages"]) < 5:
            d["pages"].append(page_url)

    def canon(self, n):
        """One address per page: the start page's scheme and host for this site."""
        p = urlparse(n)
        if p.netloc.lower() in (self.host, self.twin):
            return p._replace(scheme=urlparse(self.start).scheme, netloc=self.host).geturl()
        return n

    def queue_page(self, n, parent, depth):
        if self.phase != "map" or not n:
            return False
        n = self.canon(n)
        if n in self.seen or not self.in_scope(n):
            return False
        self.seen.add(n)
        self.queue.append([n, parent, depth])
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
        """Sign in. The first time you're there: it types your details and you press Enter.
        Later (again=True, e.g. in the night) it signs in by itself; only if the site wants
        something it can't do (a code, a captcha) does it ask you."""
        target = self.a.login_url or self.start
        log(f"Opening {target}")
        page.goto(target, wait_until="domcontentloaded", timeout=90000)
        self.settle(page)
        if self.a.auto_login:
            user = (os.environ.get("SITE_USER") or CREDS.get("user")
                    or input(LOOK.ask("Username or email") if LOOK.on else "Username / email: ").strip())
            pw = (os.environ.get("SITE_PASS") or CREDS.get("pw")
                  or getpass.getpass("      Password (hidden): " if LOOK.on else "Password (hidden): "))
            CREDS.update(user=user, pw=pw)          # memory only, for signing in again by itself
            try:
                self.fill_login(page, user, pw)
            except Exception as e:  # noqa: BLE001
                log(f"Automatic login didn't fully work ({plain_error(e)}).")
            pw = None
            if again:
                check = back_to or self.start
                try:
                    page.goto(check, wait_until="domcontentloaded", timeout=90000)
                    self.settle(page)
                except Exception:  # noqa: BLE001
                    pass
                if not self.looks_logged_out(page, check):
                    log("  Signed in again by itself.")
                    page.context.storage_state(path=str(self.session_file))
                    return
        if again and getattr(self, "hidden_by_choice", False):
            raise SignInAgain("the site needs you to sign in again")
        STATUS.done()
        if LOOK.on:
            print("\n  " + LOOK.paint(chr(0x25cf), TRACTS[3]) + " " + LOOK.paint("Sign in", bold=True))
            print("      Check the browser window. If you're not fully logged in yet (2-step code,")
            print("      captcha, 'choose account', ...), finish it there.")
            input("    " + LOOK.paint("\u203a", TRACTS[2], bold=True)
                  + " When you can see the logged-in site, press Enter here to start ")
            print()
        else:
            print("\n" + "=" * 70)
            print("Check the browser window. If you're not fully logged in yet")
            print("(2-step code, captcha, 'choose account', ...), finish it there.")
            input("When you can see the logged-in site, press Enter here to start... ")
            print("=" * 70 + "\n")
        page.context.storage_state(path=str(self.session_file))

    def fill_login(self, page, user, pw):
        user_sel = ("input[type=email], input[autocomplete=username], input[name*=user i], "
                    "input[name*=email i], input[name*=login i], input[id*=user i], "
                    "input[id*=email i], input[type=text], input[type=tel]")
        pw_box = page.locator("input[type=password]:visible").first
        if pw_box.count() == 0:            # two-step login: username first, then password
            u = page.locator(f":is({user_sel}):visible").first
            u.fill(user)
            u.press("Enter")
            page.wait_for_timeout(3000)
            pw_box = page.locator("input[type=password]:visible").first
            pw_box.wait_for(timeout=20000)
        else:
            u = page.locator(f":is({user_sel}):visible").first
            if u.count():
                u.fill(user)
        pw_box.fill(pw)
        pw_box.press("Enter")
        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except PWTimeout:
            pass

    def looks_logged_out(self, page, url):
        if urlparse(page.url).path == urlparse(url).path:
            return False
        try:
            return page.locator("input[type=password]:visible").count() > 0
        except Exception:  # noqa: BLE001
            return False

    # ---------- getting everything onto the page ----------
    def settle(self, page):
        """Wait until the page has finished loading: nothing still on its way for half a second.
        Video and audio that keep streaming, live connections, beacons and analytics are not
        counted (they never carry the site's content), so a page with a looping video or a
        chat widget is done in a second or two instead of 15. It never waits longer than
        waiting for the whole network to go quiet would."""
        end = time.monotonic() + 15
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return
            try:
                page.wait_for_load_state("networkidle", timeout=max(1, min(250, int(left * 1000))))
                return                                        # the whole network is quiet
            except PWTimeout:
                pass
            except Exception:  # noqa: BLE001
                return
            if self.net_quiet(page):
                return                                        # only background traffic is left
            STOP.check()

    @staticmethod
    def watch_net(page):
        """Keep count of the page's requests still on their way, leaving out background traffic."""
        busy, mark = {}, [time.monotonic()]
        page._sg_net = (busy, mark)

        def start(r):
            if not background_request(r):
                busy[id(r)] = r
                mark[0] = time.monotonic()

        def end(r):
            if busy.pop(id(r), None) is not None:
                mark[0] = time.monotonic()
        page.on("request", start)
        page.on("requestfinished", end)
        page.on("requestfailed", end)

    @staticmethod
    def net_quiet(page, quiet_for=0.5):
        """Nothing but background traffic for half a second, and the page itself has loaded."""
        w = getattr(page, "_sg_net", None)
        if not w or w[0] or time.monotonic() - w[1][0] < quiet_for:
            return False
        try:
            return page.evaluate("document.readyState") == "complete"
        except Exception:  # noqa: BLE001
            return False

    def scroll_everything(self, page):
        """Scroll to the bottom (and inner scroll areas) so lazy content loads."""
        try:
            page.evaluate("""async () => {
                const sleep = ms => new Promise(r => setTimeout(r, ms));
                let last = -1;
                for (let i = 0; i < 60; i++) {
                    window.scrollTo(0, document.body.scrollHeight);
                    document.querySelectorAll('*').forEach(el => {
                        if (el.scrollHeight > el.clientHeight + 50 &&
                            /(auto|scroll)/.test(getComputedStyle(el).overflowY))
                            el.scrollTop = el.scrollHeight;
                    });
                    await sleep(400);
                    const h = document.body.scrollHeight;
                    if (h === last) break;
                    last = h;
                }
                window.scrollTo(0, 0);
            }""")
        except Exception:  # noqa: BLE001
            pass

    MORE_MARK_JS = r"""() => {
      document.querySelectorAll('[data-sg-more]').forEach(e => e.removeAttribute('data-sg-more'));
      const RX = /^\s*(load|show|view|see)\s+(more|all)\b|^\s*more\s+(results|resources|items|lessons|units|activities)\s*$|^\s*load all\s*$/i;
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
                if not page.evaluate(self.MORE_MARK_JS):
                    return
                before = page.evaluate(size)
                self.click_mark = len(self.responses)
                page.locator("[data-sg-more]").first.click(timeout=3000)
                page.wait_for_timeout(1500)
                if strip_frag(page.url) != strip_frag(url):
                    self.note_page(page.url, url, depth)
                    self.back_to(page, url)
                    return
                self.scroll_everything(page)
                if page.evaluate(size) == before:
                    return
            except Exception:  # noqa: BLE001
                return

    EXPAND_MARK_JS = r"""() => {
      document.querySelectorAll('[data-sg-x]').forEach(e => e.removeAttribute('data-sg-x'));
      const MORE = /show more|see more|read more|expand|show all|view more/i;
      const BAD = /submit|send|delete|remove|log ?out|sign ?out|buy|pay|purchase|cancel|reset|unenrol|subscribe/i;
      let i = 0;
      for (const e of document.querySelectorAll('[aria-expanded=false], button, [role=button]')) {
        const lab = (e.innerText || '') + ' ' + (e.getAttribute('aria-label') || '');
        if (e.getAttribute('aria-expanded') !== 'false' && !MORE.test(lab)) continue;
        if (BAD.test(lab)) continue;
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
    }"""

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
                    el.click(timeout=1500, no_wait_after=True)
                    page.wait_for_timeout(250)
                    if strip_frag(page.url) != strip_frag(start):
                        self.note_page(page.url, start, depth)
                        self.back_to(page, start)
                        return
            except Exception:  # noqa: BLE001
                continue
        self.open_icon_toggles(page, url, depth)

    ICON_TOGGLE_JS = r"""() => {
      document.querySelectorAll('[data-sg-xi]').forEach(e => e.removeAttribute('data-sg-xi'));
      const RX = /chevron|caret|arrow[-_ ]?down|angle[-_ ]?down|expand|accordion|toggle|collaps|disclosure|show[-_ ]?(more|video|content|section)|\bopen\b|plus|drop[-_ ]?down/i;
      const NO = /close|dismiss|remove|delete|menu|hamburger|\bnav|user|account|profile|search|cart|basket|notif|bell|setting|share|like|heart|star|bookmark|favou?rite|left|right|prev|next|back|\bup\b|log ?out|sign|play|pause|volume|mute|full ?-?screen|download|print|edit|copy|interactive/i;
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
        if (NO.test(d)) continue;
        if (!RX.test(d) && !hidden(e.getAttribute('aria-controls'))) continue;
        e.setAttribute('data-sg-xi', String(i++));
        if (i >= 100) break;
      }
      return i;
    }"""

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
                el.click(timeout=1500)
                page.wait_for_timeout(450)
                if strip_frag(page.url) != strip_frag(start):
                    self.note_page(page.url, start, depth)
                    self.back_to(page, start)
                    return
                if page.evaluate(size) < before - 5:          # it closed something: open it again
                    el.click(timeout=1500)
                    page.wait_for_timeout(300)
            except Exception:  # noqa: BLE001
                continue

    def load_everything(self, page, url, depth=0):
        self.scroll_everything(page)
        self.click_load_more(page, url, depth)
        self.open_hidden_sections(page, url, depth)
        if strip_frag(page.url) != strip_frag(url):
            self.note_page(page.url, url, depth)
            self.back_to(page, url)
        self.scroll_everything(page)

    def back_to(self, page, url):
        self.drop.append((self.click_mark, len(self.responses)))   # those belong to another page
        try:
            page.go_back(timeout=20000)
            if strip_frag(page.url) != strip_frag(url):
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
        if self.a.no_screenshots:
            return
        try:
            page.screenshot(path=str(path), full_page=True, timeout=60000)
        except Exception:  # noqa: BLE001
            try:
                page.screenshot(path=str(path), timeout=30000)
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
        n = None
        if url:
            n = normalize(url)
            if not n or ext_of(n) in SEGMENT_EXT or is_player(n):
                return None
            iid = file_key(n)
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
        if it is not None and via:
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
            elif self.in_scope(n):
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
      for (const v of [...document.querySelectorAll('video')].slice(0, 20)) {
        try {
          v.muted = true;
          v.scrollIntoView({block: 'center'});
          const p = v.play(); if (p && p.catch) p.catch(() => {});
          n++; await sleep(2500); v.pause();
        } catch (e) {}
      }
      const RX = /(^|[-_\s])play([-_\s]|$)|^play( video)?$/i;
      const btns = [...document.querySelectorAll('.vjs-big-play-button, .plyr__control--overlaid, [class*=play i], [aria-label*=play i], [title*=play i]')]
        .filter(e => { const r = e.getBoundingClientRect(); if (r.width < 10 || r.height < 10) return false;
          if (e.closest('a[href], form')) return false;
          const lab = [typeof e.className === 'string' ? e.className : '', e.getAttribute('aria-label') || '', e.getAttribute('title') || ''].join(' ');
          return RX.test(lab) && !/playlist|display|replay|autoplay|player-?(wrap|container)/i.test(lab); }).slice(0, 5);
      for (const b of btns) { try { b.click(); n++; await sleep(2500); } catch (e) {} }
      document.querySelectorAll('video').forEach(v => { try { v.pause(); } catch (e) {} });
      return n;
    }"""

    def play_videos(self, page):
        """Like a video-download browser extension, for the site's OWN videos: play each one
        for a moment so the browser asks for its file, which the network capture then sees.
        Vimeo / YouTube players are left alone - those videos stay streamed."""
        n = 0
        for fr in self.link_frames(page):
            try:
                n += fr.evaluate(self.PLAY_JS) or 0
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
            return uuid.uuid4().hex
        return time.strftime("%Y-%m-%d")

    def period_key(self):
        return self.period_key_for(self.a.limit_period)

    def downloads_allowed(self):
        return not self.limit_hit and not (self.a.max_downloads and self.dl_used >= self.a.max_downloads)

    def reserve_download(self):
        """May one more file be downloaded now? Keeps within your allowance."""
        with self.lock:
            if self.limit_hit:
                return False
            if self.a.max_downloads and self.dl_used >= self.a.max_downloads:
                self.on_limit(self.allowance_reason())
                return False
            self.dl_used += 1
            return True

    def release_download(self):
        with self.lock:
            self.dl_used = max(0, self.dl_used - 1)

    def count_downloads(self, n):
        with self.lock:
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
        self.http.cookies.clear()
        for c in context.cookies():
            self.http.cookies.set(c["name"], c["value"], domain=c["domain"], path=c["path"])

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

    def register_file(self, tmp, folder, kind, name, page_url):
        """Move a finished download into place - or drop it if this exact file is already saved."""
        sha = sha1_file(tmp)
        size = tmp.stat().st_size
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

    def download_file(self, url, kind, label, folder, page_url):
        headers = {"Referer": page_url or self.start, "User-Agent": self.user_agent}
        r = self.http.get(url, headers=headers, stream=True, timeout=(20, 300), allow_redirects=True)
        if r.status_code == 429:                       # "slow down": wait once, then try again
            ra = r.headers.get("retry-after", "")
            wait = min(int(ra), 120) if ra.isdigit() else 30
            r.close()
            log(f"  the site asked to slow down - waiting {wait} s")
            time.sleep(wait)
            r = self.http.get(url, headers=headers, stream=True, timeout=(20, 300), allow_redirects=True)
        with r:
            if r.status_code == 429:
                self.on_limit("the site keeps saying 'too many requests' (HTTP 429)")
                raise LimitReached()
            if r.status_code >= 400:
                msg = self.limit_message(self.peek(r))
                if msg:
                    self.on_limit(f'the site says "{msg}"')
                    raise LimitReached()
                raise RuntimeError(f"HTTP {r.status_code}")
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
            name = self.pick_name(r.url, r, label, real)
            tmp = self.tmp_path(name)
            done = 0
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1024 * 512):
                    f.write(chunk)
                    done += len(chunk)
            encoded = bool(r.headers.get("content-encoding"))
        if size and not encoded and done < size:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"download cut off ({done} of {size} bytes)")
        if real == "images" and done < self.a.min_image_bytes:
            tmp.unlink(missing_ok=True)
            raise SkipFile("tiny image")
        return self.register_file(tmp, folder, real, name, page_url)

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
        if not self.ffmpeg:
            raise RuntimeError("video stream found but ffmpeg is not installed")
        tmp = self.tmp_dir / f"{uuid.uuid4().hex}.mp4"
        cookie = "; ".join(f"{c.name}={c.value}" for c in self.http.cookies)
        hdr = f"Referer: {page_url or self.start}\r\nUser-Agent: {self.user_agent}\r\n"
        if cookie:
            hdr += f"Cookie: {cookie}\r\n"
        log("  saving a video stream (this can take a while)")
        p = subprocess.run([self.ffmpeg, "-y", "-loglevel", "error", "-headers", hdr,
                            "-i", url, "-c", "copy", "-bsf:a", "aac_adtstoasc", str(tmp)],
                           capture_output=True, text=True)
        if p.returncode != 0 or not tmp.exists():
            tmp.unlink(missing_ok=True)
            raise RuntimeError("ffmpeg failed: " + p.stderr[-300:])
        return self.register_file(tmp, folder, "videos", f"video_{short_hash(url)}.mp4", page_url)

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
        for (const a of e.attributes) if (/^data-/.test(a.name) && !/^data-sg-/.test(a.name)) bits.push(a.name + ' ' + a.value);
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
        if (e.hasAttribute('data-sg-tab') || e.getAttribute('role') === 'tab' || e.closest('[role=tablist]')) continue;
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
        m = CLICK_SKIP.search(label)
        if m and m.group(0).lower() == "print" and "download" in label.lower():
            return False
        return bool(m)

    def wanted_button(self, c, tried):
        return (c["key"] not in tried and not self.click_skip(c["label"])
                and bool(DL_LABEL.search(c["label"]) or VIDEO_LABEL.search(c["label"])))

    def guard(self, route):
        """While a button is pressed during mapping: stop any file request before it
        reaches the site (so mapping never uses your allowance) and note where it went."""
        try:
            req = route.request
            u = req.url
            if not u.startswith("http"):
                return route.continue_()
            nav = req.is_navigation_request()
            k = kind_of(u)
            filey = k in COUNTED or (k is None and bool(DOWNLOADISH.search(u)))
            if getattr(self, "guard_strict", False) and req.method not in ("GET", "HEAD"):
                # a button with only an icon: nothing it sends may change anything on the site
                if filey:
                    self.intercepted.append((u, req.method, nav))
                return route.abort()
            if nav and strip_frag(u) != strip_frag(self.guard_page):
                self.intercepted.append((u, req.method, nav))
                return route.fulfill(status=204, body="")     # no content: the page stays as it is
            if filey and not nav:
                self.intercepted.append((u, req.method, nav))
                return route.abort()
            return route.continue_()
        except Exception:  # noqa: BLE001
            try:
                route.continue_()
            except Exception:  # noqa: BLE001
                pass

    def guarded_click(self, page, ctx, locator, wait_ms, strict=False):
        """Click with the guard on. Returns (intercepted requests, browser downloads, new tabs).
        strict: also stop everything else the button sends except plain reads (icon-only buttons)."""
        self.guard_strict = strict
        self.intercepted = []
        self.guard_page = page.url
        before_pages, before_dl = len(ctx.pages), len(self.pending_dl)
        ctx.route("**/*", self.guard)
        try:
            locator.scroll_into_view_if_needed(timeout=2000)
            locator.click(timeout=3000)
            waited = 0
            while waited < wait_ms:
                page.wait_for_timeout(250)
                waited += 250
                if self.intercepted or len(self.pending_dl) > before_dl:
                    page.wait_for_timeout(400)
                    break
        finally:
            self.guard_strict = False
            try:
                ctx.unroute("**/*", self.guard)
            except Exception:  # noqa: BLE001
                pass
        dls = self.pending_dl[before_dl:]
        del self.pending_dl[before_dl:]
        for d in dls:                         # a file made in the browser itself: note its name only
            try:
                d.cancel()
            except Exception:  # noqa: BLE001
                pass
        return list(self.intercepted), dls, ctx.pages[before_pages:]

    def record_target(self, page_url, depth, via, intercepted, dls, popups):
        """Put what a pressed button would give on the list. Returns how many files."""
        found = 0
        for u, method, nav in intercepted:
            n = normalize(u)
            if not n:
                continue
            if method != "GET":
                it = self.add_item(None, "documents", page_url, via["label"], how="button",
                                   iid=f"button:{page_url}|{via['key']}")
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
                                         4000 if is_dl else 1500, strict=bool(c.get("strict")))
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
                    page.keyboard.press("Escape")
            except Exception:  # noqa: BLE001
                pass
        try:
            page.keyboard.press("Escape")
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
        if (e.closest('a[href], form, [role=tablist], [data-sg-tab]')) continue;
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
            if strip_frag(page.url) != strip_frag(url):
                self.note_page(page.url, url, depth)
                self.back_to(page, url)
                continue
            try:
                if abs(page.evaluate(size) - before) > 50:      # a window or section opened
                    self.record_found(self.collect(self.link_frames(page)), url, depth)
                page.keyboard.press("Escape")
            except Exception:  # noqa: BLE001
                pass
        if clicks:
            log(f"  tried {clicks} other clickable item(s) to see where they lead")

    # ---------- tabs ----------
    TABS_MARK_JS = r"""() => {
      document.querySelectorAll('[data-sg-tab]').forEach(e => e.removeAttribute('data-sg-tab'));
      const vis = e => { const r = e.getBoundingClientRect();
          return r.width >= 4 && r.height >= 4 && (!e.checkVisibility || e.checkVisibility({visibilityProperty: true})); };
      const realLink = e => { if (e.tagName !== 'A') return false; const h = (e.getAttribute('href') || '').trim();
                              return !!h && h[0] !== '#' && !/^javascript:/i.test(h); };
      const label = e => (e.innerText || e.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ');
      const picked = new Set();
      document.querySelectorAll('[role=tab], [data-toggle=tab], [data-bs-toggle=tab], [data-toggle=pill], [data-bs-toggle=pill], .nav-tabs a, .nav-tabs button, .tabs a[href^="#"], .tabs button')
        .forEach(e => { if (vis(e) && !realLink(e)) picked.add(e); });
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
        if (els.length < 2 || els.length > 15 || els.some(e => BAD.test(label(e)))) continue;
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
    }"""

    STATE_JS = r"""() => { const t = document.body ? document.body.innerText : ''; let h = 0;
      for (let i = 0; i < t.length; i++) h = (h * 31 + t.charCodeAt(i)) | 0; return t.length + ':' + h; }"""

    def open_tab(self, page, url, depth, k):
        """Click tab k. Returns ("tab", label), ("page", url) if it was really a link, or None."""
        try:
            marks = page.evaluate(self.TABS_MARK_JS)
            if k >= len(marks):
                return None
            label = marks[k]["label"] or f"Tab {k + 1}"
            if TAB_SKIP.search(label):
                return None
            before = strip_frag(page.url)
            self.click_mark = len(self.responses)
            page.locator(f'[data-sg-tab="{k}"]').first.click(timeout=2500)
            page.wait_for_timeout(700)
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
        if (!(NEXT.test(lab) || ARROW.test(txt)) || BAD.test(lab)) continue;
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
      if (c) { c.click(); return true; }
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
      if (!root) for (const s of sel) { const e = [...document.querySelectorAll(s)].find(visible); if (e) { root = e; out.kind = s; break; } }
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
            return bool(fr.evaluate(self.API_NEXT_JS))
        if how == "key":
            pg.keyboard.press("ArrowRight")
            return True
        if how in ("button", "start"):              # a 'next' arrow, or 'Get started' on the cover
            if not (fr.evaluate(self.NEXT_MARK_JS, False) if how == "button" else fr.evaluate(self.START_MARK_JS)):
                return False
            fr.locator("[data-sg-next]").first.click(timeout=3000)
            return True
        return False

    def to_first_slide(self, pg, fr, det):
        try:
            cnt = (det or {}).get("counter")
            if cnt and cnt[0] > 1:                   # it remembered where it was: back to the start
                for _ in range(min(cnt[0] - 1, self.a.max_slides)):
                    pg.keyboard.press("ArrowLeft")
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
        while len(slides) < self.a.max_slides:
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
        fr.locator("[data-sg-present]").first.click(timeout=3000)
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
                    pg.keyboard.press("ArrowLeft")
                else:
                    if not fr.evaluate(self.NEXT_MARK_JS, True):
                        continue
                    fr.locator("[data-sg-next]").first.click(timeout=3000)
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
                tog.locator("[data-sg-ie]").first.click(timeout=2000)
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
            tog.locator("[data-sg-ie]").first.click(timeout=2000)
            pg.wait_for_timeout(400)
            if fr.evaluate(self.HOTSPOT_JS, "after"):          # that showed them: press once more
                tog.locator("[data-sg-ie]").first.click(timeout=2000)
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
                    if not any(f.evaluate(self.CLOSE_NEW_JS) for f in [fr] + ([pg.main_frame] if pg.main_frame != fr else [])):
                        continue
                elif step == "again":
                    pg.mouse.click(*at)
                else:
                    pg.keyboard.press("Escape")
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

    def note_intercepted(self, url):
        for u, method, nav in self.intercepted:
            n = normalize(u)
            if not n or method != "GET":
                continue
            if is_player(n) or self.external(n):
                self.add_embed(url, n, "")
            elif kind_of(n) or DOWNLOADISH.search(n):
                before = len(self.items)
                self.add_item(n, kind_of(n) or "documents", url, "from a presentation", how="link")
                self.found_in_decks = getattr(self, "found_in_decks", 0) + len(self.items) - before
        self.intercepted = []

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
        ctx = pg.context
        pics = []
        before_pages = len(ctx.pages)
        self.intercepted = []
        self.guard_page = pg.url
        ctx.route("**/*", self.guard)               # nothing an element opens may download or leave the page
        try:
            for k in range(start, len(spots)):
                at = spots[k]
                if not at or not base:
                    continue
                for f in [fr] + ([pg.main_frame] if pg.main_frame != fr else []):
                    f.evaluate(self.POPUP_MARK_JS)
                pg.mouse.click(*at)
                pg.wait_for_timeout(900)
                for p in ctx.pages[before_pages:]:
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
            try:
                ctx.unroute("**/*", self.guard)
            except Exception:  # noqa: BLE001
                pass
            self.note_intercepted(url)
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
                    page.keyboard.press("Escape")
                except Exception:  # noqa: BLE001
                    pass
                if strip_frag(page.url) != strip_frag(url):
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
        if strip_frag(page.url) != strip_frag(url):
            self.back_to(page, url)

    def capture_deck(self, page, ctx, it, folder):
        """Step 3: step through a presentation and save it (counts as one download)."""
        url = it["page"]
        pg, fr, det, popup = self.open_deck(page, ctx, it)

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
        if not self.reserve_download():                  # a saved presentation counts as one download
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
        name = re.sub(r"^presentation:\s*", "", it.get("name") or "", flags=re.I)
        name = re.sub(r"\s*\(\d+ slides\)$", "", name).strip()
        if name and name.lower() != "presentation":
            title = name
        return self.write_slides(slides, folder, url, title, deck, extras, it)

    def deck_dir(self, folder, url, deck, title):
        """Files/Slides/<the page's place>/<presentation title>/ - one folder per presentation."""
        key = f"{url}|{deck}"
        dirs = self.flags.setdefault("deck_dirs", {})
        for rel, owner in dirs.items():
            if owner == key:
                return self.out / rel
        base = self.fit(self.type_dir(folder, "slides", "") / safe_name(title or "Presentation", 60),
                        self.max_path - 60)
        d, n = base, 2
        while str(d.relative_to(self.out)) in dirs:
            d = base.with_name(f"{base.name} ({n})")
            n += 1
        dirs[str(d.relative_to(self.out))] = key
        return d

    def write_slides(self, slides, folder, url, title, deck, extras=None, it=None):
        """Every slide as a picture (plus what its interactive elements show), all the text, one
        PDF of everything, and an offline viewer that the presentation's own buttons open."""
        extras = extras or [[] for _ in slides]
        d = self.deck_dir(folder, url, deck, title)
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
        row = {"method": req.method, "url": u, "status": r.status, "type": rtype, "content_type": ct}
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

    def files_in_text(self, texts, page_url):
        """File links hidden in the page's data (e.g. a list of resources the page loads)."""
        found = []
        for t in texts:
            t = t.replace("\\/", "/")
            for m in ABS_URL_IN_TEXT.finditer(t):
                u = m.group(0).rstrip(".,;")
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

    def fetch_asset(self, url, referer, depth=0, record=True):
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
        try:
            r = self.http.get(url, headers={"Referer": referer, "User-Agent": self.user_agent},
                              timeout=(20, 180))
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
            self.asset_fail.add(url)
            self.assets.pop(url, None)
            if key:
                self.asset_keys.pop(key, None)
            if record:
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

    def page_progress(self, pct, what=""):
        """One line in the window that keeps updating: all pages, and the page it is on."""
        STOP.check()
        done = len(self.pages) - (1 if self.pages and self.pages[-1]["url"] == getattr(self, "current_page", None) else 0)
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
        took = time.monotonic()
        try:
            tmp = self.out / "CHECKLIST.tmp"
            tmp.write_text(self.checklist_html(final), "utf-8")
            tmp.replace(self.out / "CHECKLIST.html")
        except Exception as e:  # noqa: BLE001
            log(f"(couldn't update CHECKLIST.html: {e})")
        took = time.monotonic() - took
        self._checklist_next = time.monotonic() + max(5.0, 20 * took)

    FILE_ICON = {"saved": '<i class="m ok"></i>', "listed": '<i class="m wait"></i>',
                 "failed": '<i class="m bad"></i>', "protected": '<i class="m bad"></i>',
                 "skipped": '<i class="m skip"></i>', "not-a-file": '<i class="m na"></i>'}

    def checklist_html(self, final):
        esc = htmllib.escape
        done_pages = {p["url"]: p for p in self.pages}
        waiting = {q[0] for q in self.queue}
        bad_pages = {s["url"]: s.get("why", "") for s in self.skipped if s.get("type", "page") == "page"}
        current = None if final else getattr(self, "current_page", None)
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
            elif u and u == current:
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

    def process_page(self, page, ctx, url, parent, depth):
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
        self.pages.append(entry)
        self.page_index[url] = entry

        self.page_progress(15, "reading the page")
        # 1. the page as it is shown
        try:
            (folder / "page - as shown.html").write_text(page.content(), "utf-8")
        except Exception as e:  # noqa: BLE001
            log(f"  could not save the page HTML: {e}")
        self.screenshot(page, folder / "screenshot.png")
        tabs = []
        if not self.a.no_tabs:
            try:
                tabs = page.evaluate(self.TABS_MARK_JS)
            except Exception:  # noqa: BLE001
                tabs = []
        md_parts = [self.frames_markdown(page, self.content_frames(page))]
        quiz = self.extract_quiz(self.content_frames(page))
        self.harvest(page, url, folder)
        self.record_found(self.collect(self.link_frames(page)), url, depth)
        if not self.a.no_videos:
            self.play_videos(page)
            self.harvest(page, url, folder)

        self.page_progress(25, "offline copy")
        # 2. offline copy of this view
        try:
            views = {page.evaluate(self.STATE_JS): "index.html"}
        except Exception:  # noqa: BLE001
            views = {}
        self.add_snap(entry, self.snapshot(page, url, "index.html"))

        self.page_progress(30, "download buttons")
        # 3. download buttons, download menus, video buttons: what do they give?
        btn = {"tried": set(), "parents": {}}
        if not self.a.no_buttons:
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
                self.play_videos(page)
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
        if not self.a.no_explore:
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=90000)
                self.settle(page)
                self.scroll_everything(page)
                self.harvested = len(self.responses)      # the reload brings nothing new
                page.evaluate(self.TABS_MARK_JS)          # sections were done already
                self.explore_clicks(page, ctx, url, depth)
                self.harvest(page, url, folder)
            except Exception as e:  # noqa: BLE001
                log(f"  problem trying other clickable items: {e}")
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

    def visit(self, page, ctx, url, parent, depth):
        self.responses.clear()
        self.drop, self.click_mark = [], 0
        self.harvested, self.page_rows, self.page_seen, self.page_src_saved = 0, [], set(), False
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=90000)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "Download is starting" in msg or "ERR_ABORTED" in msg:     # the link was a file
                self.wait_downloads(page, 0, 5000)
                if self.pending_dl:
                    self.link_was_file(url, parent)
                    return
            log(f"  could not open: {msg.splitlines()[0][:200] if msg else 'unknown error'}")
            self.skipped.append({"url": url, "page": parent or "", "why": msg[:300], "type": "page"})
            return
        self.settle(page)
        if self.looks_logged_out(page, url):
            log("  The site seems to have logged us out - signing in again.")
            try:
                self.login(page, again=True, back_to=url)
            except SignInAgain:
                self.queue.insert(0, [url, parent, depth])
                raise
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=90000)
            except Exception:  # noqa: BLE001
                pass
            self.settle(page)
        self.load_everything(page, url, depth)
        page.wait_for_timeout(int(self.a.delay * 1000))
        self.sync_cookies(ctx)
        try:
            self.process_page(page, ctx, url, parent, depth)
        except Exception as e:  # noqa: BLE001
            log(f"  problem saving this page: {e}")
            self.skipped.append({"url": url, "page": parent or "", "why": str(e)[:300], "type": "page"})
            if self.pages and self.pages[-1]["url"] == url:
                self.pages.pop()
                self.page_index.pop(url, None)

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

    def map_phase(self, page, ctx):
        log("STEP 1 of 4 - MAP: visiting every page to find everything. Nothing is downloaded yet.")
        self.sync_cookies(ctx)
        if not self.a.no_sitemap and not self.flags.get("sitemaps"):
            self.read_sitemaps()
            self.flags["sitemaps"] = True
        retried, count = set(), 0
        while True:
            if not self.queue:
                again = [s for s in self.skipped if s.get("type") == "page"
                         and s["url"] not in retried and s["url"] not in self.page_index]
                if not again:
                    break
                log(f"Trying again {len(again)} page(s) that failed to open...")
                self.skipped = [s for s in self.skipped if s not in again]
                for s in again:
                    retried.add(s["url"])
                    self.queue.append([s["url"], s.get("page") or None, 0])
            if self.a.max_pages and len(self.pages) >= self.a.max_pages:
                log("Reached --max-pages limit.")
                break
            url, parent, depth = self.queue.pop(0)
            if url in self.page_index or (self.a.max_depth is not None and depth > self.a.max_depth):
                continue
            known = len(self.pages) + len(self.queue) + 1
            log(f"MAP {progress_bar(len(self.pages), known)}  page {len(self.pages) + 1} of {known} found so far"
                f" · {len(self.items)} files found · {url}")
            self.current_page = url
            self.page_progress(5, "opening")
            self.write_checklist()
            before_files = len(self.items)
            self.visit(page, ctx, url, parent, depth)
            if self.browser_gone(page):            # it closed or crashed on this page: do it again
                self.skipped = [x for x in self.skipped if x.get("url") != url]
                if self.pages and self.pages[-1]["url"] == url:
                    self.pages.pop()
                    self.page_index.pop(url, None)
                self.queue.insert(0, [url, parent, depth])
                raise BrowserGone("the browser window closed or crashed")
            if url in self.page_index:
                self.page_progress(100, "done")
                STATUS.note(f"  page done {progress_bar(100, 100, 16)} · "
                            f"{len(self.items) - before_files} new file(s) found here")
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
            count += 1
            if count % 5 == 0:
                try:
                    ctx.storage_state(path=str(self.session_file))
                except Exception:  # noqa: BLE001
                    pass
            self.save_state_soon()
        self.phase = "list"
        self.save_state()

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
            f"Pages:                  {len(self.pages):,}",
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
        rows = [row("Pages", f"{len(self.pages):,}", f"{len(self.pages):,}"),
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
        for p in self.pages[:3000]:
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
<h2>Pages ({len(self.pages)})</h2>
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

    def download_phase(self, page, ctx):
        self.apply_list_edits()
        self.found_in_decks = 0
        for rnd in range(4):
            todo = [it for it in self.items.values()
                    if it["status"] in ("listed", "failed") and it.get("tries", 0) < (3 if rnd == 0 else 1)]
            todo.sort(key=self.download_order)
            if not todo:
                if rnd == 0:
                    self.phase = "done"
                    return
                break
            if rnd == 0:
                log(f"STEP 3 of 4 - DOWNLOAD: {len(todo)} file(s), one at a time, "
                    f"{self.a.download_delay:g} s apart - ZIP packs first.")
                if self.a.max_downloads:
                    left = max(0, self.a.max_downloads - self.dl_used)
                    log(f"Download allowance: {left} of {self.a.max_downloads} left "
                        f"({'this run' if self.a.limit_period == 'run' else 'this ' + self.a.limit_period}).")
            else:
                log(f"{len(todo)} more file(s) were shown inside presentations - getting them too.")
            self.sync_cookies(ctx)
            self.found_in_decks = 0
            round_start = time.monotonic()
            for i, it in enumerate(todo, 1):
                if it["status"] == "saved":
                    continue
                if self.limit_hit and it["kind"] != "images":
                    continue                         # allowance used up: the rest waits for next time
                if LOOK.on:
                    per = (time.monotonic() - round_start) / (i - 1) if i > 3 else 0
                    eta = time_left(per * (len(todo) - i + 1)) if per else ""
                    STATUS.show(f"  {LOOK.bar(i - 1, len(todo), 24, STEP_COLOUR['DOWNLOAD'])}  "
                                f"{i - 1} of {len(todo)} files" + (LOOK.paint('   ' + eta, dim=True) if eta else "")
                                + LOOK.paint("   now ", dim=True) + self.item_name(it)[:60])
                else:
                    STATUS.show(f"ALL FILES {progress_bar(i - 1, len(todo), 16)} {i - 1}/{len(todo)}  |  now: "
                                f"{self.item_name(it)[:60]}")
                self.download_item(it, page, ctx, i, len(todo))
                if self.browser_gone(page):
                    if it["status"] != "saved":      # not its fault: try it again after the restart
                        it["status"], it["why"] = "listed", ""
                        it["tries"] = max(0, it.get("tries", 1) - 1)
                    raise BrowserGone("the browser window closed or crashed")
                self.write_checklist()
                if i % 10 == 0:
                    self.save_state()
                if i % 50 == 0:
                    self.sync_cookies(ctx)
            if self.limit_hit or not self.found_in_decks:
                break
        left = [it for it in self.items.values() if it["status"] in ("listed", "failed")
                and it.get("tries", 0) < 3]
        if self.limit_hit:
            log(f"{len(left)} file(s) wait for your next download allowance. Run again after it "
                "resets - it carries on from here.")
        elif not left:
            self.phase = "done"
        self.save_state()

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

    def download_item(self, it, page, ctx, i, total):
        folder = self.folder_for(it["page"]) if it.get("page") else self.out / "site" / "_other"
        counted = it["kind"] in COUNTED          # (a presentation is counted when it is saved)
        reserved = False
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
                    shutil.copyfile(self.out / rel, tmp)
                    info = self.register_file(tmp, folder, "images", safe_name(name, 100), it["page"])
                    used_net = False
            if info is None and it["kind"] == "documents" and not self.is_pack(it):
                info = self.take_from_pack(it, folder)       # already inside 'Download all resources'
                if info is not None:
                    used_net = False
                    log(f"DOWNLOAD {progress_bar(i, total)}  {i}/{total} taken from {info['pack']}: "
                        f"{Path(info['path']).name} (no download needed)")
            if info is None:
                if counted:
                    if not self.reserve_download():
                        it["tries"] -= 1
                        used_net = False
                        return
                    reserved = True
                info = self.get_item(it, page, ctx, folder)
            it.update(status="saved", path=info["path"], size=info["bytes"],
                      why=f"taken from {info['pack']}" if info.get("pack") else "")
            if it["kind"] == "slides":
                it["slides"] = info.get("slides", 0)
                pe = self.page_index.get(it["page"])
                if pe:
                    pe["slides"] = pe.get("slides", 0) + info.get("slides", 0)
            if not info.get("pack"):
                log(f"DOWNLOAD {progress_bar(i, total)}  {i}/{total} saved {category(it)}: "
                    f"{Path(info['path']).name} ({info['bytes'] / 1e6:.1f} MB)")
        except LimitReached:
            if reserved:
                self.release_download()
            it["tries"] -= 1
            it["status"] = "listed"
        except SignInAgain:
            if reserved:
                self.release_download()
            it["tries"] -= 1
            it["status"] = "listed"
            raise
        except (NotAFile, SkipFile) as e:
            if reserved:
                self.release_download()
            it["status"] = "not-a-file" if isinstance(e, NotAFile) and it.get("maybe_page") else "skipped"
            it["why"] = str(e)
            if it["status"] == "skipped" and isinstance(e, NotAFile):
                it["status"] = "failed"
        except Exception as e:  # noqa: BLE001
            msg = str(e) or e.__class__.__name__
            it["status"] = "protected" if "protected" in msg else "failed"
            it["why"] = msg[:300]
            log(f"DOWNLOAD {progress_bar(i, total)}  {i}/{total} could not save {self.item_name(it)}: {msg[:140]}")
        finally:
            if used_net and self.a.download_delay:
                time.sleep(self.a.download_delay)

    def get_item(self, it, page, ctx, folder):
        """One download, the way that matches how the file was found."""
        if it["kind"] == "slides":
            return self.capture_deck(page, ctx, it, folder)
        if it["how"] == "button":
            return self.press_again(page, ctx, it, folder)
        if it["kind"] == "stream":
            return self.download_stream(it["url"], folder, it["page"])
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
            if "protected" in str(e):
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
                    t = r.body().decode("utf-8", errors="replace").replace("\\/", "/")
                    cands += [m.group(0) for m in ABS_URL_IN_TEXT.finditer(t)]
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
                el.click(timeout=3000)
                return True
        raise NotAFile("the button is not on the page any more")

    def press_again(self, page, ctx, it, folder, via=None):
        """Press the download button that gives this file - one real download."""
        via = via or (it.get("vias") or [None])[0]
        if not via or via.get("finder") == "none":
            raise RuntimeError("no button known for this file")
        target = via["page"]
        page.goto(target, wait_until="domcontentloaded", timeout=90000)
        self.settle(page)
        self.load_everything(page, target, 0)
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
        saved = {iid: it for iid, it in self.items.items() if it["status"] == "saved" and it.get("path")}
        if not saved or not self.offline.exists():
            return
        swap = {}           # a link that turned out to be a file -> the file
        for it in saved.values():
            if it.get("url") and urlparse(it["url"]).netloc.lower() in self.allowed_hosts:
                p = self.offline_page_path(self.canon(it["url"]))
                if not p.exists():
                    swap[os.path.normcase(str(p))] = self.out / it["path"]
        attr = re.compile(r'(\s(?:href|src|poster|data)=")([^"]*)(")')
        for entry in self.pages:
            odir = self.offline_dir(entry["url"])
            btn_paths = {}
            for it in saved.values():
                for v in it.get("vias") or []:
                    if v.get("page") == entry["url"]:
                        for k in (v.get("key"), v.get("parent")):
                            if k:
                                btn_paths.setdefault(k, []).append(it["path"])
            vids = [it["path"] for it in saved.values()
                    if it["kind"] in ("videos", "stream") and entry["url"] in (it.get("pages") or [])]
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
                emp = {idx: self.rel_url(self.offline_page_path(nav[sig]), odir)
                       for idx, sig in ((entry.get("esnaps") or {}).get(name) or {}).items() if sig in nav}
                if emp:
                    new_txt = self.put_block(new_txt, r"<script data-sg-nav>.*?</script>",
                                             NAV_SCRIPT.replace("__MAP__", json.dumps(emp)))
                rels = [self.rel_url(self.out / p, odir) for p in vids]
                new_txt = re.sub(r"<section data-sg-videos[^>]*>.*?</section>", "", new_txt, flags=re.S)
                left = [r for r in rels if r not in new_txt]
                if left:
                    new_txt = self.insert_before_body(new_txt, video_box(left))
                if new_txt != txt:
                    f.write_text(new_txt, "utf-8")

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
            [p["url"] for p in self.pages if not self.offline_page_path(p["url"]).exists()]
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
            if p["parent"] and p["parent"] in self.page_index:
                kids.setdefault(p["parent"], []).append(p)
            else:
                roots.append(p)
        lines = ["# Site index", "", f"Website: {self.start}", f"Saved: {time.strftime('%Y-%m-%d %H:%M')}", "",
                 "Open `OPEN WEBSITE OFFLINE.html` to browse the offline copy; `LIST summary.html` "
                 "has all the counts.", "", "## Site structure (by address)", ""]
        for p in sorted(self.pages, key=lambda x: x["folder"].lower()):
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
            w.writerow(["page_title", "page", "video_title", "video_link"])
            for e in self.embeds:
                if is_player(e["embed"]):
                    w.writerow([self.page_index.get(e["page"], {}).get("title", ""), e["page"],
                                e["title"], e["embed"]])
        with open(self.out / "outside_websites.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["website", "number_of_links", "example_links", "found_on_pages"])
            for d, v in sorted(self.outside.items(), key=lambda kv: -len(kv[1]["links"])):
                w.writerow([d, len(v["links"]), " ".join(v["links"][:3]), " ".join(v["pages"][:3])])
        rep = ["# Things that were NOT downloaded", ""]
        groups = [("Files that could not be saved", [it for it in self.items.values() if it["status"] == "failed"]),
                  ("Files waiting for the next run" + (" (download allowance)" if self.limit_hit else ""),
                   [it for it in self.items.values() if it["status"] == "listed"]),
                  ("Files you left out", [it for it in self.items.values() if it["status"] == "skipped"]),
                  ("Protected videos", [it for it in self.items.values() if it["status"] == "protected"])]
        for title, its in groups:
            if its:
                rep += [f"## {title}", ""]
                rep += [f"- {self.item_name(it)} ({it.get('url') or 'button'})\n  - on page: {it.get('page')}"
                        + (f"\n  - reason: {it['why']}" if it.get("why") else "") for it in its]
                rep.append("")
        pages_bad = [s for s in self.skipped if s.get("type") == "page" and s["url"] not in self.page_index]
        if pages_bad:
            rep += ["## Pages that could not be opened", ""]
            rep += [f"- {s['url']}\n  - reason: {s['why']}" for s in pages_bad] + [""]
        design = [s for s in self.skipped if s.get("type") == "design"]
        if design:
            rep += ["## Design files for the offline look (only affects how a page looks)", ""]
            rep += [f"- {s['url']} - {s['why']}" for s in design] + [""]
        vids = [e for e in self.embeds if is_player(e["embed"])]
        other = [e for e in self.embeds if not is_player(e["embed"])]
        if vids:
            rep += ["## Videos streamed from Vimeo / YouTube etc. (play online only)", "",
                    "Also listed in streamed_videos.csv.", ""]
            rep += [f"- {e['title'] or 'video'}: {e['embed']}\n  - on page: {e['page']}" for e in vids] + [""]
        if other:
            rep += ["## Files and pages on other services (links kept)", ""]
            rep += [f"- {e['title'] or 'link'}: {e['embed']}\n  - on page: {e['page']}" for e in other] + [""]
        if self.outside:
            rep += ["## Outside websites (links kept, not visited)", "", "See outside_websites.csv.", ""]
        if len(rep) == 2:
            rep.append("Nothing - everything found was saved.")
        (self.out / "NOT_SAVED.md").write_text("\n".join(rep), "utf-8")

    # ---------- main ----------
    def open_browser(self, pw, headless, state=None, ua=None):
        """A browser with everything the agent listens to. Returns (browser, context, page)."""
        browser = pw.chromium.launch(
            headless=headless, args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"],
            handle_sigint=False)          # Ctrl+C: the program finishes its reports, then closes the browser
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

        def on_dialog(d):
            msg = d.message or ""
            self.dialog_msgs.append(msg)
            try:
                if d.type == "beforeunload":
                    d.accept()
                elif (d.type == "confirm" and re.search(r"download", msg, re.I) and not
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
            p.on("download", lambda d: self.pending_dl.append(d))
        page._sg = True
        self.watch_net(page)
        page.on("response", lambda r: self.responses.append(r))
        page.on("download", lambda d: self.pending_dl.append(d))
        page.on("dialog", on_dialog)
        ctx.on("page", on_page)
        return browser, ctx, page

    def wait_for_allowance(self):
        """The download limit is used up: wait until it resets, then carry on (True), or
        False when waiting makes no sense."""
        import datetime as dt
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
        if self.period_key() != self.period:        # a new day (week, month): a fresh allowance
            self.period = self.period_key()
            self.dl_used = 0
        self.limit_hit = None
        log("Carrying on with the downloads.")
        return True

    def run(self):
        with sync_playwright() as pw:
            resuming = self.session_file.exists() and not self.a.restart and bool(self.pages or self.items)
            need_login = not resuming or self.a.relogin
            hide = bool(getattr(self.a, "hide_browser", False)) and not self.a.headless
            self.hidden_by_choice = hide
            browser, ctx, page = self.open_browser(
                pw, self.a.headless or (hide and not need_login), str(self.session_file) if resuming else None)
            if need_login:
                self.login(page)
                if hide:                            # signed in: from now on, hidden
                    ctx.storage_state(path=str(self.session_file))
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
            if self.queue and self.phase != "map":
                self.phase = "map"                   # pages still waiting: map them first
            if self.phase == "done" and any(it["status"] in ("listed", "failed") and it.get("tries", 0) < 3
                                            for it in self.items.values()):
                self.phase = "download"
            try:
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
            except KeyboardInterrupt:
                self.stopped = True
                log("Stopped. Run the same command again to continue where it left off.")
            finally:
                try:
                    self.save_state()
                    try:
                        ctx.storage_state(path=str(self.session_file))
                    except Exception:  # noqa: BLE001
                        pass
                    if not self.a.no_offline:
                        log("STEP 4 of 4 - CHECK: linking the offline copy to the saved files.")
                        self.link_up()
                        self.write_launchers()
                    self.write_reports()
                    self.completeness_check()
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
        saved = {it["path"]: it for it in self.items.values() if it["status"] == "saved" and it.get("path")}
        total = sum(it.get("size") or 0 for it in saved.values()) / 1e9
        wanted = [it for it in self.items.values() if it["status"] not in ("skipped", "not-a-file")]
        done_n = sum(1 for it in wanted if it["status"] == "saved")
        left = sum(1 for it in wanted if it["status"] in ("listed", "failed"))
        lines = [f"ALL OF IT {progress_bar(done_n, len(wanted))}  {done_n} of {len(wanted)} files saved"
                 + (f" · {left} still to get (run again)" if left else ""),
                 f"Pages: {len(self.pages)} · files saved: {len(saved)} ({total:.2f} GB) · "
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
            DONE["out"] = self.out
        self.upload()

    def show_card(self, done_n, wanted, left, gb, todo):
        """The end, in the window: what was saved, what is left, and where it all is."""
        stopped = getattr(self, "stopped", False)
        title, col = (("Paused", WAIT) if stopped else ("Finished for now", WAIT) if left
                      else ("Finished", GOOD))
        size = ("" if not done_n else "under 1 MB" if gb < 0.001 else f"{gb * 1000:.0f} MB" if gb < 1
                else f"{gb:.2f} GB")
        rows = [("Pages", f"{len(self.pages):,}"),
                ("Files saved", f"{done_n:,} of {wanted:,}" + (LOOK.paint(f"   {size}", dim=True) if size else ""))]
        if left:
            rows.append(("Still to get", f"{left:,}" + LOOK.paint("   run it again to carry on", dim=True)))
        if todo:
            rows.append(("To do by hand", f"{len(todo):,}" + LOOK.paint("   see TO DO BY HAND.html", dim=True)))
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
            ("Wait for the limit", "yes, and carry on by itself" if a.get("keep_going", True) else "no")]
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
        description="Make a complete offline copy of a website you can log into: "
                    "map it, list everything, then download slowly within your allowance.")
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
    ap.add_argument("--download-delay", type=float, default=3.0,
                    help="Seconds to wait between file downloads (default 3 - slow and steady)")
    ap.add_argument("--rclone", help="After finishing, upload with rclone, e.g. gdrive:SiteBackup")
    ap.add_argument("--only-under", help="Only pages whose address starts with this, e.g. /courses/")
    ap.add_argument("--also-host", action="append",
                    help="Extra domain to treat as part of the site (repeatable)")
    ap.add_argument("--skip", help="Regex of addresses to leave out")
    ap.add_argument("--max-pages", type=int, default=0, help="0 = no limit (default)")
    ap.add_argument("--max-depth", type=int, default=None)
    ap.add_argument("--delay", type=float, default=1.0, help="Seconds to wait on each page while mapping")
    ap.add_argument("--workers", type=int, default=3, help="Design files fetched at the same time")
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
    ap.add_argument("--no-sitemap", action="store_true", help="Don't read the site's sitemap")
    ap.add_argument("--no-source", action="store_true",
                    help="Don't save page source / background data (Inspect > Network)")
    ap.add_argument("--headless", action="store_true",
                    help="Hide the browser window (only after a first run that saved the login)")
    ap.add_argument("--restart", action="store_true", help="Ignore saved progress, start over")
    ap.add_argument("--relogin", action="store_true", help="Log in again when resuming")
    args = ap.parse_args()
    STOP.install()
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
    finally:
        STATUS.done()
        wait_to_close(asked)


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
            args.relogin = True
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
            args.relogin = False
            try:
                time.sleep(30)
            except KeyboardInterrupt:
                log("Stopped. Run it again to continue where it left off.")
                return


if __name__ == "__main__":
    main()
