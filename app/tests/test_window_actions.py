"""What each button in the window does behind it: Review, whole streams, caption styles, speech engines, Chat TTS voices and
viewers, the first start and Look for clips. Asked over HTTP like the window does, odd input included.
Run: python -m pytest app/tests   (skipped where there's no screen for Tk)"""
import os
import re
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from test_app_flow import app, w  # noqa: E402,F401
from test_window import rich, server, web  # noqa: E402,F401
from reelstudio import envs, importer, stream_review  # noqa: E402
from reelstudio.web import finder_web, onboard_web, review, settings_web  # noqa: E402

NOW = time.time()


def do(web, action, /, **args):       # noqa: F811
    return web.get("/api/do", {"action": action, "args": args})


def ok(answer):
    code, d = answer
    assert code == 200, d
    return d["result"] if isinstance(d, dict) and set(d) == {"ok", "result"} else d


def refused(answer, words=""):
    code, d = answer
    assert code >= 400, d
    text = str(d)
    assert words in text and not re.search(r"KeyError|IndexError|TypeError|AttributeError|NoneType", text), text


@pytest.fixture(autouse=True)
def tidy(web, monkeypatch):         # noqa: F811
    app = web.app                   # noqa: F811
    s = app.settings
    keep = {k: s.get(k) for k in ("stream_sessions", "clip_review", "session_start", "default_style", "asr_engine", "asr_model", "diar_engine",
                                  "separator", "aligner", "language", "num_speakers", "vocabulary", "device", "api_keys", "onboarding",
                                  "twitch_channel", "import_limit")}
    s.set("stream_sessions", [])
    s.set("clip_review", {})
    s.set("session_start", 0)
    review.VODS.clear()
    finder_web.CACHE.clear()
    yield
    for k, v in keep.items():
        s.set(k, v)
    review.VODS.clear()


# ------------------------------------------------------------------------------------------- Review: keep and skip
def session(web, n=3):              # noqa: F811
    ps = [rich(web, f"s{i}") for i in range(n)]
    for i, p in enumerate(ps):
        p["origin"] = {"views": i * 10, "by": "Al"}
        p["stream_review"] = "S"
    web.app.settings.set("stream_sessions", [{"id": "S", "channel": "bob", "started": NOW - 7200, "ended": NOW, "pids": [p["id"] for p in ps]}])
    return ps


def rows(d):
    return {r["title"]: r["decision"] for r in d["rows"]}


def test_keep_skip_and_change_your_mind(web):               # noqa: F811
    a, b, c = session(web)
    d = ok(do(web, "rs.decide", sid="S", pid=a["id"], keep=True))
    assert [r["title"] for r in d["rows"]] == ["s2", "s1", "s0"]           # most viewed first
    d = ok(do(web, "rs.decide", sid="S", pid=b["id"], keep=False))
    assert rows(d) == {"s0": "keep", "s1": "skip", "s2": ""} and (d["kept"], d["skipped"]) == (1, 1)
    d = ok(do(web, "rs.decide", sid="S", pid=a["id"], keep=False))
    assert rows(d)["s0"] == "skip" and (d["kept"], d["skipped"]) == (0, 2)
    d = ok(do(web, "rs.decide", sid="S", pid=a["id"], keep=None))
    assert rows(d)["s0"] == ""
    d = ok(do(web, "rs.all", sid="S", on=True))
    assert set(rows(d).values()) == {"keep"} and d["skipped"] == 0
    d = ok(do(web, "rs.all", sid="S", on=False))
    assert d["kept"] == 0


def test_my_clips_and_the_stream_keep_their_own_lists(web):          # noqa: F811
    a, b, c = session(web)
    ok(do(web, "rs.decide", sid="S", pid=a["id"], keep=True))
    assert rows(ok(do(web, "rs.decide", sid="clips", pid=b["id"], keep=True))) == {"s0": "", "s1": "keep", "s2": ""}
    # a clip from before this session isn't in "This session", and what was said about it there stays
    a["added"], b["added"], c["added"] = NOW, NOW, 5
    ok(do(web, "rs.decide", sid="clips:all", pid=c["id"], keep=False))
    web.app.settings.set("session_start", NOW - 60)
    d = ok(do(web, "rs.all", sid="clips", on=True))
    assert set(rows(d)) == {"s0", "s1"}
    assert rows(ok(do(web, "rs.decide", sid="clips:all", pid=a["id"], keep=None))) == {"s0": "", "s1": "keep", "s2": "skip"}


def test_removing_the_skipped_ones(web):                 # noqa: F811
    a, b, c = session(web)
    ok(do(web, "rs.decide", sid="S", pid=a["id"], keep=True))
    ok(do(web, "rs.decide", sid="S", pid=b["id"], keep=False))
    d = ok(do(web, "rs.remove_skipped", sid="S"))
    assert set(rows(d)) == {"s0", "s2"} and d["reviewed"] and b["id"] not in web.app.projects and a["id"] in web.app.projects
    assert (d["kept"], d["skipped"]) == (1, 0)
    assert os.path.exists(b["source"]), "the video file itself isn't deleted"


