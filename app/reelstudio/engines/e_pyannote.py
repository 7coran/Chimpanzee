"""pyannote Community-1 (pyannote.audio 4) speaker detection."""
import os

from reelstudio.engines.common import load_audio, report, torch_device


def run(job):
    import torch
    from pyannote.audio import Pipeline
    opts = job.get("options") or {}
    token = opts.get("hf_token") or os.environ.get("HF_TOKEN")
    if not token:
        raise RuntimeError("pyannote needs a Hugging Face token (Tools → Transcription engines → Keys).")
    report(0.02, "Loading pyannote Community-1…")
    try:
        pipe = Pipeline.from_pretrained("pyannote/speaker-diarization-community-1", token=token)
    except Exception as e:
        raise RuntimeError("Couldn't load pyannote Community-1. Make sure you've accepted the model's "
                           "terms at huggingface.co/pyannote/speaker-diarization-community-1 with the "
                           f"same account as your token. ({e})")
    if pipe is None:
        raise RuntimeError("Access to pyannote/speaker-diarization-community-1 was refused: accept its "
                           "terms on Hugging Face first.")
    pipe.to(torch_device(opts))
    audio = load_audio(job["audio"])
    wav = torch.from_numpy(audio).unsqueeze(0)
    kw = {}
    n = int(opts.get("num_speakers") or 0)
    if n > 0:
        kw["num_speakers"] = n
    else:
        kw["min_speakers"], kw["max_speakers"] = 1, 6
    report(0.2, "Working out who's speaking…")
    out = pipe({"waveform": wav, "sample_rate": 16000}, **kw)
    ann = getattr(out, "exclusive_speaker_diarization", None) or getattr(out, "speaker_diarization", out)
    labels = {}
    turns = []
    for turn, _, spk in ann.itertracks(yield_label=True):
        if spk not in labels:
            labels[spk] = f"S{len(labels) + 1}"
        turns.append({"s": round(turn.start, 3), "e": round(turn.end, 3), "spk": labels[spk]})
    return {"turns": turns}
