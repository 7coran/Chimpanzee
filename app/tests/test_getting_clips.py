"""Getting clips in: links, Twitch's lists (its own API, yt-dlp when that fails), cutting and downloading, a stream's
chat, and finding the moments in a made-up stream. Twitch itself is a stand-in.
Run: python -m pytest app/tests"""
import json
import os
import re
import sys
import tempfile
import threading
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("REELSTUDIO_HOME", tempfile.mkdtemp())

from reelstudio import ffmpeg_tools, importer, stream_clips, stream_review  # noqa: E402
from reelstudio.moments import chat as chatmod  # noqa: E402
from reelstudio.util import Cancelled  # noqa: E402

NOW = time.time()


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def node(i, ago_h=1.0, views=10, by="Alice", **kw):
    return dict({"id": str(i), "slug": f"Slug{i}", "title": f"Clip {i}", "viewCount": views, "createdAt": iso(NOW - ago_h * 3600),
                 "durationSeconds": 30, "url": f"https://clips.twitch.tv/Slug{i}",
                 "curator": {"displayName": by, "login": by.lower()} if by else None, "game": {"name": "Doom"}}, **kw)


class Settings(dict):
    def set(self, k, v):
        self[k] = v


class Stop:
    cancelled = False


@pytest.fixture
def settings(tmp_path):
    return Settings(output_dir=str(tmp_path / "out"))


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(importer, "IMPORTED_FILE", tmp_path / "imported.json")
    monkeypatch.setattr(time, "sleep", lambda s, real=time.sleep: real(min(s, 0.02)))


@pytest.fixture
def twitch(monkeypatch):
    """twitch.answer = f(query text) -> data; twitch.asked = every query."""
    class T:
        asked = []
        answer = staticmethod(lambda q: {})
    t = T()
    t.asked = []

    def gql(body):
        t.asked.append(body[0].get("query") or body[0])
        r = t.answer(t.asked[-1])
        if isinstance(r, Exception):
            raise r
        return [r if "errors" in r else {"data": r}]
    monkeypatch.setattr(chatmod, "_gql", gql)
    return t


class FakeYdl:
    """yt-dlp, answering with `info` and writing the file it was told to."""
    info, made, error, write = {}, [], None, "mp4"

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def prepare_filename(self, info):
        return self.opts["outtmpl"] % {"ext": info.get("ext", "mp4")}

    def extract_info(self, url, download=True):
        if FakeYdl.error:
            raise FakeYdl.error
        FakeYdl.made.append((url, self.opts))
        if download:
            for h in self.opts.get("progress_hooks") or []:
                h({"status": "downloading", "total_bytes": 10, "downloaded_bytes": 5})
            if FakeYdl.write:
                p = os.path.splitext(self.prepare_filename(FakeYdl.info))[0] + "." + FakeYdl.write
                open(p, "w").write(url)
        return FakeYdl.info


@pytest.fixture
def ydl(monkeypatch):
    import yt_dlp
    FakeYdl.info, FakeYdl.made, FakeYdl.error, FakeYdl.write = {}, [], None, "mp4"
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYdl)
    return FakeYdl


# ------------------------------------------------------------------------------------------- links and names
@pytest.mark.parametrize("text, name", [
    ("Bob_1", "bob_1"), ("@bob", "bob"), (" https://www.twitch.tv/Bob/ ", "bob"), ("twitch.tv/bob/clips?range=7d", "bob"),
    ("m.twitch.tv/bob", "bob")])
def test_a_channel_however_its_typed(text, name):
    assert importer.channel_name(text) == name


@pytest.mark.parametrize("text", ["", None, "a", "two words", "bob!", "x" * 31, 'bob"){id}', "https://youtube.com/bob",
                                  "https://www.twitch.tv/videos/123456789", "https://www.twitch.tv/directory"])
def test_not_a_channel(text):
    with pytest.raises(RuntimeError):
        importer.channel_name(text)


@pytest.mark.parametrize("text, slug", [
    ("https://clips.twitch.tv/FunnyCat-abc_1", "FunnyCat-abc_1"), ("https://www.twitch.tv/bob/clip/FunnyCat-abc_1?filter=clips", "FunnyCat-abc_1"),
    ("https://clips.twitch.tv/embed?clip=FunnyCat&parent=x", "FunnyCat"), ("https://m.twitch.tv/clip/FunnyCat", "FunnyCat"),
    ("look: twitch.tv/bob/clip/FunnyCat !!", "FunnyCat"), ("https://twitch.tv/bob", None), ("", None), (None, None),
    ("https://www.twitch.tv/videos/123", None)])
