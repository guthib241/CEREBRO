<div align="center">

<a href="docs/mascot/"><img src="assets/cere/cere-bot.avif" width="210" alt="Cere, the CEREBRO mascot: a fluffy axolotl with beaded gills in the CEREBRO colours (rose, magenta, violet, blue, mint), looks around and hops"></a>
<br><sub>Meet <b>Cere</b>. <a href="docs/mascot/">Play with it</a>: it follows your mouse, turns when you drag it, and walks like a spider.</sub>

<img src="assets/cerebro-banner.svg" alt="CEREBRO: a complete offline copy of a website you log into" width="100%">

<p>
<a href="#run-it"><img alt="Python 3.10 or newer" src="https://img.shields.io/badge/python-3.10%2B-FF3B5C?style=flat-square&labelColor=000000"></a>
<a href="#run-it"><img alt="Runs on Windows, macOS and Linux" src="https://img.shields.io/badge/runs_on-Windows_%7C_macOS_%7C_Linux-F048D2?style=flat-square&labelColor=000000"></a>
<a href="#download-allowances"><img alt="Download limits respected" src="https://img.shields.io/badge/download_limits-respected-7466FF?style=flat-square&labelColor=000000"></a>
<a href="#when-something-goes-wrong"><img alt="Resumes where it stopped" src="https://img.shields.io/badge/resumes-where_it_stopped-2E9BFF?style=flat-square&labelColor=000000"></a>
<a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-29E0A4?style=flat-square&labelColor=000000"></a>
</p>

<a href="#run-it"><b>Run it</b></a>&emsp;
<a href="#how-it-works"><b>How it works</b></a>&emsp;
<a href="#what-you-get"><b>What you get</b></a>&emsp;
<a href="#every-option"><b>Options</b></a>&emsp;
<a href="docs/GUIDE.md"><b>Full guide</b></a>&emsp;
<a href="LICENSE"><b>License</b></a>

</div>

<br>

<img src="assets/cerebro-logo.svg" align="right" width="132" alt="The CEREBRO mark: a sliced C with five coloured tracts leaving through its opening">

CEREBRO opens a browser, signs in to a website you have an account on, and makes a complete copy that works without internet. It saves every page, tab and hidden section, and every worksheet, slide deck and resource pack. It was built for teacher-resource platforms, where the good material sits behind Download buttons, section tabs and daily download limits.

It is fast without cutting corners. Several agents work side by side, each in its own browser, and files download at your connection's full speed, so the time grows with the size of the site and shrinks as your connection gets faster. When the internet drops it waits and carries on, instead of skipping pages. It never goes over your download allowance and never presses anything that changes your account. It finishes with a report that says **COMPLETE**, or lists exactly what is still missing.

> [!TIP]
> **Play with it.** After you download CEREBRO, open [`docs/index.html`](docs/index.html) in your browser. It replays a full run you can scrub through, and the site map reacts to your mouse: the tracts bend away from the cursor, a click sends pulses down them, and hovering a file shows when it was saved.

## How it works

<img src="assets/cerebro-steps.svg" alt="The four steps: 1 Map, 2 List, 3 Download, 4 Check" width="100%">

<table align="center"><tr>
<td align="center"><img src="assets/cere/cere-bot-map.avif" width="110" alt="Cere looks left and right across the site"><br><sub><b>1 Map</b><br>looks round the site</sub></td>
<td align="center"><img src="assets/cere/cere-bot-list.avif" width="110" alt="Cere hops happily"><br><sub><b>2 List</b><br>happy with the list</sub></td>
<td align="center"><img src="assets/cere/cere-bot-download.avif" width="110" alt="Cere works busily"><br><sub><b>3 Download</b><br>busy saving</sub></td>
<td align="center"><img src="assets/cere/cere-bot-check.avif" width="110" alt="Cere celebrates with spinning ribbons"><br><sub><b>4 Check</b><br>all done</sub></td>
</tr></table>

