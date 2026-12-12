"""Chat replays: Twitch (fetched or TwitchDownloader JSON) and YouTube (yt-dlp live_chat.json).

Everything is reduced to a list of (seconds_into_vod, text).
"""
import json
import re
import time
import urllib.request

from .util import Cancelled, log

FUNNY = {"kekw", "kek", "kekl", "kekwait", "lul", "lulw", "omegalul", "icant", "lmao", "lmfao", "lol", "lolw",
         "xd", "xdd", "pepelaugh", "dead", "💀", "😂", "🤣", "lmaoo", "lmaooo", "hahaha", "haha", "ahaha", "pffft",
         "omegakek", "classic", "aware", "clueless", ":face-with-tears-of-joy:", ":rolling-on-the-floor-laughing:",
         "jaja", "jajaja", "kekwlaugh", "lolol", "ded", "skull"}
HYPE = {"pog", "pogchamp", "poggers", "pogu", "poggies", "w", "ww", "www", "ez", "gg", "holy", "omg", "wtf", "insane",
        "clean", "monkas", "monkaw", "wow", "ayo", "nooo", "noway", "letsgo", "lets", "huge", "goated", "cracked",
        "🔥", "😱", "😮", "widepeepohappy", "ezclap", "clap", "sheesh", "wowee", "nuts", "peepoclap", "hypers"}
CLIP_RX = re.compile(r"\bclip+(ed|ping)?\b|\bclip (it|that)\b", re.I)
WORD_RX = re.compile(r"[\w:'-]+|[^\w\s]", re.UNICODE)


def classify(text):
    """Returns (funny, hype, clip) flags for one message."""
    t = text.lower()
    words = set(WORD_RX.findall(t))
    funny = bool(words & FUNNY) or bool(re.search(r"\b(a?ha){2,}|\b(lo)+l\b|😂|🤣|💀", t))
    hype = bool(words & HYPE) or "!!!" in t or bool(re.search(r"\bno+ ?wa+y\b|\blet'?s go+\b|\bw+\b$", t))
    clip = bool(CLIP_RX.search(t))
    return funny, hype, clip


# --------------------------------------------------------------------------- files
def load_file(path):
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        text = f.read()
    head = text[:20000]
    if "replayChatItemAction" in head or "videoOffsetTimeMsec" in head:
        return _ytdlp_live_chat(text.splitlines())
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return _plain_text(text.splitlines())
    if isinstance(data, dict) and "comments" in data:
        return _twitchdownloader(data)
    raise ValueError("Didn't recognise this chat file. Use a TwitchDownloader chat .json, "
                     "a yt-dlp .live_chat.json, or a text file with one 'H:MM:SS message' per line.")


def _twitchdownloader(data):
    out = []
    for c in data.get("comments", []):
        t = c.get("content_offset_seconds")
        msg = c.get("message") or {}
        body = msg.get("body")
        if body is None:
            body = "".join((fr.get("text") or "") for fr in msg.get("fragments") or [])
        if t is not None:
            out.append((float(t), body or ""))
    out.sort()
    return out


def _ytdlp_live_chat(f):
    out = []
    for line in f:
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        rep = d.get("replayChatItemAction") or {}
        try:
            t = int(rep.get("videoOffsetTimeMsec") or d.get("videoOffsetTimeMsec") or 0) / 1000.0
        except ValueError:
            continue
        for act in rep.get("actions", []):
            item = (act.get("addChatItemAction") or {}).get("item") or {}
            r = item.get("liveChatTextMessageRenderer") or item.get("liveChatPaidMessageRenderer")
            if not r:
                continue
            parts = []
            for run_ in (r.get("message") or {}).get("runs", []):
                if "text" in run_:
                    parts.append(run_["text"])
                elif "emoji" in run_:
                    sc = (run_["emoji"].get("shortcuts") or [""])[0]
                    parts.append(" " + sc + " ")
            out.append((t, "".join(parts)))
    out.sort()
    return out


def _plain_text(f):
    from .util import parse_time
    out = []
    rx = re.compile(r"^\s*\[?(\d+:\d{2}(?::\d{2})?(?:\.\d+)?)\]?\s+(.*)$")
    for line in f:
        m = rx.match(line)
        if m:
            t = parse_time(m.group(1))
            if t is not None:
                out.append((t, m.group(2)))
    if not out:
        raise ValueError("No timestamped lines found in that text file.")
    out.sort()
    return out


# --------------------------------------------------------------------------- Twitch
GQL = "https://gql.twitch.tv/gql"
CLIENT_ID = "kd1unb4b3q4t58fwlpcbzcbnm76a8fp"
COMMENTS_HASH = "b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a"


def twitch_vod_id(text):
    m = re.search(r"(?:videos/|^v?)(\d{6,})", (text or "").strip())
    return m.group(1) if m else None


def _gql(body):
    req = urllib.request.Request(GQL, data=json.dumps(body).encode(), method="POST",
                                 headers={"Client-ID": CLIENT_ID, "Content-Type": "text/plain;charset=UTF-8",
                                          "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_twitch(vod, duration=None, progress=None, cancel=None):
    """Downloads a Twitch VOD's chat replay by stepping through it by time offset."""
    vid = twitch_vod_id(vod)
    if not vid:
        raise ValueError("That doesn't look like a Twitch VOD link (twitch.tv/videos/1234567890).")
    out, seen, offset, stuck = [], set(), 0, 0
    while True:
        if cancel and cancel():
            raise Cancelled()
        body = [{"operationName": "VideoCommentsByOffsetOrCursor",
                 "variables": {"videoID": vid, "contentOffsetSeconds": int(offset)},
                 "extensions": {"persistedQuery": {"version": 1, "sha256Hash": COMMENTS_HASH}}}]
        for attempt in range(4):
            try:
                d = _gql(body)
                break
            except Exception as e:
                if attempt == 3:
                    raise RuntimeError(f"Twitch didn't send the chat ({e}).") from e
                time.sleep(1.5 * (attempt + 1))
        d = d[0] if isinstance(d, list) else d
        if d.get("errors"):
            raise RuntimeError("Twitch refused the chat request: " + str(d["errors"][0].get("message")))
        video = (d.get("data") or {}).get("video")
        if video is None:
            raise RuntimeError("Twitch says that VOD doesn't exist or is subscriber-only/deleted.")
        comments = video.get("comments") or {}
        edges = comments.get("edges") or []
        last = offset
        for e in edges:
            n = e.get("node") or {}
            cid = n.get("id")
            if cid in seen:
                continue
            seen.add(cid)
            t = float(n.get("contentOffsetSeconds") or 0)
            frs = (n.get("message") or {}).get("fragments") or []
            out.append((t, "".join(fr.get("text") or "" for fr in frs)))
            last = max(last, t)
        if progress and duration:
            progress(min(1.0, last / duration))
        has_next = (comments.get("pageInfo") or {}).get("hasNextPage")
        if not edges or not has_next:
            break
        if int(last) <= int(offset):
            stuck += 1
            offset = int(offset) + 1 + stuck  # very busy second: step past it
        else:
            stuck = 0
            offset = int(last)
    out.sort()
    log.info("Fetched %d chat messages for VOD %s", len(out), vid)
    return out
