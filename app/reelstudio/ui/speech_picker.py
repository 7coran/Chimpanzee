"""Choosing how captions are made, in plain English, plus a simple Hugging Face sign-in."""
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from .. import envs
from ..engines.registry import GROUPS, group_of
from . import theme
from .dialogs import _center
from .tooltip import tip

# (engine, model, short name, plain-English description). Order = best first, from the
# comparison run on real clips from the channel (Dec 2026, RTX 4060 laptop).
CHOICES = [
    ("cohere2", "CohereLabs/cohere-transcribe-2.0", "Cohere Transcribe 2 — most accurate",
     "Won our test on the channel's clips: most words right and tight word timing. About 20 seconds "
     "for a 1-minute clip on an NVIDIA card (6 GB+)."),
    ("cohere2", "CohereLabs/cohere-transcribe-2.0-nano", "Cohere Transcribe 2 Nano — lighter",
     "Smaller version for graphics cards with under 6 GB, or no NVIDIA card. A little less accurate."),
]
NOT_RECOMMENDED = ""

WHO = [("pyannote", "pyannote — best at telling voices apart (recommended)",
        "The best open model for who's talking, even with people talking over each other. Uses your graphics "
        "card. Needs a free Hugging Face sign-in and its terms accepted once (Settings → Speech engines)."),
       ("sherpa", "Quick (no account needed)",
        "Fine for a streamer plus one or two friends. Runs on the processor."),
       ("none", "Off - everyone in one colour",
        "Doesn't try to tell voices apart, so it can't get it wrong. Chat read out by TTS still shows as chat.")]
TERMS_URL = "https://huggingface.co/pyannote/speaker-diarization-community-1"


def installed(eid):
    if eid in ("none", ""):
        return True
    g = group_of(eid)
    return not g or envs.is_installed(g)


