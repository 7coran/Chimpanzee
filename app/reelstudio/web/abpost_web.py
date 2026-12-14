"""A/B test: one clip to several channels, in one window - set up, watch, upload, and it checks and scores itself.

1. Pick the clip, the channels and what differs between the versions:
     * each channel's own look (every account keeps its look), or
     * one thing only (captions, a preview of the best bit, a title on screen, swapped frames, or the retention
       package) - version A as the clip is, B with that one change; the channels share them out (A, B, A, B...).
   The main title goes on the first channel; AI writes a title for each other one (close to it, worded differently).
2. Make the versions. Whatever differs, the clip is never cut, plays at its own speed and keeps the frames you
   picked (abcheck checks each made file for exactly that, and that every setting is in it).
3. Watch them back to back, then Upload: each goes straight up on its channel, public - no drafts.
4. Once each is up, its page is checked (public, right title, whole video), and it's kept as an A/B test whose
   numbers come in by themselves (stats_web), so it can tell which version won."""
import time
import uuid

from .. import ab, abcheck, render, sticky
from ..upload import browser as ub
from ..util import log, now_stamp

BATCHES = {}          # batch id -> {"pid", "mode", "items": [...], "stage": making / ready / uploading / done}
OWN = "looks"         # mode: each channel's own look
MIX = "mix"           # mode: every version a little different, picked at random (🎲 Randomize picks again)
CHECK_WAIT = (45, 90, 180)   # seconds before each look at a new post (sites take a moment to show it)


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


def modes(app):
    sug = ab.suggest_preset(app.ab_tab.tests)
    out = [{"key": MIX, "name": "Mixed: every version a bit different 🎲", "why": "Each version gets its own "
            "caption font and style, caption position and which frame is on top, and one of them opens with a "
            "preview of the best bit. The clip itself is never cut - same timing, same frames. 🎲 Randomize picks "
            "again.", "suggested": False}]
    out += [{"key": OWN, "name": "Each channel's own look", "why": "Every channel posts the clip in the look it "
            "already has (Upload → its look), so the channels compare looks.", "suggested": False}]
    out += [{"key": k, "name": v["name"], "why": v["why"], "suggested": k == sug}
            for k, v in ab.PRESETS.items() if k != "custom" and not v.get("retired")]
    return out


def info(app, pid=None):
    pids = list(app.projects)
    tested = {t["pid"] for t in app.ab_tab.tests}
    if pid not in app.projects:
        pid = next((k for k in reversed(pids) if k not in tested), pids[-1] if pids else None)
    if not pid:
        raise ValueError("Add a clip first")
    p = app.projects[pid]
    home = set(app.settings.get("home_accounts") or [])
    return {"pid": pid, "name": p["name"], "title": p.get("title") or "",
            "made": (p.get("status") or {}).get("captions") == "done",
            "clips": [{"id": k, "name": x.get("title") or x["name"], "tested": k in tested}
                      for k, x in reversed(list(app.projects.items()))],
            "modes": modes(app), "mode": MIX,
            "accounts": [{"id": a["id"], "label": a["label"], "site": ub.PLATFORMS[a["platform"]]["name"],
                          "look": _look_name(a), "signed_in": bool(a.get("signed_in")),
                          "on": a["id"] in home if home else bool(a.get("signed_in"))} for a in app.accounts]}


def titles_for(project, main, n):
    """Runs off the window's thread (the AI can take a while)."""
    from .. import ai_text
    got, who = ai_text.title_variants(project, main, n)
    return {"titles": got, "who": who}


def mix_for(app, pid, n):
    """n random versions, all different: [{"changes", "what"}]."""
    p = app.projects.get(pid)
    if not p:
        raise ValueError("That clip is gone")
    return {"versions": [{"changes": ch, "what": ab.describe(ch, app.styles)}
                         for ch in ab.mix(p, app.styles, max(1, int(n)))]}


def plan(app, pid, mode, items):
    """What each channel posts: [(account, title, version label, changes)]."""
    p = app.projects[pid]
    vs = None
    if mode == MIX and any(not it.get("changes") for it in items):     # none picked in the window: pick them now
        got = ab.mix(p, app.styles, len(items))
        items = [dict(it, changes=it.get("changes") or got[i]) for i, it in enumerate(items)]
    if mode not in (OWN, MIX):      # one thing differs: A as the clip is, B with the change
        t = ab.make_test(p, mode, app.styles, hook_text=items[0]["title"][:60])
        vs = [(v["label"], v["changes"]) for v in t["variants"]]
    out = []
    for i, it in enumerate(items):
        acc = _acc(app, it["account"])
        title = it["title"].strip()[:100]
        if mode == MIX:
            label = "ABCDEFGHIJKL"[i]
            changes = sticky.keep_clip(dict(it.get("changes") or {}), p)
        elif vs is None:
            label = "ABCDEFGHIJKL"[i]
            changes = sticky.changes_for(acc, dict(p, title=title), keep=True)
        else:
            label, changes = vs[i % len(vs)]
            changes = sticky.keep_clip(dict(changes), p)
        out.append((acc, title, label, changes))
    return out


