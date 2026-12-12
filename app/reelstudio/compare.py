"""Compare speech engines on your own clips, to pick the best one for captions.

Every chosen engine transcribes the same clips. With no hand-made "correct"
transcript to check against, engines are scored on how well they agree with each
other (the words most engines hear are very likely right), how closely their word
timings line up (what karaoke/one-word captions depend on), words they put where
nobody is talking (made-up words), and speed. A report with every transcript side
by side, differences highlighted, is saved as HTML + JSON."""
import copy
import html
import json
import re
import time
from pathlib import Path

import numpy as np

from . import ffmpeg_tools, paths, transcribe
from .engines.registry import ENGINES
from .util import Cancelled


class Over:
    """Settings with a few values swapped, for one engine run."""

    def __init__(self, base, **over):
        self.base, self.over = base, over

    def get(self, key, default=None):
        if key in self.over:
            return self.over[key]
        return self.base.get(key, default)

    def __getitem__(self, key):
        return self.get(key)

    def api_key(self, name):
        return self.base.api_key(name)


def candidates(settings, installed):
    """(engine, model, label) runs worth comparing: every installed local engine with its
    main model(s), plus cloud engines that have a key."""
    out = []
    extra = {"whisper": ["large-v3-turbo", "large-v3"], "qwen3": ["Qwen/Qwen3-ASR-1.7B"],
             "cohere2": ["CohereLabs/cohere-transcribe-2.0"], "parakeet": ["nemo-parakeet-tdt-0.6b-v2"],
             "parakeet_cpu": ["parakeet-v2-int8", "parakeet-v3-int8"]}
    for eid, e in ENGINES.items():
        if e.get("kind") != "asr":
            continue
        if e.get("tier") == "cloud":
            ok = bool(settings.api_key(e.get("key")))
        else:
            ok = installed(eid)
        models = extra.get(eid, [e.get("default_model")])
        for m in models:
            label = e["name"] if len(models) == 1 else f"{e['name']} · {m}"
            out.append({"engine": eid, "model": m, "label": label, "ready": ok, "cloud": e.get("tier") == "cloud"})
    return out


# ------------------------------------------------------------------ scoring
_norm_re = re.compile(r"[^\w']+")
NUM = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
       "eight": "8", "nine": "9", "ten": "10"}
FILLERS = {"um", "uh", "erm", "er", "ah", "hmm", "mm", "mhm", "uhh", "umm", "oh"}


def norm(word):
    w = _norm_re.sub("", (word or "").lower().replace("’", "'")).strip("'")
    return NUM.get(w, w)


def tokens(words):
    out = []
    for i, w in enumerate(words):
        n = norm(w.get("w"))
        if n and n not in FILLERS:
            out.append((n, i))
    return out


def align(a, b):
    """Word alignment of two token lists. Returns (edits, pairs) where pairs are
    (i, j) indexes of matching tokens."""
    n, m = len(a), len(b)
    d = np.zeros((n + 1, m + 1), np.int32)
    d[:, 0] = np.arange(n + 1)
    d[0, :] = np.arange(m + 1)
    for i in range(1, n + 1):
        ai = a[i - 1]
        row, prev = d[i], d[i - 1]
        for j in range(1, m + 1):
            row[j] = min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (ai != b[j - 1]))
    pairs, i, j = [], n, m
    while i > 0 and j > 0:
        if a[i - 1] == b[j - 1] and d[i, j] == d[i - 1, j - 1]:
            pairs.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif d[i, j] == d[i - 1, j - 1] + 1:
            i, j = i - 1, j - 1
        elif d[i, j] == d[i - 1, j] + 1:
            i -= 1
        else:
            j -= 1
    return int(d[n, m]), pairs[::-1]


def wer(ref, hyp):
    if not ref:
        return 0.0 if not hyp else 1.0
    return align(ref, hyp)[0] / len(ref)