class SpeechPicker(ttk.LabelFrame):
    def __init__(self, parent, app):
        super().__init__(parent, text=" Captions ", padding=10)
        self.app = app
        ttk.Label(self, text="Speech engine").grid(row=0, column=0, sticky="nw", pady=2)
        self.var = tk.StringVar()
        self.cb = ttk.Combobox(self, textvariable=self.var, state="readonly", width=46,
                               values=[c[2] for c in CHOICES])
        self.cb.grid(row=0, column=1, sticky="w", padx=8)
        self.cb.bind("<<ComboboxSelected>>", lambda e: self._pick())
        self.state_lbl = ttk.Label(self, style="Muted.TLabel")
        self.state_lbl.grid(row=0, column=2, sticky="w")
        self.inst_btn = ttk.Button(self, text="Install", command=self._install)
        self.desc = ttk.Label(self, wraplength=620, justify="left")
        self.desc.grid(row=1, column=1, columnspan=3, sticky="w", padx=8, pady=(2, 0))

        b = ttk.Frame(self)
        b.grid(row=3, column=1, columnspan=3, sticky="w", padx=8)
        ttk.Button(b, text="Other engines and how they did in our test…",
                   command=lambda: app.show_tab("engines")).pack(side="left")

        ttk.Label(self, text="Who's talking").grid(row=4, column=0, sticky="nw", pady=(10, 2))
        self.who = tk.StringVar()
        cb = ttk.Combobox(self, textvariable=self.who, state="readonly", width=46, values=[w[1] for w in WHO])
        cb.grid(row=4, column=1, sticky="w", padx=8, pady=(10, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self._pick_who())
        self.who_state = ttk.Label(self)
        self.who_state.grid(row=4, column=2, sticky="w", pady=(10, 0))
        self.who_btn = ttk.Button(self, text="Install", style="Accent.TButton", command=self._install_who)
        self.who_desc = ttk.Label(self, wraplength=620, justify="left")
        self.who_desc.grid(row=5, column=1, columnspan=3, sticky="w", padx=8, pady=(2, 0))
        hf = ttk.Frame(self)
        hf.grid(row=6, column=1, columnspan=3, sticky="w", padx=8, pady=(6, 0))
        self.hf_lbl = ttk.Label(hf)
        self.hf_lbl.pack(side="left")
        ttk.Button(hf, text="Hugging Face sign-in…", command=lambda: HFDialog(app, on_done=self.refresh)).pack(
            side="left", padx=8)
        tl = ttk.Label(hf, text="Accept pyannote's terms (once)", style="Link.TLabel", cursor="hand2")
        tl.pack(side="left", padx=(4, 0))
        tl.bind("<Button-1>", lambda e: webbrowser.open(TERMS_URL))
        lk = ttk.Label(hf, text="Which tells voices apart best? Test it", style="Link.TLabel", cursor="hand2")
        lk.pack(side="left", padx=(12, 0))
        lk.bind("<Button-1>", lambda e: app.speaker_test())
        self.refresh()

    def _current(self):
        s = self.app.settings
        eid = s.get("asr_engine") or "cohere2"
        model = (s.get("asr_model") or {}).get(eid)
        for c in CHOICES:
            if c[0] == eid and (model in (None, "", c[1])):
                return c
        return next((c for c in CHOICES if c[0] == eid), None)

    def refresh(self):
        c = self._current()
        if c:
            self.var.set(c[2])
            self.desc.configure(text=c[3])
            ok = installed(c[0])
            g = GROUPS.get(group_of(c[0]) or "", {})
            self.state_lbl.configure(text="Installed" if ok else f"Not installed ({g.get('size', '')})",
                                     style="Ok.TLabel" if ok else "Warn.TLabel")
            if ok:
                self.inst_btn.grid_forget()
            else:
                self.inst_btn.grid(row=0, column=3, sticky="w", padx=6)
        else:
            self.var.set("")
            from ..engines.registry import ENGINES
            e = ENGINES.get(self.app.settings.get("asr_engine"), {})
            self.desc.configure(text=f"Using {e.get('name', '?')} (picked under Speech engines). {e.get('tested', '')}")
        diar = self.app.settings.get("diar_engine")
        w = next((x for x in WHO if x[0] == diar), WHO[1])
        self.who.set(w[1])
        self.who_desc.configure(text=w[2])
        ok = installed(w[0])
        g = GROUPS.get((group_of(w[0]) if w[0] != "none" else "") or "", {})
        self.who_state.configure(text="Installed" if ok else f"Not installed ({g.get('size', '')})",
                                 style="Ok.TLabel" if ok else "Warn.TLabel")
        if ok:
            self.who_btn.grid_forget()
        else:
            self.who_btn.grid(row=4, column=3, sticky="w", padx=6, pady=(10, 0))
        tok = self.app.settings.api_key("huggingface")
        self.hf_lbl.configure(text="Hugging Face: signed in" if tok else "Hugging Face: not signed in "
                                   "(only needed for pyannote)", style="Ok.TLabel" if tok else "Muted.TLabel")

    def _pick(self):
        c = next(x for x in CHOICES if x[2] == self.var.get())
        s = self.app.settings
        s.set("asr_engine", c[0])
        m = dict(s.get("asr_model") or {})
        m[c[0]] = c[1]
        s.set("asr_model", m)
        self.refresh()
        try:
            self.app.engines.refresh()
        except Exception:
            pass

    def _install(self):
        c = self._current()
        if not c:
            return
        g = group_of(c[0])
        if g:
            self.app.install_group(g, then=self.refresh)
            self.state_lbl.configure(text="Installing… (see the bottom of the window)", style="Muted.TLabel")

    def _install_who(self):
        w = next((x for x in WHO if x[1] == self.who.get()), WHO[0])
        if w[0] == "pyannote" and not self.app.settings.api_key("huggingface"):
            HFDialog(self.app, on_done=self.refresh, need_pyannote=True)
        g = group_of(w[0])
        if g:
            self.app.install_group(g, then=self.refresh)
            self.who_state.configure(text="Installing… (see the bottom of the window)", style="Muted.TLabel")
            self.who_btn.grid_forget()

    def _pick_who(self):
        w = next(x for x in WHO if x[1] == self.who.get())
        self.app.settings.set("diar_engine", w[0])
        if w[0] == "pyannote" and not self.app.settings.api_key("huggingface"):
            HFDialog(self.app, on_done=self.refresh, need_pyannote=True)
        if not installed(w[0]):
            g = group_of(w[0]) if w[0] != "none" else None
            if g and messagebox.askyesno("Reel Studio", f"{w[1]} isn't installed yet ({GROUPS[g].get('size', '')})."
                                                        "\n\nInstall it now?"):
                self.app.install_group(g, then=self.refresh)
        self.refresh()


PYANNOTE = "pyannote/speaker-diarization-community-1"


class HFDialog:
    """Three steps, each with a button: make a token, paste it, accept pyannote's terms."""

    def __init__(self, app, on_done=None, need_pyannote=True):
        self.app, self.on_done = app, on_done
        w = self.win = tk.Toplevel(app.root)
        w.title("Hugging Face sign-in")
        w.transient(app.root)
        w.configure(bg=theme.current["bg"])
        f = ttk.Frame(w, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Hugging Face sign-in", style="Head.TLabel").pack(anchor="w")
        ttk.Label(f, wraplength=520, justify="left", style="Muted.TLabel",
                  text="Hugging Face is where the free speech models are kept. Only the pyannote speaker detection "
                       "needs a sign-in; every other engine works without one. It's free and takes about a minute."
                  ).pack(anchor="w", pady=(2, 10))
        s1 = ttk.Frame(f)
        s1.pack(fill="x", pady=3)
        ttk.Label(s1, text="1.", style="Bold.TLabel", width=3).pack(side="left")
        ttk.Label(s1, text="Make a free token (sign up first if you need to). Pick 'Read', any name.").pack(side="left")
        ttk.Button(s1, text="Open Hugging Face", command=lambda: webbrowser.open(
            "https://huggingface.co/settings/tokens/new?tokenType=read")).pack(side="right")
        s2 = ttk.Frame(f)
        s2.pack(fill="x", pady=3)
        ttk.Label(s2, text="2.", style="Bold.TLabel", width=3).pack(side="left")
        ttk.Label(s2, text="Paste it here:").pack(side="left")
        cur = (app.settings.get("api_keys") or {}).get("huggingface", "")
        self.tok = tk.StringVar(value=cur)
        e = ttk.Entry(s2, textvariable=self.tok, width=40, show="•")
        e.pack(side="left", padx=6)
        e.focus_set()
        ttk.Button(s2, text="Check", command=self.check).pack(side="left")
        s3 = ttk.Frame(f)
        s3.pack(fill="x", pady=3)
        ttk.Label(s3, text="3.", style="Bold.TLabel", width=3).pack(side="left")
        ttk.Label(s3, text="Open pyannote's page and click 'Agree and access repository'.").pack(side="left")
        ttk.Button(s3, text="Open pyannote", command=lambda: webbrowser.open(
            f"https://huggingface.co/{PYANNOTE}")).pack(side="right")
        self.result = ttk.Label(f, wraplength=520, justify="left")
        self.result.pack(anchor="w", pady=(10, 0))
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(12, 0))
        ttk.Button(b, text="Close", command=self.close).pack(side="right")
        ttk.Button(b, text="Save", command=self.save).pack(side="right", padx=6)
        if not cur and app.settings.api_key("huggingface"):
            self.result.configure(text="Found a Hugging Face sign-in already on this PC; it'll be used automatically. "
                                       "Press Check to test it.")
        _center(w, app.root)

    def _token(self):
        return self.tok.get().strip() or self.app.settings.api_key("huggingface")

    def check(self):
        tok = self._token()
        if not tok:
            self.result.configure(text="Paste the token first.", style="Warn.TLabel")
            return
        self.result.configure(text="Checking…", style="TLabel")

        def work():
            import requests
            msg, ok = "", False
            try:
                r = requests.get("https://huggingface.co/api/whoami-v2", headers={"Authorization": f"Bearer {tok}"},
                                 timeout=15)
                if r.status_code != 200:
                    msg = "That token didn't work. Copy it again (it starts with hf_)."
                else:
                    name = r.json().get("name", "")
                    g = requests.head(f"https://huggingface.co/{PYANNOTE}/resolve/main/config.yaml",
                                      headers={"Authorization": f"Bearer {tok}"}, timeout=15, allow_redirects=True)
                    if g.status_code == 200:
                        msg, ok = f"Signed in as {name}, and pyannote is unlocked. All set.", True
                    else:
                        msg, ok = (f"Signed in as {name}. Now do step 3: open pyannote and click 'Agree and "
                                   "access repository', then press Check again."), True
            except Exception as e:
                msg = f"Couldn't reach Hugging Face: {e}"
            self.app.jobs.call(self._checked, msg, ok)

        threading.Thread(target=work, daemon=True).start()

    def _checked(self, msg, ok):
        if self.win.winfo_exists():
            self.result.configure(text=msg, style="Ok.TLabel" if ok else "Bad.TLabel")
            if ok:
                self.save(close=False)

    def save(self, close=True):
        tok = self.tok.get().strip()
        keys = dict(self.app.settings.get("api_keys") or {})
        if tok:
            keys["huggingface"] = tok
            self.app.settings.set("api_keys", keys)
        if self.on_done:
            self.on_done()
        if close:
            self.close()

    def close(self):
        self.win.destroy()
