"""Finding, downloading and running FFmpeg."""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

from . import paths
from .util import Cancelled, log, popen, run

FFMPEG_URL = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
EXE = ".exe" if sys.platform == "win32" else ""
_found = {}


def _candidates(name):
    # Reel Studio's own FFmpeg first
    from .. import ffmpeg_tools as rsff
    ff, fp = rsff.find_ffmpeg()
    for p in (ff, fp):
        if p and Path(p).stem.lower() == name:
            yield Path(p)
    yield paths.TOOLS_DIR / "ffmpeg" / "bin" / f"{name}{EXE}"
    w = shutil.which(name)
    if w:
        yield Path(w)


def find(name="ffmpeg"):
    if name in _found and _found[name].exists():
        return str(_found[name])
    for p in _candidates(name):
        if p.exists():
            _found[name] = p
            return str(p)
    return None


def available():
    return bool(find("ffmpeg") and find("ffprobe"))


def download(progress=None, cancel=None):
    """Download FFmpeg (BtbN build, includes ffplay) into the tools folder."""
    dest = paths.TOOLS_DIR / "ffmpeg"
    tmp = paths.TOOLS_DIR / "ffmpeg-download.zip"
    paths.TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(FFMPEG_URL, headers={"User-Agent": "VOD-Scout"})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            if cancel and cancel():
                raise Cancelled()
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            got += len(b)
            if progress:
                progress(got, total)
    (dest / "bin").mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(tmp) as z:
        for n in z.namelist():
            base = n.rsplit("/", 1)[-1]
            if "/bin/" in n and base.lower() in ("ffmpeg.exe", "ffprobe.exe", "ffplay.exe"):
                with z.open(n) as src, open(dest / "bin" / base, "wb") as out:
                    shutil.copyfileobj(src, out)
    tmp.unlink(missing_ok=True)
    _found.clear()


