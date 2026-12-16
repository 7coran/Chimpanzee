"""Chat TTS in the new window: settings, experimental, word swaps, hotkeys, the voice library and editing voices.
Everything calls the same Chat TTS code as the classic tabs, so it behaves the same."""
import random
import re

SECTIONS = [
    ("Reading", [
        ("read_names", "check", "Say the viewer's name first (\"bob says…\")", None),
        ("strip_emotes", "check", "Skip emotes (Twitch, 7TV, BTTV, FFZ)",
         "Laughing (KEKW, LUL, lol, lmao, hahaha, 😂) is read as a real laugh, bigger the more someone laughs."),
        ("say_emotes", "check", "Say emote names out loud (7TV, BTTV, FFZ and Twitch)",
         "On: an emote is read like a word, e.g. \"catJAM\" -> \"cat jam\"."),
        ("replace_links", "check", "Say \"link\" instead of reading web addresses", None),
        ("confirm_change", "check", "Announce voice changes out loud",
         "When someone picks a new voice, it says \"bob now sounds like this\" in that voice"),
        ("speak_list", "check", "Read out the voice list when someone types !voice", None),
        ("random_for_new", "check", "Give new viewers a random voice", None),
        ("even_volume", "check", "Same volume for every voice, no pause before each message",
         "Evens out loud and quiet voices and trims the silence some voices start with."),
        ("expand_shorthand", "check", "Say chat shorthand in full (idk, ty, brb, u...)", None),
        ("calm_caps", "check", "Read SHOUTED messages normally",
         "Some voices spell out ALL-CAPS words letter by letter. GG, LOL and the like stay as they are."),
        ("strip_emoji", "check", "Skip emoji", None),
        ("max_chars", "number", "Longest message (characters)", "Longer messages get cut off. 0 = no limit"),
    ]),
    ("Who and what gets read", [
        ("who_can_use", "choice", "Who can use TTS", None),
        ("cooldown", "number", "Seconds between messages, per viewer", "Stops one person spamming. 0 = no wait"),
        ("prefix", "text", "Only read messages starting with", "e.g. !tts - leave empty to read every message"),
        ("skip_commands", "check", "Don't read bot commands (messages starting with !)", None),
        ("mods_can_skip", "check", "Mods can use !skip, !tts off/on and !setvoice", None),
        ("max_queue", "number", "Most messages waiting at once", "Extra messages are dropped so TTS doesn't fall behind"),
        ("ignored_users", "text", "Never read these users", "Comma separated - bots are in here already"),
        ("blocked_words", "text", "Skip messages containing", "Comma separated"),
    ]),
    ("Subs, bits and donations", [
        ("ev_subs", "check", "Read out new subs and resubs", "With the message they typed, if any"),
        ("ev_gifts", "check", "Read out gifted subs", "A gift bomb (\"X gifted 10 subs\") is read once, not ten times"),
        ("ev_bits", "check", "Read out cheers (bits)", "The cheer message is read as part of the alert"),
        ("ev_bits_min", "number", "Smallest cheer to read (bits)", None),
        ("ev_dono", "check", "Read out Streamlabs donations", "Needs your Streamlabs Socket API token below"),
        ("streamlabs_socket_token", "secret", "Streamlabs Socket API token",
         "Streamlabs → Settings → API settings → API tokens → Your Socket API token. Kept on this PC only - "
         "never put in exports."),
        ("ev_voice", "voice", "Voice for alerts", "Any voice from your list - or the default voice"),
        ("ev_tpl_sub", "text", "New sub says", "{name} {message} {tier}"),
        ("ev_tpl_resub", "text", "Resub says", "{name} {months} {message} {tier}"),
        ("ev_tpl_gift", "text", "Gifted subs say", "{name} {count} {recipient}"),
        ("ev_tpl_bits", "text", "Cheer says", "{name} {bits} {message}"),
        ("ev_tpl_dono", "text", "Donation says", "{name} {amount} {message}"),
    ]),
    ("App", [
        ("auto_connect", "check", "Connect automatically when Chimpanzee opens", None),
        ("auto_update", "check", "Keep the online voices up to date", None),
        ("show_badges", "check", "Show viewers' chat badges (mod, VIP, sub) on the Viewers page", None),
    ]),
    ("⚗ Experimental - new and lightly tested", [
        ("x_wait_mic", "check", "Wait until I stop talking before reading the next message (listens to your mic)",
         "Holds each message while you're speaking, then reads it in the next pause. Never waits more than 8 s. "
         "The mic is only measured for loudness - nothing is recorded or sent anywhere."),
        ("x_mic", "choice", "Microphone", None),
        ("x_speedup", "check", "Speed up when lots of messages are waiting (gradually, up to 1.4×)",
         "Normal speed up to 3 waiting; each extra message adds 6%, never more than 40% faster"),
        ("x_dedupe", "check", "Skip a message if the same thing was read in the last 20 seconds (copypasta)", None),
        ("x_name_once", "check", "Don't repeat the name when the same viewer sends messages back to back", None),
        ("x_log", "check", "Remember what was read, so Chimpanzee can caption chat voices in clips",
         "Helps when a clip has no Twitch chat replay. Kept in spoken_log.jsonl in the settings folder"),
    ]),
]
NUMS = {"max_chars": (0, 500, 10), "cooldown": (0, 600, 5), "max_queue": (1, 100, 1), "ev_bits_min": (1, 100000, 50)}
SECRETS = {"streamlabs_socket_token"}
# how the settings page is laid out: (icon, heading, note, [section names]) - two columns when there's room
GROUPS = [("📖", "Reading", "How messages sound", ["Reading"]),
          ("🛡", "Who and what gets read", "Filters, limits and mod commands", ["Who and what gets read"]),
          ("🎉", "Subs, bits and donations", "Alerts read out in a voice of your choice", ["Subs, bits and donations"]),
          ("⚙", "App", "", ["App"]),
          ("⚗", "Experimental", "New and lightly tested", ["⚗ Experimental - new and lightly tested"])]