def test_posting_the_kept_ones(web):                     # noqa: F811
    a, b, c = session(web)
    acc = web.account("Main")
    refused(do(web, "rs.post", sid="S", accounts=[acc["id"]]), "Keep at least one")
    ok(do(web, "rs.decide", sid="S", pid=a["id"], keep=True))
    refused(do(web, "rs.post", sid="S", accounts=[]), "Tick at least one account")
    refused(do(web, "rs.post", sid="S", accounts=["gone"]), "Tick at least one account")
    web.app.settings.set("home_review", False)
    web.app.settings.set("review_before_post", False)
    assert ok(do(web, "rs.post", sid="S", accounts=[acc["id"]]))["posting"] == 1
    web.pump()
    assert [(x["title"], x["vis"]) for x in web.posted] == [("s0", "public")]
    assert ok(do(web, "rs.post", sid="S", accounts=[acc["id"]]))["posting"] == 0       # pressed again: not posted twice
    web.pump()
    assert len(web.posted) == 1


def test_review_with_nothing_there(web):                 # noqa: F811
    refused(do(web, "rs.all", sid="S", on=True), "No streams yet")
    assert ok(do(web, "rs.all", sid="clips", on=True))["rows"] == []
    for name in ("rs.boxes", "rs.look", "rs.longer"):
        refused(do(web, name, sid="clips", pid="gone", letter="A"), "gone")
    ok(do(web, "rs.make", pid="gone"))
    refused(do(web, "rs.nonsense", sid="clips"), "unknown")


def test_swapping_and_picking_boxes(web):                # noqa: F811
    p = rich(web)
    p["analysis"] = {"faces": [{"box": [100, 100, 200, 200], "static": True, "score": 9, "presence": 1, "track": None},
                               {"box": [1500, 700, 150, 150], "static": True, "score": 5, "presence": 1, "track": None}],
                     "main": None, "cam_rect": [60, 60, 400, 300], "size": [1920, 1080], "chat": {},
                     "regions": [{"rect": [600, 100, 900, 600], "kind": "video", "pickable": True, "label": "Game", "motion": 20}]}
    p["analysis"]["main"] = p["analysis"]["faces"][0]
    p["layout"].update(type="split_top", face_manual=False, game_manual=False)
    from reelstudio import project as projmod
    projmod.refresh_boxes(p)
    st = ok(do(web, "rs.boxes", pid=p["id"], op="pick", which="face", key="f0"))
    assert [c["key"] for c in st["face"]] == ["f0", "f1"] and st["face_on"] == "f0" and st["swap"]
    assert {c["key"] for c in st["game"]} == {"r0", "auto"}
    before = (list(p["layout"]["face_box"]), list(p["layout"]["game_box"]))
    st = ok(do(web, "rs.boxes", pid=p["id"], op="swap"))
    assert st["swapped"] and (p["layout"]["face_box"], p["layout"]["game_box"]) != before
    st = ok(do(web, "rs.boxes", pid=p["id"], op="swap"))
    assert not st["swapped"] and (list(p["layout"]["face_box"]), list(p["layout"]["game_box"])) == before
    st = ok(do(web, "rs.boxes", pid=p["id"], op="next", which="face"))
    assert st["face_on"] == "f1" and p["layout"]["face_box"] != before[0]
    st = ok(do(web, "rs.boxes", pid=p["id"], op="next", which="face"))
    assert st["face_on"] == "f0" and list(p["layout"]["face_box"]) == before[0]
    for key in ("f9", "r9", "hand", "x", None, "fz"):
        for which in ("face", "game"):
            code, d = do(web, "rs.boxes", pid=p["id"], op="pick", which=which, key=key)
            assert code == 200 or not re.search("KeyError|IndexError|TypeError|invalid literal", str(d)), (which, key, d)
            for k in ("face_box", "game_box"):
                x, y, bw, bh = p["layout"][k]
                assert 0 <= x and 0 <= y and x + bw <= 1920 and y + bh <= 1080 and bw > 0 and bh > 0
            assert ok(web.get(f"/api/edit?pid={p['id']}"))
    refused(do(web, "rs.boxes", pid=p["id"], op="sideways"), "unknown")


def test_getting_a_longer_version(web, monkeypatch):               # noqa: F811
    a, b, c = session(web)
    a["twitch"] = {"slug": "Slug", "vod": "555", "vod_offset": 4, "channel": "bob"}
    a["look"] = ""
    ok(do(web, "rs.decide", sid="S", pid=a["id"], keep=True))
    asked = []

    def section(item, settings, progress=None, cancel=None):
        asked.append((item["start"], item["end"]))
        f = web.tmp / f"longer{len(asked)}.mp4"
        f.write_text("longer")
        return str(f)
    monkeypatch.setattr(importer, "fetch_vod_section", section)
    monkeypatch.setattr(web.app, "analyse", lambda *a, **k: None)
    ok(do(web, "rs.longer", sid="S", pid=a["id"], before=10, after=5))
    web.pump()
    assert asked == [(0.0, 17.0)]                          # never before the stream began
    d = review.stream_state(web.app, "S")
    assert rows(d) == {"s0": "keep", "s1": "", "s2": ""} and a["id"] not in web.app.projects
    monkeypatch.setattr(importer, "clip_position", lambda slug: (None, None))
    b["twitch"] = {"slug": "Gone"}
    ok(do(web, "rs.longer", sid="S", pid=b["id"], before=10, after=5))
    web.pump()
    assert b["id"] in web.app.projects and len(asked) == 1


