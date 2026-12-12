// Chimpanzee's player: real video playback (the graphics card decodes it), smooth seeking, frame steps,
// speed, loop, volume, fullscreen, and the reel side by side with the original clip, kept in step.
const $ = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const fmt = (t) => {
  if (!isFinite(t) || t < 0) t = 0;
  const m = Math.floor(t / 60), s = t - m * 60;
  return `${m}:${s < 10 ? "0" : ""}${s.toFixed(1)}`;
};
const store = {
  get(k, d) { try { const v = localStorage.getItem("rs." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("rs." + k, JSON.stringify(v)); } catch { /* not kept */ } },
};
const FPS = 30;

export class Player {
  constructor(host, opts = {}) {
    this.opts = opts;
    this.item = null;
    this.mode = store.get("mode", "reel");
    const root = this.root = $("div", "player");
    const head = $("div", "head");
    this.titleEl = $("span", "t");
    this.subEl = $("span", "s");
    this.badgeEl = $("span", "pbadge hidden");
    this.modeSeg = $("div", "seg views");
    for (const [k, label, tip] of [["reel", "Reel", "The finished reel"], ["orig", "Original", "The clip as it came"],
                                   ["both", "Side by side", "Both, playing together"]]) {
      const b = $("button", "", label); b.title = tip; b.dataset.k = k;
      b.onclick = () => this.setMode(k);
      this.modeSeg.append(b);
    }
    head.append(this.titleEl, this.badgeEl, this.subEl, this.modeSeg);
    const stage = this.stage = $("div", "stage");
    if (!opts.pageKeys) stage.tabIndex = 0;   // pageKeys: the page handles the keys (and passes the rest on)
    this.va = $("video"); this.vb = $("video");
    for (const v of [this.va, this.vb]) { v.preload = "auto"; v.playsInline = true; v.disablePictureInPicture = true; }
    this.vb.muted = true;
    this.empty = $("div", "empty", opts.emptyText || "Pick a clip to watch it here");
    this.bigPlay = $("div", "big-play hidden"); this.bigPlay.title = "Play (Space)";
    this.flashEl = $("div", "flash");
    this.loadingEl = $("div", "loading hidden", "Loading…");
    stage.append(this.empty, this.bigPlay, this.flashEl, this.loadingEl);
    const c = this.controls = $("div", "controls");
    const btn = (txt, tip, fn) => { const b = $("button", "cbtn", txt); b.title = tip; b.onclick = (e) => { e.stopPropagation(); fn(); this.stage.focus(); };
      b.onmousedown = (e) => e.preventDefault();      // buttons don't take focus, so Space stays play / pause
      return b; };
    this.playBtn = btn("▶", "Play / pause (Space or K)", () => this.toggle());
    this.backBtn = btn("⏮", "One frame back (,)", () => this.step(-1));
    this.fwdBtn = btn("⏭", "One frame on (.)", () => this.step(1));
    this.timeEl = $("span", "time", "0:00.0 / 0:00.0");
    const seek = this.seek = $("div", "seek");
    const rail = $("div", "rail");
    this.bufEl = $("div", "buf"); this.doneEl = $("div", "done");
    rail.append(this.bufEl, this.doneEl);
    this.knob = $("div", "knob"); this.tip = $("div", "tip");
    this.thumb = $("div", "thumbpop hidden");
    seek.append(rail, this.knob, this.tip, this.thumb);
    this.loopBtn = btn("⟲", "Loop (repeat when it ends)", () => this.setLoop(!this.loop));
    this.speedSel = $("select", "speed");
    this.speedSel.title = "Playback speed (doesn't change the reel)";
    for (const r of [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2]) { const o = $("option", "", r + "×"); o.value = r; this.speedSel.append(o); }
    this.speedSel.value = "1";
    this.speedSel.onchange = () => this.setRate(+this.speedSel.value);
    this.muteBtn = btn("🔊", "Mute (M)", () => this.setMuted(!this.va.muted));
    this.vol = $("input", "vol"); this.vol.type = "range"; this.vol.min = 0; this.vol.max = 1; this.vol.step = 0.01;
    this.vol.title = "Volume (↑ ↓)";
    this.vol.oninput = () => this.setVolume(+this.vol.value);
    this.fsBtn = btn("⛶", "Full screen (F, or double-click the video)", () => this.fullscreen());
    c.append(this.playBtn, this.backBtn, this.fwdBtn, this.timeEl, seek, this.loopBtn, this.speedSel, this.muteBtn, this.vol, this.fsBtn);
    this.keysEl = $("div", "pkeys", "K / Space play · ← → 1 s (Shift 10 s) · J / L 10 s · , . frame · < > speed · ↑ ↓ or Shift+wheel volume · M mute · F full screen");
    this.keysEl.title = "YouTube's keys, except ← → move 1 second (Shift+← → 10 seconds). 0-9 jump to 0-90%, Home / End start / end, < and > are Shift+, and Shift+.";
    root.append(head, stage, c, this.keysEl);
    host.append(root);

    this.setVolume(store.get("volume", 0.8));
    this.setMuted(store.get("muted", false));
    this.setLoop(store.get("loop", false));
    this._wire();
    this._paintMode();
    this.clear();
  }

  // ---------------------------------------------------------------- loading
  /** item: {src, alt?, title, sub, live?, map?(reelTime)->origTime, poster?, badge?, at?}
   *  view + clock: the video plays the original clip unseen and `view` (a live reel drawn from it) shows instead;
   *  clock = {segs, speed}: the reel's pieces of the clip and its speed, so the time, seek bar and keys go by the
   *  reel; draw(clipTime) is called for every frame shown */
  load(item, autoplay = true) {
    const same = this.va.dataset.src === (item.src || item.alt) && this.va.readyState >= 2;
    if (item.clock) {             // reel time <-> clip time, through the pieces and the speed
      const { segs } = item.clock, sp = item.clock.speed || 1;
      item.clock.len = segs.reduce((a, [x, y]) => a + y - x, 0) / sp;
      item.map = (r) => { let t = Math.max(0, r) * sp; for (const [a, b] of segs) { if (t < b - a) return a + t; t -= b - a; } return segs[segs.length - 1][1]; };
      item.unmap = (o) => { let off = 0; for (const [a, b] of segs) { if (o < a) break; if (o < b) return (off + o - a) / sp; off += b - a; } return off / sp; };
    }
    this.item = item;
    this.offset = 0;
    this._loadThumbs();
    this.titleEl.textContent = item.title || "";
    this.subEl.textContent = item.sub || "";
    this.badgeEl.textContent = item.badge || "";
    this.badgeEl.classList.toggle("hidden", !item.badge);
    this.empty.classList.add("hidden");
    this.modeSeg.classList.toggle("hidden", !item.alt || !item.src);
    const mode = item.src ? (item.alt ? this.mode : "reel") : "orig";
    this._setSources(mode);
    this._paintMode(mode);
    this.loadingEl.classList.toggle("hidden", same);       // the same video already there: nothing to load
    this.loadingEl.textContent = item.live ? "Making the preview… (starts in a moment)" : "Loading…";
    if (item.at != null || item.clock) {      // at: where to start (the video's own time); a clock starts in a piece
      const start = () => {
        if (this.item !== item) return;
        if (item.at != null) try { this.va.currentTime = item.at; } catch { }
        if (item.clock && this.clipTime() == null) this.va.currentTime = item.map(this.now());
        this._draw(); this._time();
      };
      this.va.readyState >= 1 ? start() : this.va.addEventListener("loadedmetadata", start, { once: true });
    }
    if (autoplay) this.play(); else { if (item.clock) this.pause(); this._showBig(true); }
    if (!this.opts.pageKeys) this.stage.focus({ preventScroll: true });
  }

  _loadThumbs() {
    this.thumbImg = null;
    const it = this.item;
    const url = it && (this.curMode === "orig" || !it.src ? it.thumbsAlt : it.thumbs);
    if (!url) return;
    const im = new Image();
    im.onload = () => { if (this.item === it) this.thumbImg = im; };
    im.src = url;
  }

  now() {
    if (this.item && this.item.clock) return this.item.unmap(this.va.currentTime || 0);
    return (this.offset || 0) + (this.va.currentTime || 0);
  }
  /** with a clock: where the clip is now, if that's in one of the reel's pieces (null: cut out, or past the end) */
  clipTime() {
    const t = this.va.currentTime || 0, segs = this.item && this.item.clock && this.item.clock.segs;
    return segs && segs.some(([a, b]) => t >= a - 0.05 && t < b - 0.02) ? t : null;
  }
  _draw() { if (this.item && this.item.draw && this.va.readyState >= 1) this.item.draw(this.va.currentTime); }
  /** with a clock: play the reel's pieces one after another, then stop (or go round again) */
  _clockStep() {
    const it = this.item;
    if (!it || !it.clock || this.va.paused || this.clipTime() != null) return;
    const t = this.va.currentTime, nx = it.clock.segs.find(([a]) => a > t);
    if (nx) this.va.currentTime = nx[0];
    else if (this.loop) this.va.currentTime = it.clock.segs[0][0];
    else { this.pause(); this.va.currentTime = Math.max(0, it.clock.segs[it.clock.segs.length - 1][1] - 0.03); this._showBig(true); }
  }

  clear(text) {
    this.item = null;
    this.offset = 0;
    for (const v of [this.va, this.vb]) { v.pause(); v.removeAttribute("src"); delete v.dataset.src; v.load(); v.remove(); }
    if (this._view) { this._view.remove(); this._view = null; }
    this.stage.classList.remove("viewing");
    this.titleEl.textContent = ""; this.subEl.textContent = ""; this.badgeEl.classList.add("hidden");
    this.empty.textContent = text || this.opts.emptyText || "Pick a clip to watch it here";
    this.empty.classList.remove("hidden");
    this.bigPlay.classList.add("hidden");
    this.loadingEl.classList.add("hidden");
    this.modeSeg.classList.add("hidden");
    this._time();
  }

  _setSources(mode) {
    const it = this.item;
    const keep = this.va.currentSrc && isFinite(this.va.currentTime) ? this._reelTime() : 0;
    const wasPlaying = !this.main.paused;
    this.curMode = mode;
    this.stage.classList.toggle("two", mode === "both");
    this.va.remove(); this.vb.remove();
    const a = mode === "orig" ? it.alt || it.src : it.src;
    if (this.va.dataset.src !== a) { this.va.src = a; this.va.dataset.src = a; }
    this.stage.insertBefore(this.va, this.empty);
    if (this._view !== it.view) { if (this._view) this._view.remove(); this._view = it.view || null; }
    if (it.view) this.stage.insertBefore(it.view, this.empty);
    this.stage.classList.toggle("viewing", !!it.view);
    if (mode === "both") {
      if (this.vb.dataset.src !== it.alt) { this.vb.src = it.alt; this.vb.dataset.src = it.alt; }
      this.stage.insertBefore(this.vb, this.empty);
    } else {
      this.vb.pause();
    }
    this.va.loop = this.loop && !it.live && !it.clock;
    this.va.playbackRate = this.vb.playbackRate = (this.rate || 1) * this._speed();
    return { keep, wasPlaying };
  }

  get main() { return this.va; }
  _reelTime() { return this.curMode === "orig" && this.item && this.item.map ? this.item.unmap(this.va.currentTime) : this.va.currentTime; }

  setMode(k) {
    if (!this.item || !this.item.alt) return;
    this.mode = k; store.set("mode", k);
    const t = this._reelTime();
    const playing = !this.va.paused;
    this._setSources(k);
    this._paintMode(k);
    this._loadThumbs();
    const to = k === "orig" && this.item.map ? this.item.map(t) : t;
    const go = () => { try { this.va.currentTime = Math.max(0, to); } catch { } this._sync(true); if (playing) this.play(); };
    if (this.va.readyState >= 1) go(); else this.va.addEventListener("loadedmetadata", go, { once: true });
  }

  _paintMode(m = this.curMode || this.mode) {
    for (const b of this.modeSeg.children) b.classList.toggle("on", b.dataset.k === m);
  }

  // ---------------------------------------------------------------- playback
  _speed() { return (this.item && this.item.clock && this.item.clock.speed) || 1; }
  play() {
    if (!this.item) { this.opts.onEmptyClick && this.opts.onEmptyClick(); return; }
    if (this.item.clock && this.now() >= this.item.clock.len - 0.05) this.va.currentTime = this.item.clock.segs[0][0];   // at the end: from the top
    const p = this.va.play();
    if (p && p.catch) p.catch(() => this._showBig(true));
    if (this.curMode === "both") this._sync(true), this.vb.play().catch(() => { });
  }
  pause() { this.va.pause(); this.vb.pause(); }
  toggle() { if (!this.item) return this.play(); this.va.paused || this.va.ended ? this.play() : this.pause(); this._flash(this.va.paused ? "❚❚" : "▶"); }
  seekTo(t) {
    if (!this.item) return;
    const d = this._dur();
    if (this.item.clock) {
      t = Math.max(0, Math.min(t, d - 0.01));
      this.va.currentTime = this.item.map(t);
      this._draw(); this._time();
      return;
    }
    if (this.item.live && this.item.liveFrom && isFinite(d)) {
      t = Math.max(0, Math.min(t, d - 0.2));
      const local = t - (this.offset || 0);
      if (local < 0 || local > this._bufEnd() + 0.3) {     // not made yet: start the preview again from there
        const playing = !this.va.paused;
        this.offset = t;
        this.va.src = this.item.liveFrom(t); this.va.dataset.src = this.va.src;
        this.loadingEl.classList.remove("hidden"); this.loadingEl.textContent = "Making the preview from there…";
        if (playing || true) this.va.play().catch(() => { });
        this._time();
        return;
      }
      this.va.currentTime = local;
      this._time();
      return;
    }
    if (!isFinite(d)) { t = Math.min(t, this._bufEnd()); }
    this.va.currentTime = Math.max(0, Math.min(t, isFinite(d) ? d - 0.01 : t));
    this._sync(true);
    this._time();
  }
  skip(s) { this.seekTo(this.now() + s); this._flash((s > 0 ? "+" : "−") + Math.abs(s) + "s"); }
  step(n) {
    if (!this.item) return;
    this.pause();
    this.seekTo(this.now() + n / FPS);
    this._flash(n > 0 ? "frame ▸" : "◂ frame");
  }
  setRate(r) { this.rate = r; this.va.playbackRate = this.vb.playbackRate = r * this._speed(); this.speedSel.value = String(r); this._flash(r + "×"); }
  setLoop(on) { this.loop = on; store.set("loop", on); this.va.loop = on && !(this.item && (this.item.live || this.item.clock)); this.loopBtn.classList.toggle("on", on); }
  setVolume(v) {
    v = Math.max(0, Math.min(1, v));
    this.va.volume = v; this.vol.value = v; store.set("volume", v);
    if (v > 0 && this.va.muted) this.setMuted(false);
    this._volIcon();
  }
  setMuted(m) { this.va.muted = m; store.set("muted", m); this._volIcon(); }
  _volIcon() { this.muteBtn.textContent = this.va.muted || this.va.volume === 0 ? "🔇" : this.va.volume < 0.4 ? "🔉" : "🔊"; }
  fullscreen() {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => { });
    else this.stage.requestFullscreen().catch(() => { });
  }
  _dur() {
    if (this.item && this.item.clock) return this.item.clock.len;
    const d = this.va.duration;
    return this.item && this.item.duration && (!isFinite(d) || this.item.live) ? this.item.duration : d;
  }
  _bufEnd() { const b = this.va.buffered; return b.length ? b.end(b.length - 1) : 0; }

  /** keep the original in step with the reel when side by side */
  _sync(force) {
    if (this.curMode !== "both" || !this.item) return;
    const want = this.item.map ? this.item.map(this.va.currentTime) : this.va.currentTime;
    if (want == null) return;
    if (force || Math.abs(this.vb.currentTime - want) > 0.12) { try { this.vb.currentTime = want; } catch { } }
    if (this.va.paused !== this.vb.paused) { this.va.paused ? this.vb.pause() : this.vb.play().catch(() => { }); }
  }

  // ---------------------------------------------------------------- ui
  _flash(text) {
    this.flashEl.textContent = text;
    this.flashEl.classList.add("show");
    clearTimeout(this._ft);
    this._ft = setTimeout(() => this.flashEl.classList.remove("show"), 520);
  }
  _showBig(on) { this.bigPlay.classList.toggle("hidden", !on || !this.item); }
  _time() {
    const t = this.item ? this.now() : 0, d = this.item ? this._dur() : 0;
    const live = this.item && this.item.live && !isFinite(this.va.duration);
    this.timeEl.textContent = `${fmt(t)} / ${isFinite(d) && d ? fmt(d) : live ? "preview" : "0:00.0"}`;
    const D = isFinite(d) && d > 0 ? d : Math.max(this._bufEnd(), t, 0.001);
    const pct = Math.min(100, (t / D) * 100);
    this.doneEl.style.width = pct + "%";
    this.knob.style.left = pct + "%";
    const buf = this.item && this.item.clock ? this.item.unmap(this._bufEnd()) : (this.offset || 0) + this._bufEnd();
    this.bufEl.style.width = Math.min(100, buf / D * 100) + "%";
    this.playBtn.textContent = this.item && !this.va.paused ? "❚❚" : "▶";
  }

  _wire() {
    const v = this.va;
    const tick = () => { this._clockStep(); this._draw(); this._time(); this._sync(false); this._raf = requestAnimationFrame(tick); };
    v.addEventListener("play", () => { this._showBig(false); cancelAnimationFrame(this._raf); tick(); });
    v.addEventListener("pause", () => { cancelAnimationFrame(this._raf); this._time(); this._sync(false); });
    for (const ev of ["seeked", "loadeddata"]) v.addEventListener(ev, () => this._draw());
    v.addEventListener("ended", () => {
      if (this.item && this.item.clock && this.loop) { v.currentTime = this.item.clock.segs[0][0]; v.play().catch(() => { }); return; }
      this._time(); this._showBig(true); this.vb.pause(); this.opts.onEnd && this.opts.onEnd(); });
    for (const ev of ["timeupdate", "progress", "durationchange", "seeked", "loadedmetadata"]) v.addEventListener(ev, () => this._time());
    v.addEventListener("waiting", () => { this.loadingEl.classList.remove("hidden"); });
    v.addEventListener("canplay", () => this.loadingEl.classList.add("hidden"));
    v.addEventListener("playing", () => this.loadingEl.classList.add("hidden"));
    v.addEventListener("error", () => {
      if (!this.item) return;
      this.loadingEl.classList.remove("hidden");
      this.loadingEl.textContent = "Couldn't play this one" + (this.item.live ? " - try again in a moment" : "");
    });
    this.bigPlay.onclick = (e) => { e.stopPropagation(); this.play(); };
    // click = play/pause, double-click = full screen (the double-click's two clicks cancel each other out)
    this.stage.addEventListener("click", (e) => {
      if (e.target.closest(".big-play")) return;
      if (!this.item) { this.opts.onEmptyClick && this.opts.onEmptyClick(); return; }
      this.toggle();
    });
    this.stage.addEventListener("dblclick", () => this.item && this.fullscreen());
    this.stage.addEventListener("wheel", (e) => { if (!this.item) return; e.preventDefault(); this.skip(e.deltaY > 0 ? 1 : -1); }, { passive: false });
    // seek bar: hover shows the time, click or drag to move
    const at = (e) => {
      const r = this.seek.getBoundingClientRect();
      const f = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
      const d = this._dur();
      return { f, t: f * (isFinite(d) && d > 0 ? d : this._bufEnd()) };
    };
    this.seek.addEventListener("mousemove", (e) => {
      const { f, t } = at(e); this.tip.style.left = f * 100 + "%"; this.tip.textContent = fmt(t);
      const im = this.thumbImg;
      if (im) {
        const i = Math.max(0, Math.min(59, Math.floor(f * 60))), w = im.naturalWidth / 10, hh = im.naturalHeight / 6;
        Object.assign(this.thumb.style, { width: w + "px", height: hh + "px", left: f * 100 + "%", backgroundImage: `url("${im.src}")`,
          backgroundPosition: `-${(i % 10) * w}px -${Math.floor(i / 10) * hh}px`, bottom: "40px" });
        this.thumb.classList.remove("hidden");
      }
    });
    this.seek.addEventListener("mouseleave", () => this.thumb.classList.add("hidden"));
    this.seek.addEventListener("mousedown", (e) => {
      if (!this.item) return;
      const wasPlaying = !v.paused;
      v.pause();
      this.seek.classList.add("drag");
      const move = (ev) => this.seekTo(at(ev).t);
      move(e);
      const up = () => {
        window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up);
        this.seek.classList.remove("drag");
        if (wasPlaying) this.play();
      };
      window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
    });
    this.stage.addEventListener("keydown", (e) => this.key(e));
    // Shift + mouse wheel over the player: volume (Windows turns Shift+wheel into a sideways scroll)
    this.root.addEventListener("wheel", (e) => {
      if (!e.shiftKey) return;
      e.preventDefault();
      const d = -(e.deltaY || e.deltaX);
      this.setVolume(Math.max(0, Math.min(1, this.va.volume + (d > 0 ? 0.05 : -0.05))));
      if (this.va.muted && d > 0) this.setMuted(false);
      this._flash(Math.round(this.va.volume * 100) + "%");
    }, { passive: false });
  }

  /** keyboard - YouTube's keys, except ← / → move 1 s (Shift: 10 s):
   *  Space / K play-pause · J / L 10 s back / on · , . one frame (pauses first) · Shift+. / Shift+, faster / slower ·
   *  ↑ ↓ volume · M mute · F full screen · 0-9 jump to 0-90% · Home / End */
  key(e) {
    if (!this.item || e.ctrlKey || e.metaKey || e.altKey || e._rsPlayerDone) return false;
    const k = e.key;
    const vol = (d) => { this.setVolume(Math.max(0, Math.min(1, this.va.volume + d))); if (this.va.muted && d > 0) this.setMuted(false); this._flash(Math.round(this.va.volume * 100) + "%"); };
    const frame = (n) => { if (!this.va.paused) this.pause(); this.step(n); };
    const map = {
      " ": () => this.toggle(), k: () => this.toggle(), K: () => this.toggle(),
      j: () => this.skip(-10), J: () => this.skip(-10), l: () => this.skip(10), L: () => this.skip(10),
      ArrowLeft: () => this.skip(e.shiftKey ? -10 : -1), ArrowRight: () => this.skip(e.shiftKey ? 10 : 1),
      ",": () => frame(-1), ".": () => frame(1),
      ">": () => this.speedStep(1), "<": () => this.speedStep(-1),
      ArrowUp: () => vol(0.05), ArrowDown: () => vol(-0.05),
      m: () => this.setMuted(!this.va.muted), M: () => this.setMuted(!this.va.muted),
      f: () => this.fullscreen(), F: () => this.fullscreen(),
      Home: () => this.seekTo(0), End: () => this.seekTo(this._dur() - 0.05),
    };
    let fn = map[k];
    if (!fn && /^[0-9]$/.test(k)) fn = () => { const d = this._dur(); if (isFinite(d)) this.seekTo(d * (+k / 10)); };
    if (!fn) return false;
    e.preventDefault();
    e._rsPlayerDone = true;      // the same key press reaching the player twice (page + video) mustn't undo itself
    fn();
    return true;
  }

  speedStep(d) {
    const list = [...this.speedSel.options].map((o) => +o.value);
    const i = list.indexOf(this.rate || 1);
    const j = Math.max(0, Math.min(list.length - 1, (i < 0 ? list.indexOf(1) : i) + d));
    this.setRate(list[j]);
  }

  /** where the original clip is at now (the reel's time mapped back through its cuts and speed) */
  sourceTime() {
    if (!this.item) return null;
    const t = this.now();
    if (this.curMode === "orig" || !this.item.src) return t;
    return this.item.map ? this.item.map(t) : t;
  }
}

export { fmt, store };
