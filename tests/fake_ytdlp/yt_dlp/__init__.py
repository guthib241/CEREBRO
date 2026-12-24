"""A stand-in for yt-dlp in tests: it never goes near the internet.

On its own it always refuses, so Wistia videos must be saved without it. With
CEREBRO_TEST_VIDEOS=http://127.0.0.1:PORT (tests/check.py) it 'downloads' a Vimeo video from the
fake site there, with the lesson page as the referrer. A stream (.m3u8) on this computer goes to
the real yt-dlp, if it is installed."""
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path


class DownloadError(Exception):
    pass


class YoutubeDL:
    def __init__(self, opts=None):
        self.opts = opts or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=True):
        site = os.environ.get("CEREBRO_TEST_VIDEOS")
        m = re.match(r"https?://player\.vimeo\.com/video/(\d+)", url)
        if site and m:
            return self.vimeo(site, m.group(1))
        if site and url.startswith(site):
            return self.stream(url)
        raise DownloadError("ERROR: (test) yt-dlp is not used for this video")

    def vimeo(self, site, vid):
        headers = {k: v for k, v in (self.opts.get("http_headers") or {}).items() if v}
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{site}/vimeo-files/{vid}.mp4", headers=headers),
                                        timeout=60) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            raise DownloadError(f"ERROR: (test) HTTP Error {e.code}") from e
        except OSError as e:
            raise DownloadError(f"ERROR: (test) Connection broken: {e}") from e
        Path(self.opts["outtmpl"] % {"id": vid, "ext": "mp4"}).write_bytes(body)
        return {"id": vid, "title": f"Lesson film {vid}"}

    def stream(self, url):
        mine = str(Path(__file__).resolve().parent.parent)
        path = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and str(Path(p).resolve()) != mine]
        cmd = [sys.executable, "-m", "yt_dlp", "-q", "--no-warnings", "-o", self.opts["outtmpl"],
               "-f", self.opts.get("format") or "best", "--merge-output-format", "mp4", "--write-subs",
               "--sub-langs", "all"]
        if self.opts.get("cookiefile"):
            cmd += ["--cookies", self.opts["cookiefile"]]
        for k, v in (self.opts.get("http_headers") or {}).items():
            cmd += ["--add-headers", f"{k}:{v}"]
        r = subprocess.run(cmd + [url], capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=os.pathsep.join(path)))
        if r.returncode:
            raise DownloadError((r.stderr or "ERROR: (test) the stream wasn't saved").strip()[-400:])
        return {"id": "stream", "title": ""}
