"""Caption styles and .ass subtitle generation.

Words come in as [{"w", "s", "e", "spk", "type"}]. They're grouped into short
captions, then written as ASS events: one event per spoken word so the current
word can be highlighted, popped or revealed, the way short-form captions look.
"""
import copy
import random
import re

from . import paths
from .layout import OUT_H, OUT_W, caption_y
from .util import ass_color, load_json, save_json

SPEAKER_COLORS = ["#FFE600", "#00E5FF", "#7CFF4F", "#FF5CA8", "#FF9F1C", "#B388FF", "#FFFFFF", "#FF4D4D"]

FONT_FILES = {
    "Montserrat Black": "Montserrat-Black.ttf", "Montserrat ExtraBold": "Montserrat-ExtraBold.ttf",
    "Poppins Black": "Poppins-Black.ttf", "Poppins ExtraBold": "Poppins-ExtraBold.ttf",
    "Poppins Bold": "Poppins-Bold.ttf", "Poppins SemiBold": "Poppins-SemiBold.ttf", "Anton": "Anton-Regular.ttf", "Bangers": "Bangers-Regular.ttf",
    "Luckiest Guy": "LuckiestGuy-Regular.ttf", "Bebas Neue": "BebasNeue-Regular.ttf",
    "Lilita One": "LilitaOne-Regular.ttf", "Titan One": "TitanOne-Regular.ttf",
}
FONTS = list(FONT_FILES)
MAX_LINE_PX = 940
_font_cache = {}


def text_width(text, font, size, spacing=0):
    """Pixel width of text as libass will draw it (libass sizes fonts by their
    OS/2 win ascent+descent, Pillow by the em square, so convert)."""
    key = (font, int(size))
    f = _font_cache.get(key)
    if f is None:
        from PIL import ImageFont
        path = paths.FONTS_DIR / FONT_FILES.get(font, "Montserrat-Black.ttf")
        try:
            from fontTools.ttLib import TTFont
            tt = TTFont(str(path), lazy=True)
            os2 = tt["OS/2"]
            ratio = tt["head"].unitsPerEm / float(os2.usWinAscent + os2.usWinDescent)
        except Exception:
            ratio = 0.7
        f = ImageFont.truetype(str(path), max(4, int(round(size * ratio))))
        _font_cache[key] = f
    return f.getlength(text) + spacing * len(text)

MODES = {
    "highlight": "Highlight the word being said",
    "karaoke": "Karaoke fill as it's said",
    "reveal": "Words appear as they're said",
    "single": "One word at a time",
    "dim": "All words shown, upcoming ones dimmed",
    "static": "Whole caption at once",
}
HIGHLIGHT_STYLES = {"color": "Colour the word", "box": "Coloured box behind the word", "none": "No highlight"}
ANIMATIONS = {"pop": "Pop in", "bounce": "Bounce", "fade": "Fade", "slide": "Slide up", "none": "None"}
SPEAKER_MODES = {
    "text": "Each speaker's text in their colour",
    "highlight": "Each speaker's highlight in their colour",
    "outline": "Each speaker's outline in their colour",
    "none": "Same colour for everyone",
}

BASE_STYLE = {
    "id": "", "name": "", "builtin": False,
    "font": "Montserrat Black", "size": 92, "uppercase": True,
    "text_color": "#FFFFFF", "highlight_color": "#FFE600",
    "outline_color": "#000000", "outline": 9, "shadow": 0, "shadow_color": "#000000", "shadow_alpha": 0.5,
    "box": False, "box_color": "#000000", "box_alpha": 0.35, "box_text_color": "#FFFFFF",
    "mode": "highlight", "highlight_style": "color", "highlight_scale": 1.12,
    "words_per_caption": 3, "max_chars": 16, "max_lines": 2,
    "animation": "pop", "speaker_colors": "highlight", "speaker_names": False,
    "glow": False, "tilt": 0, "letter_spacing": 0, "linger": 0.25,
    "show_sound_tags": False, "censor": False, "strip_punctuation": True,
    "emphasis": False, "emphasis_color": "#39E75F", "emphasis_scale": 1.0, "soft_shadow": False, "cycle_colors": [],
}

