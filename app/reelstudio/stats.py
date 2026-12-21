"""How posted reels are doing: views, likes, comments, shares, saves (and retention where the site shows it).

Read the way you'd look yourself - no API keys or developer accounts:
  * the public page of the post (YouTube watch/Shorts pages carry their numbers for anyone),
  * or the account's own signed-in browser (the same per-account profile posting uses, over its DevTools port),
    which also reaches the creator pages that show retention (YouTube Studio, TikTok Studio, Instagram insights).
Pages change, so every number is looked for in several places (embedded JSON, meta tags, page text); anything
that can't be found is simply left out, and a post that gives nothing says "couldn't read" instead of failing.

History is kept per post in stats.json (one row per check), and A/B tests get their numbers filled in from it."""
import html as htmlmod
import json
import re
import time
import urllib.request

from . import paths
from .util import load_json, log, save_json

STATS_FILE = paths.CONFIG_DIR / "stats.json"
KEYS = ("views", "likes", "comments", "shares", "saves", "hook", "watched")
PCT = ("hook", "watched")
EVERY_HOURS = 3.0
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")


# ------------------------------------------------------------------------------------------ numbers
def num(text):
    """'1,234' / '1.2K' / '3,4 k' / '2M' / '12 345' -> int (None if it isn't a number)."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return int(text)
    t = str(text).strip().lower().replace(" ", " ").replace(" ", " ")
    m = re.match(r"^([\d][\d\s.,]*)\s*([kmb]|mil|mln|tsd)?\b", t)
    if not m:
        return None
    digits, unit = m.group(1).strip(), m.group(2)
    mult = {"k": 1e3, "tsd": 1e3, "m": 1e6, "mil": 1e6, "mln": 1e6, "b": 1e9}.get(unit, 1)
    if mult > 1:                                   # 1.2K / 1,2K: the separator is a decimal point
        digits = digits.replace(" ", "").replace(",", ".")
        if digits.count(".") > 1:
            digits = digits.replace(".", "", digits.count(".") - 1)
    else:                                          # 1,234 / 1.234 / 1 234: thousands separators
        digits = re.sub(r"[\s.,]", "", digits)
    try:
        return int(round(float(digits) * mult))
    except ValueError:
        return None


def pct(text):
    try:
        v = float(str(text).replace(",", ".").strip().rstrip("%"))
    except (TypeError, ValueError):
        return None
    return round(v, 1) if 0 <= v <= 100 else None


def _first(patterns, text, conv=num):
    for p in patterns:
        for m in re.finditer(p, text, re.S):
            v = conv(m.group(1))
            if v is not None:
                return v
    return None


def _json_after(text, marker):
    """The JSON object that starts right after `marker` (e.g. 'var ytInitialData = ')."""
    i = text.find(marker)
    if i < 0:
        return None
    i = text.find("{", i + len(marker))
    if i < 0:
        return None
    try:
        return json.JSONDecoder().raw_decode(text[i:])[0]
    except ValueError:
        return None


def _script_json(text, sid):
    m = re.search(r'<script[^>]*id="%s"[^>]*>(.*?)</script>' % re.escape(sid), text, re.S)
    if not m:
        return None
    try:
        return json.loads(htmlmod.unescape(m.group(1)) if m.group(1).lstrip().startswith("&") else m.group(1))
    except ValueError:
        return None


def _dig(d, *path):
    for k in path:
        if isinstance(d, dict):
            d = d.get(k)
        elif isinstance(d, list) and isinstance(k, int) and -len(d) <= k < len(d):
            d = d[k]
        else:
            return None
    return d


def _walk(d, key):
    """Every value stored under `key` anywhere in nested JSON."""
    stack = [d]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            for k, v in x.items():
                if k == key:
                    yield v
                stack.append(v)
        elif isinstance(x, list):
            stack.extend(x)


def _clean(d):
    return {k: v for k, v in d.items() if k in KEYS and v is not None}


# ------------------------------------------------------------------------------------------ links
def video_id(platform, url):
    u = url or ""
    pats = {"youtube": [r"(?:shorts/|v=|youtu\.be/|/video/)([\w-]{11})"],
            "tiktok": [r"/video/(\d+)", r"/(\d{15,})"],
            "instagram": [r"/(?:reel|reels|p|tv)/([\w-]+)"],
            "facebook": [r"/reel/(\d+)", r"/videos/(?:[\w.-]+/)?(\d+)", r"[?&]v=(\d+)"]}.get(platform, [])
    for p in pats:
        m = re.search(p, u)
        if m:
            return m.group(1)
    return ""


def post_key(platform, url):
    vid = video_id(platform, url)
    return f"{platform}:{vid}" if vid else (f"{platform}:{url.strip()}" if url else "")


def public_url(platform, url):
    vid = video_id(platform, url)
    if platform == "youtube" and vid:
        return f"https://www.youtube.com/watch?v={vid}"     # the watch page carries the most numbers, Shorts too
    return url


def creator_url(platform, url):
    """The signed-in page that shows retention, if the site has one we can read."""
    vid = video_id(platform, url)
    if not vid:
        return ""
    if platform == "youtube":
        return f"https://studio.youtube.com/video/{vid}/analytics/tab-engagement/period-default"
    if platform == "tiktok":
        return f"https://www.tiktok.com/tiktokstudio/analytics/{vid}"
    return ""


# ------------------------------------------------------------------------------------------ parsers
def parse_youtube(page, text=""):
    out = {}
    pr = _json_after(page, "ytInitialPlayerResponse = ") or _json_after(page, 'ytInitialPlayerResponse"] = ') or {}
    out["views"] = num(_dig(pr, "videoDetails", "viewCount"))
    if out["views"] is None:
        out["views"] = _first([r'itemprop="interactionCount"\s+content="(\d+)"', r'"viewCount"\s*:\s*"(\d+)"',
                               r'"userInteractionCount"\s*:\s*"?(\d+)', r'"originalViewCount"\s*:\s*"(\d+)"'], page)
    data = _json_after(page, "ytInitialData = ") or _json_after(page, 'ytInitialData"] = ') or {}
    likes = None
    for v in _walk(data, "likeCountEntity"):          # 2024+ like button model
        likes = num(_dig(v, "likeCountIfIndifferentNumber")) or num(_dig(v, "expandedLikeCountIfIndifferent", "content"))
        if likes is not None:
            break
    if likes is None:
        for v in _walk(data, "factoidRenderer"):      # the description's "Likes" factoid
            if str(_dig(v, "label", "simpleText") or "").lower().startswith("like"):
                likes = num(_dig(v, "value", "simpleText"))
                break
    if likes is None:
        likes = _first([r'along with ([\d,.\s]+) other (?:people|person)', r'"likeCount"\s*:\s*"?(\d+)',
                        r'"accessibilityText"\s*:\s*"([\d,.]+[KkMm]?) likes?"', r'"label"\s*:\s*"([\d,.]+) likes?"'],
                       page)
    out["likes"] = likes
    com = None
    for v in _walk(data, "commentsEntryPointHeaderRenderer"):
        com = num(_dig(v, "commentCount", "simpleText"))
        if com is not None:
            break
    if com is None:
        for v in _walk(data, "engagementPanelTitleHeaderRenderer"):
            if "comment" in json.dumps(_dig(v, "title") or "").lower():
                com = num(_dig(v, "contextualInfo", "runs", 0, "text"))
                if com is not None:
                    break
    if com is None:
        com = _first([r'"commentCount"\s*:\s*\{"simpleText"\s*:\s*"([^"]+)"', r'"commentCount"\s*:\s*"?(\d+)',
                      r'"accessibilityText"\s*:\s*"([\d,.]+[KkMm]?) comments?"'], page)
    out["comments"] = com
    out.update(_studio_text(text))
    return _clean(out)


def _studio_text(text):
    """Retention numbers from the text of a YouTube Studio / TikTok Studio / Instagram insights page."""
    if not text:
        return {}
    t = text.replace(" ", " ")
    out = {
        "watched": _first([r"Average percentage viewed\s*\n?\s*([\d.,]+)\s*%", r"Watched full video\s*\n?\s*([\d.,]+)\s*%",
                           r"Completion rate\s*\n?\s*([\d.,]+)\s*%"], t, pct),
        "hook": _first([r"Viewed vs\.? swiped away[\s\S]{0,120}?([\d.,]+)\s*%\s*\n?\s*(?:viewed|Viewed|stayed)",
                        r"([\d.,]+)\s*%\s*\n?\s*(?:viewed|stayed to watch)", r"Stayed to watch\s*\n?\s*([\d.,]+)\s*%"], t, pct),
    }
    skip = _first([r"Skip rate\s*\n?\s*([\d.,]+)\s*%"], t, pct)
    if out["hook"] is None and skip is not None:
        out["hook"] = round(100 - skip, 1)
    for k, labels in (("views", ["Views", "Video views", "Plays"]), ("likes", ["Likes"]), ("comments", ["Comments"]),
                      ("shares", ["Shares"]), ("saves", ["Saves", "Favorites", "Favourites"])):
        for lab in labels:
            v = _first([r"(?:^|\n)\s*%s\s*\n\s*([\d][\d.,\s]*[KkMm]?)\s*(?:\n|$)" % lab], t)
            if v is not None:
                out[k] = v
                break
    return {k: v for k, v in out.items() if v is not None}


def parse_tiktok(page, text=""):
    out = {}
    stats = None
    d = _script_json(page, "__UNIVERSAL_DATA_FOR_REHYDRATION__")
    if d:
        it = _dig(d, "__DEFAULT_SCOPE__", "webapp.video-detail", "itemInfo", "itemStruct") or {}
        stats = it.get("statsV2") or it.get("stats")
    if not stats:
        d = _script_json(page, "SIGI_STATE")
        if d:
            items = _dig(d, "ItemModule") or {}
            first = next(iter(items.values()), {}) if isinstance(items, dict) else {}
            stats = first.get("stats")
    if stats:
        out = {"views": num(stats.get("playCount")), "likes": num(stats.get("diggCount")),
               "comments": num(stats.get("commentCount")), "shares": num(stats.get("shareCount")),
               "saves": num(stats.get("collectCount"))}
    else:
        out = {"views": _first([r'"playCount"\s*:\s*"?(\d+)'], page), "likes": _first([r'"diggCount"\s*:\s*"?(\d+)'], page),
               "comments": _first([r'"commentCount"\s*:\s*"?(\d+)'], page), "shares": _first([r'"shareCount"\s*:\s*"?(\d+)'], page),
               "saves": _first([r'"collectCount"\s*:\s*"?(\d+)'], page)}
        for k, attr in (("likes", "like-count"), ("comments", "comment-count"), ("shares", "share-count"),
                        ("saves", "undefined-count"), ("views", "video-views")):
            if out.get(k) is None:
                out[k] = _first([r'data-e2e="%s"[^>]*>\s*([^<]+)<' % attr], page)
    st = _studio_text(text)
    out.update({k: v for k, v in st.items() if out.get(k) is None or k in PCT})
    return _clean(out)


def parse_instagram(page, text=""):
    out = {"views": _first([r'"(?:play_count|ig_play_count|video_play_count|video_view_count|view_count)"\s*:\s*(\d+)'], page),
           "likes": _first([r'"like_count"\s*:\s*(\d+)', r'"edge_media_preview_like"\s*:\s*\{"count"\s*:\s*(\d+)'], page),
           "comments": _first([r'"comment_count"\s*:\s*(\d+)', r'"edge_media_to_comment"\s*:\s*\{"count"\s*:\s*(\d+)'], page),
           "shares": _first([r'"(?:share_count|reshare_count)"\s*:\s*(\d+)'], page),
           "saves": _first([r'"save_count"\s*:\s*(\d+)'], page)}
    m = re.search(r'<meta[^>]+(?:property|name)="(?:og:)?description"[^>]+content="([^"]+)"', page)
    if m:                       # "1,234 likes, 56 comments - name on December 1, 2026: ..."
        desc = htmlmod.unescape(m.group(1))
        if out["likes"] is None:
            out["likes"] = _first([r"([\d.,]+\s*[KkMm]?)\s+likes?"], desc)
        if out["comments"] is None:
            out["comments"] = _first([r"([\d.,]+\s*[KkMm]?)\s+comments?"], desc)
    st = _studio_text(text)
    out.update({k: v for k, v in st.items() if out.get(k) is None or k in PCT})
    return _clean(out)


def parse_facebook(page, text=""):
    out = {"views": _first([r'"(?:video_view_count|play_count|view_count)"\s*:\s*(\d+)',
                            r'"(?:video_view_count_renderer|play_count_reduced)"\s*:\s*"([^"]+)"'], page),
           "likes": _first([r'"reaction_count"\s*:\s*\{"count"\s*:\s*(\d+)', r'"i18n_reaction_count"\s*:\s*"([^"]+)"',
                            r'"likers"\s*:\s*\{"count"\s*:\s*(\d+)'], page),
           "comments": _first([r'"total_comment_count"\s*:\s*(\d+)', r'"comments"\s*:\s*\{"total_count"\s*:\s*(\d+)',
                               r'"comment_count"\s*:\s*\{"total_count"\s*:\s*(\d+)'], page),
           "shares": _first([r'"share_count"\s*:\s*\{"count"\s*:\s*(\d+)', r'"i18n_share_count"\s*:\s*"([^"]+)"',
                             r'"share_count_reduced"\s*:\s*"([^"]+)"'], page)}
    if out["views"] is None and text:
        out["views"] = _first([r"([\d.,]+\s*[KkMm]?)\s+(?:views|plays)\b"], text)
    st = _studio_text(text)
    out.update({k: v for k, v in st.items() if out.get(k) is None or k in PCT})
    return _clean(out)


PARSERS = {"youtube": parse_youtube, "tiktok": parse_tiktok, "instagram": parse_instagram, "facebook": parse_facebook}


def parse(platform, page, text=""):
    try:
        return PARSERS[platform](page or "", text or "")
    except Exception as e:                 # a changed page must never break the refresh
        log.info("stats parse %s: %s", platform, e)
        return {}


# ------------------------------------------------------------------------------------------ fetching
def fetch_public(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9",
                                               "Cookie": "CONSENT=YES+1; SOCS=CAI"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(4_000_000).decode("utf-8", "replace")


class BrowserReader:
    """Opens pages in an account's own signed-in browser (minimised, closed again if we started it)."""

    def __init__(self, account, browser_pref="auto", wait=20):
        """wait: seconds to wait for the browser if a post is using it (then BrowserBusy)."""
        from .upload import browser as ub
        self.sess = ub.BrowserSession(account, browser_pref)
        self.account = account
        self._pw = self._br = None
        self.started = False
        self.wait = wait
        self._turn = None

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        from .upload import browser as ub
        self._turn = ub.hold(self.account, timeout=self.wait)      # never while a post is going up in it
        self._turn.__enter__()
        try:
            was_open = self.sess.is_open()
            port = self.sess.start(ub.PLATFORMS[self.account["platform"]]["home"], minimized=not was_open)
            self.started = not was_open
            self._pw = sync_playwright().start()
            self._br = self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def read(self, url, wait_ms=3500):
        ctx = self._br.contexts[0]
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(wait_ms)
            return page.content(), page.evaluate("() => document.body ? document.body.innerText : ''")
        finally:
            try:
                page.close()
            except Exception:
                pass

    def hrefs(self, url, wait_ms=4500):
        """Every link on a page (with each link's text), as the account sees it."""
        ctx = self._br.contexts[0]
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(wait_ms)
            return page.eval_on_selector_all(
                "a[href]", "els => els.map(e => [e.href, (e.innerText || e.getAttribute('aria-label') || '').trim()])")
        finally:
            try:
                page.close()
            except Exception:
                pass

    def __exit__(self, *exc):
        try:
            if self._pw:
                self._pw.stop()
        finally:
            self._pw = None
            turn, self._turn = self._turn, None
            try:
                if self.started:
                    self.sess.close()
            finally:
                self.started = False
                if turn:
                    turn.__exit__(None, None, None)


