"""The safety gate and the download ledger.

While CEREBRO looks round a site it presses buttons and lets pages talk to the site. The gate makes
sure nothing it does changes the person's account, and the ledger makes sure nobody spends more
downloads than the site allows. Both work on their own: this module needs nothing else of CEREBRO.

THE GATE. When it is not sure, it says no.

    gate = Gate(context, mode="explore", ledger=None, extra_words=None)
    gate.install()                          once, before the first page is opened
    d = gate.judge(request)                 the network tap asks this for EVERY request, once
    if d.allow: ... fetch it, store it (unless d.store is False), hand it to the page
    else:       gate.turn_away(route, d)    answers the page without telling the site

    gate.describe(locator)                  -> what a control says and does (a dictionary)
    gate.may_press(description)             -> (allowed, reason)
    with gate.pressing(page, "Next") as press:
        locator.click(); page.wait_for_timeout(500)
    press.held                              requests this press caused that were stopped
    press.counted                           files it would have downloaded, for the Download step
    press.would_change                      True: throw away what the page shows now and reload it

    gate.address_ok(url)                    -> (allowed, reason) before opening or queueing a link
    gate.judge_socket(url, message, page)   the same decision for one message sent on a WebSocket
    gate.saw_answer(request, status, headers)   tell the gate what came back; it notices a file that
                                            nobody expected and puts it on the ledger
    gate.wait_settled(page)                 wait until the page has finished its own loading
    gate.leave(page)                        before every goto, reload and close (also of the whole
                                            context, for each of its pages): quiets the page first
    with gate.signing_in(): ...             the sign-in form may be sent; nothing in it is stored
    gate.expect_file(address, ticket)       let one counted file through, paid for with a ticket
    gate.trust_read(pattern)                addresses the person has said only read
    gate.learn_script(text)                 give it the site's own scripts: some say which
                                            shortened GraphQL requests are questions
    gate.stand_alone()                      a small tap of its own, when there is no recorder

    gate.refused, gate.held, gate.counted   plain lists of dictionaries, one entry per thing
    gate.report()                           the same, cleaned of sign-in codes, ready to save
    Gate(..., on_event=f)                   f(list name, entry) is called for every new entry

  mode "explore"   the program presses things. Counted files are held and listed.
  mode "show"      the person presses things. Counted files go through the ledger if there is one.

  extra_words: a list of words never to press, or a dictionary with any of
    never          words never to press          allow          labels that may be pressed after all
    never_address  patterns never to open        read_address   patterns that only read

How a request is judged. It is "the page's own" when it starts while its page is still loading and
nothing was pressed since; everything else counts as caused by a press.
  - The page's own: reads go, and so do its POSTs, because pages do not show without them. Not sent:
    progress reports ("viewed", "completed", tracking), deletions and other plain changes, uploads.
  - Caused by a press: a GET goes unless its address says it changes something. Anything else is
    held unless there is proof that it only reads.
  - Requests for counted files are held in both cases, and listed.
What it can't do: some sites note a visit just because a page was opened. No program can prevent
that. The gate only answers for what is pressed and sent. A page's messages on being left are never
made at all, so they can't be listed. A worker or service worker that is sending something at the very
moment its page disappears can slip through; leave() closes that gap where the program does the
leaving, but not where the person does. When the site itself passes a harmless address on to another
one, the browser follows without asking; the tap can ask address_ok() about each such step.

THE LEDGER. Every counted download is written down before it starts.

    ledger = Ledger(path, limit=50, period="day")     day, week, month, run, or "24h" (any hours)
    ticket = ledger.reserve("documents", address)     None: the allowance is used up
    ledger.commit(ticket, sha256, size)     -> "committed", "duplicate" or "refunded"
    ledger.refund(ticket, "the site answered 404")
    with ledger.fetching("documents", address) as ticket: ...     refunds by itself if it goes wrong
    ledger.used()  ledger.remaining()  ledger.next_reset()  ledger.have(address)  ledger.entries()
    ledger.count_extra(kind, address, why)  a file the site counted without a ticket
    ledger.site_says(used)                  the site shows its own counter: believe the higher one
    ledger.used_up(why)                     the site says the limit is reached
"""
import contextlib
import datetime
import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit, urlunsplit

# --------------------------------------------------------------------------- the words

# Never pressed, wherever the words stand on the control.
HARD_WORDS = [
    r"log(?:ging)?[ -]?(?:out|off)", r"sign(?:ing)?[ -]?(?:out|off)", r"delet(?:e|es|ing)", r"destroy",
    r"remove", r"erase", r"un-?subscribe", r"unenrol+", r"deactivate", r"close (?:my |your )?account",
    r"submit", r"send", r"buy", r"purchase", r"check ?out", r"place (?:an? |my |your )?order",
    r"order now", r"mark(?:ed)? (?:it |this |these |all |lesson |unit |page |activity |task |everything )*as",
    r"mark (?:all|complete|completed|done|read|unread|finished)", r"cancel",
    r"start (?:the |this |your |my |a )?(?:quiz|test|exam|assessment|attempt|trial)", r"attempt (?:the |this )?(?:quiz|test|exam)",
    r"complete (?:the |this |my )?(?:lesson|unit|activity|task|course|module|step|section)(?: (?:and|&) \w+)?",
    r"add to", r"add colleagues?", r"invite", r"upload", r"upgrade", r"renew", r"reset", r"e-?mail (?:this|me|to)",
    r"send us feedback", r"report (?:an?|this|abuse|problem|issue)", r"copy to", r"move to",
    r"sign[ -]?up", r"create (?:an? )?account", r"unfollow", r"unlike", r"un-?enrol+",
]
# Never pressed either, but these are ordinary words too ('Order of operations', 'Save the planet'),
# so a tab or a section that only opens may have them in its title.
SOFT_WORDS = [
    r"save", r"saved", r"complete", r"completed", r"done", r"finish", r"finished", r"follow", r"following",
    r"enrol+(?:ed|ment)?", r"likes?", r"liked", r"add", r"planner", r"order", r"share", r"assign", r"favou?rites?",
    r"bookmark(?:ed|s)?", r"e-?mail", r"subscribe", r"subscribed", r"subscription", r"edit", r"rename", r"duplicate",
    r"rate", r"vote", r"begin", r"join", r"leave", r"register", r"accept", r"agree", r"decline", r"archive", r"restore",
    r"unlock", r"undo", r"publish", r"reply", r"create", r"approve", r"reject",
    r"pay", r"payment", r"transfer", r"feedback", r"newsletter", r"live chat", r"chat with", r"ask me", r"donate",
    r"confirm", r"mark(?! ?-?(?:schemes?|sheets?|making|up|twain)\b)", r"pin", r"unpin",
    r"turn (?:on|off)", r"enable", r"disable", r"translate", r"connection test", r"add your",
]
# The same for other languages: delete, log out, buy, pay, save, send, cancel, like, follow, mark ...
OTHER_LANGUAGES = [
    # Spanish, Portuguese, Italian
    r"eliminar", r"borrar", r"cerrar sesi[oó]n", r"salir", r"comprar", r"pagar", r"guardar", r"enviar", r"cancelar",
    r"suscribir(?:se|me)?", r"marcar", r"completar", r"finalizar", r"seguir", r"me gusta", r"a[nñ]adir", r"excluir",
    r"apagar", r"terminar sess[aã]o", r"sair", r"salvar", r"inscrever(?:-se)?", r"curtir", r"adicionar", r"concluir",
    r"elimina", r"cancella", r"esci", r"acquista", r"paga", r"salva", r"invia", r"annulla", r"iscriviti", r"segna",
    r"completa", r"segui", r"mi piace", r"aggiungi",
    # French
    r"supprimer", r"effacer", r"(?:se )?d[ée]connecter", r"d[ée]connexion", r"acheter", r"payer", r"enregistrer",
    r"envoyer", r"annuler", r"s'abonner", r"abonner", r"marquer", r"terminer", r"suivre", r"j'aime", r"ajouter",
    r"valider", r"soumettre", r"retirer",
    # German, Dutch
    r"l[öo]schen", r"entfernen", r"abmelden", r"ausloggen", r"kaufen", r"bezahlen", r"bestellen", r"speichern", r"senden",
    r"absenden", r"abbrechen", r"abonnieren", r"k[üu]ndigen", r"markieren", r"abschlie(?:ß|ss)en", r"folgen",
    r"gef[äa]llt mir", r"hinzuf[üu]gen", r"einschreiben", r"verwijderen", r"uitloggen", r"afmelden", r"kopen", r"betalen",
    r"opslaan", r"verzenden", r"versturen", r"annuleren", r"markeren", r"voltooien", r"volgen", r"toevoegen",
    # Polish, Swedish, Danish, Norwegian, Finnish, Turkish
    r"usu[nń]", r"wyloguj(?: si[eę])?", r"kup", r"zap[lł]a[cć]", r"zapisz", r"wy[sś]lij", r"anuluj", r"oznacz", r"obserwuj",
    r"radera", r"ta bort", r"logga ut", r"k[öo]p", r"spara", r"skicka", r"avbryt", r"slet", r"log ud", r"logg ut", r"k[øo]b",
    r"lagre", r"poista", r"kirjaudu ulos", r"tallenna", r"l[äa]het[äa]", r"[çc][ıi]k[ıi][şs]", r"kaydet",
    r"g[öo]nder", r"sat[ıi]n al", r"öde", r"iptal", r"tamamla", r"takip et", r"be[gğ]en",
    # Russian, Ukrainian
    r"удалить", r"выйти", r"выход", r"купить", r"оплатить", r"сохранить", r"отправить", r"отменить", r"подписаться",
    r"отписаться", r"отметить", r"завершить", r"нравится", r"добавить", r"видалити", r"вийти", r"купити", r"зберегти",
    r"надіслати", r"скасувати",
]
# Written without spaces between the words, so they are looked for anywhere in the label.
OTHER_SCRIPTS = [
    "删除", "刪除", "移除", "退出", "登出", "注销", "購買", "购买", "支付", "付款", "保存", "提交", "发送", "發送", "取消",
    "订阅", "訂閱", "标记", "標記", "完成", "关注", "關注", "点赞", "收藏", "加入", "下单",
    "削除", "ログアウト", "サインアウト", "購入", "支払", "送信", "キャンセル", "登録", "完了", "フォロー", "いいね", "追加",
    "삭제", "로그아웃", "구매", "결제", "저장", "제출", "보내기", "취소", "구독", "완료", "팔로우", "좋아요", "추가",
    "حذف", "تسجيل الخروج", "شراء", "ادفع", "حفظ", "إرسال", "إلغاء", "اشترك", "متابعة", "إضافة", "إكمال",
    "מחק", "התנתק", "קנה", "שמור", "שלח", "ביטול",
    "हटाएं", "लॉग आउट", "खरीदें", "भुगतान", "सहेजें", "भेजें", "रद्द करें", "सदस्यता",
]
# Pictures on a control without words that mean one of the above.
ICON_WORDS = {"heart", "star", "like", "love", "thumb", "thumbs", "bookmark", "favourite", "favorite", "fav", "flag",
              "trash", "bin", "delete", "remove", "pencil", "edit", "bell", "cart", "basket", "share", "send", "logout",
              "signout", "power", "follow", "plus1", "upvote", "downvote", "vote", "tick", "complete", "save", "pin"}
# The word 'cookies' next to 'accept' is about cookies, not about the account.
COOKIE_WORDS = re.compile(r"cookie|consent|gdpr|\baccept all\b|\bnecessary only\b|\breject all\b", re.I)


def words_pattern(words):
    return re.compile(r"(?<!\w)(?:" + "|".join(words) + r")(?!\w)", re.I) if words else re.compile(r"(?!)")


HARD = words_pattern(HARD_WORDS)
SOFT = words_pattern(SOFT_WORDS + OTHER_LANGUAGES)
SCRIPTS = re.compile("|".join(map(re.escape, OTHER_SCRIPTS)))

# --------------------------------------------------------------------------- the addresses

