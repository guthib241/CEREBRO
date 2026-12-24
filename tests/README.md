# Testing CEREBRO on a fake site

`fake_site.py` is a small members-only teaching site with the problems real sites have, on purpose:

- WordPress-style `/wp-content/uploads/...` logos, arrows and buttons on every page, a stylesheet with pictures and a font in it, and pictures that only load when scrolled to
- downloads through `/file-download.php?id=...`, each with its real file name
- the same "Page not found" page behind many links, an account page with ten tabs in its address, short links that redirect to lessons
- if you ask for them: the internet dropping for a while (`--outage START,SECONDS`), the site answering "busy" (`--fail PERCENT`), downloads breaking off half way (`--cut PERCENT`), and a connection of a set speed for everything (`--mbps`); a login that runs out after a number of page views (`--session-pages N`), pages your account can't open that always send you to the login form (`--walls`), section headers and video buttons that send progress requests when pressed but give no file (`--noisy-buttons`), a pupils'-work picture slider on every lesson (`--slider`), real one-slide-at-a-time presentations, some shared between lessons (`--decks`), and lessons playing an HLS stream in their own player, with links that expire (`--hls --token-ttl SECONDS`, needs ffmpeg and yt-dlp)

`check.py` starts the fake site, makes a copy of it with CEREBRO, and counts what matters: pages and files saved, links that lead nowhere, `/wp-content/...` links left as they were, links that go online although the page was saved, extra copies of the same page, and whether the login ended up inside the copy.

```bash
python tests/check.py --site "--subjects 2 --units 2 --lessons 4" -- --agents 2
python tests/check.py --site "--subjects 2 --units 2 --lessons 5 --file-kb 10000 --mbps 30" -- --agents 2
python tests/check.py --site "--subjects 4 --units 3 --lessons 4 --fail 8 --cut 10 --outage 25,15" -- --agents 2
```

No test ever reaches the internet. `no_internet/` cuts the programs a test starts, and their browser, off from everything but this computer. The lessons do show Vimeo and Wistia players under their real addresses, but the browser is sent to the fake site for those: it serves a tiny player and a tiny film (under 1 KB, it really plays) for each. `fake_ytdlp/` stands in for yt-dlp and fetches those films from the fake site; `players.pem` is a made-up certificate for the players' `https://` addresses. `check.py` also prints how many of these videos were saved, and every outside address Python asked for (there should be none). A test of your own only needs `tests/no_internet` first on the `PYTHONPATH` of what it starts, or `import no_internet` in itself.

These are the three runs in the README's speed table. Add `--old path/to/an/older/cerebro.py` to run another version against the same site. On a computer without a screen, set `CEREBRO_BROWSER` to a Chrome or Chromium to use that browser.

`fix_checks_v9_platform_hang.py` checks the starters (a Python that lets nobody add parts to it, an old Python, no internet), the files that open the offline copy, `LIST.csv` open in Excel, small drives, a certificate Python can't check, and stopping at the moment a wait begins. It prints PASS or FAIL for each (about half a minute).

## Kapow's agent

`kapow_site.py` is a small copy of how Kapow's pages are built (from going through the real site signed in): lessons with Watch / Have ready / Print / Teacher knowledge tabs, a Watch box whose Teacher / Learner buttons swap one player, Print links through `file-download.php?file=...`, "Download all resources" as a script link to `/`, slide-down sections, a sidebar whose parts open on their own, a pupils' work slider, a Genially-style presentation from another host ("Page N of M", a see-through layer over its buttons, a gallery, pictures and a window that open big), presentation-mode pages with a slide chooser that must never be pressed, a Resources page whose numbered pages are filled in by its script, the site's list of pages at `/wp-json/wp/v2/...`, a cookie banner, a connection check and a live chat. The Watch box and the lesson plan show Wistia players (`fast.wistia.net/embed/iframe/<id>`), presentation mode has the LI / SC / A-Z overlay buttons, and a Computer Science-style lesson shows a one-slide page of the site in a frame. `/_stats` counts what must never be visited or pressed.

Wistia is stood in for at `http://127.0.0.1:PORT/wistia` (`CEREBRO_WISTIA_HOST`): the video's file list, given only to requests from the lesson (and for one video only to its player in the browser), the .mp4 files and the captions. `fake_ytdlp/` is put first on the Python path and always refuses, so every video must be saved the Wistia way. The presentations refuse to open outside their lesson, so they must be captured in place.

```bash
python tests/kapow_units.py      # the video rules, with the exact titles a real run showed (seconds)
python tests/kapow_resume.py     # after kapow_check.py: a run that stopped before its presentations,
                                 # then --add from an Excel list, --redo-slides and --slides-only
```

```bash
python tests/kapow_check.py      # runs CEREBRO with --site-agent kapow and checks every part (about 2 minutes)
python tests/kapow_offline.py    # opens that offline copy with no network and uses it like a person would
```
