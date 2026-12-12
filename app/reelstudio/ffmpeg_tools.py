"""Finding/downloading FFmpeg, probing clips, checking the GPU encoder and running
FFmpeg with progress."""
import json
import re
import shutil
import threading
import zipfile
from pathlib import Path

from . import paths
from .util import Cancelled, log, popen, run

FFMPEG_DIR = paths.TOOLS_DIR / "ffmpeg"
EXE = ".exe" if paths.IS_WINDOWS else ""
# BtbN's builds include NVENC, libass and libx264.
FFMPEG_URL = ("https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
              "ffmpeg-master-latest-win64-gpl.zip")

_encoder_cache = {}


def find_ffmpeg():
    local = FFMPEG_DIR / "bin" / f"ffmpeg{EXE}"
    if local.exists():
        return str(local), str(FFMPEG_DIR / "bin" / f"ffprobe{EXE}")
    ff = shutil.which("ffmpeg")
    fp = shutil.which("ffprobe")
    if ff and fp:
        return ff, fp
    return None, None


def have_ffmpeg():
    return find_ffmpeg()[0] is not None


def ffmpeg():
    ff, _ = find_ffmpeg()
    if not ff:
        raise RuntimeError("FFmpeg isn't installed yet. Open Settings and click 'Download FFmpeg'.")
    return ff


def ffprobe():
    _, fp = find_ffmpeg()
    if not fp:
        raise RuntimeError("FFmpeg isn't installed yet.")
    return fp


def download_ffmpeg(progress=None, cancel=None):
    """Download the Windows FFmpeg build into the tools folder."""
    import requests
    FFMPEG_DIR.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = paths.TOOLS_DIR / "ffmpeg-download.zip"
    with requests.get(FFMPEG_URL, stream=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length") or 0)
        done = 0
        with open(tmp_zip, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                if cancel and cancel.cancelled:
                    raise Cancelled()
                f.write(chunk)
                done += len(chunk)
                if progress and total:
                    progress(done / total * 0.9, f"Downloading FFmpeg… {done >> 20} / {total >> 20} MB")
    if progress:
        progress(0.92, "Unpacking FFmpeg…")
    extract_to = paths.TOOLS_DIR / "ffmpeg-new"
    shutil.rmtree(extract_to, ignore_errors=True)
    with zipfile.ZipFile(tmp_zip) as z:
        z.extractall(extract_to)
    inner = next((p for p in extract_to.iterdir() if (p / "bin").exists()), None)
    if inner is None:
        raise RuntimeError("The FFmpeg download didn't contain a bin folder.")
    shutil.rmtree(FFMPEG_DIR, ignore_errors=True)
    shutil.move(str(inner), str(FFMPEG_DIR))
    shutil.rmtree(extract_to, ignore_errors=True)
    tmp_zip.unlink(missing_ok=True)
    _encoder_cache.clear()
    if progress:
        progress(1.0, "FFmpeg ready")


def probe(path):
    res = run([ffprobe(), "-v", "error", "-print_format", "json", "-show_format",
               "-show_streams", str(path)], timeout=60)
    if res.returncode != 0:
        raise RuntimeError(f"Couldn't read the video: {res.stderr.strip()[:300]}")
    data = json.loads(res.stdout)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v:
        raise RuntimeError("That file has no video stream.")
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    if abs(rot) in (90, 270):
        w, h = h, w
    fps = 30.0
    for key in ("avg_frame_rate", "r_frame_rate"):
        fr = v.get(key) or "0/0"
        try:
            n, d = fr.split("/")
            if float(d) > 0 and float(n) > 0:
                fps = float(n) / float(d)
                break
        except ValueError:
            pass
    dur = float(data.get("format", {}).get("duration") or v.get("duration") or 0)
    return {"width": w, "height": h, "fps": round(fps, 3), "duration": dur,
            "has_audio": a is not None,
            "audio_channels": int(a.get("channels", 0)) if a else 0}


def encoder_works(name):
    """Actually try the encoder: NVENC shows in the list even without an NVIDIA GPU."""
    if name in _encoder_cache:
        return _encoder_cache[name]
    ok = False
    try:
        res = run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                   "color=black:s=256x256:d=0.2", "-c:v", name, "-f", "null", "-"], timeout=30)
        ok = res.returncode == 0
    except Exception:
        ok = False
    _encoder_cache[name] = ok
    return ok


def pick_encoder(pref="auto"):
    if pref in ("auto", "nvenc") and encoder_works("h264_nvenc"):
        return "h264_nvenc"
    return "libx264"


QUALITY = {
    # name: (nvenc cq, x264 crf, max Mbit/s). Twitch clips arrive at well under 1 Mbit/s and every site
    # re-compresses uploads, so past this point extra bits only copy the source's own blockiness.
    # Measured on a real clip: x264 CRF 22 matched the old CRF 18 render (SSIM 0.995, PSNR 46 dB) at half the
    # size. On the graphics card, CQ 25 still came out at 53.7 dB against the old CQ 19 render (identical to
    # the eye; ~45 dB and up can't be told apart), so "high" sits at CQ 29.
    "high": (29, 22, 6),
    "balanced": (31, 24, 4),
    "small": (33, 26, 3),
}
TIKTOK_PHONE_LIMIT_MB = 280   # the smallest upload limit of the four sites (TikTok app: 287 MB)