def test_a_clip_link(text, slug):
    assert importer.clip_slug(text) == slug


@pytest.mark.parametrize("text, vid", [
    ("https://www.twitch.tv/videos/2333444555?t=1h2m", "2333444555"), ("twitch.tv/bob/v/123456", "123456"),
    ("https://www.twitch.tv/bob/video/123456", "123456"), ("https://twitch.tv/bob", None), (None, None)])
def test_a_stream_link(text, vid):
    assert importer.vod_id(text) == vid


@pytest.mark.parametrize("hours, code", [(1, "24hr"), (24, "24hr"), (25, "7d"), (168, "7d"), (720, "30d"), (2160, "all")])
def test_asks_twitch_for_the_smallest_window(hours, code):
    assert importer.twitch_range(hours) == code


# ------------------------------------------------------------------------------------------- the clip list
def pages(n, size=100):
    """Twitch's pages of n clips."""
    def answer(q):
        m = re.search(r'after:"(\d+)"', q)
        a = int(m.group(1)) if m else 0
        edges = [{"cursor": str(i + 1), "node": node(i, ago_h=i / 100)} for i in range(a, min(n, a + size))]
        return {"user": {"clips": {"edges": edges, "pageInfo": {"hasNextPage": a + size < n}}}}
    return answer


def test_every_page_of_a_busy_day(twitch):
    twitch.answer = pages(250)
    got = importer.list_twitch_all("bob", 24)
    assert len(got) == 250 and len({c["key"] for c in got}) == 250 and len(twitch.asked) == 3
    assert [c["created"] for c in got] == sorted((c["created"] for c in got), reverse=True)
    assert got[0]["game"] == "Doom" and got[0]["by"] == "Alice" and got[0]["channel"] == "bob" and got[0]["imported"] is False


def test_a_huge_channel_stops_somewhere(twitch):
    twitch.answer = pages(5000)
    assert len(importer.list_twitch_all("bob", 9000)) == 100 * importer.CLIP_PAGES


def test_half_a_list_is_better_than_none(twitch):
    good = pages(250)
    twitch.answer = lambda q: good(q) if "after:" not in q else RuntimeError("timed out")
    assert len(importer.list_twitch_all("bob", 24)) == 100


def test_the_older_form_of_the_question(twitch):
    good = pages(5)
    twitch.answer = lambda q: {"errors": [{"message": 'Unknown argument "filter"'}]} if "filter:" in q else good(q)
    assert len(importer.list_twitch_all("bob", 24)) == 5


def test_only_the_time_asked_for_and_whats_already_here(twitch):
    twitch.answer = lambda q: {"user": {"clips": {"edges": [{"node": node(1, 1)}, {"node": node(2, 5)}, {"node": node(3, 7)}]}}}
    importer.mark_imported("twitch:2", {"title": "x"})
    got = importer.list_twitch_all("bob", 6)
    assert [(c["id"], c["imported"]) for c in got] == [("1", False), ("2", True)]
    importer.forget_imported(["twitch:2", "never:heard"])
    assert not any(c["imported"] for c in importer.list_twitch_all("bob", 6))


def test_clips_with_bits_missing(twitch):
    twitch.answer = lambda q: {"user": {"clips": {"edges": [
        {"node": node(1, by=None, title=None, game=None, viewCount=None, durationSeconds=None, url=None)}, {"node": None}, {}]}}}
    c, = importer.list_twitch_all("bob", 24)
    assert c["title"] == "Slug1" and c["views"] == 0 and c["by"] == "" and c["url"].endswith("Slug1")


def test_a_channel_with_no_clips(twitch, ydl):
    twitch.answer = lambda q: {"user": {"clips": {"edges": [], "pageInfo": {"hasNextPage": False}}}}
    assert importer.list_twitch_all("bob", 24) == [] and not ydl.made


def entry(i, ago_h=1.0, views=10, by="Alice"):
    return {"id": str(i), "url": f"https://clips.twitch.tv/Slug{i}", "title": f"Clip {i}", "timestamp": NOW - ago_h * 3600,
            "view_count": views, "duration": 20, "creator": by}


