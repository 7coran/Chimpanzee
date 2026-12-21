"""Finding the webcam, the game and the panels in made-up streams, where each layout crops them, and turning speech
into captions: stand-in engines (a real separate process) and stand-in online services.
Run: python -m pytest app/tests"""
import json
import os
import random
import sys
import tempfile
import time

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("REELSTUDIO_HOME", tempfile.mkdtemp())

from reelstudio import envs, face, ffmpeg_tools, project as projmod, sound_tags, transcribe  # noqa: E402
from reelstudio.engines import cloud  # noqa: E402
from reelstudio.layout import LAYOUTS, SPLITS, default_game_box, fit_aspect, panel_aspect  # noqa: E402
from reelstudio.util import Cancelled  # noqa: E402

W, H = 1920, 1080


# ------------------------------------------------------------------------------------------- made-up streams
def noise(rng, w, h, cell=8):
    a = rng.integers(0, 255, (h // cell + 1, w // cell + 1, 3), dtype=np.uint8)
    return a.repeat(cell, 0).repeat(cell, 1)[:h, :w]


def frames(paint, n=16, w=640, h=360, back=(35, 30, 60)):
    """n small frames: `paint(img, i, rng)` draws each one."""
    import cv2
    rng = np.random.default_rng(3)
    colors = []
    for i in range(n):
        img = np.zeros((h, w, 3), np.uint8)
        img[:] = back
        paint(img, i, rng)
        colors.append(img)
    return colors, [cv2.cvtColor(c, cv2.COLOR_BGR2GRAY) for c in colors]


def close(a, b, tol=30):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


GAME = (180, 20, 440, 250)          # in the small picture
CAM = (10, 230, 150, 110)


def stream(img, i, rng):
    x, y, w, h = GAME
    img[y:y + h, x:x + w] = noise(rng, w, h)
    img[y - 2:y + h + 2, [x - 2, x - 1, x + w, x + w + 1]] = 255
    img[[y - 2, y - 1, y + h, y + h + 1], x - 2:x + w + 2] = 255
    x, y, w, h = CAM
    img[y:y + h, x:x + w] = (90, 120, 150)
    img[y + 30:y + 80, x + 55 + i % 3:x + 95 + i % 3] = (150, 180, 220)
    img[y - 2:y + h + 2, [x - 2, x - 1, x + w, x + w + 1]] = (0, 255, 255)
    img[[y - 2, y - 1, y + h, y + h + 1], x - 2:x + w + 2] = (0, 255, 255)


def test_the_webcam_and_the_game_window():
    from reelstudio.regions import Edges, find_cam, find_game, find_regions
    colors, grays = frames(stream)
    E = Edges(colors)
    facebox = [v * 3 for v in (CAM[0] + 55, CAM[1] + 30, 40, 50)]
    cam = find_cam(colors, facebox, W, H, E)
    assert cam and close(cam, [v * 3 for v in CAM]), cam
    g = find_game(colors, grays, W, H, cam, E)
    assert g["windows"] and close(g["windows"][0]["rect"], [v * 3 for v in GAME]), g
    fx, fy = g["focus"]
    assert GAME[0] * 3 < fx < (GAME[0] + GAME[2]) * 3 and GAME[1] * 3 < fy < (GAME[1] + GAME[3]) * 3
    regs = find_regions(colors, grays, W, H, [{"box": facebox}], g, E, cam)
    assert regs[0]["kind"] == "video" and regs[0]["pickable"] and close(regs[0]["rect"], [v * 3 for v in GAME]), regs
    assert not any(r["pickable"] for r in regs if r["kind"] == "cam")


def test_black_bars_arent_the_game():
    from reelstudio.regions import find_game
    colors, grays = frames(lambda img, i, rng: img.__setitem__(slice(45, 315), noise(rng, 640, 270)), back=(0, 0, 0))
    g = find_game(colors, grays, W, H)
    assert close(g["content"], [0, 135, 1920, 810], 20) and g["windows"] == []
    box = default_game_box(W, H, 9 / 16, None, g["content"], g["focus"])
    assert box[1] >= 115 and box[1] + box[3] <= 965


def test_a_still_picture_or_hardly_any_frames():
    from reelstudio.regions import find_cam, find_game, find_regions
    for n in (1, 2, 3, 4, 16):
        colors, grays = frames(lambda img, i, rng: None, n=n)
        find_cam(colors, [900, 500, 100, 120], W, H)
        g = find_game(colors, grays, W, H)
        assert g is None or g["windows"] == []
        for r in find_regions(colors, grays, W, H, [], g):
            assert r["rect"][2] > 0
    colors, grays = frames(lambda img, i, rng: img.__setitem__(slice(None), noise(rng, 640, 360)))       # all game, no camera
    assert find_cam(colors, [900, 500, 100, 120], W, H) is None


@pytest.fixture
def looked(tmp_path, monkeypatch):
    """The whole search over a real video, with a stand-in for the face detector: faces(i) -> boxes for frame i."""
    if not ffmpeg_tools.have_ffmpeg():
        pytest.skip("no FFmpeg")

    def go(paint, faces, n=32, cancel=None):
        colors, _ = frames(paint, n=n)
        raw = tmp_path / "f.bgr"
        raw.write_bytes(b"".join(c.tobytes() for c in colors))
        out = tmp_path / "c.mp4"
        r = ffmpeg_tools.run([ffmpeg_tools.ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "640x360", "-r", "4", "-i",
                              str(raw), "-c:v", "libx264", "-qp", "10", "-pix_fmt", "yuv420p", str(out)])
        assert out.exists(), r.stderr
        at = [0]

        class Det:
            def detect(self, frame):
                bs = faces(at[0])
                at[0] += 1
                return None, (np.array([[*b, *([0] * 10), 0.9] for b in bs], np.float32) if bs else None)
        monkeypatch.setattr(face, "_detector", lambda w, h: Det())
        return face.analyse(out, ffmpeg_tools.probe(out), cancel=cancel)
    return go


FACE = [CAM[0] + 55, CAM[1] + 30, 40, 50]


def test_looking_at_a_whole_clip(looked):
    a = looked(stream, lambda i: [FACE] if i % 5 else [])
    assert len(a["faces"]) == 1 and a["main"]["static"] and a["cam_rect"] and close(a["cam_rect"], CAM, 12)
    assert any(close(r["rect"], GAME, 12) for r in a["regions"]), a["regions"]
    json.dumps(a)                                          # it's saved with the clip
    a = looked(stream, lambda i: [])
    assert a["faces"] == [] and a["main"] is None and a["cam_rect"] is None and a["game"]


def test_two_people_and_a_passer_by(looked):
    a = looked(stream, lambda i: [FACE, [400, 100, 30, 36]] + ([[500, 200, 30, 36]] if i == 7 else []))
    assert len(a["faces"]) == 2 and close(a["faces"][0]["box"], FACE, 3)


def test_a_face_that_walks_about(looked):
    a = looked(stream, lambda i: [[60 + i * 14, 100, 60, 70]])
    f = a["main"]
    assert not f["static"] and f["track"] and a["cam_rect"] is None
    w, h, path = face.track_path(a, 1.0, 640, 360)
    assert path[0][1] < path[-1][1] and all(0 <= x <= 640 - w and 0 <= y <= 360 - h for _, x, y in path)
    assert [p[0] for p in path] == sorted(p[0] for p in path)


def test_stopping_the_search(looked):
    class C:
        cancelled = True
    with pytest.raises(Cancelled):
        looked(stream, lambda i: [], cancel=C())


# ------------------------------------------------------------------------------------------- where the layouts crop
def clip(size=(W, H), analysis=None, **lay):
    return {"id": "x", "info": {"width": size[0], "height": size[1], "duration": 9, "has_audio": True}, "analysis": analysis, "title": "t",
            "layout": dict({"type": "split_top", "ratio": 0.4, "game_mode": "crop", "face_box": None, "game_box": None, "face_index": 0}, **lay)}


def found(rng, sw, sh):
    """Something the search could have come up with."""
    def box(lo, hi):
        w, h = rng.uniform(lo, hi) * sw, rng.uniform(lo, hi) * sh
        return [round(rng.uniform(0, sw - w)), round(rng.uniform(0, sh - h)), round(w), round(h)]
    fs = [{"box": box(0.02, 0.3), "static": rng.random() < 0.7, "presence": 1, "score": 1, "track": None} for _ in range(rng.randint(0, 3))]
    for f in fs:
        if not f["static"]:
            f["track"] = [[t, rng.uniform(0, sw), rng.uniform(0, sh), f["box"][3]] for t in range(5)]
    regs = [{"rect": box(0.15, 0.8), "kind": rng.choice(["video", "browser", "image", "panel", "cam"]), "pickable": rng.random() < 0.7, "motion": 9,
             "static": rng.random() < 0.3} for _ in range(rng.randint(0, 4))]
    return {"faces": fs, "main": fs[0] if fs else None, "regions": regs, "cam_rect": box(0.1, 0.4) if fs and rng.random() < 0.5 else None,
            "burned_captions": box(0.05, 0.3) if rng.random() < 0.3 else None,
            "game": {"windows": [], "content": box(0.3, 1.0), "focus": [rng.uniform(0, sw), rng.uniform(0, sh)]} if rng.random() < 0.7 else None}


@pytest.mark.parametrize("size", [(1920, 1080), (1280, 720), (1080, 1920), (1000, 1000), (3440, 1440), (640, 360)])
def test_every_layout_stays_inside_the_picture(size):
    from reelstudio import boxes
    rng = random.Random(size[0])
    sw, sh = size
    for _ in range(150):
        p = clip(size, found(rng, sw, sh) if rng.random() < 0.9 else None, face_index=rng.randint(0, 3), cover=1)
        p["cover_old_captions"] = rng.random() < 0.3
        projmod.auto_layout(p)
        for _ in range(4):
            how = rng.choice(["type", "type", "swap", "next", "game"])
            if how == "type":
                p["layout"].update(type=rng.choice(list(LAYOUTS)), ratio=rng.choice(list(SPLITS)), game_mode=rng.choice(["crop", "fit_blur"]))
            elif how == "swap":
                boxes.swap(p)
            else:
                boxes.cycle(p, "face" if how == "next" else "game")
            projmod.refresh_boxes(p)
            lay = p["layout"]
            for k, which in (("face_box", "face"), ("game_box", "game")):
                asp = panel_aspect(lay["type"], lay["ratio"], which)
                if not asp:
                    continue
                x, y, w, h = lay[k]
                assert x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= sw and y + h <= sh, (k, lay[k], size)
                if min(w, h) > 60 and (k == "face_box" or lay["game_mode"] != "fit_blur"):
                    assert abs(w / h / asp - 1) < 0.06, (k, lay, size)          # the right shape: nobody gets stretched
            boxes.choices(p)


def test_the_layout_that_suits_the_clip():
    f = lambda h: {"box": [100, 700, h, h], "static": True, "track": None}
    lay = lambda size, a: projmod.auto_layout(clip(size, a))["layout"]["type"]
    assert lay((W, H), {"faces": []}) == "gameplay_only" and lay((1080, 1920), {"faces": [f(300)]}) == "gameplay_only"
    assert lay((W, H), {"faces": [f(120)]}) == "split_top" and lay((W, H), {"faces": [f(400)]}) == "cam_only"
    assert lay((W, H), {"faces": [f(400)], "cam_rect": [0, 600, 500, 480]}) == "split_top"
    p = clip(auto=False, type="face_bubble")
    assert projmod.auto_layout(p)["layout"]["type"] == "face_bubble"


def test_a_box_keeps_its_shape_and_place():
    assert fit_aspect([100, 100, 200, 100], 1.0, W, H) == [150, 100, 100, 100]
    assert fit_aspect([100, 100, 200, 100], 1.0, W, H, "grow") == [100, 50, 200, 200]
    x, y, w, h = fit_aspect([0, 0, W, H], 9 / 16, W, H, "area")
    assert h == H and abs(w / h - 9 / 16) < 0.01


# ------------------------------------------------------------------------------------------- words and speakers
def word(t, s, e, **k):
    return dict({"w": t, "s": s, "e": e}, **k)


def test_whos_talking():
    ws = [word("a", 0, 1), word("b", 1.1, 2), word("c", 2.05, 2.2), word("d", 2.3, 3), word("e", 9, 9.5), word("f", 20, 21)]
    turns = [{"s": 5, "e": 9.4, "spk": "B"}, {"s": 0, "e": 2.0, "spk": "A"}, {"s": 2.02, "e": 2.25, "spk": "B"}, {"s": 2.26, "e": 4, "spk": "A"}]
    transcribe.assign_speakers(ws, turns)
    assert [w["spk"] for w in ws] == ["A", "A", "A", "A", "B", "B"]             # one word in the middle of a sentence isn't someone else
    assert transcribe.assign_speakers([word("a", 0, 1)], []) == [word("a", 0, 1)] and transcribe.assign_speakers([], turns) == []


def test_speakers_keep_their_names():
    p = clip()
    projmod.set_transcript(p, [word("a", 0, 1, spk="Z"), word("b", 1, 2, spk="Q"), word("c", 2, 3)])
    assert [w["spk"] for w in p["transcript"]["words"]] == ["S1", "S2", "S3"] and len(p["transcript"]["speakers"]) == 3
    p["transcript"]["speakers"]["S1"].update(name="Me", color="#123456")
    projmod.set_transcript(p, [word("x", 0, 1)])
    assert p["transcript"]["speakers"] == {"S1": {"name": "Me", "color": "#123456"}}
    projmod.set_transcript(p, [])
    assert p["transcript"]["words"] == [] and projmod.transcript_lines(p) == []


def test_rewriting_a_line():
    p = clip()
    projmod.set_transcript(p, [word(t, i, i + 0.8, spk="S1") for i, t in enumerate("well hello there. next line".split())])
    lines = projmod.transcript_lines(p)
    assert lines == [[0, 1, 2], [3, 4]]
    projmod.edit_line(p, lines[0], "WELL hullo there.")
    ws = p["transcript"]["words"]
    assert [(w["w"], w["s"]) for w in ws[:3]] == [("WELL", 0), ("hullo", 1), ("there.", 2)]
    projmod.edit_line(p, [0, 1, 2], "one two three four five")
    ws = p["transcript"]["words"]
    assert [w["w"] for w in ws] == "one two three four five next line".split()
    assert ws[0]["s"] == 0 and ws[4]["e"] <= 2.8 and all(a["e"] <= b["s"] + 1e-6 for a, b in zip(ws, ws[1:]))
    projmod.edit_line(p, [0, 1, 2, 3, 4], "  ")
    assert [w["w"] for w in p["transcript"]["words"]] == ["next", "line"]
    projmod.edit_line(p, [0, 1], "next line", "S7")
    assert {w["spk"] for w in p["transcript"]["words"]} == {"S7"} and "S7" in p["transcript"]["speakers"]


# ------------------------------------------------------------------------------------------- the engines
class Settings(dict):
    def api_key(self, k):
        return (self.get("api_keys") or {}).get(k) or ""


@pytest.fixture
def engines(monkeypatch, tmp_path):
    """Speech engines that answer from engines.say; engines.ran = what was asked for, in order."""
    class E:
        have, ran = {"cohere2", "sherpa", "pyannote", "demucs", "qwen_aligner"}, []
        words = [word("hello", 0.2, 0.6), word("there", 0.7, 1.0), word("mate", 3.0, 3.4)]
        turns = [{"s": 0, "e": 1.2, "spk": "x"}, {"s": 2.5, "e": 4, "spk": "y"}]
        fail = {}
    E.ran, E.fail = [], {}

    def worker(eid, task, audio, options, work, progress=None, cancel=None, on_line=None, hf_token=""):
        E.ran.append(task if task != "diar" else eid)
        if eid in E.fail:
            raise E.fail[eid]
        if task == "sep":
            f = work / "vocals.wav"
            f.write_text("v")
            return {"vocals": str(f)}
        if task == "asr":
            return {"words": [dict(w) for w in E.words], "language": "en"}
        if task == "diar":
            return {"turns": E.turns}
        return {"words": [dict(w, s=w["s"] + 0.01) for w in options["words"]]}
    monkeypatch.setattr(transcribe, "run_worker", worker)
    monkeypatch.setattr(envs, "is_installed", lambda g: g in {transcribe.group_of(e) for e in E.have})
    monkeypatch.setattr(ffmpeg_tools, "extract_audio", lambda src, out, **k: (out.write_text("a"), out)[1])
    monkeypatch.setattr(sound_tags, "tag", lambda *a, **k: [(1.5, 2.4, "laughing")])
    return E


def told(**k):
    return Settings(dict({"asr_engine": "cohere2", "diar_engine": "sherpa", "separator": "none", "aligner": "none"}, **k))


def said(p):
    return [(w["w"], w["spk"]) for w in p["transcript"]["words"]]


def test_captions_from_start_to_finish(engines):
    p, seen = clip(), []
    p["source"] = "x.mp4"
    transcribe.transcribe(p, told(), lambda f, m: seen.append(f))
    assert said(p) == [("hello", "S1"), ("there", "S1"), ("(laughing)", "S1"), ("mate", "S2")]
    assert seen == sorted(seen) and seen[-1] == 1.0 and p["transcript"]["language"] == "en"
    from reelstudio import paths
    assert not list(paths.WORK_DIR.glob("tx-x-*")), "work files left behind"


def test_every_step_switched_on(engines):
    from reelstudio.engines.registry import engines as reg
    sep, align = next(iter(reg("sep"))), next(iter(reg("align")))
    engines.have = set(engines.have) | {sep, align}
    p, seen = dict(clip(), source="x"), []
    transcribe.transcribe(p, told(separator=sep, aligner="qwen_aligner"), lambda f, m: seen.append(f))
    assert engines.ran == ["sep", "asr", "sherpa", "align"] and seen == sorted(seen)
    assert p["transcript"]["words"][0]["s"] == pytest.approx(0.21)


def test_one_speaker_or_nobody_telling_them_apart(engines):
    for s in (told(num_speakers=1), told(diar_engine="none")):
        engines.ran.clear()
        p = dict(clip(), source="x")
        transcribe.transcribe(p, s)
        assert engines.ran == ["asr"] and {x[1] for x in said(p)} == {"S1"}


def test_the_quick_detector_steps_in(engines):
    engines.fail = {"pyannote": RuntimeError("graphics card full")}
    p = dict(clip(), source="x")
    transcribe.transcribe(p, told(diar_engine="pyannote"))
    assert engines.ran == ["asr", "pyannote", "sherpa"] and said(p)[-1] == ("mate", "S2")
    engines.ran.clear()
    engines.fail = {"pyannote": Cancelled()}                       # Stop is Stop: no other engine started
    with pytest.raises(Cancelled):
        transcribe.transcribe(dict(clip(), source="x"), told(diar_engine="pyannote"))
    assert engines.ran == ["asr", "pyannote"]


def test_a_clip_with_no_words_or_no_sound(engines, monkeypatch):
    engines.words = []
    p = dict(clip(), source="x")
    transcribe.transcribe(p, told())
    assert said(p) == [("(laughing)", "S1")]
    monkeypatch.setattr(sound_tags, "tag", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no")))
    transcribe.transcribe(p, told())
    assert said(p) == []
    p["info"]["has_audio"] = False
    with pytest.raises(RuntimeError, match="no audio"):
        transcribe.transcribe(p, told())


def test_an_engine_that_isnt_installed(engines):
    engines.have = set()
    p = dict(clip(), source="x")
    with pytest.raises(transcribe.EngineMissing) as e:
        transcribe.transcribe(p, told(asr_engine="something old"))
    assert e.value.engine == "cohere2" and engines.ran == [] and not p.get("transcript")
    engines.have = {"cohere2"}                                                    # who's talking is optional
    transcribe.transcribe(p, told(diar_engine="pyannote"))
    assert engines.ran == ["asr"]


# ------------------------------------------------------------------------------------------- an engine in its own process
@pytest.fixture
def worker(monkeypatch, tmp_path):
    """run_worker with a script of ours in place of the engine."""
    monkeypatch.setattr(envs, "is_installed", lambda g: True)
    monkeypatch.setattr(envs, "python_path", lambda g: sys.executable)
    pkg = tmp_path / "pkg" / "reelstudio" / "engines"
    pkg.mkdir(parents=True)
    for d in (pkg, pkg.parent):
        (d / "__init__.py").write_text("")
    monkeypatch.setattr(envs, "worker_env", lambda extra=None: dict(os.environ, PYTHONPATH=str(tmp_path / "pkg"), PYTHONIOENCODING="utf-8", **(extra or {})))

    def go(code, **k):
        (pkg / "worker.py").write_text("import json, sys, time\njob = json.load(open(sys.argv[1], encoding='utf-8'))\n"
                                       "def out(x): open(job['out'], 'w', encoding='utf-8').write(json.dumps(x))\n" + code, encoding="utf-8")
        return transcribe.run_worker("cohere2", "asr", "a.wav", {"vocabulary": "Zoë"}, tmp_path, **k)
    return go


def test_an_engine_at_work(worker):
    seen, lines = [], []
    r = worker("print('@@P 0.5 Half way', flush=True); print('@@P x', flush=True); print('@@L a line', flush=True)\nprint('chatter é')\nout({'words': [], 'v': job['options']['vocabulary']})",
               progress=lambda f, m: seen.append((f, m)), on_line=lines.append)
    assert r["v"] == "Zoë" and seen == [(0.5, "Half way"), (0, "")] and lines == ["a line"]


def test_an_engine_that_falls_over(worker, monkeypatch):
    with pytest.raises(RuntimeError, match="out of memory"):
        worker("out({'error': 'out of memory'})")
    with pytest.raises(RuntimeError, match="ZeroDivisionError"):
        worker("1 / 0")
    monkeypatch.setattr(transcribe, "STALL_SECONDS", 1)
    t0 = time.time()
    with pytest.raises(RuntimeError, match="stopped responding"):
        worker("time.sleep(60)")
    assert time.time() - t0 < 20


def test_stopping_an_engine(worker):
    class C:
        cancelled = False
    c = C()
    t0 = time.time()
    with pytest.raises(Cancelled):
        worker("print('@@P 0.1 go', flush=True)\ntime.sleep(60)", progress=lambda f, m: setattr(c, "cancelled", True), cancel=c)
    assert time.time() - t0 < 20


# ------------------------------------------------------------------------------------------- online engines
class Reply:
    def __init__(self, js=None, code=200):
        self.js, self.status_code, self.text = js, code, json.dumps(js)

    def json(self):
        return self.js


@pytest.fixture
def online(monkeypatch, tmp_path):
    import requests
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"x")
    sent = []

    def go(engine, replies, **opts):
        left = list(replies)

        def ask(url, **k):
            sent.append((url, k))
            return left.pop(0)
        monkeypatch.setattr(requests, "post", ask)
        monkeypatch.setattr(requests, "get", ask)
        monkeypatch.setattr(cloud.time, "sleep", lambda s: None)
        return cloud.run(engine, str(wav), opts, "KEY")
    go.sent = sent
    return go


def test_each_online_engine(online):
    r = online("elevenlabs", [Reply({"language_code": "en", "words": [
        {"text": "Hi", "start": 0, "end": 1, "speaker_id": "a", "type": "word"}, {"text": " ", "type": "spacing"},
        {"text": "(laughs)", "start": None, "end": 2, "type": "audio_event"}]})], num_speakers=2, vocabulary="Bonzo, , Ooh")
    assert [(w["w"], w["type"], w["spk"]) for w in r["words"]] == [("Hi", "word", "a"), ("(laughs)", "event", "S1")]
    assert [f[1][1] for f in online.sent[0][1]["files"][1:]] == ["Bonzo", "Ooh"]
    r = online("assemblyai", [Reply({"upload_url": "u"}), Reply({"id": "1"}), Reply({"status": "processing"}), Reply(
        {"status": "completed", "words": [{"text": "Hi", "start": 500, "end": 900, "speaker": None}]})])
    assert r["words"] == [{"w": "Hi", "s": 0.5, "e": 0.9, "spk": "SA"}]
    r = online("deepgram", [Reply({"results": {"channels": [{"alternatives": [{"words": [{"word": "hi", "punctuated_word": "Hi.", "start": 0, "end": 1, "speaker": 1}]}]}]}})])
    assert r["words"][0]["w"] == "Hi." and r["words"][0]["spk"] == "S2"
    r = online("groq", [Reply({"text": "Hi, you.", "words": [{"word": " Hi", "start": 0, "end": 1}, {"word": "you", "start": 1, "end": 2}]})])
    assert [w["w"] for w in r["words"]] == ["Hi,", "you."]
    r = online("openai", [Reply({"segments": [{"text": "Hi you", "start": 0, "end": 2, "speaker": "A"}]})])
    assert [w["w"] for w in r["words"]] == ["Hi", "you"] and r["words"][1]["e"] <= 2.01
    assert all("KEY" in json.dumps(k.get("headers")) for _, k in online.sent)


@pytest.mark.parametrize("engine", ["elevenlabs", "assemblyai", "deepgram", "openai", "groq"])
def test_an_online_engine_saying_no(online, engine):
    for code, words in ((401, "rejected the API key"), (429, "rate limit"), (500, "error 500")):
        with pytest.raises(RuntimeError, match=words):
            online(engine, [Reply({"e": 1}, code)])
    with pytest.raises(RuntimeError, match="No API key"):
        cloud.run(engine, "a.wav", {}, "")


def test_naming_sounds(tmp_path):
    """Silence and a hum: no made-up laughing."""
    import wave
    from reelstudio.moments import paths
    if not (paths.MODELS_DIR / "yamnet.onnx").exists():
        pytest.skip("no sound model")
    f = tmp_path / "a.wav"
    for rate in (16000, 44100):
        with wave.open(str(f), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
            w.writeframes(np.zeros(rate * 4, np.int16).tobytes())
        if rate == 16000:
            assert [t for t in sound_tags.tag(f) if t[2] != "indistinct"] == []
        else:
            with pytest.raises(RuntimeError):
                sound_tags.tag(f)
