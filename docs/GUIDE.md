# CEREBRO guide

**A complete offline copy of a website you log into.** This is the full manual, section by section. For the short version, see the [README](../README.md). The program is `cerebro.py`.

**Contents:** [What you get](#what-you-get) · [1. Setup](#1-one-time-setup-about-10-minutes) · [2. Run it](#2-run-it) · [3. Check the list](#3-checking-the-list-before-downloading) · [4. Download limits](#4-download-limits-getting-everything-without-going-over) · [5. Nothing-missed check](#5-nothing-missed-check) · [6. No internet](#6-using-it-with-no-internet) · [7. Offline website](#7-opening-the-offline-website) · [8. What can't be copied](#8-what-cant-be-copied-listed-in-not_savedmd-and-the-check) · [9. Options](#9-advanced-options) · [Keep private](#keep-private)

---


This program opens a browser window, logs in to your site, and works in **four steps**:

1. **MAP**: several **agents** (hidden browsers, `--agents`) visit **every page** once, side
   by side, and find everything.
   * Meanwhile the pages' **source code is read straight over the connection**, several
     pages at once, far ahead of the browsers. That finds the site's pages and the files they
     link to within minutes. The browsers still visit every page, so nothing is left out.
   * With no download limit to keep to, files start downloading as soon as they are found,
     while the agents carry on with the pages. With a limit (or `--review`), it downloads
     nothing yet.
   * It reads each page three ways: the page source, the page as shown, and the data the
     page loads in the background (what *Inspect › Network* shows).
   * It follows every link and opens every tab, "Show more" and "Load more", and every
     **section button** on a lesson page (for example *Watch · Have ready · Print · Teacher
     knowledge · Cautions · Extend and explore*). It also opens the round **⌄ buttons** that
     hide a video or more content.
   * It also clicks **"Read more" buttons, cards and menus that aren't links**, to see which
     page they open.
   * It presses **Download buttons, Print buttons and download menus** to see what file each
     gives, but stops the request before it reaches the site, so **mapping never uses your
     download allowance**. That includes the **round download icons without words** next to
     each resource ("Activity: …", "Resource: …"). For icons like these, it lets nothing
     through that could change your account, so a heart, "add to planner" or similar icon does
     nothing.
   * It plays the site's own videos for a moment to see their files, the same way video
     download extensions do.
   * It also reads the site's sitemap, which lists pages that might not be linked anywhere.
2. **LIST**: it writes **one list of everything found, with counts**: pages, documents
   (PDF / Word / PowerPoint / Excel / ZIP packs), presentations, images, videos (Vimeo/YouTube included),
   videos and outside websites. You can check the list first, and leave things out.
3. **DOWNLOAD**: it downloads everything on the list **several files at once** (6 by
   default, `--downloads`), at your connection's full speed, so the faster the connection,
   the sooner it's done. If the connection drops in the middle of a file, it carries on from
   where the file stopped.
   * **"Download all resources" and other packs come first.** Then every file that is
     already inside a pack is **taken from the pack instead of being downloaded again**.
     One download covers the whole Print section. Anything not in the pack is still
     downloaded on its own, so nothing is missed.
   * It always stays **within your download allowance**, and whatever is left waits for
     the next run.
   * If a link has expired, it gets a fresh one. If a file came from a button, it presses
     the button again.
4. **CHECK**: it goes over **every link in the offline copy**: each one opens the saved
   page or file (also the site's own `/wp-content/...` style links to logos, arrows and
   buttons), or the live site if that one wasn't saved, so **no link leads nowhere**. Then it
   compares what was saved with the list. The result is **COMPLETE**, or a list of exactly
   what is missing.

| On the website | What you get |
|---|---|
| Lesson plans, worksheets, templates, knowledge organisers, quizzes, tracking sheets, curriculum plans, progression documents, mapping guides, checklists, teacher guides, parent letters (PDF and Word) | Every file, from links, **Download** buttons, **Print** buttons and **download menus** (so both the Word and PDF versions) |
| "Download all resources", unit / resource packs (.zip) | Every pack, saved once even if it appears on many pages, plus a list of what's inside (`ZIP_CONTENTS.csv`). The files on the page that are inside the pack are taken out of it (no extra downloads) |
| Downloadable slide decks (PDF / PowerPoint) | Every file |
| **Interactive presentations**: "Presentation: …" with **Get started**, and classroom presentation mode | Stepped through **slide by slide**: a picture of each slide, the text of each slide, **one PDF of all slides**, and an offline slide viewer. With **Show interactive elements**, it opens **every hand-icon spot on every slide** and keeps a picture of what each one shows: pop-ups, and slides you can only reach through a spot. Worksheets and videos shown on slides go on the list too |
| Pages, tabs, section buttons, accordions, ⌄ buttons, "Load more" lists, "Read more" buttons, cards | The full text of every page, tab and section, screenshots, and a working offline copy |
| Images, the site's own audio and video files | Saved, also videos the site streams in pieces in its own player (HLS / DASH), once each, playing in that player offline |
| **Every other kind of file**: Excel and other office files, e-books, data and calendar files, archives and installers, design, 3D and CAD files, code, Scratch, GeoGebra and H5P files, and anything else a link or a button gives | Saved under its real name, sorted into the type folders |
| Videos played through **Vimeo / YouTube / Wistia** and similar players | **Saved** (up to 1080p, or the best with `--video-quality best`; captions in every language), in `Files/Videos`; the offline page plays the saved file. Videos with copy protection (DRM) are listed in `streamed_videos.csv` |
| Links to other websites | The website and the links, in `outside_websites.csv` (not visited) |
| Tests and quizzes | Questions and answer options (it never submits anything) |
| What **Inspect / View page source** shows | The original page source, the page as shown, the data the site loads, and the site's CSS, JavaScript and fonts |

**What it never presses:** Log out, Delete, Submit, Buy, "Mark as complete", Like, Share or
Assign. Nothing on your account changes.

---

## What you get

```
SiteBackup/                          (inside your Google Drive folder)
  OPEN WEBSITE OFFLINE.html          ← double-click to use the website offline
  Open website offline (Windows).bat ← same, best quality (section 7)
  CHECKLIST.html                     ← the whole site as a tree with tick boxes (section 2)
  TO DO BY HAND.html                 ← only if something needs you: each item with its link
  LIST summary.html                  ← counts of everything found (opens in your browser)
  LIST.csv                           ← every file, one row each (opens in Excel)
  COMPLETENESS_CHECK.md              ← proof nothing was missed, or exactly what's left
  INDEX.md                           ← map of the whole site
  files_manifest.csv                 ← every saved file, with its size and page
  streamed_videos.csv                ← every Vimeo / YouTube video: page, link, and whether it's saved
  outside_websites.csv               ← every other website the pages link to
  ZIP_CONTENTS.csv                   ← what's inside each ZIP pack
  NOT_SAVED.md                       ← a short summary of anything not saved, and why
  NOT_SAVED.csv                      ← the same, one row per page or file

  Files/                             ← EVERY downloaded file, one folder for each type:
    PDF/                     units/art/lesson-3/Types of lines - activity.pdf …
    Microsoft documents/     units/art/lesson-3/Lesson plan.docx …   (Word, Excel)
    Slides/                  units/art/lesson-3/Bridget Riley/  slide 001.jpg …, all slides.pdf
                             (presentations saved slide by slide, and PowerPoint files)
    Videos/                  units/art/lesson-3/demo.mp4 …           (the site's own videos)
    ZIP files/               units/art/lesson-3/Lesson resources.zip …
    Images/   Audio/   Other/
                             Inside each type folder, files follow the website's own order
                             (unit → lesson), so each file stays with its lesson.

  site/                              ← each page's text and pictures, like the website:
    units/art/lesson-3/
      Lesson 3 Types of lines.md     ← all the text, every tab and section included
      test.md                        ← quiz questions and options
      screenshot.jpg, screenshot - tab 3 Print.jpg …
      page - as shown.html           ← the page as the browser showed it (Inspect › Elements)
      page - original source.html    ← exactly what "View page source" shows
      network log.json               ← every request the page made (Inspect › Network)
  offline/                           ← the offline website; it opens the files from Files/
  source/                            ← the site's background data, CSS, JavaScript and fonts
```

Ran an earlier version already? Stop it (close its window), put the new files in place of
the old ones, start it and give the **same save folder**. It carries on where the old one
stopped: pages and files already done are not done again, saved files are **moved into the
Files folders**, the login is moved out of the folder, and at the end every link in the
offline website is fixed.

## 1. One-time setup (about 10 minutes)

The starter (`start_windows.bat`, `start_mac_linux.sh`) installs what's missing by itself:
Python and ffmpeg (through winget on Windows 10 and 11, or Homebrew on a Mac), then the
browser and libraries it needs. Steps 1 and 2 are only for when that didn't work.

1. Install **Python 3.10 or newer** from https://www.python.org/downloads/
   (on Windows, tick **"Add Python to PATH"** during install).
2. Install **ffmpeg**, which is needed for videos that stream in pieces from the site itself.
   * Windows: open *Command Prompt* and run `winget install ffmpeg`
   * Mac: `brew install ffmpeg`
3. Install **Google Drive for desktop**: https://www.google.com/drive/download/
   Sign in. Your Drive then appears as a folder: `G:\My Drive` on Windows, or
   `Google Drive/My Drive` in Finder on a Mac.
4. Unzip this folder somewhere, for example your Desktop.

## 2. Run it

**Windows:** double-click `start_windows.bat` (in the unzipped folder, not inside the ZIP)
**Mac / Linux:** open Terminal in this folder and run `bash start_mac_linux.sh`

The first time, it checks that Python is installed and gets the parts it needs (a few
minutes). If Python is missing, it says so and tells you how to install it.

Then **the program asks its questions**. You can type the answers any way you like:
quotes and spaces are fine, and `https://` is added if you leave it out. It checks each
answer and asks again, with an explanation, if something can't work.
1. **Website address**: the page you see after logging in, e.g. `https://site.com/dashboard`
2. **Login page address**: just press Enter if it's on the same website
3. **Folder to save everything in**: it suggests your Google Drive folder if it finds one,
   and checks it can save there
4. **Download limit**: how many files your account may download per day (just press Enter
   if there's no limit)
5. **Stop after the list?**: `y` to check the list before anything is downloaded
6. **Hide the browser after you log in?**: `y` (best for Remote Desktop and overnight)
7. **When the download limit is used up, wait and carry on by itself?**: `y` to keep going
   day after day without you
8. **How many agents at the same time?**: each agent is a hidden browser working on its own
   pages. More is faster but needs a stronger computer. Press Enter for the suggestion it
   shows (about one for every two processor cores)
9. **Username** and **password**: you type these into the program on your own computer. The
   password stays hidden while you type and is never written to a file. It's kept only in
   memory while the program runs, so it can sign in again by itself if the site logs it
   out in the night. When you carry on from an earlier run (still signed in), it asks for
   them once at the start for the same reason; Enter skips it.

**Next time** it shows your answers and asks *"Use them again?"*: just press Enter.
(Your answers are saved in `my_answers.json`, never the password.)

A browser window opens and signs in, and the work starts by itself as soon as the site shows
you're in: there's nothing to press. If the site asks for a code or a captcha, complete it
**in that window**; it notices when you're done. (Enter in the black window starts it at
once.) After that the browser hides itself (if you said `y` to question 6). When you run it
again it checks whether you're still signed in from last time, and then just carries on.

**If something goes wrong**, the window stays open and says what happened in plain words. Everything is also written to
`_agent_state\log.txt` inside your save folder. If you need help, send that file.

### Running it all night on another PC (Remote Desktop)

1. Start it on that PC as above, answer `y` to questions 6 and 7, and log in.
2. When you see *"Signed in. The browser now works hidden"*, you can **close the Remote
   Desktop window** (the X at the top). That only *disconnects*: the agent keeps working.
   **Don't choose "Sign out"**, because that closes everything.
3. The agent **keeps that PC from going to sleep** while it works. The PC must stay switched
   on and connected to the internet.
4. To check on it, connect again and look at the black window, or open `CHECKLIST.html`.
   If the save folder is in Google Drive, you can open the checklist from your laptop's
   Drive too.
5. If the PC restarted in the night (Windows updates do that), just start it again. It
   continues where it stopped.

### Watching it work

* **In the window**, a line shows which of the four steps it's on (Map, List, Download,
  Check), each page and file gets one short line, and the bottom line keeps updating: a
  progress bar for all pages or all files, how many agents are busy, and, while downloading,
  the speed and about how long is left. If the internet drops, that line says so and for how
  long, and a line appears when it's back. At the end a summary shows what was saved and where.
  The colours and the CEREBRO wordmark appear only in a terminal. When the output goes to
  a file, or the `NO_COLOR` environment variable is set, it prints plain text with two
  progress bars instead:
  ```
  ALL PAGES [█████░░░░░░░░░░░]  33% 6/18  |  3 of 3 agents busy   12 files saved · 3.4 MB/s
  ALL FILES [██████████░░░░░░]  60% 18/30  |  3.6 MB/s  |  about 4 min left
  ```
  `_agent_state/log.txt` is always plain text.