# --------------------------------------------------------------------------- probing
def probe(path):
    out = run([find("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
              capture_output=True, text=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or "ffprobe couldn't read this file")
    d = json.loads(out.stdout or "{}")
    fmt = d.get("format", {})
    dur = float(fmt.get("duration") or 0)
    vids = [s for s in d.get("streams", []) if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")]
    auds = [s for s in d.get("streams", []) if s.get("codec_type") == "audio"]
    if not dur:
        for s in vids + auds:
            dur = max(dur, float(s.get("duration") or 0))
    tracks = []
    for i, a in enumerate(auds):
        tags = a.get("tags") or {}
        title = tags.get("title") or tags.get("handler_name") or ""
        if title.lower() in ("soundhandler", "sound handler"):
            title = ""
        ch = a.get("channels") or 0
        label = f"Track {i + 1}" + (f" - {title}" if title else "") + (f" ({ch} ch)" if ch else "")
        tracks.append(label)
    v = vids[0] if vids else {}
    fps = 0.0
    try:
        n, dd = (v.get("avg_frame_rate") or "0/1").split("/")
        fps = float(n) / float(dd) if float(dd) else 0.0
    except (ValueError, ZeroDivisionError):
        pass
    return {"duration": dur, "audio_tracks": tracks, "has_video": bool(vids),
            "width": v.get("width") or 0, "height": v.get("height") or 0, "fps": fps,
            "vcodec": v.get("codec_name") or ""}


# --------------------------------------------------------------------------- readers
class AudioReader:
    """Streams mono float32 audio at `sr` from one audio track, in blocks."""

    def __init__(self, path, track=0, sr=16000, start=None, dur=None):
        cmd = [find("ffmpeg"), "-v", "error", "-nostdin"]
        if start is not None:
            cmd += ["-ss", f"{start:.3f}"]
        cmd += ["-i", str(path)]
        if dur is not None:
            cmd += ["-t", f"{dur:.3f}"]
        cmd += ["-map", f"0:a:{track}", "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
        self.proc = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=1 << 20)
        self.err = []
        threading.Thread(target=self._drain, daemon=True).start()

    def _drain(self):
        for line in self.proc.stderr:
            self.err.append(line.decode("utf-8", "replace").strip())

    def read(self, n):
        want = n * 2
        buf = bytearray()
        while len(buf) < want:
            b = self.proc.stdout.read(want - len(buf))
            if not b:
                break
            buf += b
        if len(buf) % 2:
            buf = buf[:-1]
        return np.frombuffer(bytes(buf), dtype=np.int16).astype(np.float32) / 32768.0

    def close(self):
        try:
            self.proc.stdout.close()
        except OSError:
            pass
        try:
            self.proc.kill()
        except OSError:
            pass
        self.proc.wait()


def read_audio(path, start, dur, track=0, sr=16000):
    r = AudioReader(path, track, sr, start, dur)
    try:
        return r.read(int(dur * sr) + sr)
    finally:
        r.close()


def keyframes(path, w=64, h=36, cancel=None, progress=None, duration=0):
    """Decodes only keyframes, tiny and grey. Returns (times[N], frames[N,h,w] uint8)."""
    cmd = [find("ffmpeg"), "-v", "info", "-nostdin", "-skip_frame", "nokey", "-i", str(path), "-map", "0:v:0",
           "-an", "-vf", f"scale={w}:{h}:flags=area,format=gray,showinfo", "-fps_mode", "passthrough",
           "-f", "rawvideo", "-"]
    p = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    times = []
    rx = re.compile(rb"pts_time:\s*([-0-9.e]+)")

    def drain():
        for line in p.stderr:
            m = rx.search(line) if b"showinfo" in line else None
            if m:
                try:
                    times.append(float(m.group(1)))
                except ValueError:
                    pass

    th = threading.Thread(target=drain, daemon=True)
    th.start()
    frames = []
    size = w * h
    try:
        while True:
            if cancel and cancel():
                raise Cancelled()
            b = p.stdout.read(size)
            if len(b) < size:
                break
            frames.append(np.frombuffer(b, np.uint8).reshape(h, w))
            if progress and duration and times and len(frames) % 50 == 0:
                progress(min(1.0, times[-1] / duration))
    finally:
        try:
            p.kill()
        except OSError:
            pass
        p.wait()
        th.join(timeout=5)
    n = min(len(times), len(frames))
    return np.array(times[:n]), (np.stack(frames[:n]) if n else np.zeros((0, h, w), np.uint8))


def thumbnail(path, t, width=320):
    """One frame at time t as a PIL image (or None)."""
    from PIL import Image
    out = run([find("ffmpeg"), "-v", "error", "-nostdin", "-ss", f"{max(0, t):.2f}", "-i", str(path),
               "-frames:v", "1", "-vf", f"scale={width}:-2", "-f", "image2pipe", "-c:v", "png", "-"],
              capture_output=True, timeout=30)
    if out.returncode or not out.stdout:
        return None
    import io
    return Image.open(io.BytesIO(out.stdout)).convert("RGB")


# --------------------------------------------------------------------------- export
_nvenc = None


def has_nvenc():
    global _nvenc
    if _nvenc is None:
        try:
            r = run([find("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x256:d=0.2",
                     "-c:v", "h264_nvenc", "-f", "null", "-"], capture_output=True, timeout=30)
            _nvenc = r.returncode == 0
        except Exception:
            _nvenc = False
        log.info("NVENC available: %s", _nvenc)
    return _nvenc


def export_clip(src, dst, start, end, mode="exact", track=0, all_audio=False, cancel=None):
    dur = max(0.5, end - start)
    cmd = [find("ffmpeg"), "-v", "error", "-nostdin", "-y", "-ss", f"{start:.3f}", "-i", str(src),
           "-t", f"{dur:.3f}", "-map", "0:v:0?"]
    cmd += ["-map", "0:a?"] if all_audio else ["-map", f"0:a:{track}?"]
    if mode == "fast":
        cmd += ["-c", "copy", "-avoid_negative_ts", "make_zero"]
    else:
        if has_nvenc():
            cmd += ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"]
        else:
            cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]
        cmd += ["-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-movflags", "+faststart", str(dst)]
    p = popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    while True:
        try:
            _, err = p.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            if cancel and cancel():
                p.kill()
                p.wait()
                Path(dst).unlink(missing_ok=True)
                raise Cancelled()
    if p.returncode != 0:
        Path(dst).unlink(missing_ok=True)
        raise RuntimeError((err or b"").decode("utf-8", "replace").strip()[-600:] or "FFmpeg failed")


def play(src, start, end, track=0, title="Preview"):
    """Plays a section in ffplay (falls back to the system player from the start time)."""
    ffplay = find("ffplay")
    if ffplay:
        return popen([ffplay, "-hide_banner", "-loglevel", "error", "-ss", f"{start:.2f}", "-t", f"{end - start:.2f}",
                      "-autoexit", "-ast", f"a:{track}", "-window_title", title,
                      "-x", "960", "-y", "540", str(src)])
    if sys.platform == "win32":
        os.startfile(str(src))
    return None
