"""Window: run the who's-talking detectors on one clip and compare what each decided, line by line - every
line of the clip once, with who each detector says said it, in colour - then use the one you like."""
import tkinter as tk
from tkinter import messagebox, ttk

from .. import envs, speaker_test
from .. import project as projmod
from ..captions import SPEAKER_COLORS
from ..engines.registry import group_of
from ..util import fmt_time

TIP = ("Pick a clip with a few people talking and press Run. Each line of the clip is shown once, with who each "
       "detector thinks said it - same colour means same person. Chat read out by TTS is left out (those are "
       "viewers, not people in the room).")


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
        win.geometry(f"{int(1180 * k)}x{int(720 * k)}")
        f = ttk.Frame(win, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Who's talking: which detector gets it right?", style="Title.TLabel").pack(anchor="w")
        ttk.Label(f, text=TIP, style="Muted.TLabel", wraplength=int(1080 * k), justify="left").pack(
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
        ttk.Label(row, text="People in it").pack(side="left", padx=(16, 4))
        self.people = tk.StringVar(value="work it out")
        pc = ttk.Combobox(row, textvariable=self.people, state="readonly", width=11,
                          values=["work it out", "2", "3", "4", "5"])
        pc.pack(side="left")
        from .tooltip import tip
        tip(pc, "If you know how many people talk in the clip, say so: the detectors are told the number and "
                "only have to work out who's who. That's usually much better (e.g. a man and a woman).")

        b = ttk.Frame(f)
        b.pack(side="bottom", fill="x", pady=(10, 0))
        self.msg = ttk.Label(b, style="Muted.TLabel")
        self.msg.pack(side="left")
        ttk.Button(b, text="Close", command=win.destroy).pack(side="right")
        ttk.Button(b, text="🎬 Watch them side by side…", command=self.watch).pack(side="right", padx=6)
        self.ok = tk.BooleanVar()
        ttk.Checkbutton(b, text="The clip's own speakers are right - score them", variable=self.ok,
                        command=self._ok_changed).pack(side="left", padx=(16, 0))

        self.use_row = ttk.Frame(f)
        self.use_row.pack(side="bottom", fill="x", pady=(8, 0))
        self.text = tk.Text(f, wrap="none", bg="#17181c", fg="#e8e8ee", relief="flat", padx=12, pady=10,
                            font=("Segoe UI", 11), highlightthickness=0, spacing1=3, spacing3=3)
        sb = ttk.Scrollbar(f, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        self.text.pack(side="left", fill="both", expand=True, pady=(10, 0))
        self.text.bind("<Configure>", lambda e: self._refit())
        sb.pack(side="left", fill="y", pady=(10, 0))
        self._fill()

    # ------------------------------------------------------------------ data
    def _clips(self):
        out = []
        for p in self.app.projects.values():
            ws = speaker_test._words(p)
            if len(ws) < 8:
                continue
            n = len(speaker_test.real_speakers(p))
            changes = sum(1 for a, b in zip(ws, ws[1:]) if a.get("spk") != b.get("spk"))
            tested = " ✓ tested" if any(r.get("labels") for r in p.get("speaker_tests") or []) else ""
            out.append((-(n * 100 + changes), f"{p['name'][:50]}  ({n} people{tested})", p["id"]))
        return {label: pid for _, label, pid in sorted(out)}

    def _proj(self):
        return self.app.projects.get(self.clips.get(self.clip.get(), ""))

    def _results(self, p):
        return {r["engine"]: r for r in (p.get("speaker_tests") or []) if r.get("labels")}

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

    # ------------------------------------------------------------------ the table
    def _in_use(self, key):
        cur = self.app.settings.get("diar_engine")
        th = float(self.app.settings.get("diar_threshold") or 0.75)
        eid, _, kth = key.partition("@")
        return eid == cur and (not kth or abs(float(kth) - th) < 0.01)

    def _fill(self):
        t = self.text
        t.configure(state="normal")
        t.delete("1.0", "end")
        for c in self.use_row.winfo_children():
            c.destroy()
        p = self._proj()
        if not p:
            t.insert("end", "No clips with captions yet.")
            t.configure(state="disabled")
            return
        self.ok.set(bool(p.get("speakers_checked")))
        res = self._results(p)
        cols = [("clip", "The clip now", None)]
        seen = []
        for n in ([self._people()] if self._people() else []) + [0, 2, 3, 4, 5]:
            for tid, eid, th, name in speaker_test.variants(n):
                if tid in res and tid not in seen:
                    seen.append(tid)
                    cols.append((tid, name, res[tid]))
        cols = cols[:6]
        words = speaker_test._words(p)
        lines = self._lines(p, words)
        W_TIME = 56
        avail = max(600, self.text.winfo_width() - 40 - W_TIME)
        W_COL = max(120, min(170, int(avail * 0.62 / max(1, len(cols)))))
        W_WORDS = max(260, avail - W_COL * len(cols))
        tabs = [W_TIME, W_TIME + W_WORDS] + [W_TIME + W_WORDS + W_COL * (i + 1) for i in range(len(cols))]
        t.configure(tabs=tuple(str(x) for x in tabs))
        t.tag_configure("head", font=("Segoe UI", 10, "bold"), foreground="#ffffff")
        t.tag_configure("sub", font=("Segoe UI", 9), foreground="#9aa0ad")
        t.tag_configure("time", foreground="#7f8592")
        for i, c in enumerate(SPEAKER_COLORS * 2):
            t.tag_configure(f"p{i}", foreground=c, font=("Segoe UI", 10, "bold"))
        t.insert("end", "\tWhat was said\t", "head")
        for key, name, r in cols:
            t.insert("end", name[:22] + ("  ✓" if key != "clip" and self._in_use(key) else "") + "\t", "head")
        t.insert("end", "\n\t\t", "sub")
        for key, name, r in cols:
            if key == "clip":
                note = f"{len(speaker_test.real_speakers(p))} people"
            else:
                note = f"{r['found']} people · {fmt_time(r['seconds'])}" + \
                       (f" · {r['accuracy']}% right" if p.get("speakers_checked") else "")
            t.insert("end", note + "\t", "sub")
        t.insert("end", "\n\n")
        # each column's labels per word -> person numbers in the order they first talk
        per = {}
        for key, name, r in cols:
            labs = [w.get("spk") or "?" for w in words] if key == "clip" else list(r["labels"])
            order = []
            for lab in labs:
                if lab not in order:
                    order.append(lab)
            per[key] = [order.index(lab) for lab in labs]
        spk_names = (p.get("transcript") or {}).get("speakers") or {}
        for idxs in lines:
            text = " ".join(str(words[i].get("w", "")).strip() for i in idxs)
            t.insert("end", fmt_time(float(words[idxs[0]]["s"])) + "\t", "time")
            n = max(20, int(W_WORDS / 8.2))
            t.insert("end", (text if len(text) <= n else text[:n - 2] + "…") + "\t")
            for key, name, r in cols:
                nums = [per[key][i] for i in idxs if i < len(per[key])]
                if not nums:
                    t.insert("end", "-\t")
                    continue
                main = max(set(nums), key=nums.count)
                if key == "clip":
                    label = (spk_names.get(words[idxs[0]].get("spk")) or {}).get("name") or f"Person {main + 1}"
                else:
                    others = sorted(set(nums) - {main})
                    label = f"Person {main + 1}" + (f" (+{', '.join(str(o + 1) for o in others)})" if others
                                                    else "")
                t.insert("end", label + "\t", (f"p{main}",))
            t.insert("end", "\n")
        t.configure(state="disabled")
        ttk.Label(self.use_row, text="Use for new clips:").pack(side="left")
        for key, name, r in cols[1:]:
            ttk.Button(self.use_row, text=("✓ " if self._in_use(key) else "") + name,
                       command=lambda k=key: self.use(k)).pack(side="left", padx=(6, 0))
        if len(cols) == 1:
            ttk.Label(self.use_row, style="Muted.TLabel", text="  press Run them first").pack(side="left")

    def _people(self):
        v = self.people.get() if hasattr(self, "people") else ""
        return int(v) if v.isdigit() else 0

    def _refit(self):
        w = self.text.winfo_width()
        if abs(w - getattr(self, "_w", 0)) > 30:
            self._w = w
            self._fill()

    def _lines(self, p, words):
        """The clip's lines as lists of indexes into words (speech only, chat left out)."""
        ids = {id(w): i for i, w in enumerate(words)}
        allw = (p.get("transcript") or {}).get("words") or []
        out = []
        for line in projmod.transcript_lines(p):
            idxs = [ids[id(allw[i])] for i in line if id(allw[i]) in ids]
            if idxs:
                out.append(idxs)
        return out

    # ------------------------------------------------------------------ actions
    def run(self):
        p = self._proj()
        if not p:
            return
        if self.app.guard("the test"):
            return
        people = self._people()
        todo = [v for v in speaker_test.variants(people) if envs.is_installed(group_of(v[1]))]
        if not todo:
            messagebox.showinfo("Reel Studio", "No who's-talking detector is installed yet "
                                               "(Settings → Speech engines).", parent=self.win)
            return
        self.run_btn.state(["disabled"])
        settings = self.app.settings
        results = []

        def work(job, progress):
            for i, (tid, eid, th, name) in enumerate(todo):
                progress(i / len(todo), f"Running {name}…")
                results.append(speaker_test.run(p, settings, eid, cancel=job.cancel, threshold=th, test_id=tid,
                                                people=people))
            return results

        def done(job):
            old = {r["engine"]: r for r in (p.get("speaker_tests") or [])}
            old.pop("sherpa", None)   # the old single quick result
            old.update({r["engine"]: r for r in results})
            p["speaker_tests"] = list(old.values())
            self.app.save_project(p)
            if self.win.winfo_exists():
                self.run_btn.state(["!disabled"])
                quiet = results[0].get("chat_silenced") if results else 0
                self.msg.configure(text="Done." + (f" {quiet} stretch(es) of TTS chat were left out." if quiet
                                                   else ""))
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
        if not messagebox.askyesno("Reel Studio", f"🎬 Render the clip {len(res) + 1} times (once per guess) "
                                                  "into one side-by-side video? A minute or two.", parent=self.win):
            return
        names = {tid: name for n in (0, 2, 3, 4, 5) for tid, _e, _t, name in speaker_test.variants(n)}
        v = [("0", "The clip now", "its own speakers", {"speaker_tint": True})]
        for i, (tid, r) in enumerate(res.items()):
            v.append((str(i + 1), names.get(tid, tid), f"{r['found']} people",
                      {"transcript": speaker_test.with_labels(p, r["labels"]), "speaker_tint": True}))
        self.app._render_variants(p["id"], v, "who's talking")
        self.msg.configure(text="Making the side-by-side video - it opens when it's done.")

    def use(self, tid):
        p = self._proj()
        r = self._results(p).get(tid) if p else None
        if not r:
            return
        base, _, people = tid.partition("#")
        eid, _, th = base.partition("@")
        self.app.settings.set("diar_engine", eid)
        if th:
            self.app.settings.set("diar_threshold", float(th))
        if people and messagebox.askyesno("Reel Studio", f"Always tell it there are {people} people in new "
                                                          "clips?\n\nOnly say yes if that's nearly always true "
                                                          "(you can change it in Settings).", parent=self.win):
            self.app.settings.set("num_speakers", int(people))
        name = {t: n for k in (0, 2, 3, 4, 5) for t, _e, _t, n in speaker_test.variants(k)}.get(tid, tid)
        if messagebox.askyesno("Reel Studio", f"{name} is now used for new clips.\n\nPut its guess on this clip "
                                              "too (and make its reel again)?", parent=self.win):
            p["transcript"] = speaker_test.with_labels(p, r["labels"])
            p["speakers_checked"] = False
            self.app.project_changed(p["id"])
            if (p.get("status") or {}).get("captions") == "done":
                self.app.render(p["id"])
        self._fill()