# browser key names -> the names the hotkey code knows
KEYMAP = {"Space": "Space", "Insert": "Insert", "Delete": "Delete", "Home": "Home", "End": "End",
          "PageUp": "Prior", "PageDown": "Next", "Pause": "Pause", "ScrollLock": "Scroll_Lock", "ArrowUp": "Up",
          "ArrowDown": "Down", "ArrowLeft": "Left", "ArrowRight": "Right", "Minus": "minus", "Equal": "equal",
          "Comma": "comma", "Period": "period", "Slash": "slash", "Semicolon": "semicolon",
          "BracketLeft": "bracketleft", "BracketRight": "bracketright", "Backquote": "grave", "Quote": "apostrophe",
          "Backslash": "backslash"}


def settings_state(t):
    from ..tts import chat_tts as ct, experimental as xp
    from ..tts import hotkeys as hk
    secs = []
    for title, fields in SECTIONS:
        out = []
        for key, kind, label, tip in fields:
            f = {"key": key, "kind": kind, "label": label, "tip": tip or "", "value": t.s.get(key)}
            if key in SECRETS:
                f["value"], f["set"] = "", bool((t.s.get(key) or "").strip())
            if kind == "voice":
                f["options"] = [["", f"(the default voice: {t.s.get('default_voice')})"]] + [[n, n] for n in t.data["pack"]]
            if key == "who_can_use":
                f["options"] = ct.WHO_OPTIONS
            elif key == "x_mic":
                try:
                    f["options"] = ["Default microphone"] + xp.MicGate.devices()
                except Exception:
                    f["options"] = ["Default microphone"]
            if key in NUMS:
                f["min"], f["max"], f["step"] = NUMS[key]
            out.append(f)
        secs.append({"title": title, "fields": out})
    streamlabs = "connected" if getattr(getattr(t, "streamlabs", None), "is_alive", lambda: False)() else ""
    combos = dict(ct.DEFAULT_SETTINGS["hotkeys"], **(t.s.get("hotkeys") or {}))
    return {"sections": secs, "groups": [list(g) for g in GROUPS], "streamlabs": streamlabs, "swaps": [list(p) for p in (t.s.get("word_swaps") or [])],
            "hotkeys": [{"action": a, "label": lab, "combo": list(combos.get(a) or []),
                         "text": hk.describe(combos.get(a))} for a, lab in hk.ACTIONS],
            "mic_state": t.mic_state.get() if getattr(t, "mic_state", None) else ""}


