"""Sound-event tagging with YAMNet (AudioSet, 521 classes) running on ONNX Runtime.

The log-mel front end follows the original TensorFlow YAMNet exactly (16 kHz, 25 ms
periodic Hann window, 10 ms hop, 512-point FFT, 64 HTK mel bands 125-7500 Hz,
log(mel + 0.001), 0.96 s patches).
"""
import csv
import numpy as np

from . import paths

SR = 16000
WIN, HOP, NFFT = 400, 160, 512
PATCH, PATCH_HOP = 96, 48          # frames: 0.96 s window, 0.48 s hop

# Groups of AudioSet classes that matter for clips. Names must match yamnet_class_map.csv.
GROUPS = {
    "laugh": ["Laughter", "Giggle", "Belly laugh", "Chuckle, chortle", "Snicker"],
    "scream": ["Screaming", "Shout", "Yell", "Battle cry", "Children shouting", "Whoop", "Bellow"],
    "cheer": ["Cheering", "Applause", "Crowd", "Clapping"],
    "boom": ["Explosion", "Gunshot, gunfire", "Machine gun", "Burst, pop", "Boom", "Fireworks",
             "Artillery fire", "Eruption", "Smash, crash", "Glass", "Shatter"],
    "music": ["Music"],
    "speech": ["Speech", "Conversation", "Narration, monologue"],
}


def _hz_to_mel(f):
    return 1127.0 * np.log1p(np.asarray(f, dtype=np.float64) / 700.0)


def mel_matrix(n_mels=64, n_bins=NFFT // 2 + 1, sr=SR, lo=125.0, hi=7500.0):
    lin = np.linspace(0.0, sr / 2.0, n_bins)[1:]
    spec_mel = _hz_to_mel(lin)[:, None]
    edges = np.linspace(_hz_to_mel(lo), _hz_to_mel(hi), n_mels + 2)
    lower, center, upper = edges[:-2], edges[1:-1], edges[2:]
    ls = (spec_mel - lower) / (center - lower)
    us = (upper - spec_mel) / (upper - center)
    w = np.maximum(0.0, np.minimum(ls, us))
    return np.vstack([np.zeros((1, n_mels)), w]).astype(np.float32)


_MEL = None
_WINDOW = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(WIN) / WIN)).astype(np.float32)


def log_mel(wave):
    """wave: float32 mono 16 kHz. Returns [frames, 64]."""
    global _MEL
    if _MEL is None:
        _MEL = mel_matrix()
    if len(wave) < WIN:
        wave = np.pad(wave, (0, WIN - len(wave)))
    n = 1 + (len(wave) - WIN) // HOP
    frames = np.lib.stride_tricks.as_strided(
        wave, shape=(n, WIN), strides=(wave.strides[0] * HOP, wave.strides[0]))
    spec = np.abs(np.fft.rfft(frames * _WINDOW, n=NFFT)).astype(np.float32)
    return np.log(spec @ _MEL + 0.001)


class Tagger:
    def __init__(self, threads=0):
        import onnxruntime as ort
        so = ort.SessionOptions()
        if threads:
            so.intra_op_num_threads = threads
        self.sess = ort.InferenceSession(str(paths.MODELS_DIR / "yamnet.onnx"), so,
                                         providers=["CPUExecutionProvider"])
        with open(paths.MODELS_DIR / "yamnet_class_map.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.names = [r["display_name"] for r in rows]
        idx = {n: i for i, n in enumerate(self.names)}
        self.groups = {g: [idx[n] for n in names if n in idx] for g, names in GROUPS.items()}
        self.group_order = list(GROUPS)

    def patch_scores(self, patches, batch=256):
        """patches [N, 96, 64] -> group scores [N, len(GROUPS)] (max over each group's classes)."""
        out = []
        for i in range(0, len(patches), batch):
            b = np.ascontiguousarray(patches[i:i + batch], dtype=np.float32)[:, None]
            sc = self.sess.run(None, {"patches": b})[0]
            out.append(np.stack([sc[:, self.groups[g]].max(axis=1) for g in self.group_order], axis=1))
        return np.concatenate(out) if out else np.zeros((0, len(self.group_order)), np.float32)

    def scores(self, wave, batch=256):
        """Returns (times[N] centre seconds, scores[N, 521])."""
        mel = log_mel(wave)
        n = max(0, 1 + (len(mel) - PATCH) // PATCH_HOP)
        if n == 0:
            return np.zeros(0), np.zeros((0, 521), np.float32)
        patches = np.lib.stride_tricks.as_strided(
            mel, shape=(n, PATCH, mel.shape[1]), strides=(mel.strides[0] * PATCH_HOP, mel.strides[0], mel.strides[1]))
        out = []
        for i in range(0, n, batch):
            b = np.ascontiguousarray(patches[i:i + batch])[:, None]
            out.append(self.sess.run(None, {"patches": b})[0])
        times = (np.arange(n) * PATCH_HOP + PATCH / 2) * HOP / SR
        return times, np.concatenate(out)

    def group_scores(self, scores):
        return {g: scores[:, ix].max(axis=1) if ix else np.zeros(len(scores)) for g, ix in self.groups.items()}
