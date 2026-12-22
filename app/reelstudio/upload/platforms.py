"""Posting a finished reel through each platform's normal upload page.

The pages change their layout now and then, so every step tries several ways to
find what it needs, waits patiently, and on failure saves a screenshot to the
logs folder. With "check before posting" on, everything is filled in and the
final Post/Share/Publish click is left to you."""
import re
import threading
import time
from pathlib import Path

from .. import paths
from ..util import Cancelled, log
from .browser import PLATFORMS, BrowserSession

SHOT_DIR = paths.LOG_DIR / "uploads"


class NotSignedIn(RuntimeError):
    pass


class PostResult:
    def __init__(self, ok, url="", message=""):
        self.ok, self.url, self.message = ok, url, message


def _first_visible(page, candidates, timeout=30.0, cancel=None):
    """Return the first locator (from callables/selectors) that becomes visible."""
    end = time.time() + timeout
    while time.time() < end:
        if cancel and cancel.cancelled:
            raise Cancelled()
        for c in candidates:
            try:
                loc = c(page) if callable(c) else page.locator(c)
                loc = loc.first
                if loc.count() and loc.is_visible():
                    return loc
            except Exception:
                pass
        page.wait_for_timeout(400)
    return None


def _enabled(loc):
    try:
        if loc.get_attribute("aria-disabled") == "true" or loc.get_attribute("disabled") is not None:
            return False
        return loc.is_enabled()
    except Exception:
        return False


def _wait_enabled(page, loc, timeout, cancel=None, status=None, what="upload"):
    end = time.time() + timeout
    while time.time() < end:
        if cancel and cancel.cancelled:
            raise Cancelled()
        if _enabled(loc):
            return True
        if status:
            status(f"Waiting for the {what} to finish…")
        page.wait_for_timeout(1000)
    return False


def _checked(loc):
    try:
        return loc.get_attribute("aria-checked") == "true" or loc.get_attribute("checked") is not None
    except Exception:
        return False


def _click_any(page, names, timeout=1.0, cancel=None):
    """Click a follow-up button (a 'Post now?' / 'Continue?' box) if one is showing. True if it clicked one."""
    b = _first_visible(page, [lambda p, n=n: p.get_by_role("button", name=re.compile(n, re.I)) for n in names],
                       timeout, cancel)
    if b:
        try:
            b.click()
            return True
        except Exception:
            pass
    return False


def _confirm(page, patterns, timeout, cancel, again=None, extra=(), left=None):
    """After the final click: wait for the site to say it's posted. Meanwhile click any 'Post now' / 'Continue'
    box it pops up, and press the post button again if the first click didn't take. left(page): True once the
    page has moved on from the upload form (also counts as posted). Returns True only when it's sure."""
    end = time.time() + timeout
    rx = re.compile("|".join(patterns), re.I)
    pressed_again = False
    start = time.time()
    while time.time() < end:
        if cancel and cancel.cancelled:
            raise Cancelled()
        try:
            if page.is_closed():
                return False
            if left and left(page):
                return True
            if rx.search(page.locator("body").inner_text(timeout=2000) or ""):
                return True
        except Exception:
            pass
        if extra:
            _click_any(page, extra, 0.5, cancel)
        if again is not None and not pressed_again and time.time() - start > 12:
            try:
                if again.count() and again.is_visible() and _enabled(again):
                    again.click()          # the first click didn't take (something was in the way)
                    pressed_again = True
            except Exception:
                pass
        page.wait_for_timeout(1500)
    return False


def _type_into(page, loc, text, clear=True):
    loc.click()
    if clear:
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
    # type line by line so new lines become Enter presses
    for i, line in enumerate(text.split("\n")):
        if i:
            page.keyboard.press("Shift+Enter")
        if line:
            page.keyboard.insert_text(line)


def _final_click(meta, loc):
    """The click that puts it up. From here on "it failed" can't be said for sure any more (see post)."""
    loc.click()
    meta["_state"]["clicked"] = True