def set_setting(t, key, value):
    from ..tts import chat_tts as ct
    known = {k for _, fs in SECTIONS for k, *_ in fs}
    if key not in known:
        raise ValueError("not a Chat TTS setting")
    var = (getattr(t, "svars", None) or {}).get(key)
    if var is not None:
        var.set(value if not isinstance(value, bool) else value)   # the classic tab saves it (and applies it)
    else:
        default = ct.DEFAULT_SETTINGS.get(key)
        if isinstance(default, bool):
            value = bool(value)
        elif isinstance(default, int):
            lo, hi, _ = NUMS.get(key, (0, 10 ** 9, 1))
            value = max(lo, min(hi, int(float(value or 0))))
        elif isinstance(value, str):
            value = value.strip()
        t.s[key] = value
        t.save()
    if key in ("ev_dono", "streamlabs_socket_token") and t.chat:    # connect / disconnect Streamlabs now
        t.start_streamlabs()


def set_swaps(t, swaps):
    clean = [[str(a).strip(), str(b).strip()] for a, b in swaps if str(a).strip()]
    t.s["word_swaps"] = clean
    t.save()
    try:
        t.update_swaps_button()
    except Exception:
        pass
    return clean


def set_hotkeys(t, m):
    from ..tts import hotkeys as hk
    out = {}
    for action, combo in m.items():
        combo = [c for c in combo or []]
        if combo:
            key = combo[-1]
            key = KEYMAP.get(key, key)
            combo = combo[:-1] + [key.upper() if len(key) == 1 else key]
            if not hk.vk_of(combo[-1]):
                raise ValueError(f"{combo[-1]} can't be used as a shortcut key")
        out[action] = combo
    t.s["hotkeys"] = out
    t.save()
    t.apply_hotkeys()


# ------------------------------------------------------------------------------------------- the voice library
# how heavy each kind is on the PC, for the category list ("light" ones are fine while gaming)
SPEED = {"Online (Microsoft)": ("fast", "needs the internet, no load on your PC"),
         "Offline (Kokoro)": ("light", "runs on the processor, fine while gaming"),
         "Offline (Piper)": ("very light", "quickest offline voices"),
         "Offline (Supertonic)": ("light", "very fast"),
         "Offline (Kitten)": ("light", "Kitten Mini is a little slower"),
         "Offline (Matcha)": ("very light", "fastest of all"),
         "Offline (Windows)": ("instant", "built into Windows"),
         "Offline (Custom voices)": ("heavier", "slower to start each message"),
         "High quality (Chatterbox)": ("heavy", "uses the graphics card a lot - not while gaming")}


def categories(t):
    from ..tts import chat_tts as ct
    counts, mine = {}, {}
    for v in t.library:
        counts[v["type"]] = counts.get(v["type"], 0) + 1
    for e in t.data["pack"].values():
        k = ct.voice_kind(e["voice"])
        mine[k] = mine.get(k, 0) + 1
    out = []
    for i, typ in enumerate(ct.TYPE_FILTERS):
        if i == 0 or not counts.get(typ):
            continue
        sp = SPEED.get(typ, ("", ""))
        out.append({"i": i, "type": typ, "n": counts[typ], "mine": mine.get(typ, 0), "speed": sp[0], "speed_note": sp[1],
                    "note": getattr(t, "TYPE_NOTES", {}).get(typ, "")})
    return out


