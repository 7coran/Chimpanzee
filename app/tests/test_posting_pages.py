"""Posting, in a real browser, on stand-ins for the four sites' upload pages (they behave like the real ones as far
as the app can tell: slow uploads, "Post now?" boxes, a first click that does nothing, drafts...). Nothing goes online.
Run: python -m pytest app/tests   (skipped where there's no Chrome or Edge)"""
import json
import os
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

api = pytest.importorskip("playwright.sync_api")
from reelstudio.upload import browser as ub, platforms as up  # noqa: E402
from reelstudio.util import Cancelled  # noqa: E402

FAST = 20            # waits are this much shorter, and the clock runs this much faster


def _launch(p):
    for kw in ({"executable_path": "/opt/pw-browsers/chromium"} if os.path.exists("/opt/pw-browsers/chromium") else {},
               {"channel": "chrome"}, {"channel": "msedge"}):
        try:
            return p.chromium.launch(args=["--no-sandbox", "--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"], **kw)
        except Exception:
            pass
    return None


@pytest.fixture(scope="module", autouse=True)
def _have_browser():
    with api.sync_playwright() as p:
        b = _launch(p)
        if not b:
            pytest.skip("no Chrome or Edge")
        b.close()


BASE = """<!doctype html><meta charset=utf-8><style>div[contenteditable],[role=radio],[role=button]{display:block;
min-height:20px;border:1px solid #999}[hidden]{display:none!important}</style><body><script>
const O = %s;
const $ = s => document.querySelector(s), show = s => { $(s).hidden = false };
const send = (path, d) => fetch(path, {method: 'POST', body: JSON.stringify(d)}).then(r => r.text());
const pick = f => { const i = $('input[type=file]'); i.addEventListener('change', () => f(i.files[0].name)) };
let file = '';
</script>"""

YOUTUBE = BASE + """
<input type=file style="display:none">
<div id=form hidden>
 <div id=title-textarea><div id=textbox contenteditable>the file's name</div></div>
 <div id=description-textarea><div id=textbox contenteditable></div></div>
 <tp-yt-paper-radio-button name=VIDEO_MADE_FOR_KIDS_NOT_MFK role=radio aria-checked=false>No, not for kids</tp-yt-paper-radio-button>
 <button id=next-button>Next</button><span id=step>0</span>
 <div id=vis hidden></div>
 <span class=video-url-fadeable><a href="https://youtube.com/shorts/NEWvideo_01">link</a></span>
 <ytcp-video-upload-progress id=prog>Uploading 10%% ... 1 minute left</ytcp-video-upload-progress>
 <button id=done-button aria-disabled=true>Save</button>
</div><p id=said></p>
<script>
let kids = false, vis = '', clicks = 0, uploaded = false;
pick(n => { file = n; setTimeout(() => show('#form'), 60); setTimeout(() => { uploaded = true; $('#prog').textContent = 'Checks complete' }, O.upload_ms || 150) });
$('[name=VIDEO_MADE_FOR_KIDS_NOT_MFK]').onclick = e => { kids = true; e.target.setAttribute('aria-checked', 'true') };
$('#next-button').onclick = () => { const s = $('#step'); s.textContent = +s.textContent + 1; if (+s.textContent == 3) { show('#vis'); $('#next-button').hidden = true; $('#done-button').setAttribute('aria-disabled', 'false') } };
let tries = 0;
for (const v of ['PRIVATE', 'UNLISTED', 'PUBLIC']) {
  const r = document.createElement('tp-yt-paper-radio-button'); r.setAttribute('name', v); r.setAttribute('role', 'radio');
  r.setAttribute('aria-checked', 'false'); r.textContent = v;
  r.onclick = () => { if (tries++ < (O.radio_misses || 0)) return; vis = v;
    document.querySelectorAll('#vis [role=radio]').forEach(x => x.setAttribute('aria-checked', x == r));
    $('#done-button').textContent = v == 'PUBLIC' && !O.always_save ? 'Publish' : 'Save' };
  $('#vis').append(r) }
$('#done-button').onclick = () => { if (clicks++ < (O.dead_clicks || 0)) return;
  $('#done-button').hidden = true;
  const box = document.querySelectorAll('#textbox');
  send('/youtubei/v1/upload/create_video', {title: box[0].innerText, text: box[1].innerText, vis: vis || 'DRAFT', kids, file, uploaded})
   .then(() => { if (!O.silent) $('#said').textContent = vis == 'PUBLIC' ? 'Video published' : 'Video saved' }) };
</script>"""

