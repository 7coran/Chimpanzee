"""The real app (its hidden classic window), with made-up clips, a stand-in for making videos and one for posting:
what ends up posted where, what happens after closing half way, cancelling, and trying again.
Run: python -m pytest app/tests   (skipped where there's no screen for Tk)"""
import os
import sys
import tempfile
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("REELSTUDIO_HOME", tempfile.mkdtemp())
os.environ["REELSTUDIO_WEB_EARLY"] = "1"

tk = pytest.importorskip("tkinter")
try:
    _r = tk.Tk()
    _r.destroy()
except Exception:
    pytest.skip("no screen for Tk", allow_module_level=True)

from reelstudio import ffmpeg_tools, project as projmod, render  # noqa: E402
from reelstudio.upload import browser as ub, platforms as up  # noqa: E402
from reelstudio.util import Cancelled  # noqa: E402
from reelstudio.web import abpost_web as ABW, stats_web  # noqa: E402

INFO = {"duration": 8.0, "width": 1920, "height": 1080, "fps": 30.0, "has_audio": False}


class World:
    """The app and everything it would have done outside."""

    def __init__(self, app, tmp):
        self.app, self.tmp = app, tmp
        self.posted, self.fail_posts, self.fail_renders = [], 0, 0
        self.hold_render = self.hold_post = False

    def pump(self, until=None, timeout=20):
        end = time.time() + timeout
        until = until or (lambda: not self.app.jobs.active() and self.app.jobs.ui_q.empty())
        good = 0
        while time.time() < end:
            self.app.root.update()
            good = good + 1 if until() else 0
            if good > 3:
                self.app.root.update()
                return True
            time.sleep(0.01)
        raise AssertionError("still busy: " + str([(j.title, j.status) for j in self.app.jobs.active()]))

    def clip(self, title, body="x", **kw):
        src = self.tmp / f"{body}.mp4"
        src.write_text(body)
        p = projmod.new_project(src, self.app.settings)
        p.update(title=title, name=title, ai_text_done=True, analysis={"faces": [], "chat": {}},
                 transcript={"words": [{"w": "hi", "s": 1.0, "e": 1.4, "spk": "S1"}], "speakers": {}}, **kw)
        p["status"].update(face="missing", captions="done")
        self.app.save_project(p, new=True)
        return p

    def account(self, label, platform="youtube", **kw):
        a = dict(ub.new_account(platform, label), signed_in=True, **kw)
        self.app.accounts.append(a)
        return a

    def reopen(self):
        """Close and open again, as far as the clips are concerned."""
        for p in self.app.projects.values():
            projmod.save(p)
        self.app.projects = {p["id"]: p for p in projmod.load_all()}
        ABW.BATCHES.clear()
        self.app._resume, self.app._rerender = [], []
        self.app._recover_posts()
        self.app._recover_tests()


@pytest.fixture(scope="module")
def app():
    from tkinter import messagebox
    from reelstudio.ui.app import App
    for n in ("showinfo", "showwarning", "showerror"):          # nobody's there to click them away
        setattr(messagebox, n, lambda *a, **k: None)
    messagebox.askyesno = messagebox.askyesnocancel = messagebox.askokcancel = lambda *a, **k: False
    App._tick = lambda self: None                               # the tests do its work when they want it
    a = App()
    yield a
    a.jobs.cancel_all()
    a.root.destroy()