def consensus(token_lists):
    """A majority-vote transcript: start from the engine that agrees most with the
    rest, then keep each of its words only if at least half the engines have it.
    With two engines there's no majority, so only the words both heard are kept."""
    k = len(token_lists)
    if k == 1:
        return list(token_lists[0])
    if k == 2:
        a, b = token_lists
        _, pairs = align(a, b)
        return [a[i] for i, _ in pairs]
    scores = [np.mean([wer(token_lists[j], token_lists[i]) for j in range(k) if j != i]) for i in range(k)]
    base = int(np.argmin(scores))
    ref = token_lists[base]
    votes = np.ones(len(ref))
    for j in range(k):
        if j == base:
            continue
        _, pairs = align(ref, token_lists[j])
        for i, _ in pairs:
            votes[i] += 1
    return [w for w, v in zip(ref, votes) if v >= k / 2]


def loudness(wav, hop=0.05):
    rate = 16000
    a = np.fromfile(str(wav), np.int16, offset=44).astype(np.float32) / 32768
    n = int(rate * hop)
    m = len(a) // n
    if not m:
        return np.zeros(0), hop
    blocks = a[: m * n].reshape(m, n)
    return 20 * np.log10(np.sqrt((blocks ** 2).mean(axis=1)) + 1e-6), hop


def made_up(words, db, hop):
    """Words placed where the audio is near-silent compared with this clip's speech,
    and runs of the same phrase repeated 3+ times (typical Whisper loops)."""
    if not len(db):
        return []
    floor = np.percentile(db, 20)
    speech = np.percentile(db, 80)
    quiet = floor + 0.15 * (speech - floor)
    bad = []
    for i, w in enumerate(words):
        a, b = int(w["s"] / hop), max(int(w["s"] / hop) + 1, int(w["e"] / hop))
        seg = db[a:b]
        if len(seg) and seg.max() < quiet and norm(w.get("w")):
            bad.append(i)
    toks = [norm(w.get("w")) for w in words]
    for size in (1, 2, 3, 4):
        for i in range(len(toks) - size * 3 + 1):
            chunk = toks[i:i + size]
            if all(t for t in chunk) and all(toks[i + size * r:i + size * (r + 1)] == chunk for r in range(1, 3)):
                bad.extend(range(i, i + size * 3))
    return sorted(set(bad))


def score_clip(runs, wav):
    """runs: {key: words}. Adds per-run numbers for one clip."""
    keys = [k for k, w in runs.items() if w is not None]
    toks = {k: tokens(runs[k]) for k in keys}
    cons = consensus([[t for t, _ in toks[k]] for k in keys]) if keys else []
    db, hop = loudness(wav)
    out = {"consensus": " ".join(cons), "runs": {}}
    # timings: compare with the median start time of the same consensus word across engines
    starts = {}
    for k in keys:
        _, pairs = align(cons, [t for t, _ in toks[k]])
        for ci, ti in pairs:
            starts.setdefault(ci, []).append((k, runs[k][toks[k][ti][1]]["s"]))
    med = {ci: float(np.median([s for _, s in v])) for ci, v in starts.items() if len(v) >= 2}
    for k in keys:
        t = [x for x, _ in toks[k]]
        edits, pairs = align(cons, t)
        matched_ref = {ci for ci, _ in pairs}
        matched_hyp = {ti for _, ti in pairs}
        offs = [abs(s - med[ci]) for ci, v in starts.items() if ci in med for kk, s in v if kk == k]
        bad = made_up(runs[k], db, hop)
        tok_of = {wi: n for n, (_, wi) in enumerate(toks[k])}
        out["runs"][k] = {
            "wer": round(edits / max(1, len(cons)), 4),
            "missed": len(cons) - len(matched_ref),
            "extra": len(t) - len(matched_hyp),
            "timing_ms": round(1000 * float(np.median(offs)), 0) if offs else None,
            "made_up": len(bad),
            "words": len(t),
            "diff": [{"w": w.get("w", ""), "s": w["s"], "e": w["e"],
                      "ok": tok_of[i] in matched_hyp if i in tok_of else True,
                      "bad": i in bad} for i, w in enumerate(runs[k])],
        }
    return out