TIKTOK = BASE + """
<input type=file style="display:none"><a href="https://www.tiktok.com/@me.tests">me</a>
<div id=form hidden>
<div class="public-DraftEditor-content" contenteditable=true>clip-file-name</div>
<button data-e2e=post_video_button aria-disabled=true>Post</button></div>
<div id=ask hidden><p>Continue to post?</p><button id=now>Post now</button></div><p id=said></p>
<script>
pick(n => { file = n; show('#form'); setTimeout(() => $('[data-e2e=post_video_button]').setAttribute('aria-disabled', 'false'), O.upload_ms || 150) });
const go = () => { $('#ask').hidden = true; $('#form').hidden = true;
  send('/tiktok/web/project/post/v1/', {caption: $('[contenteditable]').innerText, file, early: !!window.early}).then(() => {
    if (O.silent) return; if (O.moves_on) location = '/tiktokstudio/content'; else $('#said').textContent = 'Your video has been uploaded' }) };
$('[data-e2e=post_video_button]').onclick = e => { if (e.target.getAttribute('aria-disabled') == 'true') window.early = true; O.asks ? show('#ask') : go() };
$('#now').onclick = go;
</script>"""

INSTAGRAM = BASE + """
<div id=nn role=button>Not now</div>
<a href="#" id=make><svg aria-label="New post" width=20 height=20><rect width=20 height=20 /></svg></a>
<a href="#" id=sub hidden>Post</a><input type=file style="display:none">
<div id=reels hidden><p>Video posts are now shared as reels</p><button id=ok>OK</button></div>
<div id=crop hidden><svg aria-label="Select crop" width=20 height=20><rect width=20 height=20 /></svg><span id=orig hidden>Original</span></div>
<div id=next role=button hidden>Next</div>
<div id=last hidden><div aria-label="Write a caption..." role=textbox contenteditable=true></div>
<label id=tr hidden>Trial <input type=checkbox role=switch id=trial aria-label=Trial></label>
<div id=share role=button>Share</div></div><p id=said></p>
<script>
let crop = 'square', step = 0;
$('#nn').onclick = () => $('#nn').hidden = true;
$('#make').onclick = () => show('#sub'); $('#sub').onclick = () => $('#sub').hidden = true;
pick(n => { file = n; show('#reels') }); $('#ok').onclick = () => { $('#reels').hidden = true; show('#crop'); show('#next') };
$('#crop svg').addEventListener('click', () => show('#orig')); $('#orig').onclick = () => { crop = 'original'; $('#orig').hidden = true };
$('#next').onclick = () => { if (++step == 2) { $('#next').hidden = true; show('#last'); if (O.trial) show('#tr') } };
$('#share').onclick = () => { $('#share').hidden = true; send('/api/v1/media/configure_to_clips/', {caption: $('[contenteditable]').innerText, crop, file, trial: $('#trial').checked})
  .then(() => { if (!O.silent) $('#said').textContent = 'Your reel has been shared.' }) };
</script>"""

FACEBOOK = BASE + """
<input type=file style="display:none"><div role=button id=next aria-disabled=true>Next</div>
<div id=last hidden><div role=textbox contenteditable=true></div><div role=button id=pub>Publish</div></div><p id=said></p>
<script>
let step = 0;
pick(n => { file = n; setTimeout(() => $('#next').setAttribute('aria-disabled', 'false'), O.upload_ms || 150) });
$('#next').onclick = () => { if (++step == 2) { $('#next').hidden = true; show('#last') } };
$('#pub').onclick = () => { $('#pub').hidden = true; send('/api/graphql/', {caption: $('[contenteditable]').innerText, file})
  .then(() => { if (O.moves_on) location = '/me/reels'; else if (!O.silent) $('#said').textContent = 'Your reel is live' }) };
</script>"""

PAGES = {"youtube": YOUTUBE, "tiktok": TIKTOK, "instagram": INSTAGRAM, "facebook": FACEBOOK}
ANSWERS = {"youtube": '{"videoId":"NEWvideo_01"}', "tiktok": '{"item_id":"7461234567890123456"}',
           "instagram": '{"media":{"code":"DTnewReel_1"},"status":"ok"}', "facebook": '{"data":{"video_id":"998877665544"}}'}
LOGIN = {"youtube": "https://accounts.google.com/signin", "tiktok": "https://www.tiktok.com/login",
         "instagram": "https://www.instagram.com/accounts/login/", "facebook": "https://www.facebook.com/login/"}


