"""
Chat TTS - reads your Twitch chat out loud, and every viewer picks their own voice.

Viewers type:   !voice <name>          pick a voice            (!voices works too)
                !voice random          get a random voice
                !voice reset           go back to the default voice
Mods / you:     !skip                  skip the message being read right now
                !tts off / !tts on     pause or resume TTS
                !setvoice <user> <name>   change someone's voice

Three kinds of voices:
  Online (Microsoft)  hundreds of natural voices, needs internet
  Offline (Piper)     good-sounding voices that run on the PC, downloaded once
  Offline (Windows)   the voices built into Windows
"""

import os
import sys
import time
import traceback

APP_NAME = "Chat TTS"
APP_VERSION = "2026.12.03"
APP_DIR = os.path.dirname(os.path.abspath(__file__))
IS_WINDOWS = sys.platform == "win32"
# Settings, viewer choices and downloaded voices live outside the app folder, so replacing the app folder
# with a new version (or deleting it) never loses them.
DATA_DIR = (os.path.join(os.environ["REELSTUDIO_HOME"], "Chat TTS") if os.environ.get("REELSTUDIO_HOME") else
            os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Chat TTS") if IS_WINDOWS else
            os.path.join(os.path.expanduser("~"), ".chat_tts"))
try:
    os.makedirs(DATA_DIR, exist_ok=True)
except OSError:
    DATA_DIR = APP_DIR
ERROR_LOG = os.path.join(DATA_DIR, "chat_tts_error.log")


def write_error_log(title):
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} {title}\n")
            f.write(traceback.format_exc())
    except OSError:
        pass


def _crash_hook(exc_type, exc, tb):
    sys.__excepthook__(exc_type, exc, tb)  # still shows in the troubleshooting console
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} Crash\n")
            f.write("".join(traceback.format_exception(exc_type, exc, tb)))
    except OSError:
        pass


if __name__ == "__main__":  # inside Chimpanzee, Chimpanzee handles crashes
    sys.excepthook = _crash_hook
# Without a console window (pythonw) there's nowhere to print to - give libraries somewhere harmless.
for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w", encoding="utf-8"))

# The bundled Python keeps some of its DLLs (SSL, Tk) in Library\bin - make sure Windows finds them.
if IS_WINDOWS:
    for _d in (os.path.join(sys.prefix, "Library", "bin"), sys.prefix):
        if os.path.isdir(_d):
            try:
                os.add_dll_directory(_d)
            except (AttributeError, OSError):
                pass
            os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")
    _tcl = os.path.join(sys.prefix, "Library", "lib")
    if os.path.isdir(os.path.join(_tcl, "tcl8.6")):
        os.environ.setdefault("TCL_LIBRARY", os.path.join(_tcl, "tcl8.6"))
        os.environ.setdefault("TK_LIBRARY", os.path.join(_tcl, "tk8.6"))

import asyncio
import base64
import collections
import ctypes
import importlib.metadata
import importlib.util
import itertools
import json
import queue
import random
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import urllib.request
import wave
import tkinter as tk
from tkinter import messagebox, ttk

ENGINE_DIR = os.path.join(DATA_DIR, "engine_update")  # newer copy of the online voice engine, if downloaded
ENGINE_MODULES = ("edge_tts", "aiohttp", "multidict", "yarl", "frozenlist", "aiosignal", "propcache",
                  "aiohappyeyeballs", "certifi", "tabulate", "typing_extensions", "attr", "attrs", "idna")
if IS_WINDOWS and os.path.exists(os.path.join(ENGINE_DIR, "verified")):
    sys.path.insert(0, ENGINE_DIR)
try:
    import edge_tts
except Exception:
    if ENGINE_DIR in sys.path:  # the update is broken somehow - fall back to the copy that came with the app
        sys.path.remove(ENGINE_DIR)
        for _m in list(sys.modules):
            if _m.split(".")[0] in ENGINE_MODULES:
                del sys.modules[_m]
        try:
            import edge_tts
        except Exception:
            edge_tts = None
    else:
        edge_tts = None  # the app still runs with the offline voices

PIPER_INSTALLED = importlib.util.find_spec("piper") is not None
KOKORO_INSTALLED = importlib.util.find_spec("kokoro_onnx") is not None
try:
    from . import sherpa_voices as sv, experimental as xp
except ImportError:  # run on its own
    import sherpa_voices as sv
    import experimental as xp
SPOKEN_LOG = None  # set below, once DATA_DIR is known

DATA_FILE = os.path.join(DATA_DIR, "chat_tts_data.json")
VOICES_DIR = os.path.join(DATA_DIR, "voices")


def bring_over_standalone():
    """Inside Chimpanzee: if the separate Chat TTS app's settings never made it to the settings folder
    (very old versions kept them next to the app), copy them over once - voices, viewers and all."""
    if os.path.exists(DATA_FILE):
        return
    home = os.path.expanduser("~")
    roots = [os.path.join(home, *d.split("/")) for d in ("Downloads", "Documents", "Desktop", "OneDrive/Documents",
                                                          "OneDrive/Desktop")]
    roots.append(os.path.join(os.environ.get("LOCALAPPDATA", home), "Programs"))
    for root in roots:
        for sub in ("Chat TTS/app", "Chat TTS", "Chat-TTS/app", "Chat-TTS", "ChatTTS/app", "ChatTTS"):
            old = os.path.join(root, *sub.split("/"))
            if not os.path.isfile(os.path.join(old, "chat_tts_data.json")):
                continue
            try:
                os.makedirs(DATA_DIR, exist_ok=True)
                shutil.copy2(os.path.join(old, "chat_tts_data.json"), DATA_FILE)
                if os.path.isdir(os.path.join(old, "voices")) and not os.path.exists(VOICES_DIR):
                    shutil.copytree(os.path.join(old, "voices"), VOICES_DIR)
            except OSError:
                write_error_log("Couldn't bring over the old Chat TTS settings")
            return


def move_old_data():
    """Earlier versions kept everything in the app folder - move it to the settings folder once."""
    if os.path.abspath(DATA_DIR) == os.path.abspath(APP_DIR):
        return
    for name in ("chat_tts_data.json", "voices"):
        old, new = os.path.join(APP_DIR, name), os.path.join(DATA_DIR, name)
        if os.path.exists(old) and not os.path.exists(new):
            try:
                shutil.move(old, new)
            except OSError:
                write_error_log(f"Couldn't move {name} to the settings folder")
TMP_DIR = os.path.join(tempfile.gettempdir(), "chat_tts_audio")
BUNDLED_PYTHON = os.path.join(sys.prefix, "python.exe")

WIN_PREFIX = "win:"      # Windows' built-in voices
PIPER_PREFIX = "piper:"  # Piper offline voices
PIPER_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
KOKORO_PREFIX = "kokoro:"  # Kokoro offline voices ("kokoro:af_bella+bm_george" = a mix)
KOKORO_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
KOKORO_FILES = ("kokoro-v1.0.int8.onnx", "voices-v1.0.bin")
KOKORO_DOWNLOAD_MB = 116

# Kokoro's language comes from the first letter of the voice name
KOKORO_LANGS = {"a": ("en-us", "English (United States)"), "b": ("en-gb", "English (Great Britain)"),
                "e": ("es", "Spanish"), "f": ("fr-fr", "French"), "h": ("hi", "Hindi"),
                "i": ("it", "Italian"), "j": ("ja", "Japanese"), "p": ("pt-br", "Portuguese (Brazil)"),
                "z": ("cmn", "Chinese")}
# English Kokoro voices with the quality grades from the Kokoro project (A = best)
KOKORO_ENGLISH = [
    ("af_heart", "Female", "A"), ("af_bella", "Female", "A-"), ("af_nicole", "Female", "B-"),
    ("af_aoede", "Female", "C+"), ("af_kore", "Female", "C+"), ("af_sarah", "Female", "C+"),
    ("af_alloy", "Female", "C"), ("af_nova", "Female", "C"), ("af_sky", "Female", "C-"),
    ("af_jessica", "Female", "D"), ("af_river", "Female", "D"),
    ("am_fenrir", "Male", "C+"), ("am_michael", "Male", "C+"), ("am_puck", "Male", "C+"),
    ("am_echo", "Male", "D"), ("am_eric", "Male", "D"), ("am_liam", "Male", "D"), ("am_onyx", "Male", "D"),
    ("am_santa", "Male", "D-"), ("am_adam", "Male", "F+"),
    ("bf_emma", "Female", "B-"), ("bf_isabella", "Female", "C"), ("bf_alice", "Female", "D"),
    ("bf_lily", "Female", "D"), ("bm_fable", "Male", "C"), ("bm_george", "Male", "C"),
    ("bm_lewis", "Male", "D+"), ("bm_daniel", "Male", "D"),
]
KOKORO_GRADES = {v: (g, q) for v, g, q in KOKORO_ENGLISH}
# Kokoro's voices from other languages - they read English chat with their own accent
KOKORO_OTHER = ["zm_yunxi", "zm_yunjian", "zm_yunxia", "zm_yunyang", "zf_xiaobei", "zf_xiaoni", "zf_xiaoxiao",
                "zf_xiaoyi", "jm_kumo", "jf_alpha", "jf_gongitsune", "jf_nezumi", "jf_tebukuro", "hm_omega",
                "hm_psi", "hf_alpha", "hf_beta", "em_alex", "em_santa", "ef_dora", "ff_siwis", "im_nicola",
                "if_sara", "pm_alex", "pm_santa", "pf_dora"]

NAME_RE = re.compile(r"^[a-z0-9_-]{1,20}$")
RESERVED_NAMES = {"random", "reset", "default", "list"}

# The voices viewers can choose from out of the box. Edit freely inside the app.
STARTER_PACK = {
    # The voice SpeechChat used (Microsoft Neerja, via the Edge browser)
    "neerja":   {"voice": "en-IN-NeerjaNeural", "rate": 0, "pitch": 0},
    # Kokoro: the best free offline voices - fast, and no internet needed once downloaded
    "heart":    {"voice": "kokoro:af_heart", "rate": 0, "pitch": 0},
    "bella":    {"voice": "kokoro:af_bella", "rate": 0, "pitch": 0},
    "michael":  {"voice": "kokoro:am_michael", "rate": 0, "pitch": 0},
    "fenrir":   {"voice": "kokoro:am_fenrir", "rate": 0, "pitch": 0},
    "puck":     {"voice": "kokoro:am_puck", "rate": 0, "pitch": 0},
    "emma":     {"voice": "kokoro:bf_emma", "rate": 0, "pitch": 0},
    "george":   {"voice": "kokoro:bm_george", "rate": 0, "pitch": 0},
    "fable":    {"voice": "kokoro:bm_fable", "rate": 0, "pitch": 0},
    "whisper":  {"voice": "kokoro:af_nicole", "rate": 0, "pitch": 0},
    "santa":    {"voice": "kokoro:am_santa", "rate": 0, "pitch": 0},
    # Microsoft's newest online voices, plus some accents
    "andrew":   {"voice": "en-US-AndrewMultilingualNeural", "rate": 0, "pitch": 0},
    "ava":      {"voice": "en-US-AvaMultilingualNeural", "rate": 0, "pitch": 0},
    "brian":    {"voice": "en-US-BrianMultilingualNeural", "rate": 0, "pitch": 0},
    "ryan":     {"voice": "en-GB-RyanNeural", "rate": 0, "pitch": 0},
    "sonia":    {"voice": "en-GB-SoniaNeural", "rate": 0, "pitch": 0},
    "aussie":   {"voice": "en-AU-WilliamNeural", "rate": 0, "pitch": 0},
    "irish":    {"voice": "en-IE-ConnorNeural", "rate": 0, "pitch": 0},
    "northern": {"voice": "piper:en_GB-northern_english_male-medium", "rate": 0, "pitch": 0},
    # Fun ones
    "chipmunk": {"voice": "en-US-AnaNeural", "rate": 25, "pitch": 60},
    "deep":     {"voice": "en-US-ChristopherNeural", "rate": -10, "pitch": -45},
    "speedy":   {"voice": "kokoro:am_puck", "rate": 60, "pitch": 0},
    "mashup":   {"voice": "kokoro:af_bella+bm_george", "rate": 0, "pitch": 0},
}
# The first version's starter list - swapped for the new one automatically if it was never changed
OLD_STARTER_NAMES = {"guy", "jenny", "aria", "andrew", "eric", "ryan", "sonia", "thomas", "william", "natasha",
                     "connor", "kid", "chipmunk", "deep", "speedy", "sleepy", "alan", "northern"}
V2_STARTER_NAMES = {"heart", "bella", "michael", "fenrir", "puck", "emma", "george", "fable", "whisper", "santa",
                    "andrew", "ava", "brian", "ryan", "sonia", "aussie", "irish", "northern", "chipmunk", "deep",
                    "speedy", "mashup"}
PACK_VERSION = 3

DEFAULT_SETTINGS = {
    "channel": "",
    "auto_connect": True,
    "default_voice": "neerja",
    "backup_voice": "northern",
    "read_names": False,
    "max_chars": 200,
    "skip_commands": True,
    "prefix": "",
    "who_can_use": "Everyone",
    "cooldown": 0,
    "random_for_new": False,
    "ignored_users": "nightbot, streamelements, streamlabs, moobot, fossabot, wizebot, sery_bot, soundalerts",
    "blocked_words": "",
    "word_swaps": [["brb", "be right back"],
                   ["gg", "good game"], ["ty", "thank you"], ["ngl", "not gonna lie"]],
    "volume": 80,
    "confirm_change": True,
    "speak_list": False,
    "strip_emotes": True,
    "expand_shorthand": True,
    "calm_caps": True,
    "strip_emoji": True,
    "laugh_emotes": True,
    "say_emotes": False,
    "replace_links": True,
    "max_queue": 15,
    "mods_can_skip": True,
    "auto_update": True,
    "last_update_check": 0,
    "preview_text": "Hey chat, this is what I sound like!",
    "theme": "System",
    "setup_done": False,
    "export_dir": "",
    # Experimental
    "x_wait_mic": False,     # hold messages while the streamer is talking
    "x_mic": "Default microphone",
    "x_speedup": False,      # talk faster when lots of messages are waiting
    "x_dedupe": False,       # skip a message that was just read
    "x_name_once": False,    # don't repeat the name if the same viewer talks twice in a row
    "x_log": True,           # remember what was read (Chimpanzee captions it in clips)
    "even_volume": True,     # same loudness for every voice, and no dead air before/after
    "hotkeys": {"skip": ["Ctrl", "Alt", "S"], "pause": ["Ctrl", "Alt", "P"], "clear": []},
    # Subs, bits and donations read out (off until switched on)
    "ev_subs": False, "ev_gifts": False, "ev_bits": False, "ev_bits_min": 100, "ev_dono": False,
    "ev_voice": "",               # "" = the default voice
    "ev_tpl_sub": "{name} just subscribed! {message}",
    "ev_tpl_resub": "{name} resubscribed for {months} months! {message}",
    "ev_tpl_gift": "{name} gifted {count} subs!",
    "ev_tpl_bits": "{name} cheered {bits} bits! {message}",
    "ev_tpl_dono": "{name} donated {amount}! {message}",
    "streamlabs_socket_token": "",   # Streamlabs → Settings → API settings → Socket API token (never exported)
    "show_badges": True,
}

# "Add common chat slang" in the word swaps window
COMMON_SWAPS = [["brb", "be right back"], ["afk", "away from keyboard"], ["gg", "good game"],
                ["ggs", "good games"], ["wp", "well played"], ["ty", "thank you"], ["tysm", "thank you so much"],
                ["np", "no problem"], ["ngl", "not gonna lie"], ["tbh", "to be honest"], ["imo", "in my opinion"],
                ["idk", "I don't know"], ["omg", "oh my god"], ["irl", "in real life"], ["fr", "for real"],
                ["smh", "shaking my head"], ["o7", "salute"], ["<3", "heart"], ["ez", "easy"]]

WHO_OPTIONS = ["Everyone", "Subscribers, VIPs and mods", "VIPs and mods", "Mods only"]
LANG_FILTERS = ["English voices", "Accents (other languages speaking English)", "All languages"]
from . import hq_voices as hq  # noqa: E402
TYPE_FILTERS = ["All types"] + sv.TYPES + ["Offline (Kokoro)", "Online (Microsoft)", "Offline (Piper)",
                                           "Offline (Windows)", hq.TYPE]
# what can be added: the library's "Show" filter
AVAIL_FILTERS = ["Every voice", "Ready to add now", "Downloads first", "Online (needs internet)", "New voices (2025-26)", "Already in my list", "Not in my list yet"]


# --------------------------------------------------------------------------- #
#  Saved data
# --------------------------------------------------------------------------- #

def load_data():
    data = {
        "settings": dict(DEFAULT_SETTINGS),
        "pack": json.loads(json.dumps(STARTER_PACK)),
        "users": {},
    }
    try:
        with open(DATA_FILE, encoding="utf-8") as f:
            saved = json.load(f)
        data["settings"].update(saved.get("settings", {}))
        old_swaps = data["settings"].pop("replacements", None)
        if old_swaps is not None and "word_swaps" not in saved.get("settings", {}):
            data["settings"]["word_swaps"] = [list(p) for p in parse_replacements(old_swaps)]
        if not data["settings"].get("laughs_v2"):
            # lol / lmao / rofl are read as a real laugh now; drop the old ready-made swaps that spelled them out
            # (only if they're exactly the old ones - your own swaps stay)
            old = {("lol", "laughing out loud"), ("lmao", "l m a o"), ("rofl", "rolling on the floor laughing")}
            data["settings"]["word_swaps"] = [p for p in (data["settings"].get("word_swaps") or [])
                                              if (str(p[0]).lower(), str(p[1]).lower()) not in old]
            data["settings"]["laughs_v2"] = True
        if isinstance(saved.get("pack"), dict) and saved["pack"]:
            data["pack"] = saved["pack"]
        if isinstance(saved.get("users"), dict):
            data["users"] = saved["users"]
        for key in ("locked", "muted", "spotlight", "trusted"):
            if isinstance(saved.get(key), list):
                data[key] = saved[key]
        if isinstance(saved.get("viewer_info"), dict):
            data["viewer_info"] = saved["viewer_info"]
        if saved.get("pack_version", 1) < PACK_VERSION and set(data["pack"]) <= OLD_STARTER_NAMES:
            # untouched first-version list -> upgrade to the new starter voices
            data["pack"] = json.loads(json.dumps(STARTER_PACK))
            data["users"] = {u: k for u, k in data["users"].items() if k in data["pack"]}
            data["settings"]["default_voice"] = DEFAULT_SETTINGS["default_voice"]
            data["settings"]["backup_voice"] = DEFAULT_SETTINGS["backup_voice"]
        elif saved.get("pack_version", 1) < 3 and "neerja" not in data["pack"]:
            # add Neerja (SpeechChat's voice): first in an untouched list, at the end of a customised one
            neerja = dict(STARTER_PACK["neerja"])
            if set(data["pack"]) <= V2_STARTER_NAMES:
                data["pack"] = {"neerja": neerja, **data["pack"]}
            else:
                data["pack"]["neerja"] = neerja
            if data["settings"].get("default_voice") == "heart":
                data["settings"]["default_voice"] = "neerja"
    except FileNotFoundError:
        pass
    except Exception:
        try:  # don't silently wipe a damaged file - keep a copy next to it
            shutil.copy(DATA_FILE, DATA_FILE + ".broken")
        except OSError:
            pass
        write_error_log("Couldn't read saved data, started fresh")
    data["pack_version"] = PACK_VERSION
    for key in ("locked", "muted", "spotlight", "trusted"):
        data[key] = sorted(set(data[key])) if isinstance(data.get(key), list) else []
    if not isinstance(data.get("viewer_info"), dict):
        data["viewer_info"] = {}   # per viewer: volume, muted until, voice history, badges, last seen
    if data["settings"].get("who_can_use") not in WHO_OPTIONS:
        data["settings"]["who_can_use"] = "Everyone"
    return data


def save_data(data):
    if not getattr(save_data, "backed_up", False) and os.path.exists(DATA_FILE):
        try:  # one safety copy per session, from before anything changed
            shutil.copy(DATA_FILE, DATA_FILE + ".backup")
        except OSError:
            pass
        save_data.backed_up = True
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, DATA_FILE)


# --------------------------------------------------------------------------- #
#  Text helpers
# --------------------------------------------------------------------------- #

LINK_RE = re.compile(r"(https?://\S+|www\.\S+)", re.I)
REPEAT_RE = re.compile(r"(.)\1{4,}")
EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\U000E0000-\U000E007F]+")
MENTION_RE = re.compile(r"@(\w+)")
# 7TV / BTTV / FFZ emotes for the current channel (filled in when you connect), plus the global favourites
CHANNEL_EMOTES = set()
COMMON_EMOTES = {
    "KEKW", "OMEGALUL", "LULW", "LUL", "Sadge", "monkaS", "monkaW", "PepeLaugh", "PepeHands", "Pepega", "catJAM",
    "Pog", "POGGERS", "PogU", "PogChamp", "peepoHappy", "peepoSad", "Clap", "EZ", "Copium", "Aware", "ICANT", "xdd",
    "Kappa", "KappaPride", "Kreygasm", "4Head", "5Head", "BibleThump", "ResidentSleeper", "TriHard", "WutFace",
    "NotLikeThis", "SeemsGood", "HeyGuys", "VoteYea", "VoteNay", "Jebaited", "FeelsBadMan", "FeelsGoodMan",
    "FeelsStrongMan", "WeirdChamp", "widepeepoHappy", "HUH", "Stare", "Clueless", "Prayge", "COPIUM", "OMEGADANCE",
    "pepeD", "PETTHEPEEPO", "Erm", "Wokege", "Bedge", "Okayge", "Madge", "Chatting", "Listening", "BOOBA", "GIGACHAD",
    "monkaHmm", "Hmm", "hmm", "Susge", "Deadge", "Smoge", "NOTED", "Gladge", "Jammies", "LETSGO", "FirstTimeChatter",
}
LAUGH_EMOTES = {"KEKW", "OMEGALUL", "LULW", "LUL", "ICANT", "PepeLaugh", "4Head", "xdd", "KEK", "LMAO"}
# Emote names that are also normal words. They're only left out when a message is nothing but emotes -
# in a sentence ("hmm wait, Clap for him") they're read like any other word.
WORDLIKE_EMOTES = {"Clap", "EZ", "Aware", "Chatting", "Listening", "Hmm", "hmm", "Stare", "Clueless", "Erm", "HUH",
                   "NOTED"}
SHORTHAND = {
    "brb": "be right back", "idk": "I don't know", "idc": "I don't care", "imo": "in my opinion",
    "imho": "in my honest opinion", "tbh": "to be honest", "ty": "thank you", "tysm": "thank you so much",
    "np": "no problem", "nvm": "never mind", "omg": "oh my god", "pls": "please", "plz": "please",
    "u": "you", "ur": "your", "rn": "right now", "irl": "in real life", "afk": "away from keyboard",
    "gn": "good night", "gm": "good morning", "wb": "welcome back", "ggs": "good games", "smh": "shaking my head",
    "iirc": "if I remember right", "ofc": "of course", "w/": "with", "b4": "before", "bc": "because",
    "cuz": "because", "tho": "though", "thx": "thanks", "ppl": "people", "msg": "message", "abt": "about",
}


def load_channel_emotes(channel):
    """The channel's 7TV, BTTV and FFZ emote names (Twitch tells us about its own; these it doesn't)."""
    names = set()
    try:
        from reelstudio.moments import chat as chatmod
        d = chatmod._gql([{"query": 'query{user(login:"%s"){id}}' % channel.replace('"', "")}])
        d = d[0] if isinstance(d, list) else d
        uid = (((d or {}).get("data") or {}).get("user") or {}).get("id")
    except Exception:
        uid = None
    if not uid:
        return names
    for url, pick in (
            (f"https://7tv.io/v3/users/twitch/{uid}",
             lambda j: [e["name"] for e in ((j.get("emote_set") or {}).get("emotes") or [])]),
            ("https://7tv.io/v3/emote-sets/global", lambda j: [e["name"] for e in (j.get("emotes") or [])]),
            (f"https://api.betterttv.net/3/cached/users/twitch/{uid}",
             lambda j: [e["code"] for e in (j.get("channelEmotes") or []) + (j.get("sharedEmotes") or [])]),
            ("https://api.betterttv.net/3/cached/emotes/global", lambda j: [e["code"] for e in j]),
            (f"https://api.frankerfacez.com/v1/room/id/{uid}",
             lambda j: [e["name"] for st in (j.get("sets") or {}).values() for e in (st.get("emoticons") or [])])):
        try:
            with http_get(url, timeout=10) as r:
                names.update(pick(json.loads(r.read().decode("utf-8"))))
        except Exception:
            pass
    return {n for n in names if n and len(n) >= 2}


def split_list(text):
    return [x.strip().lower() for x in str(text).split(",") if x.strip()]


_ENDINGS = r"(?:s|es|ed|er|ers|ing|in|y)?"


def _plain(text):
    """For looking words up: accents, fancy letters and invisible characters taken off, lower case."""
    import unicodedata
    text = unicodedata.normalize("NFKD", str(text))
    return "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf")).casefold()


def has_blocked(text, words, name=False):
    """Is one of the blocked words in it? A word of 5+ letters counts anywhere, also inside another word. A shorter
    one only as a word of its own (with a usual ending, or its last letter dragged out): "ass" is not in "class".
    * stands for any letters: *word*. name: a user name, where _ and digits split words too."""
    low = _plain(text)
    if name:
        low += " " + re.sub(r"[\W\d_]+", " ", low)
    for w in words:
        w = _plain(w).strip()
        core = w.strip("*")
        if not core:
            continue
        if "*" in w:
            pat = ("" if w.startswith("*") else r"(?<!\w)") + r"\w*".join(re.escape(p) for p in core.split("*")) + \
                ("" if w.endswith("*") else r"(?!\w)")
        elif len(core) >= 5 or not core.isalnum():
            pat = re.escape(core)
        else:
            pat = rf"(?<!\w){re.escape(core)}{re.escape(core[-1])}*{_ENDINGS}(?!\w)"
        if re.search(pat, low):
            return True
    return False


def parse_replacements(text):
    pairs = []
    for item in str(text).split(","):
        if "=" in item:
            k, _, v = item.partition("=")
            if k.strip():
                pairs.append((k.strip(), v.strip()))
    return pairs


