"""Results of posted reels in the window: refresh them (on start, every few hours while open, or on "Refresh
stats"), show them on Home and Upload, and fill the A/B tests' numbers so a test can pick its winner itself."""
import os
import threading
import time

from .. import ab, stats
from ..util import log

_lock = threading.Lock()
_cache = {"mtime": None, "data": None}
_state = {"running": False, "started": False, "note": ""}
START_HOURS = 0.5          # on start: refresh if the last one is older than this


def data():
    """stats.json, re-read only when it changed on disk."""
    with _lock:
        try:
            mt = os.path.getmtime(stats.STATS_FILE)
        except OSError:
            mt = 0
        if _cache["data"] is None or mt != _cache["mtime"]:
            _cache["data"], _cache["mtime"] = stats.load(), mt
        return _cache["data"]


def posts(app):
    """Every post that went up: [{where, platform, account, url, label, ...}] (clips and A/B versions)."""
    out = []
    tests = {t["id"] for t in app.ab_tab.tests}
    for pid, p in list(app.projects.items()):
        for i, x in enumerate(p.get("posts") or []):
            if x.get("ab_test") in tests:
                continue          # an A/B version: followed through its test (below), not twice
            if x.get("status") in ("posted", "unconfirmed"):
                out.append({"kind": "clip", "pid": pid, "i": i, "platform": x.get("platform"), "account": x.get("account"),
                            "url": x.get("url") or "", "label": x.get("label") or "", "posted": x.get("posted") or "",
                            "status": x["status"],
                            "title": x.get("title") or p.get("title") or p.get("name")})
    for t in app.ab_tab.tests:
        for v in t.get("variants") or []:
            for j, x in enumerate(v.get("posts") or []):
                if x.get("status") in ("posted", "unconfirmed"):
                    out.append({"kind": "ab", "tid": t["id"], "vid": v["id"], "j": j, "platform": x.get("platform"),
                                "account": x.get("account"), "url": x.get("url") or "", "label": x.get("label") or "",
                                "posted": x.get("posted") or "", "status": x["status"], "post_title": x.get("title") or "",
                                "title": f"{t.get('name', 'Test')} - {v.get('label', '')}"})
    return out


FINDS = ("tiktok", "instagram", "facebook")
FIND_DAYS = 3


def _age_days(x):
    try:
        return (time.time() - time.mktime(time.strptime((x.get("posted") or "")[:16], "%Y-%m-%d %H:%M"))) / 86400
    except (ValueError, TypeError):
        return 99


def _is_up(post):
    """Its link was found on the account's page: a post nobody could confirm is up after all."""
    if post.get("status") == "unconfirmed":
        post["status"], post["error"] = "posted", ""


def _due(d, x):
    """Automatic checks: a post's numbers settle, so older ones are read less often (a manual refresh reads all)."""
    age = _age_days(x) if x.get("posted") else 0
    e = entry(d, x["platform"], x["url"])
    hours = 7 * 24 if age > 90 else 24 if age > 30 else 0
    return not e or time.time() - float(e.get("checked") or 0) >= hours * 3600


def _put_link(app, ref, url):
    if ref.get("kind") == "clip":
        p = app.projects[ref["pid"]]
        post = p["posts"][int(ref["i"])]
        if not post.get("url"):
            post["url"], post["url_found"] = url, "own page"
            _is_up(post)
            app.project_changed(ref["pid"])
    else:
        t = next(t for t in app.ab_tab.tests if t["id"] == ref["tid"])
        v = next(v for v in t["variants"] if v["id"] == ref["vid"])
        post = v["posts"][int(ref["j"])]
        if not post.get("url"):
            post["url"], post["url_found"] = url, "own page"
            _is_up(post)
            app.ab_tab.save()
            _to_clip(app, post, url)


def _to_clip(app, post, url):
    """An A/B version's link also goes on the clip's own post (so the clip's totals count it)."""
    ref = post.get("clip_ref")
    if ref and ref[0] in app.projects:
        cp = app.projects[ref[0]].get("posts") or []
        if int(ref[1]) < len(cp) and not cp[int(ref[1])].get("url"):
            cp[int(ref[1])]["url"] = url
            _is_up(cp[int(ref[1])])
            app.project_changed(ref[0])


def soon(app, minutes=20):
    """New posts just went up: have a first look at them (and find any links that weren't caught) in a while."""
    _state["soon"] = time.time() + minutes * 60


def entry(d, platform, url):
    k = stats.post_key(platform or "", url or "")
    return d["posts"].get(k) if k else None


