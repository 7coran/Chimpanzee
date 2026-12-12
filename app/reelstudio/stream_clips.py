"""Clips viewers make during a stream, gathered when the stream ends for the streamer to review.

While Chat TTS is connected, Reel Studio checks every 2 minutes whether the channel is live.
When a stream it saw go live has ended, it lists the clips made between the stream's start
and now, downloads them, makes their reels (no posting) and opens the review window.
"""
import calendar
import time

CHECK_EVERY = 120  # seconds


def live_info(channel):
    """{'id', 'started'} if the channel is live now, else None. Raises on network errors."""
    from .moments import chat as chatmod
    ch = channel.strip().lower().replace('"', "")
    d = chatmod._gql([{"query": 'query{user(login:"%s"){stream{id createdAt}}}' % ch}])
    d = d[0] if isinstance(d, list) else d
    user = (d.get("data") or {}).get("user")
    if user is None:
        raise RuntimeError(f"Twitch has no channel called '{ch}'")
    s = user.get("stream")
    if not s:
        return None
    started = calendar.timegm(time.strptime(s["createdAt"][:19], "%Y-%m-%dT%H:%M:%S"))
    return {"id": str(s["id"]), "started": float(started)}


def clips_during(channel, started, ended):
    """Clips made between the stream's start and end, most viewed first."""
    from . import importer
    hours = max(1.0, (time.time() - started) / 3600 + 0.5)
    try:   # Twitch's own list says who clipped each one (and the game)
        clips = [c for c in importer.list_twitch_all(channel, hours=hours) if not c.get("imported")]
    except Exception:
        clips, _ = importer.list_twitch(channel, hours=hours, min_views=0, limit=200)
    out = [c for c in clips if not c.get("created") or started - 120 <= c["created"] <= ended + 600]
    out.sort(key=lambda c: -(c.get("views") or 0))
    return out


def fmt_session(s):
    when = time.strftime("%a %d %b, %H:%M", time.localtime(s.get("started") or time.time()))
    mins = int(((s.get("ended") or time.time()) - (s.get("started") or time.time())) / 60)
    return f"{s.get('channel')} · {when} · {mins // 60}h {mins % 60:02d}m"
