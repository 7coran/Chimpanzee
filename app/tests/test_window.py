"""The window's side of the app: every page's data, every editor control, odd input, and who may ask. The real app
and its real web server, asked over HTTP like the window does.
Run: python -m pytest app/tests   (skipped where there's no screen for Tk)"""
import copy
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from test_app_flow import app, w  # noqa: E402,F401
from reelstudio import edit, project as projmod  # noqa: E402
from reelstudio.web import server as server_mod  # noqa: E402

DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
JS = open(os.path.join(os.path.dirname(__file__), "..", "reelstudio", "web", "ui", "app.js"), encoding="utf-8").read()


@pytest.fixture(scope="module")
def server(app):          # noqa: F811
    from reelstudio.web import dialogs_web
    from reelstudio.web.server import Server
    app._tick = lambda: None
    s = Server(app)
    s.start()
    app.web = s
    dialogs_web.install(app)
    yield s
    s.stop()
    s.httpd = None


@pytest.fixture
def web(w, server):       # noqa: F811
    """web.get("/api/home"), web.do("edit.set", pid=..., changes=...) -> (status, answer)."""
    def ask(path, body=None, token=server.token, headers=None, raw=False):
        box = []

        def go():
            req = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}", headers=dict({"X-Token": token} if token else {}, **(headers or {})),
                                         data=None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode())
            try:
                r = DIRECT.open(req, timeout=60)
                box.append((r.status, r.read(), dict(r.headers)))
            except urllib.error.HTTPError as e:
                box.append((e.code, e.read(), dict(e.headers)))
            except Exception as e:                    # noqa: BLE001
                box.append((0, repr(e).encode(), {}))
        threading.Thread(target=go, daemon=True).start()
        w.pump(lambda: bool(box), 60)
        code, data, head = box[0]
        if raw:
            return code, data, head
        try:
            return code, json.loads(data)
        except ValueError:
            return code, data

    w.get = ask
    w.do = lambda name, **a: ask("/api/do", {"action": name, "args": a})
    return w


def rich(w, title="Clip"):   # noqa: F811
    p = w.clip(title, "body-" + title)
    words = [{"w": x, "s": round(0.5 + i * 0.5, 2), "e": round(0.9 + i * 0.5, 2), "spk": "S1" if i % 5 else "S2", "type": "word"}
             for i, x in enumerate("did you just jump off the map bro no way".split())]
    p["transcript"] = {"words": words, "speakers": {"S1": {"name": "One", "color": "#FFFFFF"}, "S2": {"name": "Two", "color": "#FFE600"}},
                       "engine": "cohere", "language": "en"}
    projmod.refresh_boxes(p)
    w.app.save_project(p)
    return p


# ------------------------------------------------------------------------------------ every page
PAGES = ["/api/snapshot", "/api/home", "/api/stylebook", "/api/looks", "/api/review/fresh", "/api/review/vods", "/api/tests", "/api/styles",
         "/api/engines", "/api/upkeep", "/api/tts/settings", "/api/tts/library", "/api/tts", "/api/upload", "/api/settings"]
CLIP_PAGES = ["/api/edit?pid={}", "/api/lookclip?pid={}&look=%7B%7D", "/api/wave?pid={}", "/api/compare?pid={}&mode=looks",
              "/api/compare?pid={}&mode=styles", "/api/compare?pid={}&mode=speeds", "/api/review/boxes?pid={}", "/api/tests?pid={}"]


@pytest.mark.parametrize("path", PAGES)
def test_every_page_loads(web, path):
    for clips in (0, 2):                               # on the very first day, and with clips
        for i in range(clips):
            rich(web, f"c{i}")
        code, d = web.get(path)
        assert code == 200, d
        json.dumps(d, allow_nan=False)                 # NaN isn't JSON: the page couldn't read it


@pytest.mark.parametrize("path", CLIP_PAGES)
def test_every_clip_page_loads(web, path):
    p = rich(web)
    code, d = web.get(path.format(p["id"]))
    assert code == 200, d
    json.dumps(d, allow_nan=False)
    bare = web.clip("no words", "bare")                # just added: nothing found or written yet
    bare["transcript"], bare["analysis"] = None, None
    code, d = web.get(path.format(bare["id"]))
    assert code == 200, d


