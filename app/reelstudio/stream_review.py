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


def analyse(vod, progress=None, cancel=None, count=10):
    from .moments import analysis as A
    p = progress or (lambda f, m: None)
    scan = importer.scan_vod(vod, lambda f, m: p(0.9 * (f or 0), m), cancel)
    p(0.92, "Working out the funniest bits…")
    sig = A.Signals(scan)
    curve, laugh, fun = _laugh_curve(sig)
    t = sig.t
    best = importer.vod_moments(vod, count=count, length=30, skip_got=False)

    def item(start, end, title, why, score, extra=None):
        key = f"vodmoment:{vod['id']}:{int(start // 20)}"
        d = {"kind": "vodmoment", "key": key, "vod_id": vod["id"], "url": vod["url"], "channel": vod["channel"],
             "start": max(0.0, float(start)), "end": float(end), "name": vod["title"][:40],
             "title": title, "why": why, "score": float(score), "created": vod.get("created", 0), "views": 0}
        d.update(extra or {})
        return d

    laughs = []
    for i in _peaks(t, curve, count, 30.0):
        pk = float(t[i])
        laughs.append(item(pk - 12, pk + 10, f"{vod['title'][:40]} {stamp(pk)}",
                           "laughing" if laugh[i] >= fun[i] else "chat laughing", curve[i], {"peak": pk}))
    msgs = tts_messages(vod, scan)
    scored = []
    BIN = A.BIN
    for tm, name, text, src in msgs:
        a, b = int((tm + 0.5) / BIN), int((tm + 12) / BIN)
        if a >= len(curve):
            continue
        sc = float(curve[a:max(a + 1, b)].max())
        scored.append((sc, tm, name, text, src))
    scored.sort(key=lambda x: -x[0])
    tts = []
    for sc, tm, name, text, src in scored:
        if sc < 0.05 and len(tts) >= 3:
            break   # no laugh after it at all
        if any(abs(tm - x["msg_t"]) < 20 for x in tts):
            continue
        tts.append(item(tm - LEAD, tm + TAIL, f"{text[:40]}", f"{name}: {text}", sc,
                        {"msg_t": tm, "msg_name": name, "msg_text": text, "msg_src": src,
                         "key": f"vodtts:{vod['id']}:{int(tm)}"}))
        if len(tts) >= count:
            break
    p(1.0, "Done")
    return {"vod": vod, "t": t, "curve": curve, "best": best, "laughs": laughs, "tts": tts,
            "messages": [(m[0], m[1], m[2]) for m in msgs], "chat": scan.chat,
            "tts_source": (msgs[0][3] if msgs else ""), "duration": float(scan.duration)}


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