# ------------------------------------------------------------------ running
# Bump when an engine's code changes in a way that changes its output, so old
# comparison results for it are made again instead of reused.
REV = {"whisper": 2, "parakeet_cpu": 2}


def earlier_results(source):
    """Transcripts this clip already got in earlier comparisons (saved next to it in
    'Engine comparison ...' folders), so adding one engine doesn't redo the rest."""
    src = Path(source)
    try:
        st = src.stat()
    except OSError:
        return {}
    found = {}
    folders = sorted(src.parent.glob("Engine comparison*"), key=lambda d: d.stat().st_mtime)
    for d in folders:
        f = d / "results.json"
        if not f.exists() or f.stat().st_mtime < st.st_mtime:
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for c in data.get("clips") or []:
            if Path(c.get("source", "")).resolve() != src.resolve():
                continue
            for k, v in (c.get("results") or {}).items():
                if v.get("words") and not v.get("error") and v.get("rev", 1) == REV.get(k.split("|")[0], 1):
                    found[k] = {"words": v["words"], "seconds": v.get("seconds", 0), "error": "",
                                "rev": v.get("rev", 1)}
    return found



def run(projects, runs, settings, styles, out_dir, samples=True, progress=None, cancel=None, on_line=None,
        speakers=True):
    """projects: list of project dicts. runs: list of candidate dicts. Returns the report dict."""
    p = progress or (lambda f, m: None)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    total = len(projects) * len(runs) + (len(runs) if samples else 0)   # the video counts as one engine-pass
    step = 0
    report = {"time": time.strftime("%Y-%m-%d %H:%M"), "runs": runs, "clips": [], "gpu": transcribe.check_gpu()}
    for proj in projects:
        clip = {"name": proj["name"], "source": proj["source"], "duration": proj["info"]["duration"],
                "results": {}}
        wav = out_dir / f"_{proj['id']}.wav"
        ffmpeg_tools.extract_audio(proj["source"], wav)
        earlier = earlier_results(proj["source"])
        for r in runs:
            if cancel and cancel.cancelled:
                raise Cancelled()
            key = f"{r['engine']}|{r['model']}"
            if key in earlier:      # already made in an earlier comparison: don't run it again
                clip["results"][key] = dict(earlier[key], reused=True)
                step += 1
                continue
            p(step / total, f"{r['label']} on {proj['name'][:40]}")
            pr = copy.deepcopy(proj)
            st = Over(settings, asr_engine=r["engine"], asr_model={r["engine"]: r["model"]}, diar_engine="none",
                      separator="none", aligner="none", num_speakers=1)
            t0 = time.time()
            try:
                transcribe.transcribe(pr, st, lambda f, m: p((step + (f or 0)) / total, m), cancel, on_line)
                words = [{"w": w.get("w", ""), "s": float(w["s"]), "e": float(w["e"]), "spk": w.get("spk") or "S1"}
                         for w in pr["transcript"]["words"] if w.get("type", "word") == "word"]
                clip["results"][key] = {"words": words, "seconds": round(time.time() - t0, 2), "error": "",
                                        "rev": REV.get(r["engine"], 1)}
            except Cancelled:
                raise
            except Exception as e:
                clip["results"][key] = {"words": None, "seconds": round(time.time() - t0, 2), "error": str(e)[:400]}
            step += 1
        clip["score"] = score_clip({k: v["words"] for k, v in clip["results"].items()}, wav)
        if speakers:
            p(step / total, f"Who's talking in {proj['name'][:40]}…")
            clip["speakers"] = speaker_test(clip, wav, settings, cancel, on_line)
            if proj.get("twitch") and settings.get("chat_tts", True):
                from . import chatvoice
                msgs = chatvoice.fetch_for(proj, cancel)
                clip["chat_found"] = len(msgs)
                for label, ws in list(clip["speakers"].items()):
                    if isinstance(ws, list) and msgs:
                        tmp = {"name": proj["name"], "transcript": {"words": [dict(w) for w in ws], "speakers": {}}}
                        if chatvoice.apply(tmp, msgs):
                            clip["speakers"][label + " + chat TTS"] = tmp["transcript"]["words"]
        wav.unlink(missing_ok=True)
        report["clips"].append(clip)
        _save(report, out_dir)
    report["summary"] = summarise(report)
    pick = review_clip(report)
    report["summary"]["review_clip"] = report["clips"][pick]["name"] if pick is not None else None
    if samples:
        if cancel and cancel.cancelled:
            raise Cancelled()
        name = "Review - every engine together.mp4"
        try:
            review_video(report, projects, out_dir / name, settings,
                         lambda f, m: p(min(0.99, (step + (f or 0) * len(runs)) / total), m), cancel)
            report["summary"]["video"] = name
        except Cancelled:
            raise
        except Exception as e:
            report["summary"]["video_error"] = str(e)[:300]
    _save(report, out_dir)
    (out_dir / "report.html").write_text(to_html(report), encoding="utf-8")
    p(1.0, "Done")
    return report


