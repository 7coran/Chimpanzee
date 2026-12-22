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
        look = ttk.Frame(self.frame)
        look.pack(fill="x", pady=(0, 8))
        ttk.Label(look, text="New reels look like").pack(side="left")
        from .. import presets
        self.look = tk.StringVar()
        self.look_cb = ttk.Combobox(look, textvariable=self.look, state="readonly", width=34)
        self.look_cb.pack(side="left", padx=6)
        self.look_cb.bind("<<ComboboxSelected>>", lambda e: self._look_changed())
        lk = ttk.Label(look, text="Compare every look on a clip", style="Link.TLabel", cursor="hand2")
        lk.pack(side="left", padx=(8, 0))
        lk.bind("<Button-1>", lambda e: app.compare_looks())
        ttk.Label(look, style="Muted.TLabel", text="· accounts with their own preset (below) use that instead"
                  ).pack(side="left", padx=8)
        bar = ttk.Frame(self.frame)
        bar.pack(fill="x")
        ttk.Button(bar, text="Add account…", command=lambda: AddAccountDialog(app)).pack(side="left")
        ttk.Button(bar, text="Change its look…", command=self.pick_preset).pack(side="left", padx=6)
        mb = ttk.Menubutton(bar, text="Account ▾")
        m = tk.Menu(mb, tearoff=0)
        m.add_command(label="Sign in again", command=self.sign_in)
        m.add_command(label="Check it's still signed in", command=self.check)
        m.add_command(label="Open its browser", command=self.open_browser)
        m.add_separator()
        m.add_command(label="Rename…", command=self.rename)
        m.add_command(label="Remove…", command=self.remove)
        mb["menu"] = m
        mb.pack(side="left")
        lk = ttk.Label(bar, text="what each look does", style="Link.TLabel", cursor="hand2")
        lk.pack(side="left", padx=(6, 0))
        lk.bind("<Button-1>", lambda e: app.show_tab("presets"))
        wrap = ttk.Frame(self.frame)
        wrap.pack(fill="both", expand=True, pady=6)
        self.tree = ttk.Treeview(wrap, columns=("platform", "status", "last", "preset", "sticky"),
                                 show="tree headings", height=4)
        self.tree.heading("#0", text="Post here · Account")
        self.tree.column("#0", width=230)
        for c, t, w in (("platform", "Platform", 120), ("status", "Status", 100), ("last", "Last posted", 120),
                        ("preset", "Preset", 190), ("sticky", "What it does", 380)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self._double)
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<space>", lambda e: self._toggle(self.tree.focus()))
        self.tree.bind("<Button-3>", self._menu)
        self.empty = ttk.Label(wrap, style="Muted.TLabel",
                               text="No accounts yet. Click Add account… and sign in to YouTube, TikTok, Instagram "
                                    "or Facebook normally.")
        self.ticked = app.settings.get("home_accounts")   # None = every account

        opts = ttk.Frame(self.frame)
        opts.pack(fill="x", side="bottom", before=wrap, pady=(4, 0))   # stays visible when space is short
        s = app.settings
        from .tab_home import GAPS
        ttk.Label(opts, text="New reels go up").grid(row=0, column=0, sticky="w")
        self.gap = tk.StringVar(value=next((n for n, g in GAPS if g == int(s.get("home_gap") or 0)), GAPS[0][0]))
        cb = ttk.Combobox(opts, textvariable=self.gap, state="readonly", width=20, values=[n for n, _ in GAPS])
        cb.grid(row=0, column=1, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("home_gap", dict(GAPS)[self.gap.get()]))
        self.review = tk.BooleanVar(value=bool(s.get("home_review") or s.get("review_before_post")))
        ttk.Checkbutton(opts, text="Let me check each post first", variable=self.review,
                        command=self._review_changed).grid(row=0, column=6, sticky="w", padx=(18, 0))
        ttk.Label(opts, text="YouTube").grid(row=0, column=2, sticky="w", padx=(18, 0))
        self.vis = tk.StringVar(value=s.get("yt_visibility", "public").title())
        cb = ttk.Combobox(opts, textvariable=self.vis, values=["Public", "Unlisted", "Private"], state="readonly",
                          width=12)
        cb.grid(row=0, column=3, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("yt_visibility", self.vis.get().lower()))
        ttk.Label(opts, text="Caption").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.cap = tk.StringVar(value=s.get("default_caption", ""))
        e = ttk.Entry(opts, textvariable=self.cap)
        e.grid(row=1, column=1, columnspan=3, sticky="ew", padx=6, pady=(6, 0))
        e.bind("<FocusOut>", lambda ev: s.set("default_caption", self.cap.get().strip()))
        ttk.Label(opts, text="Hashtags").grid(row=1, column=4, sticky="w", padx=(18, 0), pady=(6, 0))
        self.tags = tk.StringVar(value=s.get("default_hashtags", ""))
        e = ttk.Entry(opts, textvariable=self.tags)
        e.grid(row=1, column=5, columnspan=2, sticky="ew", padx=6, pady=(6, 0))
        opts.columnconfigure(1, weight=1)
        opts.columnconfigure(5, weight=1)
        e.bind("<FocusOut>", lambda ev: s.set("default_hashtags", self.tags.get().strip()))
        ttk.Label(opts, text="Browser").grid(row=0, column=4, sticky="w", padx=(18, 0))
        self.br = tk.StringVar(value={"auto": "Edge (or Chrome)", "edge": "Microsoft Edge",
                                      "chrome": "Google Chrome"}.get(s.get("browser", "auto"), "Edge (or Chrome)"))
        cb = ttk.Combobox(opts, textvariable=self.br, values=["Edge (or Chrome)", "Microsoft Edge", "Google Chrome"],
                          state="readonly", width=18)
        cb.grid(row=0, column=5, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("browser", {"Microsoft Edge": "edge", "Google Chrome": "chrome"}
                                                         .get(self.br.get(), "auto")))
        from .tooltip import tip
        tip(e, "Used when a clip's own post text is empty (Editor → Post text).")
        tip(self.tree, "Each account has its own private browser profile, so you can add several per site and stay "
                       "signed in to all of them. Posting goes through the normal upload pages. If a step fails, "
                       "the browser is left open so you can finish by hand.")
        self.refresh()

    def _look_changed(self):
        from .. import presets
        lab = self.look.get()
        letter = next((p["letter"] for p in presets.load() if presets.label(p) == lab), "")
        self.app.settings.set("default_preset", letter)

    def _fill_looks(self):
        from .. import presets
        items = presets.load()
        self.look_cb.configure(values=[presets.label(p) for p in items])
        cur = presets.get(self.app.settings.get("default_preset") or "", items)
        self.look.set(presets.label(cur) if cur else "")

    def _review_changed(self):
        v = bool(self.review.get())
        self.app.settings.set("home_review", v)
        self.app.settings.set("review_before_post", v)

    def ticked_ids(self):
        ids = [a["id"] for a in self.app.accounts]
        return ids if self.ticked is None else [i for i in ids if i in self.ticked]

    def _toggle(self, iid):
        if not iid:
            return
        cur = set(self.ticked_ids()) ^ {iid}
        self.ticked = [a["id"] for a in self.app.accounts if a["id"] in cur]
        self.app.settings.set("home_accounts", self.ticked)
        self.refresh()
        self.tree.selection_set(iid)

    def _click(self, e):
        row = self.tree.identify_row(e.y)
        if row and self.tree.identify_column(e.x) == "#0" and e.x < 44:
            self._toggle(row)
            return "break"

    def _double(self, e):
        row = self.tree.identify_row(e.y)
        if row and self.tree.identify_column(e.x) == "#0":
            self._toggle(row)
        elif row:
            self.pick_preset(event=e)
        return "break"

    def refresh(self):
        self._fill_looks()
        self.tree.delete(*self.tree.get_children())
        on = set(self.ticked_ids())
        if self.app.accounts:
            self.empty.pack_forget()
        elif not self.empty.winfo_ismapped():
            self.empty.pack(anchor="w", before=self.tree, pady=(0, 6))
        for a in self.app.accounts:
            st = "Signed in" if a.get("signed_in") else "Needs sign-in"
            from .. import presets, sticky
            self.tree.insert("", "end", iid=a["id"], text=f"{'☑' if a['id'] in on else '☐'}  {a['label']}",
                             values=(ub.PLATFORMS[a["platform"]]["name"], st, a.get("last_post") or "—",
                                     presets.label(presets.get(a.get("preset"))) if a.get("preset") else "None",
                                     sticky.summary(a, self.app.styles)))

    def _sel(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Chimpanzee", "Select an account first.")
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
            messagebox.showerror("Chimpanzee", str(e))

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
            if err is None:          # couldn't look? then leave what's known as it is
                a["signed_in"] = bool(ok)
                a["last_check"] = time.time()
                ub.save_accounts(self.app.accounts)
            self.refresh()
            if err:
                messagebox.showerror("Chimpanzee", f"Couldn't check: {err}")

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
        if a and messagebox.askyesno("Chimpanzee", f"Remove '{a['label']}'?\n\nThis deletes its saved browser "
                                                    "profile here (you'll be signed out in Chimpanzee only)."):
            if ub.in_use(a["id"]):
                messagebox.showinfo("Chimpanzee", "Chimpanzee is using this account's browser right now. "
                                                  "Try again when it's done.")
                return
            ub.BrowserSession(a).close()
            ub.delete_profile(a)
            self.app.accounts.remove(a)
            ub.save_accounts(self.app.accounts)
            self.refresh()
            self.app.accounts_changed()
