"""A long-form highlights video (16:9) from one past stream: its best moments in the order they happened,
each with proper subtitles (every person in their colour, sounds in small brackets), joined into one file -
the kind of video gaming channels put on YouTube."""
import shutil
from pathlib import Path

from . import ffmpeg_tools, importer, paths, project as projmod, transcribe
from .util import Cancelled, ass_color, log, safe_filename

W, H = 1920, 1080


def _ts(t):
    t = max(0.0, t)
    h, r = divmod(t, 3600)
    m, s = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _esc(t):
    return t.replace("\\", "").replace("{", "(").replace("}", ")")


def wide_ass(words, speakers):
    """Subtitles for a 1920x1080 video: up to two lines at the bottom, each person in their own colour."""
    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: %d\nPlayResY: %d\nWrapStyle: 0\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding\n"
            "Style: Sub,Poppins Bold,58,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,4,1,2,"
            "120,120,64,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, "
            "Text\n") % (W, H)
    many = len({w.get("spk") for w in words if w.get("type", "word") == "word"}) > 1
    chunks, cur = [], []
    for w in words:
        ev = w.get("type") == "event"
        if cur and (ev or cur[0].get("type") == "event" or w.get("spk") != cur[-1].get("spk")
                    or float(w["s"]) - float(cur[-1]["e"]) > 0.7 or len(cur) >= 11
                    or sum(len(x["w"]) + 1 for x in cur) > 64 or float(w["e"]) - float(cur[0]["s"]) > 4.5):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    out = []
    for i, c in enumerate(chunks):
        s = float(c[0]["s"])
        e = float(c[-1]["e"]) + 0.5
        if i + 1 < len(chunks):
            e = min(e, float(chunks[i + 1][0]["s"]))
        e = max(e, s + 0.4)
        if c[0].get("type") == "event":
            txt = "{\\i1\\fs40\\1a&H30&}" + _esc(" ".join(x["w"] for x in c))
        else:
            words_ = [_esc(x["w"]) for x in c]
            line, lines = "", []
            for x in words_:
                if len(line) + len(x) > 42 and line:
                    lines.append(line)
                    line = x
                else:
                    line = f"{line} {x}".strip()
            lines.append(line)
            col = (speakers.get(c[0].get("spk")) or {}).get("color") if many else None
            txt = (f"{{\\1c{ass_color(col)}}}" if col else "") + "\\N".join(lines[:2])
        out.append(f"Dialogue: 0,{_ts(s)},{_ts(e)},Sub,,0,0,0,,{txt}")
    return head + "\n".join(out) + "\n"


