"""Turns a clip project into the final 1080x1920 reel with one FFmpeg pass:
crop face + gameplay, stack/overlay them, burn captions, normalise loudness and
encode on the GPU (NVENC) when available."""
import shutil
import uuid
from pathlib import Path

from . import captions, edit as edit_mod, ffmpeg_tools, paths, project as projmod
from .layout import BUBBLE, BUBBLE_RADIUS, OUT_H, OUT_W, panels
from .util import log, safe_filename


def _job_dir():
    d = paths.WORK_DIR / ("job-" + uuid.uuid4().hex[:10])
    d.mkdir(parents=True, exist_ok=True)
    fonts = d / "fonts"
    fonts.mkdir()
    for f in paths.FONTS_DIR.glob("*.ttf"):
        shutil.copyfile(f, fonts / f.name)
    return d


def _bubble_assets(d):
    from PIL import Image, ImageDraw
    scale = 4
    big = BUBBLE * scale
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, big - 1, big - 1], radius=BUBBLE_RADIUS * scale, fill=255)
    mask = mask.resize((BUBBLE, BUBBLE), Image.LANCZOS)
    mask.save(d / "mask.png")
    ring = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(ring).rounded_rectangle([0, 0, big - 1, big - 1], radius=BUBBLE_RADIUS * scale,
                                           outline=(255, 255, 255, 255), width=7 * scale)
    ring.resize((BUBBLE, BUBBLE), Image.LANCZOS).save(d / "ring.png")


def _sendcmd(d, track, trim_start):
    """Write a sendcmd file that moves the face crop along the tracking path."""
    w, h, path = track
    pts = [(t - trim_start, x, y) for t, x, y in path]
    lines = []
    step = 0.1
    if not pts:
        return None
    t_end = pts[-1][0]
    t = max(0.0, pts[0][0])
    j = 0
    while t <= t_end + 1e-6:
        while j + 1 < len(pts) and pts[j + 1][0] < t:
            j += 1
        if j + 1 < len(pts) and pts[j + 1][0] > pts[j][0]:
            a = (t - pts[j][0]) / (pts[j + 1][0] - pts[j][0])
            a = max(0.0, min(1.0, a))
            x = pts[j][1] + (pts[j + 1][1] - pts[j][1]) * a
            y = pts[j][2] + (pts[j + 1][2] - pts[j][2]) * a
        else:
            x, y = pts[j][1], pts[j][2]
        lines.append(f"{t:.3f} crop@fc x {int(x)}, crop@fc y {int(y)};")
        t += step
    (d / "face.cmd").write_text("\n".join(lines), encoding="utf-8")
    first = pts[0]
    return int(first[1]), int(first[2])


