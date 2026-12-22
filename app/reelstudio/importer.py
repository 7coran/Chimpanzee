"""Getting clips in automatically.

  * Twitch: a channel's clips from the last N hours/days, via yt-dlp (no Twitch account
    or developer key needed).
  * VOD Scout (the clippable-moments tool): the moments it found in your VODs. Clips it
    already exported are picked up as they are; ticked moments that weren't exported yet
    (or the top-scoring ones, if you choose) are cut straight from the VOD.

Everything imported is remembered in imported.json, so nothing is imported twice."""
import contextlib
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import ffmpeg_tools, paths
from .util import Cancelled, NO_WINDOW, load_json, log, safe_filename, save_json  # noqa: F401

IMPORTED_FILE = paths.CONFIG_DIR / "imported.json"
RANGES = [("Last hour", 1), ("Last 6 hours", 6), ("Last 24 hours", 24), ("Last 3 days", 72), ("Last 7 days", 168), ("Last 14 days", 336),
          ("Last 30 days", 720), ("Last 90 days", 2160)]


def clips_dir(settings):
    d = Path(settings.get("clips_dir") or (Path(settings.get("output_dir")) / "Imported clips"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_imported():
    return load_json(IMPORTED_FILE, {})


def is_imported(key):
    return key in load_imported()


def mark_imported(key, info):
    data = load_imported()
    data[key] = dict(info, time=time.time())
    save_json(IMPORTED_FILE, data)


def forget_imported(keys):
    data = load_imported()
    for k in keys:
        data.pop(k, None)
    save_json(IMPORTED_FILE, data)


# ------------------------------------------------------------------ Twitch
def _ydl(extra=None, progress=None, cancel=None):
    import yt_dlp

    def hook(d):
        if cancel and cancel.cancelled:
            raise Cancelled()
        if progress and d.get("status") == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if tot:
                progress(min(1.0, d.get("downloaded_bytes", 0) / tot), "Downloading")

    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "progress_hooks": [hook],
            "retries": 5, "fragment_retries": 5, "concurrent_fragment_downloads": 4, "socket_timeout": 30}
    ff = ffmpeg_tools.find_ffmpeg()[0] if hasattr(ffmpeg_tools, "find_ffmpeg") else None
    if ff:
        opts["ffmpeg_location"] = str(Path(ff).parent)
    opts.update(extra or {})
    return yt_dlp.YoutubeDL(opts)


def channel_name(text):
    """Accepts 'name', '@name', 'twitch.tv/name' or a full channel/clips URL."""
    text = (text or "").strip().rstrip("/")
    m = re.search(r"twitch\.tv/([A-Za-z0-9_]+)", text)
    name = m.group(1) if m else text.lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{2,30}", name or "") or m and name.lower() in ("videos", "directory", "clip"):
        raise RuntimeError(f"'{text}' doesn't look like a Twitch channel name.")
    return name.lower()


def twitch_range(hours):
    """Twitch only lists clips by 24h / 7d / 30d / all, so ask for the smallest
    window that covers what was asked for and filter the rest by date."""
    for code, h in (("24hr", 24), ("7d", 168), ("30d", 720)):
        if hours <= h:
            return code
    return "all"


LAST_GQL_ERROR = ""
CLIP_PAGES = 10         # at most this many pages of 100 clips


def _gql_clips(ch, hours):
    """Clips with who made them and the game, newest first. Twitch's own API used by its website."""
    from .moments import chat as chatmod
    global LAST_GQL_ERROR
    period = "LAST_DAY" if hours <= 24 else "LAST_WEEK" if hours <= 168 else "LAST_MONTH" if hours <= 720 else "ALL_TIME"
    node = "id slug title viewCount createdAt durationSeconds url curator{displayName login} game{name}"
    errs = []

    def ask(crit, after=None, paged=True):
        """One page of the list (100 clips at most), or None."""
        q = 'query{user(login:"%s"){clips(first:100,%scriteria:{%s}){edges{%snode{%s}}%s}}}' % (
            ch.replace('"', ""), f'after:{json.dumps(after)},' if after else "", crit, "cursor " if paged else "", node,
            "pageInfo{hasNextPage}" if paged else "")
        try:
            d = chatmod._gql([{"query": q}])
        except Exception as e:
            errs.append(str(e)[:120])
            return None
        d = d[0] if isinstance(d, list) else d
        if d.get("errors"):
            errs.append("; ".join(str(x.get("message", x))[:100] for x in d["errors"][:2]))
            return None
        return ((d.get("data") or {}).get("user") or {}).get("clips")

    # Twitch has changed this argument's name before, so try the current form, then the older one
    edges = None
    for paged in (True, False):
        for crit in (f"filter:{period}", f"period:{period},sort:CREATED_AT_DESC", f"period:{period}"):
            page = ask(crit, paged=paged)
            if page is None:
                continue
            edges, seen = [], set()
            for _ in range(CLIP_PAGES):            # 100 clips a page: a busy channel makes more than that in a day
                new = [e for e in page.get("edges") or [] if e.get("node") and e["node"].get("slug") not in seen]
                edges += new
                seen |= {e["node"]["slug"] for e in new}
                after = new[-1].get("cursor") if new else None
                if not after or not (page.get("pageInfo") or {}).get("hasNextPage"):
                    break
                page = ask(crit, after)
                if page is None:                   # the rest didn't come: what's here is still good
                    break
            break
        if edges is not None:
            break
    if edges is None:
        LAST_GQL_ERROR = " | ".join(errs) or "no clip list"
        raise RuntimeError(LAST_GQL_ERROR)
    LAST_GQL_ERROR = ""
    out = []
    import calendar
    for e in edges:
        n = e["node"]
        ts = calendar.timegm(time.strptime(n["createdAt"][:19], "%Y-%m-%dT%H:%M:%S"))
        out.append({"id": str(n.get("id") or n["slug"]), "slug": n["slug"],   # same id yt-dlp uses
                    "url": n.get("url") or f"https://clips.twitch.tv/{n['slug']}",
                    "title": (n.get("title") or n["slug"]).strip(), "views": int(n.get("viewCount") or 0),
                    "duration": float(n.get("durationSeconds") or 0), "created": ts,
                    "by": ((n.get("curator") or {}).get("displayName") or ""),
                    "by_login": ((n.get("curator") or {}).get("login") or ""),
                    "game": ((n.get("game") or {}).get("name") or "")})
    return out


def clip_slug(text):
    """The clip's slug from a clip link (twitch.tv/<ch>/clip/<slug> or clips.twitch.tv/<slug>), else None."""
    m = re.search(r"(?:twitch\.tv/(?:[A-Za-z0-9_]+/)?clip/|clips\.twitch\.tv/(?:embed\?clip=)?)([A-Za-z0-9_-]+)",
                  text or "")
    return m.group(1) if m else None


def clip_from_link(text):
    """One clip, ready for the import list, from its link."""
    import calendar
    from .moments import chat as chatmod
    slug = clip_slug(text)
    if not slug:
        raise RuntimeError("That doesn't look like a Twitch clip link.")
    q = ('query{clip(slug:"%s"){id slug title viewCount createdAt durationSeconds url curator{displayName login} '
         'game{name} broadcaster{login}}}' % slug.replace('"', ""))
    n = None
    try:
        d = chatmod._gql([{"query": q}])
        d = d[0] if isinstance(d, list) else d
        n = ((d or {}).get("data") or {}).get("clip")
    except Exception as e:
        log_import(f"clip lookup failed ({e}); asking yt-dlp")
    if n:
        ch = ((n.get("broadcaster") or {}).get("login") or "twitch").lower()
        ts = calendar.timegm(time.strptime(n["createdAt"][:19], "%Y-%m-%dT%H:%M:%S"))
        c = {"id": str(n.get("id") or slug), "slug": slug, "url": f"https://clips.twitch.tv/{slug}",
             "title": (n.get("title") or slug).strip(), "views": int(n.get("viewCount") or 0),
             "duration": float(n.get("durationSeconds") or 0), "created": ts,
             "by": (n.get("curator") or {}).get("displayName") or "", "by_login": (n.get("curator") or {}).get("login") or "",
             "game": (n.get("game") or {}).get("name") or ""}
    else:
        with _ydl({}) as ydl:
            info = ydl.extract_info(f"https://clips.twitch.tv/{slug}", download=False)
        ch = (info.get("uploader_id") or info.get("channel") or "twitch").lower()
        c = {"id": str(info.get("id") or slug), "slug": slug, "url": f"https://clips.twitch.tv/{slug}",
             "title": (info.get("title") or slug).strip(), "views": int(info.get("view_count") or 0),
             "duration": float(info.get("duration") or 0), "created": info.get("timestamp") or time.time(),
             "by": info.get("creator") or "", "game": ""}
    return dict(c, kind="twitch", key=f"twitch:{c['id']}", channel=ch)


def clipper_name(text):
    """A clipper's name as typed (@name, a twitch.tv/name link, any case) -> lower-case name, or ''."""
    t = (text or "").strip().lstrip("@").strip()
    m = re.search(r"twitch\.tv/([A-Za-z0-9_]+)", t)
    return (m.group(1) if m else t).lower()


def made_by(c, who):
    """Did this person make the clip? Their Twitch login or display name, any case ('' = anyone)."""
    who = clipper_name(who)
    if not who:
        return True
    names = {(c.get("by") or "").strip().lower(), (c.get("by_login") or "").strip().lower()}
    return who in names or who.replace(" ", "") in {n.replace(" ", "") for n in names}


NO_CLIPPER = ("Twitch didn't say who made each clip this time, so 'Clipped by' can't pick them out right now. "
              "Empty it or try again later.")


def only_by(clips, who):
    """The clips this person made (Clipped by on Home). Twitch sometimes leaves out who made each clip:
    then there's nothing to go by, so say so rather than quietly finding nothing."""
    if not clipper_name(who):
        return clips
    if clips and not any(c.get("by") or c.get("by_login") for c in clips):
        raise RuntimeError(NO_CLIPPER)
    return [c for c in clips if made_by(c, who)]


def list_twitch_all(channel, hours=24, by=""):
    """Every clip in the time range, imported or not, with as much detail as Twitch gives.
    by: only the clips this person made. [{..., 'imported': bool}] newest first."""
    ch = channel_name(channel)
    cutoff = time.time() - hours * 3600
    try:
        clips = _gql_clips(ch, hours)
    except Exception as e:
        log_import(f"detailed clip list unavailable ({e}); using the basic one")
        clips, _ = list_twitch(ch, hours=hours, limit=200, include_imported=True)
    done = load_imported()
    out = []
    for c in clips:
        if c.get("created") and c["created"] < cutoff:
            continue
        c = dict(c, kind="twitch", key=f"twitch:{c['id']}", channel=ch)
        c["imported"] = c["key"] in done
        out.append(c)
    out.sort(key=lambda c: -(c.get("created") or 0))
    return only_by(out, by)


def score(c, now=None):
    """How promising a clip looks, from what Twitch tells us: views that came in fast (people shared it),
    plenty of views overall, and a length that works as a short (10-45 s). Higher is better."""
    import math
    now = now or time.time()
    views = float(c.get("views") or 0)
    hours = max(1.0, (now - float(c.get("created") or now)) / 3600)
    dur = float(c.get("duration") or 0)
    s = 1.0 * math.log1p(views) + 1.6 * math.log1p(views / hours * 24)
    if 10 <= dur <= 45:
        s += 1.2
    elif 45 < dur <= 60:
        s += 0.5
    elif 0 < dur < 6:
        s -= 1.5
    if c.get("by") and c.get("by", "").lower() != (c.get("channel") or "").lower():
        s += 0.3   # a viewer thought it was worth clipping
    return round(s, 2)


def stars(clips):
    """{key: '★★★' / '★★' / '★'} - thirds of the list by score."""
    ranked = sorted(clips, key=lambda c: -score(c))
    n = max(1, len(ranked))
    return {c["key"]: "★★★" if i < n / 5 else "★★" if i < n / 2 else "★" for i, c in enumerate(ranked)}


def pick_best(clips, n):
    """The n most promising clips you don't have yet."""
    return sorted([c for c in clips if not c.get("imported")], key=lambda c: -score(c))[:n]


def ago(ts):
    if not ts:
        return ""
    m = int((time.time() - ts) / 60)
    if m < 60:
        return f"{max(1, m)} min ago"
    if m < 48 * 60:
        return f"{m // 60} h ago"
    return f"{m // 1440} days ago"


def list_twitch(channel, hours=168, min_views=0, limit=20, include_imported=False, by=""):
    """Top clips made on the channel in the last `hours`, minus ones already imported (by: only the ones this
    person made). Returns (clips, skipped_count)."""
    ch = channel_name(channel)
    url = f"https://www.twitch.tv/{ch}/clips?filter=clips&range={twitch_range(hours)}"
    try:
        with _ydl({"extract_flat": "in_playlist", "playlistend": 400}) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        msg = str(e)
        if "does not exist" in msg.lower() or "404" in msg:
            raise RuntimeError(f"Couldn't find the Twitch channel '{ch}'.")
        raise RuntimeError(f"Couldn't get the clip list from Twitch: {msg[:300]}")
    done = load_imported()
    cutoff = time.time() - hours * 3600
    found, skipped = [], 0
    for e in info.get("entries") or []:
        if not e or not e.get("url"):
            continue
        cid = str(e.get("id") or e["url"].rstrip("/").rsplit("/", 1)[-1])
        ts = e.get("timestamp") or 0
        views = int(e.get("view_count") or 0)
        if (ts and ts < cutoff) or views < min_views:
            continue
        key = f"twitch:{cid}"
        c = {"kind": "twitch", "key": key, "id": cid, "url": e["url"], "title": (e.get("title") or cid).strip(),
             "views": views, "duration": float(e.get("duration") or 0), "created": ts, "channel": ch,
             "by": e.get("creator") or e.get("uploader") or "", "by_login": e.get("creator_id") or ""}
        if not made_by(c, by):
            continue
        if key in done and not include_imported:
            skipped += 1
            continue
        found.append(c)
    if clipper_name(by) and info.get("entries") and not any(e and (e.get("creator") or e.get("uploader")) for e in info["entries"]):
        raise RuntimeError(NO_CLIPPER)
    found.sort(key=lambda c: -c["views"])
    return found[:limit], skipped


def fetch_twitch(clip, settings, progress=None, cancel=None):
    d = clips_dir(settings) / clip["channel"]
    d.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d", time.localtime(clip["created"] or time.time()))
    tmpl = str(d / f"{stamp} {safe_filename(clip['title'], 60)} [{safe_filename(clip['id'], 40)}].%(ext)s")
    with _ydl({"format": "best[ext=mp4]/best", "outtmpl": tmpl}, progress, cancel) as ydl:
        info = ydl.extract_info(clip["url"], download=True)
        path = ydl.prepare_filename(info)
    if not os.path.exists(path):
        alt = os.path.splitext(path)[0] + ".mp4"
        if not os.path.exists(alt):
            raise RuntimeError("The download finished but the file is missing.")
        path = alt
    return path


# ------------------------------------------------------------------ VOD Scout
def vodscout_dirs():
    if paths.IS_WINDOWS:
        roaming = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return roaming / "VOD Scout"
    return Path(os.environ.get("VODSCOUT_HOME") or (Path.home() / ".vodscout" / "config"))


def vodscout_found():
    """True when there are scanned VODs to take moments from (the Find moments tab,
    or the old separate VOD Scout app)."""
    from .moments import paths as mp
    return (mp.SCANS_DIR.is_dir() and any(mp.SCANS_DIR.glob("*.json"))) or \
        (vodscout_dirs() / "settings.json").exists()


def _scan_key(path):
    # must match VOD Scout's own scan_key()
    p = Path(path).resolve()
    st = p.stat()
    return hashlib.sha1(f"{str(p).lower()}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:16]


def _vs_settings():
    try:
        return json.loads((vodscout_dirs() / "settings.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def list_vodscout(hours=168, which="ticked", top=5, limit=20):
    """Moments from VODs VOD Scout scanned in the last `hours`.
    which = 'ticked' (ticked or exported moments) or 'top' (also the `top` best of each VOD).
    Returns (clips, skipped_count)."""
    from .moments import paths as mp
    from .moments.settings import Settings as MS
    if not vodscout_found():
        raise RuntimeError("No VODs have been scanned yet. Open one on the Find moments tab first.")
    done = load_imported()
    cutoff = time.time() - hours * 3600
    found, skipped = [], 0
    vods = list(dict.fromkeys((MS().get("recent") or []) + (_vs_settings().get("recent") or [])))
    for vod in vods:
        try:
            if not os.path.exists(vod):
                continue
            key = _scan_key(vod)
            jf = mp.SCANS_DIR / f"{key}.json"
            if not jf.exists():
                jf = vodscout_dirs() / "scans" / f"{key}.json"
            if not jf.exists() or jf.stat().st_mtime < cutoff:
                continue
            data = json.loads(jf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        moments = data.get("moments") or []
        ranked = sorted(moments, key=lambda m: -(float(m.get("score") or 0) + float(m.get("word_boost") or 0)))
        best = {m.get("id") for m in ranked[:top]} if which == "top" else set()
        name = Path(vod).stem
        for m in moments:
            if not (m.get("kept") or m.get("exported") or m.get("id") in best):
                continue
            k = f"vodscout:{key}:{m.get('id')}"
            if k in done:
                skipped += 1
                continue
            why = ", ".join(r.get("label", "") for r in (m.get("reasons") or [])[:2] if r.get("label"))
            exp = m.get("exported") if m.get("exported") and os.path.exists(m["exported"]) else ""
            text = (m.get("text") or "").strip()
            found.append({"kind": "vodscout", "key": k, "vod": vod, "start": float(m["start"]), "end": float(m["end"]),
                          "exported": exp, "title": _moment_title(text, name, m["start"]), "why": why,
                          "score": float(m.get("score") or 0), "name": name, "created": jf.stat().st_mtime})
    found.sort(key=lambda c: (-c["created"], c["start"]))
    return found[:limit], skipped


def _moment_title(text, vod_name, start):
    if text:
        words = text.split()
        t = " ".join(words[:9])
        return (t[:1].upper() + t[1:]) + ("…" if len(words) > 9 else "")
    return f"{vod_name[:40]} {int(start // 3600)}:{int(start % 3600 // 60):02d}:{int(start % 60):02d}"


def fetch_vodscout(m, settings, progress=None, cancel=None):
    if m.get("exported"):
        return m["exported"]
    return cut_file(m["vod"], m["start"], m["end"], settings, m["name"], cancel)


def cut_file(source, start, end, settings, label=None, cancel=None):
    """Cut a moment out of a recording. Re-encodes so it starts on the exact frame."""
    src = Path(source)
    d = clips_dir(settings) / "From VOD Scout" / safe_filename(label or src.stem, 50)
    d.mkdir(parents=True, exist_ok=True)
    # the length is in the name too: another cut from the same place mustn't replace one a clip already uses
    out = d / (f"{safe_filename(label or src.stem, 40)} {int(start // 3600)}h{int(start % 3600 // 60):02d}m"
               f"{int(start % 60):02d}s {end - start:.1f}s.mp4")
    part = out.with_name(out.stem + ".part.mp4")
    enc = ffmpeg_tools.pick_encoder("auto")
    args = [ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(0.0, start - 3):.2f}",
            "-i", str(src), "-ss", f"{min(3.0, start):.2f}", "-t", f"{end - start:.2f}", "-map", "0:v:0", "-map", "0:a:0?",
            *ffmpeg_tools.encoder_args(enc, "high"), "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(part)]
    try:
        with tempfile.TemporaryFile() as err:      # (a pipe nobody reads fills up and stops FFmpeg)
            proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=err, creationflags=NO_WINDOW)
            while proc.poll() is None:
                if cancel and cancel.cancelled:
                    proc.kill()
                    proc.wait()
                    raise Cancelled()
                time.sleep(0.2)
            if proc.returncode != 0:
                err.seek(0)
                raise RuntimeError(f"Couldn't cut the clip: {err.read().decode(errors='replace')[-300:]}")
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
    return str(out)


def fetch(item, settings, progress=None, cancel=None):
    if item["kind"] == "twitch":
        return fetch_twitch(item, settings, progress, cancel)
    if item["kind"] == "vodmoment":
        return fetch_vod_section(item, settings, progress, cancel)
    return fetch_vodscout(item, settings, progress, cancel)


# ------------------------------------------------------------------ Twitch VODs: find the moments ourselves
def vod_id(text):
    m = re.search(r"twitch\.tv/(?:[A-Za-z0-9_]+/)?(?:videos?|v)/(\d+)", text or "")
    return m.group(1) if m else None


def vod_from_link(text):
    """A past stream (VOD) from its link, ready for the Streams window."""
    import calendar
    from .moments import chat as chatmod
    vid = vod_id(text)
    if not vid:
        raise RuntimeError("That doesn't look like a Twitch stream (VOD) link.")
    n = None
    try:
        d = chatmod._gql([{"query": 'query{video(id:"%s"){id title createdAt lengthSeconds owner{login}}}' % vid}])
        d = d[0] if isinstance(d, list) else d
        n = ((d or {}).get("data") or {}).get("video")
    except Exception as e:
        log_import(f"stream lookup failed ({e}); asking yt-dlp")
    if n:
        ts = calendar.timegm(time.strptime(n["createdAt"][:19], "%Y-%m-%dT%H:%M:%S")) if n.get("createdAt") else 0
        return {"id": vid, "url": f"https://www.twitch.tv/videos/{vid}", "title": (n.get("title") or vid).strip(),
                "duration": float(n.get("lengthSeconds") or 0), "created": ts,
                "channel": ((n.get("owner") or {}).get("login") or "twitch").lower()}
    with _ydl({}) as ydl:
        info = ydl.extract_info(f"https://www.twitch.tv/videos/{vid}", download=False)
    return {"id": vid, "url": f"https://www.twitch.tv/videos/{vid}", "title": (info.get("title") or vid).strip(),
            "duration": float(info.get("duration") or 0), "created": info.get("timestamp") or 0,
            "channel": (info.get("uploader_id") or info.get("channel") or "twitch").lower()}


def _gql_vods(ch, limit=30):
    """Past broadcasts with their dates, from Twitch's own site API."""
    import calendar
    from .moments import chat as chatmod
    q = ('query{user(login:"%s"){videos(first:%d,type:ARCHIVE,sort:TIME){edges{node{id title createdAt '
         'lengthSeconds}}}}}' % (ch.replace('"', ""), limit))
    d = chatmod._gql([{"query": q}])
    d = d[0] if isinstance(d, list) else d
    user = ((d or {}).get("data") or {}).get("user") or {}
    out = []
    for e in ((user.get("videos") or {}).get("edges") or []):
        n = e["node"]
        ts = calendar.timegm(time.strptime(n["createdAt"][:19], "%Y-%m-%dT%H:%M:%S")) if n.get("createdAt") else 0
        out.append({"id": str(n["id"]), "url": f"https://www.twitch.tv/videos/{n['id']}",
                    "title": (n.get("title") or n["id"]).strip(), "duration": float(n.get("lengthSeconds") or 0),
                    "created": ts, "channel": ch})
    return out


def list_vods(channel, hours=168, limit=10):
    ch = channel_name(channel)
    try:
        vods = _gql_vods(ch, max(limit, 10))
        if vods:
            cutoff = time.time() - hours * 3600
            return [v for v in vods if not v["created"] or v["created"] >= cutoff][:limit]
    except Exception as e:
        log_import(f"stream list from Twitch's API failed ({e}); asking yt-dlp")
    url = f"https://www.twitch.tv/{ch}/videos?filter=archives&sort=time"
    with _ydl({"extract_flat": "in_playlist", "playlistend": 40}) as ydl:
        info = ydl.extract_info(url, download=False)
    cutoff = time.time() - hours * 3600
    out = []
    for e in info.get("entries") or []:
        if not e or not e.get("url"):
            continue
        ts = e.get("timestamp") or 0
        if ts and ts < cutoff:
            continue
        vid = str(e.get("id") or "").lstrip("v")
        out.append({"id": vid, "url": e["url"], "title": (e.get("title") or vid).strip(),
                    "duration": float(e.get("duration") or 0), "created": ts, "channel": ch})
    return out[:limit]


_SCAN_LOCKS = {}
_SCAN_LOCKS_GUARD = threading.Lock()


@contextlib.contextmanager
def _turn(key, cancel=None, waiting=None):
    """One at a time per key. Waiting for the other one can be stopped too."""
    with _SCAN_LOCKS_GUARD:
        lock = _SCAN_LOCKS.setdefault(key, threading.Lock())
    if not lock.acquire(blocking=False):
        if waiting:
            waiting()
        while not lock.acquire(timeout=0.3):
            if cancel and cancel.cancelled:
                raise Cancelled()
    try:
        yield
    finally:
        lock.release()


def scan_vod(vod, progress=None, cancel=None):
    """One at a time per stream: a second job on the same stream (say Highlights straight after Find the best
    moments) waits for the first and then reuses its scan instead of fighting over the same files."""
    with _turn(vod["id"], cancel, lambda: progress and progress(
            0.0, "Waiting for the other job on this stream to finish listening…")):
        return _scan_vod(vod, progress, cancel)


def _scan_vod(vod, progress=None, cancel=None):
    """Find the clippable moments in a Twitch VOD without downloading the video: its
    audio (loudness + laughing/screaming/explosions) and its chat replay. The scan is
    saved, so each VOD is only listened to once."""
    from .moments import analysis as A
    from .moments import paths as mp
    p = progress or (lambda f, m: None)
    d = paths.WORK_DIR / "vods"
    d.mkdir(parents=True, exist_ok=True)
    audio = d / f"twitch-{vod['id']}.m4a"
    if not audio.exists():
        tmpl = str(d / f"twitch-{vod['id']}.%(ext)s")
        with _ydl({"format": "Audio_Only/audio_only/bestaudio/worst", "outtmpl": tmpl},
                  lambda f, m: p(0.4 * f, f"Downloading the stream's sound ({int(f * 100)}%)"), cancel) as ydl:
            info = ydl.extract_info(vod["url"], download=True)
            got = Path(ydl.prepare_filename(info))
        if got != audio:
            os.replace(got, audio)
    scan = A.Scan(str(audio))
    if scan.exists() and scan.load():
        then = float(scan.meta.get("vod_duration") or scan.meta.get("duration") or 0)
        if not then or float(vod.get("duration") or 0) <= then + 300:
            if "twitch_vod" not in scan.meta or scan.meta.get("chat_failed"):   # stopped, or no answer, last time
                _scan_chat(vod, scan, p, cancel)
            return scan
        log.info("stream %s has grown since it was listened to: once more", vod["id"])     # it was still live
        audio.unlink(missing_ok=True)
        return _scan_vod(vod, progress, cancel)
    mp.ensure_dirs()
    scan = A.run_scan(str(audio), 0, use_motion=False,
                      progress=lambda f, m="": p(0.4 + 0.5 * f, m or "Listening for reactions…"),
                      cancel=lambda: bool(cancel and cancel.cancelled))
    _scan_chat(vod, scan, p, cancel)
    return scan


def _scan_chat(vod, scan, p, cancel=None):
    """The stream's chat, into its scan. When Twitch doesn't answer, the next go asks again."""
    from .moments import chat as chatmod
    scan.meta.pop("chat_failed", None)
    try:
        p(0.92, "Getting the chat replay…")
        msgs = chatmod.fetch_twitch(vod["id"], vod.get("duration"), cancel=lambda: bool(cancel and cancel.cancelled))
        scan.set_chat(msgs, "twitch")
    except Cancelled:
        raise
    except Exception as e:
        log.info("chat replay for %s: %s", vod["id"], e)
        scan.meta["chat_failed"] = True
    scan.meta["twitch_vod"] = vod["id"]
    scan.meta["vod_duration"] = float(vod.get("duration") or 0)
    scan.meta["title"] = vod["title"]
    scan.save()


def vod_moments(vod, count=5, length="short", progress=None, cancel=None, skip_got=True, judge=True, topic="",
                preset="funny"):
    """The best moments in one past stream. Candidates come from its sound and chat (the video isn't
    downloaded); the top ones then get their words written down (with a few seconds either side, so the cuts
    land where lines start and end) and an AI rating (moments/judge.py), then a 0-99 score from hook, payoff,
    chat and audio (moments/best.py). `length`: 'short' (15-30 s), 'medium' (30-60 s), 'long' (1-3 min) or
    seconds. `topic`: only moments about this ("the boss fight", "when chat trolls him").
    Returns import items, best first, minus ones already got and overlapping ones."""
    from .moments import analysis as A
    from .moments import best as B
    from .moments import judge as J
    p = progress or (lambda f, m: None)
    spec = B.length_spec(length)
    topic = (topic or "").strip()
    scan = scan_vod(vod, lambda f, m: p(0.8 * (f or 0), m), cancel)
    sig = A.Signals(scan)
    weights = A.PRESETS.get(preset) or A.PRESETS["funny"]
    extra = 0.5 * B.clip_requests(sig)
    if topic:
        extra = extra + 0.6 * B.topic_curve(scan, sig, topic)
    score = sig.combined(weights) + extra
    pool = max(12, count * (5 if topic else 3))
    ms = sorted(A.find_moments(scan, sig, weights, length=spec["target"], count=pool, extra=extra,
                               max_len=spec["max"]), key=lambda m: -A.total_score(m))
    done = load_imported()
    if skip_got:
        ms = [m for m in ms if f"vodmoment:{vod['id']}:{int(m['start'] // 20)}" not in done]
    cands = ms[:max(8, min(40 if topic else 30, pool))]
    B.prepare(scan, sig, score, cands)
    stop = lambda: bool(cancel and cancel.cancelled)
    if judge and cands:
        try:
            J.listen(scan, cands, lambda f, m: p(0.8 + 0.09 * f, m), stop, pad=J.PAD)
        except Cancelled:
            raise
        except Exception as e:
            log.info("moment words skipped: %s", e)
    for m in cands:
        B.snap(m, spec)
    A.apply_words(cands, weights, ",".join(B.topic_words(topic)))
    if judge and cands:
        try:
            J.rate(scan, cands, lambda f, m: p(0.89 + 0.1 * f, m), stop, vod.get("title", ""), topic)
        except Cancelled:
            raise
        except Exception as e:
            log.info("AI judge skipped: %s", e)
    if topic:
        for m in cands:
            m["fit"] = B.topic_fit(m, topic, J.chat_excerpt(scan.chat, m["start"], m["end"], 30))
    B.finalize(cands, topic)
    cands = B.dedupe(cands)
    out = []
    for m in cands:
        if topic and m.get("fit") is not None and m["fit"] < 0.15 and len(out) >= 1:
            continue                          # clearly not about it (the best one always comes back)
        st0 = float(m.get("start0", m["start"]))
        key = f"vodmoment:{vod['id']}:{int(st0 // 20)}"
        st = float(m["start"])
        out.append({"kind": "vodmoment", "key": key, "vod_id": vod["id"], "url": vod["url"],
                    "channel": vod["channel"], "start": st, "end": float(m["end"]), "name": vod["title"][:40],
                    "title": f"{vod['title'][:40]} {int(st // 3600)}:{int(st % 3600 // 60):02d}:{int(st % 60):02d}",
                    "why": J.why(m), "score": float(m["final"]), "score99": m["score99"], "parts": m["parts"],
                    "ai": m.get("ai"), "peak": float(m.get("peak", st)), "topic": topic, "length": spec["key"],
                    "text": (m.get("text") or "")[:300], "created": vod.get("created", 0), "views": 0})
        if len(out) >= count:
            break
    return out


def vod_scanned(vod):
    from .moments import analysis as A
    audio = paths.WORK_DIR / "vods" / f"twitch-{vod['id']}.m4a"
    return audio.exists() and A.Scan(str(audio)).exists()


def download_vod(vod, settings, progress=None, cancel=None):
    """The whole past stream as a video file (for picking moments by hand in Find moments)."""
    d = clips_dir(settings) / vod["channel"] / "Streams"
    d.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d", time.localtime(vod.get("created") or time.time()))
    tmpl = str(d / f"{stamp} {safe_filename(vod['title'], 60)} [{vod['id']}].%(ext)s")
    with _ydl({"format": "best[height<=1080]/best", "outtmpl": tmpl}, progress, cancel) as ydl:
        info = ydl.extract_info(vod["url"], download=True)
        path = ydl.prepare_filename(info)
    if not os.path.exists(path):
        alt = os.path.splitext(path)[0] + ".mp4"
        if not os.path.exists(alt):
            raise RuntimeError("The download finished but the file is missing.")
        path = alt
    return path


def list_vod_moments(channel, hours=168, per_vod=5, limit=20, length="short", progress=None, cancel=None, topic=""):
    """The best moments from the channel's VODs in the time range, minus ones already
    imported. Returns (moments, skipped)."""
    p = progress or (lambda f, m: None)
    vods = list_vods(channel, hours)
    if not vods:
        return [], 0
    found, skipped = [], 0
    for i, v in enumerate(vods):
        if cancel and cancel.cancelled:
            raise Cancelled()
        found += vod_moments(v, count=per_vod, length=length, cancel=cancel, skip_got=True, topic=topic,
                             progress=lambda f, m, i=i: p((i + (f or 0)) / len(vods), f"Stream {i + 1} of {len(vods)}: {m}"))
    found.sort(key=lambda m: -m["score"])
    return found[:limit], skipped


def fetch_vod_section(item, settings, progress=None, cancel=None):
    """Download just the moment from the VOD (video and sound). Two jobs wanting the same moment take turns;
    the second gets the file the first made."""
    with _turn("section:" + item["key"], cancel):
        return _fetch_vod_section(item, settings, progress, cancel)


def _fetch_vod_section(item, settings, progress=None, cancel=None):
    from yt_dlp.utils import download_range_func
    d = clips_dir(settings) / item["channel"] / "From VODs"
    d.mkdir(parents=True, exist_ok=True)
    s, e = item["start"], item["end"]
    # the stream and the length are in the name too: a file that's there already is used again as it is
    base = (safe_filename(item["name"], 45) + f" {int(s // 3600)}h{int(s % 3600 // 60):02d}m{int(s % 60):02d}s "
            f"{e - s:.0f}s [{item.get('vod_id') or ''}]")
    opts = {"format": "best[height<=1080]/best", "outtmpl": str(d / f"{base}.%(ext)s"),
            "download_ranges": download_range_func(None, [(s, e)]), "force_keyframes_at_cuts": True}
    with _ydl(opts, progress, cancel) as ydl:
        info = ydl.extract_info(item["url"], download=True)
        path = ydl.prepare_filename(info)
    if not os.path.exists(path):
        alt = os.path.splitext(path)[0] + ".mp4"
        if not os.path.exists(alt):
            raise RuntimeError("The download finished but the file is missing.")
        path = alt
    return path


# ------------------------------------------------------------------ chat for a clip (for the TTS lines)
def clip_chat(slug, duration, cancel=None):
    """The chat messages shown during a Twitch clip, with times relative to the clip's
    start: [(seconds, user, text, colour)]. Empty when the VOD is gone."""
    from .moments import chat as chatmod
    q = [{"query": 'query{clip(slug:"%s"){videoOffsetSeconds durationSeconds video{id}}}' % slug.replace('"', "")}]
    d = chatmod._gql(q)
    d = d[0] if isinstance(d, list) else d
    clip = ((d.get("data") or {}).get("clip")) or {}
    vid = (clip.get("video") or {}).get("id")
    off = clip.get("videoOffsetSeconds")
    if not vid or off is None:
        return [], None
    return vod_chat(vid, float(off), float(duration), cancel), vid


def vod_chat(vid, start, duration, cancel=None, lead=25.0):
    """Chat between start-lead and start+duration of a VOD (the lead catches messages
    that were still waiting to be read out when the clip starts)."""
    from .moments import chat as chatmod
    out, seen, offset = [], set(), max(0.0, start - lead)
    end = start + duration
    while offset < end:
        if cancel and cancel.cancelled:
            raise Cancelled()
        body = [{"operationName": "VideoCommentsByOffsetOrCursor",
                 "variables": {"videoID": str(vid), "contentOffsetSeconds": int(offset)},
                 "extensions": {"persistedQuery": {"version": 1, "sha256Hash": chatmod.COMMENTS_HASH}}}]
        d = chatmod._gql(body)
        d = d[0] if isinstance(d, list) else d
        video = ((d.get("data") or {}).get("video")) or {}
        got = video.get("comments") or {}
        edges = got.get("edges") or []
        last = offset
        for e in edges:
            n = e.get("node") or {}
            if n.get("id") in seen:
                continue
            seen.add(n.get("id"))
            t = float(n.get("contentOffsetSeconds") or 0)
            last = max(last, t)
            if t > end:
                continue
            msg = n.get("message") or {}
            text = "".join(fr.get("text") or "" for fr in msg.get("fragments") or [])
            user = ((n.get("commenter") or {}).get("displayName")) or ""
            colour = msg.get("userColor") or ""
            out.append((t - start, user, text, colour))
        if not edges or (got.get("pageInfo") or {}).get("hasNextPage") is False:
            break
        # a second with more messages than fit in one answer: step past it, or the rest never comes
        offset = last if int(last) > int(offset) else int(offset) + 1
    out.sort()
    return out


def log_import(msg):
    log.info("import: %s", msg)


def clip_details(slug):
    """{'by', 'game', 'views'} for one clip, from Twitch."""
    from .moments import chat as chatmod
    d = chatmod._gql([{"query": 'query{clip(slug:"%s"){viewCount curator{displayName} game{name}}}'
                       % slug.replace('"', "")}])
    d = d[0] if isinstance(d, list) else d
    c = ((d.get("data") or {}).get("clip")) or {}
    return {"by": (c.get("curator") or {}).get("displayName") or "", "game": (c.get("game") or {}).get("name") or "",
            "views": int(c.get("viewCount") or 0)}


def clip_position(slug):
    """(vod_id, seconds into the VOD) for a Twitch clip, or (None, None)."""
    from .moments import chat as chatmod
    try:
        d = chatmod._gql([{"query": 'query{clip(slug:"%s"){videoOffsetSeconds video{id}}}' % slug.replace('"', "")}])
        d = d[0] if isinstance(d, list) else d
        c = ((d.get("data") or {}).get("clip")) or {}
        vid = (c.get("video") or {}).get("id")
        return (vid, float(c["videoOffsetSeconds"])) if vid and c.get("videoOffsetSeconds") is not None else (None, None)
    except Exception:
        return None, None


def drop_overlaps(moments, clips):
    """Skip stream moments that people already clipped."""
    spans = {}
    for c in clips:
        vid, off = clip_position(c["url"].rstrip("/").rsplit("/", 1)[-1])
        if vid:
            spans.setdefault(str(vid), []).append((off, off + (c.get("duration") or 30)))
    out = []
    for m in moments:
        over = any(min(m["end"], b) - max(m["start"], a) > 0.4 * (m["end"] - m["start"])
                   for a, b in spans.get(str(m["vod_id"]), []))
        if not over:
            out.append(m)
    return out
