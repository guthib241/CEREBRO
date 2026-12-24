"""One way to give a web request a name, used both when a site is recorded and when it is replayed.

If the two sides named a request differently, the copy would hold the answer and still not find it,
so nothing else in the program is allowed to compare requests in its own way.

    canonical_key(method, address, body=None, content_type="", volatile=())   the name of a request
    strict_key(method, address, body=None, content_type="", volatile=())      the same, sign-in values kept in
    normal_address(address, drop=None)   the address written one standard way (no #part, tidy parameters)
    address_family(method, address)      the request without its parameters: what "volatile" is learned for
    body_key(body, content_type, drop)   the name of a request's body
    request_fields(address, body, content_type)   every named value in a request: {"q:page": "2", "b:user.id": "7"}
    differing_fields(a, b)               the names whose values differ between two such dicts (None: another shape)
    is_credential(name)                  is this parameter a sign-in value (token, signature, ...)?
    graphql_operations(body)             [(kind, name)] of the GraphQL operations in a body, or []

"volatile" is a set of field names as request_fields() gives them, for parameters learned to change
on every load without changing the answer.
"""
import hashlib
import json
import re
from urllib.parse import unquote_to_bytes, urlsplit

# Values that say who is asking or prove a permission: they never decide WHAT is answered, and they
# are different (or removed) offline.
_CRED_NAMES = {
    "accesstoken", "idtoken", "refreshtoken", "authtoken", "apitoken", "sessiontoken", "securitytoken",
    "oauthtoken", "bearertoken", "csrftoken", "xsrftoken", "requestverificationtoken", "authenticitytoken",
    "csrfmiddlewaretoken", "formtoken", "usertoken", "token", "jwt", "bearer", "auth", "authorization",
    "authkey", "sesskey", "sessionid", "sessid", "sid", "phpsessid", "jsessionid", "aspsessionid", "csrf", "xsrf",
    "wpnonce", "ajaxnonce", "nonce", "password", "passwd", "pwd", "clientsecret", "codeverifier", "signature", "sig",
    "hmac", "keypairid", "googleaccessid", "awsaccesskeyid",
}
_CRED_PREFIX = ("x-amz-", "x-goog-", "x-oss-", "x-ms-")
# These belong to a signed address, and are ordinary words anywhere else.
_WITH_SIGNATURE = {"expires", "expiry", "exp", "policy", "hash", "hdnts", "hdnea", "se", "sp", "sv", "sr", "st", "spr",
                   "skoid", "sktid", "skt", "ske", "sks", "skv", "ts", "e"}
_SIGNATURES = {"signature", "sig", "xamzsignature", "xgoogsignature", "hmac", "hdnts", "hdnea"}