def build_graph(project, d, styles, offset=0.0, with_captions=True, fps=None, src="[0:v]", words=None,
                extra_base=1, pre=None, fxp=None):
    """words: captions already on the output timeline (for edited timelines);
    otherwise the project's words are trimmed to the clip range.
    extra_base: index of the first extra input (bubble mask/ring, then the effects' pictures and sounds).
    fxp: the effects to draw (from fx_plan), already on this graph's clock."""
    lay = project["layout"]
    ltype = lay.get("type", "split_top")
    ratio = float(lay.get("ratio", 0.4))
    p = panels(ltype, ratio)
    trim_start = float((project.get("trim") or [0, None])[0] or 0)
    chains = list(pre or [])
    head = f"{src}setpts=PTS-STARTPTS+{offset:.3f}/TB"
    face_panel = p["face"]
    game_panel = p["game"]
    gb = lay.get("game_box")
    # captions already burned into the clip are left as they are (never blurred)
    cover = projmod.lay_avoid(project)
    if face_panel and game_panel:
        chains.append(head + ",split=2[fsrc][gsrc]")
    elif face_panel:
        chains.append(head + "[fsrc]")
    else:
        chains.append(head + "[gsrc]")
    game_in = "[gsrc]"

    # gameplay
    if game_panel:
        gx, gy, gw, gh = game_panel
        cx, cy, cw, ch = (int(v) for v in gb)
    if not game_panel:
        pass
    elif lay.get("game_mode") == "fit_blur":
        q = 4
        chains.append(f"{game_in}crop={cw}:{ch}:{cx}:{cy},split=2[g1][g2]")
        chains.append(f"[g1]scale={gw // q}:{gh // q}:force_original_aspect_ratio=increase,"
                      f"crop={gw // q}:{gh // q},boxblur=8:2,scale={gw}:{gh},eq=brightness=-0.07[gbg]")
        chains.append(f"[g2]scale={gw}:{gh}:force_original_aspect_ratio=decrease:flags=lanczos[gfg]")
        chains.append("[gbg][gfg]overlay=(W-w)/2:(H-h)/2,setsar=1[game]")
    else:
        # a box drawn freely (any shape) fills its panel; the overflow is trimmed evenly
        chains.append(f"{game_in}crop={cw}:{ch}:{cx}:{cy},scale={gw}:{gh}:force_original_aspect_ratio=increase:"
                      f"flags=lanczos,crop={gw}:{gh},setsar=1[game]")
    if not game_panel and not face_panel:
        raise RuntimeError("This layout has nothing to show.")

    # face
    if face_panel:
        fx, fy, fw, fh = face_panel
        track = lay.get("face_track") if (lay.get("face_follow") and words is None) else None
        if track and not lay.get("face_manual"):
            first = _sendcmd(d, track, trim_start)
            tw, th = int(track[0]), int(track[1])
            x0, y0 = first if first else (0, 0)
            chains.append(f"[fsrc]sendcmd=f=face.cmd,crop@fc={tw}:{th}:{x0}:{y0},"
                          f"scale={fw}:{fh}:flags=lanczos,setsar=1[face]")
        else:
            bx, by, bw, bh = (int(v) for v in lay["face_box"])
            chains.append(f"[fsrc]crop={bw}:{bh}:{bx}:{by},scale={fw}:{fh}:force_original_aspect_ratio=increase:"
                          f"flags=lanczos,crop={fw}:{fh},setsar=1[face]")
        if ltype == "cam_only":
            chains.append("[face]null[stack]")
        elif ltype == "split_top":
            chains.append("[face][game]vstack=inputs=2[stack]")
        elif ltype == "split_bottom":
            chains.append("[game][face]vstack=inputs=2[stack]")
        else:  # bubble
            _bubble_assets(d)
            chains.append("[face]format=yuva420p[fa];[%d:v]format=gray,scale=%d:%d[mk];[fa][mk]alphamerge[fm]"
                          % (extra_base, BUBBLE, BUBBLE))
            chains.append(f"[game][fm]overlay={fx}:{fy}[ov1];[ov1][{extra_base + 1}:v]overlay={fx}:{fy}[stack]")
    else:
        chains.append("[game]null[stack]")

    tail = "[stack]"
    post = []
    ed = edit_mod.settings_of(project)
    segs = edit_mod.segments(project)
    total = max(0.5, edit_mod.duration(segs))
    zoom = ed.get("zoom") or ""
    fxp = fxp or {}
    shift = fxp.get("shift", 0.0)
    bumps = []
    if zoom == "punch":
        times = [edit_mod.to_timeline(t, segs) for t in edit_mod.loud_moments(project)]
        bumps = [f"0.14*clip((t-{t + shift - 0.15:.2f})/0.12,0,1)*clip(({t + shift + 1.1:.2f}-t)/0.35,0,1)"
                 for t in times if t is not None]
    for it in fxp.get("zooms", []):     # zoom punches placed on the timeline
        a, b = it["at"], it["at"] + it["dur"]
        bumps.append(f"{it['amount']:.3f}*clip((t-{a - 0.05:.2f})/0.12,0,1)*clip(({b:.2f}-t)/0.3,0,1)")
    shakes = [f"{it['amount']:.2f}*between(t,{it['at']:.2f},{it['at'] + it['dur']:.2f})*"
              f"(1-(t-{it['at']:.2f})/{it['dur'] + 0.05:.2f})" for it in fxp.get("shakes", [])]
    sh = f"min(1,{'+'.join(shakes)})" if shakes else ""
    if zoom == "push":
        z = f"(1+0.09*min(t/{total:.3f},1))"
    else:
        z = f"(1+{'+'.join(bumps)})" if bumps else "1"
    if sh:    # a shake needs a little room to move in
        z = f"({z}+0.05*{sh})"
    if z != "1":
        # the picture zooms (and shakes), the captions don't (they're added after)
        cx = f"(iw-{OUT_W})/2*(1+0.9*sin(t*71)*{sh})" if sh else f"(iw-{OUT_W})/2"
        cy = f"(ih-{OUT_H})/2*(1+0.9*cos(t*53)*{sh})" if sh else f"(ih-{OUT_H})/2"
        chains.append(f"{tail}scale=w='trunc({OUT_W}*{z}/2)*2':h='trunc({OUT_H}*{z}/2)*2':eval=frame:"
                      f"flags=bicubic,crop={OUT_W}:{OUT_H}:'{cx}':'{cy}'[zoomed]")
        tail = "[zoomed]"
    # stickers, emotes and text pops (under the captions)
    base = extra_base + (2 if ltype == "face_bubble" else 0)
    for k, it in enumerate(fxp.get("images", [])):
        a, b = it["at"], it["at"] + it["dur"]
        fo = max(0.0, b - 0.18)
        still = fxp.get("still")      # a still shows the effect fully in (no fade, no bounce)
        fades = "" if still else f",fade=t=in:st={a:.3f}:d=0.12:alpha=1,fade=t=out:st={fo:.3f}:d=0.18:alpha=1"
        chains.append(f"[{base + k}:v]format=rgba,scale={it['w']}:{it['h']}:flags=lanczos,"
                      f"setpts=PTS-STARTPTS+{a:.3f}/TB{fades}[fx{k}]")
        x = int(it["x"] * OUT_W - it["w"] / 2)
        y = int(it["y"] * OUT_H - it["h"] / 2)
        ys = str(y) if still else f"{y}+60*pow(max(0,1-(t-{a:.3f})/0.22),3)"
        chains.append(f"{tail}[fx{k}]overlay=x={x}:y='{ys}':"
                      f"enable='between(t,{a:.3f},{b:.3f})':eof_action=pass[fxo{k}]")
        tail = f"[fxo{k}]"
    has_words = bool((project.get("transcript") or {}).get("words"))
    if ed.get("hook_text") and project.get("title") and ed["hook_text"] == (project.get("name") or "")[:60] \
            and project["title"][:60] != ed["hook_text"]:
        ed = dict(ed, hook_text=project["title"][:60])    # the clip was renamed after its title was set
    hook = ({"text": ed["hook_text"], "dur": float(ed["hook_dur"]), "style": ed.get("hook_style", "box")}
            if ed.get("hook_text") else None)
    if with_captions and ((project.get("captions_on", True) and has_words) or hook):
        style = captions.get_style(styles, project.get("style_id") or "bold_pop")
        ov = project.get("style_overrides") or {}
        style = dict(style, **ov)
        style["show_sound_tags"] = bool(project.get("sound_tags", True))   # (laughing), (explosion)... small
        style["speaker_tint"] = bool(project.get("speaker_tint", True))   # each person their own colour
        trim = project.get("trim") or [0, None]
        if words is None:
            src_words, trim_range = (project.get("transcript") or {}).get("words") or [], (float(trim[0] or 0), trim[1])
        else:
            src_words, trim_range = words, None
        if not (project.get("captions_on", True) and has_words):
            src_words = []
        if project.get("chat_window", True) is False:   # the look hides chat read out by TTS
            chat_ids = {k for k, v in ((project.get("transcript") or {}).get("speakers") or {}).items()
                        if v.get("chat")}
            src_words = [w for w in src_words if w.get("spk") not in chat_ids]
        ass, _ = captions.build_ass(src_words, (project.get("transcript") or {}).get("speakers"),
                                    style, ltype, ratio, project.get("caption_pos", "split"), trim_range,
                                    y_override=caption_y_over_cover(project, cover), hook=hook)
        (d / "subs.ass").write_text(ass, encoding="utf-8")
        post.append("ass=subs.ass:fontsdir=fonts")
    if fps:
        post.append(f"fps={fps}")
    if ed.get("progress"):
        # a bar across the top that fills as the reel plays (people stay when they can see the end coming)
        chains.append(tail + ",".join(post) + "[pre_pb]")
        chains.append(f"color=c=0xFFD400:s={OUT_W}x10:r={fps or 60}[pbar]")
        chains.append(f"[pre_pb][pbar]overlay=x='-w+w*min(t/{total:.3f},1)':y=0:shortest=1,format=yuv420p[vout]")
        return ";".join(chains)
    post.append("format=yuv420p")
    chains.append(tail + ",".join(post) + "[vout]")
    return ";".join(chains)


