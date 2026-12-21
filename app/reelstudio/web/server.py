"""Chimpanzee's engine, served to the new window (Tauri) over a local web server.

The engine is the same Python that has always run Chimpanzee (clips, captions, renders, posting, Chat TTS);
it keeps running with its classic window hidden. The new window is a web page that asks this server for data
and tells it what to do. A few step-by-step helpers still open as their own small windows.

Only reachable from this PC (127.0.0.1) and only with the session token the new window is given."""
import json
import mimetypes
import os
import queue
import re
import secrets
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import VERSION, paths
from ..util import log

UI_DIR = Path(__file__).resolve().parent / "ui"
WAVES = {}


def wave_peaks(p):
    """The clip's sound wave for the Edit timeline: worked out once, then kept on disk (opening Edit is quick)."""
    import json as _json
    key = (p["id"], str(p["source"]))
    if key in WAVES:
        return WAVES[key]
    src = Path(str(p["source"]))
    try:
        st = src.stat()
        f = paths.WORK_DIR / "waves" / f"{p['id']}-{int(st.st_mtime)}-{st.st_size}.json"
    except OSError:
        f = None
    if f and f.exists():
        try:
            WAVES[key] = _json.loads(f.read_text(encoding="utf-8"))
            return WAVES[key]
        except Exception:
            pass
    from ..ui.timeline import _peaks
    pk = [round(float(x), 3) for x in _peaks(p["source"], p["info"]["duration"], n=1200)]
    WAVES[key] = pk
    if f:
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(_json.dumps(pk), encoding="utf-8")
        except OSError:
            pass
    return pk
STILL_SEM = threading.Semaphore(2)
PROXY_LOCK = {}


class Bridge:
    """Runs things on the Tk thread (where the engine lives) and waits for the answer."""

    def __init__(self, app):
        self.app = app
        self.q = queue.Queue()
        self.version = 0
        self.cond = threading.Condition()
        self._pending = False
        self._schedule()

    def _schedule(self):
        if not self._pending:
            self._pending = True
            self.app.root.after(30, self._pump)

    def _pump(self):
        # the next round is booked first: an action that waits for an answer in the window (a question) keeps
        # Tk's loop running, and the window's other requests - including the one showing that question - must
        # still get through, or the whole page goes blank
        self._pending = False
        self._schedule()
        try:
            while True:
                fn, box, ev = self.q.get_nowait()
                with self.cond:
                    if box.get("gone"):      # its page was told "try again": doing it now would do it twice
                        continue
                    box["on"] = True
                try:
                    box["ok"] = fn()
                except Exception as e:   # handed back to the web request
                    log.exception("web action failed")
                    box["err"] = f"{e.__class__.__name__}: {e}"
                ev.set()
        except queue.Empty:
            pass

    def call(self, fn, timeout=60):
        box, ev = {}, threading.Event()
        self.q.put((fn, box, ev))
        if not ev.wait(timeout):
            with self.cond:
                if not box.get("on"):
                    box["gone"] = True
                    raise TimeoutError("Chimpanzee is busy - try again")
            if not ev.wait(1800):            # it's being done: a question or a file box is waiting for an answer
                raise TimeoutError("Chimpanzee is busy - try again")
        if "err" in box:
            raise RuntimeError(box["err"])
        return box.get("ok")

    def nav(self, page, sub=None, **args):
        """Ask the open page to go somewhere (e.g. a review that's ready)."""
        self.nav_n = getattr(self, "nav_n", 0) + 1
        self.last_nav = {"n": self.nav_n, "page": page, "sub": sub, "args": args}
        self.bump()

    def bump(self):
        with self.cond:
            self.version += 1
            self.cond.notify_all()

    def wait(self, since, timeout=20):
        with self.cond:
            if self.version == since:
                self.cond.wait(timeout)
            return self.version


# ---------------------------------------------------------------------------- what the page sees
def _ago(ts):
    from .. import importer
    return importer.ago(ts) if ts else ""


def _clip_stats(app, p):
    try:
        from . import stats_web
        return stats_web.clip_stats(app, p)
    except Exception as e:
        log.info("stats for %s: %s", p.get("id"), e)
        return None


def project_row(app, p):
    o = p.get("origin") or {}
    info = p.get("info") or {}
    text, posted, tag, done = app.home.status_of(p)
    out = p.get("output")
    try:
        group = app.clips._group_of(p["id"])
    except Exception:
        group = ""
    return {"id": p["id"], "name": p.get("name"), "title": p.get("title") or p.get("name"),
            "by": o.get("by") or ("stream moment" if o.get("kind") in ("vodmoment", "moment") else ""),
            "views": o.get("views") or "", "game": o.get("game") or "",
            "score": o.get("score"), "parts": o.get("parts") or None,
            "stats": _clip_stats(app, p),
            "dur": float(info.get("duration") or 0), "made": _ago(o.get("created")),
            "added": p.get("added") or (o.get("time") or 0),
            "state": text, "tag": tag, "posted": posted, "done": done, "group": group,
            "posts": _open_posts(app, p),
            "reel": out if out and os.path.exists(out) else "", "source": str(p.get("source") or ""),
            "w": info.get("width") or 0, "h": info.get("height") or 0,
            "captions": (p.get("status") or {}).get("captions"),
            "trim0": float(((p.get("trim") or [0])[0]) or 0), "speed": _speed(p), "segs": _segs(p),
            "edited": bool(p.get("edit_done"))}


def _open_posts(app, p):
    """The clip's posts something can still be done about: failed, waiting for their time, or never confirmed."""
    from ..upload import browser as ub
    names = {a["id"]: a["label"] for a in app.accounts}
    return [{"i": i, "label": f"{ub.PLATFORMS.get(x.get('platform'), {}).get('name', '')} - "
                              f"{names.get(x.get('account')) or x.get('label') or '?'}",
             "status": x["status"], "due": x.get("due") or 0, "error": (x.get("error") or "").split("\n")[0][:200],
             "gone": x.get("account") not in names}
            for i, x in enumerate(p.get("posts") or []) if x.get("status") in ("failed", "scheduled", "unconfirmed")]


def _segs(p):
    try:
        from .. import edit as edit_mod
        return [[round(a, 3), round(b, 3)] for a, b in edit_mod.segments(p)]
    except Exception:
        return []


def _speed(p):
    try:
        from .. import edit as edit_mod
        return min(2.0, max(0.5, float(edit_mod.settings_of(p).get("speed") or 1.0)))
    except Exception:
        return 1.0


def _notices():
    try:
        from . import dialogs_web
        return dialogs_web.pending()
    except Exception:
        return []


def snapshot(app):
    jobs = []
    for j in app.jobs.active():
        jobs.append({"id": j.id, "lane": j.lane, "title": j.title, "msg": j.message, "progress": j.progress,
                     "status": j.status, "started": j.started})
    rows = [project_row(app, p) for p in app.projects.values()]
    rows.sort(key=lambda r: -(r["added"] or 0))
    cr = app.settings.get("clip_review") or {}           # kept / skipped in Review (My clips)
    kept, skipped = set(cr.get("ticked") or []), set(cr.get("skipped") or [])
    for r in rows:
        r["review"] = "keep" if r["id"] in kept else "skip" if r["id"] in skipped else ""
    from ..ui import theme
    return {"jobs": jobs, "projects": rows, "theme": theme.resolve(app.settings.get("theme")),
            "palette": dict(theme.current), "version": VERSION,
            "notices": _notices(),
            "session_start": float(app.settings.get("session_start") or 0),
            "default_look": app.settings.get("default_preset") or "",
            "status": app.status_var.get() if getattr(app, "status_var", None) else "",
            "update": (app.corner.info or {}).get("version") if getattr(app, "corner", None) and
            app.corner.info else "",
            "update_checked": bool(getattr(getattr(app, "corner", None), "checked", False))}


def home_state(app):
    h, s = app.home, app.settings
    from .. import importer
    return {"channel": h.channel.get(), "range": h.range.get(), "ranges": [n for n, _ in importer.RANGES],
            "source": h.source.get(), "best": bool(h.best.get()), "me": h.me.get(), "only_me": bool(h.only_me.get()),
            "limit": h._int(h.limit, 10), "min_views": h._int(h.min_views, 0), "top": h._int(h.top, 5),
            "auto": h.auto.get(), "autos": [n for n, _ in __import__("reelstudio.ui.tab_home",
                                                                      fromlist=["AUTO"]).AUTO],
            "and_post": bool(h.and_post.get()), "clipper": h.clipper.get(),
            "then_review": bool(s.get("home_then_review")), "running": bool(h.running), "status": str(h.state.cget("text") or ""),
            "detail": str(h.detail.cget("text") or ""), "accounts": len(app.accounts),
            "ticked": len(h.ticked_ids()) if hasattr(h, "ticked_ids") else 0,
            "auto_pipeline": bool(s.get("auto_pipeline"))}


def looks_state(app):
    from .. import presets, sticky
    from ..captions import STYLE_NOTES
    from ..ui import tab_look
    items = presets.load()
    fields = []
    for key, label, mp in tab_look.FIELDS:
        if key == "style_id":
            mp = {st["id"]: st["name"].split(" (")[0] for st in app.styles}
        fields.append({"key": key, "label": tab_look.LABEL.get(key, label), "options": [
            {"value": k, "short": tab_look.SHORT.get(key, {}).get(k, v), "long": v,
             "note": STYLE_NOTES.get(k, "") if key == "style_id" else ""} for k, v in mp.items()]})
    groups = [{"name": n, "keys": ks} for n, ks in tab_look.GROUPS]
    looks = []
    for p in items:
        vals = dict(sticky.DEFAULT, **(p.get("settings") or {}))
        looks.append({"letter": p["letter"], "name": p["name"], "why": p.get("why", ""),
                      "settings": _look_values(vals)})
    return {"looks": looks, "default": app.settings.get("default_preset") or "", "fields": fields,
            "groups": groups}


def _look_values(s):
    """A look's settings in the same form the Look options use (what each button's value is)."""
    from ..ui import tab_look
    out = {}
    for key, _l, mp in tab_look.FIELDS:
        v = s.get(key)
        if key == "ratio":
            opts = list(mp)
            v = min(opts, key=lambda k: abs(float(k) - float(v or 0.4)))
        elif key == "progress":
            v = "on" if v else "off"
        elif key in ("people", "stream_chat"):
            v = "on" if v == "on" else "off"          # unset = off (Same colour / no stream chat)
        elif key in ("chat", "sounds"):
            v = "off" if v == "off" else "on"
        elif key == "chat_theme":
            v = v if v in mp else "classic"
        elif key == "hook":
            v = "off" if v in ("off", "", None, "clip") else "title"
        elif key == "speed":
            v = v if v in mp else "1.0"
        elif key == "cut_pauses":
            v = v if v in mp else "clip"
        out[key] = v if v not in (None,) else ""
    out.setdefault("layout", "split_top")
    out["layout"] = out["layout"] or "split_top"
    out["game_mode"] = out.get("game_mode") or "crop"
    out["caption_pos"] = out.get("caption_pos") or "split"
    out["hook_style"] = out.get("hook_style") or "box"
    out["style_id"] = out.get("style_id") or "condensed"
    out["zoom"] = out.get("zoom") or ""
    return out


def _look_settings(vals):
    s = {"cold_open": "off", "tight": "on"}
    s.update(vals)
    s["progress"] = vals.get("progress") == "on"
    return s


SETTINGS_KEYS = {"theme", "quality", "fps", "encoder", "parallel_renders", "loudnorm", "save_srt", "update_check",
                 "chat_tts", "auto_pipeline", "preview_volume", "web_ui"}


def settings_state(app):
    from ..ui import theme
    s = app.settings
    pals = {"light": theme.LIGHT, "dark": theme.DARK, "classic": theme.CLASSIC, "classic_dark": theme.CLASSIC_DARK,
            **theme.EXTRA}
    vals = {k: s.get(k) for k in SETTINGS_KEYS}
    vals["theme"] = theme.RENAMED.get(vals.get("theme"), vals.get("theme"))
    return {"values": vals, "themes": theme.NAMES, "palettes": pals,
            "output_dir": s.get("output_dir"), "gemini": bool(s.api_key("gemini")), "version": VERSION}



# ---------------------------------------------------------------------------- Compare
def compare_variants(app, p, mode):
    from .. import presets, sticky
    from ..captions import STYLE_NOTES
    from ..ui.compare import SPEEDS
    if mode == "looks":
        default = app.settings.get("default_preset")
        return [{"tag": pr["letter"], "star": pr["letter"] == default, "name": pr["name"],
                 "note": sticky.short_note(pr.get("settings") or {}, app.styles), "key": pr["letter"],
                 "changes": sticky.changes_for({"preset": pr["letter"], "platform": "youtube"}, p)}
                for pr in presets.load()]
    if mode == "styles":
        return [{"tag": str(i + 1), "name": st["name"].split(" (")[0], "note": STYLE_NOTES.get(st["id"], ""),
                 "key": st["id"], "changes": {"style_id": st["id"], "captions_on": True}}
                for i, st in enumerate(app.styles)]
    return [{"tag": str(i + 1), "name": name, "note": note, "key": str(sp), "changes": {"edit.speed": sp}}
            for i, (sp, name, note) in enumerate(SPEEDS)]


