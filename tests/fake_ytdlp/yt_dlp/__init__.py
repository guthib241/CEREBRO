"""A stand-in for yt-dlp in tests that always refuses: Wistia videos must be saved without it."""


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
        raise DownloadError("ERROR: (test) yt-dlp is not used for this video")