def read_post(platform, url, reader=None, public=True):
    """Numbers for one post. reader: a BrowserReader for the post's account (or None for public pages only).
    Returns (stats dict, error text)."""
    if not url:
        return {}, "no link"
    got, errs = {}, []
    if public and platform == "youtube":
        try:
            got.update(parse(platform, fetch_public(public_url(platform, url))))
        except Exception as e:
            errs.append(f"public page: {e}")
    if reader is not None:
        try:
            if platform != "youtube" or not got.get("views"):
                page, text = reader.read(public_url(platform, url))
                got.update({k: v for k, v in parse(platform, page, text).items() if v is not None})
            cu = creator_url(platform, url)
            if cu:
                page, text = reader.read(cu, 5000)
                got.update({k: v for k, v in _studio_text(text).items() if k in PCT or got.get(k) is None})
        except Exception as e:
            errs.append(f"browser: {e}")
    elif public and platform != "youtube":
        try:
            got.update(parse(platform, fetch_public(url)))
        except Exception as e:
            errs.append(f"public page: {e}")
    got = _clean(got)
    return got, ("" if got else ("couldn't read the numbers" + (f" ({errs[0][:80]})" if errs else "")))


# ------------------------------------------------------------------------------------------ storage
def load():
    d = load_json(STATS_FILE, {})
    if not isinstance(d, dict):
        d = {}
    d.setdefault("posts", {})
    return d


