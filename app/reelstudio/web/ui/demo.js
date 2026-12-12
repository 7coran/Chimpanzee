// A stand-in reel that plays in the browser: placeholder face + gameplay art in the chosen layout, with sample
// captions animated in a caption style. It follows captions.py (how words are grouped, highlighted, coloured
// and popped in) closely enough to judge a style or a look without rendering anything.
const W = 1080, H = 1920, BUBBLE = 560, BUBBLE_TOP = 150;
const SPEAKER_COLORS = ["#FFE600", "#00E5FF", "#7CFF4F", "#FF5CA8", "#FF9F1C", "#B388FF"];
const TINTS = ["#4FD8FF", "#FF7AB6", "#8CFF5A", "#FFB347", "#C49BFF", "#FF6B6B", "#FFE600"];
const HYPE = new Set(["no", "what", "bro", "dude", "insane", "crazy", "never", "literally", "dead", "lag", "why", "wait", "huge",
  "massive", "best", "worst", "actually", "seriously", "omg", "yes", "win", "won", "lost", "lose", "clutch"]);
const WEAK_END = new Set(["a", "an", "the", "i", "to", "of", "and", "but", "or", "my", "your", "is", "in", "on", "at", "for",
  "with", "it's", "im", "i'm", "we", "you", "so", "that", "just", "like", "if", "he", "she", "they"]);
// the sample: two people, one sound, a little shouting
const SAMPLE = [["S1", "bro did you just jump off the map?"], ["S2", "no no NO that was lag, I swear"], ["EV", "(laughing)"],
  ["S1", "LAG? you literally pressed jump!"], ["S2", "okay okay... 1v3 clutch incoming"]];
const NAMES = { S1: "Sam", S2: "Ben" };

function sampleWords() {
  const out = []; let t = 0.35;
  for (const [spk, line] of SAMPLE) {
    if (spk === "EV") { out.push({ w: line, s: t, e: t + 0.9, spk: "S1", ev: true }); t += 1.15; continue; }
    for (const w of line.split(" ")) { const d = 0.13 + 0.035 * w.length; out.push({ w, s: t, e: t + d, spk }); t += d + 0.06; }
    t += 0.45;
  }
  return out;
}

const fontsLoaded = new Set();
export function loadFonts(map) {
  // map: {"Montserrat Black": "Montserrat-Black.ttf", ...} served from /fonts/
  const css = [];
  for (const [name, file] of Object.entries(map || {})) {
    if (fontsLoaded.has(name)) continue;
    fontsLoaded.add(name);
    css.push(`@font-face { font-family: "${name}"; src: url("/fonts/${encodeURIComponent(file)}"); font-display: swap; }`);
  }
  if (css.length) { const s = document.createElement("style"); s.textContent = css.join("\n"); document.head.append(s); }
}

const hex = (c, a = 1) => { const h = (c || "#000000").replace("#", "").padEnd(6, "0"); const r = parseInt(h.slice(0, 2), 16), g = parseInt(h.slice(2, 4), 16), b = parseInt(h.slice(4, 6), 16); return `rgba(${r},${g},${b},${a})`; };
const onColor = (bg) => { const h = (bg || "#000").replace("#", ""); const r = parseInt(h.slice(0, 2), 16), g = parseInt(h.slice(2, 4), 16), b = parseInt(h.slice(4, 6), 16); return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 > 0.6 ? "#111111" : "#FFFFFF"; };
// a name colour that reads on the light chat card (captions._chat_name_colour)
const darker = (c) => { const x = (c || "#000").replace("#", ""), v = [0, 2, 4].map((i) => parseInt(x.slice(i, i + 2), 16));
  const k = Math.min(1, 0.45 / Math.max(0.01, (0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]) / 255)); return `rgb(${v.map((n) => Math.round(n * k)).join(",")})`; };
const far = (a, b) => { const x = (a || "#000").replace("#", ""), y = (b || "#000").replace("#", ""); let d = 0; for (const i of [0, 2, 4]) d += Math.abs(parseInt(x.slice(i, i + 2), 16) - parseInt(y.slice(i, i + 2), 16)); return d > 160; };

function panels(layout, ratio) {
  if (layout === "split_top" || layout === "split_bottom") {
    const fh = Math.round(H * ratio / 2) * 2, gh = H - fh;
    return layout === "split_top" ? { face: [0, 0, W, fh], game: [0, fh, W, gh], split: fh } : { face: [0, gh, W, fh], game: [0, 0, W, gh], split: gh };
  }
  if (layout === "cam_only") return { face: [0, 0, W, H], game: null, split: H / 2 };
  if (layout === "face_bubble") return { face: [(W - BUBBLE) / 2, BUBBLE_TOP, BUBBLE, BUBBLE], game: [0, 0, W, H], split: BUBBLE_TOP + BUBBLE, bubble: true };
  return { face: null, game: [0, 0, W, H], split: H / 2 };
}

// lines that fit 940 px and max_chars, like captions._split_lines / _fits
let measureCtx = null;
function splitLines(words, st) {
  const size = +st.size || 100, sp = +st.letter_spacing || 0;
  const ctx = (measureCtx ||= document.createElement("canvas").getContext("2d"));
  ctx.font = `${size}px "${st.font}", "Montserrat Black", Impact, sans-serif`;
  const limit = 940 - 2 * (+st.outline || 0), maxChars = Math.max(4, +st.max_chars || 16);
  const width = (t) => ctx.measureText(t).width + sp * Math.max(0, t.length - 1);
  const lines = []; let cur = [];
  words.forEach((w, i) => { const trial = [...cur, i].map((j) => words[j].t).join(" ");
    if (cur.length && (width(trial) * 1.13 > limit || trial.length > maxChars)) { lines.push(cur); cur = []; } cur.push(i); });
  if (cur.length) lines.push(cur);
  if (lines.length === 2 && lines[1].length === 1 && lines[0].length > 2) lines[1].unshift(lines[0].pop());
  return lines;
}
const fits = (words, st) => splitLines(words, st).length <= Math.max(1, +st.max_lines || 2);