# A whole part of an address that is one of these does something ('/cart/add/123', not '/add-and-subtract/').
SEGMENT_VERBS = {
    "delete", "remove", "destroy", "unsubscribe", "subscribe", "cancel", "deactivate", "unenrol", "unenroll", "enrol",
    "enroll", "purchase", "checkout", "cart", "basket", "pay", "billing", "upgrade", "renew", "add", "complete", "like",
    "unlike", "vote", "follow", "unfollow", "join", "leave", "accept", "decline", "approve", "dismiss", "restore",
    "publish", "pause", "impersonate", "reset", "exit", "buy", "favourite", "favorite", "unfavourite", "unfavorite",
    "bookmark", "unbookmark", "save", "unsave", "submit", "send", "finish", "erase", "trash", "duplicate", "rename",
}
# These only count behind something to do them to ('/messages/12/archive', not '/archive/').
SEGMENT_AFTER_ID = {"archive", "share", "order", "start", "stop", "done", "edit", "move", "read", "unread", "close", "open",
                    "pin", "unpin", "watch", "unwatch", "rate"} - {"read", "open", "watch"}
SEGMENT_PHRASES = re.compile(
    r"^(?:mark[-_](?:all[-_])?(?:as[-_])?(?:read|unread|complete|completed|done|seen|finished)|"
    r"add[-_]to[-_](?:cart|basket|wishlist|planner|favou?rites|list|bag|library)|"
    r"password[-_]reset|reset[-_]password|close[-_]account|start[-_](?:quiz|test|exam|trial)|toggle[-_]?\w*)$", re.I)
# One word written together that starts like this: 'togglecompletion.php', 'deleteitem'.
RUN_TOGETHER = re.compile(r"^(?:toggle|unsubscribe|unenrol|delete|destroy|logout|logoff|signout|signoff|addto|markas|"
                          r"markcomplete|markdone|markread|checkout)\w*$", re.I)
# The site's own proof that a link changes something: it carries a one-time code against forgery.
FORGERY_PARAM = re.compile(r"^(?:add-to-cart|_?wp_?nonce|sesskey|_?csrf\w*|_?xsrf\w*|authenticity_token|nonce|_token|"
                           r"form_key|form_token|__requestverificationtoken)$", re.I)
ACTION_PARAM = re.compile(r"^(?:action|do|op|cmd|command|task|method|act|func|function|fn|operation|wc-ajax|ajax|"
                          r"methodname|_method|_action|req|request)$", re.I)
# Words in the name of a request ('markLessonComplete', 'core_course_get_contents') that mean it writes.
WRITE_TOKENS = {
    "save", "update", "delete", "add", "remove", "submit", "complete", "completed", "completion", "mark", "track", "vote",
    "like", "unlike", "send", "enrol", "enroll", "unenrol", "unenroll", "set", "unset", "create", "insert", "edit", "put",
    "patch", "toggle", "start", "begin", "stop", "finish", "end", "reset", "clear", "dismiss", "accept", "decline", "reject",
    "approve", "publish", "unpublish", "archive", "unarchive", "restore", "rename", "move", "copy", "duplicate", "import",
    "upload", "invite", "assign", "unassign", "share", "follow", "unfollow", "subscribe", "unsubscribe", "register",
    "purchase", "buy", "pay", "checkout", "cancel", "logout", "logoff", "signout", "signoff", "revoke", "destroy", "erase",
    "write", "store", "commit", "apply", "join", "leave", "favourite", "favorite", "bookmark", "rate", "comment", "reply",
    "notify", "email", "mutate", "mutation", "record", "log", "ack", "acknowledge", "seen", "viewed", "confirm", "claim",
    "redeem", "deactivate", "activate", "enable", "disable", "drop", "trash", "merge", "replace", "increment", "decrement",
    "upsert", "book", "unlock", "lock", "attempt", "grade", "answer", "progress", "touch", "execute", "run",
}
WRITE_ONLY_POST = {"view", "order", "post"}      # 'get_post' is fine in an address; in a POST it is not proof
READ_TOKENS = {
    "get", "gets", "load", "fetch", "list", "search", "filter", "filters", "query", "queries", "more", "find", "browse",
    "lookup", "suggest", "suggestions", "autocomplete", "typeahead", "paginate", "pagination", "pager", "sort",
    "retrieve", "facets",
}
# Reports about the person that a page sends by itself. Never sent: they are answered here.
PROGRESS_TOKENS = {
    "progress", "completion", "complete", "completed", "viewed", "xapi", "statement", "statements", "track", "tracking",
    "tracker", "heartbeat", "lastseen", "seen", "telemetry", "beacon", "analytics", "timespent", "scorm", "attendance",
    "impression", "impressions", "pageview", "pageviews", "keepalive", "metrics", "rum",
}
PROGRESS_PAIRS = {("last", "seen"), ("time", "spent"), ("last", "viewed"), ("last", "visited"), ("page", "view"),
                  ("log", "event"), ("log", "events"), ("collect", "")}
# The page's own POSTs go - except when their name says plainly that they change something.
OWN_NEVER = {
    "delete", "remove", "destroy", "mark", "toggle", "like", "unlike", "vote", "follow", "unfollow", "enrol", "enroll",
    "unenrol", "unenroll", "subscribe", "unsubscribe", "purchase", "buy", "pay", "checkout", "cancel", "logout", "logoff",
    "signout", "signoff", "revoke", "save", "submit", "send", "publish", "share", "edit", "rename", "upload", "invite",
    "deactivate", "archive", "dismiss",
}
# Asking for a new sign-in code: the page stops working without it. It goes, and is never stored.
SIGN_IN_PATH = re.compile(
    r"/(?:oauth2?|connect|openid-connect|auth|token)/token(?:/|$)|/token/?$|/(?:auth|session|token|sessions)/(?:refresh|renew)(?:/|$)|"
    r"/refresh[-_]?token(?:/|$)|/(?:csrf|xsrf)(?:[-_]?(?:token|cookie))?(?:/|$)|/api/auth/(?:session|csrf|_log)(?:/|$)|"
    r"/accounts:(?:lookup|signInAnonymously)$|/silent[-_]?refresh(?:/|$)", re.I)
# Services and programs whose POSTs are known to be questions. (host pattern, path pattern)
KNOWN_READS = [
    (r"", r"/1/indexes/[^/]+/(?:query|queries|browse|facets/[^/]+/query)$"),                   # Algolia
    (r"", r"/(?:_search|_msearch|_count|_mget)(?:/template)?$"),                               # Elasticsearch
    (r"", r"/api/as/v1/engines/[^/]+/(?:search|multi_search|query_suggestion)(?:\.json)?$"),
    (r"", r"/indexes/[^/]+/(?:search|documents/fetch)$|/multi[-_]search$|/documents/search$"),
    (r"", r"/documents(?:/[^:]*)?:(?:runQuery|batchGet|runAggregationQuery|listCollectionIds)$"),   # Firestore
    (r"", r"/google\.firestore\.v1\.Firestore/(?:Listen/channel|RunQuery|BatchGetDocuments)$"),
    (r"", r"/api/v3/(?:loadPageChunk|loadCachedPageChunk\w*|queryCollection|syncRecordValues\w*|"
          r"getRecordValues\w*|getPublicPageData\w*|getSignedFileUrls|search)$"),             # Notion
    (r"", r"/youtubei/v1/(?:browse|search|next|player|guide|get_transcript)$"),
    (r"", r"/views/ajax/?$"),                                                                  # Drupal lists
    (r"", r"/data/query/[^/]+$"),                                                              # Sanity
]
KNOWN_READS = [(re.compile(h, re.I), re.compile(p, re.I)) for h, p in KNOWN_READS]
KNOWN_READ_ACTIONS = re.compile(r"^(?:facetwp_\w+|alm_get_posts|jet_engine_ajax|jet_smart_filters|ajax_pagination|"
                                r"infinite_scroll|resetPage|\$refresh|setPage|sortBy|loadMore|"
                                r"(?:next|prev|previous|first|last|goto|go[-_]to)[-_]?(?:page|slide|step)?)$", re.I)
# The part of a request that says which page of a list, in which order, or what is searched for.
PAGING = {
    "page", "pages", "pageno", "pagenumber", "pageindex", "pagenum", "currentpage", "p", "offset", "start", "skip", "cursor",
    "after", "before", "first", "last", "limit", "size", "pagesize", "perpage", "per", "take", "top", "sort", "sortby",
    "sorting", "order", "orderby", "dir", "direction", "asc", "desc", "filter", "filters", "facet", "facets", "q", "query",
    "search", "term", "keyword", "keywords", "paged", "number", "index",
}
NEVER_PAGING = {"action", "op", "operation", "do", "cmd", "command", "task", "method", "mode", "event", "act", "type", "id"}

# --------------------------------------------------------------------------- the files that count

DOCUMENT_EXT = set(".pdf .doc .docx .docm .dot .dotx .rtf .odt .pages .wpd .ppt .pptx .pptm .pps .ppsx .pot .potx .odp .key "
                   ".xls .xlsx .xlsm .xlsb .ods .numbers .zip .rar .7z .tar .gz .tgz .bz2 .epub .mobi .azw .azw3 .djvu .ps "
                   ".psd .ai .indd .stl .ggb .h5p .imscc .mbz .scorm .notebook .gslides .gdoc .gsheet .flipchart .exe .dmg "
                   ".pkg .msi .apk .iso".split())
VIDEO_EXT = set(".mp4 .m4v .mov .webm .mkv .avi .wmv .flv .mpg .mpeg .ogv .3gp .3g2 .m2ts .mts .vob .f4v".split())
AUDIO_EXT = set(".mp3 .m4a .wav .ogg .oga .aac .flac .opus .wma .aiff .aif .amr .mid .midi .m4b .weba".split())
STREAM_EXT = {".m3u8", ".mpd", ".ts", ".m4s", ".ism", ".ismv"}
COUNTED = {"documents", "videos", "audio", "stream"}
PAGE_EXT = {"", ".html", ".htm", ".shtml", ".xhtml", ".php", ".php3", ".php5", ".asp", ".aspx", ".jsp", ".jspx", ".cfm",
            ".cgi", ".pl", ".do", ".action", ".dll", ".nsf"}
# An address that names a download without a file ending.
DOWNLOADISH = re.compile(
    r"/downloads?(/|$)|[?&](download|dl|export)=|[?&]format=(pdf|docx?|pptx?|xlsx?|csv|zip)\b|/export(/|$)|/attachments?/[^/]+|"
    r"/zip(/|$)|/pdf(/|$)|/docx?(/|$)|/pptx?(/|$)|/[^/?#]*(download|getfile|get-file|get_file|fetchfile)[^/?#]*(\.\w+)?(\?|$)|"
    r"/(get|fetch|serve|open)[-_]?(file|attachment|document)s?(/|$|\?)|"
    r"[?&]download_id=", re.I)
FILE_PARAM = re.compile(r"[?&](file|fileid|file_id|attachment|attachment_id|docid|doc_id)=", re.I)
FILE_TYPE = re.compile(
    r"^(?:application/(?:pdf|zip|x-zip|x-rar|x-7z|epub|msword|rtf|vnd\.(?:ms-(?:excel|powerpoint|word)|openxml|oasis)|"
    r"x-tar|gzip|vnd\.rar)|(video)/|(audio)/|(application/(?:vnd\.apple\.mpegurl|x-mpegurl|dash\+xml)))", re.I)
SECRET_PARAM = re.compile(r"token|secret|sess|sid$|csrf|xsrf|nonce|passw|pwd|auth|signature|^sig$|^key$|api[-_]?key|code$|"
                          r"^x-(?:amz|goog)-|ticket|jwt|credential|hdnts|policy", re.I)


def words_of(name):
    """'btnMarkComplete2' -> ['btn', 'mark', 'complete']: the words a program's name is made of."""
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(name or ""))
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    return [w.lower() for w in re.findall(r"[A-Za-z]+", s)]


def signs_out(segment):
    w = words_of(segment)
    return bool({"logout", "logoff", "signout", "signoff"} & set(w)
                or any(a in ("log", "sign") and b in ("out", "off") for a, b in zip(w, w[1:]))
                or re.match(r"(?:log|sign)(?:out|off)", segment, re.I))


def writes(name):
    """Do the words of a request's name say that it changes something?"""
    w = words_of(name)
    return bool(set(w) & WRITE_TOKENS) or signs_out(str(name or "")) or any(RUN_TOGETHER.match(x) for x in w)


def name_says(name):
    """'read', 'write' or '' (can't tell) for the name of a request: 'get_lessons', 'markDone', 'x7'."""
    name = str(name or "")
    if KNOWN_READ_ACTIONS.match(name):
        return "read"
    w = words_of(name)
    if writes(name) or set(w) & WRITE_ONLY_POST:
        return "write"
    return "read" if set(w) & READ_TOKENS else ""


def segments_of(url):
    return [unquote(s) for s in urlsplit(url).path.split("/") if s]


