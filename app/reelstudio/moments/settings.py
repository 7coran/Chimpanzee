import json
import shutil

from . import paths

DEFAULTS = {
    "output_dir": "",
    "clip_length": 30,
    "max_moments": 25,
    "preset": "funny",
    "weights": None,
    "use_motion": True,
    "use_speech": False,
    "speech_top": 30,
    "chat_delay": 6.0,
    "export_mode": "exact",
    "export_all_audio": False,
    "recent": [],
    "keywords": "",
}


def bring_over_vodscout():
    """First run after the merge: take the separate VOD Scout app's scans and recent
    VODs, so nothing has to be scanned again."""
    if paths.SETTINGS_FILE.exists():
        return
    old = paths.old_vodscout_dir()
    try:
        if (old / "scans").is_dir():
            paths.SCANS_DIR.mkdir(parents=True, exist_ok=True)
            for f in (old / "scans").iterdir():
                dst = paths.SCANS_DIR / f.name
                if f.is_file() and not dst.exists():
                    shutil.copy2(f, dst)
        if (old / "settings.json").exists():
            data = json.loads((old / "settings.json").read_text(encoding="utf-8"))
            keep = {k: v for k, v in data.items() if k in DEFAULTS and k != "output_dir"}
            paths.ensure_dirs()
            paths.SETTINGS_FILE.write_text(json.dumps(keep, indent=2), encoding="utf-8")
    except (OSError, ValueError):
        pass


class Settings:
    def __init__(self):
        bring_over_vodscout()
        self.data = dict(DEFAULTS)
        try:
            self.data.update(json.loads(paths.SETTINGS_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass

    def get(self, k):
        return self.data.get(k, DEFAULTS.get(k))

    def set(self, k, v, save=True):
        self.data[k] = v
        if save:
            self.save()

    def save(self):
        paths.ensure_dirs()
        tmp = paths.SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        tmp.replace(paths.SETTINGS_FILE)
