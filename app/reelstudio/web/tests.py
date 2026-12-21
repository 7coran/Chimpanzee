"""The Tests section: voice speed, speech engines, who's talking and look-alike voices, in one place.

The measuring code is the same as the classic windows' (tts/bench.py, ui/asr_test.py, speaker_test.py,
tts/voice_similar.py); this keeps the results so the page can show them, and remembers the last runs."""
import gc
import json
import os
import shutil
import threading
import time
import uuid

from .. import envs, ffmpeg_tools, paths
from ..util import log

STATE = {"bench": {"running": False, "msg": "", "rows": {}, "when": 0},
         "similar": {"running": False, "msg": "", "prints": {}, "when": 0}}
SAMPLES = {}          # bench kind -> sample wav of the medium line


def _bench_file():
    from ..tts import chat_tts as ct
    return os.path.join(ct.DATA_DIR, "voice_speed_test.json")


def load_saved():
    try:
        with open(_bench_file(), encoding="utf-8") as f:
            d = json.load(f)
        STATE["bench"]["rows"] = d.get("rows") or {}
        STATE["bench"]["when"] = d.get("when") or 0
    except Exception:
        pass


# ------------------------------------------------------------------------------------------- voice speed
VOICE_ADVICE = {
    "Online (Microsoft)": "Natural and free with no download, and almost no load on your PC - but it needs the internet.",
    "High quality (Chatterbox) - heavy": "The most human-sounding and can copy a voice, but it leans on the graphics card - not while gaming.",
    "Kokoro": "The best offline quality for its size, and light enough to leave on while you game.",
    "Piper": "Very light and quick, a little robotic. A good offline fallback.",
    "Windows": "Built into Windows: no download, instant, but the most robotic.",
}


def bench_state(app):
    from ..tts import bench
    from ..tts import sherpa_voices as sv
    t = app.tts
    b = STATE["bench"]
    rows = []
    for label, entry, _ in bench.candidates(t):
        r = dict(b["rows"].get(label) or {})
        key = next((k for k, m in sv.MODELS.items() if label == f"{m['label']} (new)"), None)
        advice = VOICE_ADVICE.get(label) or (sv.MODELS[key]["blurb"].capitalize() + "." if key else "")
        need = None
        if key:
            try:
                if not t.sherpa.is_downloaded(key):
                    need = {"what": "voices", "key": key, "size": f"{sv.MODELS[key]['mb']} MB"}
            except Exception:
                pass
        rows.append(dict(r, kind=label, voice=t.describe_voice(entry["voice"]).split("  ·")[0],
                         sample=label in SAMPLES and os.path.exists(SAMPLES[label]),
                         testing=b.get("now") == label, advice=advice, need=need))
    extra = []
    try:
        if not t.speaker.hq.installed():
            from ..engines.registry import GROUPS
            extra.append({"what": "group", "key": "chatterbox", "name": "High quality voices (Chatterbox)",
                          "size": GROUPS["chatterbox"]["size"], "advice": VOICE_ADVICE["High quality (Chatterbox) - heavy"]})
    except Exception:
        pass
    return {"running": b["running"], "msg": b["msg"], "rows": rows, "when": b["when"],
            "lines": bench.LINES, "extra": extra,
            "advice": "Pick by 'Starts after' (under 1 s feels instant) and 'CPU while talking' (under 8% won't "
                      "touch your game). Kokoro or Online suit most streams."}


def bench_run(app, bridge, only=None):
    from ..tts import bench
    b = STATE["bench"]
    if b["running"]:
        return
    b["running"] = True
    t = app.tts

    def work():
        try:
            for label, entry, unload in bench.candidates(t):
                if only and label != only:
                    continue
                b["now"] = label
                b["msg"] = f"Testing {label}…"
                bridge.bump()
                key = t.dl_key(entry["voice"])
                if key and not t.is_ready(key):
                    b["rows"][label] = {"verdict": "Not downloaded - skipped", "tag": "skip"}
                    continue
                try:
                    b["rows"][label] = _bench_one(t, label, dict(entry, rate=0, pitch=0), unload)
                except Exception as e:
                    b["rows"][label] = {"verdict": f"Didn't work: {str(e)[:80] or e.__class__.__name__}",
                                        "tag": "bad"}
                bridge.bump()
            b["msg"] = "Done - ▶ plays what each voice made."
            b["when"] = time.time()
            try:
                with open(_bench_file(), "w", encoding="utf-8") as f:
                    json.dump({"rows": b["rows"], "when": b["when"]}, f)
            except Exception:
                pass
        except Exception as e:
            log.exception("voice speed test")
            b["msg"] = f"The test stopped: {e}"
        finally:
            b["running"] = False
            b["now"] = None
            bridge.bump()

    threading.Thread(target=work, daemon=True).start()


