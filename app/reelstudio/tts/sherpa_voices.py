"""Newer offline voices, all run by sherpa-onnx on the CPU.

  Supertonic  (2026)  10 natural voices, very fast              ~85 MB
  Kitten      (2025)   8 small expressive voices                ~27 MB
  Matcha      (2024)   1 clear voice (LJSpeech) + Vocos vocoder ~130 MB
  Pocket      (2026)  copies a voice from a 5-15 s recording    ~98 MB  (custom voices)

Voice ids:  sherpa:<model>:<speaker number>     clone:<name>  (a Pocket voice made from a recording)
Needs sherpa-onnx 1.13.x: 1.13.2+ runs Supertonic 3 and Kitten v0.8; 2.0 dropped the espeak data folder
Kitten and Matcha rely on.
"""
import os
import re
import tarfile
import threading
import urllib.request
import wave

SHERPA_PREFIX = "sherpa:"
CLONE_PREFIX = "clone:"
BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"

F, M = "Female", "Male"
MODELS = {
    "supertonic": {
        "label": "Supertonic", "type": "Offline (Supertonic)", "archive": "sherpa-onnx-supertonic-tts-int8-2026-03-06",
        "mb": 85, "year": 2026,
        "voices": [("Aria", F), ("Bella", F), ("Cora", F), ("Dana", F), ("Eve", F),
                   ("Max", M), ("Neil", M), ("Owen", M), ("Paul", M), ("Ray", M)],
        "blurb": "newest, natural and very fast",
    },
    "supertonic3": {
        "label": "Supertonic 3", "type": "Offline (Supertonic)", "archive": "sherpa-onnx-supertonic-3-tts-int8-2026-05-11",
        "mb": 129, "year": 2026,
        "voices": [("Ada", F), ("Bree", F), ("Coco", F), ("Demi", F), ("Elle", F),
                   ("Felix", M), ("Gary", M), ("Hugo", M), ("Ian", M), ("Joel", M)],
        "blurb": "newest Supertonic: reads tricky text better, 31 languages",
    },
    "kitten": {
        "label": "Kitten", "type": "Offline (Kitten)", "archive": "kitten-nano-en-v0_2-fp16", "mb": 27, "year": 2025,
        "voices": [("Jack", M), ("Jill", F), ("Kurt", M), ("Kate", F), ("Liam", M), ("Lily", F), ("Mark", M),
                   ("Mia", F)],
        "blurb": "tiny, expressive, a bit robotic",
    },
    "kittenmini": {
        "label": "Kitten Mini", "type": "Offline (Kitten)", "archive": "kitten-mini-en-v0_8", "mb": 80, "year": 2026,
        "engine": "kitten",
        "voices": [("Jasper", M), ("Bella", F), ("Bruno", M), ("Luna", F), ("Hugo", M), ("Rosie", F), ("Leo", M),
                   ("Kiki", F)],
        "blurb": "newer, bigger Kitten (v0.8): more natural than Kitten, a little slower",
    },
    "matcha": {
        "label": "Matcha", "type": "Offline (Matcha)", "archive": "matcha-icefall-en_US-ljspeech", "mb": 131,
        "year": 2024, "extra": ("vocoder-models/vocos-22khz-univ.onnx", "vocos-22khz-univ.onnx"),
        "voices": [("Linda", F)], "blurb": "one very clear voice, fastest of all",
    },
    "pocket": {
        "label": "Pocket", "type": "Offline (Custom voices)", "archive": "sherpa-onnx-pocket-tts-int8-2026-01-26",
        "mb": 98, "year": 2026, "voices": [], "blurb": "copies any voice from a short recording (slower)",
    },
}
# Pocket comes with a sample voice, so it's usable before anyone imports their own
POCKET_SAMPLES = {"bria": "bria.wav"}
TYPES = list(dict.fromkeys(m["type"] for m in MODELS.values()))

try:
    import sherpa_onnx as so
    INSTALLED = True
except Exception:
    so = None
    INSTALLED = False


def model_of(vid):
    if vid.startswith(CLONE_PREFIX):
        return "pocket"
    if vid.startswith(SHERPA_PREFIX):
        return vid.split(":")[1]
    return None


def is_ours(vid):
    return vid.startswith((SHERPA_PREFIX, CLONE_PREFIX))


def kind_of(vid):
    m = model_of(vid)
    return MODELS[m]["type"] if m in MODELS else None


def clean_name(text):
    return re.sub(r"[^a-z0-9_-]", "", text.lower())[:16]


