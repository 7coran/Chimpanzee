"""Window: review one past stream before making anything from it.

Three lists - the best moments, the biggest laughs, and the TTS messages that got the biggest laugh -
over a graph of the laughter through the whole stream. Pick one to see the laughter and the messages
around it and to watch it; untick or delete the bad ones; watch all the ticked ones in a row; then make
them separate reels or render them together as one video."""
import tkinter as tk
from tkinter import messagebox, ttk

from .. import importer, paths, stream_review
from ..util import open_path
from .player import Player

TABS = [("best", "★ Best moments"), ("laughs", "😂 Most laughter"), ("tts", "💬 Funniest TTS messages")]
COL = {"best": "#FFD400", "laughs": "#ff6b6b", "tts": "#bf94ff"}


class VodReview:
    def __init__(self, app, vod, tab="best", count=10):
        self.app, self.vod = app, vod
        self.review = None
        self.lists = {k: [] for k, _ in TABS}
        self.cur = None
        self.offsets = None   # (start_in_preview, item) when playing several in a row
        try:
            k = max(1.0, float(app.root.tk.call("tk", "scaling")) / 1.3333)
        except Exception:
            k = 1.0
        self.k = k
        w = self.win = tk.Toplevel(app.root)
        w.title(f"Review stream - {vod['title'][:60]}")
        w.geometry(f"{int(1180 * k)}x{int(780 * k)}")
        w.minsize(int(900 * k), int(600 * k))
        f = ttk.Frame(w, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=vod["title"][:80], style="Head.TLabel").pack(anchor="w")
        self.head = ttk.Label(f, style="Muted.TLabel", text="Listening to the stream - the bar at the top of "
                                                            "Reel Studio shows how far along it is.")
        self.head.pack(anchor="w")
        gl = ttk.Frame(f)
        gl.pack(fill="x", pady=(8, 0))
        ttk.Label(gl, text="Laughter through the stream", style="Muted.TLabel").pack(side="left")
        bg = ttk.Style().lookup("TFrame", "background") or "#202020"
        for key, name in TABS:
            tk.Label(gl, text="  ▼ " + name.split(" ", 1)[1], fg=COL[key], bg=bg).pack(side="left")
        self.graph = tk.Canvas(f, height=int(84 * k), highlightthickness=0, bg="#15161a")
        self.graph.pack(fill="x", pady=(2, 8))
        self.graph.bind("<Configure>", lambda e: self.draw_graph())
        self.graph.bind("<Button-1>", self._graph_click)

        bot = ttk.Frame(f)
        bot.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(bot, text="⬇ Make them separate reels…", style="Accent.TButton", command=self.separate
                   ).pack(side="left")
        ttk.Button(bot, text="🎬 Render them together (one 16:9 video)…", command=self.together
                   ).pack(side="left", padx=8)
        self.keep_order = tk.BooleanVar(value=False)
        ttk.Checkbutton(bot, text="in this order (not stream order)", variable=self.keep_order).pack(side="left")
        ttk.Label(bot, style="Muted.TLabel", text="Uses the ticked ones in the list you're on").pack(side="right")

        body = ttk.PanedWindow(f, orient="horizontal")
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body)
        right = ttk.Frame(body, padding=(12, 0, 0, 0))
        body.add(left, weight=3)
        body.add(right, weight=2)

        self.nb = ttk.Notebook(left)
        self.nb.pack(fill="both", expand=True)
        self.trees = {}
        for key, name in TABS:
            fr = ttk.Frame(self.nb, padding=4)
            self.nb.add(fr, text=name)
            if key in ("laughs", "tts"):
                self._controls(fr, key)
            cols = (("use", "Use", 44), ("time", "At", 70), ("score", "Laugh", 70), ("len", "Lasted", 56),
                    ("what", "What", 380))
            t = ttk.Treeview(fr, columns=[c for c, _, _ in cols], show="headings", selectmode="browse")
            for c, h, wd in cols:
                t.heading(c, text=h)
                t.column(c, width=int(wd * k), anchor="center" if c in ("use", "score") else "w",
                         stretch=c == "what")
            sb = ttk.Scrollbar(fr, orient="vertical", command=t.yview)
            t.configure(yscrollcommand=sb.set)
            t.pack(side="left", fill="both", expand=True)
            sb.pack(side="left", fill="y")
            t.bind("<<TreeviewSelect>>", lambda e, key=key: self._picked(key))
            t.bind("<Button-1>", lambda e, key=key: self._click(e, key), add="+")
            t.bind("<Delete>", lambda e, key=key: self.remove())
            t.bind("<space>", lambda e: (self.preview(), "break")[1])
            self.trees[key] = t
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self._tab_changed())
        lb = ttk.Frame(left)
        lb.pack(fill="x", pady=(6, 0))
        ttk.Button(lb, text="✕ Remove (Del)", command=self.remove).pack(side="left")
        ttk.Button(lb, text="↑", width=3, command=lambda: self.move(-1)).pack(side="left", padx=(6, 0))
        ttk.Button(lb, text="↓", width=3, command=lambda: self.move(1)).pack(side="left")
        self.tick_lbl = ttk.Label(lb, style="Muted.TLabel", text="")
        self.tick_lbl.pack(side="left", padx=10)
        ttk.Button(lb, text="▶ Watch the ticked ones in a row", command=self.play_all).pack(side="right")

        # right: the picked one
        self.what = ttk.Label(right, text="Pick one on the left", style="Head.TLabel", wraplength=int(430 * k),
                              justify="left")
        self.what.pack(anchor="w")
        self.zoom = tk.Canvas(right, height=int(70 * k), highlightthickness=0, bg="#15161a")
        self.zoom.pack(fill="x", pady=(6, 4))
        ttk.Label(right, style="Muted.TLabel", text="Laughter 30 s either side - purple ticks are TTS messages"
                  ).pack(anchor="w")
        from .player_panel import PlayerPanel
        self.panel = PlayerPanel(right, app, box=int(400 * k), title=False, on_end=self._ended,
                                 on_empty_click=self.preview, on_time=self._time)
        self.panel.frame.pack(fill="x", pady=(8, 4))
        self.panel.stage.configure(height=int(225 * k))
        self.panel.empty("Click to watch this part of the stream\n(it's fetched from Twitch first)")
        self.player = self.panel.player
        tr = ttk.Frame(right)
        tr.pack(fill="x")
        ttk.Button(tr, text="Open on Twitch here", command=self.twitch).pack(side="left")
        self.now = ttk.Label(tr, style="Muted.TLabel", text="")
        self.now.pack(side="left", padx=8)
        ttk.Label(right, text="Messages around it", style="Muted.TLabel").pack(anchor="w", pady=(8, 0))
        self.around = tk.Listbox(right, height=8, activestyle="none", bg="#1b1c21", fg="#d8d8de",
                                 highlightthickness=0, borderwidth=0)
        self.around.pack(fill="both", expand=True)

        w.protocol("WM_DELETE_WINDOW", self.close)
        self.start_tab = tab
        self.count = count
        self.analyse()

    # ------------------------------------------------------------------ narrower / broader searching
    def _controls(self, fr, key):
        box = ttk.LabelFrame(fr, text=" Search ", padding=(8, 2, 8, 6))
        box.pack(side="top", fill="x", pady=(0, 6))
        v = self.knobs = getattr(self, "knobs", {})
        r1 = ttk.Frame(box)
        r1.pack(fill="x", pady=2)
        ttk.Label(r1, text="Laughs").pack(side="left")
        v[key + "_thr"] = tk.DoubleVar(value=0.25 if key == "laughs" else 0.05)
        ttk.Label(r1, text="small ones too", style="Muted.TLabel").pack(side="left", padx=(8, 4))
        ttk.Scale(r1, from_=0.0, to=0.9, variable=v[key + "_thr"], length=160,
                  command=lambda e, k=key: self._knob(k)).pack(side="left")
        ttk.Label(r1, text="only big ones", style="Muted.TLabel").pack(side="left", padx=(4, 14))
        ttk.Label(r1, text="Show up to").pack(side="left")
        v[key + "_n"] = tk.IntVar(value=10 if key == "laughs" else 5)
        ttk.Spinbox(r1, from_=1, to=50, width=4, textvariable=v[key + "_n"],
                    command=lambda k=key: self._knob(k)).pack(side="left", padx=4)
        r2 = ttk.Frame(box)
        r2.pack(fill="x", pady=2)
        if key == "laughs":
            ttk.Label(r2, text="Heard").pack(side="left")
            v["src"] = tk.StringVar(value="both")
            for val, txt in (("both", "anywhere"), ("voice", "on stream"), ("chat", "in chat (lol, KEKW…)")):
                ttk.Radiobutton(r2, text=txt, value=val, variable=v["src"], style="Toolbutton",
                                command=lambda: self._knob("laughs")).pack(side="left", padx=(6, 0))
            ttk.Label(r2, text="  at least").pack(side="left", padx=(10, 0))
            v["gap"] = tk.IntVar(value=30)
            ttk.Spinbox(r2, from_=5, to=600, increment=5, width=4, textvariable=v["gap"],
                        command=lambda: self._knob("laughs")).pack(side="left", padx=4)
            ttk.Label(r2, text="s apart").pack(side="left")
            r3 = ttk.Frame(box)
            r3.pack(fill="x", pady=2)
            ttk.Label(r3, text="Each clip starts").pack(side="left")
            v["before"] = tk.IntVar(value=12)
            ttk.Spinbox(r3, from_=2, to=60, width=4, textvariable=v["before"],
                        command=lambda: self._knob("laughs")).pack(side="left", padx=4)
            ttk.Label(r3, text="s before the laugh and ends").pack(side="left")
            v["after"] = tk.IntVar(value=10)
            ttk.Spinbox(r3, from_=2, to=60, width=4, textvariable=v["after"],
                        command=lambda: self._knob("laughs")).pack(side="left", padx=4)
            ttk.Label(r3, text="s after").pack(side="left")
        else:
            ttk.Label(r2, text="Message has").pack(side="left")
            v["q"] = tk.StringVar()
            e = ttk.Entry(r2, textvariable=v["q"], width=18)
            e.pack(side="left", padx=6)
            v["q"].trace_add("write", lambda *a: self._knob("tts"))
            ttk.Label(r2, text="Laugh counts if within").pack(side="left", padx=(10, 0))
            v["win"] = tk.IntVar(value=12)
            ttk.Spinbox(r2, from_=3, to=40, width=4, textvariable=v["win"],
                        command=lambda: self._knob("tts")).pack(side="left", padx=4)
            ttk.Label(r2, text="s after it's read out").pack(side="left")
        self.found_lbl = getattr(self, "found_lbl", {})
        self.found_lbl[key] = ttk.Label(box, style="Muted.TLabel", text="")
        self.found_lbl[key].pack(anchor="w")

    def _knob(self, key):
        if getattr(self, "_knob_after", None):
            self.win.after_cancel(self._knob_after)
        self._knob_after = self.win.after(250, lambda: self._research(key))

    def _research(self, key):
        r = self.review
        if not r:
            return
        v = self.knobs

        def num(name, d):
            try:
                return float(v[name].get())
            except (tk.TclError, ValueError):
                return d
        if key == "laughs":
            new = stream_review.find_laughs(r, threshold=num("laughs_thr", 0.25), gap=num("gap", 30),
                                            count=int(num("laughs_n", 10)), before=num("before", 12),
                                            after=num("after", 10), source=v["src"].get())
        else:
            new = stream_review.rank_tts(r, window=num("win", 12), count=int(num("tts_n", 5)),
                                         query=v["q"].get(), threshold=num("tts_thr", 0.05))
        gone = {x["key"] for x in self.lists[key] if not x["use"]}
        self.lists[key] = [dict(x, use=x["key"] not in gone) for x in new]
        self.fill(key)
        self.draw_graph()
        self._found(key)

    def _found(self, key):
        if key in getattr(self, "found_lbl", {}):
            n = len(self.lists[key])
            extra = ""
            if key == "tts" and self.review:
                extra = f" (of {len(self.review['messages'])} TTS messages in the stream)"
            self.found_lbl[key].configure(text=f"{n} found{extra}" if n else
                                          "Nothing found - slide towards \"small ones too\" or widen the search")

    # ------------------------------------------------------------------ data
    def analyse(self):
        if self.app.guard("reviewing the stream"):
            self.head.configure(text="Waiting - close this and try again once the other job's done.")
            return
        vod, count = self.vod, self.count

        def work(job, progress):
            return stream_review.analyse(vod, progress, job.cancel, count=count)

        def done(job):
            if not self.win.winfo_exists():
                return
            self.review = r = job.result
            for key, _ in TABS:
                self.lists[key] = [dict(x, use=True) for x in r[key]]
            src = {"tts": "from the Chat TTS log", "chat": "from !tts commands in chat"}.get(r["tts_source"], "")
            n = len(r["messages"])
            self.head.configure(text=(f"{len(r['best'])} best moments, {len(r['laughs'])} big laughs, "
                                      f"{n} TTS messages {src}" if n else
                                      f"{len(r['best'])} best moments, {len(r['laughs'])} big laughs. No TTS "
                                      "messages found for this stream - they come from the Chat TTS log on the PC "
                                      "that ran TTS during it."))
            for key, _ in TABS:
                self.fill(key)
                self._found(key)
            self.nb.select([k for k, _ in TABS].index(self.start_tab))
            self.draw_graph()
            self._tab_changed()

        self.app.jobs.submit("analyse", f"Reviewing \"{vod['title'][:40]}\"", work, None, done,
                             lambda job, e: self.app.error("Reviewing the stream failed", e))

    def key(self):
        return [k for k, _ in TABS][self.nb.index(self.nb.select())]

    def fill(self, key):
        t = self.trees[key]
        t.delete(*t.get_children())
        for i, it in enumerate(self.lists[key]):
            at = it.get("msg_t", it.get("peak", it["start"]))
            what = it.get("why") if key == "tts" else (it.get("why") or "").capitalize() or "-"
            t.insert("", "end", iid=str(i), values=("✓" if it["use"] else "", stream_review.stamp(at),
                                                    "█" * max(1, int(round(it["score"] * 5))) if it["score"] > 0.05
                                                    else "·", f"{it['span']:.0f} s" if it.get("span") else "",
                                                    what))
        self._ticks()

    def _ticks(self):
        items = self.lists[self.key()] if self.review else []
        n = sum(1 for x in items if x["use"])
        self.tick_lbl.configure(text=f"{n} ticked" if items else "")

    def _tab_changed(self):
        self._ticks()
        self.draw_graph()
        t = self.trees[self.key()]
        kids = t.get_children()
        if kids and not t.selection():
            t.selection_set(kids[0])
            t.focus(kids[0])

    def _click(self, e, key):
        t = self.trees[key]
        if t.identify_column(e.x) == "#1" and t.identify_row(e.y):
            i = int(t.identify_row(e.y))
            self.lists[key][i]["use"] = not self.lists[key][i]["use"]
            t.set(str(i), "use", "✓" if self.lists[key][i]["use"] else "")
            self._ticks()
            self.draw_graph()

    def selected(self):
        t = self.trees[self.key()]
        sel = t.selection()
        return self.lists[self.key()][int(sel[0])] if sel else None

    def remove(self):
        key = self.key()
        t = self.trees[key]
        sel = t.selection()
        if not sel:
            return
        i = int(sel[0])
        del self.lists[key][i]
        self.fill(key)
        kids = t.get_children()
        if kids:
            j = kids[min(i, len(kids) - 1)]
            t.selection_set(j)
            t.focus(j)
        self.draw_graph()

    def move(self, d):
        key = self.key()
        t = self.trees[key]
        sel = t.selection()
        if not sel:
            return
        i = int(sel[0])
        j = i + d
        L = self.lists[key]
        if 0 <= j < len(L):
            L[i], L[j] = L[j], L[i]
            self.fill(key)
            t.selection_set(str(j))
            self.keep_order.set(True)

    # ------------------------------------------------------------------ drawing
    def draw_graph(self):
        c = self.graph
        c.delete("all")
        r = self.review
        W, H = max(50, c.winfo_width()), max(30, c.winfo_height())
        if not r:
            return
        dur = max(1.0, r["duration"])
        t, y = r["t"], r["curve"]
        step = max(1, len(t) // W)
        pts = []
        for i in range(0, len(t), step):
            pts += [t[i] / dur * W, H - 6 - float(y[i:i + step].max()) * (H - 18)]
        if len(pts) >= 4:
            c.create_line(*pts, fill="#7ad7a0", width=1)
        for hh in range(0, int(dur // 3600) + 1):
            x = hh * 3600 / dur * W
            c.create_line(x, H - 4, x, H, fill="#555")
            c.create_text(x + 2, H - 2, text=f"{hh}h", anchor="sw", fill="#777", font=("Segoe UI", 7))
        cur = self.key()
        for key, _ in TABS:
            for it in self.lists[key]:
                at = it.get("msg_t", it.get("peak", (it["start"] + it["end"]) / 2))
                x = at / dur * W
                big = key == cur
                col = COL[key] if it["use"] else "#555"
                r0 = 5 if big else 3
                c.create_polygon(x - r0, 2, x + r0, 2, x, 2 + r0 * 1.6, fill=col, outline="")
        it = self.selected()
        if it:
            x0, x1 = it["start"] / dur * W, it["end"] / dur * W
            c.create_rectangle(x0, 0, max(x0 + 2, x1), H, outline="#ffffff")

    def _graph_click(self, e):
        r = self.review
        if not r:
            return
        W = max(50, self.graph.winfo_width())
        at = e.x / W * r["duration"]
        key = self.key()
        L = self.lists[key]
        if not L:
            return
        i = min(range(len(L)), key=lambda j: abs(L[j].get("msg_t", L[j].get("peak", L[j]["start"])) - at))
        t = self.trees[key]
        t.selection_set(str(i))
        t.see(str(i))

    def _picked(self, key):
        it = self.selected()
        self.draw_graph()
        if not it or not self.review:
            return
        self.cur = it
        at = it.get("msg_t", it.get("peak", (it["start"] + it["end"]) / 2))
        title = f"“{it['msg_text']}” - {it.get('msg_name', '')}" if it.get("msg_text") else \
            f"{stream_review.stamp(it['start'])} - {it.get('why') or 'moment'}"
        self.what.configure(text=title[:160])
        # zoomed laughter
        z = self.zoom
        z.delete("all")
        W, H = max(50, z.winfo_width()), max(30, z.winfo_height())
        r = self.review
        import numpy as np
        a, b = at - 30, at + 30
        m = (r["t"] >= a) & (r["t"] <= b)
        ts, ys = r["t"][m], r["curve"][m]
        pts = []
        for tt, yy in zip(ts, ys):
            pts += [(tt - a) / 60 * W, H - 4 - float(yy) * (H - 12)]
        x0, x1 = (it["start"] - a) / 60 * W, (it["end"] - a) / 60 * W
        z.create_rectangle(x0, 0, x1, H, fill="#24262e", outline="")
        if len(pts) >= 4:
            z.create_polygon(*([pts[0], H] + pts + [pts[-2], H]), fill="#2f5c45", outline="")
            z.create_line(*pts, fill="#7ad7a0", width=2)
        for tm, _n, _x in r["messages"]:
            if a <= tm <= b:
                x = (tm - a) / 60 * W
                z.create_line(x, 0, x, H, fill="#bf94ff", width=3 if abs(tm - at) < 0.5 else 1)
        z.create_text(4, 2, text="-30 s", anchor="nw", fill="#777", font=("Segoe UI", 7))
        z.create_text(W - 4, 2, text="+30 s", anchor="ne", fill="#777", font=("Segoe UI", 7))
        _ = np
        # messages around
        self.around.delete(0, "end")
        for i, (tm, who, text, is_tts) in enumerate(stream_review.around(r, at, 30)):
            rel = tm - at
            self.around.insert("end", f"{'+' if rel >= 0 else '-'}{abs(rel):4.0f}s  " +
                               (f"🔊 {who}: {text}" if is_tts else text))
            if is_tts:
                self.around.itemconfigure(i, fg="#bf94ff")
        self.now.configure(text="")
        if it.get("file"):
            self.panel.load(it["file"], aspect=16 / 9)
        else:
            self.panel.empty("Click to watch this part of the stream\n(it's fetched from Twitch first)")

    # ------------------------------------------------------------------ watching
    def _fetch(self, items, then, what):
        if self.app.guard("watching it"):
            return
        todo = [x for x in items if not x.get("file")]
        settings = self.app.settings

        def work(job, progress):
            for i, it in enumerate(todo):
                it["file"] = str(importer.fetch_vod_section(
                    it, settings, lambda f, m: progress((i + (f or 0)) / len(todo),
                                                        f"Getting moment {i + 1} of {len(todo)}"), job.cancel))
            if len(items) > 1:
                progress(0.99, "Putting them in a row…")
                out = paths.WORK_DIR / f"review-{self.vod['id']}.mp4"
                return str(stream_review.preview_join([x["file"] for x in items], out))
            return items[0]["file"]

        def done(job):
            if self.win.winfo_exists():
                then(job.result)

        self.now.configure(text="getting it…")
        self.app.jobs.submit("import", what, work, None, done,
                             lambda job, e: self.app.error("Couldn't get that part of the stream", e))

    def preview(self):
        it = self.selected()
        if not it:
            return
        if self.panel.loaded and self.panel.loaded == it.get("file"):
            self.panel.toggle()
            return

        def go(path):
            self.offsets = None
            self.panel.load(path, aspect=16 / 9, autoplay=True)

        if it.get("file"):
            go(it["file"])
        else:
            self._fetch([it], go, f"Getting {stream_review.stamp(it['start'])} to watch")

    def play_all(self):
        items = [x for x in self.lists[self.key()] if x["use"]]
        if not items:
            messagebox.showinfo("Reel Studio", "Tick at least one.", parent=self.win)
            return
        if not self.keep_order.get():
            items = sorted(items, key=lambda x: x["start"])

        def go(path):
            offs, acc = [], 0.0
            for x in items:
                offs.append((acc, x))
                acc += x["end"] - x["start"]
            self.offsets = offs
            self.panel.load(path, aspect=16 / 9, autoplay=True)

        self._fetch(items, go, f"Getting {len(items)} moments to watch in a row")

    def _time(self, t):
        if self.offsets:
            i = max(j for j, (o, _x) in enumerate(self.offsets) if o <= t + 0.01)
            o, x = self.offsets[i]
            self.now.configure(text=f"{i + 1} of {len(self.offsets)} · {stream_review.stamp(x['start'] + t - o)}")
        elif self.cur:
            self.now.configure(text=stream_review.stamp(self.cur["start"] + t))

    def _ended(self):
        pass

    def twitch(self):
        it = self.selected()
        if it:
            s = int(max(0, it["start"]))
            open_path(f"{self.vod['url']}?t={s // 3600}h{s % 3600 // 60}m{s % 60}s")

    # ------------------------------------------------------------------ making
    def _ticked(self):
        items = [dict(x) for x in self.lists[self.key()] if x["use"]]
        if not items:
            messagebox.showinfo("Reel Studio", "Tick at least one.", parent=self.win)
        return items

    def _size_note(self, items):
        mins = sum(x["end"] - x["start"] for x in items) / 60
        return f"{len(items)} part(s) of the stream, about {mins:.1f} min of video (roughly {int(mins * 25)} MB)"

    def separate(self):
        items = self._ticked()
        if not items:
            return
        if not messagebox.askyesno("Reel Studio", f"⬇ Download {self._size_note(items)}, then make each one "
                                                  "into its own reel?", parent=self.win):
            return
        for x in items:
            x.pop("use", None)
            x.pop("file", None)
        h = self.app.home
        opts = {"source": "twitch", "channel": self.vod["channel"], "hours": 24 * 60, "limit": len(items),
                "min_views": 0, "top": len(items), "which": "", "accounts": [], "gap": 0,
                "review": bool(h.review.get()), "items": items, "again": True}
        self.app.start_import(opts)
        if self.app.busy():
            self.app.show_tab("clips")

    def together(self):
        items = self._ticked()
        if not items or self.app.guard("the video"):
            return
        if not messagebox.askyesno("Reel Studio", f"🎬 Render one 16:9 video with subtitles from "
                                                  f"{self._size_note(items)}?\n\nIt downloads those parts, makes "
                                                  "their subtitles and joins them - a few minutes.", parent=self.win):
            return
        from .. import highlights
        settings, vod, key = self.app.settings, self.vod, self.key()
        name = {"best": "highlights", "laughs": "biggest laughs", "tts": "best TTS"}[key]
        order = bool(self.keep_order.get())
        self.app._check_engines()

        def work(job, progress):
            return highlights.make(vod, settings, progress=progress, cancel=job.cancel, moments=items, name=name,
                                   keep_order=order)

        def done(job):
            self.app.status(f"Ready: {job.result}")
            open_path(job.result)

        self.app.jobs.submit("render", f"{name.capitalize()} video of \"{vod['title'][:30]}\" ({len(items)})",
                             work, None, done, lambda job, e: self.app.error("Making the video failed", e))

    def close(self):
        try:
            self.panel.close()
        except Exception:
            pass
        self.win.destroy()