export function captionY(layout, ratio, pos) {
  const p = panels(layout, ratio), LOW = 1340;   // the lower captions stay clear of the apps' buttons and text
  if (pos === "center") return H / 2;
  if (layout === "cam_only") return ({ upper: H * 0.22, split: H * 0.62 })[pos] ?? Math.min(LOW, H * 0.74);
  const [, gy, , gh] = p.game;
  if (layout === "split_top") return pos === "split" ? p.split : pos === "upper" ? gy + gh * 0.2 : Math.min(LOW, gy + gh * 0.72);
  if (layout === "split_bottom") return pos === "split" ? p.split : pos === "upper" ? gh * 0.2 : Math.min(LOW, gh * 0.75);
  if (layout === "face_bubble") return pos === "split" || pos === "upper" ? p.split + 170 : Math.min(LOW, H * 0.72);
  return pos === "upper" ? H * 0.25 : pos === "split" ? H / 2 : Math.min(LOW, H * 0.72);
}

// where the stream's chat goes on the reel when nobody moved it (like layout.chat_panel)
const CHAT_W = 0.42, SAFE_X1 = W - 150, SAFE_Y0 = 150, SAFE_Y1 = 1300;
function chatPanel(layout, ratio, aspect, pos) {
  const p = panels(layout, ratio), area = p.game || p.face;
  const ax0 = Math.max(area[0], 36), ay0 = Math.max(area[1], SAFE_Y0), ax1 = Math.min(area[0] + area[2], SAFE_X1), ay1 = Math.min(area[1] + area[3], SAFE_Y1);
  const cy = captionY(layout, ratio, pos), avoid = [[0, cy - 120, W, 240]];
  if (layout === "face_bubble") { const [fx, fy, fw, fh] = p.face; avoid.push([fx - 20, fy - 20, fw + 40, fh + 40]); }
  const hits = (r) => avoid.some((a) => r[0] < a[0] + a[2] && a[0] < r[0] + r[2] && r[1] < a[1] + a[3] && a[1] < r[1] + r[3]);
  let w = W * CHAT_W;
  for (let i = 0; i < 6; i++) {
    let h = w / aspect; if (h > H * 0.3) { h = H * 0.3; w = h * aspect; }
    const ys = [ay0, ay1 - h, ...avoid.map((a) => a[1] + a[3] + 16), ...avoid.map((a) => a[1] - h - 16)].sort((a, b) => a - b);
    for (const x of [ax0, ax1 - w]) for (const y of ys) if (ax0 <= x && x + w <= ax1 + 1 && ay0 <= y && y + h <= ay1 + 1 && !hits([x, y, w, h])) return [x, y, w, h];
    w *= 0.85;
  }
  return [ax0, Math.max(0, Math.min(ay0, H - w / aspect)), w, w / aspect];
}
// where the TTS chat card goes (like captions.chat_card_spot): just under the captions; with the stream's chat
// panel on the reel too, somewhere clear of it - under it, over it or beside it in narrower lines - and always
// clear of the captions, the face and the app's buttons down the right
function placeTts(el, panel, L, capSize) {
  const ratio = parseFloat(L.ratio) || 0.4, capY = captionY(L.layout, ratio, L.caption_pos);
  const cy0 = Math.min(H - 260, capY + capSize * 1.6), GAP = 16;
  const size = (mw) => { el.style.maxWidth = mw + "px"; return [el.offsetWidth, el.offsetHeight]; };
  const put = (cx, cy, mw) => { const [w, h] = size(mw); el.style.left = cx + "px"; el.style.top = (cy - h / 2) + "px"; };
  let [w0, h0] = size(880);
  if (!w0) return false;                           // not on screen yet: try again next frame
  if (!panel) { put(W / 2, cy0, 880); return true; }
  const [px, py, pw, ph] = panel, face = panels(L.layout, ratio).face;
  const keep = [panel, [0, capY - capSize * 0.9, W, capSize * 1.8]].concat(face && L.layout !== "gameplay_only" ? [face] : []);
  const hits = (a, b) => a[0] < b[0] + b[2] && b[0] < a[0] + a[2] && a[1] < b[1] + b[3] && b[1] < a[1] + a[3];
  const tries = [[W / 2, cy0, 880], [W / 2, py + ph + GAP + h0 / 2, 880], [W / 2, py - GAP - h0 / 2, 880]];
  for (const [x0, x1] of [[px + pw + GAP, SAFE_X1], [36, px - GAP]]) if (x1 - x0 >= 260) tries.push([(x0 + x1) / 2, py + ph / 2, x1 - x0], [(x0 + x1) / 2, cy0, x1 - x0]);
  for (const [cx, cy, mw] of tries) {
    const [w, h] = size(mw), x = Math.min(Math.max(cx, 36 + w / 2), SAFE_X1 - w / 2), r = [x - w / 2, cy - h / 2, w, h];
    if (r[0] >= 35 && r[0] + w <= SAFE_X1 + 1 && r[1] >= SAFE_Y0 && r[1] + h <= H - 180 && !keep.some((k) => hits(r, k))) { put(x, cy, mw); return true; }
  }
  [w0, h0] = size(880); put(Math.min(Math.max(W / 2, 36 + w0 / 2), SAFE_X1 - w0 / 2), cy0, 880);
  return true;
}
// a made-up stream chat (the example has no real one)
const STREAM_CHAT = [["#FF4500", "nightowl", "LMAOOO"], ["#1E90FF", "pixel_pat", "he's not making that"], ["#9ACD32", "grumpy_gus", "KEKW"],
  ["#FF69B4", "ivy.exe", "clip it!!"], ["#DAA520", "mod_bot", "!voice 3"], ["#00FF7F", "ttv_rex", "1v3 incoming"], ["#B388FF", "sleepyfern", "no way"]];

