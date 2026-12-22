"""Chat TTS from the chat to the speakers: a stand-in for Twitch's chat server on this PC, and a stand-in voice.
Run: python -m pytest app/tests   (skipped where there's no screen for Tk)"""
import os
import queue
import socket
import ssl
import sys
import threading
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

tk = pytest.importorskip("tkinter")
from reelstudio.tts import chat_tts as ct  # noqa: E402


# ------------------------------------------------------------------------------------ Twitch's chat server
class Twitch:
    """Takes connections and says what it's told to."""

    def __init__(self):
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.port, self.heard, self.conns = self.srv.getsockname()[1], [], []
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            self.conns.append(c)
            threading.Thread(target=self.listen, args=(c,), daemon=True).start()

    def listen(self, c):
        try:
            for line in c.makefile("r", encoding="utf-8", newline="\r\n"):
                self.heard.append(line.strip())
                if line.startswith("JOIN "):
                    c.sendall(f":justinfan1!x@x JOIN {line.split()[1]}\r\n".encode())
        except (OSError, ValueError):
            pass

    def say(self, raw):
        self.conns[-1].sendall(raw if isinstance(raw, bytes) else raw.encode("utf-8"))


@pytest.fixture
def twitch(monkeypatch):
    t = Twitch()
    monkeypatch.setattr(ct.TwitchChat, "HOST", "127.0.0.1")
    monkeypatch.setattr(ct.TwitchChat, "PORT", t.port)
    monkeypatch.setattr(ssl, "create_default_context", lambda *a, **k: SimpleNamespace(wrap_socket=lambda s, **kw: s))
    yield t
    t.srv.close()


