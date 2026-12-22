"""Turns a clip project into the final 1080x1920 reel with one FFmpeg pass:
crop face + gameplay, stack/overlay them, burn captions, normalise loudness and
encode on the GPU (NVENC) when available."""
import os
import shutil
import threading
import uuid
from pathlib import Path

from . import captions, chat as chat_mod, edit as edit_mod, ffmpeg_tools, paths, project as projmod
from .layout import BUBBLE, BUBBLE_RADIUS, OUT_H, OUT_W, chat_panel, panels
from .util import log, safe_filename


CHAT_ALPHA = 0.9        # the chat panel lets a little of the game show through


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
                extra_base=1, pre=None, shift=0.0):
    """words: captions already on the output timeline (for edited timelines);
    otherwise the project's words are trimmed to the clip range.
    extra_base: index of the first extra input (the bubble's mask and ring).
    shift: this graph's clock minus the reel's (a still of an edited timeline)."""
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
    chat_box, chat_on, _ = chat_mod.state(project)
    outs = (["[fsrc]"] if face_panel else []) + (["[gsrc]"] if game_panel or not face_panel else []) + \
        (["[csrc]"] if chat_on else [])
    chains.append(head + (f",split={len(outs)}" if len(outs) > 1 else "") + "".join(outs))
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
    if chat_on:      # the chat, a little see-through, over the picture (it doesn't zoom or shake with it)
        bx, by, bw, bh = chat_mod.visible(chat_box)
        px, py, pw, ph = chat_panel(ltype, ratio, bw / max(1, bh), project.get("caption_pos", "split"),
                                    lay.get("chat_place"))
        chains.append(f"[csrc]crop={bw}:{bh}:{bx}:{by},scale={pw}:{ph}:flags=lanczos,setsar=1,format=rgba,"
                      f"colorchannelmixer=aa={CHAT_ALPHA}[chat]")
    ed = edit_mod.settings_of(project)
    segs = edit_mod.segments(project)
    total = max(0.5, edit_mod.duration(segs))
    zoom = ed.get("zoom") or ""
    z = "1"
    if zoom == "punch":
        times = [edit_mod.to_timeline(t, segs) for t in edit_mod.loud_moments(project)]
        bumps = [f"0.14*clip((t-{t + shift - 0.15:.2f})/0.12,0,1)*clip(({t + shift + 1.1:.2f}-t)/0.35,0,1)"
                 for t in times if t is not None]
        z = f"(1+{'+'.join(bumps)})" if bumps else "1"
    elif zoom == "push":
        z = f"(1+0.09*min(t/{total:.3f},1))"
    if z != "1":
        # the picture zooms, the captions don't (they're added after)
        chains.append(f"{tail}scale=w='trunc({OUT_W}*{z}/2)*2':h='trunc({OUT_H}*{z}/2)*2':eval=frame:"
                      f"flags=bicubic,crop={OUT_W}:{OUT_H}:(iw-{OUT_W})/2:(ih-{OUT_H})/2[zoomed]")
        tail = "[zoomed]"
    if chat_on:
        chains.append(f"{tail}[chat]overlay={px}:{py}[chato]")
        tail = "[chato]"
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
        style["speaker_tint"] = bool(project.get("speaker_tint", False))   # each person their own colour
        style["chat_theme"] = project.get("chat_theme") or "classic"      # the TTS chat window's look
        style["chat_panel"] = [px, py, pw, ph] if chat_on else None       # ...kept clear of the stream's chat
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
    if chat_mod.scanned(project) is None:     # never looked for chat (the editor wasn't opened): a second's work
        chat_mod.scan(project)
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
            graph = build_graph(project, d, styles, offset=offset, fps=fps)
            args = _inputs(project, start, dur, ltype)
            audio_map = ["-map", "0:a:0"]
            af = tempo + ("loudnorm=I=-14:TP=-1.5:LRA=11" if settings.get("loudnorm", True) else "")
            if info.get("has_audio") and af.strip(","):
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
            if info.get("has_audio"):
                pre.append(f"{labels}concat=n={n}:v=1:a=1[catv][cata0]")
                ln = ",loudnorm=I=-14:TP=-1.5:LRA=11" if settings.get("loudnorm", True) else ""
                pre.append(f"[cata0]{tempo}anull{ln}[cata]")
            else:
                pre.append(f"{labels}concat=n={n}:v=1:a=0[catv]")
            words = edit_mod.timeline_words((project.get("transcript") or {}).get("words") or [], segs)
            graph = build_graph(project, d, styles, fps=fps, src="[catv]", words=words, extra_base=n, pre=pre)
            if ltype == "face_bubble":
                args += ["-loop", "1", "-i", "mask.png", "-loop", "1", "-i", "ring.png"]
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
                         locals().get("start", t0), locals().get("segs"))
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
            k = speed if tempo else 1.0          # a faster reel: its subtitles come sooner too
            quick = lambda ws: ws if k == 1.0 else [dict(w, s=float(w["s"]) / k, e=float(w["e"]) / k) for w in ws]
            if plain:
                srt = captions.build_srt(quick(project["transcript"]["words"]), project["transcript"].get("speakers"),
                                         style, (t0 / k, t1 / k))
            else:
                srt = captions.build_srt(quick(words), project["transcript"].get("speakers"), style, None)
            out_path.with_suffix(".srt").write_text(srt, encoding="utf-8")
        if progress:
            progress(1.0, "Done")
        return out_path
    finally:
        if not keep:
            shutil.rmtree(d, ignore_errors=True)