// ---------------------------------------------------------------- placeholder art
const FACE_SVG = `<svg viewBox="0 0 400 300" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg">
<defs><radialGradient id="dl" cx="70%" cy="20%" r="80%"><stop offset="0" stop-color="#7a3cff" stop-opacity=".55"/><stop offset="1" stop-color="#7a3cff" stop-opacity="0"/></radialGradient>
<radialGradient id="dl2" cx="10%" cy="90%" r="70%"><stop offset="0" stop-color="#00d0ff" stop-opacity=".35"/><stop offset="1" stop-color="#00d0ff" stop-opacity="0"/></radialGradient>
<linearGradient id="sk" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#e8b796"/><stop offset="1" stop-color="#c9906d"/></linearGradient></defs>
<rect width="400" height="300" fill="#15131c"/><rect width="400" height="300" fill="url(#dl)"/><rect width="400" height="300" fill="url(#dl2)"/>
<rect x="250" y="40" width="110" height="70" rx="6" fill="#221e2e"/><rect x="258" y="48" width="94" height="54" rx="3" fill="#2d2840"/>
<path d="M95 300 C100 225 150 205 200 205 C250 205 300 225 305 300Z" fill="#2b2b38"/>
<rect x="184" y="182" width="32" height="30" fill="url(#sk)"/>
<ellipse cx="200" cy="142" rx="50" ry="58" fill="url(#sk)"/>
<path d="M150 132 C150 88 250 88 250 132 C246 102 226 92 200 92 C174 92 154 102 150 132Z" fill="#3a2a22"/>
<path d="M146 140 C146 82 254 82 254 140" fill="none" stroke="#111" stroke-width="9"/>
<rect x="138" y="128" width="20" height="36" rx="8" fill="#151515"/><rect x="242" y="128" width="20" height="36" rx="8" fill="#151515"/>
<path d="M150 160 Q160 192 186 196" fill="none" stroke="#151515" stroke-width="4"/><circle cx="187" cy="196" r="5" fill="#151515"/>
<ellipse cx="182" cy="140" rx="5" ry="6" fill="#2a1d18"/><ellipse cx="218" cy="140" rx="5" ry="6" fill="#2a1d18"/>
<path d="M186 168 Q200 180 214 168" fill="#7a2f2a"/></svg>`;
const GAME_SVG = `<svg viewBox="0 0 640 360" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg">
<defs><linearGradient id="gs" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3b6fd6"/><stop offset=".55" stop-color="#f3a76b"/><stop offset="1" stop-color="#f7c98b"/></linearGradient></defs>
<rect width="640" height="360" fill="url(#gs)"/><circle cx="470" cy="150" r="38" fill="#ffe7a8" opacity=".9"/>
<path d="M0 230 L90 160 L170 210 L260 140 L360 215 L450 170 L560 225 L640 180 L640 360 L0 360Z" fill="#5b4a7a"/>
<path d="M0 270 L120 215 L230 260 L330 225 L470 270 L640 235 L640 360 L0 360Z" fill="#3c3157"/>
<rect x="0" y="292" width="640" height="68" fill="#2a2240"/>
<rect x="380" y="226" width="26" height="40" rx="4" fill="#d84a5c"/><circle cx="393" cy="218" r="10" fill="#f2c7a5"/>
<g stroke="#fff" stroke-width="3" opacity=".9"><line x1="320" y1="160" x2="320" y2="172"/><line x1="320" y1="188" x2="320" y2="200"/><line x1="300" y1="180" x2="312" y2="180"/><line x1="328" y1="180" x2="340" y2="180"/></g>
<rect x="18" y="318" width="150" height="14" rx="7" fill="#000" opacity=".45"/><rect x="21" y="321" width="104" height="8" rx="4" fill="#5df58c"/>
<circle cx="596" cy="44" r="30" fill="#000" opacity=".4" stroke="#fff" stroke-opacity=".6"/><circle cx="596" cy="44" r="4" fill="#ffd400"/>
<text x="530" y="330" font-family="sans-serif" font-weight="700" font-size="22" fill="#fff" opacity=".9">30 / 90</text></svg>`;

/** a short crossfade from what's on screen now to what's drawn next: a copy of the picture fades out on top */
export function crossfade(reel, ms = 180) {
  if (!reel.root.isConnected || !reel.frame.offsetWidth) return;
  const old = reel.stage.cloneNode(true);
  const src = reel.stage.querySelectorAll("canvas"), dst = old.querySelectorAll("canvas");
  src.forEach((c, i) => { try { dst[i].getContext("2d").drawImage(c, 0, 0); } catch (e) { /* empty canvas */ } });
  old.classList.add("demo-xfade"); old.style.pointerEvents = "none";
  reel.frame.querySelectorAll(".demo-xfade").forEach((x) => x.remove());
  reel.stage.after(old);
  old.animate([{ opacity: 1 }, { opacity: 0 }], { duration: ms, easing: "ease-out" }).onfinish = () => old.remove();
}