* **`CHECKLIST.html`** (open it in your browser while it runs) shows the **main site → its
  sections → every page → every file**, each with a mark that **ticks itself** when it's
  done: a green tick for done, an empty ring for waiting, a spinning ring for the page it's
  on now, a red cross for what it couldn't do. Every level shows its counts ("6/6 pages ·
  12/12 files"), and every page has a link to open it on the site and to its offline copy.
  It updates itself every 10 seconds and keeps the sections you opened or closed and where
  you had scrolled. Press **Live** at the top to pause the updates while you read, and again
  to carry on. It follows your computer's light or dark setting.

**It remembers what it has done** (in the `_agent_state` folder). Every page and file has
its own status, so a page is never mapped twice and a file is **never downloaded twice**,
however many times you run it.

**If the internet drops**, every agent waits for it to come back (the window says so and
for how long), then carries on with the same page or file. Nothing is skipped because of it,
and a download carries on from where it stopped instead of starting over. If the site is busy
for a moment (an error 5xx) or asks to slow down, it waits and tries again. Pages and files
that still fail get **one more try at the end**.

**If something else goes wrong** (the browser crashes, an unexpected error), it saves
everything, waits 30 seconds and **carries on by itself from where it stopped**. It tries up
to 5 times in a row; as long as it keeps getting further, it keeps going. If the site logs it
out, it **signs in again by itself**, without stopping the run. Only if the site wants something
it can't do (a code, a captcha) does it open the browser window for you.