def strip_cheers(text, bits):
    """Take the Cheer100-style parts out of a bits message, but keep words like ps5, b4 or rtx4060.
    The cheer parts are the ones whose numbers add up to the bits sent."""
    found = [(m, int(m.group(2))) for m in re.finditer(r"(?<!\S)([A-Za-z]+)(\d+)(?!\S)", text)]
    if sum(n for _, n in found) != bits:
        found = [(m, n) for m, n in found if "cheer" in m.group(1).lower() or n >= 100 and n % 100 == 0]
    spans = {m.span() for m, _ in found}
    out, last = [], 0
    for a, b in sorted(spans):
        out.append(text[last:a])
        last = b
    out.append(text[last:])
    return " ".join("".join(out).split())


def strip_emote_ranges(text, emotes_tag, laughs=False):
    """Remove Twitch emotes using the positions Twitch sends with each message.
    laughs: a laughing one (LUL, a channel's xyzLUL) is swapped for a mark that's read as a laugh."""
    if not emotes_tag:
        return text
    chars = list(text)
    for part in emotes_tag.split("/"):
        _, _, positions = part.partition(":")
        for pos in positions.split(","):
            start, _, end = pos.partition("-")
            try:
                a, b = int(start), int(end)
            except ValueError:
                continue
            name = text[a:b + 1]
            for i in range(a, min(b + 1, len(chars))):
                chars[i] = ""
            if laughs and a < len(chars) and any(h in name.upper() for h in LAUGH_HINTS):
                chars[a] = f" {LAUGH_MARK} "
    return "".join(chars)


LAUGH_HINTS = ("LUL", "KEK", "LAUGH", "OMEGA", "LMAO", "ICANT", "XD", "HAHA", "4HEAD")


def is_laugh_emote(name):
    """KEKW, OMEGALUL, pepeLaugh and the many channel-made variations of them."""
    up = name.upper()
    return name in LAUGH_EMOTES or (name in CHANNEL_EMOTES and any(h in up for h in LAUGH_HINTS))


LAUGH_MARK = "\ue000"    # stands for a Twitch laughing emote while a message is cleaned up
LAUGH_EMOJI = "\U0001F602\U0001F923\U0001F606\U0001F639"      # 😂 🤣 😆 😹
# typed laughs: lol, lmao, lmfao, rofl, xD, kek, haha / hahahaha / ahaha / hah, jaja, lul
TYPED_LAUGH_RE = re.compile(r"(?i)l+o+l+|lmf?a+o+|rofl|xd+|kek|a?h+a+(?:h+a+)+h*|a?ha+h+|ja(?:ja)+|lul")
GIGGLE_RE = re.compile(r"(?i)h+e+(?:h+e+)+h*|hihi(?:hi)*|tee+hee+")
# what's said: spaced-out "ha"s sound like a laugh in every voice ("hahaha" comes out as "ha-HAH-uh")
# (the biggest have a comma: the same word 4+ times in a row is cut down to 3 later on)
LAUGHS = {
    1: ["haha!", "ha ha!", "hah!", "heh, ha!", "ha, ha!", "heh heh!"],
    2: ["ha ha ha!", "ah ha ha!", "oh ha ha ha!", "hah hah hah!", "ha ha, ha!", "ahh ha ha!"],
    3: ["ha ha ha, ha ha!", "ah ha ha, ha ha ha!", "oh ha ha ha, ha ha!", "hah hah hah, ha ha ha!",
        "ha ha, ha ha ha, ha!", "ah ha ha ha, oh ha ha!"],
}
LAUGH_START = ["Haha,", "Ha ha,", "Heh,", "Hah,"]       # "lmao that was bad" -> "Ha ha, that was bad"
LAUGH_IN = ["haha", "ha ha", "heh", "hah"]               # "that was sick KEKW" -> "that was sick, hah!"
GIGGLES = ["hee hee", "hee hee hee", "heh heh"]
_last_laugh = {}


def pick_laugh(options):
    """A random one, but never the same as last time from that list."""
    last = _last_laugh.get(id(options))
    choice = random.choice([o for o in options if o != last] or options)
    _last_laugh[id(options)] = choice
    return choice


def laugh_strength(word):
    """0 = not a laugh; otherwise how big a laugh this one word is (1-3)."""
    w = word.strip(".,!?:;\"'()~")
    if not w:
        return 0
    if set(w) <= set(LAUGH_MARK + LAUGH_EMOJI):
        return min(3, len(w))
    if TYPED_LAUGH_RE.fullmatch(w):
        size = 1 + (len(w) >= 8) + (len(w) >= 14)          # "hahahahahahaha" is a bigger laugh than "haha"
        if w.isupper() and len(w) >= 3:                      # LMAO, HAHAHA
            size += 1
        return min(3, size)
    if is_laugh_emote(w) or w in LAUGH_EMOTES:
        return 1
    return 0


def read_laughs(text, settings):
    """Read laughing as a laugh: KEKW / LUL / lol / lmao / hahahaha / 😂 -> "ha ha ha!", "hehe" -> "hee hee".
    A message that's only laughing gets a bigger laugh the more it laughs; a laugh in a sentence is a short "haha"."""
    for e in LAUGH_EMOJI:                                    # "funny😂😂" -> "funny 😂😂"
        text = text.replace(e, f" {e} ")
    text = re.sub(rf"([{LAUGH_EMOJI}{LAUGH_MARK}])\s+(?=[{LAUGH_EMOJI}{LAUGH_MARK}])", r"\1", text)
    swapped = {str(k).strip().lower() for k, _ in (settings.get("word_swaps") or []) if str(k).strip()}
    words = text.split()
    out, run, laughed, giggled = [], 0, False, False   # run: size of the laugh being collected

    def strength(w):
        if w.strip(".,!?:;\"'()~").lower() in swapped:   # your own word swap for it wins
            return 0
        return laugh_strength(w)

    for w in words:
        n = strength(w)
        if n:
            run += n
            laughed = True
            continue
        if run:
            out.append(None)
            run = 0
        if GIGGLE_RE.fullmatch(w.strip(".,!?:;\"'()~")) and w.strip(".,!?:;\"'()~").lower() not in swapped:
            w = pick_laugh(GIGGLES) + ("!" if w.rstrip()[-1:] in "!." else "")
            giggled = True
        out.append(w)
    if not laughed and not giggled:
        return text
    if not [w for w in out if w is not None]:                # only laughing
        return pick_laugh(LAUGHS[min(3, max(1, run))])
    if run:
        out.append(None)
    said = []
    for i, w in enumerate(out):
        if w is not None:
            said.append(w)
        elif i == 0:
            said.append(pick_laugh(LAUGH_START))
        else:
            if said and said[-1][-1:].isalnum():
                said[-1] += ","
            said.append(pick_laugh(LAUGH_IN) + ("!" if i == len(out) - 1 else ","))
    return " ".join(said)


def looks_like_emote(name):
    """An emote name nobody would type as a normal word: peepoHappy, monkaS, catJAM, 4Head, KEKW, Sadge.
    Channels often have emotes called "no", "what", "nice" or "Clap" - those don't count, so real words
    in a sentence are never left out."""
    if not name or name in WORDLIKE_EMOTES:
        return False
    if name in COMMON_EMOTES or name in LAUGH_EMOTES:
        return True
    if re.search(r"[a-z][A-Z]", name) or "_" in name:                  # peepoHappy, monkaS, PogU, pepe_dance
        return True
    if re.search(r"\d", name) and re.search(r"[A-Za-z]", name):        # 4Head, 5Head
        return True
    if re.fullmatch(r"[A-Z][a-z]{2,}ge", name):                        # Sadge, Okayge, Bedge family
        return True
    if re.fullmatch(r"[A-Z]{3,}W", name) or re.fullmatch(r"[A-Z]{7,}", name):   # KEKW, PEPW, WAYTOODANK
        return True
    return False


def clean_message(text, settings, emotes_tag="", left_out=None):
    """Turn a chat message into what gets read. Words left out as emotes are added to `left_out` (a list)."""
    if settings.get("strip_emotes", True):
        text = strip_emote_ranges(text, emotes_tag,   # Twitch's own emotes: exact positions, always right
                                  laughs=settings.get("laugh_emotes", True))
        words = text.split()
        known = CHANNEL_EMOTES | COMMON_EMOTES | LAUGH_EMOTES

        def bare(w):
            return w.strip(".,!?:;\"'()")

        def emote(w):           # has an emote's name (could still be a normal word)
            return bare(w) in known

        def sure(w):            # has an emote's name and isn't a normal word
            return emote(w) and looks_like_emote(bare(w))

        # a message of nothing but emote names ("Clap KEKW") - but a lower-case word like "no" or "what" is a word
        only_emotes = bool(words) and any(sure(w) for w in words) and \
            all(sure(w) or (emote(w) and not bare(w).islower()) for w in words)
        laughing = settings.get("laugh_emotes", True)

        def laugh(w):           # a laughing emote, kept so it can be read as a real laugh below
            return laughing and emote(w) and is_laugh_emote(bare(w))

        if settings.get("say_emotes", False):   # read 7TV/BTTV/FFZ emote names out like words
            text = " ".join(re.sub(r"([a-z])([A-Z0-9])", r"\1 \2", bare(w)).replace("_", " ").lower()
                            if sure(w) and not laugh(w) else w for w in words)
        else:
            drop = [w for w in words if (sure(w) or only_emotes) and not laugh(w)]
            if left_out is not None:
                left_out.extend(bare(w) for w in drop)
            text = " ".join(w for w in words if not ((sure(w) or only_emotes) and not laugh(w)))
    if settings.get("laugh_emotes", True):
        text = read_laughs(text, settings)
    if settings.get("strip_emoji", True):
        text = EMOJI_RE.sub(" ", text)
    text = MENTION_RE.sub(lambda m: speakable_name(m.group(1)), text)   # "@some_guy" -> "some guy"
    if settings.get("replace_links", True):
        text = LINK_RE.sub(" link ", text)
    swaps = settings.get("word_swaps")
    if not isinstance(swaps, list):
        swaps = parse_replacements(settings.get("replacements", ""))
    for word, said in swaps:
        if not str(word).strip():
            continue
        text = re.sub(rf"(?<!\w){re.escape(str(word).strip())}(?!\w)", lambda _m, s=str(said): s, text, flags=re.I)
    text = REPEAT_RE.sub(lambda m: m.group(1) * 3, text)  # "AAAAAAAAAA" -> "AAA"
    if settings.get("expand_shorthand", True):
        text = re.sub(r"(?<![\w/])([A-Za-z0-9/]{1,5})(?![\w/])",
                      lambda m: SHORTHAND.get(m.group(1).lower(), m.group(1)), text)
    if settings.get("calm_caps", True):
        # some voices spell out ALL-CAPS words letter by letter; keep short ones like GG, LOL, OMG
        letters = [c for c in text if c.isalpha()]
        shouting = len(letters) >= 8 and sum(c.isupper() for c in letters) > 0.7 * len(letters)
        keep = {"GG", "GGS", "LOL", "OMG", "WTF", "TTS", "W", "L", "OK", "FPS", "PC", "AI", "TV", "UK", "US"}
        text = re.sub(r"\b[A-Z][A-Z']+\b", lambda m: m.group(0) if m.group(0) in keep or
                      (not shouting and len(m.group(0)) < 4) else m.group(0).lower(), text)
    # a word said over and over: three times is plenty
    text = re.sub(r"\b(\w+)(?:\s+\1\b){3,}", lambda m: " ".join([m.group(1)] * 3), text, flags=re.I)
    text = " ".join(text.split())
    limit = int(settings.get("max_chars", 200) or 0)
    if limit > 0 and len(text) > limit:
        cut = text[:limit]
        space = cut.rfind(" ")
        if space > limit // 2:
            cut = cut[:space]
        text = cut
    return text.strip()


def speakable_name(name):
    return re.sub(r"_+", " ", name).strip() or name


def edge_short_name(voice_id):
    """'en-GB-RyanNeural' -> 'Ryan', 'en-US-AndrewMultilingualNeural' -> 'Andrew Multilingual'."""
    core = voice_id.split("-", 2)[-1]
    if core.endswith("Neural"):
        core = core[: -len("Neural")]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", core) or voice_id


def voice_kind(voice_id):
    if voice_id.startswith(hq.PREFIX):
        return hq.TYPE
    if sv.is_ours(voice_id):
        return sv.kind_of(voice_id) or "Offline (Supertonic)"
    if voice_id.startswith(KOKORO_PREFIX):
        return "Offline (Kokoro)"
    if voice_id.startswith(WIN_PREFIX):
        return "Offline (Windows)"
    if voice_id.startswith(PIPER_PREFIX):
        return "Offline (Piper)"
    return "Online (Microsoft)"


# --------------------------------------------------------------------------- #
#  Twitch chat (anonymous, read-only - no login or API key needed)
# --------------------------------------------------------------------------- #

def unescape_tag(value):
    table = {"s": " ", ":": ";", "\\": "\\", "r": "\r", "n": "\n"}
    return re.sub(r"\\(.)", lambda m: table.get(m.group(1), m.group(1)), value)


def parse_irc_line(line):
    tags = {}
    if line.startswith("@"):
        raw, _, line = line[1:].partition(" ")
        for kv in raw.split(";"):
            k, _, v = kv.partition("=")
            tags[k] = unescape_tag(v)
    prefix = ""
    if line.startswith(":"):
        prefix, _, line = line[1:].partition(" ")
    if " :" in line:
        head, trailing = line.split(" :", 1)
        params = head.split() + [trailing]
    elif line.startswith(":"):
        params = [line[1:]]
    else:
        params = line.split()
    cmd = params[0] if params else ""
    return tags, prefix, cmd, params[1:]


def badge_list(tags):
    """The viewer's chat badges we care about, e.g. ['broadcaster', 'mod', 'sub']."""
    badges = tags.get("badges", "") or ""
    out = []
    for key, name in (("broadcaster/", "broadcaster"), ("moderator/", "mod"), ("vip/", "vip"),
                      ("subscriber/", "sub"), ("founder/", "sub")):
        if key in badges and name not in out:
            out.append(name)
    if tags.get("mod") == "1" and "mod" not in out:
        out.append("mod")
    if tags.get("subscriber") == "1" and "sub" not in out:
        out.append("sub")
    return out


SUB_EVENTS = {"sub": "sub", "resub": "resub", "subgift": "gift", "anonsubgift": "gift",
              "submysterygift": "giftbomb", "anonsubmysterygift": "giftbomb"}


def parse_usernotice(tags, params):
    """A sub / resub / gifted subs message from Twitch's chat, as a small dict (or None for other notices)."""
    kind = SUB_EVENTS.get(tags.get("msg-id", ""))
    if not kind:
        return None
    login = (tags.get("login") or "").lower()
    name = tags.get("display-name") or login or "Someone"
    if tags.get("msg-id", "").startswith("anon"):
        name = "Someone"
    months = tags.get("msg-param-cumulative-months") or tags.get("msg-param-months") or ""
    count = tags.get("msg-param-mass-gift-count") or ("1" if kind == "gift" else "")
    return {"kind": kind, "login": login, "name": name, "months": months, "count": count,
            "recipient": tags.get("msg-param-recipient-display-name") or "",
            "tier": {"2000": "tier 2", "3000": "tier 3", "Prime": "Prime"}.get(tags.get("msg-param-sub-plan", ""), ""),
            "message": params[1] if len(params) >= 2 else ""}


def parse_streamlabs(frame):
    """Donations from one Socket.IO text frame from Streamlabs ('42["event",{...}]'), as alert dicts."""
    if not frame.startswith("42"):
        return []
    try:
        name, data = json.loads(frame[2:])[:2]
    except (ValueError, TypeError):
        return []
    if name != "event" or not isinstance(data, dict) or data.get("type") != "donation":
        return []
    out = []
    for d in data.get("message") or []:
        if not isinstance(d, dict):
            continue
        amount = d.get("formatted_amount") or ""
        if not amount and d.get("amount") is not None:
            try:
                amount = f"{float(d['amount']):.2f} {d.get('currency') or ''}".strip()
            except (TypeError, ValueError):
                amount = str(d["amount"])
        out.append({"kind": "dono", "name": d.get("name") or d.get("from") or "Someone", "amount": amount,
                    "message": d.get("message") or ""})
    return out


GOOD_SESSION = 60          # seconds a connection has to last to count as one that worked


class StreamlabsSocket(threading.Thread):
    """Streamlabs' Socket API (donations). Socket.IO (Engine.IO 3) over a websocket, using aiohttp, which
    Chat TTS already has for the online voices."""
    URL = "wss://sockets.streamlabs.com/socket.io/?token={token}&EIO=3&transport=websocket"

    def __init__(self, token, events):
        super().__init__(daemon=True)
        self.token, self.events = token, events
        self.stop_flag = threading.Event()

    def stop(self):
        self.stop_flag.set()

    def run(self):
        import asyncio
        delay = 3
        while not self.stop_flag.is_set():
            began = time.time()
            try:
                asyncio.run(self.session())
                delay = 3
            except Exception as e:
                if self.stop_flag.is_set():
                    break
                if time.time() - began > GOOD_SESSION:      # it had been working: start again with a short wait
                    delay = 3
                self.events.put(("log", f"Streamlabs: lost connection ({str(e)[:80] or e.__class__.__name__}) - "
                                        f"retrying in {delay}s"))
            if self.stop_flag.wait(delay):
                break
            delay = min(delay * 2, 120)

    async def session(self):
        import aiohttp
        async with aiohttp.ClientSession() as http:
            async with http.ws_connect(self.URL.format(token=self.token), heartbeat=None, timeout=20) as ws:
                ping_every, last_ping = 25.0, time.time()
                announced, last_in = False, time.time()
                while not self.stop_flag.is_set():
                    try:
                        msg = await ws.receive(timeout=1.0)
                    except Exception:      # nothing arrived this second
                        msg = None
                    if msg is not None:
                        last_in = time.time()
                        if msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            raise ConnectionError("closed")
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            data = msg.data
                            if data.startswith("0{"):
                                try:
                                    ping_every = json.loads(data[1:]).get("pingInterval", 25000) / 1000
                                except ValueError:
                                    pass
                            elif data.startswith("40") and not announced:
                                announced = True
                                self.events.put(("log", "Streamlabs connected - donations will be read out"))
                            elif data.startswith("44"):
                                raise ConnectionError("Streamlabs didn't accept the Socket API token")
                            for ev in parse_streamlabs(data):
                                self.events.put(("event", ev))
                    if time.time() - last_ping >= ping_every:
                        await ws.send_str("2")
                        last_ping = time.time()
                    if time.time() - last_in > ping_every * 2 + 20:      # it answers every ping
                        raise ConnectionError("no reply from Streamlabs")


class TwitchChat(threading.Thread):
    HOST, PORT = "irc.chat.twitch.tv", 6697

    def __init__(self, channel, events):
        super().__init__(daemon=True)
        self.channel = channel
        self.events = events
        self.stop_flag = threading.Event()
        self.sock = None

    def stop(self):
        self.stop_flag.set()
        try:
            if self.sock:
                self.sock.close()
        except OSError:
            pass

    def status(self, text):
        self.events.put(("status", (self, text)))

    def run(self):
        delay = 2
        while not self.stop_flag.is_set():
            began = time.time()
            try:
                self.session()
                delay = 2
            except Exception as e:
                if self.stop_flag.is_set():
                    break
                if time.time() - began > GOOD_SESSION:      # it had been working: start again with a short wait
                    delay = 2
                self.status(f"Lost connection ({e}) - retrying in {delay}s")
            if self.stop_flag.wait(delay):
                break
            delay = min(delay * 2, 60)
        self.status("Not connected")

    def session(self):
        self.status(f"Connecting to #{self.channel}...")
        raw = socket.create_connection((self.HOST, self.PORT), timeout=15)
        sock = ssl.create_default_context().wrap_socket(raw, server_hostname=self.HOST)
        self.sock = sock
        sock.settimeout(1.0)

        def send(s):
            sock.sendall((s + "\r\n").encode("utf-8"))

        try:
            send("CAP REQ :twitch.tv/tags twitch.tv/commands")
            send("PASS SCHMOOPIIE")
            send(f"NICK justinfan{random.randint(10000, 99999)}")
            send(f"JOIN #{self.channel}")
            buf = b""
            last = asked = time.time()
            while not self.stop_flag.is_set():
                try:
                    data = sock.recv(4096)
                except socket.timeout:
                    quiet = time.time() - last
                    if quiet > 90:           # not even an answer to our own ping
                        raise ConnectionError("no reply from Twitch")
                    if quiet > 45 and time.time() - asked > 20:     # a quiet chat, or a dead connection?
                        asked = time.time()
                        send("PING :chimpanzee")
                    continue
                if not data:
                    raise ConnectionError("Twitch closed the connection")
                last = time.time()
                buf += data
                while b"\r\n" in buf:
                    line, buf = buf.split(b"\r\n", 1)
                    self.handle(line.decode("utf-8", "replace"), send)
        finally:
            sock.close()

    def handle(self, line, send):
        if not line:
            return
        if line.startswith("PING"):
            send("PONG" + line[4:])
            return
        tags, prefix, cmd, params = parse_irc_line(line)
        if cmd == "PRIVMSG" and len(params) >= 2:
            text = params[1]
            if text.startswith("\x01ACTION ") and text.endswith("\x01"):  # /me messages
                text = text[8:-1]
            login = prefix.split("!", 1)[0].lower()
            badges = tags.get("badges", "")
            is_mod = tags.get("mod") == "1" or "broadcaster/" in badges or "moderator/" in badges
            is_vip = is_mod or "vip/" in badges or tags.get("vip") == "1"
            is_sub = is_vip or tags.get("subscriber") == "1" or "subscriber/" in badges or "founder/" in badges
            m = {
                "login": login,
                "display": tags.get("display-name") or login,
                "text": text,
                "emotes": tags.get("emotes", ""),
                "color": tags.get("color", ""),
                "is_mod": is_mod, "is_vip": is_vip, "is_sub": is_sub,
                "badges": badge_list(tags),
                "bits": int(tags.get("bits") or 0) if str(tags.get("bits") or "").isdigit() else 0,
            }
            if tags.get("bits", "").isdigit():      # a cheer: read as a bits alert when that's switched on
                self.events.put(("event", {"kind": "bits", "login": login, "name": m["display"],
                                           "bits": int(tags["bits"]),
                                           "message": strip_cheers(text, int(tags["bits"]))}))
            self.events.put(("chat", m))
        elif cmd == "USERNOTICE":
            ev = parse_usernotice(tags, params)
            if ev:
                self.events.put(("event", ev))
        elif cmd == "JOIN" and prefix.lower().startswith("justinfan"):
            self.status(f"Connected - listening to #{self.channel}")
        elif cmd == "NOTICE" and params:
            self.status(f"Twitch says: {params[-1]}")
        elif cmd == "RECONNECT":
            raise ConnectionError("Twitch asked us to reconnect")


# --------------------------------------------------------------------------- #
#  Voices: Windows built-in
# --------------------------------------------------------------------------- #

def run_hidden(args, env_extra=None, timeout=60):
    env = dict(os.environ)
    env.update(env_extra or {})
    return subprocess.run(
        args, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def run_powershell(script, env_extra=None, timeout=30):
    return run_hidden(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                       "-Command", script], env_extra, timeout)


def list_windows_voices():
    if not IS_WINDOWS:
        return []
    script = ("Add-Type -AssemblyName System.Speech; "
              "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | "
              "Where-Object { $_.Enabled } | "
              "ForEach-Object { $_.VoiceInfo.Name + '|' + $_.VoiceInfo.Culture.Name + '|' + $_.VoiceInfo.Gender }")
    voices = []
    for line in run_powershell(script).stdout.splitlines():
        parts = line.strip().split("|")
        if len(parts) == 3 and parts[0]:
            voices.append(tuple(parts))
    return voices


