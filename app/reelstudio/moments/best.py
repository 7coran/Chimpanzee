"""Find the best, the finishing steps: clip length choice, "moments about X", cut points on line boundaries,
chat and streamer "clip it" requests, a 0-99 score made of parts (hook, payoff, chat, audio), and no overlaps.

Works on the moments find_moments() makes. Everything here is plain arithmetic on data the scan and the judge
already have (signals, chat, the moment's timed words), so it runs offline and instantly; the AI only adds its
own hook/payoff ratings when it answered."""
import bisect
import re

import numpy as np

from . import analysis as A
from . import chat as chatmod

LENGTHS = {
    "short": {"label": "15-30 s", "min": 15.0, "max": 30.0, "target": 24.0},
    "medium": {"label": "30-60 s", "min": 30.0, "max": 60.0, "target": 42.0},
    "long": {"label": "1-3 min", "min": 60.0, "max": 180.0, "target": 90.0},
}
PARTS = ("hook", "payoff", "chat", "audio")
PART_W = {"hook": 0.25, "payoff": 0.3, "chat": 0.2, "audio": 0.25}
AUDIO_KEYS = ("laugh", "scream", "jump", "loud", "boom", "cheer")
CHAT_KEYS = ("chat", "chat_funny", "chat_hype")
ASK_RX = re.compile(r"\bclip (it|that|this)\b", re.I)
STOP = set("the a an and or of to in on at for with about from that this those these is are was were be it its "
           "my me i you your we our they them their moment moments clip clips when where what who how any some "
           "find show".split())


def length_spec(length):
    """'short' / 'medium' / 'long' or a number of seconds -> {min, max, target}."""
    if isinstance(length, str) and length in LENGTHS:
        return dict(LENGTHS[length], key=length)
    try:
        n = float(length)
    except (TypeError, ValueError):
        return dict(LENGTHS["short"], key="short")
    n = max(8.0, min(180.0, n))
    return {"label": f"{int(n)} s", "min": max(8.0, n * 0.6), "max": min(180.0, n * 1.5), "target": n, "key": str(int(n))}


# ------------------------------------------------------------------------------------------ extra signals
def clip_requests(sig):
    """0..1 per bin: chat typing "clip"/"clip it" (two in 8 s counts, four is full)."""
    return np.clip((np.asarray(sig.chat_clip, float) - 1.0) / 3.0, 0, 1)


def topic_words(topic):
    words = [w for w in re.findall(r"[a-z0-9']{3,}", (topic or "").lower()) if w not in STOP]
    return list(dict.fromkeys(words))


def _hits(text, words):
    t = (text or "").lower()
    return [w for w in words if re.search(r"\b" + re.escape(w), t)]


def topic_curve(scan, sig, topic):
    """0..1 per bin: how much chat talks about the topic around then (chat lags, so it's shifted like the rest)."""
    words = topic_words(topic)
    if not words or not scan.chat:
        return np.zeros(sig.n)
    hit = np.zeros(sig.n)
    for t, text in scan.chat:
        if _hits(text, words):
            hit[min(sig.n - 1, max(0, int(t / A.BIN)))] += 1
    w = int(20 / A.BIN)
    c = A._movavg(hit, w) * w
    c = A._shift(c, 6.0 / A.BIN)
    top = float(c.max())
    return np.clip(c / max(2.0, top), 0, 1)


def fights(sig, a, b):
    """How many separate gunfire/explosion bursts there are between bins a and b (a cheap game-event cue)."""
    x = sig.s.get("boom")
    if x is None or b <= a:
        return 0
    on = x[a:b] > 0.5
    return int(np.count_nonzero(on[1:] & ~on[:-1]) + (1 if len(on) and on[0] else 0))


def chat_asks(scan, start, end):
    """How many chat messages asked for a clip during the moment (plus 12 s after - chat is late)."""
    if not scan.chat:
        return 0
    ts = [c[0] for c in scan.chat]
    i, j = bisect.bisect_left(ts, start), bisect.bisect_right(ts, end + 12)
    return sum(1 for _, x in scan.chat[i:j] if chatmod.classify(x)[2])


# ------------------------------------------------------------------------------------------ steps
def prepare(scan, sig, score, moments):
    """Signal parts for each fresh moment (before words and AI): hook, payoff, chat, audio, plus clip requests
    and fight bursts as reasons. `score` is the combined curve the moments were picked from."""
    ask = clip_requests(sig)
    for m in moments:
        m.setdefault("k0", f"{int(round(float(m['start'])))}-{int(round(float(m['end'])))}")
        m.setdefault("start0", float(m["start"]))
        a, b = int(float(m["start"]) / A.BIN), max(int(float(m["start"]) / A.BIN) + 1, int(np.ceil(float(m["end"]) / A.BIN)))
        b2 = min(sig.n, b + int(10 / A.BIN))                       # reactions land a little after
        peak = max(1e-6, float(m.get("score") or 0))
        early = float(score[a:min(b, a + int(4 / A.BIN))].max()) if b > a else 0.0
        audio = max([float(sig.s[k][a:b].max()) for k in AUDIO_KEYS if k in sig.s and b > a] or [0.0])
        chat = max([float(sig.s[k][a:b2].max()) for k in CHAT_KEYS if b2 > a] + [float(ask[a:b2].max()) if b2 > a else 0.0])
        n_ask = chat_asks(scan, float(m["start"]), float(m["end"]))
        n_fight = fights(sig, a, b)
        if n_fight >= 3:
            audio = min(1.0, audio + 0.1 * (n_fight - 2))
        sp = getattr(sig, "speech", None)          # talking straight away is a hook too (the setup starts at once)
        talk = float(np.mean(sp[a:min(b, a + int(4 / A.BIN))])) if sp is not None and b > a else 0.0
        hook = 0.6 * min(1.0, early / peak) + 0.4 * min(1.0, talk * 2)
        m["sig_parts"] = {"hook": round(hook, 3), "audio": round(audio, 3), "chat": round(chat, 3)}
        m["has_chat"] = bool(scan.chat)
        rs = [r for r in m.get("reasons", []) if r.get("k") not in ("ask", "fight")]
        if n_ask >= 2:
            rs.append({"k": "ask", "v": 1.0, "label": f"Chat asked to clip it ({n_ask}×)", "w": 0.9})
        if n_fight >= 3:
            rs.append({"k": "fight", "v": 1.0, "label": f"Fight: {n_fight} gunfire/explosion bursts", "w": 0.5})
        m["reasons"] = sorted(rs, key=lambda r: -r["w"])
    return moments


