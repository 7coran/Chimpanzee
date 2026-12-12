"""NVIDIA Parakeet TDT via onnx-asr (ONNX Runtime, CUDA when available)."""
from reelstudio.engines.common import report, setup_cuda, want_cuda


def _providers(opts):
    import onnxruntime as ort
    if want_cuda(opts) and "CUDAExecutionProvider" in ort.get_available_providers():
        try:
            if hasattr(ort, "preload_dlls"):
                ort.preload_dlls()
        except Exception:
            pass
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]
    return ["CPUExecutionProvider"]


def run(job):
    setup_cuda()
    import onnx_asr
    opts = job.get("options") or {}
    name = opts.get("model") or "nemo-parakeet-tdt-0.6b-v2"
    prov = _providers(opts)
    report(0.02, "Loading Parakeet…")
    model = onnx_asr.load_model(name, providers=prov)
    vad = onnx_asr.load_vad("silero")
    asr = model.with_timestamps().with_vad(vad)
    words = []
    report(0.1, "Transcribing…")
    for seg in asr.recognize(job["audio"]):
        toks = seg.tokens or []
        starts = seg.timestamps or []
        ends = getattr(seg, "end_timestamps", None) or []
        cur = None
        for i, tok in enumerate(toks):
            t0 = seg.start + (starts[i] if i < len(starts) else 0)
            t1 = seg.start + (ends[i] if i < len(ends) and ends[i] is not None else
                              (starts[i + 1] if i + 1 < len(starts) else (seg.end - seg.start)))
            if tok.startswith(" ") or cur is None:
                if cur and cur["w"].strip():
                    words.append(cur)
                cur = {"w": tok.strip(), "s": round(t0, 3), "e": round(t1, 3)}
            else:
                cur["w"] += tok
                cur["e"] = round(t1, 3)
        if cur and cur["w"].strip():
            words.append(cur)
        report(min(0.98, 0.1 + seg.end / 120.0), f"Transcribing… {int(seg.end)}s")
    for w in words:
        if w["e"] <= w["s"]:
            w["e"] = round(w["s"] + 0.08, 3)
    return {"language": "", "words": words}
