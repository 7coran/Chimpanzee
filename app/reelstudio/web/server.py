"""Reel Studio's engine, served to the new window (Tauri) over a local web server.

The engine is the same Python that has always run Reel Studio (clips, captions, renders, posting, Chat TTS);
it keeps running with its classic window hidden. The new window is a web page that asks this server for data
and tells it what to do. Anything the new window doesn't have yet opens the classic window at that place.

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


class Bridge:
    """Runs things on the Tk thread (where the engine lives) and waits for the answer."""

    def __init__(self, app):
        self.app = app
        self.q = queue.Queue()
        self.version = 0
        self.cond = threading.Condition()
        app.root.after(30, self._pump)

    def _pump(self):
        try:
            while True:
                fn, box, ev = self.q.get_nowait()
                try:
                    box["ok"] = fn()
                except Exception as e:   # handed back to the web request
                    log.exception("web action failed")
                    box["err"] = f"{e.__class__.__name__}: {e}"
                ev.set()
        except queue.Empty:
            pass
        self.app.root.after(30, self._pump)

    def call(self, fn, timeout=60):
        box, ev = {}, threading.Event()
        self.q.put((fn, box, ev))
        if not ev.wait(timeout):
            raise TimeoutError("Reel Studio is busy - try again")
        if "err" in box:
            raise RuntimeError(box["err"])
        return box.get("ok")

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
            "by": o.get("by") or "", "views": o.get("views") or "", "game": o.get("game") or "",
            "dur": float(info.get("duration") or 0), "made": _ago(o.get("created")),
            "added": p.get("added") or (o.get("time") or 0),
            "state": text, "tag": tag, "posted": posted, "done": done, "group": group,
            "reel": out if out and os.path.exists(out) else "", "source": str(p.get("source") or ""),
            "w": info.get("width") or 0, "h": info.get("height") or 0,
            "captions": (p.get("status") or {}).get("captions"),
            "trim0": float(((p.get("trim") or [0])[0]) or 0), "speed": _speed(p), "segs": _segs(p)}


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


def snapshot(app):
    jobs = []
    for j in app.jobs.active():
        jobs.append({"id": j.id, "lane": j.lane, "title": j.title, "msg": j.message, "progress": j.progress,
                     "status": j.status, "started": j.started})
    rows = [project_row(app, p) for p in app.projects.values()]
    rows.sort(key=lambda r: -(r["added"] or 0))
    from ..ui import theme
    return {"jobs": jobs, "projects": rows, "theme": theme.resolve(app.settings.get("theme")),
            "palette": dict(theme.current), "version": VERSION,
            "update": (app.corner.info or {}).get("version") if getattr(app, "corner", None) and
            app.corner.info and app.corner.upd.winfo_ismapped() else ""}


def home_state(app):
    h, s = app.home, app.settings
    from .. import importer
    return {"channel": h.channel.get(), "range": h.range.get(), "ranges": [n for n, _ in importer.RANGES],
            "source": h.source.get(), "best": bool(h.best.get()), "me": h.me.get(), "only_me": bool(h.only_me.get()),
            "limit": h._int(h.limit, 10), "min_views": h._int(h.min_views, 0), "top": h._int(h.top, 5),
            "auto": h.auto.get(), "autos": [n for n, _ in __import__("reelstudio.ui.tab_home",
                                                                      fromlist=["AUTO"]).AUTO],
            "and_post": bool(h.and_post.get()), "running": bool(h.running), "status": str(h.state.cget("text") or ""),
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
        elif key in ("chat", "sounds", "people"):
            v = "off" if v == "off" else "on"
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
    return {"values": {k: s.get(k) for k in SETTINGS_KEYS}, "themes": theme.NAMES, "palettes": pals,
            "output_dir": s.get("output_dir"), "gemini": bool(s.api_key("gemini")), "version": VERSION}


# ---------------------------------------------------------------------------- actions (on the Tk thread)
def _classic(app, tab=None):
    """Bring up the classic window (at a tab) for things the new window doesn't do yet."""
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