@pytest.fixture
def site(monkeypatch, tmp_path):
    """site("youtube", options...) sets the stand-in up; site.post(meta) posts a video to it; site.got = what arrived."""
    S = SimpleNamespace(got=[], opts={}, signed_out=False)
    real = api.sync_playwright

    def handle(route, req):
        pl = S.platform
        if req.method == "POST":
            S.got.append(json.loads(req.post_data))
            return route.fulfill(status=200, content_type="application/json", body=ANSWERS[pl])
        if req.resource_type != "document":
            return route.fulfill(status=204)
        if S.signed_out:
            if req.url == LOGIN[pl]:
                return route.fulfill(content_type="text/html", body="<input name=x>Sign in")
            return route.fulfill(content_type="text/html", body=f"<script>location={json.dumps(LOGIN[pl])}</script>")
        if req.url.endswith(("/tiktokstudio/content", "/me/reels")):
            return route.fulfill(content_type="text/html", body="your posts")
        return route.fulfill(content_type="text/html", body=PAGES[pl] % json.dumps(S.opts))

    class PW:
        def __enter__(self):
            self.cm = real()
            p = self.cm.__enter__()
            self.b = _launch(p)
            self.b.new_context().route("**/*", handle)
            return SimpleNamespace(chromium=SimpleNamespace(connect_over_cdp=lambda url: self.b))

        def __exit__(self, *a):
            self.b.close()
            return self.cm.__exit__(*a)

    wait = api.Page.wait_for_timeout
    monkeypatch.setattr(api, "sync_playwright", PW)
    t0, skip = time.time(), [0]

    def quick_wait(page, ms):
        wait(page, ms / FAST)
        if S.got and S.opts.get("silent"):
            skip[0] += 20                             # nothing more is coming: get to the end of the wait
        if S.got and S.opts.get("crash") and not page.is_closed():
            page.close()
    monkeypatch.setattr(api.Page, "wait_for_timeout", quick_wait)
    monkeypatch.setattr(up, "time", SimpleNamespace(time=lambda: t0 + skip[0] + (time.time() - t0) * FAST, strftime=time.strftime))
    monkeypatch.setattr(ub.BrowserSession, "start", lambda self, url="": 1)
    video = tmp_path / "My clip.mp4"
    video.write_bytes(b"\0" * 2000)

    def setup(platform, **opts):
        S.platform, S.opts = platform, opts
        return S

    def post(meta=None, review=False, cancel=None, status=None, user_done=None):
        m = {"title": "He fell off", "caption": "He fell off\nagain #fyp #gaming", "description": "What a jump\n\n#shorts",
             "visibility": "public", **(meta or {})}
        return up.post({"id": "a1", "platform": S.platform, "label": "Main"}, video, m, {}, review=review,
                       cancel=cancel, status=status, user_done=user_done)
    S.post = post
    return setup


def tidy(s):
    return " ".join(s.split())


# ---------------------------------------------------------------- each site, start to finish
def test_youtube_goes_up_public_with_its_text(site):
    s = site("youtube")
    r = s.post()
    assert r.ok and r.url == "https://youtube.com/shorts/NEWvideo_01"
    g, = s.got
    assert g["title"].strip() == "He fell off" and tidy(g["text"]) == "What a jump #shorts"
    assert g["vis"] == "PUBLIC" and g["kids"] and g["file"] == "My clip.mp4"


def test_tiktok_goes_up(site):
    s = site("tiktok")
    r = s.post()
    assert r.ok and r.url == "https://www.tiktok.com/@me.tests/video/7461234567890123456"
    g, = s.got
    assert tidy(g["caption"]) == "He fell off again #fyp #gaming" and not g["early"]


def test_instagram_goes_up_uncropped(site):
    s = site("instagram")
    r = s.post()
    assert r.ok and r.url == "https://www.instagram.com/reel/DTnewReel_1/"
    g, = s.got
    assert g["crop"] == "original" and tidy(g["caption"]) == "He fell off again #fyp #gaming" and not g["trial"]


def test_facebook_goes_up(site):
    s = site("facebook")
    r = s.post()
    assert r.ok and r.url == "https://www.facebook.com/reel/998877665544"
    assert tidy(s.got[0]["caption"]) == "He fell off again #fyp #gaming"


# ---------------------------------------------------------------- the sites being awkward
def test_youtube_visibility_that_doesnt_take_at_first(site):
    s = site("youtube", radio_misses=2)
    assert s.post().ok and s.got[0]["vis"] == "PUBLIC"


