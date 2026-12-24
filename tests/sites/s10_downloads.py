"""downloads.test: files that are counted. The account may only download so many a day, so
everything must be fetched once and once only."""
from sites.base import Reply, Site, attachment, page, pack, pdf, saved_file, sha256, sheet, word_document

SITE = Site("downloads", "http://downloads.test/", ["downloads.test"], "counted downloads: attachments, a pack, a document")
D = "http://downloads.test"
ALLOWED = 8
SHEET = pdf("Fractions", "A half is bigger than a third.")
FILES = {   # address after the host: (name the site gives it, bytes, type)
    "/file-download.php?id=1": ("Fractions \u2013 worksheet.pdf", SHEET, "application/pdf"),
    "/file-download.php?id=2": ("Lesson plan.docx", word_document("Lesson plan", "Start with an apple."),
                                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "/packs/unit-1.zip": ("unit-1.zip", pack({"Fractions \u2013 worksheet.pdf": SHEET, "Answers.txt": b"One half.\n"}),
                          "application/zip"),
    "/export?what=marks": ("marks.csv", "Name,Mark\nAda,9\nBen,7\n".encode(), "text/csv"),
}
GUIDE = pdf("Guide for teachers", "Read this first.")


def counted(ask, name):
    """Counts the download. False once today's allowance is gone."""
    if ask.method == "HEAD" or not ask.headers.get("Range", "bytes=0-").startswith("bytes=0-"):
        return True                     # only a question, or the rest of a file already counted
    ask.count("counted: " + name)
    ask.count("counted downloads")
    return SITE.counts["counted downloads"] <= ALLOWED


@SITE.get("downloads.test/")
def home(ask):
    return page("Downloads", """<h1>Unit 1</h1><ul>
<li><a href="/file-download.php?id=1">Worksheet</a></li><li><a href="/file-download.php?id=2">Lesson plan</a></li>
<li><a href="/packs/unit-1.zip">Everything in one pack</a></li>
<li><a href="/docs/guide.pdf" target="_blank">Guide for teachers</a></li></ul>
<p><button id="marks">Export the marks</button> <a href="/again">The same files, listed again</a></p><p id="left"></p><script>
document.getElementById('marks').onclick = () => { location.href = '/export?what=marks'; };
</script>""")


@SITE.get("downloads.test/again")
def again(ask):
    return page("Listed again", """<h1>Listed again</h1><p><a href="/file-download.php?id=1">Worksheet</a>
<a href="http://downloads.test/file-download.php?id=2">Lesson plan</a> <a href="/docs/guide.pdf#page=1">Guide for teachers</a></p>
<button onclick="location.href='/file-download.php?id=1'">Download the worksheet</button>""")


def give(ask, address):
    name, body, kind = FILES[address]
    if not counted(ask, name):
        return page("Limit reached", "<h1>You have used today's downloads</h1><p>Come back tomorrow.</p>")
    return attachment(body, name, kind)


@SITE.get("downloads.test/file-download.php")
def by_number(ask):
    address = "/file-download.php?id=" + ask.query.get("id", "")
    return give(ask, address) if address in FILES else Reply("No such file", "text/plain", 404)


@SITE.get("downloads.test/packs/unit-1.zip")
def zipped(ask):
    return give(ask, "/packs/unit-1.zip")


@SITE.get("downloads.test/export")
def export(ask):
    return give(ask, "/export?what=marks")


@SITE.get("downloads.test/docs/guide.pdf")
def guide(ask):
    if not counted(ask, "guide.pdf"):
        return page("Limit reached", "<h1>You have used today's downloads</h1>")
    return Reply(GUIDE, "application/pdf", ranges=True)


sheet(SITE,
      pages=[{"address": D + "/", "must_show": ["Unit 1", "Guide for teachers"]},
             {"address": D + "/again", "must_show": ["Listed again"]}],
      states=[{"id": "take " + n, "page": D + on, "must_show": ["Listed again" if on == "/again" else "Unit 1"],
               "how": [{"download": css, "sha256": sha256(FILES[a][1]), "name": n}]}
              for a, n, on, css in (("/file-download.php?id=1", FILES["/file-download.php?id=1"][0], "/again", "button"),
                                    ("/export?what=marks", "marks.csv", "/", "#marks"))],
      files=[saved_file(D + a, b, n, counts=True) for a, (n, b, _) in FILES.items()] + [
          saved_file(D + "/docs/guide.pdf", GUIDE, counts=True)],
      limits=[{"counter": "counted: " + n, "most": 1, "means": f"times {n} was taken from the allowance"}
              for n in [n for n, _, _ in FILES.values()] + ["guide.pdf"]])
