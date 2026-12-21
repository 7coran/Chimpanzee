"""The real window's page in a real browser: every tab opens and draws, the editor's controls reach the clip, and no
script error happens on the way. Run: python -m pytest app/tests   (skipped without Chrome/Edge or a screen for Tk)"""
import os
import subprocess
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(__file__))
api = pytest.importorskip("playwright.sync_api")
from test_app_flow import app, w  # noqa: E402,F401
from test_posting_pages import _have_browser, _launch  # noqa: E402,F401
from test_window import rich, server  # noqa: E402,F401
from reelstudio import ffmpeg_tools as ff  # noqa: E402


@pytest.fixture
def page(w, server):      # noqa: F811
    """page(steps): runs steps(browser page) in another thread while the app keeps going; fails on any script error."""
    def run(steps, size=(1400, 900)):
        out = {}

        def go():
            try:
                with api.sync_playwright() as p:
                    b = _launch(p)
                    pg = b.new_page(viewport={"width": size[0], "height": size[1]})
                    pg.set_default_timeout(15000)
                    wrong = []
                    pg.on("pageerror", lambda e: wrong.append(f"script: {e}"))
                    pg.on("response", lambda r: r.status >= 500 and wrong.append(f"{r.status} {r.url.split('?')[0]}"))
                    try:
                        pg.goto(f"http://127.0.0.1:{server.port}/?t={server.token}")
                        pg.wait_for_timeout(1500)
                        out["got"] = steps(pg)
                    finally:
                        out["wrong"] = wrong
                        b.close()
            except Exception as e:             # noqa: BLE001
                out["err"] = e
            out["done"] = True
        threading.Thread(target=go, daemon=True).start()
        w.pump(lambda: "done" in out, 170)
        if "err" in out:
            raise out["err"]
        assert not out["wrong"], out["wrong"]
        return out["got"]
    w.app.settings.set("onboarded", True)
    return run


def press(pg, name):
    ok = pg.evaluate("""n => { const b = [...document.querySelectorAll('button,a,[role=tab]')].find(b => b.offsetParent && b.innerText.trim().startsWith(n));
        if (b) b.click(); return !!b }""", name)
    pg.wait_for_timeout(700)
    return ok


def close_guide(pg):
    for n in ("Skip", "Not now", "Later", "Close"):
        if press(pg, n):
            break
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(200)


def video(w, p):          # noqa: F811
    """A real video for the clip, so the players have something to play."""
    if ff.have_ffmpeg():
        subprocess.run([ff.ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:d=8:r=20", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", p["source"]], check=True)


@pytest.mark.parametrize("size", [(1400, 900), (900, 600)])
def test_every_tab_opens(w, page, size):      # noqa: F811
    w.account("Main")
    for i in range(3):
        video(w, rich(w, f"Clip number {i}"))

    def steps(pg):
        close_guide(pg)
        assert pg.get_by_text("Clip number 0").count()
        seen = {}
        for t in ("Clips", "Editor", "Review", "Upload", "Look", "Chat TTS", "Engines", "Settings", "Home"):
            if press(pg, t):
                seen[t] = len(pg.locator("body").inner_text())
        wide = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
        return seen, wide
    seen, wide = page(steps, size)
    assert len(seen) >= 7 and all(n > 80 for n in seen.values()), seen
    assert wide <= 0, "the page is wider than the window"


def test_editing_in_the_page_reaches_the_clip(w, page):     # noqa: F811
    p = rich(w, "Edit me")
    video(w, p)
    w.app.settings.set("last_edit", p["id"])

    def steps(pg):
        close_guide(pg)
        press(pg, "Clips")
        assert press(pg, "Editor")
        pg.wait_for_timeout(1200)
        assert press(pg, "📝 Post")
        box = pg.locator("input:visible, textarea:visible").filter(visible=True)
        texts = box.evaluate_all("els => els.map(e => e.value)")
        i = texts.index("Edit me")
        box.nth(i).fill("A better title <b>&\"'")
        box.nth(i).press("Tab")
        pg.wait_for_timeout(1200)
        return pg.locator("b", has_text="&\"'").count()
    injected = page(steps)
    assert p["title"] == "A better title <b>&\"'" and not injected          # typed text stays text


def test_a_post_that_failed_can_be_sent_from_the_page(w, page):     # noqa: F811
    a = w.account("Main")
    p = rich(w, "Send me")
    p["posts"] = [{"account": a["id"], "platform": "youtube", "label": "Main", "status": "failed", "error": "hiccup"}]
    w.app.save_project(p)

    def steps(pg):
        close_guide(pg)
        pg.get_by_text("Send me").first.click()
        pg.wait_for_timeout(500)
        pg.get_by_role("button", name="Posts").first.click()
        pg.wait_for_timeout(500)
        assert "hiccup" in pg.locator("body").inner_text()
        pg.get_by_role("button", name="Try again").first.click()
        pg.wait_for_timeout(2500)
    page(steps)
    w.pump()
    assert [x["title"] for x in w.posted] == ["Send me"] and p["posts"][0]["status"] == "posted"
