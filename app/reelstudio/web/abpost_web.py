"""A/B post: one clip to several channels, each in its own look - without cutting anything.

1. Pick the channels and type the main title (it goes on the first channel); AI writes a title for each other one,
   close to the main one but worded differently.
2. Make the versions: every channel's look, but the clip is never cut, plays at its own speed and keeps the frames
   you picked (a look may only add a preview of the best bit at the start, swap the top and bottom frames, and
   change the captions, the title on screen and the extras on top).
3. Watch them back to back, then Upload: each goes straight up on its channel, public - no drafts, nothing to click.
4. Each post's link is caught as it goes up, so its views, likes and retention are tracked by themselves."""
import time
import uuid

from .. import sticky
from ..upload import browser as ub
from ..util import now_stamp

BATCHES = {}          # batch id -> {"pid", "items": [...], "stage": making / ready / uploading / done}


def _acc(app, aid):
    a = next((x for x in app.accounts if x["id"] == aid), None)
    if not a:
        raise ValueError("That account isn't there any more")
    return a


def _look_name(acc):
    from .. import presets
    letter = acc.get("preset")
    pr = presets.get(letter) if letter else None
    return f"{letter} · {pr['name']}" if pr else ("its own look" if (acc.get("sticky") or {}).get("enabled")
                                                  else "the clip's own look")


def info(app, pid):
    p = app.projects.get(pid)
    if not p:
        raise ValueError("That clip is gone")
    home = set(app.settings.get("home_accounts") or [])
    return {"pid": pid, "name": p["name"], "title": p.get("title") or "",
            "made": (p.get("status") or {}).get("captions") == "done",
            "accounts": [{"id": a["id"], "label": a["label"], "site": ub.PLATFORMS[a["platform"]]["name"],
                          "look": _look_name(a), "signed_in": bool(a.get("signed_in")),
                          "on": a["id"] in home if home else bool(a.get("signed_in"))} for a in app.accounts]}


def titles_for(project, main, n):
    """Runs off the window's thread (the AI can take a while)."""
    from .. import ai_text
    got, who = ai_text.title_variants(project, main, n)
    return {"titles": got, "who": who}


def prepare(app, pid, items):
    """items: [{"account": id, "title": text}, ...] in order (the first has the main title).
    Makes each channel's version in the background; abpost.state tells how far it's got."""
    p = app.projects.get(pid)
    if not p:
        raise ValueError("That clip is gone")
    if (p.get("status") or {}).get("captions") != "done":
        raise ValueError("Make this clip's captions first - its versions are made from them.")
    if len(items) < 1:
        raise ValueError("Tick at least one channel")
    seen = set()
    for it in items:
        if it["account"] in seen:
            raise ValueError("Each channel can only be in the test once")
        seen.add(it["account"])
        if not (it.get("title") or "").strip():
            raise ValueError("Every channel needs a title")
    bid = uuid.uuid4().hex[:10]
    B = BATCHES[bid] = {"id": bid, "pid": pid, "stage": "making", "created": time.time(), "items": []}
    for it in items:
        acc = _acc(app, it["account"])
        B["items"].append({"account": acc["id"], "label": acc["label"], "site": ub.PLATFORMS[acc["platform"]]["name"],
                           "platform": acc["platform"], "title": it["title"].strip()[:100], "look": _look_name(acc),
                           "what": _what(app, p, acc, it["title"].strip()),
                           "status": "waiting", "video": "", "error": "", "url": ""})
    for item in B["items"]:
        _make(app, B, item)
    return state(app, bid)


def _what(app, p, acc, title):
    """What this version changes, in a few words (for the preview)."""
    from .. import ab
    _, changes, _ = app.version_for(p, acc, keep=True, title=title)
    return ab.describe({k: v for k, v in changes.items() if k != "title"}, app.styles)


