"""App settings with defaults. Saved values are merged over defaults, so new
versions add options without wiping anything the user already set."""
import copy
import shutil
import time

from . import paths
from .util import load_json, save_json

DEFAULTS = {
    "theme": "system",            # system / light / dark / classic / classic_dark
    "update_check": True,         # look on GitHub for a newer version (never updates by itself)
    "update_skip": "",            # a version you said "not this one" to
    "output_dir": "",
    "quality": "high",            # high / balanced / small
    "encoder": "auto",            # auto / nvenc / x264
    "fps": "source",              # source / 30 / 60
    "loudnorm": True,
    "save_srt": False,
    "parallel_renders": 1,
    "web_ui": True,               # open in the new window (Tauri); off = the classic window
    "auto_pipeline": True,        # face + transcribe + render when clips are added
    "default_layout": "split_top",
    "default_split": 0.40,
    "default_game_mode": "crop",
    "default_style": "bold_pop",
    "default_caption_pos": "split",
    "default_edit": {},
    # speech
    "asr_engine": "cohere2",
    "asr_model": {},              # engine id -> model choice
    "diar_engine": "none",        # who's talking: off by default (people can turn it on in Settings)
    "diar_threshold": 0.75,       # quick detector: higher = fewer, steadier people
    "separator": "none",
    "aligner": "none",
    "language": "auto",
    "num_speakers": 0,            # 0 = auto
    "vocabulary": "",
    "api_keys": {},               # name -> key
    "role": "",
    "my_twitch_name": "",          # a clipper's own Twitch name, to pull just the clips they made
    "only_my_clips": False,                    # streamer / clipper (asked on first start)
    "collect_stream_clips": True,  # gather clips viewers make, for review when the stream ends
    "stream_watch": {},
    "stream_sessions": [],
    "chat_tts": True,             # chat read out by a TTS app: label those lines from the chat replay
    "show_chat": True,            # old: stream chat on / off for every reel. Now each look has it (Stream chat);
                                  # kept only so looks saved before that start the way this was set
    "onboarding": 0,              # which first-start steps + tour you've been through (web/onboard_web.LATEST)
    "my_style_done": False,       # every user gets one look of their own, "My Style" (presets.ensure_my_style)
    "device": "auto",             # auto / cuda / cpu
    # posting
    "browser": "auto",            # auto / edge / chrome / path
    "review_before_post": True,
    "yt_visibility": "public",
    "default_title": "{name}",
    "default_caption": "",
    "default_hashtags": "#gaming #funny #shorts",
    # home / auto-posting
    "ui_version": 2,
    "advanced_tabs": False,
    "import_source": "twitch",    # twitch / vodscout
    "twitch_channel": "",
    "import_hours": 168,
    "import_limit": 10,
    "import_min_views": 0,
    "vodscout_which": "ticked",   # ticked / top
    "vodscout_top": 5,
    "home_accounts": None,        # None = all accounts ticked
    "home_gap": 0,                # minutes between posts to the same account (0 = straight away)
    "home_review": False,
    "pick_best": True,
    "default_preset": "A",     # the look new reels get (Upload → New reels use)
    "auto_check_hours": 0,        # 0 = off; else look for new clips every N hours while open
    "last_auto_check": 0,
    # window
    "geometry": "",
    "last_dir": "",
}


class Settings:
    def __init__(self):
        paths.ensure_dirs()
        saved = load_json(paths.SETTINGS_FILE, {})
        self.data = copy.deepcopy(DEFAULTS)
        if isinstance(saved, dict):
            for k, v in saved.items():
                self.data[k] = v
        if int(self.data.get("ui_version") or 0) < 2:
            # 1.3: the look now matches Chat TTS (plain Windows, follows light/dark mode)
            self.data["theme"] = "system"
            self.data["ui_version"] = 2
            self.data["advanced_tabs"] = False
        if int(self.data.get("ui_version") or 0) < 3:
            # 1.6 brought the other speech engines back; a choice saved before then was made when Cohere 2
            # wasn't on offer, so start everyone on the engine that won the test
            self.data["asr_engine"] = "cohere2"
            self.data["ui_version"] = 3
        if int(self.data.get("ui_version") or 0) < 4:
            self.data["save_srt"] = False      # subtitle files are now opt-in (Settings → General)
            self.data["ui_version"] = 4
        if not self.data.get("output_dir"):
            self.data["output_dir"] = str(paths.default_output_dir())
        self._backup_once()

    def _backup_once(self):
        if paths.SETTINGS_FILE.exists():
            try:
                stamp = time.strftime("%Y%m%d")
                dst = paths.BACKUP_DIR / f"settings-{stamp}.json"
                if not dst.exists():
                    shutil.copyfile(paths.SETTINGS_FILE, dst)
                olds = sorted(paths.BACKUP_DIR.glob("settings-*.json"))
                for old in olds[:-10]:
                    old.unlink(missing_ok=True)
            except OSError:
                pass

    def get(self, key, default=None):
        return self.data.get(key, DEFAULTS.get(key, default))

    def __getitem__(self, key):
        return self.get(key)

    def set(self, key, value, save=True):
        self.data[key] = value
        if save:
            self.save()

    def api_key(self, name):
        key = (self.data.get("api_keys") or {}).get(name, "").strip()
        if not key and name == "huggingface":
            key = existing_hf_token()
        return key

    def save(self):
        save_json(paths.SETTINGS_FILE, self.data)


def existing_hf_token():
    """A Hugging Face token already on this PC (HF_TOKEN, or from 'huggingface-cli login'
    / 'hf auth login'). Chimpanzee keeps its models in its own folder, so the engines
    wouldn't find that login by themselves."""
    import os
    from pathlib import Path
    for var in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
        if os.environ.get(var, "").strip():
            return os.environ[var].strip()
    homes = [os.environ.get("HF_HOME"), str(Path.home() / ".cache" / "huggingface")]
    for h in homes:
        if not h:
            continue
        try:
            t = (Path(h) / "token").read_text(encoding="utf-8").strip()
            if t:
                return t
        except OSError:
            pass
    return ""
