"""Speech pipeline: (voice isolation) -> speech to text -> (speaker detection)
-> (word re-timing) -> transcript on the project."""
import json
import os
import shutil
import subprocess
import uuid

from . import envs, ffmpeg_tools, paths, project as projmod
from .engines import cloud
from .engines.registry import ENGINES, group_of, info
from .util import Cancelled, NO_WINDOW, log


class EngineMissing(RuntimeError):
    def __init__(self, eid):
        self.engine = eid
        super().__init__(f"{info(eid).get('name', eid)} isn't installed yet. Install it from Tools → Transcription engines.")


STALL_SECONDS = 600   # an engine that prints nothing (and downloads nothing) for this long has hung


def run_worker(eid, task, audio, options, workdir, progress=None, cancel=None, on_line=None, hf_token=""):
    group = group_of(eid)
    if not envs.is_installed(group):
        raise EngineMissing(eid)
    job_id = uuid.uuid4().hex[:8]
    job = {"engine": eid, "task": task, "audio": str(audio), "options": options,
           "out": str(workdir / f"{eid}-{job_id}.json")}
    job_path = workdir / f"job-{job_id}.json"
    job_path.write_text(json.dumps(job), encoding="utf-8")
    cmd = [str(envs.python_path(group)), "-X", "utf8", "-m", "reelstudio.engines.worker", str(job_path)]
    env = envs.worker_env({"HF_TOKEN": hf_token})
    log.info("worker %s: %s", eid, cmd)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", env=env, cwd=str(workdir), creationflags=NO_WINDOW)
    tail = []
    import threading
    import time as _t
    seen = {"t": _t.time(), "stalled": False, "frac": 0.0}

    def cache_bytes():
        total = 0
        for root, _dirs, files in os.walk(paths.MODEL_CACHE):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
        return total

    def watch():                   # stop straight away on Cancel, and give up on an engine that has gone quiet
        size0 = size = cache_bytes()
        next_look = _t.time() + 10
        while proc.poll() is None:
            if cancel and cancel.cancelled:
                proc.kill()
                return
            if _t.time() >= next_look:     # a model downloading quietly counts as busy, and shows how far it's got
                next_look = _t.time() + 10
                now = cache_bytes()
                if now != size:
                    seen["t"] = _t.time()
                    size = now
                    got = (now - size0) / 1e9
                    if progress and got > 0.05:
                        progress(seen["frac"], f"Downloading the model (first time only) - {got:.1f} GB so far")
            if _t.time() - seen["t"] > STALL_SECONDS:
                seen["stalled"] = True
                log.info("worker %s: nothing for %d s - stopping it", eid, STALL_SECONDS)
                proc.kill()
                return
            _t.sleep(0.2)
    threading.Thread(target=watch, daemon=True).start()
    try:
        for line in proc.stdout:
            seen["t"] = _t.time()
            line = line.rstrip()
            if cancel and cancel.cancelled:
                proc.kill()
                raise Cancelled()
            if line.startswith("@@P "):
                parts = line.split(" ", 2)
                try:
                    frac = float(parts[1])
                except ValueError:
                    frac = 0
                seen["frac"] = frac
                if progress:
                    progress(frac, parts[2] if len(parts) > 2 else "")
            elif line.startswith("@@L "):
                if on_line:
                    on_line(line[4:])
            elif line:
                tail.append(line)
                del tail[:-60]
                log.info("[%s] %s", eid, line)
        proc.wait()
        if cancel and cancel.cancelled:
            raise Cancelled()
        if seen["stalled"]:
            raise RuntimeError(f"{info(eid).get('name', eid)} stopped responding (nothing for "
                               f"{STALL_SECONDS // 60} minutes) - try again. Restarting the PC helps if the "
                               "graphics card is stuck.")
    finally:
        if proc.poll() is None:
            proc.kill()
    try:
        result = json.loads((workdir / f"{eid}-{job_id}.json").read_text(encoding="utf-8"))
    except Exception:
        result = {"error": "The engine stopped without a result.\n" + "\n".join(tail[-10:])}
    if "error" in result:
        detail = result["error"]
        raise RuntimeError(f"{info(eid).get('name', eid)} failed: {detail}")
    return result


def assign_speakers(words, turns):
    if not turns:
        return words
    turns = sorted(turns, key=lambda t: t["s"])
    prev = turns[0]["spk"]
    for w in words:
        s, e = float(w["s"]), float(w["e"])
        best, best_ov = None, 0.0
        for t in turns:
            if t["s"] > e:
                break
            ov = min(e, t["e"]) - max(s, t["s"])
            if ov > best_ov:
                best, best_ov = t["spk"], ov
        if best is None:
            mid = (s + e) / 2
            near = min(turns, key=lambda t: min(abs(mid - t["s"]), abs(mid - t["e"])))
            if min(abs(mid - near["s"]), abs(mid - near["e"])) < 1.0:
                best = near["spk"]
            else:
                best = prev
        w["spk"] = best
        prev = best
    # smooth single-word speaker flips inside another speaker's sentence
    for i in range(1, len(words) - 1):
        a, b, c = words[i - 1], words[i], words[i + 1]
        if a["spk"] == c["spk"] != b["spk"] and float(c["s"]) - float(a["e"]) < 0.6:
            b["spk"] = a["spk"]
    return words


