"""Small dialogs: text editing, posting, adding an account."""
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from ..upload import browser as ub
from ..upload import platforms as up
from . import theme


def _center(win, parent):
    win.update_idletasks()
    x = parent.winfo_rootx() + (parent.winfo_width() - win.winfo_width()) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - win.winfo_height()) // 3
    win.geometry(f"+{max(0, x)}+{max(0, y)}")


def ask_text(parent, title, prompt, initial=""):
    win = tk.Toplevel(parent)
    win.title(title)
    win.transient(parent)
    win.configure(bg=theme.current["bg"])
    frm = ttk.Frame(win, padding=12)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text=prompt).pack(anchor="w")
    txt = tk.Text(frm, width=70, height=4, wrap="word", font=("Segoe UI", 10))
    theme.style_text(txt)
    txt.pack(fill="both", expand=True, pady=6)
    txt.insert("1.0", initial)
    txt.focus_set()
    out = {"v": None}

    def ok(_=None):
        out["v"] = txt.get("1.0", "end").strip()
        win.destroy()
        return "break"

    b = ttk.Frame(frm)
    b.pack(fill="x")
    ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
    ttk.Button(b, text="Save", command=ok).pack(side="right", padx=6)
    txt.bind("<Return>", ok)
    win.bind("<Escape>", lambda e: win.destroy())
    _center(win, parent)
    win.grab_set()
    parent.wait_window(win)
    return out["v"]


class PostDialog:
    """Pick accounts and post the selected rendered clips."""

    def __init__(self, app, pids):
        self.app = app
        self.pids = [p for p in pids if p in app.projects]
        win = self.win = tk.Toplevel(app.root)
        win.title("Post")
        win.transient(app.root)
        win.configure(bg=theme.current["bg"])
        f = ttk.Frame(win, padding=12)
        f.pack(fill="both", expand=True)
        if not app.accounts:
            ttk.Label(f, text="You haven't added any accounts yet.").pack(anchor="w")
            ttk.Button(f, text="Go to Accounts", command=lambda: (win.destroy(),
                                                                  app.show_tab("accounts"))
                       ).pack(anchor="w", pady=8)
            _center(win, app.root)
            return
        names = ", ".join(app.projects[p]["name"] for p in self.pids[:3]) + ("…" if len(self.pids) > 3 else "")
        ttk.Label(f, text=f"Posting: {names}", style="Bold.TLabel").pack(anchor="w")
        not_ready = [app.projects[p]["name"] for p in self.pids
                     if not app.projects[p].get("output")]
        if not_ready:
            ttk.Label(f, text="Not rendered yet (will be skipped): " + ", ".join(not_ready[:4]),
                      style="Warn.TLabel").pack(anchor="w", pady=(2, 0))
        box = ttk.LabelFrame(f, text=" Post to ", padding=8)
        box.pack(fill="x", pady=8)
        self.vars = {}
        for a in app.accounts:
            v = tk.BooleanVar(value=a.get("signed_in", False))
            label = f"{ub.PLATFORMS[a['platform']]['name']} — {a['label']}"
            if not a.get("signed_in"):
                label += "  (not signed in)"
            ttk.Checkbutton(box, text=label, variable=v).pack(anchor="w")
            self.vars[a["id"]] = v
        if len(self.pids) == 1:
            p = app.projects[self.pids[0]]
            meta = up.build_meta(p, app.settings, "tiktok")
            ttk.Label(f, text="Title (YouTube)").pack(anchor="w")
            self.title = tk.StringVar(value=p.get("title") or p["name"])
            ttk.Entry(f, textvariable=self.title, width=70).pack(fill="x")
            ttk.Label(f, text="Caption with hashtags (TikTok, Instagram, Facebook)").pack(anchor="w", pady=(6, 0))
            self.cap = tk.Text(f, width=70, height=3, wrap="word", font=("Segoe UI", 9))
            theme.style_text(self.cap)
            self.cap.pack(fill="x")
            self.cap.insert("1.0", meta["caption"])
        else:
            self.title = self.cap = None
            ttk.Label(f, text="Each clip uses its own title and caption from its Post text tab.",
                      style="Muted.TLabel").pack(anchor="w")
        self.review = tk.BooleanVar(value=bool(app.settings.get("review_before_post", True)))
        ttk.Checkbutton(f, text="Let me check each post before it goes live (I click Post myself)",
                        variable=self.review).pack(anchor="w", pady=(8, 0))
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(10, 0))
        ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(b, text="Post", command=self.go).pack(side="right", padx=6)
        _center(win, app.root)
        win.grab_set()

    def go(self):
        ids = [k for k, v in self.vars.items() if v.get()]
        if not ids:
            messagebox.showinfo("Chimpanzee", "Tick at least one account.", parent=self.win)
            return
        overrides = None
        if self.title is not None:
            pid = self.pids[0]
            p = self.app.projects[pid]
            p["title"] = self.title.get().strip()
            cap = self.cap.get("1.0", "end").strip()
            overrides = {pid: {pl: {"caption": cap} for pl in ("tiktok", "instagram", "facebook")}}
            overrides[pid]["youtube"] = {"title": p["title"] or p["name"]}
            self.app.project_changed(pid)
        self.app.settings.set("review_before_post", bool(self.review.get()))
        self.win.destroy()
        self.app.post(self.pids, ids, bool(self.review.get()), overrides)
        if self.review.get():
            messagebox.showinfo("Chimpanzee", "A browser window will open for each account with everything filled "
                                               "in. Check it, then click Post / Share / Publish there.\n\n"
                                               "Chimpanzee spots when it's posted and moves on to the next one.")


