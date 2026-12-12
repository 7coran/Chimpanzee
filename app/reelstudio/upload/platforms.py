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


# ------------------------------------------------------------------ YouTube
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
    url = ""
    link = _first_visible(page, ["span.video-url-fadeable a", "a.ytcp-video-info"], 30, cancel)
    if link:
        url = link.get_attribute("href") or ""
    done = _first_visible(page, ["#done-button", lambda p: p.get_by_role("button", name=re.compile("^(Publish|Save)$", re.I))],
                          20, cancel)
    if not done:
        raise RuntimeError("Couldn't find YouTube's Publish button.")
    _wait_enabled(page, done, 1800, cancel, status, "YouTube upload")
    if review:
        status("Everything's filled in — check the YouTube window and click Publish there.")
        done.scroll_into_view_if_needed()
        r = _wait_for_text(page, [r"Video published", r"Video saved", r"Short published"], 3600, cancel, user_done)
        return PostResult(r in ("text", "user"), url, "Posted" if r else "Not confirmed")
    status("Publishing…")
    done.click()
    r = _wait_for_text(page, [r"Video published", r"Video saved", r"Short published", r"Processing will begin"],
                       180, cancel)
    return PostResult(True, url, "Published" if r else "Publish clicked")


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
        page.keyboard.insert_text(part)
        if part.startswith("#"):
            page.wait_for_timeout(700)   # let the hashtag suggestion appear, then carry on typing
    page.keyboard.press("End")
    post = _first_visible(page, ["button[data-e2e='post_video_button']",
                                 lambda p: p.get_by_role("button", name=re.compile("^Post$", re.I))], 60, cancel)
    if not post:
        raise RuntimeError("Couldn't find TikTok's Post button.")
    _wait_enabled(page, post, 1800, cancel, status, "TikTok upload")
    if review:
        status("Everything's filled in — check the TikTok window and click Post there.")
        post.scroll_into_view_if_needed()
        r = _wait_for_text(page, [r"Your video (has been|is being) (uploaded|posted)", r"Manage your posts",
                                  r"Video published"], 3600, cancel, user_done)
        return PostResult(r in ("text", "user"), "", "Posted" if r else "Not confirmed")
    status("Posting…")
    post.click()
    page.wait_for_timeout(2500)
    now = _first_visible(page, [lambda p: p.get_by_role("button", name=re.compile("Post now", re.I))], 4, cancel)
    if now:
        now.click()
    r = _wait_for_text(page, [r"Your video (has been|is being) (uploaded|posted)", r"Manage your posts",
                              r"Video published"], 240, cancel)
    return PostResult(True, "", "Posted" if r else "Post clicked")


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
    if review:
        status("Everything's filled in — check the Instagram window and click Share there.")
        r = _wait_for_text(page, [r"(reel|post) has been shared", r"Reel shared", r"Your reel has been shared"],
                           3600, cancel, user_done)
        return PostResult(r in ("text", "user"), "", "Posted" if r else "Not confirmed")
    status("Sharing…")
    share.click()
    r = _wait_for_text(page, [r"(reel|post) has been shared", r"Reel shared"], 900, cancel)
    if not r:
        raise RuntimeError("Instagram didn't confirm the reel was shared.")
    return PostResult(True, "", "Shared")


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
        _wait_enabled(page, nxt, 600, cancel, status, "Facebook upload")
        nxt.click()
        page.wait_for_timeout(2000)
    box = _first_visible(page, ["div[role='textbox'][contenteditable='true']"], 30, cancel)
    if box:
        _type_into(page, box, meta["caption"][:2200], clear=False)
    pub = _first_visible(page, [lambda p: p.get_by_role("button", name=re.compile("^(Publish|Share|Post)$", re.I))],
                         60, cancel)
    if not pub:
        raise RuntimeError("Couldn't find Facebook's Publish button.")
    _wait_enabled(page, pub, 1200, cancel, status, "Facebook upload")
    if review:
        status("Everything's filled in — check the Facebook window and click Publish there.")
        r = _wait_for_text(page, [r"reel (is|has been) (published|shared|posted)", r"Your reel is live"], 3600,
                           cancel, user_done)
        return PostResult(r in ("text", "user"), "", "Posted" if r else "Not confirmed")
    status("Publishing…")
    pub.click()
    r = _wait_for_text(page, [r"reel (is|has been) (published|shared|posted)", r"Your reel is live",
                              r"Reel published"], 300, cancel)
    return PostResult(True, "", "Published" if r else "Publish clicked")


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
        try:
            res = POSTERS[platform](page, Path(video), meta, review, status, cancel, user_done or threading.Event())
            log.info("Posted %s to %s (%s): %s", video, platform, account["label"], res.message)
            return res
        except (NotSignedIn, Cancelled):
            raise
        except Exception as e:
            shot = _shot(page, platform)
            log.exception("Posting to %s failed", platform)
            raise RuntimeError(f"{e}\n\nThe browser window is left open so you can finish by hand."
                               + (f"\nScreenshot: {shot}" if shot else ""))