| | Step | What happens |
|:-:|:--|:--|
| **1** | **Map** | Several **agents** visit the pages side by side, each page once. Each reads a page three ways: the page source, the page as shown, and the data the page loads in the background (what *Inspect › Network* shows). They follow every link and open every tab, section button, "Show more" and "Load more". They press Download and Print buttons only to see which file each one gives, and stop the request before it reaches the site, so **mapping never uses your download allowance**. Meanwhile the pages' **source code is read straight over the connection**, several pages at once, far ahead of the browsers. That finds the site's pages and the files they link to within minutes, so with no download limit to keep to, **downloads start right away and never wait for the browsers**. The browsers still visit every page, so nothing is left out; things are only found sooner. |
| **2** | **List** | It writes one list of everything it found, with counts: pages, documents, packs, presentations, images, videos and outside websites. You can check the list first and leave things out. |
| **3** | **Download** | It downloads several files at once (6 by default), at your connection's full speed. **Packs come first**, and a file that is already inside a pack is taken from the pack instead of being downloaded again. If the connection drops in the middle of a file, it carries on from where the file stopped. When your allowance is used up it stops, and the rest waits for the next run. |
| **4** | **Check** | It goes over every link in the offline copy. Each one opens the saved page or file, or the live site if that one wasn't saved, so no link leads nowhere. Then it compares what was saved with the list. The result is **COMPLETE**, or a list of exactly what is missing. |

### How fast

| On the test site | First version | Now |
|:--|--:|--:|
| 25 pages and 75 files, plain connection | 8 min 1 s | **32 s** |
| 611 MB of files over a **30 Mbps** connection | 11 min 50 s | **2 min 55 s** |
| The same over **60 Mbps** | | **1 min 30 s** |
| The internet drops for 15 s, the site sends "busy" errors, downloads break off half way | gave up after 4 of 67 pages | **all 67 pages and 211 files, in 1 min 38 s** |

The time follows your connection. 611 MB takes 2 min 43 s to come down a 30 Mbps line, and the whole run took 2 min 55 s, mapping included, because files download while the pages are still being mapped. By the same sum, **5 GB at 30 Mbps is about 23 minutes of downloading, so under half an hour in all**, and less on a faster connection. The pages take a second or two each, shared between the agents, so a site with very many pages takes longer; more agents (`--agents`) make that part faster. The test ran on a small 2-core computer with 2 agents; you can run it yourself with [`tests/`](tests/).

What makes it fast: no fixed pauses (after a click it waits only while something is loading), a press that starts nothing is over in a quarter of a second, analytics, ads and chat widgets are never loaded, and hidden browsers run at full speed.

A page counts as loaded once nothing new has arrived for half a second, leaving out videos that keep streaming, chat windows and analytics, so busy pages don't hold it up either.

## Watch it work

<img src="assets/cerebro-console.svg" alt="A run in the window: the sliced CEREBRO wordmark, sign-in, the four steps with one live progress line, the list of everything found, downloads packs first within a 20 a day allowance, and a summary that says Finished" width="100%">

In a terminal the window stays calm: the wordmark once, a line showing which of the four steps it's on, one short line per page or file, a single progress line at the bottom with the time left, and a summary at the end. Everything is in plain words. When the output goes to a file, or `NO_COLOR` is set, it prints plain text instead, and `log.txt` is always plain.

While it runs, open **`CHECKLIST.html`** in your browser. It shows the whole site as a tree (main site, sections, every page, every file), and each item ticks itself when it's done. It follows your computer's light or dark setting and updates itself every 10 seconds without losing your place; press **Live** to pause it while you read.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screens/checklist-dark.png">
  <img src="assets/screens/checklist-light.png" alt="CHECKLIST.html halfway through downloading: the four steps with Download highlighted, pages mapped 9 of 9, files saved 12 of 31 with a bar for each type, and the site as a tree with a tick or an empty ring beside every page and file" width="100%">