BUILTIN = [
    # Picked after rendering every style on real clips from the channel and checking what
    # short-form apps (Submagic, OpusClip, CapCut) lead with in late 2026: big word-by-word
    # captions, 1-3 words, high contrast with a stroke, one key word coloured, lower-middle.
    dict(id="bold_pop", name="Bold Pop", font="Montserrat Black", size=118,
         highlight_color="#FFE600", outline=10, words_per_caption=3, animation="pop",
         speaker_colors="highlight", max_lines=1, soft_shadow=True),
    dict(id="highlight_box", name="Word Box", font="Poppins Black", size=108,
         highlight_style="box", highlight_color="#7B2FF7", outline=7, shadow=3, words_per_caption=3,
         animation="pop", speaker_colors="none", highlight_scale=1.06, max_lines=1, soft_shadow=True),
    dict(id="beast", name="Reveal", font="Titan One", size=118, mode="reveal",
         highlight_color="#7CFF4F", outline=10, shadow=4, words_per_caption=4, animation="pop",
         speaker_colors="none", max_lines=1, soft_shadow=True),
    dict(id="one_word", name="One Word", font="Anton", size=190, mode="single",
         highlight_style="none", outline=11, shadow=5, words_per_caption=1, animation="bounce",
         speaker_colors="text", max_lines=1, emphasis=True, emphasis_color="#FFE600", soft_shadow=True),
    dict(id="condensed", name="Tall Yellow", font="Anton", size=150, mode="highlight",
         highlight_color="#FFD60A", highlight_scale=1.1, outline=10, shadow=0, words_per_caption=2,
         max_chars=14, max_lines=1, animation="pop", speaker_colors="none", letter_spacing=1,
         soft_shadow=True),
    dict(id="comic", name="Comic", font="Bangers", size=150, text_color="#FFFFFF", outline=11, shadow=7,
         mode="highlight", highlight_color="#FFD400", emphasis=True, emphasis_color="#FF7A00", words_per_caption=3,
         animation="pop", speaker_colors="none", tilt=3, letter_spacing=2, max_lines=1),
    dict(id="karaoke", name="Karaoke", font="Poppins Black", size=116, uppercase=True,
         mode="karaoke", highlight_color="#FFE600", outline=8, words_per_caption=3, max_chars=16,
         max_lines=1, animation="pop", speaker_colors="none", soft_shadow=True),
    dict(id="minimal", name="Clean", font="Poppins SemiBold", size=96, uppercase=False,
         mode="highlight", highlight_style="none", outline=4, outline_color="#000000", shadow=0,
         words_per_caption=5, max_chars=24, max_lines=1, animation="none", linger=0.6, speaker_colors="text",
         strip_punctuation=True, soft_shadow=True),
    dict(id="subtitle", name="Subtitles", font="Poppins SemiBold", size=84, uppercase=False,
         mode="highlight", highlight_style="none", outline=0, shadow=0, box=True, box_color="#000000",
         box_alpha=0.6, box_text_color="#FFFFFF", words_per_caption=7, max_chars=24, max_lines=2,
         animation="none", speaker_colors="none", linger=0.6, strip_punctuation=False, soft_shadow=False),
    dict(id="bubble", name="Bubble", font="Luckiest Guy", size=128, uppercase=True,
         text_color="#FFFFFF", mode="highlight", highlight_color="#FF5FD2", highlight_scale=1.15,
         outline=12, outline_color="#2B0A5A", shadow=6, words_per_caption=3, max_chars=15, max_lines=1,
         animation="bounce", speaker_colors="none", soft_shadow=True),
    # late-2026 short-form looks that differ in more than colour
    dict(id="tiktok", name="TikTok", font="Poppins Bold", size=72, uppercase=False,
         mode="static", highlight_style="none", outline=0, shadow=0, box=True, box_color="#FFFFFF", box_alpha=0.0,
         box_text_color="#111111", words_per_caption=6, max_chars=22, max_lines=2, animation="pop",
         speaker_colors="none", linger=0.5, strip_punctuation=False, soft_shadow=False),
    dict(id="neon", name="Neon", font="Montserrat ExtraBold", size=110, uppercase=True,
         text_color="#EFFFFF", mode="highlight", highlight_color="#00E5FF", highlight_scale=1.08, outline=3,
         outline_color="#0091A8", shadow=0, glow=True, words_per_caption=3, max_chars=16, max_lines=1,
         animation="pop", speaker_colors="none", soft_shadow=False),
    dict(id="rainbow", name="Rainbow", font="Poppins Black", size=124,
         uppercase=True, mode="static", highlight_style="none", outline=10, shadow=5, words_per_caption=2,
         max_chars=14, max_lines=1, animation="bounce", speaker_colors="none", soft_shadow=True,
         cycle_colors=["#FF4D6D", "#FFD400", "#3DFF7A", "#3DC8FF", "#C77DFF"]),
    dict(id="big_word", name="Big Word", font="Anton", size=104, uppercase=True,
         mode="static", highlight_style="none", outline=9, shadow=3, words_per_caption=4, max_chars=22,
         max_lines=1, animation="none", speaker_colors="none", emphasis=True, emphasis_color="#FF3B5C",
         emphasis_scale=1.6, soft_shadow=True),
    dict(id="spotlight", name="Spotlight", font="Montserrat Black", size=100,
         uppercase=True, mode="dim", highlight_style="color", highlight_color="#FFFFFF", highlight_scale=1.1,
         outline=8, words_per_caption=5, max_chars=24, max_lines=2, animation="none", speaker_colors="none",
         soft_shadow=True),
    dict(id="story", name="Story", font="Poppins Bold", size=70,
         uppercase=False, mode="static", highlight_style="none", outline=6, outline_color="#000000", shadow=2,
         words_per_caption=10, max_chars=30, max_lines=2, animation="none", speaker_colors="text",
         linger=0.7, strip_punctuation=False, show_sound_tags=True, soft_shadow=False),
    dict(id="duo_tags", name="Duo Chat", font="Montserrat ExtraBold", size=100,
         mode="highlight", highlight_color="#FFFFFF", outline=9, words_per_caption=4, max_chars=18,
         animation="pop", speaker_colors="text", speaker_names=True, max_lines=1),
    # Dec 2026: the named looks every clipping app now ships (Submagic, OpusClip, Captions, CapCut templates).
    # Heavy sans with a thick stroke, 2-3 words, one key word coloured, kept in the middle of the frame.
    dict(id="hormozi", name="Hormozi", font="Montserrat Black", size=112, uppercase=True,
         mode="highlight", highlight_color="#FFE600", highlight_scale=1.08, outline=11, shadow=6,
         words_per_caption=3, max_chars=13, max_lines=2, animation="pop", speaker_colors="none",
         emphasis=True, emphasis_color="#39E75F", emphasis_scale=1.12, soft_shadow=False),
    dict(id="mrbeast", name="Beast", font="Titan One", size=126, uppercase=True,
         mode="highlight", highlight_color="#FFE600", highlight_scale=1.14, outline=13, shadow=7,
         words_per_caption=2, max_chars=12, max_lines=1, animation="bounce", speaker_colors="none",
         emphasis=True, emphasis_color="#FF3B3B", letter_spacing=1, soft_shadow=False),
    dict(id="green_box", name="Green Box", font="Montserrat Black", size=104, uppercase=True,
         mode="highlight", highlight_style="box", highlight_color="#2BD94F", highlight_scale=1.0, outline=8,
         shadow=0, words_per_caption=3, max_chars=14, max_lines=2, animation="pop", speaker_colors="none",
         soft_shadow=True),
    dict(id="gamer_glow", name="Gamer Glow", font="Bebas Neue", size=162, uppercase=True,
         text_color="#FFFFFF", mode="highlight", highlight_color="#00F0FF", highlight_scale=1.1, outline=5,
         outline_color="#1A0638", shadow=0, glow=True, words_per_caption=2, max_chars=14, max_lines=1,
         animation="slide", speaker_colors="none", letter_spacing=3, emphasis=True, emphasis_color="#FF2BD6",
         soft_shadow=False),
    dict(id="soft_minimal", name="Soft", font="Poppins Bold", size=80, uppercase=False,
         mode="highlight", highlight_style="none", outline=0, shadow=0, words_per_caption=4, max_chars=22,
         max_lines=1, animation="fade", linger=0.4, speaker_colors="none", strip_punctuation=True,
         soft_shadow=True),
]
# a few words on each built-in look (the side-by-side comparison shows these)
STYLE_NOTES = {"bold_pop": "spoken word turns yellow", "highlight_box": "box jumps to each word",
               "beast": "line fills in word by word", "one_word": "one big word at a time",
               "condensed": "two tall words", "comic": "tilted comic letters", "karaoke": "colour sweeps across",
               "minimal": "small and plain", "subtitle": "sentences on a dark band", "bubble": "round, bouncy",
               "tiktok": "black on white boxes", "neon": "glowing", "rainbow": "new colour each time",
               "big_word": "key words huge", "spotlight": "the rest fades back", "story": "sentences, speaker colours",
               "duo_tags": "names and colours", "hormozi": "stacked, key word green",
               "mrbeast": "chunky, bouncy, red key word", "green_box": "green box on each word",
               "gamer_glow": "tall neon, glowing", "soft_minimal": "lowercase, no outline"}