def review_clip(report):
    """The clip worth watching: the one where the engines disagree most (that's where
    the differences show), among clips with a fair amount of talking."""
    best, best_v = None, -1.0
    for i, c in enumerate(report["clips"]):
        runs = [r for r in c["score"]["runs"].values()]
        if not runs:
            continue
        words = np.median([r["words"] for r in runs])
        if words < 15 and best is not None:
            continue
        v = float(np.mean([r["wer"] for r in runs])) * min(1.0, words / 40)
        if v > best_v:
            best, best_v = i, v
    return best


def summarise(report):
    rows = {}
    for r in report["runs"]:
        key = f"{r['engine']}|{r['model']}"
        res = [c["results"].get(key) for c in report["clips"]]
        sc = [c["score"]["runs"].get(key) for c in report["clips"]]
        ok = [s for s in sc if s]
        secs = [x["seconds"] for x in res if x and x["words"] is not None]
        dur = sum(c["duration"] for c, x in zip(report["clips"], res) if x and x["words"] is not None)
        warm = secs[1:] if len(secs) > 1 else secs
        warm_dur = sum(c["duration"] for c, x in list(zip(report["clips"], res))[1:] if x and x["words"] is not None) \
            if len(secs) > 1 else dur
        timing = [s["timing_ms"] for s in ok if s["timing_ms"] is not None]
        rows[key] = {
            "label": r["label"], "engine": r["engine"], "model": r["model"],
            "clips_ok": len(ok), "errors": [x["error"] for x in res if x and x["error"]],
            "agreement": round(100 * (1 - float(np.mean([s["wer"] for s in ok]))), 1) if ok else None,
            "missed": sum(s["missed"] for s in ok), "extra": sum(s["extra"] for s in ok),
            "made_up": sum(s["made_up"] for s in ok),
            "timing_ms": round(float(np.median(timing))) if timing else None,
            "speed": round(warm_dur / sum(warm), 1) if warm and sum(warm) else None,
            "seconds": round(sum(secs), 1),
        }
    # overall: agreement first, then made-up words and timing, then speed
    def overall(v):
        if v["agreement"] is None:
            return -1
        s = v["agreement"]
        s -= 0.5 * v["made_up"] / max(1, len(report["clips"]))
        if v["timing_ms"] is not None:
            s -= min(5.0, v["timing_ms"] / 40.0)
        return round(s, 1)
    for v in rows.values():
        v["overall"] = overall(v)
    ranked = sorted(rows, key=lambda k: -rows[k]["overall"])
    return {"rows": rows, "ranked": ranked, "best": ranked[0] if ranked and rows[ranked[0]]["overall"] >= 0 else None}