def encoder_args(encoder, quality="high", duration=None):
    """H.264 High, 4:2:0, BT.709-tagged MP4 - what all four sites recommend for uploads."""
    cq, crf, mbit = QUALITY.get(quality, QUALITY["high"])
    if duration:  # long clips: keep the file under the smallest size limit
        mbit = min(mbit, max(4, int(TIKTOK_PHONE_LIMIT_MB * 8 * 0.9 / max(1.0, duration))))
    rate = [f"-maxrate", f"{mbit}M", "-bufsize", f"{mbit * 2}M"]
    tags = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
            # the graphics-card encoder drops some of those, so also write them straight into the stream
            "-bsf:v", "h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1"]
    if encoder == "h264_nvenc":
        # the graphics card does the encoding, leaving the processor free; p5 + lookahead + AQ is close to
        # x264 'slow' quality at a fraction of the time
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", str(cq), "-b:v", "0",
                *rate, "-profile:v", "high", "-rc-lookahead", "20", "-multipass", "qres", "-bf", "3", "-b_ref_mode", "middle",
                "-spatial-aq", "1", "-temporal-aq", "1", "-g", "120", "-pix_fmt", "yuv420p", *tags]
    # no NVIDIA card: 'fast' is about twice as quick as 'medium' and at CRF 18 looks the same after the
    # sites re-compress it
    return ["-c:v", "libx264", "-preset", "fast", "-crf", str(crf), *rate, "-profile:v", "high",
            "-g", "120", "-pix_fmt", "yuv420p", *tags]


_time_re = re.compile(r"out_time_(?:us|ms)=(\d+)")


def run_ffmpeg(args, duration, progress=None, cancel=None, cwd=None, label="Rendering"):
    """Run ffmpeg with -progress on stdout. Raises with the tail of stderr on failure."""
    cmd = [ffmpeg(), "-hide_banner", "-y", "-nostdin", "-progress", "pipe:1", "-nostats"] + [str(a) for a in args]
    log.info("ffmpeg: %s", " ".join(f'"{c}"' if " " in c else c for c in cmd))
    import subprocess
    proc = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd,
                 text=True, encoding="utf-8", errors="replace")
    err_lines = []

    def read_err():
        for line in proc.stderr:
            err_lines.append(line.rstrip())
            if len(err_lines) > 200:
                del err_lines[:100]

    t = threading.Thread(target=read_err, daemon=True)
    t.start()
    try:
        for line in proc.stdout:
            if cancel and cancel.cancelled:
                proc.kill()
                raise Cancelled()
            m = _time_re.match(line.strip())
            if m and progress and duration > 0:
                sec = int(m.group(1)) / 1_000_000
                progress(min(0.999, sec / duration), f"{label}… {int(min(sec, duration))}s / {int(duration)}s")
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
    t.join(timeout=2)
    if proc.returncode != 0:
        tail = "\n".join(l for l in err_lines[-15:] if l.strip())
        raise RuntimeError(f"FFmpeg failed (code {proc.returncode}):\n{tail}")


def extract_audio(src, dst, rate=16000, channels=1, start=None, end=None):
    args = [ffmpeg(), "-hide_banner", "-loglevel", "error", "-y"]
    if start:
        args += ["-ss", f"{start:.3f}"]
    args += ["-i", str(src)]
    if end:
        args += ["-t", f"{end - (start or 0):.3f}"]
    args += ["-vn", "-ac", str(channels), "-ar", str(rate), "-c:a", "pcm_s16le", str(dst)]
    res = run(args, timeout=600)
    if res.returncode != 0:
        raise RuntimeError(f"Couldn't extract the audio: {res.stderr.strip()[-300:]}")
    return dst


def grab_frame(src, t, width=None):
    """Return one frame as an RGB numpy array (uses ffmpeg, so any codec works)."""
    import numpy as np
    import subprocess
    info = probe(src)
    w, h = info["width"], info["height"]
    if width and width < w:
        h = int(round(h * width / w / 2)) * 2
        w = width
    args = [ffmpeg(), "-hide_banner", "-loglevel", "error", "-ss", f"{max(0, t):.3f}", "-i", str(src),
            "-frames:v", "1", "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    res = subprocess.run(args, capture_output=True, timeout=60, creationflags=0x08000000 if paths.IS_WINDOWS else 0)
    if res.returncode != 0 or len(res.stdout) < w * h * 3:
        raise RuntimeError("Couldn't read a frame from the video.")
    return np.frombuffer(res.stdout[: w * h * 3], np.uint8).reshape(h, w, 3)


def escape_filter_path(p):
    """Escape a path for use inside an ffmpeg filter argument."""
    s = str(Path(p).resolve()).replace("\\", "/")
    s = s.replace(":", r"\:").replace("'", r"\'")
    return s