def library_state(t, q="", lang=0, kind=0, avail=0, limit=400):
    from ..tts import chat_tts as ct
    q = (q or "").strip().lower()
    rows, shown = [], 0
    for v in t.library:
        is_en = v["locale"].lower().startswith("en")
        if lang == 0 and not is_en or lang == 1 and is_en:
            continue
        if kind and v["type"] != ct.TYPE_FILTERS[kind]:
            continue
        if q and q not in f"{v['name']} {v['accent']} {v['id']} {v['gender']} {v['type']}".lower():
            continue
        status, tag = t.library_status(v)
        if avail and not {1: tag == "ready", 2: tag == "dl", 3: tag == "online", 4: bool(v.get("new")),
                          5: tag == "inlist", 6: tag != "inlist"}.get(avail, True):
            continue
        shown += 1
        if len(rows) < limit:
            rows.append({"id": v["id"], "name": v["name"], "quality": v.get("quality") or "", "new": bool(v.get("new")),
                         "accent": v["accent"], "gender": v["gender"], "type": v["type"], "status": status, "tag": tag,
                         "people": int(v.get("speakers", 1) or 1), "speed": SPEED.get(v["type"], ("", ""))[0],
                         "note": getattr(t, "TYPE_NOTES", {}).get(v["type"], "")})
    return {"rows": rows, "shown": shown, "total": len(t.library), "langs": ct.LANG_FILTERS, "types": ct.TYPE_FILTERS,
            "avails": ct.AVAIL_FILTERS, "pack_n": len(t.data["pack"]), "cats": categories(t)}


def library_action(app, t, name, a):
    from ..tts import hq_voices as hq
    vid = a.get("id")
    if name == "lib.preview":
        entry = {"voice": vid, "rate": 0, "pitch": 0}
        key = t.dl_key(vid)
        if key and not t.is_ready(key):
            if not a.get("download"):
                mb = t.dl_size(key)
                return {"needs_download": True, "mb": mb, "all_kokoro": key == "kokoro", "hq": key == "hq"}
            t.start_download(key, then=lambda: t.preview(entry))
            return {"downloading": True}
        t.preview(entry)
        return {"ok": True}
    if name == "lib.add":
        if vid.startswith(hq.PREFIX) and not t.speaker.hq.installed():
            t.start_download("hq")
            return {"downloading": True}
        nm = (a.get("name") or "").strip().lower() or t.base_name(vid)
        nm = re.sub(r"[^a-z0-9_]", "", nm) or "voice"
        if a.get("old_name") is None:
            nm = t.unique_name(nm)
        entry = {"voice": vid, "rate": int(a.get("rate") or 0), "pitch": int(a.get("pitch") or 0)}
        if a.get("speaker") is not None and int(t.library_by_id.get(vid, {}).get("speakers", 1) or 1) > 1:
            entry["speaker"] = int(a["speaker"])
        old = a.get("old_name")
        if old and old in t.data["pack"]:
            prev = t.data["pack"][old]
            for k in ("only", "disabled", "gain", "who"):
                if prev.get(k):
                    entry[k] = prev[k]
        t.store_pack_entry(nm, entry, old_name=old)
        return {"name": nm}
    if name == "lib.add_all":
        ids = [r["id"] for r in library_state(t, a.get("q", ""), int(a.get("lang", 0)), int(a.get("kind", 0)),
                                              int(a.get("avail", 0)), limit=100000)["rows"]]
        new = [x for x in ids if not t.in_pack(x)]
        if not new:
            raise ValueError("Every voice shown is already in your list")
        t.add_many([(t.base_name(x), {"voice": x, "rate": 0, "pitch": 0}) for x in new])
        return {"added": len(new)}
    if name == "lib.mixes":
        from ..tts import chat_tts as ct
        if not ct.KOKORO_INSTALLED:
            raise ValueError("Kokoro isn't installed in this copy of the app")
        count = max(1, min(300, int(a.get("count") or 20)))
        good = [v for v, _, grade in ct.KOKORO_ENGLISH if not grade.startswith(("D", "F"))]
        pool = [v for v, _, _ in ct.KOKORO_ENGLISH]
        used = {e["voice"] for e in t.data["pack"].values()}
        pairs, tries = [], 0
        while len(pairs) < count and tries < count * 50:
            tries += 1
            x, y = random.choice(good), random.choice(pool)
            v = ct.KOKORO_PREFIX + "+".join(sorted((x, y)))
            if x != y and v not in used:
                used.add(v)
                pairs.append(("mix", {"voice": v, "rate": 0, "pitch": 0}))
        t.add_many(pairs)
        return {"added": len(pairs)}
    if name == "lib.every_person":
        count = int(t.library_by_id[vid].get("speakers", 1) or 1)
        if count < 2:
            raise ValueError("That voice is just one person.")
        base = t.base_name(vid)[:12]
        t.add_many([(f"{base}{i + 1}", {"voice": vid, "rate": 0, "pitch": 0, "speaker": i}) for i in range(count)])
        return {"added": count}
    raise ValueError(f"unknown action {name}")


