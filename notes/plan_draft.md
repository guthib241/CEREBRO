# CEREBRO build plan (draft for attack)

## Goal, in the owner's words
"Fully working. Able to make any site offline. Anything on it will also be offline like that."

## What exists today (cerebro.py, 11,165 lines, Python + Playwright)
- Four steps: Map (several browser threads, scouts over HTTP), List, Download (within a download allowance), Check.
- The offline copy is a static HTML snapshot per page with links rewritten, plus CEREBRO's own injected script that re-implements behaviours it recorded (tabs, slide-down sections, sliders, video swaps): `record_live_parts`, `add_snippet`.
- One exception already works the other way: Genially presentations. Everything the presentation's frame loaded (GET, status 200) is kept in a content-addressed store (`Files/Slides/_live/<sha1>`), listed in a manifest (`live.json`: url -> file, plus url-without-query -> file), and a service worker (`CB_REPLAY_SW_JS`, cerebro.py lines 1559-1636; `live_bodies` / `save_live` at 6289-6391) answers the presentation's requests from that store, so it "runs as itself" offline. Only when served by a small local web server, not from file://.
- Safety is label-and-address regexes plus a click guard (`guard`, line 4332) that is only switched on for some pressing paths. An audit found unguarded paths, the login cookie written into the save folder during video downloads, allowance bookkeeping errors across midnight, `--add` bypassing scope rules.
- State is one progress.json rewritten whole. Tests are scripts against two fake sites; one of them reaches the real internet.

## The idea
A website is (1) what the server sent to the browser and (2) what the server would compute if asked something new. (1) can be recorded and played back exactly, so the site's own code runs offline unchanged. (2) cannot be copied, but most of it can be asked in advance (every page of results, every filter value) or replaced locally (search). So: record everything, explore everything, play it back as itself, stand in for the rest, and prove the result with the network cut.

## Five engines

### 1. Recorder
- Record every exchange on every page and during every interaction, all frames, all origins: method, address, request body, status, response headers, response body. Through Playwright/CDP network events, written as it goes (crash-safe), not a HAR at the end.
- Store: content-addressed blobs (sha256, deduplicated) + an index in SQLite (one row per exchange: page, state, method, address, canonical key, request-body hash, status, headers, body hash, time, frame).
- Partial content (206) is completed by fetching the whole resource once.
- Sign-in data is removed by VALUE, not by address pattern: the password, every cookie value and every Authorization token the program has seen are redacted wherever they appear (addresses, headers, bodies). Set-Cookie and Authorization headers are never stored.
- Export to standard WACZ/WARC so the archive opens in other replay tools.

### 2. Explorer
- One explorer replaces the separate passes (open_hidden_sections, click_load_more, discover_buttons, explore_clicks, record_live_parts, step_slides).
- Each page is a graph of states. State = hash of address + visible DOM skeleton. Actions = links, buttons, roles, and any element with a click listener (found through CDP DOMDebugger.getEventListeners, not labels), plus scroll and hover. Breadth-first with de-duplication by state hash and a budget per page.
- Single-page apps: history.pushState / replaceState / hashchange are watched so routes become pages.
- Asking the server in advance: follow "next" to the end, try every value of each filter control (single values, pairs within a budget). Typed search is not enumerated; it is replaced (engine 4).
- "Show me" mode: a visible browser where the person clicks through anything the explorer missed while the recorder keeps recording.
- Site profiles: the Kapow agent generalised into declarative recipes (what to skip, what is safe, where the page list is), with auto-detection of common platforms (WordPress/LearnDash, Moodle, Canvas, Teachable, Thinkific, Kajabi, Notion, Confluence, GitBook, Docusaurus, generic React/Vue/Angular apps).

### Safety gate (part of the explorer)
- Every action goes through one gate; no pressing path bypasses it.
- Read-only at the network layer while exploring: every non-GET request is held; it goes out only if classified as a read (GraphQL query not mutation, known read shapes, a profile allow-list, action names like load_more/get_/fetch_/filter/search for admin-ajax). Everything else is blocked and the control is marked "would change something, not pressed". Dangerous GET addresses are blocked the same way.
- Download allowance: a ledger in SQLite with a timestamp per counted download; "used this period" is computed from the ledger (fixes the midnight and restart errors).

