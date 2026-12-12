"""Everything needed to review one past stream: the best moments, where the laughter is, and which
TTS messages got the biggest laugh. Built from the stream's saved scan (its sound and chat replay),
so the video itself is never downloaded for this."""
import logging
import os

import numpy as np

from . import importer

log = logging.getLogger(__name__)

LEAD, TAIL = 3.0, 17.0          # a clip of a TTS message: from just before it to after the reaction


def spoken_log_path():
    from .tts import chat_tts
    return os.path.join(chat_tts.DATA_DIR, "spoken_log.jsonl")


def tts_messages(vod, scan):
    """Messages TTS read out during this stream, as [(t_in_stream, name, text, source)]. Uses the Chat TTS
    log when it covers the stream; otherwise chat messages starting with a TTS command; otherwise none."""
    created = float(vod.get("created") or 0)
    dur = float(vod.get("duration") or scan.duration or 0)
    out = []
    if created:
        try:
            from .tts.experimental import read_spoken_log
            for t, name, text, _c in read_spoken_log(spoken_log_path(), created, created + dur + 60):
                out.append((float(t) - created, name or "viewer", text, "tts"))
        except Exception as e:
            log.info("spoken log: %s", e)
    if out:
        return out
    cmds = ("!tts", "!say", "!voice", "!speak")
    for t, text in scan.chat:
        low = text.strip().lower()
        if low.startswith(cmds):
            body = text.strip().split(" ", 1)[1] if " " in text.strip() else ""
            if body:
                out.append((float(t), "chat", body, "chat"))
    return out


def _laugh_curve(sig):
    s = sig.s
    laugh = s.get("laugh", np.zeros(sig.n))
    fun = s.get("chat_funny", np.zeros(sig.n))
    return np.clip(np.maximum(laugh, 0.6 * fun), 0, 1), laugh, fun


def _peaks(t, y, n, gap):
    order = np.argsort(-y)
    took = []
    for i in order:
        if y[i] <= 0.05:
            break
        if all(abs(t[i] - t[j]) >= gap for j in took):
            took.append(i)
        if len(took) >= n:
            break
    return took


def _item(vod, start, end, title, why, score, extra=None):
    key = f"vodmoment:{vod['id']}:{int(start // 20)}"
    d = {"kind": "vodmoment", "key": key, "vod_id": vod["id"], "url": vod["url"], "channel": vod["channel"],
         "start": max(0.0, float(start)), "end": float(end), "name": vod["title"][:40],
         "title": title, "why": why, "score": float(score), "created": vod.get("created", 0), "views": 0}
    d.update(extra or {})
    return d


def find_laughs(r, threshold=0.25, gap=30.0, count=10, before=12.0, after=10.0, source="both"):
    """The biggest laughs: peaks of the laughter curve above threshold, at least gap seconds apart.
    source: "both" (laughing heard, or chat laughing), "voice" (heard only) or "chat" (chat only)."""
    t = r["t"]
    y = {"voice": r["laugh"], "chat": r["fun"]}.get(source, r["curve"])
    out = []
    for i in _peaks(t, y, count, gap):
        if y[i] < threshold:
            break
        pk = float(t[i])
        # how long it lasted: time around the peak above half its height
        half = y[i] / 2
        a = i
        while a > 0 and y[a - 1] >= half:
            a -= 1
        b = i
        while b < len(y) - 1 and y[b + 1] >= half:
            b += 1
        span = float(t[b] - t[a]) + 0.5
        kind = "laughing" if r["laugh"][i] >= r["fun"][i] else "chat laughing"
        out.append(_item(r["vod"], pk - before, pk + after, f"{r['vod']['title'][:40]} {stamp(pk)}", kind,
                         float(y[i]), {"peak": pk, "span": span}))
    return out


def rank_tts(r, window=12.0, count=10, query="", threshold=0.05):
    """TTS messages ranked by the biggest laugh within window seconds after each was read out."""
    BIN = r["bin"]
    curve = r["curve"]
    q = query.strip().lower()
    scored = []
    for tm, name, text in r["messages"]:
        if q and q not in text.lower() and q not in str(name).lower():
            continue
        a, b = int((tm + 0.5) / BIN), int((tm + window) / BIN)
        if a >= len(curve):
            continue
        scored.append((float(curve[a:max(a + 1, b)].max()), tm, name, text))
    scored.sort(key=lambda x: -x[0])
    out = []
    for sc, tm, name, text in scored:
        if sc < threshold:
            break
        if any(abs(tm - x["msg_t"]) < 15 for x in out):
            continue
        out.append(_item(r["vod"], tm - LEAD, tm + TAIL, text[:40], f"{name}: {text}", sc,
                         {"msg_t": tm, "msg_name": name, "msg_text": text,
                          "key": f"vodtts:{r['vod']['id']}:{int(tm)}"}))
        if len(out) >= count:
            break
    return out


def analyse(vod, progress=None, cancel=None, count=10, length="short", topic=""):
    from .moments import analysis as A
    p = progress or (lambda f, m: None)
    scan = importer.scan_vod(vod, lambda f, m: p(0.9 * (f or 0), m), cancel)
    p(0.92, "Working out the funniest bits…")
    sig = A.Signals(scan)
    curve, laugh, fun = _laugh_curve(sig)
    best = importer.vod_moments(vod, count=count, length=length, topic=topic, skip_got=False,
                                progress=lambda f, m: p(0.92 + 0.06 * (f or 0), m), cancel=cancel)
    msgs = tts_messages(vod, scan)
    r = {"vod": vod, "t": sig.t, "curve": curve, "laugh": laugh, "fun": fun, "bin": A.BIN, "best": best,
         "messages": [(m[0], m[1], m[2]) for m in msgs], "chat": scan.chat,
         "tts_source": (msgs[0][3] if msgs else ""), "duration": float(scan.duration)}
    r["laughs"] = find_laughs(r, count=count)
    r["tts"] = rank_tts(r, count=count)
    p(1.0, "Done")
    return r


def around(review, t0, span=30.0):
    """Messages within span seconds of t0: TTS ones marked, then chat. [(t, who, text, is_tts)]"""
    out = [(t, n, x, True) for t, n, x in review["messages"] if abs(t - t0) <= span]
    out += [(t, "", x, False) for t, x in review["chat"] if abs(t - t0) <= span]
    return sorted(out)


def stamp(t):
    t = max(0, int(t))
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def preview_join(files, out):
    """Quick join of downloaded moments for watching them in a row (copied, not re-encoded)."""
    from . import ffmpeg_tools
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{str(f).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'\n"
                           for f in files), encoding="utf-8")
    res = ffmpeg_tools.run([ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "concat",
                            "-safe", "0", "-i", str(lst), "-c", "copy", str(out)], timeout=300)
    if res.returncode != 0 or not out.exists():
        res = ffmpeg_tools.run([ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "concat",
                                "-safe", "0", "-i", str(lst), "-vf", "scale=854:480,fps=30", "-c:v", "libx264",
                                "-preset", "ultrafast", "-crf", "30", "-c:a", "aac", str(out)], timeout=900)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip()[-300:])
    return out