# ------------------------------------------------------------------------------------------- whole streams
VOD = {"id": "777", "url": "https://www.twitch.tv/videos/777", "title": "Stream", "channel": "bob", "duration": 600, "created": NOW}


def moment(i, start, end, **kw):
    return dict({"key": f"k{i}", "kind": "vodmoment", "start": start, "end": end, "score": 1 - i / 10, "why": "", "title": f"M{i}", "name": "S",
                 "channel": "bob", "vod_id": "777", "url": VOD["url"]}, **kw)


@pytest.fixture
def stream(web, monkeypatch):       # noqa: F811
    import numpy as np
    t = np.arange(0, 600, 0.5)
    curve = np.zeros(len(t))
    for at in (100, 300, 500):
        curve[at * 2:at * 2 + 12] = at / 500
    r = {"vod": VOD, "t": t, "curve": curve, "laugh": curve, "fun": curve, "bin": 0.5, "best": [moment(0, 90, 110), moment(1, 290, 310), moment(2, 50, 60)],
         "messages": [(98.0, "zed", "first"), (299.0, "ann", "second")], "chat": [(100.0, "KEKW")], "tts_source": "tts", "duration": 600.0}
    r["laughs"] = stream_review.find_laughs(r)
    r["tts"] = stream_review.rank_tts(r)
    monkeypatch.setattr(stream_review, "analyse", lambda *a, **k: r)
    ok(do(web, "vod.open", vod=VOD))
    web.pump()
    return r


def keys(d, k="best"):
    return [x["start"] for x in d["lists"][k]]


def test_going_through_a_stream(web, stream):            # noqa: F811
    d = ok(do(web, "vod.open", vod=VOD))
    assert len(d["graph"]) == 1600 and max(d["graph"]) == 1.0 and keys(d) == [90, 290, 50] and "2 TTS messages" in d["head"]
    d = ok(do(web, "vod.move", vid="777", i=0, d=1))
    assert keys(d) == [290, 90, 50]
    assert keys(ok(do(web, "vod.move", vid="777", i=0, d=-1))) == [290, 90, 50]       # already at the top
    d = ok(do(web, "vod.tick", vid="777", i=1))
    assert [x["use"] for x in d["lists"]["best"]] == [True, False, True]
    d = ok(do(web, "vod.remove", vid="777", i=2))
    assert keys(d) == [290, 90]
    for name in ("vod.tick", "vod.remove", "vod.fetch"):                              # the list changed meanwhile
        for i in (7, -1):
            refused(do(web, name, vid="777", i=i))
    refused(do(web, "vod.move", vid="777", i=7, d=-1), "list has changed")
    assert keys(ok(do(web, "vod.move", vid="777", i=1, d=1))) == [290, 90]
    refused(do(web, "vod.tick", vid="nope", i=0), "Open the stream again")


def test_the_streams_sliders(web, stream):               # noqa: F811
    d = ok(do(web, "vod.knob", vid="777", key="laughs", knobs={"thr": 0.9, "n": 10}))
    assert len(d["lists"]["laughs"]) == 1
    d = ok(do(web, "vod.knob", vid="777", key="laughs", knobs={"thr": 0.1}))
    assert len(d["lists"]["laughs"]) == 3
    d = ok(do(web, "vod.tick", vid="777", key="laughs", i=0))
    off = d["lists"]["laughs"][0]["start"]
    d = ok(do(web, "vod.knob", vid="777", key="laughs", knobs={"before": 12.0}))        # unticked stays unticked
    assert [x["use"] for x in d["lists"]["laughs"] if x["start"] == off] == [False]
    d = ok(do(web, "vod.knob", vid="777", key="tts", knobs={"q": "ann"}))
    assert [x["who"] for x in d["lists"]["tts"]] == ["ann"]
    good = d["knobs"]["laughs"]
    refused(do(web, "vod.knob", vid="777", key="laughs", knobs={"thr": "loads"}))
    assert review.vod_state(web.app, "777")["knobs"]["laughs"] == good, "a bad value stuck, so every later change fails too"


