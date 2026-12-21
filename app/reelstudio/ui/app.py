"""Main window: holds the clips, settings and background jobs, and wires the tabs."""
import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .. import APP_NAME, envs, face, ffmpeg_tools, paths, project as projmod, render, transcribe
from ..captions import load_styles
from ..engines.registry import ENGINES, GROUPS, group_of
from ..settings import Settings
from ..upload import browser as ub
from ..upload import platforms as up
from ..util import Cancelled, log, now_stamp, open_path, safe_filename, setup_logging
from . import theme
from .jobs import JobManager

VIDEO_TYPES = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".flv", ".m4v", ".ts")


class App:
    def __init__(self):
        setup_logging()
        paths.ensure_dirs()
        self.settings = Settings()
        try:
            from .. import presets
            presets.ensure_my_style(self.settings)
        except Exception as e:      # never stop the app starting over this
            log.warning("couldn't add My Style: %s", e)
        self.styles = load_styles()
        self.projects = {p["id"]: p for p in projmod.load_all()}
        self.accounts = ub.load_accounts()
        self.dnd = False
        try:
            from tkinterdnd2 import TkinterDnD
            self.root = TkinterDnD.Tk()
            self.dnd = True
        except Exception:
            self.root = tk.Tk()
        if os.environ.get("REELSTUDIO_WEB_EARLY"):
            self.root.withdraw()           # the new window is already up: never flash the classic one
        self.root.title(f"{APP_NAME}")
        self.root.minsize(1000, 620)
        geo = self.settings.get("geometry")
        self.root.geometry(geo if geo else "1320x860")
        self.root.after(200, self._fit_screen)
        try:
            self._icon = tk.PhotoImage(file=str(paths.ASSETS / "icon.png"))
            self.root.iconphoto(True, self._icon)
            if sys.platform == "win32":
                self.root.iconbitmap(default=str(paths.ASSETS / "icon.ico"))
        except tk.TclError:
            pass
        theme.apply(self.root, self.settings.get("theme"))
        self.jobs = JobManager(self.root, {"analyse": 1, "speech": 1, "install": 1, "post": 1, "import": 1, "stats": 1, "check": 1,
                                           "render": max(1, int(self.settings.get("parallel_renders") or 1))},
                               self._job_changed)
        self.user_post_done = {}
        self._resume = []
        self._shown_errors = set()
        self._rerender = []
        self._recover_posts()
        self._build()
        self._recover_tests()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(300, self._first_run)
        self.root.after(5000, self._tick)
        self.root.after(120_000, self._clean_up)

    # ------------------------------------------------------------------ layout
    def _build(self):
        from .tab_ab import ABTab
        from .tab_accounts import AccountsTab
        from .tab_clips import ClipsTab
        from .tab_edit import EditTab
        from .tab_engines import EnginesTab
        from .tab_settings import SettingsTab
        from .tab_styles import StylesTab
        from .tab_home import HomeTab
        from .tab_presets import PresetsTab
        # Three main tabs: Chat TTS | Clips | Settings. Everything about clips (getting them, the list, editing,
        # accounts, presets, tests) lives under Clips; app-wide settings and speech engines under Settings.
        top = ttk.Frame(self.root)
        top.pack(fill="both", expand=True, padx=6, pady=(6, 0))
        from .fastnb import FastNotebook
        self.nb = FastNotebook(top)
        self.nb.pack(fill="both", expand=True)
        self.clips_box = ttk.Frame(self.nb, padding=(4, 4, 4, 0))
        # what's happening now, above every tab, so progress is always in view
        self.activity = ttk.LabelFrame(top, padding=(10, 4, 10, 6))
        arow = ttk.Frame(self.activity)
        arow.pack(fill="x")
        self.act_icon = ttk.Label(arow, style="Head.TLabel", width=3)
        self.act_icon.pack(side="left")
        self.act_lbl = ttk.Label(arow, style="Bold.TLabel")
        self.act_lbl.pack(side="left")
        ttk.Button(arow, text="Cancel", command=lambda: self._cancel_shown()).pack(side="right")
        self.act_more = ttk.Label(arow, style="Muted.TLabel")
        self.act_more.pack(side="right", padx=10)
        self.act_pct = ttk.Label(arow, style="Head.TLabel")
        self.act_pct.pack(side="right", padx=(10, 0))
        brow = ttk.Frame(self.activity)
        brow.pack(fill="x", pady=(3, 0))
        self.act_bar = ttk.Progressbar(brow, mode="determinate", maximum=1.0)
        self.act_bar.pack(side="left", fill="x", expand=True)
        self.act_msg = ttk.Label(self.activity, style="Muted.TLabel")
        self.act_msg.pack(anchor="w", pady=(2, 0))
        self.cnb = FastNotebook(self.clips_box)
        self.cnb.pack(fill="both", expand=True)
        self.settings_box = ttk.Frame(self.nb, padding=(4, 4, 4, 0))
        self.snb = FastNotebook(self.settings_box)
        self.snb.pack(fill="both", expand=True)
        self.presets_tab = None
        # Home: getting clips on the left; your clips (top right) and a player (bottom right) beside it
        self.home_box = ttk.Frame(self.cnb, padding=(6, 6, 6, 4))
        self.home_pane = ttk.PanedWindow(self.home_box, orient="horizontal")
        self.home_pane.pack(fill="both", expand=True)
        self.home_left = ttk.LabelFrame(self.home_pane, text=" Get clips ", padding=(6, 2, 6, 6))
        rpane = self.home_right = ttk.PanedWindow(self.home_pane, orient="vertical")
        self.home_pane.add(self.home_left, weight=2)
        self.home_pane.add(rpane, weight=3)
        clips_lf = ttk.LabelFrame(rpane, text=" My clips ", padding=(4, 2, 4, 4))
        watch_lf = ttk.LabelFrame(rpane, text=" Watch ", padding=(8, 4, 8, 6))
        rpane.add(clips_lf, weight=3)
        rpane.add(watch_lf, weight=2)
        self.clips = ClipsTab(clips_lf, self)
        self.clips.frame.pack(fill="both", expand=True)
        from .player_panel import PlayerPanel
        self.watch = PlayerPanel(watch_lf, self, box=240)
        self.watch.frame.pack(fill="both", expand=True)
        self.watch_side = None
        self.edit = EditTab(self.cnb, self)
        # Presets and caption styles are opened from where they're used (Upload, Edit, Tools), not tabs
        self.windows = {"presets": self._tool_window("Presets", (1180, 820)),
                        "styles": self._tool_window("Caption styles", (1250, 800))}
        self.style_tab = StylesTab(self.windows["styles"], self)
        self.style_tab.frame.pack(fill="both", expand=True)
        self.engines = EnginesTab(self.snb, self)
        # Upload: where reels get posted (top) and A/B tests (below)
        self.upload_box = ttk.Frame(self.cnb, padding=(6, 6, 6, 4))
        self.upload_pane = ttk.PanedWindow(self.upload_box, orient="vertical")
        self.upload_pane.pack(fill="both", expand=True)
        post_box = ttk.LabelFrame(self.upload_pane, text=" Post to ", padding=(4, 2, 4, 4))
        ab_box = ttk.LabelFrame(self.upload_pane, text=" A/B tests ", padding=(4, 2, 4, 4))
        self.ab_tab = ABTab(ab_box, self)
        self.ab_tab.frame.pack(fill="both", expand=True)
        self.accounts_tab = AccountsTab(post_box, self)
        self.accounts_tab.frame.pack(fill="both", expand=True)
        self.upload_pane.add(post_box, weight=2)
        self.upload_pane.add(ab_box, weight=3)
        self.upload_box.bind("<Map>", lambda e: self._size_upload(), add="+")
        self.settings_tab = SettingsTab(self.snb, self)
        self.presets_tab = PresetsTab(self.windows["presets"], self)
        self.presets_tab.frame.pack(fill="both", expand=True)
        from ..moments.ui.app import App as MomentsApp
        # Find moments (picking moments in a downloaded stream by hand) opens in its own window
        self.windows["moments"] = self._tool_window("Find moments in a stream", (1400, 900))
        self.moments = MomentsApp(self, self.windows["moments"])
        self.moments.frame.pack(fill="both", expand=True)
        self.home = HomeTab(self.home_left, self)
        self.home.frame.configure(padding=0)
        self.home.frame.pack(fill="both", expand=True)
        self.home_box.bind("<Map>", lambda e: self._size_home(), add="+")
        self.tts_frame = ttk.Frame(self.nb, padding=(6, 2, 6, 6))
        self.tts = None
        try:
            from ..tts.chat_tts import App as ChatTTS
            self.tts = ChatTTS(self.root, self.tts_frame, host=self)
        except Exception as e:
            import traceback
            log.error("Chat TTS didn't start:\n%s", traceback.format_exc())
            ttk.Label(self.tts_frame, text=f"Chat TTS couldn't start: {e}\n\nDetails are in the log "
                                           "(Tools → Logs).", justify="left").pack(padx=20, pady=20)
        from .stream_review import StreamWatcher
        self.stream_watch = StreamWatcher(self)
        if self.settings.get("twitch_channel"):
            self.stream_watch.watch(self.settings.get("twitch_channel"))   # the channel on Get clips (clippers too)
        # key: (frame, label, notebook it sits in). "edit" and "styles" appear when they're needed
        # (or always, with View > Show all tabs).
        # Clips sub-tabs, in the order you'd use them: get clips, look them over, upload
        from .tab_look import LookTab
        self.look = LookTab(self.cnb, self)
        self.tabs = {"look": (self.look.frame, "Look", self.cnb),
                     "home": (self.home_box, "Home", self.cnb),
                     "edit": (self.edit.frame, "Edit", self.cnb),
                     "upload": (self.upload_box, "Upload", self.cnb),
                     "settings": (self.settings_tab.frame, "General", self.snb),
                     "engines": (self.engines.frame, "Speech engines", self.snb)}
        self.mains = {"tts": (self.tts_frame, "Chat TTS"), "clipsbox": (self.clips_box, "Clips"),
                      "settingsbox": (self.settings_box, "Settings")}
        self.advanced = ("edit",)
        self._layout_tabs()
        self._guides()
        self.cnb.select(self.home_box)   # Look is first in the row, but Home is where you start
        from .corner import Corner
        self.corner = Corner(top, self)
        bar = ttk.Frame(self.root)
        bar.pack(fill="x", padx=4, pady=(2, 4))
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(bar, textvariable=self.status_var, style="Status.TLabel").pack(side="left", fill="x", expand=True)
        self.jobs_var = tk.StringVar(value="No jobs")
        ttk.Label(bar, textvariable=self.jobs_var, style="Status.TLabel", width=18).pack(side="left", padx=(2, 0))
        self.cancel_btn = ttk.Button(bar, text="Cancel all jobs", command=self.cancel_all)
        self._build_menu()
        theme.restyle_tree(self.root)

    def retheme(self, full=False):
        if getattr(self, "web", None) and not full and not self.root.winfo_viewable():
            # the new window draws itself; the hidden classic window is restyled only if it's ever shown
            theme.set_current(self.settings.get("theme"))
            self._tk_theme_stale = True
            return
        self._tk_theme_stale = False
        theme.apply(self.root, self.settings.get("theme"))
        if getattr(self, "corner", None):
            self.corner.retheme()
        self._build_menu()
        theme.restyle_tree(self.root)
        self.edit.redraw()
        self.style_tab.refresh_preview()
        try:
            self.moments._theme()
        except Exception:
            pass
        if self.tts:
            self.tts.apply_theme()
        for t in (self.home.tree, self.clips.tree):
            t.tag_configure("bad", foreground=theme.current["bad"])
            t.tag_configure("ok", foreground=theme.current["ok"])
        self.home.refresh()
        self.clips.refresh()

    def _layout_tabs(self):
        show_all = bool(self.settings.get("advanced_tabs"))
        clipper = False   # one layout for streamers and clippers alike
        cur = self.nb.select()
        for t in self.nb.tabs():
            self.nb.forget(t)
        order = ["clipsbox", "tts", "settingsbox"] if clipper else ["tts", "clipsbox", "settingsbox"]
        for key in order:
            frame, label = self.mains[key]
            if key == "tts" and clipper and not show_all and not self.settings.get("clipper_tts"):
                continue   # a clipper doesn't read the streamer's chat; View menu brings it back
            self.nb.add(frame, text=f"  {label}  ")
        for nb in (self.cnb, self.snb):
            sel = nb.select()
            for t in nb.tabs():
                nb.forget(t)
            for key, (frame, label, where) in self.tabs.items():
                if where is nb and not (key in self.advanced and not show_all):
                    nb.add(frame, text=f"  {label}  ")
            if sel and sel in nb.tabs():
                nb.select(sel)
        if cur and cur in self.nb.tabs():
            self.nb.select(cur)

    # a quiet line under each Clips tab: what this step is for, and a link to the next one
    GUIDE = {"look": ("How every new reel looks. Set it once, then get clips on Home.", "home"),
             "home": ("Get clips on the left - each becomes a reel in My clips. Click one to watch it; "
                      "double-click to edit it.", "upload"),
             "upload": ("Tick where reels go and the look each account uses. Test two versions "
                        "below.", None),
}
    ALIASES = {"accounts": "upload", "ab": "upload", "recent": "home", "clips": "home"}

    def _size_home(self):
        if getattr(self, "_home_sized", False):
            return
        self._home_sized = True

        def go():
            W, H = self.home_pane.winfo_width(), self.home_right.winfo_height()
            self.home_pane.sashpos(0, max(520, int(W * 0.42)))
            self.home_right.sashpos(0, max(200, int(H * 0.52)))
        self.root.after(80, go)

    def watch_clip(self, pid):
        """Show a clip in Home's player: its reel if it's made, otherwise the clip itself."""
        p = self.projects.get(pid)
        if not p:
            return
        out = p.get("output")
        o = p.get("origin") or {}
        dur = float((p.get("info") or {}).get("duration") or 0)
        bits = [f"clipped by {o['by']}" if o.get("by") else "", f"{o['views']} views" if o.get("views") else "",
                f"{int(dur)} s"]
        if out and os.path.exists(out):
            self.watch.load(out, p.get("title") or p["name"], " · ".join(b for b in bits if b) + " · the reel",
                            aspect=9 / 16)
        else:
            info = p.get("info") or {}
            self.watch.load(p.get("source"), p.get("title") or p["name"],
                            " · ".join(b for b in bits if b) + " · reel not made yet, this is the clip",
                            aspect=(info.get("width") or 16) / max(1, info.get("height") or 9))

    def _size_upload(self):
        if getattr(self, "_upload_sized", False):
            return
        self._upload_sized = True
        self.root.after(50, lambda: self.upload_pane.sashpos(0, max(230, int(self.upload_pane.winfo_height() * 0.38))))

    def _tool_window(self, title, size):
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title(f"{title} - Chimpanzee")
        w, h = size
        win.geometry(f"{min(w, self.root.winfo_screenwidth() - 60)}x{min(h, self.root.winfo_screenheight() - 100)}")
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        win.bind("<Escape>", lambda e: win.withdraw())
        return win

    def _guides(self):
        for key, (text, nxt) in self.GUIDE.items():
            frame = self.tabs[key][0]
            if key == "look" and hasattr(self.look, "guide_parent"):
                frame = self.look.guide_parent
            bar = ttk.Frame(frame)
            ttk.Label(bar, text=text, style="Muted.TLabel").pack(side="left")
            if nxt:
                lnk = ttk.Label(bar, text=f"Next: {self.tabs[nxt][1]} →", style="Link.TLabel", cursor="hand2")
                lnk.pack(side="right")
                lnk.bind("<Button-1>", lambda e, k=nxt: self.show_tab(k))
            packed = frame.pack_slaves()
            if packed:
                bar.pack(side="bottom", fill="x", pady=(6, 0), before=packed[0])
            else:
                cols, rows = frame.grid_size()
                bar.grid(row=max(rows, 1) + 50, column=0, columnspan=max(cols, 1), sticky="ew", pady=(6, 0))

    def show_tab(self, key):
        if key in getattr(self, "windows", {}):
            win = self.windows[key]
            win.deiconify()
            win.lift()
            win.focus_force()
            return
        key = self.ALIASES.get(key, key)
        if key == "tts":
            if str(self.tts_frame) not in self.nb.tabs():
                self.nb.insert(0, self.tts_frame, text="  Chat TTS  ")
            self.nb.select(self.tts_frame)
            return
        frame, label, nb = self.tabs[key]
        if str(frame) not in nb.tabs():
            keys = [k for k, v in self.tabs.items() if v[2] is nb]
            after = [str(self.tabs[k][0]) for k in keys[keys.index(key) + 1:] if str(self.tabs[k][0]) in nb.tabs()]
            if after:
                nb.insert(after[0], frame, text=f"  {label}  ")
            else:
                nb.add(frame, text=f"  {label}  ")
        nb.select(frame)
        self.nb.select(self.clips_box if nb is self.cnb else self.settings_box)

    def is_showing(self, frame):
        """Is this Clips/Settings page the one on screen?"""
        for key, (fr, _lbl, nb) in self.tabs.items():
            if fr is frame:
                box = self.clips_box if nb is self.cnb else self.settings_box
                return nb.select() == str(frame) and self.nb.select() == str(box)
        return False

    def is_dark(self):
        return theme.is_dark(self.settings.get("theme"))

    def open_in_editor(self, pid):
        if pid in self.projects:
            self.edit.load(pid)
            self.show_tab("edit")

    def accounts_changed(self):
        self.home.refresh_accounts()
        if self.presets_tab:
            self.presets_tab.refresh()

    def set_preset(self, account, letter):
        account["preset"] = letter
        ub.save_accounts(self.accounts)
        self.accounts_tab.refresh()
        self.accounts_changed()
        self.ab_tab.acc_panel.refresh()

    def presets_changed(self, select=None):
        self.presets_tab.refresh(select)
        self.accounts_tab.refresh()
        if hasattr(self, "look"):
            self.look.refresh()
        self.home.refresh_accounts()

    # ------------------------------------------------------------------ startup
    def _first_run(self):
        for pid in self._resume:          # imports that hadn't finished when the app closed
            p = self.projects.get(pid)
            if not p:
                continue
            if p["status"].get("captions") == "done":
                self._autopost(pid)
            else:
                self.analyse(pid, then_pipeline=True)
        self._resume = []
        for pid in self._rerender:        # reels that were waiting or being made
            if pid in self.projects and not self.jobs.active(pid):
                self.render(pid)
        self._rerender = []
        self.home.refresh()
        from ..web import onboard_web
        first_steps = getattr(self, "web", None) is not None and \
            int(self.settings.get("onboarding") or 0) < onboard_web.LATEST
        if not ffmpeg_tools.have_ffmpeg() and not first_steps:     # the window's first-start steps offer it there
            if messagebox.askyesno(APP_NAME, "Chimpanzee needs FFmpeg to read and make videos (about 150 MB, "
                                             "downloaded once).\n\nDownload it now?"):
                self.download_ffmpeg()
        self.clips.refresh()
        self.status("Ready. Add clips to get started." if not self.projects else f"{len(self.projects)} clip{'' if len(self.projects) == 1 else 's'}")

    def _build_menu(self):
        from .. import paths as P
        from ..util import open_path
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label="Add clips...", accelerator="Ctrl+O", command=self.add_clips_dialog)
        f.add_command(label="Add a clip or stream from its link...", accelerator="Ctrl+L", command=self.add_clip_link)
        f.add_command(label="Open videos folder", command=lambda: open_path(self.settings.get("output_dir")))
        f.add_separator()
        f.add_command(label="Exit", command=self._on_close)
        m.add_cascade(label="File", menu=f, underline=0)
        c = tk.Menu(m, tearoff=0)
        c.add_command(label="Edit", command=self.clips.edit_selected)
        c.add_command(label="Make captions", command=self.clips.transcribe_selected)
        c.add_command(label="Render", command=self.clips.render_selected)
        c.add_command(label="Post...", command=self.clips.post_selected)
        c.add_separator()
        c.add_command(label="A/B test this clip...", command=lambda: (self.show_tab("ab"),
                                                                     self.ab_tab.quick_test(
                                                                         (self.clips.selected() or [None])[0])))
        m.add_cascade(label="Clip", menu=c, underline=0)
        v = tk.Menu(m, tearoff=0)
        self.theme_var = tk.StringVar(value=self.settings.get("theme"))
        for key, label in theme.NAMES.items():
            v.add_radiobutton(label=label, value=key, variable=self.theme_var,
                              command=lambda: (self.settings.set("theme", self.theme_var.get()), self.retheme()))
        v.add_separator()
        self.adv_var = tk.BooleanVar(value=bool(self.settings.get("advanced_tabs")))
        v.add_checkbutton(label="Show the Edit tab all the time", variable=self.adv_var,
                          command=lambda: (self.settings.set("advanced_tabs", bool(self.adv_var.get())),
                                           self._layout_tabs()))
        m.add_cascade(label="View", menu=v, underline=0)
        t = tk.Menu(m, tearoff=0)
        t.add_command(label="Presets", command=lambda: self.show_tab("presets"))
        t.add_command(label="Caption styles", command=lambda: self.show_tab("styles"))
        t.add_command(label="Who's-talking test…", command=self.speaker_test)
        t.add_command(label="Speech engine test…", command=self.speech_test)
        t.add_command(label="Past streams…", command=self.streams)
        t.add_command(label="Find moments in a stream…", command=lambda: self.show_tab("moments"))
        t.add_command(label="Speech engines", command=lambda: self.show_tab("engines"))
        t.add_command(label="A/B tests", command=lambda: self.show_tab("ab"))
        t.add_separator()
        t.add_command(label="Clips from my stream…", command=lambda: self.stream_watch.collect_now(
            self.tts.s.get("channel") if self.tts else None))
        t.add_command(label="Chat TTS: voice speed test…", command=lambda: self.tts and self.tts.open_bench())
        t.add_command(label="Chat TTS: custom voices…", command=lambda: self.tts and self.tts.open_custom_voices())
        t.add_separator()
        t.add_command(label="Download / update FFmpeg", command=self.download_ffmpeg)
        t.add_command(label="Forget which clips were imported…", command=self._forget_imported)
        t.add_command(label="Settings folder", command=lambda: open_path(P.CONFIG_DIR))
        t.add_command(label="Engines and models folder", command=lambda: open_path(P.LOCAL_DIR))
        t.add_command(label="Logs", command=lambda: open_path(P.LOG_DIR))
        m.add_cascade(label="Tools", menu=t, underline=0)
        h = tk.Menu(m, tearoff=0)
        h.add_command(label="How to use", command=self._help)
        h.add_command(label="Check for updates now", command=lambda: self.corner.check(quiet=False))
        h.add_command(label="Chimpanzee on GitHub", command=lambda: open_path("https://github.com/7coran/chimpanzee"))
        h.add_separator()
        h.add_command(label="Back up all settings…", command=self.backup_settings)
        h.add_command(label="Restore settings from a backup…", command=self.restore_settings)
        h.add_command(label="About Chimpanzee", command=lambda: messagebox.showinfo(
            "About Chimpanzee", f"Chimpanzee {__import__('reelstudio').VERSION}\n\nGaming clips in, reels out."))
        m.add_cascade(label="Help", menu=h, underline=0)
        self.root.configure(menu=m)
        self.menu = m
        self.root.bind_all("<Control-o>", lambda e: self.add_clips_dialog())
        self.root.bind_all("<Control-l>", lambda e: self.add_clip_link())
        for seq in ("<space>", "<Left>", "<Right>", "<Shift-Left>", "<Shift-Right>", "<Home>", "<End>", "<KeyPress-i>",
                    "<KeyPress-o>", "<Control-z>", "<Control-y>", "<Control-Z>", "<Control-Shift-Z>"):
            self.root.bind_all(seq, lambda e: self.edit.key(e), add="+")

    def _help(self):
        from ..util import open_path
        guide = paths.APP_ROOT.parent / "How to use.txt"
        if guide.exists():
            open_path(guide)

    def _tick(self):
        try:
            self.run_due_posts()
            if self.home.due_auto():
                self.home.start(True, auto=True)
            self.home.update_next()
            from ..web import stats_web       # how posted reels are doing: on start, then every few hours
            stats_web.tick(self)
        finally:
            self.root.after(60000, self._tick)

    def _clean_up(self):
        """Old working files go, once a day while it's open."""
        import threading

        from .. import cleanup
        threading.Thread(target=cleanup.run, args=(list(self.projects),), daemon=True).start()
        self.root.after(24 * 3600 * 1000, self._clean_up)

    def _forget_imported(self):
        from .. import importer
        n = len(importer.load_imported())
        if not n:
            messagebox.showinfo(APP_NAME, "Nothing has been imported yet.")
            return
        if messagebox.askyesno(APP_NAME, f"Chimpanzee remembers {n} clip(s) it has imported so it never imports "
                                         "them twice.\n\nForget them all? The next import could bring the same "
                                         "clips in again."):
            importer.forget_imported(list(importer.load_imported()))

    def download_ffmpeg(self, then=None):
        def work(job, progress):
            ffmpeg_tools.download_ffmpeg(progress, job.cancel)

        def done(job):
            self.status("FFmpeg is ready.")
            self.settings_tab.refresh()
            if then:
                then()

        self.jobs.submit("install", "Downloading FFmpeg", work, on_done=done,
                         on_error=lambda j, e: self.error("Couldn't download FFmpeg", e))

    SECRET_KEYS = ("api_keys", "token", "oauth", "secret", "password", "cookie", "refresh", "client_id")

    @classmethod
    def _strip_secrets(cls, d):
        """The same data without keys, tokens or passwords - so an export is safe to share."""
        if isinstance(d, dict):
            return {k: cls._strip_secrets(v) for k, v in d.items()
                    if not any(w in str(k).lower() for w in cls.SECRET_KEYS)}
        if isinstance(d, list):
            return [cls._strip_secrets(x) for x in d]
        return d

    def backup_settings(self, out=None):
        """Export: one zip of everything you've set up - settings, looks, caption styles, accounts list, clip
        projects and Chat TTS's voices and viewers (not videos, engines, browser sign-ins, or any keys/tokens)."""
        import json as _json
        import time as _t
        import zipfile
        from tkinter import filedialog
        out = out or filedialog.asksaveasfilename(title="Export Chimpanzee's settings", defaultextension=".zip",
                                                  initialfile=f"Chimpanzee settings {_t.strftime('%Y-%m-%d')}.zip",
                                                  filetypes=[("Zip", "*.zip")])
        if not out:
            return None
        self.settings.save()
        from .. import paths as P
        from ..tts import chat_tts
        n = 0
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for root, base in ((P.CONFIG_DIR, "config"), (chat_tts.DATA_DIR, "chat_tts")):
                root = Path(root)
                for f in root.rglob("*"):
                    if not (f.is_file() and "backups" not in f.parts and "profiles" not in f.parts
                            and f.suffix.lower() in (".json", ".jsonl", ".txt", ".ini") and f.stat().st_size < 50_000_000):
                        continue
                    if any(w in f.name.lower() for w in ("token", "secret", "cookie", "auth")):
                        continue
                    arc = f"{base}/{f.relative_to(root).as_posix()}"
                    if f.suffix.lower() == ".json":
                        try:
                            data = _json.loads(f.read_text(encoding="utf-8"))
                            z.writestr(arc, _json.dumps(self._strip_secrets(data), indent=1))
                            n += 1
                            continue
                        except Exception:
                            pass
                    z.write(f, arc)
                    n += 1
        return {"path": out, "n": n}

    def restore_settings(self, src=None):
        """Import an export. Your own keys and sign-ins here are kept (exports never contain them)."""
        import json as _json
        import zipfile
        from tkinter import filedialog
        src = src or filedialog.askopenfilename(title="Import Chimpanzee's settings", filetypes=[("Zip", "*.zip")])
        if not src:
            return None
        from .. import paths as P
        from ..tts import chat_tts
        dest = {"config": Path(P.CONFIG_DIR), "chat_tts": Path(chat_tts.DATA_DIR)}

        def keep_secrets(old, new):
            if isinstance(old, dict) and isinstance(new, dict):
                out = dict(new)
                for k, v in old.items():
                    if any(w in str(k).lower() for w in self.SECRET_KEYS):
                        out[k] = v
                    elif k in new:
                        out[k] = keep_secrets(v, new[k])
                return out
            return new
        with zipfile.ZipFile(src) as z:
            for name in z.namelist():
                base, _, rest = name.partition("/")
                if base not in dest or not rest or ".." in rest:
                    continue
                target = dest[base] / rest
                target.parent.mkdir(parents=True, exist_ok=True)
                data = z.read(name)
                if target.suffix.lower() == ".json" and target.exists():
                    try:
                        merged = keep_secrets(_json.loads(target.read_text(encoding="utf-8")), _json.loads(data))
                        data = _json.dumps(merged, indent=1).encode("utf-8")
                    except Exception:
                        pass
                target.write_bytes(data)
        self._restored = True
        try:                                   # open again by itself a few seconds after closing
            import subprocess
            exe = P.APP_ROOT.parent / "Reel Studio.exe"
            if P.IS_WINDOWS and exe.exists():
                subprocess.Popen(f'cmd /c timeout /t 4 /nobreak >nul & start "" "{exe}"', shell=True,
                                 creationflags=0x08000000)
        except Exception:
            pass
        self.root.after(300, self.quit_now)
        return {"path": src}

    def quit_now(self):
        """Close without asking (the update has already asked)."""
        self._on_close(ask=False)

    def _on_close(self, ask=True):
        running = [j for j in self.jobs.active() if j.status == "running"]
        if ask and running and not messagebox.askyesno(APP_NAME, f"{len(running)} job(s) still running. "
                                                                 "Quit anyway?"):
            return
        self.jobs.cancel_all()
        try:
            self.moments.close()
        except Exception:
            pass
        try:
            if self.tts:
                if getattr(self, "_restored", False):
                    self.tts.save = lambda *a, **k: None   # keep the restored Chat TTS settings
                self.tts.close()
        except Exception:
            pass
        if not getattr(self, "_restored", False) and not getattr(self, "web", None):
            try:
                self.settings.set("zoomed", self.root.state() == "zoomed", save=False)
                self.settings.set("geometry", self.root.geometry())
            except Exception:
                pass
        self.root.destroy()

    # ------------------------------------------------------------------ helpers
    def status(self, text):
        self.status_var.set(text)

    def error(self, title, err):
        msg = str(err)
        if isinstance(err, transcribe.EngineMissing):
            self.offer_install(err.engine)
            return
        messagebox.showerror(APP_NAME, f"{title}\n\n{msg}")

    def cancel_all(self):
        self.jobs.cancel_all()

    def save_project(self, proj, new=False):
        if not new and proj["id"] not in self.projects:
            return              # removed while something was still working on it: don't bring it back
        self.projects[proj["id"]] = proj
        projmod.save(proj)

    def project_changed(self, pid, save=True):
        p = self.projects.get(pid)
        if not p:
            return
        if save:
            projmod.save(p)
        self.clips.update_row(pid)
        if self.edit.pid == pid:
            self.edit.on_project_changed()

    def _show_activity(self, act, running):
        big = [j for j in running if j.lane in ("import", "render", "install", "speech")] or running
        if not act:
            self._shown_job = None
            if self.activity.winfo_ismapped():
                self.activity.pack_forget()
            return
        j = big[0] if big else act[0]
        self._shown_job = j
        import time as _t
        icon = {"import": "⬇", "render": "🎬", "speech": "💬", "analyse": "👂", "install": "📦", "post": "📤"}
        self.act_icon.configure(text=icon.get(j.lane, "•"))
        self.act_lbl.configure(text=j.title[:90])
        took = _t.time() - j.started if j.started else 0
        when = ""
        if took > 3:
            when = f" · {int(took // 60)}:{int(took % 60):02d} so far"
            if 0.05 < j.progress < 0.98 and took > 8:
                left = took * (1 - j.progress) / j.progress
                when += f", about {int(left // 60)}:{int(left % 60):02d} left" if left >= 60 else \
                    f", about {max(5, int(round(left / 5)) * 5)} s left"
        self.act_msg.configure(text=f"{(j.message or 'Starting…')[:110]}{when}")
        self.act_pct.configure(text=f"{int(j.progress * 100)}%" if j.progress else "")
        if j.progress:
            if str(self.act_bar.cget("mode")) != "determinate":
                self.act_bar.stop()
                self.act_bar.configure(mode="determinate")
            self.act_bar.configure(value=j.progress)
        elif str(self.act_bar.cget("mode")) != "indeterminate":
            self.act_bar.configure(mode="indeterminate")
            self.act_bar.start(12)
        waiting = len(act) - 1
        self.act_more.configure(text=f"then {waiting} more" if waiting > 0 else "")
        if not self.activity.winfo_ismapped():
            self.activity.pack(fill="x", pady=(0, 4), before=self.nb)

    BIG_LANES = ("import", "render", "speech", "analyse", "install")

    def busy(self):
        """The job that's running now, if any (the editor's quick preview doesn't count)."""
        act = [j for j in self.jobs.active() if j.lane in self.BIG_LANES and not j.title.startswith("Preview of")]
        return (sorted(act, key=lambda j: j.status != "running") or [None])[0]

    def guard(self, what="that"):
        """One job at a time: True (and an explanation) if something is already going."""
        j = self.busy()
        if not j:
            return False
        pct = f" ({int(j.progress * 100)}%)" if j.progress else ""
        n = len([x for x in self.jobs.active() if x.lane in self.BIG_LANES])
        messagebox.showinfo(APP_NAME, f"Still working on: {j.title}{pct}" + (f" and {n - 1} more step(s)" if n > 1
                                                                              else "") +
                            f".\n\nTo keep things from clashing, {what} can start once it's done. The bar at the "
                            "top shows how far along it is, and has a Cancel button.")
        return True

    def _cancel_shown(self):
        j = getattr(self, "_shown_job", None)
        if j:
            self.jobs.cancel(j)
            self.status(f"Cancelling: {j.title}")

    def _fit_screen(self):
        """If the window is taller or wider than the screen (bits hidden under the taskbar), maximise it."""
        if getattr(self, "web", None) or os.environ.get("REELSTUDIO_WEB_EARLY"):
            return          # the new window looks after its own size
        try:
            self.root.update_idletasks()
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            if self.settings.get("zoomed") or self.root.winfo_height() > sh - 80 or self.root.winfo_width() > sw:
                if sys.platform == "win32":
                    self.root.state("zoomed")
                else:
                    self.root.geometry(f"{sw - 40}x{sh - 120}+10+10")
        except tk.TclError:
            pass

    def _job_changed(self, job):
        if job.pid:
            self.clips.update_row(job.pid)
            if self.edit.pid == job.pid:
                self.edit.on_job(job)
        act = self.jobs.active()
        running = [j for j in act if j.status == "running"]
        self._show_activity(act, running)
        self.jobs_var.set(f"{len(act)} job(s) running" if act else "No jobs")
        if running:
            j = running[0]
            more = f"  (+{len(act) - 1} more)" if len(act) > 1 else ""
            self.status(f"{j.title}: {j.message} {int(j.progress * 100)}%{more}")
            if not self.cancel_btn.winfo_ismapped():
                self.cancel_btn.pack(side="right")
        else:
            if self.cancel_btn.winfo_ismapped():
                self.cancel_btn.pack_forget()
            if job.status == "done":
                self.status(f"{job.title}: done")
            elif job.status == "failed":
                self.status(f"{job.title}: failed — {job.message}")
        if job.lane == "install":
            self.engines.refresh()
        if job.lane == "import" and job.status == "running":
            self.home.import_progress(job)
        if job.pid and job.pid in self.projects and self.projects[job.pid].get("origin"):
            self.home.refresh()
        if "[" in job.title and job.status in ("done", "failed"):
            self.ab_tab.refresh()

    # ------------------------------------------------------------------ clips
    def add_clips_dialog(self):
        files = filedialog.askopenfilenames(
            title="Add clips", initialdir=self.settings.get("last_dir") or str(Path.home() / "Videos"),
            filetypes=[("Videos", " ".join("*" + e for e in VIDEO_TYPES)), ("All files", "*.*")])
        if files:
            self.settings.set("last_dir", str(Path(files[0]).parent))
            self.add_clips(files)

    def open_link(self, link):
        """Get clips' paste box: a clip link gets the clip, a stream link opens that stream, a channel link
        looks for its clips."""
        from .. import importer
        link = (link or "").strip()
        if not link:
            return
        if importer.clip_slug(link):
            self.add_clip_link(link)
        elif importer.vod_id(link):
            self.status("Looking up that stream…")

            def work(job, progress):
                return importer.vod_from_link(link)

            self.jobs.submit("import", "Looking up the stream", work, None, lambda job: self.streams(vod=job.result),
                             lambda job, e: messagebox.showerror(APP_NAME, f"Couldn't find that stream:\n\n{e}"))
        else:
            try:
                ch = importer.channel_name(link)
            except RuntimeError:
                messagebox.showinfo(APP_NAME, "Paste a Twitch clip link, a stream (VOD) link or a channel name.")
                return
            self.home.channel.set(ch)
            self.home._tidy_channel()
            self.home.look()

    def add_clip_link(self, link=None, post=False):
        """Get one Twitch clip from its link and make it into a reel (posting only if asked)."""
        from .. import importer
        from .dialogs import ask_text
        if link is None:
            try:
                clip = self.root.clipboard_get()
            except Exception:
                clip = ""
            link = ask_text(self.root, "Add a clip or stream", "Paste a Twitch clip or stream (VOD) link:",
                            clip if (importer.clip_slug(clip) or importer.vod_id(clip)) else "")
        if not link:
            return
        if importer.vod_id(link):
            self.open_link(link)
            return
        if not importer.clip_slug(link):
            messagebox.showinfo(APP_NAME, "That doesn't look like a Twitch clip or stream link.")
            return
        h = self.home
        opts = {"accounts": h.ticked_ids() if post else [], "gap": 0, "review": bool(h.review.get()),
                "source": "twitch", "channel": "", "hours": 24, "min_views": 0, "limit": 1, "top": 1,
                "which": "", "link": link}
        self.start_import(opts)
        self.show_tab("recent")

    def add_clips(self, files):
        if not ffmpeg_tools.have_ffmpeg():
            self.download_ffmpeg(then=lambda: self.add_clips(files))
            return
        added = []
        for f in files:
            f = str(f).strip("{}")
            if Path(f).is_dir():
                for g in sorted(Path(f).iterdir()):
                    if g.suffix.lower() in VIDEO_TYPES:
                        files_ = str(g)
                        p = self._new(files_)
                        if p:
                            added.append(p)
                continue
            p = self._new(f)
            if p:
                added.append(p)
        self.clips.refresh()
        for p in added:
            self.analyse(p["id"], then_pipeline=self.settings.get("auto_pipeline"))
        if added:
            self.clips.select(added[-1]["id"])
            self.status(f"Added {len(added)} clip(s)")

    def _new(self, path):
        try:
            p = projmod.new_project(path, self.settings)
            self.save_project(p, new=True)
            return p
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Couldn't add {Path(path).name}:\n\n{e}")
            return None

    def remove_clips(self, pids):
        for pid in pids:
            self.jobs.cancel_all(pid)
            self.projects.pop(pid, None)
            projmod.delete(pid)
            if self.edit.pid == pid:
                self.edit.load(None)
        self.clips.refresh()

    # ------------------------------------------------------------------ pipeline
    def analyse(self, pid, then_pipeline=False):
        p = self.projects[pid]
        if p["layout"]["type"] == "gameplay_only":
            p["status"]["face"] = "skipped"
            self.project_changed(pid)
            if then_pipeline:
                self.transcribe(pid, then_render=True)
            return
        was = p["status"].get("face") or "pending"
        p["status"]["face"] = "running"

        def work(job, progress):
            res = face.analyse(p["source"], p["info"], progress, job.cancel)
            from .. import chat
            res["chat"] = chat.scanned(p)
            if res["chat"] is None:        # a stream chat on screen (shown in the reel when found)
                progress(0.97, "Looking for the chat…")
                res["chat"] = chat.find_safe(p)
            return res

        def done(job):
            p["analysis"] = job.result
            p["status"]["face"] = "found" if job.result.get("faces") else "missing"
            projmod.auto_layout(p)
            projmod.refresh_boxes(p)
            if p.get("look"):   # now the face is known, the preset's layout can be applied too
                from .. import sticky
                sticky.use_look(p, p["look"])
            self.project_changed(pid)
            if then_pipeline:
                self.transcribe(pid, then_render=True)

        def fail(job, e):
            p["status"]["face"] = "failed"
            p["error"] = str(e)
            if then_pipeline and pid in self.projects:   # carry on as for a clip with no face in it
                log.warning("no face search for %s, going on without: %s", p["name"], e)
                p["analysis"] = p.get("analysis") or {}
                projmod.auto_layout(p)
            projmod.refresh_boxes(p)
            self.project_changed(pid)
            if then_pipeline and pid in self.projects:
                self.transcribe(pid, then_render=True)

        def cancelled(job):
            p["status"]["face"] = "pending" if was == "running" else was
            if then_pipeline:
                self._stopped(p, "captions")
            self.project_changed(pid)

        self.project_changed(pid)
        self.jobs.submit("analyse", f"Finding the face in {p['name']}", work, pid, done, fail, cancelled)

    @staticmethod
    def _stopped(p, step):
        """Cancelled by hand: shown as that, and not started again by itself next time."""
        had = p.get("transcript") if step == "captions" else p.get("output") and Path(p["output"]).exists()
        p["status"][step] = "done" if had else "failed"
        if not had:
            p["error"] = "Cancelled"

    def transcribe(self, pid, then_render=False):
        p = self.projects[pid]
        try:
            self._check_engines()
        except transcribe.EngineMissing as e:
            p["status"]["captions"] = "needs_engine"
            self.project_changed(pid)
            self.offer_install(e.engine)
            return
        p["status"]["captions"] = "running"

        def work(job, progress):
            res = transcribe.transcribe(p, self.settings, progress, job.cancel,
                                        on_line=lambda m: job.update(None, m))
            if self.settings.get("chat_tts", True):
                from .. import chatvoice
                progress(0.99, "Looking for chat messages read out by TTS…")
                msgs = chatvoice.fetch_for(p, job.cancel)
                p["chat_found"] = len(msgs)
                if msgs:
                    chatvoice.apply(p, msgs)
            return res

        def done(job):
            p["status"]["captions"] = "done"
            p["error"] = ""
            self._shown_errors.clear()
            if (self.settings.get("default_edit") or {}).get("auto_cold_open") and \
                    not (p.get("edit") or {}).get("cold_open"):
                try:
                    from .. import edit as edit_mod
                    hl = edit_mod.find_highlight(p)
                    if hl:
                        p.setdefault("edit", {})["cold_open"] = list(hl)
                except Exception:
                    pass
            if p.get("autopost") and not p["autopost"].get("started"):
                if p.get("title_from_words"):
                    was = p.get("title")
                    p["title"] = _title_from_words(p) or p["title"]
                    ed = p.get("edit") or {}
                    if ed.get("hook_text") and ed["hook_text"] in ((was or "")[:60], p["name"][:60]):
                        ed["hook_text"] = p["title"][:60]     # the title on the video follows the new title
                self.project_changed(pid)
                self._autopost(pid)
                return
            self.project_changed(pid)
            if then_render:
                self.render(pid)

        def fail(job, e):
            p["status"]["captions"] = "failed"
            p["error"] = str(e)
            self.project_changed(pid)
            if isinstance(e, transcribe.EngineMissing):
                self.offer_install(e.engine)
            elif str(e) not in self._shown_errors:   # same problem on many clips: say it once
                self._shown_errors.add(str(e))
                self.error(f"Couldn't make captions for {p['name']}", e)

        def cancelled(job):
            self._stopped(p, "captions")
            self.project_changed(pid)

        self.project_changed(pid)
        self.jobs.submit("speech", f"Transcribing {p['name']}", work, pid, done, fail, cancelled)

    def _check_engines(self):
        s = self.settings
        aid = s.get("asr_engine") if s.get("asr_engine") in ENGINES else "cohere2"
        asr = ENGINES.get(aid, {})
        ids = [aid] if asr.get("tier") != "cloud" else []
        for k in ("separator", "aligner"):   # who's-talking isn't checked: captions fall back to Quick
            if s.get(k) not in (None, "none", "auto"):
                ids.append(s.get(k))
        for eid in ids:
            g = group_of(eid)
            if g and not envs.is_installed(g):
                raise transcribe.EngineMissing(eid)

    def offer_install(self, eid, then=None, importing=False):
        """Offer what captions need. The speech engine comes with pyannote (who's talking) as the recommended
        pair; you can say no to pyannote and clips still work (the quick detector is used)."""
        info = ENGINES.get(eid, {})
        g = group_of(eid)
        if not g:
            return
        if any(j.title.endswith(GROUPS[g]["label"]) for j in self.jobs.active(lane="install")):
            return
        want_pya = eid != "pyannote" and not envs.is_installed("pyannote")
        if want_pya:
            ans = messagebox.askyesnocancel(
                APP_NAME, f"Captions need {info.get('name', eid)} ({GROUPS[g].get('size', '')}, downloaded once)."
                          f"\n\nRecommended with it: pyannote, the best at telling voices apart "
                          f"({GROUPS['pyannote'].get('size', '')}, needs a free Hugging Face sign-in).\n\n"
                          "Yes = install both (recommended)\nNo = just the captions\nCancel = not now")
            if ans is None:
                return
        elif not messagebox.askyesno(APP_NAME, f"{info.get('name', eid)} isn't installed yet "
                                               f"({GROUPS[g].get('size', '')}, downloaded once).\n\nInstall it now?"
                                               + ("\n\nThe import starts when it's done." if importing else "")):
            return
        else:
            ans = False
        if ans:
            self.install_pyannote()
        self.install_group(g, then=then)

    def install_pyannote(self, then=None):
        """pyannote, made the speaker detector once it's in (needs a Hugging Face sign-in to run)."""
        if not self.settings.api_key("huggingface"):
            from .speech_picker import HFDialog
            HFDialog(self, need_pyannote=True)

        def done():
            self.settings.set("diar_engine", "pyannote")
            try:
                self.settings_tab.refresh()
            except Exception:
                pass
            if then:
                then()

        self.install_group("pyannote", then=done)

    def install_all_engines(self):
        """Every speech engine and who's-talking detector, one after the other (it asks first: they're big)."""
        todo = [g for g in GROUPS if not envs.is_installed(g) and not GROUPS[g].get("tts")]
        if not todo:
            messagebox.showinfo(APP_NAME, "Every engine is already installed.")
            return
        sizes = "\n".join(f"• {GROUPS[g]['label']} ({GROUPS[g].get('size', '')})" for g in todo)
        if not messagebox.askyesno(APP_NAME, f"⬇ Install all {len(todo)} remaining engines?\n\n{sizes}\n\n"
                                             "Several share the same parts, so the total is less than the sum - "
                                             "but plan for a lot of disk space and a long download."):
            return
        for g in todo:
            self.install_group(g)

    def speech_test(self):
        from .asr_test import AsrTest
        AsrTest(self)

    def install_group(self, group, then=None):
        def work(job, progress):
            envs.install(group, on_line=lambda m: (job.update(None, m[:120]), self.jobs.call(self.engines.log, m)),
                         cancel=job.cancel)

        def done(job):
            self.engines.refresh()
            self.status(f"{GROUPS[group]['label']} installed")
            for p in self.projects.values():
                if p["status"].get("captions") == "needs_engine":
                    p["status"]["captions"] = "none"
                    self.project_changed(p["id"])
                    if p.get("autopost") and not p["autopost"].get("started"):
                        self.transcribe(p["id"], then_render=True)   # carry on where it stopped
            if then:
                then()

        self.jobs.submit("install", f"Installing {GROUPS[group]['label']}", work, on_done=done,
                         on_error=lambda j, e: self.error("Install failed", e))

    def render(self, pid, preview_seconds=None, preview_from=None, open_after=False):
        p = self.projects[pid]
        if not preview_seconds:
            p["status"]["render"] = "queued"
        out = (render.output_name(p, self.settings) if not preview_seconds
               else paths.WORK_DIR / f"preview-{pid}.mp4")

        def work(job, progress):
            if not preview_seconds:
                import time as _t
                p["status"]["render"] = "running"
                job.made_from = _t.time()       # boxes changed after this (reel_stale) need another render
            from .. import keyer
            if keyer.state(p) == "needed" and keyer.installed():      # green screen first (CorridorKey)
                keyer.make(p, lambda f, m="": progress(f * 0.6, m), job.cancel)
                prog = progress
                progress = lambda f, m="": prog(0.6 + f * 0.4, m)   # noqa: E731
            return render.render(p, out, self.settings, self.styles, progress, job.cancel,
                                 preview_seconds=preview_seconds, preview_from=preview_from)

        def done(job):
            if not preview_seconds:
                p["status"]["render"] = "done"
                p["error"] = ""
                p["output"] = str(job.result)
                p["rendered_at"] = now_stamp()
                if float(p.get("reel_stale") or 0) <= getattr(job, "made_from", 0):
                    p.pop("reel_stale", None)
                self.project_changed(pid)
            if open_after:
                from ..util import open_path
                open_path(job.result)

        def fail(job, e):
            if not preview_seconds:
                p["status"]["render"] = "failed"
                p["error"] = str(e)
                self.project_changed(pid)
            self.error("Rendering failed", e)

        def cancelled(job):
            if not preview_seconds and not any(j is not job and j.lane == "render" for j in self.jobs.active(pid)):
                self._stopped(p, "render")
                self.project_changed(pid)

        self.project_changed(pid)
        title = f"{'Preview of' if preview_seconds else 'Rendering'} {p['name']}"
        self.jobs.submit("render", title, work, pid, done, fail, cancelled)

    def streams(self, channel=None, vod=None):
        """Past streams live on Get clips."""
        self.show_tab("home")
        self.root.lift()
        if vod:
            self.home.streams_panel.add_vod(vod)
            return
        if channel and channel != self.home.channel.get().strip():
            self.home.channel.set(channel)
            self.home._tidy_channel()
        self.home.streams_panel.load()

    def speaker_test(self):
        from .speaker_test import SpeakerTest
        SpeakerTest(self)

    def compare_looks(self, styles=False):
        """Looks (or caption styles, or speeds) side by side on a clip, in the Compare window."""
        self.compare_window("styles" if styles is True else "speeds" if styles == "speeds" else "looks")

    def compare_window(self, mode="looks", pid=None):
        from .compare import CompareWindow
        CompareWindow(self, mode, pid)

    def use_look(self, pids, letter):
        """Right-click → Use a preset's look: apply it to the clips and make their reels again."""
        from .. import sticky
        for pid in pids:
            p = self.projects.get(pid)
            if p and sticky.use_look(p, letter):
                self.project_changed(pid)
                if (p.get("status") or {}).get("captions") == "done":
                    self.render(pid)

    def render_every_preset(self, pid):
        """The clip in every preset, side by side in one video, so you can compare them at a glance."""
        from .. import presets, sticky
        v = []
        for pr in presets.load():
            p = self.projects[pid]
            v.append((pr["letter"], pr["name"], sticky.short_note(pr.get("settings") or {}, self.styles),
                      sticky.changes_for({"preset": pr["letter"], "platform": "youtube"}, p)))
        self._render_variants(pid, v, "all presets")

    def render_every_style(self, pid):
        """The clip in every caption style (nothing else changed), side by side in one video."""
        from ..captions import STYLE_NOTES
        v = [(str(i + 1), st["name"].split(" (")[0], STYLE_NOTES.get(st["id"], ""),
              {"style_id": st["id"], "captions_on": True}) for i, st in enumerate(self.styles)]
        self._render_variants(pid, v, "all caption styles")

    def render_every_speed(self, pid):
        """The clip at normal speed and a few faster ones (its look otherwise unchanged), side by side."""
        v = [(str(i + 1), name, note, {"edit.speed": sp}) for i, (sp, name, note) in enumerate(
            [(1.0, "Normal", "as it happened"), (1.1, "1.1x", "10% quicker - hardly noticed"),
             (1.2, "1.2x", "snappier"), (1.25, "1.25x", "fast - voices start to sound rushed")])]
        self._render_variants(pid, v, "speeds")

    def _render_variants(self, pid, variants, what):
        """variants: [(tag, name, note, project changes)] -> one side-by-side video, opened when done."""
        import shutil
        import uuid
        from .. import ab
        p = self.projects[pid]
        if (p.get("status") or {}).get("captions") != "done":
            messagebox.showinfo(APP_NAME, "Make this clip's captions first (right-click → Make captions).")
            return
        if self.guard("the side-by-side video"):
            return
        out = render.output_name(p, self.settings, what)
        tmp = paths.WORK_DIR / ("compare-" + uuid.uuid4().hex[:8])

        def work(job, progress):
            tmp.mkdir(parents=True, exist_ok=True)
            vids, labels, notes = [], [], []
            try:
                n = len(variants)
                for k, (tag, name, note, ch) in enumerate(variants):
                    if job.cancel.cancelled:
                        raise Cancelled()
                    v = tmp / f"{k:02d}.mp4"
                    render.render(ab.apply(p, ch), v, dict(self.settings.data, save_srt=False), self.styles,
                                  lambda f, m, k=k, name=name: progress((k + (f or 0)) / (n + 1),
                                                                        f"{name}: {m or ''}"), job.cancel)
                    vids.append(v)
                    labels.append(f"{tag}  {name}")
                    notes.append(note)
                return render.compare_grid(vids, labels, out, self.settings,
                                           lambda f, m: progress((n + (f or 0)) / (n + 1), m), job.cancel,
                                           notes=notes)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)

        def done(job):
            self.status(f"Side by side: {job.result}")
            open_path(job.result)

        busy = [j for j in self.jobs.active(lane="render")]
        job = self.jobs.submit("render", f"Side by side: {p['name'][:40]} in {what}", work, pid, done,
                               lambda job, e: self.error("Rendering the comparison failed", e))
        self.status(f"Making {what} side by side for '{p['name']}'" +
                    (f" - it starts after the {len(busy)} render(s) already going" if busy else "") +
                    ". It opens when it's done.")
        return job

    # ------------------------------------------------------------------ posting
    def post(self, pids, account_ids, review, overrides=None):
        accounts = [a for a in self.accounts if a["id"] in account_ids]
        for pid in pids:
            p = self.projects[pid]
            if not p.get("output") or not Path(p["output"]).exists():
                messagebox.showwarning(APP_NAME, f"'{p['name']}' hasn't been rendered yet.")
                continue
            for acc in accounts:
                self._post_one(p, acc, review, (overrides or {}).get(pid))

    def _post_one(self, p, acc, review, override, entry=None, keep=False, prepared=None, job_done=None, changes=None):
        """prepared: the version's file, already made (the A/B preview). job_done(ok): told when it's up / failed.
        changes: this version's own changes (an A/B version made again) instead of the account's look."""
        key = (p["id"], acc["id"])
        import threading
        ev = threading.Event()
        self.user_post_done[key] = ev
        if entry is None:
            entry = {"account": acc["id"], "platform": acc["platform"], "label": acc["label"], "time": now_stamp(),
                     "url": ""}
            p.setdefault("posts", []).append(entry)
        # what it takes to post it again the same way (after closing the app, or Try again)
        entry.update(status="queued", preset=acc.get("preset") or "", error="", review=bool(review), keep=bool(keep),
                     override=override or None)
        own = changes

        def work(job, progress):
            from .. import ab, sticky
            entry["status"] = "posting"
            video, vp = p.get("output"), p
            changes = own if own is not None else sticky.changes_for(acc, p, keep=keep)
            if prepared:
                video, vp = prepared, (dict(p, title=override["title"]) if (override or {}).get("title") else p)
                entry["sticky"] = sticky.summary(acc, self.styles) + (" (A/B: nothing cut, same frames)" if keep else "")
            elif changes:
                # this account has a preset / sticky settings: post its own version of the clip.
                # Accounts with the same preset share one render.
                vp = ab.apply(p, changes)
                if (override or {}).get("title"):
                    vp = dict(vp, title=override["title"])
                key = sticky.render_key(p, changes)
                renders = p.setdefault("account_renders", {})
                cache = next((c for c in [renders.get(acc["id"]) or {}] + list(renders.values())
                              if c.get("key") == key and Path(c.get("path", "")).exists()), None)
                if cache:
                    video = cache["path"]
                else:
                    tag = f"Version {entry['ab_version']}" if own is not None and entry.get("ab_version") else \
                        f"Preset {acc['preset']}" if acc.get("preset") else safe_filename(acc["label"], 40)
                    progress(0, f"Making the {tag} version…")
                    out = render.output_name(p, self.settings, tag)
                    video = str(render.render(vp, out, self.settings, self.styles, progress, job.cancel))
                    for k in [k for k, r in renders.items() if r.get("path") == video]:
                        del renders[k]          # that file has just been made anew: it isn't the old version now
                renders[acc["id"]] = {"key": key, "path": video}
                entry["sticky"] = sticky.summary(acc, self.styles)
            elif not video or not Path(video).exists() or p.get("reel_stale"):
                progress(0, "Making the reel…")
                video = str(render.render(p, render.output_name(p, self.settings), self.settings, self.styles,
                                          progress, job.cancel))
                p["output"] = video
                p["status"]["render"] = "done"
                p.pop("reel_stale", None)
            entry["video"] = video
            meta = up.build_meta(vp, self.settings, acc["platform"])
            if override:
                meta.update({k: v for k, v in override.get(acc["platform"], {}).items() if v is not None})
            if keep:
                meta["visibility"] = "public"           # an A/B version: straight up, public - not a draft
            meta["trial"] = bool(sticky.of(acc).get("trial")) and acc["platform"] == "instagram"
            entry["trial"] = meta["trial"]
            return self._send(acc, video, meta, review, progress, job, ev)

        def done(job):
            res = job.result
            entry["status"] = "posted" if res.ok else "unconfirmed"
            entry["error"] = "" if res.ok else res.message
            entry["url"] = res.url
            entry["posted"] = now_stamp()
            acc["last_post"] = now_stamp()
            acc["signed_in"] = True
            ub.save_accounts(self.accounts)
            self.accounts_tab.refresh()
            self.project_changed(p["id"])
            self.ab_tab.acc_panel.refresh()
            if job_done:
                job_done(res.ok)

        def fail(job, e):
            entry["status"] = "failed"
            entry["error"] = str(e)
            if job_done:
                job_done(False)
            if isinstance(e, up.NotSignedIn):
                acc["signed_in"] = False
                ub.save_accounts(self.accounts)
                self.accounts_tab.refresh()
            self.project_changed(p["id"])
            self.error(f"Posting to {acc['label']} failed", e)

        def cancelled(job):
            entry["status"], entry["error"] = "failed", "Cancelled before it was posted"
            if job_done:
                job_done(False)
            self.project_changed(p["id"])

        self.project_changed(p["id"])
        name = ub.PLATFORMS[acc["platform"]]["name"]
        self.jobs.submit("post", f"Posting {p['name']} to {name} ({acc['label']})", work, p["id"], done, fail,
                         cancelled)

    def _send(self, acc, video, meta, review, progress, job, ev):
        """Put a video up, with the account's browser to itself. (Runs in the post lane.)"""
        with ub.hold(acc, cancel=job.cancel, posting=True,
                     on_wait=lambda: progress(None, f"Waiting for {acc['label']}'s browser to be free…")):
            res = up.post(acc, video, meta, self.settings, review=review,
                          status=lambda m: progress(None, m), cancel=job.cancel, user_done=ev)
            if not review and res.ok:      # not sure it's up? leave the window open (closing it leaves a draft)
                ub.BrowserSession(acc).close()
            return res

    def _post_again(self, p, entry):
        """Post an entry that hasn't gone up (it was waiting when the app closed, or it failed) exactly as it was
        meant to go: its own title and text, and for an A/B version its own file, whole and public."""
        acc = next((a for a in self.accounts if a["id"] == entry["account"]), None)
        if not acc:
            entry["status"], entry["error"] = "failed", "The account was removed"
            return False
        kw, override = {}, entry.get("override")
        if entry.get("ab_test"):
            from ..web import abpost_web
            title = entry.get("title") or p.get("title") or p["name"]
            override = override or dict(abpost_web._meta(self, p, acc, title), title=title)
            video, changes = abpost_web.version_of(self, p, entry)
            kw = {"keep": True, "prepared": video, "changes": changes,
                  "job_done": lambda ok: abpost_web.went(self, p, entry, acc, ok)}
        review = entry.get("review")
        if review is None:              # posted by hand in an older version, which didn't keep it
            review = not entry.get("auto") and not entry.get("ab_test") and \
                bool(self.settings.get("review_before_post", True))
        self._post_one(p, acc, bool(review), override, entry=entry, **kw)
        return True

    # ------------------------------------------------------------------ import and post
    def start_import(self, opts):
        """Home tab's Import and post: list new clips, download each, then run each
        through face → captions → per-preset render → post."""
        from .. import importer
        if not opts.get("auto") and self.guard("getting clips"):
            return
        if opts.get("auto") and self.busy():
            return   # checking by itself: try again next time
        if not ffmpeg_tools.have_ffmpeg():
            self.download_ffmpeg(then=lambda: self.start_import(opts))
            return
        try:
            self._check_engines()
        except transcribe.EngineMissing as e:
            self.offer_install(e.engine, then=lambda: self.start_import(opts), importing=True)
            return
        if opts["accounts"] and not opts.get("review"):
            out = [a["label"] for a in self.accounts if a["id"] in opts["accounts"] and not a.get("signed_in")]
            if out and not opts.get("auto") and not messagebox.askyesno(
                    APP_NAME, "These accounts may need signing in again:\n" + "\n".join(out) +
                    "\n\nCarry on anyway? (Posts to them fail if they're signed out; try again from the "
                    "My clips list after signing in.)"):
                return
        settings = self.settings
        result = {"found": 0, "skipped": 0}

        def work(job, progress):
            progress(0, "Looking for new clips…")
            src = opts["source"]
            items, skipped = [], 0
            if opts.get("link"):       # one clip, from its link
                it = importer.clip_from_link(opts["link"])
                have = [pid for pid, p in list(self.projects.items()) if (p.get("origin") or {}).get("key") == it["key"]]
                items = [] if have and not opts.get("again") else [it]     # removed since? get it again
                skipped = 1 - len(items)
            elif opts.get("vod"):        # the best moments of one past stream (Streams window)
                items = importer.vod_moments(opts["vod"], opts.get("limit", 5), length=opts.get("length") or "short",
                                             topic=opts.get("topic") or "", progress=lambda f, m: progress(0.5 * (f or 0), m), cancel=job.cancel)
            elif opts.get("items"):      # picked by hand in Look for clips
                items = list(opts["items"])
            elif opts.get("best") and src in ("twitch", "both"):   # let it pick the most promising ones
                every = importer.list_twitch_all(opts["channel"], opts["hours"], by=opts.get("by") or "")
                every = [c for c in every if (c.get("views") or 0) >= opts["min_views"]]
                skipped = sum(1 for c in every if c["imported"])
                items = importer.pick_best(every, opts["limit"])
            handled = bool(opts.get("link") or opts.get("vod") or opts.get("items") or
                           (opts.get("best") and src in ("twitch", "both")))
            if handled:
                pass
            elif opts.get("by") and src in ("twitch", "both"):   # only the clips this person made
                mine = importer.list_twitch_all(opts["channel"], opts["hours"], by=opts["by"])
                skipped = sum(1 for c in mine if c["imported"])
                items = [c for c in mine if not c["imported"] and (c.get("views") or 0) >= opts["min_views"]]
                items = sorted(items, key=lambda c: -(c.get("created") or 0))[:opts["limit"]]
            elif src in ("twitch", "both"):
                items, skipped = importer.list_twitch(opts["channel"], opts["hours"], opts["min_views"], opts["limit"],
                                                      by=opts.get("by") or "")
            if src in ("vods", "both") and not (opts.get("link") or opts.get("vod") or opts.get("items")):
                ms, sk = importer.list_vod_moments(
                    opts["channel"], opts["hours"], opts["top"], opts["limit"],
                    progress=lambda f, m: progress(None, m), cancel=job.cancel)
                if src == "both":
                    ms = importer.drop_overlaps(ms, items)
                items, skipped = items + ms, skipped + sk
            if src == "scanned" and not opts.get("items"):
                items, skipped = importer.list_vodscout(opts["hours"], opts["which"], opts["top"], opts["limit"])
            result.update(found=len(items), skipped=skipped)
            got = 0
            for i, it in enumerate(items):
                if job.cancel.cancelled:
                    break
                n = len(items)
                msg = f"Getting clip {i + 1} of {n}: {it['title'][:50]}"
                progress(i / n, msg)
                try:
                    path = importer.fetch(it, settings, lambda f, m: progress((i + (f or 0)) / n, msg), job.cancel)
                except Exception as e:
                    if job.cancel.cancelled:
                        break
                    importer.log_import(f"failed {it['key']}: {e}")
                    self.jobs.call(self._import_note, f"Couldn't get '{it['title'][:60]}': {str(e)[:200]}")
                    continue
                got += 1                         # (kept as imported once it's opened: _imported)
                self.jobs.call(self._imported, path, it, opts)
            result["found"] = got
            return got

        def done(job):
            self.home.import_finished(job, result["found"], result["skipped"])
            self.status(f"Imported {result['found']} new clip(s)")
            if result["found"] and not opts.get("auto") and self.settings.get("home_then_review") \
                    and getattr(self, "web", None):     # Home's "then review them": straight on to Review
                try:
                    self.web.bridge.nav("clips", "review", mode="clips", sid="clips")
                except Exception as e:
                    log.info("then review: %s", e)
            if opts.get("link") and not result["found"]:   # already got it: show it instead
                slug = importer.clip_slug(opts["link"])
                pid = next((k for k, p in self.projects.items() if (p.get("twitch") or {}).get("slug") == slug), None)
                if pid:
                    self.show_tab("clips")
                    self.clips.select(pid)
                    self.status(f"You already have that clip: {self.projects[pid]['name']}")

        def fail(job, e):
            self.home.import_finished(job, err=e)

        job = self.jobs.submit("import", "Importing from " + {"twitch": "Twitch clips", "vods": "the streams",
                                                              "both": "Twitch", "scanned": "scanned VODs"}[opts["source"]],
                               work, None, done, fail, lambda job: self.home.import_finished(job))
        self.home.import_started(job)

    def fill_clippers(self, pids=None):
        """Who made each Twitch clip (and its game), asked from Twitch one clip at a time in the background -
        the quick clip list sometimes leaves it out."""
        import threading
        import time as _t
        todo = [p for p in self.projects.values() if (pids is None or p["id"] in pids)
                and (p.get("origin") or {}).get("kind") == "twitch" and not (p.get("origin") or {}).get("by")
                and (p.get("twitch") or {}).get("slug") and not (p.get("origin") or {}).get("by_checked")]
        if not todo:
            return

        from .. import importer

        def work():
            for p in todo:
                try:
                    d = importer.clip_details(p["twitch"]["slug"])
                except Exception as e:
                    log.info("clip details: %s", e)
                    return
                def put(p=p, d=d):
                    o = p.setdefault("origin", {})
                    o["by_checked"] = _t.time()
                    o["by"] = d.get("by") or o.get("by", "")
                    o["game"] = o.get("game") or d.get("game", "")
                    if d.get("views"):
                        o["views"] = d["views"]
                    self.save_project(p)
                    self.project_changed(p["id"])
                self.jobs.call(put)
                _t.sleep(0.3)
        threading.Thread(target=work, daemon=True).start()

    def _import_note(self, text):
        self.home.detail.configure(text=text)

    def _imported(self, path, it, opts):
        import time as _t
        try:
            p = projmod.new_project(path, self.settings)
        except Exception as e:
            self._import_note(f"Couldn't open '{it['title'][:60]}': {e}")
            log.warning("couldn't open %s: %s", path, e)
            if it.get("kind") in ("twitch", "vodmoment"):      # a broken download: get it afresh next time
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    pass
            return
        from .. import importer
        importer.mark_imported(it["key"], {"title": it["title"], "path": str(path)})
        p["title"] = it["title"][:100]
        p["name"] = it["title"][:80] or p["name"]
        if it["kind"] == "twitch":
            label = f"Twitch · {it['channel']}" + (f" · {it['views']} views" if it.get("views") else "")
            p["twitch"] = {"clip": it.get("id"), "slug": it.get("slug") or it["url"].rstrip("/").rsplit("/", 1)[-1],
                           "channel": it.get("channel")}
        elif it["kind"] == "vodmoment":
            label = f"Stream moment · {it['channel']}" + (f" · {it['why']}" if it.get("why") else "")
            p["title_from_words"] = True
            p["twitch"] = {"vod": it["vod_id"], "vod_offset": it["start"], "channel": it["channel"]}
        else:
            label = f"Moment · {it['name'][:30]}"
            p["title_from_words"] = not it.get("title") or it["title"].startswith(it["name"][:40])
            if it.get("vod_id"):
                p["twitch"] = {"vod": it["vod_id"], "vod_offset": it.get("start", 0), "channel": it.get("channel")}
        p["origin"] = {"kind": it["kind"], "key": it["key"], "label": label, "time": _t.time(),
                       "by": it.get("by", ""), "views": it.get("views", ""), "created": it.get("created"),
                       "game": it.get("game", ""), "score": it.get("score99"), "parts": it.get("parts"),
                       "topic": it.get("topic", "")}
        if opts.get("accounts"):
            p["autopost"] = {"accounts": list(opts["accounts"]), "gap": int(opts.get("gap") or 0),
                             "review": bool(opts.get("review"))}
        if self.settings.get("default_preset"):   # "New reels use" on Upload
            from .. import sticky
            sticky.use_look(p, self.settings.get("default_preset"))
        self.save_project(p, new=True)
        if it["kind"] == "twitch" and not p["origin"].get("by"):
            self.fill_clippers([p["id"]])
        self.home.run_pids.append(p["id"])
        self.clips.refresh()
        self.home.refresh()
        self.analyse(p["id"], then_pipeline=True)

    def add_for_review(self, path, item, sid):
        """A clip a viewer made during the stream: make its reel, but only post it once it's ticked."""
        before = set(self.projects)
        self._imported(path, item, {"accounts": []})
        pid = next((p for p in self.projects if p not in before), None)
        if pid:
            self.projects[pid]["stream_review"] = sid
            self.projects[pid]["origin"]["views"] = item.get("views", 0)
            self.projects[pid]["autopost"] = {"accounts": [], "gap": 0, "review": True, "started": False}
            self.save_project(self.projects[pid])
        return pid

    def review_stream_clips(self):
        from .stream_review import StreamReview
        StreamReview(self)

    def add_imported(self, path, item, post=False):
        """Add a clip that came from the Moments tab, optionally posting it with the
        Home tab's accounts and options."""
        h = self.home
        from .tab_home import GAPS
        opts = {"accounts": h.ticked_ids() if post else [], "gap": dict(GAPS).get(h.gap.get(), 0),
                "review": bool(h.review.get())}
        self._imported(path, item, opts)

    def _autopost(self, pid):
        """Captions are done: queue one post per account. Each account's preset decides
        how its version looks; same-preset accounts share a render."""
        import time as _t
        p = self.projects.get(pid)
        if not p or not p.get("autopost"):
            return
        ap = p["autopost"]
        if not p.get("ai_text_done") and not (p.get("caption_text") or "").strip():
            if ap.get("writing"):
                return            # already being written - posting carries on when it's done
            # posting by itself: Gemini writes the title, caption and hashtags first
            ap["writing"] = True
            import threading
            from .. import ai_text
            title0 = p.get("title")

            def work():
                try:
                    res, who = ai_text.write(p, self.settings.get("post_style"), self.settings.get("post_prompt") or "")
                except Exception:          # no words from the AI is no reason not to post
                    log.exception("writing the title and caption of %s", p.get("name"))
                    res = {}

                def done():
                    ap.pop("writing", None)
                    if pid not in self.projects:
                        return
                    p["ai_text_done"] = True
                    if p.get("title") == title0:        # not if you typed one meanwhile
                        p["title"] = res.get("title") or p.get("title")
                    p["caption_text"] = res.get("caption", "")
                    p["hashtags"] = res.get("hashtags", "") or p.get("hashtags", "")
                    self.save_project(p)
                    self._autopost(pid)
                self.jobs.call(done)
            threading.Thread(target=work, daemon=True).start()
            return
        ap["started"] = True
        now = _t.time()
        gap = int(ap.get("gap") or 0) * 60
        accs = [a for a in self.accounts if a["id"] in ap["accounts"]]
        if not accs:
            self.render(pid)
            return
        for acc in accs:
            due = now
            if gap:
                due = max(now, float(acc.get("next_slot") or 0))
                acc["next_slot"] = due + gap
            entry = {"account": acc["id"], "platform": acc["platform"], "label": acc["label"], "time": now_stamp(),
                     "url": "", "auto": True, "review": bool(ap.get("review")), "due": due, "gap": gap,
                     "preset": acc.get("preset") or "", "status": "scheduled"}
            p.setdefault("posts", []).append(entry)
            if due <= now + 5:
                self._post_one(p, acc, bool(ap.get("review")), None, entry=entry)
        ub.save_accounts(self.accounts)
        self.project_changed(pid)
        self.home.refresh()

    def retry_posts(self, pid, index=None, unsure=False):
        """Post a clip's failed posts again (one, or all of them). unsure: also one the site never confirmed -
        only when you've looked and it isn't there."""
        p = self.projects.get(pid)
        if not p:
            return
        for i, entry in enumerate(p.get("posts") or []):
            if index not in (None, i) or entry.get("status") not in (("failed", "unconfirmed") if unsure else
                                                                    ("failed",)):
                continue
            self._post_again(p, entry)
        self.project_changed(pid)
        self.home.refresh()

    def post_is_up(self, pid, index):
        """You looked: a post the site never confirmed is up."""
        p = self.projects.get(pid)
        entry = ((p or {}).get("posts") or [])[index]
        if entry.get("status") == "unconfirmed":
            entry["status"], entry["error"] = "posted", ""
            self._recover_tests()
            self.project_changed(pid)
            self.home.refresh()

    def cancel_scheduled(self, pid, index=None):
        """Take back posts that are waiting for their time (one, or all of a clip's)."""
        p, n = self.projects.get(pid), 0
        for i, entry in enumerate((p or {}).get("posts") or []):
            if entry.get("status") == "scheduled" and index in (None, i):
                entry["status"], entry["error"] = "failed", "Cancelled before it was posted"
                n += 1
        if n:
            self._recover_tests()
            self.project_changed(pid)
            self.home.refresh()
        return n

    def _recover_posts(self):
        """Posts that were waiting when the app closed: queued ones go again; ones that
        were mid-upload are marked so they can be checked (they may have gone up)."""
        self._unshare_files()
        for p in self.projects.values():
            busy = p.pop("interrupted", None) or []
            changed = bool(busy)
            for e in p.get("posts") or []:
                if e.get("status") == "queued":
                    e["status"], e["due"] = "scheduled", 0
                    changed = True
                elif e.get("status") == "posting":
                    e["status"], e["error"] = "unconfirmed", "Chimpanzee closed during the upload"
                    changed = True
            ap = p.get("autopost")
            if ap and ap.pop("writing", None):       # it closed while the AI was writing: write it again
                changed = True
            if ap and not ap.get("started") and p["status"].get("captions") in ("none", "done"):
                self._resume.append(p["id"])
            elif "render" in busy:
                self._rerender.append(p["id"])
            if changed:
                projmod.save(p)

    def _unshare_files(self):
        """Before 1.33 two clips with one title could end up with the same video file (the later one's). Nobody
        can tell whose it is from the name, so it's forgotten and made again when it's needed."""
        import os.path as op
        who = {}
        for p in self.projects.values():
            for f in render._files_of(p):
                who.setdefault(f, set()).add(p["id"])
        shared = {f for f, ids in who.items() if len(ids) > 1}
        for pid in {i for f in shared for i in who[f]}:
            p = self.projects[pid]
            same = lambda f: bool(f) and op.normcase(str(f)) in shared     # noqa: E731
            if same(p.get("output")):
                p["output"], p["status"]["render"] = "", "none"
            for name in ("account_renders", "ab_renders"):
                d = p.get(name) or {}
                for k in [k for k, v in d.items() if same(v.get("path") if isinstance(v, dict) else v)]:
                    del d[k]
            log.info("shared video file forgotten for %s", p.get("name"))
            projmod.save(p)

    def _recover_tests(self):
        """A/B tests: their posts say the same as the clip's own; ones that stopped with the app go on or say so."""
        changed = False
        for t in self.ab_tab.tests:
            for v in t["variants"]:
                changed |= bool(v.pop("waiting_render", None))
                for x in v.get("posts") or []:
                    ref = x.get("clip_ref")
                    if ref:
                        ps = (self.projects.get(ref[0]) or {}).get("posts") or []
                        st = ps[int(ref[1])].get("status") if int(ref[1]) < len(ps) else "failed"
                        st = "posting" if st in ("scheduled", "queued") else st
                    else:
                        st = {"queued": "scheduled", "posting": "unconfirmed"}.get(x.get("status"), x.get("status"))
                    if st != x.get("status"):
                        x["status"], changed = st, True
        if changed:
            self.ab_tab.save()

    # ------------------------------------------------------------------ A/B tests
    def render_variant(self, test, var):
        from .. import ab
        p = self.projects.get(test["pid"])
        if not p:
            return
        vp = ab.apply(p, var["changes"])
        out = Path(var["output"]) if var.get("output") else \
            render.output_name(p, self.settings, f"{var['label']} {test['id'][:4]}")

        def work(job, progress):
            return render.render(vp, out, self.settings, self.styles, progress, job.cancel)

        def done(job):
            var["output"] = str(job.result)
            var.pop("waiting_render", None)
            self.ab_tab.save()
            self.ab_tab.refresh(test["id"])
            self.run_due_posts()  # quick tests post as soon as their videos exist

        def failed(job, e):
            var.pop("waiting_render", None)
            self.error(f"Rendering version {var['label']} failed", e)

        def cancelled(job):
            var.pop("waiting_render", None)
            self.ab_tab.refresh(test["id"])

        var["waiting_render"] = True
        self.jobs.submit("render", f"Rendering version {var['label']} of {p['name']} [{test['id']}]", work,
                         p["id"], done, failed, cancelled)

    def run_due_posts(self):
        import time as _t
        from .. import ab
        now = _t.time()
        self._keep_gaps(now)
        for p in list(self.projects.values()):
            for entry in p.get("posts") or []:
                if entry.get("status") != "scheduled" or entry.get("due", 0) > now:
                    continue
                if not self._post_again(p, entry):
                    self.project_changed(p["id"])
        for test in self.ab_tab.tests:
            p = self.projects.get(test["pid"])
            for var in test["variants"]:
                for post in var.get("posts") or []:
                    if post.get("status") != "scheduled" or post.get("due", 0) > now:
                        continue
                    if var.get("waiting_render"):
                        continue  # posts once the video is rendered
                    acc = next((a for a in self.accounts if a["id"] == post["account"]), None)
                    if not acc or not p or not var.get("output"):
                        post["status"] = "failed"
                        post["error"] = "Account, clip or video missing"
                        continue
                    post["status"] = "queued"
                    self._post_variant(test, var, post, acc, ab.apply(p, var["changes"]))
        self.ab_tab.save()
        self.ab_tab.refresh()

    LATE = 300       # seconds a post can be late before the ones after it are moved along

    def _keep_gaps(self, now):
        """Chimpanzee was closed (or the PC asleep) past some posts' times: the first goes now and the rest keep
        their gap after it, instead of all going up at once."""
        for acc in self.accounts:
            wait = sorted((e for p in self.projects.values() for e in p.get("posts") or []
                           if e.get("status") == "scheduled" and e.get("gap") and e["account"] == acc["id"]),
                          key=lambda e: e.get("due") or 0)
            late = now - float(wait[0].get("due") or 0) if wait else 0
            if late <= self.LATE:
                continue
            due = None
            for e in wait:
                due = now if due is None else max(due + float(e["gap"]), float(e.get("due") or 0))
                e["due"] = due
            acc["next_slot"] = max(float(acc.get("next_slot") or 0), due + float(wait[-1]["gap"]))
            for p in self.projects.values():
                if any(e in wait for e in p.get("posts") or []):
                    projmod.save(p)
            ub.save_accounts(self.accounts)

    def _post_variant(self, test, var, post, acc, vp):
        import threading
        ev = threading.Event()
        self.user_post_done[(vp["id"], acc["id"] + var["id"])] = ev

        def work(job, progress):
            post["status"] = "posting"
            meta = up.build_meta(vp, self.settings, acc["platform"])
            meta["trial"] = bool(post.get("trial"))
            meta["visibility"] = "public"           # an A/B version goes up public, never as a draft
            return self._send(acc, var["output"], meta, bool(post.get("review", True)), progress, job, ev)

        def done(job):
            post["status"] = "posted" if job.result.ok else "unconfirmed"
            post["url"] = job.result.url
            post["posted"] = now_stamp()
            acc["last_post"] = now_stamp()
            ub.save_accounts(self.accounts)
            self.ab_tab.save()
            self.ab_tab.refresh(test["id"])

        def fail(job, e):
            post["status"] = "failed"
            post["error"] = str(e)
            self.ab_tab.save()
            self.ab_tab.refresh(test["id"])
            self.error(f"Posting version {var['label']} to {acc['label']} failed", e)

        def cancelled(job):
            post["status"], post["error"] = "failed", "Cancelled before it was posted"
            self.ab_tab.save()
            self.ab_tab.refresh(test["id"])

        name = ub.PLATFORMS[acc["platform"]]["name"]
        self.jobs.submit("post", f"Posting version {var['label']} to {name} ({acc['label']})", work, vp["id"],
                         done, fail, cancelled)

    def confirm_posted(self, pid):
        for (p, a), ev in list(self.user_post_done.items()):
            if p == pid:
                ev.set()


def _title_from_words(p):
    """A post title from the first sentence that was said (VOD Scout moments with no text)."""
    words = [str(w.get("w") or w.get("word") or "").strip() for w in ((p.get("transcript") or {}).get("words") or [])]
    words = [w for w in words if w]
    if not words:
        return ""
    out = []
    for w in words:
        out.append(w)
        if len(out) >= 4 and w[-1:] in ".!?":
            break
        if len(out) >= 10:
            break
    t = " ".join(out).strip(" ,")
    return t[:1].upper() + t[1:]


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ReelStudio.App")
        except Exception:
            pass
    from ..util import tie_children_to_app
    tie_children_to_app()
    app = App()
    try:
        from ..web import launch
        launch.start(app)
    except Exception:
        log.exception("new window")
        app.root.deiconify()
    app.root.mainloop()