**A page that asks to sign in although you're signed in** (one that isn't part of your
account, like another plan's pages or the site's own admin pages) is noted in `NOT_SAVED.md`
and skipped: it checks that the rest of the site still works first, so it never mistakes such
a page for being signed out.

**The same page under several addresses** (one "Page not found" page behind many links, a
redirect, an account page with ten tabs in its address) is saved once, and links to the other
addresses open that copy. A link to a page the site doesn't have (it answers "not found") is
noted, not saved.

**What it couldn't do** is listed at the end, both in the window and in **`TO DO BY HAND.html`**.
Only real problems are listed: a file that failed 3 times, a page that never opened, or a
presentation it couldn't step through. Each one has **the exact link**, what to click, and
which folder to save the file in. Tick each one off as you do it: the page remembers the ticks. Files that are only waiting for your download allowance
aren't listed, because the agent gets those by itself next time.

**How long:** two things happen at the same time. The files take about as long as your
connection needs for them (5 GB at 30 Mbps is about 23 minutes of downloading), and the
pages take a few seconds each, shared between the agents. A faster connection or more agents
make it quicker. A site with a download limit takes as many days as the limit needs, so keep
the laptop plugged in and set it not to sleep.

**Stopping and continuing:** press **Ctrl+C** at any time. If the browser is in the middle
of something, it finishes that first (a second or two), then saves everything, brings
`CHECKLIST.html` and the other reports up to date, and closes. Start it again (press Enter
to use the same answers) and it **continues where it stopped**, in the same step, without
downloading anything twice.

