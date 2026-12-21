"""CorridorKey 2.0: removes a green (or blue) screen behind the streamer's camera.

An optional download (about 5 GB plus PyTorch). It needs an NVIDIA RTX 30-series card or newer.
CorridorKey is by Corridor Digital (github.com/nikopueringer/CorridorKey2.0). Its licence allows free use,
including on footage you post, but not selling it.

How it's used: the camera part of a clip is keyed once. Then a "keyed copy" of the clip is made, with that part
replaced by the person over a new background (blurred gameplay, dark, or a colour). The reel, previews and stills
then simply use the keyed copy in place of the clip, so everything else keeps working the same way.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import urllib.request
import zipfile

from . import envs, ffmpeg_tools, paths
from .util import NO_WINDOW, Cancelled, log

COMMIT = "485f5e9ab759ead6138cc990776184b59d6ea971"
REPO_ZIP = f"https://codeload.github.com/nikopueringer/CorridorKey2.0/zip/{COMMIT}"
UTILS3D = ("utils3d @ https://github.com/EasternJournalist/utils3d/archive/"
           "83bfa5bda008803f6521ce9547f94023b8afeddd.zip")
TORCH = ["torch==2.9.1", "torchvision==0.24.1"]
TORCH_INDEX = "https://download.pytorch.org/whl/cu128"
SIZE = "≈5 GB + PyTorch (≈3 GB)"
NAME = "CorridorKey 2.0"
BACKGROUNDS = [("blur", "Blurred gameplay"), ("dark", "Dark"), ("colour", "A colour")]


def env():
    return paths.ENVS_DIR / "corridorkey"


def src_dir():
    return env() / "src"


def py():
    return env() / ("Scripts/python.exe" if paths.IS_WINDOWS else "bin/python")


def _marker():
    return env() / "reelstudio-key.json"


def installed():
    try:
        m = json.loads(_marker().read_text(encoding="utf-8"))
        return m.get("commit") == COMMIT and py().exists() and (src_dir() / "weights").exists()
    except Exception:
        return False


_GPU = []


def gpu():
    """(ok, text) - whether this PC's graphics card can run it (asked once)."""
    if not _GPU:
        _GPU.append(_gpu())
    return _GPU[0]


def _gpu():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,compute_cap,memory.total", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=8, creationflags=NO_WINDOW).stdout.strip()
    except Exception:
        out = ""
    if not out:
        return False, "Needs an NVIDIA graphics card (RTX 30-series or newer). None found."
    name, cap, mem = [x.strip() for x in out.splitlines()[0].split(",")[:3]]
    try:
        ok = float(cap) >= 8.0
    except ValueError:
        ok = "RTX" in name and not re.search(r"RTX 20\d\d", name)
    gb = re.sub(r"[^0-9]", "", mem)
    gb = f"{int(gb) / 1024:.0f} GB" if gb else mem
    if not ok:
        return False, f"{name} is too old for CorridorKey (needs RTX 30-series or newer)."
    return True, f"{name} ({gb}) - fine."


def _run(cmd, on_line, cancel, cwd=None, envx=None):
    log.info("corridorkey: %s", " ".join(map(str, cmd)))
    e = dict(os.environ, PYTHONUTF8="1", UV_NO_PROGRESS="1", PYTHONUNBUFFERED="1")
    e.setdefault("UV_LINK_MODE", "hardlink")
    e.update(envx or {})
    proc = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", cwd=cwd, env=e, creationflags=NO_WINDOW)
    tail = []
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            tail.append(line)
            del tail[:-30]
            if on_line:
                on_line(line)
        if cancel and cancel.cancelled:
            proc.kill()
            raise Cancelled()
    proc.wait()
    if proc.returncode:
        raise RuntimeError("\n".join(tail[-10:]) or f"stopped (code {proc.returncode})")
    return tail