def _save(report, out_dir):
    (Path(out_dir) / "results.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


def to_html(report):
    s = report["summary"]
    e = html.escape
    rows = []
    for i, k in enumerate(s["ranked"], 1):
        v = s["rows"][k]
        samp = ""
        err = f'<div class="err">{e(v["errors"][0][:160])}</div>' if v["errors"] else ""
        rows.append(f"<tr><td>{i}</td><td><b>{e(v['label'])}</b>{err}</td><td>{_n(v['overall'])}</td>"
                    f"<td>{_n(v['agreement'], '%')}</td><td>{v['missed']}</td><td>{v['extra']}</td>"
                    f"<td>{v['made_up']}</td><td>{_n(v['timing_ms'], ' ms')}</td><td>{_n(v['speed'], '×')}</td>"
                    f"<td>{samp}</td></tr>")
    clips = []
    for c in report["clips"]:
        blocks = [f"<h3>{e(c['name'])} <span class=m>{c['duration']:.0f} s</span></h3>",
                  f"<p class=cons><b>Most engines heard:</b> {e(c['score']['consensus'])}</p>"]
        for k in s["ranked"]:
            res, sc = c["results"].get(k), c["score"]["runs"].get(k)
            lab = e(s["rows"][k]["label"])
            if not res or res["words"] is None:
                blocks.append(f"<div class=run><div class=lab>{lab}</div><div class=err>{e((res or {}).get('error', ''))}</div></div>")
                continue
            ws = []
            for w in sc["diff"]:
                cls = "bad" if w["bad"] else ("" if w["ok"] else "x")
                ws.append(f'<span class="{cls}" title="{w["s"]:.2f}-{w["e"]:.2f}s">{e(w["w"])}</span>')
            blocks.append(f"<div class=run><div class=lab>{lab} <span class=m>{sc['wer'] * 100:.0f}% different · "
                          f"{res['seconds']:.1f} s</span></div><div>{' '.join(ws)}</div></div>")
        clips.append("\n".join(blocks))
    best = s["rows"][s["best"]]["label"] if s.get("best") else "—"
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Speech engine comparison</title>
<style>body{{font:14px Segoe UI,system-ui,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#1b1b1b}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:#f3f3f3}}.m{{color:#777;font-weight:normal;font-size:12px}}.err{{color:#b3261e;font-size:12px}}
.run{{margin:6px 0 10px}}.lab{{font-weight:600;margin-bottom:2px}}.x{{background:#ffe08a}}.bad{{background:#ffb4ab;text-decoration:line-through}}
.cons{{background:#eef6ee;padding:8px;border-radius:4px}}h3{{margin-top:28px}}</style></head><body>
<h1>Speech engine comparison</h1>
<p>{e(report['time'])} · {len(report['clips'])} clip(s) · {e(report.get('gpu') or 'no NVIDIA GPU found')}</p>
<p><b>Best overall: {e(best)}</b></p>
{f'<p><b><a href="{e(s["video"])}">Review video</a></b>: every engine\'s captions play together under each clip.</p>' if s.get("video") else ""}
<p>Clip where the engines disagree most: <b>{e(s.get("review_clip") or "—")}</b>.</p>
{"<p class=err>Only two engines were compared, so there's no majority: words they disagree on count against both. Compare three or more for a fair vote.</p>" if len(report["runs"]) == 2 else ""}
<table><tr><th>#</th><th>Engine</th><th>Overall</th><th>Agrees with the others</th><th>Missed words</th>
<th>Extra words</th><th>Made-up words</th><th>Timing spread</th><th>Speed</th><th></th></tr>{''.join(rows)}</table>
<p class=m>There's no human-checked transcript, so "agrees with the others" compares each engine with the words most
engines heard. Missed/extra are against that. Made-up words = words placed over near-silence, or a phrase repeated
3+ times. Timing spread = how far each word's start is from the other engines' median (lower = captions land on the
beat). Speed = seconds of audio per second of work, not counting the first clip (model loading).
In the transcripts, <span class=x>yellow</span> words weren't heard by most engines and <span class=bad>red</span>
words look made up. Hover a word for its timing.</p>
{''.join(clips)}
</body></html>"""


def _n(v, unit=""):
    return "—" if v is None else f"{v:g}{unit}"


# ------------------------------------------------------------------ who's talking
def speaker_test(clip, wav, settings, cancel=None, on_line=None):
    """Label the best transcript's words by voice with each speaker-detection method that's
    installed (plus MOSS's own labels), so they can be compared in the review video.
    Returns {method label: words with "spk"}."""
    import shutil
    import uuid
    from . import envs
    from .engines.registry import group_of
    rank = sorted(clip["score"]["runs"].items(), key=lambda kv: kv[1]["wer"])
    if not rank:
        return {}
    base_key = rank[0][0]
    base = [dict(w) for w in clip["results"][base_key]["words"]]
    out = {}
    hf = settings.api_key("huggingface")
    work = paths.WORK_DIR / ("spk-" + uuid.uuid4().hex[:6])
    work.mkdir(parents=True, exist_ok=True)
    try:
        for eid, label in (("sherpa", "Quick"), ("pyannote", "pyannote")):
            g = group_of(eid)
            if not g or not envs.is_installed(g) or (eid == "pyannote" and not hf):
                continue
            try:
                res = transcribe.run_worker(eid, "diar", wav, {"num_speakers": 0, "device": "auto", "hf_token": hf},
                                            work, None, cancel, on_line, hf)
                out[label] = transcribe.assign_speakers([dict(w) for w in base], res.get("turns") or [])
            except Exception as e:
                out[label] = {"error": str(e)[:200]}
        moss = next((k for k in clip["results"] if k.startswith("moss|")), None)
        if moss and clip["results"][moss].get("words"):
            out["MOSS (built in)"] = clip["results"][moss]["words"]
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return out


# ------------------------------------------------------------------ picking clips
def clip_interest(proj):
    """How good a clip is for comparing engines: lots of words per second, more than
    one person talking, and a fair length. Uses the captions the clip already has."""
    tr = proj.get("transcript") or {}
    words = [w for w in tr.get("words") or [] if w.get("type", "word") == "word"]
    dur = float(proj["info"].get("duration") or 1)
    if not words:
        return 0.0, "no captions yet"
    wps = len(words) / dur
    spk = len({w.get("spk") for w in words})
    turns = sum(1 for a, b in zip(words, words[1:]) if a.get("spk") != b.get("spk"))
    score = wps * (1 + 0.5 * min(spk - 1, 2)) * (1 + min(turns, 10) / 20) * min(1.0, len(words) / 40)
    return round(score, 2), f"{wps:.1f} words/s, {spk} voice{'s' if spk != 1 else ''}"


def pick_clips(projects, n=2):
    ranked = sorted(projects, key=lambda p: -clip_interest(p)[0])
    return [p["id"] for p in ranked[:n] if clip_interest(p)[0] > 0]


# ------------------------------------------------------------------ the review video
COLOURS = ["&H00FFD966&", "&H0066CCFF&", "&H0099FF99&", "&H00FF99CC&", "&H006699FF&", "&H00CCCCCC&",
           "&H0099FFFF&", "&H00FFCC99&", "&H00B4B4FF&", "&H0080E0E0&", "&H00E0A0FF&", "&H00A0FFA0&"]


VOICE = ["&H00FFFFFF&", "&H00FFD966&", "&H0066CCFF&", "&H0099FF99&", "&H00FF99CC&", "&H006699FF&"]


def _ass_time(t):
    t = max(0.0, t)
    h, m = int(t // 3600), int(t % 3600 // 60)
    return f"{h}:{m:02d}:{t % 60:05.2f}"


def _lines(diff, gap=0.7, max_chars=70):
    out, cur = [], []
    for w in diff:
        if cur and (w["s"] - cur[-1]["e"] > gap or sum(len(x["w"]) + 1 for x in cur) + len(w["w"]) > max_chars):
            out.append(cur)
            cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return out


def _esc(t):
    return t.replace("\\", "/").replace("{", "(").replace("}", ")")


def review_ass(clip, runs, keys, title, width=1920, height=1080, vid_h=720):
    """Every engine on its own row under the video. The word being said fills in
    yellow (karaoke), words most engines didn't hear are red, made-up words are struck out."""
    n = len(keys)
    n = len(keys) + len(clip.get("speakers") or {})
    row_h = min(52, (height - vid_h - 12) // max(1, n))
    size = int(row_h * 0.62)
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\nWrapStyle: 2\n"
            "ScaledBorderAndShadow: yes\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, "
            "SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, "
            "Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Cap,Montserrat ExtraBold,{size},&H0000E5FF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,0,4,0,0,0,1\n"
            f"Style: Lab,Montserrat ExtraBold,{int(size * 0.8)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,0,4,0,0,0,1\n"
            f"Style: Head,Montserrat ExtraBold,30,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,0,7,0,0,0,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    dur = clip["duration"]
    import textwrap
    tl = "\\N".join(_esc(x) for part in title.split("\n") for x in textwrap.wrap(part, 20))
    ev = [f"Dialogue: 0,{_ass_time(0)},{_ass_time(dur)},Head,,0,0,0,,{{\\pos(20,20)\\fs26}}{tl}",
          f"Dialogue: 0,{_ass_time(0)},{_ass_time(dur)},Head,,0,0,0,,{{\\pos(20,{40 + 30 * tl.count('N') + 40})\\fs20\\c&H00C8C8C8&}}"
          "yellow = being said\\Nred = most engines\\Nheard something else\\Nstruck out = probably\\Nmade up\\N\\N"
          "Voices rows: one colour\\Nper person"]
    spk_rows = [(k, v) for k, v in (clip.get("speakers") or {}).items()]
    n_all = len(keys) + len(spk_rows)
    row_h = min(52, (height - vid_h - 12) // max(1, n_all))
    for r, (label, words) in enumerate(spk_rows):
        y = vid_h + 8 + (len(keys) + r) * row_h + row_h // 2
        ev.append(f"Dialogue: 0,{_ass_time(0)},{_ass_time(dur)},Lab,,0,0,0,,{{\\pos(16,{y})\\c&H00FFFFFF&}}"
                  f"Voices: {_esc(label)}")
        if isinstance(words, dict):
            ev.append(f"Dialogue: 0,{_ass_time(0)},{_ass_time(dur)},Lab,,0,0,0,,{{\\pos(420,{y})\\c&H006060FF&}}"
                      f"(failed: {_esc(words.get('error', '')[:80])})")
            continue
        spk_ids = sorted({w.get("spk", "S1") for w in words})
        diff = [dict(w, ok=True, bad=False) for w in words]
        for i, ln in enumerate(_lines(diff)):
            t0 = ln[0]["s"]
            nxt = _lines(diff)
            t1 = nxt[i + 1][0]["s"] if i + 1 < len(nxt) else min(dur, ln[-1]["e"] + 1.0)
            parts, t = [], t0
            for w in ln:
                col = VOICE[spk_ids.index(w.get("spk", "S1")) % len(VOICE)]
                pre = max(0, int(round((w["s"] - t) * 100)))
                if pre:
                    parts.append(f"{{\\k{pre}}}")
                k = max(1, int(round((w["e"] - w["s"]) * 100)))
                parts.append(f"{{\\kf{k}\\1c{col}\\2c{col}}}{_esc(w['w'])} ")
                t = max(t, w["e"])
            ev.append(f"Dialogue: 0,{_ass_time(t0)},{_ass_time(t1)},Cap,,0,0,0,,{{\\pos(420,{y})}}" + "".join(parts))
    for r, key in enumerate(keys):
        y = vid_h + 8 + r * row_h + row_h // 2
        col = COLOURS[r % len(COLOURS)]
        label = runs[key]
        ev.append(f"Dialogue: 0,{_ass_time(0)},{_ass_time(dur)},Lab,,0,0,0,,{{\\pos(16,{y})\\c{col}}}{_esc(label[:30])}")
        sc = clip["score"]["runs"].get(key)
        if not sc:
            err = (clip["results"].get(key) or {}).get("error", "failed")
            ev.append(f"Dialogue: 0,{_ass_time(0)},{_ass_time(dur)},Lab,,0,0,0,,{{\\pos(420,{y})\\c&H006060FF&}}"
                      f"(failed: {_esc(err[:80])})")
            continue
        lines = _lines(sc["diff"])
        for i, ln in enumerate(lines):
            t0 = ln[0]["s"]
            t1 = lines[i + 1][0]["s"] if i + 1 < len(lines) else min(dur, ln[-1]["e"] + 1.0)
            t1 = max(t1, ln[-1]["e"] + 0.05) if i + 1 >= len(lines) else t1
            parts, t = [], t0
            for w in ln:
                pre = max(0, int(round((w["s"] - t) * 100)))
                if pre:
                    parts.append(f"{{\\k{pre}}}")
                k = max(1, int(round((w["e"] - w["s"]) * 100)))
                tag = f"\\kf{k}"
                if w["bad"]:
                    tag += "\\s1\\2c&H008080FF&\\1c&H008080FF&"
                elif not w["ok"]:
                    tag += "\\2c&H006060FF&"
                parts.append(f"{{{tag}}}{_esc(w['w'])}{{\\s0\\2c&H00FFFFFF&\\1c&H0000E5FF&}} ")
                t = max(t, w["e"])
            ev.append(f"Dialogue: 0,{_ass_time(t0)},{_ass_time(t1)},Cap,,0,0,0,,{{\\pos(420,{y})}}" + "".join(parts))
    return head + "\n".join(ev) + "\n"


def review_video(report, projects, out, settings, progress=None, cancel=None):
    """One video: each compared clip in turn, with every engine's captions playing
    together underneath, so differences in words and timing are easy to spot."""
    import shutil
    import uuid
    p = progress or (lambda f, m: None)
    s = report["summary"]
    keys = s["ranked"]
    runs = {k: s["rows"][k]["label"].replace("(faster-whisper) · ", "").replace(" (fast on any PC) · ", " ")
            for k in keys}
    work = paths.WORK_DIR / ("review-" + uuid.uuid4().hex[:8])
    (work / "fonts").mkdir(parents=True)
    for f in paths.FONTS_DIR.glob("*.ttf"):
        shutil.copyfile(f, work / "fonts" / f.name)
    enc = ffmpeg_tools.pick_encoder(settings.get("encoder", "auto"))
    parts = []
    try:
        byid = {pr["source"]: pr for pr in projects}
        for i, clip in enumerate(report["clips"]):
            if cancel and cancel.cancelled:
                raise Cancelled()
            pr = byid.get(clip["source"])
            if not pr:
                continue
            title = f"Clip {i + 1} of {len(report['clips'])}\n{clip['name'][:60]}"
            (work / f"r{i}.ass").write_text(review_ass(clip, runs, keys, title), encoding="utf-8")
            seg = work / f"seg{i}.mp4"
            graph = ("[0:v]scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,"
                     f"pad=1920:1080:320:0:black,fps=30,ass=r{i}.ass:fontsdir=fonts,format=yuv420p[v]")
            args = ["-i", pr["source"], "-t", f"{clip['duration']:.2f}", "-filter_complex", graph, "-map", "[v]",
                    "-map", "0:a:0?", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
                    *ffmpeg_tools.encoder_args(enc, "balanced"), str(seg)]
            ffmpeg_tools.run_ffmpeg(args, clip["duration"],
                                    lambda f, m, i=i: p((i + (f or 0)) / len(report["clips"]),
                                                        f"Making the review video ({i + 1}/{len(report['clips'])})"),
                                    cancel, cwd=str(work))
            parts.append(seg)
        if not parts:
            raise RuntimeError("Nothing to put in the review video.")
        (work / "list.txt").write_text("".join(f"file '{x.name}'\n" for x in parts), encoding="utf-8")
        ffmpeg_tools.run_ffmpeg(["-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy",
                                 "-movflags", "+faststart", str(Path(out).resolve())], 1, None, cancel, cwd=str(work))
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)
