"""The Review page: the clips viewers made during a stream (keep / skip / post), and whole past streams
(best moments, biggest laughs, funniest TTS) - what the classic StreamReview and VodReview windows did."""
import time
import uuid
from pathlib import Path

from .. import importer, paths, stream_clips as sc, stream_review
from ..util import log

VODS = {}       # vod id -> {"vod", "review", "lists", "joined", "error", "busy"}


# ------------------------------------------------------------------------------------------- clips from my stream
# Review goes through two kinds of list the same way (keep / skip, boxes, look, post the kept ones): a stream
# session (the clips viewers made), or My clips (sid "clips" = this session, "clips:all" = every clip), whose
# keep / skip lives in settings "clip_review" as a session's does in its own ticked / skipped.
CLIP_SCOPES = (("clips", "This session"), ("clips:all", "All my clips"))


def _sessions(app):
    return app.settings.get("stream_sessions") or []


def _added(p):
    return p.get("added") or ((p.get("origin") or {}).get("time") or 0)


def _clips_sess(app, sid):
    start = float(app.settings.get("session_start") or 0)
    ps = [p for p in app.projects.values() if sid == "clips:all" or _added(p) >= start]
    ps.sort(key=lambda p: -_added(p))
    st = app.settings.get("clip_review") or {}
    return {"id": sid, "clips": True, "pids": [p["id"] for p in ps],
            "ticked": list(st.get("ticked") or []), "skipped": list(st.get("skipped") or [])}


def fresh_session(app):
    """A stream session nobody has reviewed yet (Review opens on it rather than on My clips)."""
    from ..ui.stream_review import latest_unreviewed
    s = latest_unreviewed(app)
    return s["id"] if s else ""


def _sess(app, sid):
    if str(sid or "").startswith("clips"):
        return _clips_sess(app, sid if sid in dict(CLIP_SCOPES) else "clips")
    from ..ui.stream_review import latest_unreviewed
    ss = _sessions(app)
    return next((s for s in ss if s["id"] == sid), None) or latest_unreviewed(app) or (ss[-1] if ss else None)


def _save_sess(app, sess):
    if sess.get("clips"):
        # only this list's clips change: the keep / skip of clips outside it (another scope) stay
        old = app.settings.get("clip_review") or {}
        here, have = set(sess["pids"]), set(app.projects)
        out = {}
        for k in ("ticked", "skipped"):
            out[k] = sorted(((set(old.get(k) or []) - here) | set(sess.get(k) or [])) & have)
        app.settings.set("clip_review", out)
        return
    ss = _sessions(app)
    for i, s in enumerate(ss):
        if s["id"] == sess["id"]:
            ss[i] = sess
    app.settings.set("stream_sessions", ss)


def _ready(p):
    st = p.get("status") or {}
    return st.get("render") == "done" and p.get("output") and Path(p["output"]).exists()


def _state(app, p):
    """ready / failed / needs a speech engine / being made / not made yet"""
    st = p.get("status") or {}
    if _ready(p):
        return "ready"
    if "failed" in (st.get("face"), st.get("captions"), st.get("render")):
        return "failed"
    if st.get("captions") == "needs_engine":
        return "needs a speech engine"
    if st.get("render") in ("queued", "running") or st.get("captions") == "running" or st.get("face") == "running" \
            or any(j.pid == p["id"] for j in app.jobs.active()):
        return "being made"
    return "not made yet"


def _row(app, p, ticked, skipped):
    st = p.get("status") or {}
    posted = ", ".join(sorted({x["label"] for x in p.get("posts") or []
                               if x.get("status") in ("posted", "unconfirmed")})) or \
        ("queued" if any(x.get("status") == "scheduled" for x in p.get("posts") or []) else "")
    o = p.get("origin") or {}
    tw = p.get("twitch") or {}
    return {"id": p["id"], "title": p.get("title") or p.get("name") or "", "by": o.get("by") or "",
            "views": o.get("views") or 0, "game": o.get("game") or "", "dur": float(p["info"].get("duration") or 0),
            "state": _state(app, p), "posted": posted,
            "decision": "keep" if p["id"] in ticked else "skip" if p["id"] in skipped else "",
            "reel": p["output"] if _ready(p) else "", "w": p["info"].get("width"), "h": p["info"].get("height"),
            "trim0": float((p.get("trim") or [0])[0] or 0), "stale": bool(p.get("reel_stale")),
            "rendering": st.get("render") in ("queued", "running"), "look": p.get("look") or "",
            "captions": st.get("captions") or "", "longer": bool(tw.get("vod") or tw.get("slug"))}