def _must_finish(page, loc, timeout, cancel, status, what):
    if not _wait_enabled(page, loc, timeout, cancel, status, what):
        raise RuntimeError(f"The {what} still hadn't finished after {round(timeout / 60)} minutes, so it wasn't posted.")


def _reviewed(r, url=""):
    """How a post you finish yourself went. The window closed before the site said anything = not sure."""
    ok = r in ("text", "user")
    return PostResult(ok, url, "Posted" if ok else "Window closed before it was confirmed" if r == "closed"
                      else "Not confirmed")


def _shot(page, platform):
    try:
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        p = SHOT_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{platform}.png"
        page.screenshot(path=str(p), full_page=False)
        return p
    except Exception:
        return None


def _wait_for_text(page, patterns, timeout, cancel=None, user_done=None):
    end = time.time() + timeout
    rx = re.compile("|".join(patterns), re.I)
    while time.time() < end:
        if cancel and cancel.cancelled:
            raise Cancelled()
        if user_done is not None and user_done.is_set():
            return "user"
        try:
            if page.is_closed():
                return "closed"
            body = page.locator("body").inner_text(timeout=2000)
            if rx.search(body or ""):
                return "text"
        except Exception:
            pass
        page.wait_for_timeout(1500)
    return None


# ------------------------------------------------------------------ the new post's link
# Caught as the post goes up, so its numbers can be followed without anyone pasting a link. The sites answer the
# final Post/Share/Publish click with the new post's id; failing that, the newest post on the account's own pages.
ID_PATTERNS = {
    "tiktok": [r'"(?:item_id|aweme_id|itemId|post_id)"\s*:\s*"?(\d{15,22})'],
    "instagram": [r'"code"\s*:\s*"([A-Za-z0-9_-]{8,14})"'],
    "facebook": [r'"(?:video_id|videoID|reel_id)"\s*:\s*"?(\d{9,20})', r'/reel/(\d{9,20})'],
    "youtube": [r'"videoId"\s*:\s*"([\w-]{11})"'],
}
HINTS = {"tiktok": ("post", "publish", "item"), "instagram": ("configure",), "facebook": ("graphql", "video", "reel"),
         "youtube": ("upload", "create_video", "metadata_update")}
IG_ABC = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def ig_order(code):
    """An Instagram post's code is its id in base 64: bigger = newer."""
    n = 0
    for ch in code[:11]:
        n = n * 64 + max(0, IG_ABC.find(ch))
    return n


def post_url(platform, vid, user=""):
    if not vid:
        return ""
    if platform == "tiktok":
        return f"https://www.tiktok.com/@{user}/video/{vid}" if user else f"https://www.tiktok.com/@/video/{vid}"
    if platform == "instagram":
        return f"https://www.instagram.com/reel/{vid}/"
    if platform == "facebook":
        return f"https://www.facebook.com/reel/{vid}"
    if platform == "youtube":
        return f"https://youtube.com/shorts/{vid}"
    return ""


def ids_in(platform, text):
    out = []
    for pat in ID_PATTERNS.get(platform, []):
        for m in re.finditer(pat, text or ""):
            if m.group(1) not in out:
                out.append(m.group(1))
    return out


def newest(platform, ids):
    if not ids:
        return ""
    if platform == "instagram":
        return max(ids, key=ig_order)
    if platform in ("tiktok", "facebook"):
        return max(ids, key=lambda x: int(x) if x.isdigit() else 0)
    return ids[0]


def tiktok_user(texts):
    for t in texts:
        m = re.search(r'"(?:uniqueId|unique_id)"\s*:\s*"([\w.]{2,30})"', t or "") or \
            re.search(r'tiktok\.com/@([\w.]{2,30})(?:[/?"]|$)', t or "")
        if m:
            return m.group(1)
    return ""