@pytest.fixture
def w(app, tmp_path, monkeypatch):
    app.projects.clear()
    app.accounts.clear()
    app.ab_tab.tests.clear()
    ABW.BATCHES.clear()
    render._names.clear()
    for f in list(projmod.paths.PROJECTS_DIR.glob("*.json*")):
        f.unlink()
    app.settings.set("output_dir", str(tmp_path / "out"))
    app.settings.set("yt_visibility", "public")
    W = World(app, tmp_path)

    def make(project, out, settings, styles, progress=None, cancel=None, **kw):
        while W.hold_render:
            if cancel and cancel.cancelled:
                raise Cancelled()
            time.sleep(0.01)
        if W.fail_renders:
            W.fail_renders -= 1
            raise RuntimeError("no picture")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(open(project["source"]).read() + "|" + str(project.get("style_id")))
        return out

    def post(acc, video, meta, settings, review=True, status=None, cancel=None, user_done=None):
        while W.hold_post:
            if cancel and cancel.cancelled:
                raise Cancelled()
            time.sleep(0.01)
        if W.fail_posts:
            W.fail_posts -= 1
            raise RuntimeError("site hiccup")
        W.posted.append({"acc": acc["label"], "shows": open(video).read(), "title": meta.get("title"),
                         "vis": meta.get("visibility"), "caption": meta.get("caption"), "review": review})
        return up.PostResult(True, "https://youtube.com/shorts/abcdefghijk", "ok")

    monkeypatch.setattr(ffmpeg_tools, "probe", lambda *a, **k: dict(INFO))
    monkeypatch.setattr(render, "render", make)
    monkeypatch.setattr(up, "post", post)
    monkeypatch.setattr(ub.BrowserSession, "close", lambda self: None)
    monkeypatch.setattr(ABW, "CHECK_WAIT", ())
    monkeypatch.setattr(app, "error", lambda *a: None)
    yield W
    W.hold_render = W.hold_post = False
    app.jobs.cancel_all()
    W.pump()


def test_two_clips_with_one_title_keep_their_own_video(w):
    a, b = w.clip("GAMING WITH VIEWERS", "red"), w.clip("GAMING WITH VIEWERS", "blue")
    w.app.render(a["id"])
    w.app.render(b["id"])
    w.pump()
    assert a["output"] != b["output"]
    assert open(a["output"]).read().startswith("red") and open(b["output"]).read().startswith("blue")
    w.app.render(a["id"])            # made again: the same file, not a third one
    was = a["output"]
    w.pump()
    assert a["output"] == was


def test_each_account_gets_the_right_clip_in_its_look(w):
    accs = [w.account("Main", preset="A"), w.account("Second", preset="A")]
    clips = [w.clip("SAME", "red"), w.clip("SAME", "blue")]
    for p in clips:
        w.app.post([p["id"]], [], False)
        for a in accs:
            w.app._post_one(p, a, False, None)
            w.pump()
    assert [x["shows"].split("|")[0] for x in w.posted] == ["red", "red", "blue", "blue"]


def test_a_file_two_older_clips_share_is_made_again(w):
    a, b = w.clip("SAME", "red"), w.clip("SAME", "blue")
    f = w.tmp / "SAME.mp4"
    f.write_text("blue")
    for p in (a, b):
        p["output"], p["status"]["render"] = str(f), "done"
    w.reopen()
    for p in w.app.projects.values():
        assert p["output"] == "" and p["status"]["render"] == "none"


def ab(w, mode="mix"):
    w.account("Main")
    w.account("Second")
    p = w.clip("Main title", "red")
    items = [{"account": a["id"], "title": t} for a, t in zip(w.app.accounts, ("Main title", "Another title"))]
    return p, ABW.prepare(w.app, p["id"], mode, items)["id"]


def vposts(w):
    return [x["status"] for t in w.app.ab_tab.tests for v in t["variants"] for x in v["posts"]]


def test_ab_post_that_failed_goes_again_as_it_was(w):
    p, bid = ab(w)
    w.pump()
    assert ABW.state(w.app, bid)["stage"] == "ready"
    w.fail_posts = 1
    ABW.upload(w.app, bid)
    w.pump()
    st = ABW.state(w.app, bid)
    assert [x["status"] for x in st["items"]] == ["failed", "up"] and st["items"][0]["again"]
    w.app.settings.set("yt_visibility", "private")
    w.app.retry_posts(p["id"])
    w.pump()
    again = w.posted[-1]
    assert (again["acc"], again["title"], again["vis"], again["review"]) == ("Main", "Main title", "public", False)
    assert vposts(w) == ["posted", "posted"]
    assert [x["status"] for x in ABW.state(w.app, bid)["items"]] == ["up", "up"]


