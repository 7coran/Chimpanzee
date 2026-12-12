"""Edit → green screen removal (CorridorKey 2.0, keyer.py): state and actions for the new window."""
from .. import keyer


def info(app, p=None):
    """What the Edit page and Settings show."""
    ok, gpu_text = keyer.gpu()
    jobs = [j for j in app.jobs.active() if j.title.startswith(("Downloading CorridorKey", "Removing the green"))]
    d = {"name": keyer.NAME, "installed": keyer.installed(), "size": keyer.SIZE, "gpu_ok": ok, "gpu": gpu_text,
         "installing": any(j.title.startswith("Downloading CorridorKey") for j in jobs),
         "backgrounds": keyer.BACKGROUNDS}
    if p is not None:
        k = p.get("key") or {}
        d.update(on=bool(k.get("on")), bg=k.get("bg", "blur"), colour=k.get("colour", "#101418"),
                 spill=float(k.get("spill", 0.5)), state=keyer.state(p),
                 keying=any(j.title.startswith("Removing the green") and j.pid == p["id"] for j in jobs))
    return d


def install(app):
    def work(job, progress):
        keyer.install(on_line=lambda m: job.update(None, m[:120]), cancel=job.cancel)

    app.jobs.submit("install", "Downloading CorridorKey (green screen remover)", work,
                    on_done=lambda j: app.status("CorridorKey is ready - turn on 'Remove green screen' in the Editor."),
                    on_error=lambda j, e: app.error("CorridorKey download failed", e))


def make(app, pid):
    p = app.projects[pid]

    def work(job, progress):
        return keyer.make(p, progress, job.cancel)

    def done(job):
        app.project_changed(pid)
        app.status("Green screen removed - previews now use it.")

    app.jobs.submit("render", f"Removing the green screen: {p['name']}", work, pid, done,
                    lambda j, e: app.error("Couldn't remove the green screen", e))


def action(app, name, a):
    if name == "key.install":
        install(app)
    elif name == "key.remove":
        keyer.remove()
    elif name == "key.make":
        make(app, a["pid"])
    elif name == "key.set":
        p = app.projects[a["pid"]]
        k = dict(p.get("key") or {})
        for f in ("on", "bg", "colour", "spill"):
            if f in a:
                k[f] = a[f]
        p["key"] = k
        app.project_changed(p["id"])
        if k.get("on") and keyer.installed() and keyer.state(p) == "needed":
            make(app, p["id"])
    else:
        raise ValueError(name)
    return info(app, app.projects.get(a.get("pid")) if a.get("pid") else None)
