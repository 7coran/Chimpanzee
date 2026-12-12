"""Classic Windows look (grey, bevelled, navy selection) plus a dark variant."""
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

THEMES = {
    "classic": dict(bg="#d4d0c8", panel="#d4d0c8", field="#ffffff", fg="#000000", muted="#4a4a4a",
                    light="#ffffff", shadow="#808080", dark="#404040", sel="#0a246a", selfg="#ffffff",
                    accent="#0a246a", title1="#0a246a", title2="#a6caf0", canvas="#ffffff", grid="#e4e1da",
                    score="#0a246a", kept="#008000", warn="#a00000", button="#d4d0c8", disabled="#808080"),
    "dark": dict(bg="#2b2b2b", panel="#333333", field="#1e1e1e", fg="#e8e8e8", muted="#a0a0a0",
                 light="#4a4a4a", shadow="#1a1a1a", dark="#111111", sel="#3a6ea5", selfg="#ffffff",
                 accent="#6aa6ff", title1="#1f3f6e", title2="#3a6ea5", canvas="#1e1e1e", grid="#2c2c2c",
                 score="#6aa6ff", kept="#4cc04c", warn="#ff7070", button="#3a3a3a", disabled="#777777"),
}
# signal lane colours (same in both themes; readable on white and dark)
LANE = {"laugh": "#e0a000", "scream": "#d0402a", "boom": "#8a5a2b", "cheer": "#2e9e6a", "jump": "#7a4fc9",
        "loud": "#7a4fc9", "motion": "#2a86c9", "chat": "#c0398f", "chat_funny": "#c0398f", "chat_hype": "#c0398f",
        "words": "#2e9e6a"}
current = dict(THEMES["classic"])


def sync():
    """Use Reel Studio's look: take its current colours, don't restyle the app."""
    from ...ui import theme as rs
    p = rs.current
    dark = p.get("bg", "#f0f0f0") < "#808080"
    current.clear()
    current.update(THEMES["dark" if dark else "classic"])
    current.update(bg=p["bg"], panel=p["bg"], field=p["field"], fg=p["fg"], muted=p["muted"],
                   sel=p["select"], selfg=p["selectfg"], accent=p["accent"], score=p["accent"],
                   kept=p["ok"], warn=p["bad"], canvas=p["field"],
                   grid="#2c2c2c" if dark else "#e8e8e8", shadow=p.get("border", current["shadow"]))
    current["name"] = "dark" if dark else "classic"
    return current
FONT = ("Tahoma", 9) if sys.platform == "win32" else ("DejaVu Sans", 9)
FONT_B = (FONT[0], 9, "bold")
FONT_H = (FONT[0], 10, "bold")
MONO = ("Consolas", 9) if sys.platform == "win32" else ("DejaVu Sans Mono", 9)