def do_action(app, name, a):
    pid = a.get("pid")
    p = app.projects.get(pid) if pid else None
    h = app.home
    if name == "classic":
        return _classic(app, a.get("tab"))
    if name == "home.set":
        for k, v in (a.get("values") or {}).items():
            var = {"channel": h.channel, "range": h.range, "source": h.source, "best": h.best, "me": h.me,
                   "only_me": h.only_me, "limit": h.limit, "min_views": h.min_views, "top": h.top,
                   "and_post": h.and_post}.get(k)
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
        return home_state(app)
    if name == "home.link":
        app.open_link(a.get("link", ""))
        return True
    if name == "home.get":
        h.start(bool(h.and_post.get()))
        return True
    if name == "home.stop":
        h.stop()
        return True
    if name == "home.look":
        _classic(app, "home")
        h.look()
        return True
    if name == "home.stream_clips":
        app.stream_watch.collect_now(h.channel.get().strip() or None)
        _classic(app)
        return True
    if name == "streams.review":
        from ..ui.vod_review import VodReview
        _classic(app, "home")
        VodReview(app, a["vod"], tab=a.get("tab", "best"), count=10)
        return True
    if name == "streams.find":
        opts = {"source": "vods", "channel": a["vod"]["channel"], "hours": 24 * 60, "limit": int(a.get("n", 5)),
                "min_views": 0, "top": int(a.get("n", 5)), "which": "", "accounts": [], "gap": 0,
                "review": bool(h.review.get()), "vod": a["vod"]}
        app.start_import(opts)
        return True
    if name == "clip.edit" and p:
        app.open_in_editor(pid)
        return _classic(app, "edit")
    if name == "clip.render" and p:
        app.render(pid)
        return True
    if name == "clip.captions" and p:
        app.transcribe(pid, then_render=True)
        return True
    if name == "clip.remove":
        ids = [x for x in (a.get("pids") or [pid]) if x in app.projects]
        app.remove_clips(ids)
        app.clips.refresh()
        return True
    if name == "clip.folder" and p:
        from ..util import show_in_folder
        show_in_folder(p.get("output") or p.get("source"))
        return True
    if name == "clip.post" and p:
        app.clips.tree.selection_set(pid)
        _classic(app, "home")
        app.clips.post_selected()
        return True
    if name == "clip.compare" and p:
        _classic(app)
        app.compare_window(a.get("mode", "looks"), pid)
        return True
    if name == "jobs.cancel":
        for j in app.jobs.active():
            if j.id == a.get("id"):
                j.cancel.cancel()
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
        items = [x for x in presets.load() if x["letter"] != a["letter"]]
        presets.save(items)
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
    if name == "app.update":
        app.corner.popup()
        _classic(app)
        return True
    if name == "app.github":
        from ..util import open_path
        open_path("https://github.com/7coran/reel-studio")
        return True
    if name == "app.folder":
        from ..util import open_path
        open_path(app.settings.get(a.get("which", "output_dir")) or paths.CONFIG_DIR)
        return True
    if name == "app.backup":
        _classic(app)
        app.backup_settings()
        return True
    raise ValueError(f"unknown action {name}")