def looks_like_id(s):
    return bool(re.fullmatch(r"\d+|[0-9a-f-]{8,}|[\w-]*\d[\w-]*", s or "", re.I))


def signout_address(url):
    p = urlsplit(url)
    if any(signs_out(s) for s in p.path.split("/") if s):
        return True
    return any(signs_out(k) or (ACTION_PARAM.match(k) and signs_out(v)) for k, v in parse_qsl(p.query, True))


def signed_file(url):
    """A link to one file that the site signed and that runs out: such a link only shows the file, whatever else it carries."""
    names = {k.lower() for k, _ in parse_qsl(urlsplit(url).query, True)}
    return bool(kind_of(url)) and any(re.fullmatch(r"(?:x-\w+-)?signature|sig", k) for k in names) and any(
        re.fullmatch(r"(?:x-\w+-)?expires|exp|se", k) for k in names)


def asks_for_older(message):
    """A message on a live connection that asks for what was said before: {"type": "history", "before": 1}."""
    try:
        data = json.loads(message)
    except ValueError:
        return False
    if not isinstance(data, dict):
        return False
    named = [str(data[k]) for k in ("target", "method", "action", "event", "command", "cmd", "op", "type", "msg", "name") if data.get(k)]
    fields = {words_of(k)[-1] for k in (re.sub(r"\.\d+(?=\.|$)", "", x) for x in flatten(data)) if words_of(k)}
    return (len(named) == 1 and words_of(named[0])[-1:] in (["history"], ["older"], ["earlier"]) and not writes(named[0])
            and bool(fields & {"before", "after", "cursor", "offset", "limit", "page", "until", "since"})
            and not fields & {"title", "text", "content", "description", "body", "note", "message", "comment", "value"})


def address_writes(url):
    """Why opening this address with a plain GET would change something, or ''."""
    p = urlsplit(url)
    if signout_address(url):
        return "it signs you out"
    segs = segments_of(url)
    for i, seg in enumerate(segs):
        bare = re.sub(r"\.\w{2,5}$", "", seg)
        low = bare.lower()
        if low in SEGMENT_VERBS or SEGMENT_PHRASES.match(bare) or RUN_TOGETHER.match(low):
            return f"its address says '{bare}'"
        if low in SEGMENT_AFTER_ID and i and looks_like_id(segs[i - 1]):
            return f"its address says '{bare}'"
        # 'markComplete' and 'delete_item' are names in a program; 'Save-the-planet' is a title
        program_name = (re.search(r"[a-z][A-Z]", bare) or ("_" in bare and bare == low)) and "-" not in bare
        if program_name and not re.search(r"(?:^|/)wiki/", p.path, re.I):
            w = words_of(bare)
            if w and w[0] in WRITE_TOKENS:
                return f"its address says '{bare}'"
    for k, v in parse_qsl(p.query, True):
        if FORGERY_PARAM.match(k) and not (k.lower() == "nonce" and signed_file(url)):
            return f"it carries a one-time code ('{k}') that sites add to links that change something"
        if ACTION_PARAM.match(k) and v and writes(v) and not KNOWN_READ_ACTIONS.match(v):
            return f"it asks for '{v[:60]}'"
        kw = words_of(k)
        if len(kw) == 1 and kw[0] in (SEGMENT_VERBS | {"mark", "done", "completed", "toggle"}) - {"cart", "basket"}:
            return f"its address says '{k}'"
    return ""


def kind_of(url, resource_type=""):
    """'documents', 'videos', 'audio' or 'stream' when the address is a file that counts, else None."""
    name = urlsplit(url).path.rsplit("/", 1)[-1].lower()
    ext = os.path.splitext(name)[1]
    for kind, exts in (("documents", DOCUMENT_EXT), ("videos", VIDEO_EXT), ("audio", AUDIO_EXT), ("stream", STREAM_EXT)):
        if ext in exts:
            return kind
    return "videos" if resource_type == "media" else None


def clean_address(url):
    """The address without sign-in codes and signatures, fit to be written into the save folder."""
    try:
        p = urlsplit(url)
        host = p.netloc.rsplit("@", 1)[-1]
        q = "&".join(f"{k}=..." if SECRET_PARAM.search(k) else f"{k}={v}" if v else k
                     for k, v in parse_qsl(p.query, True))
        return urlunsplit((p.scheme, host, p.path, q, ""))
    except ValueError:
        return "(an address that could not be read)"


def no_fragment(url):
    return (url or "").split("#", 1)[0]


# --------------------------------------------------------------------------- what a request says

def flatten(value, name="", out=None):
    """{'a': {'b': [1]}} -> {'a.b.0': 1}"""
    out = {} if out is None else out
    if isinstance(value, dict) and value:
        for k, v in value.items():
            flatten(v, f"{name}.{k}" if name else str(k), out)
    elif isinstance(value, list) and value:
        for i, v in enumerate(value):
            flatten(v, f"{name}.{i}", out)
    else:
        out[name] = value
    return out


class Body:
    """What a request sends: kind is 'none', 'json', 'form', 'multipart', 'graphql' or 'other'."""
    LARGEST = 4_000_000

    def __init__(self, raw, content_type=""):
        self.raw, self.kind, self.data, self.files = raw or b"", "none", {}, False
        self.sha = hashlib.sha256(self.raw).hexdigest()
        ct = (content_type or "").lower()
        if not self.raw:
            return
        self.kind = "other"
        if len(self.raw) > self.LARGEST:
            return
        if "multipart/form-data" in ct:
            m = re.search(r'boundary="?([^";]+)"?', content_type, re.I)
            if m:
                self.kind = "multipart"
                for part in self.raw.split(b"--" + m.group(1).encode())[1:-1]:
                    head, _, val = part.partition(b"\r\n\r\n")
                    n = re.search(rb'name="([^"]*)"', head)
                    if re.search(rb"filename\*?=", head, re.I):
                        self.files = True
                    if n:
                        self.data[n.group(1).decode("utf-8", "replace")] = val[:-2].decode("utf-8", "replace")
            return
        try:
            text = self.raw.decode("utf-8")
        except UnicodeDecodeError:
            return
        self.text = text
        if "application/graphql" in ct and "json" not in ct:
            self.kind, self.data = "graphql", {"query": text}
            return
        if text.lstrip()[:1] in "{[":
            try:
                self.kind, self.data = "json", json.loads(text)
                return
            except ValueError:
                self.data = {}
        if "x-www-form-urlencoded" in ct or re.fullmatch(r"[\w\[\]$.%+:*-]+=[^\s]*", text):
            self.kind, self.data = "form", dict(parse_qsl(text, True))

    def get(self, name):
        return self.data.get(name) if isinstance(self.data, dict) else None


def graphql_kinds(text):
    """The kinds of operation in a GraphQL text: {'query'}, {'mutation'} ... Empty: it is not GraphQL."""
    # the strings and the notes go first, so nothing in them is taken for the text itself
    s = re.sub(r'"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|#[^\n]*', " ", str(text or ""))
    kinds, depth, word = set(), 0, None
    for m in re.finditer(r"[A-Za-z_]\w*|[{}()]", s):
        t = m.group(0)
        if t in "{(":
            if depth == 0 and t == "{":
                kinds.add({"fragment": None}.get(word, word) if word else "query")
                word = None
            depth += 1
        elif t in "})":
            depth -= 1
            if depth < 0:
                return {"unreadable"}
        elif depth == 0 and word is None:
            word = t if t in ("query", "mutation", "subscription", "fragment") else "unreadable"
    if depth or word:
        return {"unreadable"}
    return kinds - {None}


class Evidence:
    """What the site's pages sent by themselves while loading. Gates of several windows may share one."""

    def __init__(self):
        self.exact, self.shapes, self.hashes, self.gets = set(), {}, {}, set()

    def learn_get(self, url):
        self.gets.add(no_fragment(url))

    def learn(self, method, url, body):
        p = urlsplit(url)
        self.exact.add((method, no_fragment(url), body.sha))
        if body.kind in ("json", "form", "multipart", "none"):
            flat = flatten({"?": dict(parse_qsl(p.query, True)), "body": body.data})
            rows = self.shapes.setdefault((method, p.scheme, p.netloc, p.path), [])
            if flat not in rows and len(rows) < 200:
                rows.append(flat)

    def same(self, method, url, body):
        return (method, no_fragment(url), body.sha) in self.exact

    def another_page(self, method, url, body):
        """The page sent this itself, only with another page number, order or search word."""
        if body.kind not in ("json", "form", "multipart", "none") or body.files:
            return False
        p = urlsplit(url)
        flat = flatten({"?": dict(parse_qsl(p.query, True)), "body": body.data})
        for old in self.shapes.get((method, p.scheme, p.netloc, p.path), ()):
            differ = [k for k in set(old) | set(flat) if old.get(k, self) != flat.get(k, self)]
            if all(self.paging_name(k) for k in differ):
                return True
        return False

    @staticmethod
    def paging_name(path):
        parts = [x for x in re.split(r"[.\[\]]+", path) if x and not x.isdigit()][1:]
        if not parts or parts[-1].lower() in NEVER_PAGING:
            return False
        for x in parts:
            w = words_of(x)
            if x.lower().replace("_", "").replace("-", "") in PAGING:
                return True
            if w and w[-1] in PAGING - {"start", "first", "last", "index", "number"} and not set(w) & WRITE_TOKENS:
                return True
        return False


# --------------------------------------------------------------------------- decisions

class Decision:
    """The gate's answer. True in an 'if' when the request may go.
    allow, reason (plain words), verdict ('allow' / 'hold'), cause ('page' or 'press'), label (what was
    pressed), category ('read', 'own', 'sign-in', 'counted', 'write', 'progress', 'leaving', 'error'),
    status (204 = answer the page 'nothing to show', None = refuse), store (False = never write the
    answer down), kind and ticket (counted files let through)."""

    def __init__(self, allow, reason, category, cause="", label="", status=None, store=True, kind=None, ticket=None):
        self.allow, self.reason, self.category, self.cause, self.label = bool(allow), reason, category, cause, label
        self.status, self.store, self.kind, self.ticket = status, store, kind, ticket

    verdict = property(lambda self: "allow" if self.allow else "hold")

    def __bool__(self):
        return self.allow

    def __repr__(self):
        return f"<{self.verdict} {self.category}: {self.reason}>"


class Press:
    """One press: what it caused. would_change: the site was asked to change something (and wasn't told)."""

    def __init__(self, page, label):
        self.page, self.label, self.started, self.ended = page, label, time.monotonic(), None
        self.last = self.started
        self.held, self.counted, self.sent = [], [], 0

    @property
    def would_change(self):
        return any(e["category"] != "progress" for e in self.held)