# ------------------------------------------------------------------------------------------ refresh
def refresh(app, manual=False, only=None):
    """Read the numbers of every post with a link (or just `only`, a list of post keys)."""
    if _state["running"]:
        return False
    every = posts(app)
    todo = [x for x in every if x["url"] and x["platform"] in stats.PARSERS]
    if only:
        todo = [x for x in todo if stats.post_key(x["platform"], x["url"]) in set(only)]
    elif not manual:
        todo = [x for x in todo if _due(data(), x)]
    # posts whose link wasn't caught as they went up: found on the account's own pages
    linkless = [] if only else [x for x in every if not x["url"] and x["platform"] in FINDS and _age_days(x) <= FIND_DAYS]
    taken = {stats.post_key(x["platform"], x["url"]) for x in every if x["url"]}
    if not todo and not linkless:
        if manual:
            _state["note"] = "Nothing to check yet - posts show up here once they're up (and have a link)."
        elif every:                 # nothing due: looked at again in a few hours, not every minute
            d = stats.load()
            d["last_run"] = time.time()
            stats.save(d)
        return False
    accounts = {a["id"]: a for a in app.accounts}
    pref = app.settings.get("browser", "auto")
    use_browser = app.settings.get("stats_browser", True) is not False
    _state.update(running=True, note="")
    found = []

    def work(job, progress):
        from ..upload import browser as ub
        d = stats.load()
        seen, groups = set(), {}
        for x in todo:
            k = stats.post_key(x["platform"], x["url"])
            if k not in seen:
                seen.add(k)
                groups.setdefault(x["account"], []).append((k, x))
        lost = {}
        for x in linkless:
            lost.setdefault(x["account"], []).append(x)
            groups.setdefault(x["account"], [])
        n, ok = sum(len(v) for v in groups.values()), 0
        i = 0
        for acc_id, items in groups.items():
            if job.cancel.cancelled:
                break
            acc = accounts.get(acc_id)
            reader = None
            want = use_browser and acc and (manual or lost.get(acc_id) or any(x["platform"] != "youtube" for _, x in items)
                                            or app.settings.get("stats_retention", True))
            if want and ub.profile_dir(acc).exists():
                try:
                    reader = stats.BrowserReader(acc, pref).__enter__()
                except Exception as e:
                    log.info("stats: couldn't open %s's browser: %s", acc.get("label"), e)
                    reader = None
            try:
                if reader is not None and lost.get(acc_id):
                    progress(i / max(1, n), f"Finding the links of {acc.get('label', 'the')}'s new posts…")
                    try:
                        mine = sorted(lost[acc_id], key=lambda x: x.get("posted") or "", reverse=True)
                        links = stats.own_links(mine[0]["platform"], reader)
                        for x, url in stats.match_links(
                                [(x.get("posted"), x, x["status"] == "posted", x.get("post_title") or x["title"]) for x in mine],
                                links, taken):
                            k = stats.post_key(x["platform"], url)
                            taken.add(k)
                            found.append((x, url))
                            items.append((k, dict(x, url=url)))
                            n += 1
                    except Exception as e:
                        log.info("stats: finding %s's links: %s", acc.get("label"), e)
                for k, x in items:
                    if job.cancel.cancelled or (reader is not None and ub.wanted(acc_id)):
                        break                  # a post is waiting for this browser: the rest next time
                    progress(i / max(1, n), f"Checking how the posts are doing… {i + 1} of {n}")
                    got, err = stats.read_post(x["platform"], x["url"], reader)
                    stats.record(d, k, x, got, err)
                    ok += bool(got)
                    i += 1
            finally:
                if reader is not None:
                    try:
                        reader.__exit__(None, None, None)
                    except Exception:
                        pass
        d["last_run"] = time.time()
        stats.save(d)
        return ok, n

    def done(job):
        _state["running"] = False
        for x, url in found:          # links found on the accounts' pages: kept with the posts
            try:
                _put_link(app, x, url)
            except Exception as e:
                log.info("stats: keeping a found link: %s", e)
        ok, n = job.result
        _state["note"] = f"Read {ok} of {n} posts" + ("" if ok == n else " - the rest say why beside them")
        fill_ab(app)

    def fail(job, e):
        _state["running"] = False
        _state["note"] = f"Couldn't check the posts: {e}"

    def cancelled(job):
        _state["running"] = False
        _state["note"] = "The last check was stopped"

    app.jobs.submit("stats", "Checking how the posts are doing", work, None, done, fail, cancelled)
    return True


