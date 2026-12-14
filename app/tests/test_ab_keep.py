"""A/B versions keep the clip whole and its frames as picked; titles; catching a new post's link.
Run: python -m pytest app/tests"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("REELSTUDIO_HOME", tempfile.mkdtemp())

from reelstudio import ab, ai_text, edit, sticky, stats  # noqa: E402
from reelstudio.upload import platforms as up  # noqa: E402


def clip(layout="split_top", ratio=0.4):
    words = [{"w": w, "s": s, "e": s + 0.4} for w, s in (("okay", 2.0), ("watch", 3.0), ("this", 6.5), ("no", 9.0))]
    return {"id": "c1", "name": "clip", "title": "He fell off the map", "info": {"duration": 14.0, "width": 1920,
                                                                                "height": 1080},
            "trim": [0, None], "transcript": {"words": words},
            "layout": {"type": layout, "ratio": ratio, "face_box": [0, 0, 400, 300], "game_box": [0, 0, 1920, 1080],
                       "game_mode": "crop"}}


def look(**kw):
    return {"platform": "tiktok", "sticky": dict(sticky.DEFAULT, enabled=True, **kw)}


def test_keep_drops_cuts_speed_and_frame_changes():
    acc = look(tight="on", cut_pauses="0.7", max_len=5, speed="1.2", ratio="0.33", game_mode="fit_blur",
               zoom="punch", style_id="karaoke", progress=True, hook="title", cold_open="auto")
    p = clip()
    full = sticky.changes_for(acc, p)
    assert full.get("edit.tight") and full.get("edit.cut_pauses") and full.get("trim") and full.get("layout.ratio")
    kept = sticky.changes_for(acc, p, keep=True)
    for k in ("edit.tight", "edit.cut_pauses", "edit.pause", "edit.speed", "trim", "layout.ratio",
              "layout.game_mode", "edit.zoom"):
        assert k not in kept, k
    assert kept["style_id"] == "karaoke" and kept["edit.progress"] is True
    assert kept["edit.hook_text"] == "He fell off the map"          # title on screen is fine


def test_keep_plays_the_whole_clip():
    acc = look(tight="on", cut_pauses="0.7", max_len=5, cold_open="off")
    p = clip()
    vp = ab.apply(p, sticky.changes_for(acc, p, keep=True))
    assert edit.segments(vp) == [(0.0, 14.0)]
    cut = ab.apply(p, sticky.changes_for(acc, p))
    assert edit.duration(edit.segments(cut)) < 14.0


def test_preview_at_the_start_keeps_the_whole_clip_after_it():
    p = clip()
    vp = ab.apply(p, {"edit.cold_open": [6.0, 8.0]})
    segs = edit.segments(vp)
    assert segs[0] == (6.0, 8.0) and segs[1] == (0.0, 14.0)


def test_swap_top_and_bottom_keeps_the_frames():
    p = clip("split_top")
    kept = sticky.changes_for(look(layout="split_bottom", ratio="0.5"), p, keep=True)
    assert kept["layout.type"] == "split_bottom" and "layout.ratio" not in kept
    vp = ab.apply(p, kept)
    assert vp["layout"]["face_box"] == p["layout"]["face_box"] and vp["layout"]["game_box"] == p["layout"]["game_box"]
    # a hand-set layout is still swapped (its frames stay as picked)
    p2 = dict(clip("split_top"), layout_locked=True)
    assert sticky.changes_for(look(layout="split_bottom"), p2, keep=True)["layout.type"] == "split_bottom"
    # a face bubble would change the frames: left as it is
    assert "layout.type" not in sticky.changes_for(look(layout="face_bubble"), clip(), keep=True)


def test_quick_tests_never_cut():
    p = clip()
    t = ab.make_test(p, "max_retention", [], hook_text="x")
    b = t["variants"][1]["changes"]
    assert not any(k in b for k in sticky.CUTS_CLIP)
    lay = ab.make_test(p, "layout", [])["variants"][1]["changes"]
    assert lay == {"layout.type": "split_bottom"}
    assert "dead_air" not in ab.QUICK_ORDER


def test_titles_fall_back_and_differ(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("offline")
    monkeypatch.setattr(ai_text, "_ask", boom)
    monkeypatch.setattr("time.sleep", lambda s: None)
    got, who = ai_text.title_variants(clip(), "He fell off the map", 3)
    assert len(got) == 3 and who == "" and len(set(got)) == 3 and "He fell off the map" not in got
    monkeypatch.setattr(ai_text, "_ask", lambda *a, **k: ('{"titles": ["He fell off the map!", "Gone. Just gone.", '
                                                          '"How did he even fall off?"]}', "Gemini"))
    got, who = ai_text.title_variants(clip(), "He fell off the map", 2)
    assert got == ["Gone. Just gone.", "How did he even fall off?"] and who == "Gemini"


def test_new_post_ids():
    assert up.ids_in("tiktok", '{"data":{"item_id":"7400000000000000123"}}') == ["7400000000000000123"]
    assert up.ids_in("instagram", '{"media":{"code":"DAbc_12xyz"}}') == ["DAbc_12xyz"]
    assert up.ids_in("facebook", '{"video_id":"1234567890123"}') == ["1234567890123"]
    assert up.newest("tiktok", ["7300000000000000001", "7400000000000000123"]) == "7400000000000000123"
    assert up.ig_order("DAbc") > up.ig_order("CAbc")
    assert up.post_url("tiktok", "74001", "me") == "https://www.tiktok.com/@me/video/74001"
    assert up.tiktok_user(['<a href="https://www.tiktok.com/@cool.name/video/1">']) == "cool.name"
    for pl, vid in (("tiktok", "7400000000000000123"), ("instagram", "DAbc_12xyz"), ("facebook", "1234567890123")):
        assert stats.video_id(pl, up.post_url(pl, vid, "me")) == vid


def test_match_links_newest_first_skipping_known():
    links = ["https://www.instagram.com/reel/NEW2/", "https://www.instagram.com/reel/NEW1/",
             "https://www.instagram.com/reel/OLD/"]
    taken = {stats.post_key("instagram", "https://www.instagram.com/reel/NEW2/")}
    got = stats.match_links([("2026-12-14 15:00", "b"), ("2026-12-14 14:00", "a")], links, taken)
    assert got == [("b", links[1]), ("a", links[2])]


# ------------------------------------------------------------------ checks
from reelstudio import abcheck  # noqa: E402


def test_version_check_passes_a_kept_version_and_catches_a_cut_one():
    p = clip()
    ch = sticky.changes_for(look(style_id="karaoke", layout="split_bottom", cold_open="auto"), p, keep=True)
    ch["edit.cold_open"] = [6.0, 8.0]
    vp = ab.apply(p, ch)
    fake = lambda v: {"duration": 16.0, "width": 1080, "height": 1920, "has_audio": True}
    got = {c["what"]: c for c in abcheck.version(p, vp, ch, "x.mp4", probe=fake)}
    assert all(c["ok"] for c in got.values()), got
    assert "preview" in got["Whole clip"]["detail"] and "swapped" in got["Frames"]["detail"]
    cut = sticky.changes_for(look(tight="on", cut_pauses="0.7", speed="1.2", ratio="0.33"), p)
    bad = {c["what"]: c for c in abcheck.version(p, ab.apply(p, cut), cut, "x.mp4", probe=fake)}
    assert bad["Whole clip"]["ok"] is False and bad["Speed"]["ok"] is False and bad["Frames"]["ok"] is False
    assert bad["File"]["ok"] is False                      # 16 s file for a shorter, faster reel
    assert abcheck.summary(list(bad.values()))[0] == "warn"


def test_look_check_spots_a_setting_that_didnt_go_in():
    p = clip()
    assert abcheck.version(p, p, {"style_id": "karaoke"})[-1]["ok"] is False


def test_post_check_reads_youtube_and_tiktok_pages():
    yt = ('<title>He fell off the map - YouTube</title>"playabilityStatus":{"status":"OK"} "isUnlisted":false '
          '"lengthSeconds":"14"')
    got = {c["what"]: c["ok"] for c in abcheck.post("youtube", yt, "", "He fell off the map", 14.2)}
    assert got == {"Public": True, "Title": True, "Length": True}
    priv = '"playabilityStatus":{"status":"LOGIN_REQUIRED"} This video is private'
    assert abcheck.post("youtube", priv, "", "He fell off the map")[0]["ok"] is False
    tt = '{"desc":"Gone. Just gone. #x","privateItem":true,"video":{"height":1920,"duration":9}}'
    got = {c["what"]: c["ok"] for c in abcheck.post("tiktok", tt, "", "Gone. Just gone.", 14)}
    assert got == {"Public": False, "Title": True, "Length": False}
    assert abcheck.post("instagram", "<html></html>", "", "x")[0]["ok"] is None