def test_finding_moments_about_something(web, stream, monkeypatch):         # noqa: F811
    asked = []

    def again(vod, **kw):
        asked.append((kw["length"], kw["topic"], kw["count"]))
        if kw["topic"] == "broken":
            raise RuntimeError("no")
        return [moment(0, 90, 110), moment(5, 400, 420)]
    monkeypatch.setattr(importer, "vod_moments", again)
    ok(do(web, "vod.tick", vid="777", i=0))
    ok(do(web, "vod.knob", vid="777", key="best", knobs={"topic": "boss", "length": "long"}))
    web.pump()
    d = review.vod_state(web.app, "777")
    assert asked == [("long", "boss", 10)] and [(x["start"], x["use"]) for x in d["lists"]["best"]] == [(90, False), (400, True)]
    ok(do(web, "vod.knob", vid="777", key="best", knobs={"topic": "broken"}))
    web.pump()
    d = review.vod_state(web.app, "777")
    assert "failed" in d["error"] and d["knobs"]["best"]["topic"] == "boss" and len(d["lists"]["best"]) == 2 and not d["busy"]


def test_watching_moments(web, stream, monkeypatch):               # noqa: F811
    got = []

    def section(item, settings, progress=None, cancel=None):
        got.append(item["start"])
        if item["start"] == 50:
            raise RuntimeError("Twitch said no")
        return str(web.tmp / f"{item['start']}.mp4")
    monkeypatch.setattr(importer, "fetch_vod_section", section)
    monkeypatch.setattr(stream_review, "preview_join", lambda files, out: ",".join(os.path.basename(f) for f in files))
    ok(do(web, "vod.fetch", vid="777", i=1))
    web.pump()
    ok(do(web, "vod.tick", vid="777", i=2))
    ok(do(web, "vod.play_all", vid="777"))
    web.pump()
    d = review.vod_state(web.app, "777")
    assert got == [290, 90] and d["joined"]["file"] == "90.mp4,290.mp4" and [x["at"] for x in d["joined"]["parts"]] == [0.0, 20]
    ok(do(web, "vod.fetch", vid="777", i=2))
    web.pump()
    d = review.vod_state(web.app, "777")
    assert not any(x["fetching"] for x in d["lists"]["best"]) and not d["joining"]
    for i in (0, 1):
        ok(do(web, "vod.tick", vid="777", i=i))
    for name in ("vod.play_all", "vod.separate", "vod.together"):
        refused(do(web, name, vid="777"), "Tick at least one")


# ------------------------------------------------------------------------------------------- caption styles
def test_a_style_of_your_own(web):                       # noqa: F811
    first = ok(web.get("/api/styles"))
    base = next(s["id"] for s in first["styles"] if s["builtin"])
    refused(do(web, "style.set", id=base, key="size", value=50), "duplicate it first")
    refused(do(web, "style.delete", id=base), "can't be deleted")
    d = ok(do(web, "style.dup", id=base))
    sid = d["id"]
    assert not d["builtin"]
    before = dict(d["values"])
    for f in d["fields"]:
        for v in ("", "nonsense", None, -5, 10 ** 9, "1e3", True):
            do(web, "style.set", id=sid, key=f["key"], value=v)
        v = ok(web.get(f"/api/styles?id={sid}"))["values"][f["key"]]
        if f["kind"] == "int":
            assert f["min"] <= v <= f["max"], f
        elif f["kind"] == "color":
            assert re.fullmatch(r"#[0-9A-F]{6}", v), (f["key"], v)
        elif f["kind"] in ("choice", "map"):
            assert v in [o[0] for o in f["options"]], (f["key"], v)
        ok(do(web, "style.set", id=sid, key=f["key"], value=before[f["key"]]))
    ok(do(web, "style.set", id=sid, key="text_color", value="#12ab9f"))
    refused(do(web, "style.set", id=sid, key="made_up", value=1))
    p = rich(web)
    ok(do(web, "style.apply_all", id=sid))
    ok(do(web, "style.default", id=sid))
    assert p["style_id"] == sid and web.app.settings.get("default_style") == sid
    from reelstudio import captions
    assert next(s for s in captions.load_styles() if s["id"] == sid)["text_color"] == "#12AB9F"      # there after a restart
    ok(do(web, "style.delete", id=sid))
    assert p["style_id"] == "bold_pop" and web.app.settings.get("default_style") == "bold_pop"
    for name in ("style.dup", "style.default", "style.apply_all", "style.delete", "style.set"):
        refused(do(web, name, id=sid, key="size", value=1))
    assert p["style_id"] == "bold_pop" and web.app.settings.get("default_style") == "bold_pop"


def test_made_up_styles(web):                            # noqa: F811
    from reelstudio import captions
    ids = [ok(do(web, "style.generate"))["id"] for _ in range(12)]
    st = {s["id"]: s for s in web.app.styles}
    assert len({st[i]["name"] for i in ids}) == 12
    ok(do(web, "style.delete", id=ids[0]))
    p = rich(web)
    for i in ids[1:]:
        p["style_id"] = i
        assert ok(web.get(f"/api/edit?pid={p['id']}"))
    for s in [s for s in web.app.styles if s["name"].startswith("Made for me")]:
        ok(do(web, "style.delete", id=s["id"]))
    assert not [s for s in captions.load_styles() if s["name"].startswith("Made for me")]


