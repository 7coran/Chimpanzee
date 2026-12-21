"""Message boxes and yes/no questions shown inside the new window, instead of separate Windows dialog boxes.

tkinter.messagebox (and simpledialog's text/number prompts) are replaced while the new window is up. Notices
just appear in the window. Questions wait for the answer the same way a Windows dialog would (Tk keeps
running underneath, so the window keeps working while it asks)."""
import itertools
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

NOTICES = []           # [{"id", "kind", "title", "msg", ...}] - the window shows each once
ANSWERS = {}           # id -> tk.StringVar
_ids = itertools.count(1)


def _push(app, **n):
    n["id"] = next(_ids)
    NOTICES.append(n)
    del NOTICES[:-30]
    try:
        app.web.bridge.bump()
    except Exception:
        pass
    return n["id"]


def _ask(app, kind, title, msg, default="", yes="Yes", no="No"):
    var = tk.StringVar(master=app.root, value="")
    nid = _push(app, kind=kind, title=title, msg=msg, default=default, yes=yes, no=no)
    ANSWERS[nid] = var
    app.root.wait_variable(var)      # Tk keeps handling the window's requests while it waits
    ANSWERS.pop(nid, None)
    for n in NOTICES:
        if n["id"] == nid:
            n["answered"] = True
    return var.get()


ORIG = {}
FILE_BOXES = ("askopenfilename", "askopenfilenames", "asksaveasfilename", "askdirectory")


def _in_front(app, box):
    """A Windows file box that opens in front of the window, not behind it."""
    def f(**k):
        if k.get("parent"):
            return box(**k)
        from .server import front_owner
        owner = front_owner(app)
        try:
            return box(parent=owner, **k)
        finally:
            owner.destroy()
    return f


def uninstall():
    """Back to normal Windows dialogs (the new window has closed)."""
    for (mod, name), fn in ORIG.items():
        setattr(mod, name, fn)
    for var in list(ANSWERS.values()):
        var.set("")


def install(app):
    for mod, names in ((messagebox, ("showinfo", "showwarning", "showerror", "askyesno", "askokcancel",
                                     "askyesnocancel", "askquestion")), (simpledialog, ("askstring", "askinteger")),
                       (filedialog, FILE_BOXES)):
        for n in names:
            ORIG.setdefault((mod, n), getattr(mod, n))

    def info(kind):
        def f(title=None, message=None, **k):
            _push(app, kind=kind, title=title or "Chimpanzee", msg=message or "")
            return "ok"
        return f

    def yesno(title=None, message=None, **k):
        return _ask(app, "ask", title or "Chimpanzee", message or "") == "yes"

    def okcancel(title=None, message=None, **k):
        return _ask(app, "ask", title or "Chimpanzee", message or "", yes="OK", no="Cancel") == "yes"

    def yesnocancel(title=None, message=None, **k):
        a = _ask(app, "ask3", title or "Chimpanzee", message or "")
        return True if a == "yes" else False if a == "no" else None

    def askstring(title=None, prompt=None, **k):
        a = _ask(app, "text", title or "Chimpanzee", prompt or "", default=str(k.get("initialvalue") or ""))
        return None if a == "\x00cancel" else a

    def askinteger(title=None, prompt=None, **k):
        a = askstring(title, prompt, initialvalue=k.get("initialvalue", ""))
        try:
            return int(a) if a not in (None, "") else None
        except ValueError:
            return None

    messagebox.showinfo = info("info")
    messagebox.showwarning = info("warn")
    messagebox.showerror = info("error")
    messagebox.askyesno = yesno
    messagebox.askokcancel = okcancel
    messagebox.askyesnocancel = yesnocancel
    messagebox.askquestion = lambda title=None, message=None, **k: "yes" if yesno(title, message) else "no"
    simpledialog.askstring = askstring
    simpledialog.askinteger = askinteger
    for n in FILE_BOXES:
        setattr(filedialog, n, _in_front(app, ORIG[(filedialog, n)]))


def answer(nid, value):
    for n in NOTICES:
        if n["id"] == int(nid):
            n["answered"] = True
    var = ANSWERS.get(int(nid))
    if var is not None:
        var.set(value)
    return True


def pending():
    return [dict(n) for n in NOTICES]