# styles that were removed: anything still using them gets the closest one that's left
# ("neon" and "spotlight" were retired once and later brought back, so they are not listed here)
RETIRED = {"two_tone": "bold_pop", "gamer_rgb": "comic",
           "classic_box": "minimal"}

BAD_WORDS = {"fuck", "fucking", "fucked", "fucker", "motherfucker", "shit", "shitting", "bullshit",
             "bitch", "bitches", "cunt", "dick", "pussy", "asshole", "bastard", "wanker", "twat",
             "slut", "whore", "nigga", "nigger", "faggot", "retard", "retarded", "cock", "prick"}


def make_style(**kw):
    st = copy.deepcopy(BASE_STYLE)
    st.update(kw)
    return st


def builtin_styles():
    out = []
    for b in BUILTIN:
        st = make_style(**b)
        st["builtin"] = True
        out.append(st)
    return out


def load_styles():
    styles = builtin_styles()
    user = load_json(paths.STYLES_FILE, [])
    if isinstance(user, list):
        for u in user:
            if isinstance(u, dict) and u.get("id"):
                st = make_style(**u)
                st["builtin"] = False
                styles.append(st)
    return styles


def save_user_styles(styles):
    save_json(paths.STYLES_FILE, [s for s in styles if not s.get("builtin")])


def generate_style(rng=None):
    """A new caption style made up from parts that go well together: a display font, readable colours with a
    contrasting highlight, and one of the ways words appear."""
    import random as _r
    rng = rng or _r.Random()
    loud = ["Montserrat Black", "Anton", "Bebas Neue", "Luckiest Guy", "Bangers", "Titan One", "Lilita One",
            "Poppins Black"]
    font = rng.choice([f for f in loud if f in FONT_FILES] or FONTS)
    pairs = [("#FFFFFF", "#FFE600"), ("#FFFFFF", "#3DFF7A"), ("#FFFFFF", "#FF4D6D"), ("#FFFFFF", "#3DC8FF"),
             ("#FFF4D6", "#FF9F1C"), ("#FFFFFF", "#C77DFF"), ("#FFE600", "#FFFFFF"), ("#E8FFFA", "#00E5C3")]
    text, hl = rng.choice(pairs)
    boxed = rng.random() < 0.25
    mode = rng.choice(["highlight", "highlight", "reveal", "karaoke", "dim", "static"])
    style = {
        "font": font, "size": rng.choice([78, 84, 92, 100, 110]), "uppercase": rng.random() < 0.7,
        "text_color": text, "highlight_color": hl, "outline_color": "#000000",
        "outline": rng.choice([6, 8, 10, 12]), "shadow": rng.choice([0, 0, 3, 5]),
        "box": boxed, "box_color": rng.choice(["#000000", "#FFFFFF", hl]), "box_alpha": 0.0 if boxed else 0.35,
        "mode": mode, "highlight_style": rng.choice(["color", "color", "box"]) if mode != "static" else "none",
        "highlight_scale": rng.choice([1.0, 1.08, 1.15]), "words_per_caption": rng.choice([1, 2, 3, 3, 4]),
        "max_lines": rng.choice([1, 1, 2]), "animation": rng.choice(["pop", "bounce", "fade", "slide", "none"]),
        "tilt": rng.choice([0, 0, 0, 3]), "letter_spacing": rng.choice([0, 0, 1, 2]),
        "speaker_colors": "none",
    }
    if style["box"]:
        style["box_text_color"] = "#000000" if style["box_color"] == "#FFFFFF" or style["box_color"] == hl \
            else "#FFFFFF"
        # the word being said has to show up on the box, and not just look like the others
        ok = [c for c in (hl, "#FFE600", "#E5202E", "#7B2FF7") if c not in (style["box_color"], style["box_text_color"])
              and _contrast(c, style["box_color"]) >= 2.5]
        style["highlight_color"] = ok[0] if ok else style["box_text_color"]
    return style


def _contrast(a, b):
    """How well one colour reads on another (1-21, as in the web's rules)."""
    from .util import hex_to_rgb

    def lum(c):
        r, g, b_ = ((v / 255 / 12.92) if v / 255 <= 0.03928 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in hex_to_rgb(c))
        return 0.2126 * r + 0.7152 * g + 0.0722 * b_
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def get_style(styles, sid):
    sid = RETIRED.get(sid, sid)
    for s in styles:
        if s["id"] == sid:
            return s
    return styles[0]


# ------------------------------------------------------------------ text helpers
_punct_strip = re.compile(r"^[\"'“”‘’(\[]+|[\"'“”‘’)\],.;:!?…]+$")


def _clean_word(w, style):
    text = w.get("w", "").strip()
    if w.get("type") == "event":
        t = text.strip("()[] ").lower()
        if not t:
            return ""
        return f"[{t.upper()}]" if style.get("uppercase") else f"({t})"
    if style.get("strip_punctuation"):
        core = _punct_strip.sub("", text)
        # keep ? and ! — they carry the joke
        tail = re.findall(r"[?!]+$", text)
        text = core + (tail[0] if tail else "")
    if style.get("censor"):
        low = re.sub(r"[^a-z]", "", text.lower())
        if low in BAD_WORDS and len(text) > 2:
            text = text[0] + "*" * (len(text) - 2) + text[-1]
    if style.get("uppercase"):
        text = text.upper()
    return text