def compare_state(app, pid, mode):
    ready = [p for p in app.projects.values() if (p.get("status") or {}).get("captions") == "done"
             and (p.get("transcript") or {}).get("words")]
    ready.sort(key=lambda p: -(p.get("added") or 0))
    pid = pid if pid in [p["id"] for p in ready] else (ready[0]["id"] if ready else None)
    out = {"clips": [{"id": p["id"], "name": p["name"][:60]} for p in ready], "pid": pid, "mode": mode,
           "default": app.settings.get("default_preset") or ""}
    if pid:
        p = app.projects[pid]
        out["variants"] = [{k: v for k, v in x.items() if k != "changes"} for x in compare_variants(app, p, mode)]
    return out


def compare_changes(app, pid, mode, key):
    p = app.projects[pid]
    return next(x["changes"] for x in compare_variants(app, p, mode) if str(x["key"]) == str(key))


def compare_use(app, pid, mode, key):
    from .. import presets
    if mode == "looks":
        app.settings.set("default_preset", key)
        app.accounts_tab.refresh()
        app.look.refresh()
        return "★ New reels now use this look."
    letter = app.settings.get("default_preset") or (presets.load()[0]["letter"])
    items = presets.load()
    for x in items:
        if x["letter"] == letter:
            st = dict(x.get("settings") or {})
            if mode == "styles":
                st["style_id"] = key
            else:
                st["speed"] = str(key)
            x["settings"] = st
            x["edited"] = True
    presets.save(items)
    app.look.refresh()
    return f"Saved in your ★ look ({letter})."


# ---------------------------------------------------------------------------- Edit
def _key_info(app, p):
    try:
        from . import key_web
        return key_web.info(app, p)
    except Exception as e:
        return {"error": str(e)}


CHAT_SCANS = set()      # clips being searched for a chat overlay right now


def scan_chat(app, pid, force=False):
    """Look for the stream chat in the background (about a second), the first time a clip is edited."""
    from .. import chat as chatmod
    p = app.projects.get(pid)
    if not p or pid in CHAT_SCANS or (chatmod.scanned(p) and not force):
        return
    CHAT_SCANS.add(pid)

    def work():
        res = chatmod.find_safe(p)

        def done():
            CHAT_SCANS.discard(pid)
            q = app.projects.get(pid)
            if q:
                chatmod.keep(q, res)
                app.project_changed(pid)
        app.jobs.call(done)
    threading.Thread(target=work, daemon=True).start()


def _chat_info(p):
    from .. import chat as chatmod
    from ..layout import chat_panel
    lay = p["layout"]
    box, on, auto = chatmod.state(p)
    sc = chatmod.scanned(p)
    found = bool(sc and sc.get("box"))
    manual = bool(lay.get("chat_manual") and lay.get("chat_box"))
    scanning = p["id"] in CHAT_SCANS
    msg = ("Looking for chat…" if scanning else "Chat box set by hand." if manual else "Chat found." if found
           else "No chat found." if sc else "")
    seen = chatmod.visible(box) if box else None
    panel = chat_panel(lay.get("type", "split_top"), float(lay.get("ratio", 0.4)), seen[2] / max(1, seen[3]),
                       p.get("caption_pos", "split"), lay.get("chat_place")) if box else None
    return {"box": box, "seen": seen, "on": on, "auto": auto, "found": found, "manual": manual, "scanning": scanning,
            "msg": msg, "panel": panel, "placed": bool(lay.get("chat_place")), "default": chatmod.look_on(p)}


def _live_style(app, p):
    """The caption style as the render uses it (for the editor's live preview)."""
    from .. import captions
    st = dict(captions.get_style(app.styles, p.get("style_id") or "bold_pop"), **(p.get("style_overrides") or {}))
    st["show_sound_tags"] = bool(p.get("sound_tags", True))
    st["speaker_tint"] = bool(p.get("speaker_tint", False))
    return st


def edit_state(app, pid, proj=None):
    """proj: a copy of the clip to describe instead (a look tried on it: look_clip)."""
    from .. import edit as edit_mod, project as projmod
    from ..captions import HOOK_STYLES, STYLE_NOTES
    from ..layout import CAPTION_POSITIONS, GAME_MODES, LAYOUTS, SPLITS, panel_aspect
    p = proj or app.projects.get(pid)
    if not p:
        return None
    lay = p["layout"]
    an = p.get("analysis") or {}
    tr = p.get("transcript") or {}
    words = tr.get("words") or []
    spk = tr.get("speakers") or {}
    ed = edit_mod.settings_of(p)
    segs = edit_mod.segments(p)
    lines = []
    for i, idxs in enumerate(projmod.transcript_lines(p) if words else []):
        ws = [words[k] for k in idxs]
        sid = ws[0].get("spk")
        lines.append({"i": i, "t": float(ws[0]["s"]), "e": float(ws[-1]["e"]), "spk": sid,
                      "name": (spk.get(sid) or {}).get("name", sid), "text": " ".join(w["w"] for w in ws)})
    ratio = float(lay.get("ratio", 0.4))
    st = p.get("status") or {}
    face_msg = {"found": "Face found" + (" inside a webcam overlay." if an.get("cam_rect") else "."),
                "missing": "No face found. Drag the yellow box onto the facecam.",
                "running": "Looking for the face…", "failed": "Face search failed - drag the box by hand."}.get(st.get("face"), "")
    if lay.get("face_manual"):
        face_msg = "Face box set by hand."
    from ..engines.registry import info as eng_info
    trim = p.get("trim") or [0, None]
    return {
        "id": pid, "name": p["name"], "source": str(p["source"]), "w": p["info"]["width"], "h": p["info"]["height"],
        "dur": float(p["info"]["duration"]), "trim": [float(trim[0] or 0), float(trim[1]) if trim[1] else None],
        "layout": {k: lay.get(k) for k in ("type", "game_mode", "face_box", "game_box", "face_index", "face_follow",
                                           "game_region", "face_manual", "game_manual")} | {
            "ratio": min(SPLITS, key=lambda k: abs(k - ratio)), "track": bool(lay.get("face_track")),
            "face_path": lay.get("face_track")},
        "aspect": {"face": panel_aspect(lay["type"], ratio, "face"),
                   "game": panel_aspect(lay["type"], ratio, "game") if lay.get("game_mode") != "fit_blur" else None},
        "cover": projmod.lay_avoid(p), "cover_on": bool(p.get("cover_old_captions", False)),
        "burned": bool(an.get("burned_captions")),
        "regions": [{"label": r["label"], "rect": r["rect"], "kind": r["kind"]} for r in an.get("regions") or []],
        "faces": len(an.get("faces") or []), "face_msg": face_msg, "chat": _chat_info(p),
        "style_id": p.get("style_id") or "bold_pop", "caption_pos": p.get("caption_pos", "split"),
        "style": _live_style(app, p),
        "captions_on": bool(p.get("captions_on", True)),
        "engine": (f"Made with {eng_info(tr.get('engine')).get('name', tr.get('engine', '?'))}" +
                   (f" · language: {tr.get('language')}" if tr.get("language") else "")) if words else "No captions yet.",
        "speakers": [{"id": k, "name": v.get("name", k), "color": v.get("color", "#FFFFFF"), "chat": bool(v.get("chat")),
                      "n": sum(1 for w in words if w.get("spk") == k)} for k, v in spk.items()],
        "chat_window": p.get("chat_window", True) is not False, "chat_theme": p.get("chat_theme") or "classic",
        "words": [{"s": round(float(w["s"]), 3), "e": round(float(w["e"]), 3), "w": w.get("w", ""), "spk": w.get("spk"),
                   "type": w.get("type", "word")} for w in words],
        "lines": lines, "segs": [[round(a, 3), round(b, 3)] for a, b in segs],
        "pieces": edit_mod.pieces(p), "removed": ed.get("removed") or [],
        "zoom": ed.get("zoom") or "", "progress": bool(ed.get("progress")),
        "channel": (p.get("twitch") or {}).get("channel") or "", "done": bool(p.get("edit_done")),
        "reel_len": edit_mod.duration(segs) / (float(ed.get("speed") or 1) or 1),
        "edit": {k: ed.get(k) for k in ("hook_text", "hook_style", "hook_dur", "tight", "cut_pauses", "pause", "cold_open",
                                        "speed")},
        "title": p.get("title") or "", "caption_text": p.get("caption_text") or "", "hashtags": p.get("hashtags") or "",
        "ai_note": AI_NOTES.get(pid, ""), "key": _key_info(app, p),
        "undo": len(app.edit.undo_stack) if app.edit.pid == pid else 0,
        "redo": len(app.edit.redo_stack) if app.edit.pid == pid else 0,
        "choices": {"layouts": LAYOUTS, "splits": {str(k): v for k, v in SPLITS.items()}, "game_modes": GAME_MODES,
                    "positions": CAPTION_POSITIONS, "hook_styles": HOOK_STYLES,
                    "styles": [{"id": x["id"], "name": x["name"], "note": STYLE_NOTES.get(x["id"], "")} for x in app.styles]},
    }


def look_clip(app, pid, vals):
    """A clip with a look's settings (as the Look page has them, saved or not) tried on it, in the editor's
    form: the Look page draws it live from the clip (ClipReel), so nothing is rendered."""
    import copy
    from .. import ab, sticky
    from .. import chat as chatmod
    p = app.projects.get(pid)
    if not p:
        return None
    if chatmod.scanned(p) is None:          # never looked for the stream chat: about a second, in the background
        scan_chat(app, pid)
    acc = {"platform": "youtube", "sticky": dict(_look_settings(vals), enabled=True)}
    q = ab.apply(copy.deepcopy(p), sticky.changes_for(acc, p))
    return edit_state(app, pid, q)


def _one_of(v, choices, what):
    if not isinstance(v, str) or v not in choices:
        raise ValueError(f"there's no {what} called {v}")
    return v


def _a_box(v, p):
    """A box drawn on the clip, kept inside the picture (one that isn't can't be made into a video)."""
    from ..layout import clamp_box
    if not v or len(v) != 4 or float(v[2]) < 1 or float(v[3]) < 1:
        raise ValueError("that box has no size")
    return clamp_box([float(x) for x in v], p["info"]["width"], p["info"]["height"])


def edit_set(app, pid, ch):
    """Apply changes from the editor, all of them or (when one can't be done) none."""
    import copy
    p = app.projects[pid]
    was = copy.deepcopy(p)
    try:
        analyse = _edit_set(app, p, ch)
    except Exception:
        p.clear()
        p.update(was)
        raise
    app.project_changed(pid)
    if analyse:
        app.analyse(pid)
    return edit_state(app, pid)