### 3. Player
- A small local server bundled with the app serves the copy at http://localhost:PORT, with one service worker that intercepts every request from the copy's pages (same-origin and cross-origin) and answers from the store. This generalises CB_REPLAY_SW_JS from one presentation to the whole site.
- Other origins' frames are served under the local origin (a path prefix per original origin) so the service worker controls them.
- Injected at replay (and at capture, so requests repeat): clock pinned to the capture time, seeded Math.random, the site's own service-worker registration blocked, analytics/beacons stubbed.
- Browser storage (localStorage, sessionStorage, IndexedDB) is snapshotted at capture and restored at replay with credentials neutralised (a JWT keeps its claims, loses its signature).
- Request matching ladder: exact (method + address + body hash) -> address without volatile parameters (learned at capture: timestamps, nonces, signatures, expiry) -> canonical POST/GraphQL body (sorted keys, operationName + variables) -> the exchange recorded on the same page/state -> miss. A miss returns a marked response, shows "this part was not saved, open online", and is logged.
- Byte ranges served from whole files. HLS/DASH manifests and segments replayed to the site's own player; pre-downloaded MP4 swap kept as fallback. WebSocket: a page-level WebSocket shim plays back recorded frames (service workers cannot see WebSockets). Server-sent events replayed through the service worker.
- Double-click (file://) still opens the static snapshot, as today.

### 4. Stand-ins
- Search: a local full-text index over page text and document text (PDF, Office); the site's own search box is routed to local results.
- Filters, sorting, pagination: answered by replay because the explorer asked in advance.
- Anything that writes (submit, comment, mark complete, buy): never sent; offline it is inert with a short "needs the live site" note.
- DRM video: listed, never broken.

### 5. Prover
- After capture, open the copy with the network cut, revisit every page, replay every recorded action, and compare with what was seen live: unanswered requests, picture difference per state, text difference, console errors, media actually playing, every link resolving.
- Result: a fidelity score per page and overall. Misses are re-captured automatically (capture -> prove -> re-capture misses, until nothing new).
- COMPLETE is only said when the offline replay matched with the network cut.

## Foundations
- Fix the audit's confirmed defects first.
- Package layout: recorder, explorer, safety, player, standins, prover, store, ui, cli, profiles, legacy. New engines are new modules from day one; old code moves over piece by piece under tests (no big-bang rewrite). Python + Playwright stay.
- SQLite (WAL) replaces progress.json.
- "The gauntlet": small fixture sites, one per web feature (pushState + GraphQL POST app, infinite scroll, pagination API, filters, signed addresses that expire, HLS with tokens, cross-origin frames, WebSocket feed, localStorage auth guard with JWT expiry, ASP.NET postbacks, lazy images, shadow DOM, cache-busting parameters, a PWA with its own service worker, a download counter, buttons that count presses). Pass rule comes from the Prover. Runs with no internet on Windows, macOS and Linux for every change.
- Product shell: one installer per system, local web UI (Set up, Working, Done/Library), incremental update of a saved site, login kept in the system keychain, local server bound to 127.0.0.1 with a random token, Player pages under a Content-Security-Policy that blocks outside network.

## Build order, each with "done means"
- M0 Trust and footing: confirmed defects fixed with a test each; hermetic tests; CI on three systems; package skeleton; version number.
- M1 Recorder + store: on gauntlet sites every response the browser received is in the store; searching the archive for the password or cookie values finds nothing; WACZ export opens in a standard replay tool.
- M2 Player v1: static and script-driven gauntlet sites run as themselves with the network cut; zero outside requests.
- M3 Prover: it flags every deliberately damaged copy (delete a blob, the page is reported) and passes clean ones.
- M4 Explorer v2 + safety gate + ledger: the press-counter fixtures show zero writes reaching the site; state coverage matches the hand-counted states.
- M5 Hard web features: POST/GraphQL matching, signed addresses, HLS/DASH, WebSocket/SSE, cross-origin frames, the site's own service worker, IndexedDB; each gauntlet site passes the Prover.
- M6 Stand-ins: offline search finds text inside pages and PDFs; no control does nothing silently.
- M7 Show-me mode + site profiles: a fixture the explorer cannot work out is captured by clicking through once; Kapow becomes a profile and its tests still pass.
- M8 The app: fresh Windows and Mac machines: install, capture, open offline, no terminal.
- M9 Launch: docs, legal text, support bundle, signing, results on a real-world validation set.

Reason for the order: Recorder + Player + Prover is the spine. It makes everything already reachable work offline as itself, and the Prover turns every later change into a number.

## Limits stated up front
- Answers to questions never asked (free-text search is replaced locally; filter combinations beyond the budget).
- Anything that writes; DRM video; truly live data; sites that block automation on every page (Show-me mode helps, not always); apps whose state lives on the server (collaborative editors) show as captured.
- Claim for launch: "If your browser could show it, CEREBRO can replay it."

## Choices made
- Replay-first hybrid, own lightweight player kept MIT, standard WACZ export. Webrecorder components (wabac.js, ReplayWeb.page, pywb) are believed to be AGPL/GPL, so not embedded; warcio (believed Apache-2.0) only for export. To be verified.
- Local web UI, not a native toolkit. SQLite. No rewrite.