def prepare(app, pid, mode, items):
    """items: [{"account": id, "title": text}, ...] in order (the first has the main title).
    Makes each version in the background; abpost.state tells how far it's got."""
    p = app.projects.get(pid)
    if not p:
        raise ValueError("That clip is gone")
    if (p.get("status") or {}).get("captions") != "done":
        raise ValueError("Make this clip's captions first - its versions are made from them.")
    if len(items) < 2:
        raise ValueError("Tick at least 2 channels")
    if len({it["account"] for it in items}) < len(items):
        raise ValueError("Each channel can only be in the test once")
    if any(not (it.get("title") or "").strip() for it in items):
        raise ValueError("Every channel needs a title")
    mode = mode or OWN
    bid = uuid.uuid4().hex[:10]
    B = BATCHES[bid] = {"id": bid, "pid": pid, "mode": mode, "stage": "making", "created": time.time(), "items": []}
    for acc, title, label, changes in plan(app, pid, mode, items):
        B["items"].append({"account": acc["id"], "label": acc["label"], "site": ub.PLATFORMS[acc["platform"]]["name"],
                           "platform": acc["platform"], "title": title, "version": label,
                           "look": _look_name(acc) if mode == OWN else f"Version {label}",
                           "what": ab.describe({k: v for k, v in changes.items() if k != "title"}, app.styles),
                           "changes": changes, "status": "waiting", "video": "", "error": "", "url": "",
                           "checks": [], "post_checks": []})
    for item in B["items"]:
        _make(app, B, item)
    return state(app, bid)


def _make(app, B, item):
    """Make one version (versions with the same settings share one file) and check it came out right."""
    p = app.projects[B["pid"]]
    base = dict(p, title=item["title"])
    changes = item["changes"]
    key = item["key"] = sticky.render_key(base, changes)
    have = (p.get("ab_renders") or {}).get(key)

    def work(job, progress):
        from pathlib import Path
        item["status"] = "making"
        vp = ab.apply(base, changes)
        same = next((x for x in B["items"] if x is not item and x.get("key") == key and x.get("video")), None)
        if same and Path(same["video"]).exists():
            video = same["video"]
        elif have and Path(have).exists():
            video = have
        else:
            progress(0, f"Making version {item['version']} for {item['label']}…")
            out = render.output_name(p, app.settings)
            out = out.with_name(f"{out.stem} - AB {item['version']} {key[:6]}.mp4")
            video = str(render.render(vp, out, app.settings, app.styles, progress, job.cancel))
        progress(None, "Checking the version…")
        return video, abcheck.version(p, vp, changes, video)

    def done(job):
        item["video"], item["checks"] = job.result
        item["status"] = "ready"
        p.setdefault("ab_renders", {})[key] = item["video"]
        app.project_changed(p["id"])
        if all(x["status"] == "ready" for x in B["items"]):
            B["stage"] = "ready"

    def fail(job, e):
        item["status"], item["error"] = "failed", str(e)

    app.jobs.submit("render", f"A/B version {item['version']} for {item['label']}: {p['name'][:40]}", work, p["id"],
                    done, fail)


def state(app, bid):
    B = BATCHES.get(bid)
    if not B:
        raise ValueError("That A/B test isn't there any more - start it again")
    keys = ("account", "label", "site", "title", "version", "look", "what", "status", "video", "error", "url",
            "checks", "post_checks")
    items = []
    for x in B["items"]:
        d = {k: x.get(k) for k in keys}
        d["check"] = abcheck.summary(x.get("checks")) if x.get("checks") else None
        d["post_check"] = abcheck.summary(x.get("post_checks")) if x.get("post_checks") else None
        items.append(d)
    return {"id": B["id"], "stage": B["stage"], "mode": B["mode"], "test": B.get("test"), "items": items,
            "problems": sum(1 for x in items if x["check"] and x["check"][0] == "warn")}


def _record(app, B, p, group):
    """Keep it as an A/B test: its numbers come in by themselves and it can tell which version won."""
    mode = B["mode"]
    vs = {}
    for it in B["items"]:
        v = vs.get(it["version"])
        if not v:
            v = vs[it["version"]] = {"id": it["version"], "label": it["version"], "changes": it["changes"],
                                     "output": it["video"], "posts": [], "titles": []}
        v["titles"].append(it["title"])
    name = {OWN: "Each channel's own look", MIX: "Mixed versions"}.get(mode) or ab.PRESETS[mode]["name"]
    t = {"id": uuid.uuid4().hex[:10], "pid": p["id"], "clip": p["name"], "preset": mode,
         "name": f"{p.get('title') or p['name']} — {name}",
         "variable": {OWN: "Look", MIX: "Mixed look"}.get(mode) or ab.PRESETS[mode]["variable"],
         "created": time.time(),
         "status": "posted", "variants": list(vs.values()), "winner": None, "notes": "", "check_after_hours": 48,
         "abpost": group}
    app.ab_tab.tests.append(t)
    app.ab_tab.save()
    return t