class AddAccountDialog:
    """Add an account: opens its own browser profile at the login page and waits
    for you to sign in."""

    def __init__(self, app, platform=None, account=None):
        self.app = app
        self.account = account
        win = self.win = tk.Toplevel(app.root)
        win.title("Sign in" if account else "Add account")
        win.transient(app.root)
        win.configure(bg=theme.current["bg"])
        f = ttk.Frame(win, padding=14)
        f.pack(fill="both", expand=True)
        self.plat = tk.StringVar(value=ub.PLATFORMS[platform or "youtube"]["name"])
        self.label = tk.StringVar(value=account["label"] if account else "")
        if not account:
            ttk.Label(f, text="Platform").grid(row=0, column=0, sticky="w")
            ttk.Combobox(f, textvariable=self.plat, state="readonly", width=28,
                         values=[v["name"] for v in ub.PLATFORMS.values()]).grid(row=0, column=1, sticky="w", padx=6)
            ttk.Label(f, text="Name (just for you)").grid(row=1, column=0, sticky="w", pady=(6, 0))
            ttk.Entry(f, textvariable=self.label, width=30).grid(row=1, column=1, sticky="w", padx=6, pady=(6, 0))
        self.msg = ttk.Label(f, wraplength=420, justify="left",
                             text="Click 'Open sign-in' and log in normally in the browser window that opens "
                                  "(2-step codes and passkeys all work). This window notices when you're in.")
        self.msg.grid(row=2, column=0, columnspan=2, sticky="w", pady=(12, 0))
        self.state = ttk.Label(f, style="Muted.TLabel")
        self.state.grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))
        b = ttk.Frame(f)
        b.grid(row=4, column=0, columnspan=2, sticky="e", pady=(12, 0))
        self.done_btn = ttk.Button(b, text="Close", command=self.close)
        self.done_btn.pack(side="right")
        self.open_btn = ttk.Button(b, text="Open sign-in", command=self.open)
        self.open_btn.pack(side="right", padx=6)
        self.sess = None
        self.polling = False
        _center(win, app.root)
        win.protocol("WM_DELETE_WINDOW", self.close)

    def _platform_key(self):
        for k, v in ub.PLATFORMS.items():
            if v["name"] == self.plat.get():
                return k
        return "youtube"

    def open(self):
        if self.account is None:
            pk = self._platform_key()
            n = sum(1 for a in self.app.accounts if a["platform"] == pk) + 1
            label = self.label.get().strip() or f"{ub.PLATFORMS[pk]['name']} {n}"
            self.account = ub.new_account(pk, label)
            from .. import presets
            self.account["preset"] = presets.suggest_for(self.account, self.app.accounts,
                                                            default=self.app.settings.get("default_preset"))
            self.app.accounts.append(self.account)
            ub.save_accounts(self.app.accounts)
            self.app.accounts_tab.refresh()
            self.app.accounts_changed()
        acc = self.account
        self.sess = ub.BrowserSession(acc, self.app.settings.get("browser", "auto"))
        try:
            port = self.sess.start(ub.PLATFORMS[acc["platform"]]["login"])
        except Exception as e:
            messagebox.showerror("Chimpanzee", str(e), parent=self.win)
            return
        self.open_btn.configure(state="disabled")
        self.state.configure(text="Waiting for you to sign in…")
        self.polling = True
        self._poll(port)

    def _poll(self, port):
        if not self.polling:
            return
        acc = self.account

        def work():
            try:
                ok = ub.cookies_signed_in(port, acc["platform"])
            except Exception:
                ok = None
            self.app.jobs.call(self._polled, port, ok)

        threading.Thread(target=work, daemon=True).start()

    def _polled(self, port, ok):
        if not self.polling or not self.win.winfo_exists():
            return
        if ok:
            self.account["signed_in"] = True
            import time
            self.account["last_check"] = time.time()
            ub.save_accounts(self.app.accounts)
            self.app.accounts_tab.refresh()
            self.app.accounts_changed()
            self.state.configure(text="Signed in ✓  You can close the browser window (or leave it — "
                                      "Chimpanzee closes it for you).", style="Ok.TLabel")
            self.done_btn.configure(text="Done")
            self.polling = False
            return
        if ok is None and not self.sess.is_open():
            self.state.configure(text="The browser window was closed before signing in.")
            self.open_btn.configure(state="normal")
            self.polling = False
            return
        self.app.root.after(2500, lambda: self._poll(port))

    def close(self):
        self.polling = False
        if self.sess and self.account and self.account.get("signed_in"):
            threading.Thread(target=self.sess.close, daemon=True).start()
        self.win.destroy()