def save(d):
    save_json(STATS_FILE, d)


def record(d, key, info, got, err, now=None):
    """Store one check. A new history row when the numbers changed or an hour passed; max 300 rows."""
    now = now or time.time()
    e = d["posts"].setdefault(key, {"history": []})
    e.update({k: info[k] for k in ("platform", "account", "url", "label") if info.get(k)})
    e["checked"], e["error"] = now, err
    if got:
        last = e.get("last") or {}
        e["last"] = dict(last, **got)
        e["last_time"] = now
        h = e["history"]
        if not h or any(h[-1].get(k) != v for k, v in got.items()) or now - h[-1]["t"] >= 3600:
            h.append(dict(got, t=round(now)))
            del h[:-300]
    return e


def summary(entries):
    """Totals over several posts (one clip posted to several accounts, or one A/B version)."""
    tot, w, pw = {}, 0, {}
    for e in entries:
        last = (e or {}).get("last") or {}
        for k in ("views", "likes", "comments", "shares", "saves"):
            if last.get(k) is not None:
                tot[k] = tot.get(k, 0) + int(last[k])
        vw = max(1, int(last.get("views") or 1))
        for k in PCT:
            if last.get(k) is not None:
                pw[k] = pw.get(k, 0.0) + float(last[k]) * vw
                tot.setdefault("_w_" + k, 0)
                tot["_w_" + k] += vw
        w += 1
    for k in PCT:
        if tot.get("_w_" + k):
            tot[k] = round(pw[k] / tot.pop("_w_" + k), 1)
    when = max([(e or {}).get("last_time") or 0 for e in entries] or [0])
    if when:
        tot["when"] = when
    return tot


