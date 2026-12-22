"""Post text (title, caption, hashtags) for a clip, written by an AI: Google's Gemini with your own (free) key if
you've put one in, otherwise Pollinations' free service, which needs none but isn't always there. Either way the
clip's title, game and what was said in it are sent to that service. Three prompt styles to pick from, or your own prompt (which the AI can also write for you).
If the AI doesn't answer, a simple suggestion is made from the clip itself."""
import json
import re
import time
import urllib.request

from .util import log

KEY_URL = "https://aistudio.google.com/apikey"
MODELS = ("gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash")   # first that answers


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


PRESETS = {
    "funny": ("😂 Funny and punchy",
              "You write post text for short vertical gaming clips from a Twitch streamer (YouTube Shorts, TikTok, "
              "Instagram Reels). Write:\n- title: under 60 characters, punchy and funny, makes people want to watch, "
              "no clickbait lies, no emojis at the start\n- caption: one or two short lines, can quote the funniest "
              "line\n- hashtags: 4 to 6 relevant hashtags in one string"),
    "hook": ("🪝 Curiosity hook",
             "You write post text for short vertical gaming clips. Write:\n- title: under 55 characters that sets up "
             "what happens without giving away the ending (a question or 'wait for it' style is fine, but stay "
             "honest)\n- caption: one line that makes people watch to the end\n- hashtags: 4 to 6 hashtags in one "
             "string, mixing the game with broad ones like #gaming"),
    "clean": ("🧼 Short and clean",
              "You write post text for short vertical gaming clips. Keep it minimal and plain: \n- title: under 40 "
              "characters, describes the moment, no emojis, no hype words\n- caption: a few words, or the clip's "
              "best quote\n- hashtags: 3 hashtags in one string"),
}
DEFAULT_PRESET = "funny"


def _prompt(project, style=None, custom=""):
    o = project.get("origin") or {}
    head = custom.strip() if style == "custom" and custom.strip() else PRESETS.get(style or DEFAULT_PRESET,
                                                                                   PRESETS[DEFAULT_PRESET])[1]
    return (head + "\n\nReply with JSON only: {\"title\": ..., \"caption\": ..., \"hashtags\": ...}\n\n"
            f"Clip's current title: {project.get('title') or project.get('name')}\n"
            f"Channel: {(project.get('twitch') or {}).get('channel') or 'unknown'}\n"
            f"Game: {o.get('game') or 'unknown'}\n"
            f"Transcript (who said what):\n{_spoken(project)}")


def _parse(text):
    text = text[text.index("{"):text.rindex("}") + 1]
    out = json.loads(text)
    res = {k: str(out.get(k) or "").strip() for k in ("title", "caption", "hashtags")}
    if isinstance(out.get("hashtags"), list):
        res["hashtags"] = " ".join(str(h) for h in out["hashtags"])
    if not res["title"]:
        raise ValueError("no title")
    return res


MODELS_FREE = ("gemini", "openai")    # Gemini first; another free model if Gemini is busy


_free = {"off_until": 0.0, "why": ""}      # the free service turned us away: not asked again for a while


def own_key():
    from . import paths
    from .util import load_json
    d = load_json(paths.SETTINGS_FILE, {})
    return ((d.get("api_keys") or {}).get("gemini") or "").strip() if isinstance(d, dict) else ""


def service():
    """What the window says about it."""
    key = bool(own_key())
    return {"key": key, "key_url": KEY_URL, "to": "Google" if key else "pollinations.ai",
            "problem": "" if key else _free["why"]}


def _ask(prompt, json_mode=True, timeout=40):
    """(the AI's answer, who answered): Gemini with your key, else the free service. RuntimeError if neither did."""
    key, why = own_key(), ""
    if key:
        try:
            return _gemini(prompt, key, json_mode, timeout), "Gemini"
        except RuntimeError as e:
            why = str(e)
            log.info("Gemini with your key: %s", why)
    if time.time() < _free["off_until"]:
        raise RuntimeError(why or _free["why"])
    try:
        out = _ask_free(prompt, json_mode, timeout)
        _free["why"] = ""
        return out
    except RuntimeError as e:
        log.info("free AI: %s", e)
        raise RuntimeError(why or str(e))


def _ask_free(prompt, json_mode, timeout):
    """Pollinations' free AI (no key). Gemini, then a fallback model, then the simple GET form."""
    import urllib.error
    import urllib.parse
    last = ""
    for model in MODELS_FREE:
        body = {"model": model, "messages": [{"role": "user", "content": prompt}], "private": True}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            req = urllib.request.Request("https://text.pollinations.ai/openai", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "User-Agent": "ReelStudio"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.loads(r.read().decode("utf-8"))
            return d["choices"][0]["message"]["content"], ("Gemini" if model == "gemini" else "a free AI")
        except urllib.error.HTTPError as e:
            last = f"{model}: {e}"
            if e.code in (401, 402, 403):          # it wants a key now: asking again won't help
                _free.update(off_until=time.time() + 1800, why="The free AI isn't letting anyone in without a key "
                                                              "at the moment")
                raise RuntimeError(_free["why"])
        except Exception as e:
            last = f"{model}: {e}"
    try:
        url = ("https://text.pollinations.ai/" + urllib.parse.quote(prompt[:3500]) + "?model=gemini&private=true"
               + ("&json=true" if json_mode else ""))
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ReelStudio"}),
                                    timeout=timeout) as r:
            return r.read().decode("utf-8"), "Gemini"
    except Exception as e:
        last = str(e)
    _free["why"] = "The free AI didn't answer last time"
    raise RuntimeError(f"The free AI didn't answer ({last[:120]})")