</picture>

## Run it

<img src="assets/cere/cere-bot-download.avif" width="120" align="left" alt="Cere, busy at work">

<br>

Three steps, and the first start sets up everything else by itself.

<br clear="left">

<img src="assets/cerebro-start.svg" alt="Start it in three steps: 1 install Python from python.org, 2 download this repository as a ZIP and unzip it, 3 double-click start_windows.bat or run bash start_mac_linux.sh" width="100%">

**You need** nothing but the download: the starter gets everything else itself. Google Drive for desktop is optional: save into your Drive folder and the copy is on every device you use.

1. Download this repository (**Code › Download ZIP**) and unzip it, for example onto your Desktop.
2. Start it:

| Windows | macOS and Linux |
|:--|:--|
| Double-click **`start_windows.bat`** in the unzipped folder (not inside the ZIP). | Open Terminal in the folder and run **`bash start_mac_linux.sh`**. |

The first start installs what's missing, by itself: **Python** and **ffmpeg** (through winget on Windows 10 and 11, or Homebrew on a Mac), Playwright with its Chromium browser, and three small libraries (requests, markdownify and Pillow). That takes a few minutes, once. Then the program asks its questions. If Python can't be installed automatically, it says so and tells you where to get it: [python.org/downloads](https://www.python.org/downloads/) (tick **Add python.exe to PATH**).

**Already have a copy from an older version?** Stop the old one (close its window), put the new files in place of the old ones, start it and give the **same save folder**. It carries on where the old one stopped: pages and files already done are not done again, the files are sorted into the type folders, the login is moved out of the folder, and at the end every link in the offline copy is fixed.

<details>
<summary><b>The questions it asks</b></summary>
<br>

Type the answers any way you like. Quotes and spaces are fine, and `https://` is added if you leave it out. Each answer is checked, and if something can't work it explains why and asks again.

1. **Website address**: the page you see after logging in, for example `https://site.com/dashboard`.
2. **Login page address**: press Enter if it's on the same website.
3. **Folder to save everything in**: it suggests your Google Drive folder if it finds one, and checks that it can save there.
4. **Download limit**: how many files your account may download per day. Press Enter if there's no limit.
5. **Stop after the list?** `y` lets you check the list before anything is downloaded.
6. **Hide the browser after you log in?** `y` is best for Remote Desktop and for running overnight.
7. **When the download limit is used up, wait and carry on by itself?** `y` keeps it going day after day without you.
8. **How many agents at the same time?** Each agent is a hidden browser working on its own pages. More is faster but needs a stronger computer. Press Enter for the suggestion it shows (about one for every two processor cores).
9. **Username** and **password**: you type these into the program on your own computer. The password stays hidden while you type and is never written to a file. It is kept in memory only while the program runs, so it can sign in again by itself if the site logs it out in the night. When you carry on from an earlier run (still signed in), it asks for them once at the start for the same reason; Enter skips it.

Yes/no questions also accept `ha`, `haan` and `nahi`.

Next time, it shows your answers and asks *"Use them again?"*: just press Enter. Answers are saved in `my_answers.json`, never the password.

</details>

A browser window opens and signs in, and the work starts by itself as soon as the site shows you're in: there's nothing to press. If the site asks for a code or a captcha, complete it **in that window**; it notices when you're done. (Enter in the black window starts it at once.) After that the browser hides itself (if you said `y` to question 6). When you run it again it checks whether you're still signed in from last time, and then just carries on.

## What you get

<img src="assets/cerebro-output.svg" alt="The website's sections and pages on the left. On the right, the SiteBackup folder fills: the offline website, the checklist, the list, the completeness check saying COMPLETE, and every file sorted by type" width="100%">

Everything goes into one folder, inside your Google Drive if you like. Each file lands in a folder for its type, in the website's own order, so it stays next to the rest of its lesson. Double-click **`OPEN WEBSITE OFFLINE.html`** to use the site without internet, or open **`CHECKLIST.html`** to see every page and file with a tick.

<details>
<summary><b>The whole folder, file by file</b></summary>
<br>

```
SiteBackup/                          (inside your Google Drive folder)
  OPEN WEBSITE OFFLINE.html          ← double-click to use the website offline
  Open website offline (Windows).bat ← the same, best quality
  CHECKLIST.html                     ← the whole site as a tree with tick boxes
  TO DO BY HAND.html                 ← only if something needs you: each item with its link
  LIST summary.html                  ← counts of everything found
  LIST.csv                           ← every file, one row each (opens in Excel)
  COMPLETENESS_CHECK.md              ← proof nothing was missed, or exactly what's left
  INDEX.md                           ← map of the whole site
  files_manifest.csv                 ← every saved file, with its size and page
  streamed_videos.csv                ← every Vimeo / YouTube video: page, link, and whether it's saved
  outside_websites.csv               ← every other website the pages link to
  ZIP_CONTENTS.csv                   ← what's inside each ZIP pack
  NOT_SAVED.md                       ← a short summary of anything not saved, and why
  NOT_SAVED.csv                      ← the same, one row per page or file

  Files/                             ← every downloaded file, one folder per type:
    PDF/   Microsoft documents/   Slides/   Videos/   ZIP files/   Images/   Audio/   Other/
                                       inside each, files follow the website's own order
                                       (unit, then lesson), so each file stays with its lesson
  site/                              ← each page's text and pictures, laid out like the website
  offline/                           ← the offline website; it opens the files from Files/
  source/                            ← the site's background data, CSS, JavaScript and fonts
```

</details>

### Everything it finds on a site, and what it saves

| On the website | What you get |
|:--|:--|
| <img src="assets/icons/documents.svg" width="20" height="20" alt="">&nbsp; Lesson plans, worksheets, templates, knowledge organisers, quizzes, tracking sheets, curriculum plans, checklists, teacher guides, parent letters (PDF and Word) | Every file, from links, **Download** buttons, **Print** buttons and **download menus**, so both the Word and PDF versions |
| <img src="assets/icons/packs.svg" width="20" height="20" alt="">&nbsp; "Download all resources", unit and resource packs (.zip) | Every pack, saved once even if it appears on many pages, plus `ZIP_CONTENTS.csv`. Files on the page that are inside the pack are taken out of it, with no extra downloads |
| <img src="assets/icons/slides.svg" width="20" height="20" alt="">&nbsp; Downloadable slide decks (PDF / PowerPoint) | Every file |
| <img src="assets/icons/presentations.svg" width="20" height="20" alt="">&nbsp; **Interactive presentations** with **Get started**, and classroom presentation mode | Stepped through **slide by slide**: a picture and the text of each slide, **one PDF of all slides**, and an offline slide viewer. It also opens **every hand-icon spot on every slide** and keeps a picture of what each one shows |
| <img src="assets/icons/pages.svg" width="20" height="20" alt="">&nbsp; Pages, tabs, section buttons, accordions, ⌄ buttons, "Show all", picture sliders, video buttons that swap a player, numbered result pages, "Load more" lists, "Read more" buttons, cards | The full text of every page, tab and section, screenshots, and an offline copy where **each of these works the way it does on the site**: every one is pressed once on the live page and what it changes is recorded, so the copy opens on the same tab, slides the same sections down and swaps in the same (saved) video |
| <img src="assets/icons/media.svg" width="20" height="20" alt="">&nbsp; Images, and the site's own audio and video files | Saved, also videos the site streams in pieces in its own player (HLS / DASH), once each, playing in that player offline |
| <img src="assets/icons/documents.svg" width="20" height="20" alt="">&nbsp; **Every other kind of file**: Excel and other office files, e-books, data and calendar files, archives and installers, design, 3D and CAD files, code, Scratch, GeoGebra and H5P files, and anything else a link or a button gives | Saved under its real name, sorted into the type folders |
| <img src="assets/icons/streamed.svg" width="20" height="20" alt="">&nbsp; Videos played through **Vimeo / YouTube / Wistia** and similar players | **Saved** (up to 1080p, or the best with `--video-quality best`; captions in every language), in `Files/Videos`; in the offline copy the page plays the saved file. Videos with copy protection (DRM) can't be saved and are listed in `streamed_videos.csv` |
| <img src="assets/icons/outside.svg" width="20" height="20" alt="">&nbsp; Links to other websites | Listed in `outside_websites.csv` (not visited) |
| <img src="assets/icons/quizzes.svg" width="20" height="20" alt="">&nbsp; Tests and quizzes | Questions and answer options. It never submits anything |
| <img src="assets/icons/source.svg" width="20" height="20" alt="">&nbsp; What **Inspect** and **View page source** show | The original page source, the page as shown, the data the site loads, and the site's CSS, JavaScript and fonts |

### Sites it knows well: Kapow

For **Kapow** (kapowinternational.com, kapowprimary.com) CEREBRO switches on an agent of its own, written from going through the site signed in. You give it the start page as usual and it does the rest:

- **Every page, nothing missed.** The site's own list of pages gives every lesson, presentation-mode page, resource, CPD video, collection and toolkit, including the Resources page's results that sit behind numbered buttons with no addresses.
- **Files under their real names.** Kapow's download links go through `file-download.php?file=…`, and CEREBRO fetches the real file behind each one directly. Header **Download** and **Download all resources** give their packs.
- **Presentations.** Kapow's presentations are Genially decks shown in a frame ("Page 1 of 5"). Each one is enlarged inside its lesson, the way the site's own full-screen button does it, and turned page by page with its own buttons to its real last page. Every picture that opens big, every window and every gallery dot is opened. Everything the presentation loads on the way (its page, scripts, styles, fonts, data, pictures, sounds) is kept, plus the pictures and sounds its data names. Opened with the **Open website offline** launcher, the deck then **runs as itself, animations and all**, in the lesson exactly where it was, with no internet. Opened as plain files, a picture of every page is shown instead, with working arrows, pictures and dots.
- **Videos.** The Teacher and Learner videos are Wistia players. Each one is saved the way the Wistia downloaders do it: Wistia's list of the video's files, the best .mp4 up to `--video-quality`, and its captions. If Wistia refuses that list, the list its own player fetched while the lesson was open is used. Offline, the saved video plays in every place the lesson shows it, including after pressing Teacher or Learner.
- **Presentation mode.** "Start teaching" is stepped through to the last slide (the date, intention, criteria, vocabulary, video, presentations, questions, evaluation), and "Prepare your lesson" opens those slides offline.
- **The lesson page as it is.** Watch / Have ready / Print / Teacher knowledge (whichever a lesson has), the Teacher and Learner video buttons, every slide-down section, "Show all", the pupils' work slider: all work offline.
- **Pop-ups.** The cookie banner (necessary cookies only), the "How to use" tour, tips and the connection check are closed. The live chat and Translate button, which can't work offline, are left out.
- **Never touched:** the presentation-mode slide chooser ("Choose what to show your class", "Add your slide image"), account and subscription pages, Add colleagues, the connection test, Upgrade, Send us feedback, the newsletter, Share and Copy link.

Use `--site-agent none` to treat it like any other site.

## What it never presses

<img src="assets/cerebro-never.svg" alt="A lesson page with Log out, Delete, Submit, Buy, Mark as complete, Like, Share, Assign and Download. The pointer tries Delete, Mark as complete and Assign, and each one is never pressed. Download is pressed while mapping, to see which file it gives, and the request is stopped before it reaches the site" width="100%">

Nothing on your account changes. CEREBRO never presses **Log out, Delete, Submit, Buy, Mark as complete, Like, Share** or **Assign**, and never opens a link that would log out, delete, buy, cancel, unsubscribe or reset a password. While mapping, an icon button that might change your account, such as a heart or "add to planner", lets nothing through.

## Download allowances

<img src="assets/cerebro-allowance.svg" alt="One run with an allowance of 20 a day: it maps 33 pages without downloading anything, writes the list, downloads packs first, takes 9 files out of packs for free, stops at 20, waits for midnight, gets the last 4 files at 00:10 and reports COMPLETE at 00:12" width="100%">

<img src="assets/cere/cere-bot-waiting.avif" width="120" align="right" alt="Cere waits sleepily until the download allowance resets">

Many teacher platforms allow only a certain number of downloads per day or month. CEREBRO respects that limit and never tries to get around it.

- **Mapping and listing use none of your allowance.** When it presses a Download button to see which file it gives, it stops the request before it reaches the site.
- In step 3 it counts **every file it downloads** and stops when your allowance is used up. Pages, text, screenshots and images don't count. A presentation saved slide by slide counts as one download.
- If the site says the limit is reached ("You have reached your daily download limit"), it stops at once, even if you didn't enter a number.
- **Packs come first**, because one pack holds many resources for a single download.
- With a limit set, it maps the whole site before it downloads anything, so the packs of the whole site come first. Files still download several at a time; the limit counts files, not speed.
- Run it again after your limit resets, with the same answers. It downloads exactly the files still waiting, never the same file twice, until the check says **COMPLETE**. If your allowance resets monthly, add `--limit-period month`.

## Videos from Vimeo, YouTube, Wistia and the like

CEREBRO saves these too: in step 3 it downloads every video that plays from Vimeo, YouTube, Wistia or a similar player (also Wistia players built by its script, with no iframe), a few at a time, into `Files/Videos`, with captions in every language the owner made. In the offline copy each page then plays the saved file instead of the online player, with no internet. It uses [yt-dlp](https://github.com/yt-dlp/yt-dlp), which installs itself the first time. `--no-player-videos` leaves them as links.

**The site's own video player too.** Many course sites play their videos in their own player, streamed in small pieces (HLS `.m3u8` or DASH `.mpd`). Like a stream-catching browser extension, CEREBRO watches every page for these while it works, also when the playlist has no telling name. Each video is saved once (not once per quality), named after its lesson. Stream links often stop working after a few minutes, so when one has run out CEREBRO opens the page again, presses play and takes the fresh link. Offline, the saved video plays inside the page's own player, with its captions.

**Videos come last, all together.** Pages, documents and every other file are saved first. Then all streamed videos are saved in one go: the site's own first, then Vimeo, YouTube and Wistia, three at a time. Each stream link is taken fresh right before its download, so none has run out.

**Quality:** up to 1080p by default (smaller files, faster). `--video-quality 720`, `1440`, `2160`, or `best` for the highest the owner made available (up to 4K / 8K).

Captions show when you open the copy with **Open website offline** (the browser blocks them on a double-clicked page).

Videos with copy protection (DRM) can't be saved; `streamed_videos.csv` lists them, and its last column says which videos are in the offline site. Save only videos you're allowed to keep: your account's terms with the site, and the video owner's rights, still apply.

**Have a video as a file already** (or one CEREBRO couldn't save)? Put it in **`SiteBackup/Files/Videos/Streamed videos`**, named by its id from `streamed_videos.csv` (the `save_your_file_as` column, for example `123456789.mp4`), anything with that id in it, or exactly its title. Then double-click **`add_videos_windows.bat`** (or `add_videos_mac_linux.sh`) and drag your SiteBackup folder into the window: it takes a few seconds, with no browser and no sign-in.

## When something goes wrong

<img src="assets/cere/cere-bot-oops.avif" width="130" align="right" alt="Cere works, stops for a moment with an exclamation mark, and gets back to work">

It keeps its progress in the `_agent_state` folder, so every page and file has its own status. A page is never mapped twice and a file is **never downloaded twice**, however many times you run it.

```mermaid
flowchart LR
    W(["Working"]) -->|"internet drops"| N["Every agent waits<br/>until it's back"]
    N -->|"same page, same file:<br/>a download carries on<br/>where it stopped"| W
    W -->|"site busy (error 5xx)<br/>or 'slow down'"| T["Waits a moment,<br/>tries again"]
    T --> W
    W -->|"still failing"| L["One more try<br/>at the end"]
    W -->|"browser crashes"| S["Saves everything,<br/>starts a fresh one"]
    S --> W
    W -->|"site logs it out"| R["Signs in again by itself"]
    R --> W
    W -->|"site wants a code<br/>or a captcha"| B["Opens the browser<br/>window for you"]
    B --> W
```

Nothing is skipped because the connection dropped: the page or file is tried again once the internet is back, and whatever still fails gets one more try at the end. A link to a page the site doesn't have (it answers "not found") is noted, not saved, and the same page reached through several addresses (one "Page not found" page behind many links, a redirect, an account page with ten tabs in its address) is saved once. A page that asks to sign in although you're signed in (one that isn't part of your account, like another plan's pages) is noted in `NOT_SAVED.md`, and the run carries on: it checks first that the rest of the site still works, so it never mistakes such a page for being signed out.

Press **Ctrl+C** at any time to stop. It saves everything, brings the checklist and the reports up to date, and closes. Start it again, press Enter to use the same answers, and it continues where it stopped, in the same step. If it ever has to give up, everything is written to `_agent_state/log.txt` inside your save folder: send that file if you need help.

What it couldn't do is listed at the end, in the window and in **`TO DO BY HAND.html`**. Only real problems go there (a file that failed 3 times, a page that never opened), each with the exact link, what to click and which folder to save the file in. **`NOT_SAVED.md`** starts with one short table, saved and not saved, for pages and files, then lists what wasn't saved and why; every address is in `NOT_SAVED.csv`.

## More

<details>
<summary><b>Run it all night on another PC (Remote Desktop)</b></summary>
<br>

1. Start it on that PC as above, answer `y` to questions 6 and 7, and log in.
2. When you see *"Signed in. The browser now works hidden"*, you can **close the Remote Desktop window** (the X at the top). That only disconnects, and the program keeps working. **Don't choose "Sign out"**: that closes everything.
3. It **keeps that PC from going to sleep** while it works. The PC must stay switched on and connected to the internet.
4. To check on it, connect again and look at the black window, or open `CHECKLIST.html`. If the save folder is in Google Drive, you can open the checklist from your laptop's Drive too.
5. If the PC restarted in the night (Windows updates do that), just start it again. It continues where it stopped.

How long it takes is set by two things that happen at the same time: the files take about as long as your connection needs for them, and the pages take a few seconds each, shared between the agents. A site with a download limit takes as many days as the limit needs.

</details>

<details>
<summary><b>Check the list before downloading</b></summary>
<br>

Answer `y` to *"Stop after the list?"* (or use `--review`) and it stops after step 2 and shows the counts. It also writes:

- **`LIST summary.html`**: how many pages, documents (by type), packs, presentations, images, videos and outside websites were found, page by page.
- **`LIST.csv`**: every file, one row each. To leave something out, **delete its row** in Excel and save the file as CSV (keep the `ID` column).

Then press **Enter** to start downloading. Or close the window and run it again whenever you're ready: it starts with the download.

</details>

<details>
<summary><b>Open the offline website</b></summary>
<br>

- **Simplest:** double-click **`OPEN WEBSITE OFFLINE.html`**.
- **Best quality:** double-click **`Open website offline (Windows).bat`** (Mac: `Open website offline (Mac-Linux).command`). This runs a tiny private web server on your computer so the copy behaves exactly like the real site.

In the offline copy, links and menus work, tabs and section buttons switch, Download and Print buttons open the saved file, the site's own videos play, and presentations open in a slide viewer (arrow keys, a click, or full screen). Every link opens the saved copy of its page or file. A link to something that wasn't saved opens the live site instead, so no link leads nowhere.

To keep it on your laptop without internet, right-click the `SiteBackup` folder in Google Drive for desktop and choose **Offline access › Available offline**.

</details>

<details>
<summary><b>What can't be copied</b></summary>
<br>

- **Videos with copy protection (DRM).** These can't be saved, so each one is listed with its title, page and link instead.
- **Protected (DRM) videos.** CEREBRO doesn't break that protection.
- **Features that need the website's server**, such as search, filters, submitting a test, progress tracking and comments. The pages look as they did, but those buttons can't work offline.
- **Things that only appear after typing or choosing a filter.** It doesn't type into search boxes or change filters. Resources are normally also reachable through unit and lesson pages, which it does visit.
- **Test answers the site never displays.** Questions and options are saved; it never submits a test to reveal answers.
- Pages on other websites are listed, not visited.
- Rarely, a site counts a download as soon as a button *asks* for the file's link. On such a site, mapping may use a few downloads of your allowance.

</details>

### Every option

Started with no website address (as `start_windows.bat` does), it asks its questions. Started with one, it uses these options instead:

```bat
python cerebro.py https://site.com/dashboard --login-url https://site.com/login ^
    --auto-login --out "G:\My Drive\SiteBackup" --max-downloads 20 --review
```

<details>
<summary><b>All options, with their defaults</b></summary>
<br>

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
| `--no-live-parts` | off | Don't record them (the offline copy then keeps one picture of each tab, as before) |
| `--live-budget S` | `150` | Most seconds spent recording one page's tabs, sections and sliders |
| `--no-source` | off | Don't save page source and background data |
| `--no-offline` | off | Skip the offline website and just save the content |
| `--no-images` `--no-videos` `--no-screenshots` | off | Leave those out |
| `--restart` | off | Ignore saved progress and start from scratch |
| `--relogin` | off | Log in again when continuing |

`python cerebro.py --help` prints the same list.

</details>

### Spin the wordmark

GitHub opens `.stl` files in a 3D viewer you can rotate and zoom: **[open the CEREBRO wordmark in 3D](assets/cerebro-wordmark.stl)**. It's the wordmark's eleven slices, each stepped back like a stack of scans.

## Keep it private, use it fairly

> [!IMPORTANT]
> Your login (the site's cookies) is **never kept in the `SiteBackup` folder**, so the folder is safe to keep in Google Drive or to share. It's kept in a private folder on your computer: `%LOCALAPPDATA%\CEREBRO` on Windows, `~/Library/Application Support/CEREBRO` on a Mac, `~/.local/state/cerebro` on Linux. When a run finishes, CEREBRO asks whether to **delete your login** from the computer, and whether to delete its working files too. Your choice, every time. A copy made by an older version that kept the login in `_agent_state` has it moved out on the next run. Sign-in data from the site, such as tokens, is never written into `source/` or the network logs.

Only use CEREBRO on a site whose content you're allowed to keep. Teacher-resource platforms usually license their materials for your own school's use, so keep the copy for that.

## License

CEREBRO is released under the [MIT License](LICENSE). The two fonts in `docs/assets/fonts` keep their own SIL Open Font License.

<br>

<div align="center">

<img src="assets/cere/cere-bot-walk.avif" width="480" alt="Cere swings its gills down into six spider legs and scuttles across">

<img src="assets/cerebro-footer.svg" alt="The CEREBRO mark with the site's tracts flowing into it from both sides. Every page. Every file. Offline. Free and open source, under the MIT License." width="100%">

<sub>The full manual, section by section, is in <a href="docs/GUIDE.md">docs/GUIDE.md</a>.<br>Cere is drawn with <a href="https://github.com/DominikScholz/open-bot-avatar">open-bot-avatar</a> (MIT), in its fluffy finish: <a href="docs/mascot/">docs/mascot</a>.</sub>

</div>