def stream_state(app, sid=None):
    from ..upload import browser as ub
    ss = _sessions(app)
    sess = _sess(app, sid)
    out = {"sessions": [{"id": s["id"], "label": sc.fmt_session(s), "n": len(s.get("pids") or []),
                         "reviewed": bool(s.get("reviewed"))} for s in reversed(ss)],
           "accounts": [], "rows": [], "sid": sess["id"] if sess else None, "clips": bool(sess and sess.get("clips")),
           "channel": (app.tts.channel_var.get() if app.tts else "") or app.settings.get("import_channel", "")}
    if out["clips"]:
        out["scopes"] = [{"id": k, "label": l, "n": len(_clips_sess(app, k)["pids"])} for k, l in CLIP_SCOPES]
    home = set(app.accounts_tab.ticked_ids())
    out["accounts"] = [{"id": a["id"], "label": a["label"], "site": ub.PLATFORMS[a["platform"]]["name"],
                        "on": a["id"] in home} for a in app.accounts]
    if not sess:
        return out
    ticked, skipped = set(sess.get("ticked") or []), set(sess.get("skipped") or [])
    ps = [app.projects[x] for x in sess["pids"] if x in app.projects]
    if not sess.get("clips"):       # a stream's clips: most viewed first (My clips: newest first, as on Home)
        ps.sort(key=lambda p: -int((p.get("origin") or {}).get("views") or 0))
    rows = [_row(app, p, ticked, skipped) for p in ps]
    out.update(rows=rows, kept=len(ticked & set(sess["pids"])), skipped=len(skipped & set(sess["pids"])),
               label="My clips" if sess.get("clips") else sc.fmt_session(sess), reviewed=bool(sess.get("reviewed")))
    return out


def boxes_state(app, pid):
    """The face / gameplay boxes Review can swap between, for one clip."""
    from .. import boxes
    p = app.projects.get(pid)
    if not p:
        return {"none": True}
    st = p.get("status") or {}
    from .. import chat as chatmod
    if chatmod.scanned(p) is None:      # never looked for the stream chat (about a second, in the background)
        from .server import scan_chat
        scan_chat(app, pid)
    return dict(boxes.choices(p), pid=pid, looking=st.get("face") == "running", stale=bool(p.get("reel_stale")))


def source_frame(app, pid, t):
    """One frame of the clip itself (480 px wide, cached): the box choices are cut out of it."""
    import subprocess
    from .. import ffmpeg_tools
    p = app.projects.get(pid)
    if not p or not Path(str(p.get("source") or "")).exists():
        return None
    src = Path(p["source"])
    t = max(0.0, min(float(t), float(p["info"].get("duration") or 1) - 0.1))
    out = paths.WORK_DIR / "frames" / f"{pid}-{int(src.stat().st_mtime)}-{t:.1f}.jpg"
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(src),
           "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "4", str(out)]
    subprocess.run([str(c) for c in cmd], capture_output=True, timeout=60,
                   creationflags=0x08000000 if paths.IS_WINDOWS else 0)
    return out if out.exists() else None