def test_the_basic_list_when_twitchs_own_is_down(twitch, ydl):
    twitch.answer = lambda q: RuntimeError("503")
    ydl.info = {"entries": [entry(1, 1), entry(2, 30), None, {"id": "9"}]}
    importer.mark_imported("twitch:1", {})
    got = importer.list_twitch_all("bob", 24)
    assert [(c["id"], c["imported"]) for c in got] == [("1", True)]


def test_top_clips_most_viewed_first(ydl):
    ydl.info = {"entries": [entry(1, 1, 5), entry(2, 1, 50), entry(3, 1, 20), entry(4, 1, 1), entry(5, 999, 900)]}
    importer.mark_imported("twitch:3", {})
    got, skipped = importer.list_twitch("bob", 24, min_views=2, limit=2)
    assert [c["id"] for c in got] == ["2", "1"] and skipped == 1


def test_a_channel_that_isnt_there(ydl):
    ydl.error = RuntimeError("bob does not exist")
    with pytest.raises(RuntimeError, match="Couldn't find the Twitch channel 'bob'"):
        importer.list_twitch("bob")


def test_clipped_by(twitch, ydl):
    clips = [node(1, by="Alice"), node(2, by="Bob The Great"), node(3, by="alice")]
    twitch.answer = lambda q: {"user": {"clips": {"edges": [{"node": n} for n in clips]}}}
    ids = lambda who: sorted(c["id"] for c in importer.list_twitch_all("x1", 24, by=who))
    assert ids("@ALICE") == ids("https://www.twitch.tv/alice") == ["1", "3"]
    assert ids("bobthegreat") == ["2"] and ids("nobody") == [] and ids("  ") == ["1", "2", "3"]
    for n in clips:
        n["curator"] = None
    with pytest.raises(RuntimeError, match="didn't say who"):
        ids("alice")
    ydl.info = {"entries": [entry(1, by="")]}
    with pytest.raises(RuntimeError, match="didn't say who"):
        importer.list_twitch("bob", by="alice")


def test_picking_the_promising_ones():
    c = lambda i, views, h, dur=25, **k: dict({"key": str(i), "views": views, "created": NOW - h * 3600, "duration": dur}, **k)
    quick, slow, tiny = c(1, 100, 1), c(2, 100, 100), c(3, 100, 1, dur=4)
    assert importer.score(quick) > importer.score(slow) and importer.score(quick) > importer.score(tiny)
    assert importer.score({"key": "x"}) is not None
    assert [x["key"] for x in importer.pick_best([slow, dict(quick, imported=True), tiny], 1)] == ["3"]
    st = importer.stars([c(i, i * 10, 1) for i in range(10)])
    assert st["9"] == "★★★" and st["0"] == "★" and importer.stars([]) == {}


# ------------------------------------------------------------------------------------------- one clip, one stream
def test_one_clip_from_its_link(twitch, ydl):
    twitch.answer = lambda q: {"clip": dict(node(7), broadcaster={"login": "BOB"})}
    c = importer.clip_from_link("https://www.twitch.tv/bob/clip/Slug7")
    assert c["key"] == "twitch:7" and c["channel"] == "bob" and c["kind"] == "twitch" and not ydl.made
    twitch.answer = lambda q: RuntimeError("down")
    ydl.info = {"id": 7, "title": "From yt-dlp", "uploader_id": "BOB", "view_count": None}
    c = importer.clip_from_link("https://clips.twitch.tv/Slug7")
    assert c["key"] == "twitch:7" and c["title"] == "From yt-dlp" and c["channel"] == "bob"
    with pytest.raises(RuntimeError):
        importer.clip_from_link("https://youtu.be/abc")


def test_one_stream_from_its_link(twitch, ydl):
    twitch.answer = lambda q: {"video": {"id": "123456", "title": None, "createdAt": iso(NOW), "lengthSeconds": 60, "owner": {"login": "Bob"}}}
    v = importer.vod_from_link("https://www.twitch.tv/videos/123456")
    assert v["title"] == "123456" and v["channel"] == "bob" and v["duration"] == 60
    twitch.answer = lambda q: {"video": None}
    ydl.info = {"title": "Old", "duration": 9, "uploader_id": "bob"}
    assert importer.vod_from_link("twitch.tv/videos/123456")["title"] == "Old"