def _ass_escape(t):
    return t.replace("\\", "⧵").replace("{", "(").replace("}", ")")


def prepare_words(words, trim=None, style=None):
    """Filter to the trimmed range (times made relative), drop empties."""
    style = style or BASE_STYLE
    t0, t1 = (trim or (0, None))
    out = []
    for w in words:
        if w.get("type") == "event" and not style.get("show_sound_tags"):
            continue
        s, e = float(w["s"]), float(w["e"])
        if e <= t0 or (t1 is not None and s >= t1):
            continue
        txt = _clean_word(w, style)
        if not txt:
            continue
        s, e = max(s, t0) - t0, (min(e, t1) if t1 else e) - t0
        if e <= s:
            e = s + 0.05
        raw = w.get("w", "").strip()
        out.append({"t": txt, "s": s, "e": e, "spk": w.get("spk") or "S1", "ev": w.get("type") == "event",
                    "punct": (re.findall(r"[,.!?…;:]+[\"')\]]*$", raw) or [""])[0], "raw": raw})
    out.sort(key=lambda x: x["s"])
    return out


def chunk_words(words, style):
    """Group words into captions."""
    per = max(1, int(style.get("words_per_caption", 3)))
    if style.get("mode") == "single":
        per = 1
    max_chars = max(4, int(style.get("max_chars", 16)))
    lines = max(1, int(style.get("max_lines", 2)))
    budget = max_chars * lines
    chunks, cur = [], []
    for w in words:
        if cur:
            prev = cur[-1]
            chars = sum(len(x["t"]) + 1 for x in cur) + len(w["t"])
            if (w["spk"] != prev["spk"] or w["ev"] or prev["ev"]
                    or w["s"] - prev["e"] > 0.7
                    or len(cur) >= per or chars > budget or not _fits(cur + [w], style)
                    or re.search(r"[.!?…]", prev.get("punct", "")) and len(cur) >= max(1, per // 2)
                    or re.search(r"[,;:]", prev.get("punct", "")) and len(cur) >= 2):
                chunks.append(cur)
                cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    # don't leave a caption hanging on a little word ("...honest Steph I"): move it to the next one
    for i in range(len(chunks) - 1):
        a, b = chunks[i], chunks[i + 1]
        last = a[-1]
        if (len(a) > 1 and last["raw"].lower().strip(".,!?") in WEAK_END and not last.get("punct")
                and b[0]["spk"] == last["spk"] and b[0]["s"] - last["e"] < 0.5 and not b[0]["ev"]
                and _fits([last] + b, style)):
            b.insert(0, a.pop())
    return [c for c in chunks if c]


WEAK_END = {"a", "an", "the", "i", "to", "of", "and", "but", "or", "my", "your", "is", "in", "on", "at", "for",
            "with", "it's", "im", "i'm", "we", "you", "so", "that", "just", "like", "if", "he", "she", "they"}
HYPE = {"no", "what", "bro", "dude", "insane", "crazy", "never", "literally", "dead", "lag", "why", "wait", "huge",
        "massive", "best", "worst", "actually", "seriously", "omg", "yes", "win", "won", "lost", "lose", "clutch"}


def emphasis_words(chunk, always=False):
    """Indexes of words worth colouring: shouted, exclaimed, numbers, hype words and
    swears. If none, the longest real word in a 3+ word caption."""
    out = set()
    for i, w in enumerate(chunk):
        raw = w.get("raw", w["t"])
        core = re.sub(r"[^\w']", "", raw)
        low = core.lower()
        if not core or w["ev"]:
            continue
        if ("!" in w.get("punct", "") or (core.isupper() and len(core) > 1) or any(c.isdigit() for c in core)
                or low in HYPE or low in BAD_WORDS):
            out.add(i)
    if not out and (len(chunk) >= 3 or always):
        cands = [(len(re.sub(r"[^\w]", "", w["t"])), i) for i, w in enumerate(chunk)
                 if w.get("raw", "").lower().strip(".,!?") not in WEAK_END]
        if cands:
            n, i = max(cands)
            if n >= (3 if always else 6):
                out.add(i)
    return out


def _split_lines(chunk, style):
    """Break a caption into lines that fit the screen (measured in pixels)."""
    font, size = style.get("font"), int(style.get("size", 100))
    sp = float(style.get("letter_spacing", 0))
    limit = MAX_LINE_PX - 2 * float(style.get("outline", 0))
    max_chars = max(4, int(style.get("max_chars", 16)))
    lines, cur = [], []
    for i, w in enumerate(chunk):
        trial = " ".join(chunk[j]["t"] for j in cur + [i])
        if cur and (text_width(trial, font, size, sp) * 1.13 > limit or len(trial) > max_chars):
            lines.append(cur)
            cur = []
        cur.append(i)
    if cur:
        lines.append(cur)
    if len(lines) == 2 and len(lines[1]) == 1 and len(lines[0]) > 2:
        lines[1].insert(0, lines[0].pop())
    return lines


def _fits(words, style):
    return len(_split_lines(words, style)) <= max(1, int(style.get("max_lines", 2)))


# ------------------------------------------------------------------ ASS output
def _style_line(name, font, size, primary, secondary, outline, back, bold, border_style, bord, shad,
                spacing=0):
    return (f"Style: {name},{font},{size},{primary},{secondary},{outline},{back},{bold},0,0,0,"
            f"100,100,{spacing},0,{border_style},{bord},{shad},5,40,40,40,1")


# the TTS chat window (chat read out by a TTS app, shown as a little chat card): how it looks
CHAT_THEMES = {
    "classic": "Classic dark",
    "twitch": "Twitch purple",
    "light": "Light bubble",
    "minimal": "Just text",
}
CHAT_THEME_NOTES = {
    "classic": "White text on a dark card, names in their colour",
    "twitch": "Twitch's dark purple, names in their chat colour",
    "light": "Dark text on a white card",
    "minimal": "No card - white text with a black outline",
}
# font, size, text, text before it's read, card / outline colour, card see-through, border style, border, shadow
_CHAT_LOOK = {
    "classic": ("Poppins SemiBold", 60, "#FFFFFF", "#BFBFC6", "#18181B", 0.08, 4, 22, 0),
    "twitch": ("Poppins SemiBold", 58, "#EFEFF1", "#A99BC4", "#2A1650", 0.04, 4, 22, 0),
    "light": ("Poppins SemiBold", 58, "#18181B", "#9A9AA3", "#FFFFFF", 0.03, 4, 24, 0),
    "minimal": ("Poppins Bold", 60, "#FFFFFF", "#C9C9CF", "#000000", 0.0, 1, 5, 2),
}


def _chat_style(theme):
    font, size, text, dim, card, see, bs, bord, shad = _CHAT_LOOK.get(theme) or _CHAT_LOOK["classic"]
    back = ass_color("#000000", 0.45) if bs == 1 else ass_color(card, see)
    return _style_line("Chat", font, size, ass_color(text), ass_color(dim), ass_color(card, see), back,
                       0, bs, bord, shad)


def _chat_name_colour(col, theme):
    """A viewer's name colour that reads on the theme's card (darker on the white one)."""
    if theme != "light":
        return col
    r, g, b = (int(col.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    k = min(1.0, 0.45 / max(0.01, (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255))
    return "#%02X%02X%02X" % (int(r * k), int(g * k), int(b * k))


HOOK_STYLES = {
    "box": "White box, black text",
    "bold": "Big text with outline",
    "red": "Red box, white text",
}


def build_ass(words, speakers, style, layout="split_top", ratio=0.4, position="split", trim=None,
              seed=7, y_override=None, hook=None):
    """Return (ass_text, chunks) for the given words. hook: {"text", "dur", "style"}
    adds a big title for the first seconds (the scroll-stopper)."""
    st = style
    rng = random.Random(seed)
    chat_ids = {k for k, v in (speakers or {}).items() if v.get("chat")}
    chat_words = [w for w in words if w.get("spk") in chat_ids]
    words = [w for w in words if w.get("spk") not in chat_ids]
    prepared = prepare_words(words, trim, st)
    chunks = chunk_words(prepared, st)
    n_speakers = len({w["spk"] for w in prepared})
    y = y_override if y_override is not None else caption_y(layout, ratio, position)
    x = OUT_W // 2
    size = int(st["size"])
    bord = float(st["outline"])
    shad = float(st["shadow"])
    base_c = st["text_color"]
    hl_c = st["highlight_color"]
    out_c = st["outline_color"]
    shadow_a = float(st.get("shadow_alpha", 0.5))
    box = bool(st.get("box"))

    if box:
        main = _style_line("Main", st["font"], size, ass_color(st.get("box_text_color", base_c)),
                           ass_color(hl_c), ass_color(st["box_color"], st["box_alpha"]),
                           ass_color(st["box_color"], st["box_alpha"]), -1, 3, max(bord, 8), 0,
                           st.get("letter_spacing", 0))
    else:
        main = _style_line("Main", st["font"], size, ass_color(base_c), ass_color(base_c), ass_color(out_c),
                           ass_color(st["shadow_color"], shadow_a), -1, 1, bord, shad,
                           st.get("letter_spacing", 0))
    tag_style = _style_line("Tag", st["font"], max(34, int(size * 0.5)), ass_color("#FFFFFF"),
                            ass_color("#FFFFFF"), ass_color("#000000"), ass_color("#000000", 0.5), -1, 1,
                            max(3, bord * 0.6), 0)
    header = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {OUT_W}", f"PlayResY: {OUT_H}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "YCbCr Matrix: TV.709", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        main, tag_style, _chat_style(st.get("chat_theme") or "classic"), "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events = []
    if hook and (hook.get("text") or "").strip():
        header.insert(header.index(tag_style) + 1, _hook_style(hook.get("style", "box")))
        events += _hook_events(hook, layout, ratio)

    def spk_color(spk):
        info = (speakers or {}).get(spk) or {}
        return info.get("color") or SPEAKER_COLORS[0]

    # each person their own text colour: the one who talks most keeps the style's colour, the others get
    # clearly different ones (never the style's own highlight colour, so a highlighted word still stands out)
    talk = {}
    for w in prepared:
        if not w["ev"]:
            talk[w["spk"]] = talk.get(w["spk"], 0) + 1
    people = sorted(talk, key=lambda k: -talk[k])
    # one rule for every style: with two or more people, the main one keeps the style's colours and each other
    # person's words are in their own colour (the highlight and outline stay the style's)
    tint_on = st.get("speaker_tint", False) and len(people) > 1

    def _far(c1, c2):
        a, b = c1.lstrip("#"), c2.lstrip("#")
        try:
            return sum(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) for i in (0, 2, 4)) > 160
        except ValueError:
            return True

    tint_pal = [c for c in ("#4FD8FF", "#FF7AB6", "#8CFF5A", "#FFB347", "#C49BFF", "#FF6B6B", "#FFE600")
                if _far(c, base_c if not box else st.get("box_text_color", "#FFFFFF")) and _far(c, hl_c)
                and (not box or _far(c, st.get("box_color", "#000000")))]
    tints = {sp: tint_pal[(i - 1) % len(tint_pal)] for i, sp in enumerate(people) if i and tint_pal}

    for ci, chunk in enumerate(chunks):
        spk = chunk[0]["spk"]
        sc = spk_color(spk)
        use_spk = n_speakers > 1 or st.get("speaker_names")
        cyc = st.get("cycle_colors") or []
        text_c = sc if (use_spk and st["speaker_colors"] == "text") else base_c
        if cyc and not (n_speakers > 1 and st["speaker_colors"] == "text"):
            text_c = cyc[ci % len(cyc)]
        emph = emphasis_words(chunk, always=float(st.get("emphasis_scale", 1.0)) > 1.0) if st.get("emphasis") \
            else set()
        emph_c = st.get("emphasis_color", "#39E75F")
        high_c = sc if (use_spk and st["speaker_colors"] == "highlight") else hl_c
        outl_c = sc if (use_spk and st["speaker_colors"] == "outline") else out_c
        if box:
            text_c = st.get("box_text_color", "#FFFFFF") if not (use_spk and st["speaker_colors"] == "text") else sc
            outl_c = st.get("box_color", "#000000")   # a boxed caption's box is drawn in the outline colour
        if tint_on and not chunk[0]["ev"]:
            text_c = tints.get(spk, st.get("box_text_color", "#FFFFFF") if box else base_c)
            high_c, outl_c = hl_c, (st.get("box_color", "#000000") if box else out_c)
        nxt = chunks[ci + 1][0]["s"] if ci + 1 < len(chunks) else None
        cs = chunk[0]["s"]
        ce = chunk[-1]["e"] + float(st.get("linger", 0.25))
        if nxt is not None:
            ce = min(ce, nxt)
        ce = max(ce, cs + 0.12)
        lines = _split_lines(chunk, st)
        tilt = (rng.uniform(-1, 1) * float(st.get("tilt", 0))) if st.get("tilt") else 0
        pos_tag = f"\\an5\\pos({x},{y})"
        anim = st.get("animation", "none")
        if anim == "slide":
            pos_tag = f"\\an5\\move({x},{y + 40},{x},{y},0,140)"
        line_tags = pos_tag + (f"\\frz{tilt:.1f}" if tilt else "")
        if anim in ("fade", "slide"):
            line_tags += "\\fad(90,60)" if anim == "fade" else "\\fad(100,0)"
        base_tags = f"\\1c{ass_color(text_c)}\\3c{ass_color(outl_c)}"
        is_event = chunk[0]["ev"]

        def word_text(active, first_event, visible_upto=None, event_start=0.0):
            parts = []
            for li, line in enumerate(lines):
                if li:
                    parts.append("\\N")
                for k, wi in enumerate(line):
                    w = chunk[wi]
                    tags = ""
                    if first_event and anim in ("pop", "bounce") and not is_event:
                        start = 70 if anim == "pop" else 60
                        peak = 112 if anim == "pop" else 120
                        tags += (f"\\fscx{start if anim == 'pop' else 55}\\fscy{start if anim == 'pop' else 55}"
                                 f"\\t(0,80,\\fscx{peak}\\fscy{peak})\\t(80,150,\\fscx100\\fscy100)")
                    hidden = visible_upto is not None and wi > visible_upto
                    if hidden:
                        tags += "\\alpha&HFF&"
                    if st["mode"] == "dim" and active >= 0 and wi > active:
                        tags += "\\1a&H9A&\\3a&H9A&\\4a&HD0&"
                    if wi in emph and wi != active:
                        tags += f"\\1c{ass_color(emph_c)}"
                    if wi in emph and float(st.get("emphasis_scale", 1.0)) != 1.0:
                        es = int(round(float(st["emphasis_scale"]) * 100))
                        tags += f"\\fscx{es}\\fscy{es}"
                    if wi == active and not is_event and st["mode"] in ("highlight", "reveal", "dim") \
                            and st["highlight_style"] != "none":
                        hs = int(round(float(st.get("highlight_scale", 1.1)) * 100))
                        if st["highlight_style"] == "box":
                            tags += (f"\\3c{ass_color(high_c)}\\xbord{int(size * 0.22)}\\ybord{int(size * 0.12)}"
                                     f"\\shad0\\1c{ass_color(_on_color(high_c))}")
                        else:
                            tags += f"\\1c{ass_color(high_c)}"
                        if hs != 100 and not first_event:
                            ov = hs + 10   # quick punch past the size, then settle
                            tags += f"\\t(0,55,\\fscx{ov}\\fscy{ov})\\t(55,130,\\fscx{hs}\\fscy{hs})"
                        elif hs != 100 and first_event and anim not in ("pop", "bounce"):
                            tags += f"\\fscx{hs}\\fscy{hs}"
                    restore = ""
                    if tags:
                        restore = (f"\\1c{ass_color(text_c)}\\3c{ass_color(outl_c)}"
                                   f"\\bord{(max(bord, 8) if box else bord):g}\\shad{shad:g}"
                                   f"\\fscx100\\fscy100\\1a&H00&\\3a&H00&\\4a{ass_color('#000000', shadow_a)[:4]}&")
                    piece = _ass_escape(w["t"])
                    if is_event:   # sounds: same font, colours and outline as the captions, just smaller and softer
                        ital = "\\i1" if st.get("event_italic", not st.get("uppercase")) else ""
                        piece = ("{" + ital + "\\fscx70\\fscy70\\1a&H20&}" + piece +
                                 "{\\i0\\fscx100\\fscy100\\1a&H00&}")
                    sep = " \\h\\h" if st.get("highlight_style") == "box" and st["mode"] in ("highlight", "reveal") else " "
                    space = sep if k < len(line) - 1 else ""
                    parts.append((f"{{{tags}}}" if tags else "") + piece + (f"{{{restore}}}" if restore else "") + space)
            return "".join(parts)

        def add(start, end, text, layer=1, style_name="Main"):
            if end - start < 0.01:
                return
            events.append(f"Dialogue: {layer},{_ts(start)},{_ts(end)},{style_name},,0,0,0,,{text}")

        mode = st["mode"]
        if mode == "karaoke" and not is_event:
            parts = []
            t = cs
            for li, line in enumerate(lines):
                if li:
                    parts.append("\\N")
                for k, wi in enumerate(line):
                    w = chunk[wi]
                    nxt_s = chunk[wi + 1]["s"] if wi + 1 < len(chunk) else max(w["e"], ce - 0.05)
                    gap = max(0, int(round((w["s"] - t) * 100)))
                    dur = max(1, int(round((nxt_s - w["s"]) * 100)))
                    if gap:
                        parts.append(f"{{\\k{gap}}}")
                    parts.append(f"{{\\kf{dur}}}" + _ass_escape(w["t"]) + (" " if k < len(line) - 1 else ""))
                    t = nxt_s
            # karaoke fill goes Secondary -> Primary, so swap the colours here
            ktags = f"{{{line_tags}\\1c{ass_color(high_c)}\\2c{ass_color(text_c)}\\3c{ass_color(outl_c)}}}"
            add(cs, ce, ktags + "".join(parts))
        elif mode in ("static", "single") or is_event:
            add(cs, ce, f"{{{line_tags}{base_tags}}}" + word_text(-1, True))
        else:  # highlight / reveal / dim: one event per word
            for wi, w in enumerate(chunk):
                start = cs if wi == 0 else w["s"]
                end = chunk[wi + 1]["s"] if wi + 1 < len(chunk) else ce
                if wi + 1 == len(chunk):
                    end = ce
                tags = line_tags if wi == 0 else line_tags.replace("\\fad(90,60)", "").replace("\\fad(100,0)", "")
                if anim == "slide" and wi > 0:
                    tags = f"\\an5\\pos({x},{y})" + (f"\\frz{tilt:.1f}" if tilt else "")
                vis = wi if mode == "reveal" else None
                add(start, end, f"{{{tags}{base_tags}}}" + word_text(wi, wi == 0, vis, start))
        if st.get("glow") and not box:
            glow = (f"{{{line_tags}\\1a&HFF&\\3c{ass_color(high_c if use_spk else hl_c)}"
                    f"\\bord{max(6, bord * 2.4):g}\\blur12\\shad0}}")
            plain = " ".join(_ass_escape(w["t"]) for w in chunk)
            add(cs, ce, glow + plain, layer=0)
        if st.get("soft_shadow") and not box and not is_event:
            # soft drop shadow behind the whole caption for depth (its own layer)
            plain = "\\N".join(" ".join(_ass_escape(chunk[wi]["t"]) for wi in line) for line in lines)
            sh_tags = (f"{{{line_tags.replace(f'pos({x},{y})', f'pos({x},{y + max(6, size // 12)})')}"
                       f"\\1c&H000000&\\3c&H000000&\\1a&H70&\\3a&H70&\\bord{bord + 4:g}\\blur{max(6, size // 9)}"
                       f"\\shad0}}")
            add(cs, ce, sh_tags + plain, layer=0)
        name_info = ((speakers or {}).get(spk) or {})
        # only real names: "SPEAKER 1" over a caption looks like a bug (rename speakers in Edit → Captions)
        named = not re.fullmatch(r"(?i)speaker\s*\d*|s\d+", str(name_info.get("name") or spk or "").strip())
        if st.get("speaker_names") and not is_event and named:
            name = name_info.get("name") or spk
            block_h = len(lines) * size * 1.1
            ty = int(y - block_h / 2 - size * 0.38)
            tag_text = (f"{{\\an5\\pos({x},{ty})\\1c{ass_color(sc)}\\fad(80,60)}}"
                        + _ass_escape(name.upper() if st.get("uppercase") else name))
            add(cs, ce, tag_text, layer=2, style_name="Tag")
    events += _chat_events(chat_words, speakers, trim, st, x, y, size, st.get("chat_theme") or "classic", layout, ratio)
    return "\n".join(header + events) + "\n", chunks


def _chat_events(words, speakers, trim, st, x, y, size, theme="classic", layout="split_top", ratio=0.4):
    """Chat messages read out by TTS, shown as a chat card: the viewer's name in their
    colour, then what they typed, filling in as the voice reads it. st["chat_panel"]: where the stream's own
    chat sits on the reel (render.py), so the card goes somewhere else (chat_card_spot)."""
    if not words:
        return []
    prep = prepare_words(words, trim, dict(st, uppercase=False, censor=False))
    groups, cur = [], []
    for w in prep:
        if cur and (w["spk"] != cur[-1]["spk"] or w["s"] - cur[-1]["e"] > 0.9):
            groups.append(cur)
            cur = []
        cur.append(w)
    if cur:
        groups.append(cur)
    out = []
    from .layout import OUT_H
    cy = int(min(OUT_H - 260, y + size * 1.6))     # just under the captions, off the face
    look = _CHAT_LOOK.get(theme) or _CHAT_LOOK["classic"]
    text_c, dim_c = look[2], look[3]
    panel = st.get("chat_panel")
    for gi, g in enumerate(groups):
        info = (speakers or {}).get(g[0]["spk"]) or {}
        raw_name = info.get("name") or "chat"
        name = _ass_escape(raw_name)
        col = ass_color(_chat_name_colour(info.get("color") or "#9146FF", theme))
        start = max(0.0, g[0]["s"] - 0.15)
        end = g[-1]["e"] + 0.6
        if gi + 1 < len(groups):
            end = min(end, groups[gi + 1][0]["s"] - 0.05)
        cx, ccy, limit = x, cy, 26
        if panel:
            cx, ccy, limit = chat_card_spot(lambda n, g=g: _chat_lines(raw_name, g, n), raw_name, look, panel,
                                            x, cy, y, size, layout, ratio)
        lines = _chat_lines(raw_name, g, limit)
        parts, t = [], g[0]["s"]
        for li, line in enumerate(lines):
            if li:
                parts.append("\\N")
            for w in line:
                if w is None:
                    continue
                pre = max(0, int(round((w["s"] - t) * 100)))
                k = max(1, int(round((w["e"] - w["s"]) * 100)))
                parts.append((f"{{\\k{pre}}}" if pre else "") + f"{{\\kf{k}}}{_ass_escape(w['t'])} ")
                t = max(t, w["e"])
        head = (f"{{\\an5\\pos({int(cx)},{int(ccy)})\\fad(110,140)\\fscx92\\fscy92\\t(0,110,\\fscx100\\fscy100)}}"
                f"{{\\1c{col}\\2c{col}\\b1}}{name}{{\\b0\\1c{ass_color(text_c)}"
                f"\\2c{ass_color(dim_c)}}}: ")
        out.append(f"Dialogue: 3,{_ts(start)},{_ts(end)},Chat,,0,0,0,,{head}{''.join(parts).rstrip()}")
    return out


def _chat_lines(name, g, limit=26):
    """A chat card's lines: [[None (the name), word, ...], [word, ...]], even lengths, about `limit` characters
    a line at most (no lone last word)."""
    line_len = len(name) + 2
    total = line_len + sum(len(w["t"]) + 1 for w in g)
    n_lines = max(1, -(-total // max(8, int(limit))))
    width = max(min(14, int(limit)), -(-total // n_lines) + 2)
    lines = [[None]]
    for w in g:
        if line_len + len(w["t"]) > width and line_len > 0:
            lines.append([])
            line_len = 0
        lines[-1].append(w)
        line_len += len(w["t"]) + 1
    return lines


def _chat_card_size(lines, name, look):
    font, fsize, bs, bord = look[0], look[1], look[6], look[7]
    pad = bord if bs != 1 else bord + 4
    texts = [" ".join(([name + ":"] if line and line[0] is None else []) + [w["t"] for w in line if w])
             for line in lines]
    w = max(text_width(tx, font, fsize) for tx in texts) + 2 * pad
    return w, len(lines) * fsize * 1.25 + 2 * pad


CARD_GAP = 16


def chat_card_spot(lines_for, name, look, panel, x, cy, cap_y, cap_size, layout, ratio):
    """Where the TTS chat card goes when the stream's chat panel is on the reel too: (centre x, centre y, line
    length in characters). Its usual spot just under the captions if that's clear, else under the panel,
    over it, or beside it (in narrower lines) - always clear of the panel, the captions, the face and the
    app's buttons down the right. The live previews do the same (demo.js placeTts)."""
    from .layout import OUT_H, OUT_W, SAFE_X1, SAFE_Y0, panels
    px, py, pw, ph = (float(v) for v in panel)
    face = panels(layout, ratio).get("face")
    cap = (0, cap_y - cap_size * 0.9, OUT_W, cap_size * 1.8)
    keep_out = [(px, py, pw, ph), cap] + ([tuple(face)] if face and layout != "gameplay_only" else [])
    first = lines_for(26)

    def hits(a, b):
        return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]

    def fits(cx0, cy0, limit):
        w, h = _chat_card_size(lines_for(limit), name, look)
        cx0 = min(max(cx0, 36 + w / 2), SAFE_X1 - w / 2)          # clear of the right-hand buttons
        r = (cx0 - w / 2, cy0 - h / 2, w, h)
        ok = r[0] >= 35 and r[0] + w <= SAFE_X1 + 1 and r[1] >= SAFE_Y0 and r[1] + h <= OUT_H - 180 \
            and not any(hits(r, k) for k in keep_out)
        return ok, cx0

    w0, h0 = _chat_card_size(first, name, look)
    tries = [(x, cy, 26), (x, py + ph + CARD_GAP + h0 / 2, 26), (x, py - CARD_GAP - h0 / 2, 26)]
    for side_x0, side_x1 in ((px + pw + CARD_GAP, SAFE_X1), (36, px - CARD_GAP)):   # beside it, narrower
        room = side_x1 - side_x0
        if room >= 260:
            limit = max(8, int(room / (look[1] * 0.56)))
            tries.append(((side_x0 + side_x1) / 2, py + ph / 2, limit))
            tries.append(((side_x0 + side_x1) / 2, cy, limit))
    for cx0, cy0, limit in tries:
        ok, cx1 = fits(cx0, cy0, limit)
        if ok:
            return cx1, cy0, limit
    return fits(x, cy, 26)[1], cy, 26


def _hook_style(kind):
    if kind == "bold":
        return _style_line("Hook", "Montserrat Black", 84, ass_color("#FFFFFF"), ass_color("#FFFFFF"),
                           ass_color("#000000"), ass_color("#000000", 0.4), -1, 1, 8, 3)
    if kind == "red":
        return _style_line("Hook", "Montserrat Black", 64, ass_color("#FFFFFF"), ass_color("#FFFFFF"),
                           ass_color("#E5202E"), ass_color("#E5202E"), -1, 3, 16, 0)
    return _style_line("Hook", "Montserrat Black", 64, ass_color("#111111"), ass_color("#111111"),
                       ass_color("#FFFFFF"), ass_color("#FFFFFF"), -1, 3, 16, 0)


def _hook_events(hook, layout, ratio):
    """The hook title: up near the top, popped in, held for the first few seconds."""
    from .layout import panels
    text = " ".join(hook["text"].split())
    dur = max(0.8, float(hook.get("dur", 2.5)))
    # wrap to about 22 characters a line
    lines, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > 22:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    lines = lines[:3]
    p = panels(layout, ratio)
    if layout == "split_bottom":
        y = int(OUT_H * 0.10)
    elif layout in ("split_top", "face_bubble") and p.get("face"):
        fx, fy, fw, fh = p["face"]
        y = fy + int(fh * 0.16) if layout == "split_top" else int(OUT_H * 0.06) + 40
    else:
        y = int(OUT_H * 0.14)
    tags = (f"{{\\an8\\pos({OUT_W // 2},{y})\\fscx60\\fscy60\\t(0,90,\\fscx106\\fscy106)"
            f"\\t(90,160,\\fscx100\\fscy100)\\fad(0,150)}}")
    body = "\\N".join(_ass_escape(x) for x in lines)
    return [f"Dialogue: 3,{_ts(0)},{_ts(dur)},Hook,,0,0,0,,{tags}{body}"]


def _on_color(bg):
    from .util import hex_to_rgb
    r, g, b = hex_to_rgb(bg)
    lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255
    return "#111111" if lum > 0.6 else "#FFFFFF"


def _ts(t):
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def build_srt(words, speakers, style, trim=None, names=True):
    prepared = prepare_words(words, trim, dict(style, uppercase=False, censor=style.get("censor")))
    chunks = chunk_words(prepared, dict(style, words_per_caption=max(6, style.get("words_per_caption", 3)),
                                        max_chars=32, mode="static"))
    multi = len({w["spk"] for w in prepared}) > 1
    out = []
    for i, ch in enumerate(chunks, 1):
        text = " ".join(w["t"] for w in ch)
        if names and multi:
            name = ((speakers or {}).get(ch[0]["spk"]) or {}).get("name") or ch[0]["spk"]
            text = f"{name}: {text}"
        out.append(f"{i}\n{_srt_ts(ch[0]['s'])} --> {_srt_ts(ch[-1]['e'])}\n{text}\n")
    return "\n".join(out)


def _srt_ts(t):
    ms = int(round(max(0, t) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def sample_words():
    """Demo transcript used by the style preview."""
    txt = [("S1", "bro did you just jump off the map"), ("S2", "no no no that was lag I swear"),
           ("S1", "LAG? you literally pressed jump")]
    words, t = [], 0.2
    for spk, line in txt:
        for w in line.split():
            d = 0.12 + 0.035 * len(w)
            words.append({"w": w, "s": t, "e": t + d, "spk": spk})
            t += d + 0.05
        t += 0.35
    return words
