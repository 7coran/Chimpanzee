"""Accounts tab: social accounts (any number per platform) and posting defaults."""
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from ..upload import browser as ub
from .dialogs import AddAccountDialog, ask_text


class AccountsTab:
    def __init__(self, parent, app):
        self.app = app
        self.frame = ttk.Frame(parent, padding=8)
        bar = ttk.Frame(self.frame)
        bar.pack(fill="x")
        ttk.Button(bar, text="Add account…", command=lambda: AddAccountDialog(app)).pack(side="left")
        ttk.Button(bar, text="Sign in again", command=self.sign_in).pack(side="left", padx=6)
        ttk.Button(bar, text="Open its browser", command=self.open_browser).pack(side="left")
        ttk.Button(bar, text="Check sign-in", command=self.check).pack(side="left", padx=6)
        ttk.Button(bar, text="Rename", command=self.rename).pack(side="left")
        ttk.Button(bar, text="Preset…", command=self.pick_preset).pack(side="left", padx=6)
        ttk.Button(bar, text="Remove", command=self.remove).pack(side="right")
        wrap = ttk.Frame(self.frame)
        wrap.pack(fill="both", expand=True, pady=8)
        self.tree = ttk.Treeview(wrap, columns=("platform", "status", "last", "preset", "sticky"),
                                 show="tree headings", height=8)
        self.tree.heading("#0", text="Account")
        self.tree.column("#0", width=200)
        for c, t, w in (("platform", "Platform", 120), ("status", "Status", 100), ("last", "Last posted", 120),
                        ("preset", "Preset", 190), ("sticky", "What it does", 380)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.pick_preset())
        self.tree.bind("<Button-3>", self._menu)

        opts = ttk.LabelFrame(self.frame, text=" Posting ", padding=8)
        opts.pack(fill="x")
        s = app.settings
        self.review = tk.BooleanVar(value=bool(s.get("review_before_post", True)))
        ttk.Checkbutton(opts, text="Let me check each post before it goes live (fill everything in, I click Post)",
                        variable=self.review, command=lambda: s.set("review_before_post", self.review.get())
                        ).grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(opts, text="YouTube visibility").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.vis = tk.StringVar(value=s.get("yt_visibility", "public").title())
        cb = ttk.Combobox(opts, textvariable=self.vis, values=["Public", "Unlisted", "Private"], state="readonly",
                          width=12)
        cb.grid(row=1, column=1, sticky="w", padx=6, pady=(6, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("yt_visibility", self.vis.get().lower()))
        ttk.Label(opts, text="Default caption").grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.cap = tk.StringVar(value=s.get("default_caption", ""))
        e = ttk.Entry(opts, textvariable=self.cap, width=70)
        e.grid(row=2, column=1, columnspan=2, sticky="w", padx=6, pady=(6, 0))
        e.bind("<FocusOut>", lambda ev: s.set("default_caption", self.cap.get().strip()))
        ttk.Label(opts, text="Default hashtags").grid(row=3, column=0, sticky="w", pady=(6, 0))
        self.tags = tk.StringVar(value=s.get("default_hashtags", ""))
        e = ttk.Entry(opts, textvariable=self.tags, width=70)
        e.grid(row=3, column=1, columnspan=2, sticky="w", padx=6, pady=(6, 0))
        e.bind("<FocusOut>", lambda ev: s.set("default_hashtags", self.tags.get().strip()))
        ttk.Label(opts, text="Browser").grid(row=4, column=0, sticky="w", pady=(6, 0))
        self.br = tk.StringVar(value={"auto": "Edge (or Chrome)", "edge": "Microsoft Edge",
                                      "chrome": "Google Chrome"}.get(s.get("browser", "auto"), "Edge (or Chrome)"))
        cb = ttk.Combobox(opts, textvariable=self.br, values=["Edge (or Chrome)", "Microsoft Edge", "Google Chrome"],
                          state="readonly", width=18)
        cb.grid(row=4, column=1, sticky="w", padx=6, pady=(6, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("browser", {"Microsoft Edge": "edge", "Google Chrome": "chrome"}
                                                         .get(self.br.get(), "auto")))
        ttk.Label(self.frame, style="Muted.TLabel", wraplength=1000, justify="left",
                  text="Each account has its own private browser profile, so you can add several accounts per "
                       "platform and stay signed in to all of them. Reel Studio posts through the normal upload "
                       "pages, the same way you would. Sites sometimes change their pages; if a step fails, the "
                       "browser is left open so you can finish by hand, and a screenshot goes in the logs folder."
                  ).pack(anchor="w", pady=(8, 0))
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for a in self.app.accounts:
            st = "Signed in" if a.get("signed_in") else "Needs sign-in"
            from .. import presets, sticky
            self.tree.insert("", "end", iid=a["id"], text=a["label"],
                             values=(ub.PLATFORMS[a["platform"]]["name"], st, a.get("last_post") or "—",
                                     presets.label(presets.get(a.get("preset"))) if a.get("preset") else "None",
                                     sticky.summary(a, self.app.styles)))

    def _sel(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Reel Studio", "Select an account first.")
            return None
        return next((a for a in self.app.accounts if a["id"] == sel[0]), None)

    def sign_in(self):
        a = self._sel()
        if a:
            d = AddAccountDialog(self.app, a["platform"], account=a)
            d.open()

    def sticky(self):
        a = self._sel()
        if a:
            from .sticky_dialog import StickyDialog
            StickyDialog(self.app, a, on_save=lambda: (self.refresh(), self.app.ab_tab.acc_panel.refresh()))

    def pick_preset(self, account=None, event=None):
        a = account or self._sel()
        if not a:
            return
        from .. import presets
        m = tk.Menu(self.app.root, tearoff=0)
        var = tk.StringVar(value=a.get("preset") or "")
        for p in presets.load():
            m.add_radiobutton(label=presets.label(p), value=p["letter"], variable=var,
                              command=lambda l=p["letter"]: self.app.set_preset(a, l))
        m.add_radiobutton(label="No preset (use each clip's own settings)", value="", variable=var,
                          command=lambda: self.app.set_preset(a, ""))
        m.add_separator()
        m.add_command(label="Edit presets…", command=lambda: self.app.show_tab("presets"))
        x, y = (event.x_root, event.y_root) if event else (self.app.root.winfo_pointerx(),
                                                          self.app.root.winfo_pointery())
        m.tk_popup(x, y)

    def _menu(self, event):
        row = self.tree.identify_row(event.y)
        if not row:
            return
        self.tree.selection_set(row)
        a = next((x for x in self.app.accounts if x["id"] == row), None)
        if not a:
            return
        m = tk.Menu(self.app.root, tearoff=0)
        m.add_command(label="Choose preset…", command=lambda: self.pick_preset(a, event))
        m.add_command(label="Sign in again", command=self.sign_in)
        m.add_command(label="Open its browser", command=self.open_browser)
        m.add_command(label="Check sign-in", command=self.check)
        m.add_command(label="Rename", command=self.rename)
        m.add_separator()
        m.add_command(label="Remove", command=self.remove)
        m.tk_popup(event.x_root, event.y_root)

    def open_browser(self):
        a = self._sel()
        if not a:
            return
        try:
            ub.BrowserSession(a, self.app.settings.get("browser", "auto")).start(ub.PLATFORMS[a["platform"]]["home"])
        except Exception as e:
            messagebox.showerror("Reel Studio", str(e))

    def check(self):
        a = self._sel()
        if not a:
            return
        self.tree.set(a["id"], "status", "Checking…")

        def work():
            try:
                ok = ub.check_signed_in(a, self.app.settings.get("browser", "auto"))
                err = None
            except Exception as e:
                ok, err = False, e
            self.app.jobs.call(done, ok, err)

        def done(ok, err):
            a["signed_in"] = bool(ok)
            a["last_check"] = time.time()
            ub.save_accounts(self.app.accounts)
            self.refresh()
            if err:
                messagebox.showerror("Reel Studio", f"Couldn't check: {err}")

        threading.Thread(target=work, daemon=True).start()

    def rename(self):
        a = self._sel()
        if a:
            new = ask_text(self.app.root, "Rename", "Name for this account:", a["label"])
            if new:
                a["label"] = new.splitlines()[0][:60]
                ub.save_accounts(self.app.accounts)
                self.refresh()
                self.app.accounts_changed()

    def remove(self):
        a = self._sel()
        if a and messagebox.askyesno("Reel Studio", f"Remove '{a['label']}'?\n\nThis deletes its saved browser "
                                                    "profile here (you'll be signed out in Reel Studio only)."):
            ub.BrowserSession(a).close()
            ub.delete_profile(a)
            self.app.accounts.remove(a)
            ub.save_accounts(self.app.accounts)
            self.refresh()
            self.app.accounts_changed()
