"""Finding voices that sound the same: each voice says the same line, a voice-print model (the one the
who's-talking detector uses) turns each into a fingerprint, and voices whose fingerprints nearly match are
grouped - keep one of each group and the list gets shorter without losing any real variety."""
import os
import subprocess
import threading
import tkinter as tk
import urllib.request
import wave
from tkinter import messagebox, ttk

import numpy as np

LINE = "Okay chat, that was genuinely the funniest thing I have seen all week, I can't breathe."
URLS = ["https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
        "nemo_en_titanet_small.onnx",
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
        "wespeaker_en_voxceleb_resnet34_LM.onnx"]
SAME = 0.82          # fingerprints this close (cosine) sound like the same person to most listeners


def _model(data_dir, progress=None):
    for u in URLS:
        p = os.path.join(data_dir, "voiceprint-" + u.rsplit("/", 1)[1])
        if os.path.exists(p):
            return p
    last = None
    for u in URLS:
        p = os.path.join(data_dir, "voiceprint-" + u.rsplit("/", 1)[1])
        try:
            if progress:
                progress("Downloading the voice-print model (once, about 40 MB)…")
            urllib.request.urlretrieve(u, p + ".part")
            os.replace(p + ".part", p)
            return p
        except Exception as e:
            last = e
    raise RuntimeError(f"Couldn't download the voice-print model: {last}")