def stream_action(app, name, a):
    if name == "rs.boxes":          # pick / next / prev / swap the face and gameplay boxes
        from .. import boxes
        if a["pid"] not in app.projects:
            raise ValueError("That clip is gone")
        boxes.apply(app, a["pid"], a.get("op", "pick"), a.get("which"), a.get("key"))
        return boxes_state(app, a["pid"])
    if name == "rs.remake":
        from .. import boxes
        return {"remade": boxes.remake(app, a["pid"])}
    if name == "rs.look":           # this clip in another look: kept for good, its reel made again (rs.remake)
        return set_look(app, a["pid"], a["letter"])
    if name == "rs.make":
        return make(app, [a["pid"]])
    sess = _sess(app, a.get("sid"))
    if name == "rs.collect":
        app.stream_watch.collect_now(a.get("channel") or None)
        return True
    if not sess:
        raise ValueError("No streams yet")
    ticked, skipped = set(sess.get("ticked") or []), set(sess.get("skipped") or [])
    if name == "rs.decide":
        pid, keep = a["pid"], a.get("keep")
        ticked.discard(pid)
        skipped.discard(pid)
        if keep is True:
            ticked.add(pid)
        elif keep is False:
            skipped.add(pid)
        sess["ticked"], sess["skipped"] = sorted(ticked), sorted(skipped)
        _save_sess(app, sess)
    elif name == "rs.all":
        sess["ticked"] = sorted(sess["pids"]) if a.get("on") else []
        sess["skipped"] = [] if a.get("on") else sess.get("skipped") or []
        _save_sess(app, sess)
    elif name == "rs.post":
        accs = [x for x in app.accounts if x["id"] in set(a.get("accounts") or [])]
        pids = [p for p in sess["pids"] if p in ticked and p in app.projects]
        if not pids:
            raise ValueError("Keep at least one clip (K)")
        if not accs:
            raise ValueError("Tick at least one account to post to")
        from ..ui.tab_home import GAPS
        gap = dict(GAPS).get(app.home.gap.get(), 0) if hasattr(app.home, "gap") else int(app.settings.get("home_gap") or 0)
        review = bool(app.settings.get("home_review") or app.settings.get("review_before_post"))
        n = 0
        for pid in pids:
            p = app.projects[pid]
            if any(x.get("status") in ("posted", "unconfirmed", "scheduled", "queued", "posting") for x in p.get("posts") or []):
                continue
            p["autopost"] = {"accounts": [x["id"] for x in accs], "gap": int(gap or 0), "review": review,
                             "started": False}
            app.project_changed(pid)
            n += 1
            if (p.get("status") or {}).get("captions") == "done":
                app._autopost(pid)
        sess["reviewed"] = True
        _save_sess(app, sess)
        return {"posting": n}
    elif name == "rs.make_all":         # every clip in the list whose reel isn't made (and isn't on its way)
        make(app, [p for p in sess["pids"] if p in app.projects and _state(app, app.projects[p]) == "not made yet"])
    elif name == "rs.remove_skipped":
        gone = [p for p in sess["pids"] if p in skipped and p in app.projects]
        app.remove_clips(gone)
        sess["pids"] = [p for p in sess["pids"] if p not in gone]
        sess["skipped"] = sorted(skipped - set(gone))
        sess["reviewed"] = True
        _save_sess(app, sess)
    elif name == "rs.longer":
        longer(app, sess, a["pid"], float(a.get("before") or 0), float(a.get("after") or 0))
    else:
        raise ValueError(f"unknown action {name}")
    return stream_state(app, sess["id"])


def set_look(app, pid, letter):
    from .. import sticky
    p = app.projects.get(pid)
    if not p:
        raise ValueError("That clip is gone")
    if not sticky.use_look(p, letter):
        raise ValueError("That look isn't there any more")
    st = p.get("status") or {}
    if p.get("output") or st.get("render") in ("queued", "running"):
        p["reel_stale"] = time.time()       # made (or being made) in the old look: Review makes it again
    app.project_changed(pid)
    return {"look": letter, "stale": bool(p.get("reel_stale"))}


def make(app, pids):
    """Make the reels (captions first, if they aren't made yet)."""
    n = 0
    for pid in pids:
        p = app.projects.get(pid)
        if not p:
            continue
        if (p.get("status") or {}).get("captions") == "done":
            app.render(pid)
        else:
            app.transcribe(pid, then_render=True)
        n += 1
    return {"making": n}