def transcribe(proj, settings, progress=None, cancel=None, on_line=None):
    """Fill proj['transcript']. Raises EngineMissing if a chosen engine isn't installed."""
    p = progress or (lambda f, m: None)
    asr_id = settings.get("asr_engine") or "cohere2"
    if asr_id not in ENGINES:
        asr_id = "cohere2"
    asr = info(asr_id)
    if not asr:
        raise RuntimeError(f"Unknown speech engine '{asr_id}'.")
    hf = settings.api_key("huggingface")
    n_spk = int(settings.get("num_speakers") or 0)
    opts = {"model": (settings.get("asr_model") or {}).get(asr_id) or asr.get("default_model"),
            "language": settings.get("language", "auto"), "vocabulary": settings.get("vocabulary", ""),
            "device": settings.get("device", "auto"), "hf_token": hf, "num_speakers": n_spk,
            "threshold": float(settings.get("diar_threshold") or 0.75)}   # quick detector: how easily it splits
    sep_id = settings.get("separator", "none")
    diar_id = settings.get("diar_engine", "sherpa")
    if diar_id not in ("none", "") and ENGINES.get(diar_id, {}).get("group") and \
            not envs.is_installed(group_of(diar_id)):
        diar_id = "sherpa" if envs.is_installed(group_of("sherpa")) else "none"   # optional: never blocks
    align_id = settings.get("aligner", "none")
    # check installs up front so the user isn't told halfway through
    need_diar = n_spk != 1 and not asr.get("speakers")
    for eid in [x for x in (sep_id, diar_id if need_diar else "none", align_id) if x not in ("none", "auto")] + \
            ([asr_id] if asr.get("tier") != "cloud" else []):
        if ENGINES.get(eid) and ENGINES[eid].get("group") and not envs.is_installed(group_of(eid)):
            raise EngineMissing(eid)

    work = paths.WORK_DIR / f"tx-{proj['id']}-{uuid.uuid4().hex[:6]}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        if not proj["info"].get("has_audio"):
            raise RuntimeError("This clip has no audio track to transcribe.")
        p(0.02, "Extracting audio…")
        wav = ffmpeg_tools.extract_audio(proj["source"], work / "audio.wav")
        asr_audio = wav
        steps = 1 + (sep_id != "none") + (diar_id != "none" and not asr.get("speakers") and n_spk != 1) + \
            (align_id != "none")
        span = 0.95 / steps
        base = 0.05

        def sub(lo):
            return lambda f, m: p(lo + span * max(0.0, min(1.0, f)), m)

        if sep_id != "none":
            hq = ffmpeg_tools.extract_audio(proj["source"], work / "audio44.wav", rate=44100, channels=2)
            res = run_worker(sep_id, "sep", hq, dict(opts, model_file=info(sep_id).get("model_file")),
                             work, sub(base), cancel, on_line, hf)
            asr_audio = ffmpeg_tools.extract_audio(res["vocals"], work / "vocals16.wav")
            base += span
        p(base, f"Transcribing with {asr['name']}…")
        if asr.get("tier") == "cloud":
            key = settings.api_key(asr.get("key"))
            res = cloud.run(asr_id, str(asr_audio), opts, key, sub(base), cancel)
        else:
            res = run_worker(asr_id, "asr", asr_audio, opts, work, sub(base), cancel, on_line, hf)
        base += span
        words = res.get("words") or []
        tags = []
        if settings.get("sound_tags", True):
            try:
                from . import sound_tags
                tags = sound_tags.tag(wav, words)
            except Exception as e:
                log.info("sound tags: %s", e)
        if not words:  # e.g. only game sounds or a scream: captions are just the sounds (if any)
            projmod.set_transcript(proj, sound_tags_words(tags), res.get("language", ""), asr_id)
            p(1.0, "No speech in this clip" + (" - sounds captioned" if tags else " - no captions"))
            return proj
        for w in words:
            w.setdefault("type", "word")
        has_spk = any(w.get("spk") for w in words) and asr.get("speakers")
        if n_spk == 1:
            for w in words:
                w["spk"] = "S1"
        elif not has_spk and diar_id != "none":
            try:
                res2 = run_worker(diar_id, "diar", asr_audio, opts, work, sub(base), cancel, on_line, hf)
            except Cancelled:
                raise
            except Exception as e:
                if diar_id == "sherpa" or not envs.is_installed(group_of("sherpa")):
                    raise
                log.warning("%s failed (%s) - using the quick detector instead", diar_id, e)
                res2 = run_worker("sherpa", "diar", asr_audio, opts, work, sub(base), cancel, on_line, hf)
            words = assign_speakers(words, res2.get("turns") or [])
            base += span
        elif not has_spk:
            for w in words:
                w["spk"] = "S1"
        if align_id == "qwen_aligner":
            res3 = run_worker(align_id, "align", asr_audio, dict(opts, words=words), work, sub(base), cancel,
                              on_line, hf)
            words = res3.get("words") or words
        if tags:
            words = sorted(words + sound_tags_words(tags, words[0].get("spk") or "S1"), key=lambda w: float(w["s"]))
        projmod.set_transcript(proj, words, res.get("language", ""), asr_id)
        p(1.0, "Captions ready")
        return proj
    finally:
        shutil.rmtree(work, ignore_errors=True)


def sound_tags_words(tags, speaker="S1"):
    from . import sound_tags
    return sound_tags.as_words(tags, speaker)


def check_gpu():
    """Best-effort NVIDIA GPU name for the UI."""
    try:
        res = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=5, creationflags=NO_WINDOW)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip().splitlines()[0]
    except Exception:
        pass
    return ""
