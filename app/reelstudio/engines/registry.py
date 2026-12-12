"""Every speech engine Reel Studio knows about (metadata only — no heavy imports).

Local engines each live in their own Python environment (installed on demand
with uv), so their library versions can't clash. Cloud engines run inside the
app and only need an API key.
"""

TORCH_INDEX = "auto"   # uv picks the CUDA build of PyTorch that matches the GPU driver

# pip requirements per environment group
GROUPS = {
    "whisper": {
        "label": "Whisper (faster-whisper)",
        "size": "≈1.5 GB incl. CUDA libraries",
        "requirements": ["faster-whisper>=1.2", "nvidia-cublas-cu12", "nvidia-cudnn-cu12>=9,<10",
                         "soundfile", "numpy"],
    },
    "onnx": {    # speaker detection only: small, runs on the processor
        "label": "Parakeet int8 + quick speaker detection (ONNX)",
        "size": "≈300 MB",
        "requirements": ["onnxruntime>=1.22", "sherpa-onnx>=1.13.2,<1.14", "soundfile", "numpy", "requests"],
    },
    "parakeet": {
        "label": "Parakeet (ONNX)",
        "size": "≈1.5 GB incl. CUDA libraries",
        "requirements": ["onnx-asr[hub]>=0.13", "onnxruntime-gpu[cuda,cudnn]>=1.22", "soundfile", "numpy",
                         "requests"],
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
    "qwen": {
        "label": "Qwen3-ASR + Qwen3 ForcedAligner",
        "size": "≈4.5 GB (PyTorch with CUDA)",
        "requirements": ["qwen-asr>=0.0.6", "torch", "soundfile"],
        "torch": True,
    },
    "moss": {
        "label": "MOSS-Transcribe-Diarize",
        "size": "≈4.5 GB (PyTorch with CUDA)",
        "requirements": [
            "moss-transcribe-diarize[torch-runtime] @ "
            "https://github.com/OpenMOSS/MOSS-Transcribe-Diarize/archive/refs/heads/main.zip",
            "soundfile"],
        "torch": True,
    },
    "chatterbox": {   # Chat TTS's high-quality voices (not a speech-to-text engine)
        "label": "Chatterbox high-quality voices",
        "size": "≈4.5 GB (PyTorch with CUDA)",
        "requirements": ["chatterbox-tts>=0.1.2", "soundfile"],
        "torch": True,
        "tts": True,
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

# kind: asr / diar / sep / align.  tier (speech engines): best / tested / cloud. tested = how it did in our test
ENGINES = {
    # ---------------------------------------------------------------- speech to text
    "cohere2": dict(
        kind="asr", tier="best", tested="1st of 8 in our test on the channel's clips (score 99.3): most words right, tight timing. ~20 s per minute of clip.", group="cohere", name="Cohere Transcribe 2 (Dec 2026)",
        models={"CohereLabs/cohere-transcribe-2.0": "Transcribe 2 — 2B, top of the open leaderboard",
                "CohereLabs/cohere-transcribe-2.0-nano": "Transcribe 2 Nano — 450M, faster"},
        default_model="CohereLabs/cohere-transcribe-2.0", words="native", speakers=False,
        gpu="≈6 GB VRAM (Nano ≈2 GB)",
        langs=["en", "ar", "de", "el", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh"],
        notes="Lowest English error rate of any open model as of December 2026, with built-in 10 ms "
              "word timings. 14 languages. Brand new: installs Transformers from its development branch."),
    "whisper": dict(
        kind="asr", tier="tested", tested="5th (92.7, large-v3): 99 languages but the loosest word timing. large-v3 turbo scored 68.8 (skipped half a clip).", group="whisper", name="Whisper (faster-whisper)",
        models={"large-v3-turbo": "large-v3 turbo — fast and very good (recommended)",
                "large-v3": "large-v3 — slower, most robust on noisy audio",
                "distil-large-v3.5": "Distil-Whisper v3.5 — English only, fastest",
                "medium": "medium — for older GPUs", "small": "small — CPU friendly"},
        default_model="large-v3-turbo", words="native", speakers=False, gpu="≈3–5 GB VRAM",
        notes="The dependable all-rounder: 99 languages, word timings, built-in silence filter. "
              "Vocabulary hints help with names and game terms."),
    "parakeet": dict(
        kind="asr", tier="tested", tested="85.5: on the graphics card it added words nobody said.", group="parakeet", name="NVIDIA Parakeet TDT 0.6B",
        models={"nemo-parakeet-tdt-0.6b-v2": "v2 — English, most accurate Parakeet",
                "nemo-parakeet-tdt-0.6b-v3": "v3 — 25 European languages, auto language"},
        default_model="nemo-parakeet-tdt-0.6b-v2", words="native", speakers=False, gpu="≈2 GB VRAM",
        notes="Extremely fast and accurate with tight word timings. Doesn't invent words in silence "
              "the way Whisper sometimes does."),
    "parakeet_cpu": dict(
        kind="asr", tier="tested", tested="4th (95.1, v2): no graphics card needed, fastest (~6 s per minute). v3 scored 91.7 (dropped sentences).", group="onnx", name="Parakeet int8 (fast on any PC)",
        models={"parakeet-v2-int8": "v2 int8 — English", "parakeet-v3-int8": "v3 int8 — 25 European languages"},
        default_model="parakeet-v2-int8", words="native", speakers=False, gpu="none needed (CPU)",
        notes="Parakeet squeezed down to run on the processor: a 30-second clip transcribes in a few "
              "seconds with no graphics card. Smallest download, a good first engine."),
    "qwen3": dict(
        kind="asr", tier="tested", tested="2nd (97.1): almost as accurate, best timing, but ~45 s per minute - about twice as slow.", group="qwen", name="Qwen3-ASR + ForcedAligner",
        models={"Qwen/Qwen3-ASR-1.7B": "1.7B — most accurate", "Qwen/Qwen3-ASR-0.6B": "0.6B — lighter"},
        default_model="Qwen/Qwen3-ASR-1.7B", words="aligner", speakers=False, gpu="≈6 GB VRAM",
        notes="Alibaba's ASR (Jan 2026): 52 languages and dialects, strong on fast or slurred speech. "
              "Word timings come from the Qwen3 ForcedAligner."),
    "moss": dict(
        kind="asr", tier="tested", tested="3rd (96.0): accurate and tells voices apart itself. Experimental.", group="moss", name="MOSS-Transcribe-Diarize 0.9B",
        models={"OpenMOSS-Team/MOSS-Transcribe-Diarize": "0.9B"},
        default_model="OpenMOSS-Team/MOSS-Transcribe-Diarize", words="segments", speakers=True,
        gpu="≈4 GB VRAM",
        notes="One model that writes the transcript AND works out who said what (won the INTERSPEECH "
              "2026 MLC-SLM challenge). It times whole lines, so turn on the word re-timer for tight "
              "word highlights."),
    # ---------------------------------------------------------------- cloud
    "elevenlabs": dict(
        kind="asr", tier="cloud", tested="Not tested (cloud, needs a paid API key).", name="ElevenLabs Scribe v2", key="elevenlabs",
        models={"scribe_v2": "Scribe v2"}, default_model="scribe_v2", words="native", speakers=True,
        notes="Top-ranked cloud transcription with speakers, word timings and sound tags like (laughter)."),
    "assemblyai": dict(
        kind="asr", tier="cloud", tested="Not tested (cloud, needs a paid API key).", name="AssemblyAI Universal", key="assemblyai",
        models={"best": "Best available model"}, default_model="best", words="native", speakers=True,
        notes="Very accurate cloud transcription with strong speaker labels."),
    "deepgram": dict(
        kind="asr", tier="cloud", tested="Not tested (cloud, needs a paid API key).", name="Deepgram Nova-3", key="deepgram",
        models={"nova-3": "Nova-3"}, default_model="nova-3", words="native", speakers=True,
        notes="Fast cloud transcription with speaker labels; generous free credit."),
    "openai": dict(
        kind="asr", tier="cloud", tested="Not tested (cloud, needs a paid API key).", name="OpenAI", key="openai",
        models={"gpt-4o-transcribe-diarize": "GPT-4o Transcribe Diarize — speakers, line timings",
                "whisper-1": "whisper-1 — word timings, no speakers"},
        default_model="gpt-4o-transcribe-diarize", words="mixed", speakers=True,
        notes="GPT-4o diarize labels speakers but times whole lines (word re-timer recommended)."),
    "groq": dict(
        kind="asr", tier="cloud", tested="Not tested (cloud, needs a paid API key).", name="Groq (Whisper large-v3 turbo)", key="groq",
        models={"whisper-large-v3-turbo": "whisper-large-v3-turbo", "whisper-large-v3": "whisper-large-v3"},
        default_model="whisper-large-v3-turbo", words="native", speakers=False,
        notes="Whisper in the cloud at huge speed; free tier available."),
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
    # ---------------------------------------------------------------- word re-timing
    "qwen_aligner": dict(
        kind="align", tier="new", group="qwen", name="Qwen3 ForcedAligner",
        notes="Re-times every word against the audio. Use with engines that only give line timings."),
}


def engines(kind):
    return {k: v for k, v in ENGINES.items() if v["kind"] == kind}


def info(eid):
    return ENGINES.get(eid) or {}


def group_of(eid):
    return (ENGINES.get(eid) or {}).get("group")