# ---------------------------------------------------------------------------- the server
class Server:
    def __init__(self, app):
        self.app = app
        self.bridge = Bridge(app)
        self.token = secrets.token_urlsafe(16)
        self.httpd = None
        self.port = 0
        self._wrap()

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
        return any(rs.startswith(str(Path(r).resolve()).lower()) for r in roots if r) and rp.is_file()

    def start(self, port=0):
        srv = self

        class H(Handler):
            server_ref = srv

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        log.info("web ui on http://127.0.0.1:%s", self.port)
        return f"http://127.0.0.1:{self.port}/?t={self.token}"

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()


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
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}

    # -------------------------------------------------------------- routes
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        s = self.server_ref
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        path = u.path
        if path in ("/", "/index.html"):
            if not self._ok_token(q):
                return self._send(403, "Open Reel Studio from its icon.", "text/plain")
            html = (UI_DIR / "index.html").read_text(encoding="utf-8")
            return self._send(200, html, "text/html; charset=utf-8",
                              {"Set-Cookie": f"rs={s.token}; Path=/; HttpOnly; SameSite=Strict"})
        if path.startswith("/ui/"):
            f = (UI_DIR / path[4:]).resolve()
            if not str(f).startswith(str(UI_DIR.resolve())) or not f.is_file():
                return self._send(404, "not found", "text/plain")
            ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
            if f.suffix == ".js":
                ctype = "text/javascript; charset=utf-8"
            return self._send(200, f.read_bytes(), ctype)
        if not self._ok_token(q):
            return self._send(403, {"error": "no token"})
        try:
            if path == "/api/snapshot":
                since = int(q.get("since", ["-1"])[0])
                v = s.bridge.wait(since, 20) if since >= 0 else s.bridge.version
                data = s.bridge.call(lambda: snapshot(s.app))
                data["v"] = v
                return self._send(200, data)
            if path == "/api/home":
                return self._send(200, s.bridge.call(lambda: home_state(s.app)))
            if path == "/api/looks":
                return self._send(200, s.bridge.call(lambda: looks_state(s.app)))
            if path == "/api/settings":
                return self._send(200, s.bridge.call(lambda: settings_state(s.app)))
            if path == "/api/streams":
                from .. import importer
                ch = q.get("channel", [""])[0] or s.bridge.call(lambda: s.app.home.channel.get())
                if not ch.strip():
                    return self._send(200, {"vods": [], "channel": ""})
                vods = importer.list_vods(ch, hours=24 * 60, limit=20)
                for v in vods:
                    v["scanned"] = importer.vod_scanned(v)
                return self._send(200, {"vods": vods, "channel": importer.channel_name(ch)})
            if path == "/api/still":
                return self._still(q)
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
            if u.path == "/api/do":
                res = s.bridge.call(lambda: do_action(s.app, body.get("action", ""), body.get("args") or {}))
                s.bridge.bump()
                return self._send(200, {"ok": True, "result": res})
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
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                code = 206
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

    # -------------------------------------------------------------- a still of a look on a clip
    def _still(self, q):
        s = self.server_ref
        import copy
        from .. import ab, render, sticky
        vals = json.loads(q.get("look", ["{}"])[0])
        pid = q.get("pid", [""])[0]

        def base():
            app = s.app
            p = app.projects.get(pid)
            if not p:
                p = app.look._base()[0]
            return copy.deepcopy(p)
        p = s.bridge.call(base)
        acc = {"platform": "youtube", "sticky": dict(_look_settings(vals), enabled=True)}
        vp = ab.apply(p, sticky.changes_for(acc, p))
        words = [w for w in (vp.get("transcript") or {}).get("words") or [] if w.get("type", "word") == "word"]
        t = float(q.get("at", [""])[0] or 0) or (max(float(words[len(words) // 4]["s"]) + 0.3, 1.0)
                                                  if words else 3.0)
        t = min(t, float(vp["info"]["duration"]) - 0.1)
        out = paths.WORK_DIR / f"webstill-{secrets.token_hex(4)}.jpg"
        png = out.with_suffix(".png")
        render.render_still(vp, t, png, s.app.styles)
        from PIL import Image
        Image.open(png).convert("RGB").resize((540, 960)).save(out, quality=88)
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
        settings = dict(s.app.settings.data, save_srt=False, loudnorm=False, fps="30")
        live = render.render(p, None, settings, s.app.styles, live_size=(540, 960))
        try:
            base = live["args"](0)
            cmd = base[:-5]                       # drop "-f rawvideo -pix_fmt rgb24 -"
            fc = cmd.index("-filter_complex")
            n_in = cmd[:fc].count("-i")
            if "-an" in cmd:
                cmd.remove("-an")
            if live.get("wav"):
                cmd[fc:fc] = ["-i", live["wav"]]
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
