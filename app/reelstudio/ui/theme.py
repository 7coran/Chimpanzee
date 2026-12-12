"""Plain native look (Windows 'vista' theme) with an optional dark mode."""
import sys
import tkinter as tk
from tkinter import ttk

LIGHT = {"bg": "#f0f0f0", "fg": "#000000", "field": "#ffffff", "muted": "#555555", "canvas": "#1e1e1e",
         "select": "#0078d7", "selectfg": "#ffffff", "border": "#adadad", "accent": "#0067c0",
         "ok": "#107c10", "warn": "#9d5d00", "bad": "#c42b1c", "trough": "#e6e6e6"}
DARK = {"bg": "#1d1e22", "fg": "#f2f2f4", "field": "#2a2c32", "muted": "#a9adb8", "canvas": "#111111",
        "select": "#2f6fb0", "selectfg": "#ffffff", "border": "#3d4049", "accent": "#5aa9ff",
        "ok": "#6ccb5f", "warn": "#f0b429", "bad": "#ff6b5e", "trough": "#3a3a3a"}

# Windows 98/2000 "Classic": silver panels, bevelled edges, navy selection
CLASSIC = {"bg": "#c0c0c0", "fg": "#000000", "field": "#ffffff", "muted": "#404040", "canvas": "#000000",
           "select": "#000080", "selectfg": "#ffffff", "border": "#808080", "accent": "#000080",
           "ok": "#006400", "warn": "#804000", "bad": "#a00000", "trough": "#dcdcdc",
           "light": "#ffffff", "dark": "#808080", "darker": "#404040", "title1": "#000080", "title2": "#1084d0",
           "titlefg": "#ffffff"}
CLASSIC_DARK = {"bg": "#3c3c3c", "fg": "#eaeaea", "field": "#1e1e1e", "muted": "#b0b0b0", "canvas": "#000000",
                "select": "#008080", "selectfg": "#ffffff", "border": "#202020", "accent": "#40c0c0",
                "ok": "#7fdc7f", "warn": "#ffc040", "bad": "#ff7a7a", "trough": "#2a2a2a",
                "light": "#6a6a6a", "dark": "#202020", "darker": "#101010", "title1": "#005858",
                "title2": "#00a0a0", "titlefg": "#ffffff"}

current = dict(LIGHT)

# the newer looks: colour, type and spacing all change
NEON = {"bg": "#0b0b14", "fg": "#e8f7ff", "field": "#15152b", "muted": "#8289bd", "canvas": "#05050a",
        "select": "#ff2a6d", "selectfg": "#ffffff", "border": "#2e2e5c", "accent": "#05d9e8",
        "ok": "#39ff88", "warn": "#ffe600", "bad": "#ff3860", "trough": "#1b1b36",
        "dark": True, "font": ("Bahnschrift", "DejaVu Sans"), "size": 10, "row": 30, "pad": (14, 6)}
PURPLE = {"bg": "#1c0f30", "fg": "#f3eaff", "field": "#2b1a47", "muted": "#b9a3d9", "canvas": "#120a1f",
          "select": "#9146ff", "selectfg": "#ffffff", "border": "#4b2f78", "accent": "#c9a6ff",
          "ok": "#7ef0b0", "warn": "#ffd36b", "bad": "#ff7a9a", "trough": "#2b1a47",
          "dark": True, "font": ("Segoe UI Semibold", "DejaVu Sans"), "size": 10, "row": 30, "pad": (14, 6)}
# Paper: soft pastel notebook paper - rounded, friendly, a little doodly
PAPER = {"bg": "#fbf4ea", "fg": "#3b3045", "field": "#fffdf8", "muted": "#8a7f93", "canvas": "#3b3045",
         "select": "#ff8fab", "selectfg": "#ffffff", "border": "#ecdcc8", "accent": "#7c9cff",
         "ok": "#4caf7d", "warn": "#e8973a", "bad": "#e5566f", "trough": "#f3e6d6",
         "dark": False, "font": ("Segoe UI", "DejaVu Sans"), "webfont": ["Nunito", "Quicksand", "Segoe UI"],
         "size": 10, "row": 30, "pad": (14, 6)}
# Matcha: calm sage and oat - soft, cosy, light
MATCHA = {"bg": "#eef0e4", "fg": "#2f3a2b", "field": "#fafbf3", "muted": "#6f7b66", "canvas": "#2f3a2b",
          "select": "#5f8a4a", "selectfg": "#ffffff", "border": "#d3d9c2", "accent": "#7a9e5a",
          "ok": "#3f8f4a", "warn": "#b7791f", "bad": "#c2453c", "trough": "#e1e6d2",
          "dark": False, "font": ("Segoe UI", "DejaVu Sans"), "size": 10, "row": 30, "pad": (14, 6)}