def _edit_set(app, p, ch):
    """The changes themselves, with the same side effects as the classic editor's controls.
    -> whether the face still has to be looked for."""
    from .. import project as projmod
    from ..captions import HOOK_STYLES
    from ..layout import CAPTION_POSITIONS, GAME_MODES, LAYOUTS, clamp_box
    lay = p["layout"]
    ed = p.setdefault("edit", {})
    analyse = False
    for k, v in ch.items():
        if k in ("type", "ratio", "game_mode"):
            lay["auto"] = False
            p["layout_locked"] = True
            if k == "type":
                _one_of(v, LAYOUTS, "layout")
                analyse = lay["type"] == "gameplay_only" and v != "gameplay_only" and not projmod.face_scanned(p)
                lay["type"] = v
            elif k == "ratio":
                lay["ratio"] = max(0.15, min(0.85, float(v)))
            else:
                _one_of(v, GAME_MODES, "way to show the game")
                if v != lay.get("game_mode"):
                    lay["region_mode_auto"] = False
                lay["game_mode"] = v
            projmod.refresh_boxes(p)
        elif k == "face_box":
            lay["face_box"] = _a_box(v, p)
            lay["face_manual"] = True
            lay["face_follow"] = False
        elif k == "game_box":
            lay["game_box"] = _a_box(v, p)
            lay["game_manual"] = True
        elif k == "cover_rect":
            p["cover_rect"] = _a_box(v, p)
        elif k == "chat_on":          # None = as the clip's look says
            lay["chat_on"] = None if v is None else bool(v)
        elif k == "chat_box":
            lay["chat_box"] = _a_box(v, p)
            lay["chat_manual"] = True
        elif k == "chat_place":       # [x, y, w] of its centre and width as shares of the reel, or None = automatic
            lay["chat_place"] = [round(min(1.0, max(0.0, float(x))), 4) for x in v[:3]] if v else None
        elif k == "chat_add":         # draw it by hand: start from what was found, else the usual spot on the left
            from .. import chat as chatmod
            sw, sh = p["info"]["width"], p["info"]["height"]
            box = chatmod.state(p)[0] or [sw * 0.01, sh * 0.3, sw * 0.24, sh * 0.42]
            lay["chat_box"] = clamp_box(box, sw, sh)
            lay["chat_manual"] = True
            lay["chat_on"] = True
        elif k == "game_region":
            lay["game_region"] = v
            lay["game_manual"] = False
            lay["region_mode_auto"] = True
            if lay["type"] in ("gameplay_only", "cam_only") and v is not None:
                lay["type"] = "split_top"
            projmod.refresh_boxes(p)
        elif k == "face_index":
            lay["face_index"] = int(v)
            lay["face_manual"] = False
            projmod.refresh_boxes(p)
        elif k == "face_follow":
            lay["face_follow"] = bool(v) and bool(lay.get("face_track"))
            if lay["face_follow"]:
                lay["face_manual"] = False
        elif k == "cover_old_captions":
            p["cover_old_captions"] = bool(v)
            projmod.refresh_boxes(p)
        elif k == "style_id":
            p[k] = _one_of(v, [x["id"] for x in app.styles], "caption style")
        elif k == "caption_pos":
            p[k] = _one_of(v, [*CAPTION_POSITIONS, "cover"], "caption spot")
        elif k == "captions_on":
            p[k] = bool(v)
        elif k == "trim":
            a, b = float(v[0] or 0), (float(v[1]) if v[1] else None)
            dur = float(p["info"]["duration"])
            a = max(0.0, min(a, dur - 0.5))
            if b is not None:
                b = min(dur, max(b, a + 0.5))
                if b >= dur - 0.02:
                    b = None
            p["trim"] = [round(a, 2), round(b, 2) if b else None]
        elif k == "hook_text":
            ed[k] = str(v or "").strip()
        elif k == "hook_style":
            ed[k] = _one_of(v, HOOK_STYLES, "title look")
        elif k in ("tight", "cut_pauses"):
            ed[k] = bool(v)
        elif k == "hook_dur":
            ed[k] = max(0.8, min(8.0, float(v)))
        elif k == "pause":
            ed[k] = max(0.4, min(3.0, float(v)))
        elif k == "speed":
            ed[k] = max(0.5, min(2.0, float(v)))
        elif k == "cold_open":
            if v:
                dur = float(p["info"]["duration"])
                a, b = max(0.0, float(v[0])), min(dur, float(v[1]))
                if b - a < 0.4:
                    raise ValueError("The bit that plays first has to be at least half a second, inside the clip.")
                v = [round(a, 3), round(b, 3)]
            ed[k] = v or None
        elif k in ("title", "caption_text"):
            p[k] = (v or "").strip()
        elif k == "hashtags":
            p[k] = (v or "").strip() or None
        elif k == "speaker":
            info = p["transcript"]["speakers"][v["id"]]
            if v.get("name", "").strip():
                info["name"] = v["name"].strip()
            if v.get("color"):
                info["color"] = v["color"].upper()
        elif k == "word":
            w = p["transcript"]["words"][int(v["i"])]
            if v.get("w", "").strip():
                w["w"] = v["w"].strip()
        elif k == "words_edit":
            _edit_words(p, v)
        elif k in ("zoom", "progress"):
            ed[k] = (v if v in ("", "punch", "push") else "") if k == "zoom" else bool(v)
        elif k in ("split", "delete_piece", "piece_edge", "restore_cuts", "done"):
            _edit_timeline(p, ed, k, v)
        else:
            raise ValueError(f"can't change {k} here")
    return analyse


def _spread(text, s, e, like):
    """One word's text, maybe with spaces in it, as words spread over s..e by their length (like edit_line)."""
    toks = text.split()
    if len(toks) <= 1:
        return [dict(like, w=toks[0] if toks else "", s=round(s, 3), e=round(e, 3))]
    total = sum(len(t) + 1 for t in toks)
    out, t = [], s
    for tok in toks:
        d = (e - s) * (len(tok) + 1) / total
        out.append(dict(like, w=tok, s=round(t, 3), e=round(t + d * 0.92, 3)))
        t += d
    out[-1]["e"] = round(e, 3)
    return out


def _edit_words(p, v):
    """Caption words fixed on the Edit timeline: {"op": "text" | "time" | "delete" | "join" | "add", ...}.
    Every op but "add" names the word by its place (i) and the start the page saw (s0), so a stale page can't
    change the wrong word. Words never overlap the words next to them."""
    from .. import project as projmod
    tr = p.setdefault("transcript", {})
    words = tr.setdefault("words", [])
    spk_map = tr.setdefault("speakers", {})
    dur = float(p["info"]["duration"])
    op = v.get("op")
    MIN = 0.05
    is_word = lambda w: w.get("type", "word") == "word"      # noqa: E731

    def nb(i, d):
        j = i + d
        while 0 <= j < len(words) and not is_word(words[j]):
            j += d
        return j if 0 <= j < len(words) else None

    def bounds(i):
        a, b = nb(i, -1), nb(i, 1)
        return (float(words[a]["e"]) if a is not None else 0.0), (float(words[b]["s"]) if b is not None else dur)

    if op == "add":
        s, e = float(v["s"]), float(v["e"])
        at = next((k for k, w in enumerate(words) if float(w["s"]) > s), len(words))
        lo = max((float(w["e"]) for w in words[:at] if is_word(w)), default=0.0)
        hi = min((float(w["s"]) for w in words[at:] if is_word(w)), default=dur)
        s, e = max(s, lo), min(e, hi)
        if e - s < MIN:
            raise ValueError("There's no room for a word there - pick a gap between words.")
        spk = v.get("spk")
        if not spk or spk not in spk_map:
            near = words[at - 1] if at else (words[0] if words else {})
            spk = near.get("spk") or next(iter(spk_map), "S1")
        if spk not in spk_map:
            spk_map[spk] = {"name": f"Speaker {len(spk_map) + 1}",
                            "color": projmod.SPEAKER_COLORS[len(spk_map) % len(projmod.SPEAKER_COLORS)]}
        text = str(v.get("w") or "").strip()
        if not text:
            raise ValueError("Type the word first.")
        words[at:at] = _spread(text, s, e, {"spk": spk, "type": "word"})
        return
    i = int(v["i"])
    if not 0 <= i < len(words) or not is_word(words[i]) or ("s0" in v and abs(float(words[i]["s"]) - float(v["s0"])) > 0.002):
        raise ValueError("The captions changed meanwhile - try again.")
    w = words[i]
    if op == "text":
        text = str(v.get("w") or "").strip()
        if not text:
            del words[i]
        else:
            words[i:i + 1] = _spread(text, float(w["s"]), float(w["e"]), w)
    elif op == "delete":
        del words[i]
    elif op == "time":
        lo, hi = bounds(i)
        s, e = max(lo, float(v["s"])), min(hi, float(v["e"]))
        if e - s < MIN:
            raise ValueError("That's too short for a word.")
        w["s"], w["e"] = round(s, 3), round(e, 3)
    elif op == "join":
        j = nb(i, 1)
        if j is None:
            raise ValueError("There's no word after this one.")
        w["w"] = (str(w.get("w", "")).strip() + str(words[j].get("w", "")).strip())
        w["e"] = words[j]["e"]
        del words[j]
    else:
        raise ValueError(f"can't do {op} to a word")


def _edit_timeline(p, ed, k, v):
    """Pieces of the timeline: split / delete / trim."""
    from .. import edit as edit_mod
    if k == "split":
        t = round(float(v), 3)
        sp = [x for x in (ed.get("splits") or []) if abs(float(x) - t) > 0.05]
        ed["splits"] = sorted(sp + [t])
    elif k == "delete_piece":
        a, b = float(v[0]), float(v[1])
        pcs = edit_mod.pieces(p)
        if sum(1 for x in pcs if x["e"] - x["s"] > 0.05) <= 1:
            raise ValueError("That's the only piece left.")
        co = ed.get("cold_open")
        if co and any(x["cold"] and abs(x["s"] - a) < 1e-3 and abs(x["e"] - b) < 1e-3 for x in pcs):
            ed["cold_open"] = None          # deleting the 'plays first' piece just turns it off
        else:
            ed["removed"] = [list(r) for r in edit_mod.merge(edit_mod._ranges(ed.get("removed")) + [(a, b)])]
            ed["splits"] = [x for x in (ed.get("splits") or []) if not a - 0.05 <= float(x) <= b + 0.05]
    elif k == "piece_edge":        # {"s", "e" of the piece, "side": "s"|"e", "to": new time}
        a, b, to = float(v["s"]), float(v["e"]), float(v["to"])
        rem = edit_mod._ranges(ed.get("removed"))
        trim = p.get("trim") or [0, None]
        dur = float(p["info"]["duration"])
        if v["side"] == "s":
            to = max(0.0, min(to, b - 0.2))
            if to > a:
                rem = edit_mod.merge(rem + [(a, to)])
            else:
                rem = edit_mod.subtract(rem, [(to, a)]) if rem else rem
                if to < float(trim[0] or 0):
                    p["trim"] = [round(to, 2), trim[1]]
        else:
            to = min(dur, max(to, a + 0.2))
            if to < b:
                rem = edit_mod.merge(rem + [(to, b)])
            else:
                rem = edit_mod.subtract(rem, [(b, to)]) if rem else rem
                if trim[1] and to > float(trim[1]):
                    p["trim"] = [trim[0], None if to >= dur - 0.02 else round(to, 2)]
        ed["removed"] = [[round(x, 3), round(y, 3)] for x, y in rem]
    elif k == "restore_cuts":
        ed["removed"], ed["splits"] = [], []
    elif k == "done":
        p["edit_done"] = bool(v)


# what "Apply to the next clips" copies
APPLY_PARTS = {
    "layout": "Layout and crop boxes",
    "look": "Caption style and position",
    "timing": "Timing (tight start, cut silences, speed)",
    "chat": "Chat (on / off, where it goes and how big)",
}


def apply_next(app, pid, n, parts, boxes=True):
    """Copy this clip's layout / chat / look / timing settings onto the next n clips in the list."""
    import copy
    from .. import project as projmod
    rows = sorted(app.projects.values(), key=lambda p: -(p.get("added") or ((p.get("origin") or {}).get("time") or 0)))
    ids = [p["id"] for p in rows]
    if pid not in ids:
        return 0
    src = app.projects[pid]
    sed = src.get("edit") or {}
    done = 0
    for oid in ids[ids.index(pid) + 1: ids.index(pid) + 1 + max(0, int(n))]:
        p = app.projects[oid]
        ed = p.setdefault("edit", {})
        same = (p["info"].get("width"), p["info"].get("height")) == (src["info"].get("width"), src["info"].get("height"))
        if "layout" in parts:
            lay, sl = p["layout"], src["layout"]
            for key in ("type", "ratio", "game_mode"):
                lay[key] = sl.get(key, lay.get(key))
            lay["auto"] = False
            p["layout_locked"] = True
            if boxes and same:      # same stream layout: the facecam and game are in the same places
                lay["face_manual"] = bool(sl.get("face_manual"))
                lay["game_manual"] = bool(sl.get("game_manual"))
                lay["face_follow"] = bool(sl.get("face_follow")) and bool(lay.get("face_track"))
            projmod.refresh_boxes(p)
            if boxes and same:      # (after the refresh, which reshapes boxes: these are to be exactly as drawn)
                for key in ("face_box", "game_box"):
                    if sl.get(key):
                        lay[key] = list(sl[key])
        if "chat" in parts:      # on / off (or automatic), its place, and a box drawn by hand on a same-size clip
            lay, sl = p["layout"], src["layout"]
            lay["chat_on"] = sl.get("chat_on")
            lay["chat_place"] = list(sl["chat_place"]) if sl.get("chat_place") else None
            if boxes and same and sl.get("chat_manual") and sl.get("chat_box"):
                lay["chat_box"] = list(sl["chat_box"])
                lay["chat_manual"] = True
        if "look" in parts:
            for key in ("style_id", "caption_pos", "captions_on", "style_overrides", "sound_tags", "speaker_tint",
                        "chat_window", "chat_theme", "stream_chat"):
                if key in src:
                    p[key] = copy.deepcopy(src[key])
            for key in ("hook_style", "zoom", "progress"):
                if key in sed:
                    ed[key] = sed[key]
        if "timing" in parts:
            for key in ("tight", "cut_pauses", "pause", "speed"):
                if key in sed:
                    ed[key] = sed[key]
        app.project_changed(oid)
        done += 1
    return done


AI_NOTES = {}