# ------------------------------------------------------------------------------------------- speech engines
def test_choosing_a_speech_engine(web, monkeypatch):               # noqa: F811
    s = web.app.settings
    d = ok(web.get("/api/engines"))
    for c in d["simple"]:
        d2 = ok(do(web, "eng.simple", key=c["key"]))
        assert [x["key"] for x in d2["simple"] if x["on"]] == [c["key"]]
    for wh in d["who"]:
        assert [x["key"] for x in ok(do(web, "eng.who", key=wh["key"]))["who"] if x["on"]] == [wh["key"]]
    for tier in d["tiers"]:
        for r in tier["rows"]:
            d2 = ok(do(web, "eng.use", id=r["id"]))
            assert [x["id"] for t in d2["tiers"] for x in t["rows"] if x["in_use"]] == [r["id"]]
            for m, _ in r["models"]:
                ok(do(web, "eng.model", id=r["id"], model=m))
                assert s.get("asr_model")[r["id"]] == m
    for step in d["steps"]:
        for k, _ in step["options"]:
            ok(do(web, "eng.step", key=step["key"], value=k))
            assert s.get(step["key"]) == k
    good = {k: s.get(k) for k in ("asr_engine", "diar_engine", "separator", "aligner", "output_dir")}
    for name, a in (("eng.step", {"key": "output_dir", "value": "x"}), ("eng.step", {"key": "aligner", "value": "x"}), ("eng.use", {"id": "x"}),
                    ("eng.simple", {"key": "x|y"}), ("eng.simple", {"key": "nobar"}), ("eng.who", {"key": "x"}), ("eng.model", {"id": "x", "model": "y"}),
                    ("eng.opt", {"key": "output_dir", "value": "x"}), ("eng.key", {"key": "nobody", "value": "x"}), ("eng.remove", {"id": "x"})):
        refused(do(web, name, **a))
    assert good == {k: s.get(k) for k in good}


def test_engine_options_and_keys(web, monkeypatch):                # noqa: F811
    s = web.app.settings
    d = ok(do(web, "eng.opt", key="vocabulary", value="  Bonzo, Ooh  "))
    assert d["vocabulary"] == "Bonzo, Ooh"
    assert ok(do(web, "eng.opt", key="num_speakers", value="3"))["num_speakers"] == 3
    for v in ("lots", -4, None, 999):
        do(web, "eng.opt", key="num_speakers", value=v)
        assert 0 <= int(s.get("num_speakers")) <= 20
    ok(do(web, "eng.key", key="gemini", value=" secret-abc "))
    d = ok(web.get("/api/engines"))
    assert [k["set"] for k in d["keys"] if k["key"] == "gemini"] == [True] and "secret-abc" not in str(d)
    assert s.api_key("gemini") == "secret-abc"
    ok(do(web, "eng.key", key="gemini", value=""))
    asked = []
    monkeypatch.setattr(web.app, "install_group", asked.append)
    monkeypatch.setattr(envs, "remove", lambda g: asked.append("-" + g))
    ok(do(web, "eng.install", id="none"))
    ok(do(web, "eng.install", id="sherpa"))
    ok(do(web, "eng.remove", id="sherpa"))
    assert len(asked) == 2 and asked[1] == "-" + asked[0]


def test_checking_a_hugging_face_sign_in(web, monkeypatch):        # noqa: F811
    import requests

    class R:
        def __init__(self, code):
            self.status_code = code

        def json(self):
            return {"name": "me"}
    monkeypatch.setattr(web.app.settings, "api_key", lambda k: "", raising=False)
    refused(do(web, "eng.hf_check", token=" "), "Paste the token")
    for who, page, good, words in ((200, 200, True, "All set"), (200, 403, True, "Agree and access"), (401, 0, False, "didn't work")):
        monkeypatch.setattr(requests, "get", lambda *a, **k: R(who))
        monkeypatch.setattr(requests, "head", lambda *a, **k: R(page))
        settings_web.HF.update(ok=None)
        ok(do(web, "eng.hf_check", token=" hf_x "))
        web.pump(lambda: settings_web.HF["ok"] is not None)
        assert settings_web.HF["ok"] is good and words in settings_web.HF["msg"]
    web.pump()
    assert (web.app.settings.get("api_keys") or {}).get("huggingface") == "hf_x"


def test_forgetting_what_was_got(web, monkeypatch):                # noqa: F811
    importer.mark_imported("twitch:zz", {})
    assert ok(web.get("/api/upkeep"))["imported"] >= 1
    assert ok(do(web, "up.forget"))["imported"] == 0


