"""Pull the voices out of game audio/music before transcribing (audio-separator)."""
import os

from reelstudio.engines.common import MODELS, report


def run(job):
    from audio_separator.separator import Separator
    opts = job.get("options") or {}
    out_dir = os.path.dirname(job["out"])
    model_file = opts.get("model_file") or "model_bs_roformer_ep_317_sdr_12.9755.ckpt"
    report(0.02, "Loading the voice isolation model (first run downloads it)…")
    sep = Separator(output_dir=out_dir, model_file_dir=os.path.join(MODELS, "separator"),
                    output_single_stem="Vocals", output_format="WAV")
    sep.load_model(model_filename=model_file)
    report(0.2, "Isolating voices…")
    files = sep.separate(job["audio"])
    vocals = None
    for f in files:
        p = f if os.path.isabs(f) else os.path.join(out_dir, f)
        if "vocal" in os.path.basename(p).lower():
            vocals = p
    if not vocals and files:
        vocals = files[0] if os.path.isabs(files[0]) else os.path.join(out_dir, files[0])
    if not vocals or not os.path.exists(vocals):
        raise RuntimeError("Voice isolation didn't produce a vocals file.")
    return {"vocals": vocals}
