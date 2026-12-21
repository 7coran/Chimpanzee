"""Cloud speech-to-text engines (run inside the app; they only need an API key)."""
import os
import time

from ..util import Cancelled

TIMEOUT = 300


def _lang(opts):
    lang = (opts or {}).get("language")
    return None if lang in (None, "", "auto") else lang


def _vocab(opts):
    return [v.strip() for v in ((opts or {}).get("vocabulary") or "").split(",") if v.strip()][:100]


def _check(r, who):
    if r.status_code in (401, 403):
        raise RuntimeError(f"{who} rejected the API key (check it in Transcription → Keys).")
    if r.status_code == 429:
        raise RuntimeError(f"{who} says you've hit a rate limit or run out of credit.")
    if r.status_code >= 400:
        raise RuntimeError(f"{who} error {r.status_code}: {r.text[:300]}")


def run(engine, audio, opts, key, progress=None, cancel=None):
    import requests
    if not key:
        raise RuntimeError("No API key set for this engine (Tools → Transcription engines → Keys).")
    p = progress or (lambda f, m: None)
    model = (opts or {}).get("model")
    if engine == "elevenlabs":
        p(0.1, "Uploading to ElevenLabs…")
        data = {"model_id": model or "scribe_v2", "diarize": "true", "timestamps_granularity": "word",
                "tag_audio_events": "true"}
        if _lang(opts):
            data["language_code"] = _lang(opts)
        n = int(opts.get("num_speakers") or 0)
        if n > 0:
            data["num_speakers"] = str(n)
        vocab = _vocab(opts)
        files = [("file", (os.path.basename(audio), open(audio, "rb"), "audio/wav"))]
        for v in vocab:
            files.append(("keyterms", (None, v[:50])))
        try:
            r = requests.post("https://api.elevenlabs.io/v1/speech-to-text", headers={"xi-api-key": key},
                              data=data, files=files, timeout=TIMEOUT)
        finally:
            files[0][1][1].close()
        _check(r, "ElevenLabs")
        js = r.json()
        words = []
        for w in (js.get("words") or []):
            typ = w.get("type", "word")
            if typ == "spacing":
                continue
            t = (w.get("text") or "").strip()
            if not t:
                continue
            words.append({"w": t, "s": float(w.get("start") or 0), "e": float(w.get("end") or 0),
                          "spk": w.get("speaker_id") or "S1",
                          "type": "event" if typ == "audio_event" else "word"})
        return {"language": js.get("language_code", ""), "words": words}

    if engine == "assemblyai":
        h = {"authorization": key}
        p(0.05, "Uploading to AssemblyAI…")
        with open(audio, "rb") as f:
            r = requests.post("https://api.assemblyai.com/v2/upload", headers=h, data=f, timeout=TIMEOUT)
        _check(r, "AssemblyAI")
        body = {"audio_url": r.json()["upload_url"], "speaker_labels": True, "punctuate": True,
                "format_text": True}
        if _lang(opts):
            body["language_code"] = _lang(opts)
        else:
            body["language_detection"] = True
        n = int(opts.get("num_speakers") or 0)
        if n > 0:
            body["speakers_expected"] = n
        if _vocab(opts):
            body["word_boost"] = _vocab(opts)
        r = requests.post("https://api.assemblyai.com/v2/transcript", headers=h, json=body, timeout=60)
        _check(r, "AssemblyAI")
        tid = r.json()["id"]
        t0 = time.time()
        while True:
            if cancel and cancel.cancelled:
                raise Cancelled()
            time.sleep(2)
            r = requests.get(f"https://api.assemblyai.com/v2/transcript/{tid}", headers=h, timeout=60)
            _check(r, "AssemblyAI")
            js = r.json()
            if js.get("status") == "completed":
                break
            if js.get("status") == "error":
                raise RuntimeError(f"AssemblyAI: {js.get('error')}")
            p(min(0.9, 0.2 + (time.time() - t0) / 120), "AssemblyAI is transcribing…")
        words = [{"w": w["text"], "s": w["start"] / 1000, "e": w["end"] / 1000,
                  "spk": "S" + str(w.get("speaker") or "A")} for w in (js.get("words") or [])]
        return {"language": js.get("language_code", ""), "words": words}

    if engine == "deepgram":
        params = [("model", model or "nova-3"), ("smart_format", "true"), ("punctuate", "true"),
                  ("diarize", "true")]
        if _lang(opts):
            params.append(("language", _lang(opts)))
        else:
            params.append(("detect_language", "true"))
        for v in _vocab(opts):
            params.append(("keyterm", v))
        p(0.1, "Sending to Deepgram…")
        with open(audio, "rb") as f:
            r = requests.post("https://api.deepgram.com/v1/listen", params=params,
                              headers={"Authorization": f"Token {key}", "Content-Type": "audio/wav"},
                              data=f, timeout=TIMEOUT)
        _check(r, "Deepgram")
        js = r.json()
        ch = js["results"]["channels"][0]
        alt = ch["alternatives"][0]
        words = [{"w": w.get("punctuated_word") or w["word"], "s": float(w["start"]), "e": float(w["end"]),
                  "spk": f"S{int(w.get('speaker') or 0) + 1}"} for w in (alt.get("words") or [])]
        return {"language": ch.get("detected_language", ""), "words": words}

    if engine in ("openai", "groq"):
        url = ("https://api.openai.com/v1/audio/transcriptions" if engine == "openai"
               else "https://api.groq.com/openai/v1/audio/transcriptions")
        model = model or ("gpt-4o-transcribe-diarize" if engine == "openai" else "whisper-large-v3-turbo")
        diar = "diarize" in model
        data = {"model": model}
        if diar:
            data["response_format"] = "diarized_json"
            data["chunking_strategy"] = "auto"
        else:
            data["response_format"] = "verbose_json"
            data["timestamp_granularities[]"] = "word"
            if _vocab(opts):
                data["prompt"] = "Names and terms: " + ", ".join(_vocab(opts))
        if _lang(opts):
            data["language"] = _lang(opts)
        p(0.1, f"Sending to {'OpenAI' if engine == 'openai' else 'Groq'}…")
        with open(audio, "rb") as f:
            r = requests.post(url, headers={"Authorization": f"Bearer {key}"}, data=data,
                              files={"file": (os.path.basename(audio), f, "audio/wav")}, timeout=TIMEOUT)
        _check(r, "OpenAI" if engine == "openai" else "Groq")
        js = r.json()
        if diar:
            from .common import spread_words
            words = []
            for seg in (js.get("segments") or []):
                words += spread_words(seg.get("text", ""), float(seg["start"]), float(seg["end"]),
                                      spk=str(seg.get("speaker") or "A"))
            return {"language": js.get("language", ""), "words": words, "timing": "segments"}
        words = [{"w": w["word"].strip(), "s": float(w["start"]), "e": float(w["end"])}
                 for w in (js.get("words") or []) if w.get("word", "").strip()]
        if words:
            from .common import attach_punctuation
            words = attach_punctuation(js.get("text", ""), words)
        return {"language": js.get("language", ""), "words": words}
    raise RuntimeError(f"Unknown cloud engine {engine}")
