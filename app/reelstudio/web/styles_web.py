"""Caption styles in the new window: pick, change, duplicate, make one, import / export, use."""
import copy
import re
import uuid


def _fields():
    from ..ui.tab_styles import FIELDS
    out = []
    for key, label, kind, extra in FIELDS:
        f = {"key": key, "label": label, "kind": kind}
        if kind == "choice":
            f["options"] = [[x, x] for x in extra]
        elif kind == "map":
            f["options"] = [[k, v] for k, v in extra.items()]
        elif kind == "int":
            f["min"], f["max"] = extra
        out.append(f)
    return out


def state(app, sid=None):
    st = next((s for s in app.styles if s["id"] == sid), None) or \
        next((s for s in app.styles if s["id"] == app.settings.get("default_style")), app.styles[0])
    from ..captions import STYLE_NOTES
    return {"styles": [{"id": s["id"], "name": s["name"], "builtin": bool(s.get("builtin"))} for s in app.styles],
            "default": app.settings.get("default_style") or "", "id": st["id"], "builtin": bool(st.get("builtin")),
            "values": {f["key"]: st.get(f["key"]) for f in _fields()}, "fields": _fields(),
            "note": STYLE_NOTES.get(st["id"], "")}


def action(app, name, a):
    from ..captions import generate_style, make_style, save_user_styles
    from ..ui.tab_styles import FIELDS
    sid = a.get("id")
    st = next((s for s in app.styles if s["id"] == sid), None)
    if not st and name in ("style.set", "style.dup", "style.delete", "style.default", "style.apply_all", "style.export"):
        raise ValueError("That style isn't there any more")
    if name == "style.set":
        if not st or st.get("builtin"):
            raise ValueError("Built-in styles can't be changed - duplicate it first")
        key, v = a["key"], a["value"]
        kind, extra = next(((k, e) for kk, _l, k, e in FIELDS if kk == key), (None, None))
        if not kind:
            raise ValueError("not a style setting")
        if kind == "bool":
            st[key] = bool(v)
        elif kind == "int":
            st[key] = max(extra[0], min(extra[1], int(float(v))))
        elif kind == "map":
            if v in extra:
                st[key] = v
        elif kind == "color":
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(v)):
                raise ValueError("That isn't a colour")
            st[key] = str(v).upper()
        elif kind == "choice":
            if v in extra:
                st[key] = v
        else:
            st[key] = str(v).strip() or st.get(key)
        save_user_styles(app.styles)
        _changed(app, sid)
    elif name == "style.dup":
        new = copy.deepcopy(st)
        new["id"] = "u" + uuid.uuid4().hex[:8]
        new["name"] = st["name"].split(" (")[0] + " (mine)"
        new["builtin"] = False
        app.styles.append(new)
        save_user_styles(app.styles)
        sid = new["id"]
    elif name == "style.generate":
        new = make_style(**generate_style())
        new["id"] = "u" + uuid.uuid4().hex[:8]
        n = sum(1 for x in app.styles if str(x.get("name", "")).startswith("Made for me")) + 1
        new["name"] = f"Made for me {n}"
        new["builtin"] = False
        app.styles.append(new)
        save_user_styles(app.styles)
        sid = new["id"]
    elif name == "style.delete":
        if not st or st.get("builtin"):
            raise ValueError("Built-in styles can't be deleted")
        app.styles.remove(st)
        save_user_styles(app.styles)
        for p in app.projects.values():
            if p.get("style_id") == sid:
                p["style_id"] = "bold_pop"
                app.project_changed(p["id"])
        if app.settings.get("default_style") == sid:
            app.settings.set("default_style", "bold_pop")
        sid = None
    elif name == "style.default":
        app.settings.set("default_style", sid)
    elif name == "style.apply_all":
        for p in app.projects.values():
            p["style_id"] = sid
            app.project_changed(p["id"])
    elif name in ("style.import", "style.export"):
        from .server import popup
        tab = app.style_tab
        tab.cur = st
        popup(app, tab._import if name == "style.import" else tab._export)
        if name == "style.import" and app.styles and app.styles[-1].get("id") != sid:
            sid = app.styles[-1]["id"]
    else:
        raise ValueError(f"unknown action {name}")
    try:
        app.style_tab.refresh_list(sid)
    except Exception:
        pass
    return state(app, sid)


def _changed(app, sid):
    for p in app.projects.values():
        if p.get("style_id") == sid and app.edit.pid == p["id"]:
            app.project_changed(p["id"])