def test_past_streams(twitch, ydl):
    mk = lambda i, h: {"node": {"id": i, "title": f"S{i}", "createdAt": iso(NOW - h * 3600), "lengthSeconds": 100}}
    twitch.answer = lambda q: {"user": {"videos": {"edges": [mk(1, 1), mk(2, 50), mk(3, 500)]}}}
    assert [v["id"] for v in importer.list_vods("bob", 168)] == ["1", "2"]
    assert [v["id"] for v in importer.list_vods("bob", 9999, limit=1)] == ["1"]
    twitch.answer = lambda q: RuntimeError("down")
    ydl.info = {"entries": [{"id": "v77", "url": "u", "timestamp": NOW, "duration": None}, None, {"id": "v78", "url": "u", "timestamp": 5}]}
    assert [v["id"] for v in importer.list_vods("bob", 168)] == ["77"]


# ------------------------------------------------------------------------------------------- downloading
CLIP = {"kind": "twitch", "key": "twitch:1", "id": "1", "channel": "bob", "title": 'What? <no> 100% "real" / yes', "created": 0,
        "url": "https://clips.twitch.tv/Slug1"}


def test_a_clip_lands_in_its_channels_folder(ydl, settings):
    said = []
    p = importer.fetch(CLIP, settings, lambda f, m: said.append(f))
    assert os.path.exists(p) and os.path.basename(os.path.dirname(p)) == "bob" and said == [0.5]
    assert not set('<>:"|?*') & set(os.path.basename(p))


def test_a_percent_in_the_title(ydl, settings):
    """The name goes through yt-dlp's own %-templates."""
    p = importer.fetch(dict(CLIP, title="100%(ext)s 50% off %s"), settings)
    assert os.path.exists(p)


def test_a_clip_that_came_as_another_kind_of_file(ydl, settings):
    ydl.info = {"ext": "webm"}
    assert importer.fetch(CLIP, settings).endswith(".mp4")
    ydl.write = None
    with pytest.raises(RuntimeError, match="file is missing"):
        importer.fetch(dict(CLIP, id="2"), settings)


def test_stopping_a_download(ydl, settings):
    c = Stop()
    c.cancelled = True
    with pytest.raises(Cancelled):
        importer.fetch(CLIP, settings, cancel=c)


def test_part_of_a_stream(ydl, settings):
    it = {"kind": "vodmoment", "key": "k", "channel": "bob", "start": 3725.0, "end": 3750.0, "name": "My 50% stream", "vod_id": "9", "url": "u"}
    a = importer.fetch(it, settings)
    b = importer.fetch(dict(it, end=3770.0), settings)
    assert a != b and "1h02m05s" in a and os.path.exists(a) and os.path.exists(b)       # a longer one never replaces the first
    rng = list(ydl.made[0][1]["download_ranges"]({}, None))
    assert (rng[0]["start_time"], rng[0]["end_time"]) == (3725.0, 3750.0)


def test_waiting_for_a_download_can_be_stopped(settings):
    it = {"kind": "vodmoment", "key": "busy", "channel": "bob", "start": 1.0, "end": 2.0, "name": "n", "vod_id": "9", "url": "u"}
    for key, go in (("section:busy", lambda c: importer.fetch(it, settings, None, c)), ("77", lambda c: importer.scan_vod({"id": "77"}, None, c))):
        lock = importer._SCAN_LOCKS.setdefault(key, threading.Lock())
        lock.acquire()
        c, got = Stop(), []

        def run():
            try:
                go(c)
            except BaseException as e:           # noqa: BLE001
                got.append(e)
        t = threading.Thread(target=run, daemon=True)
        try:
            t.start()
            c.cancelled = True
            t.join(5)
            assert got and isinstance(got[0], Cancelled), key
        finally:
            lock.release()
            t.join(5)
        assert not lock.locked()


def _ffmpeg():
    try:
        return ffmpeg_tools.have_ffmpeg()
    except Exception:
        return False