def _write_text(app, pid, bridge):
    from .. import ai_text
    p = app.projects[pid]
    AI_NOTES[pid] = "Writing…"
    was = {k: p.get(k) or "" for k in ("title", "caption_text", "hashtags")}
    style = app.settings.get("post_style") or ai_text.DEFAULT_PRESET
    custom = app.settings.get("post_prompt") or ""

    def work():
        res, who = ai_text.write(p, style, custom)

        def done():
            if pid not in app.projects:
                AI_NOTES.pop(pid, None)
                return
            AI_NOTES[pid] = (f"Written by {who} - change anything you like." if who else
                             "The AI didn't answer, so this is a simple suggestion from the clip.")
            p["ai_text_done"] = True
            new = {"title": res.get("title", ""), "caption_text": res.get("caption", ""), "hashtags": res.get("hashtags", "")}
            edit_set(app, pid, {k: v for k, v in new.items() if (p.get(k) or "") == was[k]})    # not over what you typed since
            bridge.bump()
        app.jobs.call(done)

    threading.Thread(target=work, daemon=True).start()


def edit_line(app, pid, i, text=None, spk=None):
    from .. import project as projmod
    p = app.projects[pid]
    lines = projmod.transcript_lines(p)
    idxs = lines[int(i)]
    words = p["transcript"]["words"]
    if spk == "new":
        sp = p["transcript"]["speakers"]
        n = 1
        while f"S{n}" in sp:
            n += 1
        spk = f"S{n}"
        sp[spk] = {"name": f"Speaker {n}", "color": "#FFFFFF"}
    cur = " ".join(words[k]["w"] for k in idxs)
    projmod.edit_line(p, idxs, cur if text is None else text, **({"new_spk": spk} if spk else {}))
    app.project_changed(pid)
    return edit_state(app, pid)


# ---------------------------------------------------------------------------- Chat TTS
TTS_LOG = []          # [{n, kind, text, voice, name}]
TTS_N = [0]


def hook_tts(app, bridge):
    """Copy Chat TTS's log into a list the page can read (the classic log keeps working too)."""
    t = getattr(app, "tts", None)
    if not t or getattr(t, "_web_hooked", False):
        return
    t._web_hooked = True
    o_log, o_chat = t.log, t.log_chat

    def add(**kw):
        TTS_N[0] += 1
        TTS_LOG.append(dict(kw, n=TTS_N[0], at=time.time()))
        del TTS_LOG[:-400]
        # no bridge.bump() here: the Chat TTS page asks for its log by itself, and waking every other page on
        # each chat message made them all redraw (every few seconds while streaming)

    def log(text, tag=None):
        o_log(text, tag)
        add(kind=tag or "sys", text=text)

    def log_chat(display, voice_key, text, left=""):
        o_chat(display, voice_key, text, left=left)
        add(kind="chat", text=text, voice=str(voice_key), name=display, left=left)

    t.log, t.log_chat = log, log_chat


_PACK_ROWS = {"key": None, "at": 0.0, "rows": []}


def _pack_rows(t):
    """The Voices list. The page asks every 0.8 s, and checking each voice's files is the slow part, so the rows
    are kept until the list, a download or the loaded voices change (or 15 s pass: something downloaded elsewhere)."""
    try:
        key = (repr(list(t.data["pack"].items())), t.s.get("default_voice"), t.s.get("backup_voice"),
               tuple(sorted(t.downloading)), id(t.library), tuple(sorted(t.sources_loaded)))
    except Exception:
        key = None
    now = time.time()
    if key is not None and key == _PACK_ROWS["key"] and now - _PACK_ROWS["at"] < 15:
        return [dict(r, notes=list(r["notes"]), only=list(r["only"])) for r in _PACK_ROWS["rows"]]
    rows = _pack_rows_now(t)
    _PACK_ROWS.update(key=key, at=now, rows=rows)
    return [dict(r, notes=list(r["notes"]), only=list(r["only"])) for r in rows]


def _pack_rows_now(t):
    import re as _re
    from ..tts.chat_tts import voice_kind
    rows = []
    for num, name in enumerate(t.data["pack"], 1):
        e = t.data["pack"][name]
        notes = []
        if e.get("only"):
            notes.append("only " + ", ".join(e["only"]))
        if not t.voice_available(e["voice"]):
            notes.append("not available")
        elif t.dl_key(e["voice"]) and not t.is_ready(t.dl_key(e["voice"])):
            notes.append("downloading…" if t.dl_key(e["voice"]) in t.downloading else "downloads on first use")
        rate, pitch = int(e.get("rate", 0)), int(e.get("pitch", 0))
        if rate:
            notes.append(f"{'faster' if rate > 0 else 'slower'} ({rate:+d}%)")
        if pitch:
            notes.append(f"{'higher' if pitch > 0 else 'lower'} ({pitch:+d}Hz)")
        label = t.describe_voice(e["voice"])
        if "speaker" in e:
            label = _re.sub(r"\s*\(\d+ people\)", "", label) + f"  ·  person {int(e['speaker']) + 1}"
        rows.append({"num": num, "name": name, "label": label, "kind": voice_kind(e["voice"]), "notes": notes,
                     "gain": int(e.get("gain", 100) or 100), "who": e.get("who") or "everyone",
                     "only": list(e.get("only") or []),
                     "disabled": bool(e.get("disabled")), "default": name == t.s["default_voice"],
                     "backup": name == t.s.get("backup_voice")})
    return rows


def tts_state(app, since=0):
    t = app.tts
    if not t:
        return {"none": True}
    d = t.data
    viewers = []
    vi_all = d.get("viewer_info") or {}
    own = {u for u, v in vi_all.items() if set(v) & {"volume", "muted_until", "history"}}
    now = time.time()
    for user in sorted(set(d["users"]) | set(d["locked"]) | set(d["muted"]) | set(d["spotlight"]) |
                       set(d.get("trusted") or []) | own):
        key = d["users"].get(user)
        vi = vi_all.get(user) or {}
        st = []
        if user in d["spotlight"]:
            st.append("spotlight")
        if user in d["muted"]:
            st.append("muted")
        if t.is_locked(user):
            st.append("locked")
        until = float(vi.get("muted_until") or 0)
        short = ""
        if until == -1:
            short = "for this stream"
        elif until > now:
            mins = int((until - now) / 60) + 1
            short = f"{mins} min left" if mins < 60 else f"{mins // 60} h {mins % 60:02d} min left"
        viewers.append({"user": user, "display": vi.get("display") or user, "voice": key if key in d["pack"] else "",
                        "status": st, "short_mute": short, "volume": int(100 if vi.get("volume") is None else vi["volume"]),
                        "badges": vi.get("badges") or [] if t.s.get("show_badges", True) else [],
                        "trusted": user in (d.get("trusted") or []),
                        "exclusive": bool(key and t.owners(key) and user in t.owners(key)),
                        "seen": _ago(vi.get("seen")) if vi.get("seen") else "",
                        "history": [{"when": _ago(h[0]), "voice": h[1], "by": h[2] if len(h) > 2 else ""}
                                    for h in reversed(vi.get("history") or [])][:8]})
    return {
        "connected": bool(t.chat), "status": t.status_var.get(), "channel": t.channel_var.get(),
        "paused": bool(t.paused_var.get()), "queue": t.queue_var.get(), "now": t.now_var.get(),
        "volume": int(t.s.get("volume", 100)), "hotkeys": t.hotkey_var.get(),
        "spotlight": t.spot_var.get() if t.spot_frame.winfo_ismapped() else "",
        "download": t.dl_text_var.get() if t.dl_frame.winfo_ismapped() else "", "dl_pct": float(t.dl_bar["value"] or 0),
        "collect": bool(app.settings.get("collect_stream_clips", True)),
        "pack": _pack_rows(t), "viewers": viewers, "default": t.s["default_voice"],
        "trusted": list(d.get("trusted") or []), "show_badges": bool(t.s.get("show_badges", True)),
        "preview_text": t.s.get("preview_text", ""),
        "log": [x for x in TTS_LOG if x["n"] > since], "log_n": TTS_N[0],
    }


def _clean_user(u):
    import re as _re
    u = (u or "").strip().lstrip("@").lower()
    if not _re.fullmatch(r"[a-z0-9_]{1,25}", u):
        raise ValueError("That doesn't look like a Twitch username")
    return u


def _viewer_action(t, name, a):
    """Viewers page: short mutes, volume, trust, lock, exclusive voices, forget; import/export; test alerts."""
    import json as _json
    d = t.data
    if name == "tts.test_event":
        kind = a.get("kind", "sub")
        ev = {"sub": {"kind": "sub", "name": "TestViewer", "message": "love the stream"},
              "gift": {"kind": "giftbomb", "login": "testviewer", "name": "TestViewer", "count": "5"},
              "bits": {"kind": "bits", "name": "TestViewer", "bits": 500, "message": "here you go"},
              "dono": {"kind": "dono", "name": "TestViewer", "amount": "$5.00", "message": "keep it up"}}[kind]
        setting = t.EV_SETTING[ev["kind"]]
        was, was_min = t.s.get(setting), t.s.get("ev_bits_min")
        t.s[setting], t.s["ev_bits_min"] = True, 0      # always play the test, even if it's switched off
        try:
            t.handle_event(ev)
        finally:
            t.s[setting], t.s["ev_bits_min"] = was, was_min
        return None
    if name == "tts.viewers_export":
        users = sorted(set(d["users"]) | set(d["locked"]) | set(d["muted"]) | set(d.get("trusted") or []))
        out = {"chat_tts_viewers": 1, "voices": {u: d["users"][u] for u in users if u in d["users"]},
               "locked": list(d["locked"]), "muted": list(d["muted"]), "trusted": list(d.get("trusted") or []),
               "volume": {u: v["volume"] for u, v in (d.get("viewer_info") or {}).items() if v.get("volume", 100) != 100}}
        return {"text": _json.dumps(out, indent=1), "count": len(out["voices"])}
    if name == "tts.viewers_import":
        try:
            data = _json.loads(a.get("text") or "")
        except ValueError:
            raise ValueError("That isn't a viewers' voices export - copy it again with Copy")
        if not isinstance(data, dict) or "voices" not in data:
            raise ValueError("That isn't a viewers' voices export")
        try:               # all of it read before anything here is changed
            every = {str(u).lower(): str(v) for u, v in (data["voices"] or {}).items()}
            flags = {k: {str(u).lower() for u in list(data.get(k) or [])} for k in ("locked", "muted", "trusted")}
            volume = {str(u).lower(): max(0, min(200, int(v))) for u, v in (data.get("volume") or {}).items()}
        except (AttributeError, TypeError, ValueError):
            raise ValueError("That isn't a viewers' voices export")
        voices = {u: v for u, v in every.items() if v in d["pack"]}
        missing = sorted({v for v in every.values() if v not in d["pack"]})
        if a.get("mode") == "replace":
            d["users"] = {}
            for k in ("locked", "muted", "trusted"):
                d[k] = []
        d["users"].update(voices)
        for k in ("locked", "muted", "trusted"):
            d[k] = sorted(set(d.get(k) or []) | flags[k])
        for u, v in volume.items():
            t.vinfo(u)["volume"] = v
        t.save()
        t.refresh_viewers()
        return {"added": len(voices), "missing": missing}
    user = _clean_user(a.get("user"))
    vi = t.vinfo(user)
    if name == "tts.v.mute":                 # mins: 10, 60 ... ; -1 = for this stream; 0 = unmute
        mins = int(a.get("mins") or 0)
        if mins == 0:
            vi.pop("muted_until", None)
            if user in d["muted"]:
                t.set_flag("muted", user, False)
        else:
            vi["muted_until"] = -1 if mins < 0 else time.time() + mins * 60
            t.log(f"🔇 {user} is muted " + ("for this stream" if mins < 0 else
                                           f"for {mins} min" if mins < 60 else f"for {mins // 60} h"), "sys")
    elif name == "tts.v.volume":
        v = max(0, min(200, int(100 if a.get("v") is None else a["v"])))
        if v == 100:
            vi.pop("volume", None)
        else:
            vi["volume"] = v
    elif name == "tts.v.trust":
        tr = set(d.get("trusted") or [])
        tr.add(user) if a.get("on") else tr.discard(user)
        d["trusted"] = sorted(tr)
    elif name == "tts.v.lock":
        t.set_flag("locked", user, bool(a.get("on")))
    elif name == "tts.v.exclusive":
        voice = a.get("voice")
        if voice not in d["pack"]:
            raise ValueError("Pick a voice")
        if voice in (t.s["default_voice"], t.s.get("backup_voice")):
            raise ValueError("The default and backup voices are for everyone")
        owners = set(t.owners(voice)) if a.get("share") else set()
        t.set_owners(voice, sorted(owners | {user}))
        d["users"][user] = voice
        t.note_voice(user, voice, "you")
    elif name == "tts.v.add":
        voice = a.get("voice") or ""
        if voice:
            if voice not in d["pack"]:
                raise ValueError("No voice called that")
            d["users"][user] = voice
            t.note_voice(user, voice, "you")
        else:
            vi.setdefault("volume", 100)
    elif name == "tts.v.reset":
        d["users"].pop(user, None)
    elif name == "tts.v.forget":
        d["users"].pop(user, None)
        for k in ("locked", "muted", "spotlight", "trusted"):
            if user in (d.get(k) or []):
                d[k].remove(user)
        (d.get("viewer_info") or {}).pop(user, None)
    else:
        raise ValueError(f"unknown action {name}")
    t.save()
    t.refresh_viewers()
    return None


