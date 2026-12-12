"""Post text (title, caption, hashtags) for a clip. Written by a free AI that needs no key or sign-up
(Pollinations), or by Google's Gemini if you've added a Gemini key; if neither answers, a simple suggestion
made from the clip itself."""
import json
import re
import urllib.request

KEY_URL = "https://aistudio.google.com/apikey"
MODELS = ("gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash")


def _spoken(project, limit=1800):
    words = [w for w in ((project.get("transcript") or {}).get("words") or []) if w.get("type", "word") == "word"]
    spk = (project.get("transcript") or {}).get("speakers") or {}
    out, cur = [], None
    for w in words:
        who = (spk.get(w.get("spk")) or {}).get("name") or w.get("spk") or ""
        if who != cur:
            out.append(f"\n{who}: ")
            cur = who
        out.append(str(w.get("w", "")) + " ")
    return "".join(out).strip()[:limit]


def suggest_local(project):
    """No AI: the clip's own title, its punchiest line as the caption, and tags from the game."""
    o = project.get("origin") or {}
    title = (project.get("title") or project.get("name") or "").strip()
    words = [w for w in ((project.get("transcript") or {}).get("words") or []) if w.get("type", "word") == "word"]
    text = " ".join(str(w.get("w", "")) for w in words)
    lines = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if 3 <= len(s.split()) <= 14]
    caption = (max(lines, key=lambda s: s.count("!") * 3 + s.count("?") * 2 + len(s) / 40) if lines else title)
    tags = ["#gaming", "#funny", "#shorts"]
    game = (o.get("game") or "").strip()
    if game:
        tags.insert(0, "#" + re.sub(r"[^A-Za-z0-9]", "", game.title())[:30])
    ch = (project.get("twitch") or {}).get("channel")
    if ch:
        tags.insert(1, "#" + ch.replace("_", ""))
    return {"title": title[:90], "caption": f'"{caption.strip()}"' if caption != title else title,
            "hashtags": " ".join(dict.fromkeys(tags))}


def _prompt(project):
    o = project.get("origin") or {}
    return (
        "You write post text for short vertical gaming clips from a Twitch streamer (YouTube Shorts, TikTok, "
        "Instagram Reels). From the transcript below, write:\n"
        "- title: under 60 characters, punchy, makes people want to watch, no clickbait lies, no emojis at the "
        "start\n- caption: one or two short lines for TikTok/Instagram, can quote the funniest line\n"
        "- hashtags: 4 to 6 relevant hashtags in one string\n"
        "Reply with JSON only: {\"title\": ..., \"caption\": ..., \"hashtags\": ...}\n\n"
        f"Clip's current title: {project.get('title') or project.get('name')}\n"
        f"Game: {o.get('game') or 'unknown'}\n"
        f"Transcript:\n{_spoken(project)}")


def _parse(text):
    text = text[text.index("{"):text.rindex("}") + 1]
    out = json.loads(text)
    res = {k: str(out.get(k) or "").strip() for k in ("title", "caption", "hashtags")}
    if isinstance(out.get("hashtags"), list):
        res["hashtags"] = " ".join(str(h) for h in out["hashtags"])
    if not res["title"]:
        raise ValueError("no title")
    return res


def generate_free(project, timeout=40):
    """No key, no sign-up: Pollinations' free text AI. Raises RuntimeError if it doesn't answer."""
    prompt = _prompt(project)
    last = ""
    body = json.dumps({"model": "openai", "messages": [{"role": "user", "content": prompt}],
                       "response_format": {"type": "json_object"}, "private": True}).encode()
    try:
        req = urllib.request.Request("https://text.pollinations.ai/openai", data=body,
                                     headers={"Content-Type": "application/json", "User-Agent": "ReelStudio"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8"))
        return _parse(d["choices"][0]["message"]["content"])
    except Exception as e:
        last = str(e)
    try:   # the simple form of the same service
        import urllib.parse
        url = "https://text.pollinations.ai/" + urllib.parse.quote(prompt[:3500]) + "?json=true&private=true"
        req = urllib.request.Request(url, headers={"User-Agent": "ReelStudio"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return _parse(r.read().decode("utf-8"))
    except Exception as e:
        last = str(e)
    raise RuntimeError(f"The free AI didn't answer ({last[:120]})")


def generate(project, key, timeout=30):
    """Ask Gemini for a title, caption and hashtags. Raises RuntimeError with a plain reason."""
    prompt = _prompt(project)
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                       "generationConfig": {"temperature": 0.9, "responseMimeType": "application/json"}}).encode()
    last = ""
    for model in MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")[:300]
            if e.code in (400, 401, 403) and "API key" in msg:
                raise RuntimeError("Google didn't accept the Gemini key. Check it in Settings → General.")
            last = f"{e.code}: {msg}"
            continue   # try an older model name
        except Exception as e:
            last = str(e)
            continue
        try:
            return _parse(data["candidates"][0]["content"]["parts"][0]["text"])
        except Exception:
            last = "Gemini's answer wasn't readable."
    raise RuntimeError(f"Couldn't get an answer from Gemini ({last[:200]})")