# What runs in every page and frame before the site's own scripts.
#  1. The page never learns that it is being left, so it sends nothing at that moment (such messages
#     can't be caught by the network tap). It may still learn that it is shown again.
#  2. Messages meant to outlive the page are sent as ordinary ones, which the tap does see.
#  3. A real press (mouse, finger, keyboard) is reported, so its requests are not taken for loading.
# A message from sendBeacon is marked in its Accept line: the gate always holds and lists those.
LEAVE_MARK = "application/x-cerebro-leaving"
INIT_JS = r"""(() => {
  const stop = e => { if (e.type !== 'visibilitychange' || document.visibilityState === 'hidden') e.stopImmediatePropagation(); };
  const may = document.featurePolicy, noUnload = may && may.allowsFeature && !may.allowsFeature('unload');
  for (const t of ['pagehide', 'unload', 'beforeunload', 'visibilitychange', 'freeze'])
    if (t !== 'unload' || !noUnload)              // newer browsers have no 'unload', and complain when asked for it
      try { window.addEventListener(t, stop, true); } catch (e) {}
  const plain = window.fetch;
  const note = (u, body) => {
    try { plain.call(window, u, {method: 'POST', mode: 'no-cors', credentials: 'include',
                                 headers: {Accept: '__MARK__'}, body}).catch(() => 0); } catch (e) {}
  };
  if (window.Navigator && Navigator.prototype.sendBeacon)
    Navigator.prototype.sendBeacon = function sendBeacon(u, body) { note(String(u), body); return true; };
  if (plain) window.fetch = function fetch(input, init) {
    try {
      if (init && init.keepalive) init = Object.assign({}, init, {keepalive: false});
      else if (input instanceof Request && input.keepalive) input = new Request(input, {keepalive: false});
    } catch (e) { return Promise.reject(e); }
    return init === undefined ? plain.call(window, input) : plain.call(window, input, init);
  };
  if (window.Request) {
    const R = window.Request;
    try { window.Request = new Proxy(R, {construct(T, a, n) {
      if (a[1] && a[1].keepalive) a = [a[0], Object.assign({}, a[1], {keepalive: false})];
      return Reflect.construct(T, a, n);
    }}); } catch (e) {}
  }
  if ('fetchLater' in window)
    window.fetchLater = (u, init) => { note(String(u && u.url || u), init && init.body); return {activated: false}; };
  try { window.print = () => {}; } catch (e) {}
  const said = t => {
    const e = t && t.closest && t.closest('button,a,summary,label,input,select,[role],[onclick]') || t;
    if (!e || !e.getAttribute) return '';
    const own = /^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName) && !/^(button|submit|reset)$/.test(e.type);
    return (e.getAttribute('aria-label') || (own ? e.name : e.value || e.innerText) || e.title || '').trim().replace(/\s+/g, ' ').slice(0, 80);
  };
  const pressed = e => {
    if (!e.isTrusted || (e.type === 'keydown' && !['Enter', ' ', 'Spacebar'].includes(e.key))) return;
    try { window.__cerebroPressed(said(e.target)); } catch (x) {}
  };
  for (const t of ['pointerdown', 'keydown', 'click', 'change', 'drop']) window.addEventListener(t, pressed, true);
  window.addEventListener('click', e => {
    const a = e.target && e.target.closest && e.target.closest('a[ping],area[ping]');
    if (!a) return;
    const to = a.getAttribute('ping').split(/\s+/).filter(Boolean); a.removeAttribute('ping');
    for (const u of to) note(new URL(u, document.baseURI).href, 'PING');
  }, true);
})();""".replace("__MARK__", LEAVE_MARK)

WORKER_JS = r"""() => {
  const plain = self.fetch;
  self.fetch = function fetch(input, init) {
    try {
      if (init && init.keepalive) init = Object.assign({}, init, {keepalive: false});
      else if (input instanceof Request && input.keepalive) input = new Request(input, {keepalive: false});
    } catch (e) { return Promise.reject(e); }
    return init === undefined ? plain.call(self, input) : plain.call(self, input, init);
  };
}"""

QUIET_JS = r"""() => {
  window.fetch = () => new Promise(() => 0);
  XMLHttpRequest.prototype.send = function () {};
  WebSocket.prototype.send = function () {};
  Navigator.prototype.sendBeacon = () => true;
  HTMLFormElement.prototype.submit = HTMLFormElement.prototype.requestSubmit = function () {};
}"""

# What a control says and does, for may_press().
DESCRIBE_JS = r"""e => {
  const t = s => (s || '').trim().replace(/\s+/g, ' ');
  const tag = e.tagName.toLowerCase(), role = (e.getAttribute('role') || '').toLowerCase(), type = (e.getAttribute('type') || '').toLowerCase();
  const by = t((e.getAttribute('aria-labelledby') || '').split(/\s+/).map(i => { const n = i && document.getElementById(i); return n ? n.textContent : ''; }).join(' '));
  const lab = e.labels && e.labels.length ? t([...e.labels].map(l => l.innerText).join(' ')) : '';
  const kind = tag === 'input' ? (type || 'text') : role || (tag === 'a' ? 'link' : tag);
  const form = e.form || e.closest('form');
  const fields = {password: 0, file: 0, text: 0, search: 0};
  if (form) for (const f of form.elements) {
    if (f.disabled) continue;
    const ft = (f.type || '').toLowerCase();
    if (ft === 'password' || ft === 'file') fields[ft]++;
    else if (ft === 'textarea' || ['text', 'email', 'tel', 'url', 'number', 'search', 'date'].includes(ft)) {
      const s = ft === 'search' || form.getAttribute('role') === 'search' || /^(q|s|query|search|keywords?|term|find)$|search/i.test(f.name + ' ' + f.id);
      fields[s ? 'search' : 'text']++;
    }
  }
  if (form && form.querySelector('[contenteditable=""],[contenteditable=true]')) fields.text++;
  const hint = [e.id, typeof e.className === 'string' ? e.className : '', e.getAttribute('data-testid'), e.getAttribute('data-action'), e.name];
  for (const i of [...e.querySelectorAll('i,svg,use,img,span[class]')].slice(0, 8))
    hint.push(i.getAttribute('class'), i.getAttribute('data-icon'), i.getAttribute('alt'), (i.getAttribute('href') || i.getAttribute('xlink:href') || '').split('#').pop(),
              i.querySelector && i.querySelector('title') ? i.querySelector('title').textContent : '');
  const step = n => n.id ? '#' + CSS.escape(n.id) : n.tagName.toLowerCase() + (n.parentElement && [...n.parentElement.children].filter(x => x.tagName === n.tagName).length > 1
    ? ':nth-of-type(' + ([...n.parentElement.children].filter(x => x.tagName === n.tagName).indexOf(n) + 1) + ')' : '');
  const path = []; for (let n = e; n && n.nodeType === 1; n = n.parentElement) { path.unshift(step(n)); if (n.id || path.length > 9) break; }
  const submits = !!form && ((tag === 'button' && (!type || type === 'submit')) || (tag === 'input' && (type === 'submit' || type === 'image')));
  const link = tag === 'a' || tag === 'area' ? e : null;
  const states = ['aria-expanded', 'aria-pressed', 'aria-checked', 'aria-haspopup', 'aria-controls'].filter(a => e.hasAttribute(a));
  return {name: t(e.innerText || (tag === 'input' ? '' : e.textContent)) || lab || by, aria: t(e.getAttribute('aria-label')) || by, title: t(e.title), label: lab,
          value: tag === 'input' && ['submit', 'button', 'reset', 'image'].includes(type) || tag === 'button' ? t(e.value) || t(e.getAttribute('alt')) : '',
          href: link && link.getAttribute('href') ? link.getAttribute('href') : '', base: document.baseURI,
          action: submits ? e.getAttribute('formaction') || form.getAttribute('action') || '' : '',
          method: submits ? (e.getAttribute('formmethod') || form.getAttribute('method') || 'get').toLowerCase() : '',
          kind, submits, fields, states, hint: t(hint.filter(Boolean).join(' ')).slice(0, 400),
          script: t(e.getAttribute('onclick')).slice(0, 300), page: location.href, find: path.join(' > ')};
}"""