# Ember: charcoal with warm amber light, chunky and glowing
EMBER = {"bg": "#16120f", "fg": "#f6e9dc", "field": "#221b16", "muted": "#a8917d", "canvas": "#0d0a08",
         "select": "#ff7a1a", "selectfg": "#1a0f06", "border": "#3a2e25", "accent": "#ffb347",
         "ok": "#9bd16a", "warn": "#ffcf4a", "bad": "#ff5c4d", "trough": "#2a211b",
         "dark": True, "font": ("Bahnschrift", "DejaVu Sans"), "size": 10, "row": 30, "pad": (14, 6)}
EXTRA = {"neon": NEON, "purple": PURPLE, "paper": PAPER, "matcha": MATCHA, "ember": EMBER}

NAMES = {"system": "System (follow Windows)", "light": "Light", "dark": "Dark",
         "classic": "Retro", "classic_dark": "Retro dark",
         "neon": "Neon arcade", "purple": "Stream night", "paper": "Pastel paper",
         "matcha": "Matcha", "ember": "Ember"}
# looks that were renamed or replaced: a saved old one opens as the closest new one
RENAMED = {"terminal": "ember"}


def windows_dark():
    """True when Windows is set to dark mode for apps."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def resolve(mode):
    mode = RENAMED.get(mode, mode)
    if mode in (None, "", "system"):
        return "dark" if windows_dark() else "light"
    return mode if mode in NAMES else "light"


def _font(size=9, bold=False):
    if sys.platform == "win32":
        fam = "Tahoma"
    else:
        fam = "DejaVu Sans"
    return (fam, size, "bold") if bold else (fam, size)


def _dark_titlebar(root, on):
    if sys.platform != "win32":
        return
    try:
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        val = ctypes.c_int(1 if on else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new/old builds)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
    except Exception:
        pass


def is_dark(mode):
    m = resolve(mode)
    return m in ("dark", "classic_dark") or bool(EXTRA.get(m, {}).get("dark"))


def _family(pal):
    fams = pal.get("font") or ("Segoe UI", None)
    return fams[0] if sys.platform == "win32" else fams[1]


def F(size, bold=False, pal=None):
    """A font in the theme's typeface."""
    fam = _family(pal or current) or "TkDefaultFont"
    return (fam, size, "bold") if bold else (fam, size)


def _readable_fonts(root, pal=None):
    """One clear typeface a size up from Tk's default, used everywhere (lists, boxes, menus)."""
    pal = pal or current
    try:
        import tkinter.font as tkfont
        fam = _family(pal)
        base = int(pal.get("size", 10))
        for name, size, weight in (("TkDefaultFont", base, "normal"), ("TkTextFont", base, "normal"),
                                   ("TkMenuFont", base, "normal"), ("TkHeadingFont", base, "bold"),
                                   ("TkTooltipFont", base - 1, "normal")):
            f = tkfont.nametofont(name, root=root)
            f.configure(size=size, weight=weight, **({"family": fam} if fam else {}))
    except Exception:
        pass


def palette(mode):
    m = resolve(mode)
    return {"classic": CLASSIC, "classic_dark": CLASSIC_DARK, "dark": DARK, "light": LIGHT}.get(m) or EXTRA.get(m) or LIGHT


def set_current(mode):
    """Just the colours (what the new window and renders read) - no Tk restyling, so it's instant."""
    current.clear()
    current.update(palette(mode))


