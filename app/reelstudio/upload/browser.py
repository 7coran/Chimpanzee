"""Per-account browser profiles.

Each account gets its own Edge/Chrome profile folder. The browser is started as a
normal program (so Google/TikTok/Instagram/Facebook see an ordinary browser and
you sign in the usual way), with a local debugging port that Chimpanzee connects
to with Playwright to fill in the upload pages."""
import contextlib
import os
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from .. import paths
from ..util import Cancelled, load_json, log, save_json

PLATFORMS = {
    "youtube": {"name": "YouTube Shorts", "login": "https://accounts.google.com/ServiceLogin?service=youtube"
                "&continue=https%3A%2F%2Fwww.youtube.com%2F",
                "home": "https://studio.youtube.com/", "cookie_url": "https://www.youtube.com",
                "cookies": ["SAPISID", "__Secure-3PAPISID", "LOGIN_INFO"]},
    "tiktok": {"name": "TikTok", "login": "https://www.tiktok.com/login", "home": "https://www.tiktok.com/tiktokstudio",
               "cookie_url": "https://www.tiktok.com", "cookies": ["sessionid", "sessionid_ss"]},
    "instagram": {"name": "Instagram Reels", "login": "https://www.instagram.com/accounts/login/",
                  "home": "https://www.instagram.com/", "cookie_url": "https://www.instagram.com",
                  "cookies": ["sessionid"]},
    "facebook": {"name": "Facebook Reels", "login": "https://www.facebook.com/login",
                 "home": "https://www.facebook.com/", "cookie_url": "https://www.facebook.com",
                 "cookies": ["c_user"]},
}


# ------------------------------------------------------------------ accounts list
def load_accounts():
    data = load_json(paths.ACCOUNTS_FILE, [])
    return [a for a in data if isinstance(a, dict) and a.get("id") and a.get("platform") in PLATFORMS]


def save_accounts(accounts):
    save_json(paths.ACCOUNTS_FILE, accounts)


def new_account(platform, label):
    return {"id": uuid.uuid4().hex[:10], "platform": platform, "label": label.strip() or PLATFORMS[platform]["name"],
            "created": time.time(), "signed_in": False, "last_check": 0, "last_post": ""}


def profile_dir(account):
    return paths.PROFILES_DIR / account["id"]


def delete_profile(account):
    shutil.rmtree(profile_dir(account), ignore_errors=True)


# ------------------------------------------------------------------ browser
def find_browser(pref="auto"):
    if pref and pref not in ("auto", "edge", "chrome") and Path(pref).exists():
        return pref
    cands = []
    if paths.IS_WINDOWS:
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        local = os.environ.get("LOCALAPPDATA", "")
        edge = [rf"{pf86}\Microsoft\Edge\Application\msedge.exe", rf"{pf}\Microsoft\Edge\Application\msedge.exe"]
        chrome = [rf"{pf}\Google\Chrome\Application\chrome.exe", rf"{pf86}\Google\Chrome\Application\chrome.exe",
                  rf"{local}\Google\Chrome\Application\chrome.exe"]
        cands = (chrome + edge) if pref == "chrome" else (edge + chrome)
    else:
        for name in (["google-chrome", "chromium", "chromium-browser", "microsoft-edge"]):
            w = shutil.which(name)
            if w:
                cands.append(w)
    for c in cands:
        if c and Path(c).exists():
            return c
    return None


def _free_port():
    import socket
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


def _devtools_up(port):
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=0.5) as r:
            return r.status == 200
    except Exception:
        return False


def profile_running(d):
    """Whether a browser is open on this account's profile (any window, however it was opened)."""
    d = Path(d)
    if os.name == "nt":
        lf = d / "lockfile"              # held open by the running browser; deletable only when it's closed
        if not lf.exists():
            return False
        try:
            lf.unlink()
            return False
        except OSError:
            return True
    return (d / "SingletonLock").is_symlink() or (d / "SingletonLock").exists()


class BrowserBusy(RuntimeError):
    pass


# One thing at a time per account's browser: posting, reading its numbers and checking its sign-in share one browser
# window, and whoever closed it first pulled it out from under the others. Posting goes first: `wanted` tells a stats
# check to stop after the post it's on.
_turns = {}            # account id -> Lock
_waiting = {}          # account id -> how many posts are waiting for it
_turns_lock = threading.Lock()


@contextlib.contextmanager
def hold(account, timeout=None, cancel=None, posting=False, on_wait=None):
    """This account's browser, to yourself. timeout: seconds to wait (None = as long as it takes)."""
    aid = account["id"]
    with _turns_lock:
        lock = _turns.setdefault(aid, threading.Lock())
        if posting:
            _waiting[aid] = _waiting.get(aid, 0) + 1
    got = False
    try:
        end = None if timeout is None else time.time() + timeout
        got = lock.acquire(blocking=False)
        while not got:
            if on_wait:
                on_wait()
                on_wait = None
            if cancel and cancel.cancelled:
                raise Cancelled()
            if end is not None and time.time() >= end:
                raise BrowserBusy(f"{account.get('label') or 'This account'}'s browser is being used by something else")
            got = lock.acquire(timeout=0.3)
    finally:
        if posting:
            with _turns_lock:
                _waiting[aid] -= 1
    try:
        yield
    finally:
        lock.release()


def wanted(account_id):
    """A post is waiting for this account's browser."""
    return _waiting.get(account_id, 0) > 0


def in_use(account_id):
    lock = _turns.get(account_id)
    return bool(lock and lock.locked())