def longer(app, sess, pid, before, after):
    """Get the clip again from the stream's VOD with a few more seconds, and swap it in."""
    p = app.projects.get(pid)
    if not p:
        raise ValueError("That clip is gone")
    if app.busy():
        raise ValueError("Something else is running - try again when it's done")
    tw = p.get("twitch") or {}
    o = dict(p.get("origin") or {})
    dur = float(p["info"].get("duration") or 0)

    def work(job, progress):
        vid, off = tw.get("vod"), tw.get("vod_offset")
        if not vid and tw.get("slug"):
            vid, off = importer.clip_position(tw["slug"])
        if not vid or off is None:
            raise RuntimeError("This clip's stream isn't saved on Twitch any more (or never was), so there's "
                               "nothing either side of it to add. Edit can still trim it.")
        ch = tw.get("channel") or sess.get("channel")
        st, en = max(0.0, float(off) - before), float(off) + dur + after
        item = {"kind": "vodmoment", "key": f"longer:{vid}:{int(st)}:{int(en)}", "vod_id": vid,
                "url": f"https://www.twitch.tv/videos/{vid}", "channel": ch, "start": st, "end": en,
                "name": p["title"][:40], "title": p["title"], "why": "", "by": o.get("by", ""),
                "views": o.get("views", 0), "created": o.get("created"), "game": o.get("game", "")}
        return importer.fetch_vod_section(item, app.settings, progress, job.cancel), item

    def done(job):
        path, item = job.result
        new = app.add_for_review(path, item, "" if sess.get("clips") else sess["id"])
        if not new:
            return
        np_ = app.projects[new]
        np_["title"], np_["name"] = p["title"], p["name"]
        np_["origin"]["label"] = (p.get("origin") or {}).get("label", "")
        if p.get("look"):           # keeps the look it was given (again once its face is found)
            from .. import sticky
            sticky.use_look(np_, p["look"])
        app.save_project(np_)
        s2 = _sess(app, sess["id"])
        s2["pids"] = [new if x == pid else x for x in s2["pids"]]
        t2 = set(s2.get("ticked") or [])
        if pid in t2:
            t2.discard(pid)
            t2.add(new)
        s2["ticked"] = sorted(t2)
        s2["skipped"] = [x for x in s2.get("skipped") or [] if x != pid]
        app.remove_clips([pid])
        _save_sess(app, s2)

    app.jobs.submit("import", f"Making \"{p['title'][:30]}\" longer", work, None, done,
                    lambda job, e: app.error("Couldn't make it longer", e))


# ------------------------------------------------------------------------------------------- whole streams
TAB_KEYS = ("best", "laughs", "tts")
LEN_NAMES = {"short": "(15-30 s)", "medium": "(30-60 s)", "long": "(1-3 min)"}


def vod_open(app, vod, count=10):
    vid = vod["id"]
    V = VODS.get(vid)
    if V and (V.get("review") or V.get("busy")):
        return
    V = VODS[vid] = {"vod": vod, "review": None, "lists": {k: [] for k in TAB_KEYS}, "busy": True, "error": "",
                     "knobs": {"laughs": {"thr": 0.25, "n": 10, "src": "both", "gap": 30, "before": 12, "after": 10},
                               "tts": {"thr": 0.05, "n": 5, "q": "", "win": 12},
                               "best": {"length": "short", "topic": "", "n": count}}}
    if app.busy():
        V["busy"] = False
        V["error"] = "Something else is running - press Review again once it's done."
        return

    def work(job, progress):
        return stream_review.analyse(vod, progress, job.cancel, count=count, length=V["knobs"]["best"]["length"])

    def done(job):
        r = V["review"] = job.result
        V["busy"] = False
        for k in TAB_KEYS:
            V["lists"][k] = [dict(x, use=True) for x in r[k]]

    def fail(job, e):
        V["busy"] = False
        V["error"] = f"Reviewing the stream failed: {e}"

    def cancelled(job):
        V["busy"] = False
        V["error"] = "Stopped - press Review again to go through it."

    app.jobs.submit("analyse", f"Reviewing \"{vod['title'][:40]}\"", work, None, done, fail, cancelled)


def _graph(r, n=1600):
    import numpy as np
    t, y = r["t"], r["curve"]
    dur = max(1.0, float(r["duration"]))
    edges = np.linspace(0, dur, n + 1)
    idx = np.clip(np.searchsorted(t, edges), 0, len(t))
    out = []
    for i in range(n):
        a, b = idx[i], max(idx[i] + 1, idx[i + 1])
        seg = y[a:b]
        out.append(round(float(seg.max()) if len(seg) else 0.0, 3))
    return out


def _item_out(it):
    at = it.get("msg_t", it.get("peak", (it["start"] + it["end"]) / 2))
    return {"start": it["start"], "end": it["end"], "at": at, "score": round(float(it.get("score") or 0), 3),
            "span": it.get("span"), "why": it.get("why") or "", "use": it.get("use", True),
            "msg": it.get("msg_text") or "", "who": it.get("msg_name") or "", "file": it.get("file") or "",
            "fetching": bool(it.get("fetching")), "ai": it.get("ai"), "text": (it.get("text") or "")[:240],
            "score99": it.get("score99"), "parts": it.get("parts")}


