"""Every speech engine Reel Studio knows about (metadata only — no heavy imports).

Local engines each live in their own Python environment (installed on demand
with uv), so their library versions can't clash. Cloud engines run inside the
app and only need an API key.
"""

TORCH_INDEX = "auto"   # uv picks the CUDA build of PyTorch that matches the GPU driver

# pip requirements per environment group
GROUPS = {
    "onnx": {
        "label": "Quick speaker detection (ONNX)",
        "size": "≈300 MB",
        "requirements": ["onnxruntime>=1.22", "sherpa-onnx>=1.12.30,<1.13", "soundfile", "numpy", "requests"],
    },
    "pyannote": {
        "label": "pyannote Community-1",
        "size": "≈4 GB (PyTorch with CUDA)",
        "requirements": ["pyannote.audio>=4.0", "soundfile", "numpy"],
        "torch": True,
    },
    "cohere": {
        "label": "Cohere Transcribe 2",
        "size": "≈4.5 GB (PyTorch with CUDA)",
        "requirements": [
            "transformers[torch,audio] @ https://github.com/huggingface/transformers/archive/refs/heads/main.zip",
            "torch", "accelerate", "huggingface_hub", "soundfile", "librosa", "sentencepiece", "protobuf"],
        "torch": True,
    },
    "separator": {
        "label": "Voice isolation (audio-separator)",
        "size": "≈4 GB (PyTorch with CUDA)",
        "requirements": ["audio-separator[gpu]>=0.30", "soundfile"],
        "torch": True,
    },
}

LANGS = {
    "auto": "Detect automatically", "en": "English", "es": "Spanish", "fr": "French", "de": "German",
    "it": "Italian", "pt": "Portuguese", "nl": "Dutch", "pl": "Polish", "ru": "Russian", "tr": "Turkish",
    "ar": "Arabic", "hi": "Hindi", "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "vi": "Vietnamese",
    "el": "Greek", "sv": "Swedish", "da": "Danish", "no": "Norwegian", "fi": "Finnish", "uk": "Ukrainian",
}

# kind: asr / diar / sep / align.  tier: recommended / new / experimental / cloud
ENGINES = {
    # ---------------------------------------------------------------- speech to text
    "cohere2": dict(
        kind="asr", tier="recommended", group="cohere", name="Cohere Transcribe 2 (Dec 2026)",
        models={"CohereLabs/cohere-transcribe-2.0": "Transcribe 2 — 2B, top of the open leaderboard",
                "CohereLabs/cohere-transcribe-2.0-nano": "Transcribe 2 Nano — 450M, faster"},
        default_model="CohereLabs/cohere-transcribe-2.0", words="native", speakers=False,
        gpu="≈6 GB VRAM (Nano ≈2 GB)",
        langs=["en", "ar", "de", "el", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh"],
        notes="Lowest English error rate of any open model as of December 2026, with built-in 10 ms "
              "word timings. 14 languages. Brand new: installs Transformers from its development branch."),
    # ---------------------------------------------------------------- speaker detection
    "sherpa": dict(
        kind="diar", tier="recommended", group="onnx", name="Quick (sherpa-onnx, no account needed)",
        notes="pyannote segmentation + TitaNet voice prints on the CPU. Good for 2–4 people."),
    "pyannote": dict(
        kind="diar", tier="recommended", group="pyannote", name="pyannote Community-1 (best open model)",
        needs_hf=True,
        notes="The best open speaker-detection model. Needs a free Hugging Face token and you must "
              "accept the model's terms once on its page."),
    # ---------------------------------------------------------------- voice isolation
    "roformer": dict(
        kind="sep", tier="recommended", group="separator", name="BS-RoFormer (best quality)",
        model_file="model_bs_roformer_ep_317_sdr_12.9755.ckpt",
        notes="Pulls voices out of loud game audio and music before transcribing. Big accuracy boost "
              "for chaotic clips."),
    "demucs": dict(
        kind="sep", tier="recommended", group="separator", name="Demucs v4 (htdemucs_ft)",
        model_file="htdemucs_ft.yaml", notes="Older but reliable voice/music separation."),
}


def engines(kind):
    return {k: v for k, v in ENGINES.items() if v["kind"] == kind}


def info(eid):
    return ENGINES.get(eid) or {}


def group_of(eid):
    return (ENGINES.get(eid) or {}).get("group")
