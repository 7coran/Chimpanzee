"""Settings in the new window: speech engines (captions, who's talking, extra steps, options, keys),
Hugging Face sign-in, and upkeep (FFmpeg, folders, logs, backups, the imported-clips memory)."""
import threading

from .. import envs, paths

ENGINE_LOG = []
HF = {"msg": "", "ok": None}


def hook_engine_log(app, bridge):
    eng = getattr(app, "engines", None)
    if not eng or getattr(eng, "_web_hooked", False):
        return
    eng._web_hooked = True
    orig = eng.log

    def log(line):
        orig(line)
        ENGINE_LOG.append(line)
        del ENGINE_LOG[:-300]
        bridge.bump()
    eng.log = log


def engines_state(app):
    from ..engines.registry import ENGINES, GROUPS, LANGS, engines, group_of
    from ..ui.speech_picker import CHOICES, WHO, installed
    from ..ui.tab_engines import KEYS, RANK, TIERS
    s = app.settings
    cur = s.get("asr_engine") or "cohere2"
    model = (s.get("asr_model") or {}).get(cur)
    installing = {j.title for j in app.jobs.active(lane="install")}

    def status(eid):
        e = ENGINES[eid]
        if e.get("tier") == "cloud":
            return "Ready" if s.api_key(e["key"]) else "Needs API key"
        g = e.get("group")
        if any(t.endswith(GROUPS[g]["label"]) for t in installing):
            return "Installing…"
        return "Installed" if envs.is_installed(g) else "Not installed"
    mine = [c for c in CHOICES if c[0] == cur]
    pick = next((c for c in mine if c[1] == model), mine[0] if mine else None)   # no model chosen = the engine's first one
    simple = [{"key": f"{c[0]}|{c[1]}", "name": c[2], "desc": c[3], "on": c is pick,
               "installed": installed(c[0]), "size": GROUPS.get(group_of(c[0]) or "", {}).get("size", "")} for c in CHOICES]
    diar = s.get("diar_engine") or "none"
    who = [{"key": w[0], "name": w[1], "desc": w[2], "on": w[0] == diar, "installed": installed(w[0]),
            "size": GROUPS.get((group_of(w[0]) if w[0] != "none" else "") or "", {}).get("size", "")} for w in WHO]
    tiers = []
    for tier, label in TIERS:
        rows = []
        for eid, e in sorted(engines("asr").items(), key=lambda kv: RANK.index(kv[0]) if kv[0] in RANK else 99):
            if e.get("tier") != tier:
                continue
            models = e.get("models") or {}
            rows.append({"id": eid, "name": e["name"], "in_use": eid == cur, "status": status(eid),
                         "tested": e.get("tested") or "", "notes": e.get("notes", ""),
                         "words": {"native": "Built in", "aligner": "Aligner", "segments": "Lines only",
                                   "mixed": "Depends"}.get(e.get("words"), ""), "speakers": bool(e.get("speakers")),
                         "models": [[k, v] for k, v in models.items()],
                         "model": (s.get("asr_model") or {}).get(eid) or e.get("default_model"),
                         "gpu": e.get("gpu") or "", "size": GROUPS[e["group"]].get("size", "") if e.get("group") else "",
                         "needs_hf": bool(e.get("needs_hf")), "langs": e.get("langs") or [], "local": bool(e.get("group")),
                         "installed": bool(e.get("group")) and envs.is_installed(e["group"])})
        tiers.append({"label": label, "rows": rows})
    steps = []
    for key, label, kind in (("diar_engine", "Who's speaking", "diar"), ("separator", "Isolate voices first", "sep"),
                             ("aligner", "Re-time every word", "align")):
        val = s.get(key, "none") or "none"
        g = group_of(val) if val != "none" else None
        steps.append({"key": key, "label": label, "value": val,
                      "options": [["none", "Off"]] + [[k, v["name"]] for k, v in engines(kind).items()],
                      "state": "" if not g else "Installed" if envs.is_installed(g) else "Not installed"})
    e = ENGINES.get(cur, {})
    note = ENGINES.get(diar, {}).get("notes", "") if diar != "none" else \
        "Speaker detection is off: everyone gets the same caption colour."
    if e.get("speakers"):
        note = f"{e.get('name')} detects speakers itself, so the 'Who's speaking' step is skipped."
    if e.get("words") == "segments" and s.get("aligner") == "none":
        note += " Tip: this engine only times whole lines - turn on 'Re-time every word' for tight highlights."
    keys = dict(s.get("api_keys") or {})
    return {"simple": simple, "who": who, "tiers": tiers, "steps": steps, "step_note": note,
            "langs": [[k, v] for k, v in LANGS.items()], "language": s.get("language", "auto"),
            "num_speakers": int(s.get("num_speakers") or 0), "vocabulary": s.get("vocabulary", ""),
            "device": s.get("device", "auto"), "gpu": GPU.get("name"),
            "keys": [{"key": k, "label": lab, "hint": hint, "set": bool(keys.get(k))} for k, lab, hint in KEYS],
            "hf": bool(s.api_key("huggingface")), "hf_msg": HF["msg"], "hf_ok": HF["ok"],
            "pyannote": envs.is_installed(group_of("pyannote")), "log": ENGINE_LOG[-80:], "key": _key(app)}


