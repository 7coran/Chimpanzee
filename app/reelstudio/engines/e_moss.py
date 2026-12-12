"""MOSS-Transcribe-Diarize: transcript + speaker labels in one model."""
from reelstudio.engines.common import report, spread_words


def run(job):
    import torch
    from transformers import AutoModelForCausalLM, AutoProcessor
    from moss_transcribe_diarize import parse_transcript
    from moss_transcribe_diarize.inference_utils import (DEFAULT_PROMPT, build_transcription_messages,
                                                          generate_transcription, resolve_device)
    opts = job.get("options") or {}
    mid = opts.get("model") or "OpenMOSS-Team/MOSS-Transcribe-Diarize"
    device = resolve_device("cpu" if opts.get("device") == "cpu" else "auto")
    dtype = torch.bfloat16 if device.type == "cuda" else torch.float32
    report(0.02, "Loading MOSS-Transcribe-Diarize (first run downloads the model)…")
    try:
        model = AutoModelForCausalLM.from_pretrained(mid, trust_remote_code=True, dtype="auto",
                                                     attn_implementation="sdpa")
    except Exception:
        model = AutoModelForCausalLM.from_pretrained(mid, trust_remote_code=True, dtype="auto")
    model = model.to(dtype=dtype).to(device).eval()
    processor = AutoProcessor.from_pretrained(mid, trust_remote_code=True)
    prompt = DEFAULT_PROMPT
    vocab = (opts.get("vocabulary") or "").strip()
    if vocab:
        prompt = DEFAULT_PROMPT + "热词提示：" + vocab
    report(0.2, "Transcribing and detecting speakers…")
    messages = build_transcription_messages(job["audio"], prompt=prompt)
    result = generate_transcription(model, processor, messages, max_new_tokens=8192, do_sample=False,
                                    device=device, dtype=dtype)
    words = []
    for seg in parse_transcript(result["text"]):
        spk = str(seg.speaker or "S01")
        words += spread_words(seg.text, float(seg.start), float(seg.end), spk=spk)
    return {"language": "", "words": words, "timing": "segments"}