# ------------------------------------------------------------------------------------------- the first start
def test_the_first_start(web, monkeypatch):              # noqa: F811
    app = web.app                   # noqa: F811
    app.settings.set("onboarding", 0)
    was = app.tts.s.get("channel")
    assert ok(do(web, "onboard.state"))["need"]
    for typed in ("https://www.twitch.tv/Some_One/", "@Some_One", "some_one", "twitch.tv/some_one/clips"):
        app.settings.set("twitch_channel", "")
        app.home.channel.set("")
        assert ok(do(web, "onboard.channel", channel=typed))["channel"] == "some_one"
        assert app.tts.s["channel"] == "some_one"
    assert ok(do(web, "onboard.channel", channel=" "))["channel"] == "some_one"
    for bad in ("two words", "a", "x" * 40, "<b>"):
        refused(do(web, "onboard.channel", channel=bad), "doesn't look like")
    asked = []
    monkeypatch.setattr(app, "download_ffmpeg", lambda *a, **k: asked.append("ffmpeg"))
    monkeypatch.setattr(app, "install_group", asked.append)
    monkeypatch.setattr(onboard_web.ffmpeg_tools, "have_ffmpeg", lambda: False)
    ok(do(web, "onboard.tools"))
    assert asked[0] == "ffmpeg" and len(asked) == 2
    ok(do(web, "onboard.done"))
    assert not ok(do(web, "onboard.state"))["need"]
    app.tts.s["channel"] = was
    app.tts.channel_var.set(was or "")


# ------------------------------------------------------------------------------------------- Look for clips
def test_look_for_clips(web, monkeypatch):               # noqa: F811
    clips = [{"key": f"twitch:{i}", "id": str(i), "kind": "twitch", "title": f"C{i}", "views": i * 10, "created": NOW - 3600, "duration": 20, "by": "Al" if i % 2 else "Bo",
              "by_login": "", "url": "u", "channel": "bob"} for i in range(6)]
    monkeypatch.setattr(importer, "list_twitch_all", lambda ch, h, **k: [dict(c) for c in clips])
    importer.mark_imported("twitch:5", {})
    d = ok(web.get("/api/finder?channel=twitch.tv/Bob&hours=24"))
    assert d["channel"] == "bob" and len(d["clips"]) == 6 and [c["imported"] for c in d["clips"]][5] is True
    assert ok(do(web, "finder.best", channel="bob", hours=24, n=2))["keys"] == ["twitch:4", "twitch:3"]
    assert ok(do(web, "finder.best", channel="bob", hours=24, n=9, by="al"))["keys"] == ["twitch:3", "twitch:1"]
    started = []
    monkeypatch.setattr(web.app.home, "start", lambda post, items=None: started.append((post, [c["key"] for c in items])))
    refused(do(web, "finder.get", channel="bob", hours=24, keys=[]), "Tick at least one")
    refused(do(web, "finder.get", channel="bob", hours=24, keys=["gone"]), "Tick at least one")
    ok(do(web, "finder.get", channel="bob", hours=24, keys=["twitch:1", "twitch:2"], post=False))
    assert started == [(False, ["twitch:1", "twitch:2"])]
    code, d = web.get("/api/finder?channel=&hours=24")
    assert code != 0 and "Traceback" not in str(d)

    def down(*a, **k):
        raise RuntimeError("Twitch is down")
    monkeypatch.setattr(importer, "list_twitch_all", down)
    assert "Twitch is down" in ok(web.get("/api/finder?channel=bob&hours=24&refresh=1"))["error"]


def test_clips_from_twitch_to_my_clips(web, monkeypatch):          # noqa: F811
    """Home's Get clips: each one is downloaded and added once, one that fails doesn't stop the rest."""
    app = web.app                   # noqa: F811
    mk = lambda i, **k: dict({"key": f"twitch:n{i}", "id": f"n{i}", "kind": "twitch", "title": f"New {i}", "views": i, "created": NOW, "duration": 8, "by": "Al",
                              "by_login": "al", "slug": f"S{i}", "game": "Doom", "url": "https://clips.twitch.tv/S%d" % i, "channel": "bob", "imported": False}, **k)

    def fetch(item, settings, progress=None, cancel=None):
        if item["id"] == "n2":
            raise RuntimeError("Twitch said no")
        f = web.tmp / f"{item['id']}.mp4"
        f.write_text(item["id"])
        return str(f)
    monkeypatch.setattr(importer, "fetch", fetch)
    monkeypatch.setattr(app, "_check_engines", lambda: None)
    monkeypatch.setattr(app, "analyse", lambda *a, **k: None)
    monkeypatch.setattr(app, "fill_clippers", lambda *a, **k: None)
    monkeypatch.setattr("reelstudio.ui.app.ffmpeg_tools.have_ffmpeg", lambda: True)
    importer.forget_imported([f"twitch:n{i}" for i in range(9)])
    opts = {"source": "twitch", "channel": "bob", "hours": 24, "limit": 5, "min_views": 0, "top": 5, "which": "ticked", "accounts": [], "gap": 0, "review": True}
    app.start_import(dict(opts, items=[mk(1), mk(2), mk(3)]))
    web.pump()
    assert sorted(p["title"] for p in app.projects.values()) == ["New 1", "New 3"]
    assert importer.is_imported("twitch:n1") and not importer.is_imported("twitch:n2"), "one that failed can be tried again"
    monkeypatch.setattr(importer, "clip_from_link", lambda text: mk(1))
    app.start_import(dict(opts, link="https://clips.twitch.tv/S1"))
    web.pump()
    assert len(app.projects) == 2                                       # already here: shown, not got twice
    asked = []
    monkeypatch.setattr(importer, "list_twitch_all", lambda ch, h, **k: asked.append(k) or [mk(1, imported=True), mk(4), mk(5), mk(6)])
    app.start_import(dict(opts, best=True, limit=2, min_views=5, by="al"))
    web.pump()
    assert sorted(p["title"] for p in app.projects.values()) == ["New 1", "New 3", "New 5", "New 6"] and asked == [{"by": "al"}]
    importer.forget_imported([f"twitch:n{i}" for i in range(9)])