## 3. Checking the list before downloading

If you answered `y` to "Stop after the list?", the program stops after step 2 and shows the
counts. It also writes:

* **`LIST summary.html`**: open it in your browser to see how many pages, documents (by
  type), packs, presentations, images, videos and outside websites were found, page by page.
* **`LIST.csv`**: every file, one row each. To leave something out, **delete its row**
  in Excel and save the file as CSV (keep the `ID` column).

Then press **Enter** to start downloading. Or close the window, and run the program
again whenever you're ready: it starts with the download.

## 4. Download limits: getting everything without going over

Many teacher platforms allow only a certain number of downloads per day or month. The
program respects that limit and never tries to get around it:

* **Mapping and listing use none of your allowance.** When it presses a Download button to
  see what file it gives, it stops the request before it reaches the site.
* In step 3 it counts **every file it downloads** (links, buttons, menus, files found in
  the page's data) and stops when your allowance is used up.
* A **presentation saved slide by slide counts as one download**. Pages, text, screenshots
  and images don't count. Worksheets that only appear inside a presentation's slides are
  downloaded in the same run, and they count like any other file.
* If the site says the limit is reached (for example "You have reached your daily
  download limit"), it stops downloading at once, even if you didn't enter a number.
* **Unit / resource packs come first**, because one pack holds many resources for a
  single download.
* **Run it again after your limit resets** (for example once a day) with the same answers.
  It downloads exactly the files still waiting, never the same file twice, until the check
  says **COMPLETE**. The offline copy then links to the new files automatically.
* Ran the earlier version of this program already? The new version keeps every file it
  saved and won't download those again.

If your allowance resets monthly instead of daily, add `--limit-period month`. If you'd
rather get everything at once, ask the platform whether your school licence includes a
bulk download or a higher limit.

## 5. "Nothing missed" check

At the end it:
* tries again **every page and file that failed** (expired links get a fresh link; files
  from buttons get the button pressed again; refused files are tried through the
  logged-in browser)
* points **every link in the offline copy** at the saved page or file, or at the live site
  if that one wasn't saved, and fetches again any logo, picture or style that failed before
* writes **`NOT_SAVED.md`**: one short table first (saved and not saved, for pages and
  files), then what wasn't saved and why; every address is in `NOT_SAVED.csv`
* checks every saved file is really on disk and not empty
* checks every page has its offline copy
* writes **COMPLETENESS_CHECK.md**: the list count next to the saved count for each type,
  and **COMPLETE**, or exactly what's missing (including files waiting for your allowance)

If it says NOT COMPLETE, run it again: it only picks up what's missing.

## 6. Using it with no internet

In Google Drive for desktop: **right-click the SiteBackup folder → Offline access →
Available offline**. Everything is then kept on your laptop as well as in Drive.

* Laptop low on space? Leave it "online only". The pages still open, and each file
  downloads from Drive when you open it (that needs internet once per file).

## 7. Opening the offline website

* **Simplest:** double-click **`OPEN WEBSITE OFFLINE.html`**.
* **Best quality:** double-click **`Open website offline (Windows).bat`** (Mac:
  `Open website offline (Mac-Linux).command`). This runs a tiny private web server on your
  laptop so the copy behaves exactly like the real site. Close the black window when done.

In the offline copy:
* links and menus work, **tabs and section buttons switch** (Watch, Print, Extend and
  explore …), and **"Read more" buttons and cards** open their pages
* on sites CEREBRO knows (Kapow), or with `--live-parts`, everything a page's own script opens
  and closes works **exactly as on the site**: the same tab is open first, sections slide down and
  up, "Show all" turns into "Show less", the pupils' work slider moves with its arrows and dots,
  the Teacher / Learner video buttons swap in the saved video, and numbered result pages change
* a **Genially presentation sits in the page where it was**: its own arrows turn the pages, a
  picture opens big when clicked, gallery dots show their pictures, and the ☝ button shows what
  can be clicked
* **Download and Print buttons open the saved file**; a download menu shows its saved versions
* the site's own videos play from the saved copies
* a presentation's own **Get started** and full-screen buttons, and the blue **▶ Slides**
  button, open it in the slide viewer. Arrow keys or a click move through it, and there's a
  "Full screen" button. The pictures of interactive elements come right after their slide.

### Chrome shows downloads with random names like `167aee63-e710-…`

That's normal. When the agent presses a real Download button (step 3), its own Chrome window
first keeps the file in a temporary Windows folder under a random ID name, and that is what
Chrome's download list shows. The agent copies each file straight into `Files/` under its
**real name** (check `files_manifest.csv`: name, size and page of every file). The random-name
copies are deleted when the agent's browser closes. Nothing goes into your own Downloads
folder. If the agent was force-closed, a few random-name copies can stay in Windows' Temp
folder; they're safe to delete.

## 8. What can't be copied (listed in NOT_SAVED.md and the check)

* **Videos with copy protection (DRM).** These can't be saved; the program lists each
  one (title, page and link) instead. If you need them offline, ask the platform whether
  it can give you the files.
* **Protected / encrypted videos (DRM).** The program doesn't break that protection.
* **Features that need the website's server**, such as search, filters, submitting a test,
  progress tracking and comments. The pages show everything as it looked, but those
  buttons can't work offline.
* **Things that only appear after typing or choosing a filter.** It doesn't type into
  search boxes or change filters. Resources are normally also reachable through unit and
  lesson pages, which it does visit. If the check is COMPLETE but you know something is
  missing, use `--only-under` with that part of the site.
* **Test answers the site never displays.** Questions and options are saved; it never
  submits a test to reveal answers.
* Only pages on the same website are copied. Other websites are listed, not visited.
* Rarely, a site counts a download as soon as a button *asks* for the file's link. On such a
  site, mapping may use a few downloads of your allowance.

## Kapow: what its own agent does

> **A run that stopped early** (a full drive, a closed window): run the same command on the same folder.
> It carries on, and it also reads the pages it saved for presentations it hadn't saved yet. To have
> every presentation saved again with the newest version, add `--redo-slides`; to do only the
> presentations, add `--slides-only`. Pages or files a missing-files list names can be given with
> `--add "MISSING FILES LIST.xlsx"`.

> **Presentations offline.** Open the copy with **Open website offline (Windows).bat** or
> **Open website offline (Mac-Linux).command**: Kapow's presentations then run as themselves, with
> their animations, from the files kept while CEREBRO went through them (a small helper,
> `cb-replay-sw.js`, answers their requests). Opened by double-clicking the pages instead, each
> presentation shows a picture of every page.

Give CEREBRO the Kapow start page (for example `https://www.kapowinternational.com/dashboard/`) and
sign in as usual. It recognises the site and switches on what it knows about it:

1. **Every page.** It reads the site's own list of pages (lessons, presentation-mode pages,
   resources, CPD videos, collections, toolkits, FAQs), so nothing behind a numbered button or a
   menu is missed. The subjects your account can't open are listed as walled, not saved.
2. **Lesson pages.** It closes the cookie banner (necessary cookies only), the tour and the
   connection check, presses every tab (lessons don't all have the same ones), both video buttons,
   every slide-down section and the pupils' work slider once, and records what each changes. The
   Print tab's files are fetched straight from where `file-download.php` points, under their real
   names. Header **Download** and **Download all resources** give their packs.
3. **Presentations.** Each Genially deck ("Page 1 of 5") is opened on its own, 1280 × 720, and
   turned with its own buttons to the last page. On each page it opens every picture, window and
   gallery dot and keeps a picture of each. You get a PDF of all pages, the text, and the
   presentation in place in the offline lesson. A deck used on several lessons is saved once.
4. **Presentation mode.** "Prepare your lesson → Go to step 2 → Start teaching", then every
   slide, with the LI / SC / A-Z overlays. The slide chooser is never touched (it changes what
   your class sees).
5. **Never touched:** account and subscription pages, Add colleagues, the connection test,
   Upgrade, Send us feedback, the newsletter, Share and Copy link, the live chat.

`--site-agent none` turns it off.

## 9. Advanced options

Started with no website address (as `start_windows.bat` does), it asks its questions.
Started with one, it uses these options instead:

```
python cerebro.py https://site.com/dashboard --login-url https://site.com/login ^
    --auto-login --out "G:\My Drive\SiteBackup" --max-downloads 20 --review
```

| Option | Default | What it does |
|:--|:--|:--|
| `URL` | asks | The start page, the one you see after logging in |
| `--out FOLDER` | `SiteBackup` | Where to save. Point it inside your Google Drive folder |
| `--login-url URL` | start page | The login page, if it's different |
| `--auto-login` | off | Types your username and password in for you. It asks for them (password hidden), or reads `SITE_USER` and `SITE_PASS` |
| `--review` | off | Stop after the list so you can check it |
| `--list-only` | off | Only map the site and make the list; download on a later run |
| `--max-downloads N` | `0` (no limit) | Your download allowance per period; the rest waits for the next run |
| `--limit-period` | `day` | When your allowance resets: `day`, `week`, `month` or `run` |
| `--agents N` | about one for every two processor cores (2 to 6) | How many agents (hidden browsers) work side by side. More is faster but needs a stronger computer |
| `--downloads N` | `6` | How many files download at the same time |
| `--download-delay S` | `0` | Seconds each download lane waits after a file, to go easy on a slow site |
| `--scouts N` | `4` | Pages whose source code is read at the same time, ahead of the browsers |
| `--no-scout` | off | Don't read the source ahead; only the browsers find things |
| `--keep-trackers` | off | Let pages load their analytics, ads and chat widgets (left out by default) |
| `--forget-login` | off | At the end, delete the saved login from this computer without asking |
| `--keep-login` | off | At the end, keep the saved login without asking |
| `--keep-going` | off | When the limit is used up, wait for it to reset and carry on |
| `--hide-browser` | off | After you sign in, work with a hidden browser |
| `--headless` | off | Hide the browser window from the start (only after a first run that saved the login) |
| `--only-under PATH` | whole site | Only pages whose address starts with this, e.g. `/units/` |
| `--also-host HOST` | none | Treat another domain as part of the site (repeatable) |
| `--skip REGEX` | none | Leave out matching pages, e.g. `"forum\|blog"` |
| `--max-pages N` | `0` (no limit) | Stop mapping after this many pages |
| `--max-depth N` | no limit | How many links deep to follow from the start page |
| `--delay S` | `0` | Extra seconds to wait on each page while mapping (it already waits until the page has loaded) |
| `--workers N` | `8` | Design files (CSS, pictures, fonts) each agent fetches at the same time |
| `--max-expand N` | `150` | Most accordions and "Show more" sections opened per page |
| `--max-load-more N` | `100` | Most presses of "Load more" per page |
| `--max-buttons N` | `150` | Most download and video buttons pressed per page while mapping |
| `--max-explore N` | `80` | Most "Read more" buttons and cards tried per page |
| `--max-slides N` | `300` | Most slides per presentation |
| `--slide-wait MS` | `900` | Milliseconds to wait after moving to the next slide |
| `--max-hotspots N` | `10` | Most interactive elements opened per slide |
| `--no-hotspots` | off | Don't open interactive elements, only the slides themselves |
| `--min-image-bytes N` | `0` | Skip images smaller than this, e.g. `3000` to drop tiny icons |
| `--rclone REMOTE` | none | Upload with rclone when finished, e.g. `gdrive:SiteBackup` |
| `--no-buttons` `--no-explore` `--no-tabs` `--no-slides` `--no-sitemap` | off | Skip that part of mapping |
| `--add ADDRESS_OR_FILE` | none | More to save on a run: a page or file address, or a file of addresses (`.txt`, `.csv`, or an Excel list such as a missing-files list). Pages not saved yet are visited and saved, files are saved; what is saved already is skipped |
| `--slides-only` | off | Step 3 does only the presentations (slide decks, presentation mode). On a folder made before, nothing else is fetched again |
| `--redo-slides` | off | Save every presentation again from the start with what this version does; the copy saved before stays until the new one is in |
| `--site-agent NAME` | `auto` | Use what CEREBRO knows about a particular site: `auto` (by its address), `kapow`, or `none` |
| `--live-parts` | on for sites it knows | On any other site too: record tabs, slide-down sections, sliders, video buttons and numbered pages so they work offline exactly as on the site |
| `--no-live-parts` | off | Don't record them |
| `--live-budget S` | `150` | Most seconds spent recording one page's tabs, sections and sliders |
| `--no-source` | off | Don't save page source and background data |
| `--no-offline` | off | Skip the offline website and just save the content |
| `--no-images` `--no-videos` `--no-screenshots` | off | Leave those out |
| `--restart` | off | Ignore saved progress and start from scratch |
| `--relogin` | off | Log in again when continuing |

`python cerebro.py --help` prints the same list.

## Keep private
Your login (the site's cookies) is **never kept in the SiteBackup folder**, so the folder is
safe to keep in Google Drive or to share. It's kept in a private folder on your computer:
`%LOCALAPPDATA%\CEREBRO` on Windows, `~/Library/Application Support/CEREBRO` on a Mac,
`~/.local/state/cerebro` on Linux. When a run finishes, it asks:

* **Delete your login from this computer now?** `y` deletes it; you sign in again next time.
* **Also delete CEREBRO's working files for this copy?** (only when the check says COMPLETE)
  `y` leaves just the copy itself; `n` keeps the progress notes, so a later run only fetches
  what's new.

`--forget-login` and `--keep-login` answer the first question for you. A copy made by an
older version that kept the login in `_agent_state` has it moved out on the next run.
Sign-in data from the site, such as tokens, is never written into `source/` or the network
logs.

Only use this on a site whose content you're allowed to keep. Teacher resource platforms
usually license their materials for your own school's use, so keep the copy for that.

## Videos from Vimeo, YouTube, Wistia and the like

CEREBRO saves these too: in step 3 it downloads every video that plays from Vimeo, YouTube, Wistia or a similar player (also Wistia players built by its script, with no iframe), a few at a time, into `Files/Videos`, with captions in every language the owner made. In the offline copy each page then plays the saved file instead of the online player, with no internet. It uses [yt-dlp](https://github.com/yt-dlp/yt-dlp), which installs itself the first time. `--no-player-videos` leaves them as links.

**The site's own video player too.** Many course sites play their videos in their own player, streamed in small pieces (HLS `.m3u8` or DASH `.mpd`). Like a stream-catching browser extension, CEREBRO watches every page for these while it works, also when the playlist has no telling name. Each video is saved once (not once per quality), named after its lesson. Stream links often stop working after a few minutes, so when one has run out CEREBRO opens the page again, presses play and takes the fresh link. Offline, the saved video plays inside the page's own player, with its captions.

**Videos come last, all together.** Pages, documents and every other file are saved first. Then all streamed videos are saved in one go: the site's own first, then Vimeo, YouTube and Wistia, three at a time. Each stream link is taken fresh right before its download, so none has run out.

**Quality:** up to 1080p by default (smaller files, faster). `--video-quality 720`, `1440`, `2160`, or `best` for the highest the owner made available (up to 4K / 8K).

Captions show when you open the copy with **Open website offline** (the browser blocks them on a double-clicked page).

Videos with copy protection (DRM) can't be saved; `streamed_videos.csv` lists them, and its last column says which videos are in the offline site. Save only videos you're allowed to keep: your account's terms with the site, and the video owner's rights, still apply.

**Have a video as a file already** (or one CEREBRO couldn't save)? Put it in **`SiteBackup/Files/Videos/Streamed videos`**, named by its id from `streamed_videos.csv` (the `save_your_file_as` column, for example `123456789.mp4`), anything with that id in it, or exactly its title. Then double-click **`add_videos_windows.bat`** (or `add_videos_mac_linux.sh`) and drag your SiteBackup folder into the window: it takes a few seconds, with no browser and no sign-in.

