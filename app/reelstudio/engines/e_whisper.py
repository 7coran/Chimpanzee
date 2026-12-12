"""faster-whisper (CTranslate2) with word timestamps and the built-in VAD."""
import os

from reelstudio.engines.common import MODELS, load_audio, report, setup_cuda, want_cuda


def run(job):
    setup_cuda()
    from faster_whisper import WhisperModel
    opts = job.get("options") or {}
    name = opts.get("model") or "large-v3-turbo"
    root = os.path.join(MODELS, "whisper")
    model = None
    if want_cuda(opts):
        try:
            model = WhisperModel(name, device="cuda", compute_type="float16", download_root=root)
        except Exception as e:  # no CUDA / missing DLLs: fall back to CPU
            report(None, f"GPU not available for Whisper ({e}); using the CPU.")
    if model is None:
        model = WhisperModel(name, device="cpu", compute_type="int8", download_root=root)
    lang = opts.get("language")
    lang = None if lang in (None, "", "auto") else lang
    vocab = (opts.get("vocabulary") or "").strip()
    report(0.05, "Transcribing…")
    # Give faster-whisper the samples rather than the file: its own decoder (PyAV)
    # breaks with newer PyAV releases ("unexpected keyword argument 'metadata_errors'").
    audio = load_audio(job["audio"], 16000)
    segments, info = model.transcribe(
        audio, language=lang, word_timestamps=True, vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 300, "speech_pad_ms": 200},
        beam_size=5, condition_on_previous_text=False,
        initial_prompt=(f"Gaming clip. Names and terms: {vocab}." if vocab else None),
        hotwords=vocab or None, hallucination_silence_threshold=2.0)
    words = []
    dur = max(1.0, float(info.duration or 1))
    for seg in segments:
        for w in seg.words or []:
            t = w.word.strip()
            if t:
                words.append({"w": t, "s": round(w.start, 3), "e": round(w.end, 3),
                              "p": round(float(w.probability), 3)})
        report(0.05 + 0.95 * min(1.0, seg.end / dur), f"Transcribing… {int(seg.end)}s / {int(dur)}s")
    return {"language": info.language, "words": words}