def apply(root, mode="system"):
    mode = resolve(mode)
    style = ttk.Style(root)
    if mode in ("classic", "classic_dark"):
        return _apply_classic(root, style, CLASSIC if mode == "classic" else CLASSIC_DARK, mode == "classic_dark")
    pal = EXTRA.get(mode) or (DARK if mode == "dark" else LIGHT)
    current.clear()
    current.update(pal)
    root.option_add("*Font", "TkDefaultFont")
    _readable_fonts(root, pal)
    sz = int(pal.get("size", 10))
    row = int(pal.get("row", 28))
    pad = tuple(pal.get("pad", (12, 5)))
    style.configure("Status.TLabel", padding=(4, 1))
    # light and dark are the same theme with different colours, so switching never moves anything
    if style.theme_use() != "clam":
        style.theme_use("clam")
    _configure_clam(style, pal)
    style.configure("Muted.TLabel", foreground=pal["muted"])
    _links(style, pal)
    style.configure("Empty.TLabel", foreground=pal["muted"], background=pal["field"])
    style.configure("Bold.TLabel", font=F(sz, True, pal))
    style.configure("Head.TLabel", font=F(sz + 1, True, pal))
    style.configure("Title.TLabel", font=F(sz + 3, True, pal), padding=(0, 2))
    style.configure("Big.TButton", font=F(sz, True, pal), padding=(pad[0] + 4, pad[1] + 1))
    style.configure("Ok.TLabel", foreground=pal["ok"])
    style.configure("Warn.TLabel", foreground=pal["warn"])
    style.configure("Bad.TLabel", foreground=pal["bad"])
    style.configure("Treeview", rowheight=row)
    style.configure("Treeview.Heading", font=F(sz, True, pal), padding=(6, 5))
    style.configure("TLabelframe.Label", font=F(sz, True, pal),
                    foreground=pal["accent"] if mode in EXTRA else pal["fg"])
    style.configure("TLabelframe", padding=(10, 6, 10, 8))
    style.configure("TButton", padding=pad)
    style.configure("Accent.TButton", font=F(sz, True, pal), padding=pad)
    if style.theme_use() == "clam":   # the main button on each screen stands out
        style.configure("Accent.TButton", background=pal["select"], foreground=pal["selectfg"])
        style.map("Accent.TButton", background=[("active", pal["accent"]), ("disabled", pal["bg"])],
                  foreground=[("disabled", pal["muted"])])
    style.configure("Tool.TButton", padding=(6, 2))
    root.configure(bg=pal["bg"])
    root.option_add("*TCombobox*Listbox.background", pal["field"])
    root.option_add("*TCombobox*Listbox.foreground", pal["fg"])
    root.option_add("*TCombobox*Listbox.selectBackground", pal["select"])
    root.option_add("*Menu.background", pal["field"])
    root.option_add("*Menu.foreground", pal["fg"])
    _dark_titlebar(root, mode == "dark" or bool(pal.get("dark")))
    return pal


