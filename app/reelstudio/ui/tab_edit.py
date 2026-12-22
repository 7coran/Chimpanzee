"""Edit tab: drag the face/gameplay boxes, pick layout and caption style, fix the
transcript, and preview the reel."""
import threading
import tkinter as tk
from tkinter import colorchooser, messagebox, ttk

from PIL import Image, ImageDraw, ImageFilter, ImageTk

from .. import ffmpeg_tools, paths, project as projmod, render
from ..captions import get_style
from ..layout import BUBBLE_RADIUS, CAPTION_POSITIONS, GAME_MODES, LAYOUTS, OUT_H, OUT_W, SPLITS, panels, panel_aspect
from ..util import fmt_time, log
from . import theme

FACE_C, GAME_C = "#FFD400", "#00C8FF"
PREV_W = 270
PREV_H = int(PREV_W * OUT_H / OUT_W)


class EditTab:
    def __init__(self, parent, app):
        self.app = app
        self.pid = None
        self.proj = None
        self.frame_img = None      # PIL image of the current source frame
        self.frame_t = None
        self.t = 0.0
        self.drag = None
        self._grab_token = 0
        self._still_token = 0
        self._still_after = None
        self._loading = False
        self.undo_stack, self.redo_stack = [], []
        self._snap = None           # the clip's edit state as of the last change, for undo
        self._restoring = False
        self._preview_key = None    # what the current playable preview was made from
        self._preview_busy = False
        self._src_hover = False
        self.frame = ttk.Frame(parent, padding=8)
        self._build()
        self.load(None)

    # ------------------------------------------------------------------ build
    def _build(self):
        head = ttk.Frame(self.frame)
        head.pack(fill="x")
        self.title_var = tk.StringVar(value="No clip selected")
        ttk.Label(head, textvariable=self.title_var, style="Title.TLabel").pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.job_var = tk.StringVar()
        ttk.Label(head, textvariable=self.job_var, style="Muted.TLabel").pack(side="left", padx=12)
        ttk.Button(head, text="Render reel", style="Accent.TButton", command=self._render).pack(side="right")
        ttk.Button(head, text="Test render (5 s)", command=self._test_render).pack(side="right", padx=6)
        ttk.Button(head, text="Post…", command=self._post).pack(side="right")
        ttk.Button(head, text="A/B test…", command=self._ab).pack(side="right", padx=6)

        # the settings tabs go at the bottom first so they always get their full height
        self.tabs = ttk.Notebook(self.frame)
        self.tabs.pack(side="bottom", fill="x", pady=(8, 0))
        top = ttk.Frame(self.frame)
        top.pack(fill="both", expand=True, pady=(8, 0))
        # source
        self._right = ttk.LabelFrame(top, text=" Reel preview ", padding=6)
        self._right.pack(side="right", fill="y", padx=(8, 0))   # packed first so it always keeps its width
        left = ttk.LabelFrame(top, text=" Source clip — drag the yellow box onto the face, the blue box over the gameplay ",
                              padding=6)
        left.pack(side="left", fill="both", expand=True)
        self.src = tk.Canvas(left, height=260, cursor="crosshair")
        self.src.pack(fill="both", expand=True)
        self.src.bind("<Configure>", lambda e: self.redraw())
        self.src.bind("<ButtonPress-1>", self._press)
        self.src.bind("<B1-Motion>", self._move)
        self.src.bind("<ButtonRelease-1>", self._release)
        self.src.bind("<Motion>", self._hover)
        self.src.bind("<Double-1>", self._dbl)
        self.src.bind("<Enter>", lambda e: self._set_src_hover(True))
        self.src.bind("<Leave>", lambda e: self._set_src_hover(False))
        # timeline: sound wave, words, what's kept, playhead
        from .timeline import Timeline
        self.time_var = tk.DoubleVar(value=0)
        self.scale = ttk.Scale(left, from_=0, to=1, variable=self.time_var, command=self._scrub)   # not shown
        self.timeline = Timeline(left, on_seek=self.seek, on_trim=self._trim_dragged, on_word=self._edit_word)
        self.timeline.pack(fill="x", pady=(6, 0))
        tr = ttk.Frame(left)
        tr.pack(fill="x", pady=(6, 0))
        from .tooltip import tip
        self.undo_btn = ttk.Button(tr, text="↶", width=3, command=self.undo, takefocus=0)
        self.undo_btn.pack(side="left")
        tip(self.undo_btn, "Undo (Ctrl+Z)")
        self.redo_btn = ttk.Button(tr, text="↷", width=3, command=self.redo, takefocus=0)
        self.redo_btn.pack(side="left", padx=(2, 10))
        tip(self.redo_btn, "Redo (Ctrl+Y)")
        b = ttk.Button(tr, text="⏮", width=3, takefocus=0, command=lambda: self.seek(self._trim_range()[0], True))
        b.pack(side="left")
        tip(b, "Back to the start (Home)")
        self.play_btn = ttk.Button(tr, text="▶  Play reel", style="Accent.TButton", width=12, command=self.toggle_play, takefocus=0)
        self.play_btn.pack(side="left", padx=2)
        tip(self.play_btn, "Plays the finished reel with sound - captions, cuts and all (Space)")
        self.time_lbl = ttk.Label(tr, text="0:00 / 0:00", width=16)
        self.time_lbl.pack(side="left", padx=8)
        ttk.Label(tr, text="🔊").pack(side="left")
        self.vol = tk.DoubleVar(value=float(self.app.settings.get("preview_volume") or 0.8))
        vs = ttk.Scale(tr, from_=0, to=1, variable=self.vol, length=90, command=lambda v: self._set_vol())
        vs.pack(side="left", padx=(2, 8))
        tip(vs, "Preview volume (or scroll over the preview)")
        ttk.Separator(tr, orient="vertical").pack(side="left", fill="y", padx=6)
        b = ttk.Button(tr, text="Start here", command=self._set_start)
        b.pack(side="left")
        tip(b, "Start the reel at the playhead (I). Or drag the yellow handle on the timeline.")
        b = ttk.Button(tr, text="End here", command=self._set_end)
        b.pack(side="left", padx=4)
        tip(b, "End the reel at the playhead (O).")
        ttk.Button(tr, text="Whole clip", command=self._clear_trim).pack(side="left")
        self.trim_lbl = ttk.Label(tr, style="Muted.TLabel")
        self.trim_lbl.pack(side="left", padx=8)
        hint = ttk.Label(left, style="Muted.TLabel", text="Space play/pause · ←/→ step (Shift = 1 s) · I/O set "
                                                          "start/end · Ctrl+Z/Ctrl+Y undo/redo · drag the yellow "
                                                          "handles to trim · double-click a word to fix it")
        hint.pack(anchor="w", pady=(4, 0))
        # preview
        right = self._right
        self.prev = tk.Canvas(right, width=PREV_W, height=PREV_H)
        self.prev.pack()
        self.prev_note = ttk.Label(right, style="Muted.TLabel", wraplength=PREV_W, justify="center",
                                   text="Press ▶ or Space to watch the reel with sound.")
        self.prev_note.pack(pady=(4, 0))
        from .player import Player
        self.player = Player(self.prev, (PREV_W, PREV_H), on_time=self._play_time, on_end=self._play_ended)
        self.player.volume = float(self.app.settings.get("preview_volume") or 0.8)
        for w in (self.prev, right):
            w.bind("<MouseWheel>", self._wheel_vol)
            w.bind("<Button-4>", lambda e: self._nudge_vol(0.05))
            w.bind("<Button-5>", lambda e: self._nudge_vol(-0.05))

        # bottom tabs
        self._build_layout_tab()
        self._build_captions_tab()
        self._build_hook_tab()
        self._build_transcript_tab()
        self._space_plays(self.frame)
        self.timeline.configure(takefocus=1)
        self.frame.bind("<Map>", lambda e: self.timeline.focus_set(), add="+")

    def _space_plays(self, w):
        """Space anywhere in the editor plays/pauses - it doesn't press whatever button was last clicked."""
        for c in w.winfo_children():
            if isinstance(c, (ttk.Button, tk.Button, ttk.Checkbutton, ttk.Radiobutton)):
                c.bind("<space>", lambda e: (self.toggle_play(), "break")[1])
            self._space_plays(c)

    def _build_layout_tab(self):
        f = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(f, text=" Layout ")
        self.layout_var = tk.StringVar()
        self.split_var = tk.StringVar()
        self.game_var = tk.StringVar()
        self.follow_var = tk.BooleanVar()
        self.which_var = tk.StringVar()
        r = 0
        ttk.Label(f, text="Layout").grid(row=r, column=0, sticky="w")
        cb = ttk.Combobox(f, textvariable=self.layout_var, values=list(LAYOUTS.values()), state="readonly", width=40)
        cb.grid(row=r, column=1, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self._layout_changed())
        ttk.Label(f, text="Face size").grid(row=r, column=2, sticky="w", padx=(18, 0))
        cb = ttk.Combobox(f, textvariable=self.split_var, values=list(SPLITS.values()), state="readonly", width=16)
        cb.grid(row=r, column=3, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self._layout_changed())
        r += 1
        ttk.Label(f, text="Gameplay").grid(row=r, column=0, sticky="w", pady=(6, 0))
        cb = ttk.Combobox(f, textvariable=self.game_var, values=list(GAME_MODES.values()), state="readonly", width=40)
        cb.grid(row=r, column=1, sticky="w", padx=6, pady=(6, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self._layout_changed())
        ttk.Label(f, text="Which face").grid(row=r, column=2, sticky="w", padx=(18, 0), pady=(6, 0))
        self.which_cb = ttk.Combobox(f, textvariable=self.which_var, state="readonly", width=16)
        self.which_cb.grid(row=r, column=3, sticky="w", padx=6, pady=(6, 0))
        self.which_cb.bind("<<ComboboxSelected>>", lambda e: self._which_changed())
        r += 1
        ttk.Label(f, text="Bottom pane").grid(row=r, column=0, sticky="w", pady=(6, 0))
        self.region_var = tk.StringVar()
        self.region_cb = ttk.Combobox(f, textvariable=self.region_var, state="readonly", width=40)
        self.region_cb.grid(row=r, column=1, sticky="w", padx=6, pady=(6, 0))
        self.region_cb.bind("<<ComboboxSelected>>", lambda e: self._region_changed())
        ttk.Label(f, text="Tip: double-click a window in the source to show it here", style="Muted.TLabel").grid(
            row=r, column=2, columnspan=2, sticky="w", padx=(18, 0), pady=(6, 0))
        r += 1
        self.follow_cb = ttk.Checkbutton(f, text="Follow the face as it moves (for full-screen cameras)",
                                         variable=self.follow_var, command=self._follow_changed)
        self.follow_cb.grid(row=r, column=1, columnspan=3, sticky="w", padx=6, pady=(6, 0))
        r += 1
        b = ttk.Frame(f)
        b.grid(row=r, column=1, columnspan=3, sticky="w", padx=6, pady=(8, 0))
        ttk.Button(b, text="Find the face again", command=self._redetect).pack(side="left")
        ttk.Button(b, text="Reset boxes to automatic", command=self._reset_boxes).pack(side="left", padx=6)
        self.face_lbl = ttk.Label(f, style="Muted.TLabel")
        self.face_lbl.grid(row=r + 1, column=1, columnspan=3, sticky="w", padx=6, pady=(6, 0))
        self.cover_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Keep captions that are already in the clip out of the crop (zooms in a little; "
                               "they're never blurred)",
                        variable=self.cover_var, command=self._cover_changed).grid(row=r + 2, column=1, columnspan=3,
                                                                                   sticky="w", padx=6, pady=(6, 0))
        self.cover_lbl = ttk.Label(f, style="Muted.TLabel")
        self.cover_lbl.grid(row=r + 3, column=1, columnspan=3, sticky="w", padx=6)

    def _build_captions_tab(self):
        f = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(f, text=" Captions ")
        self.caps_on = tk.BooleanVar(value=True)
        self.style_var = tk.StringVar()
        self.pos_var = tk.StringVar()
        ttk.Checkbutton(f, text="Burn captions into the video", variable=self.caps_on,
                        command=self._caps_changed).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(f, text="Style").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.style_cb = ttk.Combobox(f, textvariable=self.style_var, state="readonly", width=36)
        self.style_cb.grid(row=1, column=1, sticky="w", padx=6, pady=(6, 0))
        self.style_cb.bind("<<ComboboxSelected>>", lambda e: self._caps_changed())
        lk = ttk.Label(f, text="Change how styles look…", style="Link.TLabel", cursor="hand2")
        lk.grid(row=1, column=2, sticky="w", pady=(6, 0))
        lk.bind("<Button-1>", lambda e: self.app.show_tab("styles"))
        ttk.Label(f, text="Position").grid(row=2, column=0, sticky="w", pady=(6, 0))
        cb = ttk.Combobox(f, textvariable=self.pos_var, values=list(CAPTION_POSITIONS.values()), state="readonly",
                          width=36)
        cb.grid(row=2, column=1, sticky="w", padx=6, pady=(6, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self._caps_changed())
        bb = ttk.Frame(f)
        bb.grid(row=3, column=1, sticky="w", padx=6, pady=(8, 0))
        ttk.Button(bb, text="Make captions again", command=self._retranscribe).pack(side="left")
        self.eng_lbl = ttk.Label(f, style="Muted.TLabel")
        self.eng_lbl.grid(row=4, column=1, sticky="w", padx=6, pady=(6, 0))
        sp = ttk.LabelFrame(f, text=" Speakers (name and colour) ", padding=6)
        sp.grid(row=0, column=3, rowspan=6, sticky="nw", padx=(24, 0))
        self.spk_frame = sp

    def _build_hook_tab(self):
        """One tab for the words around the clip: an optional title over the first seconds, the timing, and
        the text the post goes up with."""
        from ..captions import HOOK_STYLES
        f = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(f, text=" Title, timing & post text ")
        self.hook_on = tk.BooleanVar()
        self.hook_text = tk.StringVar()
        self.hook_look = tk.StringVar()
        self.hook_secs = tk.StringVar(value="2.5")
        self.tight_var = tk.BooleanVar()
        self.cut_var = tk.BooleanVar()
        self.pause_var = tk.StringVar(value="0.8")
        self.cold_var = tk.BooleanVar()
        self.cold_s = tk.StringVar()
        self.cold_e = tk.StringVar()
        f.columnconfigure(0, weight=1)
        f.columnconfigure(1, weight=1)
        f.columnconfigure(2, weight=1)

        # ---- on-screen title
        a = ttk.LabelFrame(f, text=" Title on the video (optional) ")
        a.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        ttk.Checkbutton(a, text="Show a title over the first seconds", variable=self.hook_on,
                        command=self._hook_toggled).pack(anchor="w")
        ttk.Label(a, style="Muted.TLabel", wraplength=300, justify="left",
                  text="Big text at the very start, e.g. \"Nora has had enough\" - a reason not to swipe away. "
                       "Off by default.").pack(anchor="w", pady=(2, 6))
        self.hook_row = ttk.Frame(a)
        self.hook_row.pack(fill="x")
        e = ttk.Entry(self.hook_row, textvariable=self.hook_text, width=34)
        e.pack(fill="x")
        e.bind("<FocusOut>", lambda ev: self._hook_changed())
        e.bind("<Return>", lambda ev: self._hook_changed())
        r = ttk.Frame(self.hook_row)
        r.pack(fill="x", pady=(6, 0))
        cb = ttk.Combobox(r, textvariable=self.hook_look, values=list(HOOK_STYLES.values()), state="readonly",
                          width=20)
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda ev: self._hook_changed())
        ttk.Label(r, text="for").pack(side="left", padx=(8, 4))
        ttk.Spinbox(r, from_=1, to=6, increment=0.5, textvariable=self.hook_secs, width=4,
                    command=self._hook_changed).pack(side="left")
        ttk.Label(r, text="seconds").pack(side="left", padx=4)

        # ---- timing
        b = ttk.LabelFrame(f, text=" Timing ")
        b.grid(row=0, column=1, sticky="nsew", padx=(0, 8))
        ttk.Checkbutton(b, text="Start on the first word, end right after the last", variable=self.tight_var,
                        command=self._hook_changed).pack(anchor="w")
        r1 = ttk.Frame(b)
        r1.pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(r1, text="Cut silences longer than", variable=self.cut_var,
                        command=self._hook_changed).pack(side="left")
        ttk.Spinbox(r1, from_=0.4, to=3, increment=0.1, textvariable=self.pause_var, width=4,
                    command=self._hook_changed).pack(side="left", padx=4)
        ttk.Label(r1, text="s").pack(side="left")
        ttk.Checkbutton(b, text="Play the best bit first, then the clip from the start", variable=self.cold_var,
                        command=self._hook_changed).pack(anchor="w", pady=(6, 0))
        r2 = ttk.Frame(b)
        r2.pack(anchor="w", pady=(2, 0), padx=(22, 0))
        ttk.Label(r2, text="from").pack(side="left")
        for i, v in enumerate((self.cold_s, self.cold_e)):
            w = ttk.Entry(r2, textvariable=v, width=6)
            w.pack(side="left", padx=3)
            w.bind("<FocusOut>", lambda ev: self._hook_changed())
            if i == 0:
                ttk.Label(r2, text="to").pack(side="left")
        ttk.Button(r2, text="Find it", command=self._find_cold).pack(side="left", padx=4)
        self.len_lbl = ttk.Label(b, style="Muted.TLabel")
        self.len_lbl.pack(anchor="w", pady=(6, 0))

        # ---- post text
        c = ttk.LabelFrame(f, text=" Text the post goes up with ")
        c.grid(row=0, column=2, sticky="nsew")
        self.ptitle = tk.StringVar()
        self.ptags = tk.StringVar()
        ttk.Label(c, text="Title").grid(row=0, column=0, sticky="w")
        e = ttk.Entry(c, textvariable=self.ptitle, width=36)
        e.grid(row=0, column=1, sticky="ew", padx=6)
        e.bind("<FocusOut>", lambda ev: self._save_post_text())
        ttk.Label(c, text="Caption").grid(row=1, column=0, sticky="nw", pady=(6, 0))
        self.pcap = tk.Text(c, width=36, height=3, wrap="word", font=("Segoe UI", 10))
        self.pcap.grid(row=1, column=1, sticky="ew", padx=6, pady=(6, 0))
        self.pcap.bind("<FocusOut>", lambda ev: self._save_post_text())
        ttk.Label(c, text="Hashtags").grid(row=2, column=0, sticky="w", pady=(6, 0))
        e = ttk.Entry(c, textvariable=self.ptags, width=36)
        e.grid(row=2, column=1, sticky="ew", padx=6, pady=(6, 0))
        e.bind("<FocusOut>", lambda ev: self._save_post_text())
        c.columnconfigure(1, weight=1)
        rb = ttk.Frame(c)
        rb.grid(row=3, column=1, sticky="w", padx=6, pady=(8, 0))
        self.ai_btn = ttk.Button(rb, text="✨ Write them for me", command=self._write_text)
        self.ai_btn.pack(side="left")
        self.ai_note = ttk.Label(rb, style="Muted.TLabel")
        self.ai_note.pack(side="left", padx=8)
        from .tooltip import tip
        tip(self.ai_btn, "A free AI writes them from what's said in the clip - no key, no sign-up (it's sent "
                         "the clip's words and title). With a Gemini key in Settings, Google's Gemini writes them.")
        ttk.Label(c, style="Muted.TLabel", wraplength=330, justify="left",
                  text="Empty caption or hashtags use the defaults from Upload. YouTube uses the title; the others "
                       "use the caption.").grid(row=4, column=1, sticky="w", padx=6, pady=(6, 0))

    def _hook_toggled(self):
        if self._loading or not self.proj:
            return
        ed = self.proj.setdefault("edit", {})
        if self.hook_on.get():
            if not self.hook_text.get().strip():
                self.hook_text.set(ed.get("hook_text_off") or (self.proj.get("title") or self.proj["name"])[:60])
        else:
            ed["hook_text_off"] = self.hook_text.get().strip()
            self.hook_text.set("")
        self._hook_widgets()
        self._hook_changed()

    def _hook_widgets(self):
        """The title's text and look only show while it's switched on."""
        if self.hook_on.get():
            if not self.hook_row.winfo_ismapped():
                self.hook_row.pack(fill="x")
        else:
            self.hook_row.pack_forget()

    def _write_text(self):
        """A free AI writes them (no key or sign-up); Gemini does if you've added a Gemini key. If no AI answers,
        a simple suggestion is made from the clip."""
        from .. import ai_text
        p = self.proj
        if not p:
            return
        key = self.app.settings.api_key("gemini")
        self.ai_btn.state(["disabled"])
        self.ai_note.configure(text="Writing…")
        pid = p["id"]

        def work():
            res, who, err = None, "", None
            try:
                if key:
                    res, who = ai_text.generate(p, key), "Gemini"
            except Exception as e:
                err = str(e)
            if res is None:
                try:
                    res, who = ai_text.generate_free(p), "a free AI (Pollinations)"
                except Exception as e:
                    err = err or str(e)
            if res is None:
                res, who = ai_text.suggest_local(p), ""
            self.app.jobs.call(lambda: self._ai_done(pid, res, err if not who else None, who))

        import threading
        threading.Thread(target=work, daemon=True).start()

    def _ai_done(self, pid, res, err, who=""):
        self.ai_btn.state(["!disabled"])
        if self.proj and self.proj["id"] == pid:
            self._put_text(res)
            self.ai_note.configure(text=f"Written by {who} - change anything you like." if who else
                                   "No AI answered, so this is a simple suggestion from the clip.")

    def _put_text(self, out):
        self.ptitle.set(out.get("title", ""))
        self.pcap.delete("1.0", "end")
        self.pcap.insert("1.0", out.get("caption", ""))
        self.ptags.set(out.get("hashtags", ""))
        self._save_post_text()

    def _hook_changed(self):
        if self._loading or not self.proj:
            return
        from ..captions import HOOK_STYLES
        ed = self.proj.setdefault("edit", {})
        ed["hook_text"] = self.hook_text.get().strip()
        ed["hook_style"] = next((k for k, v in HOOK_STYLES.items() if v == self.hook_look.get()), "box")
        try:
            ed["hook_dur"] = max(0.8, float(self.hook_secs.get()))
        except ValueError:
            pass
        ed["tight"] = bool(self.tight_var.get())
        ed["cut_pauses"] = bool(self.cut_var.get())
        try:
            ed["pause"] = max(0.4, float(self.pause_var.get()))
        except ValueError:
            pass
        if self.cold_var.get():
            try:
                ed["cold_open"] = [float(self.cold_s.get()), float(self.cold_e.get())]
            except ValueError:
                ed["cold_open"] = None
        else:
            ed["cold_open"] = None
        self.app.project_changed(self.pid)

    def _find_cold(self):
        if not self.proj:
            return
        from .. import edit as edit_mod
        try:
            hl = edit_mod.find_highlight(self.proj)
        except Exception as e:
            messagebox.showerror("Chimpanzee", str(e))
            return
        if not hl:
            messagebox.showinfo("Chimpanzee", "Couldn't find a stand-out moment (the clip may be too short).")
            return
        self.cold_s.set(f"{hl[0]:.2f}")
        self.cold_e.set(f"{hl[1]:.2f}")
        self.cold_var.set(True)
        self._hook_changed()

    def _build_transcript_tab(self):
        f = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(f, text=" Transcript ")
        wrap = ttk.Frame(f)
        wrap.pack(side="left", fill="both", expand=True)
        self.tt = ttk.Treeview(wrap, columns=("time", "spk", "text"), show="headings", height=6)
        for c, t, w in (("time", "Time", 70), ("spk", "Speaker", 120), ("text", "What was said", 700)):
            self.tt.heading(c, text=t)
            self.tt.column(c, width=w, anchor="w", stretch=(c == "text"))
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tt.yview)
        self.tt.configure(yscrollcommand=sb.set)
        self.tt.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tt.bind("<Double-1>", lambda e: self._edit_line())
        self.tt.bind("<Button-3>", self._line_menu)
        self.tt.bind("<<TreeviewSelect>>", lambda e: self._jump_line())
        b = ttk.Frame(f)
        b.pack(side="left", fill="y", padx=(8, 0))
        ttk.Button(b, text="Edit line…", command=self._edit_line).pack(fill="x")
        ttk.Button(b, text="Change speaker…", command=self._change_speaker).pack(fill="x", pady=4)
        ttk.Button(b, text="Delete line", command=self._delete_line).pack(fill="x")
        ttk.Label(b, text="Click a line to jump\nthere in the preview.", style="Muted.TLabel").pack(pady=(10, 0))

    # ------------------------------------------------------------------ loading
    def load(self, pid):
        self.pid = pid
        self.proj = self.app.projects.get(pid) if pid else None
        self.frame_img = None
        self.frame_t = None
        if not self.proj:
            self.title_var.set("No clip selected — double-click a clip on the Clips tab")
            self.src.delete("all")
            self.prev.delete("all")
            if hasattr(self, "player"):
                self.player.close()
            self.timeline.set_project(None)
            return
        p = self.proj
        self.player.close()
        self._preview_key = None
        self._set_play_btn()
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._snap = self._state()
        self._undo_buttons()
        web = getattr(self.app, "web", None)
        if web:      # the new window draws its own timeline and frames: don't start the hidden window's ffmpeg work
            self.timeline.proj = p
        else:
            self.timeline.set_project(p)
        self.title_var.set(p["name"])
        dur = p["info"]["duration"]
        self.scale.configure(to=max(0.1, dur))
        trim = p.get("trim") or [0, None]
        self.t = min(dur, float(trim[0] or 0) + min(1.0, dur / 3))
        self.time_var.set(self.t)
        self.refresh_controls()
        if not web:
            self._grab(self.t)

    def on_project_changed(self):
        if self.proj and not self.drag:
            self._record()
            self.refresh_controls()
            self.timeline.draw()
            self.redraw()
            if not self.player.playing:
                self._schedule_still()

    # ------------------------------------------------------------------ undo / redo
    VOLATILE = ("status", "output", "posts", "rendered_at", "error", "account_renders", "autopost", "origin",
                "info", "analysis", "reel_stale")

    def _state(self):
        import copy
        import json
        p = self.proj or {}
        st = {k: copy.deepcopy(v) for k, v in p.items() if k not in self.VOLATILE}
        return json.dumps(st, sort_keys=True, default=str)

    def _record(self):
        if self._restoring or not self.proj:
            return
        cur = self._state()
        if self._snap is not None and cur != self._snap:
            self.undo_stack.append(self._snap)
            del self.undo_stack[:-100]
            self.redo_stack.clear()
        self._snap = cur
        self._undo_buttons()

    def _restore(self, state):
        import json
        p = self.proj
        for k in [k for k in p if k not in self.VOLATILE]:
            del p[k]
        p.update(json.loads(state))
        self._snap = state
        self._restoring = True
        try:
            self.app.project_changed(self.pid)
        finally:
            self._restoring = False
        self.timeline.draw()
        self._undo_buttons()

    def undo(self):
        if self.proj and self.undo_stack:
            self.redo_stack.append(self._state())
            self._restore(self.undo_stack.pop())
            self.app.status("Undone")

    def redo(self):
        if self.proj and self.redo_stack:
            self.undo_stack.append(self._state())
            self._restore(self.redo_stack.pop())
            self.app.status("Redone")

    def _undo_buttons(self):
        self.undo_btn.state(["!disabled"] if self.undo_stack else ["disabled"])
        self.redo_btn.state(["!disabled"] if self.redo_stack else ["disabled"])

    # ------------------------------------------------------------------ timeline, playhead, playback
    def _trim_range(self):
        p = self.proj
        tr = (p.get("trim") or [0, None]) if p else [0, None]
        return float(tr[0] or 0), float(tr[1] or (p["info"]["duration"] if p else 0))

    def seek(self, t, final=True):
        if not self.proj:
            return
        if final:
            self.timeline.focus_set()
        if self.player.playing:
            self.player.pause()
            self._set_play_btn()
        t = max(0.0, min(float(t), float(self.proj["info"]["duration"]) - 0.02))
        self.t = t
        self.time_var.set(t)
        self.timeline.set_time(t)
        self._scrub()

    def _trim_dragged(self):
        self.app.project_changed(self.pid)

    def _edit_word(self, w):
        from .dialogs import ask_text
        self.seek(float(w["s"]))
        new = ask_text(self.app.root, "Fix a word", "What was said:", str(w.get("w", "")))
        if new is not None and new.strip() and new.strip() != w.get("w"):
            w["w"] = new.strip()
            self.app.project_changed(self.pid)

    def _segs(self):
        from .. import edit as edit_mod
        return edit_mod.segments(self.proj)

    def _src_to_reel(self, t):
        segs, off = self._segs(), 0.0
        cold = 1 if (self.proj.get("edit") or {}).get("cold_open") and len(segs) > 1 else 0
        offs = []
        for s, e in segs:
            offs.append(off)
            off += e - s
        for i in range(cold, len(segs)):
            s, e = segs[i]
            if t < e:
                return offs[i] + max(0.0, t - s)
        return 0.0

    def _reel_to_src(self, t):
        off = 0.0
        for s, e in self._segs():
            if t < off + (e - s):
                return s + (t - off)
            off += e - s
        return self._trim_range()[1]

    def _set_vol(self):
        v = round(float(self.vol.get()), 2)
        self.player.set_volume(v)
        self.app.settings.set("preview_volume", v, save=False)

    def _nudge_vol(self, d):
        self.vol.set(max(0.0, min(1.0, float(self.vol.get()) + d)))
        self._set_vol()
        self.prev_note.configure(text=f"Volume {int(float(self.vol.get()) * 100)}%")

    def _wheel_vol(self, e):
        self._nudge_vol(0.05 if e.delta > 0 else -0.05)
        return "break"

    def _set_play_btn(self):
        if self._preview_busy:
            self.play_btn.configure(text="Making…")
        else:
            self.play_btn.configure(text="⏸  Pause" if self.player.playing else "▶  Play reel")

    def toggle_play(self):
        if not self.proj:
            return
        if self.player.playing:
            t = self.player.pause()
            self._stop_feed()
            self._set_play_btn()
            self.seek(self._reel_to_src(t))
            return
        key = self._state()
        if self._preview_key == key and self.player.video:
            self._start_play()
        elif not self._preview_busy:
            self._make_preview(key)

    def _start_play(self):
        rt = self._src_to_reel(self.t)
        if rt >= self.player.duration - 0.2:
            rt = 0.0
        self.prev_note.configure(text="Space to pause. Click the timeline to jump.")
        self.player.play(rt)
        self._set_play_btn()

    def _make_preview(self, key):
        """Play the reel straight away: its own filters run as it plays, at preview size (no file first).
        The source clip plays alongside it in the big view."""
        import copy
        import shutil
        p = self.proj
        snap = copy.deepcopy(p)
        settings = dict(self.app.settings.data, save_srt=False, loudnorm=False, fps="30")
        self._preview_busy = True
        self._set_play_btn()
        self.player.close()
        self.prev_note.configure(text="Getting it ready…")
        size = (PREV_W - PREV_W % 2, PREV_H - PREV_H % 2)
        old = getattr(self, "_live_dir", None)

        def work(job, progress):
            if old:
                shutil.rmtree(old, ignore_errors=True)
            return render.render(snap, None, settings, self.app.styles, live_size=size)

        def done(job):
            self._preview_busy = False
            self._live_dir = job.result["dir"]
            if not self.proj or self.proj.get("id") != snap["id"]:
                self._set_play_btn()
                return
            try:
                self.player.load_live(job.result)
            except Exception as e:
                log.warning("preview load failed: %s", e)
                self._set_play_btn()
                return
            self._preview_key = key
            self._start_play()

        def fail(job, e):
            self._preview_busy = False
            self._set_play_btn()
            self.prev_note.configure(text="Couldn't make the preview. Details are in the log.")
            log.warning("preview failed: %s", e)

        def cancelled(job):
            self._preview_busy = False
            self._set_play_btn()
            self.prev_note.configure(text="Stopped.")

        self.app.jobs.submit("render", f"Preview of {p['name']}", work, p["id"], done, fail, cancelled)

    def _play_time(self, rt):
        st = self._reel_to_src(rt)
        self.t = st
        self.timeline.set_time(st)
        self._source_frame(st)
        self.time_lbl.configure(text=f"{fmt_time(rt, ms=True)} / {fmt_time(self.player.duration)}")

    def _source_frame(self, st):
        """Show the source clip moving in the big view while the reel plays (about 15 frames a second)."""
        if not self.proj or not self.app.settings.get("play_source", True):
            return
        from .player import SourceFeed
        s, _ox, _oy = self._geom()
        size = (max(2, int(self.proj["info"]["width"] * s) // 2 * 2), max(2, int(self.proj["info"]["height"] * s)
                                                                       // 2 * 2))
        feed = getattr(self, "_feed", None)
        if feed is None or feed.video != str(self.proj["source"]) or feed.size != size:
            if feed:
                feed.close()
            feed = self._feed = SourceFeed(self.proj["source"], size)
        img = feed.frame_at(st)
        if img is not None:
            self.frame_img = img
            self.redraw()

    def _stop_feed(self):
        if getattr(self, "_feed", None):
            self._feed.close()

    def _play_ended(self):
        self._stop_feed()
        self._set_play_btn()
        self.prev_note.configure(text="Press ▶ or Space to watch it again.")
        self.seek(self._trim_range()[0])

    def key(self, e):
        """Editor shortcuts (only while the Edit tab is showing and you're not typing in a box)."""
        if not self.proj or not self.app.is_showing(self.frame):
            return
        w = e.widget
        try:
            if isinstance(w, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox, ttk.Spinbox)) or \
                    str(w.winfo_toplevel()) != str(self.app.root):
                return
        except Exception:
            return
        k, ctrl, shift = e.keysym.lower(), bool(e.state & 0x4), bool(e.state & 0x1)
        if k == "space" and isinstance(w, (ttk.Button, ttk.Checkbutton, ttk.Radiobutton, tk.Button)):
            return   # Space presses the focused button; don't also play
        if k in ("left", "right", "home", "end") and isinstance(w, (ttk.Treeview, ttk.Scale, tk.Listbox)):
            return
        step = 1.0 if shift else 1 / 30
        if k == "space":
            self.toggle_play()
        elif k == "left":
            self.seek(self.t - step)
        elif k == "right":
            self.seek(self.t + step)
        elif k == "home":
            self.seek(self._trim_range()[0])
        elif k == "end":
            self.seek(self._trim_range()[1] - 0.05)
        elif k == "i" and not ctrl:
            self._set_start()
        elif k == "o" and not ctrl:
            self._set_end()
        elif ctrl and (k == "y" or (k == "z" and shift)):
            self.redo()
        elif ctrl and k == "z":
            self.undo()
        else:
            return
        return "break"

    def on_job(self, job):
        if job.status == "running":
            self.job_var.set(f"{job.title}: {job.message} {int(job.progress * 100)}%")
        else:
            self.job_var.set("")

    def refresh_controls(self):
        p = self.proj
        if not p:
            return
        self._loading = True
        lay = p["layout"]
        self.layout_var.set(LAYOUTS.get(lay["type"], ""))
        r = min(SPLITS, key=lambda k: abs(k - float(lay.get("ratio", 0.4))))
        self.split_var.set(SPLITS[r])
        self.game_var.set(GAME_MODES.get(lay.get("game_mode", "crop")))
        a = p.get("analysis") or {}
        faces = a.get("faces") or []
        self.which_cb.configure(values=[f"Face {i + 1}" + (" (main)" if i == 0 else "") for i in range(len(faces))]
                                or ["—"])
        self.which_var.set(f"Face {lay.get('face_index', 0) + 1}" + (" (main)" if lay.get("face_index", 0) == 0 else "")
                           if faces else "—")
        regs = a.get("regions") or []
        auto = "Automatic (everything next to the cam)"
        self.region_cb.configure(values=[auto] + [r["label"] for r in regs])
        gi = lay.get("game_region")
        self.region_var.set(regs[gi]["label"] if isinstance(gi, int) and gi < len(regs) else auto)
        self.region_cb.configure(state="readonly" if regs else "disabled")
        self.follow_var.set(bool(lay.get("face_follow")))
        self.follow_cb.configure(state="normal" if lay.get("face_track") else "disabled")
        st = p["status"].get("face")
        msg = {"found": "Face found" + (" inside a webcam overlay." if a.get("cam_rect") else "."),
               "missing": ("No face in this clip. If it was cut down to vertical from a stream recording, the "
                           "facecam was probably cropped off: add the original landscape clip instead."
                           if p["info"]["width"] < p["info"]["height"] else
                           "No face found. Drag the yellow box onto the facecam."),
               "running": "Looking for the face…", "failed": "Face search failed — drag the box by hand."}.get(st, "")
        if lay.get("face_manual"):
            msg = "Face box set by hand."
        self.face_lbl.configure(text=msg)
        # captions
        names = [s["name"] for s in self.app.styles]
        self.style_cb.configure(values=names)
        self.style_var.set(get_style(self.app.styles, p.get("style_id") or "bold_pop")["name"])
        self.pos_var.set(CAPTION_POSITIONS.get(p.get("caption_pos", "split")))
        self.caps_on.set(bool(p.get("captions_on", True)))
        tr = p.get("transcript") or {}
        if tr.get("words"):
            from ..engines.registry import info
            self.eng_lbl.configure(text=f"Made with {info(tr.get('engine')).get('name', tr.get('engine', '?'))}"
                                        + (f" · language: {tr.get('language')}" if tr.get("language") else ""))
        else:
            self.eng_lbl.configure(text="No captions yet.")
        self._build_speakers()
        self._fill_transcript()
        # trim
        trim = p.get("trim") or [0, None]
        t1 = trim[1] if trim[1] else p["info"]["duration"]
        from .. import edit as edit_mod
        self.trim_lbl.configure(text=f"Using {fmt_time(trim[0] or 0)} – {fmt_time(t1)}  ·  reel "
                                     f"{fmt_time(edit_mod.duration(edit_mod.segments(self.proj)))} long")
        # hook & timing
        from .. import edit as edit_mod
        from ..captions import HOOK_STYLES
        ed = edit_mod.settings_of(p)
        self.hook_text.set(ed.get("hook_text", ""))
        self.hook_on.set(bool(ed.get("hook_text")))
        self._hook_widgets()
        self.hook_look.set(HOOK_STYLES.get(ed.get("hook_style", "box")))
        self.hook_secs.set(str(ed.get("hook_dur", 2.5)))
        self.tight_var.set(bool(ed.get("tight")))
        self.cut_var.set(bool(ed.get("cut_pauses")))
        self.pause_var.set(str(ed.get("pause", 0.8)))
        co = ed.get("cold_open")
        self.cold_var.set(bool(co))
        if co:
            self.cold_s.set(f"{co[0]:.2f}")
            self.cold_e.set(f"{co[1]:.2f}")
        try:
            segs = edit_mod.segments(p)
            new_len = edit_mod.duration(segs)
            t1_ = (p.get("trim") or [0, None])[1] or p["info"]["duration"]
            old_len = t1_ - float((p.get("trim") or [0])[0] or 0)
            self.len_lbl.configure(text=f"Reel length: {fmt_time(new_len, ms=True)} (clip {fmt_time(old_len, ms=True)})"
                                   + (f", {len(segs)} pieces" if len(segs) > 1 else ""))
        except Exception:
            pass
        self.cover_var.set(bool(p.get("cover_old_captions", False)))
        cov = projmod.lay_avoid(p) if p.get("cover_old_captions", False) else (p.get("analysis") or {}).get("burned_captions")
        self.cover_lbl.configure(text="Captions found in the clip (red box)." if cov else
                                 "No captions found in the clip.")
        # post text
        self.ptitle.set(p.get("title") or "")
        self.pcap.delete("1.0", "end")
        self.pcap.insert("1.0", p.get("caption_text") or "")
        self.ptags.set(p.get("hashtags") or "")
        self._loading = False

    def _build_speakers(self):
        for w in self.spk_frame.winfo_children():
            w.destroy()
        tr = (self.proj or {}).get("transcript") or {}
        spk = tr.get("speakers") or {}
        if not spk:
            ttk.Label(self.spk_frame, text="Speakers appear after captions are made.", style="Muted.TLabel").pack()
            return
        for i, (sid, info) in enumerate(spk.items()):
            row = ttk.Frame(self.spk_frame)
            row.pack(fill="x", pady=2)
            btn = tk.Button(row, width=3, bg=info.get("color", "#FFFFFF"), activebackground=info.get("color"),
                            relief="flat", command=lambda s=sid: self._pick_color(s))
            btn.pack(side="left")
            var = tk.StringVar(value=info.get("name", sid))
            ent = ttk.Entry(row, textvariable=var, width=18)
            ent.pack(side="left", padx=6)
            ent.bind("<FocusOut>", lambda e, s=sid, v=var: self._rename(s, v.get()))
            ent.bind("<Return>", lambda e, s=sid, v=var: self._rename(s, v.get()))
            n = sum(1 for w in tr.get("words", []) if w.get("spk") == sid)
            ttk.Label(row, text=f"{n} words", style="Muted.TLabel").pack(side="left")

    def _fill_transcript(self):
        self.tt.delete(*self.tt.get_children())
        p = self.proj
        tr = (p or {}).get("transcript") or {}
        words = tr.get("words") or []
        spk = tr.get("speakers") or {}
        self._lines = projmod.transcript_lines(p) if words else []
        for i, idxs in enumerate(self._lines):
            ws = [words[k] for k in idxs]
            name = (spk.get(ws[0].get("spk")) or {}).get("name", ws[0].get("spk"))
            self.tt.insert("", "end", iid=str(i), values=(fmt_time(ws[0]["s"], ms=True), name,
                                                         " ".join(w["w"] for w in ws)))

    # ------------------------------------------------------------------ frames
    def _scrub(self, _=None):
        if not self.proj:
            return
        self.t = float(self.time_var.get())
        self.timeline.set_time(self.t)
        self.time_lbl.configure(text=f"{fmt_time(self.t, ms=True)} / {fmt_time(self.proj['info']['duration'])}")
        self._grab_token += 1
        tok = self._grab_token
        self.app.root.after(160, lambda: tok == self._grab_token and self._grab(self.t))

    def _grab(self, t):
        p = self.proj
        if not p or not ffmpeg_tools.have_ffmpeg():
            return
        self._grab_token += 1
        tok = self._grab_token
        src, info = p["source"], p["info"]

        def work():
            try:
                arr = ffmpeg_tools.grab_frame(src, t, width=min(1280, info["width"]))
                img = Image.fromarray(arr)
            except Exception as e:
                log.warning("frame grab failed: %s", e)
                img = None
            self.app.jobs.call(self._got_frame, tok, t, img)

        threading.Thread(target=work, daemon=True).start()

    def _got_frame(self, tok, t, img):
        if tok != self._grab_token or img is None:
            return
        self.frame_img = img
        self.frame_t = t
        if not self.player.playing:
            self.time_lbl.configure(text=f"{fmt_time(t, ms=True)} / {fmt_time(self.proj['info']['duration'])}")
            self.redraw()
            self._schedule_still()

    # ------------------------------------------------------------------ drawing
    def _geom(self):
        """(scale, ox, oy) mapping source px -> canvas px."""
        p = self.proj
        cw, ch = max(10, self.src.winfo_width()), max(10, self.src.winfo_height())
        sw, sh = p["info"]["width"], p["info"]["height"]
        s = min(cw / sw, ch / sh)
        return s, (cw - sw * s) / 2, (ch - sh * s) / 2

    def redraw(self):
        theme.style_text(self.src)
        theme.style_text(self.prev)
        self.src.delete("all")
        if not self.proj or self.frame_img is None:
            return
        s, ox, oy = self._geom()
        sw, sh = self.proj["info"]["width"], self.proj["info"]["height"]
        want = (max(1, int(sw * s)), max(1, int(sh * s)))
        disp = self.frame_img if abs(self.frame_img.width - want[0]) <= 2 else \
            self.frame_img.resize(want, Image.BILINEAR)
        self._src_tk = ImageTk.PhotoImage(disp)
        self.src.create_image(ox, oy, image=self._src_tk, anchor="nw")
        lay = self.proj["layout"]
        for i, r in enumerate((self.proj.get("analysis") or {}).get("regions") or []):
            if r["kind"] == "cam" or not (self._src_hover or self.drag):
                continue   # the other windows found in the clip only show while you're pointing at it
            x, y, w, h = r["rect"]
            chosen = lay.get("game_region") == i
            self.src.create_rectangle(ox + x * s + 3, oy + y * s + 3, ox + (x + w) * s - 3, oy + (y + h) * s - 3,
                                      outline="#FFFFFF" if not chosen else GAME_C, dash=(4, 4), width=1)
            self.src.create_text(ox + (x + w) * s - 8, oy + (y + h) * s - 8, anchor="se", text=r["label"],
                                 fill="#FFFFFF", font=("Tahoma", 8, "bold"))
        cov = projmod.lay_avoid(self.proj)
        if cov:
            self._draw_box(cov, "#FF4040", "OLD CAPTIONS", s, ox, oy)
        if lay.get("game_box") and lay["type"] != "cam_only":
            self._draw_box(lay["game_box"], GAME_C, "GAMEPLAY", s, ox, oy)
        if lay["type"] != "gameplay_only" and lay.get("face_box"):
            label = "FACE" + (" (follows movement)" if lay.get("face_follow") and lay.get("face_track") else "")
            box = self._face_box_now()
            self._draw_box(box, FACE_C, label, s, ox, oy)
        self._compose_preview()

    def _set_src_hover(self, on):
        if on != self._src_hover:
            self._src_hover = on
            if not self.drag:
                self.redraw()

    def _face_box_now(self):
        lay = self.proj["layout"]
        if lay.get("face_follow") and lay.get("face_track") and not lay.get("face_manual"):
            w, h, path = lay["face_track"]
            best = min(path, key=lambda q: abs(q[0] - self.t))
            return [best[1], best[2], w, h]
        return lay["face_box"]

    def _draw_box(self, box, color, label, s, ox, oy):
        x, y, w, h = box
        x0, y0, x1, y1 = ox + x * s, oy + y * s, ox + (x + w) * s, oy + (y + h) * s
        self.src.create_rectangle(x0, y0, x1, y1, outline="#000000", width=4)
        self.src.create_rectangle(x0, y0, x1, y1, outline=color, width=2)
        for cx, cy in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
            self.src.create_rectangle(cx - 5, cy - 5, cx + 5, cy + 5, fill=color, outline="#000000")
        self.src.create_text(x0 + 6, y0 + 6, text=label, anchor="nw", fill=color,
                             font=("Segoe UI", 9, "bold"))

    def _compose_preview(self):
        """Fast approximate preview (no captions) while dragging."""
        p = self.proj
        if not p or self.frame_img is None or self.player.playing:
            return
        lay = p["layout"]
        k = PREV_W / OUT_W
        img = Image.new("RGB", (PREV_W, PREV_H), (0, 0, 0))
        fs = self.frame_img.width / p["info"]["width"]
        pn = panels(lay["type"], float(lay.get("ratio", 0.4)))

        def crop(box):
            x, y, w, h = box
            return self.frame_img.crop((int(x * fs), int(y * fs), int((x + w) * fs), int((y + h) * fs)))

        gx = gy = gw = gh = 0
        if pn["game"]:
            gx, gy, gw, gh = (int(round(v * k)) for v in pn["game"])
            gb = lay.get("game_box") or [0, 0, p["info"]["width"], p["info"]["height"]]
            g = crop(gb)
        if not pn["game"]:
            pass
        elif lay.get("game_mode") == "fit_blur":
            bg = g.copy()
            r = max(gw / bg.width, gh / bg.height)
            bg = bg.resize((max(1, int(bg.width * r)), max(1, int(bg.height * r))))
            bg = bg.crop(((bg.width - gw) // 2, (bg.height - gh) // 2, (bg.width - gw) // 2 + gw,
                          (bg.height - gh) // 2 + gh)).filter(ImageFilter.GaussianBlur(6))
            img.paste(bg, (gx, gy))
            r = min(gw / g.width, gh / g.height)
            fg = g.resize((max(1, int(g.width * r)), max(1, int(g.height * r))))
            img.paste(fg, (gx + (gw - fg.width) // 2, gy + (gh - fg.height) // 2))
        else:
            img.paste(g.resize((max(1, gw), max(1, gh))), (gx, gy))
        if pn["face"] and lay.get("face_box"):
            fx, fy, fw, fh = (int(round(v * k)) for v in pn["face"])
            f = crop(self._face_box_now()).resize((max(1, fw), max(1, fh)))
            if lay["type"] == "face_bubble":
                m = Image.new("L", (fw, fh), 0)
                ImageDraw.Draw(m).rounded_rectangle([0, 0, fw - 1, fh - 1], radius=int(BUBBLE_RADIUS * k), fill=255)
                img.paste(f, (fx, fy), m)
                ImageDraw.Draw(img).rounded_rectangle([fx, fy, fx + fw - 1, fy + fh - 1],
                                                      radius=int(BUBBLE_RADIUS * k), outline="white", width=2)
            else:
                img.paste(f, (fx, fy))
        self._show_preview(img)

    def _show_preview(self, img):
        self._prev_tk = ImageTk.PhotoImage(img)
        self.prev.delete("all")
        self.prev.create_image(0, 0, image=self._prev_tk, anchor="nw")

    def _schedule_still(self):
        """Accurate preview with captions, rendered by FFmpeg after a short pause."""
        if self._still_after:
            self.app.root.after_cancel(self._still_after)
        self._still_after = self.app.root.after(700, self._render_still)

    def _render_still(self):
        self._still_after = None
        p = self.proj
        if not p or self.frame_img is None or self.drag or self.player.playing:
            return
        self._still_token += 1
        tok = self._still_token
        snapshot = __import__("copy").deepcopy(p)
        t = self.t
        out = paths.WORK_DIR / f"still-{p['id']}-{tok}.png"

        def work():
            img = None
            try:
                render.render_still(snapshot, t, out, self.app.styles)
                img = Image.open(out).convert("RGB").resize((PREV_W, PREV_H), Image.LANCZOS)
            except Exception as e:
                log.warning("still preview failed: %s", e)
            finally:
                try:
                    out.unlink(missing_ok=True)
                except OSError:
                    pass
            self.app.jobs.call(lambda: tok == self._still_token and img is not None and self._show_preview(img))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------ box dragging
    def _hit(self, ex, ey):
        if not self.proj or self.frame_img is None:
            return None
        s, ox, oy = self._geom()
        lay = self.proj["layout"]
        order = []
        if lay["type"] != "gameplay_only" and lay.get("face_box"):
            order.append(("face", self._face_box_now()))
        if lay.get("game_box") and lay["type"] != "cam_only":
            order.append(("game", lay["game_box"]))
        cov = projmod.lay_avoid(self.proj)
        if cov:
            order.append(("cover", cov))
        for name, (x, y, w, h) in order:
            corners = {"nw": (x, y), "ne": (x + w, y), "sw": (x, y + h), "se": (x + w, y + h)}
            for cn, (cx, cy) in corners.items():
                if abs(ox + cx * s - ex) <= 8 and abs(oy + cy * s - ey) <= 8:
                    return name, cn
        for name, (x, y, w, h) in order:
            if ox + x * s <= ex <= ox + (x + w) * s and oy + y * s <= ey <= oy + (y + h) * s:
                return name, "move"
        return None

    def _hover(self, e):
        h = self._hit(e.x, e.y)
        cur = "crosshair"
        if h:
            cur = "fleur" if h[1] == "move" else ("size_nw_se" if h[1] in ("nw", "se") else "size_ne_sw")
        try:
            self.src.configure(cursor=cur)
        except tk.TclError:
            self.src.configure(cursor="crosshair")

    def _press(self, e):
        h = self._hit(e.x, e.y)
        if not h:
            return
        name, mode = h
        lay = self.proj["layout"]
        box = list(self._face_box_now() if name == "face" else
                   (projmod.lay_avoid(self.proj) if name == "cover" else lay["game_box"]))
        self.drag = {"name": name, "mode": mode, "start": (e.x, e.y), "box": box}

    def _move(self, e):
        if not self.drag:
            return
        p = self.proj
        s, ox, oy = self._geom()
        sw, sh = p["info"]["width"], p["info"]["height"]
        dx, dy = (e.x - self.drag["start"][0]) / s, (e.y - self.drag["start"][1]) / s
        x, y, w, h = self.drag["box"]
        name, mode = self.drag["name"], self.drag["mode"]
        lay = p["layout"]
        aspect = None
        if name == "face":
            aspect = panel_aspect(lay["type"], float(lay.get("ratio", 0.4)), "face")
        elif name == "cover":
            aspect = None
        elif lay.get("game_mode") != "fit_blur":
            aspect = panel_aspect(lay["type"], float(lay.get("ratio", 0.4)), "game")
        if mode == "move":
            nx = min(max(0, x + dx), sw - w)
            ny = min(max(0, y + dy), sh - h)
            new = [nx, ny, w, h]
        else:
            ax = x + w if "w" in mode else x          # anchor corner (opposite)
            ay = y + h if "n" in mode else y
            mx = (e.x - ox) / s
            my = (e.y - oy) / s
            nw = max(32, abs(mx - ax))
            nh = max(32, abs(my - ay))
            if aspect:
                if nw / nh > aspect:
                    nh = nw / aspect
                else:
                    nw = nh * aspect
            # keep inside the frame
            maxw = ax if "w" in mode else sw - ax
            maxh = ay if "n" in mode else sh - ay
            if nw > maxw:
                nw = maxw
                if aspect:
                    nh = nw / aspect
            if nh > maxh:
                nh = maxh
                if aspect:
                    nw = nh * aspect
            nx = ax - nw if "w" in mode else ax
            ny = ay - nh if "n" in mode else ay
            new = [nx, ny, nw, nh]
        new = [int(round(v)) for v in new]
        if name == "face":
            lay["face_box"] = new
            lay["face_manual"] = True
            lay["face_follow"] = False
        elif name == "cover":
            p["cover_rect"] = new
        else:
            lay["game_box"] = new
            lay["game_manual"] = True
        self.redraw()

    def _release(self, e):
        if not self.drag:
            return
        self.drag = None
        self.app.project_changed(self.pid)

    # ------------------------------------------------------------------ control handlers
    def _rev(self, mapping, label):
        for k, v in mapping.items():
            if v == label:
                return k
        return None

    def _layout_changed(self):
        if self._loading or not self.proj:
            return
        lay = self.proj["layout"]
        lay["auto"] = False                     # set by hand: keep it (finding the face again or a look won't
        self.proj["layout_locked"] = True       # change it back)
        new_type = self._rev(LAYOUTS, self.layout_var.get()) or lay["type"]
        was_only = lay["type"] == "gameplay_only"
        lay["type"] = new_type
        lay["ratio"] = self._rev(SPLITS, self.split_var.get()) or lay.get("ratio", 0.4)
        new_mode = self._rev(GAME_MODES, self.game_var.get()) or lay.get("game_mode", "crop")
        if new_mode != lay.get("game_mode"):
            lay["region_mode_auto"] = False
        lay["game_mode"] = new_mode
        projmod.refresh_boxes(self.proj)
        self.app.project_changed(self.pid)
        if was_only and new_type != "gameplay_only" and not projmod.face_scanned(self.proj):
            self.app.analyse(self.pid)

    def _region_changed(self, idx=None):
        if self._loading or not self.proj:
            return
        lay = self.proj["layout"]
        regs = (self.proj.get("analysis") or {}).get("regions") or []
        if idx is None:
            label = self.region_var.get()
            idx = next((i for i, r in enumerate(regs) if r["label"] == label), None)
        lay["game_region"] = idx
        lay["game_manual"] = False
        lay["region_mode_auto"] = True
        if lay["type"] in ("gameplay_only", "cam_only") and idx is not None:
            lay["type"] = "split_top"
        projmod.refresh_boxes(self.proj)
        self.app.project_changed(self.pid)

    def _dbl(self, e):
        """Double-click a detected window to show it in the bottom pane."""
        if not self.proj or self.frame_img is None:
            return
        regs = (self.proj.get("analysis") or {}).get("regions") or []
        s, ox, oy = self._geom()
        sx, sy = (e.x - ox) / s, (e.y - oy) / s
        hits = [(r["rect"][2] * r["rect"][3], i) for i, r in enumerate(regs)
                if r["rect"][0] <= sx <= r["rect"][0] + r["rect"][2] and r["rect"][1] <= sy <= r["rect"][1] + r["rect"][3]]
        if hits:
            self._region_changed(min(hits)[1])
        else:
            self.app.status("No window found there — drag the blue box instead.")

    def _which_changed(self):
        if self._loading or not self.proj:
            return
        try:
            idx = int(self.which_var.get().split()[1]) - 1
        except (IndexError, ValueError):
            return
        self.proj["layout"]["face_index"] = idx
        self.proj["layout"]["face_manual"] = False
        projmod.refresh_boxes(self.proj)
        self.app.project_changed(self.pid)

    def _follow_changed(self):
        if self._loading or not self.proj:
            return
        lay = self.proj["layout"]
        lay["face_follow"] = bool(self.follow_var.get()) and bool(lay.get("face_track"))
        if lay["face_follow"]:
            lay["face_manual"] = False
        self.app.project_changed(self.pid)

    def _cover_changed(self):
        if self._loading or not self.proj:
            return
        self.proj["cover_old_captions"] = bool(self.cover_var.get())
        projmod.refresh_boxes(self.proj)
        self.app.project_changed(self.pid)

    def _ab(self):
        if self.pid:
            self.app.show_tab("ab")
            self.app.ab_tab.quick_test(self.pid)

    def _redetect(self):
        if self.proj:
            self.proj["layout"]["face_manual"] = False
            self.app.analyse(self.pid)

    def _reset_boxes(self):
        if not self.proj:
            return
        lay = self.proj["layout"]
        lay["face_manual"] = False
        lay["game_manual"] = False
        projmod.refresh_boxes(self.proj)
        self.app.project_changed(self.pid)

    def _caps_changed(self):
        if self._loading or not self.proj:
            return
        p = self.proj
        p["captions_on"] = bool(self.caps_on.get())
        name = self.style_var.get()
        for s in self.app.styles:
            if s["name"] == name:
                p["style_id"] = s["id"]
        p["caption_pos"] = self._rev(CAPTION_POSITIONS, self.pos_var.get()) or p.get("caption_pos", "split")
        self.app.project_changed(self.pid)

    def _retranscribe(self):
        if self.proj:
            if (self.proj.get("transcript") or {}).get("words") and not messagebox.askyesno(
                    "Chimpanzee", "Make the captions again? Any edits you made to the transcript will be replaced."):
                return
            self.app.transcribe(self.pid)

    def _pick_color(self, sid):
        info = self.proj["transcript"]["speakers"][sid]
        c = colorchooser.askcolor(color=info.get("color"), title=f"Colour for {info.get('name')}")
        if c and c[1]:
            info["color"] = c[1].upper()
            self.app.project_changed(self.pid)

    def _rename(self, sid, name):
        if self._loading or not self.proj:
            return
        info = self.proj["transcript"]["speakers"][sid]
        name = name.strip() or info.get("name")
        if name != info.get("name"):
            info["name"] = name
            self.app.project_changed(self.pid)

    def _set_start(self):
        if self.proj:
            tr = self.proj.setdefault("trim", [0, None])
            if tr[1] and self.t >= tr[1] - 0.5:
                return
            tr[0] = round(self.t, 2)
            self.app.project_changed(self.pid)

    def _set_end(self):
        if self.proj:
            tr = self.proj.setdefault("trim", [0, None])
            if self.t <= (tr[0] or 0) + 0.5:
                return
            tr[1] = round(self.t, 2)
            self.app.project_changed(self.pid)

    def _clear_trim(self):
        if self.proj:
            self.proj["trim"] = [0.0, None]
            self.app.project_changed(self.pid)

    def _save_post_text(self):
        if self._loading or not self.proj:
            return
        p = self.proj
        new = (self.ptitle.get().strip(), self.pcap.get("1.0", "end").strip(), self.ptags.get().strip())
        if new != (p.get("title", ""), p.get("caption_text", ""), p.get("hashtags") or ""):
            p["title"], p["caption_text"] = new[0], new[1]
            p["hashtags"] = new[2] or None
            self.app.project_changed(self.pid)

    # ------------------------------------------------------------------ transcript editing
    def _sel_line(self):
        sel = self.tt.selection()
        if not sel:
            return None
        return int(sel[0])

    def _jump_line(self):
        i = self._sel_line()
        if i is None or not self.proj:
            return
        w = self.proj["transcript"]["words"][self._lines[i][0]]
        self.t = float(w["s"]) + 0.15
        self.time_var.set(self.t)
        self._grab(self.t)

    def _line_menu(self, e):
        row = self.tt.identify_row(e.y)
        if row:
            self.tt.selection_set(row)
        m = tk.Menu(self.tt, tearoff=0)
        m.add_command(label="Edit line…", command=self._edit_line)
        sm = tk.Menu(m, tearoff=0)
        for sid, info in ((self.proj or {}).get("transcript") or {}).get("speakers", {}).items():
            sm.add_command(label=info.get("name", sid), command=lambda s=sid: self._set_speaker(s))
        sm.add_command(label="New speaker", command=lambda: self._set_speaker(self._new_spk()))
        m.add_cascade(label="Change speaker", menu=sm)
        m.add_command(label="Delete line", command=self._delete_line)
        m.tk_popup(e.x_root, e.y_root)

    def _new_spk(self):
        spk = self.proj["transcript"]["speakers"]
        i = 1
        while f"S{i}" in spk:
            i += 1
        return f"S{i}"

    def _edit_line(self):
        i = self._sel_line()
        if i is None:
            return
        words = self.proj["transcript"]["words"]
        idxs = self._lines[i]
        old = " ".join(words[k]["w"] for k in idxs)
        from .dialogs import ask_text
        new = ask_text(self.app.root, "Edit line", "Fix the words (timings are kept):", old)
        if new is not None and new.strip() != old:
            projmod.edit_line(self.proj, idxs, new.strip())
            self.app.project_changed(self.pid)

    def _set_speaker(self, sid):
        i = self._sel_line()
        if i is None:
            return
        words = self.proj["transcript"]["words"]
        idxs = self._lines[i]
        projmod.edit_line(self.proj, idxs, " ".join(words[k]["w"] for k in idxs), new_spk=sid)
        self.app.project_changed(self.pid)

    def _change_speaker(self):
        i = self._sel_line()
        if i is None:
            return
        m = tk.Menu(self.tt, tearoff=0)
        for sid, info in self.proj["transcript"]["speakers"].items():
            m.add_command(label=info.get("name", sid), command=lambda s=sid: self._set_speaker(s))
        m.add_command(label="New speaker", command=lambda: self._set_speaker(self._new_spk()))
        m.tk_popup(self.tt.winfo_rootx() + 200, self.tt.winfo_rooty() + 30)

    def _delete_line(self):
        i = self._sel_line()
        if i is None:
            return
        projmod.edit_line(self.proj, self._lines[i], "")
        self.app.project_changed(self.pid)

    # ------------------------------------------------------------------ actions
    def _render(self):
        if self.pid:
            self.app.render(self.pid)

    def _test_render(self):
        if self.pid:
            self.app.render(self.pid, preview_seconds=5, preview_from=self.t, open_after=True)

    def _post(self):
        if self.pid:
            from .dialogs import PostDialog
            PostDialog(self.app, [self.pid])
