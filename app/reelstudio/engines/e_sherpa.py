"""Speaker detection with sherpa-onnx (pyannote segmentation 3.0 + TitaNet), CPU, no account."""
import os
import tarfile

from reelstudio.engines.common import MODELS, load_audio, report

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
SEG_URL = f"{BASE}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2"
EMB_CANDIDATES = [
    f"{BASE}/speaker-recongition-models/nemo_en_titanet_small.onnx",
    f"{BASE}/speaker-recongition-models/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx",
    f"{BASE}/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx",
]


def _download(url, dst):
    import requests
    tmp = dst + ".part"
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    os.replace(tmp, dst)


def _models():
    root = os.path.join(MODELS, "sherpa")
    os.makedirs(root, exist_ok=True)
    seg = os.path.join(root, "sherpa-onnx-pyannote-segmentation-3-0", "model.onnx")
    if not os.path.exists(seg):
        report(0.02, "Downloading the speaker segmentation model…")
        tb = os.path.join(root, "seg.tar.bz2")
        _download(SEG_URL, tb)
        with tarfile.open(tb) as t:
            t.extractall(root)
        os.remove(tb)
    emb = None
    for url in EMB_CANDIDATES:
        p = os.path.join(root, url.rsplit("/", 1)[1])
        if os.path.exists(p):
            emb = p
            break
    if emb is None:
        report(0.05, "Downloading the voice-print model…")
        last = None
        for url in EMB_CANDIDATES:
            p = os.path.join(root, url.rsplit("/", 1)[1])
            try:
                _download(url, p)
                emb = p
                break
            except Exception as e:
                last = e
        if emb is None:
            raise RuntimeError(f"Couldn't download a voice-print model: {last}")
    return seg, emb


def run(job):
    import sherpa_onnx
    opts = job.get("options") or {}
    seg, emb = _models()
    n = int(opts.get("num_speakers") or 0)
    cfg = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=seg),
            num_threads=max(1, (os.cpu_count() or 4) // 2)),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=emb,
                                                              num_threads=max(1, (os.cpu_count() or 4) // 2)),
        clustering=sherpa_onnx.FastClusteringConfig(num_clusters=n if n > 0 else -1,
                                                    threshold=float(opts.get("threshold", 0.6))),
        min_duration_on=0.25, min_duration_off=0.4)
    if not cfg.validate():
        raise RuntimeError("The speaker-detection models didn't load correctly.")
    sd = sherpa_onnx.OfflineSpeakerDiarization(cfg)
    audio = load_audio(job["audio"], sd.sample_rate)
    report(0.15, "Working out who's speaking…")

    def cb(done, total, arg=None):
        report(0.15 + 0.85 * done / max(1, total), "Working out who's speaking…")
        return 0

    result = sd.process(audio, callback=cb).sort_by_start_time()
    turns = [{"s": round(r.start, 3), "e": round(r.end, 3), "spk": f"S{int(r.speaker) + 1}"} for r in result]
    return {"turns": turns}
