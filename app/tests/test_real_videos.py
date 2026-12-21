"""Real reels, made by FFmpeg from a made-up clip and then looked at: the right part of the picture in the right place,
the right length, the right moments in the right order, sound that's there.
Run: python -m pytest app/tests   (skipped where there's no FFmpeg)"""
import copy
import os
import subprocess
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from reelstudio import ab, captions, edit, ffmpeg_tools as ff, layout, project as projmod, render  # noqa: E402

if not ff.have_ffmpeg():
    pytest.skip("no FFmpeg", allow_module_level=True)

W, H, FPS, SECS = 640, 360, 20, 8
FACE, CHAT = [0, 0, 160, 120], [480, 180, 160, 180]
FACE_RGB, CHAT_RGB = (230, 40, 40), (250, 250, 250)
# the game is another colour every second, so any frame says which second of the clip it's from
GAME = [(20, 20, 200), (20, 160, 20), (200, 200, 20), (160, 20, 160), (20, 180, 180), (110, 110, 110), (220, 120, 20), (90, 60, 20)]
SET = {"fps": "30", "encoder": "x264", "quality": "fast", "loudnorm": False}


@pytest.fixture(scope="module")
def src(tmp_path_factory):
    out = tmp_path_factory.mktemp("clip") / "it's a clip, 100% [real] é.mp4"      # names people really have
    frames = []
    for i in range(FPS * SECS):
        f = np.empty((H, W, 3), np.uint8)
        f[:] = GAME[i // FPS]
        f[FACE[1]:FACE[1] + FACE[3], FACE[0]:FACE[0] + FACE[2]] = FACE_RGB
        f[CHAT[1]:, CHAT[0]:] = CHAT_RGB
        frames.append(f.tobytes())
    subprocess.run([ff.ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r",
                    str(FPS), "-i", "-", "-f", "lavfi", "-i",
                    f"aevalsrc='(0.03+0.6*between(t,5,6.5))*sin(880*t)':s=48000:d={SECS}", "-c:v", "libx264",
                    "-crf", "12", "-g", "10", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)],
                   input=b"".join(frames), check=True)
    return out


@pytest.fixture
def clip(src):
    def make(type="split_top", words=True, **edit_):
        p = projmod.new_project(src, {"default_layout": "split_top"})
        p.update(title="Test", name="Test", captions_on=False, edit=edit_)
        p["analysis"] = {"faces": [], "chat": {}}
        p["layout"].update(type=type, ratio=0.4, game_mode="crop", face_box=list(FACE), game_box=[200, 60, 240, 240],
                           face_manual=True, game_manual=True, chat_on=False, auto=False)
        p["transcript"] = {"words": [{"w": "HELLO", "s": 1.0, "e": 1.6, "spk": "S1"}, {"w": "there", "s": 1.7, "e": 2.0, "spk": "S1"},
                                     {"w": "WOW", "s": 5.2, "e": 6.0, "spk": "S1"}] if words else [],
                           "speakers": {"S1": {"name": "S1", "color": "#FFFFFF"}}}
        return p
    return make


@pytest.fixture
def make(tmp_path):
    n = [0]

    def go(p, **kw):
        n[0] += 1
        return render.render(p, tmp_path / f"r{n[0]}.mp4", dict(SET, **kw.pop("settings", {})), captions.load_styles(), **kw)
    return go


