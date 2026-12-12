"""Clips tab: the queue of clips and what's happened to each."""
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from ..util import fmt_time, open_path, show_in_folder

FACE = {"pending": "—", "running": "Looking…", "found": "Found", "missing": "Not in the clip",
        "failed": "Failed", "skipped": "Not needed"}
CAPS = {"none": "Not done", "running": "Transcribing…", "done": "Done", "failed": "Failed",
        "needs_engine": "Install an engine"}
VIDEO = {"none": "Not made", "queued": "Queued", "running": "Rendering…", "done": "Ready", "failed": "Failed"}


class ClipsTab:
    def __init__(self, parent, app):
        self.app = app
        import time as _t
        self.session_start = _t.time()
        self.frame = ttk.Frame(parent, padding=8)
        bar = ttk.Frame(self.frame)
        bar.pack(fill="x")
        ttk.Button(bar, text="▶ Play", command=self.play_selected).pack(side="left")
        ttk.Button(bar, text="Edit", command=self.edit_selected).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Post…", command=self.post_selected).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Show in folder", command=self.folder_selected).pack(side="left", padx=(6, 0))
        mb = ttk.Menubutton(bar, text="More ▾")
        more = tk.Menu(mb, tearoff=0)
        more.add_command(label="Add clips from your PC…", command=app.add_clips_dialog)
        more.add_separator()
        more.add_command(label="Make captions again", command=self.transcribe_selected)
        more.add_command(label="Make the reel again", command=self.render_selected)
        more.add_separator()
        for txt, mode in (("Compare looks on it…", "looks"), ("Compare caption styles on it…", "styles"),
                          ("Compare speeds on it…", "speeds")):
            more.add_command(label=txt, command=lambda m=mode: [self.app.compare_window(m, p)
                                                                for p in self._need()[:1]])
        mb["menu"] = more
        mb.pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Remove", command=self.remove_selected).pack(side="right")
        self.auto_var = tk.BooleanVar(value=bool(app.settings.get("auto_pipeline")))
        cb = ttk.Checkbutton(bar, text="Make reels automatically", variable=self.auto_var,
                             command=lambda: app.settings.set("auto_pipeline", self.auto_var.get()))
        cb.pack(side="right", padx=12)
        from .tooltip import tip
        tip(cb, "When you add a clip: find the facecam, make captions and render the reel, all by itself.")

        cols = ("by", "views", "len", "made", "state", "posted")
        wrap = ttk.Frame(self.frame)
        wrap.pack(fill="both", expand=True, pady=(8, 0))
        self.tree = ttk.Treeview(wrap, columns=cols, show="tree headings", selectmode="extended")
        self.tree.heading("#0", text="Clip")
        self.tree.column("#0", width=250, stretch=True)
        for c, t, w in (("by", "Clipped by", 95), ("views", "Views", 48), ("len", "Length", 52),
                        ("made", "Made", 70), ("state", "Where it's at", 150), ("posted", "Posted to", 110)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w", stretch=c in ("state", "posted"))
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        from . import theme
        self.tree.tag_configure("bad", foreground=theme.current["bad"])
        self.tree.tag_configure("ok", foreground=theme.current["ok"])
        self.tree.tag_configure("group", foreground=theme.current["muted"])
        self.tree.bind("<Double-1>", self._double)
        self.tree.bind("<ButtonRelease-1>", self._click, add="+")
        self.tree.bind("<Motion>", self._motion, add="+")
        self.tree.bind("<Delete>", lambda e: self.remove_selected())
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._show_in_player())
        self.tree.bind("<space>", lambda e: (self.app.watch.toggle(), "break")[1] if hasattr(self.app, "watch")
                       else None)
        self.tree.bind("<Button-3>", self._menu)
        self.empty = ttk.Label(self.frame, style="Empty.TLabel", justify="center",
                               text="Drop gaming clips here, or click 'Add clips…'.\n\n"
                                    "Each clip gets its facecam found, captions made and a 9:16 reel rendered.")
        if app.dnd:
            try:
                from tkinterdnd2 import DND_FILES
                for w in (self.tree, self.frame):
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind("<<Drop>>", self._drop)
            except Exception:
                pass

    def _drop(self, event):
        files = self.app.root.tk.splitlist(event.data)
        self.app.add_clips(files)

    def _menu(self, event):
        row = self.tree.identify_row(event.y)
        if row and row not in self.tree.selection():
            self.tree.selection_set(row)
        m = tk.Menu(self.tree, tearoff=0)
        m.add_command(label="Edit", command=self.edit_selected)
        p = self.app.projects.get((self.selected() or [None])[0]) or {}
        if p.get("output") and Path(p["output"]).exists():
            m.add_command(label="Play the reel", command=lambda: open_path(p["output"]))
            m.add_command(label="Show in folder", command=lambda: show_in_folder(p["output"]))
        for x in p.get("posts") or []:
            if x.get("url"):
                m.add_command(label=f"Open post on {x.get('label', '')}", command=lambda u=x["url"]: open_path(u))
        if any(x.get("status") == "failed" for x in p.get("posts") or []):
            m.add_command(label="Try the failed posts again", command=lambda: self.app.retry_posts(p["id"]))
        m.add_separator()
        m.add_command(label="Find the face again", command=lambda: [self.app.analyse(p) for p in self.selected()])
        m.add_command(label="Make captions", command=self.transcribe_selected)
        m.add_command(label="Render", command=self.render_selected)
        from .. import presets
        sub = tk.Menu(m, tearoff=0)
        for pr in presets.load():
            sub.add_command(label=presets.label(pr), command=lambda l=pr["letter"]: self.app.use_look(
                self.selected(), l))
        m.add_cascade(label="Use a preset's look", menu=sub)
        for txt, mode in (("Compare looks on it…", "looks"), ("Compare caption styles on it…", "styles"),
                          ("Compare speeds on it…", "speeds")):
            m.add_command(label=txt, command=lambda md=mode: [self.app.compare_window(md, p)
                                                              for p in self._need()[:1]])
        m.add_command(label="Post…", command=self.post_selected)
        m.add_command(label="A/B test this clip…", command=lambda: (self.app.show_tab("ab"),
                                                                   self.app.ab_tab.quick_test(
                                                                       (self.selected() or [None])[0])))
        m.add_separator()
        m.add_command(label="Open the original clip", command=lambda: [open_path(self.app.projects[p]["source"])
                                                                        for p in self.selected()[:1]])
        m.add_command(label="Cancel jobs for this clip", command=lambda: [self.app.jobs.cancel_all(p)
                                                                          for p in self.selected()])
        m.add_command(label="Remove from list", command=self.remove_selected)
        m.tk_popup(event.x_root, event.y_root)

    def renders(self, pid):
        """Every video made from this clip: its reel, each account's version, side-by-side comparisons."""
        from .. import render
        p = self.app.projects.get(pid) or {}
        out = []
        if p.get("output") and Path(p["output"]).exists():
            out.append(("The reel", p["output"]))
        for aid, r in (p.get("account_renders") or {}).items():
            acc = next((a for a in self.app.accounts if a["id"] == aid), None)
            if r.get("path") and Path(r["path"]).exists() and r["path"] not in [x[1] for x in out]:
                out.append((f"Version for {acc['label'] if acc else 'an account'}", r["path"]))
        try:
            base = render.output_name(p, self.app.settings)
            for what in ("all presets", "all caption styles"):
                f = base.with_name(f"{base.stem} - {what}.mp4")
                if f.exists():
                    out.append((f"Side by side: {what}", str(f)))
        except Exception:
            pass
        return out

    def _click(self, e):
        if self.tree.identify_region(e.x, e.y) != "cell" or self.tree.identify_column(e.x) != "#5":
            return
        pid = self.tree.identify_row(e.y)
        if pid not in self.app.projects:
            return
        vids = self.renders(pid)
        if len(vids) == 1:
            open_path(vids[0][1])
        elif vids:
            m = tk.Menu(self.tree, tearoff=0)
            for label, path in vids:
                m.add_command(label=f"Play: {label}", command=lambda f=path: open_path(f))
            m.add_separator()
            m.add_command(label="Show in folder", command=lambda: show_in_folder(vids[0][1]))
            m.tk_popup(e.x_root, e.y_root)

    def _motion(self, e):
        pid = self.tree.identify_row(e.y)
        hand = self.tree.identify_column(e.x) == "#5" and pid in self.app.projects and self.renders(pid)
        self.tree.configure(cursor="hand2" if hand else "")

    def _double(self, e):
        row = self.tree.identify_row(e.y)
        if row in getattr(self, "stream_rows", {}):
            self.app.show_tab("moments")
            self.app.moments.open_vod(self.stream_rows[row])
            return "break"
        if self.tree.identify_column(e.x) == "#5" and self.renders(row):
            return "break"
        if row in self.app.projects:
            self.edit_selected()

    def selected(self):
        return [i for i in self.tree.selection() if i in self.app.projects]

    def select(self, pid):
        if self.tree.exists(pid):
            self.tree.selection_set(pid)
            self.tree.see(pid)

    def _order(self):
        """Newest first: clips got from Twitch by when they came in, added files by when they were added."""
        ids = list(self.app.projects)
        pos = {pid: i for i, pid in enumerate(ids)}
        return sorted(ids, key=lambda k: (-((self.app.projects[k].get("origin") or {}).get("time") or 0), -pos[k]))

    GROUPS = (("earlier", "Earlier - the last 7 days", 7 * 86400), ("older", "Older", None))

    def _group_of(self, pid):
        """'' = this session (shown open at the top); otherwise the folded group it goes in."""
        import time as _t
        added = float(self.app.projects[pid].get("added") or 0)
        if added >= self.session_start - 60:
            return ""
        return "earlier" if added >= _t.time() - 7 * 86400 else "older"

    def _streams(self):
        """Whole streams you've downloaded (Get clips → Download whole stream, or opened in Find moments)."""
        from .. import importer
        found = {}
        try:
            root = importer.clips_dir(self.app.settings)
            for f in root.glob("*/Streams/*.mp4"):
                found[str(f)] = f
        except Exception:
            pass
        try:
            for r in (self.app.moments.settings.get("recent") or [])[:10]:
                path = r if isinstance(r, str) else (r or {}).get("path", "")
                if path and Path(path).exists():
                    found.setdefault(str(Path(path)), Path(path))
        except Exception:
            pass
        return sorted(found.values(), key=lambda f: -f.stat().st_mtime)

    def _fill_streams(self, n_top):
        from .. import importer
        streams = self._streams()
        self.stream_rows = {}
        if self.tree.exists("streams"):
            self.tree.delete("streams")
        if not streams:
            return
        self.tree.insert("", n_top, iid="streams", text=f"Whole streams you've downloaded ({len(streams)})",
                         open=False, tags=("group",))
        for i, f in enumerate(streams):
            iid = f"stream{i}"
            self.stream_rows[iid] = str(f)
            self.tree.insert("streams", "end", iid=iid, text=f.stem[:90], values=(
                "—", "", "", importer.ago(f.stat().st_mtime), "Whole stream · double-click to find moments ▶", "—"))

    def refresh(self):
        want = self._order()
        groups = {pid: self._group_of(pid) for pid in want}
        for g, label, _ in self.GROUPS:
            n = sum(1 for v in groups.values() if v == g)
            if n and not self.tree.exists(g):
                none_new = not any(v == "" for v in groups.values())
                # nothing new this session: open the last week's group so the list isn't empty-looking
                self.tree.insert("", "end", iid=g, text=f"{label} ({n})", open=none_new and g == "earlier",
                                 tags=("group",))
            elif n:
                self.tree.item(g, text=f"{label} ({n})")
            elif self.tree.exists(g):
                for c in self.tree.get_children(g):
                    self.tree.move(c, "", "end")
                self.tree.delete(g)
        have = {i for g in [""] + [x[0] for x in self.GROUPS] if g == "" or self.tree.exists(g)
                for i in self.tree.get_children(g)} - {x[0] for x in self.GROUPS}
        for i in have - set(want):
            self.tree.delete(i)
        for pid in want:
            if not self.tree.exists(pid):
                self.tree.insert(groups[pid], "end", iid=pid, text=self.app.projects[pid]["name"])
            self.update_row(pid)
        pos = {"": 0}
        for pid in want:
            g = groups[pid]
            k = pos.get(g, 0)
            if self.tree.parent(pid) != g or self.tree.index(pid) != k:
                self.tree.move(pid, g, k)
            pos[g] = k + 1
        n_top = pos[""]
        self._fill_streams(n_top)
        n_top += 1 if self.tree.exists("streams") else 0
        for j, (g, _, _) in enumerate(self.GROUPS):
            if self.tree.exists(g):
                self.tree.move(g, "", n_top + j)
        if want:
            self.empty.place_forget()
        else:
            self.empty.place(relx=0.5, rely=0.5, anchor="center")

    def update_row(self, pid):
        p = self.app.projects.get(pid)
        if not p or not self.tree.exists(pid):
            if p:
                self.refresh()
            return
        st = p.get("status", {})
        jobs = {j.lane: j for j in self.app.jobs.active(pid)}
        face = FACE.get(st.get("face"), "—")
        if "analyse" in jobs:
            face = f"Looking… {int(jobs['analyse'].progress * 100)}%"
        elif p["layout"]["type"] == "gameplay_only":
            face = "Not needed"
        elif st.get("face") == "found" and p["layout"].get("face_follow"):
            face = "Found (following)"
        caps = CAPS.get(st.get("captions"), "—")
        if "speech" in jobs:
            j = jobs["speech"]
            caps = f"{j.message[:40]} {int(j.progress * 100)}%" if j.status == "running" else "Waiting…"
        elif st.get("captions") == "done":
            tr = p.get("transcript") or {}
            caps = f"{len(tr.get('words', []))} words, {len(tr.get('speakers', {}))} speaker(s)"
        elif st.get("captions") == "failed":
            caps = "Failed: " + (p.get("error") or "").splitlines()[0][:60] if p.get("error") else "Failed"
        video = VIDEO.get(st.get("render"), "—")
        if "render" in jobs:
            j = jobs["render"]
            video = f"Rendering {int(j.progress * 100)}%" if j.status == "running" else "Queued"
        posts = p.get("posts") or []
        if "post" in jobs:
            posted = jobs["post"].message[:50]
        elif posts:
            done = [x["label"] for x in posts if x["status"] in ("posted", "unconfirmed")]
            failed = [x for x in posts if x["status"] == "failed"]
            posted = ", ".join(dict.fromkeys(done)) if done else ""
            if failed and not done:
                posted = "Failed"
        else:
            posted = "—"
        state, auto_posted, tag = "", "", ""
        home = getattr(self.app, "home", None)
        if home and p.get("origin"):
            state, auto_posted, tag, _ = home.status_of(p)
        busy = [x for x in ((face, "analyse"), (caps, "speech"), (video, "render")) if x[1] in jobs]
        if busy or "post" in jobs:
            state = busy[0][0] if busy else posted
        elif st.get("captions") in ("failed", "needs_engine"):
            state, tag = caps, "bad"
        elif not state:
            state = ("Ready" if st.get("render") == "done" else "Captions done" if st.get("captions") == "done"
                     else f"Facecam: {face}" if st.get("face") != "found" else "Added")
            if st.get("render") == "done":
                tag = "ok"
        o = p.get("origin") or {}
        from .. import importer
        n_vids = len(self.renders(pid))
        if n_vids:
            state = f"{state}  ▶" + (f" ({n_vids})" if n_vids > 1 else "")
        self.tree.item(pid, text=p.get("title") or p["name"], tags=(tag,) if tag else (),
                       values=(o.get("by") or "—", o.get("views", ""), fmt_time(p["info"]["duration"]),
                               importer.ago(o.get("created")) if o.get("created") else "", state,
                               auto_posted or (posted if posted != "—" else "") or "—"))

    # ------------------------------------------------------------------ actions
    def _need(self):
        sel = self.selected()
        if not sel:
            messagebox.showinfo("Reel Studio", "Select one or more clips first.")
        return sel

    def edit_selected(self):
        sel = self._need()
        if sel:
            self.app.edit.load(sel[0])
            self.app.show_tab("edit")

    def transcribe_selected(self):
        for pid in self._need():
            self.app.transcribe(pid)

    def render_selected(self):
        for pid in self._need():
            self.app.render(pid)

    def post_selected(self):
        sel = self._need()
        if not sel:
            return
        from .dialogs import PostDialog
        PostDialog(self.app, sel)

    def _show_in_player(self):
        sel = [p for p in self.tree.selection() if p in self.app.projects]
        if sel and hasattr(self.app, "watch"):
            self.app.watch_clip(sel[0])

    def play_selected(self):
        for pid in self._need()[:1]:
            if hasattr(self.app, "watch"):
                self.app.watch_clip(pid)
                self.app.watch.play()
                return
            out = self.app.projects[pid].get("output")
            if out and Path(out).exists():
                open_path(out)
            else:
                messagebox.showinfo("Reel Studio", "That clip hasn't been rendered yet.")

    def folder_selected(self):
        sel = self.selected()
        p = self.app.projects.get(sel[0]) if sel else None
        if p and p.get("output") and Path(p["output"]).exists():
            show_in_folder(p["output"])
        else:
            d = Path(self.app.settings.get("output_dir"))
            d.mkdir(parents=True, exist_ok=True)
            open_path(d)

    def remove_selected(self):
        sel = self._need()
        if sel and messagebox.askyesno("Reel Studio", f"Remove {len(sel)} clip(s) from the list?\n\n"
                                                      "Your original clips and rendered videos aren't deleted."):
            self.app.remove_clips(sel)
