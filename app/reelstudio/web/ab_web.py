"""A/B tests in the window: start a quick test, post the versions, enter results, pick the winner.
These were the classic A/B step windows (QuickTestDialog, PostTestDialog, ResultsDialog, WinnerDialog)."""
import time

from .. import ab
from ..upload import browser as ub


def _test(app, tid):
    t = next((x for x in app.ab_tab.tests if x["id"] == tid), None)
    if not t:
        raise ValueError("That test isn't there any more.")
    return t


def quick_info(app, pid=None):
    tested = {t["pid"] for t in app.ab_tab.tests}
    pids = list(app.projects)
    pid = pid if pid in app.projects else next((k for k in reversed(pids) if k not in tested), pids[-1] if pids else None)
    sug = ab.suggest_preset(app.ab_tab.tests)
    home = set(app.settings.get("home_accounts") or [])
    return {"pid": pid,
            "clips": [{"id": k, "name": p.get("title") or p["name"], "tested": k in tested}
                      for k, p in reversed(list(app.projects.items()))],
            "presets": [{"key": k, "name": v["name"], "why": v["why"], "suggested": k == sug}
                        for k, v in ab.PRESETS.items() if k != "custom" and not v.get("retired")],
            "suggested": sug,
            "accounts": [{"id": a["id"], "label": a["label"], "site": ub.PLATFORMS[a["platform"]]["name"],
                          "on": (a["id"] in home) if home else a["platform"] == "instagram"} for a in app.accounts],
            "review": bool(app.settings.get("review_before_post", True))}


def quick_start(app, pid, preset, accounts, review):
    p = app.projects[pid]
    note = ""
    try:
        t = ab.make_test(p, preset, app.styles, hook_text=(p.get("title") or "")[:60])
    except Exception as e:
        if preset == "hook_text":
            raise
        t = ab.make_test(p, "hook_text", app.styles, hook_text=(p.get("title") or p["name"])[:60])
        note = f"{e} - testing a title on the video instead."
    accs = [a for a in app.accounts if a["id"] in set(accounts or [])]
    if accs:
        ab.plan_posts(t, accs, review=bool(review))
    app.ab_tab.tests.append(t)
    app.ab_tab.save()
    app.ab_tab.render_versions(t)
    return {"id": t["id"], "note": note or ("Rendering the versions" + (", then posting them." if accs else
                                                                       ". Post them when they're ready."))}


def step_info(app, tid):
    t = _test(app, tid)
    key = ab.next_step(t, app.ab_tab._rendering(t))[0]
    auto, msg = ab.verdict(t)
    return {"id": t["id"], "name": t["name"], "step": key,
            "variants": [{"id": v["id"], "label": v["label"], "what": ab.describe(v["changes"], app.styles),
                          "made": bool(v.get("output")), "metrics": v.get("metrics") or {}} for v in t["variants"]],
            "accounts": [{"id": a["id"], "label": a["label"], "site": ub.PLATFORMS[a["platform"]]["name"],
                          "instagram": a["platform"] == "instagram"} for a in app.accounts],
            "metrics": [{"key": k, "label": v[0], "hint": v[1]} for k, v in ab.METRICS.items()],
            "verdict": msg, "auto": auto or t.get("winner") or "A",
            "review": bool(app.settings.get("review_before_post", True))}


def render(app, tid):
    t = _test(app, tid)
    if t["pid"] not in app.projects:
        raise ValueError("The clip for this test has been removed from the list.")
    app.ab_tab.render_versions(t)
    return True


def post(app, tid, grid, trial, gap, review):
    """grid: [[account_id, variant_id], ...]"""
    t = _test(app, tid)
    if not all(v.get("output") for v in t["variants"]):
        raise ValueError("Render the versions first.")
    want = {(a, v) for a, v in grid}
    if not want:
        raise ValueError("Tick at least one box.")
    gap = max(0.0, float(gap or 0))
    now = time.time()
    for j, v in enumerate(t["variants"]):
        for a in app.accounts:
            if (a["id"], v["id"]) not in want:
                continue
            tr = bool(trial) and a["platform"] == "instagram"
            due = now if (tr or gap == 0) else now + j * gap * 3600
            v.setdefault("posts", []).append({"account": a["id"], "platform": a["platform"], "label": a["label"],
                                              "trial": tr, "due": due, "status": "scheduled", "review": bool(review)})
    t["status"] = "posted"
    app.ab_tab.save()
    app.run_due_posts()
    app.ab_tab.refresh(t["id"])
    return True


def results(app, tid, values):
    """values: {variant_id: {metric: "text"}}"""
    t = _test(app, tid)
    for v in t["variants"]:
        m = {}
        for k in ab.METRICS:
            raw = str((values.get(v["id"]) or {}).get(k, "")).strip().replace(",", "").replace("%", "")
            if raw:
                try:
                    x = float(raw.lower().replace("k", "")) * (1000 if raw.lower().endswith("k") else 1)
                    m[k] = int(x) if k not in ("hook", "watched") else round(x, 1)
                except ValueError:
                    pass
        v["metrics"] = m
        v["metrics_time"] = time.time()
    app.ab_tab.save()
    app.ab_tab.refresh(t["id"])
    return step_info(app, tid)


def winner(app, tid, wid, apply):
    """Same as the classic WinnerDialog.save."""
    from ..ui import tab_ab
    t = _test(app, tid)

    class _Fake:      # WinnerDialog.save without opening the window
        pass
    d = _Fake()
    d.tab, d.test = app.ab_tab, t
    d.choice = type("V", (), {"get": staticmethod(lambda: wid)})()
    d.apply = type("V", (), {"get": staticmethod(lambda: bool(apply))})()
    d.win = type("W", (), {"destroy": staticmethod(lambda: None)})()
    tab_ab.WinnerDialog.save(d)
    return True


def action(app, name, a):
    if name == "ab.quick_info":
        return quick_info(app, a.get("pid"))
    if name == "ab.quick_start":
        return quick_start(app, a["pid"], a["preset"], a.get("accounts"), a.get("review"))
    if name == "ab.step":
        return step_info(app, a["id"])
    if name == "ab.render":
        return render(app, a["id"])
    if name == "ab.post_versions":
        return post(app, a["id"], a.get("grid") or [], a.get("trial"), a.get("gap"), a.get("review"))
    if name == "ab.results":
        return results(app, a["id"], a.get("values") or {})
    if name == "ab.winner":
        return winner(app, a["id"], a["winner"], a.get("apply"))
    raise ValueError(name)