def install(on_line=None, cancel=None):
    """Download CorridorKey, its PyTorch and its model files (≈8 GB in all)."""
    say = on_line or (lambda s: None)
    paths.ensure_dirs()
    uv = envs.uv_exe()
    d = env()
    say("Getting CorridorKey's code…")
    data = urllib.request.urlopen(urllib.request.Request(REPO_ZIP, headers={"User-Agent": "ReelStudio"}),
                                  timeout=120).read()
    tmp = d / "src-new"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        top = z.namelist()[0].split("/")[0]
        z.extractall(tmp)
    keep = src_dir() / "weights", src_dir() / "vfms"          # model files already downloaded are kept
    new = tmp / top
    for k in keep:
        if k.exists():
            dst = new / k.name
            shutil.rmtree(dst, ignore_errors=True)
            shutil.move(str(k), str(dst))
    shutil.rmtree(src_dir(), ignore_errors=True)
    shutil.move(str(new), str(src_dir()))
    shutil.rmtree(tmp, ignore_errors=True)
    if cancel and cancel.cancelled:
        raise Cancelled()
    say("Setting up Python…")
    _run([uv, "venv", "--python", envs.PYTHON_VERSION, "--allow-existing", d], say, cancel)
    say("Getting PyTorch for NVIDIA cards (big - a few minutes)…")
    _run([uv, "pip", "install", "--python", py(), *TORCH, "--index-url", TORCH_INDEX], say, cancel)
    reqs = [r.strip() for r in (src_dir() / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if r.strip() and not r.startswith("#")]
    reqs = [UTILS3D if r.startswith("utils3d") else r for r in reqs]
    say("Getting CorridorKey's other parts…")
    _run([uv, "pip", "install", "--python", py(), *reqs], say, cancel)
    say("Downloading the model files (≈5 GB)…")
    _run([py(), "scripts/download_weights.py"], say, cancel, cwd=str(src_dir()),
         envx={"HF_HUB_DISABLE_PROGRESS_BARS": "1"})
    _marker().write_text(json.dumps({"commit": COMMIT}), encoding="utf-8")
    say("CorridorKey is ready.")


def remove():
    shutil.rmtree(env(), ignore_errors=True)


# ------------------------------------------------------------------------------------------------ keying a clip
def region(p):
    """The part of the clip to key: the face box, or everywhere the face goes when it's followed."""
    lay = p["layout"]
    W, H = int(p["info"]["width"]), int(p["info"]["height"])
    tr = lay.get("face_track")
    if lay.get("face_follow") and tr and len(tr) > 2 and not lay.get("face_manual"):
        tw, th, pts = int(tr[0]), int(tr[1]), tr[2]
        xs = [int(q[1]) for q in pts] or [0]
        ys = [int(q[2]) for q in pts] or [0]
        x, y, x2, y2 = min(xs), min(ys), max(xs) + tw, max(ys) + th
    else:
        x, y, w, h = (int(v) for v in lay["face_box"])
        x2, y2 = x + w, y + h
    x, y = max(0, x) // 2 * 2, max(0, y) // 2 * 2
    x2, y2 = min(W, x2), min(H, y2)
    w, h = (x2 - x) // 2 * 2, (y2 - y) // 2 * 2
    return x, y, max(2, w), max(2, h)


def _sig(p, settings):
    lay = p["layout"]
    k = p.get("key") or {}
    raw = json.dumps([str(p["source"]), region(p), lay.get("game_box"), k.get("bg", "blur"),
                      k.get("colour", "#101418"), k.get("spill", 0.5), COMMIT], sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def keyed_path(p, settings=None):
    return paths.WORK_DIR / "keyed" / f"{p['id']}-{_sig(p, settings)}.mp4"


def matte_dir(p):
    x, y, w, h = region(p)
    raw = f"{p['source']}|{x},{y},{w},{h}|{(p.get('key') or {}).get('spill', 0.5)}|{COMMIT}"
    return paths.WORK_DIR / "keyed" / ("m-" + hashlib.sha1(raw.encode()).hexdigest()[:12])


def ready(p):
    """The keyed copy to use instead of the clip, or None."""
    k = p.get("key") or {}
    if not k.get("on"):
        return None
    f = keyed_path(p)
    return f if f.exists() else None


def state(p):
    k = p.get("key") or {}
    if not k.get("on"):
        return "off"
    if ready(p):
        return "ready"
    return "needed"


def make(p, progress=None, cancel=None):
    """Key the camera part of the clip and make the keyed copy."""
    if not installed():
        raise RuntimeError("CorridorKey isn't downloaded yet (Settings → Speech engines → Extras, or the "
                           "Download button in the Editor).")
    say = progress or (lambda f, s="": None)
    out = keyed_path(p)
    out.parent.mkdir(parents=True, exist_ok=True)
    md = matte_dir(p)
    fg, al = md / "face_fg.mp4", md / "face_alpha.mp4"
    x, y, w, h = region(p)
    ff = ffmpeg_tools.ffmpeg()
    if not (fg.exists() and al.exists()):
        md.mkdir(parents=True, exist_ok=True)
        face = md / "face.mp4"
        say(0.02, "Cutting out the camera…")
        subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(p["source"]), "-an",
                        "-vf", f"crop={w}:{h}:{x}:{y}", "-c:v", "libx264", "-crf", "10", "-preset", "fast",
                        "-pix_fmt", "yuv420p", str(face)], check=True, creationflags=NO_WINDOW)
        say(0.05, "Loading CorridorKey (first time takes a while)…")
        spill = float((p.get("key") or {}).get("spill", 0.5))

        def line(s):
            m = re.search(r"window (\d+)/(\d+)", s)
            if m:
                say(0.08 + 0.72 * int(m.group(1)) / max(1, int(m.group(2))), "Removing the green screen…")
            elif "stage2" in s.lower() or "writing" in s.lower():
                say(0.82, "Finishing the matte…")
        try:
            _run([py(), "infer.py", "--input", face, "--output_dir", md, "--outputs", "alpha", "fg",
                  "--ffmpeg_bin", ff, "--despill_strength", f"{spill:.2f}", "--temp_dir", md / "tmp"],
                 line, cancel, cwd=str(src_dir()))
        except BaseException:
            for f in (fg, al):                # half-written ones would be taken for finished next time
                f.unlink(missing_ok=True)
            raise
        finally:
            shutil.rmtree(md / "tmp", ignore_errors=True)
            face.unlink(missing_ok=True)
        if not (fg.exists() and al.exists()):
            raise RuntimeError("CorridorKey finished but didn't write its files.")
    composite(p, fg, al, out, say, cancel)
    say(1.0, "Done")
    return out