def due(d, hours=EVERY_HOURS, now=None):
    return (now or time.time()) - float(d.get("last_run") or 0) >= hours * 3600


def short(n):
    if n is None:
        return ""
    n = float(n)
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= div:
            s = f"{n / div:.1f}".rstrip("0").rstrip(".")
            return s + suf
    return str(int(n))


# ------------------------------------------------------------------------------------------ finding links
def own_links(platform, reader):
    """The account's own recent posts, newest first: [(link, the text on it)]. Used for posts whose link wasn't caught as they went
    up. Looks where only the account's own posts are listed."""
    from .upload import platforms as up
    pat = up.LINK_PATTERNS.get(platform)
    if not pat:
        return []

    text = {}

    def ids_from(pairs):
        out = []
        for h, t in pairs:
            m = re.search(pat, h or "")
            if m:
                text[m.group(1)] = f"{text.get(m.group(1), '')} {t or ''}".strip()
                if m.group(1) not in out:
                    out.append(m.group(1))
        return out

    user = ""
    if platform == "tiktok":
        pairs = reader.hrefs("https://www.tiktok.com/tiktokstudio/content")
        user = up.tiktok_user([" ".join(h for h, _ in pairs)])
        ids = ids_from(pairs)
        if not ids and user:
            ids = ids_from(reader.hrefs(f"https://www.tiktok.com/@{user}"))
        ids.sort(key=lambda x: -int(x))
    elif platform == "instagram":
        home = reader.hrefs("https://www.instagram.com/")
        prof = next((h for h, t in home if t.lower() == "profile" and re.search(r"instagram\.com/[\w.]+/?$", h)), "")
        if not prof:
            return []
        ids = ids_from(reader.hrefs(prof.rstrip("/") + "/reels/"))
        ids.sort(key=lambda x: -up.ig_order(x))
    elif platform == "facebook":
        ids = ids_from(reader.hrefs("https://www.facebook.com/me/reels/"))
        ids.sort(key=lambda x: -int(x))
    else:              # YouTube gives the link as it posts
        return []
    return [(up.post_url(platform, i, user), text.get(i, "")) for i in ids]