def _key(app):
    try:
        from . import key_web
        return key_web.info(app)
    except Exception as e:
        return {"error": str(e)}


GPU = {}


def _gpu(bridge):
    from .. import transcribe
    try:
        GPU["name"] = transcribe.check_gpu() or ""
    except Exception:
        GPU["name"] = ""
    bridge.bump()


def engines_action(app, bridge, name, a):
    from ..engines.registry import ENGINES, engines, group_of
    from ..ui.tab_engines import KEYS
    s = app.settings

    def known(eid, kind, *also):
        if eid not in also and eid not in engines(kind):
            raise ValueError("no engine called that")
        return eid
    if name == "eng.simple":
        eid, _, model = a["key"].partition("|")
        known(eid, "asr")
        s.set("asr_engine", eid)
        m = dict(s.get("asr_model") or {})
        m[eid] = model
        s.set("asr_model", m)
    elif name == "eng.who":
        s.set("diar_engine", known(a["key"], "diar", "none"))
    elif name == "eng.use":
        s.set("asr_engine", known(a["id"], "asr"))
    elif name == "eng.model":
        m = dict(s.get("asr_model") or {})
        m[known(a["id"], "asr")] = a["model"]
        s.set("asr_model", m)
    elif name == "eng.install":
        g = a.get("group") or (group_of(a["id"]) if a.get("id") not in (None, "none") else None)
        if g:
            app.install_group(g)
    elif name == "eng.remove":
        if a["id"] not in ENGINES:
            raise ValueError("no engine called that")
        g = ENGINES[a["id"]].get("group")
        if g:
            envs.remove(g)
    elif name == "eng.step":
        kinds = {"diar_engine": "diar", "separator": "sep", "aligner": "align"}
        if a["key"] not in kinds:
            raise ValueError("not an engine step")
        s.set(a["key"], known(a["value"], kinds[a["key"]], "none"))
    elif name == "eng.install_all":
        app.install_all_engines()
    elif name == "eng.opt":
        k, v = a["key"], a["value"]
        if k not in ("language", "num_speakers", "vocabulary", "device"):
            raise ValueError("not an engine option")
        if k == "num_speakers":
            try:
                v = max(0, min(20, int(v)))
            except (TypeError, ValueError):
                raise ValueError("That needs a number")
        s.set(k, v if k == "num_speakers" else (v.strip() if isinstance(v, str) else v))
    elif name == "eng.key":
        keys = dict(s.get("api_keys") or {})
        if a["key"] not in [k for k, *_ in KEYS]:
            raise ValueError("not a key this app uses")
        keys[a["key"]] = (a.get("value") or "").strip()
        s.set("api_keys", keys)
    elif name == "eng.hf_check":
        tok = (a.get("token") or "").strip() or s.api_key("huggingface")
        if not tok:
            raise ValueError("Paste the token first")
        HF.update(msg="Checking…", ok=None)

        def work():
            import requests
            from ..ui.speech_picker import PYANNOTE
            msg, ok = "", False
            try:
                r = requests.get("https://huggingface.co/api/whoami-v2", headers={"Authorization": f"Bearer {tok}"},
                                 timeout=15)
                if r.status_code != 200:
                    msg = "That token didn't work. Copy it again (it starts with hf_)."
                else:
                    nm = r.json().get("name", "")
                    g = requests.head(f"https://huggingface.co/{PYANNOTE}/resolve/main/config.yaml",
                                      headers={"Authorization": f"Bearer {tok}"}, timeout=15, allow_redirects=True)
                    ok = True
                    msg = (f"Signed in as {nm}, and pyannote is unlocked. All set." if g.status_code == 200 else
                           f"Signed in as {nm}. Now do step 3: open pyannote and click 'Agree and access repository', "
                           "then press Check again.")
                    if a.get("token"):
                        def save():
                            keys = dict(s.get("api_keys") or {})
                            keys["huggingface"] = a["token"].strip()
                            s.set("api_keys", keys)
                        app.jobs.call(save)
            except Exception as e:
                msg = f"Couldn't reach Hugging Face: {e}"
            HF.update(msg=msg, ok=ok)
            bridge.bump()
        threading.Thread(target=work, daemon=True).start()
    elif name == "eng.gpu":
        threading.Thread(target=_gpu, args=(bridge,), daemon=True).start()
    else:
        raise ValueError(f"unknown action {name}")
    try:
        app.engines.refresh()
    except Exception:
        pass
    return engines_state(app)