# ------------------------------------------------------------------------------------------- the list
def pack_action(app, t, name, a):
    nm = a.get("name")
    if nm is not None and nm not in t.data["pack"] and name != "pack.reset":
        raise ValueError("That voice is gone")
    if name == "pack.info":
        e = t.data["pack"][nm]
        info = t.library_by_id.get(e["voice"], {})
        return {"name": nm, "voice": e["voice"], "label": t.describe_voice(e["voice"]), "rate": e.get("rate", 0),
                "pitch": e.get("pitch", 0), "speaker": e.get("speaker", 0), "people": int(info.get("speakers", 1) or 1),
                "only": t.owners(nm) if hasattr(t, "owners") else list(e.get("only") or []),
                "gain": int(e.get("gain", 100) or 100), "who": e.get("who") or "everyone",
                "protected": nm in (t.s["default_voice"], t.s.get("backup_voice"))}
    if name == "pack.try":
        e = dict(t.data["pack"][nm]) if nm else ({"voice": a["voice"]} if a.get("voice") else
                                                   dict(t.data["pack"][t.s["default_voice"]]))
        for k in ("rate", "pitch", "speaker", "gain"):
            if a.get(k) is not None:
                e[k] = int(a[k])
        t.preview(e, a.get("text") or None)
        return True
    if name == "pack.gain":           # this voice's own volume, % of the main volume
        e = t.data["pack"][nm]
        g = max(10, min(200, int(a.get("gain") or 100)))
        e.pop("gain", None) if g == 100 else e.__setitem__("gain", g)
        t.save()
        return True
    if name == "pack.who":            # everyone / subs (and VIPs, mods) / trusted viewers (and mods)
        e = t.data["pack"][nm]
        who = a.get("who") or "everyone"
        if who not in ("everyone", "subs", "trusted"):
            raise ValueError("unknown choice")
        if nm in (t.s["default_voice"], t.s.get("backup_voice")) and who != "everyone":
            raise ValueError("The default and backup voices are for everyone")
        e.pop("who", None) if who == "everyone" else e.__setitem__("who", who)
        t.save()
        t.refresh_pack()
        return True
    t.pack_tree.selection_set(nm) if nm else None
    if name == "pack.backup":
        t.make_backup()
    elif name == "pack.move":
        t.move_pack(int(a["d"]))
    elif name == "pack.only":
        owners = sorted({u.strip().lstrip("@").lower() for u in (a.get("users") or "").split(",") if u.strip()})
        t.set_owners(nm, owners)
        if owners and a.get("switch"):
            for u in owners:
                t.data["users"][u] = nm
            t.save()
            t.refresh_viewers()
    elif name == "pack.delete":
        pack = t.data["pack"]
        if nm in (t.s["default_voice"], t.s.get("backup_voice")):
            raise ValueError("That's the default or backup voice - make another one the default first")
        del pack[nm]
        for u, k in list(t.data["users"].items()):
            if k == nm:
                del t.data["users"][u]
        t.save()
        t.refresh_pack()
        t.refresh_viewers()
    elif name == "pack.reset":
        from tkinter import messagebox
        real = messagebox.askyesno
        messagebox.askyesno = lambda *x, **k: True
        try:
            t.reset_pack()
        finally:
            messagebox.askyesno = real
    elif name == "pack.copy":
        t.copy_list()
    elif name == "pack.export":
        # in the new window: the "Save as" box in front, and a message there instead of the classic "Saved!" box
        # (which opened on the hidden classic window, so the export looked like it did nothing)
        import os
        from .server import ask_save
        path = ask_save(app, "Where should the voice list be saved?", "Chat TTS voices.txt", ".txt",
                        t.s.get("export_dir") or "")
        if not path:
            return False
        with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:   # opens cleanly in Notepad
            f.write(t.voice_list_text())
        t.s["export_dir"] = os.path.dirname(path)
        t.save()
        t.log(f"Exported the voice list to {path}", "sys")
        return {"path": os.path.normpath(path), "count": len(t.data["pack"])}
    elif name == "pack.show_file":
        from ..util import show_in_folder
        show_in_folder(a.get("path") or "")
    else:
        raise ValueError(f"unknown action {name}")
    return True


