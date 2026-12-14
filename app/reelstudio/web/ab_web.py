"""A/B tests in the window: post an older test's versions, enter results, pick the winner (new tests: abpost_web).
These were the classic A/B step windows (QuickTestDialog, PostTestDialog, ResultsDialog, WinnerDialog)."""
import time

from .. import ab
from ..upload import browser as ub


def _test(app, tid):
    t = next((x for x in app.ab_tab.tests if x["id"] == tid), None)
    if not t:
        raise ValueError("That test isn't there any more.")
    return t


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
