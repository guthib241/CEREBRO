"""Do the program (anysite/canon.py) and the extension (extension/core/key.js) give every request the same name?

  python tests/extension_key_check.py            check both sides against tests/key_cases.json
  python tests/extension_key_check.py --write    work out the expected names again from canon.py (after adding a case)

Every case in key_cases.json is a request with the names it must get. "same" lists cases that must share one name
(the same question asked in another way), "different" lists cases that must not. The JavaScript side runs in Node
when there is one; tests/extension_core_check.py runs the same cases inside the browser, in the extension itself.
"""
import base64
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from anysite import canon  # noqa: E402

FILE = HERE / "key_cases.json"
NAMES = ("canonical", "strict", "family", "fields")

# What the JavaScript side does with the same file: gives [{name, canonical, strict, family, fields}].
JS = """(K, cases) => cases.map(c => {
  const body = c.body_b64 !== undefined ? Uint8Array.from(atob(c.body_b64), x => x.charCodeAt(0)) : c.body !== undefined ? new TextEncoder().encode(c.body) : null;
  const a = [c.method, c.address, body, c.type || '', new Set(c.volatile || [])];
  return {name: c.name, canonical: K.canonicalKey(...a), strict: K.strictKey(...a), family: K.addressFamily(c.method, c.address),
    fields: K.requestFields(c.address, body, c.type || '')};
})"""


def load():
    return json.loads(FILE.read_text("utf-8"))


def names(case):
    """What canon.py calls this request."""
    body = base64.b64decode(case["body_b64"]) if "body_b64" in case else case["body"].encode() if "body" in case else None
    a = (case["method"], case["address"], body, case.get("type", ""))
    return {"canonical": canon.canonical_key(*a, volatile=case.get("volatile", ())), "strict": canon.strict_key(*a, volatile=case.get("volatile", ())),
            "family": canon.address_family(*a[:2]), "fields": canon.request_fields(*a[1:])}


def compare(data, got, side):
    """Problems found in what one side gave: {case name: names}."""
    out = []
    for c in data["cases"]:
        for n in NAMES:
            if got[c["name"]][n] != c["expect"][n]:
                out.append(f"{side}, {c['name']}: {n} is {got[c['name']][n]!r}, not {c['expect'][n]!r}")
    for group in data["same"]:
        if len({got[n]["canonical"] for n in group}) != 1:
            out.append(f"{side}: these should have one name: {', '.join(group)}")
    for group in data["different"]:
        if len({got[n]["canonical"] for n in group}) != len(group):
            out.append(f"{side}: these should have different names: {', '.join(group)}")
    return out


def in_node(cases):
    """The same cases through key.js, or None when this computer has no Node."""
    node = shutil.which("node")
    if not node:
        return None
    key = (HERE.parent / "extension/core/key.js").as_uri()
    code = (f"const K = await import({json.dumps(key)}); let s = ''; for await (const d of process.stdin) s += d;"
            f"process.stdout.write(JSON.stringify(({JS})(K, JSON.parse(s))));")
    r = subprocess.run([node, "--input-type=module", "-e", code], input=json.dumps(cases), capture_output=True, text=True, encoding="utf-8", timeout=120)
    if r.returncode:
        raise RuntimeError(r.stderr[-2000:])
    return {x["name"]: x for x in json.loads(r.stdout)}


def main():
    data = load()
    if "--write" in sys.argv:
        for c in data["cases"]:
            c["expect"] = names(c)
        FILE.write_text(json.dumps(data, indent=1, ensure_ascii=True) + "\n", "utf-8")
    problems = compare(data, {c["name"]: names(c) for c in data["cases"]}, "Python")
    js = in_node(data["cases"])
    if js:
        problems += compare(data, js, "JavaScript")
    for x in problems:
        print("  -", x)
    print(f"{'FAIL' if problems else 'PASS'}  {len(data['cases'])} requests named by Python" + (" and by JavaScript" if js else " (no Node here: JavaScript not checked)"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
