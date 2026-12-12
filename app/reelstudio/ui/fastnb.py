"""Tabs that switch instantly. ttk.Notebook hides the old page and draws the new one from scratch each time,
which is a visible hitch on pages with lots on them. Here every page stays laid out, stacked on top of each
other, and picking a tab just brings its page to the front. Same calls as ttk.Notebook (add, insert, select,
forget, tabs, tab, index) and the same <<NotebookTabChanged>> event."""
import tkinter as tk
from tkinter import ttk


class FastNotebook(ttk.Frame):
    def __init__(self, master, **kw):
        kw.pop("style", None)
        super().__init__(master, **kw)
        self.strip = ttk.Frame(self, style="TabStrip.TFrame")
        self.strip.pack(side="top", fill="x")
        self.line = ttk.Separator(self)
        self.line.pack(side="top", fill="x")
        self._pages = []          # [(widget, text)]
        self._btns = {}
        self._cur = None
        self._var = tk.StringVar(value="")
        self.bind("<Configure>", lambda e: self._place_all(), add="+")

    # ------------------------------------------------------------------ layout
    def _top(self):
        self.update_idletasks() if not self.strip.winfo_ismapped() else None
        return self.strip.winfo_reqheight() + self.line.winfo_reqheight()

    def _place(self, w):
        h = self._top()
        w.place(in_=self, x=0, y=h, relwidth=1.0, relheight=1.0, height=-h)

    def _place_all(self):
        for w, _t in self._pages:
            self._place(w)
        if self._cur is not None:
            self._cur.lift()

    def _rebuild_strip(self):
        for b in self._btns.values():
            b.pack_forget()
        for w, _t in self._pages:
            self._btns[str(w)].pack(side="left", padx=(0, 2))

    def _button(self, w, text):
        b = ttk.Radiobutton(self.strip, text=text, value=str(w), variable=self._var, style="Tab.Toolbutton",
                            command=lambda: self.select(w), takefocus=False)
        self._btns[str(w)] = b
        return b

    def _widget(self, t):
        if isinstance(t, int):
            return self._pages[t][0] if 0 <= t < len(self._pages) else None
        key = str(t)
        return next((w for w, _ in self._pages if str(w) == key), None)

    # ------------------------------------------------------------------ ttk.Notebook calls
    def add(self, child, text="", **kw):
        if self._widget(child) is not None:
            self.tab(child, text=text)
            return
        self._pages.append((child, text))
        self._button(child, text)
        self._rebuild_strip()
        self._place(child)
        if self._cur is None:
            self.select(child)
        else:
            self._cur.lift()

    def insert(self, pos, child, text="", **kw):
        if self._widget(child) is not None:
            self.forget(child)
        if pos == "end":
            return self.add(child, text=text)
        i = pos if isinstance(pos, int) else self.index(pos)
        self._pages.insert(max(0, min(i, len(self._pages))), (child, text))
        self._button(child, text)
        self._rebuild_strip()
        self._place(child)
        if self._cur is None:
            self.select(child)
        else:
            self._cur.lift()

    def forget(self, t):
        w = self._widget(t)
        if w is None:
            return
        self._pages = [(x, tx) for x, tx in self._pages if x is not w]
        b = self._btns.pop(str(w), None)
        if b:
            b.destroy()
        w.place_forget()
        if self._cur is w:
            self._cur = None
            self._var.set("")
            if self._pages:
                self.select(self._pages[0][0])

    def tabs(self):
        return [str(w) for w, _ in self._pages]

    def tab(self, t, option=None, **kw):
        w = self._widget(t)
        if w is None:
            return None
        i = next(i for i, (x, _) in enumerate(self._pages) if x is w)
        if "text" in kw:
            self._pages[i] = (w, kw["text"])
            self._btns[str(w)].configure(text=kw["text"])
            return None
        if option == "text":
            return self._pages[i][1]
        return {"text": self._pages[i][1]}

    def index(self, t):
        if t == "end":
            return len(self._pages)
        if t == "current":
            t = self._cur
        w = self._widget(t)
        return next((i for i, (x, _) in enumerate(self._pages) if x is w), -1)

    def select(self, t=None):
        if t is None:
            return str(self._cur) if self._cur is not None else ""
        w = self._widget(t)
        if w is None:
            return None
        changed = w is not self._cur
        self._cur = w
        self._var.set(str(w))
        w.lift()
        if changed:
            self.event_generate("<<NotebookTabChanged>>")
        return None

    def showing(self, w):
        """Is this page the one in front (and this notebook visible)?"""
        return self._cur is w and self.winfo_viewable()
