"""The AI judge for "Find the best": a second opinion on the moments the sound and chat picked.

The scan finds candidates cheaply from signals (laughing, screaming, sudden loud moments, chat bursts, emotes,
"clip it"). Signals can't tell a funny line from a loud one, so the best candidates then get:
  1. their words written down (Moonshine on the processor, ~250 MB, downloaded once - no graphics card needed),
  2. a short look at what chat said during them,
  3. a rating from an AI (Gemini through Pollinations' free service - no key) of how well each would work as a
     standalone vertical clip, with a one-line reason.
The final order mixes the signal score and the AI's rating, and every moment says why it was picked.
Everything is cached in the scan, so re-ranking is instant and each moment is only rated once.
If there's no internet or the AI doesn't answer, the signal ranking is used as before."""
import bisect
import json
import re

from .util import Cancelled, log

JUDGE_VERSION = 2          # 2: hook / payoff / standalone (and topic fit) instead of one number
PAD = 6.0                  # seconds of words listened to either side, so cuts can land on line boundaries
BATCH = 10
AI_WEIGHT = 0.5          # share of the final score that comes from the AI's rating


def _key(m):
    """The moment's cache key: from where it was first found, so moving the cut points keeps its cache."""
    return m.get("k0") or f"{int(round(float(m['start'])))}-{int(round(float(m['end'])))}"


def _tkey(topic):
    t = " ".join((topic or "").lower().split())
    return "|" + t[:60] if t else ""


def _stamp(t):
    t = max(0, int(t))
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def chat_excerpt(chat, start, end, limit=10):
    """Up to `limit` chat messages from the moment (plus 10 s after, since chat reacts late)."""
    if not chat:
        return []
    ts = [c[0] for c in chat]
    i, j = bisect.bisect_left(ts, start), bisect.bisect_right(ts, end + 10)
    msgs = [str(x)[:80] for _, x in chat[i:j]]
    if len(msgs) > limit:                     # keep an even spread, not just the first ones
        step = len(msgs) / limit
        msgs = [msgs[int(k * step)] for k in range(limit)]
    return msgs


def _ask(prompt):
    from .. import ai_text                    # Chimpanzee's free AI (no key)
    return ai_text._ask(prompt, json_mode=True, timeout=60)[0]


def _prompt(items, title="", topic=""):
    fit = f' "fit": <0-10 how much it is about: {topic[:80]}>,' if topic else ""
    lines = [
        "You pick clips from a Twitch gaming stream to post as short vertical videos (YouTube Shorts, TikTok, "
        "Reels). Below are candidate moments found from the stream's sound and chat. Rate each 0-10 on: hook (do "
        "the first 3 seconds grab you), payoff (is there a clear funny or exciting pay-off), standalone (does it "
        "make sense without the rest of the stream). Loud on its own isn't enough. Give a reason of at most 10 words.",
        f"The user only wants moments about: {topic[:120]}. Rate fit 0 if it's not about that." if topic else "",
        'Reply with JSON only: {"clips": [{"i": <number>, "hook": <0-10>, "payoff": <0-10>, "standalone": <0-10>,'
        + fit + ' "why": "<reason>"}, ...]}',
        f"Stream: {title}" if title else "",
    ]
    for it in items:
        lines.append(f"\n#{it['i']} at {it['at']} ({it['len']} s)")
        lines.append(f"Signals: {it['signals'] or 'none'}")
        lines.append(f"Said: {it['text'] or '(no words caught)'}")
        if it["chat"]:
            lines.append("Chat: " + " | ".join(it["chat"]))
    return "\n".join(x for x in lines if x is not None)


def _parse(text):
    text = text[text.index("{"):text.rindex("}") + 1]
    d = json.loads(text)
    rows = d.get("clips") if isinstance(d, dict) else d
    out = {}
    v = lambda x: max(0.0, min(10.0, float(x))) / 10.0
    for r in rows or []:
        try:
            parts = {k: v(r[k]) for k in ("hook", "payoff", "standalone", "fit") if r.get(k) is not None}
            core = [parts[k] for k in ("hook", "payoff", "standalone") if k in parts]
            if core:
                ai = 0.25 * parts.get("hook", sum(core) / len(core)) + 0.45 * parts.get("payoff", sum(core) / len(core)) \
                     + 0.3 * parts.get("standalone", sum(core) / len(core))
            else:
                ai = v(r["score"])
            out[int(r["i"])] = {"ai": round(ai, 3), "why": str(r.get("why") or "").strip()[:90], **parts}
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _apply(m, c):
    m["ai"], m["ai_why"] = c["ai"], c["why"]
    for k in ("hook", "payoff", "standalone", "fit"):
        if k in c:
            m["ai_" + k] = c[k]