def caption_y_over_cover(project, cover):
    """When old captions are blurred inside a full-frame (vertical) clip, put the
    new captions right over them so the blur is hidden."""
    lay = project["layout"]
    if not cover or lay.get("type") != "gameplay_only" or project.get("caption_pos") not in ("lower", "cover"):
        return None
    gx, gy, gw, gh = lay.get("game_box") or [0, 0, 1, 1]
    cy = cover[1] + cover[3] / 2
    if not (gy < cy < gy + gh):
        return None
    if lay.get("game_mode") == "fit_blur":
        return None
    return int((cy - gy) / gh * OUT_H)


def video_src(project):
    """The clip's video - or its keyed copy when the green screen is being removed (keyer.py)."""
    try:
        from . import keyer
        k = keyer.ready(project)
        if k:
            return str(k)
    except Exception:
        pass
    return str(project["source"])


def _first_fx_sound(project, ltype, n_main, fxp):
    """Input index of the first effect sound: after the clip input(s), the bubble's two pictures and the
    effects' pictures."""
    return n_main + (2 if ltype == "face_bubble" else 0) + len(fxp["images"])


def _inputs(project, start, dur, ltype):
    args = []
    if start > 0:
        args += ["-ss", f"{start:.3f}"]
    if dur:
        args += ["-t", f"{dur:.3f}"]
    args += ["-i", video_src(project)]
    if ltype == "face_bubble":
        args += ["-loop", "1", "-i", "mask.png", "-loop", "1", "-i", "ring.png"]
    return args