def tick(app):
    """Called every minute: refresh on start (if the last one is old) and every few hours."""
    try:
        d = data()
        hours = START_HOURS if not _state["started"] else float(app.settings.get("stats_hours") or stats.EVERY_HOURS)
        _state["started"] = True
        auto = app.settings.get("stats_auto", True) is not False
        if auto and _state.get("soon") and time.time() >= _state["soon"] and not app.busy():
            if refresh(app):
                _state["soon"] = None
        elif auto and stats.due(d, hours) and not app.busy():
            refresh(app)
    except Exception as e:
        log.info("stats tick: %s", e)


# ------------------------------------------------------------------------------------------ A/B
def fill_ab(app, d=None):
    """Put the read numbers into each A/B version (typed numbers stay for what couldn't be read)."""
    d = d or data()
    changed = False
    for t in app.ab_tab.tests:
        for v in t.get("variants") or []:
            es = [entry(d, x.get("platform"), x.get("url")) for x in v.get("posts") or [] if x.get("url")]
            s = stats.summary([e for e in es if e])
            got = {k: s[k] for k in ab.METRICS if k in s}
            if not got:
                continue
            m = dict(v.get("metrics") or {})
            if any(m.get(k) != val for k, val in got.items()):
                m.update(got)
                v["metrics"], v["metrics_time"], v["metrics_auto"] = m, time.time(), sorted(got)
                changed = True
    if changed:
        try:
            app.ab_tab.save()
            app.ab_tab.refresh()
        except Exception as e:
            log.info("stats: A/B save: %s", e)
    return changed


# ------------------------------------------------------------------------------------------ for the page
def clip_stats(app, p):
    """Totals for one clip over everywhere it went up, or None if it hasn't gone up."""
    ps = [x for x in p.get("posts") or [] if x.get("status") in ("posted", "unconfirmed")]
    if not ps:
        return None
    d = data()
    es = [entry(d, x.get("platform"), x.get("url")) for x in ps if x.get("url")]
    s = stats.summary([e for e in es if e])
    errs = [e.get("error") for e in es if e and e.get("error") and not e.get("last")]
    s["n"] = len(ps)
    if len(es) < len(ps):
        s["nolink"] = len(ps) - len(es)
    if errs and "views" not in s:
        s["error"] = errs[0]
    return s


def upload_info(app):
    d = data()
    by_acc, per_post = {}, []
    for x in posts(app):
        e = entry(d, x["platform"], x["url"]) if x["url"] else None
        if e and e.get("last"):
            by_acc.setdefault(x["account"], []).append(e)
        per_post.append({"title": x["title"][:60], "account": x["account"], "platform": x["platform"],
                         "url": x["url"], "last": (e or {}).get("last") or {}, "when": (e or {}).get("last_time"),
                         "error": "no link - add it" if not x["url"] else (e or {}).get("error") or ("" if e else "not checked yet"),
                         "ref": {k: x[k] for k in ("kind", "pid", "i", "tid", "vid", "j") if k in x}})
    per_post.sort(key=lambda r: -(r["when"] or 0))
    return {"accounts": {a: stats.summary(es) for a, es in by_acc.items()}, "posts": per_post[:60],
            "last_run": d.get("last_run") or 0, "running": _state["running"], "note": _state["note"],
            "auto": app.settings.get("stats_auto", True) is not False}


def set_link(app, ref, url):
    url = (url or "").strip()
    if ref.get("kind") == "clip":
        p = app.projects[ref["pid"]]
        post = p["posts"][int(ref["i"])]
        post["url"] = url
        app.project_changed(ref["pid"])
    else:
        t = next(t for t in app.ab_tab.tests if t["id"] == ref["tid"])
        v = next(v for v in t["variants"] if v["id"] == ref["vid"])
        post = v["posts"][int(ref["j"])]
        post["url"] = url
        app.ab_tab.save()
        if url:
            _to_clip(app, post, url)
    if url:
        refresh(app, manual=True, only=[stats.post_key(post.get("platform"), url)])
    return True


def action(app, name, a):
    if name == "stats.refresh":
        started = refresh(app, manual=True)
        return dict(upload_info(app), started=started)
    if name == "stats.link":
        set_link(app, a["ref"], a.get("url", ""))
        return upload_info(app)
    if name == "stats.auto":
        app.settings.set("stats_auto", bool(a.get("on")))
        return upload_info(app)
    if name == "stats.info":
        return upload_info(app)
    raise ValueError(name)