WINDOWS_WORKER = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
[Console]::Out.WriteLine('READY'); [Console]::Out.Flush()
while ($true) {
  $line = [Console]::In.ReadLine()
  if ($line -eq $null) { break }
  try {
    $j = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line)) | ConvertFrom-Json
    $s.SelectVoice($j.voice)
    $s.Rate = [int]$j.rate
    $s.SetOutputToWaveFile($j.out)
    $s.Speak($j.text)
    $s.SetOutputToNull()
    [Console]::Out.WriteLine('OK')
  } catch {
    try { $s.SetOutputToNull() } catch {}
    [Console]::Out.WriteLine('ERR ' + ($_.Exception.Message -replace "`r|`n", ' '))
  }
  [Console]::Out.Flush()
}
"""


class WindowsVoices:
    """Keeps one hidden PowerShell running, so Windows voices start straight away."""

    def __init__(self):
        self.proc = None
        self.lock = threading.Lock()

    def start(self):
        encoded = base64.b64encode(WINDOWS_WORKER.encode("utf-16-le")).decode()
        self.proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            encoding="utf-8", errors="replace", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if self.read_line(30) != "READY":
            self.stop()
            raise RuntimeError("Windows voices didn't start")

    def read_line(self, timeout):
        proc = self.proc
        timer = threading.Timer(timeout, proc.kill)  # never hang the speaker
        timer.start()
        try:
            return proc.stdout.readline().strip()
        finally:
            timer.cancel()

    def stop(self):
        if self.proc:
            try:
                self.proc.kill()
            except OSError:
                pass
            self.proc = None

    def synth(self, text, voice_name, rate_percent, path):
        if not IS_WINDOWS:
            raise RuntimeError("Windows voices only work on Windows")
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self.start()
            job = {"voice": voice_name, "rate": max(-10, min(10, round(rate_percent / 10))), "out": path,
                   "text": text}
            self.proc.stdin.write(base64.b64encode(json.dumps(job).encode("utf-8")).decode() + "\n")
            self.proc.stdin.flush()
            reply = self.read_line(60 + len(text) // 40)
            if reply != "OK":
                if not reply:
                    self.stop()
                raise RuntimeError(reply[4:] if reply.startswith("ERR ") else "Windows voice failed")


# --------------------------------------------------------------------------- #
#  Voices: Piper (offline neural voices, downloaded once from Hugging Face)
# --------------------------------------------------------------------------- #

def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "ChatTTS/2"})
    return urllib.request.urlopen(req, timeout=timeout)


def split_piper_key(key):
    """'en_GB-northern_english_male-medium' -> ('en_GB', 'northern_english_male', 'medium')"""
    lang, rest = key.split("-", 1)
    name, quality = rest.rsplit("-", 1)
    return lang, name, quality


class PiperVoices:
    def __init__(self, folder):
        self.folder = folder
        self.catalog = {}
        self.lock = threading.Lock()
        self.loaded = {}
        os.makedirs(folder, exist_ok=True)

    def load_catalog(self):
        cache = os.path.join(self.folder, "voices.json")
        try:
            with http_get(PIPER_BASE + "voices.json?download=true", timeout=20) as r:
                raw = r.read()
            data = json.loads(raw)
            with open(cache, "wb") as f:
                f.write(raw)
        except Exception:
            if not os.path.exists(cache):
                raise
            with open(cache, encoding="utf-8") as f:
                data = json.load(f)
        self.catalog = data
        return data

    def model_path(self, key):
        return os.path.join(self.folder, key + ".onnx")

    def is_downloaded(self, key):
        p = self.model_path(key)
        return os.path.exists(p) and os.path.exists(p + ".json")

    def size_mb(self, key):
        files = self.catalog.get(key, {}).get("files", {})
        total = sum(v.get("size_bytes", 0) for k, v in files.items() if k.endswith(".onnx"))
        return round(total / 1_000_000) if total else None

    def download(self, key, progress=None):
        with self.lock:
            if self.is_downloaded(key):
                return
            lang, name, quality = split_piper_key(key)
            family = lang.split("_")[0]
            for ext in (".onnx.json", ".onnx"):
                url = f"{PIPER_BASE}{family}/{lang}/{name}/{quality}/{key}{ext}?download=true"
                dest = os.path.join(self.folder, key + ext)
                tmp = dest + ".part"
                with http_get(url, timeout=30) as r, open(tmp, "wb") as f:
                    total = int(r.headers.get("Content-Length") or 0)
                    done = 0
                    while True:
                        chunk = r.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        done += len(chunk)
                        if progress and ext == ".onnx":
                            progress(done, total)
                os.replace(tmp, dest)

    def synth(self, key, text, speaker, rate, path, progress=None):
        if not PIPER_INSTALLED:
            raise RuntimeError("Piper isn't installed")
        if not self.is_downloaded(key):
            self.download(key, progress)
        from piper import PiperVoice, SynthesisConfig  # loaded on first use (it's big)
        voice = self.loaded.get(key)
        if voice is None:
            if len(self.loaded) >= 6:  # keep memory use sensible
                self.loaded.pop(next(iter(self.loaded)))
            voice = PiperVoice.load(self.model_path(key))
            cfg = voice.config
            if (str(getattr(cfg, "phoneme_type", "")).lower().endswith("espeak")
                    and not str(getattr(cfg, "espeak_voice", "en")).startswith("en")):
                cfg.espeak_voice = "en-us"  # read English chat in English, with this voice's accent
            self.loaded[key] = voice
        base = getattr(voice.config, "length_scale", 1.0) or 1.0
        speed = max(0.5, min(2.0, 1 + rate / 100))
        speaker_id = None
        if getattr(voice.config, "num_speakers", 1) > 1:
            speaker_id = max(0, min(int(speaker or 0), voice.config.num_speakers - 1))
        cfg = SynthesisConfig(speaker_id=speaker_id, length_scale=base / speed)
        with wave.open(path, "wb") as wav_file:
            voice.synthesize_wav(text, wav_file, syn_config=cfg)


# --------------------------------------------------------------------------- #
#  Voices: Kokoro (best free offline voices, one download for all of them)
# --------------------------------------------------------------------------- #

def kokoro_label(spec):
    """'af_bella' -> 'Bella', 'af_bella+bm_george' -> 'Mix: Bella + George'"""
    names = [p.split("_", 1)[-1].title() for p in spec.split("+")]
    return names[0] if len(names) == 1 else "Mix: " + " + ".join(names)


class KokoroVoices:
    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.Lock()       # downloads
        self.load_lock = threading.Lock()  # loading the model
        self.model = None
        os.makedirs(folder, exist_ok=True)

    def path(self, name):
        return os.path.join(self.folder, name)

    def is_downloaded(self):
        return all(os.path.exists(self.path(f)) for f in KOKORO_FILES)

    def download(self, progress=None):
        with self.lock:
            if self.is_downloaded():
                return
            done_before = 0
            for name in KOKORO_FILES:
                dest = self.path(name)
                if os.path.exists(dest):
                    continue
                tmp = dest + ".part"
                with http_get(KOKORO_URL + name, timeout=30) as r, open(tmp, "wb") as f:
                    done = 0
                    while True:
                        chunk = r.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(done_before + done, KOKORO_DOWNLOAD_MB * 1_000_000)
                done_before += done
                os.replace(tmp, dest)

    def engine(self):
        with self.load_lock:
            if self.model is None:
                from kokoro_onnx import Kokoro  # loaded on first use (it's big)
                self.model = Kokoro(self.path(KOKORO_FILES[0]), self.path(KOKORO_FILES[1]))
            return self.model

    def voice_names(self):
        """Every voice in the downloaded voices file (all languages)."""
        if self.model is not None:
            return list(self.model.get_voices())
        if not self.is_downloaded():
            return []
        import numpy as np
        with np.load(self.path(KOKORO_FILES[1])) as data:
            return list(data.files)

    def synth(self, spec, text, rate, path, progress=None):
        if not KOKORO_INSTALLED:
            raise RuntimeError("Kokoro isn't installed")
        if not self.is_downloaded():
            self.download(progress)
        import numpy as np
        k = self.engine()
        parts = [p for p in spec.split("+") if p]
        voice = parts[0] if len(parts) == 1 else np.mean([k.get_voice_style(p) for p in parts], axis=0)
        # Chat is English, so everything is read as English - a Chinese or Hindi voice keeps its own accent.
        lang = "en-gb" if parts[0][:1] == "b" else "en-us"
        speed = max(0.5, min(2.0, 1 + rate / 100))
        samples, sample_rate = k.create(text, voice=voice, speed=speed, lang=lang)
        pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sample_rate)
            w.writeframes(pcm.tobytes())


# --------------------------------------------------------------------------- #
#  Voices: Microsoft online voices
# --------------------------------------------------------------------------- #

async def synth_edge(text, voice, rate, pitch, path):
    kwargs = dict(rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz")
    try:
        comm = edge_tts.Communicate(text, voice, connect_timeout=6, receive_timeout=20, max_retries=1, **kwargs)
    except TypeError:  # older/newer edge-tts without these options
        comm = edge_tts.Communicate(text, voice, **kwargs)
    await asyncio.wait_for(comm.save(path), timeout=25 + len(text) // 40)   # long messages take longer


# --------------------------------------------------------------------------- #
#  Playing audio (Windows' built-in player, handles mp3 and wav)
# --------------------------------------------------------------------------- #

def mci(command):
    buf = ctypes.create_unicode_buffer(256)
    err = ctypes.windll.winmm.mciSendStringW(command, buf, 255, None)
    if err:
        msg = ctypes.create_unicode_buffer(256)
        ctypes.windll.winmm.mciGetErrorStringW(err, msg, 255)
        raise RuntimeError(f"audio error: {msg.value}")
    return buf.value


def finish_sentence(text):
    """Offline voices (Piper, Kokoro) can swallow or cut short the last word when a message has no full stop,
    which chat almost never has - so give it one."""
    text = text.rstrip()
    if text and (text[-1].isalnum() or text[-1] in "'\")"):
        text += "."
    return text


def tidy_wav(path, target_db=-19.0):
    """Trim the silence before/after a message and bring it to the same loudness as the others,
    so a quiet voice isn't drowned out and a loud one doesn't blast. Mono 16-bit wav only."""
    import numpy as np
    try:
        with wave.open(path, "rb") as w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2:
                return
            sr = w.getframerate()
            a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype("float32") / 32768.0
    except (OSError, wave.Error, EOFError):
        return
    if a.size < sr // 10:
        return
    # Trim dead air, but gently: soft sounds like the "h" in "hmm" or a trailing "s" are very quiet,
    # and a tight cut clips them off the first and last word.
    peak = float(np.max(np.abs(a))) if a.size else 0.0
    loud = np.flatnonzero(np.abs(a) > max(0.002, min(0.006, 0.01 * peak)))
    if loud.size:
        a = a[max(0, loud[0] - int(0.08 * sr)):min(a.size, loud[-1] + int(0.2 * sr))]
    voiced = a[np.abs(a) > 0.006]
    rms = float(np.sqrt(np.mean(np.square(voiced)))) if voiced.size else 0.0
    if rms > 1e-4:
        gain = 10 ** ((target_db - 20 * np.log10(rms)) / 20)
        gain = min(max(gain, 0.3), 4.0, 0.97 / max(1e-6, float(np.max(np.abs(a)))) if a.size else 1.0)
        a = a * gain
    # A short lead-in: some sound devices (Bluetooth, HDMI, USB interfaces) take a moment to wake up for
    # each new clip and would otherwise eat the start of the first word.
    a = np.concatenate([np.zeros(int(0.12 * sr), dtype=a.dtype), a])
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(a, -1, 1) * 32767).astype("<i2").tobytes())


class Speaker:
    """Two workers: one makes audio (getting the next message ready early), one plays it."""

    def __init__(self, events, engines):
        self.events = events
        self.piper, self.kokoro, self.windows = engines[:3]
        self.sherpa = engines[3] if len(engines) > 3 else None
        self.hq = hq.HQVoices(self.sherpa)
        self.gate = None          # experimental: MicGate - wait for the streamer to stop talking
        self.even_volume = True   # same loudness for every voice
        self.speedup = False      # experimental: talk faster when there's a backlog
        self.jobs = queue.PriorityQueue()
        self.ready = queue.Queue(maxsize=2)  # clips made and waiting to play
        self.counter = itertools.count()
        self.skip_flag = threading.Event()
        self.generation = 0  # bumped by clear() so clips made before it are thrown away
        self.volume = 80
        self.speaking = False
        self.making = False
        self.edge_down_until = 0
        self.cache = collections.OrderedDict()  # previews: (voice settings, text) -> audio
        self.cache_lock = threading.Lock()
        self.offline_lock = threading.Lock()  # Kokoro/Piper make one clip at a time
        # previews play on their own, straight away; a new preview replaces the one playing
        self.preview_gen = 0
        self.preview_stop = threading.Event()
        self.preview_play_lock = threading.Lock()
        self.previewing = False
        self.prefetch_want = None
        self.prefetch_event = threading.Event()
        os.makedirs(TMP_DIR, exist_ok=True)
        for f in os.listdir(TMP_DIR):  # leftovers from last time
            try:
                os.remove(os.path.join(TMP_DIR, f))
            except OSError:
                pass

    def start(self):
        threading.Thread(target=self.make_loop, daemon=True).start()
        threading.Thread(target=self.play_loop, daemon=True).start()
        threading.Thread(target=self.prefetch_loop, daemon=True).start()

    # ----- previews ----- #
    def preview(self, text, entry, label=None):
        """Play now, replacing any preview that's playing or still being made."""
        self.preview_gen += 1
        gen = self.preview_gen
        self.preview_stop.set()
        threading.Thread(target=self.preview_worker, args=(gen, text, dict(entry), label), daemon=True).start()

    def stop_preview(self):
        self.preview_gen += 1
        self.preview_stop.set()

    def preview_worker(self, gen, text, entry, label):
        path = None
        try:
            path = self.cached_or_make(entry, text)
            if gen != self.preview_gen:
                return  # a newer preview was asked for while this one was being made
            with self.preview_play_lock:  # the previous preview stops within a few milliseconds
                if gen != self.preview_gen:
                    return
                self.preview_stop.clear()
                self.previewing = True
                self.events.put(("now", label))
                try:
                    self.play(path, stop=self.preview_stop, gain=int(entry.get("gain", 100) or 100))
                finally:
                    self.previewing = False
                    if gen == self.preview_gen:
                        self.events.put(("now", None))
        except Exception as e:
            if gen == self.preview_gen and e.__class__.__name__ != "NoAudioReceived":
                write_error_log(f"Preview failed: {entry.get('voice')}")
                self.events.put(("preview_failed", (entry.get("voice"), f"{e.__class__.__name__}: {e}")))
        finally:
            if path:
                self.remove(path)

    def prefetch(self, text, entry):
        """Get a preview ready in the background (e.g. when a voice is clicked), so playing it is instant."""
        self.prefetch_want = (text, dict(entry))
        self.prefetch_event.set()

    def prefetch_loop(self):
        while True:
            self.prefetch_event.wait()
            self.prefetch_event.clear()
            want, self.prefetch_want = self.prefetch_want, None
            if not want:
                continue
            text, entry = want
            try:
                if self.cache_key(entry, text) not in self.cache:
                    self.remove(self.cached_or_make(entry, text))
            except Exception:
                pass  # it'll be tried again (and reported) when it's actually played

    def cache_key(self, entry, text):
        return json.dumps([entry, text], sort_keys=True)

    def cached_or_make(self, entry, text):
        """Audio for a preview: from the cache if it's been made before."""
        key = self.cache_key(entry, text)
        with self.cache_lock:
            hit = self.cache.get(key)
            if hit:
                self.cache.move_to_end(key)
        if hit:
            data, ext = hit
            path = os.path.join(TMP_DIR, f"clip{next(self.counter)}{ext}")
            with open(path, "wb") as f:
                f.write(data)
            return path
        path = self.make_audio(entry, text)
        with open(path, "rb") as f:
            data = f.read()
        with self.cache_lock:
            self.cache[key] = (data, os.path.splitext(path)[1])
            while len(self.cache) > 60:
                self.cache.popitem(last=False)
        return path

    def say(self, text, entry, priority=1, fallback=None, cache=False, play=True, label=None, chat=False, gain=None):
        # priority 0 = previews (jump the queue), 1 = chat, 5 = warm-up
        # gain: % of the main volume for this message (the voice's own volume x the viewer's volume)
        if gain is None:
            gain = int(entry.get("gain", 100) or 100)
        self.jobs.put((priority, next(self.counter), {
            "text": text, "entry": dict(entry), "fallback": dict(fallback) if fallback else None,
            "cache": cache, "play": play, "label": label, "chat": chat, "gain": gain}))

    def warm_up(self, entry):
        """Load a voice's model in the background so its first real message is quick."""
        self.say("Hi.", entry, priority=5, play=False)

    def pending(self):
        return self.jobs.qsize() + self.ready.qsize() + (1 if self.making else 0)

    def skip(self):
        self.skip_flag.set()

    def clear(self):
        self.generation += 1
        try:
            while True:
                self.jobs.get_nowait()
        except queue.Empty:
            pass
        try:
            while True:
                item = self.ready.get_nowait()
                if item:
                    self.remove(item[0])
        except queue.Empty:
            pass

    def shutdown(self):
        self.hq.shutdown()
        self.clear()
        self.skip_flag.set()
        self.jobs.put((-1, next(self.counter), None))
        self.windows.stop()

    def log(self, text):
        self.events.put(("log", text))

    @staticmethod
    def remove(path):
        try:
            os.remove(path)
        except OSError:
            pass

    def make_audio(self, entry, text):
        voice = entry["voice"]
        text = finish_sentence(text)
        rate, pitch = int(entry.get("rate", 0)), int(entry.get("pitch", 0))
        n = next(self.counter)
        progress = lambda key: (lambda d, t: self.events.put(("download", (key, d, t))))
        if voice.startswith(hq.PREFIX):
            if not self.hq.installed():
                raise RuntimeError("the high-quality voices aren't installed (Add voices)")
            path = os.path.join(TMP_DIR, f"clip{n}.wav")
            self.hq.synth(voice, text, path)
        elif sv.is_ours(voice):
            path = os.path.join(TMP_DIR, f"clip{n}.wav")
            key = sv.model_of(voice)
            if not self.sherpa.is_downloaded(key):
                self.log(f"Downloading the {sv.MODELS[key]['label']} voices (one time only)...")
                self.sherpa.download(key, progress(key))
            with self.offline_lock:
                self.sherpa.synth(voice, text, rate, path, progress(key))
        elif voice.startswith(WIN_PREFIX):
            path = os.path.join(TMP_DIR, f"clip{n}.wav")
            self.windows.synth(text, voice[len(WIN_PREFIX):], rate, path)
        elif voice.startswith(KOKORO_PREFIX):
            path = os.path.join(TMP_DIR, f"clip{n}.wav")
            if not self.kokoro.is_downloaded():
                self.log("Downloading the Kokoro voices (one time only)...")
                self.kokoro.download(progress("kokoro"))
            with self.offline_lock:
                self.kokoro.synth(voice[len(KOKORO_PREFIX):], text, rate, path, progress("kokoro"))
        elif voice.startswith(PIPER_PREFIX):
            key = voice[len(PIPER_PREFIX):]
            path = os.path.join(TMP_DIR, f"clip{n}.wav")
            if not self.piper.is_downloaded(key):
                self.log(f"Downloading the offline voice '{key}' (one time only)...")
                self.piper.download(key, progress(key))
            with self.offline_lock:
                self.piper.synth(key, text, entry.get("speaker", 0), rate, path, progress(key))
        else:
            if edge_tts is None:
                raise RuntimeError("the online voice engine isn't installed")
            if time.time() < self.edge_down_until:
                raise RuntimeError("online voices aren't reachable right now")
            path = os.path.join(TMP_DIR, f"clip{n}.mp3")
            try:
                asyncio.run(synth_edge(text, voice, rate, pitch, path))
            except Exception as e:
                if e.__class__.__name__ != "NoAudioReceived":
                    self.edge_down_until = time.time() + 60  # stop waiting on it for a minute
                raise
        if self.even_volume and path.endswith(".wav"):
            tidy_wav(path)
        return path

    def cached_audio(self, job):
        key = self.cache_key(job["entry"], job["text"])
        with self.cache_lock:
            hit = self.cache.get(key)
            if hit:
                self.cache.move_to_end(key)
        if hit:
            data, ext = hit
            path = os.path.join(TMP_DIR, f"clip{next(self.counter)}{ext}")
            with open(path, "wb") as f:
                f.write(data)
            return key, path
        return key, None

    def make_loop(self):
        while True:
            _, _, job = self.jobs.get()
            if job is None:
                self.ready.put(None)
                break
            gen = self.generation
            entry, fallback = job["entry"], job["fallback"]
            if self.speedup and job["play"] and job.get("chat"):
                factor = xp.backlog_speed(self.pending() + 1)
                if factor > 1:  # e.g. 1.2x = 20% faster on top of the voice's own setting
                    extra = round((factor - 1) * 100)
                    entry = dict(entry, rate=int(entry.get("rate", 0)) + extra)
                    if fallback:
                        fallback = dict(fallback, rate=int(fallback.get("rate", 0)) + extra)
            self.making = True
            path = None
            try:
                key, path = self.cached_audio(job) if job["cache"] else (None, None)
                if path is None:
                    try:
                        path = self.make_audio(entry, job["text"])
                    except Exception as e:
                        if e.__class__.__name__ == "NoAudioReceived":
                            raise  # nothing speakable in the message (e.g. only emoji)
                        if not fallback or fallback["voice"] == entry["voice"]:
                            raise
                        self.log(f"'{entry['voice']}' didn't work ({str(e) or e.__class__.__name__})"
                                 " - used the backup voice")
                        path = self.make_audio(fallback, job["text"])
                    if job["cache"] and path:
                        with open(path, "rb") as f:
                            data = f.read()
                        with self.cache_lock:
                            self.cache[key] = (data, os.path.splitext(path)[1])
                            while len(self.cache) > 60:
                                self.cache.popitem(last=False)
            except Exception as e:
                if job["play"] and e.__class__.__name__ != "NoAudioReceived":
                    self.log(f"Couldn't speak that with {entry.get('voice')}: {str(e) or e.__class__.__name__}")
                path = None
            finally:
                self.making = False
            if path and job["play"] and gen == self.generation:
                self.ready.put((path, gen, job.get("label"), job.get("gain", 100)))  # waits if two are lined up
            elif path:
                self.remove(path)
            self.events.put(("queue", None))

    def play_loop(self):
        while True:
            item = self.ready.get()
            if item is None:
                break
            path, gen, label, gain = item
            if gen != self.generation:
                self.remove(path)
                continue
            while self.previewing and gen == self.generation:  # let a preview finish first
                time.sleep(0.05)
            self.skip_flag.clear()
            if self.gate and self.gate.talking():  # experimental: wait for the streamer to pause
                self.events.put(("now", "waiting for you to stop talking…"))
                self.gate.wait_quiet(self.skip_flag)
                self.skip_flag.clear()
            self.speaking = True
            self.events.put(("queue", None))
            self.events.put(("now", label))
            try:
                self.play(path, hold=lambda: self.previewing, gain=gain)
            except Exception as e:
                self.log(f"Couldn't play the audio: {e}")
            finally:
                self.speaking = False
                self.remove(path)
                self.events.put(("queue", None))
                if self.ready.empty():
                    self.events.put(("now", None))

    def play(self, path, stop=None, hold=None, gain=100):
        """Play a clip. `stop` ends it early (default: Skip); while `hold()` is true it's paused.
        gain: % of the main volume (per-voice and per-viewer volume), up to 200%."""
        stop = stop or self.skip_flag
        if not IS_WINDOWS:  # lets the app be tried on other systems without sound
            stop.wait(0.3)
            return
        alias = f"chattts{next(self.counter)}"
        mci(f'open "{path}" type mpegvideo alias {alias}')
        level = lambda: max(0, min(1000, int(int(self.volume) * 10 * max(0, min(200, int(gain))) / 100)))  # noqa: E731
        try:
            try:
                mci(f"setaudio {alias} volume to {level()}")
            except RuntimeError:
                pass
            try:
                length_ms = int(mci(f"status {alias} length"))
            except (RuntimeError, ValueError):
                length_ms = 60000
            mci(f"play {alias}")
            deadline = time.time() + length_ms / 1000 + 3
            volume = int(self.volume)
            time.sleep(0.05)
            while time.time() < deadline and not stop.is_set():
                if hold and hold():  # a preview started: pause this, carry on afterwards
                    paused_at = time.time()
                    try:
                        mci(f"pause {alias}")
                    except RuntimeError:
                        pass
                    while hold() and not stop.is_set():
                        time.sleep(0.05)
                    try:
                        mci(f"resume {alias}")
                    except RuntimeError:
                        pass
                    deadline += time.time() - paused_at
                    continue
                if mci(f"status {alias} mode") not in ("playing", "seeking", "not ready"):
                    break
                if int(self.volume) != volume:  # slider moved mid-message: change it straight away
                    volume = int(self.volume)
                    try:
                        mci(f"setaudio {alias} volume to {level()}")
                    except RuntimeError:
                        pass
                time.sleep(0.03)
        finally:
            try:
                mci(f"close {alias}")
            except RuntimeError:
                pass


# --------------------------------------------------------------------------- #
#  Small windows
# --------------------------------------------------------------------------- #

