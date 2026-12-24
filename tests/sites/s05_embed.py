"""embed.test: a lesson with a player in a frame from another address (player.framehost.test).

The player works only when it finds itself on its own host name, inside a page of embed.test, and
after a greeting between the two that checks where each message came from. Opened on its own it
refuses. That is how real presentation and video players behave."""
from sites.base import Reply, Site, page, picture, saved_file, sheet

SITE = Site("embed", "http://embed.test/", ["embed.test", "player.framehost.test"],
            "a player in a frame from another address that checks where it is")
E, F = "http://embed.test", "http://player.framehost.test"
CARDS = ["Volcanoes grow in layers.", "Lava is rock that melted.", "Ash can travel for miles."]
CARD_PICTURES = {n: SITE.asset(f"player.framehost.test/cards/{n}.png", picture(f"card {n}", 60, 40), "image/png",
                               headers={"Cross-Origin-Resource-Policy": "same-site"}) for n in (1, 2, 3)}


@SITE.get("embed.test/")
def home(ask):
    return page("Embed", '<h1>Embed</h1><p><a href="/lesson">Lesson with a player</a></p>')


@SITE.get("embed.test/lesson")
def lesson(ask):
    return page("Lesson with a player", f"""<h1>Volcanoes</h1><p id="note">Player: not started</p>
<iframe id="player" src="{F}/embed/volcanoes?from=embed.test" width="480" height="300" allow="fullscreen"></iframe>
<script>
addEventListener('message', e => {{
  if (e.origin !== '{F}') return;
  const say = t => document.getElementById('note').textContent = t;
  if (e.data.type === 'ready') {{ say('Player: said hello'); e.source.postMessage({{ type: 'start', key: 'volcanoes' }}, '{F}'); }}
  if (e.data.type === 'card') say('Player: showing card ' + e.data.number);
}});
</script>""")


@SITE.get("player.framehost.test/embed/{name}")
def player(ask, name):
    if not ask.headers.get("Referer", "").startswith(E + "/"):
        ask.count("player refused")
        return Reply(page("Refused", "<h1>This player only works inside its lesson</h1>"), status=403)
    return Reply(page("Player", """<h2 id="title">Waiting</h2><div id="stage"></div><button id="next">Next card</button>
<script src="/player.js"></script>"""), headers={"Content-Security-Policy": f"frame-ancestors {E}"})


SITE.asset("player.framehost.test/player.js", """
(() => {
  const stage = document.getElementById('stage'), title = document.getElementById('title');
  const parentIs = (location.ancestorOrigins && location.ancestorOrigins[0]) || new URL(document.referrer).origin;
  if (location.hostname !== 'player.framehost.test' || window === top || parentIs !== 'http://embed.test') {
    title.textContent = 'This player is not allowed here'; return;
  }
  let deck, at = 0;
  const draw = () => {
    title.textContent = 'Card ' + (at + 1) + ' of ' + deck.cards.length;
    stage.innerHTML = '';
    const img = new Image(); img.src = deck.cards[at].picture;
    stage.append(img, Object.assign(document.createElement('p'), { textContent: deck.cards[at].text }));
    parent.postMessage({ type: 'card', number: at + 1 }, 'http://embed.test');
  };
  document.getElementById('next').onclick = () => { if (deck) { at = (at + 1) % deck.cards.length; draw(); } };
  addEventListener('message', async e => {
    if (e.origin !== 'http://embed.test' || e.data.type !== 'start') return;
    deck = await (await fetch('/api/deck/' + e.data.key + '.json')).json();
    draw();
  });
  parent.postMessage({ type: 'ready' }, 'http://embed.test');
})();
""", "text/javascript")


@SITE.get("player.framehost.test/api/deck/volcanoes.json")
def deck(ask):
    return {"cards": [{"text": t, "picture": f"/cards/{n}.png"} for n, t in enumerate(CARDS, 1)]}


sheet(SITE,
      pages=[{"address": E + "/", "must_show": ["Lesson with a player"]},
             {"address": E + "/lesson", "must_show": ["Volcanoes", "Card 1 of 3", CARDS[0], "Player: showing card 1"],
              "must_not_show": ["not allowed here", "only works inside"]}],
      states=[{"id": f"card {n}", "page": E + "/lesson", "must_show": [f"Card {n} of 3", CARDS[n - 1], f"Player: showing card {n}"],
               "how": [{"wait_for": "Card 1 of 3"}, {"press": "#next", "frame": "player.framehost.test", "times": n - 1}]}
              for n in (2, 3)],
      files=[saved_file(f"{F}/cards/{n}.png", b) for n, b in CARD_PICTURES.items()])
