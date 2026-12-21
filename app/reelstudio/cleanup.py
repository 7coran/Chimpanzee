"""Old working files, removed now and then so they do not pile up for ever. Only ever touches files the app makes for
itself in its work and proxies folders and can make again: never clips, reels, versions, projects or settings."""
import shutil
import time

from . import paths
from .util import log

DAY = 86400
# left behind when the app closes in the middle of a job (each removes its own when it finishes)
JOBS = ("job-*", "tx-*", "spk-*", "asrtest-*", "compare-*", "highlights-*")
PICTURES = ("still-*.png", "webstill-*", "style-*.png", "preset-*.png", "look-*.png", "cmp-*.png")
PLAYED = ("review-*.mp4", "review-*.txt", "preview-*.mp4")
PER_CLIP = ("thumbs", "frames", "waves")       # "<clip id>-...": made again when they're needed


def _age(f):
    return (time.time() - f.stat().st_mtime) / DAY


def _drop(f):
    """Bytes freed (0 if Windows is still using it: next time)."""
    try:
        if f.is_dir():
            n = sum(x.stat().st_size for x in f.rglob("*") if x.is_file())
            shutil.rmtree(f, ignore_errors=True)
        else:
            n = f.stat().st_size
            f.unlink()
        return 0 if f.exists() else n
    except OSError:
        return 0


def run(clip_ids):
    """clip_ids: the clips there are now. Returns the bytes freed."""
    work, ids, old = paths.WORK_DIR, set(clip_ids), []
    if not work.is_dir():
        return 0
    for pats, days in ((JOBS, 2), (PICTURES, 1), (PLAYED, 3)):
        for pat in pats:
            old += [(f, days) for f in work.glob(pat)]
    for name in PER_CLIP:
        old += [(f, 45 if f.name.split("-")[0] in ids else 1) for f in (work / name).glob("*-*")]
    old += [(f, 21) for f in (work / "vods").glob("twitch-*")]        # streams' sound: got again if it's needed
    # green-screen copies take minutes to make: kept as long as their clip is there
    old += [(f, 45 if f.name.startswith("m-") else 2) for f in (work / "keyed").glob("*-*")
            if f.name.split("-")[0] not in ids]
    old += [(f, 45) for f in (paths.LOCAL_DIR / "proxies").glob("*-*.mp4")]    # light copies for playing in the window
    freed = 0
    for f, days in old:
        try:
            if _age(f) > days:
                freed += _drop(f)
        except OSError:
            pass
    if freed:
        log.info("cleaned up %.0f MB of old working files", freed / 1e6)
    return freed