def tools_action(app, t, name, a):
    if name == "ttstool.setup":            # the first-time setup, as steps in the window
        from ..tts.chat_tts import RECOMMENDED
        pack = t.data["pack"]
        opts = [[n, d] for n, d in RECOMMENDED if n in pack and not pack[n].get("disabled")] or \
            [[n, ""] for n in list(pack)[:9] if not pack[n].get("disabled")]
        return {"modal": "setup", "channel": t.s.get("channel", ""), "voices": opts, "default": t.s.get("default_voice")}
    elif name == "ttstool.setup_done":
        import re as _re
        ch = (a.get("channel") or "").strip().rstrip("/").rsplit("/", 1)[-1].lstrip("#").lower()
        if not _re.fullmatch(r"[a-z0-9_]{3,25}", ch):
            raise ValueError("That doesn't look like a Twitch channel name - check the spelling.")
        t.s["setup_done"] = True
        t.s["channel"] = ch
        t.channel_var.set(ch)
        if a.get("voice") in t.data["pack"]:
            t.s["default_voice"] = a["voice"]
        t.refresh_pack()
        t.save()
        t.log(f"All set! The main voice is {t.s['default_voice']}.", "sys")
        if a.get("connect") and not t.chat:
            t.toggle_connect()
    elif name == "ttstool.update":
        t.update_engine(quiet=False)
    elif name == "ttstool.test":
        t.test_voices(write=lambda line: line and t.log(line, "sys"))
    elif name == "ttstool.folder":
        from ..tts import chat_tts as ct
        from ..util import open_path
        open_path(ct.DATA_DIR)
    elif name == "ttstool.custom":
        return {"modal": "custom"}         # the page opens "My own voices" in the window
    else:
        raise ValueError(f"unknown action {name}")
    return True


# ------------------------------------------------------------------------------------------- my own voices
CUSTOM = {"msg": "", "busy": False}


def custom_state(t):
    from ..tts import sherpa_voices as sv
    rows = []
    for nm, path in t.sherpa.custom_voices():
        try:
            secs = round(sv.wav_seconds(path))
        except Exception:
            secs = None
        vid = sv.CLONE_PREFIX + nm
        rows.append({"name": nm, "id": vid, "secs": secs, "sample": path.startswith(t.sherpa.model_dir("pocket")),
                     "in_list": [n for n, e in t.data["pack"].items() if e["voice"] == vid]})
    return {"voices": rows, "msg": CUSTOM["msg"], "busy": CUSTOM["busy"],
            "pocket": t.sherpa.is_downloaded("pocket")}