class Catcher:
    """Keeps the site's answers after the final click, and reads the new post's id out of them."""

    def __init__(self, page, platform):
        self.page, self.platform, self.armed, self.got = page, platform, False, []
        try:
            page.on("response", self._on)
        except Exception:
            pass

    def _on(self, resp):
        try:
            if self.armed and resp.request.method in ("POST", "PUT"):
                self.got.append(resp)      # read later: a page's answers can't be read inside this callback
        except Exception:
            pass

    def arm(self):
        self.armed = True

    def url(self, wait_ms=4000):
        """The new post's link, or "" if it couldn't be told."""
        try:
            self.page.wait_for_timeout(wait_ms)
        except Exception:
            pass
        texts, hinted = [], []
        for r in list(self.got):
            try:
                t = r.text()
            except Exception:
                continue
            texts.append(t)
            if any(h in r.url.lower() for h in HINTS.get(self.platform, ())):
                hinted.append(t)
        ids = []
        # (Instagram says "code" for other things too: only its posting answer counts there)
        for t in hinted + (texts if self.platform != "instagram" else []):
            for i in ids_in(self.platform, t):
                if i not in ids:
                    ids.append(i)
        user = ""
        if self.platform == "tiktok":
            try:
                texts.append(self.page.content())
                texts.append("\n".join(self.page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)")))
            except Exception:
                pass
            user = tiktok_user(texts)
        if not ids and self.platform == "tiktok":
            try:          # TikTok Studio goes on to the list of your posts: the newest one there
                hrefs = self.page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)")
                for h in hrefs:
                    m = re.search(LINK_PATTERNS.get(self.platform, r"$^"), h)
                    if m and m.group(1) not in ids:
                        ids.append(m.group(1))
            except Exception:
                pass
        vid = ids[0] if hinted and ids else newest(self.platform, ids)
        url = post_url(self.platform, vid, user)
        if url:
            log.info("New %s post: %s", self.platform, url)
        return url


LINK_PATTERNS = {"tiktok": r"/video/(\d{15,22})", "instagram": r"/(?:reel|reels|p)/([A-Za-z0-9_-]{8,14})",
                 "facebook": r"/reel/(\d{9,20})", "youtube": r"(?:/video/|shorts/|v=)([\w-]{11})"}


# ------------------------------------------------------------------ YouTube
YT_UPLOADING = re.compile(r"Uploading\s+\d{1,3}\s*%|Upload(ing)? (is )?(still )?in progress|\d{1,3}\s*% uploaded", re.I)


def _youtube_uploaded(page, timeout, cancel, status):
    """YouTube lets you press Publish while the video is still uploading - and if the window then closes, the
    video is left behind as a draft. So wait until the upload itself is finished."""
    end = time.time() + timeout
    while time.time() < end:
        if cancel and cancel.cancelled:
            raise Cancelled()
        try:
            txt = " ".join(page.locator("ytcp-video-upload-progress, .progress-label, #dialog .footer").all_inner_texts())
        except Exception:
            txt = ""
        m = YT_UPLOADING.search(txt or "")
        if not m:
            return True
        status(f"Waiting for YouTube to finish uploading ({m.group(0).strip()})…")
        page.wait_for_timeout(2000)
    raise RuntimeError("YouTube was still uploading after an hour - left open so it can finish.")