def _live(project, settings, info, plain, args, graph, vlabel, dur, tempo, d, size, start, segs):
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
        if plain:
            a = ["-ss", f"{start:.3f}", "-t", f"{dur * (1.0 if not tempo else float(tempo[7:-1])):.3f}", "-i", src]
            fl = ["-af", tempo.rstrip(",")] if tempo else []
            cmd = a + fl + ["-map", "0:a:0"]
        else:
            a, ch = [], []
            for i, (s0, e0) in enumerate(segs):
                a += ["-ss", f"{s0:.3f}", "-t", f"{e0 - s0:.3f}", "-i", src]
                ch.append(f"[{i}:a]asetpts=PTS-STARTPTS,aresample=48000[sa{i}]")
            n = len(segs)
            fc = ";".join(ch) + ";" + "".join(f"[sa{i}]" for i in range(n)) + \
                f"concat=n={n}:v=0:a=1[ca0];[ca0]{tempo}anull[ca]"
            cmd = a + ["-filter_complex", fc, "-map", "[ca]"]
        res = ffmpeg_tools.run([ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y"] + cmd +
                               ["-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(wav)], timeout=120)
        if res.returncode != 0:
            log.warning("live preview sound: %s", res.stderr[-300:])
    return {"args": at, "wav": str(wav) if wav.exists() else None, "duration": float(dur), "cwd": str(d),
            "dir": str(d)}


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
                f"drawtext=expansion=none:fontfile=fonts/Poppins-Black.ttf:textfile=l{i}.txt:fontsize=36:fontcolor=0x111111:"
                f"x=10+(50-tw)/2:y=12+(50-th)/2,"
                f"drawtext=expansion=none:fontfile=fonts/Poppins-Bold.ttf:textfile=n{i}.txt:fontsize=24:fontcolor=white:x=70:y=12,"
                f"drawtext=expansion=none:fontfile=fonts/Poppins-SemiBold.ttf:textfile=d{i}.txt:fontsize=14:fontcolor=0xB8B8C4:"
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
        graph = build_graph(project, d, styles, offset=off, with_captions=with_captions,
                            shift=off - tl if tl is not None else 0.0)
        args = _inputs(project, t, None, ltype)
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


_names = {}              # file -> the clip it's for: names given out since the start (the file may not exist yet)
_names_lock = threading.Lock()


def _files_of(project):
    """Every file already made for this clip."""
    out = [project.get("output")]
    out += [(r or {}).get("path") for r in (project.get("account_renders") or {}).values()]
    out += list((project.get("ab_renders") or {}).values())
    return {os.path.normcase(str(x)) for x in out if x}


def output_name(project, settings, tag=""):
    """Where this clip's reel goes ("Title.mp4", or "Title - tag.mp4" for a version of it). Never a name another
    clip has: two clips with one title waiting to be made used to get the same file, and the second one's video
    was posted for both."""
    out_dir = Path(settings.get("output_dir") or paths.default_output_dir())
    base = safe_filename(project.get("title") or project.get("name") or "reel")
    pid, mine = project.get("id"), _files_of(project)
    n = 1
    with _names_lock:
        while True:
            p = out_dir / (base + (f" ({n})" if n > 1 else "") + (f" - {tag}" if tag else "") + ".mp4")
            key = os.path.normcase(str(p))
            owner = _names.get(key)
            if key in mine or (owner is not None and owner == pid) or (owner is None and not p.exists()):
                if pid:
                    _names[key] = pid
                return p
            n += 1
