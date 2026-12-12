"""High-quality voices (Chatterbox): a large AI model on the graphics card. Much more natural than the small
offline voices, but each message takes a second or more to make and it uses several GB of graphics memory,
so it's for a few special voices, not everyone in chat. It runs in its own engine environment and stays
loaded while Chat TTS is open."""
import json
import os
import subprocess
import threading

PREFIX = "hq:"
TYPE = "High quality (Chatterbox)"
GROUP = "chatterbox"
WARNING = ("High-quality voices run a large AI model on your graphics card.\n\n"
           "• Each message takes about 1-3 seconds to make on a recent NVIDIA card (much longer without one)\n"
           "• It uses 3-5 GB of graphics memory while Chat TTS is open, which can slow a game or OBS\n"
           "• The first message after starting takes longer while the model loads\n\n"
           "Best for a few special voices (a spotlight viewer, an exclusive voice), not everyone in chat.")


class HQVoices:
    def __init__(self, sherpa=None):
        self.sherpa = sherpa
        self.proc = None
        self.lock = threading.Lock()
        self.device = ""

    @staticmethod
    def installed():
        try:
            from reelstudio import envs
            return envs.is_installed(GROUP)
        except Exception:
            return False

    def library(self):
        out = [{"id": PREFIX + "chatterbox", "name": "Chatterbox", "accent": "English (natural, expressive)",
                "locale": "en-US", "gender": "Female", "type": TYPE, "new": True}]
        for name, _path in (self.sherpa.custom_voices() if self.sherpa else []):
            out.append({"id": f"{PREFIX}chatterbox:{name}", "name": f"{name} (Chatterbox copy)",
                        "accent": "Copied from your recording", "locale": "en-US", "gender": "", "type": TYPE,
                        "new": True})
        return out

    def _ref(self, vid):
        parts = vid.split(":", 2)
        if len(parts) < 3 or not self.sherpa:
            return None
        return dict(self.sherpa.custom_voices()).get(parts[2])

    def _start(self):
        from reelstudio import envs
        server = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engines",
                              "tts_server.py")
        env = envs.worker_env({})
        self.proc = subprocess.Popen([str(envs.python_path(GROUP)), "-X", "utf8", "-u", server],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, encoding="utf-8", env=env,
                                     creationflags=0x08000000 if os.name == "nt" else 0)
        for line in self.proc.stdout:   # the first start downloads the model (about 3 GB)
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("ready"):
                self.device = d.get("device", "")
                return
        raise RuntimeError("The high-quality voice engine didn't start (details in the log).")

    def synth(self, vid, text, path):
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            req = {"text": text, "out": path, "ref": self._ref(vid) or "", "exaggeration": 0.5}
            self.proc.stdin.write(json.dumps(req) + "\n")
            self.proc.stdin.flush()
            line = self.proc.stdout.readline()
            if not line:
                self.proc = None
                raise RuntimeError("The high-quality voice engine stopped.")
            d = json.loads(line)
            if d.get("error"):
                raise RuntimeError(d["error"])

    def shutdown(self):
        if self.proc:
            try:
                self.proc.kill()
            except Exception:
                pass
            self.proc = None
