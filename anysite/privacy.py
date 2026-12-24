"""Keeps sign-in values out of the save folder (the copy is something people share).

    names_a_secret(name)          is a value of this name a sign-in value? ("access_token", "csrf")
    secrets_in_text(text)         sign-in values a site's answer hands out, found by their field names
    Redactor()                    knows the secrets of one capture and swaps them for harmless ones
        .add(value, why="")       remember a secret (short ones are ignored, see below)
        .clean(data)              bytes or text with every known secret swapped, in all its spellings
        .still_in(data)           the secrets (their "why") that data still holds

A secret is swapped for a made-up value of the SAME LENGTH, the same one everywhere, so the site's
own code keeps working on the copy. Values under 16 characters are ordinary words too often to be
swapped everywhere; a password may be shorter (8), when it is clearly not a word.
The list itself lives in CEREBRO's private folder and never enters the copy.
"""
import base64
import json
import re
import secrets as _random
import string
from urllib.parse import quote, quote_plus

SHORTEST = 16
_NAMES = (r"(?:access|refresh|id|auth|session|csrf|xsrf|bearer|api|security|user|login|oauth|remember|"
          r"request[_-]?verification|authenticity|csrfmiddleware)[_-]?token|token|jwt|bearer|sess(?:ion)?[_-]?(?:id|key)?|"
          r"sesskey|csrf|xsrf|_csrf|client[_-]?secret|password|passwd|pwd|secret")
_NAME = re.compile(rf"^(?:{_NAMES})$", re.I)
_JSON_FIELD = re.compile(rf'\\?"_?({_NAMES})\\?"\s*:\s*\\?"([^"\\\s<>]{{{SHORTEST},8000}})\\?"', re.I)
_META = re.compile(rf"<(?:meta|input)\b[^>]*>", re.I)
_RUN = re.compile(rb"[A-Za-z0-9_-]{12,}")
_ALNUM = string.ascii_letters + string.digits


def names_a_secret(name):
    return bool(_NAME.match((name or "").strip("_ ")))


def secrets_in_text(text):
    """[(value, field name)] of sign-in values in a page or data answer."""
    out = [(m.group(2), m.group(1)) for m in _JSON_FIELD.finditer(text)]
    if "<" in text[:2000]:
        for m in _META.finditer(text):
            tag = m.group(0)
            name = re.search(r"""\bname\s*=\s*["']?([^"'\s>]+)""", tag, re.I)
            value = re.search(r"""\b(?:content|value)\s*=\s*["']([^"']+)["']""", tag, re.I)
            if name and value and len(value.group(1)) >= SHORTEST and " " not in value.group(1):
                n = re.sub(r"[^a-z]", "", name.group(1).lower())
                if "csrf" in n or "xsrf" in n or n in ("authenticitytoken", "requestverificationtoken", "sesskey"):
                    out.append((value.group(1), name.group(1)))
    return out


def _is_jwt(v):
    p = v.split(".")
    if len(p) != 3 or not p[0].startswith("eyJ"):
        return False
    try:
        json.loads(base64.urlsafe_b64decode(p[0] + "=" * (-len(p[0]) % 4)))
        return True
    except ValueError:
        return False


def _stand_in(value):
    """A harmless value of the same length and look. Of a signed token (JWT) only the signature is
    swapped: without it the token opens nothing, and the site's code can still read the rest."""
    head, tail = "", value
    if _is_jwt(value):
        head, _, tail = value.rpartition(".")
        head += "."
    return head + "".join(c if c in "-_.%=+/|:" else _random.choice(_ALNUM) for c in tail)


def _spellings(value):
    """The ways one value can be written in an address, a header, a script or a data file."""
    out = [value, quote(value, safe=""), quote_plus(value), json.dumps(value)[1:-1],
           json.dumps(value)[1:-1].replace("/", "\\/")]
    raw = value.encode("utf-8")
    for b in (base64.b64encode(raw), base64.urlsafe_b64encode(raw)):
        out.append(b.decode().rstrip("="))
    return out


class Redactor:
    def __init__(self, known=()):
        self.known = {}                            # secret -> (stand-in, why)
        self.pairs = []                            # (spelling, needle, stand-in's spelling)
        for value, stand, why in known:
            self._put(value, stand, why)

    def dump(self):
        """What may be written down (in the private folder). The person's password is only known while the program runs."""
        return [[v, s, w] for v, (s, w) in self.known.items() if w != "password"]

    def __len__(self):
        return len(self.known)

    def add(self, value, why="", password=False):
        """Remember a secret. False when it is too short to be swapped everywhere, or known."""
        value = str(value or "").strip()
        if value in self.known or any(value == s for s, _ in self.known.values()):
            return False
        wordlike = value.isalpha() or value.isdigit()
        if len(value) < (8 if password and not wordlike else SHORTEST) or re.search(r"\s", value) and not password:
            return False
        self._put(value, _stand_in(value), why)
        return True

    def _put(self, value, stand, why):
        self.known[value] = (stand, why)
        seen = set()
        for a, b in zip(_spellings(value), _spellings(stand)):
            if a in seen or a == b:
                continue
            seen.add(a)
            raw = a.encode("utf-8")
            runs = sorted(_RUN.findall(raw), key=len)
            self.pairs.append((raw, runs[-1] if runs else None, b.encode("utf-8"), why))
        self.pairs.sort(key=lambda p: -len(p[0]))  # the longest first: a token may hold another one

    def _hits(self, data):
        """The spellings found in data. Only its long unbroken runs of letters and digits are
        searched, which is what keeps this fast on a big site."""
        if not self.pairs:
            return []
        hay = b"\n".join(set(_RUN.findall(data)))
        return [p for p in self.pairs if (p[1] in hay if p[1] else True) and p[0] in data]

    def clean(self, data):
        if not data or not self.pairs:
            return data
        if isinstance(data, str):
            raw = data.encode("utf-8", "surrogatepass")
            out = self.clean(raw)
            return data if out is raw else out.decode("utf-8", "surrogatepass")
        for a, _needle, b, _why in self._hits(data):
            data = data.replace(a, b)
        return data

    def still_in(self, data):
        raw = data.encode("utf-8", "surrogatepass") if isinstance(data, str) else data
        return sorted({p[3] or "sign-in value" for p in self._hits(raw)})
