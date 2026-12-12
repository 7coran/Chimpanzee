"""Caption styles tab: pick, duplicate and tweak caption looks with a live preview."""
import copy
import threading
import tkinter as tk
import uuid
from tkinter import colorchooser, messagebox, ttk

from PIL import Image, ImageTk

from .. import paths, render
from ..captions import ANIMATIONS, FONTS, HIGHLIGHT_STYLES, MODES, SPEAKER_MODES, save_user_styles
from ..util import log
from . import theme

PW, PH = 270, 480

FIELDS = [
    # key, label, kind, extra
    ("name", "Name", "text", None),
    ("font", "Font", "choice", FONTS),
    ("size", "Size", "int", (30, 260)),
    ("uppercase", "ALL CAPS", "bool", None),
    ("mode", "How words show", "map", MODES),
    ("highlight_style", "Highlight", "map", HIGHLIGHT_STYLES),
    ("words_per_caption", "Words per caption", "int", (1, 12)),
    ("max_lines", "Max lines", "int", (1, 3)),
    ("animation", "Animation", "map", ANIMATIONS),
    ("speaker_colors", "Speaker colours", "map", SPEAKER_MODES),
    ("speaker_names", "Show speaker names", "bool", None),
    ("text_color", "Text colour", "color", None),
    ("highlight_color", "Highlight colour", "color", None),
    ("outline_color", "Outline colour", "color", None),
    ("outline", "Outline thickness", "int", (0, 24)),
    ("shadow", "Shadow", "int", (0, 20)),
    ("box", "Background box", "bool", None),
    ("box_color", "Box colour", "color", None),
    ("glow", "Glow", "bool", None),
    ("soft_shadow", "Soft drop shadow", "bool", None),
    ("emphasis", "Colour key words", "bool", None),
    ("emphasis_color", "Key word colour", "color", None),
    ("tilt", "Random tilt (°)", "int", (0, 10)),
    ("strip_punctuation", "Hide punctuation", "bool", None),
    ("censor", "Hide swear words (f**k)", "bool", None),
    ("show_sound_tags", "Show sound tags like [laughs]", "bool", None),
]