def _apply_classic(root, style, p, dark):
    current.clear()
    current.update(p)
    style.theme_use("alt")
    f, fb, fh = _font(9), _font(9, True), _font(10, True)
    root.option_add("*Font", f)
    style.configure(".", background=p["bg"], foreground=p["fg"], fieldbackground=p["field"], font=f,
                    bordercolor=p["dark"], lightcolor=p["light"], darkcolor=p["dark"], troughcolor=p["trough"],
                    selectbackground=p["select"], selectforeground=p["selectfg"], insertcolor=p["fg"],
                    focuscolor=p["fg"])
    style.configure("TButton", padding=(10, 3), relief="raised", borderwidth=2, background=p["bg"],
                    focusthickness=1, anchor="center")
    style.map("TButton", relief=[("pressed", "sunken")], background=[("active", p["bg"]), ("disabled", p["bg"])],
              foreground=[("disabled", p["dark"] if not dark else "#7a7a7a")])
    _toolbutton(style, dict(p, border=p.get("border", p["dark"]), field=p.get("field", p["bg"])))
    style.configure("TEntry", fieldbackground=p["field"], foreground=p["fg"], relief="sunken", borderwidth=2,
                    padding=2)
    style.map("TEntry", fieldbackground=[("readonly", p["bg"]), ("disabled", p["bg"])])
    style.configure("TCombobox", fieldbackground=p["field"], foreground=p["fg"], background=p["bg"],
                    arrowcolor=p["fg"], relief="sunken", borderwidth=2, padding=1)
    style.map("TCombobox", fieldbackground=[("readonly", p["field"]), ("disabled", p["bg"])],
              foreground=[("readonly", p["fg"])], selectbackground=[("readonly", p["select"])],
              selectforeground=[("readonly", p["selectfg"])])
    style.configure("TSpinbox", fieldbackground=p["field"], foreground=p["fg"], background=p["bg"],
                    arrowcolor=p["fg"], relief="sunken", borderwidth=2)
    style.configure("TCheckbutton", background=p["bg"], foreground=p["fg"], indicatorbackground=p["field"],
                    indicatorforeground=p["fg"], indicatorrelief="sunken")
    style.map("TCheckbutton", indicatorbackground=[("disabled", p["bg"]), ("pressed", p["bg"])],
              foreground=[("disabled", p["dark"] if not dark else "#7a7a7a")])
    style.configure("TRadiobutton", background=p["bg"], foreground=p["fg"], indicatorbackground=p["field"])
    style.configure("TNotebook", background=p["bg"], borderwidth=2, tabmargins=(2, 4, 2, 0))
    style.configure("TNotebook.Tab", background=p["bg"], foreground=p["fg"], padding=(10, 3), borderwidth=2)
    style.map("TNotebook.Tab", background=[("selected", p["bg"])], expand=[("selected", (2, 2, 2, 0))])
    style.configure("Treeview", background=p["field"], fieldbackground=p["field"], foreground=p["fg"],
                    rowheight=20, borderwidth=2, relief="sunken")
    style.map("Treeview", background=[("selected", p["select"])], foreground=[("selected", p["selectfg"])])
    style.configure("Treeview.Heading", background=p["bg"], foreground=p["fg"], relief="raised", borderwidth=2,
                    font=f, padding=(4, 1))
    style.map("Treeview.Heading", relief=[("pressed", "sunken")], background=[("active", p["bg"])])
    style.configure("TLabelframe", background=p["bg"], relief="groove", borderwidth=2)
    style.configure("TLabelframe.Label", background=p["bg"], foreground=p["fg"], font=f)
    style.configure("Horizontal.TProgressbar", background=p["select"], troughcolor=p["field"], borderwidth=2,
                    lightcolor=p["select"], darkcolor=p["select"])
    style.configure("TScale", background=p["bg"], troughcolor=p["trough"], sliderrelief="raised")
    for sb in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        style.configure(sb, background=p["bg"], troughcolor=p["trough"], arrowcolor=p["fg"], relief="raised")
    style.configure("TSeparator", background=p["dark"])
    style.configure("TPanedwindow", background=p["bg"])
    style.configure("Muted.TLabel", foreground=p["muted"])
    _links(style, p)
    style.configure("Empty.TLabel", foreground=p["muted"], background=p["field"])
    style.configure("Bold.TLabel", font=fb)
    style.configure("Head.TLabel", font=fh)
    style.configure("Title.TLabel", background=p["title1"], foreground=p["titlefg"], font=fb, padding=(6, 3))
    style.configure("Big.TButton", font=_font(10, True), padding=(16, 5))
    style.configure("Accent.TButton", font=_font(9, True))
    style.configure("Tool.TButton", padding=(6, 2))
    style.configure("Status.TLabel", relief="sunken", borderwidth=1, padding=(4, 1))
    style.configure("Ok.TLabel", foreground=p["ok"])
    style.configure("Warn.TLabel", foreground=p["warn"])
    style.configure("Bad.TLabel", foreground=p["bad"])
    root.configure(bg=p["bg"])
    for opt, val in (("*TCombobox*Listbox.background", p["field"]), ("*TCombobox*Listbox.foreground", p["fg"]),
                     ("*TCombobox*Listbox.selectBackground", p["select"]),
                     ("*TCombobox*Listbox.selectForeground", p["selectfg"]),
                     ("*Menu.background", p["bg"]), ("*Menu.foreground", p["fg"]),
                     ("*Menu.activeBackground", p["select"]), ("*Menu.activeForeground", p["selectfg"]),
                     ("*Menu.relief", "raised"), ("*Menu.borderWidth", 2), ("*Menu.activeBorderWidth", 0),
                     ("*Menu.font", f)):
        root.option_add(opt, val)
    _dark_titlebar(root, dark)
    return p


def _toolbutton(style, p):
    """Option buttons (the picked one filled in) and a thicker progress bar."""
    style.configure("Toolbutton", padding=(10, 4), background=p["field"], foreground=p["fg"], relief="flat",
                    borderwidth=1, anchor="center")
    style.map("Toolbutton", background=[("selected", p["select"]), ("active", p["border"])],
              foreground=[("selected", p["selectfg"])], relief=[("selected", "flat")])
    style.configure("Horizontal.TProgressbar", thickness=12)
    # the tabs along the top (ui/fastnb.py): flat, the picked one filled in - nothing moves when you switch
    style.configure("TabStrip.TFrame", background=p["bg"])
    style.configure("Tab.Toolbutton", padding=(16, 7), background=p["bg"], foreground=p["muted"], relief="flat",
                    borderwidth=0, anchor="center")
    style.map("Tab.Toolbutton", background=[("selected", p["field"]), ("active", p["field"])],
              foreground=[("selected", p["fg"]), ("active", p["fg"])], relief=[("selected", "flat")])


