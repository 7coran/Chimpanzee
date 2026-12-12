"""Plays a rendered preview of the reel inside the editor, with sound.

Frames come from an FFmpeg pipe at preview size; the sound is a wav played by Windows' own player
(MCI), whose position is the clock the pictures follow, so they stay in sync. Elsewhere it plays
silently against the wall clock."""
import os
import queue
import subprocess
import threading
import time

from PIL import Image, ImageTk

from .. import ffmpeg_tools, paths
from ..util import log

FPS = 30


def _mci(cmd):
    import ctypes
    buf = ctypes.create_unicode_buffer(256)
    err = ctypes.windll.winmm.mciSendStringW(cmd, buf, 255, None)
    if err:
        raise RuntimeError(f"audio error {err}")
    return buf.value


class Player:
    def __init__(self, canvas, size, on_time=None, on_end=None):
        self.canvas, self.size = canvas, size
        self.on_time, self.on_end = on_time, on_end
        self.video = None
        self.wav = None
        self.duration = 0.0
        self.playing = False
        self._proc = None
        self._q = None
        self._start_t = 0.0
        self._start_clock = 0.0
        self._alias = f"rsprev{id(self) % 100000}"
        self._audio_open = False
        self._img = None
        self._after = None
        self.volume = 0.8

    # ------------------------------------------------------------------ media
    def load(self, video):
        self.stop()
        self.video = str(video)
        self.duration = float(ffmpeg_tools.probe(video)["duration"])
        self.wav = None
        if paths.IS_WINDOWS:
            wav = os.path.splitext(self.video)[0] + ".wav"
            try:
                subprocess.run([ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", self.video,
                                "-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", wav],
                               capture_output=True, timeout=60, creationflags=0x08000000)
                self.wav = wav if os.path.exists(wav) else None
            except Exception as e:
                log.warning("preview sound: %s", e)

    def _open_audio(self):
        if not self.wav or self._audio_open:
            return
        try:
            _mci(f'open "{self.wav}" type waveaudio alias {self._alias}')
            _mci(f"set {self._alias} time format milliseconds")
            self._audio_open = True
            self.set_volume(self.volume)
        except Exception as e:
            log.warning("preview sound: %s", e)

    def _close_audio(self):
        if self._audio_open:
            try:
                _mci(f"close {self._alias}")
            except Exception:
                pass
            self._audio_open = False

    # ------------------------------------------------------------------ control
    def play(self, t=0.0):
        if not self.video:
            return
        self.stop(keep_audio=True)
        t = max(0.0, min(t, self.duration - 0.05))
        w, h = self.size
        self._q = queue.Queue(maxsize=45)
        args = [ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", self.video,
                "-an", "-vf", f"fps={FPS},scale={w}:{h}:flags=bilinear", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        self._proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      creationflags=0x08000000 if paths.IS_WINDOWS else 0)
        q, proc, frame_bytes = self._q, self._proc, w * h * 3

        def reader():
            i = 0
            while True:
                buf = proc.stdout.read(frame_bytes)
                if len(buf) < frame_bytes:
                    break
                q.put((t + i / FPS, buf))
                i += 1
            q.put(None)

        threading.Thread(target=reader, daemon=True).start()
        self._start_t = t
        self._open_audio()
        if self._audio_open:
            try:
                _mci(f"play {self._alias} from {int(t * 1000)}")
            except Exception as e:
                log.warning("preview sound: %s", e)
        self._start_clock = time.perf_counter()
        self.playing = True
        self._tick()

    def now(self):
        wall = self._start_t + (time.perf_counter() - self._start_clock)
        if self._audio_open and self.playing:
            try:
                if _mci(f"status {self._alias} mode") == "playing":
                    return int(_mci(f"status {self._alias} position") or 0) / 1000.0
            except Exception:
                pass
        return wall   # no sound, or the sound has finished: follow the clock

    def _tick(self):
        if not self.playing:
            return
        try:
            self._tick_once()
        except Exception as e:     # never leave the player stuck "playing"
            log.warning("preview playback: %s", e)
            self._finish()

    def _tick_once(self):
        now = self.now()
        if now >= self.duration + 0.4:   # past the end, whatever the decoder is doing
            self._finish()
            return
        frame = None
        try:
            while True:   # drop frames we're late for, keep the newest one that's due
                item = self._q.queue[0] if self._q.queue else "empty"
                if item is None:
                    if frame is None:
                        self._finish()
                        return
                    break
                if item == "empty" or item[0] > now:
                    break
                frame = self._q.get_nowait()
        except (IndexError, queue.Empty):
            pass
        if frame:
            w, h = self.size
            self._img = ImageTk.PhotoImage(Image.frombuffer("RGB", (w, h), frame[1], "raw", "RGB", 0, 1))
            self.canvas.delete("all")
            self.canvas.create_image(0, 0, image=self._img, anchor="nw")
            if self.on_time:
                self.on_time(frame[0])
        self._after = self.canvas.after(10, self._tick)

    def _finish(self):
        self.stop()
        if self.on_end:
            self.on_end()

    def pause(self):
        t = self.now() if self.playing else self._start_t
        self.stop(keep_audio=True)
        self._start_t = t
        return t

    def stop(self, keep_audio=False):
        self.playing = False
        if self._after:
            try:
                self.canvas.after_cancel(self._after)
            except Exception:
                pass
            self._after = None
        if self._proc:
            try:
                self._proc.kill()
            except Exception:
                pass
            self._proc = None
        if self._audio_open:
            try:
                _mci(f"stop {self._alias}")
            except Exception:
                pass
        if not keep_audio:
            self._close_audio()

    def set_volume(self, v):
        self.volume = max(0.0, min(1.0, float(v)))
        if self._audio_open:
            try:
                _mci(f"setaudio {self._alias} volume to {int(self.volume * 1000)}")
            except Exception as e:
                log.info("preview volume: %s", e)

    def close(self):
        self.stop()
        self.video = None
