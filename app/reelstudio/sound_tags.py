"""Name the non-speech sounds in a clip (laughing, screaming, groans, explosions...) so captions can show
them as small text, like subtitles for the hard of hearing.

Uses YAMNet (Google's AudioSet model, 521 kinds of sound). It's good at loud, distinct sounds - laughing,
screaming, explosions, applause, music - and unsure about close relatives (a groan vs a moan vs a sigh), so
these are only ever a best guess; double-click one on the editor's timeline to fix it."""
import numpy as np

# AudioSet name -> what the caption says (only sounds worth captioning)
NAMES = {
    "Laughter": "laughing", "Giggle": "giggling", "Belly laugh": "laughing", "Chuckle, chortle": "chuckles",
    "Snicker": "snickers", "Screaming": "screaming", "Shout": "shouting", "Yell": "yelling", "Bellow": "yelling",
    "Battle cry": "battle cry", "Whoop": "whooping", "Groan": "groans", "Grunt": "grunts", "Sigh": "sighs",
    "Gasp": "gasps", "Whimper": "whimpers", "Crying, sobbing": "crying", "Wail, moan": "moaning",
    "Cough": "coughs", "Sneeze": "sneezes", "Burping, eructation": "burps", "Hiccup": "hiccups",
    "Snoring": "snoring", "Breathing": "heavy breathing", "Whistling": "whistling", "Humming": "humming",
    "Singing": "singing", "Music": "music", "Explosion": "explosion", "Gunshot, gunfire": "gunshots",
    "Machine gun": "gunfire", "Fireworks": "fireworks", "Applause": "applause", "Cheering": "cheering",
    "Clapping": "clapping", "Bark": "dog barking", "Dog": "dog barking", "Meow": "cat meowing",
    "Knock": "knocking", "Shatter": "glass breaking", "Smash, crash": "crash", "Beep, bleep": "beep",
    "Alarm": "alarm", "Telephone bell ringing": "phone ringing", "Doorbell": "doorbell", "Fart": "fart",
    "Slap, smack": "slap", "Burst, pop": "pop", "Boom": "boom", "Siren": "siren", "Thunder": "thunder",
}
LOUD_ONLY = {"music", "heavy breathing", "beep"}   # only worth a caption when nothing else is going on
VOICE = {"laughing", "giggling", "chuckles", "snickers", "screaming", "shouting", "yelling", "battle cry",
         "whooping", "groans", "grunts", "sighs", "gasps", "whimpers", "crying", "moaning", "coughs", "sneezes",
         "burps", "hiccups", "snoring", "singing", "humming", "whistling"}


def tag(wav_path, words=(), min_score=0.3):
    """[(start, end, label)] for the sounds in a 16 kHz mono wav, skipping ones under speech
    (except laughing/screaming, which happen over talking too)."""
    import wave
    from .moments.sound_events import Tagger
    with wave.open(str(wav_path), "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1:
            raise RuntimeError("sound tags need 16 kHz mono audio")
        a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    t = Tagger(threads=2)
    times, sc = t.scores(a)
    if not len(times):
        return []
    idx = {n: i for i, n in enumerate(t.names)}
    cols = [(idx[n], lab) for n, lab in NAMES.items() if n in idx]
    speech_i = idx.get("Speech")
    raw = []
    for k, tc in enumerate(times):
        best_i, lab = max(cols, key=lambda c: sc[k, c[0]])
        s = float(sc[k, best_i])
        if s < (min_score if lab in VOICE else max(min_score, 0.5)):   # objects need to be clearer
            if speech_i is not None and sc[k, speech_i] > 0.6:
                raw.append((max(0.0, tc - 0.48), tc + 0.48, "indistinct", float(sc[k, speech_i])))
            continue
        if speech_i is not None and sc[k, speech_i] > s and lab not in ("laughing", "screaming", "shouting"):
            continue
        raw.append((max(0.0, tc - 0.48), tc + 0.48, lab, s))
    # join neighbouring slices with the same sound
    out = []
    for s, e, lab, sc_ in raw:
        if out and out[-1][2] == lab and s <= out[-1][1] + 0.1:
            out[-1][1] = e
        else:
            out.append([s, e, lab])
    spoken = [(float(w["s"]), float(w["e"])) for w in words if w.get("type", "word") == "word"]

    def under_speech(s, e):
        covered = sum(max(0.0, min(e, b) - max(s, a)) for a, b in spoken)
        return covered > 0.5 * (e - s)

    res = []
    for s, e, lab in out:
        if lab == "indistinct" and (under_speech(s, e) or any(a < e + 0.3 and b > s - 0.3 for a, b in spoken)):
            continue   # voice with words already captioned
        if lab == "indistinct" and e - s < 0.9:
            continue
        if lab in LOUD_ONLY and spoken:
            continue
        if under_speech(s, e) and lab not in ("laughing", "screaming", "shouting"):
            continue
        res.append((round(s, 2), round(e, 2), lab))
    return res


def as_words(tags, speaker="S1"):
    return [{"w": f"({lab})", "s": s, "e": e, "type": "event", "spk": speaker} for s, e, lab in tags]