def _youtube(page, video, meta, review, status, cancel, user_done):
    status("Opening YouTube Studio…")
    page.goto("https://www.youtube.com/upload", wait_until="domcontentloaded")
    page.wait_for_timeout(2500)
    if "accounts.google.com" in page.url:
        raise NotSignedIn("This YouTube account isn't signed in.")
    fi = page.locator("input[type=file]").first
    fi.wait_for(state="attached", timeout=60000)
    status("Uploading the video…")
    fi.set_input_files(str(video))
    title = _first_visible(page, ["#title-textarea #textbox", "ytcp-social-suggestions-textbox#title-textarea #textbox",
                                  lambda p: p.get_by_role("textbox", name=re.compile("title", re.I))],
                           90, cancel)
    if not title:
        raise RuntimeError("YouTube's details form didn't appear.")
    _type_into(page, title, meta["title"][:100])
    desc = _first_visible(page, ["#description-textarea #textbox",
                                 lambda p: p.get_by_role("textbox", name=re.compile("description", re.I))], 10, cancel)
    if desc and meta.get("description"):
        _type_into(page, desc, meta["description"][:4900])
    kids = _first_visible(page, ["tp-yt-paper-radio-button[name='VIDEO_MADE_FOR_KIDS_NOT_MFK']",
                                 lambda p: p.get_by_role("radio", name=re.compile("not made for kids", re.I))],
                          15, cancel)
    if kids:
        kids.click()
    for _ in range(3):
        nxt = _first_visible(page, ["#next-button", lambda p: p.get_by_role("button", name=re.compile("^Next$", re.I))],
                             20, cancel)
        if not nxt:
            break
        nxt.click()
        page.wait_for_timeout(1200)
    vis = meta.get("visibility", "public").upper()
    radio = _first_visible(page, [f"tp-yt-paper-radio-button[name='{vis}']",
                                  lambda p: p.get_by_role("radio", name=re.compile(f"^{vis}$", re.I))], 20, cancel)
    if radio:
        radio.click()
    if not review:      # nothing set here = YouTube keeps it as a draft: make sure it really took
        for _ in range(4):
            if radio and _checked(radio):
                break
            page.wait_for_timeout(800)
            radio = radio or _first_visible(page, [f"tp-yt-paper-radio-button[name='{vis}']"], 5, cancel)
            if radio:
                radio.click()
        if not (radio and _checked(radio)):
            raise RuntimeError(f"Couldn't set YouTube's visibility to {vis.title()}, so it wasn't published "
                               "(YouTube would only have kept it as a draft).")
    url = ""
    link = _first_visible(page, ["span.video-url-fadeable a", "a.ytcp-video-info"], 30, cancel)
    if link:
        url = link.get_attribute("href") or ""
    done = _first_visible(page, ["#done-button", lambda p: p.get_by_role("button", name=re.compile("^(Publish|Save)$", re.I))],
                          20, cancel)
    if not done:
        raise RuntimeError("Couldn't find YouTube's Publish button.")
    _must_finish(page, done, 1800, cancel, status, "YouTube upload")
    if not review:
        _youtube_uploaded(page, 3600, cancel, status)
    meta.get("_arm", lambda: None)()
    if review:
        status("Everything's filled in — check the YouTube window and click Publish there.")
        done.scroll_into_view_if_needed()
        r = _wait_for_text(page, [r"Video published", r"Video saved", r"Short published"], 3600, cancel, user_done)
        return _reviewed(r, url)
    try:
        label = (done.inner_text() or "").strip().lower()
    except Exception:
        label = ""
    if vis == "PUBLIC" and label.startswith("save"):
        raise RuntimeError("YouTube's button says Save, not Publish - Public didn't take, so it wasn't published "
                           "(it would only have been kept as a draft).")
    status("Publishing…")
    _final_click(meta, done)
    ok = _confirm(page, [r"Video published", r"Short published"] + ([r"Video saved"] if vis != "PUBLIC" else []),
                  180, cancel, again=done, extra=(r"^Publish( anyway)?$",))
    return PostResult(ok, url, "Published" if ok else "YouTube didn't say it was published - check the window")