def frame(path, t):
    r = subprocess.run([ff.ffmpeg(), "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(1920, 1080, 3)


def at(img, x, y):
    return img[y - 10:y + 10, x - 10:x + 10].reshape(-1, 3).mean(0)


def like(rgb, want, tol=30):
    return max(abs(float(a) - b) for a, b in zip(rgb, want)) < tol


def second(path, t, x=540, y=1800):
    """Which second of the clip is showing at t."""
    px = at(frame(path, t), x, y)
    return min(range(len(GAME)), key=lambda i: sum((float(a) - b) ** 2 for a, b in zip(px, GAME[i])))


def loudness(path, a, b):
    r = subprocess.run([ff.ffmpeg(), "-loglevel", "error", "-ss", str(a), "-t", str(b - a), "-i", str(path), "-vn", "-ac", "1",
                        "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True)
    x = np.frombuffer(r.stdout, np.int16).astype(float) / 32768
    return float(np.sqrt((x ** 2).mean())) if len(x) else 0.0


# ------------------------------------------------------------------------------------ where things go
@pytest.mark.parametrize("ratio", [0.25, 0.4, 0.6])
@pytest.mark.parametrize("type", ["split_top", "split_bottom"])
def test_face_and_game_on_their_own_side(clip, make, type, ratio):
    p = clip(type)
    p["layout"]["ratio"] = ratio
    out = make(p, preview_seconds=3)
    f, pan = frame(out, 1.5), layout.panels(type, ratio)
    for part, want in (("face", FACE_RGB), ("game", GAME[1])):
        x, y, w, h = pan[part]
        for yy in (y + 14, y + h // 2, y + h - 14):       # all of the panel, not just its middle
            assert like(at(f, 540, yy), want), (part, yy, at(f, 540, yy))


def test_whole_screen_layouts(clip, make):
    f = frame(make(clip("cam_only"), preview_seconds=2), 0.5)
    assert like(at(f, 60, 60), FACE_RGB) and like(at(f, 1000, 1850), FACE_RGB)
    f = frame(make(clip("gameplay_only"), preview_seconds=2), 0.5)
    assert like(at(f, 60, 60), GAME[0]) and like(at(f, 1000, 1850), GAME[0])
    x, y, w, h = layout.panels("face_bubble")["face"]
    f = frame(make(clip("face_bubble"), preview_seconds=2), 0.5)
    assert like(at(f, x + w // 2, y + h // 2), FACE_RGB) and like(at(f, 40, 1000), GAME[0])
    assert like(at(f, x + 14, y + 14), GAME[0])          # rounded corners show the game


def test_show_it_all_mode(clip, make):
    p = clip("gameplay_only")
    p["layout"].update(game_mode="fit_blur", game_box=[0, 0, W, H])
    f = frame(make(p, preview_seconds=2), 0.5)
    assert like(at(f, 60, 700), FACE_RGB) and like(at(f, 1000, 1200), CHAT_RGB)    # its corners are in the picture


def test_stream_chat_goes_on_top(clip, make):
    p = clip()
    p["layout"].update(chat_on=True, chat_box=list(CHAT), chat_manual=True, chat_place=[0.5, 0.75, 0.4])
    f = frame(make(p, preview_seconds=2), 0.5)
    assert min(at(f, 540, 1440)) > 200 and like(at(f, 60, 1440), GAME[0])


def test_following_the_face(clip, make):
    p = clip("split_top")
    p["layout"].update(face_manual=False, face_follow=True, face_track=[80, 56, [[0, 10, 10], [2, 10, 10], [4, 40, 40], [8, 40, 40]]])
    out = make(p)
    assert like(at(frame(out, 1), 540, 300), FACE_RGB) and like(at(frame(out, 7), 540, 300), FACE_RGB)


# ------------------------------------------------------------------------------------ how long, and in what order
def test_whole_clip(clip, make):
    out = make(clip())
    i = ff.probe(out)
    assert (i["width"], i["height"], i["has_audio"]) == (1080, 1920, True) and abs(i["duration"] - SECS) < 0.1
    assert [second(out, t + 0.5) for t in range(SECS)] == list(range(SECS))
    assert loudness(out, 5.2, 6.2) > 5 * loudness(out, 2, 3)            # the sound is still with its picture


def test_trim(clip, make):
    p = clip()
    p["trim"] = [2.0, 6.0]
    out = make(p)
    assert abs(ff.probe(out)["duration"] - 4) < 0.1
    assert [second(out, t + 0.5) for t in range(4)] == [2, 3, 4, 5]
    assert loudness(out, 3.2, 3.8) > 5 * loudness(out, 1, 2)


@pytest.mark.parametrize("speed", [0.75, 1.5, 2.0])
def test_speed(clip, make, speed):
    out = make(clip(speed=speed))
    assert abs(ff.probe(out)["duration"] - SECS / speed) < 0.15
    assert second(out, 5.5 / speed) == 5 and loudness(out, 5.3 / speed, 6.2 / speed) > 5 * loudness(out, 2 / speed, 3 / speed)


def test_cuts_and_a_preview_first(clip, make):
    out = make(clip(cold_open=[5.0, 7.0], removed=[[1.0, 4.0]]))
    assert abs(ff.probe(out)["duration"] - 7) < 0.15
    assert [second(out, t + 0.5) for t in range(7)] == [5, 6, 0, 4, 5, 6, 7]
    assert loudness(out, 0.3, 1.2) > 5 * loudness(out, 2.2, 2.8)


def test_cutting_the_silences(clip, make):
    p = clip(tight=True, cut_pauses=True, pause=0.8)
    segs = edit.segments(p)
    out = make(p)
    assert len(segs) == 2 and abs(ff.probe(out)["duration"] - edit.duration(segs)) < 0.15
    assert abs(edit.duration(segs) - ((2.2 - 0.8) + (6.35 - 5.0))) < 0.05


def test_no_sound_at_all(clip, make, tmp_path):
    quiet = tmp_path / "quiet.mp4"
    subprocess.run([ff.ffmpeg(), "-y", "-loglevel", "error", "-i", clip()["source"], "-an", "-c:v", "copy", str(quiet)], check=True)
    for ed in ({}, {"cold_open": [5.0, 7.0], "speed": 1.5, "zoom": "punch"}):
        p = clip(**ed)
        p["source"], p["info"] = str(quiet), ff.probe(quiet)
        out = make(p, settings={"loudnorm": True})
        assert not ff.probe(out)["has_audio"] and ff.probe(out)["duration"] > 6


def test_everything_at_once(clip, make):
    p = clip("face_bubble", speed=1.25, zoom="punch", progress=True, hook_text="Wait: it's 100% {real}\\N 'now'", hook_dur=2.0,
             cold_open=[5.0, 7.0], removed=[[3.0, 4.0]], splits=[2.0])
    p.update(captions_on=True, trim=[0.5, 7.5], speaker_tint=True)
    p["layout"].update(chat_on=True, chat_box=list(CHAT), chat_manual=True)
    out = make(p, settings={"loudnorm": True, "save_srt": True})
    want = edit.duration(edit.segments(p)) / 1.25
    assert abs(ff.probe(out)["duration"] - want) < 0.2
    srt = out.with_suffix(".srt").read_text(encoding="utf-8")
    assert "WOW" in srt.upper() and "HELLO" in srt.upper()


def test_push_in_and_progress_bar(clip, make):
    out = make(clip(zoom="push", progress=True))
    def filled(t):                       # how much of the top edge is the bar's yellow (the face under it is red)
        return float((frame(out, t)[:6, :, 1] > 150).mean())
    assert abs(filled(2) - 2 / SECS) < 0.05 and abs(filled(7) - 7 / SECS) < 0.05


# ------------------------------------------------------------------------------------ captions
def test_captions_show_while_theyre_said(clip, make):
    plain = make(clip())
    p = clip()
    p.update(captions_on=True)
    out = make(p)

    def changed(t):
        return float((np.abs(frame(out, t).astype(int) - frame(plain, t)).max(2) > 60).mean())
    assert changed(1.3) > 0.005 and changed(5.6) > 0.005 and changed(3.7) < 0.001


@pytest.mark.parametrize("sid", [s["id"] for s in captions.load_styles()])
def test_every_style_draws(clip, tmp_path, sid):
    styles = captions.load_styles()
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    p = clip()
    p.update(captions_on=True, style_id=sid)
    render.render_still(p, 1.4, a, styles)
    render.render_still(p, 1.4, b, styles, with_captions=False)
    from PIL import Image
    d = np.abs(np.asarray(Image.open(a).convert("RGB")).astype(int) - np.asarray(Image.open(b).convert("RGB"))).max(2) > 60
    ys, xs = np.nonzero(d)
    assert len(ys) > 2000, "nothing drawn"
    assert xs.min() > 5 and xs.max() < 1075, "runs off the side"


# ------------------------------------------------------------------------------------ A/B versions, really made
def test_ab_versions_keep_the_whole_clip(clip, make):
    import random
    p = clip(hook_text="Wait for it")
    p.update(captions_on=True)
    versions = ab.mix(p, captions.load_styles(), 4, random.Random(3))
    assert any(v.get("edit.cold_open") for v in versions) and any(v.get("layout.type") for v in versions)
    for ch in versions:
        v = ab.apply(copy.deepcopy(p), ch)
        out = make(v)
        first = edit.duration([tuple(ch["edit.cold_open"])]) if ch.get("edit.cold_open") else 0
        assert abs(ff.probe(out)["duration"] - SECS - first) < 0.15
        y = 1880 if v["layout"]["type"] == "split_top" else 1100     # the game, clear of the captions
        assert [second(out, first + t + 0.8, 40, y) for t in range(SECS)] == list(range(SECS))


# ------------------------------------------------------------------------------------ stopping, and failing
def test_stopping_leaves_no_half_video(clip, tmp_path):
    from reelstudio import paths
    from reelstudio.util import Cancelled

    class Stop:
        n = 0

        @property
        def cancelled(self):
            self.n += 1
            return self.n > 2

        def __getattr__(self, k):
            return lambda *a, **kw: None
    before = set(paths.WORK_DIR.glob("job-*"))
    with pytest.raises(Cancelled):
        render.render(clip(), tmp_path / "x.mp4", dict(SET), captions.load_styles(), cancel=Stop())
    assert not (tmp_path / "x.mp4").exists() and set(paths.WORK_DIR.glob("job-*")) == before


def test_a_broken_clip_says_so(clip, tmp_path, make):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video" * 100)
    p = clip()
    p["source"] = str(bad)
    with pytest.raises(RuntimeError):
        make(p)


def test_side_by_side(clip, make, tmp_path):
    a, b = make(clip(), preview_seconds=3), make(clip("split_bottom"), preview_seconds=2)
    out = render.compare_grid([a, b], ["A  One's: 50%", "B  Two"], tmp_path / "grid.mp4", SET, notes=["x", None])
    assert abs(ff.probe(out)["duration"] - ff.probe(a)["duration"]) < 0.3


def test_loudest_moment(clip):
    s, e = edit.find_highlight(clip())
    assert s <= 5 and e >= 6


def test_highlights_of_a_stream(clip, tmp_path, monkeypatch):
    """Two moments joined, in time order, with the chat message on screen while it's read out."""
    from reelstudio import highlights, importer, transcribe
    monkeypatch.setattr(importer, "fetch_vod_section", lambda m, s, cancel=None: clip()["source"])
    monkeypatch.setattr(transcribe, "transcribe", lambda p, s, cancel=None, **k: p.update(transcript=clip()["transcript"]))
    vod = {"id": "v1", "title": "100% real: part 1/2?", "channel": "me"}
    moments = [{"start": 3700, "end": 3708}, {"start": 60, "end": 68, "msg_text": "50% off: it's {a} 'trap' \\ %{pts}", "msg_name": "Bob", "msg_t": 62}]
    made = [highlights.make(vod, dict(SET, output_dir=str(tmp_path)), moments=moments) for _ in range(2)]
    assert made[0] != made[1] and all(m.exists() for m in made)
    i = ff.probe(made[0])
    assert (i["width"], i["height"]) == (1920, 1080) and abs(i["duration"] - 2 * SECS) < 0.3
    assert not list(render.paths.WORK_DIR.glob("highlights-*"))
