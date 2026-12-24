"""pictures.test: pictures that only load when you get to them, and pictures in several sizes."""
from sites.base import Site, page, picture, saved_file, sheet

SITE = Site("pictures", "http://pictures.test/", ["pictures.test"], "lazy pictures, pictures in several sizes")
I = "http://pictures.test"
PNG = {}


def add(name, w=48, h=32):
    PNG[name] = SITE.asset(f"pictures.test/i/{name}.png", picture("pictures " + name, w, h), "image/png")
    return f"/i/{name}.png"


LAZY = [add(f"lazy-{i}") for i in range(1, 7)]
SCRIPTED = [add(f"scripted-{i}") for i in range(1, 4)]
SIZES = {w: add(f"view-{w}", w // 10, w // 15) for w in (480, 960, 1600)}
WIDE, NARROW = add("wide", 120, 40), add("narrow", 40, 60)
BACK, HOVER = add("behind"), add("hover")
SHAPES = '<svg xmlns="http://www.w3.org/2000/svg"><symbol id="star" viewBox="0 0 10 10"><path d="M5 0 6 4 10 4 7 6 8 10 5 7 2 10 3 6 0 4 4 4z"/></symbol></svg>'
SITE.asset("pictures.test/shapes.svg", SHAPES, "image/svg+xml")
SITE.asset("pictures.test/look.css", f"""#behind {{ height: 60px; background-image: url({BACK}) }}
#behind:hover {{ background-image: url({HOVER}) }}""", "text/css")
DOT = "data:image/gif;base64,R0lGODlhAQABAAAAACwAAAAAAQABAAA="


@SITE.get("pictures.test/")
def home(ask):
    return page("Pictures", '<h1>Pictures</h1><p><a href="/gallery">Gallery</a> <a href="/sizes">Sizes</a></p>')


@SITE.get("pictures.test/gallery")
def gallery(ask):
    far = "<div style='height:2500px'></div>"
    return page("Gallery", "<h1>Gallery</h1>" + far.join(
        f'<img loading="lazy" src="{a}" alt="" width="96" height="64">' for a in LAZY) + far + "".join(
        f'<img class="later" src="{DOT}" data-src="{a}" alt="" width="96" height="64">' for a in SCRIPTED) + """<p>The end</p><script>
const seen = new IntersectionObserver(es => es.forEach(e => {
  if (e.isIntersecting) { e.target.src = e.target.dataset.src; seen.unobserve(e.target); } }));
document.querySelectorAll('.later').forEach(i => seen.observe(i));
</script>""")


@SITE.get("pictures.test/sizes")
def sizes(ask):
    return page("Sizes", f"""<h1>Sizes</h1>
<img id="view" alt="" sizes="100vw" src="{SIZES[480]}" srcset="{', '.join(f'{a} {w}w' for w, a in SIZES.items())}">
<picture><source media="(max-width: 600px)" srcset="{NARROW}"><img id="art" src="{WIDE}" alt=""></picture>
<div id="behind"></div><svg width="20" height="20"><use href="/shapes.svg#star"/></svg>""",
                '<link rel="stylesheet" href="/look.css">')


ALL_SEEN = ("[...document.images].every(i => i.complete && i.naturalWidth > 0)"
            " && [...document.querySelectorAll('.later')].every(i => i.src === new URL(i.dataset.src, location).href)")
MUST = [n for n in PNG if n.startswith(("lazy", "scripted", "wide", "behind"))]
sheet(SITE,
      pages=[{"address": I + "/", "must_show": ["Gallery"]},
             {"address": I + "/gallery", "must_show": ["Gallery"]},
             {"address": I + "/sizes", "must_show": ["Sizes"],
              "must_run": "['view', 'art'].every(id => document.getElementById(id).naturalWidth > 0)"}],
      states=[{"id": "scrolled to the end", "page": I + "/gallery", "must_show": ["The end"], "must_run": ALL_SEEN,
               "how": [{"scroll": "img >> nth=" + str(i)} for i in range(len(LAZY) + len(SCRIPTED))]}],
      files=[saved_file(f"{I}/i/{n}.png", b, extra=n not in MUST) for n, b in PNG.items()] + [
          saved_file(I + "/shapes.svg", SHAPES.encode())])