def custom_action(app, t, name, a):
    """Custom voices made from a recording (Pocket TTS) - the same steps as the old window, in this one."""
    import os
    import threading
    import time
    from ..tts import sherpa_voices as sv
    from ..tts.custom_voice import find_ffmpeg
    if name == "custom.state":
        return custom_state(t)

    def done(n, secs):
        t.sherpa.refs.pop(n, None)
        CUSTOM.update(msg=f"✓ '{n}' made from {secs:.0f} s of speech. Press ▶ to hear it.", busy=False)
        t.start_download("sherpa:pocket")
        threading.Thread(target=t.load_library, daemon=True).start()

    def fail(msg):
        CUSTOM.update(msg=f"✗ {msg}", busy=False)
    vname = sv.clean_name(a.get("name") or "")
    if name == "custom.file":
        if not vname:
            raise ValueError("Give the voice a name first")
        from tkinter import filedialog
        from ..tts.custom_voice import MEDIA
        src = filedialog.askopenfilename(title="Pick a recording", filetypes=MEDIA)
        if not src:
            return custom_state(t)
        ff = find_ffmpeg(t)
        if not ff:
            raise ValueError("This needs FFmpeg - Settings → Folders & tools can download it")
        CUSTOM.update(msg="Cleaning up the recording…", busy=True)

        def work():
            try:
                n, secs = t.sherpa.import_voice(src, vname, ff)
                t.events.put(("call", lambda: done(n, secs)))
            except Exception as e:
                msg = str(e)
                t.events.put(("call", lambda: fail(msg)))
        threading.Thread(target=work, daemon=True).start()
    elif name == "custom.record":
        if not vname:
            raise ValueError("Give the voice a name first")
        try:
            import sounddevice as sd
        except Exception:
            raise ValueError("Recording needs the 'sounddevice' package - use a file instead")
        mic = t.s.get("x_mic") or ""
        mic = None if (not mic or mic.startswith("Default")) else mic
        CUSTOM.update(msg="Recording starts in 3…", busy=True)

        def work():
            try:
                for i in (2, 1):
                    time.sleep(1)
                    CUSTOM["msg"] = f"Recording starts in {i}…"
                time.sleep(1)
                CUSTOM["msg"] = "● Recording - talk normally for 10 seconds…"
                audio = sd.rec(int(10 * 24000), samplerate=24000, channels=1, dtype="float32", device=mic)
                sd.wait()
                CUSTOM["msg"] = "Cleaning up the recording…"
                tmp = os.path.join(t.sherpa.custom_dir, f"_{vname}_raw.wav")
                sv.write_wav(tmp, audio[:, 0], 24000)
                ff = find_ffmpeg(t)
                if ff:
                    try:
                        n, secs = t.sherpa.import_voice(tmp, vname, ff)
                    finally:
                        os.remove(tmp)
                else:
                    os.replace(tmp, os.path.join(t.sherpa.custom_dir, vname + ".wav"))
                    n, secs = vname, 10.0
                t.events.put(("call", lambda: done(n, secs)))
            except Exception as e:
                msg = str(e) or e.__class__.__name__
                t.events.put(("call", lambda: fail(f"Couldn't record: {msg}")))
        threading.Thread(target=work, daemon=True).start()
    elif name == "custom.hear":
        CUSTOM["msg"] = "Making a preview (the first one loads the engine - a few seconds)…"
        t.preview({"voice": sv.CLONE_PREFIX + a["name"], "rate": 0, "pitch": 0})
    elif name == "custom.delete":
        if not os.path.exists(os.path.join(t.sherpa.custom_dir, a["name"] + ".wav")):
            raise ValueError("That's one of the samples that come with Pocket")
        t.sherpa.delete_custom(a["name"])
        CUSTOM["msg"] = f"Deleted '{a['name']}'."
        threading.Thread(target=t.load_library, daemon=True).start()
    else:
        raise ValueError(f"unknown action {name}")
    return custom_state(t)


def action(app, name, a):
    t = app.tts
    if name.startswith("custom."):
        return custom_action(app, t, name, a)
    if name == "ttsset.set":
        set_setting(t, a["key"], a["value"])
        return settings_state(t)
    if name == "ttsset.swaps":
        set_swaps(t, a.get("swaps") or [])
        return settings_state(t)
    if name == "ttsset.hotkeys":
        set_hotkeys(t, a.get("hotkeys") or {})
        return settings_state(t)
    if name.startswith("lib."):
        return library_action(app, t, name, a)
    if name.startswith("pack."):
        return pack_action(app, t, name, a)
    if name.startswith("ttstool."):
        return tools_action(app, t, name, a)
    raise ValueError(f"unknown action {name}")