class Gate:
    """See the top of this file."""
    QUIET = 5.0           # a page has loaded when it has asked for nothing for this long ...
    LONGEST_LOAD = 60.0   # ... or after this long, whatever it does
    PRESS_QUIET = 0.7     # a press is over when nothing was asked for this long after it ...
    LONGEST_PRESS = 10.0  # ... or after this long
    MOST_ENTRIES = 5000

    def __init__(self, context, mode="explore", ledger=None, extra_words=None, evidence=None, on_event=None,
                 leave_no_trace=True, counted=None):
        if mode not in ("explore", "show"):
            raise ValueError("mode is 'explore' (the program presses) or 'show' (the person presses)")
        self.context, self.mode, self.ledger, self.on_event = context, mode, ledger, on_event
        self.evidence = evidence or Evidence()
        self.leave_no_trace = leave_no_trace
        # what happens to a counted file: 'hold' and list it, take a 'ledger' ticket, or 'free'
        self.counted_files = counted or ("hold" if mode == "explore" else "ledger" if ledger else "free")
        x = extra_words if isinstance(extra_words, dict) else {"never": list(extra_words or [])}
        unknown = set(x) - {"never", "allow", "never_address", "read_address"}
        if unknown:
            raise ValueError(f"extra_words: unknown list {sorted(unknown)}")
        self.never = words_pattern([re.escape(w) for w in x.get("never") or []])
        self.allowed = {" ".join(w.lower().split()) for w in x.get("allow") or []}
        self.never_address = [re.compile(r, re.I) for r in x.get("never_address") or []]
        self.reads = [re.compile(r, re.I) for r in x.get("read_address") or []]
        self.refused, self.held, self.counted = [], [], []
        self._index, self._frames, self._pending = {}, {}, {}
        self._pressed, self._busy, self._seen_at = {}, {}, {}
        self._presses, self._expected, self._tickets = [], {}, {}
        self._sign_in, self._installed, self._own_gets = 0, False, 0

    # ---------- setting up ----------
    def install(self):
        """Once, before the first page is opened: pages opened earlier are not covered."""
        if self._installed:
            return self
        c = self.context
        if c.pages and any(p.url not in ("", "about:blank") for p in c.pages):
            raise RuntimeError("the safety gate must be installed before the first page is opened")
        c.expose_binding("__cerebroPressed", self._on_pressed)
        c.add_init_script(INIT_JS)
        c.on("page", self._on_page)
        c.on("dialog", self._on_dialog)
        c.on("request", self._on_request)
        c.on("requestfinished", self._on_request_over)
        c.on("requestfailed", self._on_request_over)
        for p in c.pages:
            self._on_page(p)
        self._installed = True
        return self

    def stand_alone(self):
        """A tap of the gate's own, for when no recorder is running. Never use both."""
        self.install()

        def tap(route):
            d = self.judge(route.request)
            return route.continue_() if d.allow else self.turn_away(route, d)

        def socket(ws):
            server = ws.connect_to_server()
            ws.on_message(lambda m: server.send(m) if self.judge_socket(ws.url, m) else None)

        self.context.route("**/*", tap)
        self.context.route_web_socket("**/*", socket)
        return self

    def turn_away(self, route, decision):
        """Answer a held request without telling the site."""
        try:
            if decision.status:
                h = route.request.headers
                back = {"access-control-allow-origin": h.get("origin", "*")}
                if h.get("origin"):
                    back["access-control-allow-credentials"] = "true"
                return route.fulfill(status=decision.status, headers=back, body="")
            return route.abort("blockedbyclient")
        except Exception:  # noqa: BLE001 - the page has gone: nothing was sent, which is what matters
            return None

    @contextlib.contextmanager
    def signing_in(self):
        """The sign-in form is being sent, by the program or by the person."""
        self._sign_in += 1
        try:
            yield self
        finally:
            self._sign_in -= 1

    def trust_read(self, pattern):
        self.reads.append(re.compile(pattern, re.I))

    def expect_file(self, address, ticket=None):
        """Let this one counted file through (the Download step has a ticket for it). Call
        expect_file(address, False) when it is done."""
        if ticket is False:
            self._expected.pop(no_fragment(address), None)
        else:
            self._expected[no_fragment(address)] = ticket

    SCRIPT_OPS = re.compile(
        r"""["']?(?:id|queryId|hash|sha256Hash|documentId|doc_id)["']?\s*:\s*["']([0-9a-fA-F]{16,128}|[\w-]{16,64}|\d{8,24})["']"""
        r"""(?:(?!["']?(?:id|queryId|hash|sha256Hash|documentId|doc_id)["']?\s*:).){0,400}?"""
        r"""["']?(?:operationKind|operationType)["']?\s*:\s*["'](query|mutation|subscription)["']""", re.S)

    def learn_script(self, text):
        """The site's scripts often name the kind of each shortened GraphQL request. Returns how many."""
        n = 0
        for m in self.SCRIPT_OPS.finditer(text or ""):
            self._learn_hash(m.group(1), m.group(2))
            n += 1
        return n

    def _learn_hash(self, h, kind):
        old = self.evidence.hashes.get(str(h))
        self.evidence.hashes[str(h)] = kind if old in (None, kind) else "mutation"     # they disagree: the worse one

    # ---------- what the browser tells ----------
    def _on_page(self, page):
        page.on("framenavigated", self._on_navigated)
        page.on("worker", self._on_worker)
        page.on("close", lambda *_: self._forget(page))
        # a new tab is announced when its first page has already arrived
        try:
            self._commit(page.main_frame, None, page.url)
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _on_worker(worker):
        """A worker's messages must not outlive the page either: the tap can't stop those."""
        try:
            worker.evaluate(WORKER_JS)
        except Exception:  # noqa: BLE001 - it has ended already
            pass

    def _forget(self, page):
        for d in (self._pressed, self._busy, self._seen_at):
            d.pop(page, None)
        for f in [f for f, s in self._frames.items() if s["page"] is page]:
            self._frames.pop(f, None)
            self._pending.pop(f, None)

    def _on_navigated(self, frame):
        self._commit(frame, frame, frame.url)

    def _commit(self, frame, key, url):
        """A document the gate let through has arrived in this frame: its loading starts now."""
        p = self._pending.get(key)
        if p and no_fragment(url) in p["urls"]:
            self._pending.pop(key, None)
            self._frames[frame] = {"since": time.monotonic(), "page": frame.page}
            self._seen_at[frame.page] = time.monotonic()
            if frame.parent_frame is None:        # a new page: what was pressed on the old one is over
                self._presses = [x for x in self._presses if x.page is not frame.page or x.ended is None]

    def _on_request(self, request):
        try:
            before = request.redirected_from
            if before is not None and request.is_navigation_request():
                for p in self._pending.values():
                    if no_fragment(before.url) in p["urls"]:
                        p["urls"].add(no_fragment(request.url))
            elif request.is_navigation_request() and request.method == "GET":
                # noted here because a site's service worker may answer it, and then the tap never sees it;
                # if judge() holds it, the note goes again
                self._pending[self._frame_of(request)] = {"urls": {no_fragment(request.url)}}
            page = self._page_of(request)
            if page is not None:
                if request.resource_type not in ("eventsource", "media", "websocket"):    # these never end
                    self._busy.setdefault(page, {})[request] = time.monotonic()
                self._seen_at[page] = time.monotonic()
        except Exception:  # noqa: BLE001 - only timing; judge() decides
            pass

    def _on_request_over(self, request):
        try:
            if request.failure is not None and request.is_navigation_request():
                url = no_fragment(request.url)              # it never arrived: the old page is still there
                for k in [k for k, p in self._pending.items() if url in p["urls"]]:
                    self._pending.pop(k, None)
            page = self._page_of(request)
            if page is not None:
                self._busy.get(page, {}).pop(request, None)
                self._seen_at[page] = time.monotonic()
        except Exception:  # noqa: BLE001
            pass

    def _on_dialog(self, d):
        """'Are you sure?' is always answered No."""
        try:
            if d.type in ("confirm", "prompt"):
                page = d.page
                self._note("refused", {
                    "page": clean_address(page.url) if page else "", "find": "", "label": (d.message or "")[:200],
                    "reason": "the page asked this question, and it was answered 'No'", "category": "question"})
            d.accept() if d.type == "beforeunload" else d.dismiss()
        except Exception:  # noqa: BLE001 - somebody else answered it, or the page has gone
            pass

    def _on_pressed(self, source, label=""):
        page = source.get("page") if isinstance(source, dict) else source["page"]
        now = time.monotonic()
        self._pressed[page] = now
        cur = self._press_for(page)
        if cur is None or cur.page is not page or (cur.ended is not None and self.mode == "show"):
            p = Press(page, str(label or "")[:80])
            p.ended = now
            self._presses.append(p)
            del self._presses[:-50]
        else:
            cur.last = now

    # ---------- presses ----------
    @contextlib.contextmanager
    def pressing(self, page, label=""):
        """Everything asked for from here on, until the page is quiet again, counts as caused by this press."""
        p = Press(page, " ".join(str(label or "").split())[:200])
        self._pressed[page] = p.started
        self._presses.append(p)
        del self._presses[:-50]
        try:
            yield p
        finally:
            p.ended = p.last = time.monotonic()

    def _press_for(self, page):
        """The press that a request of this page (or of a page we don't know) belongs to now."""
        now, best = time.monotonic(), None
        for p in reversed(self._presses):
            over = p.ended is not None and (now - p.last > self.PRESS_QUIET or now - p.ended > self.LONGEST_PRESS)
            if not over and (p.page is page or page is None):
                return p
            if not over and best is None and page is not None and p.page is not page:
                best = p
        return best

    # ---------- whose request is it ----------
    @staticmethod
    def _frame_of(request):
        try:
            return request.frame
        except Exception:  # noqa: BLE001 - a new tab's first request, or a service worker's
            return None

    def _page_of(self, request):
        frame = self._frame_of(request)
        return frame.page if frame is not None else None

    def _loading(self, frame, page):
        """Is this frame's document still loading, with nothing pressed since it arrived?"""
        s = self._frames.get(frame)
        hops = 0
        while s is None and frame is not None and hops < 20:       # a frame the page wrote itself
            if frame in self._pending:
                return False
            frame, hops = frame.parent_frame, hops + 1
            s = self._frames.get(frame)
        if s is None or s["since"] <= self._pressed.get(page, -1):
            return False
        now = time.monotonic()
        if now - s["since"] > self.LONGEST_LOAD:
            return False
        return bool(self._busy.get(page)) or now - max(s["since"], self._seen_at.get(page, 0)) < self.QUIET

    def settled(self, page):
        """Has the page finished its own loading? Press nothing before that."""
        now = time.monotonic()
        waiting = any(now - t < 8 for t in self._busy.get(page, {}).values())      # older ones wait for news
        return not waiting and now - self._seen_at.get(page, 0) > 0.6

    def wait_settled(self, page, timeout=15.0):
        end = time.monotonic() + timeout
        while not self.settled(page) and time.monotonic() < end:
            page.wait_for_timeout(100)
        return self.settled(page)

    def leave(self, page):
        """Call this before opening another address in this page, reloading or closing it. A request that
        is just being held when its page disappears is let go by the browser itself; so the page and its
        workers are quieted first, and what is still being held gets its answer."""
        def quiet(where, js):
            try:
                where.evaluate(js)
            except Exception:  # noqa: BLE001 - it has gone already
                pass
        for w in list(page.workers):
            quiet(w, "() => { self.fetch = () => new Promise(() => 0); self.close(); }")
        for f in list(page.frames):
            quiet(f, QUIET_JS)
        try:
            page.wait_for_timeout(60)
        except Exception:  # noqa: BLE001
            pass

    # ---------- the lists ----------
    def _note(self, where, entry, key=None):
        entry = {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "times": 1, **entry}
        key = (where, key or tuple(str(entry.get(k)) for k in ("page", "find", "label", "reason", "address", "method")))
        old = self._index.get(key)
        if old:
            old["times"] += 1
            return old
        rows = getattr(self, where)
        if len(rows) >= self.MOST_ENTRIES:
            rows[-1].setdefault("and_more", 0)
            rows[-1]["and_more"] += 1
            return entry
        self._index[key] = entry
        rows.append(entry)
        if self.on_event:
            try:
                self.on_event(where, entry)
            except Exception as e:  # noqa: BLE001 - a listener's trouble must not open the gate
                print(f"safety gate: a list could not be passed on ({e})", file=sys.stderr)
        return entry

    def report(self):
        """What was not pressed, not sent and not downloaded, without sign-in codes: ready to save."""
        files = [{**e, "address": clean_address(e["address"])} for e in self.counted]
        return {"refused": [dict(e) for e in self.refused], "held": [dict(e) for e in self.held], "counted": files}

    # ---------- layer 0: controls ----------
    def describe(self, locator):
        """What a control says and does, for may_press(). locator: a Playwright locator or element."""
        return locator.evaluate(DESCRIBE_JS)

    def may_press(self, control):
        """(allowed, reason) for a control. control: a dictionary with any of name, aria, title, value,
        label, href, action, method, kind, submits, fields {password, file, text, search}, states, hint,
        script, page, base, find - describe() makes one."""
        try:
            why = self._why_not(control)
        except Exception as e:  # noqa: BLE001
            why = f"it could not be checked ({type(e).__name__})"
        if not why:
            return True, "it only shows something"
        c = control if isinstance(control, dict) else {}
        said = next((str(c[k]) for k in ("name", "aria", "label", "title", "value") if c.get(k)), "")
        self._note("refused", {"page": clean_address(c.get("page") or ""), "find": c.get("find") or "",
                               "label": said[:200] or "(no words on it)", "reason": why, "category": "control"})
        return False, why

    def _why_not(self, c):
        get = lambda k: " ".join(str(c.get(k) or "").split())  # noqa: E731
        said = [get(k)[:200] for k in ("name", "aria", "title", "value", "label") if get(k)]
        kind, states = get("kind").lower(), set(c.get("states") or [])
        fields = c.get("fields") or {}
        for t in said:
            m = self.never.search(t)
            if m:
                return f"it says '{m.group(0)}', which this site's list says never to press"
        allowed = any(t.lower() in self.allowed for t in said)
        for t in said:
            m = HARD.search(t)
            if m and not (allowed and not signs_out(m.group(0))):
                return f"it says '{m.group(0)}'"
        opens = kind in ("tab", "summary", "treeitem") or "aria-expanded" in states
        cookies = any(COOKIE_WORDS.search(t) for t in said)
        for t in said if not allowed else ():
            m = SOFT.search(t) if len(t) <= 80 else None
            if m and not (cookies and m.group(0).lower() in ("accept", "agree", "decline", "reject", "confirm")):
                # a tab 'Completed', a section 'Save the planet': it opens something. 'Save' on its own does not
                if not opens or len(t.split()) < 3 and not (kind == "tab" and t.lower() != m.group(0).lower()
                                                           or kind == "tab" and t.lower().endswith("ed")):
                    return f"it says '{m.group(0)}'"
            m = SCRIPTS.search(t) if len(t) <= 80 else None
            if m and not opens:
                return f"it says '{m.group(0)}'"
        for k in ("href", "action"):
            u = get(k)
            if k == "action" and not c.get("submits", True):
                continue
            why = self._address_why(u, get("base") or get("page")) if u else ""
            if why:
                return why
        if re.search(r"\b(?:delete|destroy|log_?out|sign_?out|unsubscribe|purchase|markComplete|markAs\w+)\w*\s*\(", get("script"), re.I):
            return "what it runs has a name that says it changes something"
        if kind == "file" or (fields.get("file") and c.get("submits")):
            return "it sends a file"
        if kind == "reset":
            return "it empties a form"
        if c.get("submits"):
            if fields.get("password"):
                return "it sends a form with a password"
            if fields.get("text"):
                return "it sends a form that somebody writes in"
        hint = set(words_of(get("hint")))
        toggle = (kind in ("checkbox", "switch", "menuitemcheckbox") or bool(states & {"aria-pressed", "aria-checked"})
                  or bool(hint & {"heart", "star", "like", "favourite", "favorite", "fav", "bookmark", "thumb", "thumbs"}))
        if not any(re.search(r"\w", t) for t in said) and not allowed:
            if toggle and hint and self.allowed & hint:
                return ""
            if toggle:
                return "it is a switch, a star or a heart with no words on it"
            if hint & ICON_WORDS and not opens:
                return f"it has no words, and its picture is '{sorted(hint & ICON_WORDS)[0]}'"
        return ""

    def _address_why(self, url, base=""):
        if re.match(r"\s*javascript:", url, re.I):
            code = unquote(url)
            m = re.search(r"__doPostBack\(\s*'([^']*)'\s*,\s*'([^']*)'", code)
            if m and self._postback(m.group(1), m.group(2)) == "write":
                return "what it runs has a name that says it changes something"
            return ""
        full = urljoin(base or "http://x.invalid/", url)
        if not full.startswith(("http://", "https://")):
            return ""
        if any(r.search(full) for r in self.never_address):
            return "this site's list says never to open its address"
        if any(r.search(full) for r in self.reads) and not signout_address(full):
            return ""
        return address_writes(full)

    def address_ok(self, url, base=""):
        """(allowed, reason): may this address be opened with a plain GET?"""
        try:
            why = self._address_why(url, base)
        except Exception as e:  # noqa: BLE001
            why = f"the address could not be read ({type(e).__name__})"
        return (not why), why or "it only shows something"

    # ---------- layer 1: requests ----------
    def judge(self, request):
        """May this request go to the site? Ask once for every request. Never raises: trouble means no."""
        try:
            return self._judge(request)
        except Exception as e:  # noqa: BLE001 - the gate fails closed
            try:
                url, method = request.url, request.method
            except Exception:  # noqa: BLE001
                url, method = "", ""
            d = Decision(False, f"it could not be checked ({type(e).__name__}: {str(e)[:120]})", "error")
            return self._hold(d, method, url, None, None)

    def _judge(self, request):
        url = request.url
        if not url.startswith(("http://", "https://")):
            return Decision(True, "it is inside the browser", "read")
        headers = {k.lower(): v for k, v in (request.headers or {}).items()}
        method = (request.method or "GET").upper()
        frame, page = self._frame_of(request), self._page_of(request)
        nav = bool(request.is_navigation_request())
        rtype = request.resource_type or ""
        raw = None
        if method not in ("GET", "HEAD", "OPTIONS"):
            raw = request.post_data_buffer
            # the person may have pressed something a moment ago, and the news is still on its way
            if self.mode == "show" and page is not None and self._loading(frame, page):
                page.wait_for_timeout(120)
        body = Body(raw, headers.get("content-type", ""))
        real = self._real_method(method, url, headers, body)

        main = nav and (frame is None or frame.parent_frame is None)
        press = self._press_for(page)
        if main and method == "GET":
            # opened by the program itself (goto), unless something is being pressed
            own = press is None
        elif frame is None:                       # a service worker's: we only know that something is loading
            loading = [f for f, s in list(self._frames.items()) if self._loading(f, s["page"])]
            asked_by = no_fragment(headers.get("referer", ""))
            own = not nav and any(press is None or asked_by and asked_by == no_fragment(f.url) for f in loading)
        elif nav:                                 # a frame that opens belongs to the page around it
            own = frame.parent_frame is not None and self._loading(frame.parent_frame, page)
        else:
            own = self._loading(frame, page) and frame not in self._pending
        cause = "page" if own else "press"
        label = "" if own or press is None else press.label
        if press is not None and not own:
            press.last = time.monotonic()

        d = self._decide(url, method, real, headers, body, nav, rtype, own, frame)
        d.cause, d.label = cause, label
        if not d.allow:
            if nav:
                self._pending.pop(frame, None)
            if frame is None and d.status is None:
                d.status = 204                    # a service worker may be asking for a whole page: it should stay
            return self._hold(d, method, url, page, press if not own else None)
        if press is not None and not own:
            press.sent += 1
        if nav:
            self._pending.setdefault(frame, {"urls": set()})["urls"].add(no_fragment(url))
        if own and d.category in ("own", "read"):
            if method in ("GET", "HEAD"):
                self.evidence.learn_get(url)
            elif d.category == "own" and not any(writes(n) for n in self._names(url, headers, body)):
                self.evidence.learn(method, url, body)
        return d

    @staticmethod
    def _real_method(method, url, headers, body):
        """Some sites say the real method in a header or a field, because forms only know GET and POST."""
        said = [headers.get(h) for h in ("x-http-method-override", "x-http-method", "x-method-override")]
        said += [v for k, v in parse_qsl(urlsplit(url).query) if k.lower() == "_method"]
        if body.kind in ("form", "multipart"):
            said.append(body.get("_method"))
        said = {str(s).upper() for s in said if s}
        worse = [s for s in said if s not in ("GET", "HEAD", "OPTIONS")]
        return worse[0] if worse else "GET" if said and method == "POST" else method

    def _hold(self, d, method, url, page, press):
        try:
            where = clean_address(page.url) if page else ""
        except Exception:  # noqa: BLE001
            where = ""
        e = {"page": where, "address": clean_address(url), "method": method, "label": d.label, "reason": d.reason,
             "cause": d.cause, "category": d.category, "find": ""}
        if d.category == "counted":
            e.update(address=no_fragment(url), kind=d.kind)
            e = self._note("counted", e, key=(method, no_fragment(url)))
            if press is not None:
                press.counted.append(e)
        else:
            e = self._note("held", e)
            if press is not None:
                press.held.append(e)
        return d

    def _decide(self, url, method, real, headers, body, nav, rtype, own, frame):
        no = lambda why, cat, **k: Decision(False, why, cat, **k)  # noqa: E731
        yes = lambda why, cat="read", **k: Decision(True, why, cat, **k)  # noqa: E731
        reading = real in ("GET", "HEAD", "OPTIONS")
        stay = 204 if nav else None               # 204: the page stays where it is
        if method == "OPTIONS":
            return yes("it only asks what is allowed")
        if signout_address(url):
            return no("it signs you out", "write", status=stay)
        if self._sign_in:
            return yes("signing in", "sign-in", store=False)
        if any(r.search(url) for r in self.never_address):
            return no("this site's list says never to open its address", "write", status=stay)
        if LEAVE_MARK in headers.get("accept", ""):
            return no("a message about you that a page sends in the background", "leaving", status=204)

        d = self._counted(url, method, rtype, nav, own, stay)
        if d is not None:
            return d
        if reading and method in ("GET", "HEAD"):
            return self._decide_get(url, headers, nav, own, stay)

        # everything below sends something to the site
        if self._is_sign_in_code(url, body):
            return yes("it asks for a fresh sign-in code", "sign-in", store=False)
        if body.files:
            return no("it sends a file", "write", status=stay)
        if any(r.search(url) for r in self.reads):
            return yes("this site's list says it only reads")
        names = self._names(url, headers, body)
        gql = self._graphql(url, body)
        if reading and gql is None and not any(writes(n) for n in names):
            return self._decide_get(url, headers, nav, own, stay)       # a GET that travels as a POST, and says so
        if own:
            return self._decide_own(url, real, body, names, gql, nav, stay)

        if real in ("DELETE", "PUT", "PATCH"):
            return no(f"it changes something on the site ({real})", "write", status=stay)
        if self.evidence.same(method, url, body):
            return yes("the page sent exactly this by itself while loading")
        if gql is not None:
            if gql == "read":
                return yes("it only asks a question (GraphQL query)")
            return no("it changes something on the site (GraphQL mutation)" if gql == "write" else
                      "it is a shortened GraphQL request, and nothing shows that it only reads", "write", status=stay)
        form = self._framework(body)
        if form == "read":
            return yes("it only turns a page, sorts or opens a tab")
        if form == "write":
            return no("it may change something on the site (a form of the page)", "write", status=stay)
        if self.evidence.another_page(method, url, body):
            return yes("the page sent the same by itself, for another page of the list")
        said = {name_says(n) for n in names}
        if "write" in said:
            bad = next(n for n in names if name_says(n) == "write")
            return no(f"its name says it may change something ('{str(bad)[:60]}')", "write", status=stay)
        if names:
            if said == {"read"}:
                return yes(f"its name says it only reads ('{str(names[0])[:60]}')")
            return no("nothing shows that it only reads", "write", status=stay)
        p = urlsplit(url)
        if any(h.search(p.netloc) and r.search(p.path) for h, r in KNOWN_READS):
            return yes("a known way of asking for a list")
        if self._path_says(p.path, body) == "read" and not address_writes(url):
            return yes("its address says it only reads")
        return no("nothing shows that it only reads", "write", status=stay)

    def _decide_get(self, url, headers, nav, own, stay):
        gql = self._graphql(url, Body(b""))
        if gql == "write":
            return Decision(False, "it changes something on the site (GraphQL mutation)", "write", status=stay)
        why = address_writes(url) if not any(r.search(url) for r in self.reads) else ""
        if why and own and not nav and "prefetch" not in headers.get("purpose", "") + headers.get("sec-purpose", ""):
            why = ""                              # part of the page: any visit asks for it
        if why and not nav and no_fragment(url) in self.evidence.gets:
            why = ""
        if why and not nav:                       # '?action=get_lessons&nonce=1a2b': the name is clear
            names = [v for k, v in parse_qsl(urlsplit(url).query) if ACTION_PARAM.match(k)]
            if names and all(name_says(n) == "read" for n in names) and "one-time code" in why:
                why = ""
        if why:
            return Decision(False, why, "write", status=stay)
        return Decision(True, "it only reads", "own" if own else "read")

    def _decide_own(self, url, real, body, names, gql, nav, stay):
        """Something a page sends by itself while loading. Pages don't show without it, so it goes -
        unless it is a report about the person or plainly changes something."""
        path_name = self._last_name(urlsplit(url).path)
        inner = [] if set(words_of(path_name)) & READ_TOKENS else [      # '/api/progress/lesson', not '/progress/get'
            x for x in segments_of(url) if x != path_name and len(words_of(x)) <= 2 and (
                set(words_of(x)) & PROGRESS_TOKENS - {"complete"})]
        for n in [path_name, *inner, *names, *(self._operations(body) if gql not in (None, "read") else ())]:
            w = words_of(n)
            if "-" in n and len(w) > 3:
                continue                          # a title: '/making-progress-in-maths/'
            if set(w) & READ_TOKENS and not set(w) & OWN_NEVER:
                continue                          # 'getProgress' asks, it does not report
            report = set(w) & PROGRESS_TOKENS or set(zip(w, w[1:])) & PROGRESS_PAIRS or w == ["collect"] or (
                "view" in w and (w == ["view"] or n is not path_name))
            if report and self.leave_no_trace and gql != "read":
                return Decision(False, "a report about what you looked at", "progress", status=204)
            if (set(w) & OWN_NEVER or any(RUN_TOGETHER.match(x) for x in w)) and gql != "read" and real != "GET":
                return Decision(False, f"the page sends it by itself, and its name says it changes something ('{str(n)[:60]}')",
                                "write", status=stay)
        if real == "DELETE":
            return Decision(False, "it deletes something", "write", status=stay)
        if gql != "read" and urlsplit(url).path and self.leave_no_trace and "xapi" in url.lower():
            return Decision(False, "a report about what you looked at", "progress", status=204)
        self._learn_operations(body)
        return Decision(True, "the page needs it to show itself", "own")

    def _counted(self, url, method, rtype, nav, own, stay):
        """A file that counts toward the download allowance. None: it is something else."""
        kind = kind_of(url, rtype)
        if kind is None and rtype not in ("image", "stylesheet", "script", "font", "manifest", "texttrack", "websocket"):
            p = urlsplit(url)
            ext = os.path.splitext(p.path)[1].lower()
            if ext in PAGE_EXT and (nav or not own):
                there = p.path + ("?" + p.query if p.query else "")
                if DOWNLOADISH.search(there) or nav and FILE_PARAM.search(there):
                    kind = "documents"
        if kind is None or kind not in COUNTED:
            return None
        plain = no_fragment(url)
        if plain in self._expected:
            return Decision(True, "a file on the download list", "counted", kind=kind, ticket=self._expected[plain])
        if method not in ("GET", "HEAD") and self.counted_files != "hold":
            return None                           # 'make me a file' by POST: the ordinary rules decide
        if self.counted_files == "free":
            return Decision(True, "a file the page shows", "counted", kind=kind)
        if self.counted_files == "ledger" and self.ledger is not None:
            if plain in self._tickets:            # the next piece of a file that is already paid for
                return Decision(True, "a file already counted", "counted", kind=kind, ticket=self._tickets[plain])
            if kind == "stream" and any(plain.rsplit("/", 1)[0] == t.rsplit("/", 1)[0] for t in self._tickets):
                return Decision(True, "a piece of a stream already counted", "counted", kind=kind)
            ticket = self.ledger.reserve(kind, url)
            if ticket is not None:
                self._tickets[plain] = ticket
                return Decision(True, "a file, counted on your allowance", "counted", kind=kind, ticket=ticket)
            return Decision(False, "your download allowance is used up; it waits for the next one", "counted",
                            status=stay, kind=kind)
        return Decision(False, "a file that counts toward your downloads; it is on the list for the Download step",
                        "counted", status=stay, kind=kind)

    def saw_answer(self, request, status, headers):
        """What came back for a request that was allowed. A counted file that nobody expected (its address
        didn't show it) is written on the ledger and listed. Returns its kind, or None."""
        h = {k.lower(): v for k, v in (headers or {}).items()}
        url = no_fragment(request.url)
        if 300 <= int(status or 0) < 400 and h.get("location"):
            to = no_fragment(urljoin(url, h["location"]))
            for paid in (self._expected, self._tickets):
                if url in paid:                   # the file is really over there: the same ticket is for that one
                    paid[to] = paid[url]
            return None
        if int(status or 0) not in (200, 206) or url in self._expected or url in self._tickets:
            return None
        ct, cd = h.get("content-type", ""), h.get("content-disposition", "")
        m = FILE_TYPE.match(ct)
        if kind_of(url) in COUNTED and not m and "attachment" not in cd.lower():
            return None                           # '/report.pdf' that turned out to be a page
        if not m and "attachment" not in cd.lower():
            return None
        kind = "videos" if m and m.group(1) else "audio" if m and m.group(2) else "stream" if m and m.group(3) else "documents"
        e = self._note("counted", {
            "page": "", "address": url, "method": request.method, "label": "", "kind": kind, "cause": "", "find": "",
            "category": "counted", "reason": "the site sent a file where a page was expected"}, key=("GET", url))
        if self.ledger is not None and self.counted_files != "free" and e["times"] == 1:
            self.ledger.count_extra(kind, url, "the site sent a file where a page was expected")
        return kind

    # ---------- reading a request ----------
    @staticmethod
    def _is_sign_in_code(url, body):
        if body.get("grant_type") in ("refresh_token", "client_credentials"):
            return True
        p = urlsplit(url)
        return bool(SIGN_IN_PATH.search(p.path)) and not any(writes(x) for x in p.path.split("/"))

    @staticmethod
    def _names(url, headers, body):
        """The names a request gives itself: admin-ajax 'action', JSON-RPC 'method', Moodle 'methodname' ..."""
        out = [v for k, v in parse_qsl(urlsplit(url).query, True) if ACTION_PARAM.match(k) and v]
        if headers.get("x-amz-target"):
            out.append(headers["x-amz-target"].rsplit(".", 1)[-1])
        if headers.get("next-action"):
            out.append("next-action")
        data = body.data
        rows = data if isinstance(data, list) else [data]
        for row in rows:
            if not isinstance(row, dict):
                continue
            for k, v in row.items():
                if ACTION_PARAM.match(str(k)) and isinstance(v, str) and v:
                    out.append(v)
        message = body.get("message")                         # Salesforce
        if isinstance(message, str) and "descriptor" in message:
            out += [d.rsplit("$", 1)[-1] for d in re.findall(r'"descriptor"\s*:\s*"([^"]+)"', message)] or ["?"]
        calls = []                                            # Livewire
        for c in (body.get("components") or []) if isinstance(body.get("components"), list) else []:
            if isinstance(c, dict):
                calls += [x.get("method") for x in c.get("calls") or [] if isinstance(x, dict)]
                calls += ["search" if Evidence.paging_name("?." + str(k)) else "set" for k in (c.get("updates") or {})]
        if isinstance(body.get("updates"), list) and body.get("fingerprint"):
            for u in body.get("updates"):
                pl = u.get("payload") or {} if isinstance(u, dict) else {}
                calls.append(pl.get("method") or ("search" if Evidence.paging_name("?." + str(pl.get("name"))) else "set"))
        return out + [str(c or "?") for c in calls]

    def _graphql(self, url, body):
        """None: it isn't GraphQL. 'read', 'write', or 'unsure' for one that only names a hash."""
        p = urlsplit(url)
        q = dict(parse_qsl(p.query, True))
        here = bool(re.search(r"(?:^|/)(?:graphql|gql|graphiql)(?:/|$|\.)", p.path, re.I))
        rows = body.data if body.kind == "json" and isinstance(body.data, list) else [body.data]
        if body.kind == "none":
            rows = [q]
        elif here and q.get("query"):
            rows = rows + [q]
        kinds = set()
        for row in rows:
            if not isinstance(row, dict):
                if here:
                    kinds.add("unsure")
                continue
            text = row.get("query") or row.get("mutation")
            if isinstance(text, str) and (here or body.kind == "graphql" or re.match(
                    r"\s*(?:#[^\n]*\n\s*)*(?:query|mutation|subscription|fragment)\b[^=]*\{|\s*\{\s*\w+[\s\S]*\}\s*$", text)):
                found = graphql_kinds(text)
                kinds.add("read" if found and found <= {"query", "subscription"} else
                          "write" if "mutation" in found else "unsure")
                continue
            h = self._hash_of(row)
            if h or here:
                known = self.evidence.hashes.get(str(h)) if h else None
                kinds.add("read" if known in ("query", "subscription") else "write" if known == "mutation" else "unsure")
        if body.kind == "none" and not here:
            kinds.discard("unsure")
        if not kinds:
            return None
        return "write" if "write" in kinds else "unsure" if "unsure" in kinds else "read"

    @staticmethod
    def _hash_of(row):
        ext = row.get("extensions")
        if isinstance(ext, str):
            try:
                ext = json.loads(ext)
            except ValueError:
                ext = None
        if isinstance(ext, dict) and isinstance(ext.get("persistedQuery"), dict):
            return ext["persistedQuery"].get("sha256Hash")
        if "variables" not in row:
            return None
        return next((row[k] for k in ("doc_id", "queryId", "documentId", "query_hash") if row.get(k)), None)

    @staticmethod
    def _operations(body):
        """The names of the operations in a GraphQL request."""
        out = []
        for row in body.data if isinstance(body.data, list) else [body.data]:
            if isinstance(row, dict):
                out.append(str(row.get("operationName") or ""))
                out += re.findall(r"\bmutation\s+(\w+)", str(row.get("query") or ""))
                out += re.findall(r"\bmutation\b[^{]*\{\s*(?:\w+\s*:\s*)?(\w+)", str(row.get("query") or ""))
        return [n for n in out if n]

    def _learn_operations(self, body):
        """The page asked this by itself while loading, so asking the same again changes nothing new."""
        for row in body.data if isinstance(body.data, list) else [body.data]:
            if not isinstance(row, dict):
                continue
            h, text = self._hash_of(row), row.get("query")
            kinds = graphql_kinds(text) if isinstance(text, str) else set()
            if h and "mutation" not in kinds and str(h) not in self.evidence.hashes and not writes(row.get("operationName")):
                self._learn_hash(h, "query")

    @staticmethod
    def _postback(target, argument):
        """ASP.NET pages send everything to one address; the name of the control says what it is."""
        if writes(target) or writes(argument.split("$")[0]):
            return "write"
        if re.match(r"(?:Page|Sort|Select|Expand|Collapse)\$", argument):
            return "read"
        last = next((s for s in reversed(re.split(r"[$:]", target)) if s and not re.fullmatch(r"ctl\d+", s)), "")
        return "read" if set(words_of(last)) & (
            READ_TOKENS | {"page", "tab", "tabs", "sorting", "expand", "collapse", "next", "prev", "previous"}) else ""

    def _framework(self, body):
        """'read' / 'write' for a form that ASP.NET or JSF pages send to themselves; '' for others."""
        f = body.data if isinstance(body.data, dict) else {}
        if "__VIEWSTATE" in f or "__EVENTTARGET" in f:
            if any("password" in words_of(k) and v for k, v in f.items()):
                return "write"
            t, a = f.get("__EVENTTARGET") or "", f.get("__EVENTARGUMENT") or ""
            return "read" if t and self._postback(t, a) == "read" else "write"
        if "javax.faces.ViewState" in f or "jakarta.faces.ViewState" in f:
            src = f.get("javax.faces.source") or f.get("jakarta.faces.source") or ""
            paging = any(re.search(r"_(?:pagination|sorting|filtering|scrolling|tabChange|contentLoad|rppDD)$", k) for k in f)
            return "read" if src and paging and not writes(src) else "write"
        return ""

    @staticmethod
    def _last_name(path):
        """The last part of an address that is a name and not a number or an id."""
        for s in reversed([unquote(x) for x in re.split(r"[/:]", path) if x]):
            bare = re.sub(r"\.\w{2,5}$", "", s)
            if not looks_like_id(bare) or not re.search(r"\d", bare):
                return bare
        return ""

    CONTENT = {"title", "name", "text", "content", "description", "body", "note", "message", "comment"}

    def _path_says(self, path, body):
        parts = [unquote(x) for x in re.split(r"[/:]", path) if x]
        last = self._last_name(path)
        if any(writes(p) for p in parts if "-" not in p) or writes(last):
            return "write"
        w = words_of(last)
        if w[-1:] in (["search"], ["query"], ["filter"], ["autocomplete"], ["suggest"]):
            return "read"
        # POST /api/list with a title in it makes a new list
        if any((words_of(k.rsplit(".", 1)[-1]) or [""])[-1] in self.CONTENT for k in flatten(body.data)):
            return ""
        return "read" if w and (w[0] in READ_TOKENS) else ""

    # ---------- sockets ----------
    def judge_socket(self, url, message, page=None):
        """May this message go to the site over a WebSocket? Never raises."""
        press, own = None, False
        try:
            press = self._press_for(page)
            if press is None:
                own = any(self._loading(f, s["page"]) for f, s in list(self._frames.items())
                          if page is None or s["page"] is page)
            d = self._decide_socket(message, own)
        except Exception as e:  # noqa: BLE001
            d = Decision(False, f"it could not be checked ({type(e).__name__})", "error")
        d.cause, d.label = "page" if own else "press", press.label if press else ""
        if press is not None:
            press.last = time.monotonic()
        return d if d.allow else self._hold(d, "SOCKET", url, page, press)

    def _decide_socket(self, message, own):
        if self._sign_in:
            return Decision(True, "signing in", "sign-in", store=False)
        if isinstance(message, (bytes, bytearray)):
            try:
                message = bytes(message).decode("utf-8")
            except UnicodeDecodeError:
                if own:
                    return Decision(True, "the page needs it to show itself", "own")
                return Decision(False, "a message that can't be read", "write")
        said = self._socket_names(message)
        if said is None:
            return Decision(True, "it keeps the connection open", "read")
        verdicts = {name_says(n) for n in said} if own or not asks_for_older(message) else {"read"}
        if own:
            for n in said:
                w = set(words_of(n))
                if not w & READ_TOKENS and w & (PROGRESS_TOKENS | OWN_NEVER):
                    return Decision(False, f"its name says it reports or changes something ('{n[:60]}')", "write")
            return Decision(True, "the page needs it to show itself", "own")
        if verdicts == {"read"}:
            return Decision(True, f"its name says it only reads ('{said[0][:60]}')", "read")
        return Decision(False, f"nothing shows that this message only reads ('{(said or [str(message)])[0][:60]}')", "write")

    CONNECTION_WORDS = re.compile(r"^(?:ping|pong|heartbeat|phx_join|phx_leave|connect|connection_init|pusher:\w+|subscribe|"
                                  r"unsubscribe|sub|unsub|hello|ack|connection_ack|join|access_token|auth|authenticate)$", re.I)

    def _socket_names(self, message):
        """What a socket message is called. None: it only keeps the connection going. []: can't tell."""
        m = str(message).strip("\x1e\n\r ")
        if re.fullmatch(r"|[0-3]|40.*|2probe|ping|pong|heartbeat|o|h", m, re.I | re.S):
            return None
        m = re.sub(r"^4[2]\d*(?:/[^,\[]*,)?\d*(?=\[)", "", m)            # Socket.IO: 42["event",{...}]
        try:
            data = json.loads(m.split("\x1e")[0])
        except ValueError:
            return [m[:80]] if re.fullmatch(r"[\w:.$ -]{1,80}", m) else []
        if isinstance(data, list):
            if len(data) == 5 and isinstance(data[3], str):               # Phoenix [ref, ref, topic, event, payload]
                event, load = data[3], data[4] if isinstance(data[4], dict) else {}
                if self.CONNECTION_WORDS.match(event):
                    return None
                return [str(load.get("event") or event)] if event == "event" else ["goto"] if event == "live_patch" else [event]
            data = data[0] if data and isinstance(data[0], dict) else {"event": data[0] if data else ""}
        if not isinstance(data, dict):
            return []
        if data.get("protocol") or data.get("type") == 6:                 # SignalR says hello and stays awake
            return None
        if isinstance(data.get("t"), str) and isinstance(data.get("d"), dict) and "a" in data["d"]:    # Firebase
            return None if data["d"]["a"] in ("q", "g", "n", "s", "auth", "gauth", "unauth") else ["write"]
        if data.get("msg") == "method":                                   # Meteor
            return [str(data.get("method") or "?")]
        load = data.get("payload") if isinstance(data.get("payload"), dict) else {}
        if isinstance(load.get("query"), str):                            # GraphQL over a socket
            kinds = graphql_kinds(load["query"])
            return ["query"] if kinds and kinds <= {"query", "subscription"} else ["mutation"]
        names = [str(data[k]) for k in ("target", "method", "action", "event", "command", "cmd", "op", "type", "msg", "name")
                 if isinstance(data.get(k), str) and data[k]]
        if names and all(self.CONNECTION_WORDS.match(n) for n in names[:1]) and not (
                len(names) > 1 and any(name_says(n) == "write" and not self.CONNECTION_WORDS.match(n) for n in names[1:])):
            return None
        return names


