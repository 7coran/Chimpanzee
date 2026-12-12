"""Cohere Transcribe 2 / 2 Nano with native word timestamps (transformers)."""
import os

from reelstudio.engines.common import report, torch_device


def run(job):
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
    opts = job.get("options") or {}
    mid = opts.get("model") or "CohereLabs/cohere-transcribe-2.0"
    token = opts.get("hf_token") or os.environ.get("HF_TOKEN") or None
    dev = torch_device(opts)
    dtype = torch.bfloat16 if dev.type == "cuda" else torch.float32
    report(0.02, "Loading Cohere Transcribe 2 (first run downloads the model)…")
    processor = AutoProcessor.from_pretrained(mid, token=token)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(mid, token=token, dtype=dtype).to(dev).eval()
    lang = opts.get("language")
    lang = None if lang in (None, "", "auto") else lang
    align_lang = lang or "en"
    report(0.2, "Transcribing…")
    inputs = processor.apply_transcription_request(job["audio"], language=lang)
    inputs = inputs.to(model.device, dtype=model.dtype)
    chunk_index = inputs.get("audio_chunk_index") if hasattr(inputs, "get") else None
    with torch.inference_mode():
        # as in the model card: all processor outputs go to generate()
        out = model.generate(**inputs, return_alignment_logits=True, max_new_tokens=1024, do_sample=False)
    seqs = out.sequences
    texts = processor.batch_decode(seqs, skip_special_tokens=True) if hasattr(processor, "batch_decode") \
        else processor.decode(seqs, skip_special_tokens=True)
    if isinstance(texts, str):
        texts = [texts]
    report(0.8, "Timing words…")
    kw = {"language": align_lang}
    if chunk_index is not None:
        kw["audio_chunk_index"] = chunk_index
    ts = processor.align_word_timestamps(texts, out.alignment_logits, inputs["attention_mask"], **kw)
    words = []
    first = ts[0] if isinstance(ts, (list, tuple)) else ts
    for ch in first.get("chunks", []):
        s, e = ch["timestamp"]
        t = (ch.get("text") or "").strip()
        if t and s is not None and e is not None:
            words.append({"w": t, "s": round(float(s), 3), "e": round(float(e), 3)})
    missing = first.get("unaligned_words") or []
    if missing:
        report(None, f"{len(missing)} words couldn't be timed and were skipped.")
    return {"language": lang or "", "words": words}