def tts_action(app, name, a):
    t = app.tts
    if name == "tts.connect":
        if not t.chat and a.get("channel"):
            t.channel_var.set(a["channel"])
        t.toggle_connect()
    elif name == "tts.pause":
        t.toggle_pause()
    elif name == "tts.skip":
        t.skip()
    elif name == "tts.clear":
        t.clear_queue()
    elif name == "tts.volume":
        t.volume_var.set(int(a["v"]))
        t.on_volume()
    elif name == "tts.test":
        t.test_user_var.set(a.get("user") or "testviewer")
        t.test_msg_var.set(a.get("text") or "")
        t.send_test()
    elif name == "tts.preview":
        e = t.data["pack"].get(a["name"])
        if e:
            t.preview(e, a.get("text") or None)
    elif name == "tts.default":
        t.pack_tree.selection_set(a["name"])
        t.make_default()
        t.refresh_pack()
    elif name == "tts.disable":
        t.pack_tree.selection_set(a["name"])
        t.toggle_disabled()
    elif name == "tts.viewer":
        user, key = a["user"], a.get("voice") or ""
        if key and key not in t.data["pack"]:
            raise ValueError("No voice called that")
        if key:
            t.data["users"][user] = key
            t.note_voice(user, key, "you")
        else:
            t.data["users"].pop(user, None)
        t.save()
        t.refresh_viewers()
    elif name == "tts.flag":
        t.set_flag(a["flag"], a["user"], bool(a["on"]))
        t.refresh_viewers()
    elif name.startswith("tts.v.") or name in ("tts.viewers_export", "tts.viewers_import", "tts.test_event"):
        res = _viewer_action(t, name, a)
        if res is not None:
            return res
    elif name == "tts.spotlight_off":
        t.spotlight_off()
    elif name == "tts.collect":
        app.settings.set("collect_stream_clips", bool(a["on"]))
        try:
            t.collect_var.set(bool(a["on"]))
        except Exception:
            pass
    elif name == "tts.review":
        app.stream_watch.collect_now(t.channel_var.get().strip() or t.s.get("channel"))
    elif name in ("tts.library", "tts.hotkeys", "tts.swaps", "tts.custom", "tts.bench"):
        return {"modal": name.split(".")[1]}     # opened in the window by the page, never a separate window
    elif name == "tts.classic":
        _classic(app, "tts")
        try:
            tabs = t.notebook.tabs()
            t.notebook.select(tabs[int(a.get("tab", 0))])
        except Exception:
            pass
    else:
        raise ValueError(f"unknown action {name}")
    return tts_state(app, int(a.get("since", 0)))

# ---------------------------------------------------------------------------- Upload
def _ab_checks(app, v):
    """Each posted version's checks, one line per channel: "TikTok - Alt: all 3 checks passed"."""
    out = []
    for x in v.get("posts") or []:
        ref = x.get("clip_ref")
        cp = (app.projects.get(ref[0]) or {}).get("posts") or [] if ref else []
        e = cp[int(ref[1])] if ref and int(ref[1]) < len(cp) else {}
        if e.get("check"):
            bad = any(c.get("ok") is False for c in e.get("checks") or [])
            out.append({"where": x.get("label") or "", "line": e["check"], "bad": bad})
    return out


def upload_state(app):
    from .. import ab, presets, sticky
    from ..upload import browser as ub
    from ..ui.tab_home import GAPS
    s, at = app.settings, app.accounts_tab
    ticked = set(at.ticked_ids())
    items = presets.load()
    accs = []
    for a in app.accounts:
        accs.append({"id": a["id"], "label": a["label"], "platform": a["platform"],
                     "site": ub.PLATFORMS[a["platform"]]["name"], "signed_in": bool(a.get("signed_in")),
                     "last": a.get("last_post") or "", "preset": a.get("preset") or "",
                     "summary": sticky.summary(a, app.styles), "ticked": a["id"] in ticked})
    tests = []
    for t in app.ab_tab.tests:
        key, nxt = ab.next_step(t)
        win, verdict = ab.verdict(t)
        tests.append({"id": t["id"], "name": t["name"], "clip": t.get("clip", ""), "next": nxt, "key": key,
                      "verdict": verdict, "winner": t.get("winner") or "", "created": t.get("created"),
                      "variants": [{"id": v["id"], "label": v["label"], "what": ab.describe(v.get("changes") or {}, app.styles),
                                    "output": v.get("output") or "", "views": (v.get("metrics") or {}).get("views"),
                                    "metrics": v.get("metrics") or {}, "auto": bool(v.get("metrics_auto")),
                                    "checks": _ab_checks(app, v)}
                                   for v in t["variants"]]})
    tests.sort(key=lambda t: -(t["created"] or 0))
    return {"accounts": accs, "looks": [{"letter": p["letter"], "label": presets.label(p)} for p in items],
            "default": s.get("default_preset") or "", "gaps": [n for n, _ in GAPS],
            "gap": next((n for n, g in GAPS if g == int(s.get("home_gap") or 0)), GAPS[0][0]),
            "visibility": s.get("yt_visibility", "public"), "browser": s.get("browser", "auto"),
            "review": bool(s.get("home_review") or s.get("review_before_post")),
            "caption": s.get("default_caption", ""), "hashtags": s.get("default_hashtags", ""), "tests": tests,
            "platforms": {k: v["name"] for k, v in ub.PLATFORMS.items()}, "stats": _upload_stats(app)}


def _upload_stats(app):
    try:
        from . import stats_web
        return stats_web.upload_info(app)
    except Exception as e:
        log.info("upload stats: %s", e)
        return None


def front_owner(app):
    """What a Windows file box belongs to, so it opens in front. Chimpanzee's window is another program, so a box owned by
    the hidden classic window opened behind it (it looked like nothing happened). A see-through always-on-top owner fixes it."""
    import tkinter as tk
    owner = tk.Toplevel(app.root)
    try:
        owner.overrideredirect(True)
        owner.attributes("-alpha", 0.0)
        sw, sh = owner.winfo_screenwidth(), owner.winfo_screenheight()
        owner.geometry(f"1x1+{sw // 2 - 300}+{sh // 2 - 220}")   # the box opens near its owner: about the middle
        owner.attributes("-topmost", True)
        owner.deiconify()
        owner.lift()
        owner.focus_force()
        owner.update_idletasks()
    except Exception:
        pass
    return owner


def ask_save(app, title, name, ext, start_dir=""):
    """The Windows "Save as" box, in front of the window."""
    from tkinter import filedialog
    owner = front_owner(app)
    if not start_dir or not os.path.isdir(start_dir):
        home = os.path.expanduser("~")
        start_dir = next((d for d in (os.path.join(home, "Documents"), os.path.join(home, "Desktop"), home)
                          if os.path.isdir(d)), home)
    try:
        return filedialog.asksaveasfilename(parent=owner, title=title, initialfile=name, initialdir=start_dir,
                                            defaultextension=ext,
                                            filetypes=[(ext.upper().strip(".") + " file", "*" + ext), ("All files", "*.*")]) or ""
    finally:
        owner.destroy()


def popup(app, fn):
    """Open a classic dialog on its own (without the classic main window) and bring it to the front."""
    if getattr(app, "_tk_theme_stale", False):     # the theme changed since: style the dialog to match
        app.retheme(full=True)
    before = set(app.root.winfo_children())
    r = fn()
    for w in app.root.winfo_children():
        if w not in before and w.winfo_class() == "Toplevel":
            try:
                w.deiconify()
                w.lift()
                w.attributes("-topmost", True)
                w.after(400, lambda w=w: w.winfo_exists() and w.attributes("-topmost", False))
                w.focus_force()
            except Exception:
                pass
    return r


def _account(app, aid):
    a = next((x for x in app.accounts if x["id"] == aid), None)
    if not a:
        raise ValueError("That account is gone")
    app.accounts_tab.tree.selection_set(aid)
    return a


# ---------------------------------------------------------------------------- actions (on the Tk thread)
def _classic(app, tab=None):
    """Old entry point: show the page for it in the new window (the classic window stays hidden)."""
    if getattr(app, "web", None):
        if tab:
            app.show_tab(tab)
        return True
    root = app.root
    root.deiconify()
    root.lift()
    try:
        root.attributes("-topmost", True)
        root.after(300, lambda: root.attributes("-topmost", False))
    except Exception:
        pass
    if tab:
        app.show_tab(tab)
    root.focus_force()
    return True


def _check_update(s):
    from .. import updates
    try:
        info = updates.latest()
    except Exception as e:
        log.info("update check: %s", e)
        return None
    new = updates.newer(info)

    def put():
        c = s.app.corner
        c.checked = True
        c.info = info if new else None
    s.bridge.call(put)
    return {"version": info["version"] if new else "", "current": VERSION}