_UNRESERVED = frozenset(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_PATH_SAFE = _UNRESERVED | frozenset(b"/:@!$&'()*+,;=|")
_QUERY_SAFE = _UNRESERVED | frozenset(b"/:@!$'()*,;?|")


def _squash(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def is_credential(name):
    """Is a parameter of this name a sign-in value? ("access_token", "X-Amz-Signature", "csrf-token")"""
    low = name.lower()
    last = re.split(r"[.\[\]]+", low.strip("[]."))[-1] or low
    return low.startswith(_CRED_PREFIX) or _squash(last) in _CRED_NAMES


def _dropper(names, keep_credentials):
    """A test 'leave this parameter out?' for the parameters of one request."""
    signed = any(_squash(n) in _SIGNATURES for n in names)

    def drop(name):
        if keep_credentials:
            return False
        return is_credential(name) or (signed and _squash(name) in _WITH_SIGNATURE)
    return drop


def _tidy(text, safe):
    """Percent-encoding written one standard way: %7E and ~ are the same, %2f and %2F are the same."""
    raw = unquote_to_bytes(text)
    if b"%" not in raw and all(b in safe for b in raw):
        return raw.decode("ascii")
    out, i, src = [], 0, text.encode("utf-8")
    while i < len(src):
        c = src[i]
        if c == 0x25 and re.match(rb"%[0-9A-Fa-f]{2}", src[i:i + 3]):
            b = int(src[i + 1:i + 3], 16)
            out.append(chr(b) if b in _UNRESERVED else f"%{b:02X}")
            i += 3
            continue
        out.append(chr(c) if c in safe else f"%{c:02X}")
        i += 1
    return "".join(out)


def _loads(text):
    """The JSON object or list in a text, or None."""
    s = text.strip()
    if not s or s[0] not in "{[" or s[-1] not in "}]":
        return None
    try:
        v = json.loads(s)
    except (ValueError, RecursionError):
        return None
    return v if isinstance(v, (dict, list)) else None


def _dump(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _pairs(query):
    """[(name, value)] of a query string or form body, in order, decoded."""
    out = []
    for part in query.split("&"):
        if not part:
            continue
        n, eq, v = part.partition("=")
        out.append((unquote_to_bytes(n.replace("+", " ")).decode("utf-8", "replace"),
                    unquote_to_bytes(v.replace("+", " ")).decode("utf-8", "replace") if eq else None))
    return out


def _quote(text):
    return "".join(chr(b) if b in _QUERY_SAFE else f"%{b:02X}" for b in text.encode("utf-8", "surrogatepass"))


def _query_key(pairs, drop, volatile, prefix="q:"):
    """The parameters in a standard order (values of one name keep their order), without those to drop."""
    keep = []
    for n, v in pairs:
        if drop(n) or prefix + n in volatile:
            continue
        j = _loads(v) if v else None
        if j is not None:                          # parameters that hold JSON (GraphQL by GET, filters)
            v = _dump(_clean(j, drop, volatile, prefix + n + "."))
        keep.append(_quote(n) + ("" if v is None else "=" + _quote(v)))
    return "&".join(sorted(keep, key=lambda s: s.partition("=")[0]))


def _host(parts):
    host = (parts.hostname or "").lower().rstrip(".")
    try:
        host = host.encode("idna").decode("ascii") if not host.isascii() else host
    except UnicodeError:
        pass
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        port = None
    if port and port != {"http": 80, "ws": 80, "https": 443, "wss": 443}.get(parts.scheme.lower()):
        host += f":{port}"
    return host


def normal_address(address, drop=None, volatile=()):
    """An address written one standard way. drop(name) says which parameters to leave out."""
    try:
        p = urlsplit(address.strip())
        if p.scheme.lower() not in ("http", "https", "ws", "wss"):
            return address.strip().split("#")[0]
        q = _query_key(_pairs(p.query), drop or (lambda n: False), volatile)
        return f"{p.scheme.lower()}://{_host(p)}{_tidy(p.path or '/', _PATH_SAFE)}" + (f"?{q}" if q else "")
    except ValueError:                             # an address no parser accepts still needs a name
        return address.strip().split("#")[0]


def address_family(method, address):
    """'GET https://site/path': the request without its parameters."""
    return f"{method.upper()} {normal_address(address).partition('?')[0]}"


def _clean(value, drop, volatile, path="b:"):
    """A JSON value without sign-in values and without learned volatile fields."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if drop(str(k)) and not isinstance(v, (dict, list)) or path + str(k) in volatile:
                continue
            out[k] = _clean(v, drop, volatile, f"{path}{k}.")
        return out
    if isinstance(value, list):
        if path + "[]" in volatile:
            return []
        return [_clean(v, drop, volatile, path + "[].") for v in value]
    return value


def multipart_parts(body, content_type):
    """[(field name, file name, value bytes)] of an upload body. The random separator line the
    browser makes up for each upload is used to take the body apart and then forgotten."""
    m = re.search(r'boundary="?([^";,]+)"?', content_type or "", re.I)
    if m:
        mark = b"--" + m.group(1).strip().encode("latin-1", "replace")
    else:
        mark = body.split(b"\r\n", 1)[0]
        if not mark.startswith(b"--"):
            return None
    out = []
    pieces = (b"\r\n" + body).split(b"\r\n" + mark)
    if len(pieces) < 2:
        return None
    for piece in pieces[1:]:
        if piece.startswith(b"--"):
            break
        head, sep, value = piece.partition(b"\r\n\r\n")
        if not sep:
            continue
        head = head.decode("utf-8", "replace")
        name = re.search(r'[;\s]name="((?:[^"\\]|\\.)*)"|[;\s]name=([^;\s]+)', head, re.I)
        file = re.search(r'filename="((?:[^"\\]|\\.)*)"', head, re.I)
        out.append(((name.group(1) or name.group(2) or "") if name else "", file.group(1) if file else "", value))
    return out


# ---------------------------------------------------------------------------------------- GraphQL

def _graphql_items(value):
    """The GraphQL operations in a JSON body ([] when it is not GraphQL)."""
    items = value if isinstance(value, list) else [value]
    good = []
    for it in items:
        if not isinstance(it, dict):
            return []
        q = it.get("query")
        ext = it.get("extensions") if isinstance(it.get("extensions"), dict) else {}
        persisted = (ext.get("persistedQuery") or {}).get("sha256Hash") if isinstance(ext.get("persistedQuery"), dict) else None
        persisted = persisted or it.get("doc_id") or it.get("documentId") or it.get("queryId")
        looks = isinstance(q, str) and re.match(r"\s*(#[^\n]*\n\s*)*(query|mutation|subscription|fragment|\{)", q)
        if not (looks or (persisted and ("variables" in it or "operationName" in it or ext))
                or (it.get("operationName") and "variables" in it)):
            return []
        good.append((it, q if looks else "", str(persisted or "")))
    return good


def _graphql_text(q):
    return re.sub(r"\s+", " ", re.sub(r"#[^\n]*", " ", q)).strip()


def graphql_operations(body):
    """[(kind, name)] for each GraphQL operation in a request body: kind is "query", "mutation",
    "subscription", or "" when only a hash of the operation was sent. [] when it is not GraphQL."""
    value = _loads(_text(body)) if body else None
    out = []
    for it, q, _hash in _graphql_items(value) if value is not None else []:
        name = it.get("operationName") or ""
        found = re.findall(r"\b(query|mutation|subscription)\b\s*([A-Za-z_]\w*)?\s*[({@]", _graphql_text(q))
        kinds = {n: k for k, n in found}
        kind = kinds.get(name) or (found[0][0] if found else ("query" if q.strip().startswith("{") else ""))
        if any(k == "mutation" for k, _ in found) and name not in kinds:
            kind = "mutation"
        out.append((kind, name or (found[0][1] if found else "")))
    return out


# ------------------------------------------------------------------------------------------- body

def _text(body):
    return body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else str(body)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def body_key(body, content_type="", drop=None, volatile=()):
    """The name of a request's body: "" when it has none."""
    if body is None or len(body) == 0:
        return ""
    raw = body.encode("utf-8") if isinstance(body, str) else bytes(body)
    drop = drop or _dropper((), False)
    ct = (content_type or "").lower()
    if "multipart/" in ct:
        parts = multipart_parts(raw, content_type)
        if parts is not None:
            rows = sorted([n, f, _sha(v)] for n, f, v in parts if not drop(n) and "b:" + n not in volatile)
            return "form:" + _sha(_dump(rows).encode())
    text = None
    if len(raw) < 20_000_000:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = None
    value = _loads(text) if text else None
    if value is not None:
        ops = _graphql_items(value)
        if ops:
            rows = [[it.get("operationName") or "", _clean(it.get("variables") or {}, drop, volatile, "b:variables."),
                     h or _sha(_graphql_text(q).encode())] for it, q, h in ops]
            return "graphql:" + _sha(_dump(rows).encode())
        return "json:" + _sha(_dump(_clean(value, drop, volatile)).encode())
    if text is not None and ("x-www-form-urlencoded" in ct or (not ct and re.fullmatch(r"[\w.%\[\]~+-]+=[^\s]*", text))):
        return "form:" + _sha(_query_key(_pairs(text), drop, volatile, "b:").encode())
    return "raw:" + _sha(raw)


def _names(address, body, content_type):
    names = [n for n, _ in _pairs(urlsplit(address).query)] if "?" in address else []
    if body and "x-www-form-urlencoded" in (content_type or "").lower():
        names += [n for n, _ in _pairs(_text(body))]
    return names


def _key(method, address, body, content_type, volatile, keep_credentials):
    try:
        drop = _dropper(_names(address, body, content_type), keep_credentials)
    except ValueError:
        drop = _dropper((), keep_credentials)
    b = body_key(body, content_type, drop, frozenset(volatile))
    return f"{method.upper()} {normal_address(address, drop, frozenset(volatile))}" + (f" {b}" if b else "")


def canonical_key(method, address, body=None, content_type="", volatile=()):
    """The one name of a request: method, standard address and body, without sign-in values."""
    return _key(method, address, body, content_type, volatile, False)


def strict_key(method, address, body=None, content_type="", volatile=()):
    """Like canonical_key with sign-in values left in: tells apart two requests that differ only there."""
    return _key(method, address, body, content_type, volatile, True)


# ------------------------------------------------------------------------- learning what is volatile

def request_fields(address, body=None, content_type=""):
    """Every named value of a request, by the names canonical_key() takes as "volatile"."""
    out = {}

    def walk(v, path):
        if isinstance(v, dict) and v:
            for k, x in v.items():
                walk(x, f"{path}{k}" if not isinstance(x, (dict, list)) else f"{path}{k}.")
        elif isinstance(v, list) and v:
            for x in v:
                walk(x, path + "[]." if isinstance(x, (dict, list)) else path + "[]")
        else:
            out[path.rstrip(".")] = (out.get(path.rstrip("."), "") + "\n" + _dump(v)).strip()

    def put(prefix, pairs):
        for n, v in pairs:
            j = _loads(v) if v else None
            if j is not None:
                walk(j, f"{prefix}{n}.")
            else:
                out[prefix + n] = out[prefix + n] + "\n" + (v or "") if prefix + n in out else v or ""

    try:
        put("q:", _pairs(urlsplit(address).query))
    except ValueError:
        pass
    if body:
        ct = (content_type or "").lower()
        parts = multipart_parts(bytes(body), content_type) if "multipart/" in ct else None
        if parts is not None:
            for n, _f, v in parts:
                out["b:" + n] = _sha(v)
        else:
            value = _loads(_text(body))
            if value is not None:
                walk(value, "b:")
            elif "x-www-form-urlencoded" in ct:
                put("b:", _pairs(_text(body)))
            else:
                out["b:"] = _sha(body if isinstance(body, (bytes, bytearray)) else body.encode())
    return out


def differing_fields(a, b):
    """The field names whose values differ between two requests, or None when they do not even have
    the same fields (then they are different requests, not one request with a changing value)."""
    if a.keys() != b.keys():
        return None
    return sorted(k for k in a if a[k] != b[k])
