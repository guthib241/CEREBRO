# Testing CEREBRO on a fake site

`fake_site.py` is a small members-only teaching site with the problems real sites have, on purpose:

- WordPress-style `/wp-content/uploads/...` logos, arrows and buttons on every page, a stylesheet with pictures and a font in it, and pictures that only load when scrolled to
- downloads through `/file-download.php?id=...`, each with its real file name
- the same "Page not found" page behind many links, an account page with ten tabs in its address, short links that redirect to lessons
- if you ask for them: the internet dropping for a while (`--outage START,SECONDS`), the site answering "busy" (`--fail PERCENT`), downloads breaking off half way (`--cut PERCENT`), and a connection of a set speed for everything (`--mbps`); a login that runs out after a number of page views (`--session-pages N`), pages your account can't open that always send you to the login form (`--walls`), section headers and video buttons that send progress requests when pressed but give no file (`--noisy-buttons`), a pupils'-work picture slider on every lesson (`--slider`), real one-slide-at-a-time presentations, some shared between lessons (`--decks`), and lessons playing an HLS stream in their own player, with links that expire (`--hls --token-ttl SECONDS`)

`check.py` starts the fake site, makes a copy of it with CEREBRO, and counts what matters: pages and files saved, links that lead nowhere, `/wp-content/...` links left as they were, links that go online although the page was saved, extra copies of the same page, and whether the login ended up inside the copy.

```bash
python tests/check.py --site "--subjects 2 --units 2 --lessons 4" -- --agents 2
python tests/check.py --site "--subjects 2 --units 2 --lessons 5 --file-kb 10000 --mbps 30" -- --agents 2
python tests/check.py --site "--subjects 4 --units 3 --lessons 4 --fail 8 --cut 10 --outage 25,15" -- --agents 2
```

These are the three runs in the README's speed table. Add `--old path/to/an/older/cerebro.py` to run another version against the same site. On a computer without a screen, set `CEREBRO_BROWSER` to a Chrome or Chromium to use that browser.