def do_action(app, name, a, s_bridge=None):
    pid = a.get("pid")
    p = app.projects.get(pid) if pid else None
    h = app.home
    if name == "ui.error":           # a script error in the window: into the log, so it can be fixed
        log.error("window script error: %s\n%s", str(a.get("msg", ""))[:500], str(a.get("stack", ""))[:3000])
        return True
    if name == "classic":
        return _classic(app, a.get("tab"))
    if name == "home.set":
        for k, v in (a.get("values") or {}).items():
            var = {"channel": h.channel, "range": h.range, "source": h.source, "best": h.best, "me": h.me,
                   "only_me": h.only_me, "limit": h.limit, "min_views": h.min_views, "top": h.top,
                   "and_post": h.and_post, "clipper": h.clipper}.get(k)
            if var is not None:
                var.set(v)
        if "best" in (a.get("values") or {}):
            h._best_changed()
        if "source" in (a.get("values") or {}):
            h._source_changed()
        if "range" in (a.get("values") or {}):
            app.settings.set("import_hours", h.hours())
        if "channel" in (a.get("values") or {}):
            h._tidy_channel()
        if "auto" in (a.get("values") or {}):
            h.auto.set(a["values"]["auto"])
            h._auto_changed()
        if "then_review" in (a.get("values") or {}):
            app.settings.set("home_then_review", bool(a["values"]["then_review"]))
        return home_state(app)
    if name == "home.link":
        app.open_link(a.get("link", ""))
        return True
    if name == "home.files":
        popup(app, app.add_clips_dialog)
        return True
    if name == "home.get":
        h.start(bool(h.and_post.get()))
        return True
    if name == "home.new_session":
        import time as _t
        app.settings.set("session_start", _t.time())
        return True
    if name == "home.stop":
        h.stop()
        return True
    if name == "home.look":
        app.web.bridge.nav("clips", "home", modal="finder")
        return True
    if name == "home.stream_clips":
        app.stream_watch.collect_now(h.channel.get().strip() or None)
        return True
    if name == "streams.review":
        from . import review
        review.vod_open(app, a["vod"], 10)
        s_bridge.nav("clips", "review", mode="vod", vid=a["vod"]["id"], tab=a.get("tab", "best"))
        return True
    if name == "streams.find":
        opts = {"source": "vods", "channel": a["vod"]["channel"], "hours": 24 * 60, "limit": int(a.get("n", 5)),
                "min_views": 0, "top": int(a.get("n", 5)), "which": "", "accounts": [], "gap": 0,
                "review": bool(h.review.get()), "vod": a["vod"], "length": a.get("length") or "short",
                "topic": (a.get("topic") or "").strip()[:120]}
        app.start_import(opts)
        return True
    if name == "clip.edit" and p:
        app.edit.load(pid)
        app.settings.set("last_edit", pid)
        return True
    if name == "clip.render" and p:
        app.render(pid)
        return True
    if name == "clip.captions" and p:
        app.transcribe(pid, then_render=True)
        return True
    if name in ("posts.retry", "posts.cancel", "posts.is_up") and p:
        i = None if a.get("i") is None else int(a["i"])
        if name == "posts.retry":
            app.retry_posts(pid, i, unsure=bool(a.get("unsure")) and i is not None)
        elif name == "posts.cancel":
            app.cancel_scheduled(pid, i)
        elif i is not None:
            app.post_is_up(pid, i)
        return project_row(app, p)["posts"]
    if name == "clip.remove":
        ids = [x for x in (a.get("pids") or [pid]) if x in app.projects]
        app.remove_clips(ids)
        app.clips.refresh()
        return True
    if name == "clip.folder" and p:
        from ..util import show_in_folder
        show_in_folder(p.get("output") or p.get("source"))
        return True
    if name == "clip.open_source" and p:
        from ..util import open_path
        if not Path(str(p.get("source") or "")).is_file():
            raise ValueError("The clip's video file isn't there any more")
        open_path(p["source"])
        return True
    if name == "clip.source_folder" and p:
        from ..util import show_in_folder
        show_in_folder(p.get("source"))
        return True
    if name == "clip.post" and p:
        app.clips.tree.selection_set(pid)
        popup(app, app.clips.post_selected)
        return True
    if name == "clip.compare" and p:
        popup(app, lambda: app.compare_window(a.get("mode", "looks"), pid))
        return True
    if name == "jobs.cancel":
        for j in app.jobs.active():
            if j.id == a.get("id"):
                app.jobs.cancel(j)
        return True
    if name == "jobs.cancel_lane":
        for j in app.jobs.active(lane=a.get("lane")):
            app.jobs.cancel(j)
        return True
    if name == "look.save":
        from .. import presets
        items = presets.load()
        for x in items:
            if x["letter"] == a["letter"]:
                x["settings"] = dict(x.get("settings") or {}, **_look_settings(a["values"]))
                x["edited"] = True
        presets.save(items)
        app.accounts_tab.refresh()
        app.look.refresh()
        return looks_state(app)
    if name == "look.new":
        from .. import presets
        items = presets.load()
        newp = presets.new(items, (a.get("name") or "My look").strip()[:40], settings=_look_settings(a["values"]))
        items = presets.load()
        for x in items:
            if x["letter"] == newp["letter"]:
                x["why"] = "Your own look."
                x["edited"] = True
        presets.save(items)
        app.look.refresh()
        return dict(looks_state(app), picked=newp["letter"])
    if name == "look.default":
        app.settings.set("default_preset", a["letter"])
        app.accounts_tab.refresh()
        app.look.refresh()
        return looks_state(app)
    if name == "look.rename":
        from .. import presets
        items = presets.load()
        for x in items:
            if x["letter"] == a["letter"]:
                x["name"] = a["name"].strip()[:40]
        presets.save(items)
        app.look.refresh()
        return looks_state(app)
    if name == "look.remove":
        from .. import presets
        items = presets.remove(a["letter"])
        if app.settings.get("default_preset") == a["letter"]:
            app.settings.set("default_preset", items[0]["letter"] if items else "")
        app.look.refresh()
        return looks_state(app)
    if name == "settings.set":
        k, v = a["key"], a["value"]
        if k not in SETTINGS_KEYS:
            raise ValueError("not a setting the new window can change")
        app.settings.set(k, v)
        if k == "theme":
            app.retheme()
        if k == "auto_pipeline":
            app.clips.auto_var.set(bool(v))
        return settings_state(app)
    if name == "settings.key":
        keys = dict(app.settings.get("api_keys") or {})
        keys[a["name"]] = (a.get("value") or "").strip()
        app.settings.set("api_keys", keys)
        return settings_state(app)
    if name == "app.update_info":
        info = app.corner.info or {}
        raw = info.get("notes", "")
        if "**New in this version**" in raw:
            raw = raw.split("**New in this version**", 1)[1]
        notes = "\n".join(ln.replace("**", "") for ln in raw.splitlines() if ln.strip())[:1500]
        return {"version": info.get("version"), "notes": notes, "installed": __import__(
            "reelstudio.updates", fromlist=["x"]).installed()}
    if name == "app.update_now":
        app.corner.update()
        return True
    if name == "app.update_skip":
        if a.get("off"):
            app.settings.set("update_check", False)
        else:
            app.settings.set("update_skip", (app.corner.info or {}).get("version"))
        app.corner.upd.pack_forget() if hasattr(app.corner.upd, "pack_forget") else None
        app.corner.info = None
        return True
    if name == "app.check_update":
        app.corner.check(quiet=False)
        return True
    if name == "open.url":
        from ..util import open_path
        url = a.get("url", "")
        if not url.startswith("https://"):
            raise ValueError("only web links")
        open_path(url)
        return True
    if name == "app.update":
        app.web.bridge.nav("settings", "settings.general", modal="update")
        return True
    if name == "app.github":
        from ..util import open_path
        open_path("https://github.com/7coran/chimpanzee")
        return True
    if name == "app.folder":
        from ..util import open_path
        open_path(app.settings.get(a.get("which", "output_dir")) or paths.CONFIG_DIR)
        return True
    if name == "app.speech_test":
        app.web.bridge.nav("tests", None)
        return True
    if name == "app.install_engines":
        app.install_all_engines()
        return True
    if name == "app.backup":
        return app.backup_settings() or False
    if name == "app.restore":
        return app.restore_settings() or False
    # ---- edit
    if name == "edit.open" and p:
        if app.edit.pid != pid:
            app.edit.load(pid)
        app.settings.set("last_edit", pid)
        scan_chat(app, pid)
        return edit_state(app, pid)
    if name == "edit.set" and p:
        if app.edit.pid != pid:
            app.edit.load(pid)
        return edit_set(app, pid, a.get("changes") or {})
    if name == "edit.line" and p:
        return edit_line(app, pid, a["i"], a.get("text"), a.get("spk"))
    if name in ("edit.undo", "edit.redo") and p:
        if app.edit.pid != pid:
            app.edit.load(pid)
        (app.edit.undo if name == "edit.undo" else app.edit.redo)()
        return edit_state(app, pid)
    if name == "edit.apply_next" and p:
        n = apply_next(app, pid, int(a.get("n") or 5), set(a.get("parts") or []), bool(a.get("boxes", True)))
        return {"n": n}
    if name == "edit.redetect" and p:
        p["layout"]["face_manual"] = False
        app.analyse(pid)
        return True
    if name == "edit.find_chat" and p:
        p["layout"]["chat_manual"] = False
        scan_chat(app, pid, force=True)
        app.project_changed(pid)
        return edit_state(app, pid)
    if name == "edit.reset_boxes" and p:
        from .. import project as projmod
        p["layout"]["face_manual"] = p["layout"]["game_manual"] = p["layout"]["chat_manual"] = False
        p["layout"]["chat_place"] = None
        projmod.refresh_boxes(p)
        app.project_changed(pid)
        return edit_state(app, pid)
    if name == "edit.find_cold" and p:
        from .. import edit as edit_mod
        hl = edit_mod.find_highlight(p)
        if not hl:
            raise ValueError("Couldn't find a stand-out moment (the clip may be too short).")
        return edit_set(app, pid, {"cold_open": [round(hl[0], 2), round(hl[1], 2)]})
    if name == "edit.retranscribe" and p:
        app.transcribe(pid)
        return True
    if name == "edit.test_render" and p:
        app.render(pid, preview_seconds=5, preview_from=float(a.get("t") or 0), open_after=True)
        return True
    if name == "edit.ab" and p:
        app.web.bridge.nav("clips", "upload", modal="ab_quick", pid=pid)
        return True
    if name == "edit.post" and p:
        from ..ui.dialogs import PostDialog
        popup(app, lambda: PostDialog(app, [pid]))
        return True
    if name == "save.text":
        # a file the page made (e.g. captions as .srt): the normal Windows "Save as" box, then write it
        ext = a.get("ext") or ".txt"
        path = ask_save(app, a.get("title") or "Save", a.get("name") or ("file" + ext), ext)
        if not path:
            return False
        with open(path, "w", encoding="utf-8", newline="\r\n" if ext == ".srt" else None) as f:
            f.write(a.get("text") or "")
        return {"path": path}
    if name == "notice.answer":
        from . import dialogs_web
        return dialogs_web.answer(a["id"], a.get("value", ""))
    if name == "finder.best":
        from . import finder_web
        return {"keys": finder_web.best(a["channel"], a["hours"], a.get("n") or 5, a.get("by") or "")}
    if name == "finder.get":
        from . import finder_web
        return finder_web.get(app, a["channel"], a["hours"], a.get("keys") or [], a.get("post"))
    if name == "post.style":
        from .. import ai_text
        if "style" in a:
            app.settings.set("post_style", a["style"])
        if "prompt" in a:
            app.settings.set("post_prompt", a["prompt"])
        return {"style": app.settings.get("post_style") or ai_text.DEFAULT_PRESET,
                "prompt": app.settings.get("post_prompt") or "",
                "presets": [[k, v[0], v[1]] for k, v in ai_text.PRESETS.items()], "ai": ai_text.service()}
    if name == "edit.write" and p:
        _write_text(app, pid, s_bridge)
        return True
    if name.startswith("key."):
        from . import key_web
        return key_web.action(app, name, a)
    if name.startswith("style."):
        from . import styles_web
        return styles_web.action(app, name, a)
    if name.startswith("eng."):
        from . import settings_web
        return settings_web.engines_action(app, s_bridge, name, a)
    if name.startswith("up."):
        from . import settings_web
        return settings_web.upkeep_action(app, name, a)
    if name.startswith("onboard."):
        from . import onboard_web
        return onboard_web.action(app, name, a)
    if name.split(".")[0] in ("ttsset", "lib", "pack", "ttstool", "custom"):
        from . import tts_web
        return tts_web.action(app, name, a)
    if name.split(".")[0] in ("post", "signin", "sticky"):
        from . import dialogs
        return dialogs.action(app, s_bridge, name, a)
    if name.startswith("abpost."):
        from . import abpost_web
        return abpost_web.action(app, name, a)
    if name.startswith("stats."):
        from . import stats_web
        return stats_web.action(app, name, a)
    if name.startswith("rs."):
        from . import review
        return review.stream_action(app, name, a)
    if name.startswith("vod."):
        from . import review
        return review.vod_action(app, name, a, s_bridge)
    if name.startswith("tests."):
        from . import tests
        return tests.action(app, s_bridge, name, a)
    if name.startswith("tts."):
        return tts_action(app, name, a)
    # ---- upload
    if name == "compare.use":
        return {"note": compare_use(app, a["pid"], a["mode"], a["key"])}
    if name == "compare.video":
        {"looks": app.render_every_preset, "styles": app.render_every_style,
         "speeds": app.render_every_speed}[a["mode"]](a["pid"])
        return True
    if name == "upload.tick":
        app.accounts_tab._toggle(a["id"])
        return upload_state(app)
    if name == "upload.look":
        app.set_preset(_account(app, a["id"]), a.get("letter", ""))
        return upload_state(app)
    if name == "upload.default":
        app.settings.set("default_preset", a.get("letter", ""))
        app.accounts_tab.refresh()
        return upload_state(app)
    if name == "upload.set":
        k, v = a["key"], a["value"]
        st = app.settings
        if k == "gap":
            from ..ui.tab_home import GAPS
            st.set("home_gap", dict(GAPS).get(v, 0))
        elif k == "review":
            st.set("home_review", bool(v))
            st.set("review_before_post", bool(v))
        elif k in ("yt_visibility", "browser", "default_caption", "default_hashtags"):
            st.set(k, (v or "").strip() if isinstance(v, str) else v)
        else:
            raise ValueError("not an upload setting")
        at = app.accounts_tab
        for var, key in ((at.cap, "default_caption"), (at.tags, "default_hashtags")):
            var.set(st.get(key, ""))
        return upload_state(app)
    if name == "account.add":
        from ..ui.dialogs import AddAccountDialog
        popup(app, lambda: AddAccountDialog(app))
        return True
    if name == "account.signin":
        _account(app, a["id"])
        popup(app, app.accounts_tab.sign_in)
        return True
    if name == "account.check":
        _account(app, a["id"])
        app.accounts_tab.check()
        return True
    if name == "account.browser":
        _account(app, a["id"])
        app.accounts_tab.open_browser()
        return True
    if name == "account.rename":
        acc = _account(app, a["id"])
        acc["label"] = (a.get("label") or acc["label"]).splitlines()[0][:60]
        from ..upload import browser as ub
        ub.save_accounts(app.accounts)
        app.accounts_tab.refresh()
        app.accounts_changed()
        return upload_state(app)
    if name == "account.remove":
        acc = _account(app, a["id"])
        from ..upload import browser as ub
        if ub.in_use(acc["id"]):
            raise ValueError("Chimpanzee is using this account's browser right now. Try again when it's done.")
        ub.BrowserSession(acc).close()
        ub.delete_profile(acc)
        app.accounts.remove(acc)
        ub.save_accounts(app.accounts)
        app.accounts_tab.refresh()
        app.accounts_changed()
        return upload_state(app)
    if name in ("ab.step", "ab.render", "ab.post_versions", "ab.results",
                "ab.winner"):
        from . import ab_web
        return ab_web.action(app, name, a)
    if name == "ab.next":          # older pages: the window now does these steps itself
        app.web.bridge.nav("clips", "upload", modal="ab_step", id=a["id"])
        return True
    if name == "ab.quick":
        app.web.bridge.nav("clips", "upload", modal="ab_quick", pid=a.get("pid"))
        return True
    if name == "ab.delete":
        t = next((x for x in app.ab_tab.tests if x["id"] == a["id"]), None)
        if t:
            app.ab_tab.tests.remove(t)
            app.ab_tab.save()
            app.ab_tab.refresh()
        return upload_state(app)
    raise ValueError(f"unknown action {name}")