def _bench_one(t, label, entry, unload):
    from ..tts import bench
    smp = bench.Sampler()
    if unload:
        unload()
    gc.collect()
    before = smp.rss_mb()
    t0 = time.time()
    p = t.speaker.make_audio(entry, "Hi.")
    load = time.time() - t0
    t.speaker.remove(p)
    after = smp.rss_mb()
    made, took, first = 0.0, 0.0, None
    with smp:
        for i, line in enumerate(bench.LINES):
            t0 = time.time()
            p = t.speaker.make_audio(entry, line)
            dt = time.time() - t0
            if i == 1:
                first = dt
                old = SAMPLES.pop(label, None)
                if old:
                    t.speaker.remove(old)
                SAMPLES[label] = p
            made += bench.audio_seconds(p)
            took += dt
            if i != 1:
                t.speaker.remove(p)
    online = label.startswith("Online")
    cpu_avg = sum(smp.cpu) / len(smp.cpu) if smp.cpu else None
    cpu_peak = max(smp.cpu) if smp.cpu else None
    ram = (after - before) if (before and after and unload) else None
    speed = made / took if took else 0
    talk = cpu_avg / speed if (cpu_avg is not None and speed) else None
    if online:
        verdict, tag = "Almost no load (uses the internet)", "good"
    elif label == "Windows":
        verdict, tag = "Light (robotic, built into Windows)", "good"
    elif talk is None:
        verdict, tag = "", None
    elif first < 1.0 and talk < 8:
        verdict, tag = "Light - fine while gaming", "good"
    elif first < 2.5 and talk < 20:
        verdict, tag = "OK - small hit while it talks", "ok"
    else:
        verdict, tag = "Heavy - slow, may cost frames", "bad"
    return {"load": round(load, 2), "latency": round(first, 2), "speed": round(speed, 1),
            "cpu": None if cpu_avg is None else round(cpu_avg), "cpu_peak": None if cpu_peak is None else round(cpu_peak),
            "talk": None if talk is None else round(talk, 1), "ram": None if ram is None else round(max(ram, 0)),
            "gpu": round(max(smp.gpu)) if smp.gpu else None, "vram": round(max(smp.vram) / 1000, 1) if smp.vram else None,
            "no_gpu": not smp.smi, "verdict": verdict, "tag": tag}


def bench_play(app, label):
    p = SAMPLES.get(label)
    if p and os.path.exists(p):
        threading.Thread(target=app.tts.speaker.play, args=(p,), daemon=True).start()
        return True
    raise ValueError("Run the test first - then each voice's sample can be played.")


def bench_text(app):
    st = bench_state(app)
    cols = ["Kind", "Voice", "First load", "Starts after", "Speed", "CPU making", "CPU while talking", "Memory",
            "GPU", "While streaming"]
    out = ["\t".join(cols)]
    for r in st["rows"]:
        out.append("\t".join(str(x) for x in (
            r["kind"], r["voice"], f"{r['load']} s" if r.get("load") is not None else "",
            f"{r['latency']} s" if r.get("latency") is not None else "",
            f"{r['speed']}× realtime" if r.get("speed") else "",
            f"{r['cpu']}% / {r['cpu_peak']}%" if r.get("cpu") is not None else "",
            f"{r['talk']}%" if r.get("talk") is not None else "", f"{r['ram']} MB" if r.get("ram") is not None else "",
            (f"{r['gpu']}% · {r['vram']} GB" if r.get("gpu") is not None else "no NVIDIA card" if r.get("no_gpu") else ""),
            r.get("verdict", ""))))
    return "\n".join(out)