def apply(root, name="classic"):
    c = THEMES.get(name) or THEMES["classic"]
    current.clear()
    current.update(c)
    current["name"] = name if name in THEMES else "classic"
    for f in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(f).configure(family=FONT[0], size=FONT[1])
        except tk.TclError:
            pass
    root.configure(bg=c["bg"])
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=c["bg"], foreground=c["fg"], fieldbackground=c["field"], font=FONT,
                 bordercolor=c["shadow"], lightcolor=c["light"], darkcolor=c["shadow"], troughcolor=c["panel"],
                 selectbackground=c["sel"], selectforeground=c["selfg"], insertcolor=c["fg"], focuscolor=c["bg"])
    st.configure("TFrame", background=c["bg"])
    st.configure("Panel.TFrame", background=c["panel"], relief="groove", borderwidth=2)
    st.configure("TLabel", background=c["bg"], foreground=c["fg"])
    st.configure("Muted.TLabel", foreground=c["muted"])
    st.configure("Head.TLabel", font=FONT_H)
    st.configure("Bold.TLabel", font=FONT_B)
    st.configure("Title.TLabel", background=c["title1"], foreground="#ffffff", font=FONT_B, padding=(6, 2))
    st.configure("TLabelframe", background=c["bg"], bordercolor=c["shadow"], relief="groove", borderwidth=2)
    st.configure("TLabelframe.Label", background=c["bg"], foreground=c["fg"], font=FONT_B)
    st.configure("TButton", background=c["button"], foreground=c["fg"], padding=(10, 3), relief="raised",
                 borderwidth=2, lightcolor=c["light"], darkcolor=c["dark"], bordercolor=c["dark"])
    st.map("TButton", background=[("pressed", c["panel"]), ("active", c["button"])],
           relief=[("pressed", "sunken")], foreground=[("disabled", c["disabled"])])
    st.configure("Accent.TButton", font=FONT_B)
    st.configure("Tool.TButton", padding=(6, 2))
    st.configure("TCheckbutton", background=c["bg"], foreground=c["fg"], indicatorbackground=c["field"],
                 indicatorforeground=c["fg"])
    st.map("TCheckbutton", background=[("active", c["bg"])], indicatorbackground=[("pressed", c["panel"])])
    st.configure("TRadiobutton", background=c["bg"], foreground=c["fg"], indicatorbackground=c["field"])
    st.map("TRadiobutton", background=[("active", c["bg"])])
    st.configure("TEntry", fieldbackground=c["field"], foreground=c["fg"], relief="sunken", borderwidth=2,
                 lightcolor=c["shadow"], darkcolor=c["light"])
    st.configure("TSpinbox", fieldbackground=c["field"], foreground=c["fg"], arrowcolor=c["fg"], background=c["button"])
    st.configure("TCombobox", fieldbackground=c["field"], foreground=c["fg"], arrowcolor=c["fg"], background=c["button"])
    st.map("TCombobox", fieldbackground=[("readonly", c["field"])], foreground=[("readonly", c["fg"])],
           selectbackground=[("readonly", c["field"])], selectforeground=[("readonly", c["fg"])])
    root.option_add("*TCombobox*Listbox.background", c["field"])
    root.option_add("*TCombobox*Listbox.foreground", c["fg"])
    root.option_add("*TCombobox*Listbox.selectBackground", c["sel"])
    root.option_add("*TCombobox*Listbox.selectForeground", c["selfg"])
    st.configure("Treeview", background=c["field"], fieldbackground=c["field"], foreground=c["fg"], rowheight=22,
                 borderwidth=2, relief="sunken")
    st.map("Treeview", background=[("selected", c["sel"])], foreground=[("selected", c["selfg"])])
    st.configure("Treeview.Heading", background=c["button"], foreground=c["fg"], relief="raised", font=FONT,
                 lightcolor=c["light"], darkcolor=c["dark"], borderwidth=2)
    st.map("Treeview.Heading", background=[("active", c["button"])])
    st.configure("Horizontal.TProgressbar", background=c["sel"], troughcolor=c["field"], bordercolor=c["shadow"],
                 lightcolor=c["sel"], darkcolor=c["sel"])
    st.configure("TScale", background=c["bg"], troughcolor=c["field"])
    st.configure("Horizontal.TScale", background=c["button"])
    st.configure("TNotebook", background=c["bg"], borderwidth=0)
    st.configure("TNotebook.Tab", background=c["button"], foreground=c["fg"], padding=(10, 3))
    st.map("TNotebook.Tab", background=[("selected", c["bg"])])
    st.configure("TPanedwindow", background=c["bg"])
    st.configure("Sash", sashthickness=6, gripcount=0, background=c["bg"])
    st.configure("TScrollbar", background=c["button"], troughcolor=c["panel"], arrowcolor=c["fg"],
                 lightcolor=c["light"], darkcolor=c["dark"])
    root.option_add("*Menu.background", c["panel"])
    root.option_add("*Menu.foreground", c["fg"])
    root.option_add("*Menu.activeBackground", c["sel"])
    root.option_add("*Menu.activeForeground", c["selfg"])
    root.option_add("*Menu.relief", "raised")
    return st


def style_text(w):
    c = current
    w.configure(bg=c["field"], fg=c["fg"], insertbackground=c["fg"], selectbackground=c["sel"],
                selectforeground=c["selfg"], relief="flat", borderwidth=1, highlightthickness=0)