def _make(app, B, item):
    p = app.projects[B["pid"]]
    acc = _acc(app, item["account"])

    def work(job, progress):
        item["status"] = "making"
        return app.render_version(p, acc, keep=True, title=item["title"], progress=progress, cancel=job.cancel)

    def done(job):
        item["video"], item["status"] = job.result, "ready"
        app.project_changed(p["id"])
        if all(x["status"] == "ready" for x in B["items"]):
            B["stage"] = "ready"

    def fail(job, e):
        item["status"], item["error"] = "failed", str(e)

    app.jobs.submit("render", f"A/B version for {acc['label']}: {p['name'][:40]}", work, p["id"], done, fail)


def state(app, bid):
    B = BATCHES.get(bid)
    if not B:
        raise ValueError("That A/B post isn't there any more - start it again")
    return {"id": B["id"], "stage": B["stage"],
            "items": [{k: x[k] for k in ("account", "label", "site", "title", "look", "what", "status", "video",
                                         "error", "url")} for x in B["items"]]}


def upload(app, bid):
    """Post every version to its channel, public, with nobody having to click Post."""
    B = BATCHES.get(bid)
    if not B:
        raise ValueError("That A/B post isn't there any more - start it again")
    if B["stage"] in ("uploading", "done"):
        return state(app, bid)
    if not all(x["status"] == "ready" for x in B["items"]):
        raise ValueError("Wait until every version is made")
    p = app.projects.get(B["pid"])
    if not p:
        raise ValueError("That clip is gone")
    B["stage"] = "uploading"
    group = uuid.uuid4().hex[:8]
    main = B["items"][0]["title"]
    for item in B["items"]:
        acc = _acc(app, item["account"])
        title = item["title"]
        meta = _meta(app, p, acc, title)
        item["status"] = "uploading"

        def finished(ok, item=item):
            item["status"] = "up" if ok else "failed"
            entry = next((e for e in reversed(p.get("posts") or []) if e.get("ab_group") == group
                          and e.get("account") == item["account"]), None)
            if entry:
                item["url"] = entry.get("url") or ""
                if not ok:
                    item["error"] = entry.get("error") or "Not confirmed"
            if all(x["status"] in ("up", "failed") for x in B["items"]):
                B["stage"] = "done"
                try:
                    from . import stats_web
                    stats_web.soon(app)          # first look at the numbers a little later, by itself
                except Exception:
                    pass

        entry = {"account": acc["id"], "platform": acc["platform"], "label": acc["label"],
                 "time": now_stamp(), "url": "", "title": title, "ab_group": group,
                 "ab_main": main, "ab_look": item["look"]}
        p.setdefault("posts", []).append(entry)
        app._post_one(p, acc, False, dict(meta, title=title), entry=entry, keep=True, prepared=item["video"],
                      job_done=finished)
    app.project_changed(p["id"])
    return state(app, bid)


def _meta(app, p, acc, title):
    """This channel's post text: its own title (YouTube's title; the caption's first line elsewhere)."""
    from ..upload import platforms as up
    base = up.build_meta(dict(p, title=title), app.settings, acc["platform"])
    out = {acc["platform"]: {}}
    if acc["platform"] == "youtube":
        out["youtube"] = {"title": title, "visibility": "public"}
    else:
        tags = (p.get("hashtags") if p.get("hashtags") is not None else app.settings.get("default_hashtags") or "")
        tags = (sticky.of(acc).get("hashtags") or tags or "").strip()
        text = (p.get("caption_text") or "").strip()
        out[acc["platform"]] = {"caption": "\n".join(x for x in (title, text if text != title else "", tags) if x)
                                or base.get("caption", "")}
    return out


def action(app, name, a):
    if name == "abpost.info":
        return info(app, a["pid"])
    if name == "abpost.prepare":
        return prepare(app, a["pid"], a.get("items") or [])
    if name == "abpost.state":
        return state(app, a["id"])
    if name == "abpost.upload":
        return upload(app, a["id"])
    raise ValueError(name)