# ------------------------------------------------------------------------------------------- speech engines
def _asr_clips(app):
    ready = sorted([p for p in app.projects.values() if (p.get("info") or {}).get("has_audio")],
                   key=lambda p: -(p.get("added") or 0))
    return [{"id": p["id"], "name": p["name"][:70], "tested": bool(p.get("asr_tests"))} for p in ready]


def asr_state(app, pid=None):
    from ..engines.registry import ENGINES, group_of
    from ..ui.asr_test import asr_engines
    clips = _asr_clips(app)
    pid = pid if pid in app.projects else (clips[0]["id"] if clips else None)
    p = app.projects.get(pid) if pid else None
    res = (p.get("asr_tests") or {}) if p else {}
    cur = app.settings.get("asr_engine")
    engines = []
    for eid in asr_engines():
        installed = envs.is_installed(group_of(eid))
        if not installed and eid not in res:
            continue
        r = res.get(eid)
        engines.append({"id": eid, "name": ENGINES[eid]["name"].split(" (")[0].split(" —")[0],
                        "in_use": eid == cur, "installed": installed,
                        "text": r["text"] if r else "", "secs": round(r["secs"], 1) if r else None,
                        "words": len(r["text"].split()) if r else 0})
    missing = [e for e in asr_engines() if not envs.is_installed(group_of(e))]
    return {"clips": clips, "pid": pid, "engines": engines, "missing": len(missing), "options": _asr_options(app),
            "running": any(j.lane == "speech" and j.title.startswith("Speech engine test")
                           for j in app.jobs.active())}


def _asr_options(app):
    """Every caption engine with plain advice, for the 'Your options' list."""
    from . import settings_web
    st = settings_web.engines_state(app)
    gpu = st.get("gpu") or ""
    rows = [r for t in st["tiers"] for r in t["rows"]]
    rec = "cohere2" if gpu else "parakeet_cpu"
    out = []
    for r in rows:
        tag = "Recommended" if r["id"] == rec else ("No graphics card needed" if "CPU" in r["gpu"] else
                                                       "Online" if not r["local"] else "")
        out.append({"id": r["id"], "name": r["name"].split(" (")[0], "installed": r["installed"] or r["status"] == "Ready",
                    "status": r["status"], "in_use": r["in_use"], "size": r["size"], "gpu": r["gpu"],
                    "advice": r["tested"] or r["notes"], "tag": tag, "local": r["local"]})
    return {"gpu": gpu, "rows": out, "advice": (
        f"Your graphics card ({gpu}) can run every engine. Cohere Transcribe 2 got the most words right in our test."
        if gpu else "No NVIDIA graphics card found: Parakeet int8 runs well on the processor alone.")}


def asr_run(app, pid):
    from ..engines.registry import ENGINES, group_of
    from ..ui.asr_test import asr_engines
    p = app.projects.get(pid)
    if not p:
        raise ValueError("Pick a clip first")
    if app.busy():
        raise ValueError("Something else is running - try again when it's done")
    todo = [e for e in asr_engines() if envs.is_installed(group_of(e))]
    if not todo:
        raise ValueError("No speech engine is installed yet (Settings → Speech engines).")
    settings = app.settings

    def work(job, progress):
        from ..transcribe import run_worker
        out = {}
        d = paths.WORK_DIR / f"asrtest-{uuid.uuid4().hex[:6]}"
        d.mkdir(parents=True, exist_ok=True)
        try:
            wav = ffmpeg_tools.extract_audio(p["source"], d / "audio.wav")
            for i, eid in enumerate(todo):
                progress(i / len(todo), f"Listening with {ENGINES[eid]['name'].split(' (')[0]}…")
                opts = {"model": (settings.get("asr_model") or {}).get(eid) or ENGINES[eid].get("default_model"),
                        "language": settings.get("language", "auto"), "vocabulary": settings.get("vocabulary", ""),
                        "device": settings.get("device", "auto"), "hf_token": settings.api_key("huggingface"),
                        "num_speakers": 0}
                t0 = time.time()
                try:
                    r = run_worker(eid, "asr", wav, opts, d, lambda f, m: None, job.cancel, None,
                                   settings.api_key("huggingface"))
                    text = " ".join(str(w.get("w", "")).strip() for w in r.get("words") or [])
                except Exception as e:
                    text = f"(didn't work: {str(e)[:160]})"
                out[eid] = {"text": text, "secs": time.time() - t0}
        finally:
            shutil.rmtree(d, ignore_errors=True)
        return out

    def done(job):
        p["asr_tests"] = dict(p.get("asr_tests") or {}, **job.result)
        app.save_project(p)
        app.project_changed(p["id"])

    app.jobs.submit("speech", f"Speech engine test on {p['name']}", work, p["id"], done,
                    lambda job, e: app.error("The speech engine test failed", e))
    return True


