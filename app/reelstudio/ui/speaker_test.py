"""Window: test the who's-talking detectors on a clip whose speakers you've checked."""
import tkinter as tk
from tkinter import messagebox, ttk

from .. import envs, speaker_test
from ..engines.registry import ENGINES, group_of
from ..util import fmt_time

TIP = ("Pick a clip with a few people talking. Open it in the editor (Transcript tab) and make sure every line "
       "has the right person - that's the answer the detectors are marked against. Then tick the box and run.")


class SpeakerTest:
    def __init__(self, app):
        self.app = app
        win = self.win = tk.Toplevel(app.root)
        win.title("Who's-talking test - Reel Studio")
        try:
            k = max(1.0, float(app.root.tk.call("tk", "scaling")) / 1.3333)
        except Exception:
            k = 1.0
        win.geometry(f"{int(800 * k)}x{int(470 * k)}")
        # not tied on top of the main window, so the editor can be used next to it
        f = ttk.Frame(win, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Which detector tells voices apart best?", style="Title.TLabel").pack(anchor="w")
        ttk.Label(f, text=TIP, style="Muted.TLabel", wraplength=720, justify="left").pack(anchor="w", pady=(4, 10))
        row = ttk.Frame(f)
        row.pack(fill="x")
        ttk.Label(row, text="Clip").pack(side="left")
        self.clips = self._clips()
        self.clip = tk.StringVar(value=next(iter(self.clips), ""))
        cb = ttk.Combobox(row, textvariable=self.clip, state="readonly", width=56, values=list(self.clips))
        cb.pack(side="left", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: self._clip_changed())
        ttk.Button(row, text="Check its speakers…", command=self._open).pack(side="left")
        self.ok = tk.BooleanVar()
        self.ok_cb = ttk.Checkbutton(f, text="The speakers on this clip are right (use them as the answer)",
                                     variable=self.ok, command=self._ok_changed)
        self.ok_cb.pack(anchor="w", pady=(8, 0))
        self.info = ttk.Label(f, style="Muted.TLabel")
        self.info.pack(anchor="w", pady=(2, 8))
        cols = (("engine", "Detector", 280), ("acc", "Words given to the right person", 230),
                ("found", "People found", 100), ("time", "Took", 60))
        self.tree = ttk.Treeview(f, columns=[c[0] for c in cols], show="headings", height=6)
        for c, t, w in cols:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w" if c == "engine" else "center")
        self.tree.pack(fill="both", expand=True)
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(10, 0))
        self.msg = ttk.Label(b, style="Muted.TLabel")
        self.msg.pack(side="left")
        ttk.Button(b, text="Close", command=win.destroy).pack(side="right")
        self.run_btn = ttk.Button(b, text="Run the test", style="Accent.TButton", command=self.run)
        self.run_btn.pack(side="right", padx=6)
        self._clip_changed()

    def _clips(self):
        """Clips with captions and two or more people, most people (then most changes of speaker) first."""
        out = []
        for p in self.app.projects.values():
            n = len(speaker_test.real_speakers(p))
            if n >= 2:
                ws = speaker_test._words(p)
                changes = sum(1 for a, b in zip(ws, ws[1:]) if a.get("spk") != b.get("spk"))
                out.append((-(n * 100 + changes), f"{p['name'][:50]}  ({n} people, {changes} changes)", p["id"]))
        return {label: pid for _, label, pid in sorted(out)}

    def _proj(self):
        return self.app.projects.get(self.clips.get(self.clip.get(), ""))

    def _clip_changed(self):
        p = self._proj()
        self.ok.set(bool(p and p.get("speakers_checked")))
        self._fill()
        if not p:
            self.info.configure(text="No clips with two or more people yet.")

    def _ok_changed(self):
        p = self._proj()
        if p:
            p["speakers_checked"] = bool(self.ok.get())
            self.app.save_project(p)
            self._fill()

    def _open(self):
        p = self._proj()
        if p:
            self.app.open_in_editor(p["id"])
            try:
                self.app.edit.tabs.select(3)   # Transcript
            except Exception:
                pass
            self.app.root.deiconify()
            self.app.root.lift()
            self.app.root.focus_force()

    def _fill(self):
        self.tree.delete(*self.tree.get_children())
        p = self._proj()
        if not p:
            return
        names = [(p["transcript"]["speakers"].get(s) or {}).get("name", s) for s in speaker_test.real_speakers(p)]
        self.info.configure(text=f"Answer: {len(names)} people - {', '.join(names)}"
                            if self.ok.get() else "Tick the box once the speakers on this clip are right.")
        done = {r["engine"]: r for r in (p.get("speaker_tests") or [])}
        for eid in speaker_test.detectors():
            e = ENGINES[eid]
            r = done.get(eid)
            installed = envs.is_installed(group_of(eid))
            self.tree.insert("", "end", iid=eid, values=(
                e["name"], f"{r['accuracy']}%" if r else ("—" if installed else "not installed"),
                f"{r['found']} (really {r['real']})" if r else "", fmt_time(r["seconds"]) if r else ""))

    def run(self):
        p = self._proj()
        if not p:
            return
        if not self.ok.get():
            messagebox.showinfo("Reel Studio", "First check the speakers on this clip and tick the box - "
                                               "otherwise there's nothing to mark the detectors against.",
                                parent=self.win)
            return
        if self.app.guard("the test"):
            return
        todo = [e for e in speaker_test.detectors() if envs.is_installed(group_of(e))]
        if not todo:
            messagebox.showinfo("Reel Studio", "No who's-talking detector is installed yet "
                                               "(Settings → Speech engines).", parent=self.win)
            return
        if "pyannote" not in todo and not messagebox.askyesno(
                "Reel Studio", "pyannote (the other detector) isn't installed, so only the quick one can be "
                               "tested. Run it anyway?", parent=self.win):
            return
        self.run_btn.state(["disabled"])
        settings = self.app.settings
        results = []

        def work(job, progress):
            for i, eid in enumerate(todo):
                progress(i / len(todo), f"Testing {ENGINES[eid]['name']}…")
                results.append(speaker_test.run(p, settings, eid, cancel=job.cancel))
            return results

        def done(job):
            old = {r["engine"]: r for r in (p.get("speaker_tests") or [])}
            old.update({r["engine"]: r for r in results})
            p["speaker_tests"] = list(old.values())
            self.app.save_project(p)
            if self.win.winfo_exists():
                self.run_btn.state(["!disabled"])
                best = max(results, key=lambda r: r["accuracy"])
                self.msg.configure(text=f"Best: {ENGINES[best['engine']]['name'].split(' (')[0]} "
                                        f"({best['accuracy']}%)")
                self._fill()

        def fail(job, e):
            if self.win.winfo_exists():
                self.run_btn.state(["!disabled"])
                self.msg.configure(text=f"✗ {str(e)[:120]}")

        self.msg.configure(text="Running…")
        self.app.jobs.submit("speech", f"Who's-talking test on {p['name']}", work, p["id"], done, fail)