# ------------------------------------------------------------------------------------------- Chat TTS: the voices
@pytest.fixture
def voices(web, monkeypatch):       # noqa: F811
    t = web.app.tts
    keep = (dict(t.data["pack"]), dict(t.data["users"]), t.s["default_voice"], t.s.get("backup_voice"))
    t.data["pack"] = {n: {"voice": "en-US-GuyNeural", "rate": 0, "pitch": 0} for n in ("guy", "my-voice", "third", "fourth")}
    t.data["users"] = {"al": "my-voice", "bo": "third"}
    t.s["default_voice"], t.s["backup_voice"] = "guy", "fourth"
    monkeypatch.setattr(t, "start_download", lambda *a, **k: None)
    monkeypatch.setattr(t, "preview", lambda e, *a, **k: web.__dict__.setdefault("heard", []).append(dict(e)))
    t.refresh_pack()
    yield t
    t.data["pack"], t.data["users"], t.s["default_voice"], t.s["backup_voice"] = keep
    t.refresh_pack()
    t.save()


def test_renaming_a_voice(web, voices):                  # noqa: F811
    t = voices
    add = lambda name, old: do(web, "lib.add", id="en-US-GuyNeural", name=name, old_name=old, rate=5, pitch=0)
    t.data["pack"]["my-voice"]["gain"] = 50
    assert ok(add("my-voice", "my-voice"))["name"] == "my-voice"          # saved as it was: same name
    assert t.data["pack"]["my-voice"]["gain"] == 50 and t.data["pack"]["my-voice"]["rate"] == 5
    assert ok(add("New Name", "my-voice"))["name"] == "newname"
    assert list(t.data["pack"]) == ["guy", "newname", "third", "fourth"] and t.data["users"]["al"] == "newname"
    ok(add("main", "guy"))
    assert t.s["default_voice"] == "main"
    refused(add("third", "newname"), "already")                           # it would have replaced the other voice
    for bad in ("random", "list"):
        refused(add(bad, "newname"))
    assert list(t.data["pack"]) == ["main", "newname", "third", "fourth"] and t.data["users"] == {"al": "newname", "bo": "third"}


def test_new_voices_get_their_own_names(web, voices):    # noqa: F811
    t = voices
    names = [ok(do(web, "lib.add", id="en-US-GuyNeural", name=n))["name"] for n in ("guy", "guy", "random", "!!!", "x" * 50, "ok-ay")]
    assert len(set(names)) == 6 and "guy" not in names and "random" not in names and all(len(n) <= 20 for n in names) and names[-1] == "ok-ay"
    assert all(n in t.data["pack"] for n in names)


def test_changing_the_list(web, voices):                 # noqa: F811
    t = voices
    ok(do(web, "pack.move", name="third", d=-1))
    assert list(t.data["pack"]) == ["guy", "third", "my-voice", "fourth"]
    ok(do(web, "pack.move", name="guy", d=-1))
    ok(do(web, "pack.gain", name="third", gain=500))
    assert t.data["pack"]["third"]["gain"] == 200
    ok(do(web, "pack.gain", name="third", gain=100))
    assert "gain" not in t.data["pack"]["third"]
    refused(do(web, "pack.gain", name="third", gain="loud"))
    ok(do(web, "pack.gain", name="third", gain=0))
    assert t.data["pack"]["third"]["gain"] == 10, "as quiet as it goes, not back to full"
    for n in ("guy", "fourth"):
        refused(do(web, "pack.delete", name=n), "default or backup")
        refused(do(web, "pack.who", name=n, who="subs"), "for everyone")
    refused(do(web, "pack.who", name="third", who="aliens"))
    ok(do(web, "pack.who", name="third", who="subs"))
    ok(do(web, "pack.only", name="my-voice", users=" @Al, cy ,,", switch=True))
    assert t.data["pack"]["my-voice"]["only"] == ["al", "cy"] and t.data["users"]["cy"] == "my-voice"
    ok(do(web, "pack.only", name="my-voice", users=""))
    assert "only" not in t.data["pack"]["my-voice"]
    ok(do(web, "pack.delete", name="third"))
    assert "third" not in t.data["pack"] and "bo" not in t.data["users"]
    refused(do(web, "pack.delete", name="third"), "gone")
    d = ok(do(web, "pack.copy"))
    assert "my-voice" in d["text"]
    ok(do(web, "pack.try", name="my-voice", rate="20", text="hi"))
    assert web.heard[-1]["rate"] == 20 and t.data["pack"]["my-voice"]["rate"] == 0        # trying doesn't change it