def composite(p, fg, al, out, say, cancel=None):
    """The clip with the camera part swapped for the keyed person over the chosen background."""
    x, y, w, h = region(p)
    say(0.88, "Putting the person on the new background…")
    k = p.get("key") or {}
    bg = k.get("bg", "blur")
    gb = p["layout"].get("game_box") or [0, 0, p["info"]["width"], p["info"]["height"]]
    gx, gy, gw, gh = (int(v) for v in gb)
    if bg == "blur":
        q = (max(2, w // 4) // 2 * 2, max(2, h // 4) // 2 * 2)
        head = (f"[0:v]split=2[s0][s1];[s1]crop={gw}:{gh}:{gx}:{gy},scale={q[0]}:{q[1]}:"
                f"force_original_aspect_ratio=increase,crop={q[0]}:{q[1]},boxblur=6:2,scale={w}:{h},"
                f"eq=brightness=-0.08[bg]")
    else:
        c = "0x0E1116" if bg == "dark" else "0x" + (k.get("colour") or "#101418").lstrip("#")[:6]
        fps = float(p["info"].get("fps") or 30)
        head = f"[0:v]null[s0];color=c={c}:s={w}x{h}:r={fps:.3f}[bg]"
    graph = (f"{head};[1:v]scale={w}:{h},format=rgb24[fg];[2:v]scale={w}:{h},format=gray[al];"
             f"[fg][al]alphamerge[pa];[bg][pa]overlay=0:0:shortest=1[face];"
             f"[s0][face]overlay={x}:{y}:eof_action=pass,format=yuv420p[v]")
    enc = ffmpeg_tools.pick_encoder("auto")
    venc = (["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "16", "-b:v", "0"] if enc == "h264_nvenc"
            else ["-c:v", "libx264", "-preset", "fast", "-crf", "15"])
    tmp = out.with_suffix(".part.mp4")
    args = ["-i", str(p["source"]), "-i", str(fg), "-i", str(al), "-filter_complex", graph, "-map", "[v]",
            "-map", "0:a?", "-c:a", "copy", *venc, "-g", "15", str(tmp)]
    ffmpeg_tools.run_ffmpeg(args, float(p["info"]["duration"]),
                            lambda f, _s="": say(0.88 + 0.12 * f, "Putting the person on the new background…"),
                            cancel, label="Keying")
    os.replace(tmp, out)
    for old in out.parent.glob(f"{p['id']}-*.mp4"):          # earlier keyed copies of this clip
        if old != out:
            old.unlink(missing_ok=True)