def _configure_clam(style, p):
    style.configure(".", background=p["bg"], foreground=p["fg"], fieldbackground=p["field"],
                    bordercolor=p["border"], lightcolor=p["bg"], darkcolor=p["bg"], troughcolor=p["trough"],
                    selectbackground=p["select"], selectforeground=p["selectfg"], insertcolor=p["fg"])
    style.configure("TButton", padding=(10, 4), background=p["field"])
    style.map("TButton", background=[("active", p["select"]), ("disabled", p["bg"])],
              foreground=[("active", p["selectfg"]), ("disabled", p["muted"])])
    _toolbutton(style, p)
    style.configure("TEntry", fieldbackground=p["field"], foreground=p["fg"])
    style.configure("TCombobox", fieldbackground=p["field"], foreground=p["fg"], arrowcolor=p["fg"],
                    background=p["field"])
    style.map("TCombobox", fieldbackground=[("readonly", p["field"])], foreground=[("readonly", p["fg"])],
              selectbackground=[("readonly", p["field"])], selectforeground=[("readonly", p["fg"])])
    style.configure("TSpinbox", fieldbackground=p["field"], foreground=p["fg"], arrowcolor=p["fg"])
    # calm tabs: no jumping out when picked, just a filled background and brighter text
    style.configure("TNotebook", background=p["bg"], bordercolor=p["border"], tabmargins=(0, 2, 0, 0))
    style.configure("TNotebook.Tab", background=p["bg"], foreground=p["muted"], padding=(14, 6),
                    bordercolor=p["border"], lightcolor=p["bg"], darkcolor=p["bg"], borderwidth=1)
    style.map("TNotebook.Tab", background=[("selected", p["field"]), ("active", p["field"])],
              foreground=[("selected", p["fg"]), ("active", p["fg"])],
              lightcolor=[("selected", p["field"])], expand=[("selected", (0, 0, 0, 0))],
              padding=[("selected", (14, 6))])
    style.configure("Treeview", background=p["field"], fieldbackground=p["field"], foreground=p["fg"])
    style.map("Treeview", background=[("selected", p["select"])], foreground=[("selected", p["selectfg"])])
    style.configure("Treeview.Heading", background=p["bg"], foreground=p["fg"], bordercolor=p["border"])
    style.map("Treeview.Heading", background=[("active", p["field"])])
    style.configure("TCheckbutton", background=p["bg"], foreground=p["fg"], indicatorbackground=p["field"])
    style.map("TCheckbutton", indicatorbackground=[("selected", p["select"])], background=[("active", p["bg"])],
              foreground=[("active", p["fg"])])
    style.configure("TRadiobutton", background=p["bg"], foreground=p["fg"], indicatorbackground=p["field"])
    style.map("TRadiobutton", indicatorbackground=[("selected", p["select"])], background=[("active", p["bg"])])
    style.configure("TLabelframe", background=p["bg"], bordercolor=p["border"])
    style.configure("TLabelframe.Label", background=p["bg"], foreground=p["fg"])
    style.configure("Horizontal.TProgressbar", background=p["accent"], troughcolor=p["trough"])
    style.configure("TScale", background=p["bg"], troughcolor=p["trough"])
    style.configure("Vertical.TScrollbar", background=p["field"], troughcolor=p["bg"], arrowcolor=p["fg"])
    style.configure("Horizontal.TScrollbar", background=p["field"], troughcolor=p["bg"], arrowcolor=p["fg"])


def style_text(widget):
    """Colour plain tk widgets (Text, Listbox, Canvas) to match."""
    p = current
    try:
        classic = "title1" in p
        if isinstance(widget, tk.Canvas):
            widget.configure(bg=p["canvas"], highlightthickness=0, relief="sunken" if classic else "flat",
                             bd=2 if classic else 0)
        elif isinstance(widget, (tk.Text, tk.Listbox)):
            widget.configure(bg=p["field"], fg=p["fg"], insertbackground=p["fg"], selectbackground=p["select"],
                             selectforeground=p["selectfg"])
            if classic:
                widget.configure(relief="sunken", bd=2, highlightthickness=0)
            else:
                widget.configure(highlightthickness=1, highlightbackground=p["border"],
                                 highlightcolor=p["accent"], relief="flat")
        elif isinstance(widget, tk.Menu):
            widget.configure(bg=p["bg"], fg=p["fg"], activebackground=p["select"], activeforeground=p["selectfg"])
    except tk.TclError:
        pass


def restyle_tree(widget):
    for child in widget.winfo_children():
        style_text(child)
        restyle_tree(child)


def _links(style, pal):
    """Small link-looking text (GitHub link, hotkey setting) - deliberately not a button."""
    small = ("Segoe UI", 8) if sys.platform == "win32" else ("TkDefaultFont", 9)
    style.configure("Link.TLabel", foreground=pal["accent"], font=small + ("underline",))
    style.configure("Hotkey.TLabel", foreground=pal["accent"], font=small, padding=(8, 2))