class BrowserSession:
    """A running browser for one account, reachable over the DevTools port."""
    _running = {}  # account id -> (Popen, port)

    def __init__(self, account, browser_pref="auto"):
        self.account = account
        self.pref = browser_pref

    @property
    def dir(self):
        return profile_dir(self.account)

    def _port_file(self):
        return self.dir / "DevToolsActivePort"

    def running_port(self):
        entry = self._running.get(self.account["id"])
        if entry and entry[0].poll() is None:
            return entry[1]
        return None

    def start(self, url, minimized=False):
        port = self.running_port()
        if port:
            return port
        exe = find_browser(self.pref)
        if not exe:
            raise RuntimeError("Couldn't find Microsoft Edge or Google Chrome. Install one, or set the browser "
                               "path in Settings.")
        self.dir.mkdir(parents=True, exist_ok=True)
        if profile_running(self.dir):
            raise RuntimeError("This account's browser window is already open. Close it, then try again.")
        self._port_file().unlink(missing_ok=True)
        want = _free_port()
        args = [exe, f"--user-data-dir={self.dir}", f"--remote-debugging-port={want}",
                "--no-first-run", "--no-default-browser-check",
                "--hide-crash-restore-bubble", "--disable-features=Translate,msEdgeSidebarV2",
                "--window-size=1280,900"]
        if minimized:
            args.append("--start-minimized")
        args.append(url)
        log.info("Starting browser for %s: %s", self.account["label"], exe)
        from ..util import BREAKAWAY
        flags = BREAKAWAY if os.name == "nt" else 0
        try:   # the posting browser stays open if Chimpanzee closes
            proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
        except OSError:
            proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port = None
        t0 = time.time()
        while time.time() - t0 < 30:          # a brand-new profile can take a while the first time
            time.sleep(0.2)
            try:
                txt = self._port_file().read_text().splitlines()
                if txt:
                    port = int(txt[0])
                    break
            except (OSError, ValueError):
                pass
            if _devtools_up(want):
                port = want
                break
            if proc.poll() is not None and time.time() - t0 > 3 and not profile_running(self.dir):
                break
        if not port:
            log.warning("browser for %s: no DevTools port after %.0f s (exit code %s)", self.account["label"],
                        time.time() - t0, proc.poll())
            try:
                proc.kill()
            except Exception:
                pass
            raise RuntimeError("The browser didn't start properly. Close any browser window Chimpanzee opened "
                               "for this account and try again.")
        self._running[self.account["id"]] = (proc, port)
        return port

    def open_plain(self, url):
        """Open the account's browser as a normal browser - no remote control - for signing in.
        Google (and some others) refuse to sign in a browser that can be remote-controlled."""
        exe = find_browser(self.pref)
        if not exe:
            raise RuntimeError("Couldn't find Microsoft Edge or Google Chrome. Install one, or set the browser "
                               "path in Settings.")
        self.dir.mkdir(parents=True, exist_ok=True)
        args = [exe, f"--user-data-dir={self.dir}", "--no-first-run", "--no-default-browser-check",
                "--hide-crash-restore-bubble", "--window-size=1280,900", url]
        log.info("Opening %s's browser to sign in: %s", self.account["label"], exe)
        from ..util import BREAKAWAY
        try:
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=BREAKAWAY if os.name == "nt" else 0)
        except OSError:
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def profile_open(self):
        return profile_running(self.dir)

    def is_open(self):
        return self.running_port() is not None

    def close(self):
        entry = self._running.pop(self.account["id"], None)
        if not entry:
            return
        proc, port = entry
        try:
            import json
            import urllib.request
            # ask the browser to close cleanly so the sign-in cookies are saved
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=3) as r:
                ws = json.loads(r.read())["webSocketDebuggerUrl"]
            _cdp_call(ws, "Browser.close")
            proc.wait(timeout=8)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass


def _cdp_call(ws_url, method):
    """Minimal one-shot DevTools call over a websocket (no extra packages)."""
    import base64
    import json
    import os as _os
    import socket
    import urllib.parse
    u = urllib.parse.urlparse(ws_url)
    s = socket.create_connection((u.hostname, u.port), timeout=5)
    key = base64.b64encode(_os.urandom(16)).decode()
    s.send((f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    s.recv(4096)
    payload = json.dumps({"id": 1, "method": method}).encode()
    mask = _os.urandom(4)
    frame = bytearray([0x81, 0x80 | len(payload)]) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    s.send(frame)
    try:
        s.recv(4096)
    except Exception:
        pass
    s.close()


def check_signed_in(account, browser_pref="auto"):
    """Open the account's browser in the background briefly and look for the
    platform's session cookie."""
    with hold(account, timeout=90):
        return _check_signed_in(account, browser_pref)


def _check_signed_in(account, browser_pref):
    from playwright.sync_api import sync_playwright
    sess = BrowserSession(account, browser_pref)
    was_open = sess.is_open()
    info = PLATFORMS[account["platform"]]
    port = sess.start(info["home"], minimized=not was_open)
    try:
        with sync_playwright() as p:
            br = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            ctx = br.contexts[0]
            cookies = ctx.cookies([info["cookie_url"]])
            names = {c["name"] for c in cookies}
            ok = any(n in names for n in info["cookies"])
    finally:
        if not was_open:
            sess.close()
    return ok


def cookies_signed_in(port, platform):
    from playwright.sync_api import sync_playwright
    info = PLATFORMS[platform]
    with sync_playwright() as p:
        br = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        names = {c["name"] for c in br.contexts[0].cookies([info["cookie_url"]])}
    return any(n in names for n in info["cookies"])