class StylesTab:
    def __init__(self, parent, app):
        self.app = app
        self.cur = None
        self._token = 0
        self._after = None
        self._loading = False
        self.frame = ttk.Frame(parent, padding=8)
        left = ttk.Frame(self.frame)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="Styles", style="Title.TLabel").pack(fill="x")
        self.lb = tk.Listbox(left, width=34, height=18, exportselection=False, activestyle="none")
        theme.style_text(self.lb)
        self.lb.pack(fill="y", expand=True, pady=4)
        self.lb.bind("<<ListboxSelect>>", lambda e: self._select())
        b = ttk.Frame(left)
        b.pack(fill="x")
        ttk.Button(b, text="Duplicate", command=self._dup).pack(side="left")
        ttk.Button(b, text="Delete", command=self._delete).pack(side="left", padx=4)
        b2 = ttk.Frame(left)
        b2.pack(fill="x", pady=(4, 0))
        ttk.Button(b2, text="🎲 Make me one", command=self._generate).pack(side="left")
        ttk.Button(b2, text="Import…", command=self._import).pack(side="left", padx=4)
        ttk.Button(b2, text="Export…", command=self._export).pack(side="left")
        ttk.Button(left, text="Use for new clips", command=self._default).pack(fill="x", pady=(6, 0))
        ttk.Button(left, text="Use for all clips in the list", command=self._apply_all).pack(fill="x", pady=(4, 0))
        ttk.Button(left, text="▶ Compare all on a clip", style="Accent.TButton",
                   command=lambda: app.compare_looks(styles=True)).pack(fill="x", pady=(8, 0))
        self.def_lbl = ttk.Label(left, style="Muted.TLabel", wraplength=230)
        self.def_lbl.pack(anchor="w", pady=(6, 0))

        mid = ttk.Frame(self.frame)
        self.ro_lbl = ttk.Label(mid, style="Warn.TLabel")
        self.ro_lbl.grid(row=0, column=0, columnspan=4, sticky="w")
        self.vars = {}
        self.widgets = {}
        for i, (key, label, kind, extra) in enumerate(FIELDS):
            r, c = 1 + i % 14, (i // 14) * 2
            ttk.Label(mid, text=label).grid(row=r, column=c, sticky="w", pady=3, padx=(0 if c == 0 else 18, 0))
            if kind == "bool":
                v = tk.BooleanVar()
                w = ttk.Checkbutton(mid, variable=v, command=self._changed)
            elif kind == "int":
                v = tk.StringVar()
                w = ttk.Spinbox(mid, from_=extra[0], to=extra[1], textvariable=v, width=8, command=self._changed)
                w.bind("<KeyRelease>", lambda e: self._changed())
            elif kind == "color":
                v = tk.StringVar()
                w = tk.Button(mid, width=6, relief="flat", command=lambda k=key: self._pick(k))
            elif kind in ("choice", "map"):
                v = tk.StringVar()
                vals = extra if kind == "choice" else list(extra.values())
                w = ttk.Combobox(mid, textvariable=v, values=vals, state="readonly", width=30)
                w.bind("<<ComboboxSelected>>", lambda e: self._changed())
            else:
                v = tk.StringVar()
                w = ttk.Entry(mid, textvariable=v, width=32)
                w.bind("<FocusOut>", lambda e: self._changed())
                w.bind("<Return>", lambda e: self._changed())
            w.grid(row=r, column=c + 1, sticky="w", padx=6)
            self.vars[key] = v
            self.widgets[key] = w

        right = ttk.LabelFrame(self.frame, text=" Preview ", padding=6)
        right.pack(side="right", fill="y")
        mid.pack(side="left", fill="both", expand=True, padx=12)
        self.canvas = tk.Canvas(right, width=PW, height=PH)
        theme.style_text(self.canvas)
        self.canvas.pack()
        ttk.Button(right, text="Show the next caption", command=self._next_frame).pack(pady=(6, 0))
        self.t_index = 0
        self.refresh_list()

    # ------------------------------------------------------------------ list
    def refresh_list(self, select_id=None):
        self.lb.delete(0, "end")
        for s in self.app.styles:
            self.lb.insert("end", ("  " if s.get("builtin") else "✎ ") + s["name"])
        ids = [s["id"] for s in self.app.styles]
        want = select_id or (self.cur["id"] if self.cur else self.app.settings.get("default_style"))
        idx = ids.index(want) if want in ids else 0
        self.lb.selection_clear(0, "end")
        self.lb.selection_set(idx)
        self.lb.see(idx)
        d = next((s["name"] for s in self.app.styles if s["id"] == self.app.settings.get("default_style")), "")
        self.def_lbl.configure(text=f"New clips use: {d}")
        self._select()

    def _select(self):
        sel = self.lb.curselection()
        if not sel:
            return
        self.cur = self.app.styles[sel[0]]
        self._loading = True
        st = self.cur
        for key, label, kind, extra in FIELDS:
            v = self.vars[key]
            val = st.get(key)
            if kind == "bool":
                v.set(bool(val))
            elif kind == "map":
                v.set(extra.get(val, ""))
            elif kind == "color":
                v.set(val or "#FFFFFF")
                self.widgets[key].configure(bg=val or "#FFFFFF", activebackground=val or "#FFFFFF")
            else:
                v.set(str(val))
        ro = bool(st.get("builtin"))
        for key, w in self.widgets.items():
            try:
                if isinstance(w, ttk.Combobox):
                    w.configure(state="disabled" if ro else "readonly")
                else:
                    w.configure(state="disabled" if ro else "normal")
            except tk.TclError:
                pass
        self.ro_lbl.configure(text="Built-in style — click Duplicate to make your own version you can change."
                              if ro else "")
        self._loading = False
        self.t_index = 0
        self.refresh_preview()

    # ------------------------------------------------------------------ editing
    def _changed(self):
        if self._loading or not self.cur or self.cur.get("builtin"):
            return
        st = self.cur
        for key, label, kind, extra in FIELDS:
            v = self.vars[key].get()
            if kind == "bool":
                st[key] = bool(v)
            elif kind == "int":
                try:
                    st[key] = max(extra[0], min(extra[1], int(float(v))))
                except ValueError:
                    pass
            elif kind == "map":
                st[key] = next((k for k, x in extra.items() if x == v), st.get(key))
            elif kind == "color":
                st[key] = v
            else:
                st[key] = v.strip() or st.get(key)
        save_user_styles(self.app.styles)
        sel = self.lb.curselection()
        if sel:
            self.lb.delete(sel[0])
            self.lb.insert(sel[0], "✎ " + st["name"])
            self.lb.selection_set(sel[0])
        self.refresh_preview()

    def _pick(self, key):
        if not self.cur or self.cur.get("builtin"):
            return
        c = colorchooser.askcolor(color=self.vars[key].get(), title="Pick a colour")
        if c and c[1]:
            self.vars[key].set(c[1].upper())
            self.widgets[key].configure(bg=c[1], activebackground=c[1])
            self._changed()

    def _dup(self):
        if not self.cur:
            return
        new = copy.deepcopy(self.cur)
        new["id"] = "u" + uuid.uuid4().hex[:8]
        new["name"] = self.cur["name"].split(" (")[0] + " (mine)"
        new["builtin"] = False
        self.app.styles.append(new)
        save_user_styles(self.app.styles)
        self.refresh_list(new["id"])

    def _generate(self):
        from ..captions import generate_style, make_style
        st = make_style(**generate_style())
        st["id"] = "u" + uuid.uuid4().hex[:8]
        n = sum(1 for x in self.app.styles if str(x.get("name", "")).startswith("Made for me")) + 1
        st["name"] = f"Made for me {n}"
        st["builtin"] = False
        self.app.styles.append(st)
        save_user_styles(self.app.styles)
        self.refresh_list(st["id"])

    def _export(self):
        """Save the picked style (or all your own ones) to a file to share or keep."""
        import json
        from tkinter import filedialog
        mine = [x for x in self.app.styles if not x.get("builtin")]
        which = [self.cur] if self.cur else mine
        if self.cur and mine and messagebox.askyesno("Reel Studio", f"Export all {len(mine)} of your own styles?"
                                                                    f"\n\nNo = just '{self.cur['name']}'."):
            which = mine
        if not which:
            return
        out = filedialog.asksaveasfilename(title="Export caption styles", defaultextension=".json",
                                           initialfile=(which[0]["name"] if len(which) == 1 else
                                                        "Reel Studio caption styles") + ".json",
                                           filetypes=[("Caption styles", "*.json")])
        if not out:
            return
        clean = [{k: v for k, v in x.items() if k not in ("builtin",)} for x in which]
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"reel_studio_caption_styles": 1, "styles": clean}, f, indent=1)
        messagebox.showinfo("Reel Studio", f"Exported {len(clean)} style(s).")

    def _import(self):
        import json
        from tkinter import filedialog
        from ..captions import make_style
        src = filedialog.askopenfilename(title="Import caption styles", filetypes=[("Caption styles", "*.json")])
        if not src:
            return
        try:
            with open(src, encoding="utf-8") as f:
                d = json.load(f)
            items = d.get("styles") if isinstance(d, dict) else d
            items = [items] if isinstance(items, dict) else list(items or [])
            names = {x["name"] for x in self.app.styles}
            got = []
            for it in items:
                if not isinstance(it, dict):
                    continue
                st = make_style(**{k: v for k, v in it.items() if k != "builtin"})
                st["id"] = "u" + uuid.uuid4().hex[:8]
                st["name"] = str(it.get("name") or "Imported")[:40]
                while st["name"] in names:
                    st["name"] += " (imported)"
                names.add(st["name"])
                st["builtin"] = False
                self.app.styles.append(st)
                got.append(st)
        except Exception as e:
            messagebox.showerror("Reel Studio", f"That file isn't a caption style: {e}")
            return
        save_user_styles(self.app.styles)
        self.refresh_list(got[0]["id"] if got else None)
        messagebox.showinfo("Reel Studio", f"Imported {len(got)} style(s).")

    def _delete(self):
        if not self.cur or self.cur.get("builtin"):
            return
        if messagebox.askyesno("Reel Studio", f"Delete the style '{self.cur['name']}'?"):
            sid = self.cur["id"]
            self.app.styles.remove(self.cur)
            save_user_styles(self.app.styles)
            for p in self.app.projects.values():
                if p.get("style_id") == sid:
                    p["style_id"] = "bold_pop"
                    self.app.project_changed(p["id"])
            if self.app.settings.get("default_style") == sid:
                self.app.settings.set("default_style", "bold_pop")
            self.cur = None
            self.refresh_list()

    def _default(self):
        if self.cur:
            self.app.settings.set("default_style", self.cur["id"])
            self.refresh_list(self.cur["id"])

    def _apply_all(self):
        if self.cur and messagebox.askyesno("Reel Studio", f"Use '{self.cur['name']}' for every clip in the list?"):
            for p in self.app.projects.values():
                p["style_id"] = self.cur["id"]
                self.app.project_changed(p["id"])

    # ------------------------------------------------------------------ preview
    def _next_frame(self):
        self.t_index += 1
        self.refresh_preview()

    def refresh_preview(self):
        if self._after:
            self.app.root.after_cancel(self._after)
        self._after = self.app.root.after(350, self._render)

    def _render(self):
        self._after = None
        if not self.cur:
            return
        self._token += 1
        tok = self._token
        st = copy.deepcopy(self.cur)
        out = paths.WORK_DIR / f"style-{tok}.png"
        from ..captions import chunk_words, prepare_words, sample_words
        chunks = chunk_words(prepare_words(sample_words(), None, st), st)
        c = chunks[self.t_index % len(chunks)]
        t = c[min(len(c) - 1, 1)]["s"] + 0.18
        bg = None
        for p in self.app.projects.values():
            if p["layout"].get("game_box"):
                bg = copy.deepcopy(p)
                break

        def work():
            img = None
            bgimg = None
            try:
                if bg:
                    # the first clip, laid out as a reel (no captions), makes a realistic background
                    bgimg = paths.WORK_DIR / f"style-bg-{tok}.png"
                    render.render_still(bg, min(2.0, bg["info"]["duration"] / 2), bgimg, self.app.styles,
                                        with_captions=False)
                render.style_preview(st, out, t=t, background=bgimg)
                img = Image.open(out).convert("RGB").resize((PW, PH), Image.LANCZOS)
            except Exception as e:
                log.warning("style preview failed: %s", e)
            finally:
                for f in (out, bgimg):
                    try:
                        if f:
                            f.unlink(missing_ok=True)
                    except OSError:
                        pass
            self.app.jobs.call(lambda: tok == self._token and img is not None and self._show(img))

        threading.Thread(target=work, daemon=True).start()

    def _show(self, img):
        self._tk = ImageTk.PhotoImage(img)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self._tk, anchor="nw")