def test_every_chat_tts_setting(web, voices):            # noqa: F811
    t = voices
    from reelstudio.web import tts_web
    d = ok(web.get("/api/tts/settings"))
    keep = dict(t.s)
    try:
        for sec in d["sections"]:
            for f in sec["fields"]:
                k = f["key"]
                if k in ("streamlabs_socket_token", "ev_dono"):
                    continue
                if f["kind"] == "check":
                    for v in (True, False):
                        ok(do(web, "ttsset.set", key=k, value=v))
                        web.pump(lambda: bool(t.s[k]) is v, 5)
                elif k in tts_web.NUMS:
                    lo, hi, _ = tts_web.NUMS[k]
                    for v, want in ((lo - 50, lo), (hi + 50, hi), (str(lo + 1), lo + 1)):
                        ok(do(web, "ttsset.set", key=k, value=v))
                        web.pump(lambda: int(t.s[k]) == want, 5)
                    do(web, "ttsset.set", key=k, value="lots")
                    end = time.time() + 0.8
                    web.pump(lambda: time.time() > end)
                    assert lo <= int(t.s[k]) <= hi, (k, t.s[k])
                    ok(do(web, "ttsset.set", key=k, value=keep[k]))
        refused(do(web, "ttsset.set", key="hotkeys", value="x"), "not a Chat TTS setting")
    finally:
        for k, v in keep.items():
            t.s[k] = v
            var = (getattr(t, "svars", None) or {}).get(k)
            if var is not None:
                var.set(v)
        end = time.time() + 0.8
        web.pump(lambda: time.time() > end)


def test_shortcuts_and_swaps(web, voices):               # noqa: F811
    t = voices
    keep = t.s.get("hotkeys"), t.s.get("word_swaps")
    ok(do(web, "ttsset.hotkeys", hotkeys={"skip": ["Ctrl", "Shift", "s"], "pause": ["PageUp"], "clear": []}))
    d = {h["action"]: h["text"] for h in ok(web.get("/api/tts/settings"))["hotkeys"]}
    assert d == {"skip": "Ctrl+Shift+S", "pause": "Page Up", "clear": "not set"}
    refused(do(web, "ttsset.hotkeys", hotkeys={"skip": ["Ctrl", "Escape"]}), "can't be used")
    assert t.s["hotkeys"]["skip"] == ["Ctrl", "Shift", "S"]
    ok(do(web, "ttsset.swaps", swaps=[["brb ", " be right back"], ["", "x"], ["gg", ""]]))
    assert t.s["word_swaps"] == [["brb", "be right back"], ["gg", ""]]
    t.s["hotkeys"], t.s["word_swaps"] = keep


def test_viewers(web, voices):                           # noqa: F811
    t = voices
    d = t.data
    ok(do(web, "tts.v.add", user="@Zed", voice="third"))
    assert d["users"]["zed"] == "third"
    refused(do(web, "tts.v.add", user="zed", voice="nope"), "No voice")
    for bad in ("", "two words", "<b>", "x" * 40):
        refused(do(web, "tts.v.add", user=bad, voice="third"))
    ok(do(web, "tts.v.volume", user="zed", v=999))
    assert t.vinfo("zed")["volume"] == 200
    ok(do(web, "tts.v.volume", user="zed", v=0))
    assert t.vinfo("zed")["volume"] == 0
    ok(do(web, "tts.v.lock", user="zed", on=True))
    ok(do(web, "tts.v.trust", user="zed", on=True))
    ok(do(web, "tts.v.mute", user="zed", mins=10))
    text = ok(do(web, "tts.viewers_export"))["text"]
    ok(do(web, "tts.v.forget", user="zed"))
    assert "zed" not in d["users"] and "zed" not in d["locked"] and "zed" not in (d.get("trusted") or [])
    r = ok(do(web, "tts.viewers_import", text=text))
    assert r["missing"] == [] and d["users"]["zed"] == "third" and "zed" in d["locked"] and t.vinfo("zed")["volume"] == 0
    before = (dict(d["users"]), list(d["locked"]))
    for bad in ("", "[]", "{}", '{"voices": 5}', '{"voices": {"q": "third"}, "volume": {"q": "loud"}}', '{"voices": {}, "locked": 5}'):
        refused(do(web, "tts.viewers_import", text=bad, mode="replace"), "isn't a viewers' voices export")
        assert (d["users"], d["locked"]) == before, "a bad paste wiped the viewers' voices: " + bad
    ok(do(web, "tts.v.forget", user="zed"))
