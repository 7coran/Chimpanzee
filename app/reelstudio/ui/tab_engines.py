"""Transcription tab: choose and install speech engines, speaker detection,
voice isolation, word re-timing, language and API keys."""
import tkinter as tk
from tkinter import messagebox, ttk

from .. import envs, transcribe
from ..engines.registry import ENGINES, GROUPS, LANGS, engines, group_of
from . import theme

TIERS = [("best", "Best in our test (used unless you pick another)"), ("tested", "Also tested - ranked best first"),
         ("cloud", "Cloud (needs an API key)")]
RANK = ["cohere2", "qwen3", "moss", "parakeet_cpu", "whisper", "parakeet"]
KEYS = [("huggingface", "Hugging Face token", "Needed for pyannote. If you already signed in with huggingface-cli, that token is used automatically"),
        ("elevenlabs", "ElevenLabs", ""), ("assemblyai", "AssemblyAI", ""), ("deepgram", "Deepgram", ""),
        ("openai", "OpenAI", ""), ("groq", "Groq", ""),
        ("gemini", "Google Gemini", "Not for captions: writes titles, post text and rates stream moments. Free key at aistudio.google.com/apikey")]


class EnginesTab:
    def __init__(self, parent, app):
        self.app = app
        self.frame = ttk.Frame(parent, padding=8)
        s = app.settings
        cols = ttk.Frame(self.frame)
        cols.pack(fill="both", expand=True)
        left = ttk.Frame(cols)
        left.pack(side="left", fill="both", expand=True)
        right = ttk.Frame(cols)
        right.pack(side="left", fill="y", padx=(12, 0))

        # ---- speech to text list
        hd = ttk.Frame(left)
        hd.pack(fill="x")
        ttk.Label(hd, text="Speech to text", style="Title.TLabel").pack(side="left")
        ttk.Button(hd, text="⬇ Install all…", command=app.install_all_engines).pack(side="right")
        ttk.Button(hd, text="▶ Try them on a clip…", style="Accent.TButton", command=app.speech_test).pack(
            side="right", padx=6)
        tw = ttk.Frame(left)
        tw.pack(fill="both", expand=True, pady=(4, 0))
        self.tree = ttk.Treeview(tw, columns=("test", "status", "words", "spk"), show="tree headings", height=12)
        self.tree.heading("#0", text="Engine")
        self.tree.column("#0", width=300)
        for c, t, w in (("test", "Our test", 380), ("status", "Status", 120), ("words", "Word timing", 95),
                        ("spk", "Speakers", 75)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._show())
        det = ttk.LabelFrame(left, text=" Details ", padding=8)
        det.pack(fill="x", pady=(8, 0))
        self.d_name = ttk.Label(det, style="Bold.TLabel")
        self.d_name.grid(row=0, column=0, columnspan=4, sticky="w")
        self.d_notes = ttk.Label(det, wraplength=640, justify="left")
        self.d_notes.grid(row=1, column=0, columnspan=4, sticky="w", pady=(2, 6))
        ttk.Label(det, text="Model").grid(row=2, column=0, sticky="w")
        self.model_var = tk.StringVar()
        self.model_cb = ttk.Combobox(det, textvariable=self.model_var, state="readonly", width=56)
        self.model_cb.grid(row=2, column=1, columnspan=3, sticky="w", padx=6)
        self.model_cb.bind("<<ComboboxSelected>>", lambda e: self._model_changed())
        self.d_extra = ttk.Label(det, style="Muted.TLabel")
        self.d_extra.grid(row=3, column=0, columnspan=4, sticky="w", pady=(6, 0))
        bb = ttk.Frame(det)
        bb.grid(row=4, column=0, columnspan=4, sticky="w", pady=(8, 0))
        self.use_btn = ttk.Button(bb, text="Use this engine", command=self._use)
        self.use_btn.pack(side="left")
        self.inst_btn = ttk.Button(bb, text="Install", command=self._install)
        self.inst_btn.pack(side="left", padx=6)
        self.rm_btn = ttk.Button(bb, text="Remove", command=self._remove)
        self.rm_btn.pack(side="left")

        # ---- other steps
        steps = ttk.LabelFrame(right, text=" Extra steps ", padding=8)
        steps.pack(fill="x")
        self.diar_var = tk.StringVar()
        self.sep_var = tk.StringVar()
        self.align_var = tk.StringVar()
        self.step_rows = {}
        r = 0
        for key, label, kind, var in (("diar_engine", "Who's speaking", "diar", self.diar_var),
                                      ("separator", "Isolate voices first", "sep", self.sep_var),
                                      ("aligner", "Re-time every word", "align", self.align_var)):
            ttk.Label(steps, text=label).grid(row=r, column=0, sticky="w", pady=3)
            opts = {"none": "Off"}
            opts.update({k: v["name"] for k, v in engines(kind).items()})
            cb = ttk.Combobox(steps, textvariable=var, values=list(opts.values()), state="readonly", width=30)
            cb.grid(row=r, column=1, sticky="w", padx=6)
            cb.bind("<<ComboboxSelected>>", lambda e, k=key, o=opts, v=var: self._step_changed(k, o, v))
            st = ttk.Label(steps, width=14)
            st.grid(row=r, column=2, sticky="w")
            btn = ttk.Button(steps, text="Install", width=8, command=lambda k=key: self._install_step(k))
            btn.grid(row=r, column=3, sticky="w")
            self.step_rows[key] = (opts, var, st, btn)
            r += 1
        self.step_note = ttk.Label(steps, style="Muted.TLabel", wraplength=480, justify="left")
        self.step_note.grid(row=r, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.pya_row = ttk.Frame(steps)
        ttk.Label(self.pya_row, text="Recommended: pyannote tells voices apart best.", style="Bold.TLabel").pack(
            side="left")
        ttk.Button(self.pya_row, text="Install pyannote", style="Accent.TButton",
                   command=lambda: app.install_pyannote(then=self.refresh)).pack(side="left", padx=8)
        self._pya_r = r + 1

        gen = ttk.LabelFrame(right, text=" Options ", padding=8)
        gen.pack(fill="x", pady=(8, 0))
        self.lang_var = tk.StringVar(value=LANGS.get(s.get("language", "auto"), "Detect automatically"))
        ttk.Label(gen, text="Language").grid(row=0, column=0, sticky="w")
        cb = ttk.Combobox(gen, textvariable=self.lang_var, values=list(LANGS.values()), state="readonly", width=24)
        cb.grid(row=0, column=1, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("language", next(
            (k for k, v in LANGS.items() if v == self.lang_var.get()), "auto")))
        ttk.Label(gen, text="People talking").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.nspk = tk.StringVar(value=str(s.get("num_speakers") or "Work it out"))
        cb = ttk.Combobox(gen, textvariable=self.nspk, values=["Work it out", "1", "2", "3", "4", "5", "6"],
                          state="readonly", width=12)
        cb.grid(row=1, column=1, sticky="w", padx=6, pady=(6, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("num_speakers", 0 if self.nspk.get().startswith("Work")
                                                         else int(self.nspk.get())))
        ttk.Label(gen, text="Names and game words").grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.vocab = tk.StringVar(value=s.get("vocabulary", ""))
        e = ttk.Entry(gen, textvariable=self.vocab, width=40)
        e.grid(row=2, column=1, sticky="w", padx=6, pady=(6, 0))
        e.bind("<FocusOut>", lambda ev: s.set("vocabulary", self.vocab.get().strip()))
        ttk.Label(gen, text="e.g. Clive, Valorant, Jett, clutch, ace — comma separated", style="Muted.TLabel"
                  ).grid(row=3, column=1, sticky="w", padx=6)
        ttk.Label(gen, text="Run on").grid(row=4, column=0, sticky="w", pady=(6, 0))
        self.dev = tk.StringVar(value={"auto": "Graphics card if possible", "cuda": "Graphics card",
                                       "cpu": "Processor (slow)"}[s.get("device", "auto")])
        cb = ttk.Combobox(gen, textvariable=self.dev, state="readonly", width=24,
                          values=["Graphics card if possible", "Graphics card", "Processor (slow)"])
        cb.grid(row=4, column=1, sticky="w", padx=6, pady=(6, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("device", {"Graphics card": "cuda",
                                                                    "Processor (slow)": "cpu"}.get(self.dev.get(), "auto")))
        self.gpu_lbl = ttk.Label(gen, style="Muted.TLabel")
        self.gpu_lbl.grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))

        keys = ttk.LabelFrame(right, text=" Keys ", padding=8)
        keys.pack(fill="x", pady=(8, 0))
        self.key_vars = {}
        for i, (k, label, hint) in enumerate(KEYS):
            ttk.Label(keys, text=label).grid(row=i, column=0, sticky="w", pady=2)
            v = tk.StringVar(value=(s.get("api_keys") or {}).get(k, ""))
            ent = ttk.Entry(keys, textvariable=v, width=36, show="•")
            ent.grid(row=i, column=1, sticky="w", padx=6)
            ent.bind("<FocusOut>", lambda ev, kk=k, vv=v: self._save_key(kk, vv.get()))
            ent.bind("<FocusIn>", lambda ev, w=ent: w.configure(show=""))
            ent.bind("<FocusOut>", lambda ev, w=ent: w.configure(show="•"), add="+")
            self.key_vars[k] = v
        ttk.Label(keys, text=KEYS[0][2], style="Muted.TLabel", wraplength=420).grid(row=len(KEYS), column=0,
                                                                                   columnspan=2, sticky="w")
        lf = ttk.LabelFrame(right, text=" Install log ", padding=4)
        lf.pack(fill="both", expand=True, pady=(8, 0))
        self.logbox = tk.Text(lf, height=6, width=60, wrap="none", font=("Consolas", 8))
        theme.style_text(self.logbox)
        self.logbox.pack(fill="both", expand=True)
        self.selected = s.get("asr_engine") or "cohere2"
        self.refresh()
        self.app.root.after(1500, self._gpu)

    def _gpu(self):
        import threading

        def work():
            name = transcribe.check_gpu()
            self.app.jobs.call(lambda: self.gpu_lbl.configure(
                text=f"GPU: {name}" if name else "No NVIDIA GPU detected — engines will use the processor."))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------ list
    def _status(self, eid):
        e = ENGINES[eid]
        if e.get("tier") == "cloud":
            return "Ready" if self.app.settings.api_key(e["key"]) else "Needs API key"
        g = e.get("group")
        if any(j.title.endswith(GROUPS[g]["label"]) for j in self.app.jobs.active(lane="install")):
            return "Installing…"
        return "Installed" if envs.is_installed(g) else "Not installed"

    def refresh(self):
        try:
            from ..engines.registry import group_of as _g
            if envs.is_installed(_g("pyannote")):
                self.pya_row.grid_forget()
            else:
                self.pya_row.grid(row=self._pya_r, column=0, columnspan=4, sticky="w", pady=(8, 0))
        except Exception:
            pass
        s = self.app.settings
        cur = s.get("asr_engine")
        sel = self.selected
        self.tree.delete(*self.tree.get_children())
        for tier, label in TIERS:
            node = self.tree.insert("", "end", iid="tier-" + tier, text=label, open=True)
            for eid, e in sorted(engines("asr").items(), key=lambda kv: RANK.index(kv[0]) if kv[0] in RANK else 99):
                if e.get("tier") != tier:
                    continue
                name = ("✓ " if eid == cur else "    ") + e["name"]
                words = {"native": "Built in", "aligner": "Aligner", "segments": "Lines only",
                         "mixed": "Depends"}.get(e.get("words"), "")
                self.tree.insert(node, "end", iid=eid, text=name,
                                 values=((e.get("tested") or "").split(":")[0], self._status(eid), words,
                                         "Yes" if e.get("speakers") else "—"))
        if self.tree.exists(sel):
            self.tree.selection_set(sel)
            self.tree.see(sel)
        for key, (opts, var, st, btn) in self.step_rows.items():
            val = s.get(key, "none")
            var.set(opts.get(val, "Off"))
            g = group_of(val) if val != "none" else None
            if not g:
                st.configure(text="", style="TLabel")
                btn.grid_remove()
            elif envs.is_installed(g):
                st.configure(text="Installed", style="Ok.TLabel")
                btn.grid_remove()
            else:
                st.configure(text="Not installed", style="Warn.TLabel")
                btn.grid()
        diar = s.get("diar_engine", "none")
        note = ENGINES.get(diar, {}).get("notes", "") if diar != "none" else \
            "Speaker detection is off: everyone gets the same caption colour."
        e = ENGINES.get(cur, {})
        if e.get("speakers"):
            note = f"{e.get('name')} detects speakers itself, so the 'Who's speaking' step is skipped."
        if e.get("words") == "segments" and s.get("aligner") == "none":
            note += "\nTip: this engine only times whole lines — turn on 'Re-time every word' for tight highlights."
        self.step_note.configure(text=note)
        self._show()

    def _show(self):
        sel = self.tree.selection()
        if not sel or sel[0].startswith("tier-"):
            return
        eid = self.selected = sel[0]
        e = ENGINES[eid]
        s = self.app.settings
        self.d_name.configure(text=e["name"])
        self.d_notes.configure(text=(f"Our test: {e['tested']}\n\n" if e.get("tested") else "") + e.get("notes", ""))
        models = e.get("models") or {}
        self.model_cb.configure(values=list(models.values()))
        chosen = (s.get("asr_model") or {}).get(eid) or e.get("default_model")
        self.model_var.set(models.get(chosen, ""))
        extra = []
        if e.get("gpu"):
            extra.append(f"GPU memory: {e['gpu']}")
        if e.get("group"):
            extra.append(f"Download: {GROUPS[e['group']].get('size', '')}")
        if e.get("needs_hf"):
            extra.append("Needs your Hugging Face token (Keys)")
        if e.get("langs"):
            extra.append("Languages: " + ", ".join(e["langs"]))
        self.d_extra.configure(text="   ·   ".join(extra))
        local = bool(e.get("group"))
        installed = local and envs.is_installed(e["group"])
        self.use_btn.configure(state="disabled" if s.get("asr_engine") == eid else "normal",
                               text="In use" if s.get("asr_engine") == eid else "Use this engine")
        if local:
            self.inst_btn.pack(side="left", padx=6)
            self.rm_btn.pack(side="left")
            self.inst_btn.configure(text="Reinstall" if installed else "Install")
            self.rm_btn.configure(state="normal" if installed else "disabled")
        else:
            self.inst_btn.pack_forget()
            self.rm_btn.pack_forget()

    def _model_changed(self):
        e = ENGINES[self.selected]
        label = self.model_var.get()
        for k, v in (e.get("models") or {}).items():
            if v == label:
                m = dict(self.app.settings.get("asr_model") or {})
                m[self.selected] = k
                self.app.settings.set("asr_model", m)

    def _use(self):
        e = ENGINES[self.selected]
        self.app.settings.set("asr_engine", self.selected)
        if e.get("tier") == "cloud" and not self.app.settings.api_key(e["key"]):
            messagebox.showinfo("Chimpanzee", f"Paste your {e['name']} API key in the Keys box on the right.")
        elif e.get("group") and not envs.is_installed(e["group"]):
            if messagebox.askyesno("Chimpanzee", f"Install {e['name']} now? ({GROUPS[e['group']].get('size')})"):
                self.app.install_group(e["group"])
        self.refresh()

    def _install(self):
        g = ENGINES[self.selected].get("group")
        if g:
            self.app.install_group(g)
            self.refresh()

    def _remove(self):
        g = ENGINES[self.selected].get("group")
        users = [v["name"] for v in ENGINES.values() if v.get("group") == g]
        if g and messagebox.askyesno("Chimpanzee", f"Remove {GROUPS[g]['label']}?\n\nThis also removes: "
                                                    f"{', '.join(users)}. Downloaded models are kept."):
            envs.remove(g)
            self.refresh()

    def _step_changed(self, key, opts, var):
        val = next((k for k, v in opts.items() if v == var.get()), "none")
        self.app.settings.set(key, val)
        g = group_of(val) if val != "none" else None
        if g and not envs.is_installed(g):
            if messagebox.askyesno("Chimpanzee", f"Install {ENGINES[val]['name']} now? ({GROUPS[g].get('size')})"):
                self.app.install_group(g)
        self.refresh()

    def _install_step(self, key):
        val = self.app.settings.get(key)
        g = group_of(val)
        if g:
            self.app.install_group(g)
            self.refresh()

    def _save_key(self, name, value):
        keys = dict(self.app.settings.get("api_keys") or {})
        keys[name] = value.strip()
        self.app.settings.set("api_keys", keys)
        self.refresh()

    def log(self, line):
        self.logbox.insert("end", line + "\n")
        self.logbox.see("end")
        if int(self.logbox.index("end-1c").split(".")[0]) > 600:
            self.logbox.delete("1.0", "200.0")