def _bare(text):
    return re.sub(r"[\W_]+", "", str(text or "")).casefold()


def match_links(linkless, links, taken):
    """Give the posts without a link the account's newest links nobody has yet. A link with the post's title on it
    is that post's; the rest go newest post <-> newest link, as far as that's certain: a post that couldn't be
    confirmed may not be up at all, so neither it nor anything older is guessed at.
    linkless: [(posted time, ref[, confirmed, title])], newest first. links: [link or (link, text)].
    Returns [(ref, link)]."""
    free = [(u, "") if isinstance(u, str) else tuple(u) for u in links]
    free = [(u, _bare(t)) for u, t in free if u and post_key_any(u) not in taken]
    left, out = [], []
    for _, ref, *more in linkless:
        ok, title = more if more else (True, "")
        t = _bare(title)[:30]
        hits = [x for x in free if len(t) >= 6 and t in x[1]]
        if len(hits) == 1:
            free.remove(hits[0])
            out.append((ref, hits[0][0]))
        else:
            left.append((ref, ok))
    for ref, ok in left:
        if not ok or not free:
            break
        out.append((ref, free.pop(0)[0]))
    return out


def post_key_any(url):
    for pl in ("youtube", "tiktok", "instagram", "facebook"):
        if pl in url or (pl == "youtube" and "youtu.be" in url):
            return post_key(pl, url)
    return url