# ------------------------------------------------------------------ TikTok
def _tiktok(page, video, meta, review, status, cancel, user_done):
    status("Opening TikTok Studio…")
    page.goto("https://www.tiktok.com/tiktokstudio/upload?from=webapp", wait_until="domcontentloaded")
    page.wait_for_timeout(3000)
    if "/login" in page.url:
        raise NotSignedIn("This TikTok account isn't signed in.")
    fi = page.locator("input[type=file]").first
    fi.wait_for(state="attached", timeout=60000)
    status("Uploading the video…")
    fi.set_input_files(str(video))
    ed = _first_visible(page, ["div.public-DraftEditor-content[contenteditable='true']",
                               "[data-e2e='caption_container'] [contenteditable='true']",
                               "div[contenteditable='true']"], 180, cancel)
    if not ed:
        raise RuntimeError("TikTok's caption box didn't appear.")
    cap = meta["caption"][:2200]
    ed.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    for part in re.split(r"(\s+)", cap):
        if not part:
            continue
        if "\n" in part:                 # a new line typed as text is dropped, which glues two words together
            page.keyboard.insert_text(" ")       # (ends a hashtag first, so no suggestion is picked)
            for _ in range(part.count("\n")):
                page.keyboard.press("Shift+Enter")
            continue
        page.keyboard.insert_text(part)
        if part.startswith("#"):
            page.wait_for_timeout(700)   # let the hashtag suggestion appear, then carry on typing
    page.keyboard.press("End")
    post = _first_visible(page, ["button[data-e2e='post_video_button']",
                                 lambda p: p.get_by_role("button", name=re.compile("^Post$", re.I))], 60, cancel)
    if not post:
        raise RuntimeError("Couldn't find TikTok's Post button.")
    _must_finish(page, post, 1800, cancel, status, "TikTok upload")
    meta.get("_arm", lambda: None)()
    if review:
        status("Everything's filled in — check the TikTok window and click Post there.")
        post.scroll_into_view_if_needed()
        r = _wait_for_text(page, [r"Your video (has been|is being) (uploaded|posted)", r"Manage your posts",
                                  r"Video published"], 3600, cancel, user_done)
        return _reviewed(r)
    status("Posting…")
    _final_click(meta, post)
    # TikTok can ask again ("Post now?", "Continue to post?") - if nobody answers and the window closes,
    # it keeps the video as a draft. So answer it, and only call it posted once TikTok says so.
    ok = _confirm(page, [r"Your video (has been|is being) (uploaded|posted)", r"Manage your posts", r"Video published",
                         r"Your video is (now )?(live|public)"], 240, cancel, again=post,
                  extra=(r"^Post now$", r"^Post anyway$", r"^Continue( to post)?$", r"^Confirm$"),
                  left=lambda pg: "/tiktokstudio/content" in pg.url)
    return PostResult(ok, "", "Posted" if ok else "TikTok didn't say it was posted - check the window")


