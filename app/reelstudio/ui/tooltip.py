"""Hover help: rest the mouse on a control to see what it does."""
import tkinter as tk

from . import theme


class Tooltip:
    def __init__(self, widget, text, delay=600):
        self.widget, self.text, self.delay = widget, text, delay
        self.tip = self.after = None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._leave, add="+")

    def _enter(self, _e=None):
        self._cancel()
        self.after = self.widget.after(self.delay, self._show)

    def _leave(self, _e=None):
        self._cancel()
        if self.tip:
            self.tip.destroy()
            self.tip = None

    def _cancel(self):
        if self.after:
            self.widget.after_cancel(self.after)
            self.after = None

    def _show(self):
        if not self.widget.winfo_exists():
            return
        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.tip = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        dark = theme.current.get("bg", "#f0f0f0") < "#808080"
        tk.Label(tw, text=self.text, justify="left", wraplength=360, padx=6, pady=3, borderwidth=1, relief="solid",
                 background="#2b2b2b" if dark else "#ffffe1", foreground="#f2f2f2" if dark else "#000000").pack()


def tip(widget, text):
    Tooltip(widget, text)
    return widget