def until(ok, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if ok():
            return
        time.sleep(0.02)
    raise AssertionError("never happened")


def msg(user, text, tags=""):
    return f"@display-name={user}{tags} :{user.lower()}!{user.lower()}@x PRIVMSG #me :{text}\r\n"


def drain(q, kind):
    out = []
    while True:
        try:
            k, v = q.get_nowait()
        except queue.Empty:
            return out
        if k == kind:
            out.append(v)


def test_a_whole_chat_session(twitch):
    q = queue.Queue()
    c = ct.TwitchChat("me", q)
    c.start()
    until(lambda: "JOIN #me" in twitch.heard)
    whole = msg("Ann", "héllo 😂 :) a:b", ";badges=moderator/1;mod=1").encode()
    twitch.say(whole[:41])                                  # messages can arrive in pieces, even mid-letter
    time.sleep(0.1)
    twitch.say(whole[41:] + msg("Bob", "\x01ACTION waves\x01").encode() + msg("Cy", "Cheer100 nice", ";bits=100").encode())
    twitch.say("@msg-id=resub;login=dee;display-name=Dee;msg-param-cumulative-months=7 :tmi.twitch.tv USERNOTICE #me :still\\s here\r\n")
    twitch.say("PING :tmi.twitch.tv\r\n:tmi.twitch.tv CLEARCHAT #me :bob\r\n\r\ngarbage\r\n")
    until(lambda: "PONG :tmi.twitch.tv" in twitch.heard)
    c.stop()
    items = list(q.queue)
    chat = [v for k, v in items if k == "chat"]
    ev = [v for k, v in items if k == "event"]
    assert [(m["login"], m["text"]) for m in chat] == [("ann", "héllo 😂 :) a:b"), ("bob", "waves"), ("cy", "Cheer100 nice")]
    assert chat[0]["is_mod"] and chat[0]["badges"] == ["mod"] and not chat[1]["is_mod"] and chat[2]["bits"] == 100
    assert [(e["kind"], e["name"]) for e in ev] == [("bits", "Cy"), ("resub", "Dee")] and ev[1]["months"] == "7"
    assert ev[0]["message"] == "nice"


def test_it_comes_back_after_a_drop(twitch, monkeypatch):
    q = queue.Queue()
    c = ct.TwitchChat("me", q)
    wait = c.stop_flag.wait
    monkeypatch.setattr(c.stop_flag, "wait", lambda d=None: wait(0.02))
    c.start()
    for n in range(1, 4):
        until(lambda: twitch.heard.count("JOIN #me") == n)
        if n == 1:
            twitch.say(":tmi.twitch.tv RECONNECT\r\n")
        elif n == 2:
            twitch.conns[-1].shutdown(socket.SHUT_RDWR)
    twitch.say(msg("Ann", "back"))
    until(lambda: any(k == "chat" for k, _ in list(q.queue)))
    c.stop()
    c.join(5)
    assert not c.is_alive() and drain(q, "chat")[0]["text"] == "back"


# ------------------------------------------------------------------------------------ what's read, and how
@pytest.fixture(scope="module")
def _tts():
    try:
        root = tk.Tk()
    except Exception:
        pytest.skip("no screen for Tk")
    root.withdraw()
    a = ct.App(root)
    yield a
    a.speaker.shutdown()
    root.destroy()


@pytest.fixture
def tts(_tts, monkeypatch):
    a = _tts
    a.said = []
    monkeypatch.setattr(a.speaker, "say", lambda text, entry, **kw: a.said.append((text, entry["voice"], kw)))
    monkeypatch.setattr(a, "save", lambda: None)
    keep = {k: a.data[k] for k in ("pack", "users", "viewer_info", "muted", "locked", "spotlight")}
    was = dict(a.s)
    a.data.update(pack={"one": {"voice": "v1"}, "two": {"voice": "v2"}, "vip": {"voice": "v3", "only": ["ann"]}},
                  users={}, viewer_info={}, muted=[], locked=[], spotlight=[])
    a.s.update(ct.DEFAULT_SETTINGS, default_voice="one", backup_voice="", confirm_change=False, x_log=False)
    a.last_spoke.clear()
    a.paused_var.set(False)

    def say(user, text, mod=False, **kw):
        n = len(a.said)
        a.handle_chat(dict({"login": user.lower(), "display": user, "text": text, "emotes": "", "is_mod": mod, "is_vip": mod,
                            "is_sub": mod, "badges": ["mod"] if mod else [], "bits": 0}, **kw))
        return [t for t, *_ in a.said[n:]]
    a.try_ = say
    yield a
    a.data.update(keep)
    a.s.clear()
    a.s.update(was)


def test_who_is_read(tts):
    assert tts.try_("Bob", "hi there") == ["hi there"]
    assert tts.try_("Nightbot", "follow me") == [] and tts.try_("Bob", "!drop") == []
    tts.s["who_can_use"] = "Mods only"
    assert tts.try_("Bob", "hi") == [] and tts.try_("Mo", "hi", mod=True) == ["hi"]
    tts.s.update(who_can_use="Everyone", read_names=True)
    assert tts.try_("Big_Bob", "hi") == ["Big Bob says: hi"]
    tts.s.update(read_names=False, prefix="$")
    assert tts.try_("Bob", "hi") == [] and tts.try_("Bob", "$ hi") == ["hi"]
    tts.s.update(prefix="", cooldown=30)
    assert tts.try_("Al", "a1") == ["a1"] and tts.try_("Al", "a2") == []


def test_mods_in_chat(tts):
    tts.try_("Mo", "!mute @Bob", mod=True)
    assert tts.try_("Bob", "hi") == [] and tts.try_("Bob", "!unmute bob") == [] and tts.data["muted"]
    tts.try_("Mo", "!unmute bob", mod=True)
    assert tts.try_("Bob", "hi") == ["hi"]
    tts.try_("Mo", "!tts off", mod=True)
    assert tts.try_("Bob", "hi") == []
    tts.try_("Mo", "!tts on", mod=True)
    tts.try_("Mo", "!spotlight bob", mod=True)
    assert tts.try_("Bob", "hi") == ["hi"] and tts.try_("Al", "hi") == []
    tts.try_("Mo", "!spotlight off", mod=True)
    assert tts.try_("Al", "hi") == ["hi"]


def test_picking_a_voice(tts):
    tts.try_("Bob", "!voice two")
    tts.try_("Bob", "hi")
    assert tts.said[-1][1] == "v2"
    tts.try_("Bob", "!voice 1")
    assert tts.voice_for("bob") == "one"
    for bad in ("vip", "3", "99", "0", "nope", "-1", "²"):        # someone else's voice, or none at all
        tts.try_("Bob", f"!voice {bad}")
        assert tts.voice_for("bob") == "one", bad
    tts.try_("Ann", "!voice vip")
    assert tts.voice_for("ann") == "vip"
    tts.try_("Mo", "!lock bob", mod=True)
    tts.try_("Bob", "!voice two")
    assert tts.voice_for("bob") == "one"
    tts.try_("Mo", "!setvoice bob two", mod=True)
    assert tts.voice_for("bob") == "two"
    tts.data["pack"]["two"]["disabled"] = True                    # switched off: the next one along
    assert tts.voice_for("bob") == "one"


def test_random_voice_when_every_voice_is_off(tts):
    for e in tts.data["pack"].values():
        e["disabled"] = True
    tts.s["random_for_new"] = True
    assert tts.try_("New", "hello") == ["hello"]
    tts.try_("New", "!voice random")
    assert tts.voice_for("new") in tts.data["pack"]


def test_volumes(tts):
    tts.data["pack"]["one"]["gain"] = 150
    tts.data["viewer_info"] = {"bob": {"volume": 50}, "al": {"volume": 0}}
    tts.try_("Bob", "hi")
    assert tts.said[-1][2]["gain"] == 75
    assert tts.try_("Al", "hi") == []                             # turned right down
    tts.try_("Cy", "hi")
    assert tts.said[-1][2]["gain"] == 150


def test_playing_at_no_volume_is_silent(tts, monkeypatch):
    asked = []

    def mci(cmd):
        asked.append(cmd)
        return "stopped" if "mode" in cmd else "10"
    monkeypatch.setattr(ct, "IS_WINDOWS", True)
    monkeypatch.setattr(ct, "mci", mci)
    tts.speaker.volume = 80
    for gain, level in ((0, 0), (100, 800), (50, 400), (200, 1000)):
        asked.clear()
        tts.speaker.play("x.wav", gain=gain)
        assert next(c for c in asked if "volume" in c).endswith(f"to {level}")


def test_a_full_queue_and_long_messages(tts, monkeypatch):
    monkeypatch.setattr(tts.speaker, "pending", lambda: 15)
    assert tts.try_("Bob", "hi") == []
    monkeypatch.setattr(tts.speaker, "pending", lambda: 0)
    got, = tts.try_("Bob", "alpha beta " * 80)
    assert len(got) <= 200 and got.split()[-1] in ("alpha", "beta")          # cut between words


def test_events(tts):
    e = {"login": "cy", "name": "Cy", "message": "gl hf", "bits": 100, "months": "3", "count": "5", "amount": "$5"}
    for k in ct.App.EV_SETTING:
        tts.handle_event(dict(e, kind=k))
    assert not tts.said                                            # all off until switched on
    tts.s.update(ev_subs=True, ev_gifts=True, ev_bits=True, ev_dono=True)
    for k in ("sub", "resub", "bits", "dono"):
        tts.handle_event(dict(e, kind=k))
    assert [t for t, *_ in tts.said] == ["Cy just subscribed! gl hf", "Cy resubscribed for 3 months! gl hf",
                                        "Cy cheered 100 bits! gl hf", "Cy donated $5! gl hf"]
    tts.said.clear()
    tts.handle_event(dict(e, kind="giftbomb", login="dee", name="Dee"))
    for _ in range(5):
        tts.handle_event({"kind": "gift", "login": "dee", "name": "Dee", "count": "1"})
    assert len(tts.said) == 1                                      # one line for five gifts
    tts.handle_event({"kind": "gift", "login": "dee", "name": "Dee", "count": "1"})
    assert len(tts.said) == 2
    for broken in ("{nope}", "{name", "{name.x.y}", "{0}", "{bits:%Q}"):          # a template typed wrong
        tts.s["ev_tpl_bits"] = broken
        tts.said.clear()
        tts.handle_event(dict(e, kind="bits"))
        assert tts.said[0][0] == "Cy cheered 100 bits! gl hf"


def test_whats_read(tts):
    c = lambda t, **kw: ct.clean_message(t, dict(ct.DEFAULT_SETTINGS, **kw), "")                 # noqa: E731
    assert c("look https://x.com/a?b=1 wow") == "look link wow"
    assert c("AAAAAAAAAA") in ("AAA", "aaa") and c("brb") == "be right back"
    assert c("no no no no no no") == "no no no"
    assert c("HELLO EVERYONE HOW ARE YOU") == "hello everyone how are you"
    assert c("@some_guy hi") == "some guy hi"
    assert c("🔥🔥") == "" and c("   ") == ""
    assert c("nice", word_swaps=[["nice", r"a\1b\n"], ["", "x"], ["(", "y"]]) == r"a\1b\n"
    twitch_emote = ct.clean_message("Kappa123 hello Kappa123", dict(ct.DEFAULT_SETTINGS), "1:0-7,15-22")
    assert twitch_emote == "hello"


def test_odd_messages_never_break_it(tts):
    import random
    rng = random.Random(5)
    bits = ["!", "voice", " ", "@", "😂", "KEKW", "lol", "http://", "{", "}", "\\", "%s", "\x00", "ا", "👨‍👩‍👧", "A" * 30, "1", "-", ":", ";", "\n", "²"]
    for _ in range(1500):
        t = "".join(rng.choice(bits) for _ in range(rng.randint(0, 14)))
        tts.try_("Bob", t, mod=rng.random() < 0.3, emotes=rng.choice(["", "1:0-3", "1:5-2", "x", "1:-", "9:0-999"]))
        tts.paused_var.set(False)
        ct.parse_irc_line(t)
        ct.parse_streamlabs("42" + t)
        if t.strip("\n\x00 "):
            ct.TwitchChat("me", queue.Queue()).handle(t.replace("\n", ""), lambda s: None)


# ------------------------------------------------------------------------------------ the queue
@pytest.fixture
def speaker(monkeypatch):
    s = ct.Speaker(queue.Queue(), (None, None, SimpleNamespace(stop=lambda: None)))
    s.played, s.bad = [], set()

    def make(entry, text):
        if entry["voice"] in s.bad:
            raise RuntimeError("voice is broken")
        p = os.path.join(ct.TMP_DIR, f"t{next(s.counter)}.wav")
        with open(p, "w") as f:
            f.write(f"{entry['voice']}|{text}")
        return p

    def play(path, stop=None, hold=None, gain=100):
        with open(path) as f:
            s.played.append(f.read())
        (stop or s.skip_flag).wait(s.length)
    s.length = 0.01
    monkeypatch.setattr(s, "make_audio", make)
    monkeypatch.setattr(s, "play", play)
    monkeypatch.setattr(s, "hq", SimpleNamespace(shutdown=lambda: None))
    s.start()
    yield s
    s.shutdown()


def test_messages_play_in_order_with_the_backup_voice_when_one_breaks(speaker):
    speaker.bad.add("bad")
    for i in range(6):
        speaker.say(f"m{i}", {"voice": "bad" if i == 2 else "ok"}, fallback={"voice": "backup"})
    speaker.say("lost", {"voice": "bad"})                           # nothing to fall back on: says so, carries on
    speaker.say("end", {"voice": "ok"})
    until(lambda: len(speaker.played) == 7)
    assert speaker.played == ["ok|m0", "ok|m1", "backup|m2", "ok|m3", "ok|m4", "ok|m5", "ok|end"]
    assert any("Couldn't speak" in t for t in drain(speaker.events, "log"))
    until(lambda: not [f for f in os.listdir(ct.TMP_DIR) if f.startswith("t")])       # no files left behind


def test_skip_and_clear(speaker):
    speaker.length = 30
    for i in range(5):
        speaker.say(f"m{i}", {"voice": "ok"})
    until(lambda: speaker.played == ["ok|m0"])
    speaker.skip()
    until(lambda: speaker.played == ["ok|m0", "ok|m1"], 3)
    speaker.clear()
    speaker.skip()
    time.sleep(0.4)
    speaker.length = 0.01
    speaker.say("after", {"voice": "ok"})
    until(lambda: speaker.played and speaker.played[-1] == "ok|after")
    assert speaker.played == ["ok|m0", "ok|m1", "ok|after"]
