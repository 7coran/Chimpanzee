"""Window: run every who's-talking detector on one clip and look at what each one did - its lines in
colour, side by side, or as captions in one side-by-side video - then use the one you like."""
import tkinter as tk
from tkinter import messagebox, ttk

from .. import envs, speaker_test
from ..captions import SPEAKER_COLORS
from ..engines.registry import ENGINES, group_of
from ..util import fmt_time

TIP = ("Pick a clip with a few people talking and press Run. Each detector's guess shows below - every person "
       "in their own colour - so you can see which one got it right. \"Watch them side by side\" makes one "
       "video with each guess as captions.")


def _short(eid):
    return ENGINES[eid]["name"].split(" (")[0]


class SpeakerTest:
    def __init__(self, app):
        self.app = app
        win = self.win = tk.Toplevel(app.root)
        win.title("Who's talking - compare the detectors")
        try:
            k = max(1.0, float(app.root.tk.call("tk", "scaling")) / 1.3333)
        except Exception:
            k = 1.0
        self.k = k
        win.geometry(f"{int(1100 * k)}x{int(700 * k)}")
        # not tied on top of the main window, so the editor can be used next to it
        f = ttk.Frame(win, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Who's talking: which detector gets it right?", style="Title.TLabel").pack(anchor="w")
        ttk.Label(f, text=TIP, style="Muted.TLabel", wraplength=int(980 * k), justify="left").pack(
            anchor="w", pady=(4, 10))
        row = ttk.Frame(f)
        row.pack(fill="x")
        ttk.Label(row, text="Clip").pack(side="left")
        self.clips = self._clips()
        self.clip = tk.StringVar(value=next(iter(self.clips), ""))
        cb = ttk.Combobox(row, textvariable=self.clip, state="readonly", width=60, values=list(self.clips))
        cb.pack(side="left", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: self._fill())
        self.run_btn = ttk.Button(row, text="▶ Run them", style="Accent.TButton", command=self.run)
        self.run_btn.pack(side="left")
        ttk.Button(row, text="Open the clip…", command=self._open).pack(side="left", padx=6)

        b = ttk.Frame(f)
        b.pack(side="bottom", fill="x", pady=(10, 0))
        self.msg = ttk.Label(b, style="Muted.TLabel")
        self.msg.pack(side="left")
        ttk.Button(b, text="Close", command=win.destroy).pack(side="right")
        ttk.Button(b, text="🎬 Watch them side by side", command=self.watch).pack(side="right", padx=6)
        self.ok = tk.BooleanVar()
        ttk.Checkbutton(b, text="This clip's own speakers are right - score the detectors against them",
                        variable=self.ok, command=self._ok_changed).pack(side="left", padx=(16, 0))

        self.cols = ttk.Frame(f)
        self.cols.pack(fill="both", expand=True, pady=(10, 0))
        self._fill()

    # ------------------------------------------------------------------ data
    def _clips(self):
        """Clips with captions, the ones with the most people (then speaker changes) first."""
        out = []
        for p in self.app.projects.values():
            ws = speaker_test._words(p)
            if len(ws) < 8:
                continue
            n = len(speaker_test.real_speakers(p))
            changes = sum(1 for a, b in zip(ws, ws[1:]) if a.get("spk") != b.get("spk"))
            tested = " ✓ tested" if any(r.get("labels") for r in p.get("speaker_tests") or []) else ""
            out.append((-(n * 100 + changes), f"{p['name'][:50]}  ({n} people found{tested})", p["id"]))
        return {label: pid for _, label, pid in sorted(out)}

    def _proj(self):
        return self.app.projects.get(self.clips.get(self.clip.get(), ""))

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

    def _results(self, p):
        return {r["engine"]: r for r in (p.get("speaker_tests") or []) if r.get("labels")}

    # ------------------------------------------------------------------ showing
    def _fill(self):
        for c in self.cols.winfo_children():
            c.destroy()
        p = self._proj()
        if not p:
            ttk.Label(self.cols, text="No clips with captions yet.").pack(anchor="w")
            return
        self.ok.set(bool(p.get("speakers_checked")))
        res = self._results(p)
        cur = self.app.settings.get("diar_engine")
        shown = [("clip", "What the clip has now", None)] + \
                [(eid, _short(eid), res.get(eid)) for eid in speaker_test.detectors()]
        for i, (eid, name, r) in enumerate(shown):
            self.cols.columnconfigure(i, weight=1, uniform="c")
            box = ttk.LabelFrame(self.cols, text=f" {name}{'  (in use)' if eid == cur else ''} ", padding=6)
            box.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            self.cols.rowconfigure(0, weight=1)
            if eid == "clip":
                tr = p.get("transcript") or {}
                note = f"{len(speaker_test.real_speakers(p))} people" + \
                       (" · checked by you" if p.get("speakers_checked") else "")
            elif r:
                tr = speaker_test.with_labels(p, r["labels"])
                note = f"{r['found']} people · took {fmt_time(r['seconds'])}" + \
                       (f" · {r['accuracy']}% right" if p.get("speakers_checked") else "")
            else:
                inst = envs.is_installed(group_of(eid))
                ttk.Label(box, style="Muted.TLabel", wraplength=int(300 * self.k), justify="left",
                          text="Not run on this clip yet - press Run them." if inst else
                          "Not installed (Settings → Speech engines).").pack(anchor="w")
                continue
            ttk.Label(box, text=note, style="Muted.TLabel").pack(anchor="w")
            t = tk.Text(box, wrap="word", height=10, bg="#1b1c21", fg="#e8e8ee", relief="flat", padx=8, pady=6,
                        font=("Segoe UI", 10), highlightthickness=0)
            t.pack(fill="both", expand=True, pady=(4, 0))
            self._write(t, tr)
            if eid != "clip":
                ttk.Button(box, text="Use this one", command=lambda e=eid: self.use(e)).pack(anchor="w", pady=(6, 0))

    def _write(self, t, tr):
        spk = tr.get("speakers") or {}
        chat = {k for k, v in spk.items() if v.get("chat")}
        order = [k for k in spk if k not in chat]
        for i, sid in enumerate(order):
            t.tag_configure(sid, foreground=SPEAKER_COLORS[i % len(SPEAKER_COLORS)])
            t.tag_configure(sid + "b", foreground=SPEAKER_COLORS[i % len(SPEAKER_COLORS)],
                            font=("Segoe UI", 10, "bold"))
        cur, line = None, []

        def flush():
            if cur and line:
                name = (spk.get(cur) or {}).get("name") or cur
                t.insert("end", f"{name}: ", cur + "b")
                t.insert("end", " ".join(line) + "\n", cur)

        for w in tr.get("words") or []:
            if w.get("spk") in chat or w.get("type", "word") != "word":
                continue
            if w.get("spk") != cur:
                flush()
                cur, line = w.get("spk"), []
            line.append(str(w.get("w", "")).strip())
        flush()
        t.configure(state="disabled")

    # ------------------------------------------------------------------ actions
    def run(self):
        p = self._proj()
        if not p:
            return
        if self.app.guard("the test"):
            return
        todo = [e for e in speaker_test.detectors() if envs.is_installed(group_of(e))]
        if not todo:
            messagebox.showinfo("Reel Studio", "No who's-talking detector is installed yet "
                                               "(Settings → Speech engines).", parent=self.win)
            return
        self.run_btn.state(["disabled"])
        settings = self.app.settings
        results = []

        def work(job, progress):
            for i, eid in enumerate(todo):
                progress(i / len(todo), f"Running {_short(eid)}…")
                results.append(speaker_test.run(p, settings, eid, cancel=job.cancel))
            return results

        def done(job):
            old = {r["engine"]: r for r in (p.get("speaker_tests") or [])}
            old.update({r["engine"]: r for r in results})
            p["speaker_tests"] = list(old.values())
            self.app.save_project(p)
            if self.win.winfo_exists():
                self.run_btn.state(["!disabled"])
                self.msg.configure(text="Done - compare them below, or watch them side by side.")
                self._fill()

        def fail(job, e):
            if self.win.winfo_exists():
                self.run_btn.state(["!disabled"])
                self.msg.configure(text=f"✗ {str(e)[:120]}")

        self.msg.configure(text="Running - the bar at the top of Reel Studio shows how far along.")
        self.app.jobs.submit("speech", f"Who's-talking test on {p['name']}", work, p["id"], done, fail)

    def watch(self):
        p = self._proj()
        if not p:
            return
        res = self._results(p)
        if not res:
            messagebox.showinfo("Reel Studio", "Run them first.", parent=self.win)
            return
        if (p.get("status") or {}).get("captions") != "done":
            messagebox.showinfo("Reel Studio", "This clip's captions aren't finished yet.", parent=self.win)
            return
        v = [("0", "The clip now", "its own speakers", {"speaker_tint": True})]
        for i, (eid, r) in enumerate(res.items()):
            v.append((str(i + 1), _short(eid), f"{r['found']} people",
                      {"transcript": speaker_test.with_labels(p, r["labels"]), "speaker_tint": True}))
        self.app._render_variants(p["id"], v, "who's talking")
        self.msg.configure(text="Making the side-by-side video - it opens when it's done.")

    def use(self, eid):
        p = self._proj()
        r = self._results(p).get(eid) if p else None
        if not r:
            return
        self.app.settings.set("diar_engine", eid)
        if messagebox.askyesno("Reel Studio", f"{_short(eid)} is now used for new clips.\n\nPut its guess on "
                                              f"this clip too (and make its reel again)?", parent=self.win):
            p["transcript"] = speaker_test.with_labels(p, r["labels"])
            p["speakers_checked"] = False
            self.app.project_changed(p["id"])
            if (p.get("status") or {}).get("captions") == "done":
                self.app.render(p["id"])
        self._fill()
