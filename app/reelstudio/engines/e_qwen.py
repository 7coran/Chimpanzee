"""Qwen3-ASR with the Qwen3 ForcedAligner, and the aligner on its own for
re-timing another engine's words."""
from reelstudio.engines.common import attach_punctuation, report, torch_device

ALIGNER = "Qwen/Qwen3-ForcedAligner-0.6B"
NAMES = {"en": "English", "zh": "Chinese", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian",
         "pt": "Portuguese", "ja": "Japanese", "ko": "Korean", "ru": "Russian", "ar": "Arabic",
         "nl": "Dutch", "pl": "Polish", "tr": "Turkish", "vi": "Vietnamese", "hi": "Hindi", "el": "Greek",
         "sv": "Swedish", "da": "Danish", "fi": "Finnish", "uk": "Ukrainian", "no": "Norwegian"}


def _items(ts):
    if ts is None:
        return []
    items = getattr(ts, "items", ts)
    out = []
    for it in items:
        if isinstance(it, (list, tuple)) and it and hasattr(it[0], "text"):
            out.extend(it)
        else:
            out.append(it)
    return out


def run(job):
    import torch
    opts = job.get("options") or {}
    dev = torch_device(opts)
    dtype = torch.bfloat16 if dev.type == "cuda" else torch.float32
    dmap = "cuda:0" if dev.type == "cuda" else "cpu"
    lang = opts.get("language")
    lang_name = NAMES.get(lang) if lang not in (None, "", "auto") else None
    if job["engine"] == "qwen_aligner":
        return _align(job, opts, dtype, dmap, lang_name)
    from qwen_asr import Qwen3ASRModel
    report(0.02, "Loading Qwen3-ASR (first run downloads the model)…")
    model = Qwen3ASRModel.from_pretrained(
        opts.get("model") or "Qwen/Qwen3-ASR-1.7B", dtype=dtype, device_map=dmap,
        max_inference_batch_size=4, max_new_tokens=2048,
        forced_aligner=ALIGNER, forced_aligner_kwargs=dict(dtype=dtype, device_map=dmap))
    report(0.25, "Transcribing…")
    vocab = (opts.get("vocabulary") or "").strip()
    res = model.transcribe(audio=job["audio"], context=vocab, language=lang_name, return_time_stamps=True)[0]
    items = [{"w": it.text, "s": round(float(it.start_time), 3), "e": round(float(it.end_time), 3)}
             for it in _items(res.time_stamps) if (it.text or "").strip()]
    words = attach_punctuation(res.text, items)
    return {"language": res.language or "", "words": words}


def _align(job, opts, dtype, dmap, lang_name):
    """Re-time existing words. Words are aligned line by line inside their rough
    window so speaker labels and line breaks are kept."""
    from qwen_asr import Qwen3ForcedAligner
    from reelstudio.engines.common import load_audio
    report(0.02, "Loading Qwen3 ForcedAligner…")
    model = Qwen3ForcedAligner.from_pretrained(ALIGNER, dtype=dtype, device_map=dmap)
    audio = load_audio(job["audio"])
    sr = 16000
    words = opts.get("words") or []
    # group into lines (same speaker, small gaps), align each line within a padded window
    lines, cur = [], []
    for w in words:
        if cur and (w.get("spk") != cur[-1].get("spk") or w["s"] - cur[-1]["e"] > 1.0 or len(cur) > 40):
            lines.append(cur)
            cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    out = []
    for li, line in enumerate(lines):
        a = max(0.0, line[0]["s"] - 0.4)
        b = min(len(audio) / sr, line[-1]["e"] + 0.4)
        text = " ".join(w["w"] for w in line)
        try:
            res = model.align(audio=(audio[int(a * sr):int(b * sr)], sr), text=text,
                              language=lang_name or "English")[0]
            items = [{"w": it.text, "s": round(a + float(it.start_time), 3), "e": round(a + float(it.end_time), 3)}
                     for it in _items(res) if (it.text or "").strip()]
            items = attach_punctuation(text, items)
            if len(items) == len(line):
                out.extend(dict(o, w=i["w"], s=i["s"], e=i["e"]) for o, i in zip(line, items))
            else:  # couldn't map one-to-one: keep the originals
                out.extend(line)
        except Exception as e:
            report(None, f"Couldn't re-time line {li + 1}: {e}")
            out.extend(line)
        report(0.1 + 0.9 * (li + 1) / len(lines), f"Re-timing words… {li + 1}/{len(lines)}")
    return {"words": out}
