"""The pieces behind the fixes of 1.33: blocked words, links, winners, clean-up, AI writing, file names."""
import os
import time

import pytest

from reelstudio import ai_text, cleanup, importer, paths, stats, util
from reelstudio.tts.chat_tts import has_blocked


@pytest.mark.parametrize("text, word, hit", [
    ("nice ass", "ass", True), ("this class can pass", "ass", False), ("ASSSSS", "ass", True), ("asses", "ass", True),
    ("hello shell", "hell", False), ("so idiotic", "idiot", True), ("ídíot", "idiot", True), ("i\u200bdiot", "idiot", True),
    ("my bad word here", "bad word", True), ("xxfoozz", "*foo*", True), ("xxfoo", "foo*", False), ("anything", "*", False)])
def test_blocked_words(text, word, hit):
    assert has_blocked(text, [word]) is hit


def test_blocked_words_in_names():
    assert has_blocked("big_ass_99", ["ass"], name=True)
    assert not has_blocked("class_99", ["ass"], name=True)


def ig(x):
    return f"https://www.instagram.com/reel/{x}/"


def test_a_link_goes_to_the_post_whose_title_is_on_it():
    links = [(ig("NEW2"), "My second clip #fyp"), (ig("NEW1"), "The first clip #fyp")]
    got = stats.match_links([("15:00", "b", True, "The first clip"), ("14:00", "a", False, "My second clip")], links, set())
    assert dict(got) == {"b": ig("NEW1"), "a": ig("NEW2")}


def test_an_unconfirmed_post_is_never_given_a_guess():
    links = [(ig("NEW2"), ""), (ig("NEW1"), "")]
    got = stats.match_links([("15:00", "c", True, "c"), ("14:00", "b", False, "b"), ("13:00", "a", True, "a")], links, set())
    assert got == [("c", ig("NEW2"))]


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "WORK_DIR", tmp_path)

    def put(name, days):
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * 10)
        os.utime(f, (time.time() - days * 86400,) * 2)
        return f
    return put


def test_clean_up_only_takes_what_is_old_and_its_own(work):
    gone = [work("still-a-1.png", 5), work("thumbs/dead-reel-1.jpg", 3), work("vods/twitch-1.m4a", 30),
            work("keyed/dead-abc.mp4", 5), work("review-1-ab.mp4", 5)]
    kept = [work("still-b-1.png", 0), work("thumbs/live-reel-1.jpg", 3), work("vods/twitch-2.m4a", 5),
            work("keyed/live-abc.mp4", 400), work("look-sample.mp4", 400), work("something else.mp4", 400)]
    job = work("job-123/x.mp4", 9).parent
    os.utime(job, (time.time() - 9 * 86400,) * 2)
    assert cleanup.run({"live"}) == 60
    assert not any(f.exists() for f in gone) and not job.exists()
    assert all(f.exists() for f in kept)


def test_own_gemini_key_first_then_the_free_ai(monkeypatch):
    asked = []
    monkeypatch.setattr(ai_text, "own_key", lambda: "k")
    monkeypatch.setattr(ai_text, "_gemini", lambda *a: asked.append("own") or "{}")
    monkeypatch.setattr(ai_text, "_ask_free", lambda *a: asked.append("free") or ("{}", "free"))
    assert ai_text._ask("x") == ("{}", "Gemini") and asked == ["own"]

    def broken(*a):
        raise RuntimeError("Google didn't accept the Gemini key")
    monkeypatch.setattr(ai_text, "_gemini", broken)
    assert ai_text._ask("x")[1] == "free"
    monkeypatch.setattr(ai_text, "_ask_free", broken)
    with pytest.raises(RuntimeError, match="Google didn't accept"):
        ai_text._ask("x")


def test_free_ai_that_wants_a_key_is_not_asked_over_and_over(monkeypatch):
    import urllib.error
    n = []

    def refuse(req, timeout=0):
        n.append(1)
        raise urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)
    monkeypatch.setattr(ai_text, "own_key", lambda: "")
    monkeypatch.setattr(ai_text.urllib.request, "urlopen", refuse)
    monkeypatch.setitem(ai_text._free, "off_until", 0.0)
    monkeypatch.setitem(ai_text._free, "why", "")
    monkeypatch.setattr(ai_text.time, "sleep", lambda s: None)
    p = {"title": "A clip", "name": "a clip", "source": "x.mp4", "transcript": {}}
    res, who = ai_text.write(p)
    assert who == "" and res["title"] and len(n) == 1
    ai_text.write(p)
    assert len(n) == 1 and "key" in ai_text.service()["problem"]


def test_a_longer_piece_of_a_stream_is_a_new_file(monkeypatch, tmp_path):
    names = []

    class Ydl:
        def __init__(self, opts, *a):
            self.out = opts["outtmpl"].replace("%(ext)s", "mp4")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=True):
            names.append(self.out)
            open(self.out, "w").close()
            return {}

        def prepare_filename(self, info):
            return self.out
    pytest.importorskip("yt_dlp")
    monkeypatch.setattr(importer, "_ydl", Ydl)
    monkeypatch.setattr(importer, "clips_dir", lambda s: tmp_path)
    it = {"key": "a", "channel": "me", "name": "Same title", "start": 60.0, "end": 90.0, "vod_id": "1", "url": "u"}
    for x in (it, dict(it, end=100.0), dict(it, vod_id="2")):
        importer.fetch_vod_section(x, {})
    assert len(set(names)) == 3


def test_file_names_windows_can_write():
    assert util.safe_filename("CON") == "_CON"
    assert util.safe_filename("what?! / no...") == "what no"
