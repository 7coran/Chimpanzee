"""Small dialogs of the new window: posting, adding / signing in to an account, an account's own look."""
import threading
import time

from ..util import log

SIGNIN = {}      # account id -> {"sess", "port", "state", "done"}


# ------------------------------------------------------------------------------------------- post
def post_info(app, pids):
    from ..upload import browser as ub, platforms as up
    pids = [p for p in pids if p in app.projects]
    out = {"pids": pids, "names": [app.projects[p]["name"] for p in pids],
           "not_ready": [app.projects[p]["name"] for p in pids if not app.projects[p].get("output")],
           "accounts": [{"id": a["id"], "label": a["label"], "site": ub.PLATFORMS[a["platform"]]["name"],
                         "signed_in": bool(a.get("signed_in"))} for a in app.accounts],
           "review": bool(app.settings.get("review_before_post", True))}
    if len(pids) == 1:
        p = app.projects[pids[0]]
        out["title"] = p.get("title") or p["name"]
        out["caption"] = up.build_meta(p, app.settings, "tiktok")["caption"]
    return out


def post_go(app, a):
    pids = [p for p in a.get("pids") or [] if p in app.projects]
    ids = a.get("accounts") or []
    if not ids:
        raise ValueError("Tick at least one account")
    overrides = None
    if len(pids) == 1 and a.get("title") is not None:
        pid = pids[0]
        p = app.projects[pid]
        p["title"] = (a.get("title") or "").strip()
        cap = (a.get("caption") or "").strip()
        overrides = {pid: {pl: {"caption": cap} for pl in ("tiktok", "instagram", "facebook")}}
        overrides[pid]["youtube"] = {"title": p["title"] or p["name"]}
        app.project_changed(pid)
    review = bool(a.get("review"))
    app.settings.set("review_before_post", review)
    app.post(pids, ids, review, overrides)
    return {"review": review}


# ------------------------------------------------------------------------------------------- accounts
def signin_start(app, bridge, a):
    from .. import presets
    from ..upload import browser as ub
    acc = next((x for x in app.accounts if x["id"] == a.get("id")), None) if a.get("id") else None
    if acc is None:
        pk = a.get("platform") or "youtube"
        n = sum(1 for x in app.accounts if x["platform"] == pk) + 1
        label = (a.get("label") or "").strip() or f"{ub.PLATFORMS[pk]['name']} {n}"
        acc = ub.new_account(pk, label)
        acc["preset"] = presets.suggest_for(acc, app.accounts, default=app.settings.get("default_preset"))
        app.accounts.append(acc)
        ub.save_accounts(app.accounts)
        app.accounts_tab.refresh()
        app.accounts_changed()
    old = SIGNIN.get(acc["id"])
    if old and not old.get("done"):
        return {"id": acc["id"], "state": old["state"]}
    if ub.in_use(acc["id"]):
        raise RuntimeError("Chimpanzee is using this account's browser right now (posting, or checking its numbers). "
                           "Try again in a minute.")
    sess = ub.BrowserSession(acc, app.settings.get("browser", "auto"))
    sess.close()                          # a remote-controlled window Chimpanzee had open for it
    for _ in range(25):
        if not sess.profile_open():
            break
        time.sleep(0.2)
    if sess.profile_open():
        raise RuntimeError("This account's browser window is already open. Close it, then press Sign in again.")
    # signing in happens in a normal browser window: Google won't sign in a remote-controlled one
    sess.open_plain(ub.PLATFORMS[acc["platform"]]["login"])
    S = SIGNIN[acc["id"]] = {"sess": sess, "port": None, "done": False,
                             "state": "Sign in in the browser window, then close that window."}

    def poll():
        t0 = time.time()
        while not S["done"] and not sess.profile_open() and time.time() - t0 < 30:   # waiting for it to open
            time.sleep(0.5)
        while not S["done"] and sess.profile_open():                                # waiting for it to close
            time.sleep(1.5)
        if S["done"]:
            return
        S.update(state="Checking the sign-in…")
        bridge.bump()
        try:
            ok = ub.check_signed_in(acc, app.settings.get("browser", "auto"))
        except Exception as e:
            log.info("sign-in check for %s: %s", acc["label"], e)
            ok = False
        if ok:
            def mark():
                acc["signed_in"] = True
                acc["last_check"] = time.time()
                ub.save_accounts(app.accounts)
                app.accounts_tab.refresh()
                app.accounts_changed()
            app.jobs.call(mark)
            S.update(state="Signed in ✓", done=True, ok=True)
        else:
            S.update(state="Not signed in yet - press Sign in to open the window again.", done=True, ok=False)
        bridge.bump()
    threading.Thread(target=poll, daemon=True).start()
    return {"id": acc["id"], "state": S["state"]}


def signin_state(app, aid):
    S = SIGNIN.get(aid)
    acc = next((x for x in app.accounts if x["id"] == aid), None)
    return {"id": aid, "state": S["state"] if S else "", "done": bool(S and S["done"]), "ok": bool(S and S.get("ok")),
            "label": acc["label"] if acc else ""}


def signin_close(app, aid):
    S = SIGNIN.pop(aid, None)
    if S:
        S["done"] = True
    return True


# ------------------------------------------------------------------------------------------- an account's own look
KEEP = "Keep the clip's own"


