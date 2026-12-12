"""Top-right corner: a small GitHub logo (opens the project page) and, to its left, a quiet orange
"update available" note when there's a newer version. Nothing updates unless you say so."""
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from .. import VERSION, paths, updates
from ..util import log

ORANGE = "#ff9f1c"


class Corner:
    def __init__(self, parent, app):
        self.app = app
        self.info = None
        self.frame = ttk.Frame(parent)
        self.frame.place(relx=1.0, x=-6, y=4, anchor="ne")
        self.upd = tk.Label(self.frame, text="", fg=ORANGE, cursor="hand2", font=("Segoe UI", 9, "bold"))
        self.upd.bind("<Button-1>", lambda e: self.popup())
        self.gh = tk.Label(self.frame, cursor="hand2", bd=0)
        self.gh.pack(side="right", padx=(8, 2))
        self.gh.bind("<Button-1>", lambda e: webbrowser.open(updates.PAGE))
        from .tooltip import tip
        tip(self.gh, f"Reel Studio {VERSION} on GitHub")
        self.retheme()
        if app.settings.get("update_check", True):
            app.root.after(8000, self.check)

    def retheme(self):
        from . import theme
        bg = theme.current.get("bg", "#202020")
        dark = theme.is_dark(self.app.settings.get("theme"))
        try:
            img = Image.open(paths.ASSETS / ("github-light.png" if dark else "github-dark.png"))
            self._img = ImageTk.PhotoImage(img)
            self.gh.configure(image=self._img, bg=bg)
        except Exception:
            self.gh.configure(text="GitHub", bg=bg)
        self.upd.configure(bg=bg)

    # ------------------------------------------------------------------ checking
    def check(self, quiet=True):
        def work():
            try:
                info = updates.latest()
            except Exception as e:
                log.info("update check: %s", e)
                info = None
            self.app.jobs.call(lambda: self._checked(info, quiet))

        threading.Thread(target=work, daemon=True).start()

    def _checked(self, info, quiet):
        s = self.app.settings
        self.checked = info is not None
        if updates.newer(info) and (not quiet or info["version"] != s.get("update_skip")):
            self.info = info
            self.upd.configure(text=f"●  {info['version']} available")
            self.upd.pack(side="right")
            if not quiet:
                self.popup()
        else:
            self.upd.pack_forget()
            if not quiet:
                messagebox.showinfo("Reel Studio", f"You have the newest version ({VERSION})." if info else
                                    "Couldn't reach GitHub to check - try again later.")

    # ------------------------------------------------------------------ the popup
    def popup(self):
        info = self.info
        if not info:
            return
        w = tk.Toplevel(self.app.root)
        w.title("Update")
        w.transient(self.app.root)
        w.resizable(False, False)
        f = ttk.Frame(w, padding=16)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=f"Reel Studio {info['version']} is out", style="Title.TLabel").pack(anchor="w")
        ttk.Label(f, style="Muted.TLabel", text=f"You have {VERSION}. Your settings, looks, clips and voices are "
                                                "kept.").pack(anchor="w", pady=(2, 8))
        raw = info.get("notes", "")
        raw = raw.split("New in this version**", 1)[-1] if "New in this version**" in raw else raw
        notes = "\n".join(l.replace("**", "") for l in raw.splitlines() if l.strip())[:700]
        if notes:
            t = tk.Text(f, height=7, width=60, wrap="word", relief="flat", padx=8, pady=6)
            from . import theme
            theme.style_text(t)
            t.insert("1.0", notes)
            t.configure(state="disabled")
            t.pack(fill="x")
        off = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Don't check for updates any more", variable=off).pack(anchor="w", pady=(10, 0))
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(12, 0))

        def close(skip=False):
            if skip:
                self.app.settings.set("update_skip", info["version"])
                self.upd.pack_forget()
            if off.get():
                self.app.settings.set("update_check", False)
                self.upd.pack_forget()
            w.destroy()

        upd = ttk.Button(b, text="Update now", style="Accent.TButton", command=lambda: (close(), self.update()))
        upd.pack(side="left")
        ttk.Button(b, text="Not this version", command=lambda: close(True)).pack(side="left", padx=6)
        ttk.Button(b, text="Later", command=close).pack(side="right")
        if not info.get("url") or not updates.installed():
            upd.configure(text="Open the download page",
                          command=lambda: (close(), webbrowser.open(info.get("page") or updates.PAGE)))
        w.update_idletasks()
        r = self.app.root
        w.geometry(f"+{r.winfo_rootx() + r.winfo_width() - w.winfo_width() - 30}+{r.winfo_rooty() + 40}")

    def update(self):
        info = self.info
        app = self.app
        running = [j for j in app.jobs.active() if j.status == "running"]
        if running and not messagebox.askyesno(
                "Reel Studio", f"{len(running)} job(s) are still running and will stop when Reel Studio restarts "
                               "for the update. Update anyway?"):
            return

        def work(job, progress):
            return updates.download(info, progress, job.cancel)

        def done(job):
            try:
                updates.run_installer(job.result)
            except Exception as e:
                app.error("Couldn't start the update", e)
                return
            app.jobs.cancel_all()
            app.root.after(800, app.quit_now)

        app.jobs.submit("install", f"Updating to {info['version']}", work, None, done,
                        lambda job, e: app.error("Couldn't download the update", e))