def vod_state(app, vid, graph=False):
    V = VODS.get(vid)
    if not V:
        return {"none": True}
    r = V["review"]
    out = {"vod": V["vod"], "busy": V["busy"], "error": V["error"], "knobs": V["knobs"],
           "lists": {k: [_item_out(x) for x in V["lists"][k]] for k in TAB_KEYS},
           "joined": V.get("joined"), "joining": bool(V.get("joining"))}
    if r:
        src = {"tts": "from the Chat TTS log", "chat": "from !tts commands in chat"}.get(r["tts_source"], "")
        n = len(r["messages"])
        out["head"] = (f"{len(r['best'])} best moments, {len(r['laughs'])} big laughs, {n} TTS messages {src}" if n else
                       f"{len(r['best'])} best moments, {len(r['laughs'])} big laughs. No TTS messages found for this "
                       "stream - they come from the Chat TTS log on the PC that ran TTS during it.")
        out["duration"] = float(r["duration"])
        out["n_messages"] = n
        if graph:
            out["graph"] = _graph(r)
    return out


def vod_zoom(app, vid, at, span=30.0):
    V = VODS.get(vid)
    r = V and V["review"]
    if not r:
        return {}
    import numpy as np
    m = (r["t"] >= at - span) & (r["t"] <= at + span)
    return {"t": [round(float(x - at), 2) for x in r["t"][m]], "y": [round(float(v), 3) for v in r["curve"][m]],
            "ticks": [round(tm - at, 2) for tm, _n, _x in r["messages"] if abs(tm - at) <= span],
            "around": [{"rel": round(tm - at, 1), "who": who, "text": text, "tts": is_tts}
                       for tm, who, text, is_tts in stream_review.around(r, at, span)]} if np is not None else {}


def refind(app, vid, prev=None):
    """Find the best again with this stream's length and topic ("find moments about X"). Words and AI ratings
    are cached in the scan, so only new candidates cost anything."""
    V = VODS[vid]
    if app.busy():
        V["error"] = "Something else is running - try again once it's done."
        if prev:
            V["knobs"]["best"] = prev
        return
    k = V["knobs"]["best"]
    V["busy"], V["error"] = True, ""

    def work(job, progress):
        return importer.vod_moments(V["vod"], count=int(k.get("n") or 10), length=k.get("length") or "short",
                                    topic=k.get("topic") or "", skip_got=False, progress=progress, cancel=job.cancel)

    def done(job):
        V["busy"] = False
        V["review"]["best"] = job.result
        gone = {x["key"] for x in V["lists"]["best"] if not x.get("use", True)}
        V["lists"]["best"] = [dict(x, use=x["key"] not in gone) for x in job.result]

    def fail(job, e):
        V["busy"] = False
        V["error"] = f"Finding the best again failed: {e}"
        if prev:
            V["knobs"]["best"] = prev

    def cancelled(job):
        V["busy"] = False
        if prev:
            V["knobs"]["best"] = prev

    what = f'about "{k["topic"][:30]}"' if k.get("topic") else LEN_NAMES.get(k.get("length"), "")
    app.jobs.submit("analyse", f"Finding the best moments {what}".strip(), work, None, done, fail, cancelled)