def upload(app, bid):
    """Post every version to its channel, public, with nobody having to click Post."""
    B = BATCHES.get(bid)
    if not B:
        raise ValueError("That A/B test isn't there any more - start it again")
    if B["stage"] in ("uploading", "done"):
        return state(app, bid)
    if not all(x["status"] == "ready" for x in B["items"]):
        raise ValueError("Wait until every version is made")
    p = app.projects.get(B["pid"])
    if not p:
        raise ValueError("That clip is gone")
    B["stage"] = "uploading"
    group = uuid.uuid4().hex[:8]
    test = _record(app, B, p, group)
    B["test"] = test["id"]
    main = B["items"][0]["title"]
    for item in B["items"]:
        acc = _acc(app, item["account"])
        var = next(v for v in test["variants"] if v["id"] == item["version"])
        entry = {"account": acc["id"], "platform": acc["platform"], "label": acc["label"], "time": now_stamp(),
                 "url": "", "title": item["title"], "ab_group": group, "ab_test": test["id"], "ab_main": main,
                 "ab_version": item["version"]}
        p.setdefault("posts", []).append(entry)
        vpost = {"account": acc["id"], "platform": acc["platform"], "label": acc["label"], "status": "posting",
                 "review": False, "title": item["title"], "clip_ref": [p["id"], len(p["posts"]) - 1]}
        var["posts"].append(vpost)
        item["status"] = "uploading"

        def finished(ok, item=item, entry=entry, vpost=vpost, acc=acc):
            item["status"] = "up" if ok else "failed"
            item["url"] = entry.get("url") or ""
            if not ok:
                item["error"] = entry.get("error") or ("The site didn't confirm it's posted - its window is left "
                                                       "open so you can press Post there (nothing saved as a draft)")
            vpost.update(status=entry.get("status") or ("posted" if ok else "failed"), url=item["url"],
                         posted=entry.get("posted") or now_stamp())
            app.ab_tab.save()
            if ok:
                check_post_soon(app, p, item, entry, acc)
            if all(x["status"] in ("up", "failed") for x in B["items"]):
                B["stage"] = "done"
                try:
                    from . import stats_web
                    stats_web.soon(app)          # first look at the numbers a little later, by itself
                except Exception:
                    pass

        app._post_one(p, acc, False, dict(_meta(app, p, acc, item["title"]), title=item["title"]), entry=entry,
                      keep=True, prepared=item["video"], job_done=finished)
    app.project_changed(p["id"])
    return state(app, bid)


def check_post_soon(app, p, item, entry, acc):
    """Once it's up: open the post's page (as the account sees it) and check it's public, has its title and the
    whole video. Sites take a while to show a new post, so it looks a few times before saying something's wrong."""
    from .. import stats
    length = None
    try:
        from .. import ffmpeg_tools
        length = ffmpeg_tools.probe(item["video"])["duration"]
    except Exception:
        pass

    def work(job, progress):
        got = []
        for n, wait in enumerate(CHECK_WAIT):
            for _ in range(wait):
                if job.cancel.cancelled:
                    return got
                time.sleep(1)
            url = entry.get("url") or item.get("url")
            if not url:
                got = [abcheck.check(None, "Link", "the post's link isn't known yet - the next stats check looks for it")]
                continue
            progress(n / len(CHECK_WAIT), f"Checking the post on {item['site']}…")
            try:
                if acc["platform"] == "youtube":
                    page, text = stats.fetch_public(stats.public_url("youtube", url)), ""
                else:
                    with stats.BrowserReader(acc, app.settings.get("browser", "auto")) as r:
                        page, text = r.read(stats.public_url(acc["platform"], url), 5000)
            except Exception as e:
                got = [abcheck.check(None, "Page", f"couldn't open it ({str(e)[:60]})")]
                continue
            got = abcheck.post(acc["platform"], page, text, item["title"], length)
            if all(c["ok"] is True for c in got):
                break                     # all fine: no need to look again
        return got

    def done(job):
        item["post_checks"] = entry["checks"] = job.result or []
        state_, line = abcheck.summary(item["post_checks"])
        entry["check"] = line
        if state_ == "warn":
            log.info("A/B post check for %s: %s", item["label"], line)
        app.project_changed(p["id"])

    def fail(job, e):
        item["post_checks"] = [abcheck.check(None, "Check", str(e)[:100])]

    item["post_checks"] = [abcheck.check(None, "Check", "waiting for the site to show it")]
    lane = "check" if "check" in app.jobs.queues else "stats"
    app.jobs.submit(lane, f"Checking the post on {item['site']} ({item['label']})", work, p["id"], done, fail)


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
        return info(app, a.get("pid"))
    if name == "abpost.mix":
        return mix_for(app, a["pid"], a.get("n") or 2)
    if name == "abpost.prepare":
        return prepare(app, a["pid"], a.get("mode") or OWN, a.get("items") or [])
    if name == "abpost.state":
        return state(app, a["id"])
    if name == "abpost.upload":
        return upload(app, a["id"])
    raise ValueError(name)