def make(vod, settings, n=8, length=40, progress=None, cancel=None, moments=None, name="highlights",
         keep_order=False):
    """One 16:9 video of a stream's moments with subtitles. Pass moments (import items) to use your own
    picks; items with msg_text (a TTS message) show that message on screen as it's read out."""
    p = progress or (lambda f, m: None)
    p(0.0, "Finding the best moments…")
    if moments is None:
        moments = importer.vod_moments(vod, count=n, length=length, skip_got=False,   # reels don't matter here
                                       progress=lambda f, m: p(0.25 * (f or 0), m), cancel=cancel)
    moments = list(moments)
    if not moments:
        raise RuntimeError("No moments found in that stream.")
    if not keep_order:
        moments.sort(key=lambda m: m["start"])
    work = paths.WORK_DIR / f"highlights-{vod['id']}"
    shutil.rmtree(work, ignore_errors=True)
    (work / "fonts").mkdir(parents=True)
    for f in paths.FONTS_DIR.glob("*.ttf"):
        shutil.copyfile(f, work / "fonts" / f.name)
    enc = ffmpeg_tools.pick_encoder(settings.get("encoder", "auto"))
    parts = []
    try:
        for i, m in enumerate(moments):
            if cancel and cancel.cancelled:
                raise Cancelled()
            base = 0.25 + 0.7 * i / len(moments)
            step = 0.7 / len(moments)
            stamp = f"{int(m['start'] // 3600)}:{int(m['start'] % 3600 // 60):02d}:{int(m['start'] % 60):02d}"
            p(base, f"Moment {i + 1} of {len(moments)} ({stamp}): getting it")
            src = importer.fetch_vod_section(m, settings, cancel=cancel)
            proj = projmod.new_project(src, settings)
            words, speakers = [], {}
            try:
                p(base + step * 0.3, f"Moment {i + 1} of {len(moments)}: subtitles")
                transcribe.transcribe(proj, settings, cancel=cancel)
                words = (proj.get("transcript") or {}).get("words") or []
                speakers = (proj.get("transcript") or {}).get("speakers") or {}
            except transcribe.EngineMissing:
                raise
            except Exception as e:
                log.warning("highlights: no subtitles for %s: %s", stamp, e)
            (work / f"s{i}.ass").write_text(wide_ass(words, speakers), encoding="utf-8")
            (work / f"t{i}.txt").write_text(stamp, encoding="utf-8")
            dur = float(proj["info"]["duration"])
            msg = ""
            if m.get("msg_text"):
                (work / f"m{i}.txt").write_text(f"{m.get('msg_name') or 'chat'}: {m['msg_text']}"[:90],
                                                encoding="utf-8")
                a0 = max(0.0, float(m["msg_t"]) - float(m["start"]) - 0.3)
                msg = (f"drawtext=expansion=none:fontfile=fonts/Poppins-SemiBold.ttf:textfile=m{i}.txt:fontsize=40:"
                       f"fontcolor=white:box=1:boxcolor=0x18181b@0.92:boxborderw=18:x=(w-tw)/2:y=h-th-150:"
                       f"enable='between(t,{a0:.2f},{a0 + 7:.2f})',")
            vf = (f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,"
                  f"setsar=1,fps=60,ass=s{i}.ass:fontsdir=fonts,{msg}"
                  f"drawtext=expansion=none:fontfile=fonts/Poppins-SemiBold.ttf:textfile=t{i}.txt:fontsize=26:fontcolor=white@0.75:"
                  f"box=1:boxcolor=black@0.35:boxborderw=8:x=28:y=24:enable='lt(t,3)',"
                  f"fade=t=in:st=0:d=0.25,fade=t=out:st={max(0.0, dur - 0.3):.2f}:d=0.3,format=yuv420p")
            af = f"afade=t=in:d=0.25,afade=t=out:st={max(0.0, dur - 0.3):.2f}:d=0.3,loudnorm=I=-14:TP=-1.5:LRA=11"
            out = work / f"p{i}.mp4"
            args = ["-i", str(src), "-vf", vf, "-af", af, "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                    *ffmpeg_tools.encoder_args(enc, settings.get("quality", "high"), dur), "-movflags", "+faststart",
                    str(out)]
            try:
                ffmpeg_tools.run_ffmpeg(args, dur, lambda f, mm: p(base + step * (0.5 + 0.5 * (f or 0)),
                                                                   f"Moment {i + 1} of {len(moments)}: rendering"),
                                        cancel, cwd=str(work))
            except RuntimeError:
                if enc != "h264_nvenc":
                    raise
                a, b = args.index("-c:v"), args.index("-movflags")
                args[a:b] = ffmpeg_tools.encoder_args("libx264", settings.get("quality", "high"), dur)
                ffmpeg_tools.run_ffmpeg(args, dur, None, cancel, cwd=str(work))
            parts.append(out)
        p(0.96, "Joining them together…")
        (work / "list.txt").write_text("".join(f"file '{x.name}'\n" for x in parts), encoding="utf-8")
        joined = work / "joined.mp4"
        res = ffmpeg_tools.run([ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "concat",
                                "-safe", "0", "-i", "list.txt", "-c", "copy", "-movflags", "+faststart",
                                str(joined)], timeout=600, cwd=str(work))
        if res.returncode != 0:
            raise RuntimeError(f"Couldn't join the moments: {res.stderr.strip()[-300:]}")
        out_dir = Path(settings.get("output_dir") or paths.default_output_dir())
        out_dir.mkdir(parents=True, exist_ok=True)
        stem, k = f"{safe_filename(vod['title'], 70)} - {name}", 1
        final = out_dir / f"{stem}.mp4"
        while final.exists():                  # another stream with this title, or an earlier go at this one
            k += 1
            final = out_dir / f"{stem} {k}.mp4"
        shutil.move(str(joined), str(final))
        p(1.0, "Highlights ready")
        return final
    finally:
        shutil.rmtree(work, ignore_errors=True)