def asr_use(app, eid):
    app.settings.set("asr_engine", eid)
    try:
        app.engines.refresh()
    except Exception:
        pass


# ------------------------------------------------------------------------------------------- who's talking
def spk_state(app, pid=None, people=0):
    from .. import speaker_test as st
    from ..captions import SPEAKER_COLORS
    from ..ui.speaker_test import SpeakerTest
    clips = []
    for p in app.projects.values():
        ws = st._words(p)
        if len(ws) < 8:
            continue
        n = len(st.real_speakers(p))
        changes = sum(1 for a, b in zip(ws, ws[1:]) if a.get("spk") != b.get("spk"))
        tested = any(r.get("labels") for r in p.get("speaker_tests") or [])
        clips.append((-(n * 100 + changes), {"id": p["id"], "name": p["name"][:60], "people": n, "tested": tested}))
    clips = [c for _, c in sorted(clips, key=lambda x: x[0])]
    pid = pid if pid in app.projects else (clips[0]["id"] if clips else None)
    p = app.projects.get(pid) if pid else None
    from . import settings_web
    est = settings_web.engines_state(app)
    out = {"clips": clips, "pid": pid, "colors": SPEAKER_COLORS, "running": any(
        j.lane == "speech" and j.title.startswith("Who's-talking test") for j in app.jobs.active()),
        "who": est["who"], "hf": est["hf"],
        "why_off": "Why it's off to start with: with one streamer, a detector can split one voice into two "
                   "people, and it needs a download and a few seconds per clip. Turn it on if friends talk in "
                   "your clips."}
    if not p:
        return out
    res = {r["engine"]: r for r in (p.get("speaker_tests") or []) if r.get("labels")}
    cur = app.settings.get("diar_engine")
    th = float(app.settings.get("diar_threshold") or 0.75)

    def in_use(key):
        eid, _, kth = key.split("#")[0].partition("@")
        return eid == cur and (not kth or abs(float(kth) - th) < 0.01)
    cols = [{"key": "clip", "name": "The clip now", "note": f"{len(st.real_speakers(p))} people"}]
    seen = []
    for n in ([people] if people else []) + [0, 2, 3, 4, 5]:
        for tid, eid, thr, name in st.variants(n):
            if tid in res and tid not in seen:
                seen.append(tid)
                r = res[tid]
                cols.append({"key": tid, "name": name, "in_use": in_use(tid), "found": r["found"],
                             "secs": round(r["seconds"], 1), "accuracy": r.get("accuracy"),
                             "note": f"{r['found']} people · {r['seconds']:.0f} s"})
    words = st._words(p)
    per = {}
    for c in cols:
        labs = [w.get("spk") or "?" for w in words] if c["key"] == "clip" else list(res[c["key"]]["labels"])
        order = []
        for lab in labs:
            if lab not in order:
                order.append(lab)
        per[c["key"]] = [order.index(lab) for lab in labs]
    names = (p.get("transcript") or {}).get("speakers") or {}
    lines = []
    for idxs in SpeakerTest._lines(None, p, words):
        cells = []
        for c in cols:
            nums = [per[c["key"]][i] for i in idxs if i < len(per[c["key"]])]
            if not nums:
                cells.append(None)
                continue
            main = max(set(nums), key=nums.count)
            label = ((names.get(words[idxs[0]].get("spk")) or {}).get("name") or f"Person {main + 1}"
                     if c["key"] == "clip" else f"Person {main + 1}")
            cells.append({"n": main, "label": label, "others": sorted(set(nums) - {main})})
        lines.append({"t": float(words[idxs[0]]["s"]), "text": " ".join(str(words[i].get("w", "")).strip()
                                                                        for i in idxs), "cells": cells})
    out.update(cols=cols, lines=lines, checked=bool(p.get("speakers_checked")),
               captions_done=(p.get("status") or {}).get("captions") == "done",
               num_speakers=int(app.settings.get("num_speakers") or 0))
    return out