@pytest.mark.skipif(not _ffmpeg(), reason="no FFmpeg")
def test_cutting_a_recording(tmp_path, settings):
    src = tmp_path / "rec.mp4"
    ffmpeg_tools.run([ffmpeg_tools.ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=8", "-f", "lavfi",
                      "-i", "sine=d=8", "-shortest", "-pix_fmt", "yuv420p", str(src)])
    a = importer.cut_file(src, 4.0, 6.0, settings)
    b = importer.cut_file(src, 4.0, 5.0, settings)
    assert a != b, "a shorter cut from the same place took the longer one's file"
    assert abs(ffmpeg_tools.probe(a)["duration"] - 2.0) < 0.12 and abs(ffmpeg_tools.probe(b)["duration"] - 1.0) < 0.12
    c = Stop()
    c.cancelled = True
    before = {p.name for p in (tmp_path / "out").rglob("*")}
    with pytest.raises(Cancelled):
        importer.cut_file(src, 0.0, 8.0, settings, cancel=c)
    assert {p.name for p in (tmp_path / "out").rglob("*")} == before, "half a file left behind"
    with pytest.raises(RuntimeError, match="Couldn't cut"):
        importer.cut_file(tmp_path / "no such.mp4", 0, 1, settings)


# ------------------------------------------------------------------------------------------- chat
def comments(msgs, page=3, pageinfo=True):
    """Twitch's chat replay: a page of messages from a whole second on."""
    def answer(q):
        off = q["variables"]["contentOffsetSeconds"]
        rest = [(i, m) for i, m in enumerate(msgs) if m[0] >= off]
        d = {"edges": [{"node": {"id": str(i), "contentOffsetSeconds": t, "commenter": {"displayName": "Al"},
                                 "message": {"fragments": [{"text": x}], "userColor": None}}} for i, (t, x) in rest[:page]]}
        if pageinfo:
            d["pageInfo"] = {"hasNextPage": len(rest) > page}
        return {"video": {"comments": d}}
    return answer


BUSY = [(10, f"m{i}") for i in range(8)] + [(12, "after"), (14, "later"), (30, "way later")]


@pytest.mark.parametrize("info", [True, False])
def test_chat_carries_on_past_a_very_busy_second(twitch, info):
    twitch.answer = comments(BUSY, pageinfo=info)
    said = [x[2] for x in importer.vod_chat("1", 11, 5)]
    assert "after" in said and "later" in said and "way later" not in said and len(said) == len(set(said))
    assert len(twitch.asked) < 60


def test_the_whole_streams_chat(twitch):
    twitch.answer = comments(BUSY)
    got = chatmod.fetch_twitch("123456", 40)
    assert [x for _, x in got][-3:] == ["after", "later", "way later"]
    twitch.answer = lambda q: {"video": None}
    with pytest.raises(RuntimeError, match="doesn't exist"):
        chatmod.fetch_twitch("123456")
    with pytest.raises(ValueError):
        chatmod.fetch_twitch("nope")
    with pytest.raises(Cancelled):
        chatmod.fetch_twitch("123456", cancel=lambda: True)


def test_a_clips_chat_when_the_stream_is_gone(twitch):
    for c in (None, {}, {"video": None, "videoOffsetSeconds": 5}, {"video": {"id": "1"}, "videoOffsetSeconds": None}):
        twitch.answer = lambda q, c=c: {"clip": c}
        assert importer.clip_chat("Slug", 30) == ([], None)
        assert importer.clip_position("Slug") == (None, None)
    assert importer.clip_details("Slug") == {"by": "", "game": "", "views": 0}


def test_moments_people_clipped_already(twitch):
    twitch.answer = lambda q: {"clip": {"video": {"id": "5"}, "videoOffsetSeconds": 100}}
    m = lambda a, b, v="5": {"start": a, "end": b, "vod_id": v}
    left = importer.drop_overlaps([m(105, 125), m(128, 158), m(105, 125, "6")], [{"url": "https://clips.twitch.tv/S", "duration": 30}])
    assert left == [m(128, 158), m(105, 125, "6")]


@pytest.mark.parametrize("name, text, want", [
    ("t.json", json.dumps({"comments": [{"content_offset_seconds": 5, "message": {"body": "b"}},
                                        {"content_offset_seconds": 2, "message": {"fragments": [{"text": "a"}, {"text": None}]}}]}), [(2.0, "a"), (5.0, "b")]),
    ("p.txt", "0:05 hi there\nrubbish\n[1:00:01] later\n", [(5.0, "hi there"), (3601.0, "later")]),
    ("y.json", json.dumps({"replayChatItemAction": {"videoOffsetTimeMsec": "1500", "actions": [{"addChatItemAction": {"item": {
        "liveChatTextMessageRenderer": {"message": {"runs": [{"text": "yo"}, {"emoji": {"shortcuts": [":x:"]}}]}}}}}]}}) + "\nnot json\n\n",
     [(1.5, "yo :x: ")])])