def listen(scan, moments, progress=None, cancel=None, pad=0.0):
    """Write down the words of each moment (downloads the small speech model the first time). With `pad`, the
    timed lines around it too (m['segs'])."""
    from . import speech
    words = scan.state.setdefault("judge_text", {})
    for m in moments:                         # words already written down in an earlier run
        c = words.get(_key(m))
        if m.get("text_done") or c is None:
            continue
        if isinstance(c, dict):
            m["text"], m["segs"], m["text_done"] = c.get("text", ""), c.get("segs") or [], True
        elif not pad:                         # old cache: words only, no timings
            m["text"], m["text_done"] = c, True
    todo = [m for m in moments if not m.get("text_done")]
    if not todo:
        return True
    try:
        if not speech.installed():
            if progress:
                progress(0.0, "Getting the speech model for the moments (≈250 MB, once)…")
            speech.download(lambda g, t: progress and progress(0.3 * (g / t if t else 0),
                                                                f"Getting the speech model… {g >> 20} MB"),
                            cancel=lambda: bool(cancel and cancel()))
        speech.transcribe_moments(scan.path, todo, int(scan.meta.get("track") or 0),
                                  lambda f, m: progress and progress(0.3 + 0.7 * f, m), cancel=cancel, pad=pad)
        for m in todo:
            if m.get("text_done"):
                words[_key(m)] = {"text": m.get("text") or "", "segs": m.get("segs") or []} if pad else (m.get("text") or "")
        try:
            scan.save()                       # listening takes a while: kept even when no AI answers after it
        except Exception as e:
            log.info("keeping the moments' words: %s", e)
        return True
    except Cancelled:
        raise
    except Exception as e:
        log.info("moment words skipped: %s", e)
        return False


def rate(scan, moments, progress=None, cancel=None, title="", topic=""):
    """Fill m['ai'] (0..1), m['ai_why'] and the AI's parts (m['ai_hook'], ['ai_payoff'], ['ai_standalone'],
    ['ai_fit'] with a topic) for each moment, using the scan's cache. Returns how many were rated."""
    cache = scan.state.setdefault("judge", {})
    tk = _tkey(topic)
    todo = []
    for m in moments:
        c = cache.get(_key(m) + tk)
        if c and c.get("v") == JUDGE_VERSION:
            _apply(m, c)
        else:
            todo.append(m)
    rated = 0
    for b in range(0, len(todo), BATCH):
        if cancel and cancel():
            raise Cancelled()
        part = todo[b:b + BATCH]
        if progress:
            progress(b / max(1, len(todo)), f"Asking the AI to rate the moments… {b + len(part)} of {len(todo)}")
        items = [{"i": k, "at": _stamp(m["start"]), "len": int(m["end"] - m["start"]),
                  "signals": ", ".join(r.get("label", "") for r in (m.get("reasons") or [])[:4]),
                  "text": re.sub(r"\s+", " ", m.get("text") or "")[:450],
                  "chat": chat_excerpt(scan.chat, m["start"], m["end"])} for k, m in enumerate(part)]
        try:
            res = _parse(_ask(_prompt(items, title, topic)))
        except Exception as e:
            log.info("AI rating skipped: %s", e)
            break                             # no internet or busy: keep the signal ranking
        for k, m in enumerate(part):
            if k in res:
                _apply(m, res[k])
                cache[_key(m) + tk] = dict(res[k], v=JUDGE_VERSION)
                rated += 1
    if rated:
        try:
            scan.save()
        except Exception:
            pass
    return rated


def final_scores(moments):
    """Signal score (0..1 within this list) mixed with the AI's rating where there is one."""
    from .analysis import total_score
    top = max([total_score(m) for m in moments] or [1.0]) or 1.0
    for m in moments:
        sig = total_score(m) / top
        m["final"] = round((1 - AI_WEIGHT) * sig + AI_WEIGHT * float(m["ai"]) if "ai" in m else sig * 0.85, 4)
    return moments


def why(m, n=2):
    """The reason shown for a moment: the AI's view first, then the strongest signals."""
    parts = []
    if m.get("ai_why"):
        parts.append(f"AI {round(float(m.get('ai', 0)) * 10)}/10: {m['ai_why']}")
    parts += [r.get("label", "") for r in (m.get("reasons") or [])[:n] if r.get("label")]
    return " · ".join(p for p in parts if p)


def judge(scan, moments, weights=None, progress=None, cancel=None, title="", use_ai=True, words=True):
    """The whole second pass on the top candidates: words, AI rating, final order (best first)."""
    from . import analysis as A
    if not moments:
        return moments
    p = progress or (lambda f, m: None)
    if words:
        listen(scan, moments, lambda f, m: p(0.45 * f, m), cancel)
        A.apply_words(moments, weights or A.PRESETS["funny"])
    if use_ai:
        rate(scan, moments, lambda f, m: p(0.45 + 0.55 * f, m), cancel, title)
    final_scores(moments)
    moments.sort(key=lambda m: -m["final"])
    p(1.0, "Done")
    return moments