# ------------------------------------------------------------------------------------------- upkeep
def upkeep_state(app):
    from .. import ffmpeg_tools, importer
    try:
        ff = ffmpeg_tools.ffmpeg()
    except Exception:
        ff = ""
    return {"ffmpeg": str(ff or ""), "ff": _ff_info(str(ff or "")), "imported": len(importer.load_imported()),
            "folders": {"Videos (reels)": str(app.settings.get("output_dir") or ""), "Settings": str(paths.CONFIG_DIR),
                        "Engines and models": str(paths.LOCAL_DIR), "Logs": str(paths.LOG_DIR)}}


FF_INFO = {}


def _ff_info(ff):
    """Version, where it came from, and whether NVIDIA encoding and HEVC clips work (asked once per FFmpeg)."""
    if not ff:
        return {}
    if ff in FF_INFO:
        return FF_INFO[ff]
    import re
    import subprocess
    from .. import ffmpeg_tools
    out = {}
    try:
        v = subprocess.run([ff, "-hide_banner", "-version"], capture_output=True, text=True, timeout=10,
                           creationflags=0x08000000 if paths.IS_WINDOWS else 0).stdout
        first = v.splitlines()[0] if v else ""
        m = re.search(r"version\s+(\S+)", first)
        out["version"] = m.group(1) if m else first[:40]
        m = re.search(r"(20\d\d)-?(\d\d)-?(\d\d)", out["version"])
        if m:
            out["date"] = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        d = subprocess.run([ff, "-hide_banner", "-decoders"], capture_output=True, text=True, timeout=10,
                           creationflags=0x08000000 if paths.IS_WINDOWS else 0).stdout
        out["hevc"] = " hevc " in d
    except Exception:
        pass
    low = ff.lower()
    out["source"] = ("Chimpanzee's own copy" if str(ffmpeg_tools.FFMPEG_DIR).lower() in low else
                     "Chocolatey (installed on this PC)" if "chocolatey" in low else "Installed on this PC") + f" - {ff}"
    try:
        out["nvenc"] = ffmpeg_tools.encoder_works("h264_nvenc")
    except Exception:
        out["nvenc"] = False
    FF_INFO[ff] = out
    return out


def upkeep_action(app, name, a):
    from ..util import open_path
    if name == "up.ffmpeg":
        FF_INFO.clear()
        app.download_ffmpeg()
    elif name == "up.forget":
        from .. import importer
        importer.forget_imported(list(importer.load_imported()))
    elif name == "up.folder":
        open_path(a["path"])
    elif name == "up.help":
        app._help()
    elif name == "up.output":
        from .server import popup
        from tkinter import filedialog
        d = popup(app, lambda: filedialog.askdirectory(title="Where reels are saved",
                                                       initialdir=app.settings.get("output_dir") or None))
        if d:
            app.settings.set("output_dir", d)
    else:
        raise ValueError(f"unknown action {name}")
    return upkeep_state(app)
