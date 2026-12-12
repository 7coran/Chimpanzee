"""Stats parsers against saved sample pages (built from the sites' current page structures), plus storage,
totals and A/B filling. The live sites aren't reachable from the test machine."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("REELSTUDIO_HOME", tempfile.mkdtemp())

from reelstudio import stats as S  # noqa: E402

D = os.path.join(os.path.dirname(__file__), "samples")
rd = lambda n: open(os.path.join(D, n), encoding="utf-8").read()


def test_numbers():
    assert S.num("1,234") == 1234 and S.num("1.2K") == 1200 and S.num("3,4 k") == 3400
    assert S.num("2M") == 2000000 and S.num("12 345") == 12345 and S.num("1.234") == 1234 and S.num("abc") is None
    assert S.pct("78,4%") == 78.4 and S.short(48213) == "48.2K" and S.short(999) == "999"


def test_links():
    assert S.video_id("youtube", "https://youtube.com/shorts/dQw4w9WgXcQ?feature=share") == "dQw4w9WgXcQ"
    assert S.video_id("tiktok", "https://www.tiktok.com/@me/video/7300000000000000001") == "7300000000000000001"
    assert S.video_id("instagram", "https://www.instagram.com/reel/Cabc_12/") == "Cabc_12"
    assert S.video_id("facebook", "https://www.facebook.com/reel/1234567") == "1234567"
    assert S.public_url("youtube", "https://youtube.com/shorts/dQw4w9WgXcQ").endswith("watch?v=dQw4w9WgXcQ")
    assert "studio.youtube.com/video/dQw4w9WgXcQ" in S.creator_url("youtube", "https://youtu.be/dQw4w9WgXcQ")


def test_youtube():
    r = S.parse("youtube", rd("youtube_watch.html"))
    assert r == {"views": 48213, "likes": 1934, "comments": 87}, r
    r = S.parse("youtube", rd("youtube_shorts_old.html"))
    assert r["views"] == 1048576 and r["likes"] == 12000 and r["comments"] == 1200, r
    r = S.parse("youtube", "", rd("youtube_studio.txt"))
    assert r["watched"] == 78.4 and r["hook"] == 71.2 and r["views"] == 48213, r


def test_tiktok():
    assert S.parse("tiktok", rd("tiktok_video.html")) == {"views": 90321, "likes": 5120, "comments": 143, "shares": 61,
                                                           "saves": 411}
    assert S.parse("tiktok", rd("tiktok_sigi.html"))["views"] == 800
    r = S.parse("tiktok", rd("tiktok_dom.html"))
    assert r["likes"] == 12400 and r["saves"] == 1002, r
    r = S.parse("tiktok", rd("tiktok_video.html"), rd("tiktok_studio.txt"))
    assert r["watched"] == 23.5 and r["views"] == 90321, r


def test_instagram_facebook():
    r = S.parse("instagram", rd("instagram_reel.html"))
    assert r == {"views": 40211, "likes": 2301, "comments": 48, "shares": 17}, r
    r = S.parse("instagram", rd("instagram_public.html"))
    assert r == {"likes": 1500, "comments": 12}, r
    r = S.parse("instagram", "", rd("instagram_insights.txt"))
    assert r["hook"] == 61.5 and r["saves"] == 77, r
    r = S.parse("facebook", rd("facebook_reel.html"))
    assert r == {"views": 8812, "likes": 402, "comments": 19, "shares": 7}, r
    assert S.parse("facebook", "", rd("facebook_text.txt"))["views"] == 3400


def test_broken_pages():
    for p in S.PARSERS:
        assert S.parse(p, "<html>nothing here</html>") == {}
        assert S.parse(p, '<script>var ytInitialData = {"broken": </script>') == {}
    got, err = S.read_post("youtube", "")
    assert got == {} and err == "no link"


def test_record_and_summary():
    d = {"posts": {}}
    info = {"platform": "youtube", "account": "a", "url": "u"}
    S.record(d, "youtube:x", info, {"views": 10, "likes": 1}, "", now=1000)
    S.record(d, "youtube:x", info, {"views": 10, "likes": 1}, "", now=1100)      # same, < 1 h: no new row
    S.record(d, "youtube:x", info, {"views": 50, "hook": 70.0}, "", now=1200)
    e = d["posts"]["youtube:x"]
    assert len(e["history"]) == 2 and e["last"] == {"views": 50, "likes": 1, "hook": 70.0}
    S.record(d, "youtube:x", info, {}, "couldn't read", now=1300)                # a failed check keeps the numbers
    assert e["last"]["views"] == 50 and e["error"]
    e2 = {"last": {"views": 150, "likes": 9, "hook": 50.0}, "last_time": 5}
    s = S.summary([e, e2])
    assert s["views"] == 200 and s["likes"] == 10 and s["hook"] == 55.0 and s["when"] == 1200, s
    assert S.due({"last_run": 0}) and not S.due({"last_run": 9e18})