# ------------------------------------------------------------------ Instagram
def _instagram(page, video, meta, review, status, cancel, user_done):
    status("Opening Instagram…")
    page.goto("https://www.instagram.com/", wait_until="domcontentloaded")
    page.wait_for_timeout(3000)
    if page.locator("input[name='username']").count() or "/accounts/login" in page.url:
        raise NotSignedIn("This Instagram account isn't signed in.")
    for txt in ("Not now", "Not Now"):
        b = page.get_by_role("button", name=txt)
        if b.count() and b.first.is_visible():
            b.first.click()
    create = _first_visible(page, ["svg[aria-label='New post']", "svg[aria-label='Create']",
                                   lambda p: p.get_by_role("link", name=re.compile("^(Create|New post)$", re.I))],
                            30, cancel)
    if not create:
        raise RuntimeError("Couldn't find Instagram's Create button.")
    create.click()
    page.wait_for_timeout(1200)
    sub = _first_visible(page, [lambda p: p.get_by_role("link", name=re.compile("^Post$", re.I)),
                                lambda p: p.get_by_role("button", name=re.compile("^Post$", re.I)),
                                "svg[aria-label='Post']"], 4, cancel)
    if sub:
        sub.click()
        page.wait_for_timeout(1000)
    fi = page.locator("input[type=file]").first
    fi.wait_for(state="attached", timeout=30000)
    status("Uploading the video…")
    fi.set_input_files(str(video))
    ok = _first_visible(page, [lambda p: p.get_by_role("button", name=re.compile("^OK$", re.I))], 6, cancel)
    if ok:
        ok.click()
    crop = _first_visible(page, ["svg[aria-label='Select crop']", "svg[aria-label='Select Crop']"], 30, cancel)
    if crop:
        crop.click()
        orig = _first_visible(page, [lambda p: p.get_by_text("Original", exact=True)], 5, cancel)
        if orig:
            orig.click()
    for _ in range(2):
        nxt = _first_visible(page, [lambda p: p.get_by_role("button", name=re.compile("^Next$", re.I)),
                                    lambda p: p.locator("div[role='button']", has_text=re.compile("^Next$"))],
                             60, cancel)
        if not nxt:
            raise RuntimeError("Instagram's Next button didn't appear.")
        nxt.click()
        page.wait_for_timeout(1500)
    cap = _first_visible(page, ["div[aria-label='Write a caption...'][contenteditable='true']",
                                "div[role='textbox'][contenteditable='true']"], 30, cancel)
    if cap:
        _type_into(page, cap, meta["caption"][:2200], clear=False)
    if meta.get("trial"):
        status("Turning on 'Trial' (shown to non-followers first)…")
        tog = _first_visible(page, [lambda p: p.get_by_role("switch", name=re.compile("trial", re.I)),
                                    lambda p: p.get_by_role("checkbox", name=re.compile("trial", re.I)),
                                    lambda p: p.locator("div", has_text=re.compile(r"^\s*Trial", re.I))
                                    .locator("input[type='checkbox'], [role='switch']")], 15, cancel)
        if not tog:
            raise RuntimeError("Instagram didn't offer the 'Trial' option for this account on the website. "
                               "Trial Reels need a professional (creator/business) account, and Instagram may "
                               "only show the option in its app. Nothing was shared.")
        try:
            on = tog.get_attribute("aria-checked") == "true" or tog.is_checked()
        except Exception:
            on = False
        if not on:
            tog.click()
    share = _first_visible(page, [lambda p: p.get_by_role("button", name=re.compile("^Share$", re.I)),
                                  lambda p: p.locator("div[role='button']", has_text=re.compile("^Share$"))],
                           30, cancel)
    if not share:
        raise RuntimeError("Couldn't find Instagram's Share button.")
    meta.get("_arm", lambda: None)()
    if review:
        status("Everything's filled in — check the Instagram window and click Share there.")
        r = _wait_for_text(page, [r"(reel|post) has been shared", r"Reel shared", r"Your reel has been shared"],
                           3600, cancel, user_done)
        return _reviewed(r)
    status("Sharing…")
    _final_click(meta, share)
    r = _wait_for_text(page, [r"(reel|post) has been shared", r"Reel shared"], 900, cancel)
    ok = r == "text"           # "closed": the window went before Instagram said so
    return PostResult(ok, "", "Shared" if ok else "Instagram didn't say it was shared - check the window")