class SherpaVoices:
    def __init__(self, folder):
        self.folder = folder
        self.custom_dir = os.path.join(folder, "custom")
        os.makedirs(self.custom_dir, exist_ok=True)
        self.engines = {}
        self.locks = {k: threading.Lock() for k in MODELS}
        self.dl_lock = threading.Lock()
        self.refs = {}

    # ----- files ----- #
    def model_dir(self, key):
        return os.path.join(self.folder, MODELS[key]["archive"])

    def is_downloaded(self, key):
        d = self.model_dir(key)
        if not os.path.isdir(d) or not os.path.exists(os.path.join(d, ".ok")):
            return False
        extra = MODELS[key].get("extra")
        return not extra or os.path.exists(os.path.join(self.folder, extra[1]))

    def size_mb(self, key):
        return MODELS[key]["mb"]

    def _fetch(self, url, dest, progress, done_before, total):
        tmp = dest + ".part"
        req = urllib.request.Request(url, headers={"User-Agent": "ReelStudio-ChatTTS"})
        with urllib.request.urlopen(req, timeout=30) as r, open(tmp, "wb") as f:
            done = 0
            while True:
                chunk = r.read(512 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done_before + done, total)
        os.replace(tmp, dest)
        return done

    def download(self, key, progress=None):
        with self.dl_lock:
            if self.is_downloaded(key):
                return
            info = MODELS[key]
            total = info["mb"] * 1_000_000
            got = 0
            extra = info.get("extra")
            if extra and not os.path.exists(os.path.join(self.folder, extra[1])):
                got += self._fetch(BASE + extra[0], os.path.join(self.folder, extra[1]), progress, 0, total)
            arc = os.path.join(self.folder, info["archive"] + ".tar.bz2")
            self._fetch(BASE + "tts-models/" + info["archive"] + ".tar.bz2", arc, progress, got, total)
            with tarfile.open(arc, "r:bz2") as t:
                try:
                    t.extractall(self.folder, filter="data")
                except TypeError:
                    t.extractall(self.folder)
            os.remove(arc)
            open(os.path.join(self.model_dir(key), ".ok"), "w").close()

    # ----- voices ----- #
    def custom_voices(self):
        """[(name, path)] - imported recordings, plus Pocket's sample voice once it's downloaded."""
        out = []
        for f in sorted(os.listdir(self.custom_dir)):
            if f.lower().endswith(".wav"):
                out.append((f[:-4], os.path.join(self.custom_dir, f)))
        if self.is_downloaded("pocket"):
            for name, f in POCKET_SAMPLES.items():
                p = os.path.join(self.model_dir("pocket"), "test_wavs", f)
                if os.path.exists(p) and name not in dict(out):
                    out.append((name, p))
        return out

    def custom_path(self, name):
        return dict(self.custom_voices()).get(name)

    def library(self):
        """Library rows for every voice these engines have (downloaded or not)."""
        rows = []
        for key, info in MODELS.items():
            for i, (name, gender) in enumerate(info["voices"]):
                rows.append({"id": f"{SHERPA_PREFIX}{key}:{i}", "name": name, "accent": "English (US)",
                             "locale": "en-US", "gender": gender, "type": info["type"],
                             "quality": f"{info['label']} {info['year']}", "new": True})
        for name, path in self.custom_voices():
            sample = name in POCKET_SAMPLES and path.startswith(self.model_dir("pocket"))
            rows.append({"id": CLONE_PREFIX + name, "name": name.title(),
                         "accent": "sample custom voice" if sample else "your recording", "locale": "en-US",
                         "gender": "", "type": MODELS["pocket"]["type"], "quality": "Pocket 2026", "new": True})
        if not self.custom_voices():
            rows.append({"id": CLONE_PREFIX + "bria", "name": "Bria", "accent": "sample custom voice",
                         "locale": "en-US", "gender": F, "type": MODELS["pocket"]["type"], "quality": "Pocket 2026",
                         "new": True})
        return rows

    def label(self, vid):
        key = model_of(vid)
        if vid.startswith(CLONE_PREFIX):
            return f"{vid[len(CLONE_PREFIX):].title()}  ·  custom voice"
        try:
            name = MODELS[key]["voices"][int(vid.split(":")[2])][0]
        except (KeyError, IndexError, ValueError):
            return vid
        return f"{name}  ·  {MODELS[key]['label']}"

    def exists(self, vid):
        key = model_of(vid)
        if vid.startswith(CLONE_PREFIX):
            name = vid[len(CLONE_PREFIX):]
            return name in POCKET_SAMPLES or os.path.exists(os.path.join(self.custom_dir, name + ".wav"))
        try:
            return int(vid.split(":")[2]) < len(MODELS[key]["voices"])
        except (KeyError, IndexError, ValueError):
            return False

    # ----- making audio ----- #
    @staticmethod
    def threads():
        return max(1, min(4, (os.cpu_count() or 2) // 2))

    def engine(self, key):
        with self.locks[key]:
            if key in self.engines:
                return self.engines[key]
            if not INSTALLED:
                raise RuntimeError("the new voice engine (sherpa-onnx) isn't installed")
            d = self.model_dir(key)
            p = lambda n: os.path.join(d, n)
            m = so.OfflineTtsModelConfig(num_threads=self.threads(), provider="cpu")
            if key in ("supertonic", "supertonic3"):
                m.supertonic = so.OfflineTtsSupertonicModelConfig(
                    duration_predictor=p("duration_predictor.int8.onnx"), text_encoder=p("text_encoder.int8.onnx"),
                    vector_estimator=p("vector_estimator.int8.onnx"), vocoder=p("vocoder.int8.onnx"),
                    tts_json=p("tts.json"), unicode_indexer=p("unicode_indexer.bin"), voice_style=p("voice.bin"))
            elif MODELS[key].get("engine", key) == "kitten":
                model = next((f for f in ("model.fp16.onnx", "model.int8.onnx", "model.onnx") if os.path.exists(p(f))),
                             "model.onnx")
                m.kitten = so.OfflineTtsKittenModelConfig(model=p(model), voices=p("voices.bin"),
                                                          tokens=p("tokens.txt"), data_dir=p("espeak-ng-data"))
            elif key == "matcha":
                m.matcha = so.OfflineTtsMatchaModelConfig(
                    acoustic_model=p("model-steps-3.onnx"), vocoder=os.path.join(self.folder, MODELS[key]["extra"][1]),
                    tokens=p("tokens.txt"), data_dir=p("espeak-ng-data"))
            elif key == "pocket":
                m.pocket = so.OfflineTtsPocketModelConfig(
                    lm_flow=p("lm_flow.int8.onnx"), lm_main=p("lm_main.int8.onnx"), encoder=p("encoder.onnx"),
                    decoder=p("decoder.int8.onnx"), text_conditioner=p("text_conditioner.onnx"),
                    vocab_json=p("vocab.json"), token_scores_json=p("token_scores.json"))
            cfg = so.OfflineTtsConfig(model=m)
            if not cfg.validate():
                raise RuntimeError(f"the {MODELS[key]['label']} voice files look incomplete - delete "
                                   f"{d} and it downloads again")
            self.engines[key] = so.OfflineTts(cfg)
            return self.engines[key]

    def loaded(self, key):
        return key in self.engines

    def unload(self, key=None):
        for k in ([key] if key else list(self.engines)):
            self.engines.pop(k, None)

    def _reference(self, name):
        path = self.custom_path(name)
        if not path:
            raise RuntimeError(f"the custom voice '{name}' is missing - import it again")
        mtime = os.path.getmtime(path)
        hit = self.refs.get(name)
        if hit and hit[0] == mtime:
            return hit[1], hit[2]
        samples, sr = read_wav(path)
        samples = samples[:int(15 * sr)]  # more than ~15 s only slows it down
        self.refs[name] = (mtime, samples, sr)
        return samples, sr

    def synth(self, vid, text, rate, path, progress=None):
        key = model_of(vid)
        if not self.is_downloaded(key):
            self.download(key, progress)
        tts = self.engine(key)
        g = so.GenerationConfig()
        g.speed = max(0.5, min(2.0, 1 + rate / 100))
        if key == "pocket":
            samples, sr = self._reference(vid[len(CLONE_PREFIX):])
            g.reference_audio = samples
            g.reference_sample_rate = sr
        else:
            g.sid = int(vid.split(":")[2])
        out = tts.generate(text, g)
        write_wav(path, out.samples, out.sample_rate)
        return len(out.samples) / out.sample_rate

    # ----- custom voices ----- #
    def import_voice(self, src, name, ffmpeg):
        """Any audio or video file -> a clean 24 kHz mono recording (silence trimmed, 15 s max)."""
        import subprocess
        name = clean_name(name)
        if not name:
            raise ValueError("Give the voice a name (letters and numbers)")
        dest = os.path.join(self.custom_dir, name + ".wav")
        cmd = [ffmpeg, "-nostdin", "-y", "-v", "error", "-i", src, "-vn", "-ac", "1", "-ar", "24000",
               "-af", "silenceremove=start_periods=1:start_threshold=-45dB,loudnorm=I=-18:TP=-2,"
                      "atrim=0:15", dest]
        flags = 0x08000000 if os.name == "nt" else 0
        r = subprocess.run(cmd, capture_output=True, text=True, creationflags=flags, stdin=subprocess.DEVNULL,
                           timeout=120)
        if r.returncode != 0 or not os.path.exists(dest):
            raise RuntimeError((r.stderr or "ffmpeg failed").strip().splitlines()[-1])
        secs = wav_seconds(dest)
        if secs < 3:
            os.remove(dest)
            raise RuntimeError("That recording has under 3 seconds of speech - use 5-15 seconds of one "
                               "person talking clearly")
        self.refs.pop(name, None)
        return name, secs

    def save_recording(self, samples, sr, name):
        name = clean_name(name)
        dest = os.path.join(self.custom_dir, name + ".wav")
        write_wav(dest, samples, sr)
        return name

    def delete_custom(self, name):
        p = os.path.join(self.custom_dir, name + ".wav")
        if os.path.exists(p):
            os.remove(p)
        self.refs.pop(name, None)


def write_wav(path, samples, sr):
    import numpy as np
    pcm = (np.clip(np.asarray(samples, dtype="float32"), -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(pcm.tobytes())


def read_wav(path):
    import numpy as np
    with wave.open(path, "rb") as w:
        sr, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        data = w.readframes(w.getnframes())
    a = np.frombuffer(data, dtype="<i2" if width == 2 else "<i4").astype("float32")
    a /= 32768.0 if width == 2 else 2147483648.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    return a.tolist(), sr


def wav_seconds(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())