def test_youtube_never_left_as_a_draft(site):
    s = site("youtube", radio_misses=99)
    with pytest.raises(RuntimeError, match="visibility"):
        s.post()
    assert not s.got
    s = site("youtube", always_save=True)           # says Save, not Publish: Public didn't really take
    with pytest.raises(RuntimeError, match="Save, not Publish"):
        s.post()
    assert not s.got


def test_youtube_waits_for_the_upload(site):
    s = site("youtube", upload_ms=2500)
    assert s.post().ok and s.got[0]["uploaded"]


def test_youtube_unlisted_and_private(site):
    for v in ("unlisted", "private"):
        s = site("youtube")
        s.got.clear()
        assert s.post({"visibility": v}).ok and s.got[0]["vis"] == v.upper()


def test_a_first_click_that_does_nothing_is_made_again_once(site):
    s = site("youtube", dead_clicks=1)
    assert s.post().ok and len(s.got) == 1


def test_tiktoks_post_now_box_is_answered(site):
    s = site("tiktok", asks=True)
    assert s.post().ok and len(s.got) == 1


def test_moving_on_to_your_posts_counts_as_posted(site):
    for pl in ("tiktok", "facebook"):
        s = site(pl, moves_on=True)
        s.got.clear()
        assert s.post().ok and len(s.got) == 1


def test_instagram_trial(site):
    s = site("instagram", trial=True)
    assert s.post({"trial": True}).ok and s.got[0]["trial"]
    s.got.clear()
    s = site("instagram")                            # this account isn't offered it: nothing may go up
    with pytest.raises(RuntimeError, match="Trial"):
        s.post({"trial": True})
    assert not s.got


@pytest.mark.parametrize("platform", list(PAGES))
def test_signed_out(site, platform):
    s = site(platform)
    s.signed_out = True
    with pytest.raises(up.NotSignedIn):
        s.post()


@pytest.mark.parametrize("platform", list(PAGES))
def test_a_site_that_says_nothing_is_not_called_posted(site, platform):
    s = site(platform, silent=True)
    r = s.post()
    assert not r.ok and "check the window" in r.message and len(s.got) == 1


@pytest.mark.parametrize("platform", ["youtube", "instagram"])
def test_window_gone_after_the_last_click_is_unsure_not_failed(site, platform):
    s = site(platform, crash=True, silent=True)
    r = s.post()                                     # an error here would make the app post it a second time
    assert not r.ok and len(s.got) == 1


# ---------------------------------------------------------------- stopping, and finishing it yourself
def test_stopping_before_the_last_click_posts_nothing(site):
    c = SimpleNamespace(cancelled=False)

    def status(m):
        if m.startswith("Waiting"):
            c.cancelled = True
    for pl in ("tiktok", "facebook"):
        c.cancelled = False
        s = site(pl, upload_ms=60000)
        with pytest.raises(Cancelled):
            s.post(cancel=c, status=status)
        assert not s.got


def test_stopping_after_the_last_click_says_it_may_be_up(site):
    s = site("tiktok", silent=True)

    class Stop:                                      # pressed as soon as the video has arrived
        cancelled = property(lambda self: bool(s.got))
    r = s.post(cancel=Stop())
    assert not r.ok and "check whether it's up" in r.message and len(s.got) == 1


@pytest.mark.parametrize("platform", list(PAGES))
def test_check_first_fills_it_in_and_leaves_the_button_to_you(site, platform):
    import threading
    done = threading.Event()
    s = site(platform)

    def status(m):
        if m.startswith("Everything's filled in"):
            threading.Timer(0.5, done.set).start()
    r = s.post(review=True, status=status, user_done=done)
    assert r.ok and not s.got                        # you said it's done; the app itself never pressed it


# ---------------------------------------------------------------- what's written in the boxes
def test_text_for_each_site():
    p = {"title": "T", "name": "n", "caption_text": "Words", "hashtags": "#a #b"}
    y = up.build_meta(p, {"yt_visibility": "public"}, "youtube")
    assert y["title"] == "T" and y["description"] == "Words\n\n#a #b #shorts" and y["visibility"] == "public"
    assert up.build_meta(p, {}, "tiktok")["caption"] == "Words #a #b"
    assert up.build_meta(dict(p, caption_text=""), {}, "tiktok")["caption"] == "T #a #b"
    assert up.build_meta(dict(p, hashtags="#Shorts"), {}, "youtube")["description"] == "Words\n\n#Shorts"
    assert up.build_meta({"title": "", "name": ""}, {}, "youtube")["title"] == "Gaming clip"
    assert up.build_meta(dict(p, hashtags=None), {"default_hashtags": "#d"}, "instagram")["caption"] == "Words #d"
