"""A stand-in for yt-dlp in tests (the test machine can't reach Wistia): 'downloads' a small video
and English captions for any player address, the way yt-dlp names them."""
import os


class YoutubeDL:
    def __init__(self, opts=None):
        self.opts = opts or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=True):
        vid = url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
        info = {"id": vid, "title": f"Art video {vid}", "ext": "mp4"}
        if download:
            path = self.opts.get("outtmpl", "%(id)s.%(ext)s")
            if isinstance(path, dict):
                path = path.get("default", "%(id)s.%(ext)s")
            path = path % info
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "wb") as f:
                f.write(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + vid.encode() * 64)
            if self.opts.get("writesubtitles"):
                with open(path.rsplit(".", 1)[0] + ".en.vtt", "w") as f:
                    f.write(f"WEBVTT\n\n00:00.000 --> 00:02.000\n{vid}\n")
        return info