def test_chat_files(tmp_path, name, text, want):
    f = tmp_path / name
    f.write_text(text, encoding="utf-8")
    assert chatmod.load_file(f) == want


@pytest.mark.parametrize("text", ["nothing here", "[]", '{"a": 1}'])
def test_not_a_chat_file(tmp_path, text):
    f = tmp_path / "x.txt"
    f.write_text(text)
    with pytest.raises(ValueError):
        chatmod.load_file(f)


# ------------------------------------------------------------------------------------------- your own streams
def test_is_it_live(twitch):
    twitch.answer = lambda q: {"user": {"stream": {"id": 5, "createdAt": iso(1000)}}}
    assert stream_clips.live_info(" Bob ") == {"id": "5", "started": 1000.0}
    twitch.answer = lambda q: {"user": {"stream": None}}
    assert stream_clips.live_info("bob") is None
    twitch.answer = lambda q: {"user": None}
    with pytest.raises(RuntimeError, match="no channel"):
        stream_clips.live_info("bob")


def test_clips_made_during_the_stream(twitch):
    ns = [node(1, 5, 1), node(2, 3, 9), node(3, 2, 50), node(4, 0.1, 5)]
    twitch.answer = lambda q: {"user": {"clips": {"edges": [{"node": n} for n in ns]}}}
    importer.mark_imported("twitch:4", {})
    got = stream_clips.clips_during("bob", NOW - 4 * 3600, NOW - 1 * 3600)
    assert [c["id"] for c in got] == ["3", "2"]


# ------------------------------------------------------------------------------------------- a whole stream
SR = 16000
PEAKS = (150, 420, 700)


@pytest.fixture(scope="module")
def stream(tmp_path_factory):
    """15 minutes of quiet hum with three loud bursts, and a chat that laughs at each."""
    import numpy as np
    from reelstudio import paths
    if not _ffmpeg():
        pytest.skip("no FFmpeg")
    rng = np.random.default_rng(1)
    x = rng.normal(0, 0.004, 900 * SR).astype("float32")
    for t in PEAKS:
        n = 6 * SR
        x[t * SR:t * SR + n] += (rng.normal(0, 0.3, n) * np.hanning(n)).astype("float32")
    d = paths.WORK_DIR / "vods"
    d.mkdir(parents=True, exist_ok=True)
    raw = tmp_path_factory.mktemp("s") / "a.f32"
    x.tofile(raw)
    out = d / "twitch-900900.m4a"
    r = ffmpeg_tools.run([ffmpeg_tools.ffmpeg(), "-y", "-loglevel", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(raw), str(out)])
    assert out.exists(), r.stderr
    yield {"id": "900900", "url": "https://www.twitch.tv/videos/900900", "title": "Big stream", "channel": "bob", "duration": 900, "created": NOW}
    out.unlink(missing_ok=True)


@pytest.fixture
def heard(stream, monkeypatch):
    """The stream with its chat; no speech engine and no AI."""
    from reelstudio.moments import judge
    msgs = [(t, "hello there") for t in range(5, 890, 12)] + \
           [(t + 5 + i * 0.4, "KEKW LMAO") for t in PEAKS for i in range(20)] + [(PEAKS[1] + 8, "clip that"), (PEAKS[1] + 9, "clip it!")]
    monkeypatch.setattr(chatmod, "fetch_twitch", lambda *a, **k: sorted(msgs))
    monkeypatch.setattr(judge, "listen", lambda *a, **k: None)
    monkeypatch.setattr(judge, "rate", lambda *a, **k: None)
    return stream


@pytest.mark.parametrize("length, lo, hi", [("short", 10, 32), ("medium", 25, 62), ("long", 50, 185)])
def test_the_loud_funny_bits_are_found(heard, length, lo, hi):
    ms = importer.vod_moments(heard, count=3, length=length)
    assert ms, "nothing found"
    for m in ms:
        assert 0 <= m["start"] < m["end"] <= 900 and lo <= m["end"] - m["start"] <= hi, (m["start"], m["end"])
        assert 0 <= m["score99"] <= 99 and m["kind"] == "vodmoment" and m["title"]
    assert [m["score99"] for m in ms] == sorted((m["score99"] for m in ms), reverse=True)
    if length == "short":
        hit = {p for p in PEAKS if any(m["start"] - 3 <= p + 3 <= m["end"] + 3 for m in ms)}
        assert len(ms) == 3 and hit == set(PEAKS), [(m["start"], m["end"]) for m in ms]
    spans = sorted((m["start"], m["end"]) for m in ms)
    assert all(a[1] <= b[0] + 1 for a, b in zip(spans, spans[1:])), spans