# --------------------------------------------------------------------------- the ledger

class LedgerError(Exception):
    """The ledger can't be used. Without it nothing is downloaded."""


class Ticket:
    """The right to download one file. counts: does it use up the allowance?"""

    def __init__(self, id, kind, address, counts=True):  # noqa: A002
        self.id, self.kind, self.address, self.counts = id, kind, address, counts

    def __repr__(self):
        return f"<ticket {self.id} {self.kind} {self.address[:60]}>"


def process_mark(pid=None):
    """When this process started, as far as the system tells: two processes can have the same number."""
    try:
        with open(f"/proc/{pid or os.getpid()}/stat", encoding="ascii", errors="replace") as f:
            return f.read().rsplit(")", 1)[-1].split()[19]
    except (OSError, IndexError):
        return ""


def process_alive(pid, mark=""):
    """Is the process that took a ticket still running? When it can't be told: yes."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)             # may only ask how it is
        if not h:
            return k.GetLastError() == 5                  # there, but not ours to look at
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return code.value == 259
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    now = process_mark(pid)
    return not (mark and now and mark != now)


RUN_ID = uuid.uuid4().hex                                  # one per start of the program
PERIOD = re.compile(r"^(?:day|week|month|run|(\d{1,4})h)$")


class Ledger:
    """See the top of this file. One file may be used by several threads and several programs at once.

    limit: how many counted files per period (None: as set before; 0: no limit).
    period: 'day', 'week' (from Monday), 'month', 'run' (this start of the program), or '24h' (the last
    24 hours, or any other number). The clock is that of this computer, or of zone ('Europe/Berlin')."""
    VERSION = 1
    ABANDONED = 12 * 3600        # a ticket this old is given back even if its owner seems to be running

    def __init__(self, path, limit=None, period=None, kinds=COUNTED, zone=None, clock=time.time):
        self.path, self.kinds, self.clock, self.lock = Path(path), set(kinds), clock, threading.RLock()
        self.zone = None
        if zone:
            from zoneinfo import ZoneInfo
            self.zone = ZoneInfo(zone)
        if limit is not None and int(limit) < 0:
            raise ValueError("the limit can't be less than 0")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(str(self.path), timeout=60, isolation_level=None, check_same_thread=False)
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA synchronous=FULL")
            with self._write():
                v = self.db.execute("PRAGMA user_version").fetchone()[0]
                if v > self.VERSION:
                    raise LedgerError(f"The download ledger ({self.path}) was made by a newer CEREBRO. Please use that one.")
                for sql in ("CREATE TABLE IF NOT EXISTS tickets(id TEXT PRIMARY KEY, kind TEXT, address TEXT, counts INTEGER, "
                            "state TEXT, reserved REAL, closed REAL, sha256 TEXT, size INTEGER, why TEXT, run TEXT, pid INTEGER, mark TEXT)",
                            "CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT)",
                            "CREATE INDEX IF NOT EXISTS tickets_time ON tickets(reserved)",
                            "CREATE INDEX IF NOT EXISTS tickets_sha ON tickets(sha256)",
                            "CREATE INDEX IF NOT EXISTS tickets_address ON tickets(address)",
                            f"PRAGMA user_version={self.VERSION}"):
                    self.db.execute(sql)
        except sqlite3.Error as e:
            raise LedgerError(f"The download ledger ({self.path}) can't be opened: {e}. Nothing is downloaded without it, "
                              "so that your allowance is safe.") from e
        if limit is not None or period is not None:
            self.set_allowance(limit, period)
        self.given_back = self.give_back_abandoned()

    @contextlib.contextmanager
    def _write(self):
        """One step that is written completely or not at all."""
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.db.execute("COMMIT")

    def close(self):
        with self.lock:
            self.db.close()

    # ---------- the allowance ----------
    def _setting(self, name, default=None):
        with self.lock:
            r = self.db.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()
        return r[0] if r else default

    def _set(self, name, value):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (name, str(value)))

    def set_allowance(self, limit=None, period=None):
        """How many files per period. It is remembered for the next start."""
        if period is not None and not PERIOD.match(str(period)):
            raise ValueError("the period is day, week, month, run, or hours such as 24h")
        with self._write():
            if limit is not None:
                self._set("limit", int(limit))
            if period is not None:
                self._set("period", period)

    limit = property(lambda self: int(self._setting("limit", 0)))
    period = property(lambda self: self._setting("period", "day"))

    def _date(self, t):
        return datetime.datetime.fromtimestamp(t, self.zone)

    def _at(self, d):
        """The moment a day starts, on the clock of the zone (also when the clocks change)."""
        return datetime.datetime(d.year, d.month, d.day, tzinfo=self.zone).timestamp()

    def period_start(self, now=None):
        """The moment the running period began. Worked out anew each time, so midnight is never missed."""
        now, period = self.clock() if now is None else now, self.period
        d = self._date(now).date()
        if period == "run":
            return 0.0
        if period == "week":
            d -= datetime.timedelta(days=d.weekday())
        elif period == "month":
            d = d.replace(day=1)
        elif period != "day":
            return now - int(period[:-1]) * 3600
        return self._at(d)

    def next_reset(self):
        """When more downloads are allowed again (seconds since 1970), or None: not before the next start."""
        now, period = self.clock(), self.period
        d = self._date(now).date()
        if period == "run":
            return None
        if period == "day":
            return self._at(d + datetime.timedelta(days=1))
        if period == "week":
            return self._at(d + datetime.timedelta(days=7 - d.weekday()))
        if period == "month":
            return self._at((d.replace(day=1) + datetime.timedelta(days=32)).replace(day=1))
        hours = int(period[:-1]) * 3600
        with self.lock:
            r = self.db.execute("SELECT MIN(reserved) FROM tickets WHERE counts>0 AND state!='refunded' AND reserved>?",
                                (now - hours,)).fetchone()[0]
        return self._blocked() or (r + hours if r else now)

    def _used(self):
        if self.period == "run":
            q, a = "run=?", (RUN_ID,)
        elif PERIOD.match(self.period).group(1):
            q, a = "reserved>?", (self.period_start(),)
        else:
            q, a = "reserved>=?", (self.period_start(),)
        return self.db.execute(f"SELECT COALESCE(SUM(counts),0) FROM tickets WHERE state!='refunded' AND {q}", a).fetchone()[0]

    def used(self):
        """Counted downloads in this period, the ones under way included."""
        with self.lock:
            return self._used()

    def remaining(self):
        """How many more files may be downloaded now. None: no limit."""
        with self.lock:
            if self._blocked():
                return 0
            return max(0, self.limit - self._used()) if self.limit else None

    def _blocked(self):
        """The site said the limit is reached: until when (or 0)."""
        until, run = float(self._setting("blocked_until", 0) or 0), self._setting("blocked_run", "")
        if run:
            return float("inf") if run == RUN_ID else 0
        return until if until > self.clock() else 0

    def used_up(self, why=""):
        """The site itself says the limit is reached: nothing more until the period ends."""
        end = self.next_reset() if self.period != "run" else None
        if end is not None and PERIOD.match(self.period).group(1):
            end = self.clock() + int(self.period[:-1]) * 3600
        with self._write():
            self._set("blocked_run", RUN_ID if end is None else "")
            self._set("blocked_until", end or 0)
            self._set("blocked_why", why)

    def site_says(self, used):
        """The site shows its own counter. If it is higher than ours, ours is raised to it."""
        with self._write():
            more = int(used) - self._used()
            if more > 0:
                now = self.clock()
                self.db.execute("INSERT INTO tickets VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    uuid.uuid4().hex, "counter", "", more, "committed", now, now, None, None,
                    f"the site's own counter says {used}", RUN_ID, os.getpid(), process_mark()))
        return max(0, more)

    # ---------- tickets ----------
    def reserve(self, kind, address):
        """A ticket for one file, or None: the allowance is used up. Kinds that don't count (pictures)
        always get one."""
        counts = kind in self.kinds
        with self._write():
            if counts and (self._blocked() or (self.limit and self._used() >= self.limit)):
                return None
            t = Ticket(uuid.uuid4().hex, kind, address or "", counts)
            self.db.execute("INSERT INTO tickets VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                t.id, kind, t.address, int(counts), "reserved", self.clock(), None, None, None, "", RUN_ID, os.getpid(), process_mark()))
        return t

    def count_extra(self, kind, address, why=""):
        """The site counted a file that had no ticket. It is written down even above the limit."""
        now = self.clock()
        t = Ticket(uuid.uuid4().hex, kind, address or "", kind in self.kinds)
        with self._write():
            self.db.execute("INSERT INTO tickets VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                t.id, kind, t.address, int(t.counts), "committed", now, now, None, None, why, RUN_ID, os.getpid(), process_mark()))
        return t

    @staticmethod
    def _id(ticket):
        return ticket.id if isinstance(ticket, Ticket) else str(ticket)

    def commit(self, ticket, sha256, size):
        """The file is complete. 'committed'; or 'duplicate': the same file was saved before, so the
        ticket is given back; or 'refunded': there was nothing in it."""
        i = self._id(ticket)
        with self._write():
            r = self.db.execute("SELECT * FROM tickets WHERE id=?", (i,)).fetchone()
            if r is None:
                raise LedgerError("there is no such ticket")
            if r["state"] == "committed":
                return "committed"
            if not size or int(size) <= 0 or not sha256:
                self._close(i, "refunded", None, size, "the file came back empty")
                return "refunded"
            sha256 = str(sha256).lower()
            if self.db.execute("SELECT 1 FROM tickets WHERE sha256=? AND state='committed' AND id!=?", (sha256, i)).fetchone():
                self._close(i, "refunded", sha256, size, "the same file was saved before")
                return "duplicate"
            # a ticket given back too early (its owner seemed gone) counts after all: the file is here
            self._close(i, "committed", sha256, size, "")
            return "committed"

    def _close(self, i, state, sha256, size, why):
        self.db.execute("UPDATE tickets SET state=?, closed=?, sha256=?, size=?, why=? WHERE id=?",
                        (state, self.clock(), sha256, size, why, i))

    def refund(self, ticket, why=""):
        """The file didn't come. True if the ticket was given back, False if it was closed already."""
        with self._write():
            n = self.db.execute("UPDATE tickets SET state='refunded', closed=?, why=? WHERE id=? AND state='reserved'",
                                (self.clock(), str(why), self._id(ticket))).rowcount
        return bool(n)

    @contextlib.contextmanager
    def fetching(self, kind, address):
        """with ledger.fetching(...) as ticket: a ticket (or None) that is given back unless committed."""
        t = self.reserve(kind, address)
        try:
            yield t
        except BaseException as e:
            if t is not None:
                self.refund(t, f"it failed: {type(e).__name__}: {str(e)[:200]}")
            raise
        if t is not None:
            self.refund(t, "it was not finished")

    def give_back_abandoned(self):
        """Tickets of a program that was stopped or crashed in the middle. Returns how many."""
        n = 0
        with self._write():
            for r in self.db.execute("SELECT id, reserved, run, pid, mark FROM tickets WHERE state='reserved'").fetchall():
                if r["run"] == RUN_ID and r["pid"] == os.getpid():
                    continue
                if r["pid"] == os.getpid():                # our own number, taken over from a program that ended
                    gone = not r["mark"] or r["mark"] != process_mark()
                else:
                    gone = not process_alive(r["pid"], r["mark"])
                if gone or self.clock() - r["reserved"] > self.ABANDONED:
                    self._close(r["id"], "refunded", None, None, "the program stopped before the file was complete")
                    n += 1
        return n

    # ---------- looking things up ----------
    def have(self, address):
        """The saved file for an address: {'sha256', 'size', 'closed'}, or None. Ask before reserving."""
        with self.lock:
            r = self.db.execute(
                "SELECT sha256, size, closed FROM tickets WHERE address=? AND sha256 IS NOT NULL AND "
                "(state='committed' OR why='the same file was saved before') ORDER BY closed DESC", (address,)).fetchone()
        return dict(r) if r else None

    def entries(self, state=None):
        """Every ticket, oldest first, as dictionaries with their times in words."""
        with self.lock:
            rows = self.db.execute("SELECT id, kind, address, counts, state, reserved, closed, sha256, size, why FROM tickets"
                                   + (" WHERE state=?" if state else "") + " ORDER BY reserved, rowid", (state,) if state else ()).fetchall()
        when = lambda t: self._date(t).strftime("%Y-%m-%d %H:%M:%S") if t else ""  # noqa: E731
        return [{**dict(r), "reserved_at": when(r["reserved"]), "closed_at": when(r["closed"])} for r in rows]

    def in_words(self):
        """One sentence for the person."""
        if not self.limit:
            return f"{self.used()} files downloaded in this period; no limit is set."
        per = {"day": "today", "week": "this week", "month": "this month", "run": "in this run"}.get(
            self.period, f"in the last {self.period[:-1]} hours")
        return f"{self.used()} of {self.limit} downloads used {per}."