def snap(m, spec):
    """Moves the cut points to where lines start and end (needs m['segs'], the timed words around the moment):
    start at the beginning of the line that's running (so the setup is in), end after the line that's running
    (so the payoff lands), and if the streamer said "clip it/that", end just before they said it."""
    segs = m.get("segs") or []
    st, en = float(m["start"]), float(m["end"])
    peak = float(m.get("peak", (st + en) / 2))
    lo, hi, tgt = spec["min"], spec["max"], spec["target"]
    asked = None
    for a, b, text in segs:
        if ASK_RX.search(text or "") and a > st + lo * 0.5 and a < en + 6:
            asked = a
            break
    if asked is not None:
        en = asked + 0.3
        m["asked"] = True
    if segs:
        for a, b, _t in segs:                  # the line running at the start: start where it starts
            if a < st < b and st - a <= 6:
                st = a - 0.2
                break
        if asked is None:
            for a, b, _t in segs:              # the line running at the end: let it finish
                if a < en < b and b - en <= 6:
                    en = b + 0.4
                    break
    en = max(en, min(peak + 2.5, st + hi))
    if en - st > hi:                           # too long: keep the end, move the start to a line start
        cut = en - hi
        later = [a for a, _b, _t in segs if cut <= a <= peak - 1]
        st = (min(later) - 0.2) if later else cut
    if en - st < lo:                           # too short: grow back to the target, more before than after
        need = min(tgt, lo + 2) - (en - st)
        st -= need * 0.6
        en += need * 0.4
    st = max(0.0, st)
    m["start"], m["end"] = round(st, 2), round(max(st + 1, en), 2)
    m["snapped"] = bool(segs)
    if segs:
        m["text"] = " ".join(t for a, b, t in segs if b > st + 0.3 and a < en - 0.3)
    return m


def topic_fit(m, topic, chat_lines=()):
    """0..1: how much the moment's words and chat match the topic (AI's view wins when there is one)."""
    words = topic_words(topic)
    if not words:
        return None
    said = len(_hits(m.get("text") or "", words))
    typed = len(_hits(" ".join(chat_lines), words))
    own = min(1.0, (said + 0.5 * typed) / max(1, min(2, len(words))))
    return round(0.5 * own + 0.5 * float(m["ai_fit"]), 3) if "ai_fit" in m else round(own, 3)


def finalize(moments, topic=""):
    """Parts (0..1) and a 0-99 score for every moment; m['final'] (0..1) is the ranking value."""
    top = max([A.total_score(m) for m in moments] or [1.0]) or 1.0
    for m in moments:
        sp = m.get("sig_parts") or {}
        pay = A.total_score(m) / top
        hook = float(sp.get("hook", 0.5))
        if m.get("asked"):
            pay = min(1.0, pay + 0.25)
        if "ai_hook" in m:
            hook = 0.5 * hook + 0.5 * float(m["ai_hook"])
        if "ai_payoff" in m:
            pay = 0.4 * pay + 0.6 * float(m["ai_payoff"])
        parts = {"hook": hook, "payoff": pay, "chat": float(sp.get("chat", 0)), "audio": float(sp.get("audio", 0))}
        use = [k for k in PARTS if k != "chat" or m.get("has_chat", True)]
        base = sum(PART_W[k] * parts[k] for k in use) / sum(PART_W[k] for k in use)
        f = 0.5 * base + 0.5 * float(m["ai"]) if "ai" in m else base * 0.9
        fit = m.get("fit")
        if fit is not None:
            f *= 0.3 + 0.7 * float(fit)
        m["parts"] = {k: int(round(99 * max(0.0, min(1.0, v)))) for k, v in parts.items()}
        m["final"] = round(max(0.0, min(1.0, f)), 4)
        m["score99"] = int(round(99 * m["final"]))
    moments.sort(key=lambda m: -m["final"])
    return moments


def dedupe(moments, max_share=0.3):
    """Best first in, then drops any later one that shares more than `max_share` of the shorter one's time."""
    out = []
    for m in moments:
        st, en = float(m["start"]), float(m["end"])
        ok = True
        for o in out:
            inter = min(en, float(o["end"])) - max(st, float(o["start"]))
            if inter > max_share * min(en - st, float(o["end"]) - float(o["start"])):
                ok = False
                break
        if ok:
            out.append(m)
    return out


def parts_text(parts):
    return " · ".join(f"{k.capitalize()} {parts[k]}" for k in PARTS if k in parts)
