"""Compare speech engines: run several on the same clips and see which captions come out best."""
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from .. import compare, envs
from ..engines.registry import ENGINES, GROUPS, group_of
from ..util import open_path, safe_filename
from . import theme
from .dialogs import _center
from .tooltip import tip

TICK, UNTICK = "☑", "☐"


class CompareDialog:
    def __init__(self, app, pids=None):
        self.app = app
        self.win = win = tk.Toplevel(app.root)
        win.title("Compare speech engines")
        win.transient(app.root)
        win.configure(bg=theme.current["bg"])
        win.minsize(760, 620)
        f = ttk.Frame(win, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Compare speech engines", style="Head.TLabel").pack(anchor="w")
        ttk.Label(f, style="Muted.TLabel", wraplength=720, justify="left",
                  text="Each ticked engine makes captions for the same clips. You get a report with every "
                       "transcript side by side, which words each engine missed or made up, how well its word "
                       "timings line up, how fast it is, and a short sample video from each.").pack(anchor="w",
                                                                                                    pady=(2, 8))
        # clips
        cf = ttk.LabelFrame(f, text=" Clips (two with lots of talking and more than one voice are enough) ", padding=8)
        cf.pack(fill="both", expand=True)
        self.clips = ttk.Treeview(cf, columns=("len", "talk"), show="tree headings", height=6)
        self.clips.heading("#0", text="Clip")
        self.clips.heading("len", text="Length")
        self.clips.heading("talk", text="Talking")
        self.clips.column("#0", width=420)
        self.clips.column("len", width=70, anchor="center")
        self.clips.column("talk", width=190)
        self.clips.pack(fill="both", expand=True)
        b = ttk.Button(cf, text="Pick the best 2 for me", command=self._auto_pick)
        b.pack(anchor="w", pady=(6, 0))
        tip(b, "Ticks the two clips with the most talking and the most back-and-forth between people, "
               "using the captions the clips already have.")
        self.clips.bind("<Button-1>", lambda e: self._click(self.clips, self.on_clips, e))
        self.on_clips = set(pids or [])
        if len(self.on_clips) < 2:
            self.on_clips = set(compare.pick_clips(list(app.projects.values()), 2)) or self.on_clips
        # engines
        ef = ttk.LabelFrame(f, text=" Engines ", padding=8)
        ef.pack(fill="both", expand=True, pady=(8, 0))
        self.eng = ttk.Treeview(ef, columns=("state", "needs"), show="tree headings", height=9)
        self.eng.heading("#0", text="Engine")
        self.eng.heading("state", text="")
        self.eng.heading("needs", text="Needs")
        self.eng.column("#0", width=380)
        self.eng.column("state", width=100)
        self.eng.column("needs", width=300)
        self.eng.pack(fill="both", expand=True)
        self.eng.bind("<Button-1>", lambda e: self._click(self.eng, self.on_eng, e))
        self.on_eng = None
        eb = ttk.Frame(ef)
        eb.pack(fill="x", pady=(6, 0))
        b = ttk.Button(eb, text="Install the ticked ones", command=self.install)
        b.pack(side="left")
        tip(b, "Downloads each ticked engine that isn't installed yet, one after another. The PyTorch engines are "
               "about 4-5 GB each but share most of it; models download the first time each one runs.")
        self.inst_lbl = ttk.Label(eb, style="Muted.TLabel")
        self.inst_lbl.pack(side="left", padx=10)
        # options + go
        bot = ttk.Frame(f)
        bot.pack(fill="x", pady=(10, 0))
        self.samples = tk.BooleanVar(value=True)
        ttk.Checkbutton(bot, text="Make one review video with every engine's captions playing together", variable=self.samples
                        ).pack(side="left")
        ttk.Button(bot, text="Close", command=win.destroy).pack(side="right")
        self.go = ttk.Button(bot, text="Compare", style="Big.TButton", command=self.start)
        self.go.pack(side="right", padx=6)
        self.state = ttk.Label(f, style="Muted.TLabel", wraplength=720, justify="left")
        self.state.pack(anchor="w", pady=(8, 0))
        self.bar = ttk.Progressbar(f, maximum=1.0)
        self.job = None
        self.refresh()
        _center(win, app.root)

    # ------------------------------------------------------------------
    def _click(self, tree, chosen, e):
        row = tree.identify_row(e.y)
        if row and e.x < 44:
            chosen.symmetric_difference_update({row})
            self.refresh()
            return "break"

    def _auto_pick(self):
        picked = compare.pick_clips(list(self.app.projects.values()), 2)
        if not picked:
            messagebox.showinfo("Reel Studio", "The clips need captions first (they're made when clips are added).",
                                parent=self.win)
            return
        self.on_clips = set(picked)
        self.refresh()

    def _installed(self, eid):
        g = group_of(eid)
        return bool(g) and envs.is_installed(g)

    def refresh(self):
        self.clips.delete(*self.clips.get_children())
        for p in self.app.projects.values():
            on = p["id"] in self.on_clips
            self.clips.insert("", "end", iid=p["id"], text=f"{TICK if on else UNTICK}  {p.get('title') or p['name']}",
                              values=(f"{p['info']['duration']:.0f} s", compare.clip_interest(p)[1]))
        self.cands = compare.candidates(self.app.settings, self._installed)
        if self.on_eng is None:   # start with everything that can run, plus the usual open models
            self.on_eng = {f"{c['engine']}|{c['model']}" for c in self.cands
                           if c["ready"] or (not c["cloud"] and c["engine"] != "moss")}
        self.eng.delete(*self.eng.get_children())
        for c in self.cands:
            key = f"{c['engine']}|{c['model']}"
            e = ENGINES[c["engine"]]
            if c["cloud"]:
                state = "Key set" if c["ready"] else "No API key"
                needs = "Internet, paid API key"
            else:
                state = "Installed" if c["ready"] else "Not installed"
                g = GROUPS.get(group_of(c["engine"]), {})
                needs = e.get("gpu", "")
                if not c["ready"]:
                    needs = (g.get("size", "") + " · " + needs).strip(" ·")
            self.eng.insert("", "end", iid=key, text=f"{TICK if key in self.on_eng else UNTICK}  {c['label']}",
                            values=(state, needs))
        busy = [j for j in self.app.jobs.active(lane="install")]
        self.inst_lbl.configure(text=f"Installing: {busy[0].title[11:]} — {busy[0].message[:50]}" if busy else "")

    def install(self):
        groups = []
        for c in self.cands:
            key = f"{c['engine']}|{c['model']}"
            if key in self.on_eng and not c["cloud"] and not c["ready"]:
                g = group_of(c["engine"])
                if g and g not in groups:
                    groups.append(g)
        if not groups:
            messagebox.showinfo("Reel Studio", "Everything ticked is already installed.", parent=self.win)
            return
        for g in groups:
            if not any(GROUPS[g]["label"] in j.title for j in self.app.jobs.active(lane="install")):
                self.app.install_group(g, then=lambda: self.win.winfo_exists() and self.refresh())
        self.refresh()
        self._poll_install()

    def _poll_install(self):
        if not self.win.winfo_exists():
            return
        self.refresh()
        if self.app.jobs.active(lane="install"):
            self.win.after(2000, self._poll_install)

    def start(self):
        pids = [p for p in self.app.projects if p in self.on_clips]
        runs = [c for c in self.cands if f"{c['engine']}|{c['model']}" in self.on_eng and c["ready"]]
        missing = [c["label"] for c in self.cands if f"{c['engine']}|{c['model']}" in self.on_eng and not c["ready"]]
        if not pids:
            messagebox.showinfo("Reel Studio", "Tick at least one clip.", parent=self.win)
            return
        if len(runs) < 2:
            messagebox.showinfo("Reel Studio", "Tick at least two engines that are installed "
                                               "(or press Install the ticked ones first).", parent=self.win)
            return
        if missing and not messagebox.askyesno("Reel Studio", "These aren't installed and will be left out:\n" +
                                               "\n".join(missing) + "\n\nCompare the rest?", parent=self.win):
            return
        projects = [self.app.projects[p] for p in pids]
        first = Path(projects[0]["source"]).parent
        out = first / safe_filename(f"Engine comparison {time.strftime('%Y-%m-%d %H%M')}", 60)
        app = self.app

        def work(job, progress):
            return compare.run(projects, runs, app.settings, app.styles, out, bool(self.samples.get()), progress,
                               job.cancel, on_line=lambda m: job.update(None, m[:120]))

        def done(job):
            self.go.configure(state="normal")
            self.bar.pack_forget()
            rep = job.result
            app.last_comparison = rep
            if self.win.winfo_exists():
                self.show_result(rep, out)
            else:
                open_path(out / "report.html")

        def fail(job, e):
            self.go.configure(state="normal")
            if self.win.winfo_exists():
                self.state.configure(text=f"Stopped: {e}")
            app.error("The comparison stopped", e)

        self.go.configure(state="disabled")
        self.bar.pack(fill="x", pady=(4, 0))
        self.job = app.jobs.submit("speech", "Comparing speech engines", work, None, done, fail)
        self._poll_job()

    def _poll_job(self):
        if not self.win.winfo_exists() or not self.job:
            return
        j = self.job
        if j.status in ("queued", "running"):
            self.bar.configure(value=j.progress)
            self.state.configure(text=f"{j.message}")
            self.win.after(700, self._poll_job)

    def show_result(self, rep, out):
        s = rep["summary"]
        best = s.get("best")
        lines = []
        for i, k in enumerate(s["ranked"][:6], 1):
            v = s["rows"][k]
            lines.append(f"{i}. {v['label']}: overall {v['overall']}, agrees {v['agreement']}%, "
                         f"made-up {v['made_up']}, timing {v['timing_ms']} ms, speed {v['speed']}×")
        self.state.configure(text="Done. " + ("Best: " + s["rows"][best]["label"] if best else "") +
                                  ("\nReview video: 'Review - every engine together.mp4'" if s.get("video") else "") +
                                  "\n" +
                                  "\n".join(lines))
        bar = ttk.Frame(self.win.winfo_children()[0])
        bar.pack(fill="x", pady=(8, 0))
        if s.get("video"):
            ttk.Button(bar, text="Play the review video", command=lambda: open_path(out / s["video"])).pack(side="left",
                                                                                                         padx=(0, 6))
        ttk.Button(bar, text="Open the report", command=lambda: open_path(out / "report.html")).pack(side="left")
        ttk.Button(bar, text="Open the folder", command=lambda: open_path(out)).pack(side="left", padx=6)
        if best:
            v = s["rows"][best]

            def use():
                self.app.settings.set("asr_engine", v["engine"])
                m = dict(self.app.settings.get("asr_model") or {})
                m[v["engine"]] = v["model"]
                self.app.settings.set("asr_model", m)
                self.app.engines.refresh()
                self.app.settings_tab.refresh()
                messagebox.showinfo("Reel Studio", f"New captions will use {v['label']}.", parent=self.win)
            ttk.Button(bar, text=f"Use {v['label'][:40]} from now on", command=use).pack(side="left")
