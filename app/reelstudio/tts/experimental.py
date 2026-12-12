"""Experimental Chat TTS features (switched on in Settings → Experimental)."""
import json
import math
import os
import threading
import time

MAX_SPEEDUP = 1.4      # fastest the backlog speed-up goes (fixed on purpose)


def backlog_speed(waiting):
    """How much faster to talk with `waiting` messages queued: normal up to 3, then +6% each, max 1.4x."""
    if waiting <= 3:
        return 1.0
    return min(MAX_SPEEDUP, 1.0 + 0.06 * (waiting - 3))


class MicGate:
    """Listens to the streamer's mic and says when they've stopped talking.

    Talking = the level is well above the room's background noise (learnt as it runs)."""

    QUIET_FOR = 0.6     # seconds of quiet that count as "stopped talking"
    MAX_WAIT = 8.0      # never hold a message longer than this

    def __init__(self, device=None):
        self.device = device
        self.stream = None
        self.level = -90.0
        self.floor = -60.0
        self.last_talk = 0.0
        self.error = None
        self.lock = threading.Lock()

    @staticmethod
    def devices():
        try:
            import sounddevice as sd
            return [d["name"] for d in sd.query_devices() if d.get("max_input_channels", 0) > 0]
        except Exception:
            return []

    def start(self):
        if self.stream:
            return True
        try:
            import numpy as np
            import sounddevice as sd

            def cb(indata, frames, t, status):
                rms = float(np.sqrt(np.mean(np.square(indata[:, 0], dtype="float64"))) + 1e-9)
                db = 20 * math.log10(rms)
                self.level = db
                # background noise: drops fast, rises slowly
                self.floor = db if db < self.floor else self.floor + 0.002 * (db - self.floor)
                if db > max(self.floor + 14, -48):
                    self.last_talk = time.time()

            dev = self.device
            if dev and dev not in self.devices():
                dev = None
            self.stream = sd.InputStream(device=dev or None, channels=1, samplerate=16000, blocksize=480,
                                         dtype="float32", callback=cb)
            self.stream.start()
            self.error = None
            return True
        except Exception as e:
            self.stream = None
            self.error = str(e) or e.__class__.__name__
            return False

    def stop(self):
        if self.stream:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
        self.stream = None

    def talking(self):
        return bool(self.stream) and time.time() - self.last_talk < self.QUIET_FOR

    def wait_quiet(self, stop_event=None):
        """Block until the streamer pauses (or MAX_WAIT). Returns seconds waited."""
        if not self.stream:
            return 0.0
        start = time.time()
        while self.talking() and time.time() - start < self.MAX_WAIT:
            if stop_event is not None and stop_event.is_set():
                break
            time.sleep(0.05)
        return time.time() - start


class SpamFilter:
    """Skip a message if the same text was read in the last 20 seconds (copypasta / emote walls)."""

    WINDOW = 20.0

    def __init__(self):
        self.recent = {}

    @staticmethod
    def key(text):
        return " ".join(text.lower().split())

    def is_repeat(self, text):
        now = time.time()
        self.recent = {k: t for k, t in self.recent.items() if now - t < self.WINDOW}
        k = self.key(text)
        if k in self.recent:
            return True
        self.recent[k] = now
        return False


class SpokenLog:
    """What was read out and when (wall clock), one JSON line each.

    Reel Studio uses it to caption chat TTS in local recordings that have no Twitch VOD/chat replay."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def add(self, login, display, text, voice, color=""):
        line = json.dumps({"t": round(time.time(), 2), "login": login, "name": display, "text": text,
                           "voice": voice, "color": color}, ensure_ascii=False)
        with self.lock:
            try:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError:
                pass


def read_spoken_log(path, start, end):
    """Entries spoken between two wall-clock times: [(t, name, text, color)]."""
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if start <= e.get("t", 0) <= end:
                out.append((e["t"], e.get("name") or e.get("login", ""), e.get("text", ""), e.get("color", "")))
    return out
