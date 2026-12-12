"""The first start in the new window: welcome, your Twitch channel (optional), the tools (FFmpeg and the caption
engine), then a short tour. settings["onboarding"] holds the version of these steps someone has been through;
anyone below LATEST (new or old users) gets them once on their next start, filled in from what they already have."""
import re

from .. import envs, ffmpeg_tools

LATEST = 2
FFMPEG_JOB = "Downloading FFmpeg"          # the job titles app.download_ffmpeg / app.install_group use


def _engine(app):
    """The caption engine in use, if it runs on this PC (cloud engines need nothing downloaded)."""
    from ..engines.registry import ENGINES, GROUPS, group_of
    aid = app.settings.get("asr_engine")
    aid = aid if aid in ENGINES else "cohere2"
    e = ENGINES.get(aid, {})
    g = group_of(aid)
    if e.get("tier") == "cloud" or not g or g not in GROUPS:
        return None
    return g, e.get("name", aid), GROUPS[g]


def _channel(app):
    ch = (app.settings.get("twitch_channel") or "").strip()
    t = getattr(app, "tts", None)
    if not ch and t:
        ch = (t.s.get("channel") or "").strip()
    return ch


def state(app):
    busy = {j.title for j in app.jobs.active(lane="install")}
    tools = [{"key": "ffmpeg", "name": "FFmpeg", "what": "reads and makes the videos", "size": "about 150 MB",
              "ready": bool(ffmpeg_tools.have_ffmpeg()), "job": FFMPEG_JOB, "busy": FFMPEG_JOB in busy}]
    eng = _engine(app)
    if eng:
        g, name, info = eng
        job = f"Installing {info['label']}"
        tools.append({"key": "engine", "name": name, "what": "writes the captions", "size": info.get("size", ""),
                      "ready": envs.is_installed(g), "job": job, "busy": job in busy})
    return {"need": int(app.settings.get("onboarding") or 0) < LATEST, "channel": _channel(app), "tools": tools}


def action(app, name, a):
    if name == "onboard.state":
        return state(app)
    if name == "onboard.channel":
        text = (a.get("channel") or "").strip()
        if not text:                     # optional: an empty box leaves whatever was there
            return state(app)
        m = re.search(r"twitch\.tv/([A-Za-z0-9_]+)", text)
        ch = (m.group(1) if m else text.rstrip("/").lstrip("@#")).lower()
        if not re.fullmatch(r"[a-z0-9_]{3,25}", ch):
            raise ValueError("That doesn't look like a Twitch channel name - check the spelling, or leave it empty.")
        h = getattr(app, "home", None)
        if h is not None:                 # Clips → Home gets clips from it
            h.channel.set(ch)
            h._tidy_channel()
        else:
            app.settings.set("twitch_channel", ch)
        t = getattr(app, "tts", None)
        if t is not None and (t.s.get("channel") or "") != ch:     # Chat TTS reads its chat
            t.s["channel"] = ch
            t.channel_var.set(ch)
            t.save()
        return state(app)
    if name == "onboard.tools":           # the same downloads as Folders & tools / Speech engines
        st = state(app)
        for tool in st["tools"]:
            if tool["ready"] or tool["busy"]:
                continue
            if tool["key"] == "ffmpeg":
                app.download_ffmpeg()
            elif tool["key"] == "engine":
                app.install_group(_engine(app)[0])
        return state(app)
    if name == "onboard.done":
        app.settings.set("onboarding", LATEST)
        return True
    raise ValueError(f"unknown action {name}")
