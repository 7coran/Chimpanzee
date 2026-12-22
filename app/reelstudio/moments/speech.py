"""Optional: transcribe just the top moments (not the whole VOD) to spot key words.

Uses Moonshine (base, English) through sherpa-onnx on the CPU. The model (~250 MB) is
downloaded the first time from the sherpa-onnx GitHub releases.
"""
import shutil
import tarfile
import urllib.request

import numpy as np

from . import ffmpeg_tools as ff
from . import paths
from .util import Cancelled, log

MODEL_NAME = "sherpa-onnx-moonshine-base-en-int8"
MODEL_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{MODEL_NAME}.tar.bz2"
MODEL_MB = 250
SR = 16000


def model_dir():
    return paths.LOCAL_DIR / "models" / MODEL_NAME


def installed():
    d = model_dir()
    return all((d / f).exists() for f in ("preprocess.onnx", "encode.int8.onnx", "uncached_decode.int8.onnx",
                                         "cached_decode.int8.onnx", "tokens.txt"))


def download(progress=None, cancel=None):
    root = paths.LOCAL_DIR / "models"
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / (MODEL_NAME + ".tar.bz2.part")
    req = urllib.request.Request(MODEL_URL, headers={"User-Agent": "VOD-Scout"})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            if cancel and cancel():
                raise Cancelled()
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            got += len(b)
            if progress:
                progress(got, total)
    if total and got != total:
        raise RuntimeError("The speech model's download stopped before it was finished")
    dest = model_dir()
    if dest.exists():
        shutil.rmtree(dest)
    with tarfile.open(tmp, "r:bz2") as t:
        for m in t.getmembers():
            if not m.isfile():
                continue
            name = m.name.split("/", 1)[-1]
            if "/" in name or name.startswith(".") or not name:
                continue  # only the top-level model files
            src = t.extractfile(m)
            dest.mkdir(parents=True, exist_ok=True)
            with open(dest / name, "wb") as out:
                shutil.copyfileobj(src, out)
    tmp.unlink(missing_ok=True)


class Transcriber:
    def __init__(self, threads=4):
        import sherpa_onnx
        d = model_dir()
        self.rec = sherpa_onnx.OfflineRecognizer.from_moonshine(
            preprocessor=str(d / "preprocess.onnx"), encoder=str(d / "encode.int8.onnx"),
            uncached_decoder=str(d / "uncached_decode.int8.onnx"), cached_decoder=str(d / "cached_decode.int8.onnx"),
            tokens=str(d / "tokens.txt"), num_threads=threads)

    @staticmethod
    def _pieces(x, max_len=18.0):
        """Splits audio at quiet points into pieces no longer than max_len seconds."""
        n = len(x)
        step = int(0.05 * SR)
        if n <= max_len * SR:
            return [(0, n)]
        e = np.sqrt(np.convolve(x * x, np.ones(step) / step, mode="same"))
        out, a = [], 0
        while n - a > max_len * SR:
            lo, hi = a + int(8 * SR), a + int(max_len * SR)
            cut = lo + int(np.argmin(e[lo:hi:step])) * step
            out.append((a, cut))
            a = cut
        out.append((a, n))
        return out

    def transcribe(self, x):
        """x: mono float32 at 16 kHz -> list of (start_s, end_s, text)."""
        segs = []
        for a, b in self._pieces(x):
            piece = x[a:b]
            if len(piece) < SR * 0.4 or float(np.sqrt(np.mean(piece * piece))) < 0.003:
                continue
            st = self.rec.create_stream()
            st.accept_waveform(SR, piece)
            self.rec.decode_stream(st)
            text = (st.result.text or "").strip()
            if text:
                segs.append((a / SR, b / SR, text))
        return segs


def transcribe_moments(path, moments, track=0, progress=None, cancel=None, pad=0.0):
    """Fills m['text'] for each moment (only those without text yet). With `pad`, a few seconds either side are
    listened to as well and m['segs'] gets [[start_s, end_s, text], ...] in stream time, so the cut points can be
    moved to where a line starts and ends (m['text'] still only has the moment's own words)."""
    todo = [m for m in moments if not m.get("text_done")]
    if not todo:
        return
    tr = Transcriber()
    for i, m in enumerate(todo):
        if cancel and cancel():
            raise Cancelled()
        if progress:
            progress(i / len(todo), f"Listening for words... {i + 1} of {len(todo)}")
        try:
            a = max(0.0, float(m["start"]) - pad)
            x = ff.read_audio(path, a, float(m["end"]) + pad - a, track, SR)
            segs = [[round(a + s0, 2), round(a + s1, 2), t] for s0, s1, t in tr.transcribe(x)]
            m["text"] = " ".join(t for s0, s1, t in segs if s1 > m["start"] + 0.3 and s0 < m["end"] - 0.3)
            if pad:
                m["segs"] = segs
            m["text_done"] = True
        except Cancelled:
            raise
        except Exception as e:
            log.warning("transcribe failed at %.0f: %s", m["start"], e)
    if progress:
        progress(1.0, "Done")