def spk_run(app, pid, people):
    from .. import speaker_test as st
    from ..engines.registry import group_of
    p = app.projects.get(pid)
    if not p:
        raise ValueError("Pick a clip first")
    if app.busy():
        raise ValueError("Something else is running - try again when it's done")
    todo = [v for v in st.variants(people) if envs.is_installed(group_of(v[1]))]
    if not todo:
        raise ValueError("No who's-talking detector is installed yet (Settings → Speech engines).")
    settings = app.settings
    results = []

    def work(job, progress):
        from ..util import Cancelled
        for i, (tid, eid, th, name) in enumerate(todo):
            if job.cancel.cancelled:
                raise Cancelled()
            progress(i / len(todo), f"Running {name}…")
            results.append(st.run(p, settings, eid, cancel=job.cancel, threshold=th, test_id=tid, people=people))
        return results

    def done(job):
        old = {r["engine"]: r for r in (p.get("speaker_tests") or [])}
        old.pop("sherpa", None)
        old.update({r["engine"]: r for r in results})
        p["speaker_tests"] = list(old.values())
        app.save_project(p)
        app.project_changed(p["id"])

    app.jobs.submit("speech", f"Who's-talking test on {p['name']}", work, p["id"], done,
                    lambda job, e: app.error("The who's-talking test failed", e))
    return True


def spk_use(app, pid, tid, always_people=False, apply_here=False):
    from .. import speaker_test as st
    p = app.projects[pid]
    r = {x["engine"]: x for x in (p.get("speaker_tests") or []) if x.get("labels")}.get(tid)
    if not r:
        raise ValueError("Run the test first")
    base, _, people = tid.partition("#")
    eid, _, th = base.partition("@")
    app.settings.set("diar_engine", eid)
    if th:
        app.settings.set("diar_threshold", float(th))
    if people and always_people:
        app.settings.set("num_speakers", int(people))
    if apply_here:
        p["transcript"] = st.with_labels(p, r["labels"])
        p["speakers_checked"] = False
        app.project_changed(p["id"])
        if (p.get("status") or {}).get("captions") == "done":
            app.render(p["id"])
    return True


def spk_watch(app, pid):
    from .. import speaker_test as st
    p = app.projects[pid]
    res = {x["engine"]: x for x in (p.get("speaker_tests") or []) if x.get("labels")}
    if not res:
        raise ValueError("Run them first")
    names = {tid: name for n in (0, 2, 3, 4, 5) for tid, _e, _t, name in st.variants(n)}
    v = [("0", "The clip now", "its own speakers", {"speaker_tint": True})]
    for i, (tid, r) in enumerate(res.items()):
        v.append((str(i + 1), names.get(tid, tid), f"{r['found']} people",
                  {"transcript": st.with_labels(p, r["labels"]), "speaker_tint": True}))
    app._render_variants(pid, v, "who's talking")
    return True


# ------------------------------------------------------------------------------------------- look-alike voices
def similar_state(app, same):
    from ..tts import voice_similar as vs
    s = STATE["similar"]
    groups = []
    if s["prints"]:
        for score, members in vs.groups(s["prints"], same):
            groups.append({"score": round(score * 100), "voices": [
                {"name": e.get("label"), "voice": e["voice"], "in_list": e.get("label") in app.tts.data["pack"],
                 "label": app.tts.describe_voice(e["voice"]).split("  ·")[0]} for e in members]})
    return {"running": s["running"], "msg": s["msg"], "checked": len(s["prints"]), "groups": groups,
            "same": same, "voices": len([1 for e in app.tts.data["pack"].values() if not e.get("disabled")]),
            "line": vs.LINE, "when": s["when"]}