def test_a_clip_thats_gone_is_said_politely(web):
    for path in CLIP_PAGES:
        code, d = web.get(path.format("gone"))
        assert code in (200, 404) or "KeyError" not in str(d), (path, code, d)


# ------------------------------------------------------------------------------------ the page and the app agree
def test_everything_the_page_asks_for_exists():
    import glob
    asked = set(re.findall(r'\bact\(\s*["\']([a-z_]+(?:\.[a-z_]+)*)["\']', JS))
    py = "".join(open(f, encoding="utf-8").read() for f in glob.glob(os.path.join(os.path.dirname(__file__), "..", "reelstudio", "web", "*.py")))
    known = set(re.findall(r'["\']([a-z_]+(?:\.[a-z_]+)*)["\']', py))
    assert len(asked) > 100 and not asked - known
    urls = set(re.findall(r'["\'`](/api/[a-z_/]+)', JS))
    assert len(urls) > 15 and not {u for u in urls if f'"{u}"' not in py}


def test_unknown_things_are_refused(web):
    code, d = web.do("nope.nothing")
    assert code == 500 and "unknown action" in d["error"]
    assert web.get("/api/nope")[0] == 404
    assert web.do("settings.set", key="api_keys", value={})[0] == 500


# ------------------------------------------------------------------------------------ who may ask
def test_only_the_window_may_ask(web, tmp_path):
    p = rich(web)
    for path in PAGES + ["/media?p=" + urllib.parse.quote(p["source"]), "/", "/proxy.mp4?pid=" + p["id"]]:
        assert web.get(path, token="")[0] == 403, path
        assert web.get(path, token="wrong")[0] == 403, path
    assert web.get("/api/do", {"action": "clip.remove", "args": {"pid": p["id"]}}, token="")[0] == 403
    assert p["id"] in web.app.projects
    secret = tmp_path.parent / "secret.txt"
    secret.write_text("x")
    for f in (str(secret), "/etc/passwd", r"C:\Windows\win.ini", os.path.join(os.path.dirname(p["source"]), "..", "secret.txt"), ""):
        assert web.get("/media?p=" + urllib.parse.quote(f))[0] == 404, f
    for f in ("/ui/../server.py", "/ui/%2e%2e/server.py", "/ui/..%5cserver.py", "/fonts/../x.ttf", "/ui//etc/passwd"):
        assert web.get(f)[0] == 404, f


def test_seeking_in_a_video(web):
    p = rich(web)
    with open(p["source"], "wb") as f:
        f.write(bytes(range(256)) * 10)
    u = "/media?p=" + urllib.parse.quote(p["source"])
    for ask, code, want in (("bytes=0-9", 206, 10), ("bytes=2550-", 206, 10), ("bytes=-5", 206, 5), ("bytes=0-99999", 206, 2560),
                            ("bytes=99999-", 416, 0), ("bytes=-", 200, 2560), ("nonsense", 200, 2560), (None, 200, 2560)):
        c, d, h = web.get(u, headers={"Range": ask} if ask else {}, raw=True)
        assert (c, len(d)) == (code, want), (ask, c, len(d))


# ------------------------------------------------------------------------------------ the editor
def sound(p):
    """The clip still makes sense: it can be saved, opened, and made into a video."""
    json.dumps(p, allow_nan=False)
    dur = p["info"]["duration"]
    segs = edit.segments(p)
    assert segs and all(-0.001 <= a < b <= dur + 0.001 for a, b in segs), segs
    assert edit.duration(segs) > 0.05
    ws = [x for x in p["transcript"]["words"] if x.get("type", "word") == "word"]
    assert all(x["s"] < x["e"] and x["w"].strip() for x in ws), ws
    assert all(a["e"] <= b["s"] + 0.002 for a, b in zip(ws, ws[1:])), ws
    assert all(x["spk"] in p["transcript"]["speakers"] for x in ws)
    W, H = p["info"]["width"], p["info"]["height"]
    for k in ("face_box", "game_box", "chat_box"):
        b = p["layout"].get(k)
        if b:
            assert len(b) == 4 and b[2] > 0 and b[3] > 0 and b[0] >= 0 and b[1] >= 0 and b[0] + b[2] <= W and b[1] + b[3] <= H, (k, b)