def sticky_maps(app):
    from ..captions import CHAT_THEMES, HOOK_STYLES
    from ..layout import CAPTION_POSITIONS
    styles = {"": KEEP}
    styles.update({x["id"]: x["name"] for x in app.styles})
    return [
        ("style_id", "Caption style", styles),
        ("caption_pos", "Caption position", dict({"": KEEP}, **CAPTION_POSITIONS)),
        ("layout", "Layout", {"": KEEP, "split_top": "Face on top, gameplay below",
                              "split_bottom": "Gameplay on top, face below",
                              "face_bubble": "Gameplay full screen, face in a bubble"}),
        ("ratio", "Face size", {"": KEEP, "0.25": "1/4 face (most gameplay)", "0.33": "1/3 face", "0.4": "2/5 face",
                                "0.5": "Half and half", "0.6": "3/5 face (most face)"}),
        ("game_mode", "Gameplay", {"": KEEP, "crop": "Zoom the gameplay to fill",
                                   "fit_blur": "Whole game on a blurred background"}),
        ("zoom", "Camera", {"": "No zooms", "punch": "Zoom in on the loudest moments", "push": "Slow push-in"}),
        ("progress", "Progress bar", {"off": "No progress bar", "on": "Progress bar along the top"}),
        ("sounds", "Sounds", {"": KEEP, "on": "Sounds as small captions", "off": "No sound captions"}),
        ("people", "People", {"": KEEP, "on": "Each person their own colour", "off": "Everyone the same colour"}),
        ("speed", "Speed", {"": KEEP, "1.0": "Normal speed", "1.1": "A bit faster (1.1×)", "1.2": "Faster (1.2×)",
                            "1.25": "Fast (1.25×)"}),
        ("chat", "TTS chat", {"": KEEP, "on": "Chat read out by TTS in a little window",
                              "off": "Hide chat read out by TTS"}),
        ("chat_theme", "TTS chat look", dict({"": KEEP}, **CHAT_THEMES)),
        ("stream_chat", "Stream chat", {"": KEEP, "on": "Show the stream's chat when the clip has one",
                                        "off": "Leave the stream's chat out"}),
        ("hook", "Title on the video", {"clip": "Keep the clip's own title text (if it has one)",
                                        "title": "Show the clip's title over the first seconds",
                                        "off": "No title on the video"}),
        ("hook_style", "Title look", dict({"": KEEP}, **HOOK_STYLES)),
        ("cold_open", "Opening", {"clip": KEEP, "auto": "Play the best bit first, then the clip",
                                  "off": "Play the clip in order"}),
        ("tight", "Start / end", {"clip": KEEP, "on": "Start on the first word, end after the last",
                                  "off": "Keep the full clip"}),
        ("cut_pauses", "Pauses", {"clip": KEEP, "off": "Don't cut pauses",
                                  "ends": "Only cut the silence at the start and end", "0.7": "Cut pauses over 0.7 s",
                                  "1.0": "Cut pauses over 1 s"}),
        ("max_len", "Longest reel", {"0": "No limit", "15": "15 seconds", "30": "30 seconds", "45": "45 seconds",
                                     "60": "60 seconds", "90": "90 seconds"}),
    ]


def sticky_info(app, aid):
    from .. import sticky
    from ..upload import browser as ub
    acc = next(x for x in app.accounts if x["id"] == aid)
    s = sticky.of(acc)
    fields = []
    for key, label, mp in sticky_maps(app):
        cur = s.get(key, "")
        if key == "ratio":
            cur = min(("0.25", "0.33", "0.4", "0.5", "0.6"), key=lambda k: abs(float(k) - float(cur))) if cur else ""
        elif key == "progress":
            cur = "on" if s.get("progress") else "off"
        cur = str(cur if cur is not None else "")
        if cur not in mp:
            cur = list(mp)[0]
        fields.append({"key": key, "label": label, "value": cur, "options": [[k, v] for k, v in mp.items()]})
    return {"id": aid, "title": f"{ub.PLATFORMS[acc['platform']]['name']} - {acc['label']}",
            "enabled": bool(s["enabled"]), "fields": fields, "hashtags": s.get("hashtags", ""),
            "note": s.get("note", ""), "trial": bool(s.get("trial")), "instagram": acc["platform"] == "instagram"}


def sticky_save(app, a):
    from ..upload import browser as ub
    acc = next(x for x in app.accounts if x["id"] == a["id"])
    out = {"enabled": bool(a.get("enabled"))}
    for key, _l, mp in sticky_maps(app):
        v = str((a.get("values") or {}).get(key, list(mp)[0]))
        out[key] = int(v) if key == "max_len" else v
    out["progress"] = out.get("progress") == "on"
    out["hashtags"] = (a.get("hashtags") or "").strip()
    out["note"] = (a.get("note") or "").strip()
    out["trial"] = bool(a.get("trial"))
    acc["sticky"] = out
    acc["preset"] = ""            # its own look now
    ub.save_accounts(app.accounts)
    app.accounts_tab.refresh()
    app.accounts_changed()
    log.info("account %s: own look saved", acc["label"])
    return True


def action(app, bridge, name, a):
    if name == "post.info":
        return post_info(app, a.get("pids") or [])
    if name == "post.go":
        return post_go(app, a)
    if name == "signin.start":
        return signin_start(app, bridge, a)
    if name == "signin.state":
        return signin_state(app, a["id"])
    if name == "signin.close":
        return signin_close(app, a["id"])
    if name == "sticky.info":
        return sticky_info(app, a["id"])
    if name == "sticky.save":
        return sticky_save(app, a)
    raise ValueError(f"unknown action {name}")
