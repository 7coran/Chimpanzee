"""Helpers shared by the engine workers. Standard library only at import time:
this file is imported inside each engine's own Python environment."""
import glob
import json
import os
import re
import sys

MODELS = os.environ.get("REELSTUDIO_MODELS", os.path.join(os.path.expanduser("~"), ".reelstudio-models"))


def report(progress=None, msg=""):
    if progress is not None:
        print(f"@@P {max(0.0, min(1.0, progress)):.3f} {msg}", flush=True)
    elif msg:
        print(f"@@L {msg}", flush=True)


def setup_cuda():
    """Make the CUDA/cuDNN DLLs that pip installed (nvidia-* packages) findable on Windows."""
    if sys.platform != "win32":
        return
    roots = [p for p in sys.path if p.endswith("site-packages")]
    for root in roots:
        for d in glob.glob(os.path.join(root, "nvidia", "*", "bin")) + \
                glob.glob(os.path.join(root, "nvidia", "*", "lib")):
            try:
                os.add_dll_directory(d)
            except (OSError, AttributeError):
                pass
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


def want_cuda(opts):
    dev = (opts or {}).get("device", "auto")
    if dev == "cpu":
        return False
    return True


def torch_device(opts):
    import torch
    if want_cuda(opts) and torch.cuda.is_available():
        return torch.device("cuda:0")
    return torch.device("cpu")


def load_audio(path, sr=16000):
    """Mono float32 numpy array (the app always hands engines 16 kHz mono WAV)."""
    import numpy as np
    import soundfile as sf
    data, rate = sf.read(path, dtype="float32", always_2d=True)
    data = data.mean(axis=1)
    if rate != sr:
        # simple linear resample (input is already 16k in practice)
        n = int(round(len(data) * sr / rate))
        data = np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data).astype("float32")
    return data


_WORD_RE = re.compile(r"\S+")


def attach_punctuation(text, items):
    """Aligners return bare words; copy punctuation back from the full text so
    captions can break at sentence ends. items: [{"w","s","e"}] in order."""
    toks = _WORD_RE.findall(text or "")
    out = []
    ti = 0
    for it in items:
        bare = re.sub(r"[^\w']", "", it["w"]).lower()
        found = None
        for j in range(ti, min(len(toks), ti + 6)):
            if re.sub(r"[^\w']", "", toks[j]).lower() == bare and bare:
                found = j
                break
        if found is not None:
            out.append(dict(it, w=toks[found]))
            ti = found + 1
        else:
            out.append(it)
    return out


def spread_words(text, s, e, spk=None):
    """Give each word in a line a time by its length (used when an engine only times lines)."""
    toks = _WORD_RE.findall(text or "")
    if not toks:
        return []
    total = sum(len(t) + 1 for t in toks)
    out, t = [], s
    for tok in toks:
        d = (e - s) * (len(tok) + 1) / total
        w = {"w": tok, "s": round(t, 3), "e": round(t + d * 0.9, 3)}
        if spk:
            w["spk"] = spk
        out.append(w)
        t += d
    return out


def write_result(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