# ---------------------------------------------------------------------------- the server
class Server:
    def __init__(self, app, token=None):
        self.app = app
        self.bridge = Bridge(app)
        self.token = token or secrets.token_urlsafe(16)
        self.httpd = None
        self.port = 0
        self._wrap()
        hook_tts(app, self.bridge)
        from . import settings_web
        settings_web.hook_engine_log(app, self.bridge)
        self._route_windows()
        from . import tests
        tests.load_saved()
        self._tidy_proxies()

    def _wrap(self):
        """Tell waiting pages whenever a clip or a job changes."""
        app, b = self.app, self.bridge
        oc = app.jobs.on_change
        if oc:
            def jc(*a, _o=oc, **k):
                r = _o(*a, **k)
                b.bump()
                return r
            app.jobs.on_change = jc
        for name in ("project_changed",):
            orig = getattr(app, name, None)
            if orig:
                def wrapped(*a, _o=orig, **k):
                    r = _o(*a, **k)
                    b.bump()
                    return r
                setattr(app, name, wrapped)
        self._tick()

    def _route_windows(self):
        """Things that used to open a classic window open the matching page here instead."""
        b, app = self.bridge, self.app
        from ..ui import stream_review as srm, vod_review as vrm, streams as stm

        def stream_review(app_, sid=None):
            b.nav("clips", "review", mode="stream", sid=sid)

        def vod_review(app_, vod, tab="best", count=10):
            from . import review
            review.vod_open(app, vod, count)
            b.nav("clips", "review", mode="vod", vid=vod["id"], tab=tab)
        srm.StreamReview = stream_review
        app.compare_window = lambda mode="looks", pid=None: b.nav("clips", "look", compare={"mode": mode, "pid": pid})
        from ..ui import dialogs as dlg
        dlg.PostDialog = lambda app_, pids: b.nav(None, None, modal="post", pids=list(pids))

        class AddAccount:     # opened from old code paths: show the new window's sign-in box instead
            def __init__(self, app_, platform=None, account=None):
                self.account = account
                b.nav(None, None, modal="signin", account=account and {"id": account["id"], "label": account["label"]})

            def open(self):
                pass
        dlg.AddAccountDialog = AddAccount
        from ..ui import tab_accounts as tacc, tab_ab as tab
        tacc.AddAccountDialog = AddAccount
        tab.AddAccountDialog = AddAccount
        orig_show = app.show_tab
        WHERE = {"styles": ("clips", "look", {"lookmode": "styles"}), "presets": ("clips", "look", {"lookmode": "looks"}),
                 "look": ("clips", "look", {}), "home": ("clips", "home", {}), "clips": ("clips", "home", {}),
                 "edit": ("clips", "edit", {}), "upload": ("clips", "upload", {}), "accounts": ("clips", "upload", {}),
                 "ab": ("clips", "upload", {}), "engines": ("settings", "engines", {}), "settings": ("settings", "general", {}),
                 "tts": ("tts", None, {})}

        def show_tab(key):
            if key in WHERE:
                page, sub, args = WHERE[key]
                b.nav(page, sub, **args)
            orig_show(key)
            if key in getattr(app, "windows", {}) and key not in WHERE:
                try:
                    app.windows[key].attributes("-topmost", True)
                    app.windows[key].after(400, lambda: app.windows[key].attributes("-topmost", False))
                except Exception:
                    pass
        app.show_tab = show_tab
        vrm.VodReview = vod_review
        stm.__dict__["VodReview"] = vod_review

    def _tidy_proxies(self):
        d = paths.LOCAL_DIR / "proxies"
        for f in d.glob("*.mp4") if d.exists() else []:
            if f.name.split("-")[0] not in self.app.projects:
                f.unlink(missing_ok=True)

    def _tick(self):   # progress messages change without a job event: nudge the page every second while busy
        if self.app.jobs.active():
            self.bridge.bump()
        self.app.root.after(1000, self._tick)

    def allowed_file(self, p):
        try:
            rp = Path(p).resolve()
        except Exception:
            return False
        roots = [paths.WORK_DIR, paths.CONFIG_DIR, paths.LOCAL_DIR, UI_DIR,
                 Path(self.app.settings.get("output_dir") or paths.default_output_dir())]
        try:
            from .. import importer
            roots.append(importer.clips_dir(self.app.settings))
        except Exception:
            pass
        roots += [Path(str(x.get("source"))).parent for x in self.app.projects.values() if x.get("source")]
        rs = str(rp).lower()
        return any(rs.startswith(str(Path(r).resolve()).lower().rstrip("\\/") + os.sep) for r in roots if r) and rp.is_file()

    def start(self, port=0):
        srv = self

        class H(Handler):
            server_ref = srv

        class S(ThreadingHTTPServer):
            request_queue_size = 128      # (5 as it comes: a page asking for many things at once had some dropped)
            daemon_threads = True

        self.httpd = S(("127.0.0.1", port), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        threading.Thread(target=self._prewarm, args=(H,), daemon=True).start()
        log.info("web ui on http://127.0.0.1:%s", self.port)
        return f"http://127.0.0.1:{self.port}/?t={self.token}"

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()

    def _prewarm(self, H):
        """Faster pages: in quiet moments, make the light copies and seek-bar pictures of the newest clips
        before they're needed, so Edit, "Original" and hover pictures show at once."""
        import time as _t
        fake = type("Warm", (), {"server_ref": self})()
        done = set()
        _t.sleep(8)
        while self.httpd:
            try:
                busy = self.bridge.call(lambda: any(j.status == "running" and j.lane in ("render", "speech", "install")
                                                    for j in self.app.jobs.active()))
                todo = [] if busy else self.bridge.call(lambda: [
                    (p["id"], p.get("output") or "") for p in sorted(self.app.projects.values(),
                                                                     key=lambda p: -(p.get("added") or 0))[:8]])
                for pid, out in todo:
                    key = (pid, out)
                    if key in done:
                        continue
                    H._make_proxy(fake, pid)
                    H._thumbs(fake, pid, "src")
                    p = self.bridge.call(lambda pid=pid: self.app.projects.get(pid))
                    if p:
                        wave_peaks(p)
                    if out:
                        H._thumbs(fake, pid, "reel")
                    done.add(key)
                    break                      # one clip at a time, then look again
                else:
                    _t.sleep(15)
                    continue
                _t.sleep(1)
            except Exception as e:
                log.debug("prewarm: %s", e)
                _t.sleep(30)


class Handler(BaseHTTPRequestHandler):
    server_ref = None
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # -------------------------------------------------------------- helpers
    def _send(self, code, body=b"", ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, default=str).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if "Cache-Control" not in (extra or {}):
            self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _ok_token(self, q):
        s = self.server_ref
        tok = q.get("t", [""])[0] or self.headers.get("X-Token", "")
        if tok == s.token:
            return True
        c = self.headers.get("Cookie", "")
        return f"rs={s.token}" in c

    def _json(self):
        n = int(self.headers.get("Content-Length") or 0)
        def no(x):                       # NaN and Infinity: a clip saved with one can't be shown by the page again
            raise ValueError(f"{x} isn't a number")
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}", parse_constant=no) if n else {}

    # -------------------------------------------------------------- routes
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        s = self.server_ref
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        path = u.path
        if path == "/ping":            # the "Starting…" screen asks this until the engine is up
            return self._send(200, "ok", "text/plain", {"Access-Control-Allow-Origin": "*"})
        if path in ("/", "/index.html"):
            if not self._ok_token(q):
                return self._send(403, "Open Chimpanzee from its icon.", "text/plain")
            html = (UI_DIR / "index.html").read_text(encoding="utf-8")
            return self._send(200, html, "text/html; charset=utf-8",
                              {"Set-Cookie": f"rs={s.token}; Path=/; HttpOnly; SameSite=Strict"})
        if path.startswith("/fonts/"):            # the caption fonts, for the in-window caption previews
            from ..captions import FONT_FILES
            name = urllib.parse.unquote(path[7:])
            if name not in FONT_FILES.values():
                return self._send(404, "not found", "text/plain")
            return self._send(200, (paths.FONTS_DIR / name).read_bytes(), "font/ttf",
                              {"Cache-Control": "max-age=86400"})
        if path.startswith("/ui/"):
            f = (UI_DIR / path[4:]).resolve()
            if not f.is_relative_to(UI_DIR.resolve()) or not f.is_file():
                return self._send(404, "not found", "text/plain")
            ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
            if f.suffix == ".js":
                ctype = "text/javascript; charset=utf-8"
            elif f.suffix == ".webp":          # not in every Windows mimetypes table
                ctype = "image/webp"
            return self._send(200, f.read_bytes(), ctype)
        if not self._ok_token(q):
            return self._send(403, {"error": "no token"})
        try:
            if path == "/api/snapshot":
                since = int(q.get("since", ["-1"])[0])
                v = s.bridge.wait(since, 20) if since >= 0 else s.bridge.version
                data = s.bridge.call(lambda: snapshot(s.app))
                data["v"] = v
                data["nav"] = getattr(s.bridge, "last_nav", None)
                return self._send(200, data)
            if path == "/api/home":
                return self._send(200, s.bridge.call(lambda: home_state(s.app)))
            if path == "/api/stylebook":
                from ..captions import FONT_FILES
                styles = s.bridge.call(lambda: {st["id"]: dict(st) for st in s.app.styles})
                return self._send(200, {"styles": styles, "fonts": FONT_FILES})
            if path == "/api/looks":
                return self._send(200, s.bridge.call(lambda: looks_state(s.app)))
            if path == "/api/edit":
                pid = q.get("pid", [""])[0]
                return self._send(200, s.bridge.call(lambda: edit_state(s.app, pid)) or {"none": True})
            if path == "/api/lookclip":
                pid = q.get("pid", [""])[0]
                vals = json.loads(q.get("look", ["{}"])[0] or "{}")
                return self._send(200, s.bridge.call(lambda: look_clip(s.app, pid, vals)) or {"none": True})
            if path == "/api/wave":
                return self._wave(q.get("pid", [""])[0])
            if path == "/api/review/stream":
                from . import review
                sid = q.get("sid", [""])[0]
                return self._send(200, s.bridge.call(lambda: review.stream_state(s.app, sid)))
            if path == "/api/review/fresh":
                from .review import fresh_session
                return self._send(200, {"sid": s.bridge.call(lambda: fresh_session(s.app))})
            if path == "/api/review/boxes":
                from . import review
                pid = q.get("pid", [""])[0]
                return self._send(200, s.bridge.call(lambda: review.boxes_state(s.app, pid)))
            if path == "/api/frame":
                from . import review
                pid, t = q.get("pid", [""])[0], float(q.get("at", ["0"])[0] or 0)
                f = review.source_frame(s.app, pid, t)
                return self._send(200, f.read_bytes(), "image/jpeg", {"Cache-Control": "max-age=3600"}) if f else \
                    self._send(404, {"error": "no clip"})
            if path == "/api/review/vod":
                from . import review
                vid, g = q.get("vid", [""])[0], q.get("graph", [""])[0] == "1"
                return self._send(200, s.bridge.call(lambda: review.vod_state(s.app, vid, g)))
            if path == "/api/review/zoom":
                from . import review
                vid, at = q.get("vid", [""])[0], float(q.get("at", ["0"])[0])
                return self._send(200, s.bridge.call(lambda: review.vod_zoom(s.app, vid, at)))
            if path == "/api/review/vods":
                from . import review
                return self._send(200, {"open": [{"vod": V["vod"], "busy": V["busy"]} for V in review.VODS.values()]})
            if path == "/api/compare":
                pid, mode = q.get("pid", [""])[0], q.get("mode", ["looks"])[0]
                return self._send(200, s.bridge.call(lambda: compare_state(s.app, pid, mode)))
            if path == "/api/tests":
                from . import tests
                args = {k: v[0] for k, v in q.items()}
                return self._send(200, s.bridge.call(lambda: dict(tests.state(s.app, args),
                                                                  summary=tests.summary(s.app))))
            if path == "/api/styles":
                from . import styles_web
                sid = q.get("id", [""])[0]
                return self._send(200, s.bridge.call(lambda: styles_web.state(s.app, sid)))
            if path == "/api/engines":
                from . import settings_web
                return self._send(200, s.bridge.call(lambda: settings_web.engines_state(s.app)))
            if path == "/api/upkeep":
                from . import settings_web
                return self._send(200, s.bridge.call(lambda: settings_web.upkeep_state(s.app)))
            if path == "/api/tts/settings":
                from . import tts_web
                return self._send(200, s.bridge.call(lambda: tts_web.settings_state(s.app.tts)))
            if path == "/api/tts/library":
                from . import tts_web
                a = {k: v[0] for k, v in q.items()}
                return self._send(200, s.bridge.call(lambda: tts_web.library_state(
                    s.app.tts, a.get("q", ""), int(a.get("lang", 0)), int(a.get("kind", 0)), int(a.get("avail", 0)))))
            if path == "/api/tts":
                since = int(q.get("since", ["0"])[0])
                return self._send(200, s.bridge.call(lambda: tts_state(s.app, since)))
            if path == "/api/upload":
                return self._send(200, s.bridge.call(lambda: upload_state(s.app)))
            if path == "/api/settings":
                return self._send(200, s.bridge.call(lambda: settings_state(s.app)))
            if path == "/api/finder":
                from . import finder_web
                ch = q.get("channel", [""])[0] or s.bridge.call(lambda: s.app.home.channel.get())
                return self._send(200, finder_web.listing(s.app, s.bridge, ch, int(q.get("hours", ["24"])[0]),
                                                          q.get("refresh", ["0"])[0] == "1"))
            if path == "/api/streams":
                from .. import importer
                ch = q.get("channel", [""])[0] or s.bridge.call(lambda: s.app.home.channel.get())
                if not ch.strip():
                    return self._send(200, {"vods": [], "channel": ""})
                try:
                    vods = importer.list_vods(ch, hours=24 * 60, limit=20)
                except Exception as e:
                    log.warning("stream list: %s", e)
                    return self._send(200, {"vods": [], "channel": ch, "error": "Couldn't reach Twitch - try ↻ in a moment."})
                for v in vods:
                    v["scanned"] = importer.vod_scanned(v)
                return self._send(200, {"vods": vods, "channel": importer.channel_name(ch)})
            if path == "/api/still":
                return self._still(q)
            if path == "/api/thumbs":
                f = self._thumbs(q.get("pid", [""])[0], q.get("kind", ["reel"])[0])
                return self._send(200, f.read_bytes(), "image/jpeg") if f else self._send(404, {"error": "none"})
            if path == "/proxy.mp4":
                f = self._make_proxy(q.get("pid", [""])[0])
                return self._media(str(f)) if f else self._send(404, {"error": "no clip"})
            if path == "/media":
                return self._media(q.get("p", [""])[0])
            if path == "/live.mp4":
                return self._live(q)
            return self._send(404, {"error": "not found"})
        except Exception as e:
            log.exception("web GET %s", path)
            return self._send(500, {"error": str(e)})

    def do_POST(self):
        s = self.server_ref
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if not self._ok_token(q):
            return self._send(403, {"error": "no token"})
        try:
            body = self._json()
            if u.path == "/api/do" and body.get("action") == "post.make_prompt":
                from .. import ai_text
                try:
                    res = {"prompt": ai_text.make_prompt((body.get("args") or {}).get("idea") or "")}
                except Exception as e:
                    res = {"error": str(e)}
                return self._send(200, {"ok": True, "result": res})
            if u.path == "/api/do" and body.get("action") == "abpost.titles":
                # the AI can take a while: on this thread, so the window doesn't wait for it
                import copy
                from . import abpost_web
                a = body.get("args") or {}
                p = s.bridge.call(lambda: copy.deepcopy(s.app.projects.get(a.get("pid"))))
                if not p:
                    return self._send(200, {"ok": True, "result": {"titles": [], "who": "", "error": "That clip is gone"}})
                res = abpost_web.titles_for(p, a.get("main") or "", int(a.get("n") or 0))
                return self._send(200, {"ok": True, "result": res})
            if u.path == "/api/do" and body.get("action") == "app.check_update":
                res = _check_update(s)            # on this thread: a network call mustn't hold up the window
                s.bridge.bump()
                return self._send(200, {"ok": True, "result": res})
            if u.path == "/api/do":
                def run():
                    if not body.get("opener"):
                        return do_action(s.app, body.get("action", ""), body.get("args") or {}, s.bridge), []
                    # the window can open web links itself (and bring the browser to the front): hand them back
                    from ..util import links_to_window
                    with links_to_window() as links:
                        r = do_action(s.app, body.get("action", ""), body.get("args") or {}, s.bridge)
                    return r, list(links)
                res, links = s.bridge.call(run)
                s.bridge.bump()
                return self._send(200, {"ok": True, "result": res, **({"open": links} if links else {})})
            if u.path == "/api/quit":
                s.bridge.call(lambda: s.app.root.after(100, s.app.quit_now))
                return self._send(200, {"ok": True})
            return self._send(404, {"error": "not found"})
        except Exception as e:
            log.exception("web POST %s", u.path)
            return self._send(500, {"error": str(e)})

    # -------------------------------------------------------------- media (files, with seeking)
    def _media(self, p):
        s = self.server_ref
        if not p or not s.allowed_file(p):
            return self._send(404, {"error": "not allowed"})
        size = os.path.getsize(p)
        ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        code = 200
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                code = 206
                if start > end:
                    return self._send(416, b"", ctype, {"Content-Range": f"bytes */{size}"})
        length = end - start + 1
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(p, "rb") as f:
            f.seek(start)
            left = length
            try:
                while left > 0:
                    b = f.read(min(1 << 16, left))
                    if not b:
                        break
                    self.wfile.write(b)
                    left -= len(b)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    # -------------------------------------------------------------- a light copy of the source for the editor
    def _make_proxy(self, pid):
        """Twitch clips are often HEVC, which the window may not be able to play, and their keyframes are far
        apart, which makes scrubbing slow. So the editor and "Original" play a small H.264 copy with a keyframe
        every half second, made once per clip."""
        s = self.server_ref
        p = s.bridge.call(lambda: s.app.projects.get(pid))
        if not p:
            return None
        src = Path(str(p["source"]))
        try:
            st = src.stat()
        except OSError:
            return None
        d = paths.LOCAL_DIR / "proxies"
        d.mkdir(parents=True, exist_ok=True)
        out = d / f"{pid}-{int(st.st_mtime)}-{st.st_size}.mp4"
        with PROXY_LOCK.setdefault(pid, threading.Lock()):
            if out.exists() and out.stat().st_size > 0:
                return out
            for old in d.glob(f"{pid}-*.mp4"):
                old.unlink(missing_ok=True)
            import subprocess
            from .. import ffmpeg_tools
            tmp = out.with_suffix(".part.mp4")
            cmd = [ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
                   "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale='min(1280,iw)':-2", "-c:v", "libx264",
                   "-preset", "ultrafast", "-crf", "24", "-g", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                   "-movflags", "+faststart", str(tmp)]
            res = subprocess.run(cmd, capture_output=True, creationflags=0x08000000 if os.name == "nt" else 0)
            if res.returncode != 0 or not tmp.exists():
                log.warning("proxy failed: %s", res.stderr[-300:])
                return src
            tmp.replace(out)
            return out

    # -------------------------------------------------------------- little pictures for the seek bar
    def _thumbs(self, pid, kind):
        """60 frames of the reel (or the source) in one 10x6 picture: the seek bar shows the one under the mouse."""
        s = self.server_ref
        p = s.bridge.call(lambda: s.app.projects.get(pid))
        if not p:
            return None
        if kind == "reel":
            src = p.get("output")
            if not src or not os.path.exists(src):
                return None
            src = Path(src)
        else:
            src = self._make_proxy(pid)
            if not src:
                return None
        st = src.stat()
        out = paths.WORK_DIR / "thumbs" / f"{pid}-{kind}-{int(st.st_mtime)}-{st.st_size}.jpg"
        if out.exists():
            return out
        out.parent.mkdir(parents=True, exist_ok=True)
        import subprocess
        from .. import ffmpeg_tools
        dur = float(p["info"].get("duration") or 30)
        if kind == "reel":
            try:
                dur = float(ffmpeg_tools.probe(str(src)).get("duration") or dur)
            except Exception:
                pass
        w = 108 if kind == "reel" else 192
        cmd = [ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-vf",
               f"fps=60/{max(1.0, dur):.3f},scale={w}:-2,tile=10x6", "-frames:v", "1", "-q:v", "5", str(out)]
        with STILL_SEM:
            subprocess.run(cmd, capture_output=True, creationflags=0x08000000 if os.name == "nt" else 0, timeout=120)
        return out if out.exists() else None

    # -------------------------------------------------------------- the clip's sound wave (for the timeline)
    def _wave(self, pid):
        s = self.server_ref
        p = s.bridge.call(lambda: s.app.projects.get(pid))
        if not p:
            return self._send(404, {"error": "no clip"})
        return self._send(200, {"peaks": [round(x, 3) for x in wave_peaks(p)]})

    # -------------------------------------------------------------- a still of a look on a clip
    def _still(self, q):
        s = self.server_ref
        import copy
        from .. import ab, render, sticky
        raw = q.get("look", [""])[0]
        vals = json.loads(raw) if raw else None
        pid = q.get("pid", [""])[0]

        def base():
            app = s.app
            p = app.projects.get(pid)
            if not p:
                p = app.look._base()[0]
            return copy.deepcopy(p)
        p = s.bridge.call(base)
        if q.get("cmode", [""])[0]:
            from .. import ab as ab_mod
            ch = s.bridge.call(lambda: compare_changes(s.app, pid, q["cmode"][0], q.get("ckey", [""])[0]))
            vp = ab_mod.apply(p, ch)
        elif vals is None:
            vp = p
        else:
            acc = {"platform": "youtube", "sticky": dict(_look_settings(vals), enabled=True)}
            vp = ab.apply(p, sticky.changes_for(acc, p))
        words = [w for w in (vp.get("transcript") or {}).get("words") or [] if w.get("type", "word") == "word"]
        t = float(q.get("at", [""])[0] or 0) or (max(float(words[len(words) // 4]["s"]) + 0.3, 1.0)
                                                  if words else 3.0)
        if q.get("nth", [""])[0] and words:
            k = int(q["nth"][0])
            t = float(words[(len(words) // 6 * k + len(words) // 4) % len(words)]["s"]) + 0.3
        if q.get("src", [""])[0]:                     # a moment of the source clip (render_still works in those)
            t = float(q["src"][0])
        t = max(0.0, min(t, float(vp["info"]["duration"]) - 0.1))
        out = paths.WORK_DIR / f"webstill-{secrets.token_hex(4)}.jpg"
        png = out.with_suffix(".png")
        with STILL_SEM:
            render.render_still(vp, t, png, s.app.styles)
        from PIL import Image
        size = (270, 480) if q.get("small", [""])[0] else (540, 960)
        Image.open(png).convert("RGB").resize(size).save(out, quality=86)
        data = out.read_bytes()
        for f in (out, png):
            f.unlink(missing_ok=True)
        return self._send(200, data, "image/jpeg")

    # -------------------------------------------------------------- a reel played as it's made
    def _live(self, q):
        """The reel (or a look on it) as a streaming MP4 straight from the filters - plays at once."""
        s = self.server_ref
        import copy
        import subprocess
        from .. import ab, ffmpeg_tools, render, sticky
        pid = q.get("pid", [""])[0]
        vals = q.get("look", [""])[0]
        p = s.bridge.call(lambda: copy.deepcopy(s.app.projects.get(pid)) if pid in s.app.projects else None)
        if not p:
            return self._send(404, {"error": "no clip"})
        if vals:
            acc = {"platform": "youtube", "sticky": dict(_look_settings(json.loads(vals)), enabled=True)}
            p = ab.apply(p, sticky.changes_for(acc, p))
        if q.get("cmode", [""])[0]:
            ch = s.bridge.call(lambda: compare_changes(s.app, pid, q["cmode"][0], q.get("ckey", [""])[0]))
            p = ab.apply(p, ch)
        settings = dict(s.app.settings.data, save_srt=False, loudnorm=False, fps="30")
        live = render.render(p, None, settings, s.app.styles, live_size=(540, 960))
        try:
            t0 = max(0.0, float(q.get("from", ["0"])[0] or 0))
            base = live["args"](t0)
            cmd = base[:-5]                       # drop "-f rawvideo -pix_fmt rgb24 -"
            fc = cmd.index("-filter_complex")
            n_in = cmd[:fc].count("-i")
            if "-an" in cmd:
                cmd.remove("-an")
            if live.get("wav"):
                cmd[fc:fc] = ["-i", live["wav"]]     # (an "-ss" at the end seeks the picture and the sound together)
                cmd += ["-map", f"{n_in}:a", "-shortest"]
            enc = ffmpeg_tools.pick_encoder(settings.get("encoder", "auto"))
            venc = (["-c:v", "h264_nvenc", "-preset", "p1", "-tune", "ll", "-rc", "vbr", "-cq", "26"]
                    if enc == "h264_nvenc" else ["-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                                                 "-crf", "24"])
            cmd += venc + ["-pix_fmt", "yuv420p", "-g", "30", "-c:a", "aac", "-b:a", "128k",
                           "-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", "pipe:1"]
            errf = open(Path(live["dir"]) / "live-err.txt", "wb")
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errf, cwd=live["cwd"],
                                    creationflags=0x08000000 if os.name == "nt" else 0)
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                while True:
                    b = proc.stdout.read(1 << 15)
                    if not b:
                        break
                    self.wfile.write(b)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            finally:
                proc.kill()
                proc.wait()
                errf.close()
                err = (Path(live["dir"]) / "live-err.txt").read_text(errors="replace").strip()
                if err:
                    log.warning("live preview: %s", err[-400:])
        finally:
            import shutil
            shutil.rmtree(live["dir"], ignore_errors=True)


def free_port():
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]
