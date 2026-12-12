"""Test the who's-talking detectors against a clip whose speakers you've checked by hand.

The clip's own speaker labels (fixed in Edit -> Transcript) are the answer. Each detector runs on the clip's
sound, its turns are matched to the words the same way captions do it, and the score is the share of words
given to the right person (after matching its speaker names to yours in the best way)."""
import copy
import itertools
import shutil
import time
import uuid

from . import ffmpeg_tools, paths
from .engines.registry import ENGINES


def detectors():
    return [eid for eid, e in ENGINES.items() if e.get("kind") == "diar"]


def _words(proj):
    return [w for w in ((proj.get("transcript") or {}).get("words") or []) if w.get("type", "word") == "word"]


def real_speakers(proj):
    return sorted({w.get("spk") for w in _words(proj) if w.get("spk")})


def score(ref, pred):
    """ref, pred: speaker label per word. Returns share of words right under the best label matching."""
    if not ref:
        return 0.0
    r_labels, p_labels = sorted(set(ref)), sorted(set(pred))
    counts = {}
    for a, b in zip(ref, pred):
        counts[(a, b)] = counts.get((a, b), 0) + 1
    best = 0
    if len(p_labels) <= 6 and len(r_labels) <= 6:
        # try every way of pairing the detector's speakers with the real ones
        small, big = (p_labels, r_labels) if len(p_labels) <= len(r_labels) else (r_labels, p_labels)
        for perm in itertools.permutations(big, len(small)):
            pairs = zip(small, perm) if small is p_labels else zip(perm, small)
            best = max(best, sum(counts.get((r, p), 0) for p, r in pairs))
    else:   # lots of speakers: give each detected speaker the real one it overlaps most
        for p in p_labels:
            best += max(counts.get((r, p), 0) for r in r_labels)
    return best / len(ref)


def run(proj, settings, eid, progress=None, cancel=None):
    from .transcribe import assign_speakers, run_worker
    words = _words(proj)
    if not words:
        raise RuntimeError("This clip has no captions yet.")
    hf = settings.api_key("huggingface")
    opts = {"device": settings.get("device", "auto"), "hf_token": hf, "num_speakers": 0,
            "language": settings.get("language", "auto")}
    work = paths.WORK_DIR / f"spk-{proj['id']}-{uuid.uuid4().hex[:6]}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        wav = ffmpeg_tools.extract_audio(proj["source"], work / "audio.wav")
        t0 = time.time()
        res = run_worker(eid, "diar", wav, opts, work, progress or (lambda f, m: None), cancel, None, hf)
        took = time.time() - t0
        bare = [dict(copy.deepcopy(w), spk=None) for w in words]
        got = assign_speakers(bare, res.get("turns") or [])
        pred = [w.get("spk") or "?" for w in got]
        ref = [w.get("spk") or "?" for w in words]
        return {"engine": eid, "accuracy": round(score(ref, pred) * 100, 1), "found": len(set(pred)),
                "real": len(set(ref)), "seconds": round(took, 1), "clip": proj["name"], "time": time.time()}
    finally:
        shutil.rmtree(work, ignore_errors=True)
