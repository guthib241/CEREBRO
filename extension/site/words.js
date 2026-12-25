// The words and addresses that the safety rules go by. Written by tests/extension_gate_check.py --write from
// anysite/gate.py, which says what each list is for. Do not change them here: change them there and write this again.
export const HARD_WORDS = [
  "log(?:ging)?[ -]?(?:out|off)", "sign(?:ing)?[ -]?(?:out|off)", "delet(?:e|es|ing)", "destroy", "remove", "erase", "un-?subscribe", "unenrol+", "deactivate",
  "close (?:my |your )?account", "submit", "send", "buy", "purchase", "check ?out", "place (?:an? |my |your )?order", "order now",
  "mark(?:ed)? (?:it |this |these |all |lesson |unit |page |activity |task |everything )*as", "mark (?:all|complete|completed|done|read|unread|finished)",
  "cancel", "start (?:the |this |your |my |a )?(?:quiz|test|exam|assessment|attempt|trial)", "attempt (?:the |this )?(?:quiz|test|exam)",
  "complete (?:the |this |my )?(?:lesson|unit|activity|task|course|module|step|section)(?: (?:and|&) \\w+)?", "add to", "add colleagues?", "invite", "upload",
  "upgrade", "renew", "reset", "e-?mail (?:this|me|to)", "send us feedback", "report (?:an?|this|abuse|problem|issue)", "copy to", "move to", "sign[ -]?up",
  "create (?:an? )?account", "unfollow", "unlike", "un-?enrol+",
];
export const SOFT_WORDS = [
  "save", "saved", "complete", "completed", "done", "finish", "finished", "follow", "following", "enrol+(?:ed|ment)?", "likes?", "liked", "add", "planner",
  "order", "share", "assign", "favou?rites?", "bookmark(?:ed|s)?", "e-?mail", "subscribe", "subscribed", "subscription", "edit", "rename", "duplicate", "rate",
  "vote", "begin", "join", "leave", "register", "accept", "agree", "decline", "archive", "restore", "unlock", "undo", "publish", "reply", "create", "approve",
  "reject", "pay", "payment", "transfer", "feedback", "newsletter", "live chat", "chat with", "ask me", "donate", "confirm",
  "mark(?! ?-?(?:schemes?|sheets?|making|up|twain)\\b)", "pin", "unpin", "turn (?:on|off)", "enable", "disable", "translate", "connection test", "add your",
];
export const OTHER_LANGUAGES = [
  "eliminar", "borrar", "cerrar sesi[oó]n", "salir", "comprar", "pagar", "guardar", "enviar", "cancelar", "suscribir(?:se|me)?", "marcar", "completar",
  "finalizar", "seguir", "me gusta", "a[nñ]adir", "excluir", "apagar", "terminar sess[aã]o", "sair", "salvar", "inscrever(?:-se)?", "curtir", "adicionar",
  "concluir", "elimina", "cancella", "esci", "acquista", "paga", "salva", "invia", "annulla", "iscriviti", "segna", "completa", "segui", "mi piace", "aggiungi",
  "supprimer", "effacer", "(?:se )?d[ée]connecter", "d[ée]connexion", "acheter", "payer", "enregistrer", "envoyer", "annuler", "s'abonner", "abonner",
  "marquer", "terminer", "suivre", "j'aime", "ajouter", "valider", "soumettre", "retirer", "l[öo]schen", "entfernen", "abmelden", "ausloggen", "kaufen",
  "bezahlen", "bestellen", "speichern", "senden", "absenden", "abbrechen", "abonnieren", "k[üu]ndigen", "markieren", "abschlie(?:ß|ss)en", "folgen",
  "gef[äa]llt mir", "hinzuf[üu]gen", "einschreiben", "verwijderen", "uitloggen", "afmelden", "kopen", "betalen", "opslaan", "verzenden", "versturen",
  "annuleren", "markeren", "voltooien", "volgen", "toevoegen", "usu[nń]", "wyloguj(?: si[eę])?", "kup", "zap[lł]a[cć]", "zapisz", "wy[sś]lij", "anuluj",
  "oznacz", "obserwuj", "radera", "ta bort", "logga ut", "k[öo]p", "spara", "skicka", "avbryt", "slet", "log ud", "logg ut", "k[øo]b", "lagre", "poista",
  "kirjaudu ulos", "tallenna", "l[äa]het[äa]", "[çc][ıi]k[ıi][şs]", "kaydet", "g[öo]nder", "sat[ıi]n al", "öde", "iptal", "tamamla", "takip et", "be[gğ]en",
  "удалить", "выйти", "выход", "купить", "оплатить", "сохранить", "отправить", "отменить", "подписаться", "отписаться", "отметить", "завершить", "нравится",
  "добавить", "видалити", "вийти", "купити", "зберегти", "надіслати", "скасувати",
];
export const OTHER_SCRIPTS = [
  "删除", "刪除", "移除", "退出", "登出", "注销", "購買", "购买", "支付", "付款", "保存", "提交", "发送", "發送", "取消", "订阅", "訂閱", "标记", "標記", "完成", "关注", "關注", "点赞", "收藏", "加入", "下单",
  "削除", "ログアウト", "サインアウト", "購入", "支払", "送信", "キャンセル", "登録", "完了", "フォロー", "いいね", "追加", "삭제", "로그아웃", "구매", "결제", "저장", "제출", "보내기", "취소", "구독", "완료", "팔로우",
  "좋아요", "추가", "حذف", "تسجيل الخروج", "شراء", "ادفع", "حفظ", "إرسال", "إلغاء", "اشترك", "متابعة", "إضافة", "إكمال", "מחק", "התנתק", "קנה", "שמור", "שלח",
  "ביטול", "हटाएं", "लॉग आउट", "खरीदें", "भुगतान", "सहेजें", "भेजें", "रद्द करें", "सदस्यता",
];
export const ICON_WORDS = [
  "basket", "bell", "bin", "bookmark", "cart", "complete", "delete", "downvote", "edit", "fav", "favorite", "favourite", "flag", "follow", "heart", "like",
  "logout", "love", "pencil", "pin", "plus1", "power", "remove", "save", "send", "share", "signout", "star", "thumb", "thumbs", "tick", "trash", "upvote",
  "vote",
];
export const SEGMENT_VERBS = [
  "accept", "add", "approve", "basket", "billing", "bookmark", "buy", "cancel", "cart", "checkout", "complete", "deactivate", "decline", "delete", "destroy",
  "dismiss", "duplicate", "enrol", "enroll", "erase", "exit", "favorite", "favourite", "finish", "follow", "impersonate", "join", "leave", "like", "pause",
  "pay", "publish", "purchase", "remove", "rename", "renew", "reset", "restore", "save", "send", "submit", "subscribe", "trash", "unbookmark", "unenrol",
  "unenroll", "unfavorite", "unfavourite", "unfollow", "unlike", "unsave", "unsubscribe", "upgrade", "vote",
];
export const SEGMENT_AFTER_ID = [
  "archive", "close", "done", "edit", "move", "order", "pin", "rate", "share", "start", "stop", "unpin", "unread", "unwatch",
];
export const WRITE_TOKENS = [
  "accept", "ack", "acknowledge", "activate", "add", "answer", "apply", "approve", "archive", "assign", "attempt", "begin", "book", "bookmark", "buy", "cancel",
  "checkout", "claim", "clear", "comment", "commit", "complete", "completed", "completion", "confirm", "copy", "create", "deactivate", "decline", "decrement",
  "delete", "destroy", "disable", "dismiss", "drop", "duplicate", "edit", "email", "enable", "end", "enrol", "enroll", "erase", "execute", "favorite",
  "favourite", "finish", "follow", "grade", "import", "increment", "insert", "invite", "join", "leave", "like", "lock", "log", "logoff", "logout", "mark",
  "merge", "move", "mutate", "mutation", "notify", "patch", "pay", "progress", "publish", "purchase", "put", "rate", "record", "redeem", "register", "reject",
  "remove", "rename", "replace", "reply", "reset", "restore", "revoke", "run", "save", "seen", "send", "set", "share", "signoff", "signout", "start", "stop",
  "store", "submit", "subscribe", "toggle", "touch", "track", "trash", "unarchive", "unassign", "unenrol", "unenroll", "unfollow", "unlike", "unlock",
  "unpublish", "unset", "unsubscribe", "update", "upload", "upsert", "viewed", "vote", "write",
];
export const WRITE_ONLY_POST = [
  "order", "post", "view",
];
export const READ_TOKENS = [
  "autocomplete", "browse", "facets", "fetch", "filter", "filters", "find", "get", "gets", "list", "load", "lookup", "more", "pager", "paginate", "pagination",
  "queries", "query", "retrieve", "search", "sort", "suggest", "suggestions", "typeahead",
];
export const PROGRESS_TOKENS = [
  "analytics", "attendance", "beacon", "complete", "completed", "completion", "heartbeat", "impression", "impressions", "keepalive", "lastseen", "metrics",
  "pageview", "pageviews", "progress", "rum", "scorm", "seen", "statement", "statements", "telemetry", "timespent", "track", "tracker", "tracking", "viewed",
  "xapi",
];
export const PROGRESS_PAIRS = [
  "collect ", "last seen", "last viewed", "last visited", "log event", "log events", "page view", "time spent",
];
export const OWN_NEVER = [
  "archive", "buy", "cancel", "checkout", "deactivate", "delete", "destroy", "dismiss", "edit", "enrol", "enroll", "follow", "invite", "like", "logoff",
  "logout", "mark", "pay", "publish", "purchase", "remove", "rename", "revoke", "save", "send", "share", "signoff", "signout", "submit", "subscribe", "toggle",
  "unenrol", "unenroll", "unfollow", "unlike", "unsubscribe", "upload", "vote",
];
export const PAGING = [
  "after", "asc", "before", "currentpage", "cursor", "desc", "dir", "direction", "facet", "facets", "filter", "filters", "first", "index", "keyword",
  "keywords", "last", "limit", "number", "offset", "order", "orderby", "p", "page", "paged", "pageindex", "pageno", "pagenum", "pagenumber", "pages",
  "pagesize", "per", "perpage", "q", "query", "search", "size", "skip", "sort", "sortby", "sorting", "start", "take", "term", "top",
];
export const NEVER_PAGING = [
  "act", "action", "cmd", "command", "do", "event", "id", "method", "mode", "op", "operation", "task", "type",
];
export const DOCUMENT_EXT = [
  ".7z", ".ai", ".apk", ".azw", ".azw3", ".bz2", ".djvu", ".dmg", ".doc", ".docm", ".docx", ".dot", ".dotx", ".epub", ".exe", ".flipchart", ".gdoc", ".ggb",
  ".gsheet", ".gslides", ".gz", ".h5p", ".imscc", ".indd", ".iso", ".key", ".mbz", ".mobi", ".msi", ".notebook", ".numbers", ".odp", ".ods", ".odt", ".pages",
  ".pdf", ".pkg", ".pot", ".potx", ".pps", ".ppsx", ".ppt", ".pptm", ".pptx", ".ps", ".psd", ".rar", ".rtf", ".scorm", ".stl", ".tar", ".tgz", ".wpd", ".xls",
  ".xlsb", ".xlsm", ".xlsx", ".zip",
];
export const VIDEO_EXT = [
  ".3g2", ".3gp", ".avi", ".f4v", ".flv", ".m2ts", ".m4v", ".mkv", ".mov", ".mp4", ".mpeg", ".mpg", ".mts", ".ogv", ".vob", ".webm", ".wmv",
];
export const AUDIO_EXT = [
  ".aac", ".aif", ".aiff", ".amr", ".flac", ".m4a", ".m4b", ".mid", ".midi", ".mp3", ".oga", ".ogg", ".opus", ".wav", ".weba", ".wma",
];
export const STREAM_EXT = [
  ".ism", ".ismv", ".m3u8", ".m4s", ".mpd", ".ts",
];
export const PAGE_EXT = [
  "", ".action", ".asp", ".aspx", ".cfm", ".cgi", ".dll", ".do", ".htm", ".html", ".jsp", ".jspx", ".nsf", ".php", ".php3", ".php5", ".pl", ".shtml", ".xhtml",
];
export const COOKIE_WORDS = new RegExp("cookie|consent|gdpr|\\baccept all\\b|\\bnecessary only\\b|\\breject all\\b", "i");
export const SEGMENT_PHRASES = new RegExp("^(?:mark[-_](?:all[-_])?(?:as[-_])?(?:read|unread|complete|completed|done|seen|finished)|add[-_]to[-_](?:cart|basket|wishlist|planner|favou?rites|list|bag|library)|password[-_]reset|reset[-_]password|close[-_]account|start[-_](?:quiz|test|exam|trial)|toggle[-_]?\\w*)$", "i");
export const RUN_TOGETHER = new RegExp("^(?:toggle|unsubscribe|unenrol|delete|destroy|logout|logoff|signout|signoff|addto|markas|markcomplete|markdone|markread|checkout)\\w*$", "i");
export const FORGERY_PARAM = new RegExp("^(?:add-to-cart|_?wp_?nonce|sesskey|_?csrf\\w*|_?xsrf\\w*|authenticity_token|nonce|_token|form_key|form_token|__requestverificationtoken)$", "i");
export const ACTION_PARAM = new RegExp("^(?:action|do|op|cmd|command|task|method|act|func|function|fn|operation|wc-ajax|ajax|methodname|_method|_action|req|request)$", "i");
export const SIGN_IN_PATH = new RegExp("/(?:oauth2?|connect|openid-connect|auth|token)/token(?:/|$)|/token/?$|/(?:auth|session|token|sessions)/(?:refresh|renew)(?:/|$)|/refresh[-_]?token(?:/|$)|/(?:csrf|xsrf)(?:[-_]?(?:token|cookie))?(?:/|$)|/api/auth/(?:session|csrf|_log)(?:/|$)|/accounts:(?:lookup|signInAnonymously)$|/silent[-_]?refresh(?:/|$)", "i");
export const KNOWN_READ_ACTIONS = new RegExp("^(?:facetwp_\\w+|alm_get_posts|jet_engine_ajax|jet_smart_filters|ajax_pagination|infinite_scroll|resetPage|\\$refresh|setPage|sortBy|loadMore|(?:next|prev|previous|first|last|goto|go[-_]to)[-_]?(?:page|slide|step)?)$", "i");
export const DOWNLOADISH = new RegExp("/downloads?(/|$)|[?&](download|dl|export)=|[?&]format=(pdf|docx?|pptx?|xlsx?|csv|zip)\\b|/export(/|$)|/attachments?/[^/]+|/zip(/|$)|/pdf(/|$)|/docx?(/|$)|/pptx?(/|$)|/[^/?#]*(download|getfile|get-file|get_file|fetchfile)[^/?#]*(\\.\\w+)?(\\?|$)|/(get|fetch|serve|open)[-_]?(file|attachment|document)s?(/|$|\\?)|[?&]download_id=", "i");
export const FILE_PARAM = new RegExp("[?&](file|fileid|file_id|attachment|attachment_id|docid|doc_id)=", "i");
export const FILE_TYPE = new RegExp("^(?:application/(?:pdf|zip|x-zip|x-rar|x-7z|epub|msword|rtf|vnd\\.(?:ms-(?:excel|powerpoint|word)|openxml|oasis)|x-tar|gzip|vnd\\.rar)|(video)/|(audio)/|(application/(?:vnd\\.apple\\.mpegurl|x-mpegurl|dash\\+xml)))", "i");
export const SECRET_PARAM = new RegExp("token|secret|sess|sid$|csrf|xsrf|nonce|passw|pwd|auth|signature|^sig$|^key$|api[-_]?key|code$|^x-(?:amz|goog)-|ticket|jwt|credential|hdnts|policy", "i");
export const CONNECTION_WORDS = new RegExp("^(?:ping|pong|heartbeat|phx_join|phx_leave|connect|connection_init|pusher:\\w+|subscribe|unsubscribe|sub|unsub|hello|ack|connection_ack|join|access_token|auth|authenticate)$", "i");
export const KNOWN_READS = [
  [new RegExp("", 'i'), new RegExp("/1/indexes/[^/]+/(?:query|queries|browse|facets/[^/]+/query)$", 'i')],
  [new RegExp("", 'i'), new RegExp("/(?:_search|_msearch|_count|_mget)(?:/template)?$", 'i')],
  [new RegExp("", 'i'), new RegExp("/api/as/v1/engines/[^/]+/(?:search|multi_search|query_suggestion)(?:\\.json)?$", 'i')],
  [new RegExp("", 'i'), new RegExp("/indexes/[^/]+/(?:search|documents/fetch)$|/multi[-_]search$|/documents/search$", 'i')],
  [new RegExp("", 'i'), new RegExp("/documents(?:/[^:]*)?:(?:runQuery|batchGet|runAggregationQuery|listCollectionIds)$", 'i')],
  [new RegExp("", 'i'), new RegExp("/google\\.firestore\\.v1\\.Firestore/(?:Listen/channel|RunQuery|BatchGetDocuments)$", 'i')],
  [new RegExp("", 'i'), new RegExp("/api/v3/(?:loadPageChunk|loadCachedPageChunk\\w*|queryCollection|syncRecordValues\\w*|getRecordValues\\w*|getPublicPageData\\w*|getSignedFileUrls|search)$", 'i')],
  [new RegExp("", 'i'), new RegExp("/youtubei/v1/(?:browse|search|next|player|guide|get_transcript)$", 'i')],
  [new RegExp("", 'i'), new RegExp("/views/ajax/?$", 'i')],
  [new RegExp("", 'i'), new RegExp("/data/query/[^/]+$", 'i')],
];
