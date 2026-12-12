"""NVIDIA Parakeet TDT (int8) through sherpa-onnx: fast even on the processor,
tight word timings, no Python ML stack needed."""
import os
import tarfile

import numpy as np

from reelstudio.engines.common import MODELS, load_audio, report

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models"
NAMES = {
    "parakeet-v2-int8": "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8",
    "parakeet-v3-int8": "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
}


def _download(url, dst):
    import requests
    tmp = dst + ".part"
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length") or 0)
        done = 0
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
                done += len(chunk)
                if total:
                    report(0.02 + 0.3 * done / total, f"Downloading Parakeet… {done >> 20} / {total >> 20} MB")
    os.replace(tmp, dst)


def _model(name):
    root = os.path.join(MODELS, "sherpa")
    os.makedirs(root, exist_ok=True)
    folder = os.path.join(root, NAMES[name])
    if not os.path.exists(os.path.join(folder, "tokens.txt")):
        tb = folder + ".tar.bz2"
        _download(f"{BASE}/{NAMES[name]}.tar.bz2", tb)
        report(0.33, "Unpacking the model…")
        with tarfile.open(tb) as t:
            t.extractall(root)
        os.remove(tb)
    return folder


def _chunks(audio, sr, max_len=25.0):
    """Split long audio at the quietest point near each 25 s mark. Parakeet (v3 most of
    all) starts dropping whole sentences when given much more than ~30 s at once."""
    n = len(audio)
    if n <= sr * max_len * 1.2:
        return [(0, n)]
    out, start = [], 0
    hop = sr // 20
    while n - start > sr * max_len * 1.2:
        target = start + int(sr * max_len)
        lo, hi = target - sr * 6, min(n, target + sr * 3)
        seg = audio[lo:hi]
        energy = np.convolve(seg ** 2, np.ones(hop) / hop, mode="same")
        cut = lo + int(np.argmin(energy))
        out.append((start, cut))
        start = cut
    out.append((start, n))
    return out


def run(job):
    import sherpa_onnx
    opts = job.get("options") or {}
    name = opts.get("model") or "parakeet-v2-int8"
    folder = _model(name)
    report(0.35, "Loading Parakeet…")
    rec = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=os.path.join(folder, "encoder.int8.onnx"), decoder=os.path.join(folder, "decoder.int8.onnx"),
        joiner=os.path.join(folder, "joiner.int8.onnx"), tokens=os.path.join(folder, "tokens.txt"),
        num_threads=max(1, (os.cpu_count() or 4) - 1), model_type="nemo_transducer")
    sr = 16000
    audio = load_audio(job["audio"], sr)
    words = []
    parts = _chunks(audio, sr)
    for k, (a, b) in enumerate(parts):
        s = rec.create_stream()
        s.accept_waveform(sr, audio[a:b])
        rec.decode_stream(s)
        r = s.result
        off = a / sr
        toks, ts = list(r.tokens), list(r.timestamps)
        cur = None
        for i, tok in enumerate(toks):
            t0 = off + ts[i]
            t1 = off + (ts[i + 1] if i + 1 < len(ts) else ts[i] + 0.3)
            if tok.startswith(" ") or cur is None:
                if cur and cur["w"].strip():
                    words.append(cur)
                cur = {"w": tok.strip(), "s": round(t0, 3), "e": round(min(t1, t0 + 0.8), 3)}
            else:
                cur["w"] += tok
                cur["e"] = round(min(t1, cur["s"] + 1.5), 3)
        if cur and cur["w"].strip():
            words.append(cur)
        report(0.4 + 0.6 * (k + 1) / len(parts), "Transcribing…")
    return {"language": "", "words": words}