ONE_EACH = {
    "type": "split_bottom", "ratio": 0.5, "game_mode": "fit_blur", "face_box": [10, 10, 300, 200], "game_box": [0, 0, 800, 900],
    "chat_on": True, "chat_box": [5, 5, 200, 300], "chat_place": [0.5, 0.5, 0.3], "chat_add": True, "face_follow": True,
    "cover_old_captions": True, "style_id": "karaoke", "caption_pos": "upper", "captions_on": False, "trim": [1, 6],
    "hook_text": "Wait", "hook_style": "red", "hook_dur": 3, "tight": True, "cut_pauses": True, "pause": 1, "speed": 1.25,
    "cold_open": [2, 4], "title": "T", "caption_text": "C", "hashtags": "#x", "speaker": {"id": "S1", "name": "Me", "color": "#ff0000"},
    "word": {"i": 0, "w": "DID"}, "words_edit": {"op": "text", "i": 1, "w": "two words"}, "zoom": "punch", "progress": True, "split": 3,
    "delete_piece": [1, 2], "piece_edge": {"s": 0, "e": 8, "side": "e", "to": 7}, "restore_cuts": True, "done": True}


@pytest.mark.parametrize("key", list(ONE_EACH))
def test_every_control_and_undo(web, key):
    p = rich(web)
    web.do("edit.open", pid=p["id"])
    if key == "delete_piece":
        web.do("edit.set", pid=p["id"], changes={"split": 1})
        web.do("edit.set", pid=p["id"], changes={"split": 2})
    before = web.app.edit._state()
    code, d = web.do("edit.set", pid=p["id"], changes={key: ONE_EACH[key]})
    assert code == 200, d
    sound(p)
    after = web.app.edit._state()
    saved = projmod.load(p["id"]) if hasattr(projmod, "load") else next(x for x in projmod.load_all() if x["id"] == p["id"])
    assert json.loads(json.dumps(saved["layout"])) == json.loads(json.dumps(p["layout"]))
    if after != before:
        web.do("edit.undo", pid=p["id"])
        assert web.app.edit._state() == before
        web.do("edit.redo", pid=p["id"])
        assert web.app.edit._state() == after


BAD = [None, "", "x", -1, 0, 1e12, [], {}, [None, None], [5, 1], [1, 1], ["a", "b"], [-50, -50, 5, 5], [0, 0, 0, 0], [1e9, 1e9, 1e9, 1e9], True]


def test_odd_input_never_spoils_a_clip(web):
    p = rich(web)
    pid = p["id"]
    web.do("edit.open", pid=pid)
    time.sleep(0.5)                                   # (opening it also looks for the stream's chat)
    web.pump()
    good = copy.deepcopy(p)
    raws = [json.dumps(v) for v in BAD] + ["NaN", "Infinity", "[NaN, 5]", "[1, NaN]", "[0, 0, NaN, 10]"]
    broke = []
    for key in ONE_EACH:
        for raw in raws:
            p.clear()
            p.update(copy.deepcopy(good))
            body = ('{"action": "edit.set", "args": {"pid": "%s", "changes": {"%s": %s}}}' % (pid, key, raw)).encode()
            before = json.dumps(p, sort_keys=True)
            code, _ = web.get("/api/do", body)
            try:
                if code != 200:                        # refused: then nothing at all has changed
                    now = json.dumps(p, sort_keys=True)
                    assert now == before, [k for k in p if p[k] != json.loads(before).get(k)]
                    continue
                sound(p)
                json.dumps(server_mod.edit_state(web.app, pid), allow_nan=False)
            except Exception as e:                    # noqa: BLE001
                broke.append(f"{key} = {raw}: {type(e).__name__} {str(e)[:90]}")
    assert not broke, "\n" + "\n".join(broke)