def fx_plan(project, d, segs=None, shift=0.0, window=None, sounds=True):
    """The effects to put in: pictures (stickers, emotes, text pops) as extra inputs, sounds as extra
    inputs, zooms and shakes as numbers. Times are on the reel's clock plus shift.
    window=(a, b): only what shows between a and b (stills)."""
    from . import fx as fxmod
    plan = {"shift": shift, "images": [], "sounds": [], "zooms": [], "shakes": [], "args": []}
    try:
        segs = segs if segs is not None else edit_mod.segments(project)
        items = fxmod.placed(project, segs, shift)
    except Exception as e:      # an effect must never stop a reel being made
        log.warning("effects skipped: %s", e)
        return plan
    for it in items:
        if window and (it["at"] + it["dur"] < window[0] or it["at"] > window[1]):
            continue
        k = it["kind"]
        try:
            if k in ("sticker", "text"):
                if k == "text":
                    if not it.get("text", "").strip():
                        continue
                    f = d / f"text-{it['id']}.png"
                    w, h = fxmod.text_png(it, f)
                else:
                    f = Path(it["file"])
                    iw, ih = fxmod.image_size(f)
                    w = max(16, int(OUT_W * it["size"]) // 2 * 2)
                    h = max(16, int(w * ih / max(1, iw)) // 2 * 2)
                anim = f.suffix.lower() == ".gif"
                plan["images"].append(dict(it, w=w, h=h, f=str(f.resolve())))
                plan["args"] += (["-ignore_loop", "0"] if anim else ["-loop", "1", "-framerate", "30"]) + \
                    ["-t", f"{it['dur'] + 0.1:.3f}", "-i", str(f.resolve())]
            elif k == "zoom":
                plan["zooms"].append(it)
            elif k == "shake":
                plan["shakes"].append(it)
        except Exception as e:
            log.warning("effect skipped: %s", e)
    if sounds:
        for it in items:
            if it["kind"] == "sfx" and it.get("vol", 0) > 0:
                plan["sounds"].append(it)
    return plan


def _fx_sound_args(plan):
    out = []
    for it in plan["sounds"]:
        out += ["-i", str(Path(it["file"]).resolve())]
    return out


def _mix(main, plan, first, zero=0.0, tag="m"):
    """Mix the effect sounds (inputs first, first+1...) into the main sound. Returns (filters, label)."""
    parts, labels = [], []
    for j, it in enumerate(plan["sounds"]):
        delay = (it["at"] - zero) * 1000
        if delay < -50:
            continue
        parts.append(f"[{first + j}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                     f"volume={it['vol']:.2f},adelay={max(0, int(delay))}:all=1[{tag}s{j}]")
        labels.append(f"[{tag}s{j}]")
    if not labels:
        return [], main
    parts.append(f"{main}aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[{tag}m0];"
                 f"[{tag}m0]{''.join(labels)}amix=inputs={len(labels) + 1}:normalize=0:duration=first:"
                 f"dropout_transition=0[{tag}mix]")
    return parts, f"[{tag}mix]"


def out_fps(project, setting):
    src = float(project["info"].get("fps") or 30)
    if setting == "30":
        return 30
    if setting == "60":
        return 60 if src > 45 else None
    return 60 if src > 61 else None   # keep the clip's rate, cap at 60


def render(project, out_path, settings, styles, progress=None, cancel=None, preview_seconds=None,
           preview_from=None, live_size=None):
    """Render the reel. Returns the output path.
    live_size=(w, h): don't render - get things ready to play the reel straight away instead. Returns
    {"args": fn(t) -> ffmpeg command writing raw frames, "wav": its sound, "duration", "cwd", "dir"}."""
    info = project["info"]
    trim = project.get("trim") or [0, None]
    t0 = float(trim[0] or 0)
    t1 = float(trim[1] or info["duration"])
    ltype = project["layout"].get("type", "split_top")
    fps = out_fps(project, settings.get("fps"))
    plain = edit_mod.is_plain(project)
    try:
        speed = min(2.0, max(0.5, float(edit_mod.settings_of(project).get("speed") or 1.0)))
    except (TypeError, ValueError):
        speed = 1.0
    if preview_seconds is not None and preview_seconds < 10:
        speed = 1.0   # stills and tiny previews: no point
    tempo = f"atempo={speed:.3f}," if abs(speed - 1) > 0.01 else ""
    d = _job_dir()
    keep = False
    try:
        if plain:
            start, dur = t0, max(0.1, t1 - t0)
            offset = 0.0
            if preview_seconds:
                pf = max(t0, min(preview_from if preview_from is not None else t0, t1 - 0.5))
                offset = pf - t0
                start, dur = pf, min(preview_seconds, t1 - pf)
            fxp = fx_plan(project, d, window=(offset, offset + dur) if preview_seconds else None)
            graph = build_graph(project, d, styles, offset=offset, fps=fps, fxp=fxp)
            args = _inputs(project, start, dur, ltype) + fxp["args"]
            args += _fx_sound_args(fxp)
            audio_map = ["-map", "0:a:0"]
            af = tempo + ("loudnorm=I=-14:TP=-1.5:LRA=11" if settings.get("loudnorm", True) else "")
            mix, mlabel = _mix("[0:a]", fxp, _first_fx_sound(project, ltype, 1, fxp), zero=offset)
            if info.get("has_audio") and mix:
                graph += ";" + ";".join(mix) + f";{mlabel}{af.strip(',') or 'anull'}[cata]"
                audio_map = ["-map", "[cata]"]
            elif info.get("has_audio") and af.strip(","):
                audio_map = ["-af", af.strip(",")] + audio_map
        else:
            # edited timeline: each piece is its own input, joined with concat
            segs = edit_mod.segments(project)
            dur = edit_mod.duration(segs)
            if preview_seconds:
                dur = min(dur, max(preview_seconds, 6.0))
            args = []
            pre = []
            labels = ""
            for i, (s0, e0) in enumerate(segs):
                args += ["-ss", f"{s0:.3f}", "-t", f"{e0 - s0:.3f}", "-i", video_src(project)]
                if info.get("has_audio"):
                    pre.append(f"[{i}:v]setpts=PTS-STARTPTS[sv{i}];[{i}:a]asetpts=PTS-STARTPTS,aresample=48000[sa{i}]")
                    labels += f"[sv{i}][sa{i}]"
                else:
                    pre.append(f"[{i}:v]setpts=PTS-STARTPTS[sv{i}]")
                    labels += f"[sv{i}]"
            n = len(segs)
            fxp = fx_plan(project, d, segs)
            if info.get("has_audio"):
                pre.append(f"{labels}concat=n={n}:v=1:a=1[catv][cata0]")
                ln = ",loudnorm=I=-14:TP=-1.5:LRA=11" if settings.get("loudnorm", True) else ""
                mix, mlabel = _mix("[cata0]", fxp, _first_fx_sound(project, ltype, n, fxp))
                pre += mix
                pre.append(f"{mlabel}{tempo}anull{ln}[cata]")
            else:
                pre.append(f"{labels}concat=n={n}:v=1:a=0[catv]")
            words = edit_mod.timeline_words((project.get("transcript") or {}).get("words") or [], segs)
            graph = build_graph(project, d, styles, fps=fps, src="[catv]", words=words, extra_base=n, pre=pre, fxp=fxp)
            if ltype == "face_bubble":
                args += ["-loop", "1", "-i", "mask.png", "-loop", "1", "-i", "ring.png"]
            args += fxp["args"] + _fx_sound_args(fxp)
            audio_map = ["-map", "[cata]"]
        enc = ffmpeg_tools.pick_encoder(settings.get("encoder", "auto"))
        fast = bool(settings.get("fast_preview"))
        vlabel = "[vout]"
        if tempo:   # faster reel: speed up the finished picture (captions and bar included, so all stays in sync)
            graph += f";[vout]setpts=PTS/{speed:.3f},fps={fps or 60}[vspd]"
            vlabel = "[vspd]"
            dur = dur / speed
        if live_size:
            keep = True
            return _live(project, settings, info, plain, args, graph, vlabel, dur, tempo, d, live_size,
                         locals().get("start", t0), locals().get("segs"), fxp)
        if fast:   # the editor's Play: small and quick, it's only for watching
            graph += f";{vlabel}scale=540:960:flags=fast_bilinear,fps=30[vfast]"
            vlabel = "[vfast]"
        args += ["-filter_complex", graph, "-map", vlabel]
        if info.get("has_audio"):
            args += audio_map + ["-c:a", "aac", "-b:a", "128k" if fast else "192k", "-ar", "48000", "-ac", "2"]
        if fast:
            args += (["-c:v", "h264_nvenc", "-preset", "p1", "-rc", "vbr", "-cq", "30", "-b:v", "0"]
                     if enc == "h264_nvenc" else ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28"]) + \
                ["-pix_fmt", "yuv420p"]
        else:
            args += ffmpeg_tools.encoder_args(enc, settings.get("quality", "high"), dur)
        args += ["-movflags", "+faststart", "-t", f"{dur:.3f}"]
        tmp_out = d / "out.mp4"
        args.append(str(tmp_out))
        try:
            ffmpeg_tools.run_ffmpeg(args, dur, progress, cancel, cwd=str(d),
                                    label="Rendering" if not preview_seconds else "Rendering preview")
        except RuntimeError as e:
            if enc == "h264_nvenc":   # GPU encoder hiccup: fall back to the CPU encoder once
                log.warning("NVENC failed, retrying with x264: %s", e)
                i = args.index("-c:v")
                end = args.index("-movflags")
                args[i:end] = ffmpeg_tools.encoder_args("libx264", settings.get("quality", "high"), dur)
                ffmpeg_tools.run_ffmpeg(args, dur, progress, cancel, cwd=str(d))
            else:
                raise
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp_out), str(out_path))
        if settings.get("save_srt") and not preview_seconds and (project.get("transcript") or {}).get("words"):
            style = captions.get_style(styles, project.get("style_id") or "bold_pop")
            if plain:
                srt = captions.build_srt(project["transcript"]["words"], project["transcript"].get("speakers"),
                                         style, (t0, t1))
            else:
                srt = captions.build_srt(words, project["transcript"].get("speakers"), style, None)
            out_path.with_suffix(".srt").write_text(srt, encoding="utf-8")
        if progress:
            progress(1.0, "Done")
        return out_path
    finally:
        if not keep:
            shutil.rmtree(d, ignore_errors=True)


def _live(project, settings, info, plain, args, graph, vlabel, dur, tempo, d, size, start, segs, fxp=None):
    """Instant preview: the reel's own filters, run as it plays at preview size (no file is written).
    The sound is made first (it takes a moment), the picture is made while you watch."""
    lw, lh = size
    g = graph + f";{vlabel}fps=30,scale={lw}:{lh}:flags=fast_bilinear[vlive]"
    if "[cata]" in graph:
        g += ";[cata]anullsink"   # the sound is played from its own file
    base = [ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin"] + list(args) + \
        ["-filter_complex", g, "-map", "[vlive]", "-an", "-t", f"{dur:.3f}"]

    def at(t):
        return base + (["-ss", f"{t:.3f}"] if t > 0.05 else []) + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]

    wav = d / "live.wav"
    if info.get("has_audio"):
        src = video_src(project)
        fxp = fxp or {"sounds": []}
        if plain:
            a = ["-ss", f"{start:.3f}", "-t", f"{dur * (1.0 if not tempo else float(tempo[7:-1])):.3f}", "-i", src]
            mix, ml = _mix("[0:a]", fxp, 1, zero=start - t0_of(project))
            if mix:
                cmd = a + _fx_sound_args(fxp) + ["-filter_complex", ";".join(mix) + f";{ml}{tempo}anull[ca]", "-map", "[ca]"]
            else:
                fl = ["-af", tempo.rstrip(",")] if tempo else []
                cmd = a + fl + ["-map", "0:a:0"]
        else:
            a, ch = [], []
            for i, (s0, e0) in enumerate(segs):
                a += ["-ss", f"{s0:.3f}", "-t", f"{e0 - s0:.3f}", "-i", src]
                ch.append(f"[{i}:a]asetpts=PTS-STARTPTS,aresample=48000[sa{i}]")
            n = len(segs)
            mix, ml = _mix("[ca0]", fxp, n)
            fc = ";".join(ch) + ";" + "".join(f"[sa{i}]" for i in range(n)) + \
                f"concat=n={n}:v=0:a=1[ca0];" + "".join(m + ";" for m in mix) + f"{ml}{tempo}anull[ca]"
            cmd = a + _fx_sound_args(fxp) + ["-filter_complex", fc, "-map", "[ca]"]
        res = ffmpeg_tools.run([ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y"] + cmd +
                               ["-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(wav)], timeout=120)
        if res.returncode != 0:
            log.warning("live preview sound: %s", res.stderr[-300:])
    return {"args": at, "wav": str(wav) if wav.exists() else None, "duration": float(dur), "cwd": str(d),
            "dir": str(d)}


def t0_of(project):
    return float((project.get("trim") or [0, None])[0] or 0)


def _fit(text, n):
    """Shorten a note to n characters at a ' · ' or word boundary (no half words off the edge)."""
    if len(text) <= n:
        return text
    parts = text.split(" · ")
    out = ""
    for p in parts:
        nxt = f"{out} · {p}" if out else p
        if len(nxt) > n:
            break
        out = nxt
    return out or text[:n].rsplit(" ", 1)[0]


def compare_grid(videos, labels, out_path, settings, progress=None, cancel=None, notes=None):
    """Several renders of one clip side by side in one video, in two rows with space between them and each
    one's name in a banner above it, for comparing presets at a glance. Sound comes from the first one."""
    n = len(videos)
    rows = 1 if n <= 3 else 2
    cols = -(-n // rows)
    tw, th = (360, 640) if cols <= 4 else (300, 534)
    gap, ban = 28, 74                   # space between videos, name banner height
    cell_w, cell_h = tw, th + ban
    W = cols * cell_w + (cols + 1) * gap
    H = rows * cell_h + (rows + 1) * gap
    W, H = W + W % 2, H + H % 2
    durs = [ffmpeg_tools.probe(v)["duration"] for v in videos]
    dur = max(durs)
    d = _job_dir()
    try:
        args, parts, layout = [], [], []
        for i, (v, lab) in enumerate(zip(videos, labels)):
            args += ["-i", str(v)]
            letter, _, name = lab.partition("  ")
            (d / f"l{i}.txt").write_text(letter.strip(), encoding="utf-8")
            (d / f"n{i}.txt").write_text(name.strip() or lab, encoding="utf-8")
            (d / f"d{i}.txt").write_text(_fit(((notes or [""] * n)[i] or ""), 30), encoding="utf-8")
            parts.append(
                f"[{i}:v]scale={tw}:{th}:flags=lanczos,setsar=1,fps=60,"
                f"tpad=stop_mode=clone:stop_duration={dur - durs[i] + 0.1:.3f},"
                f"pad={cell_w}:{cell_h}:0:{ban}:color=0x1c1c22,"
                f"drawbox=x=10:y=12:w=50:h=50:color=0xFFD400:t=fill,"
                f"drawtext=fontfile=fonts/Poppins-Black.ttf:textfile=l{i}.txt:fontsize=36:fontcolor=0x111111:"
                f"x=10+(50-tw)/2:y=12+(50-th)/2,"
                f"drawtext=fontfile=fonts/Poppins-Bold.ttf:textfile=n{i}.txt:fontsize=24:fontcolor=white:x=70:y=12,"
                f"drawtext=fontfile=fonts/Poppins-SemiBold.ttf:textfile=d{i}.txt:fontsize=14:fontcolor=0xB8B8C4:"
                f"x=70:y=46[t{i}]")
            r, c = divmod(i, cols)
            layout.append(f"{gap + c * (cell_w + gap)}_{gap + r * (cell_h + gap)}")
        graph = ";".join(parts) + f";color=c=0x0e0e12:s={W}x{H}:r=60:d={dur + 0.2:.2f}[bg];" + \
            "".join(f"[t{i}]" for i in range(n)) + \
            f"xstack=inputs={n}:layout={'|'.join(layout)}:fill=0x0e0e12[grid];" \
            f"[bg][grid]overlay=0:0:shortest=1[vout]" if n > 1 else \
            parts[0] + f";color=c=0x0e0e12:s={W}x{H}:r=60:d={dur + 0.2:.2f}[bg];[bg][t0]overlay={gap}:{gap}:shortest=1[vout]"
        enc = ffmpeg_tools.pick_encoder(settings.get("encoder", "auto"))
        args += ["-filter_complex", graph, "-map", "[vout]", "-map", "0:a?", "-c:a", "aac", "-b:a", "192k",
                 *ffmpeg_tools.encoder_args(enc, settings.get("quality", "high"), dur),
                 "-movflags", "+faststart", "-t", f"{dur:.3f}", str(d / "grid.mp4")]
        try:
            ffmpeg_tools.run_ffmpeg(args, dur, progress, cancel, cwd=str(d), label="Putting them side by side")
        except RuntimeError:
            if enc != "h264_nvenc":
                raise
            i, end = args.index("-c:v"), args.index("-movflags")
            args[i:end] = ffmpeg_tools.encoder_args("libx264", settings.get("quality", "high"), dur)
            ffmpeg_tools.run_ffmpeg(args, dur, progress, cancel, cwd=str(d), label="Putting them side by side")
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(d / "grid.mp4"), str(out_path))
        return out_path
    finally:
        shutil.rmtree(d, ignore_errors=True)


def render_still(project, t, out_png, styles, with_captions=True):
    """One composed frame at source time t (for previews)."""
    info = project["info"]
    trim = project.get("trim") or [0, None]
    t0 = float(trim[0] or 0)
    t = max(0.0, min(t, info["duration"] - 0.05))
    d = _job_dir()
    try:
        ltype = project["layout"].get("type", "split_top")
        segs = edit_mod.segments(project)
        tl = edit_mod.to_timeline(t, segs)
        off = max(0.0, t - t0)
        fxp = fx_plan(project, d, segs, shift=off - tl, window=(off - 0.02, off + 0.02), sounds=False) \
            if tl is not None and (project.get("edit") or {}).get("fx") else None
        if fxp:
            fxp["still"] = True
        graph = build_graph(project, d, styles, offset=off, with_captions=with_captions, fxp=fxp)
        args = _inputs(project, t, None, ltype) + (fxp["args"] if fxp else [])
        args += ["-filter_complex", graph, "-map", "[vout]", "-frames:v", "1", str(Path(out_png).resolve())]
        ffmpeg_tools.run_ffmpeg(args, 1, None, None, cwd=str(d), label="Preview")
        return out_png
    finally:
        shutil.rmtree(d, ignore_errors=True)


def style_preview(style, out_png, t=None, background=None):
    """Render the sample captions in a style over a background (for the Styles tab)."""
    words = captions.sample_words()
    speakers = {"S1": {"name": "Clive", "color": captions.SPEAKER_COLORS[0]},
                "S2": {"name": "You", "color": captions.SPEAKER_COLORS[1]}}
    ass, chunks = captions.build_ass(words, speakers, style, "gameplay_only", 0.4, "center")
    if t is None:
        c = chunks[0]
        t = c[min(1, len(c) - 1)]["s"] + 0.2
    d = _job_dir()
    try:
        (d / "subs.ass").write_text(ass, encoding="utf-8")
        if background is not None and Path(background).exists():
            inp = ["-loop", "1", "-i", str(Path(background).resolve())]
            pre = f"scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,crop={OUT_W}:{OUT_H},"
        else:
            inp = ["-f", "lavfi", "-i", f"gradients=s={OUT_W}x{OUT_H}:c0=0x283048:c1=0x6a3093:x0=0:y0=0:x1={OUT_W}:y1={OUT_H}"]
            pre = ""
        graph = f"[0:v]{pre}setpts=PTS-STARTPTS+{t:.3f}/TB,ass=subs.ass:fontsdir=fonts,format=rgb24[v]"
        args = inp + ["-filter_complex", graph, "-map", "[v]", "-frames:v", "1", str(Path(out_png).resolve())]
        ffmpeg_tools.run_ffmpeg(args, 1, None, None, cwd=str(d), label="Preview")
        return out_png
    finally:
        shutil.rmtree(d, ignore_errors=True)


def output_name(project, settings):
    out_dir = Path(settings.get("output_dir") or paths.default_output_dir())
    base = safe_filename(project.get("title") or project.get("name") or "reel")
    p = out_dir / f"{base}.mp4"
    n = 2
    while p.exists() and str(p) != project.get("output"):
        p = out_dir / f"{base} ({n}).mp4"
        n += 1
    return p
