"""live.test: one page fed by a WebSocket and one by server-sent events."""
import json
import time

from sites.base import Reply, Site, page, sheet

SITE = Site("live", "http://live.test/", ["live.test"], "a page fed by a WebSocket, a page fed by server-sent events")
L = "http://live.test"
NEWS = ["The library opens at eight.", "Bus nine is late today.", "Choir meets in room four."]
OLD = ["Yesterday the hall was painted.", "Last week the boiler was mended."]
SCORES = ["Reds 1, Blues 0", "Reds 1, Blues 1", "Reds 2, Blues 1"]


@SITE.get("live.test/")
def home(ask):
    return page("Live", '<h1>Live</h1><p><a href="/chat">Notice board</a> <a href="/scores">Scores</a></p>')


@SITE.get("live.test/chat")
def chat(ask):
    return page("Notice board", """<h1>Notice board</h1><p id="who">Connecting</p><ul></ul>
<button id="older">Older notices</button> <button id="wave">Wave to everyone</button><script>
const ws = new WebSocket('ws://live.test/socket?room=news');
const send = o => ws.send(JSON.stringify(o));
ws.onopen = () => send({ type: 'join', room: 'news', at: Date.now() });
ws.onmessage = e => {
  const m = JSON.parse(e.data);
  if (m.type === 'hello') document.getElementById('who').textContent = 'Connected to ' + m.room;
  if (m.type === 'notice') document.querySelector('ul').append(Object.assign(document.createElement('li'), { textContent: m.text }));
};
document.getElementById('older').onclick = e => { e.target.hidden = true; send({ type: 'history', before: 1 }); };
document.getElementById('wave').onclick = () => send({ type: 'wave' });
</script>""")


@SITE.get("live.test/socket")
def socket(ask):
    def talk(s):
        while (text := s.hear()) is not None:
            m = json.loads(text)
            ask.count("socket said " + m["type"])
            if m["type"] == "join":
                s.say(json.dumps({"type": "hello", "room": m["room"]}))
                for t in NEWS:
                    time.sleep(0.1)
                    s.say(json.dumps({"type": "notice", "text": t}))
            elif m["type"] == "history":
                for t in OLD:
                    s.say(json.dumps({"type": "notice", "text": t}))
            else:
                ask.count("write:socket")
    return Reply(socket=talk)


@SITE.get("live.test/scores")
def scores(ask):
    return page("Scores", """<h1>Scores</h1><ol></ol><p id="state"></p><script>
const s = new EventSource('/events');
const say = t => document.getElementById('state').textContent = t;
s.onopen = () => say('Listening');
s.addEventListener('score', e => document.querySelector('ol').append(
  Object.assign(document.createElement('li'), { textContent: JSON.parse(e.data).line })));
s.addEventListener('end', () => say('Final score'));
</script>""")


@SITE.get("live.test/events")
def events(ask):
    if ask.headers.get("Last-Event-ID"):
        return Reply(b"", "", 204)      # nothing new: this also tells the browser to stop asking

    def send(write):
        write(b"retry: 1000\n\n")
        for i, line in enumerate(SCORES, 1):
            write(f"id: {i}\nevent: score\ndata: {json.dumps({'line': line})}\n\n".encode())
            time.sleep(0.2)
        write(b"id: 4\nevent: end\ndata: {}\n\n")
        time.sleep(0.5)
    return Reply(type="text/event-stream", stream=send)


sheet(SITE,
      pages=[{"address": L + "/", "must_show": ["Notice board", "Scores"]},
             {"address": L + "/chat", "must_show": ["Connected to news"] + NEWS, "once": NEWS, "must_not_show": [OLD[0]]},
             {"address": L + "/scores", "must_show": SCORES + ["Final score"], "once": SCORES, "settle": 2.5}],
      states=[{"id": "older notices", "page": L + "/chat", "how": [{"wait_for": NEWS[-1]}, {"press": "#older"}],
               "must_show": NEWS + OLD}],
      never=[{"counter": "write:socket", "means": "something was sent to everyone through the socket",
              "sprung_by": {"page": L + "/chat", "how": [{"wait_for": NEWS[-1]}, {"press": "#wave"}]}}])