def test_moments_you_have_arent_offered_again(heard):
    ms = importer.vod_moments(heard, count=3)
    importer.mark_imported(ms[0]["key"], {})
    again = importer.vod_moments(heard, count=3)
    assert ms[0]["key"] not in {m["key"] for m in again}
    assert ms[0]["key"] in {m["key"] for m in importer.vod_moments(heard, count=3, skip_got=False)}


def test_the_best_across_streams(heard, monkeypatch):
    monkeypatch.setattr(importer, "list_vods", lambda *a, **k: [heard, dict(heard)])
    said = []
    got, _ = importer.list_vod_moments("bob", limit=2, progress=lambda f, m: said.append(m))
    assert len(got) == 2 and got[0]["score"] >= got[1]["score"] and isinstance(said, list)
    c = Stop()
    c.cancelled = True
    with pytest.raises(Cancelled):
        importer.list_vod_moments("bob", cancel=c)
    monkeypatch.setattr(importer, "list_vods", lambda *a, **k: [])
    assert importer.list_vod_moments("bob") == ([], 0)


def test_reviewing_a_stream(heard, monkeypatch):
    says = [(PEAKS[0] - 1, "Zed", "read me out", "tts"), (PEAKS[2] - 1, "Ann", "it's 100%", "tts"), (300, "Quiet", "nobody laughed", "tts")]
    monkeypatch.setattr(stream_review, "tts_messages", lambda vod, scan: says)
    r = stream_review.analyse(heard, count=3)
    assert r["best"] and r["laughs"] and {x["msg_name"] for x in r["tts"]} >= {"Zed", "Ann"}
    for x in r["laughs"] + r["tts"]:
        assert 0 <= x["start"] < x["end"]
    assert [x["msg_name"] for x in stream_review.rank_tts(r, query="ZED")] == ["Zed"] and stream_review.rank_tts(r, query="%s") == []
    assert stream_review.find_laughs(r, threshold=5) == []
    near = stream_review.around(r, PEAKS[0], 5)
    assert any(tts for *_, tts in near) and near == sorted(near)


def test_no_chat_the_first_time_is_asked_for_again(heard, monkeypatch):
    """Twitch not answering, or pressing Stop just then, left a stream without its chat for good."""
    from reelstudio.moments import analysis
    good = chatmod.fetch_twitch
    scan = analysis.Scan(str(importer.paths.WORK_DIR / "vods" / "twitch-900900.m4a"))

    def forget():
        for f in (scan.npz, scan.jsonf, scan.jsonf.with_name(scan.key + ".chat.json")):
            f.unlink(missing_ok=True)

    def no(e):
        def f(*a, **k):
            raise e
        return f
    forget()
    monkeypatch.setattr(chatmod, "fetch_twitch", no(RuntimeError("Twitch didn't send the chat")))
    assert importer.scan_vod(heard).chat == []
    monkeypatch.setattr(chatmod, "fetch_twitch", good)
    assert len(importer.scan_vod(heard).chat) > 100
    forget()
    monkeypatch.setattr(chatmod, "fetch_twitch", no(Cancelled()))
    with pytest.raises(Cancelled):
        importer.scan_vod(heard)
    monkeypatch.setattr(chatmod, "fetch_twitch", good)
    assert len(importer.scan_vod(heard).chat) > 100
    monkeypatch.setattr(chatmod, "fetch_twitch", no(AssertionError("asked twice")))
    assert len(importer.scan_vod(heard).chat) > 100
    forget()
    c = Stop()
    c.cancelled = True
    with pytest.raises(Cancelled):                     # stopped while listening: Stopped, not Failed
        importer.scan_vod(heard, cancel=c)


def test_a_stream_that_was_still_going_is_heard_again(heard, monkeypatch, ydl):
    importer.scan_vod(heard)
    assert importer.vod_scanned(heard)
    assert not ydl.made                                     # already here: nothing downloaded
    ydl.error = RuntimeError("downloading again")
    with pytest.raises(RuntimeError, match="downloading again"):      # an hour longer now
        importer.scan_vod(dict(heard, duration=900 + 3600))