class VoiceDialog(tk.Toplevel):
    """Add or edit a viewer voice, with preview."""

    def __init__(self, app, title, voice_id, name="", rate=0, pitch=0, speaker=0, existing_name=None):
        super().__init__(app.root)
        self.app, self.voice_id, self.existing_name = app, voice_id, existing_name
        self.result = None
        self.title(title)
        self.transient(app.root)
        self.resizable(False, False)
        info = app.library_by_id.get(voice_id, {})
        self.speakers = int(info.get("speakers", 1) or 1)

        f = ttk.Frame(self, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Voice:").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Label(f, text=app.describe_voice(voice_id)).grid(row=0, column=1, columnspan=2, sticky="w")

        ttk.Label(f, text="Command name:").grid(row=1, column=0, sticky="w", pady=3)
        self.name_var = tk.StringVar(value=name)
        name_entry = ttk.Entry(f, textvariable=self.name_var, width=18)
        name_entry.grid(row=1, column=1, sticky="w")
        self.hint = ttk.Label(f, foreground="grey")
        self.hint.grid(row=2, column=1, columnspan=2, sticky="w")
        self.name_var.trace_add("write", lambda *_: self.update_hint())
        self.update_hint()

        row = 3
        self.speaker_var = tk.StringVar(value=str(int(speaker or 0) + 1))  # shown counting from 1
        if self.speakers > 1:
            ttk.Label(f, text="Person:").grid(row=row, column=0, sticky="w", pady=3)
            ttk.Spinbox(f, from_=1, to=self.speakers, increment=1, textvariable=self.speaker_var,
                        width=6).grid(row=row, column=1, sticky="w")
            ttk.Label(f, foreground="grey", text=f"this voice pack has {self.speakers} different people - "
                                                 "try a few!").grid(row=row, column=2, sticky="w")
            row += 1

        ttk.Label(f, text="Speed (%):").grid(row=row, column=0, sticky="w", pady=3)
        self.rate_var = tk.StringVar(value=str(rate))
        ttk.Spinbox(f, from_=-50, to=100, increment=5, textvariable=self.rate_var, width=6).grid(
            row=row, column=1, sticky="w")
        row += 1

        online = voice_kind(voice_id) == "Online (Microsoft)"
        ttk.Label(f, text="Pitch (Hz):").grid(row=row, column=0, sticky="w", pady=3)
        self.pitch_var = tk.StringVar(value=str(pitch) if online else "0")
        pitch_box = ttk.Spinbox(f, from_=-100, to=100, increment=5, textvariable=self.pitch_var, width=6)
        pitch_box.grid(row=row, column=1, sticky="w")
        if not online:
            pitch_box.state(["disabled"])
            ttk.Label(f, text="(only online voices can change pitch)", foreground="grey").grid(
                row=row, column=2, sticky="w")
        row += 1

        buttons = ttk.Frame(f)
        buttons.grid(row=row, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(buttons, text="▶ Preview", command=self.preview).pack(side="left", padx=3)
        ttk.Button(buttons, text="Save", command=self.save).pack(side="left", padx=3)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left", padx=3)

        self.bind("<Return>", lambda e: self.save())
        self.bind("<Escape>", lambda e: self.destroy())
        app.dark_title_bar(self)
        self.grab_set()
        name_entry.focus_set()
        self.wait_window()

    def update_hint(self):
        name = self.name_var.get().strip().lower() or "<name>"
        names = list(self.app.data["pack"])
        num = names.index(self.existing_name) + 1 if self.existing_name in names else len(names) + 1
        self.hint.config(text=f"Viewers type:  !voice {name}   or   !voice {num}")

    def values(self):
        try:
            rate = max(-50, min(100, int(float(self.rate_var.get()))))
            pitch = max(-100, min(100, int(float(self.pitch_var.get()))))
            speaker = max(0, min(self.speakers - 1, int(float(self.speaker_var.get())) - 1))
        except ValueError:
            messagebox.showerror(APP_NAME, "Speed, pitch and person need to be numbers.", parent=self)
            return None
        entry = {"voice": self.voice_id, "rate": rate, "pitch": pitch}
        if self.speakers > 1:
            entry["speaker"] = speaker
        return entry

    def preview(self):
        entry = self.values()
        if entry:
            self.app.preview(entry)

    def save(self):
        name = self.name_var.get().strip().lower()
        if not NAME_RE.match(name) or name in RESERVED_NAMES:
            messagebox.showerror(
                APP_NAME,
                "Use 1-20 letters, numbers, - or _ with no spaces.\n"
                "These names are taken by commands: " + ", ".join(sorted(RESERVED_NAMES)),
                parent=self)
            return
        if name in self.app.data["pack"] and name != self.existing_name:
            if not messagebox.askyesno(APP_NAME, f"'{name}' already exists. Replace it?", parent=self):
                return
        entry = self.values()
        if entry:
            self.result = (name, entry)
            self.destroy()


class ChooseDialog(tk.Toplevel):
    """Pick one item from a dropdown."""

    def __init__(self, app, title, prompt, options, current=None):
        super().__init__(app.root)
        self.result = None
        self.title(title)
        self.transient(app.root)
        self.resizable(False, False)
        f = ttk.Frame(self, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=prompt).pack(anchor="w")
        self.var = tk.StringVar(value=current if current in options else options[0])
        ttk.Combobox(f, textvariable=self.var, values=options, state="readonly", width=24).pack(anchor="w", pady=8)
        b = ttk.Frame(f)
        b.pack(anchor="e")
        ttk.Button(b, text="OK", command=self.ok).pack(side="left", padx=3)
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="left", padx=3)
        self.bind("<Return>", lambda e: self.ok())
        self.bind("<Escape>", lambda e: self.destroy())
        app.dark_title_bar(self)
        self.grab_set()
        self.wait_window()

    def ok(self):
        self.result = self.var.get()
        self.destroy()


# --------------------------------------------------------------------------- #
#  Main window
# --------------------------------------------------------------------------- #

class WordSwapsWindow(tk.Toplevel):
    """Edit the "say these differently" list, with a live preview."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("Say these differently - Chat TTS")
        self.transient(app.root)
        self.geometry(app.px(620, 560))
        self.minsize(520, 460)
        f = ttk.Frame(self, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="When chat types the word on the left, it's read out as the words on the right.",
                  font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(f, foreground="#8a8a8a", text="Capitals don't matter, and only whole words are swapped "
                                                "(\"lol\" won't change \"lollipop\").").pack(anchor="w", pady=(2, 8))

        self.tree = app.make_tree(f, [("word", "When chat says", 160), ("said", "Read it as", 360)], height=10)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Delete>", lambda e: self.remove())

        edit = ttk.Frame(f)
        edit.pack(fill="x", pady=(10, 0))
        self.word_var, self.said_var = tk.StringVar(), tk.StringVar()
        word_entry = ttk.Entry(edit, textvariable=self.word_var, width=16)
        word_entry.pack(side="left")
        ttk.Label(edit, text="  →  ").pack(side="left")
        said_entry = ttk.Entry(edit, textvariable=self.said_var)
        said_entry.pack(side="left", fill="x", expand=True)
        for e in (word_entry, said_entry):
            e.bind("<Return>", lambda ev: self.add())
        ttk.Button(edit, text="Add / update", style="Accent.TButton", command=self.add).pack(side="left", padx=(6, 0))
        Tip(said_entry, "Leave this empty to have the word skipped completely")

        row = ttk.Frame(f)
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="Remove", command=self.remove).pack(side="left")
        ttk.Button(row, text="Add common chat slang", command=self.add_common).pack(side="left", padx=6)
        ttk.Button(row, text="Clear all", command=self.clear_all).pack(side="left")

        test = ttk.LabelFrame(f, text="Try it", padding=10)
        test.pack(fill="x", pady=(14, 0))
        self.test_var = tk.StringVar(value="lol gg brb, ty for the raid")
        self.test_var.trace_add("write", lambda *_: self.update_preview())
        t = ttk.Frame(test)
        t.pack(fill="x")
        ttk.Entry(t, textvariable=self.test_var).pack(side="left", fill="x", expand=True)
        ttk.Button(t, text="▶  Hear it", command=self.hear).pack(side="left", padx=(6, 0))
        self.result_var = tk.StringVar()
        ttk.Label(test, textvariable=self.result_var, wraplength=560, justify="left").pack(anchor="w", pady=(8, 0))

        ttk.Button(f, text="Done", command=self.destroy).pack(anchor="e", pady=(12, 0))
        self.bind("<Escape>", lambda e: self.destroy())
        app.dark_title_bar(self)
        self.refresh()
        word_entry.focus_set()

    def swaps(self):
        return [list(p) for p in (self.app.s.get("word_swaps") or [])]

    def store(self, swaps):
        self.app.s["word_swaps"] = swaps
        self.app.save()
        self.app.update_swaps_button()
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for i, (word, said) in enumerate(self.swaps()):
            self.tree.insert("", "end", iid=str(i), values=(word, said or "(skipped)"))
        self.update_preview()

    def on_select(self, _=None):
        sel = self.tree.selection()
        if sel:
            word, said = self.swaps()[int(sel[0])]
            self.word_var.set(word)
            self.said_var.set(said)

    def add(self):
        word = self.word_var.get().strip()
        said = self.said_var.get().strip()
        if not word:
            return
        swaps = [p for p in self.swaps() if p[0].lower() != word.lower()]
        index = next((i for i, p in enumerate(self.swaps()) if p[0].lower() == word.lower()), len(swaps))
        swaps.insert(index, [word, said])
        self.store(swaps)
        self.word_var.set("")
        self.said_var.set("")

    def remove(self):
        sel = self.tree.selection()
        if sel:
            swaps = self.swaps()
            del swaps[int(sel[0])]
            self.store(swaps)

    def add_common(self):
        have = {p[0].lower() for p in self.swaps()}
        self.store(self.swaps() + [list(p) for p in COMMON_SWAPS if p[0].lower() not in have])

    def clear_all(self):
        if messagebox.askyesno(APP_NAME, "Remove every word swap?", parent=self):
            self.store([])

    def update_preview(self):
        text = self.test_var.get()
        result = clean_message(text, dict(self.app.s, max_chars=0)) if text.strip() else ""
        self.result_var.set(f"Read out as:  {result}" if text.strip() else "")

    def hear(self):
        text = clean_message(self.test_var.get(), dict(self.app.s, max_chars=0))
        voice = self.app.data["pack"].get(self.app.s.get("default_voice"))
        if text and voice:
            self.app.speaker.preview(text, voice, label="word swap test")


class SavedDialog(tk.Toplevel):
    """Says exactly where a file went, with buttons to open it or show it in its folder."""

    def __init__(self, app, path):
        super().__init__(app.root)
        self.title(APP_NAME)
        self.transient(app.root)
        self.resizable(False, False)
        f = ttk.Frame(self, padding=16)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Saved!", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(f, text=os.path.normpath(path), wraplength=460, justify="left").pack(anchor="w", pady=(6, 14))
        b = ttk.Frame(f)
        b.pack(fill="x")
        ttk.Button(b, text="Open file", style="Accent.TButton",
                   command=lambda: (os.startfile(path) if IS_WINDOWS else None, self.destroy())).pack(side="left")
        ttk.Button(b, text="Show in folder", command=lambda: (self.show_in_folder(path), self.destroy())).pack(
            side="left", padx=6)
        ttk.Button(b, text="OK", command=self.destroy).pack(side="right")
        self.bind("<Escape>", lambda e: self.destroy())
        app.dark_title_bar(self)

    @staticmethod
    def show_in_folder(path):
        if IS_WINDOWS:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])


class Tip:
    """Small help text that appears when the mouse rests on a widget."""

    def __init__(self, widget, text):
        self.widget, self.text, self.win, self.job = widget, text, None, None
        widget.bind("<Enter>", self.schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")

    def schedule(self, _=None):
        self.job = self.widget.after(600, self.show)

    def show(self):
        if self.win or not self.widget.winfo_exists():
            return
        x = self.widget.winfo_rootx() + 10
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.win = tk.Toplevel(self.widget)
        self.win.wm_overrideredirect(True)
        self.win.wm_geometry(f"+{x}+{y}")
        tk.Label(self.win, text=self.text, bg="#323232", fg="#ffffff", padx=8, pady=4, wraplength=340,
                 justify="left", font=("Segoe UI", 9)).pack()

    def hide(self, _=None):
        if self.job:
            self.widget.after_cancel(self.job)
            self.job = None
        if self.win:
            self.win.destroy()
            self.win = None


RECOMMENDED = [("neerja", "Indian English woman  ·  online  ·  the SpeechChat voice"),
               ("heart", "American woman  ·  offline  ·  top quality"), ("bella", "American woman  ·  offline"),
               ("michael", "American man  ·  offline"), ("fenrir", "American man  ·  offline"),
               ("george", "British man  ·  offline"), ("emma", "British woman  ·  offline"),
               ("andrew", "American man  ·  online"), ("ava", "American woman  ·  online"),
               ("ryan", "British man  ·  online")]


class SetupWizard(tk.Toplevel):
    """Three quick steps: channel, main voice, done."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("Welcome to Chat TTS")
        self.transient(app.root)
        self.resizable(False, False)
        self.geometry(app.px(620, 580))
        self.channel_var = tk.StringVar(value=app.s.get("channel", ""))
        default = app.s.get("default_voice")
        self.voice_var = tk.StringVar(value=default if default in app.data["pack"] else next(iter(app.data["pack"])))
        self.connect_var = tk.BooleanVar(value=True)

        nav = ttk.Frame(self, padding=(28, 0, 28, 22))
        nav.pack(side="bottom", fill="x")
        self.step_var = tk.StringVar()
        ttk.Label(nav, textvariable=self.step_var, foreground="#8a8a8a").pack(side="left")
        self.next_btn = ttk.Button(nav, text="Next", style="Accent.TButton", width=12, command=self.next)
        self.next_btn.pack(side="right")
        self.back_btn = ttk.Button(nav, text="Back", width=10, command=lambda: self.show(self.step - 1))
        self.back_btn.pack(side="right", padx=8)
        self.body = ttk.Frame(self, padding=(28, 24, 28, 10))
        self.body.pack(fill="both", expand=True)
        self.protocol("WM_DELETE_WINDOW", lambda: self.finish(skipped=True))
        self.bind("<Return>", lambda e: self.next())
        self.show(0)
        self.grab_set()

    def heading(self, text, sub):
        ttk.Label(self.body, text=text, font=("Segoe UI", 15, "bold")).pack(anchor="w")
        ttk.Label(self.body, text=sub, wraplength=560, justify="left").pack(anchor="w", pady=(8, 18))

    def show(self, step):
        self.step = step
        for w in self.body.winfo_children():
            w.destroy()
        self.step_var.set(f"Step {step + 1} of 3")
        self.back_btn.state(["disabled"] if step == 0 else ["!disabled"])
        self.next_btn.config(text="Finish" if step == 2 else "Next")

        if step == 0:
            self.heading("Welcome to Chat TTS",
                         "It reads your Twitch chat out loud, and every viewer can pick their own voice. "
                         "Setting it up takes about a minute.")
            ttk.Label(self.body, text="What's your Twitch channel?", font=("Segoe UI", 10, "bold")).pack(anchor="w")
            entry = ttk.Entry(self.body, textvariable=self.channel_var, width=30, font=("Segoe UI", 12))
            entry.pack(anchor="w", pady=8)
            entry.focus_set()
            ttk.Label(self.body, foreground="#8a8a8a",
                      text="The part after twitch.tv/  - for twitch.tv/shroud you'd type shroud").pack(anchor="w")
            self.error = ttk.Label(self.body, foreground="#d13438")
            self.error.pack(anchor="w", pady=(10, 0))
        elif step == 1:
            self.heading("Pick the main voice",
                         "Everyone gets this voice until they choose their own. Press ▶ to hear one. "
                         "You can change it any time.")
            pack = self.app.data["pack"]
            options = ([(n, d) for n, d in RECOMMENDED if n in pack and not pack[n].get("disabled")]
                       or [(n, "") for n in list(pack)[:9] if not pack[n].get("disabled")])
            for name, desc in options:
                row = ttk.Frame(self.body)
                row.pack(fill="x", pady=2)
                ttk.Button(row, text="▶", width=3,
                           command=lambda n=name: self.app.preview(
                               pack[n], "Hi chat! This is how I'll read your messages.")).pack(side="left")
                ttk.Radiobutton(row, text=name, variable=self.voice_var, value=name, width=10).pack(
                    side="left", padx=(10, 0))
                ttk.Label(row, text=desc, foreground="#8a8a8a").pack(side="left")
            ttk.Label(self.body, textvariable=self.app.dl_text_var, foreground="#8a8a8a").pack(anchor="w", pady=(10, 0))
        else:
            channel = self.channel_var.get().strip()
            self.heading("You're all set!", "Here's what to tell your viewers:")
            tips = ("•  Type  !voice 3  or  !voice heart  to pick a voice\n"
                    "•  Mods can type  !skip  to skip a message, and  !tts off  /  !tts on\n\n"
                    "And for you:\n"
                    "•  OBS picks the voices up through Desktop Audio - nothing to set up\n"
                    "•  Voices tab → \"Copy list for viewers\" gives you the numbered list to put in a panel\n"
                    "•  The Live tab has a \"Try it\" box to test without going live")
            ttk.Label(self.body, text=tips, justify="left", wraplength=560).pack(anchor="w")
            ttk.Checkbutton(self.body, text=f"Connect to #{channel} now", variable=self.connect_var).pack(
                anchor="w", pady=(22, 0))

    def clean_channel(self):
        return self.channel_var.get().strip().rstrip("/").rsplit("/", 1)[-1].lstrip("#").lower()

    def next(self):
        if self.step == 0:
            ch = self.clean_channel()
            if not re.fullmatch(r"[a-z0-9_]{3,25}", ch):
                self.error.config(text="That doesn't look like a Twitch channel name - check the spelling.")
                return
            self.channel_var.set(ch)
        if self.step == 2:
            self.finish()
        else:
            self.show(self.step + 1)

    def finish(self, skipped=False):
        app = self.app
        app.s["setup_done"] = True
        if not skipped:
            app.s["channel"] = self.clean_channel()
            app.channel_var.set(app.s["channel"])
            app.s["default_voice"] = self.voice_var.get()
            app.refresh_pack()
            app.log(f"All set! The main voice is {app.s['default_voice']}.", "sys")
        app.save()
        self.grab_release()
        self.destroy()
        if not skipped and self.connect_var.get() and not app.chat:
            app.toggle_connect()


class App:
    def __init__(self, root, parent=None, host=None):
        """On its own: App(tk.Tk()).  Inside Chimpanzee: App(root, notebook_page, host=reel_studio_app)."""
        self.root = root
        self.host = host
        self.embedded = host is not None
        self.parent = parent or root
        if self.embedded:
            bring_over_standalone()
        self.data = load_data()
        self.s = self.data["settings"]
        self.events = queue.Queue()
        self.chat = None
        self.library = []
        self.library_by_id = {}
        self.sources_loaded = set()
        self.last_spoke = {}
        self.downloading = set()
        self.piper = PiperVoices(os.path.join(VOICES_DIR, "piper"))
        self.kokoro = KokoroVoices(os.path.join(VOICES_DIR, "kokoro"))
        self.windows = WindowsVoices()
        self.sherpa = sv.SherpaVoices(os.path.join(VOICES_DIR, "sherpa"))
        self.spam = xp.SpamFilter()
        self.spoken = xp.SpokenLog(os.path.join(DATA_DIR, "spoken_log.jsonl"))
        self.last_reader = (None, 0)

        self.speaker = Speaker(self.events, (self.piper, self.kokoro, self.windows, self.sherpa))
        self.speaker.volume = self.s["volume"]
        self.speaker.start()

        if not self.embedded:
            root.title(APP_NAME)
            root.geometry("1060x720")
            root.minsize(880, 600)
            root.report_callback_exception = self.report_error
            self.set_icon()
        self.apply_theme()
        self.build_ui()
        self.apply_theme()
        self.fix_default_voice()
        self.refresh_pack()
        self.refresh_viewers()
        self.log(("Chat TTS is now part of Chimpanzee. " if self.embedded else "") +
                 "Welcome! Viewers pick a voice with !voice <number> or !voice <name>. "
                 "Hover over anything for a quick explanation.", "sys")

        threading.Thread(target=self.load_library, daemon=True).start()
        root.after(100, self.poll_events)
        if not self.embedded:
            root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.apply_experimental()
        self.hotkeys = None
        self.apply_hotkeys()
        if self.s.get("auto_connect") and self.s.get("channel"):
            root.after(300, self.toggle_connect)
        root.after(600, self.maybe_run_setup)
        if self.s.get("auto_update") and time.time() - float(self.s.get("last_update_check", 0)) > 86400:
            root.after(5000, lambda: self.update_engine(quiet=True))

    def set_icon(self):
        ico = os.path.join(APP_DIR, "chat_tts.ico")
        if IS_WINDOWS and os.path.exists(ico):
            try:
                self.root.iconbitmap(ico)
            except tk.TclError:
                pass

    # ----- look and feel ------------------------------------------------------ #

    def windows_prefers_dark(self):
        if not IS_WINDOWS:
            return False
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
        except OSError:
            return False

    def apply_theme(self):
        if self.embedded:  # Chimpanzee sets the look; just match the bits ttk doesn't cover
            self.dark = bool(self.host.is_dark())
            for w in (getattr(self, "library_win", None), getattr(self, "setup_win", None)):
                if w is not None and w.winfo_exists():
                    w.configure(bg=ttk.Style(self.root).lookup("TFrame", "background") or "#f0f0f0")
                    self.dark_title_bar(w)
            bg = ttk.Style(self.root).lookup("TFrame", "background") or ("#202020" if self.dark else "#f0f0f0")
            if hasattr(self, "status_dot"):
                self.status_dot.configure(bg=bg)
            if hasattr(self, "log_text"):
                self.style_text(self.log_text)
            for m in getattr(self, "menus", []):
                if self.dark:
                    m.configure(bg="#2b2b2b", fg="#e8e8e8", activebackground="#2f5f9f", activeforeground="#ffffff")
                else:
                    m.configure(**m.light_colours)
            return
        choice = self.s.get("theme", "System")
        dark = choice == "Dark" or (choice == "System" and self.windows_prefers_dark())
        self.dark = dark
        style = ttk.Style(self.root)
        if not hasattr(self, "light_theme"):  # the normal Windows look
            self.light_theme = "vista" if "vista" in style.theme_names() else style.theme_use()
        if dark:
            style.theme_use("clam")
            self.dark_styles(style)
        else:
            style.theme_use(self.light_theme)
            style.configure("Accent.TButton", font=("Segoe UI", 9, "bold"))
        bg = style.lookup("TFrame", "background") or ("#202020" if dark else "#f0f0f0")
        for w in (self.root, getattr(self, "library_win", None), getattr(self, "setup_win", None)):
            if w is not None and w.winfo_exists():
                w.configure(bg=bg)
                self.dark_title_bar(w)
        if hasattr(self, "status_dot"):
            self.status_dot.configure(bg=bg)
        if hasattr(self, "log_text"):
            self.style_text(self.log_text)
        for m in getattr(self, "menus", []):
            if dark:
                m.configure(bg="#2b2b2b", fg="#e8e8e8", activebackground="#2f5f9f", activeforeground="#ffffff")
            else:
                m.configure(**m.light_colours)

    def dark_styles(self, style):
        """A dark version of the plain look."""
        BG, PANEL, FG, BORDER, SEL, BTN, HOVER = ("#202020", "#2b2b2b", "#e8e8e8", "#3c3c3c", "#2f5f9f",
                                                  "#333333", "#3f3f3f")
        style.configure(".", background=BG, foreground=FG, fieldbackground=PANEL, bordercolor=BORDER,
                        lightcolor=BORDER, darkcolor=BORDER, troughcolor=PANEL, focuscolor=SEL,
                        selectbackground=SEL, selectforeground="#ffffff", insertcolor=FG, arrowcolor=FG)
        style.map(".", foreground=[("disabled", "#6a6a6a")], background=[("disabled", BG)])
        style.configure("TButton", background=BTN, padding=(8, 3))
        style.map("TButton", background=[("pressed", "#2a2a2a"), ("active", HOVER)])
        style.configure("Accent.TButton", background=SEL, font=("Segoe UI", 9, "bold"))
        style.map("Accent.TButton", background=[("pressed", "#285490"), ("active", "#3a6fb5")])
        style.configure("TMenubutton", background=BTN, padding=(8, 3))
        style.map("TMenubutton", background=[("active", HOVER)])
        for w in ("TEntry", "TSpinbox", "TCombobox"):
            style.configure(w, fieldbackground=PANEL, foreground=FG, background=BTN, insertcolor=FG)
        style.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", FG)],
                  selectbackground=[("readonly", PANEL)], selectforeground=[("readonly", FG)])
        style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG, rowheight=22)
        style.map("Treeview", background=[("selected", SEL)], foreground=[("selected", "#ffffff")])
        style.configure("Treeview.Heading", background=BTN, foreground=FG, relief="flat")
        style.map("Treeview.Heading", background=[("active", HOVER)])
        style.configure("TNotebook", background=BG, bordercolor=BORDER)
        style.configure("TNotebook.Tab", background=BTN, foreground="#b0b0b0", padding=(10, 3))
        style.map("TNotebook.Tab", background=[("selected", BG), ("active", HOVER)],
                  foreground=[("selected", FG)])
        style.configure("TLabelframe", background=BG, bordercolor=BORDER)
        style.configure("TLabelframe.Label", background=BG, foreground=FG)
        for w in ("TCheckbutton", "TRadiobutton"):
            style.configure(w, background=BG, foreground=FG, indicatorbackground=PANEL, indicatorforeground=FG)
            style.map(w, background=[("active", BG)], indicatorbackground=[("selected", SEL), ("active", HOVER)])
        style.configure("TScrollbar", background="#5a5a5a", troughcolor=BG, bordercolor=BG, arrowcolor=FG,
                        lightcolor="#5a5a5a", darkcolor="#5a5a5a")
        style.map("TScrollbar", background=[("active", "#7a7a7a")])
        style.configure("Horizontal.TScale", background="#c8c8c8", troughcolor="#4a4a4a", bordercolor="#6a6a6a",
                        lightcolor="#e0e0e0", darkcolor="#8a8a8a")
        style.map("Horizontal.TScale", background=[("active", "#ffffff")])
        style.configure("Horizontal.TProgressbar", background=SEL, troughcolor=PANEL)
        self.root.option_add("*TCombobox*Listbox.background", PANEL)
        self.root.option_add("*TCombobox*Listbox.foreground", FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", SEL)

    def style_text(self, widget):
        widget.configure(bg="#1f1f1f" if self.dark else "#fbfbfb", fg="#f3f3f3" if self.dark else "#1b1b1b",
                         insertbackground="#f3f3f3" if self.dark else "#1b1b1b",
                         selectbackground="#2f5f9f" if self.dark else "#bcd6ff")
        widget.tag_configure("sys", foreground="#9a9a9a" if self.dark else "#7a7a7a")
        widget.tag_configure("voice", foreground="#6fb1ff" if self.dark else "#1f63d6")

    def dark_title_bar(self, window):
        """Match the window's title bar to dark mode on Windows 10/11."""
        if not IS_WINDOWS:
            return
        try:
            window.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
            value = ctypes.c_int(1 if self.dark else 0)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (newer, older builds)
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), 4) == 0:
                    break
        except Exception:
            pass

    # ----- layout ---------------------------------------------------------- #

    def build_ui(self):
        try:
            from reelstudio.ui.fastnb import FastNotebook
            nb = FastNotebook(self.parent)
        except Exception:
            nb = ttk.Notebook(self.parent)
        nb.pack(fill="both", expand=True, padx=0 if self.embedded else 8, pady=4 if self.embedded else 8)
        self.notebook = nb
        self.build_live_tab(nb)
        self.build_pack_tab(nb)
        self.build_viewers_tab(nb)
        self.build_settings_tab(nb)
        self.build_library_window()

    def build_live_tab(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  Live  ")

        top = ttk.Frame(tab)
        top.pack(fill="x")
        ttk.Label(top, text="Twitch channel").pack(side="left")
        self.channel_var = tk.StringVar(value=self.s["channel"])
        channel_entry = ttk.Entry(top, textvariable=self.channel_var, width=22)
        channel_entry.pack(side="left", padx=8)
        channel_entry.bind("<Return>", lambda e: self.toggle_connect())
        self.connect_btn = ttk.Button(top, text="Connect", style="Accent.TButton", width=12,
                                      command=self.toggle_connect)
        self.connect_btn.pack(side="left")
        self.status_dot = tk.Label(top, text="●", font=("Segoe UI", 14), fg="#9a9a9a", bd=0)
        self.status_dot.pack(side="left", padx=(14, 4))
        self.status_var = tk.StringVar(value="Not connected")
        ttk.Label(top, textvariable=self.status_var).pack(side="left")
        Tip(channel_entry, "Your Twitch channel name - the bit after twitch.tv/")
        if self.embedded:  # the clips viewers make, gathered for review
            row = ttk.Frame(tab)
            row.pack(fill="x", pady=(8, 0))
            ttk.Label(row, text="Clips viewers make").pack(side="left")
            self.collect_var = tk.BooleanVar(value=bool(self.host.settings.get("collect_stream_clips", True)))
            cc = ttk.Checkbutton(row, text="Gather them when my stream ends", variable=self.collect_var,
                                 command=lambda: self.host.settings.set("collect_stream_clips",
                                                                        bool(self.collect_var.get())))
            cc.pack(side="left", padx=(10, 12))
            Tip(cc, "Checks every 2 minutes whether you're live. When the stream ends it downloads the clips viewers "
                    "made, makes their reels (nothing is posted) and opens them for you to review.")
            review = ttk.Button(row, text="Review them…", command=lambda: self.host.stream_watch.collect_now(
                self.channel_var.get().strip() or self.s.get("channel")))
            review.pack(side="left")
            Tip(review, "Looks for new clips from this stream (or your last one), then opens them: watch the reels, "
                        "tick the good ones, post them")

        controls = ttk.Frame(tab)
        controls.pack(fill="x", pady=(12, 6))
        self.paused_var = tk.BooleanVar(value=False)
        self.pause_btn = ttk.Button(controls, text="⏸  Pause TTS", width=15, command=self.toggle_pause)
        self.pause_btn.pack(side="left")
        Tip(self.pause_btn, "Stop reading chat for now (mods can type !tts off / !tts on)")
        skip_btn = ttk.Button(controls, text="⏭  Skip", width=10, command=self.skip)
        skip_btn.pack(side="left", padx=(6, 0))
        Tip(skip_btn, "Skip the message being read (mods can type !skip)")
        self.hotkey_var = tk.StringVar()
        hk = ttk.Label(controls, textvariable=self.hotkey_var, style="Hotkey.TLabel", cursor="hand2")
        hk.pack(side="left", padx=(2, 6))
        hk.bind("<Button-1>", lambda e: self.open_hotkeys())
        Tip(hk, "Keyboard shortcuts that work anywhere, even in a game. Click to change them.")
        clear_btn = ttk.Button(controls, text="Clear queue", command=self.clear_queue)
        clear_btn.pack(side="left")
        Tip(clear_btn, "Throw away the messages waiting to be read")
        self.queue_var = tk.StringVar(value="Nothing waiting")
        ttk.Label(controls, textvariable=self.queue_var).pack(side="left", padx=14)
        self.volume_var = tk.IntVar(value=self.s["volume"])
        self.volume_text = tk.StringVar(value=f"{self.s['volume']}%")
        ttk.Label(controls, textvariable=self.volume_text, width=5).pack(side="right")
        ttk.Scale(controls, from_=0, to=100, variable=self.volume_var, length=160,
                  command=self.on_volume).pack(side="right", padx=(0, 6))
        ttk.Label(controls, text="Volume").pack(side="right", padx=6)

        self.now_var = tk.StringVar(value="Speaking: —")
        ttk.Label(tab, textvariable=self.now_var, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(4, 6))

        # shown only while spotlight mode is on
        self.spot_frame = ttk.Frame(tab)
        self.spot_var = tk.StringVar()
        ttk.Label(self.spot_frame, textvariable=self.spot_var, foreground="#d08700",
                  font=("Segoe UI", 10, "bold")).pack(side="left")
        ttk.Button(self.spot_frame, text="Turn spotlight off", command=self.spotlight_off).pack(side="left", padx=10)

        # shown only while voices are downloading
        self.dl_frame = ttk.Frame(tab)
        self.dl_text_var = tk.StringVar()
        ttk.Label(self.dl_frame, textvariable=self.dl_text_var).pack(side="left")
        self.dl_bar = ttk.Progressbar(self.dl_frame, maximum=100, length=260)
        self.dl_bar.pack(side="left", padx=10)

        log_frame = ttk.Frame(tab)
        log_frame.pack(fill="both", expand=True)
        self.log_frame = log_frame
        self.live_tab = tab
        self.log_text = tk.Text(log_frame, wrap="word", height=10, state="disabled", font=("Segoe UI", 10),
                                relief="flat", bd=0, highlightthickness=0, padx=10, pady=8)
        sb = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)
        self.log_text.tag_configure("name", font=("Segoe UI", 10, "bold"))
        self.style_text(self.log_text)

        test = ttk.Frame(tab)
        test.pack(fill="x", pady=(10, 0))
        ttk.Label(test, text="Try it:").pack(side="left")
        self.test_user_var = tk.StringVar(value="testviewer")
        user_entry = ttk.Entry(test, textvariable=self.test_user_var, width=13)
        user_entry.pack(side="left", padx=(6, 6))
        Tip(user_entry, "Pretend to be this viewer")
        self.test_msg_var = tk.StringVar(value="!voice 2")
        test_entry = ttk.Entry(test, textvariable=self.test_msg_var)
        test_entry.pack(side="left", fill="x", expand=True)
        test_entry.bind("<Return>", lambda e: self.send_test())
        Tip(test_entry, "Type a chat message or a command like !voice 3 - works without going live")
        ttk.Button(test, text="Send", command=self.send_test).pack(side="left", padx=(6, 0))

    def make_tree(self, parent, columns, height=None):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings", selectmode="browse")
        if height:
            tree.configure(height=height)
        for col, text, width in columns:
            tree.heading(col, text=text)
            tree.column(col, width=width, anchor="w", stretch=col not in ("num",))
        sb = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return tree

    def build_pack_tab(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  Voices  ")

        top = ttk.Frame(tab)
        top.pack(fill="x", pady=(0, 8))
        ttk.Label(top, text="Viewers pick a voice by typing  !voice 3  or  !voice heart",
                  font=("Segoe UI", 10, "bold")).pack(side="left")
        self.pack_search_var = tk.StringVar()
        self.pack_search_var.trace_add("write", lambda *_: self.refresh_pack())
        search = ttk.Entry(top, textvariable=self.pack_search_var, width=20)
        search.pack(side="right")
        ttk.Label(top, text="Search").pack(side="right", padx=6)

        self.pack_tree = self.make_tree(tab, [("num", "#", 50), ("name", "Name", 120), ("voice", "Voice", 300),
                                              ("type", "Type", 150), ("note", "Notes", 230)])
        self.pack_tree.bind("<Double-1>", lambda e: self.preview_pack())
        self.pack_tree.bind("<<TreeviewSelect>>", lambda e: self.schedule_prefetch(
            self.pack_tree, lambda iid: self.data["pack"].get(iid)))
        self.pack_tree.bind("<Return>", lambda e: self.edit_pack())
        self.pack_tree.bind("<space>", lambda e: self.preview_pack())
        self.pack_tree.bind("<Delete>", lambda e: self.toggle_disabled())
        self.pack_tree.bind("<Button-3>", self.pack_menu_popup)

        self.pack_menu = self.make_menu(self.root)
        self.pack_menu.add_command(label="▶  Preview", command=self.preview_pack)
        self.pack_menu.add_command(label="Edit…", command=self.edit_pack)
        self.pack_menu.add_separator()
        self.pack_menu.add_command(label="★  Make default", command=self.make_default)
        self.pack_menu.add_command(label="Make backup", command=self.make_backup)
        self.pack_menu.add_command(label="🔒  Make exclusive…", command=self.make_exclusive)
        self.pack_menu.add_separator()
        self.pack_menu.add_command(label="Move up", command=lambda: self.move_pack(-1))
        self.pack_menu.add_command(label="Move down", command=lambda: self.move_pack(1))
        self.pack_menu.add_separator()
        self.pack_menu.add_command(label="⛔  Disable / enable", command=self.toggle_disabled)
        self.pack_menu.add_command(label="Delete for good…", command=self.remove_pack)

        btns = ttk.Frame(tab)
        btns.pack(fill="x", pady=(10, 0))
        add_btn = ttk.Button(btns, text="＋  Add voices", style="Accent.TButton", command=self.open_library)
        add_btn.pack(side="left")
        Tip(add_btn, "Browse hundreds more voices and add them to this list")
        for text, cmd, tip in [("▶  Preview", self.preview_pack, "Hear the selected voice (or double-click it)"),
                               ("Edit…", self.edit_pack, "Rename it, or change its speed and pitch"),
                               ("Disable / enable", self.toggle_disabled,
                                "Switch it off without changing anyone's numbers - it stays in the list, greyed out. "
                                "Anyone who picks it gets the next voice along")]:
            b = ttk.Button(btns, text=text, command=cmd)
            b.pack(side="left", padx=(6, 0))
            Tip(b, tip)
        up = ttk.Button(btns, text="▲", width=3, command=lambda: self.move_pack(-1))
        up.pack(side="left", padx=(14, 0))
        Tip(up, "Move up (changes its number)")
        down = ttk.Button(btns, text="▼", width=3, command=lambda: self.move_pack(1))
        down.pack(side="left", padx=(4, 0))
        Tip(down, "Move down (changes its number)")

        more = ttk.Menubutton(btns, text="More")
        more_menu = self.make_menu(more)
        more_menu.add_command(label="★  Make selected the default", command=self.make_default)
        more_menu.add_command(label="Make selected the backup", command=self.make_backup)
        more_menu.add_separator()
        more_menu.add_command(label="Delete selected for good…", command=self.remove_pack)
        more_menu.add_separator()
        more_menu.add_command(label="Reset to the starter voices…", command=self.reset_pack)
        more_menu.add_separator()
        more_menu.add_command(label="Find voices that sound the same…", command=self.open_similar)
        more["menu"] = more_menu
        more.pack(side="right")
        export = ttk.Button(btns, text="Export list…", command=self.export_list)
        export.pack(side="right", padx=(6, 0))
        Tip(export, "Save the numbered list (number, name and which voice it is) as a text file")
        copy = ttk.Button(btns, text="Copy list for viewers", command=self.copy_list)
        copy.pack(side="right", padx=6)
        Tip(copy, "Copies the numbered list so you can paste it into a Twitch panel or bot command")

        ttk.Label(tab, foreground="#8a8a8a", wraplength=960, text=(
            "★ Default = the voice people get before they pick one.   Backup = takes over if a voice stops "
            "working (e.g. the internet drops).   Disabled voices keep their number - anyone who picks one gets "
            "the next voice along.   Right-click a voice for more options.")).pack(
            anchor="w", pady=(8, 0))

    def make_menu(self, parent):
        m = tk.Menu(parent, tearoff=0)
        m.light_colours = {k: m.cget(k) for k in ("bg", "fg", "activebackground", "activeforeground")}
        self.menus = getattr(self, "menus", []) + [m]
        return m

    def pack_menu_popup(self, event):
        row = self.pack_tree.identify_row(event.y)
        if row:
            self.pack_tree.selection_set(row)
            self.pack_menu.tk_popup(event.x_root, event.y_root)

    def build_library_window(self):
        """The voice library lives in its own window, opened with "Add voices"."""
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title("Add voices - Chat TTS")
        win.geometry(self.px(1100, 640))
        win.minsize(780, 480)
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        self.library_win = win
        tab = ttk.Frame(win, padding=10)
        tab.pack(fill="both", expand=True)

        top = ttk.Frame(tab)
        top.pack(fill="x")
        ttk.Label(top, text="🔍").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh_library())
        se = ttk.Entry(top, textvariable=self.search_var, width=22)
        se.pack(side="left", padx=(4, 8))
        Tip(se, "Search by name, accent, gender or type")
        self.type_var = tk.StringVar(value=TYPE_FILTERS[0])
        type_box = ttk.Combobox(top, textvariable=self.type_var, values=TYPE_FILTERS, state="readonly", width=24)
        type_box.pack(side="left", padx=(0, 6))
        type_box.bind("<<ComboboxSelected>>", lambda e: self.refresh_library())
        self.lang_var = tk.StringVar(value=LANG_FILTERS[0])
        lang_box = ttk.Combobox(top, textvariable=self.lang_var, values=LANG_FILTERS, state="readonly", width=22)
        lang_box.pack(side="left", padx=(0, 6))
        lang_box.bind("<<ComboboxSelected>>", lambda e: self.refresh_library())
        Tip(lang_box, "Voices from other languages read English chat in their own accent - "
                      "e.g. a Chinese, Japanese or French voice speaking English")
        self.avail_var = tk.StringVar(value=AVAIL_FILTERS[0])
        avail_box = ttk.Combobox(top, textvariable=self.avail_var, values=AVAIL_FILTERS, state="readonly", width=20)
        avail_box.pack(side="left")
        avail_box.bind("<<ComboboxSelected>>", lambda e: self.refresh_library())
        Tip(avail_box, "Show only voices you can add straight away, ones that download first, etc.")
        self.library_count_var = tk.StringVar(value="Loading voices…")
        ttk.Label(top, textvariable=self.library_count_var, foreground="#8a8a8a").pack(side="right")

        body = ttk.PanedWindow(tab, orient="horizontal")
        body.pack(fill="both", expand=True, pady=(8, 0))
        listf = ttk.Frame(body)
        side = ttk.Frame(body, padding=(12, 0, 0, 0))
        body.add(listf, weight=4)
        body.add(side, weight=1)
        try:
            st = ttk.Style()
            st.configure("Compact.Treeview", rowheight=22, font=("Segoe UI", 9))
        except Exception:
            pass
        self.lib_tree = self.make_tree(listf, [("name", "Name", 170), ("accent", "Language / accent", 180),
                                               ("gender", "♀♂", 44), ("type", "Type", 150),
                                               ("status", "Can I add it?", 190)])
        self.lib_tree.configure(style="Compact.Treeview")
        for tag, colour in (("ready", "#2e9d4f"), ("online", "#2f7fd8"), ("dl", "#c58a00"), ("inlist", "#8a8a8a"),
                            ("no", "#d0453c")):
            self.lib_tree.tag_configure(tag, foreground=colour)
        self.lib_tree.bind("<Double-1>", lambda e: self.preview_library())
        self.lib_tree.bind("<<TreeviewSelect>>", lambda e: (self.schedule_prefetch(
            self.lib_tree, lambda iid: {"voice": iid, "rate": 0, "pitch": 0}), self._lib_details()))
        self.lib_tree.bind("<space>", lambda e: self.preview_library())
        self.lib_tree.bind("<Return>", lambda e: self.add_from_library())

        # the picked voice
        self.lib_name = ttk.Label(side, text="Pick a voice", font=("Segoe UI", 11, "bold"), wraplength=240)
        self.lib_name.pack(anchor="w")
        self.lib_info = ttk.Label(side, text="", foreground="#8a8a8a", wraplength=240, justify="left")
        self.lib_info.pack(anchor="w", pady=(2, 8))
        ttk.Button(side, text="▶  Hear it  (Space)", command=self.preview_library).pack(fill="x")
        ttk.Button(side, text="＋  Add to my list  (Enter)", style="Accent.TButton",
                   command=self.add_from_library).pack(fill="x", pady=(6, 0))
        ttk.Label(side, text="Line it says").pack(anchor="w", pady=(12, 2))
        self.preview_text_var = tk.StringVar(value=self.s["preview_text"])
        ttk.Entry(side, textvariable=self.preview_text_var).pack(fill="x")
        ttk.Separator(side).pack(fill="x", pady=12)
        bulk = ttk.Menubutton(side, text="Add lots at once ▾")
        bulk_menu = self.make_menu(bulk)
        bulk_menu.add_command(label="Add every voice in the list", command=self.add_all_shown)
        bulk_menu.add_command(label="Add every person in the selected Piper pack", command=self.add_every_person)
        bulk_menu.add_command(label="Add Kokoro mixes (two voices blended into a new one)…",
                              command=self.add_kokoro_mixes)
        bulk["menu"] = bulk_menu
        bulk.pack(fill="x")
        custom_btn = ttk.Button(side, text="＋  Custom voice…", command=self.open_custom_voices)
        custom_btn.pack(fill="x", pady=(6, 0))
        Tip(custom_btn, "Make a new voice from a 5-15 second recording (a file, a clip, or your mic)")
        same = ttk.Button(side, text="Voices that sound the same…", command=self.open_similar)
        same.pack(fill="x", pady=(6, 0))
        Tip(same, "Checks the voices in your list and groups the ones that sound like the same person")
        self.download_var = tk.StringVar(value="")
        ttk.Label(side, textvariable=self.download_var, wraplength=240).pack(anchor="w", pady=(8, 0))
        ttk.Button(side, text="Done", command=win.withdraw).pack(side="bottom", fill="x")
        ttk.Label(tab, foreground="#8a8a8a", text="✓ ready   ☁ needs internet   ⬇ downloads once   "
                                                  "● already in your list   ✗ can't run here   ★ new").pack(
            anchor="w", pady=(6, 0))

    TYPE_NOTES = {
        "Offline (Phonon)": "Very natural, with characters like a pirate, a wizard and a dragon. Quick, and leaves "
                            "your graphics card free.",
        "Offline (Supertonic)": "Natural and very fast.",
        "Offline (Kitten)": "Tiny and expressive. Kitten is a bit robotic; Kitten Mini (2026) sounds more natural.",
        "Offline (Matcha)": "One very clear voice, the fastest of all.",
        "Offline (Custom voices)": "Copies any voice from a short recording - slower.",
        "Offline (Kokoro)": "Great quality; one download covers every Kokoro voice.",
        "Online (Microsoft)": "Microsoft's voices: natural, need the internet, a short pause before each.",
        "Offline (Piper)": "Lots of accents; some packs have hundreds of people.",
        "Offline (Windows)": "Built into Windows - robotic, but instant.",
        "High quality (Chatterbox)": "The most natural, but heavy: a big AI model on your graphics card, 1-3 s "
                                     "per message. For a few special voices.",
    }

    def _lib_details(self):
        sel = self.lib_tree.selection()
        v = self.library_by_id.get(sel[0]) if sel else None
        if not v:
            return
        status, _ = self.library_status(v)
        self.lib_name.configure(text=v["name"])
        bits = [v.get("accent", ""), v.get("gender", ""), v["type"]]
        self.lib_info.configure(text=" · ".join(b for b in bits if b) + f"\n{status}\n\n" +
                                self.TYPE_NOTES.get(v["type"], ""))

    def open_similar(self):
        from .voice_similar import SimilarWindow
        SimilarWindow(self)

    def open_library(self):
        self.library_win.deiconify()
        self.library_win.lift()
        self.library_win.focus_force()
        self.dark_title_bar(self.library_win)

    def build_viewers_tab(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  Viewers  ")
        ttk.Label(tab, text="Who picked which voice. Everyone else gets the default voice.",
                  font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 8))
        self.viewer_tree = self.make_tree(tab, [("viewer", "Viewer", 240), ("voice", "Voice", 240),
                                                ("lock", "Status", 320)])
        self.viewer_tree.bind("<Double-1>", lambda e: self.change_viewer())
        self.viewer_tree.bind("<Delete>", lambda e: self.reset_viewer())
        self.viewer_tree.bind("<Button-3>", self.viewer_menu_popup)
        self.viewer_menu = self.make_menu(self.root)
        self.viewer_menu.add_command(label="Change voice…", command=self.change_viewer)
        self.viewer_menu.add_command(label="🔒  Give them an exclusive voice…", command=self.give_exclusive)
        self.viewer_menu.add_separator()
        self.viewer_menu.add_command(label="Lock / unlock their voice", command=lambda: self.toggle_flag("locked"))
        self.viewer_menu.add_command(label="Mute / unmute", command=lambda: self.toggle_flag("muted"))
        self.viewer_menu.add_command(label="Spotlight on / off", command=lambda: self.toggle_flag("spotlight"))
        self.viewer_menu.add_separator()
        self.viewer_menu.add_command(label="Reset to default", command=self.reset_viewer)
        btns = ttk.Frame(tab)
        btns.pack(fill="x", pady=(10, 0))
        add = ttk.Button(btns, text="＋  Add viewer…", command=self.add_viewer)
        add.pack(side="left")
        Tip(add, "Give someone a voice before they've typed anything in chat")
        ttk.Button(btns, text="Change voice…", command=self.change_viewer).pack(side="left", padx=(6, 0))
        excl = ttk.Button(btns, text="Exclusive voice…", command=self.give_exclusive)
        excl.pack(side="left", padx=(6, 0))
        Tip(excl, "Give this viewer a voice that nobody else can use")
        lock = ttk.Button(btns, text="🔒  Lock / unlock", command=self.toggle_lock)
        lock.pack(side="left", padx=(6, 0))
        Tip(lock, "A locked viewer can't change their own voice with !voice - only you and mods can "
                  "(mods type !lock name / !unlock name)")
        mute = ttk.Button(btns, text="🚫  Mute / unmute", command=lambda: self.toggle_flag("muted"))
        mute.pack(side="left", padx=(6, 0))
        Tip(mute, "A muted viewer is never read out (mods type !mute name / !unmute name)")
        spot = ttk.Button(btns, text="⭐  Spotlight", command=lambda: self.toggle_flag("spotlight"))
        spot.pack(side="left", padx=(6, 0))
        Tip(spot, "Spotlight mode: while anyone is spotlighted, ONLY spotlighted viewers are read. "
                  "Mods type !spotlight name, !unspotlight name, or !spotlight off")
        ttk.Button(btns, text="Reset to default", command=self.reset_viewer).pack(side="left", padx=(6, 0))
        ttk.Label(tab, foreground="#8a8a8a", wraplength=960, text=(
            "Exclusive voice = a voice only they can use.   Locked = can't change their own voice.   "
            "Muted = never read.   Spotlight = while anyone is spotlighted, only they are read.   "
            "Right-click a viewer for everything.")).pack(anchor="w", pady=(8, 0))

    def build_settings_tab(self, nb):
        outer = ttk.Frame(nb, padding=10)
        nb.add(outer, text="  Settings  ")
        self.svars = {}
        outer.columnconfigure(0, weight=1)
        outer.columnconfigure(1, weight=1)

        def section(title, row, col):
            f = ttk.LabelFrame(outer, text=title, padding=12)
            f.grid(row=row, column=col, sticky="nsew", padx=6, pady=6)
            f.columnconfigure(1, weight=1)
            return f

        def check(frame, key, text, row, tip=None):
            v = tk.BooleanVar(value=bool(self.s[key]))
            self.svars[key] = v
            w = ttk.Checkbutton(frame, text=text, variable=v, style="TCheckbutton")
            w.grid(row=row, column=0, columnspan=2, sticky="w", pady=3)
            v.trace_add("write", lambda *_: self.autosave())
            if tip:
                Tip(w, tip)

        def field(frame, key, text, row, width=16, spin=None, choices=None, tip=None):
            ttk.Label(frame, text=text).grid(row=row, column=0, sticky="w", pady=4, padx=(0, 10))
            v = tk.StringVar(value=str(self.s[key]))
            self.svars[key] = v
            if spin:
                w = ttk.Spinbox(frame, from_=spin[0], to=spin[1], increment=spin[2], textvariable=v, width=7)
            elif choices:
                w = ttk.Combobox(frame, textvariable=v, values=choices, state="readonly", width=width)
            else:
                w = ttk.Entry(frame, textvariable=v, width=width)
            w.grid(row=row, column=1, sticky="w" if (spin or choices) else "we")
            v.trace_add("write", lambda *_: self.autosave())
            if tip:
                Tip(w, tip)

        reading = section("Reading", 0, 0)
        check(reading, "read_names", "Say the viewer's name first (\"bob says…\")", 0)
        check(reading, "strip_emotes", "Skip emotes (Twitch, 7TV, BTTV, FFZ)", 1,
              tip="Laughing (KEKW, LUL, lol, lmao, hahaha, 😂) is read as a real laugh, bigger the more someone laughs.")
        check(reading, "replace_links", "Say \"link\" instead of reading web addresses", 2)
        check(reading, "confirm_change", "Announce voice changes out loud", 3,
              tip="When someone picks a new voice, it says \"bob now sounds like this\" in that voice")
        check(reading, "speak_list", "Read out the voice list when someone types !voice", 4)
        check(reading, "random_for_new", "Give new viewers a random voice", 5)
        check(reading, "even_volume", "Same volume for every voice, no pause before each message", 8,
              tip="Evens out loud and quiet voices and trims the silence some voices start with. "
                  "Microsoft's online voices are already even.")
        field(reading, "max_chars", "Longest message (characters)", 6, spin=(0, 500, 10),
              tip="Longer messages get cut off. 0 = no limit")
        ttk.Label(reading, text="Say these differently").grid(row=7, column=0, sticky="w", pady=4, padx=(0, 10))
        self.swaps_btn = ttk.Button(reading, command=self.open_word_swaps)
        self.swaps_btn.grid(row=7, column=1, sticky="w")
        Tip(self.swaps_btn, "e.g. read \"brb\" as \"be right back\"")
        self.update_swaps_button()
        check(reading, "expand_shorthand", "Say chat shorthand in full (idk, ty, brb, u...)", 9)
        check(reading, "calm_caps", "Read SHOUTED messages normally", 10,
              tip="Some voices spell out ALL-CAPS words letter by letter. GG, LOL and the like stay as they are.")
        check(reading, "strip_emoji", "Skip emoji", 11)
        check(reading, "say_emotes", "Say emote names out loud (7TV, BTTV, FFZ and Twitch)", 12,
              tip="Off: emotes are skipped, and laughing (KEKW, lol, 😂...) is read as a real laugh. "
                  "On: an emote is read like a word, e.g. \"catJAM\" -> \"cat jam\".")

        who = section("Who and what gets read", 0, 1)
        field(who, "who_can_use", "Who can use TTS", 0, width=24, choices=WHO_OPTIONS)
        field(who, "cooldown", "Seconds between messages, per viewer", 1, spin=(0, 600, 5),
              tip="Stops one person spamming. 0 = no wait")
        field(who, "prefix", "Only read messages starting with", 2, width=10,
              tip="e.g. !tts - leave empty to read every message")
        check(who, "skip_commands", "Don't read bot commands (messages starting with !)", 3)
        check(who, "mods_can_skip", "Mods can use !skip, !tts off/on and !setvoice", 4)
        field(who, "max_queue", "Most messages waiting at once", 5, spin=(1, 100, 1),
              tip="Extra messages are dropped so TTS doesn't fall behind chat")
        field(who, "ignored_users", "Never read these users", 6, tip="Comma separated - bots are in here already")
        field(who, "blocked_words", "Skip messages containing", 7, tip="Comma separated. Short words only match whole words (ass doesn't block class); * matches anything: *word*")

        app = section("App", 1, 0)
        if not self.embedded:  # inside Chimpanzee, its own Appearance setting covers this
            field(app, "theme", "Appearance", 0, width=10, choices=["System", "Light", "Dark"])
        check(app, "auto_connect", "Connect automatically when the app opens", 1)
        check(app, "auto_update", "Keep the online voices up to date", 2)

        tools = section("Tools", 1, 1)
        ttk.Button(tools, text="Run the first-time setup again", command=self.run_setup).grid(
            row=0, column=0, sticky="w", pady=3)
        ttk.Button(tools, text="Update online voices now", command=lambda: self.update_engine(quiet=False)).grid(
            row=1, column=0, sticky="w", pady=3)
        test_btn = ttk.Button(tools, text="Test voices", command=self.test_voices)
        test_btn.grid(row=0, column=1, sticky="w", padx=(8, 0), pady=3)
        Tip(test_btn, "Plays one voice of each kind and shows exactly what goes wrong if one doesn't work")
        bench_btn = ttk.Button(tools, text="Voice speed test…", command=self.open_bench)
        bench_btn.grid(row=1, column=1, sticky="w", padx=(8, 0), pady=3)
        Tip(bench_btn, "How fast each kind of voice is on this PC, and how much CPU, memory and GPU it uses")
        ttk.Button(tools, text="Open the settings folder",
                   command=lambda: os.startfile(DATA_DIR) if IS_WINDOWS else None).grid(row=2, column=0, sticky="w",
                                                                                         pady=3)
        xtab = ttk.Frame(nb, padding=10)
        nb.add(xtab, text="  ⚗ Experimental  ")
        ttk.Label(xtab, text="Experimental features", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(xtab, foreground="#c58a00", wraplength=900, justify="left", text=(
            "New and only lightly tested - they may misbehave. Tick what you want to try; unticking puts things "
            "back exactly as they were.")).pack(anchor="w", pady=(2, 8))
        x = ttk.LabelFrame(xtab, text="⚗ Experimental", padding=12)
        x.pack(fill="x")
        x.columnconfigure(1, weight=1)
        check(x, "x_wait_mic", "Wait until I stop talking before reading the next message (listens to your mic)", 0,
              tip="Holds each message while you're speaking, then reads it in the next pause. Never waits more "
                  "than 8 seconds. The mic is only measured for loudness - nothing is recorded or sent anywhere.")
        mics = ["Default microphone"] + xp.MicGate.devices()
        field(x, "x_mic", "Microphone", 1, width=38, choices=mics)
        self.mic_state = tk.StringVar(value="")
        ttk.Label(x, textvariable=self.mic_state, foreground="#8a8a8a").grid(row=1, column=1, sticky="e")
        check(x, "x_speedup", "Speed up when lots of messages are waiting (gradually, up to 1.4× - not adjustable)",
              2, tip="Normal speed up to 3 waiting; each extra message adds 6%, never more than 40% faster")
        check(x, "x_dedupe", "Skip a message if the same thing was read in the last 20 seconds (copypasta, "
                             "emote walls)", 3)
        check(x, "x_name_once", "Don't repeat the name when the same viewer sends messages back to back", 4,
              tip="Only matters with \"Say the viewer's name first\" on")
        check(x, "x_log", "Remember what was read, so Chimpanzee can caption chat voices in clips", 5,
              tip="Helps when a clip has no Twitch chat replay (e.g. a local recording). Kept in "
                  "spoken_log.jsonl in the settings folder")
        ttk.Label(xtab, foreground="#8a8a8a", text="Changes save automatically.").pack(anchor="w", pady=(8, 0))
        ttk.Label(outer, foreground="#8a8a8a", text="Changes save automatically.  Experimental features have "
                                                    "their own tab.").grid(
            row=2, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 0))

    def update_swaps_button(self):
        n = len(self.s.get("word_swaps") or [])
        self.swaps_btn.config(text=f"Word swaps…  ({n})")

    def open_word_swaps(self):
        if getattr(self, "swaps_win", None) is not None and self.swaps_win.winfo_exists():
            self.swaps_win.lift()
            return
        self.swaps_win = WordSwapsWindow(self)

    def autosave(self):
        if getattr(self, "_autosave_pending", None):
            self.root.after_cancel(self._autosave_pending)
        self._autosave_pending = self.root.after(400, lambda: self.save_settings(quiet=True))

    # ----- first-time setup ---------------------------------------------------- #

    def maybe_run_setup(self):
        if self.embedded and not self.s.get("channel"):
            ch = (self.host.settings.get("twitch_channel") or "").strip()
            if ch:  # same channel Chimpanzee gets clips from
                self.s["channel"] = ch
                self.channel_var.set(ch)
                self.save()
        if not self.s.get("setup_done") and not self.s.get("channel"):
            if self.embedded:  # don't pop a wizard over Chimpanzee's own first-run steps
                self.log("New here? Type the Twitch channel above and press Connect, or Settings → "
                         "Run the first-time setup.", "sys")
                return
            self.run_setup()

    def run_setup(self):
        if getattr(self, "setup_win", None) is not None and self.setup_win.winfo_exists():
            self.setup_win.lift()
            return
        self.setup_win = SetupWizard(self)
        self.dark_title_bar(self.setup_win)

    # ----- general helpers ------------------------------------------------- #

    def log(self, text, tag=None):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n", tag)
        if int(self.log_text.index("end-1c").split(".")[0]) > 1000:
            self.log_text.delete("1.0", "200.0")
        self.log_text.configure(state="disabled")
        self.log_text.see("end")

    def log_chat(self, display, voice_key, text, left=""):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{voice_key}] ", "voice")
        self.log_text.insert("end", display, "name")
        self.log_text.insert("end", f": {text}" + (f"   (left out: {left})" if left else "") + "\n")
        self.log_text.configure(state="disabled")
        self.log_text.see("end")

    def save(self):
        try:
            save_data(self.data)
        except OSError as e:
            self.log(f"Couldn't save: {e}", "sys")

    def report_error(self, *args):
        write_error_log("Unexpected error")
        try:
            self.log(f"Something went wrong: {args[1]} (details in {os.path.basename(ERROR_LOG)})", "sys")
        except Exception:
            pass

    def describe_voice(self, vid):
        v = self.library_by_id.get(vid)
        if v and sv.is_ours(vid):
            return self.sherpa.label(vid)
        if v:
            return f"{v['name']}  ·  {v['accent']}"
        if sv.is_ours(vid):
            return self.sherpa.label(vid)
        if vid.startswith(WIN_PREFIX):
            return vid[len(WIN_PREFIX):]
        if vid.startswith(KOKORO_PREFIX):
            spec = vid[len(KOKORO_PREFIX):]
            return f"{kokoro_label(spec)}  ·  {KOKORO_LANGS.get(spec[:1], ('', spec[:2]))[1]}"
        if vid.startswith(PIPER_PREFIX):
            try:
                lang, name, quality = split_piper_key(vid[len(PIPER_PREFIX):])
                return f"{name.replace('_', ' ').title()}  ·  {lang}"
            except ValueError:
                return vid
        return f"{edge_short_name(vid)}  ·  {vid[:5]}"

    def voice_available(self, vid):
        """False only when we know for sure the voice doesn't exist."""
        kind = voice_kind(vid)
        if sv.is_ours(vid):
            return sv.installed(sv.model_of(vid)) and self.sherpa.exists(vid)
        if vid.startswith(KOKORO_PREFIX):
            return KOKORO_INSTALLED
        if vid.startswith(PIPER_PREFIX) and self.piper.is_downloaded(vid[len(PIPER_PREFIX):]):
            return True
        if kind not in self.sources_loaded:
            return True
        return vid in self.library_by_id

    def fix_default_voice(self):
        pack = self.data["pack"]
        if pack and self.s.get("default_voice") not in pack:
            self.s["default_voice"] = next(iter(pack))
        if self.s.get("backup_voice") and self.s["backup_voice"] not in pack:
            self.s["backup_voice"] = ""

    def voice_for(self, login):
        pack = self.data["pack"]
        key = self.data["users"].get(login)
        if key not in pack or not self.can_use(login, key):
            key = self.s["default_voice"]
        if key not in pack:
            key = next(iter(pack))
        if not self.usable(login, key):
            key = self.next_available(key, login)
        return key

    def is_enabled(self, name):
        return not self.data["pack"].get(name, {}).get("disabled")

    def usable(self, login, name):
        return self.is_enabled(name) and self.can_use(login, name)

    def next_available(self, name, login):
        """The first voice after `name` (wrapping round) that's switched on and this viewer may use."""
        names = list(self.data["pack"])
        start = names.index(name) if name in names else -1
        for step in range(1, len(names) + 1):
            candidate = names[(start + step) % len(names)]
            if self.usable(login, candidate):
                return candidate
        return name  # nothing else available - keep it rather than go silent

    def any_voice(self, login):
        """A random voice this viewer may use (the default one when every voice is off or someone else's)."""
        names = [n for n in self.data["pack"] if self.usable(login, n)]
        return random.choice(names) if names else self.voice_for(login)

    def owners(self, name):
        return self.data["pack"].get(name, {}).get("only") or []

    def can_use(self, login, name):
        owners = self.owners(name)
        if owners:
            return login in owners
        who = self.data["pack"].get(name, {}).get("who") or "everyone"
        if who == "everyone":
            return True
        badges = set(self.vinfo(login, create=False).get("badges") or [])
        if badges & {"broadcaster", "mod"} or login in self.data.get("trusted", []):
            return True
        return who == "subs" and bool(badges & {"sub", "vip"})

    # ----- per viewer: volume, short mutes, voice history, badges ----- #

    def vinfo(self, login, create=True):
        info = self.data.setdefault("viewer_info", {})
        if login not in info:
            if not create:
                return {}
            info[login] = {}
        return info[login]

    def muted_now(self, login):
        until = float(self.vinfo(login, create=False).get("muted_until") or 0)
        return until and (until < 0 or until > time.time())   # -1 = until the end of this stream

    def note_voice(self, login, name, by=None):
        h = self.vinfo(login).setdefault("history", [])
        if not h or h[-1][1] != name:
            h.append([int(time.time()), name, by or ""])
            del h[:-12]

    def viewer_gain(self, login, key):
        g = int(self.data["pack"].get(key, {}).get("gain", 100) or 100)
        v = self.vinfo(login, create=False).get("volume")
        v = 100 if v is None else int(v)             # 0 is silent, not "not set"
        return max(0, min(200, round(g * v / 100)))

    def is_locked(self, login):
        return login in self.data["locked"]

    def number_of(self, name):
        return list(self.data["pack"]).index(name) + 1

    def numbered_list(self):
        """The list viewers see - exclusive voices are left out."""
        tag = {"subs": " (subs)", "trusted": " (trusted)"}
        return ", ".join(f"{i} {n}{tag.get(self.data['pack'][n].get('who'), '')}"
                         for i, n in enumerate(self.data["pack"], 1) if not self.owners(n) and self.is_enabled(n))

    def unique_name(self, base):
        base = re.sub(r"[^a-z0-9_-]", "", base.lower())[:16] or "voice"
        name, n = base, 2
        while name in self.data["pack"] or name in RESERVED_NAMES:
            name = f"{base[:16]}{n}"
            n += 1
        return name

    def backup_entry(self):
        return self.data["pack"].get(self.s.get("backup_voice") or "")

    def schedule_prefetch(self, tree, entry_for):
        if getattr(self, "_prefetch_job", None):
            self.root.after_cancel(self._prefetch_job)

        def go():
            self._prefetch_job = None
            sel = tree.selection()
            entry = entry_for(sel[0]) if sel else None
            if not entry:
                return
            key = self.dl_key(entry["voice"])
            if key and not self.is_ready(key):
                return  # not downloaded yet - don't start a big download just from a click
            text = self.preview_text_var.get().strip() or DEFAULT_SETTINGS["preview_text"]
            self.speaker.prefetch(text, entry)
        self._prefetch_job = self.root.after(250, go)

    def preview(self, entry, text=None):
        text = (text or self.preview_text_var.get()).strip() or DEFAULT_SETTINGS["preview_text"]
        self.s["preview_text"] = text
        self.speaker.preview(text, entry, label=f"preview of {self.describe_voice(entry['voice']).split('  ·')[0]}")

    def update_queue_label(self):
        n = self.speaker.pending()
        self.queue_var.set("Nothing waiting" if not n else f"{n} message{'s' if n != 1 else ''} waiting")

    # ----- events from background threads ---------------------------------- #

    def poll_events(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                try:
                    if kind == "chat":
                        self.handle_chat(payload)
                    elif kind == "event":
                        self.handle_event(payload)
                    elif kind == "status":
                        source, text = payload
                        if source is self.chat:
                            self.set_status(text)
                            self.log(text, "sys")
                    elif kind == "log":
                        self.log(payload, "sys")
                    elif kind == "library":
                        self.set_library(*payload)
                    elif kind == "queue":
                        self.update_queue_label()
                    elif kind == "download":
                        key, done, total = payload
                        pct = f" {done * 100 // total}%" if total else f" {done // 1_000_000} MB"
                        self.download_var.set(f"Downloading {self.dl_label(key)}…{pct}")
                        self.dl_text_var.set(f"Getting {self.dl_label(key)} ready (one time only)…{pct}")
                        self.dl_bar["value"] = min(100, done * 100 // total) if total else 0
                        if not self.dl_frame.winfo_manager():
                            self.dl_frame.pack(fill="x", pady=(0, 6), before=self.log_frame)
                    elif kind == "downloaded":
                        key, error = payload
                        self.downloading.discard(key)
                        self.download_var.set("")
                        if not self.downloading:
                            self.dl_frame.pack_forget()
                            self.dl_text_var.set("")
                        if error:
                            self.log(f"Couldn't download {self.dl_label(key)}: {error}", "sys")
                        else:
                            self.log(f"{self.dl_label(key)} downloaded and ready", "sys")
                            self.warm_voices()
                        self.refresh_library()
                        self.refresh_pack()
                    elif kind == "preview_failed":
                        voice, err = payload
                        self.log(f"Couldn't preview {voice}: {err}", "sys")
                        messagebox.showwarning(APP_NAME, f"Couldn't play that preview.\n\n{err}\n\n"
                                                         "Settings → Test voices checks every kind of voice.",
                                               parent=self.library_win if self.library_win.winfo_viewable()
                                               else self.root)
                    elif kind == "now":
                        self.now_var.set(f"Speaking: {payload}" if payload else "Speaking: —")
                    elif kind == "call":
                        payload()
                except Exception:
                    self.report_error(None, sys.exc_info()[1])
        except queue.Empty:
            pass
        finally:
            self.root.after(100, self.poll_events)

    # ----- chat handling --------------------------------------------------- #

    def allowed(self, m):
        who = self.s.get("who_can_use", "Everyone")
        if who == "Mods only":
            return m.get("is_mod")
        if who == "VIPs and mods":
            return m.get("is_vip") or m.get("is_mod")
        if who == "Subscribers, VIPs and mods":
            return m.get("is_sub") or m.get("is_vip") or m.get("is_mod")
        return True

    def handle_chat(self, m):
        login = m["login"]
        display = m.get("display") or login
        text = m["text"].strip()
        if m.get("badges") is not None and login:     # remember badges (for sub-only voices and the Viewers list)
            vi = self.vinfo(login)
            vi["badges"], vi["seen"], vi["display"] = m.get("badges") or [], int(time.time()), display
            info = self.data["viewer_info"]
            if len(info) > 600:     # keep the 500 most recently seen, plus anyone with settings of their own
                keep = {u for u, v in info.items() if set(v) - {"badges", "seen", "display"}}
                recent = sorted(info, key=lambda u: -int(info[u].get("seen") or 0))[:500]
                for u in list(info):
                    if u not in keep and u not in recent:
                        del info[u]
        if not text or login in split_list(self.s["ignored_users"]):
            return
        if m.get("bits") and self.s.get("ev_bits") and int(m["bits"]) >= int(self.s.get("ev_bits_min") or 0):
            return            # read as a bits alert instead
        if not self.data["pack"]:
            self.log("No viewer voices set up - add some on the Voices tab (Add voices).", "sys")
            return
        mod = m.get("is_mod") and self.s["mods_can_skip"]
        if (login in self.data["muted"] or self.muted_now(login)) and not mod:
            return

        if text.startswith("!"):
            cmd, _, arg = text[1:].partition(" ")
            cmd = cmd.lower()
            if cmd in ("voice", "voices"):
                if self.allowed(m):
                    self.voice_command(login, display, arg)
                return
            if cmd == "skip" and mod:
                self.speaker.skip()
                self.log(f"⏭ {display} skipped the current message", "sys")
                return
            if cmd == "tts" and mod and arg.strip().lower() in ("on", "off"):
                self.paused_var.set(arg.strip().lower() == "off")
                self.on_pause_toggle(by=display)
                return
            if cmd in ("mute", "unmute", "ttsmute", "ttsunmute") and mod:
                for target in [p.lstrip("@").lower() for p in arg.split()]:
                    self.set_flag("muted", target, "unmute" not in cmd, by=display)
                return
            if cmd in ("spotlight", "unspotlight") and mod:
                targets = [p.lstrip("@").lower() for p in arg.split()]
                if cmd == "spotlight" and targets in ([], ["off"]):
                    self.spotlight_off(by=display)
                else:
                    for target in targets:
                        self.set_flag("spotlight", target, cmd == "spotlight", by=display)
                return
            if cmd in ("lock", "unlock", "lockvoice", "unlockvoice") and mod:
                parts = arg.split()
                if parts:
                    self.set_lock(parts[0].lstrip("@").lower(), cmd.startswith("lock"), by=display)
                return
            if cmd == "setvoice" and mod:
                parts = arg.split()
                if len(parts) >= 2:
                    target = parts[0].lstrip("@").lower()
                    self.voice_command(target, target, " ".join(parts[1:]), by=display)
                return

        prefix = self.s.get("prefix", "").strip()
        if prefix:
            if not text.lower().startswith(prefix.lower()):
                return
            text = text[len(prefix):].strip()
            m = dict(m, emotes="")  # emote positions no longer line up after removing the prefix
        elif text.startswith("!") and self.s["skip_commands"]:
            return

        if login in self.data["muted"] or self.muted_now(login):
            return            # a muted mod can still use the commands above, but isn't read
        if self.paused_var.get() or not self.allowed(m):
            return
        if self.data["spotlight"] and login not in self.data["spotlight"]:
            return  # spotlight mode: only the chosen people are read
        cooldown = int(self.s.get("cooldown", 0) or 0)
        now = time.time()
        if cooldown and now - self.last_spoke.get(login, 0) < cooldown:
            return
        if self.blocked(text):
            self.log(f"Not read (blocked word) - {display}: {text}", "sys")
            return
        left = []
        # "Try it" messages are read whole, whatever the longest-message setting says
        clean = clean_message(text, dict(self.s, max_chars=0) if m.get("test") else self.s, m.get("emotes", ""),
                              left_out=left)
        if not clean:
            return
        if self.blocked(clean):             # a word swap or spelled-out abbreviation can make one too
            self.log(f"Not read (blocked word) - {display}: {text}", "sys")
            return
        if self.s.get("x_dedupe") and self.spam.is_repeat(clean):
            self.log(f"Not read (same as a message just read) - {display}: {clean}", "sys")
            return
        if self.speaker.pending() >= int(self.s["max_queue"]):
            self.log(f"Queue full, skipped - {display}: {clean}", "sys")
            return

        if self.s.get("random_for_new") and login not in self.data["users"]:
            self.data["users"][login] = self.any_voice(login)
            self.save()
            self.refresh_viewers()
        key = self.voice_for(login)
        name_it = self.s["read_names"] and not self.blocked(display, name=True)
        if name_it and self.s.get("x_name_once"):
            last, when = self.last_reader
            name_it = not (last == login and now - when < 30)
        self.last_reader = (login, now)
        spoken = f"{speakable_name(display)} says: {clean}" if name_it else clean
        gain = self.viewer_gain(login, key)
        if not gain:
            return            # turned all the way down
        short = clean if len(clean) <= 70 else clean[:67] + "…"
        self.speaker.say(spoken, self.data["pack"][key], fallback=self.backup_entry(),
                         label=f"{display}  ({key})  -  {short}", chat=True, gain=gain)
        if self.s.get("x_log"):
            self.spoken.add(login, display, clean, key, m.get("color", ""))
        self.last_spoke[login] = now
        self.log_chat(display, key, clean, left=", ".join(left))
        self.update_queue_label()

    def blocked(self, text, name=False):
        """Has one of the blocked words in it (see has_blocked)."""
        return has_blocked(text, split_list(self.s["blocked_words"]), name)

    # ----- subs, gifted subs, bits and Streamlabs donations, read out ----- #

    EV_SETTING = {"sub": "ev_subs", "resub": "ev_subs", "gift": "ev_gifts", "giftbomb": "ev_gifts",
                  "bits": "ev_bits", "dono": "ev_dono"}
    EV_TEMPLATE = {"sub": "ev_tpl_sub", "resub": "ev_tpl_resub", "gift": "ev_tpl_gift", "giftbomb": "ev_tpl_gift",
                   "bits": "ev_tpl_bits", "dono": "ev_tpl_dono"}

    def event_text(self, ev):
        tpl = self.s.get(self.EV_TEMPLATE[ev["kind"]]) or DEFAULT_SETTINGS[self.EV_TEMPLATE[ev["kind"]]]
        vals = {"name": speakable_name(ev.get("name") or "Someone"), "months": ev.get("months") or "",
                "count": ev.get("count") or "1", "bits": ev.get("bits") or "", "amount": ev.get("amount") or "",
                "recipient": ev.get("recipient") or "", "tier": ev.get("tier") or "",
                "message": clean_message(ev.get("message") or "", self.s, "") if ev.get("message") else ""}
        try:
            text = tpl.format(**vals)
        except (KeyError, IndexError, ValueError, AttributeError, TypeError):
            text = DEFAULT_SETTINGS[self.EV_TEMPLATE[ev["kind"]]].format(**vals)
        return re.sub(r"\s+", " ", text).strip()

    def handle_event(self, ev):
        kind = ev.get("kind")
        bombs = self.__dict__.setdefault("_gift_bombs", {})
        if kind == "giftbomb":        # "X gifted 10 subs" - then Twitch sends 10 single gifts: read just the one
            bombs[ev.get("login") or ev.get("name")] = [int(ev.get("count") or 1), time.time()]
        elif kind == "gift":
            b = bombs.get(ev.get("login") or ev.get("name"))
            if b and b[0] > 0 and time.time() - b[1] < 120:
                b[0] -= 1
                return
        if kind not in self.EV_SETTING or not self.s.get(self.EV_SETTING[kind]):
            return
        if kind == "bits" and int(ev.get("bits") or 0) < int(self.s.get("ev_bits_min") or 0):
            return
        if self.paused_var.get() or not self.data["pack"]:
            return
        who = str(ev.get("login") or ev.get("name") or "").strip().lower()
        if who and (who in self.data["muted"] or self.muted_now(who) or who in split_list(self.s["ignored_users"])):
            self.log(f"Not read ({who} is muted) - {self.event_text(ev)}", "sys")
            return
        ev = dict(ev)
        for k in ("name", "recipient"):
            if ev.get(k) and self.blocked(ev[k], name=True):
                ev[k] = "Someone"
        if ev.get("message") and self.blocked(ev["message"]):       # the alert is read, what they typed isn't
            self.log(f"Message not read (blocked word) - {ev.get('name')}: {ev['message']}", "sys")
            ev["message"] = ""
        text = self.event_text(ev)
        voice = self.s.get("ev_voice") or self.s["default_voice"]
        entry = self.data["pack"].get(voice) or self.data["pack"].get(self.s["default_voice"]) or \
            next(iter(self.data["pack"].values()))
        icon = {"bits": "💎", "dono": "💰"}.get(kind, "⭐")
        self.speaker.say(text, entry, fallback=self.backup_entry(), label=f"{icon} {text[:70]}", chat=True)
        self.log(f"{icon} {text}", "sys")
        self.update_queue_label()

    def start_streamlabs(self):
        """Donations from Streamlabs (needs the Socket API token from Streamlabs → Settings → API settings)."""
        self.stop_streamlabs()
        token = (self.s.get("streamlabs_socket_token") or "").strip()
        if token and self.s.get("ev_dono"):
            self.streamlabs = StreamlabsSocket(token, self.events)
            self.streamlabs.start()

    def stop_streamlabs(self):
        sl = getattr(self, "streamlabs", None)
        if sl:
            sl.stop()
        self.streamlabs = None

    def voice_command(self, login, display, arg, by=None):
        pack = self.data["pack"]
        names = list(pack)  # numbered in this order: !voice 1 = first voice
        words = arg.strip().lower().lstrip("#").split()
        choice = words[0] if words else ""

        if choice in ("", "list"):
            self.log(f"{display} asked for the voices: {self.numbered_list()}", "sys")
            if self.s["speak_list"] and not self.paused_var.get():
                self.speaker.say("Voices are: " + self.numbered_list(), pack[self.voice_for(login)],
                                 fallback=self.backup_entry())
            return
        if by is None and self.is_locked(login):
            self.log(f"🔒 {display} tried to change voice, but their voice is locked", "sys")
            return
        if choice.isdecimal():        # (not "²", which int() can't read)
            number = int(choice)
            if not 1 <= number <= len(names):
                self.log(f"{by or display} tried voice {number} - there are only {len(names)} voices", "sys")
                return
            choice = names[number - 1]
        if choice in pack and not self.can_use(login, choice):
            who = self.owners(choice) and ", ".join(self.owners(choice)) or \
                {"subs": "subs", "trusted": "trusted viewers"}.get(pack[choice].get("who"), "some viewers")
            self.log(f"{by or display} tried \"{choice}\" for {display} - that voice is only for {who}", "sys")
            return
        if choice in pack and not self.is_enabled(choice):
            replacement = self.next_available(choice, login)
            self.log(f"#{self.number_of(choice)} {choice} is disabled - {display} gets "
                     f"#{self.number_of(replacement)} {replacement} instead", "sys")
            choice = replacement
        if choice in ("reset", "default"):
            self.data["users"].pop(login, None)
        elif choice == "random":
            self.data["users"][login] = self.any_voice(login)
        elif choice in pack:
            self.data["users"][login] = choice
        else:
            self.log(f"{by or display} tried \"{choice}\" - there's no voice called that", "sys")
            return

        new = self.voice_for(login)
        self.note_voice(login, new, by)
        self.save()
        self.refresh_viewers()
        self.log(f"🔊 {display} now uses #{self.number_of(new)} {new}" + (f" (set by {by})" if by else ""), "sys")
        if self.s["confirm_change"] and not self.paused_var.get():
            self.speaker.say(f"{speakable_name(display)} now sounds like this", pack[new],
                             fallback=self.backup_entry())
            self.update_queue_label()

    def send_test(self):
        user = re.sub(r"\W", "", self.test_user_var.get().strip()) or "testviewer"
        text = self.test_msg_var.get().strip()
        if not text:
            return
        self.handle_chat({"login": user.lower(), "display": user, "text": text, "emotes": "",
                          "is_mod": True, "is_vip": True, "is_sub": True, "test": True})
        if not text.startswith("!"):
            self.test_msg_var.set("")

    # ----- live controls ------------------------------------------------- #

    def toggle_connect(self):
        if self.chat:
            self.chat.stop()
            self.chat = None
            self.connect_btn.config(text="Connect")
            self.set_status("Not connected")
            self.log("Disconnected", "sys")
            self.stop_streamlabs()
            for vi in self.data.get("viewer_info", {}).values():   # "muted for this stream" ends with the stream
                if vi.get("muted_until") == -1:
                    vi.pop("muted_until", None)
            self.save()
            if self.embedded:   # often the end of a stream: Chimpanzee looks for its clips once
                try:
                    self.host.stream_watch.disconnected()
                except Exception:
                    pass
            return
        ch = self.channel_var.get().strip().rstrip("/").rsplit("/", 1)[-1].lstrip("#").lower()
        if not re.fullmatch(r"[a-z0-9_]{3,25}", ch):
            messagebox.showerror(APP_NAME, "Type the Twitch channel name, e.g. shroud")
            return
        self.channel_var.set(ch)
        self.s["channel"] = ch
        self.save()
        self.chat = TwitchChat(ch, self.events)
        self.chat.start()

        chat = self.chat

        def emotes(ch=ch, first=True):
            names = load_channel_emotes(ch)
            if names:   # a failed refresh keeps the last list
                new = len(names - CHANNEL_EMOTES)
                CHANNEL_EMOTES.clear()
                CHANNEL_EMOTES.update(names)
                if first or new:
                    how = "read by name" if self.s.get("say_emotes") else "skipped"
                    self.root.after(0, lambda: self.log(
                        f"Knows {len(names)} 7TV/BTTV/FFZ emotes ({how})" if first else
                        f"{new} new 7TV/BTTV/FFZ emote(s) added", "sys"))
            elif first:
                self.root.after(0, lambda: self.log("Couldn't get the channel's 7TV/BTTV/FFZ emotes - they'll be "
                                                    "read as words until the next try", "sys"))

            def again():   # channels add emotes mid-stream: check every 10 minutes while connected
                if self.chat is chat:          # not one left over from an earlier connection
                    threading.Thread(target=emotes, args=(ch, False), daemon=True).start()
            self.root.after(600_000, again)

        threading.Thread(target=emotes, daemon=True).start()
        self.connect_btn.config(text="Disconnect")
        try:
            self.start_streamlabs()
        except Exception as e:
            self.log(f"Streamlabs: {e}", "sys")
        if self.embedded:  # Chimpanzee gathers the clips viewers make, for review when the stream ends
            try:
                self.host.stream_watch.watch(ch)
            except Exception:
                pass

    def set_status(self, text):
        self.status_var.set(text)
        colour = "#9a9a9a"
        if text.startswith("Connected"):
            colour = "#16a34a"
        elif text.startswith(("Connecting", "Lost")):
            colour = "#e8a317"
        elif text.startswith("Twitch says"):
            colour = "#d13438"
        self.status_dot.config(fg=colour)

    def toggle_pause(self):
        self.paused_var.set(not self.paused_var.get())
        self.on_pause_toggle()

    def on_pause_toggle(self, by=None):
        paused = self.paused_var.get()
        self.pause_btn.config(text="▶  Resume TTS" if paused else "⏸  Pause TTS",
                              style="Accent.TButton" if paused else "TButton")
        if paused:
            self.speaker.clear()
            self.speaker.skip()
        self.update_queue_label()
        self.log(("⏸ TTS paused" if paused else "▶ TTS back on") + (f" by {by}" if by else ""), "sys")

    def skip(self):
        self.speaker.skip()

    def clear_queue(self):
        self.speaker.clear()
        self.update_queue_label()
        self.log("Queue cleared", "sys")

    def on_volume(self, _=None):
        v = int(float(self.volume_var.get()))
        self.s["volume"] = v
        self.speaker.volume = v
        self.volume_text.set(f"{v}%")

    # ----- viewer voices (the pack) ---------------------------------------- #

    def refresh_pack(self):
        self.pack_tree.delete(*self.pack_tree.get_children())
        q = self.pack_search_var.get().strip().lower() if hasattr(self, "pack_search_var") else ""
        for num, name in enumerate(self.data["pack"], 1):
            e = self.data["pack"][name]
            if q and q not in f"{num} {name} {self.describe_voice(e['voice'])} {voice_kind(e['voice'])}".lower():
                continue
            notes = []
            if name == self.s["default_voice"]:
                notes.append("★ default")
            if name == self.s.get("backup_voice"):
                notes.append("🛟 backup")
            if e.get("disabled"):
                notes.insert(0, "⛔ disabled")
            if e.get("only"):
                notes.append("🔒 only " + ", ".join(e["only"]))
            if not self.voice_available(e["voice"]):
                notes.append("⚠ not available")
            elif self.dl_key(e["voice"]) and not self.is_ready(self.dl_key(e["voice"])):
                notes.append("downloading…" if self.dl_key(e["voice"]) in self.downloading
                             else "downloads on first use")
            rate, pitch = int(e.get("rate", 0)), int(e.get("pitch", 0))
            if rate:
                notes.append(f"{'faster' if rate > 0 else 'slower'} ({rate:+d}%)")
            if pitch:
                notes.append(f"{'higher' if pitch > 0 else 'lower'} ({pitch:+d}Hz)")
            label = self.describe_voice(e["voice"])
            if "speaker" in e:
                label = re.sub(r"\s*\(\d+ people\)", "", label) + f"  ·  person {int(e['speaker']) + 1}"
            self.pack_tree.insert("", "end", iid=name, tags=("disabled",) if e.get("disabled") else (), values=(
                num, name, label, voice_kind(e["voice"]), "   ".join(notes)))
        self.pack_tree.tag_configure("disabled", foreground="#8a8a8a")

    def selected_pack(self):
        sel = self.pack_tree.selection()
        if not sel:
            messagebox.showinfo(APP_NAME, "Click a voice in the list first.")
            return None
        return sel[0]

    def preview_pack(self):
        name = self.selected_pack()
        if name:
            self.preview(self.data["pack"][name])

    def edit_pack(self):
        name = self.selected_pack()
        if not name:
            return
        e = self.data["pack"][name]
        dlg = VoiceDialog(self, f"Edit '{name}'", e["voice"], name, e.get("rate", 0), e.get("pitch", 0),
                          e.get("speaker", 0), existing_name=name)
        if dlg.result and e.get("only"):
            dlg.result[1]["only"] = list(e["only"])
        if dlg.result and e.get("disabled"):
            dlg.result[1]["disabled"] = True
        if dlg.result:
            self.store_pack_entry(*dlg.result, old_name=name)

    def store_pack_entry(self, name, entry, old_name=None):
        pack = self.data["pack"]
        if old_name and old_name != name and old_name in pack:
            # rebuild in the same order so the voice keeps its number
            self.data["pack"] = pack = {(name if k == old_name else k): v
                                        for k, v in pack.items() if k != name or k == old_name}
            for user, key in list(self.data["users"].items()):
                if key == old_name:
                    self.data["users"][user] = name
            for setting in ("default_voice", "backup_voice"):
                if self.s.get(setting) == old_name:
                    self.s[setting] = name
        pack[name] = entry
        self.fix_default_voice()
        self.save()
        self.refresh_pack()
        self.refresh_viewers()
        self.pack_tree.selection_set(name)
        self.pack_tree.see(name)
        self.log(f"Saved viewer voice '{name}' - viewers can now type !voice {name}", "sys")
        if self.dl_key(entry["voice"]):
            self.start_download(self.dl_key(entry["voice"]))

    def make_exclusive(self):
        name = self.selected_pack()
        if not name:
            return
        if name in (self.s["default_voice"], self.s.get("backup_voice")):
            messagebox.showinfo(APP_NAME, f"'{name}' is the default or backup voice, which everyone can hear. "
                                          "Make a different voice the default/backup first.")
            return
        from tkinter import simpledialog
        current = ", ".join(self.owners(name))
        answer = simpledialog.askstring(
            APP_NAME, f"Who can use '{name}'?\n\nType their Twitch username (several: separate with commas).\n"
                      "Leave it empty to let everyone use it again.", initialvalue=current, parent=self.root)
        if answer is None:
            return
        owners = sorted({u.strip().lstrip("@").lower() for u in answer.split(",") if u.strip()})
        self.set_owners(name, owners)
        if owners and messagebox.askyesno(APP_NAME, f"Switch {', '.join(owners)} to '{name}' now?"):
            for u in owners:
                self.data["users"][u] = name
            self.save()
            self.refresh_viewers()

    def set_owners(self, name, owners):
        entry = self.data["pack"][name]
        if owners:
            entry["only"] = owners
            # anyone else using it goes back to the default
            for u, k in list(self.data["users"].items()):
                if k == name and u not in owners:
                    del self.data["users"][u]
            self.log(f"🔒 '{name}' can now only be used by {', '.join(owners)}", "sys")
        else:
            entry.pop("only", None)
            self.log(f"'{name}' can be used by everyone again", "sys")
        self.save()
        self.refresh_pack()
        self.refresh_viewers()

    def make_default(self):
        name = self.selected_pack()
        if name and not self.is_enabled(name):
            messagebox.showinfo(APP_NAME, f"'{name}' is disabled. Switch it back on first.")
            return
        if name and self.owners(name):
            messagebox.showinfo(APP_NAME, f"'{name}' is exclusive to {', '.join(self.owners(name))}, so it can't "
                                          "be the voice everyone gets. Right-click → Make exclusive… to open it up.")
            return
        if name:
            self.s["default_voice"] = name
            self.save()
            self.refresh_pack()

    def make_backup(self):
        name = self.selected_pack()
        if name and not self.is_enabled(name):
            messagebox.showinfo(APP_NAME, f"'{name}' is disabled. Switch it back on first.")
            return
        if name and self.owners(name):
            messagebox.showinfo(APP_NAME, f"'{name}' is exclusive to {', '.join(self.owners(name))}, so it can't "
                                          "be the backup.")
            return
        if name:
            self.s["backup_voice"] = name
            self.save()
            self.refresh_pack()
            if voice_kind(self.data["pack"][name]["voice"]) == "Online (Microsoft)":
                messagebox.showinfo(APP_NAME, "Tip: an offline voice (Piper or Windows) makes a better backup, "
                                              "because it still works if the internet drops.")

    def toggle_disabled(self):
        name = self.selected_pack()
        if not name:
            return
        entry = self.data["pack"][name]
        if entry.get("disabled"):
            entry.pop("disabled")
            self.log(f"#{self.number_of(name)} {name} is switched back on", "sys")
        else:
            if name in (self.s["default_voice"], self.s.get("backup_voice")):
                messagebox.showinfo(APP_NAME, f"'{name}' is the default or backup voice. Make a different voice "
                                              "the default/backup first.")
                return
            entry["disabled"] = True
            self.log(f"⛔ #{self.number_of(name)} {name} is disabled - it keeps its number, and anyone using it "
                     f"gets the next voice along", "sys")
        self.save()
        self.refresh_pack()
        self.refresh_viewers()
        self.pack_tree.selection_set(name)

    def remove_pack(self):
        name = self.selected_pack()
        if not name:
            return
        if len(self.data["pack"]) == 1:
            messagebox.showinfo(APP_NAME, "You need at least one voice.")
            return
        after = len(self.data["pack"]) - self.number_of(name)
        if not messagebox.askyesno(
                APP_NAME, f"Delete '{name}' for good?\n\n"
                          + (f"The {after} voice{'s' if after != 1 else ''} after it will move up one number. "
                             "To keep the numbers the same, use Disable instead.\n\n" if after else "")
                          + "Viewers using it go back to the default."):
            return
        self.data["pack"].pop(name)
        self.data["users"] = {u: k for u, k in self.data["users"].items() if k != name}
        self.fix_default_voice()
        self.save()
        self.refresh_pack()
        self.refresh_viewers()

    def reset_pack(self):
        if not messagebox.askyesno(APP_NAME, "Replace your viewer voices with the starter set?"):
            return
        self.data["pack"] = json.loads(json.dumps(STARTER_PACK))
        self.data["users"] = {u: k for u, k in self.data["users"].items() if k in self.data["pack"]}
        self.s["default_voice"] = DEFAULT_SETTINGS["default_voice"]
        self.s["backup_voice"] = DEFAULT_SETTINGS["backup_voice"]
        self.save()
        self.refresh_pack()
        self.refresh_viewers()
        self.download_pack_voices()

    def move_pack(self, step):
        name = self.selected_pack()
        if not name:
            return
        names = list(self.data["pack"])
        i = names.index(name)
        j = max(0, min(len(names) - 1, i + step))
        if i == j:
            return
        names.insert(j, names.pop(i))
        self.data["pack"] = {n: self.data["pack"][n] for n in names}
        self.save()
        self.refresh_pack()
        self.pack_tree.selection_set(name)
        self.pack_tree.see(name)

    def voice_list_text(self):
        rows = []
        for num, name in enumerate(self.data["pack"], 1):
            e = self.data["pack"][name]
            voice = self.describe_voice(e["voice"]).replace("  ·  ", " - ")
            if "speaker" in e:
                voice = re.sub(r"\s*\(\d+ people\)", "", voice) + f" - person {int(e['speaker']) + 1}"
            extra = []
            rate, pitch = int(e.get("rate", 0)), int(e.get("pitch", 0))
            if rate:
                extra.append(f"speed {rate:+d}%")
            if pitch:
                extra.append(f"pitch {pitch:+d}Hz")
            if name == self.s["default_voice"]:
                extra.append("default")
            if name == self.s.get("backup_voice"):
                extra.append("backup")
            if e.get("only"):
                extra.append("only for " + ", ".join(e["only"]))
            if e.get("disabled"):
                extra.insert(0, "DISABLED")
            rows.append((str(num), name, voice, voice_kind(e["voice"]), ", ".join(extra)))
        widths = [max(len(r[i]) for r in rows + [("#", "Name", "Voice", "Type", "")]) for i in range(4)]
        line = lambda r: (f"{r[0]:>{widths[0]}}   {r[1]:<{widths[1]}}   {r[2]:<{widths[2]}}   "
                          f"{r[3]:<{widths[3]}}   {r[4]}").rstrip()
        out = [f"Chat TTS voices - {time.strftime('%d %B %Y')}",
               "Viewers pick a voice by typing  !voice <number>  or  !voice <name>", "",
               line(("#", "Name", "Voice", "Type", "Notes")),
               line(("-" * widths[0], "-" * widths[1], "-" * widths[2], "-" * widths[3], "-----"))]
        out += [line(r) for r in rows]
        return "\n".join(out) + "\n"

    def pack_label(self, entry):
        """'Neerja, Microsoft' / 'Vctk person 3, Piper' / 'Mix: Bella + George, Kokoro'"""
        voice = self.describe_voice(entry["voice"]).split("  ·  ")[0]
        voice = re.sub(r"\s*\(\d+ people\)", "", voice)
        if "speaker" in entry:
            voice += f" person {int(entry['speaker']) + 1}"
        engine = {"Online (Microsoft)": "Microsoft", "Offline (Kokoro)": "Kokoro",
                  "Offline (Piper)": "Piper", "Offline (Windows)": "Windows"}.get(
            voice_kind(entry["voice"])) or sv.MODELS.get(sv.model_of(entry["voice"]), {}).get("label", "")
        return f"{voice}, {engine}"

    def viewer_list_text(self):
        """The list for viewers, to paste into a Twitch panel (or chat). Disabled and exclusive voices are left out.
        A Markdown list: Twitch panels join plain lines into one paragraph, but keep "- " lines one per line. In
        chat the lines just run on ("... - 1: heart (Neerja, Microsoft) - 2: ..."). No <angle brackets>: a panel
        drops them as HTML."""
        tag = {"subs": " [subs]", "trusted": " [trusted]"}
        rows = []
        for num, name in enumerate(self.data["pack"], 1):
            e = self.data["pack"][name]
            if e.get("disabled") or e.get("only"):
                continue
            rows.append((num, name, f"- {num}: {name} ({self.pack_label(e)}){tag.get(e.get('who'), '')}"))
        if not rows:
            return "TTS voices: none yet"
        num, name = rows[0][0], rows[0][1]
        out = [f"TTS voices - type !voice and a number or name, e.g. !voice {num} or !voice {name}", ""]
        out += [r[2] for r in rows]
        key = [k for t_, k in (("[subs]", "[subs] = subs, VIPs and mods only"),
                               ("[trusted]", "[trusted] = trusted viewers and mods only"))
               if any(r[2].endswith(t_) for r in rows)]
        if key:
            out += ["", " · ".join(key)]
        return "\n".join(out)

    def export_list(self):
        from tkinter import filedialog
        start = self.s.get("export_dir") or ""
        if not os.path.isdir(start):
            home = os.path.expanduser("~")
            start = next((d for d in (os.path.join(home, "Documents"), os.path.join(home, "Desktop"), home)
                          if os.path.isdir(d)), home)
        self.root.lift()
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Where should the voice list be saved?", defaultextension=".txt",
            initialdir=start, initialfile="Chat TTS voices.txt", filetypes=[("Text file", "*.txt")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:  # opens cleanly in Notepad
                f.write(self.voice_list_text())
        except OSError as e:
            messagebox.showerror(APP_NAME, f"Couldn't save the file:\n{e}")
            return
        self.s["export_dir"] = os.path.dirname(path)
        self.save()
        self.log(f"Exported the voice list to {path}", "sys")
        SavedDialog(self, path)

    def copy_list(self):
        text = self.viewer_list_text()
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.log("Copied the voice list for viewers", "sys")
        messagebox.showinfo(APP_NAME, "Copied - one voice per line, like:\n\n"
                            + "\n".join(text.splitlines()[2:5]) + "\n…\n\n"
                            "Paste it into a Twitch panel (Edit Panels on your channel's About page). "
                            "Disabled and exclusive voices are left out.")

    # ----- voice library --------------------------------------------------- #

    def load_library(self):
        voices, problems, loaded = [], [], set()
        if edge_tts is not None:
            try:
                for v in asyncio.run(edge_tts.list_voices()):
                    vid = v["ShortName"]
                    friendly = v.get("FriendlyName", "")
                    accent = friendly.split(" - ", 1)[1] if " - " in friendly else v.get("Locale", "")
                    voices.append({"id": vid, "name": edge_short_name(vid), "accent": accent,
                                   "locale": v.get("Locale", ""), "gender": v.get("Gender", ""),
                                   "type": "Online (Microsoft)"})
                loaded.add("Online (Microsoft)")
            except Exception as e:
                problems.append(f"Couldn't load the online voices ({e.__class__.__name__}) - is the internet on? "
                                "Offline voices still work. Restart the app to try again.")
        else:
            problems.append("The online voice engine is missing - offline voices still work.")
        if KOKORO_INSTALLED:
            names = [v for v, _, _ in KOKORO_ENGLISH] + KOKORO_OTHER
            try:
                names += [v for v in self.kokoro.voice_names() if v not in names]
            except Exception:
                pass
            for v in names:
                gender, grade = KOKORO_GRADES.get(v, ("Female" if v[1:2] == "f" else "Male", ""))
                lang = KOKORO_LANGS.get(v[:1], ("", v[:1]))
                voices.append({"id": KOKORO_PREFIX + v, "name": kokoro_label(v), "accent": lang[1],
                               "locale": lang[0] if lang[0].startswith("en") else lang[0] or "xx",
                               "gender": gender, "type": "Offline (Kokoro)",
                               "quality": f"grade {grade}" if grade else ""})
            loaded.add("Offline (Kokoro)")
        if PIPER_INSTALLED:
            try:
                for key, info in self.piper.load_catalog().items():
                    lang = info.get("language", {})
                    speakers = int(info.get("num_speakers", 1) or 1)
                    name = info.get("name", key).replace("_", " ").title()
                    if speakers > 1:
                        name += f" ({speakers} people)"
                    accent = lang.get("name_english", "")
                    if lang.get("country_english"):
                        accent += f" ({lang['country_english']})"
                    voices.append({"id": PIPER_PREFIX + key, "name": name, "accent": accent or lang.get("code", ""),
                                   "locale": lang.get("code", key.split("-")[0]).replace("_", "-"),
                                   "gender": "", "type": "Offline (Piper)", "speakers": speakers,
                                   "quality": info.get("quality", "")})
                loaded.add("Offline (Piper)")
            except Exception as e:
                problems.append(f"Couldn't load the list of offline Piper voices ({e.__class__.__name__}). "
                                "Ones already downloaded still work.")
        voices += self.sherpa.library()
        if self.embedded:
            voices += self.speaker.hq.library()
            loaded.add(hq.TYPE)
            loaded.update(sv.TYPES)
        if not sv.INSTALLED:
            problems.append("The newer voices (Supertonic, Kitten, Matcha, custom voices) need sherpa-onnx, "
                            "which isn't installed.")
        try:
            for name, culture, gender in list_windows_voices():
                voices.append({"id": WIN_PREFIX + name, "name": name, "accent": culture, "locale": culture,
                               "gender": gender, "type": "Offline (Windows)"})
            if IS_WINDOWS:
                loaded.add("Offline (Windows)")
        except Exception as e:
            problems.append(f"Couldn't list the Windows voices: {e}")
        self.events.put(("library", (voices, problems, loaded)))

    def set_library(self, voices, problems, loaded):
        voices = list({v["id"]: v for v in voices}.values())
        order = {t: i for i, t in enumerate(TYPE_FILTERS)}
        voices.sort(key=lambda v: (not v["locale"].lower().startswith("en"), order.get(v["type"], 9),
                                   v["accent"], v["name"]))
        self.library = voices
        self.library_by_id = {v["id"]: v for v in voices}
        self.sources_loaded = set(loaded)
        for p in problems:
            self.log(p, "sys")
        self.refresh_library()
        self.refresh_pack()
        missing = [n for n, e in self.data["pack"].items() if not self.voice_available(e["voice"])]
        if missing:
            self.log("These viewer voices aren't available any more: " + ", ".join(sorted(missing)) +
                     ". Swap them in Chat TTS → Voices.", "sys")
        self.download_pack_voices()
        self.warm_voices()

    def in_pack(self, vid):
        return any(e["voice"] == vid for e in self.data["pack"].values())

    def library_status(self, v, memo=None):
        """(text, tag) - says plainly whether the voice can be added now.
        memo: a dict kept for one pass over the library, so the list and each download's files are checked once
        instead of once per voice (the Add voices window was slow to open with a long list)."""
        vid = v["id"]
        kind = v["type"]
        if memo is None:
            if self.in_pack(vid):
                return "● In your list (can add again)", "inlist"
        else:
            if "pack" not in memo:
                memo["pack"] = {e["voice"] for e in self.data["pack"].values()}
            if vid in memo["pack"]:
                return "● In your list (can add again)", "inlist"
        if vid.startswith(hq.PREFIX):
            if memo is None or "hq" not in memo:
                ok = self.speaker.hq.installed()
                if memo is not None:
                    memo["hq"] = ok
            else:
                ok = memo["hq"]
            return ("✓ Ready (slow, graphics card)", "ready") if ok else ("⬇ 4.5 GB install - strong graphics card", "dl")
        if (sv.is_ours(vid) and not sv.installed(sv.model_of(vid))) or \
                (vid.startswith(KOKORO_PREFIX) and not KOKORO_INSTALLED) or \
                (vid.startswith(PIPER_PREFIX) and not PIPER_INSTALLED):
            return "✗ engine not installed", "no"
        if kind == "Online (Microsoft)":
            return ("☁ Ready (needs internet)", "online") if edge_tts is not None else ("✗ engine not installed", "no")
        key = self.dl_key(vid)
        if key and memo is not None:
            if ("ready", key) not in memo:
                memo[("ready", key)] = self.is_ready(key)
            ready = memo[("ready", key)]
        else:
            ready = not key or self.is_ready(key)
        if ready:
            return "✓ Ready to add", "ready"
        if key in self.downloading:
            return "⬇ downloading…", "dl"
        mb = self.dl_size(key)
        shared = {"kokoro": " (all Kokoro)"}.get(key) or (
            f" (all {sv.MODELS[key[7:]]['label']})" if key.startswith("sherpa:") and key != "sherpa:pocket" else "")
        return (f"⬇ {mb} MB download{shared}" if mb else "⬇ needs a download"), "dl"

    def refresh_library(self):
        self.lib_tree.delete(*self.lib_tree.get_children())
        q = self.search_var.get().strip().lower()
        lang = self.lang_var.get()
        kind = self.type_var.get()
        shown, memo = 0, {}
        for v in self.library:
            is_english = v["locale"].lower().startswith("en")
            if lang == LANG_FILTERS[0] and not is_english:
                continue
            if lang == LANG_FILTERS[1] and is_english:
                continue
            if kind != TYPE_FILTERS[0] and v["type"] != kind:
                continue
            if q and q not in f"{v['name']} {v['accent']} {v['id']} {v['gender']} {v['type']}".lower():
                continue
            status, tag = self.library_status(v, memo)
            show = self.avail_var.get()
            if show != AVAIL_FILTERS[0] and not {
                    AVAIL_FILTERS[1]: tag == "ready", AVAIL_FILTERS[2]: tag == "dl", AVAIL_FILTERS[3]: tag == "online",
                    AVAIL_FILTERS[4]: bool(v.get("new")), AVAIL_FILTERS[5]: tag == "inlist",
                    AVAIL_FILTERS[6]: tag != "inlist"}.get(show, True):
                continue
            name = ("★ " if v.get("new") else "") + v["name"] + (f"  ({v['quality']})" if v.get("quality") else "")
            self.lib_tree.insert("", "end", iid=v["id"], values=(
                name, v["accent"], v["gender"], v["type"], status), tags=(tag,))
            shown += 1
        self.library_count_var.set(f"{shown} of {len(self.library)} voices" if self.library else "No voices found")

    def selected_library(self):
        sel = self.lib_tree.selection()
        if not sel:
            messagebox.showinfo(APP_NAME, "Click a voice in the list first.")
            return None
        return sel[0]

    # Downloads: "kokoro" (one file set for every Kokoro voice) or a Piper voice key
    def dl_key(self, vid):
        if vid.startswith(hq.PREFIX):
            return "hq"
        if sv.is_ours(vid):
            return "sherpa:" + sv.model_of(vid)
        if vid.startswith(KOKORO_PREFIX):
            return "kokoro"
        if vid.startswith(PIPER_PREFIX):
            return vid[len(PIPER_PREFIX):]
        return None

    def dl_label(self, key):
        if key == "hq":
            return "the high-quality voices"
        if key.startswith("sherpa:"):
            return f"the {sv.MODELS[key[7:]]['label']} voices"
        return "the Kokoro voices" if key == "kokoro" else f"the voice '{key}'"

    def is_ready(self, key):
        if key == "hq":
            return self.speaker.hq.installed()
        if key.startswith("sherpa:"):
            return self.sherpa.is_downloaded(key[7:])
        return self.kokoro.is_downloaded() if key == "kokoro" else self.piper.is_downloaded(key)

    def dl_size(self, key):
        if key == "hq":
            return 4500
        if key.startswith("sherpa:"):
            return self.sherpa.size_mb(key[7:])
        return KOKORO_DOWNLOAD_MB if key == "kokoro" else self.piper.size_mb(key)

    def run_download(self, key):
        progress = lambda d, t: self.events.put(("download", (key, d, t)))
        if key.startswith("sherpa:"):
            self.sherpa.download(key[7:], progress)
        elif key == "kokoro":
            self.kokoro.download(progress)
        else:
            self.piper.download(key, progress)

    def start_download(self, key, then=None):
        """Download in the background, then optionally run `then` on the main thread."""
        if self.is_ready(key):
            if then:
                then()
            return
        if key == "hq":   # an engine install, done by Chimpanzee (shows on its progress bar)
            if not self.embedded:
                messagebox.showinfo(APP_NAME, "High-quality voices are installed from Chimpanzee.")
                return
            if messagebox.askyesno(APP_NAME, hq.WARNING + "\n\nInstall them now (about 4.5 GB)?"):
                self.host.install_group(hq.GROUP, then=lambda: (self.refresh_library(), then() if then else None))
            return
        if key in self.downloading:
            return
        self.downloading.add(key)
        self.refresh_library()
        self.refresh_pack()

        def work():
            error = None
            try:
                self.run_download(key)
            except Exception as e:
                error = str(e) or e.__class__.__name__
            self.events.put(("downloaded", (key, error)))
            if then and not error:
                self.events.put(("call", then))
        threading.Thread(target=work, daemon=True).start()

    def download_pack_voices(self):
        """Fetch the offline voices the viewer voices use - default and backup first - so they're ready."""
        keys = []
        first = [self.data["pack"].get(self.s.get("default_voice")), self.backup_entry()]
        for e in [x for x in first if x] + list(self.data["pack"].values()):
            k = self.dl_key(e["voice"])
            if k and k not in keys and not self.is_ready(k):
                keys.append(k)
        keys = [k for k in keys if k != "hq" and (sv.installed(k[7:]) if k.startswith("sherpa:") else
                                    KOKORO_INSTALLED if k == "kokoro" else PIPER_INSTALLED)]
        if not keys:
            return

        def work():
            for k in keys:
                if k in self.downloading:
                    continue
                self.events.put(("call", lambda k=k: (self.downloading.add(k), self.refresh_library(),
                                                      self.refresh_pack())))
                error = None
                try:
                    self.run_download(k)
                except Exception as e:
                    error = str(e) or e.__class__.__name__
                self.events.put(("downloaded", (k, error)))
        threading.Thread(target=work, daemon=True).start()

    def warm_voices(self):
        """Load the default and backup voices' models now, so the first message isn't slow."""
        for name in (self.s.get("default_voice"), self.s.get("backup_voice")):
            e = self.data["pack"].get(name or "")
            if not e or voice_kind(e["voice"]) == "Online (Microsoft)":
                continue
            key = self.dl_key(e["voice"])
            if key and not self.is_ready(key):
                continue
            if e["voice"].startswith(WIN_PREFIX) and not IS_WINDOWS:
                continue
            self.speaker.warm_up(e)

    def preview_library(self):
        vid = self.selected_library()
        if not vid:
            return
        entry = {"voice": vid, "rate": 0, "pitch": 0}
        key = self.dl_key(vid)
        if key == "hq" and not self.is_ready(key):
            self.start_download("hq", then=lambda: self.preview(entry))
            return
        if key and not self.is_ready(key):
            mb = self.dl_size(key)
            what = "All the Kokoro voices come in one" if key == "kokoro" else "This offline voice needs a"
            if not messagebox.askyesno(APP_NAME, f"{what} one-time download{f' ({mb} MB)' if mb else ''}. "
                                                 "Download it now?"):
                return
            self.start_download(key, then=lambda: self.preview(entry))
            return
        self.preview(entry)

    def base_name(self, vid):
        """Short command name: "Ryan" -> ryan, "Microsoft David Desktop" -> david"""
        words = [w for w in re.split(r"[\s_()]+", self.library_by_id[vid]["name"].lower())
                 if w and w not in ("microsoft", "desktop")]
        return words[0] if words else "voice"

    def add_many(self, entries):
        """entries: list of (base name, entry). Appends them all, so they get the next numbers."""
        first = len(self.data["pack"]) + 1
        for base, entry in entries:
            self.data["pack"][self.unique_name(base)] = entry
        self.save()
        self.refresh_pack()
        self.refresh_viewers()
        self.log(f"Added {len(entries)} voices as #{first}-#{len(self.data['pack'])}", "sys")
        for key in {self.dl_key(e["voice"]) for _, e in entries} - {None}:
            self.start_download(key)

    def add_all_shown(self):
        shown = list(self.lib_tree.get_children())
        new = [vid for vid in shown if not any(e["voice"] == vid for e in self.data["pack"].values())]
        if not new:
            messagebox.showinfo(APP_NAME, "Every voice in the list is already a viewer voice.")
            return
        if not messagebox.askyesno(APP_NAME, f"Add the {len(new)} voices in the list as viewer voices "
                                             f"#{len(self.data['pack']) + 1}-#{len(self.data['pack']) + len(new)}?\n\n"
                                             "Tip: use Search and the filters first to narrow it down."):
            return
        self.add_many([(self.base_name(vid), {"voice": vid, "rate": 0, "pitch": 0}) for vid in new])

    def add_kokoro_mixes(self):
        """Blend two Kokoro voices into a new one - lots of new voices for free."""
        if not KOKORO_INSTALLED:
            messagebox.showinfo(APP_NAME, "Kokoro isn't installed in this copy of the app.")
            return
        from tkinter import simpledialog
        count = simpledialog.askinteger(
            APP_NAME, "Each mix blends two Kokoro voices into a brand new voice.\n\nHow many mixes to add?",
            initialvalue=20, minvalue=1, maxvalue=300, parent=self.root)
        if not count:
            return
        good = [v for v, _, grade in KOKORO_ENGLISH if not grade.startswith(("D", "F"))]
        pool = [v for v, _, _ in KOKORO_ENGLISH]
        used = {e["voice"] for e in self.data["pack"].values()}
        pairs = []
        tries = 0
        while len(pairs) < count and tries < count * 50:
            tries += 1
            a = random.choice(good)  # at least one good-quality voice in every mix
            b = random.choice(pool)
            vid = KOKORO_PREFIX + "+".join(sorted((a, b)))
            if a != b and vid not in used:
                used.add(vid)
                pairs.append(("mix", {"voice": vid, "rate": 0, "pitch": 0}))
        self.add_many(pairs)

    def add_every_person(self):
        vid = self.selected_library()
        if not vid:
            return
        count = int(self.library_by_id[vid].get("speakers", 1) or 1)
        if count < 2:
            messagebox.showinfo(APP_NAME, "That voice is just one person. Pick a Piper pack that says "
                                          "\"(… people)\" - e.g. Vctk or Libritts. For Kokoro, try "
                                          "\"Add Kokoro mixes\" instead.")
            return
        if not messagebox.askyesno(APP_NAME, f"Add all {count} people from this pack as viewer voices "
                                             f"#{len(self.data['pack']) + 1}-#{len(self.data['pack']) + count}?"):
            return
        base = self.base_name(vid)[:12]
        self.add_many([(f"{base}{i + 1}", {"voice": vid, "rate": 0, "pitch": 0, "speaker": i})
                       for i in range(count)])

    def add_from_library(self):
        vid = self.selected_library()
        if not vid:
            return
        if vid.startswith(hq.PREFIX):
            if not self.speaker.hq.installed():
                self.start_download("hq")
                return
            if not messagebox.askyesno(APP_NAME, hq.WARNING + "\n\nAdd it anyway?"):
                return
        # Suggest a short command name: "Ryan" -> ryan, "Microsoft David Desktop" -> david
        name = self.unique_name(self.base_name(vid))
        dlg = VoiceDialog(self, "Add a viewer voice", vid, name)
        if dlg.result:
            self.store_pack_entry(*dlg.result)

    # ----- viewers ------------------------------------------------------- #

    def refresh_viewers(self):
        self.viewer_tree.delete(*self.viewer_tree.get_children())
        everyone = set(self.data["users"]) | set(self.data["locked"]) | set(self.data["muted"]) | \
            set(self.data["spotlight"])
        for user in sorted(everyone):
            key = self.data["users"].get(user)
            if key in self.data["pack"]:
                label = f"#{self.number_of(key)}  {key}"
            else:
                label = f"(default: {self.s['default_voice']})"
            status = []
            if user in self.data["spotlight"]:
                status.append("⭐ spotlight")
            if user in self.data["muted"]:
                status.append("🚫 muted")
            if self.is_locked(user):
                status.append("🔒 locked")
            if key and self.owners(key):
                status.append("exclusive voice")
            self.viewer_tree.insert("", "end", iid=user, values=(user, label, "   ".join(status)))
        self.refresh_spotlight()

    def selected_viewer(self):
        sel = self.viewer_tree.selection()
        if not sel:
            messagebox.showinfo(APP_NAME, "Click a viewer in the list first.")
            return None
        return sel[0]

    def change_viewer(self):
        user = self.selected_viewer()
        if not user:
            return
        self.choose_voice_for(user)

    def choose_voice_for(self, user):
        options = [n for n in self.data["pack"] if self.usable(user, n)]
        dlg = ChooseDialog(self, APP_NAME, f"Voice for {user}:", options, self.data["users"].get(user))
        if dlg.result:
            self.data["users"][user] = dlg.result
            self.save()
            self.refresh_viewers()
            return True
        return False

    def viewer_menu_popup(self, event):
        row = self.viewer_tree.identify_row(event.y)
        if row:
            self.viewer_tree.selection_set(row)
            self.viewer_menu.tk_popup(event.x_root, event.y_root)

    def give_exclusive(self):
        user = self.selected_viewer()
        if not user:
            return
        options = [n for n in self.data["pack"] if n not in (self.s["default_voice"], self.s.get("backup_voice"))
                   and self.is_enabled(n)]
        current = self.data["users"].get(user)
        dlg = ChooseDialog(self, APP_NAME, f"Pick a voice that only {user} can use:", options,
                           current if current in options else None)
        name = dlg.result
        if not name:
            return
        owners = self.owners(name)
        if owners and user not in owners:
            keep = messagebox.askyesnocancel(
                APP_NAME, f"'{name}' is already exclusive to {', '.join(owners)}.\n\n"
                          f"Yes = share it between them and {user}\nNo = make it {user}'s only")
            if keep is None:
                return
            owners = owners if keep else []
        self.set_owners(name, sorted(set(owners) | {user}))
        self.data["users"][user] = name
        self.save()
        self.refresh_viewers()
        self.viewer_tree.selection_set(user)
        self.log(f"🔊 {user} now uses #{self.number_of(name)} {name}", "sys")

    def add_viewer(self):
        from tkinter import simpledialog
        name = simpledialog.askstring(APP_NAME, "Their Twitch username:", parent=self.root)
        user = (name or "").strip().lstrip("@").lower()
        if not user:
            return
        if not re.fullmatch(r"[a-z0-9_]{1,25}", user):
            messagebox.showerror(APP_NAME, "That doesn't look like a Twitch username.")
            return
        if self.choose_voice_for(user):
            self.viewer_tree.selection_set(user)
            self.viewer_tree.see(user)

    FLAG_WORDS = {"locked": ("🔒 {u}'s voice is now locked", "🔓 {u}'s voice is now unlocked"),
                  "muted": ("🚫 {u} is muted - they won't be read", "{u} is unmuted"),
                  "spotlight": ("⭐ {u} is in the spotlight", "{u} is out of the spotlight")}

    def set_flag(self, name, user, on, by=None):
        """Locked / muted / spotlight lists."""
        if not re.fullmatch(r"[a-z0-9_]{1,25}", user):
            return
        items = self.data[name]
        if on and user not in items:
            items.append(user)
        elif not on and user in items:
            items.remove(user)
        self.save()
        self.refresh_viewers()
        self.log(self.FLAG_WORDS[name][0 if on else 1].format(u=user) + (f" (by {by})" if by else ""), "sys")

    def set_lock(self, user, locked, by=None):
        self.set_flag("locked", user, locked, by)

    def toggle_flag(self, name):
        user = self.selected_viewer()
        if user:
            self.set_flag(name, user, user not in self.data[name])
            self.viewer_tree.selection_set(user)

    def toggle_lock(self):
        self.toggle_flag("locked")

    def spotlight_off(self, by=None):
        if self.data["spotlight"]:
            self.data["spotlight"] = []
            self.save()
            self.refresh_viewers()
            self.log("Spotlight is off - everyone is read again" + (f" (by {by})" if by else ""), "sys")

    def refresh_spotlight(self):
        if not hasattr(self, "spot_frame"):
            return
        if self.data["spotlight"]:
            self.spot_var.set("⭐ Spotlight is on - only reading: " + ", ".join(self.data["spotlight"]))
            if not self.spot_frame.winfo_manager():
                self.spot_frame.pack(fill="x", pady=(0, 6), before=self.log_frame)
        else:
            self.spot_frame.pack_forget()

    def reset_viewer(self):
        user = self.selected_viewer()
        if user:
            self.data["users"].pop(user, None)
            self.save()
            self.refresh_viewers()

    # ----- settings ------------------------------------------------------ #

    def save_settings(self, quiet=False):
        """Settings save themselves a moment after any change (quiet=True)."""
        self._autosave_pending = None
        new = {}
        for key, var in self.svars.items():
            try:
                val = var.get()
            except tk.TclError:
                val = ""
            if isinstance(DEFAULT_SETTINGS[key], bool):
                new[key] = bool(val)
            elif isinstance(DEFAULT_SETTINGS[key], int):
                try:
                    new[key] = int(float(val))
                except ValueError:
                    if not quiet:
                        messagebox.showerror(APP_NAME, "The number boxes need whole numbers.")
                    return False  # wait until it's a number
            else:
                new[key] = str(val).strip()
        new["max_chars"] = max(0, min(500, new["max_chars"]))
        new["max_queue"] = max(1, min(100, new["max_queue"]))
        new["cooldown"] = max(0, min(3600, new["cooldown"]))
        if self.embedded:
            new.pop("theme", None)
        theme_changed = new.get("theme") != self.s.get("theme")
        self.s.update(new)
        for key in ("max_chars", "max_queue", "cooldown"):
            if self.svars[key].get() != str(self.s[key]):
                self.svars[key].set(str(self.s[key]))
        self.save()
        self.apply_experimental()
        if theme_changed:
            self.apply_theme()
        if not quiet:
            self.log("Settings saved", "sys")
        return True

    def update_engine(self, quiet):
        """Microsoft changes the online voice service now and then, and edge-tts keeps up with it.
        A new copy is downloaded next to the settings, tested, and only then used (from the next start)."""
        py = BUNDLED_PYTHON
        if self.embedded:
            py = os.path.join(os.path.dirname(sys.executable), "python.exe")
        if not (IS_WINDOWS and os.path.exists(py)):
            if not quiet:
                self.log("Updating the online voices only works in the packaged Windows version.", "sys")
            return
        self.s["last_update_check"] = time.time()
        self.save()
        if not quiet:
            self.log("Checking for an update to the online voices…", "sys")

        def say(msg):
            if msg:
                self.events.put(("log", msg))

        def work():
            try:
                current = importlib.metadata.version("edge-tts")
            except Exception:
                current = None
            new_dir = ENGINE_DIR + ".new"
            shutil.rmtree(new_dir, ignore_errors=True)
            try:
                if self.embedded:
                    from ..envs import uv_exe
                    cmd = [uv_exe(), "pip", "install", "--python", py, "--upgrade", "--target", new_dir,
                           "--only-binary", ":all:", "-q", "edge-tts"]
                else:
                    cmd = [py, "-m", "pip", "install", "--upgrade", "--target", new_dir, "--only-binary=:all:",
                           "--disable-pip-version-check", "--no-warn-script-location", "-q", "edge-tts"]
                r = run_hidden(cmd, timeout=300)
                if r.returncode != 0:
                    detail = ((r.stderr or r.stdout).strip().splitlines() or ["unknown error"])[-1]
                    raise RuntimeError(detail)
                found = [d for d in os.listdir(new_dir) if d.startswith("edge_tts-") and d.endswith(".dist-info")]
                latest = found[0][len("edge_tts-"):-len(".dist-info")] if found else None
                if not latest or latest == current:
                    shutil.rmtree(new_dir, ignore_errors=True)
                    say(None if quiet else "Online voices are already up to date.")
                    return
                test = run_hidden([py, "-s", "-c",
                                   f"import sys; sys.path.insert(0, {new_dir!r}); import edge_tts, aiohttp"], timeout=60)
                if test.returncode != 0:
                    raise RuntimeError("the new version didn't load, so it wasn't used")
                open(os.path.join(new_dir, "verified"), "w").close()
                shutil.rmtree(ENGINE_DIR, ignore_errors=True)
                os.replace(new_dir, ENGINE_DIR)
                say(f"Online voices updated ({current} → {latest}). Restart Chat TTS to use the update.")
            except Exception as e:
                shutil.rmtree(new_dir, ignore_errors=True)
                say(None if quiet else f"Couldn't update the online voices: {e}")
        threading.Thread(target=work, daemon=True).start()

    # ----- voice test ----------------------------------------------------- #

    def test_voices(self, write=None):
        """Try one voice of each kind and show exactly what happens - handy when something's not working.
        write: where each line goes (Chimpanzee's window shows them in Live chat); otherwise a small window."""
        if write is not None:
            return self._test_voices(write)
        win = tk.Toplevel(self.root)
        win.title("Test voices - Chat TTS")
        win.transient(self.root)
        win.geometry(self.px(700, 460))
        f = ttk.Frame(win, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Testing each kind of voice - you should hear each one.",
                  font=("Segoe UI", 10, "bold")).pack(anchor="w")
        out = tk.Text(f, wrap="word", height=16, relief="flat", font=("Consolas", 9), padx=8, pady=6)
        out.pack(fill="both", expand=True, pady=8)
        self.style_text(out)
        b = ttk.Frame(f)
        b.pack(fill="x")

        def copy():
            self.root.clipboard_clear()
            self.root.clipboard_append(out.get("1.0", "end"))
        ttk.Button(b, text="Copy results", command=copy).pack(side="left")
        ttk.Button(b, text="Close", command=win.destroy).pack(side="right")
        self.dark_title_bar(win)

        def write(line):
            if win.winfo_exists():
                out.insert("end", line + "\n")
                out.see("end")
        self._test_voices(write)

    def _test_voices(self, write):
        tests = []
        default = self.data["pack"].get(self.s.get("default_voice"))
        if default:
            tests.append((f"Default voice ({self.s['default_voice']})", default))
        tests.append(("Online (Microsoft)", {"voice": "en-US-AvaMultilingualNeural"}))
        tests.append(("Offline (Kokoro)", {"voice": "kokoro:af_heart"}))
        piper = next((e for e in self.data["pack"].values() if e["voice"].startswith(PIPER_PREFIX)),
                     {"voice": "piper:en_GB-northern_english_male-medium"})
        tests.append(("Offline (Piper)", piper))
        win_voice = next((v["id"] for v in self.library if v["id"].startswith(WIN_PREFIX)), None)
        if win_voice:
            tests.append(("Offline (Windows)", {"voice": win_voice}))
        for k, info in sv.MODELS.items():
            vid = sv.CLONE_PREFIX + "bria" if k == "pocket" else f"{sv.SHERPA_PREFIX}{k}:0"
            tests.append((info["type"], next((e for e in self.data["pack"].values()
                                              if sv.model_of(e["voice"]) == k), {"voice": vid})))
        try:
            engine = importlib.metadata.version("edge-tts")
        except Exception:
            engine = "not installed"
        write(f"Chat TTS {APP_VERSION} · Python {sys.version.split()[0]} · online engine {engine}"
              f"{' (updated copy)' if ENGINE_DIR in sys.path else ''} · {sys.platform}")
        write("")

        def work():
            for label, entry in tests:
                entry = dict(entry)
                key = self.dl_key(entry["voice"])
                if key and not self.is_ready(key):
                    self.events.put(("call", lambda l=label: write(f"–  {l}: not downloaded yet "
                                                                     "(it downloads in the background)")))
                    continue
                start = time.time()
                try:
                    path = self.speaker.make_audio(entry, "Testing, one two three.")
                    took = time.time() - start
                    self.speaker.play(path)
                    self.speaker.remove(path)
                    msg = f"✓  {label}: OK (made in {took:.1f}s)"
                except Exception as e:
                    msg = f"✗  {label}: {e.__class__.__name__}: {e}"
                    write_error_log(f"Voice test failed: {label}")
                self.events.put(("call", lambda m=msg: write(m)))
            self.events.put(("call", lambda: write("\nDone. If something failed, press Copy results and "
                                                    "send it to whoever set this up.")))
        threading.Thread(target=work, daemon=True).start()

    def close(self):
        self.s["preview_text"] = self.preview_text_var.get().strip() or DEFAULT_SETTINGS["preview_text"]
        self.save()
        if self.chat:
            self.chat.stop()
        self.stop_streamlabs()
        if self.speaker.gate:
            self.speaker.gate.stop()
        if getattr(self, "hotkeys", None):
            self.hotkeys.stop()
        self.speaker.shutdown()

    def on_close(self):
        self.close()
        self.root.destroy()

    # ----- new bits: experimental, speed test, custom voices ----- #
    def apply_experimental(self):
        self.speaker.even_volume = bool(self.s.get("even_volume", True))
        self.speaker.speedup = bool(self.s.get("x_speedup"))
        mic = self.s.get("x_mic") or ""
        mic = "" if mic.startswith("Default") else mic
        gate = self.speaker.gate
        if self.s.get("x_wait_mic"):
            if gate and gate.device != mic:
                gate.stop()
                gate = None
            if not gate:
                gate = xp.MicGate(mic)
                if not gate.start():
                    self.log(f"Experimental: couldn't open the microphone ({gate.error})", "sys")
                    gate = None
            self.speaker.gate = gate
        elif gate:
            gate.stop()
            self.speaker.gate = None
        if not getattr(self, "_mic_meter", None):
            self._mic_meter = True
            self.root.after(300, self.update_mic_meter)

    def update_mic_meter(self):
        gate = self.speaker.gate
        if hasattr(self, "mic_state"):
            self.mic_state.set("" if not gate else ("● you're talking" if gate.talking() else "○ quiet"))
        self.root.after(250, self.update_mic_meter)

    def apply_hotkeys(self):
        from . import hotkeys as hk
        combos = dict(DEFAULT_SETTINGS["hotkeys"], **(self.s.get("hotkeys") or {}))
        if self.hotkeys is None:
            def hit(action):
                fn = {"skip": self.skip, "pause": self.toggle_pause, "clear": self.clear_queue}.get(action)
                if fn:
                    self.events.put(("call", fn))
            self.hotkeys = hk.Hotkeys(hit)
        self.hotkeys.set(combos)
        text = hk.describe(combos.get("skip"))
        self.hotkey_var.set(f"⌨ {text}" if combos.get("skip") else "⌨ Set a hotkey")
        for a in self.hotkeys.failed:
            self.log(f"The hotkey {hk.describe(combos[a])} is already used by another program - pick another "
                     "(click ⌨ next to Skip).", "sys")

    def open_hotkeys(self):
        from . import hotkeys as hk
        combos = dict(DEFAULT_SETTINGS["hotkeys"], **(self.s.get("hotkeys") or {}))
        win = tk.Toplevel(self.root)
        win.title("Hotkeys - Chat TTS")
        win.transient(self.root.winfo_toplevel())
        win.resizable(False, False)
        f = ttk.Frame(win, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Shortcuts that work anywhere - even while a game is in front.",
                  font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(f, foreground="#8a8a8a", text="Click a box, then press the keys (e.g. Ctrl + Alt + S). "
                                                "Backspace clears it.").grid(row=1, column=0, columnspan=3,
                                                                             sticky="w", pady=(2, 10))
        boxes = {}
        for r, (action, label) in enumerate(hk.ACTIONS, start=2):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 12))
            var = tk.StringVar(value=hk.describe(combos.get(action)))
            e = ttk.Entry(f, textvariable=var, width=22, justify="center")
            e.grid(row=r, column=1, sticky="w")
            e.combo = list(combos.get(action) or [])

            def key(ev, e=e, var=var):
                ks = ev.keysym
                if ks in ("Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R", "Win_L", "Win_R",
                          "Super_L", "Super_R", "Meta_L", "Meta_R"):
                    return "break"
                if ks in ("BackSpace", "Escape"):
                    e.combo = []
                    var.set(hk.describe([]))
                    return "break"
                if not hk.vk_of(ks):
                    return "break"
                mods = []
                if ev.state & 0x4:
                    mods.append("Ctrl")
                if ev.state & (0x20000 if IS_WINDOWS else 0x8):
                    mods.append("Alt")
                if ev.state & 0x1:
                    mods.append("Shift")
                if not mods and not (ks.startswith("F") and ks[1:].isdigit()):
                    var.set("add Ctrl, Alt or Shift")
                    return "break"
                e.combo = mods + [ks.upper() if len(ks) == 1 else ks]
                var.set(hk.describe(e.combo))
                return "break"
            e.bind("<KeyPress>", key)
            boxes[action] = e
        b = ttk.Frame(f)
        b.grid(row=10, column=0, columnspan=3, sticky="e", pady=(12, 0))

        def save():
            self.s["hotkeys"] = {a: list(e.combo) for a, e in boxes.items()}
            self.save()
            self.apply_hotkeys()
            win.destroy()
        ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(b, text="Save", style="Accent.TButton", command=save).pack(side="right", padx=6)
        self.dark_title_bar(win)

    def px(self, w, h):
        """Window size that stays the same on high-DPI screens (Tk sizes are in real pixels)."""
        try:
            f = max(1.0, float(self.root.tk.call("tk", "scaling")) / 1.3333)
        except Exception:
            f = 1.0
        return f"{int(w * f)}x{int(h * f)}"

    def open_bench(self):
        from .bench import BenchWindow
        BenchWindow(self)

    def open_custom_voices(self):
        from .custom_voice import CustomVoices
        CustomVoices(self)


def main():
    if IS_WINDOWS:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on high-DPI screens
        except Exception:
            pass
        try:  # own taskbar icon instead of Python's
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ChatTTS.App")
        except Exception:
            pass
    move_old_data()
    root = tk.Tk()
    try:
        App(root)
    except Exception:
        write_error_log("Startup failed")
        messagebox.showerror(APP_NAME, f"Chat TTS couldn't start. Details are in:\n{ERROR_LOG}")
        raise
    root.mainloop()


if __name__ == "__main__":
    main()