def test_ab_posts_waiting_when_it_closed_go_up_as_they_were(w):
    p, bid = ab(w)
    w.pump()
    w.hold_post = True
    ABW.upload(w.app, bid)
    w.pump(lambda: any(x["status"] == "posting" for x in p["posts"]))
    # closed here: the first was going up, the second waiting
    snap = [dict(x) for x in p["posts"]]
    w.app.jobs.cancel_all()
    w.hold_post = False
    w.pump()
    p["posts"][:] = snap
    w.posted.clear()
    w.app.settings.set("yt_visibility", "private")
    w.reopen()
    p = w.app.projects[p["id"]]
    assert [x["status"] for x in p["posts"]] == ["unconfirmed", "scheduled"]
    w.app.run_due_posts()
    w.pump()
    assert [(x["title"], x["vis"]) for x in w.posted] == [("Another title", "public")]
    assert vposts(w) == ["unconfirmed", "posted"]


def test_ab_version_made_again_when_its_file_is_gone(w):
    p, bid = ab(w)
    w.pump()
    w.fail_posts = 2
    ABW.upload(w.app, bid)
    w.pump()
    want = [v["changes"].get("style_id") for v in w.app.ab_tab.tests[0]["variants"]]
    for e in p["posts"]:
        os.remove(e["video"])
    w.app.retry_posts(p["id"])
    w.pump()
    assert [x["shows"].split("|")[1] for x in w.posted] == want
    assert [x["title"] for x in w.posted] == ["Main title", "Another title"]


def test_ab_version_that_fails_can_be_made_again(w):
    w.fail_renders = 1
    p, bid = ab(w)
    w.pump()
    st = ABW.state(w.app, bid)
    assert st["stage"] == "failed" and st["items"][0]["again"] and not st["items"][1]["again"]
    with pytest.raises(ValueError):
        ABW.upload(w.app, bid)
    ABW.again(w.app, bid, st["items"][0]["account"])
    w.pump()
    assert ABW.state(w.app, bid)["stage"] == "ready"


def test_cancelling_leaves_nothing_hanging(w):
    acc = w.account("Main")
    a, b = w.clip("One", "red"), w.clip("Two", "blue")
    w.hold_render = True
    w.app.render(a["id"])
    w.app.render(b["id"])
    w.pump(lambda: a["status"]["render"] == "running")
    w.app.jobs.cancel_all()
    w.pump()
    assert (a["status"]["render"], b["status"]["render"]) == ("failed", "failed")
    assert w.app.home.status_of(a)[0] == "Making the reel failed" and a["error"] == "Cancelled"
    w.hold_render = False
    w.app.render(a["id"])
    w.pump()
    w.hold_post = True
    w.app._post_one(a, acc, False, None)
    w.app._post_one(a, acc, False, None)
    w.pump(lambda: a["posts"][0]["status"] == "posting")
    w.app.jobs.cancel_all()
    w.pump()
    w.hold_post = False
    assert [x["status"] for x in a["posts"]] == ["failed", "failed"] and not w.posted
    w.app.retry_posts(a["id"], 0)
    w.pump()
    assert [x["status"] for x in a["posts"]] == ["posted", "failed"] and len(w.posted) == 1


def test_a_cancelled_ab_version_and_stats_check_say_so(w):
    w.hold_render = True
    p, bid = ab(w)
    w.app.jobs.cancel_all()
    w.hold_render = False
    w.pump()
    assert ABW.state(w.app, bid)["stage"] == "failed"
    p["posts"].append({"account": w.app.accounts[0]["id"], "platform": "youtube", "status": "posted",
                       "url": "https://youtube.com/shorts/abcdefghijk", "posted": "2026-12-20 10:00"})
    stats_web._state["running"] = False
    assert stats_web.refresh(w.app, manual=True)
    w.app.jobs.cancel_all()
    w.pump()
    assert stats_web._state["running"] is False