def write(project, style=None, custom=""):
    """(text dict, who wrote it). Never raises: falls back to a simple suggestion from the clip."""
    try:
        text, who = _ask(_prompt(project, style, custom))
        return _parse(text), who
    except Exception:
        try:   # one more go - the free service is sometimes busy for a moment
            if time.time() < _free["off_until"]:
                raise
            time.sleep(4)
            text, who = _ask(_prompt(project, style, custom))
            return _parse(text), who
        except Exception:
            return suggest_local(project), ""


def make_prompt(idea):
    """Write a custom prompt from a short description of the style you want."""
    ask = ("Write a prompt for an AI that writes post text (a title, a caption and hashtags) for short vertical "
           "gaming clips from a Twitch streamer. The style the streamer wants: \"" + idea.strip()[:400] + "\".\n"
           "The prompt should start 'You write post text for short vertical gaming clips' and list exactly what to "
           "write for title, caption and hashtags (lengths, tone, emojis or not). Under 90 words. Reply with the "
           "prompt only, no quotes or explanation.")
    text, _ = _ask(ask, json_mode=False)
    return text.strip().strip('"').strip()


def generate_free(project, timeout=40):
    """Older name: the free AI with the default style."""
    return _parse(_ask(_prompt(project), timeout=timeout)[0])


def _gemini(prompt, key, json_mode=True, timeout=30):
    """Google's Gemini with your own key. Raises RuntimeError with a plain reason."""
    import urllib.error
    conf = {"temperature": 0.9}
    if json_mode:
        conf["responseMimeType"] = "application/json"
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}], "generationConfig": conf}).encode()
    last = ""
    for model in MODELS:
        req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                     data=body, headers={"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
            return "".join(x.get("text") or "" for x in data["candidates"][0]["content"]["parts"])
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")[:300]
            if e.code in (400, 401, 403) and "api key" in msg.lower():
                raise RuntimeError("Google didn't accept the Gemini key - check it under Post text")
            last = f"{e.code}: {msg}"           # that model isn't there (any more) or is full: the next one
        except (KeyError, IndexError, TypeError, ValueError):
            last = "its answer wasn't readable"
        except Exception as e:
            last = str(e)
    raise RuntimeError(f"Couldn't get an answer from Gemini ({last[:200]})")


def generate(project, key, timeout=30):
    """A title, caption and hashtags from Gemini (the classic editor)."""
    return _parse(_gemini(_prompt(project), key, True, timeout))


# ------------------------------------------------------------------ A/B titles
def _same(a, b):
    norm = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
    return norm(a) == norm(b)


def _local_titles(main, n):
    """No AI: small rewordings of the main title, so every channel still gets its own."""
    m = main.strip().rstrip(".!?")
    out = []
    for t in (f"{m}!", f"{m} 😂", f"Wait for it... {m[0].lower() + m[1:] if m else m}", f"{m} (wait for the end)",
              f"I can't believe this: {m}", f"{m}?!", f"POV: {m}"):
        if len(out) >= n:
            break
        if not any(_same(t, x) for x in out + [main]):
            out.append(t[:100])
    return out


def title_variants(project, main, n, timeout=40):
    """n titles for the other A/B versions: close to `main` (same moment, same tone) but each worded differently.
    Never raises - falls back to simple rewordings. Returns (titles, who wrote them)."""
    main = (main or "").strip()
    if n <= 0:
        return [], ""
    o = project.get("origin") or {}
    prompt = ("You write titles for short vertical gaming clips (YouTube Shorts, TikTok, Reels). The same clip is "
              f"being posted to {n + 1} channels as an A/B test. Channel 1 uses this title, written by the streamer:\n"
              f"\"{main}\"\n\nWrite {n} more titles, one for each other channel. Each must be about the same moment and "
              "keep the main title's idea and tone, but be clearly worded differently from it and from each other "
              "(try a different hook, word order, a question, or a quote from the clip). Similar length to the main "
              "title, under 70 characters, no hashtags, honest (no clickbait lies).\n\n"
              f"Reply with JSON only: {{\"titles\": [{', '.join(['...'] * n)}]}}\n\n"
              f"Game: {o.get('game') or 'unknown'}\nTranscript (who said what):\n{_spoken(project, 1200)}")
    for attempt in range(2):
        try:
            text, who = _ask(prompt, timeout=timeout)
            data = json.loads(text[text.index("{"):text.rindex("}") + 1])
            got = []
            for t in data.get("titles") or []:
                t = str(t).strip().strip('"').strip()
                if t and not _same(t, main) and not any(_same(t, x) for x in got):
                    got.append(t[:100])
            if got:
                got += [t for t in _local_titles(main, n) if not any(_same(t, x) for x in got)]
                return got[:n], who
        except Exception:
            if time.time() < _free["off_until"]:
                break
            if attempt == 0:
                time.sleep(3)
    return _local_titles(main, n), ""
