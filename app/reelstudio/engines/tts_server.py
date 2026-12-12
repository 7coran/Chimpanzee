"""High-quality TTS helper (runs in its own engine environment, stays running while Chat TTS uses it).
Reads one JSON request per line on stdin, writes one JSON answer per line on stdout:
  {"text", "out", "ref" (optional voice recording), "exaggeration"} -> {"ok": true} or {"error": "..."}"""
import json
import sys


def main():
    import soundfile as sf
    import torch
    from chatterbox.tts import ChatterboxTTS
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model = ChatterboxTTS.from_pretrained(device=dev)
    print(json.dumps({"ready": True, "device": dev}), flush=True)
    for line in sys.stdin:
        try:
            req = json.loads(line)
            kw = {"exaggeration": float(req.get("exaggeration", 0.5)), "cfg_weight": float(req.get("cfg", 0.5))}
            if req.get("ref"):
                kw["audio_prompt_path"] = req["ref"]
            with torch.inference_mode():
                wav = model.generate(req["text"], **kw)
            sf.write(req["out"], wav.squeeze(0).detach().cpu().numpy(), model.sr)
            print(json.dumps({"ok": True}), flush=True)
        except Exception as e:
            print(json.dumps({"error": f"{e.__class__.__name__}: {e}"[:400]}), flush=True)


if __name__ == "__main__":
    main()