def similar_run(app, bridge):
    from ..tts import voice_similar as vs
    s = STATE["similar"]
    if s["running"]:
        return
    t = app.tts
    entries = [dict(e, label=name) for name, e in t.data["pack"].items() if not e.get("disabled")]
    if len(entries) < 2:
        raise ValueError("Add a few voices first.")
    s["running"] = True
    s["stop"] = False

    def msg(m):
        s["msg"] = m
        bridge.bump()

    def work():
        try:
            s["prints"] = vs.fingerprints(t, entries, msg, lambda: s.get("stop"))
            s["when"] = time.time()
            s["msg"] = f"Listened to {len(s['prints'])} voices."
        except Exception as e:
            s["msg"] = f"Couldn't check: {e}"
        finally:
            s["running"] = False
            bridge.bump()

    threading.Thread(target=work, daemon=True).start()


def similar_remove(app, name):
    t = app.tts
    if name in t.data["pack"]:
        del t.data["pack"][name]
        t.save()
        try:
            t.refresh_pack()
        except Exception:
            pass
    return True


# ------------------------------------------------------------------------------------------- dispatch
def action(app, bridge, name, a):
    if name == "tests.bench.run":
        bench_run(app, bridge, a.get("only"))
    elif name == "tests.bench.play":
        bench_play(app, a["kind"])
    elif name == "tests.bench.stop":
        pass
    elif name == "tests.voices.get":
        t = app.tts
        if a.get("what") == "group":
            app.install_group(a["key"])
        else:
            def work(job, progress):
                t.sherpa.download(a["key"], lambda d, tot: job.update(d / max(1, tot), "Downloading voices…"))
            app.jobs.submit("install", f"Downloading {a['key']} voices", work)
    elif name == "tests.asr.run":
        asr_run(app, a["pid"])
    elif name == "tests.asr.use":
        asr_use(app, a["id"])
    elif name == "tests.asr.install":
        app.install_all_engines()
    elif name in ("tests.eng.install", "tests.eng.use", "tests.eng.who"):
        from . import settings_web
        settings_web.engines_action(app, bridge, "eng." + name.split(".")[-1], a)
    elif name == "tests.spk.run":
        spk_run(app, a["pid"], int(a.get("people") or 0))
    elif name == "tests.spk.use":
        spk_use(app, a["pid"], a["id"], bool(a.get("always")), bool(a.get("apply")))
    elif name == "tests.spk.checked":
        p = app.projects[a["pid"]]
        p["speakers_checked"] = bool(a["on"])
        app.save_project(p)
        app.project_changed(p["id"])
    elif name == "tests.spk.watch":
        spk_watch(app, a["pid"])
    elif name == "tests.similar.run":
        similar_run(app, bridge)
    elif name == "tests.similar.stop":
        STATE["similar"]["stop"] = True
    elif name == "tests.similar.remove":
        similar_remove(app, a["name"])
    elif name == "tests.similar.play":
        from ..tts import voice_similar as vs
        e = app.tts.data["pack"].get(a.get("name"))
        app.tts.preview(e or {"voice": a["voice"]}, vs.LINE)
    else:
        raise ValueError(f"unknown test action {name}")
    return state(app, a)


def state(app, q):
    which = q.get("which", "bench")
    if which == "bench":
        return {"bench": bench_state(app)}
    if which == "asr":
        return {"asr": asr_state(app, q.get("pid"))}
    if which == "spk":
        return {"spk": spk_state(app, q.get("pid"), int(q.get("people") or 0))}
    return {"similar": similar_state(app, float(q.get("same") or 0.82))}


def summary(app):
    """One line per test for the side list."""
    from ..engines.registry import ENGINES
    b = STATE["bench"]
    fast = [r for r in b["rows"].values() if r.get("tag") == "good"]
    asr = ENGINES.get(app.settings.get("asr_engine") or "", {}).get("name", "—").split(" (")[0]
    diar = app.settings.get("diar_engine") or "none"
    diar_name = "Off" if diar == "none" else ENGINES.get(diar, {}).get("name", diar).split(" (")[0]
    s = STATE["similar"]
    return {"bench": f"{len(fast)} light voices found" if b["rows"] else "Not run yet",
            "asr": f"Using {asr}", "spk": f"Using {diar_name}",
            "similar": f"Checked {len(s['prints'])} voices" if s["prints"] else "Not run yet"}