# ------------------------------------------------------------------ Facebook
def _facebook(page, video, meta, review, status, cancel, user_done):
    status("Opening Facebook Reels…")
    page.goto("https://www.facebook.com/reels/create/", wait_until="domcontentloaded")
    page.wait_for_timeout(3500)
    if "/login" in page.url or page.locator("input[name='email']").count():
        raise NotSignedIn("This Facebook account isn't signed in.")
    fi = page.locator("input[type=file]").first
    fi.wait_for(state="attached", timeout=60000)
    status("Uploading the video…")
    fi.set_input_files(str(video))
    for _ in range(2):
        nxt = _first_visible(page, [lambda p: p.get_by_role("button", name=re.compile("^Next$", re.I))], 120, cancel)
        if not nxt:
            break
        _must_finish(page, nxt, 600, cancel, status, "Facebook upload")
        nxt.click()
        page.wait_for_timeout(2000)
    box = _first_visible(page, ["div[role='textbox'][contenteditable='true']"], 30, cancel)
    if box:
        _type_into(page, box, meta["caption"][:2200], clear=False)
    pub = _first_visible(page, [lambda p: p.get_by_role("button", name=re.compile("^(Publish|Share|Post)$", re.I))],
                         60, cancel)
    if not pub:
        raise RuntimeError("Couldn't find Facebook's Publish button.")
    _must_finish(page, pub, 1200, cancel, status, "Facebook upload")
    meta.get("_arm", lambda: None)()
    if review:
        status("Everything's filled in — check the Facebook window and click Publish there.")
        r = _wait_for_text(page, [r"reel (is|has been) (published|shared|posted)", r"Your reel is live"], 3600,
                           cancel, user_done)
        return _reviewed(r)
    status("Publishing…")
    at = page.url
    _final_click(meta, pub)
    ok = _confirm(page, [r"reel (is|has been) (published|shared|posted)", r"Your reel is live", r"Reel published"],
                  300, cancel, again=pub, extra=(r"^Publish now$", r"^Publish anyway$", r"^Continue$"),
                  left=lambda pg: "/reels/create" in at and "/reels/create" not in pg.url)
    return PostResult(ok, "", "Published" if ok else "Facebook didn't say it was published - check the window")


POSTERS = {"youtube": _youtube, "tiktok": _tiktok, "instagram": _instagram, "facebook": _facebook}


def build_meta(proj, settings, platform):
    title = (proj.get("title") or proj.get("name") or "").strip()
    text = (proj.get("caption_text") or settings.get("default_caption") or "").strip()
    tags = (proj.get("hashtags") if proj.get("hashtags") is not None else settings.get("default_hashtags") or "").strip()
    if platform == "youtube":
        if tags and "#shorts" not in tags.lower():
            tags += " #shorts"
        return {"title": title or "Gaming clip", "description": "\n\n".join(x for x in (text, tags) if x),
                "visibility": settings.get("yt_visibility", "public"), "caption": ""}
    cap = " ".join(x for x in (title if not text else text, tags) if x)
    return {"title": title, "caption": cap, "description": ""}


def post(account, video, meta, settings, review=True, status=None, cancel=None, user_done=None):
    """Post one video to one account. Runs entirely in the calling thread."""
    from playwright.sync_api import sync_playwright
    status = status or (lambda m: None)
    platform = account["platform"]
    sess = BrowserSession(account, settings.get("browser", "auto"))
    port = sess.start(PLATFORMS[platform]["home"])
    page = None
    with sync_playwright() as p:
        br = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        ctx = br.contexts[0] if br.contexts else br.new_context()
        page = ctx.new_page()
        page.set_default_timeout(30000)
        catcher = Catcher(page, platform)
        state = {"clicked": False}
        meta = dict(meta, _arm=catcher.arm, _state=state)
        try:
            res = POSTERS[platform](page, Path(video), meta, review, status, cancel, user_done or threading.Event())
            if res.ok and not res.url:
                status("Getting the new post's link…")
                res.url = catcher.url()
            log.info("Posted %s to %s (%s): %s", video, platform, account["label"], res.message)
            return res
        except NotSignedIn:
            raise
        except Cancelled:
            if state["clicked"]:          # stopped after the last click: it may well be up
                return PostResult(False, "", "Stopped after it was sent - check whether it's up")
            raise
        except Exception as e:
            if state["clicked"]:          # sent, then something went wrong: posting it again could post it twice
                log.exception("Posting to %s: not sure it went up", platform)
                return PostResult(False, "", f"It was sent, but then: {str(e)[:150]} - check whether it's up")
            shot = _shot(page, platform)
            log.exception("Posting to %s failed", platform)
            raise RuntimeError(f"{e}\n\nThe browser window is left open so you can finish by hand."
                               + (f"\nScreenshot: {shot}" if shot else ""))