def _pcm16k(path, ffmpeg):
    """Any audio file -> mono 16 kHz float32."""
    r = subprocess.run([ffmpeg, "-v", "error", "-i", path, "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                       capture_output=True, timeout=60, creationflags=0x08000000 if os.name == "nt" else 0)
    return np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768.0


def fingerprints(app, entries, progress, cancel=lambda: False):
    """{voice id: unit vector}. entries: list of voice entries (dicts with 'voice')."""
    import sherpa_onnx as so
    from . import chat_tts as ct
    model = _model(ct.DATA_DIR, progress)
    ex = so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(model=model, num_threads=2))
    try:
        from reelstudio import ffmpeg_tools
        ff = ffmpeg_tools.ffmpeg()
    except Exception:
        ff = "ffmpeg"
    out = {}
    for i, e in enumerate(entries):
        if cancel():
            break
        progress(f"Listening to voice {i + 1} of {len(entries)}: {e.get('label') or e['voice']}")
        try:
            path = app.speaker.make_audio(dict(e, rate=0, pitch=0), LINE)
            x = _pcm16k(path, ff)
            try:
                os.remove(path)
            except OSError:
                pass
            if len(x) < 16000:
                continue
            st = ex.create_stream()
            st.accept_waveform(16000, x)
            st.input_finished()
            v = np.array(ex.compute(st), np.float32)
            out[e["voice"] + f"#{e.get('speaker', 0)}"] = (v / (np.linalg.norm(v) + 1e-9), e)
        except Exception as err:
            progress(f"Skipped {e['voice']}: {err}")
    return out


def groups(prints, same=SAME):
    """Lists of entries that sound alike (only groups of 2+), most alike first."""
    keys = list(prints)
    if len(keys) < 2:
        return []
    M = np.stack([prints[k][0] for k in keys])
    sim = M @ M.T
    seen, out = set(), []
    for i in range(len(keys)):
        if i in seen:
            continue
        g = [i] + [j for j in range(i + 1, len(keys)) if j not in seen and sim[i, j] >= same]
        if len(g) > 1:
            seen.update(g)
            score = float(np.mean([sim[a, b] for a in g for b in g if a < b]))
            out.append((score, [prints[keys[k]][1] for k in g]))
    out.sort(key=lambda x: -x[0])
    return out


class SimilarWindow:
    """Runs the check over the voices in the list and shows the look-alikes with play buttons."""

    def __init__(self, app):
        self.app = app
        w = self.win = tk.Toplevel(app.root)
        w.title("Voices that sound the same - Chat TTS")
        w.geometry(app.px(760, 620))
        f = ttk.Frame(w, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Voices that sound the same", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        ttk.Label(f, foreground="#8a8a8a", wraplength=700, justify="left",
                  text="Each voice in your list says the same line, and voices that sound like the same person "
                       "are grouped. Keep one from each group to make the list shorter without losing variety. "
                       "Online voices need the internet; it takes a few seconds per voice.").pack(anchor="w",
                                                                                                   pady=(2, 8))
        row = ttk.Frame(f)
        row.pack(fill="x")
        self.go = ttk.Button(row, text="▶ Check my list", command=self.run)
        self.go.pack(side="left")
        ttk.Label(row, text="  How alike").pack(side="left")
        self.same = tk.DoubleVar(value=SAME)
        ttk.Scale(row, from_=0.70, to=0.95, variable=self.same, length=140,
                  command=lambda e: self.show()).pack(side="left", padx=6)
        ttk.Label(row, text="(right = only near-identical)", foreground="#8a8a8a").pack(side="left")
        self.msg = ttk.Label(f, text="")
        self.msg.pack(anchor="w", pady=(6, 6))
        cv = tk.Canvas(f, highlightthickness=0)
        sb = ttk.Scrollbar(f, orient="vertical", command=cv.yview)
        self.body = ttk.Frame(cv)
        self.body.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.create_window((0, 0), window=self.body, anchor="nw")
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.prints = {}
        self.stop = False
        w.protocol("WM_DELETE_WINDOW", self.close)

    def run(self):
        entries = [dict(e, label=name) for name, e in self.app.data["pack"].items() if not e.get("disabled")]
        if len(entries) < 2:
            self.msg.configure(text="Add a few voices first.")
            return
        self.go.state(["disabled"])

        def work():
            try:
                self.prints = fingerprints(self.app, entries,
                                           lambda m: self.app.root.after(0, lambda: self.msg.configure(text=m)),
                                           lambda: self.stop)
                self.app.root.after(0, self.show)
            except Exception as err:
                msg = f"Couldn't check: {err}"
                self.app.root.after(0, lambda: self.msg.configure(text=msg))
            finally:
                self.app.root.after(0, lambda: self.go.state(["!disabled"]))

        threading.Thread(target=work, daemon=True).start()

    def show(self):
        for c in self.body.winfo_children():
            c.destroy()
        if not self.prints:
            return
        gs = groups(self.prints, float(self.same.get()))
        self.msg.configure(text=f"{len(gs)} group(s) of voices that sound alike, out of {len(self.prints)} "
                                "voices checked." if gs else f"None of the {len(self.prints)} voices sound alike "
                                                             "at this setting.")
        for score, members in gs:
            box = ttk.LabelFrame(self.body, text=f" {int(score * 100)}% alike ", padding=6)
            box.pack(fill="x", pady=4, padx=(0, 8))
            for e in members:
                r = ttk.Frame(box)
                r.pack(fill="x", pady=1)
                ttk.Button(r, text="▶", width=3, command=lambda e=e: self.app.preview(
                    {k: v for k, v in e.items() if k != "label"}, LINE)).pack(side="left")
                ttk.Label(r, text=e.get("label") or e["voice"], width=28).pack(side="left", padx=6)
                ttk.Label(r, text=e["voice"], foreground="#8a8a8a").pack(side="left")
                ttk.Button(r, text="Remove from my list", command=lambda e=e, r=r: self.remove(e, r)).pack(
                    side="right")

    def remove(self, e, row):
        name = e.get("label")
        if name in self.app.data["pack"] and messagebox.askyesno("Chat TTS", f"Take '{name}' off your list?",
                                                                 parent=self.win):
            del self.app.data["pack"][name]
            self.app.save()
            try:
                self.app.refresh_pack()
            except Exception:
                pass
            row.destroy()

    def close(self):
        self.stop = True
        self.win.destroy()