export class DemoReel {
  constructor(host, opts = {}) {
    this.opts = opts;
    this.root = document.createElement("div"); this.root.className = "demo";
    this.frame = document.createElement("div"); this.frame.className = "demo-frame";
    this.stage = document.createElement("div"); this.stage.className = "demo-stage";
    this.scene = document.createElement("div"); this.scene.className = "demo-scene";   // the picture (zooms)
    this.caps = document.createElement("div"); this.caps.className = "demo-caps";
    this.top = document.createElement("div"); this.top.className = "demo-top";       // hook + progress bar
    this.stage.append(this.scene, this.caps, this.top);
    this.frame.append(this.stage);
    this.playBtn = document.createElement("button"); this.playBtn.className = "demo-play"; this.playBtn.title = "Play / pause";
    this.playBtn.onclick = () => this.toggle();
    this.badge = document.createElement("div"); this.badge.className = "demo-badge"; this.badge.textContent = "EXAMPLE";
    this.frame.append(this.playBtn, this.badge);
    this.root.append(this.frame);
    host.append(this.root);
    this.words = sampleWords();
    this.len = this.words[this.words.length - 1].e + 1.2;
    this.t = 0; this.playing = true; this.last = performance.now(); this.curChunk = -1;
    this.style = null; this.look = {};
    new ResizeObserver(() => this.fit()).observe(this.root);
    this.off = 0;
    const loop = (now) => {
      if (!this.root.isConnected) {          // not on screen (yet, or any more): wait; give up a while after leaving
        if (this.seen && ++this.off > 300) return;
        this.last = now; requestAnimationFrame(loop); return;
      }
      this.seen = true; this.off = 0;
      const dt = (now - this.last) / 1000; this.last = now;
      if (this.playing && this.style) { this.t += dt * (parseFloat(this.look.speed) || 1); if (this.t > this.len) { this.t = 0; this.curChunk = -1; } this.draw(); }
      requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }
  fit() {
    const r = this.root.getBoundingClientRect();
    let h = r.height, w = h * 9 / 16;
    if (w > r.width) { w = r.width; h = w * 16 / 9; }
    this.frame.style.width = w + "px"; this.frame.style.height = h + "px";
    this.stage.style.transform = `scale(${w / W})`;
  }
  toggle() { this.playing = !this.playing; this.playBtn.classList.toggle("paused", !this.playing); }
  /** style: a caption style dict (captions.py fields). look: layout, ratio, caption_pos, game_mode, zoom, progress,
   *  hook, hook_style, sounds, people, speed, chat, chat_theme, stream_chat */
  set(style, look = {}) {
    this.style = style; this.look = Object.assign({ layout: "split_top", ratio: 0.4, caption_pos: "split" }, look);
    this.curChunk = -1; this.prepare(); this.buildScene(); this.fit(); this.draw();
    // line breaks are measured with the font, so measure again once it has arrived
    const f = `${+style.size || 100}px "${style.font}"`;
    if (document.fonts && !document.fonts.check(f)) document.fonts.load(f).then(() => {
      if (this.style === style) { this.curChunk = -1; this.prepare(); this.draw(); }
    }).catch(() => {});
  }
  // ---- picture
  buildScene() {
    const L = this.look, p = panels(L.layout, parseFloat(L.ratio) || 0.4);
    this.scene.innerHTML = "";
    const box = (r, cls, inner) => { const d = document.createElement("div"); d.className = cls; Object.assign(d.style, { left: r[0] + "px", top: r[1] + "px", width: r[2] + "px", height: r[3] + "px" }); d.innerHTML = inner || ""; return d; };
    if (p.game) {
      if (L.game_mode === "fit_blur") {
        const g = box(p.game, "demo-game fit");
        g.innerHTML = `<div class="blur">${GAME_SVG}</div><div class="inner" style="height:${p.game[2] * 9 / 16}px">${GAME_SVG}</div>`;
        this.scene.append(g);
      } else this.scene.append(box(p.game, "demo-game", GAME_SVG));
    }
    if (p.face) this.scene.append(box(p.face, "demo-face" + (p.bubble ? " bubble" : ""), FACE_SVG));
    if (L.layout === "split_top" || L.layout === "split_bottom") { const s = document.createElement("div"); s.className = "demo-split"; s.style.top = p.split - 2 + "px"; this.scene.append(s); }
    this.top.innerHTML = "";
    if (L.progress === "on" || L.progress === true) { this.bar = document.createElement("div"); this.bar.className = "demo-bar"; this.top.append(this.bar); } else this.bar = null;
    if (L.hook === "title" || L.hook === true) {
      const hk = document.createElement("div"); hk.className = "demo-hook " + (L.hook_style || "box");
      hk.textContent = "HE DID NOT JUST DO THAT";
      let y = H * 0.14;
      if (L.layout === "split_bottom") y = H * 0.10;
      else if (L.layout === "split_top") y = p.face[1] + p.face[3] * 0.16;
      else if (L.layout === "face_bubble") y = H * 0.06 + 40;
      hk.style.top = y + "px"; this.hook = hk; this.top.append(hk);
    } else this.hook = null;
    if (L.stream_chat === "on") {     // the stream's own chat, cut out of the clip
      const r = chatPanel(L.layout, parseFloat(L.ratio) || 0.4, 1, L.caption_pos);
      const sc = document.createElement("div"); sc.className = "demo-schat";
      Object.assign(sc.style, { left: r[0] + "px", top: r[1] + "px", width: r[2] + "px", height: r[3] + "px" });
      sc.innerHTML = STREAM_CHAT.map(([c, n, t]) => `<div><b style="color:${c}">${n}</b>: ${t}</div>`).join("");
      this.schat = sc; this.schatRect = r; this.top.append(sc);
    } else { this.schat = null; this.schatRect = null; }
    if (L.chat === "on") {           // chat read out by TTS, in the TTS chat window (captions._chat_events)
      const c = document.createElement("div"); c.className = "demo-chat " + (L.chat_theme || "classic"); c.innerHTML = "<b>viewer_42</b>: skill issue";
      this.chat = c; this.chatPlaced = false; this.top.append(c);
    } else this.chat = null;
  }
  // ---- words → captions (like captions.chunk_words)
  prepare() {
    const st = this.style; if (!st) return;
    const showSounds = this.look.sounds === "on" || (this.look.sounds === undefined && st.show_sound_tags);
    const ws = this.words.filter((w) => !w.ev || showSounds).map((w) => {
      const raw = w.w; let t = raw;
      if (st.strip_punctuation && !w.ev) t = t.replace(/^["'“”‘’([]+|["'“”‘’)\],.;:!?…]+$/g, "");
      if (st.uppercase && !w.ev) t = t.toUpperCase();
      return { ...w, t, raw, punct: (raw.match(/[,.!?…;:]+$/) || [""])[0] };
    });
    const per = st.mode === "single" ? 1 : Math.max(1, +st.words_per_caption || 3);
    const maxChars = Math.max(4, +st.max_chars || 16), lines = Math.max(1, +st.max_lines || 2), budget = maxChars * lines;
    const chunks = []; let cur = [];
    for (const w of ws) {
      if (cur.length) {
        const prev = cur[cur.length - 1], chars = cur.reduce((a, x) => a + x.t.length + 1, 0) + w.t.length;
        if (w.spk !== prev.spk || w.ev || prev.ev || w.s - prev.e > 0.7 || cur.length >= per || chars > budget ||
          (/[.!?…]/.test(prev.punct) && cur.length >= Math.max(1, Math.floor(per / 2))) || (/[,;:]/.test(prev.punct) && cur.length >= 2) ||
          !fits([...cur, w], st)) { chunks.push(cur); cur = []; }
      }
      cur.push(w);
    }
    if (cur.length) chunks.push(cur);
    for (let i = 0; i < chunks.length - 1; i++) {
      const a = chunks[i], b = chunks[i + 1], last = a[a.length - 1];
      if (a.length > 1 && WEAK_END.has(last.raw.toLowerCase().replace(/[.,!?]/g, "")) && !last.punct && b[0].spk === last.spk && !b[0].ev && fits([last, ...b], st)) b.unshift(a.pop());
    }
    const linger = +st.linger || 0.25;
    this.chunks = chunks.filter((c) => c.length).map((c, i, all) => {
      const nxt = all[i + 1] ? all[i + 1][0].s : null;
      let ce = c[c.length - 1].e + linger; if (nxt != null) ce = Math.min(ce, nxt);
      return { words: c, s: c[0].s, e: Math.max(ce, c[0].s + 0.12), tilt: st.tilt ? (Math.sin(i * 12.9898) * st.tilt) : 0, emph: this.emphasis(c) };
    });
  }
  emphasis(chunk) {
    const st = this.style; if (!st.emphasis) return new Set();
    const out = new Set();
    chunk.forEach((w, i) => { const core = w.raw.replace(/[^\w']/g, ""), low = core.toLowerCase();
      if (!core || w.ev) return;
      if (/!/.test(w.punct) || (core === core.toUpperCase() && /[A-Z]/.test(core) && core.length > 1) || /\d/.test(core) || HYPE.has(low)) out.add(i); });
    const always = (+st.emphasis_scale || 1) > 1;
    if (!out.size && (chunk.length >= 3 || always)) {
      let best = -1, n = 0; chunk.forEach((w, i) => { const l = w.t.replace(/\W/g, "").length; if (!WEAK_END.has(w.raw.toLowerCase().replace(/[.,!?]/g, "")) && l > n) { n = l; best = i; } });
      if (best >= 0 && n >= (always ? 3 : 6)) out.add(best);
    }
    return out;
  }
  // ---- one frame
  draw() {
    const st = this.style, L = this.look, t = this.t;
    if (!st || !this.chunks) return;
    // camera moves
    let z = 1;
    if (L.zoom === "push") z = 1 + 0.09 * Math.min(1, t / this.len);
    else if (L.zoom === "punch") for (const b of [4.2, 8.4]) { const k = Math.max(0, Math.min(1, (t - b + 0.15) / 0.12)) * Math.max(0, Math.min(1, (b + 1.1 - t) / 0.35)); z = Math.max(z, 1 + 0.14 * k); }
    this.scene.style.transform = `scale(${z})`;
    if (this.bar) this.bar.style.width = Math.min(1, t / this.len) * 100 + "%";
    if (this.hook) { const a = t < 2.5 ? 1 : Math.max(0, 1 - (t - 2.5) / 0.15); this.hook.style.opacity = a; this.hook.style.transform = `translateX(-50%) scale(${t < 0.09 ? 0.6 + t / 0.09 * 0.46 : t < 0.16 ? 1.06 - (t - 0.09) / 0.07 * 0.06 : 1})`; }
    this.drawChat(t);
    const ci = this.chunks.findIndex((c) => t >= c.s && t < c.e);
    if (ci < 0) { if (this.curChunk !== -1) { this.caps.innerHTML = ""; this.curChunk = -1; } return; }
    const c = this.chunks[ci];
    let active = -1; c.words.forEach((w, i) => { if (t >= w.s) active = i; });
    if (ci !== this.curChunk) { this.curChunk = ci; this.buildCaption(c, ci); }
    this.paintWords(c, active, t);
  }
  /** jump to a moment that shows the setting just changed (another person talking, a sound, the chat...) */
  showKey(key) {
    const cs = this.chunks || [], at = (f) => { const c = cs.find(f); return c ? c.s + 0.02 : null; };
    let t = null;
    if (key === "people") t = at((c) => c.words[0].spk !== (this.people || ["S1"])[0] && !c.words[0].ev);
    else if (key === "sounds") { const w = this.words.find((x) => x.ev); t = w ? w.s + 0.02 : null; }
    else if (key === "chat" || key === "chat_theme") t = 6.6;
    else if (key === "hook" || key === "hook_style") t = 0.3;
    if (t == null && !cs.some((c) => this.t >= c.s && this.t < c.e)) t = at((c) => c.s >= this.t) ?? at(() => true);   // a caption on screen
    if (t != null) this.t = t;
    this.curChunk = -1; this.draw();
  }
  drawChat(t) {
    if (!this.chat) return;
    if (!this.chatPlaced) this.chatPlaced = placeTts(this.chat, this.schatRect, this.look, +(this.style || {}).size || 100);
    this.chat.style.opacity = t > 6.5 && t < 9.5 ? 1 : 0;
  }
  colours(c, ci) {
    const st = this.style, L = this.look, box = !!st.box;
    const spk = c.words[0].spk, people = ["S1", "S2"];
    const sc = SPEAKER_COLORS[people.indexOf(spk) % SPEAKER_COLORS.length] || SPEAKER_COLORS[0];
    const mode = st.speaker_colors || "none";
    let text = box ? (st.box_text_color || "#FFFFFF") : st.text_color;
    if (mode === "text") text = sc;
    const cyc = st.cycle_colors || [];
    if (cyc.length && mode !== "text") text = cyc[ci % cyc.length];
    let high = mode === "highlight" ? sc : st.highlight_color, outl = mode === "outline" ? sc : st.outline_color;
    if (box) outl = st.box_color || "#000000";
    // each person their own colour (captions.build_ass): the one who talks most keeps the style's, the others get tints
    const tint = (L.people === undefined ? st.speaker_tint !== false : L.people === "on") && !c.words[0].ev;
    const order = this.people || ["S1", "S2"], k = order.indexOf(spk);
    if (tint && order.length > 1 && k > 0) {
      const pal = TINTS.filter((x) => far(x, box ? st.box_text_color || "#FFFFFF" : st.text_color) && far(x, st.highlight_color) && (!box || far(x, st.box_color || "#000000")));
      text = pal[(k - 1) % Math.max(1, pal.length)] || text; high = st.highlight_color; outl = box ? st.box_color || "#000000" : st.outline_color;
    }
    return { text, high, outl, sc };
  }
  buildCaption(c, ci) {
    const st = this.style, L = this.look;
    const y = captionY(L.layout, parseFloat(L.ratio) || 0.4, L.caption_pos || "split");
    const size = +st.size || 100, bord = +st.outline || 0, shad = +st.shadow || 0;
    const col = this.colours(c, ci);
    this.col = col;
    const cap = document.createElement("div");
    cap.className = "demo-cap anim-" + (c.words[0].ev ? "none" : st.animation || "none");
    Object.assign(cap.style, { top: y + "px", fontFamily: `"${st.font}", "Montserrat Black", Impact, sans-serif`, fontSize: size + "px",
      letterSpacing: (+st.letter_spacing || 0) + "px", transform: `translate(-50%,-50%) rotate(${c.tilt.toFixed(1)}deg)` });
    // lines: fit 940 px and max_chars like captions._split_lines
    const lines = splitLines(c.words, st);
    this.spans = [];
    const shadows = [];
    if (shad) shadows.push(`${shad}px ${shad}px 0 ${hex(st.shadow_color || "#000", 1 - (+st.shadow_alpha || 0.5))}`);
    if (st.soft_shadow && !st.box) shadows.push(`0 ${Math.max(6, size / 12)}px ${Math.max(6, size / 9)}px rgba(0,0,0,.56)`);
    if (st.glow && !st.box) shadows.push(`0 0 ${Math.max(6, bord * 2.4)}px ${col.high}`, `0 0 ${Math.max(12, bord * 4)}px ${hex(col.high, 0.7)}`);
    for (const line of lines) {
      const ld = document.createElement("div"); ld.className = "demo-line";
      if (st.box) Object.assign(ld.style, { background: hex(st.box_color, 1 - (+st.box_alpha || 0)), padding: `${size * 0.05}px ${Math.max(bord, 8) + size * 0.12}px`, borderRadius: size * 0.12 + "px" });
      line.forEach((wi, k) => {
        const w = c.words[wi];
        const s = document.createElement("span"); s.className = "demo-w" + (w.ev ? " ev" : "");
        s.textContent = w.t;
        s._stroke = st.box ? "0" : `${bord * 2}px ${col.outl}`; s._shadow = shadows.join(",");
        Object.assign(s.style, { color: col.text, webkitTextStroke: s._stroke, textShadow: s._shadow });
        ld.append(s);
        // explicit gap: a plain space between inline-blocks collapses to 0 width here
        if (k > 0) s.style.marginLeft = Math.round(size * (st.highlight_style === "box" && ["highlight", "reveal"].includes(st.mode) ? 0.4 : 0.25)) + "px";
        this.spans[wi] = s;
      });
      cap.append(ld);
    }
    // a name over the caption (Duo-style)
    if (st.speaker_names && !c.words[0].ev) {
      const n = document.createElement("div"); n.className = "demo-name";
      Object.assign(n.style, { color: col.sc, fontSize: Math.max(34, size * 0.5) + "px", webkitTextStroke: `${Math.max(3, bord * 0.6) * 2}px #000` });
      n.textContent = st.uppercase ? NAMES[c.words[0].spk].toUpperCase() : NAMES[c.words[0].spk];
      cap.prepend(n);
    }
    this.caps.innerHTML = ""; this.caps.append(cap);
  }
  paintWords(c, active, t) {
    const st = this.style, col = this.col, size = +st.size || 100, mode = st.mode || "highlight";
    const hs = +st.highlight_scale || 1;
    c.words.forEach((w, i) => {
      const s = this.spans[i]; if (!s) return;
      let color = col.text, scale = 1, opacity = 1, bg = "", vis = "visible", fill = "";
      if (c.emph.has(i) && i !== active) color = st.emphasis_color || "#39E75F";
      if (c.emph.has(i) && (+st.emphasis_scale || 1) !== 1) scale = +st.emphasis_scale;
      if (w.ev) { scale = 0.7; opacity = 0.88; s.style.fontStyle = st.uppercase ? "normal" : "italic"; }
      if (mode === "reveal" && i > active) vis = "hidden";
      if (mode === "dim" && i > active) opacity = 0.4;
      if (mode === "karaoke" && !w.ev) {
        const nxt = c.words[i + 1] ? c.words[i + 1].s : Math.max(w.e, c.e - 0.05);
        const f = Math.max(0, Math.min(1, (t - w.s) / Math.max(0.01, nxt - w.s)));
        fill = `linear-gradient(90deg, ${col.high} ${f * 100}%, ${color} ${f * 100}%)`;
      }
      if (i === active && !w.ev && ["highlight", "reveal", "dim"].includes(mode) && st.highlight_style !== "none") {
        if (st.highlight_style === "box") { bg = col.high; color = onColor(col.high); }
        else color = col.high;
        const since = t - w.s; scale = hs === 1 ? scale : since < 0.055 ? 1 + (hs + 0.1 - 1) * since / 0.055 : since < 0.13 ? hs + 0.1 - 0.1 * (since - 0.055) / 0.075 : hs;
      }
      s.style.visibility = vis; s.style.opacity = opacity;
      s.style.fontSize = scale === 1 ? "" : Math.round(scale * 1000) / 10 + "%";
      if (fill) { s.style.backgroundImage = fill; s.style.webkitBackgroundClip = "text"; s.style.color = "transparent"; }
      else { s.style.backgroundImage = ""; s.style.webkitBackgroundClip = ""; s.style.color = color; }
      if (bg) Object.assign(s.style, { backgroundColor: bg, padding: `${size * 0.04}px ${size * 0.14}px`, borderRadius: size * 0.14 + "px", webkitTextStroke: "0", textShadow: "none" });
      else Object.assign(s.style, { backgroundColor: "", padding: "", borderRadius: "", webkitTextStroke: s._stroke, textShadow: s._shadow });
    });
  }
}

// ---------------------------------------------------------------- the editor's live reel
/** The reel drawn live from the clip's own <video>: each frame is cut up into the layout's panels on a canvas
 *  (the same crops the render makes), with the captions, hook and progress bar drawn over it like DemoReel's.
 *  The page calls render(sourceTime) whenever the video shows a new frame, so it never lags the clip. */
export class ClipReel extends DemoReel {
  constructor(host, video) {
    super(host);
    this.playing = false;
    this.video = video;
    this.root.classList.add("clipreel");
    this.badge.remove(); this.playBtn.remove();
    this.cv = document.createElement("canvas"); this.cv.className = "clipreel-cv";
    this.ctx = this.cv.getContext("2d");
    this.overlay = document.createElement("div"); this.overlay.className = "clipreel-ovl";   // drag handles (the page fills it)
    this.frame.append(this.overlay);
    this.E = null; this.face = null; this.len = 1;
  }
  fit() {
    super.fit();
    const w = parseFloat(this.frame.style.width) || 0, dpr = window.devicePixelRatio || 1;
    const bw = Math.max(1, Math.round(w * dpr)), bh = Math.max(1, Math.round(w * 16 / 9 * dpr));
    if (this.cv.width !== bw || this.cv.height !== bh) { this.cv.width = bw; this.cv.height = bh; if (this.E) this.render(this.src || 0); }
    if (this.onfit) this.onfit();
  }
  /** E: the editor's state (layout, boxes, words, pieces, style); words come in on the clip's clock. */
  setClip(E) {
    this.E = E;
    const segs = E.segs && E.segs.length ? E.segs : [[E.trim[0], E.trim[1] || E.dur]];
    this.segs = segs;
    this.len = segs.reduce((a, [s, e]) => a + e - s, 0) || 1;
    const out = []; let off = 0;          // the words on the reel's clock (like edit.timeline_words)
    for (const [s, e] of segs) {
      for (const w of E.words) {
        if (w.e <= s || w.s >= e) continue;
        out.push({ w: w.w, s: Math.max(w.s, s) - s + off, e: Math.min(w.e, e) - s + off, spk: w.spk, ev: w.type === "event" });
      }
      off += e - s;
    }
    // chat read out by TTS isn't captions: it goes in the TTS chat window (like captions.build_ass)
    const chatIds = new Set((E.speakers || []).filter((s) => s.chat).map((s) => s.id));
    this.words = E.captions_on ? out.filter((w) => !chatIds.has(w.spk)) : [];
    const talk = {};
    for (const w of this.words) if (!w.ev) talk[w.spk] = (talk[w.spk] || 0) + 1;
    this.people = Object.keys(talk).sort((a, b) => talk[b] - talk[a]);     // the one who talks most first
    this.spkColor = Object.fromEntries((E.speakers || []).map((s) => [s.id, s.color]));
    const names = Object.fromEntries((E.speakers || []).map((s) => [s.id, s.name]));
    this.chatMsgs = [];
    for (const w of out) {
      if (!chatIds.has(w.spk)) continue;
      const m = this.chatMsgs[this.chatMsgs.length - 1];
      if (m && m.spk === w.spk && w.s - m.e <= 0.9) { m.text += " " + w.w; m.e = w.e; }
      else this.chatMsgs.push({ spk: w.spk, name: names[w.spk] || "chat", color: this.spkColor[w.spk] || "#9146FF", text: w.w, s: w.s, e: w.e });
    }
    const L = E.layout, ed = E.edit || {};
    this.set(E.style || {}, { layout: L.type, ratio: L.ratio, caption_pos: E.caption_pos, game_mode: L.game_mode,
      zoom: E.zoom === "push" ? "push" : "", progress: E.progress, hook: !!ed.hook_text, hook_style: ed.hook_style,
      people: E.style && E.style.speaker_tint === false ? "off" : "on", speed: ed.speed || 1,
      chat: E.chat_window === false ? "off" : "on", chat_theme: E.chat_theme || "classic" });
  }
  /** the TTS chat window at reel time t: the message being read out (from just before to a moment after) */
  drawChat(t) {
    if (!this.chat) return;
    const msgs = this.chatMsgs || [];
    const i = msgs.findIndex((m, k) => t >= m.s - 0.15 && t < Math.min(m.e + 0.6, msgs[k + 1] ? msgs[k + 1].s - 0.05 : 1e9));
    if (i !== this.chatAt) {
      this.chatAt = i;
      if (i >= 0) {
        const m = msgs[i], esc = (x) => String(x).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
        this.chat.innerHTML = `<b style="color:${this.look.chat_theme === "light" ? darker(m.color) : m.color}">${esc(m.name)}</b>: ${esc(m.text)}`;
        this.chatPlaced = false;
      }
    }
    if (i >= 0 && !this.chatPlaced) {
      const ch = this.E && this.E.chat;
      this.chatPlaced = placeTts(this.chat, ch && ch.on && ch.panel ? ch.panel : null, this.look, +(this.style || {}).size || 100);
    }
    this.chat.style.opacity = i >= 0 ? 1 : 0;
  }
  /** where a moment of the clip lands in the reel (null: cut out) */
  reelTime(t) {
    let off = 0;
    for (const [s, e] of this.segs || []) { if (t >= s && t < e) return off + t - s; off += e - s; }
    return null;
  }
  buildScene() {
    const L = this.look, p = panels(L.layout, parseFloat(L.ratio) || 0.4), E = this.E;
    this.scene.innerHTML = ""; this.scene.append(this.cv);
    this.top.innerHTML = "";
    this.bar = null; this.hook = null; this.chat = null; this.chatAt = -2;
    if (L.progress === true || L.progress === "on") { this.bar = document.createElement("div"); this.bar.className = "demo-bar"; this.top.append(this.bar); }
    if (L.chat === "on" && this.chatMsgs && this.chatMsgs.length) {
      const c = document.createElement("div"); c.className = "demo-chat " + (L.chat_theme || "classic"); c.style.opacity = 0;
      this.chat = c; this.chatPlaced = false; this.top.append(c);
    }
    const ht = E && E.edit && E.edit.hook_text;
    if (ht) {
      const hk = document.createElement("div"); hk.className = "demo-hook " + (L.hook_style || "box");
      hk.textContent = ht.toUpperCase();
      let y = H * 0.14;
      if (L.layout === "split_bottom") y = H * 0.10;
      else if (L.layout === "split_top") y = p.face[1] + p.face[3] * 0.16;
      else if (L.layout === "face_bubble") y = H * 0.06 + 40;
      hk.style.top = y + "px"; this.hook = hk; this.top.append(hk);
    }
  }
  colours(c, ci) {
    const col = super.colours(c, ci), st = this.style, spk = c.words[0].spk, sc = this.spkColor[spk] || col.sc;
    if ((st.speaker_colors || "none") === "text") col.text = sc;
    if (st.speaker_colors === "highlight") col.high = sc;
    if (st.speaker_colors === "outline") col.outl = sc;
    col.sc = sc;
    return col;
  }
  /** draw the reel at this moment of the clip */
  render(src) {
    this.src = src;
    const E = this.E; if (!E) return;
    const tl = this.reelTime(src);
    this.drawPicture(tl === null);
    if (!this.style) return;
    this.t = tl === null ? -1 : tl;
    this.draw();
    if (this.hook) { const d = +((E.edit || {}).hook_dur) || 2.5; this.hook.style.opacity = this.t >= 0 && this.t < d ? 1 : 0; }
  }
  drawPicture(cut) {
    const E = this.E, c = this.ctx, v = this.video, L = E.layout;
    const k = this.cv.width / W;
    c.setTransform(k, 0, 0, k, 0, 0);
    c.globalAlpha = 1; c.filter = "none";
    c.fillStyle = "#000"; c.fillRect(0, 0, W, H);
    if (!v || v.readyState < 2 || !v.videoWidth) {
      c.fillStyle = "rgba(255,255,255,.5)"; c.font = "600 44px sans-serif"; c.textAlign = "center"; c.fillText("Loading the clip…", W / 2, H / 2); c.textAlign = "left";
      return;
    }
    const kx = v.videoWidth / E.w, ky = v.videoHeight / E.h, p = panels(L.type, parseFloat(L.ratio) || 0.4);
    const src = (b) => [b[0] * kx, b[1] * ky, b[2] * kx, b[3] * ky];
    const cover = (b, d) => {        // scale to fill, the overflow trimmed evenly (like the render's crop)
      const s = Math.max(d[2] / b[2], d[3] / b[3]), sw = d[2] / s, sh = d[3] / s;
      c.drawImage(v, ...src([b[0] + (b[2] - sw) / 2, b[1] + (b[3] - sh) / 2, sw, sh]), d[0], d[1], d[2], d[3]);
    };
    const contain = (b, d) => {
      const s = Math.min(d[2] / b[2], d[3] / b[3]), w = b[2] * s, h = b[3] * s;
      c.drawImage(v, ...src(b), d[0] + (d[2] - w) / 2, d[1] + (d[3] - h) / 2, w, h);
    };
    if (p.game && L.game_box) {
      c.save(); c.beginPath(); c.rect(...p.game); c.clip();
      if (L.game_mode === "fit_blur") {
        c.filter = "blur(22px) brightness(0.9)"; cover(L.game_box, [p.game[0] - 40, p.game[1] - 40, p.game[2] + 80, p.game[3] + 80]); c.filter = "none";
        contain(L.game_box, p.game);
      } else cover(L.game_box, p.game);
      c.restore();
    }
    if (p.face && this.face) {
      c.save();
      if (p.bubble) { c.beginPath(); c.roundRect(...p.face, 70); c.clip(); }
      if (this.faceTrack) c.drawImage(v, ...src(this.face), ...p.face);       // a tracked crop is already the panel's shape
      else cover(this.face, p.face);
      c.restore();
      if (p.bubble) { c.strokeStyle = "#fff"; c.lineWidth = 7; c.beginPath(); c.roundRect(p.face[0] + 3.5, p.face[1] + 3.5, p.face[2] - 7, p.face[3] - 7, 66); c.stroke(); }
    }
    const ch = E.chat;
    if (ch && ch.on && ch.seen && ch.panel) {
      c.globalAlpha = 0.9; c.drawImage(v, ...src(ch.seen), ...ch.panel); c.globalAlpha = 1;
    }
    if (cut) {
      c.fillStyle = "rgba(0,0,0,.62)"; c.fillRect(0, 0, W, H);
      c.fillStyle = "#fff"; c.font = "800 64px sans-serif"; c.textAlign = "center"; c.fillText("✂  cut from the reel", W / 2, H / 2); c.textAlign = "left";
    }
  }
}