def test_closing_while_the_ai_writes_still_posts(w):
    acc = w.account("Main")
    p = w.clip("Mine", "red")
    p["ai_text_done"] = False
    p["autopost"] = {"accounts": [acc["id"]], "gap": 0, "review": False, "writing": True}
    from reelstudio import ai_text
    old, ai_text.write = ai_text.write, lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no internet"))
    try:
        w.reopen()
        assert p["id"] in w.app._resume
        w.app._autopost(p["id"])
        w.pump(lambda: len(w.posted) == 1)
    finally:
        ai_text.write = old
    assert w.posted[0]["title"] == "Mine"
    w.pump()


def test_clips_stopped_half_way_carry_on_next_time(w):
    a, b = w.clip("One", "red"), w.clip("Two", "blue")
    a["autopost"] = {"accounts": [], "gap": 0, "review": True, "started": False}
    a["transcript"] = None
    a["status"]["captions"] = "running"
    b["status"]["render"] = "queued"
    w.reopen()
    assert w.app._resume == [a["id"]] and w.app._rerender == [b["id"]]
    assert "interrupted" not in w.app.projects[a["id"]]


def test_no_face_search_still_makes_captions(w, monkeypatch):
    from reelstudio import face
    monkeypatch.setattr(face, "analyse", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no model")))
    went = []
    monkeypatch.setattr(w.app, "transcribe", lambda pid, then_render=False: went.append((pid, then_render)))
    p = w.clip("One", "red")
    w.app.analyse(p["id"], then_pipeline=True)
    w.pump()
    assert went == [(p["id"], True)] and p["layout"]["type"] == "gameplay_only"


def test_late_posts_keep_their_gap(w):
    acc = w.account("Main")
    now = time.time()
    ps = [w.clip(f"C{i}", "red") for i in range(3)]
    for i, p in enumerate(ps):
        p["posts"].append({"account": acc["id"], "platform": "youtube", "label": "Main", "auto": True, "gap": 1800,
                           "review": False, "status": "scheduled", "due": now - 7200 + i * 1800})
    w.app.run_due_posts()
    w.pump()
    assert len(w.posted) == 1
    due = [p["posts"][0]["due"] - now for p in ps[1:]]
    assert 1700 < due[0] < 1900 and 3500 < due[1] < 3700


def test_scheduled_posts_can_be_cancelled_and_put_back(w):
    acc = w.account("Main")
    p = w.clip("One", "red")
    p["posts"].append({"account": acc["id"], "platform": "youtube", "label": "Main", "status": "scheduled",
                       "review": False, "due": time.time() + 9999})
    assert w.app.cancel_scheduled(p["id"], 0) == 1
    w.app.run_due_posts()
    w.pump()
    assert not w.posted and p["posts"][0]["status"] == "failed"
    w.app.retry_posts(p["id"], 0)
    w.pump()
    assert len(w.posted) == 1


def test_typed_text_is_kept_when_posting_again(w):
    acc = w.account("Clips", "tiktok")
    p = w.clip("One", "red")
    w.fail_posts = 1
    w.app._post_one(p, acc, True, {"tiktok": {"caption": "typed by hand"}})
    w.pump()
    w.app.retry_posts(p["id"])
    w.pump()
    assert w.posted[0]["caption"] == "typed by hand" and w.posted[0]["review"] is True


def test_a_removed_clip_stays_removed(w):
    p = w.clip("One", "red")
    w.app.remove_clips([p["id"]])
    w.app.save_project(p)
    assert p["id"] not in w.app.projects and not projmod.path_for(p["id"]).exists()


def test_one_thing_at_a_time_in_an_accounts_browser(w):
    acc = w.account("Main")
    with ub.hold(acc):
        assert ub.in_use(acc["id"])
        with pytest.raises(ub.BrowserBusy):
            with ub.hold(acc, timeout=0.1):
                pass
        p = w.clip("One", "red")
        w.app._post_one(p, acc, False, None)
        w.pump(lambda: ub.wanted(acc["id"]))
        assert not w.posted
    w.pump()
    assert len(w.posted) == 1 and not ub.in_use(acc["id"])


# ------------------------------------------------------------------ Chat TTS
@pytest.fixture
def tts(app, monkeypatch):
    t = app.tts
    said = []
    monkeypatch.setattr(t.speaker, "say", lambda text, *a, **k: said.append(text))
    for k, v in dict(blocked_words="badword, ass", ev_bits=True, ev_dono=True, ev_bits_min=0, read_names=False).items():
        monkeypatch.setitem(t.s, k, v)
    monkeypatch.setitem(t.data, "muted", ["mutedguy"])
    t.said = said
    return t


def heard(t, **ev):
    t.said.clear()
    t.handle_event(ev)
    return " ".join(t.said)


def test_alerts_follow_the_mutes_and_blocked_words(tts):
    assert "hello" in heard(tts, kind="bits", login="bob", name="bob", bits=100, message="hello")
    line = heard(tts, kind="dono", name="bob", amount="$5", message="you badword")
    assert "bob" in line and "badword" not in line                 # thanked, but what they typed isn't read
    assert heard(tts, kind="bits", login="mutedguy", name="mutedguy", bits=500, message="hi") == ""
    assert "class" in heard(tts, kind="dono", name="bob", amount="$5", message="great class")


def test_reconnecting_starts_quickly_again_after_a_good_spell(monkeypatch):
    import queue
    import types
    from reelstudio.tts import chat_tts as C
    now, waits = [1000.0], []
    c = C.TwitchChat("x", queue.Queue())

    def session():
        now[0] += 3600 if len(waits) == 4 else 1
        raise ConnectionError("dropped")
    clock = types.SimpleNamespace(**{k: getattr(time, k) for k in dir(time) if not k.startswith("_")})
    clock.time = lambda: now[0]
    monkeypatch.setattr(C, "time", clock)
    c.session = session
    c.stop_flag = types.SimpleNamespace(is_set=lambda: len(waits) >= 6, wait=lambda d: waits.append(d))
    c.run()
    assert waits == [2, 4, 8, 16, 2, 4]


def test_a_viewer_turned_down_to_nothing_is_silent(tts, monkeypatch):
    from reelstudio.web import server
    monkeypatch.setitem(tts.data, "viewer_info", {})
    server._viewer_action(tts, "tts.v.volume", {"user": "bob", "v": 0})
    assert tts.viewer_gain("bob", tts.s["default_voice"]) == 0


# ------------------------------------------------------------------ the window's requests
def test_a_request_given_up_on_is_not_done_later(w):
    import threading
    from reelstudio.web.server import Bridge
    b, done, got = Bridge(w.app), [], []

    def ask():
        try:
            b.call(lambda: done.append(1), timeout=0.05)
        except TimeoutError:
            got.append("busy")
    t = threading.Thread(target=ask)
    t.start()
    t.join()                       # nothing was handled meanwhile
    w.pump(lambda: b.q.empty())
    assert got == ["busy"] and not done


def test_text_the_ai_writes_does_not_replace_what_was_typed_meanwhile(w, monkeypatch):
    from reelstudio import ai_text
    from reelstudio.web import server
    p = w.clip("Old title")
    p["ai_text_done"] = False
    monkeypatch.setattr(ai_text, "write", lambda *a, **k: ({"title": "AI title", "caption": "AI caption", "hashtags": "#a"}, "Gemini"))
    server._write_text(w.app, p["id"], type("B", (), {"bump": lambda self: None})())
    p["title"] = "Typed meanwhile"
    w.pump(lambda: p.get("ai_text_done"))
    assert p["title"] == "Typed meanwhile" and p["caption_text"] == "AI caption"


def test_a_post_nobody_confirmed_is_not_sent_again_from_review(w):
    from reelstudio.web import review
    acc = w.account("Main")
    p = w.clip("Clip")
    p["posts"] = [{"account": acc["id"], "platform": "youtube", "label": "Main", "status": "unconfirmed"}]
    w.app.settings.set("clip_review", {"ticked": [p["id"]], "skipped": []})
    assert review.stream_action(w.app, "rs.post", {"sid": "clips:all", "accounts": [acc["id"]]}) == {"posting": 0}
