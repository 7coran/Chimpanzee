"""Runs one engine job inside that engine's own Python environment.

    python -m reelstudio.engines.worker job.json

job.json: {"engine": id, "task": asr|diar|sep|align, "audio": path, "options": {}, "out": path}
Progress goes to stdout as '@@P <0..1> <message>'; the result is written to job["out"].
"""
import importlib
import json
import sys
import traceback

from reelstudio.engines.common import report, write_result

MODULES = {
    "whisper": "e_whisper", "parakeet": "e_parakeet", "cohere2": "e_cohere", "qwen3": "e_qwen",
    "moss": "e_moss", "sherpa": "e_sherpa", "parakeet_cpu": "e_sherpa_asr", "pyannote": "e_pyannote", "roformer": "e_separator",
    "demucs": "e_separator", "qwen_aligner": "e_qwen",
}


def main():
    with open(sys.argv[1], "r", encoding="utf-8") as f:
        job = json.load(f)
    try:
        mod = importlib.import_module("reelstudio.engines." + MODULES[job["engine"]])
        report(0.0, "Loading the model…")
        result = mod.run(job)
        write_result(job["out"], result)
        report(1.0, "Done")
    except Exception as e:  # report a readable error to the app
        traceback.print_exc()
        msg = f"{type(e).__name__}: {e}"
        if "out of memory" in msg.lower():
            msg += "\nThe GPU ran out of memory: pick a smaller model or close other GPU apps."
        write_result(job["out"], {"error": msg})
        sys.exit(1)


if __name__ == "__main__":
    main()
