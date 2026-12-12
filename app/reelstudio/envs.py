"""Installs each engine group into its own Python environment using uv.

uv shares one package cache, so PyTorch is only downloaded once even though
several engines use it (environments are hard-linked from the cache)."""
import json
import os
import shutil
import subprocess
import sys

from . import paths
from .engines.registry import GROUPS, TORCH_INDEX
from .util import Cancelled, NO_WINDOW, log

PYTHON_VERSION = "3.12"


def uv_exe():
    if paths.IS_WINDOWS:
        for cand in (paths.APP_ROOT.parent / "uv.exe", paths.APP_ROOT / "uv.exe",
                     paths.APP_ROOT.parent / "tools" / "uv.exe"):
            if cand.exists():
                return str(cand)
    found = shutil.which("uv")
    if found:
        return found
    raise RuntimeError("uv (the installer Reel Studio uses for engines) is missing from the app folder.")


def env_dir(group):
    return paths.ENVS_DIR / group


def python_path(group):
    d = env_dir(group)
    return d / ("Scripts/python.exe" if paths.IS_WINDOWS else "bin/python")


def _spec(group):
    g = GROUPS[group]
    return {"requirements": g["requirements"], "torch": bool(g.get("torch")), "python": PYTHON_VERSION,
            "version": 1}


def is_installed(group):
    marker = env_dir(group) / "reelstudio-env.json"
    if not marker.exists() or not python_path(group).exists():
        return False
    try:
        return json.loads(marker.read_text(encoding="utf-8")) == _spec(group)
    except Exception:
        return False


def _run(cmd, on_line, cancel):
    log.info("uv: %s", " ".join(cmd))
    env = dict(os.environ)
    env.setdefault("UV_LINK_MODE", "hardlink")
    env["UV_NO_PROGRESS"] = "1"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", env=env, creationflags=NO_WINDOW)
    tail = []
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            tail.append(line)
            del tail[:-40]
            if on_line:
                on_line(line)
        if cancel and cancel.cancelled:
            proc.kill()
            raise Cancelled()
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError("Install failed:\n" + "\n".join(tail[-12:]))


def install(group, on_line=None, cancel=None):
    """Create/refresh the environment for an engine group."""
    paths.ensure_dirs()
    uv = uv_exe()
    d = env_dir(group)
    spec = _spec(group)
    if d.exists() and not is_installed(group):
        shutil.rmtree(d, ignore_errors=True)
    if on_line:
        on_line(f"Setting up {GROUPS[group]['label']} ({GROUPS[group].get('size', '')})…")
    _run([uv, "venv", "--python", PYTHON_VERSION, "--allow-existing", str(d)], on_line, cancel)
    cmd = [uv, "pip", "install", "--python", str(python_path(group))]
    if spec["torch"]:
        cmd += ["--torch-backend", TORCH_INDEX]
    cmd += spec["requirements"]
    _run(cmd, on_line, cancel)
    (d / "reelstudio-env.json").write_text(json.dumps(spec), encoding="utf-8")
    if on_line:
        on_line("Installed.")


def remove(group):
    shutil.rmtree(env_dir(group), ignore_errors=True)


def size_on_disk(group):
    d = env_dir(group)
    if not d.exists():
        return 0
    total = 0
    for root, _, files in os.walk(d):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def worker_env(extra=None):
    env = dict(os.environ)
    env.update(paths.model_env())
    env["PYTHONPATH"] = str(paths.APP_ROOT)
    env["PYTHONNOUSERSITE"] = "1"
    if extra:
        env.update({k: v for k, v in extra.items() if v})
    return env


def current_python():
    return sys.executable