def test_a_long_editing_session(web):
    """Hundreds of changes in any order: the clip always makes sense, and undo walks all the way back."""
    for seed in range(6):
        rng = random.Random(seed)
        p = rich(web, f"s{seed}")
        pid, dur = p["id"], p["info"]["duration"]
        web.do("edit.open", pid=pid)
        start = web.app.edit._state()
        for _ in range(70):
            t = lambda: round(rng.uniform(-1, dur + 1), 2)            # noqa: E731
            n = len(p["transcript"]["words"])
            ch = rng.choice([
                {"split": t()}, {"trim": [t(), t()]}, {"trim": [0, None]}, {"cold_open": sorted([t(), t()])}, {"cold_open": None},
                {"tight": rng.random() < .5}, {"cut_pauses": rng.random() < .5}, {"pause": rng.uniform(0, 4)}, {"speed": rng.uniform(0, 3)},
                {"restore_cuts": True}, {"type": rng.choice(["split_top", "split_bottom", "cam_only", "face_bubble", "gameplay_only"])},
                {"ratio": rng.choice([.25, .4, .6])}, {"game_mode": rng.choice(["crop", "fit_blur"])},
                {"words_edit": {"op": "delete", "i": rng.randrange(n + 1)}}, {"words_edit": {"op": "join", "i": rng.randrange(n + 1)}},
                {"words_edit": {"op": "text", "i": rng.randrange(n + 1), "w": rng.choice(["", "a", "a b c"])}},
                {"words_edit": {"op": "time", "i": rng.randrange(n + 1), "s": t(), "e": t()}},
                {"words_edit": {"op": "add", "s": t(), "e": t(), "w": "new one"}},
                "piece", "piece", "edge", "edge", "edge"])
            pc = rng.choice(edit.pieces(p))
            if ch == "piece":
                ch = {"delete_piece": [pc["s"], pc["e"]]}
            elif ch == "edge":
                ch = {"piece_edge": {"s": pc["s"], "e": pc["e"], "side": rng.choice("se"), "to": t()}}
            code, d = web.do("edit.set", pid=pid, changes=ch)
            assert code == 200 or d["error"].startswith("ValueError"), (ch, d)
            try:
                sound(p)
            except AssertionError as e:
                raise AssertionError(f"seed {seed}, after {ch}: {e}")
        for _ in range(200):
            if not web.app.edit.undo_stack:
                break
            web.app.edit.undo()
        assert web.app.edit._state() == start


def test_apply_to_the_next_clips(web):
    ps = []
    for i in range(4):
        q = rich(web, f"n{i}")
        q["added"] = 100 - i
        ps.append(q)
    a = ps[0]
    web.do("edit.open", pid=a["id"])
    web.do("edit.set", pid=a["id"], changes={"type": "split_bottom", "style_id": "karaoke", "speed": 1.5, "trim": [2, 5], "face_box": [0, 0, 300, 300]})
    assert web.do("edit.apply_next", pid=a["id"], n=2, parts=["layout", "look", "timing"])[1]["result"] == {"n": 2}
    for q in ps[1:3]:
        assert q["layout"]["type"] == "split_bottom" and q["style_id"] == "karaoke" and q["edit"]["speed"] == 1.5
        assert q["layout"]["face_box"] == a["layout"]["face_box"] and q.get("trim") in (None, [0, None], [0.0, None])
    assert ps[3]["layout"]["type"] != "split_bottom"


# ------------------------------------------------------------------------------------ several windows / requests at once
def test_many_requests_at_once(web, server):
    p = rich(web)
    done = []

    def go(i):
        req = urllib.request.Request(f"http://127.0.0.1:{server.port}/api/do", headers={"X-Token": server.token},
                                     data=json.dumps({"action": "edit.set", "args": {"pid": p["id"], "changes": {"title": f"t{i}"}}}).encode())
        done.append(DIRECT.open(req, timeout=60).status)
    for i in range(60):
        threading.Thread(target=go, args=(i,), daemon=True).start()
    web.pump(lambda: len(done) == 60, 60)
    assert set(done) == {200} and next(x for x in projmod.load_all() if x["id"] == p["id"])["title"] == p["title"]


def test_a_burst_while_its_busy(web, server, monkeypatch):
    """Everything a page asks for at once gets an answer, even when the PC is too busy to pick up straight away."""
    import socket
    real = server.httpd.get_request
    hold = threading.Event()
    monkeypatch.setattr(server.httpd, "get_request", lambda: (hold.wait(10), real())[1])
    socks = []
    try:
        for _ in range(40):
            s = socket.socket()
            s.settimeout(3)
            s.connect(("127.0.0.1", server.port))
            socks.append(s)
    finally:
        hold.set()
        for s in socks:
            s.close()
    assert len(socks) == 40


def test_the_page_hears_about_changes_at_once(web):
    p = rich(web)
    t0 = time.time()
    v = web.get("/api/snapshot")[1]["v"]
    web.app.root.after(300, lambda: web.app.project_changed(p["id"]))
    d = web.get(f"/api/snapshot?since={v}")[1]
    assert d["v"] > v and time.time() - t0 < 5 
