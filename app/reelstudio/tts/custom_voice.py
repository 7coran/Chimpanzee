"""Custom voices: copy a voice from a short recording (Pocket TTS)."""
import os
import shutil
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import sherpa_voices as sv

MEDIA = [("Audio or video", "*.wav *.mp3 *.m4a *.ogg *.flac *.aac *.mp4 *.mkv *.mov *.webm"), ("All files", "*.*")]


def find_ffmpeg(app):
    if app.embedded:
        try:
            from ..ffmpeg_tools import find_ffmpeg as ff
            return ff()[0]
        except Exception:
            pass
    return shutil.which("ffmpeg")


class CustomVoices:
    def __init__(self, app):
        self.app = app
        win = tk.Toplevel(app.root)
        self.win = win
        win.title("Custom voices - Chat TTS")
        win.geometry(app.px(640, 540))
        win.transient(app.root.winfo_toplevel())
        f = ttk.Frame(win, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Make a voice from a recording", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(f, wraplength=580, justify="left", text=(
            "Give it 5-15 seconds of one person talking clearly - no music, no one else talking. It copies the "
            "voice's sound and accent. Uses the Pocket engine (98 MB download the first time), which runs on the "
            "CPU and is slower than the other voices.\n\nOnly copy the voice of someone who's happy for you to.")
                  ).pack(anchor="w", pady=(4, 10))
        b = ttk.Frame(f)
        b.pack(fill="x")
        ttk.Button(b, text="From a file or clip…", style="Accent.TButton", command=self.from_file).pack(side="left")
        ttk.Button(b, text="● Record 10 s from my mic", command=self.record).pack(side="left", padx=6)
        self.state = tk.StringVar(value="")
        ttk.Label(f, textvariable=self.state).pack(anchor="w", pady=6)
        ttk.Label(f, text="Your custom voices").pack(anchor="w", pady=(6, 2))
        self.tree = ttk.Treeview(f, columns=("len",), show="tree headings", height=7)
        self.tree.heading("#0", text="Name")
        self.tree.heading("len", text="Recording")
        self.tree.column("len", width=110)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.hear())
        r = ttk.Frame(f)
        r.pack(fill="x", pady=(8, 0))
        ttk.Button(r, text="▶ Hear it", command=self.hear).pack(side="left")
        ttk.Button(r, text="＋ Add to my list", command=self.add).pack(side="left", padx=6)
        ttk.Button(r, text="Delete", command=self.delete).pack(side="left")
        ttk.Button(r, text="Close", command=win.destroy).pack(side="right")
        self.refresh()
        app.dark_title_bar(win)

    def refresh(self, select=None):
        self.tree.delete(*self.tree.get_children())
        for name, path in self.app.sherpa.custom_voices():
            try:
                secs = f"{sv.wav_seconds(path):.0f} s"
            except Exception:
                secs = "?"
            sample = path.startswith(self.app.sherpa.model_dir("pocket"))
            self.tree.insert("", "end", iid=name, text=name.title() + ("  (sample)" if sample else ""),
                             values=(secs,))
        if select and self.tree.exists(select):
            self.tree.selection_set(select)
            self.tree.see(select)

    def _name(self, suggestion):
        name = simpledialog.askstring("Custom voice", "Name for this voice (viewers type !voice <name>):",
                                      initialvalue=sv.clean_name(suggestion)[:12], parent=self.win)
        return sv.clean_name(name or "")

    def _done(self, name, secs):
        self.app.sherpa.refs.pop(name, None)
        self.state.set(f"✓ '{name}' made from {secs:.0f} s of speech. Press ▶ Hear it.")
        self.app.start_download("sherpa:pocket")
        threading.Thread(target=self.app.load_library, daemon=True).start()
        self.refresh(name)

    def from_file(self):
        src = filedialog.askopenfilename(parent=self.win, title="Pick a recording", filetypes=MEDIA)
        if not src:
            return
        name = self._name(os.path.splitext(os.path.basename(src))[0])
        if not name:
            return
        ff = find_ffmpeg(self.app)
        if not ff:
            messagebox.showinfo("Custom voice", "This needs FFmpeg - Reel Studio's Settings tab can download it.",
                                parent=self.win)
            return
        self.state.set("Cleaning up the recording…")

        def work():
            try:
                n, secs = self.app.sherpa.import_voice(src, name, ff)
                self.app.events.put(("call", lambda: self._done(n, secs)))
            except Exception as e:
                msg = str(e)
                self.app.events.put(("call", lambda: self.state.set(f"✗ {msg}")))
        threading.Thread(target=work, daemon=True).start()

    def record(self):
        try:
            import sounddevice as sd
        except Exception:
            messagebox.showinfo("Custom voice", "Recording needs the 'sounddevice' package. Use a file instead.",
                                parent=self.win)
            return
        name = self._name("myvoice")
        if not name:
            return
        mic = self.app.s.get("x_mic") or ""
        mic = None if (not mic or mic.startswith("Default")) else mic

        def work():
            try:
                for i in (3, 2, 1):
                    self.app.events.put(("call", lambda i=i: self.state.set(f"Recording starts in {i}…")))
                    time.sleep(1)
                self.app.events.put(("call", lambda: self.state.set("● Recording - talk normally for 10 seconds…")))
                audio = sd.rec(int(10 * 24000), samplerate=24000, channels=1, dtype="float32", device=mic)
                sd.wait()
                tmp = os.path.join(self.app.sherpa.custom_dir, f"_{name}_raw.wav")
                sv.write_wav(tmp, audio[:, 0], 24000)
                ff = find_ffmpeg(self.app)
                if ff:
                    try:
                        n, secs = self.app.sherpa.import_voice(tmp, name, ff)
                    finally:
                        os.remove(tmp)
                else:
                    os.replace(tmp, os.path.join(self.app.sherpa.custom_dir, name + ".wav"))
                    n, secs = name, 10.0
                self.app.events.put(("call", lambda: self._done(n, secs)))
            except Exception as e:
                msg = str(e) or e.__class__.__name__
                self.app.events.put(("call", lambda: self.state.set(f"✗ Couldn't record: {msg}")))
        threading.Thread(target=work, daemon=True).start()

    def sel(self):
        s = self.tree.selection()
        return s[0] if s else None

    def hear(self):
        name = self.sel()
        if name:
            self.state.set("Making a preview (the first one loads the engine, give it a few seconds)…")
            self.app.preview({"voice": sv.CLONE_PREFIX + name, "rate": 0, "pitch": 0})

    def add(self):
        name = self.sel()
        if not name:
            return
        from .chat_tts import VoiceDialog
        dlg = VoiceDialog(self.app, "Add a viewer voice", sv.CLONE_PREFIX + name, self.app.unique_name(name))
        if dlg.result:
            self.app.store_pack_entry(*dlg.result)
            self.app.refresh_library()

    def delete(self):
        name = self.sel()
        if not name:
            return
        if not os.path.exists(os.path.join(self.app.sherpa.custom_dir, name + ".wav")):
            messagebox.showinfo("Custom voice", "That's one of the samples that come with Pocket.", parent=self.win)
            return
        used = [n for n, e in self.app.data["pack"].items() if e["voice"] == sv.CLONE_PREFIX + name]
        if not messagebox.askyesno("Custom voice", f"Delete '{name}'?" + (
                f"\n\nThe viewer voice(s) {', '.join(used)} use it and will stop working." if used else ""),
                parent=self.win):
            return
        self.app.sherpa.delete_custom(name)
        threading.Thread(target=self.app.load_library, daemon=True).start()
        self.refresh()
