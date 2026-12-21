"""Checking GitHub for a newer Chimpanzee, and updating when you say so (never by itself).
Settings, clips, looks and voices live outside the app folder, so an update keeps all of them."""
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from . import VERSION, paths

REPO = "7coran/chimpanzee"
PAGE = f"https://github.com/{REPO}"
API = f"https://api.github.com/repos/{REPO}/releases/latest"


def _num(v):
    out = []
    for part in str(v).lstrip("vV").split("."):
        digits = "".join(c for c in part if c.isdigit())
        out.append(int(digits or 0))
    return tuple(out + [0] * (3 - len(out)))


def latest(timeout=8):
    """{'version', 'notes', 'url' (installer), 'page'} for the newest release, or None."""
    req = urllib.request.Request(API, headers={"Accept": "application/vnd.github+json",
                                              "User-Agent": f"ReelStudio/{VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode("utf-8"))
    exe = next((a["browser_download_url"] for a in d.get("assets") or []
                if a.get("name", "").lower().endswith("setup.exe")), None)
    return {"version": str(d.get("tag_name", "")).lstrip("vV"), "notes": (d.get("body") or "").strip(),
            "url": exe, "page": d.get("html_url") or PAGE}


def newer(info):
    return bool(info and info.get("version") and _num(info["version"]) > _num(VERSION))


def installed():
    """True when running from the installed app (which the installer can replace), not a dev or portable copy."""
    here = Path(__file__).resolve().parents[2]
    return paths.IS_WINDOWS and (here / "unins000.exe").exists()


def download(info, progress=None, cancel=None):
    dst = Path(tempfile.gettempdir()) / f"Chimpanzee-Setup-{info['version']}.exe"
    req = urllib.request.Request(info["url"], headers={"User-Agent": f"ReelStudio/{VERSION}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        tmp = dst.with_suffix(".part")
        with open(tmp, "wb") as f:
            while True:
                if cancel and cancel.cancelled:
                    raise RuntimeError("Cancelled")
                b = r.read(1 << 16)
                if not b:
                    break
                f.write(b)
                got += len(b)
                if progress and total:
                    progress(got / total, f"Downloading Chimpanzee {info['version']} "
                                          f"({got // 1_000_000} of {total // 1_000_000} MB)")
    if total and got != total:               # the connection dropped: half an installer mustn't be run
        tmp.unlink(missing_ok=True)
        raise RuntimeError("The download stopped before it was finished - try again")
    os.replace(tmp, dst)
    return dst


def run_installer(setup):
    """Start the installer (it shows its own progress, replaces the app and starts it again), detached so it
    keeps going when Chimpanzee closes."""
    from .util import BREAKAWAY
    flags = 0x00000008 | BREAKAWAY   # DETACHED_PROCESS, out of Chimpanzee's job
    subprocess.Popen([str(setup), "/SILENT", "/SP-", "/NOCANCEL", "/CLOSEAPPLICATIONS"], creationflags=flags,
                     close_fds=True)
