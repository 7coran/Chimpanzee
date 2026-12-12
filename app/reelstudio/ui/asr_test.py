"""Window: run every installed speech engine on one of your clips and read what each one heard, side by side,
with how long it took - so you can pick by the result, not by our test scores."""
import shutil
import time
import tkinter as tk
import uuid
from tkinter import messagebox, ttk

from .. import envs, ffmpeg_tools, paths
from ..engines.registry import ENGINES, group_of


def asr_engines():
    return [eid for eid, e in ENGINES.items() if e.get("kind") == "asr" and e.get("tier") != "cloud"]


class AsrTest:
    def __init__(self, app):
        self.app = app
        w = self.win = tk.Toplevel(app.root)
        w.title("Speech engines - try them on a clip")
        try:
            k = max(1.0, float(app.root.tk.call("tk", "scaling")) / 1.3333)
        except Exception:
            k = 1.0
        w.geometry(f"{int(1180 * k)}x{int(700 * k)}")
        f = ttk.Frame(w, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Which speech engine hears your stream best?", style="Title.TLabel").pack(anchor="w")
        ttk.Label(f, style="Muted.TLabel", wraplength=int(1100 * k), justify="left",
                  text="Runs every installed engine on the clip, on this PC, and shows what each one heard and how "
                       "long it took. Words that differ from the others are easy to spot side by side.").pack(
            anchor="w", pady=(4, 10))
        row = ttk.Frame(f)
        row.pack(fill="x")
        ttk.Label(row, text="Clip").pack(side="left")
        ready = sorted([p for p in app.projects.values() if (p.get("info") or {}).get("has_audio")],
                       key=lambda p: -(p.get("added") or 0))
        self.clips = {p["name"][:60]: p["id"] for p in ready}
        sel = next(iter(app.clips.selected()), None)
        self.clip = tk.StringVar(value=next((n for n, i in self.clips.items() if i == sel), next(iter(self.clips), "")))
        cb = ttk.Combobox(row, textvariable=self.clip, values=list(self.clips), state="readonly", width=56)
        cb.pack(side="left", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: self._fill())
        self.run_btn = ttk.Button(row, text="▶ Run them", style="Accent.TButton", command=self.run)
        self.run_btn.pack(side="left")
        missing = [e for e in asr_engines() if not envs.is_installed(group_of(e))]
        if missing:
            ttk.Button(row, text=f"Install the other {len(missing)}…", command=app.install_all_engines).pack(
                side="left", padx=6)
        self.msg = ttk.Label(f, style="Muted.TLabel")
        self.msg.pack(side="bottom", anchor="w", pady=(8, 0))
        ttk.Button(f, text="Close", command=w.destroy).pack(side="bottom", anchor="e")
        self.cols = ttk.Frame(f)
        self.cols.pack(fill="both", expand=True, pady=(10, 0))
        self._fill()

    def _proj(self):
        return self.app.projects.get(self.clips.get(self.clip.get(), ""))

    def _fill(self):
        for c in self.cols.winfo_children():
            c.destroy()
        p = self._proj()
        if not p:
            ttk.Label(self.cols, text="No clips with sound yet.").pack(anchor="w")
            return
        res = p.get("asr_tests") or {}
        cur = self.app.settings.get("asr_engine")
        shown = [e for e in asr_engines() if e in res] or [e for e in asr_engines()
                                                             if envs.is_installed(group_of(e))]
        for i, eid in enumerate(shown):
            self.cols.columnconfigure(i, weight=1, uniform="c")
            r = res.get(eid)
            name = ENGINES[eid]["name"].split(" (")[0].split(" —")[0]
            box = ttk.LabelFrame(self.cols, text=f" {name}{'  ✓ in use' if eid == cur else ''} ", padding=6)
            box.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            self.cols.rowconfigure(0, weight=1)
            ttk.Label(box, style="Muted.TLabel", text=(f"{len(r['text'].split())} words · took {r['secs']:.0f} s"
                                                      if r else "not run on this clip yet")).pack(anchor="w")
            t = tk.Text(box, wrap="word", height=10, relief="flat", padx=8, pady=6, font=("Segoe UI", 10))
            from . import theme
            theme.style_text(t)
            t.pack(fill="both", expand=True, pady=(4, 0))
            t.insert("1.0", r["text"] if r else "")
            t.configure(state="disabled")
            ttk.Button(box, text="Use this one", command=lambda e=eid: self.use(e)).pack(anchor="w", pady=(6, 0))

    def run(self):
        p = self._proj()
        if not p or self.app.guard("the test"):
            return
        todo = [e for e in asr_engines() if envs.is_installed(group_of(e))]
        if not todo:
            messagebox.showinfo("Reel Studio", "No speech engine is installed yet.", parent=self.win)
            return
        settings = self.app.settings
        self.run_btn.state(["disabled"])

        def work(job, progress):
            from ..transcribe import run_worker
            out = {}
            d = paths.WORK_DIR / f"asrtest-{uuid.uuid4().hex[:6]}"
            d.mkdir(parents=True, exist_ok=True)
            try:
                wav = ffmpeg_tools.extract_audio(p["source"], d / "audio.wav")
                for i, eid in enumerate(todo):
                    progress(i / len(todo), f"Listening with {ENGINES[eid]['name'].split(' (')[0]}…")
                    opts = {"model": (settings.get("asr_model") or {}).get(eid) or ENGINES[eid].get("default_model"),
                            "language": settings.get("language", "auto"), "vocabulary": settings.get("vocabulary", ""),
                            "device": settings.get("device", "auto"), "hf_token": settings.api_key("huggingface"),
                            "num_speakers": 0}
                    t0 = time.time()
                    try:
                        r = run_worker(eid, "asr", wav, opts, d, lambda f, m: None, job.cancel, None,
                                       settings.api_key("huggingface"))
                        text = " ".join(str(w.get("w", "")).strip() for w in r.get("words") or [])
                    except Exception as e:
                        text = f"(didn't work: {str(e)[:160]})"
                    out[eid] = {"text": text, "secs": time.time() - t0}
            finally:
                shutil.rmtree(d, ignore_errors=True)
            return out

        def done(job):
            p["asr_tests"] = dict(p.get("asr_tests") or {}, **job.result)
            self.app.save_project(p)
            if self.win.winfo_exists():
                self.run_btn.state(["!disabled"])
                self.msg.configure(text="Done.")
                self._fill()

        def fail(job, e):
            if self.win.winfo_exists():
                self.run_btn.state(["!disabled"])
                self.msg.configure(text=f"✗ {str(e)[:140]}")

        self.msg.configure(text="Running - the bar at the top of Reel Studio shows how far along.")
        self.app.jobs.submit("speech", f"Speech engine test on {p['name']}", work, p["id"], done, fail)

    def use(self, eid):
        self.app.settings.set("asr_engine", eid)
        try:
            self.app.engines.refresh()
        except Exception:
            pass
        self._fill()
        self.msg.configure(text=f"{ENGINES[eid]['name'].split(' (')[0]} is now used for new captions.")
