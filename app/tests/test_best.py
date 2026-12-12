"""Find the best: cut points, scores, overlaps, AI reply parsing. Run: python -m pytest app/tests"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from reelstudio.moments import best as B  # noqa: E402
from reelstudio.moments import judge as J  # noqa: E402


def test_length_spec():
    assert B.length_spec("medium")["max"] == 60
    assert B.length_spec(30)["target"] == 30
    assert B.length_spec("junk")["key"] == "short"


def test_snap_lines_and_clip_it():
    spec = B.length_spec("short")
    segs = [[95.0, 101.0, "okay watch this jump"], [101.0, 108.0, "oh no no no"], [108.5, 115.0, "I'm dead"],
            [115.5, 118.0, "clip that"]]
    m = {"start": 98.0, "end": 113.0, "peak": 106.0, "segs": segs}
    B.snap(m, spec)
    assert m["start"] < 95.0 and m["start"] >= 94.0          # starts with the setup line
    assert abs(m["end"] - 115.8) < 0.01 and m.get("asked")    # ends just before "clip that"
    assert "clip that" not in m["text"]


def test_snap_lets_line_finish_and_caps_length():
    spec = B.length_spec("short")
    m = {"start": 10.0, "end": 30.0, "peak": 25.0, "segs": [[28.0, 33.0, "and that's why"]]}
    B.snap(m, spec)
    assert abs(m["end"] - 33.4) < 0.01
    m = {"start": 0.0, "end": 70.0, "peak": 60.0, "segs": [[50.0, 55.0, "a"], [55.0, 69.0, "b"]]}
    B.snap(m, spec)
    assert m["end"] - m["start"] <= 30.01


def test_finalize_and_dedupe():
    ms = [{"start": 0, "end": 30, "score": 1.0, "sig_parts": {"hook": 0.9, "audio": 0.8, "chat": 0.7}, "ai": 0.9,
           "ai_hook": 0.8, "ai_payoff": 0.9},
          {"start": 5, "end": 35, "score": 0.5, "sig_parts": {"hook": 0.2, "audio": 0.3, "chat": 0.1}},
          {"start": 100, "end": 130, "score": 0.6, "sig_parts": {"hook": 0.5, "audio": 0.5, "chat": 0.5}}]
    B.finalize(ms)
    assert ms[0]["score99"] > ms[-1]["score99"] and 0 <= ms[-1]["score99"] <= 99
    assert set(ms[0]["parts"]) == {"hook", "payoff", "chat", "audio"}
    kept = B.dedupe(ms)
    assert len(kept) == 2 and all(k["start"] != 5 for k in kept)


def test_topic():
    assert B.topic_words("the boss fight") == ["boss", "fight"]
    m = {"text": "this boss is impossible"}
    assert B.topic_fit(m, "boss fight", ["fight!!"]) > 0.5
    assert B.topic_fit({"text": "hello"}, "boss fight") == 0


def test_parse_ai_reply():
    r = J._parse('blah {"clips": [{"i": 0, "hook": 8, "payoff": 9, "standalone": 6, "fit": 3, "why": "big fail"},'
                 ' {"i": 1, "score": 5, "why": "old style"}]} trailing')
    assert 0.7 < r[0]["ai"] < 0.9 and r[0]["fit"] == 0.3 and r[1]["ai"] == 0.5
    m = {}
    J._apply(m, r[0])
    assert m["ai_hook"] == 0.8 and m["ai_why"] == "big fail"
