"""Chat read out by a text-to-speech app.

On streams with a chat TTS app, a lot of what's said in a clip is viewers' messages
read out in synthetic voices. Speech engines write those down as if the streamer said
them, and TTS voices often mispronounce things, so the words come out wrong.

The real messages are in the Twitch chat replay. This finds each message that was read
out (matching the transcript against chat around that time), swaps in the exact text
the viewer typed, and gives it to that viewer as a "chat" speaker so it's shown as a
chat message, in their Twitch colour, instead of as the streamer talking."""
import difflib
import re

from .util import log

PALETTE = ["#FF7F50", "#1E90FF", "#9ACD32", "#FF69B4", "#DAA520", "#00FF7F", "#B22222", "#5F9EA0", "#D2691E",
           "#8A2BE2", "#2E8B57", "#FF4500"]
_tok = re.compile(r"[\w']+", re.UNICODE)
URL = re.compile(r"https?://\S+|www\.\S+", re.I)


def norm_tokens(text):
    return [t.lower().strip("'") for t in _tok.findall(URL.sub(" ", text or "")) if t.strip("'")]


def readable(text):
    """What a TTS app would actually say: no commands, no links, no emote spam."""
    t = (text or "").strip()
    if not t or t.startswith("!"):
        return ""
    return URL.sub("", t).strip()


def _sim(a, b):
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def match(words, msgs, max_delay=45.0, min_ratio=0.62):
    """words: transcript [{w, s, e, ...}] (clip time). msgs: [(t, user, text, colour)] (clip
    time, t = when it appeared in chat). Returns [(i0, i1, msg)] word spans read out by TTS."""
    toks = [(norm_tokens(w.get("w", "")) or [""])[0] for w in words]
    spans, used_until = [], -1
    for t, user, text, colour in sorted(msgs):
        say = readable(text)
        mt = norm_tokens(say)
        if not mt:
            continue
        n = len(mt)
        if n == 1:
            # one-word messages ("hi", "W") only count when the word stands on its own,
            # away from other talking, so the streamer saying "hi" isn't taken as chat
            for i in range(max(used_until + 1, 0), len(words)):
                ws = words[i]["s"]
                if ws < t - 1.5:
                    continue
                if ws > t + max_delay:
                    break
                gap_before = ws - words[i - 1]["e"] if i else 9
                gap_after = words[i + 1]["s"] - words[i]["e"] if i + 1 < len(words) else 9
                if toks[i] == mt[0] and gap_before > 0.6 and gap_after > 0.6:
                    spans.append((i, i + 1, (t, user, say, colour)))
                    used_until = i
                    break
            continue
        best = (0.0, None)
        for i in range(max(used_until + 1, 0), len(words)):
            ws = words[i]["s"]
            if ws < t - 1.5:
                continue
            if ws > t + max_delay:
                break
            for L in range(max(1, n - 2), n + 3):
                j = i + L
                if j > len(words):
                    break
                r = _sim(toks[i:j], mt)
                if r > best[0]:
                    best = (r, (i, j))
        r, span = best
        if span and r >= min_ratio:
            spans.append((span[0], span[1], (t, user, say, colour)))
            used_until = span[1] - 1
    return spans


def apply(proj, msgs):
    """Relabel the transcript in place. Returns how many chat messages were found."""
    tr = proj.get("transcript") or {}
    words = [w for w in tr.get("words") or []]
    if not words or not msgs:
        return 0
    spans = match(words, msgs)
    if not spans:
        return 0
    speakers = dict(tr.get("speakers") or {})
    out, k = [], 0
    for i0, i1, (t, user, text, colour) in spans:
        out.extend(words[k:i0])
        s, e = words[i0]["s"], words[i1 - 1]["e"]
        sid = "C:" + (user or "chat").lower()
        if sid not in speakers:
            col = colour if re.fullmatch(r"#[0-9A-Fa-f]{6}", colour or "") else \
                PALETTE[sum(map(ord, sid)) % len(PALETTE)]
            speakers[sid] = {"name": user or "chat", "color": col, "chat": True}
        new = text.split()
        weights = [max(1, len(x)) for x in new]
        tot = float(sum(weights))
        cur = s
        for x, wgt in zip(new, weights):
            d = (e - s) * wgt / tot
            out.append({"w": x, "s": round(cur, 3), "e": round(cur + d, 3), "spk": sid, "type": "word",
                        "chat": True, "heard": " ".join(w["w"] for w in words[i0:i1]) if x == new[0] else None})
            cur += d
        k = i1
    out.extend(words[k:])
    tr["words"] = out
    tr["speakers"] = speakers
    tr["chat_lines"] = len(spans)
    proj["transcript"] = tr
    log.info("chat TTS: %d messages matched in %s", len(spans), proj.get("name"))
    return len(spans)


def fetch_for(proj, cancel=None):
    """The chat during this clip, from Twitch, or [] if it can't be found."""
    from . import importer
    tw = proj.get("twitch") or {}
    dur = float(proj["info"].get("duration") or 60)
    try:
        if tw.get("slug"):
            msgs, vid = importer.clip_chat(tw["slug"], dur, cancel)
            if vid:
                tw["vod"] = vid
            return msgs
        if tw.get("vod"):
            return importer.vod_chat(tw["vod"], float(tw.get("vod_offset") or 0), dur, cancel)
    except Exception as e:
        log.info("chat replay unavailable for %s: %s", proj.get("name"), e)
    return [] if tw else from_spoken_log(proj)


def from_spoken_log(proj):
    """No Twitch replay (a local recording, or a deleted VOD): use what Chat TTS logged as it read chat.

    A recording's file is last written when it stops, so it covers [modified - duration, modified]."""
    import os
    try:
        from .tts.chat_tts import DATA_DIR
        from .tts.experimental import read_spoken_log
        src = proj.get("source") or ""
        end = os.path.getmtime(src)
        dur = float(proj["info"].get("duration") or 60)
        rows = read_spoken_log(os.path.join(DATA_DIR, "spoken_log.jsonl"), end - dur - 5, end)
    except Exception as e:
        log.info("no TTS log for %s: %s", proj.get("name"), e)
        return []
    start = end - dur
    return [(t - start, name, text, colour) for t, name, text, colour in rows]