def vod_action(app, name, a, bridge):
    if name == "vod.open":
        vod_open(app, a["vod"], int(a.get("count") or 10))
        return vod_state(app, a["vod"]["id"], graph=True)
    vid = a["vid"]
    V = VODS.get(vid)
    if not V:
        raise ValueError("Open the stream again")
    key = a.get("key", "best")
    L = V["lists"].get(key, [])
    if name in ("vod.tick", "vod.remove", "vod.move", "vod.fetch") and not 0 <= int(a["i"]) < len(L):
        raise ValueError("The list has changed - try again")
    if name == "vod.knob" and key == "best":
        prev = dict(V["knobs"]["best"])
        V["knobs"]["best"].update(a.get("knobs") or {})
        if V["review"] and not V.get("busy"):
            refind(app, vid, prev)
        else:
            V["knobs"]["best"] = prev
    elif name == "vod.knob":
        prev = dict(V["knobs"][key])
        V["knobs"][key].update(a.get("knobs") or {})
        r = V["review"]
        if r:
            k = V["knobs"][key]
            try:
                if key == "laughs":
                    new = stream_review.find_laughs(r, threshold=float(k["thr"]), gap=float(k["gap"]), count=int(k["n"]),
                                                    before=float(k["before"]), after=float(k["after"]), source=k["src"])
                else:
                    new = stream_review.rank_tts(r, window=float(k["win"]), count=int(k["n"]), query=k["q"],
                                                 threshold=float(k["thr"]))
            except (TypeError, ValueError):       # an emptied box: carry on with what was there
                V["knobs"][key] = prev
                raise ValueError("That needs a number")
            gone = {x["key"] for x in L if not x["use"]}
            V["lists"][key] = [dict(x, use=x["key"] not in gone) for x in new]
    elif name == "vod.tick":
        L[int(a["i"])]["use"] = not L[int(a["i"])]["use"]
    elif name == "vod.remove":
        del L[int(a["i"])]
    elif name == "vod.move":
        i, j = int(a["i"]), int(a["i"]) + int(a["d"])
        if 0 <= j < len(L):
            L[i], L[j] = L[j], L[i]
    elif name == "vod.fetch":
        _fetch(app, V, [L[int(a["i"])]], bridge)
    elif name == "vod.play_all":
        items = [x for x in L if x["use"]]
        if not items:
            raise ValueError("Tick at least one")
        if not a.get("order"):
            items = sorted(items, key=lambda x: x["start"])
        _fetch(app, V, items, bridge, join=True)
    elif name == "vod.separate":
        items = [dict(x) for x in L if x["use"]]
        if not items:
            raise ValueError("Tick at least one")
        for x in items:
            for k2 in ("use", "file", "fetching"):
                x.pop(k2, None)
        opts = {"source": "twitch", "channel": V["vod"]["channel"], "hours": 24 * 60, "limit": len(items),
                "min_views": 0, "top": len(items), "which": "", "accounts": [], "gap": 0,
                "review": bool(app.settings.get("home_review")), "items": items, "again": True}
        app.start_import(opts)
    elif name == "vod.together":
        items = [dict(x) for x in L if x["use"]]
        if not items:
            raise ValueError("Tick at least one")
        if app.busy():
            raise ValueError("Something else is running - try again when it's done")
        from .. import highlights
        from ..util import open_path
        settings, vod = app.settings, V["vod"]
        nm = {"best": "highlights", "laughs": "biggest laughs", "tts": "best TTS"}[key]
        order = bool(a.get("order"))
        app._check_engines()

        def work(job, progress):
            return highlights.make(vod, settings, progress=progress, cancel=job.cancel, moments=items, name=nm,
                                   keep_order=order)

        def done(job):
            app.status(f"Ready: {job.result}")
            open_path(job.result)
        app.jobs.submit("render", f"{nm.capitalize()} video of \"{vod['title'][:30]}\" ({len(items)})", work, None,
                        done, lambda job, e: app.error("Making the video failed", e))
    elif name == "vod.twitch":
        from ..util import open_path
        s = int(max(0, float(a["t"])))
        open_path(f"{V['vod']['url']}?t={s // 3600}h{s % 3600 // 60}m{s % 60}s")
    else:
        raise ValueError(f"unknown action {name}")
    return vod_state(app, vid)


def _fetch(app, V, items, bridge, join=False):
    if app.busy():
        raise ValueError("Something else is running - try again when it's done")
    todo = [x for x in items if not x.get("file")]
    settings = app.settings
    for x in todo:
        x["fetching"] = True
    if join:
        V["joining"] = True
        V["joined"] = None

    def work(job, progress):
        for i, it in enumerate(todo):
            it["file"] = str(importer.fetch_vod_section(
                it, settings, lambda f, m: progress((i + (f or 0)) / max(1, len(todo)),
                                                    f"Getting moment {i + 1} of {len(todo)}"), job.cancel))
            it["fetching"] = False
            bridge.bump()
        if join:
            progress(0.99, "Putting them in a row…")
            out = paths.WORK_DIR / f"review-{V['vod']['id']}-{uuid.uuid4().hex[:4]}.mp4"
            return str(stream_review.preview_join([x["file"] for x in items], out))
        return items[0]["file"]

    def done(job):
        if join:
            offs, acc = [], 0.0
            for x in items:
                offs.append({"at": acc, "start": x["start"], "len": x["end"] - x["start"]})
                acc += x["end"] - x["start"]
            V["joined"] = {"file": job.result, "parts": offs, "made": time.time()}
            V["joining"] = False

    def cancelled(job):
        for x in todo:
            x["fetching"] = False
        V["joining"] = False

    def fail(job, e):
        cancelled(job)
        app.error("Couldn't get that part of the stream", e)

    app.jobs.submit("import", f"Getting {len(items)} moment(s) to watch" if len(items) > 1 else
                    f"Getting {stream_review.stamp(items[0]['start'])} to watch", work, None, done, fail, cancelled)
    log.info("review: fetching %d section(s)", len(todo))
