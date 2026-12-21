// Chimpanzee's new window. Data and actions come from the engine (Python) through /api; nothing here edits files.
import { Player, fmt, store } from "./player.js";
import { ClipReel, DemoReel, crossfade, loadFonts } from "./demo.js";

// every caption style in full (for the moving examples), fetched once and refreshed after a style changes
let STYLEBOOK = null;
async function stylebook(refresh) {
  if (!STYLEBOOK || refresh) { STYLEBOOK = await get("/api/stylebook").catch(() => null); if (STYLEBOOK) loadFonts(STYLEBOOK.fonts); }
  return STYLEBOOK;
}

const $ = (sel, el = document) => el.querySelector(sel);
const h = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "html") e.innerHTML = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "style" && typeof v === "object") Object.assign(e.style, v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(Infinity)) if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(k));
  return e;
};
// Redrawing a part of the page keeps where its lists were scrolled to (redraws happen every few seconds).
const scrollKey = (n) => n.tagName + "." + (typeof n.className === "string" ? n.className.trim().split(/\s+/).filter((c) => !/^(sel|on|active|hover|playing|picked|busy)$/.test(c)).sort().join(".") : "");
const SCROLLERS = "div, pre, main, section, details, ul, ol, nav, aside, textarea";
const fill = (el, ...kids) => {
  const saved = [];
  if (el.scrollTop > 0 || el.scrollLeft > 0) saved.push([el, null, 0, el.scrollTop, el.scrollLeft]);
  if (el.isConnected && el.firstChild) {
    const seen = {};
    // only boxes can scroll here (lists, tables' wrappers, logs): checking every row, cell and option made big
    // lists (hundreds of voices or viewers) slow to redraw
    for (const n of el.querySelectorAll(SCROLLERS)) {
      if (n.scrollHeight <= n.clientHeight + 1 && n.scrollWidth <= n.clientWidth + 1) continue;
      const k = scrollKey(n), i = (seen[k] = (seen[k] || 0) + 1) - 1;
      if (n.scrollTop > 0 || n.scrollLeft > 0) saved.push([null, k, i, n.scrollTop, n.scrollLeft]);
    }
  }
  el.replaceChildren(...kids.flat(Infinity).filter((k) => k != null && k !== false));
  if (!saved.length) return el;
  const put = () => {
    const seen = {}, byKey = {};
    for (const n of el.querySelectorAll(SCROLLERS)) { const k = scrollKey(n); (byKey[k] = byKey[k] || []).push(n); }
    for (const [self, k, i, t, l] of saved) {
      const n = self || (byKey[k] || [])[i];
      if (n) { n.scrollTop = t; n.scrollLeft = l; }
    }
  };
  put();
  requestAnimationFrame(put);      // again once the new rows have their sizes
  return el;
};
// ---- the user is in the middle of something
// A dropdown list that's open (or a slider being dragged) closes / jumps when its part of the page is redrawn,
// and a box being typed in loses what was typed. Redraws that come by themselves (the page's live updates, not a
// click) wait until the list is closed, the slider let go or the typing finished (or the user went quiet: 12 s
// for a list, 20 s after the last key).
const HELD = { el: null, at: 0, typing: null, typedAt: 0, later: new Map() };
function letGo() { HELD.el = null; setTimeout(runLater, 60); }
document.addEventListener("pointerdown", (e) => {
  const c = e.target && e.target.closest ? e.target.closest("select, input[type=range]") : null;
  if (c && !c.disabled) { HELD.el = c; HELD.at = Date.now(); } else if (HELD.el) letGo();
}, true);
document.addEventListener("pointerup", () => { if (HELD.el && HELD.el.type === "range") setTimeout(letGo, 250); }, true);
document.addEventListener("change", (e) => {
  if (e.target === HELD.el) letGo();
  if (e.target === HELD.typing) { HELD.typing = null; letGo(); }
}, true);
document.addEventListener("focusout", (e) => {
  if (e.target === HELD.el) letGo();
  if (e.target === HELD.typing) { HELD.typing = null; letGo(); }
}, true);
document.addEventListener("input", (e) => {
  const t = e.target;
  if (t && t.matches && t.matches("textarea, input:not([type=range]):not([type=checkbox]):not([type=radio]):not([type=color])")) { HELD.typing = t; HELD.typedAt = Date.now(); }
}, true);
// busy somewhere (or inside `within`)
function userBusy(within) {
  const now = Date.now();
  const held = HELD.el && HELD.el.isConnected && now - HELD.at < 12000 ? HELD.el : null;
  const typing = HELD.typing && HELD.typing.isConnected && document.activeElement === HELD.typing && now - HELD.typedAt < 20000 ? HELD.typing : null;
  return [held, typing].some((x) => x && (!within || within.contains(x)));
}
// run fn now, or once the user is done (the last one asked for under each key wins)
function whenFree(key, fn, within) {
  if (!userBusy(within)) { HELD.later.delete(key); fn(); return true; }
  HELD.later.set(key, [fn, within]);
  return false;
}
function runLater() {
  for (const [key, [fn, within]] of [...HELD.later]) {
    if (userBusy(within)) continue;
    HELD.later.delete(key);
    try { fn(); } catch (e) { reportError(e.message, e.stack); }
  }
}
setInterval(() => { if (HELD.later.size) runLater(); }, 1000);

// Long lists that update by themselves: a row whose data didn't change keeps its element (so a dropdown open in
// it stays open, and nothing is rebuilt for nothing). list = [[id, data key, make]] in order.
function keyedRows(cache, list) {
  const out = [], seen = new Set();
  for (const [id, sig, make] of list) {
    seen.add(id);
    let c = cache.get(id);
    // a changed row the user is using (a list open in it, a slider held) is kept as it is and remade next time
    if (!c || (c.sig !== sig && !userBusy(c.el))) { c = { sig, el: make() }; cache.set(id, c); }
    out.push(c.el);
  }
  for (const id of [...cache.keys()]) if (!seen.has(id)) cache.delete(id);
  return out;
}
// put els into parent in this order, moving only what has to move
function placeRows(parent, els) {
  const want = new Set(els);
  let cur = parent.firstChild;
  for (const el of els) {
    while (cur && !want.has(cur)) { const n = cur.nextSibling; cur.remove(); cur = n; }
    if (el === cur) { cur = cur.nextSibling; continue; }
    parent.insertBefore(el, cur);
  }
  while (cur) { const n = cur.nextSibling; cur.remove(); cur = n; }
}
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// ------------------------------------------------------------------------------------------- talking to the engine
const TOKEN = new URLSearchParams(location.search).get("t") || "";
const withT = (u) => u + (u.includes("?") ? "&" : "?") + "t=" + encodeURIComponent(TOKEN);
async function get(path) {
  const r = await fetch(withT(path), { headers: { "X-Token": TOKEN } });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
// Chimpanzee's window (when it sets __RS_OPENER) opens web links itself, so the browser comes to the front (Windows only lets the program
// in front do that - the engine runs behind). Older windows don't: then the engine opens them, as before.
const OPENER = !!window.__RS_OPENER;
// script errors go into Chimpanzee's log (and a short note), instead of silently leaving part of the page blank
let lastErr = 0;
function reportError(msg, stack) {
  try { fetch("/api/do", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "ui.error", args: { msg: String(msg), stack: String(stack || "") } }) }); } catch {}
  if (Date.now() - lastErr > 10000) { lastErr = Date.now(); try { toast("Something went wrong on this page - it's in the log. Switching tabs usually brings it back."); } catch {} }
}
window.addEventListener("error", (e) => reportError(e.message, e.error && e.error.stack));
window.addEventListener("unhandledrejection", (e) => { const r = e.reason || {}; if (r && r.name === "AbortError") return; reportError(r.message || r, r.stack); });
async function act(action, args = {}) {
  try {
    const r = await fetch(withT("/api/do"), { method: "POST", headers: { "Content-Type": "application/json", "X-Token": TOKEN }, body: JSON.stringify({ action, args, opener: OPENER || undefined }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || r.statusText);
    for (const u of j.open || []) window.open(u, "_blank");
    return j.result;
  } catch (e) { toast(String(e.message || e)); throw e; }
}
const media = (p) => p ? withT("/media?p=" + encodeURIComponent(p)) : "";

// Find the best: clip lengths and the 0-99 score with its parts (hook, payoff, chat, audio)
const FIND_LENS = [["short", "15-30 s"], ["medium", "30-60 s"], ["long", "1-3 min"]];
const PART_NAMES = { hook: "Hook", payoff: "Payoff", chat: "Chat", audio: "Audio" };
function scorePill(score, parts, cls = "") {
  const tip = parts ? Object.keys(PART_NAMES).filter((k) => parts[k] != null).map((k) => `${PART_NAMES[k]} ${parts[k]}`).join(" · ") : "";
  const band = score >= 70 ? "hi" : score >= 45 ? "mid" : "lo";
  return h("span", { class: `score99 ${band} ${cls}`, title: `Score ${score} of 99` + (tip ? `\n${tip}` : "") }, String(score));
}
function scoreParts(parts) {
  if (!parts) return null;
  return h("div", { class: "sparts" }, Object.keys(PART_NAMES).filter((k) => parts[k] != null).map((k) =>
    h("span", { class: "spart", title: `${PART_NAMES[k]} ${parts[k]} of 99` }, h("b", {}, PART_NAMES[k]), h("i", {}, h("u", { style: { width: Math.max(2, parts[k]) + "%" } })), String(parts[k]))));
}

// how posted reels are doing (stats.py): "1.2K views · 80 likes · 4 comments · 71% stayed"
const STAT_BITS = [["views", "views", "▶"], ["likes", "likes", "♥"], ["comments", "comments", "💬"], ["shares", "shares", "↗"], ["saves", "saves", "🔖"]];
const shortN = (n) => { n = +n; for (const [d, u] of [[1e9, "B"], [1e6, "M"], [1e3, "K"]]) if (Math.abs(n) >= d) return (n / d).toFixed(1).replace(/\.0$/, "") + u; return String(Math.round(n)); };
const agoT = (ts) => { if (!ts) return ""; const m = Math.round((Date.now() / 1000 - ts) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`; };
function statText(st, icons = false) {
  if (!st) return "";
  const b = STAT_BITS.filter(([k]) => st[k] != null).map(([k, l, ic]) => icons ? `${ic} ${shortN(st[k])}` : `${shortN(st[k])} ${l}`);
  if (st.hook != null) b.push(`${st.hook}% stayed`);
  if (st.watched != null) b.push(`${st.watched}% watched`);
  return b.join(icons ? "  " : " · ");
}

function toast(text, ms = 3200) {
  const t = $("#toast"); t.textContent = text; t.classList.remove("hidden");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), ms);
}

/** a small question box (instead of the browser's own) */
function ask3(title, text) {          // Yes / No / Cancel (Esc = Cancel)
  return new Promise((res) => {
    const back = h("div", { class: "modal-back" });
    const done = (v) => { back.remove(); document.removeEventListener("keydown", k); res(v); };
    const k = (e) => { if (e.key === "Escape") done("cancel"); if (e.key === "Enter") done("yes"); };
    const box = h("div", { class: "modal card" }, h("h3", {}, title), h("p", { class: "muted", style: { whiteSpace: "pre-line" } }, text),
      h("div", { class: "row", style: { justifyContent: "flex-end" } },
        h("button", { class: "ghost", onclick: () => done("cancel") }, "Cancel"),
        h("button", { class: "btn", onclick: () => done("no") }, "No"),
        h("button", { class: "btn primary", onclick: () => done("yes") }, "Yes")));
    back.append(box); document.body.append(back);
    document.addEventListener("keydown", k);
    box.querySelector(".primary").focus();
  });
}
function ask(title, text, ok = "OK", cancel = "Cancel") {
  return new Promise((res) => {
    const back = h("div", { class: "modal-back" });
    const box = h("div", { class: "modal card" }, h("h3", {}, title), h("p", { class: "muted", style: { whiteSpace: "pre-line" } }, text));
    const done = (v) => { back.remove(); document.removeEventListener("keydown", k); res(v); };
    const k = (e) => { if (e.key === "Escape") done(false); if (e.key === "Enter") done(true); };
    box.append(h("div", { class: "row", style: { justifyContent: "flex-end" } },
      cancel ? h("button", { class: "btn", onclick: () => done(false) }, cancel) : null,
      h("button", { class: "btn primary", onclick: () => done(true) }, ok)));
    back.append(box); document.body.append(back);
    document.addEventListener("keydown", k);
    box.querySelector(".primary").focus();
  });
}

// ------------------------------------------------------------------------------------------- state + theme
const S = { navArgs: {}, navN: null, snap: null, v: -1, page: store.get("page", "clips"), sub: store.get("sub", "home"), ssub: "general", sel: new Set(), last: null, playing: null };

const SKIN = { light: "native", dark: "native", classic: "retro", classic_dark: "retro" };
function applyTheme(pal, name) {
  if (!pal) return;
  document.documentElement.dataset.skin = SKIN[name] || "modern";
  document.documentElement.dataset.theme = name || "";
  const r = document.documentElement.style;
  for (const k of ["bg", "fg", "field", "muted", "select", "selectfg", "border", "accent", "ok", "warn", "bad", "trough", "canvas"])
    if (pal[k]) r.setProperty("--" + k, pal[k]);
  const font = Array.isArray(pal.webfont) ? pal.webfont : Array.isArray(pal.font) ? pal.font : null;
  if (font) r.setProperty("--font", font.map((f) => `"${f}"`).join(", ") + ", system-ui, sans-serif"); else r.removeProperty("--font");
  if (pal.size) r.setProperty("--size", Math.round(pal.size * 1.4) + "px"); else r.removeProperty("--size");
  document.documentElement.dataset.dark = pal.dark === true || /^#[0-3]/.test(pal.bg || "") ? "1" : "0";
}

// ------------------------------------------------------------------------------------------- tabs
const MAIN = [["tts", "Chat TTS"], ["clips", "Clips"], ["tests", "Engines"], ["settings", "Settings"]];
// Clips: the main path first (Home → Review → Upload), then a gap, then Look and the Editor (advanced). null = the gap.
const SUBS = { clips: [["home", "Home"], ["review", "Review"], ["upload", "Upload"], null, ["look", "Look"], ["edit", "Editor"]], settings: [["general", "General"], ["engines", "Speech engines"], ["upkeep", "Folders & tools"]] };

function drawTabs() {
  const m = $("#mainTabs"); fill(m);
  for (const [k, label] of MAIN) m.append(h("button", { class: "tab" + (S.page === k ? " on" : ""), onclick: () => go(k) }, label));
  const s = $("#subTabs"); fill(s);
  const subs = SUBS[S.page];
  s.classList.toggle("hidden", !subs);
  if (subs) {
    const cur = S.page === "clips" ? S.sub : S.ssub;
    for (const it of subs) {
      if (!it) { s.append(h("span", { class: "tabgap", "aria-hidden": "true" })); continue; }
      const [k, label] = it;
      s.append(h("button", { class: "tab" + (cur === k ? " on" : ""), "data-k": S.page + "." + k, onclick: () => go(S.page, k),
        title: k === "edit" ? "Advanced: trim, move the boxes, fix the captions" : null }, label, k === "edit" ? h("span", { class: "advtag" }, "advanced") : null));
    }
  }
}

function go(page, sub) {
  S.page = page; store.set("page", page);
  if (sub) { if (page === "clips") { S.sub = sub; store.set("sub", sub); } else S.ssub = sub; }
  drawTabs();
  render();
}

let pageCleanup = null;
function render() {
  if (pageCleanup) { pageCleanup(); pageCleanup = null; }
  const el = $("#page"); fill(el);
  const key = S.page === "clips" ? S.sub : S.page === "settings" ? "settings." + S.ssub : S.page;
  const fn = PAGES[key] || ((e) => { e.append(h("div", { class: "empty-note" }, "This page isn't here any more.")); });
  try { pageCleanup = fn(el) || null; }
  catch (e) { reportError(e.message, e.stack); el.append(h("div", { class: "empty-note" }, "This page hit a problem (it's in the log). Try another tab and back.")); }
}

// ------------------------------------------------------------------------------------------- activity strip
const ICON = { render: "🎬", captions: "💬", analyse: "🔎", import: "⬇", post: "📤", upload: "📤" };
function drawActivity(jobs) {
  const box = $("#activity");
  const running = jobs.filter((j) => j.status === "running");
  const j = running[0] || jobs[0];
  if (!j) { box.classList.add("hidden"); $("#jobsText").textContent = ""; return; }
  box.classList.remove("hidden");
  $("#actIcon").textContent = ICON[j.lane] || "⏳";
  $("#actTitle").textContent = j.title;
  let msg = j.msg || "";
  if (j.started && j.progress > 0.03 && j.progress < 1) {
    const sofar = Date.now() / 1000 - j.started, left = sofar / j.progress - sofar;
    msg += ` · about ${left < 60 ? Math.ceil(left / 5) * 5 + " s" : Math.ceil(left / 60) + " min"} left`;
  }
  $("#actMsg").textContent = msg;
  const bar = $("#actFill").parentElement;
  const known = j.progress > 0.001;
  bar.classList.toggle("spin", !known);
  $("#actFill").style.width = Math.round(j.progress * 100) + "%";
  $("#actPct").textContent = known ? Math.round(j.progress * 100) + "%" : "";
  $("#actMore").textContent = jobs.length > 1 ? `+${jobs.length - 1} waiting` : "";
  $("#actCancel").onclick = () => act("jobs.cancel", { id: j.id });
  $("#jobsText").textContent = jobs.length ? `${jobs.length} job${jobs.length > 1 ? "s" : ""}` : "";
}

// ------------------------------------------------------------------------------------------- live updates
async function poll() {
  for (;;) {
    try {
      const snap = await get("/api/snapshot?since=" + S.v);
      const themeChanged = !S.snap || S.snap.theme !== snap.theme;
      S.snap = snap; S.v = snap.v;
      if (themeChanged) applyTheme(snap.palette, snap.theme);
      drawActivity(snap.jobs);
      showNotices(snap.notices || []);
      const u = $("#updateNote");
      u.classList.toggle("hidden", !snap.update);
      u.textContent = snap.update ? `Update ${snap.update}` : "";
      if (snap.update_checked) drawGhDot({ version: snap.update, current: snap.version });
      $("#statusText").textContent = snap.status && snap.status !== "Ready" ? snap.status : `Chimpanzee ${snap.version} · ${snap.projects.length} clip${snap.projects.length === 1 ? "" : "s"}`;
      if (snap.nav && S.navN !== null && snap.nav.n !== S.navN) {
        const A = snap.nav.args || {};
        if (A.modal === "post") postModal(A.pids || []);
        else if (A.modal === "finder") finderModal("");
        else if (A.modal === "update") $("#updateNote").click();
        else if (A.modal === "ab_quick") abPostModal(A.pid);
        else if (A.modal === "ab_step") abStepModal(A.id);
        else if (A.modal === "signin") signinModal(A.account || null);
        else { S.navArgs = A; if (A.lookmode) store.set("lookMode", A.lookmode); if (snap.nav.page) go(snap.nav.page, snap.nav.sub); }
      }
      if (snap.nav) S.navN = snap.nav.n; else if (S.navN === null) S.navN = 0;
      // the pages redraw from here: not while a dropdown is open or something's being typed (it'd close / be lost)
      whenFree("snap", () => { for (const f of listeners) f(S.snap); });
    } catch (e) {
      $("#statusText").textContent = "Lost touch with Chimpanzee - retrying…";
      await new Promise((r) => setTimeout(r, 1500));
    }
  }
}
const listeners = new Set();
const onSnap = (f) => { listeners.add(f); if (S.snap) f(S.snap); return () => listeners.delete(f); };

// ------------------------------------------------------------------------------------------- Home
function reelMap(p) {
  // reel time -> original clip time (through the cuts and the speed), and back
  const segs = p.segs && p.segs.length ? p.segs : [[p.trim0 || 0, p.dur || 1e9]];
  const sp = p.speed || 1;
  const map = (r) => {
    let t = r * sp;
    for (const [a, b] of segs) { if (t < b - a) return a + t; t -= b - a; }
    const last = segs[segs.length - 1]; return last[1];
  };
  const unmap = (o) => {
    let off = 0;
    for (const [a, b] of segs) { if (o >= a && o < b) return (off + o - a) / sp; off += b - a; }
    return off / sp;
  };
  return { map, unmap };
}

// open a clip in the Editor, at the moment the player was showing (mapped back to the original clip's time)
function editAt(pid, player) {
  const t = player && player.item ? player.sourceTime() : null;
  store.set("editPid", pid); store.set("editAt", t != null && isFinite(t) ? { pid, t } : null);
  if (player) player.pause();
  go("clips", "edit");
}

// open clips in Review (My clips), on this one
function reviewAt(pid) {
  const p = pid && S.snap && S.snap.projects.find((x) => x.id === pid);
  const scope = p && (p.added || 0) < (S.snap.session_start || 0) ? "clips:all" : "clips";
  S.navArgs = { mode: "clips", sid: scope, pid: pid || "" };
  go("clips", "review");
}

function clipSub(p) {
  const posted = p.stats ? (statText(p.stats, true) ? `Posted: ${statText(p.stats, true)}` : p.stats.error ? "Posted: couldn't read its numbers" : "") : "";
  return [posted, p.score != null && `score ${p.score}`, p.by && (p.by === "stream moment" ? "stream moment" : `clipped by ${p.by}`), p.views && `${p.views} views`, p.game, p.dur && fmt(p.dur)].filter(Boolean).join(" · ");
}

// opts: live (the server's preview), badge (a note by the title), at (start from this moment of the clip)
function playClip(player, p, opts = {}) {
  S.playing = p.id;
  const sub = clipSub(p), badge = opts.badge || "";
  const m = reelMap(p);
  if (p.reel && !opts.live) {
    player.load({ src: media(p.reel) + "&v=" + (p.added || 0), alt: withT("/proxy.mp4?pid=" + p.id), title: p.title, sub: "Reel · " + sub, ...m, badge,
      at: opts.at != null && player.mode !== "orig" ? m.unmap(opts.at) : opts.at,
      thumbs: withT(`/api/thumbs?pid=${p.id}&kind=reel&v=${p.added || 0}`), thumbsAlt: withT(`/api/thumbs?pid=${p.id}&kind=src`) });
  } else if (opts.live) {
    const len = p.segs && p.segs.length ? p.segs.reduce((a, [x, y]) => a + (y - x), 0) / (p.speed || 1) : p.dur;
    player.load({ src: withT(`/live.mp4?pid=${p.id}&r=${Date.now()}`), alt: withT("/proxy.mp4?pid=" + p.id), live: true, title: p.title, sub: "Preview (not saved) · " + sub, ...m,
      duration: len, liveFrom: (t) => withT(`/live.mp4?pid=${p.id}&from=${t.toFixed(2)}&r=${Date.now()}`), thumbsAlt: withT(`/api/thumbs?pid=${p.id}&kind=src`) });
  } else {
    player.load({ src: "", alt: withT("/proxy.mp4?pid=" + p.id), title: p.title, sub: "Original - the reel isn't made yet · " + sub, badge, at: opts.at,
      thumbsAlt: withT(`/api/thumbs?pid=${p.id}&kind=src`) });
  }
}

const PAGES = {};
// a canvas drawn at the screen's real pixel density (sharp on 125%/150% Windows scaling)
function hidpi(cv, H) {
  const W = cv.clientWidth || 400, dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
  const c = cv.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0);
  return [c, W, H];
}

PAGES.home = (el) => {
  const findProg = h("div", { class: "findprog hidden" });
  const wrap = h("div", { class: "home" });
  const left = h("div", { class: "left" });
  const mid = h("div", { class: "mid" });
  const right = h("div", { class: "right" });
  wrap.append(left, mid, right); el.append(wrap);

  // ---- add clips: paste a link, files, or get them from the channel
  const link = h("input", { type: "text", placeholder: "Paste a clip, stream or channel link", style: { flex: 1, minWidth: 0 } });
  const goLink = () => { if (link.value.trim()) { act("home.link", { link: link.value.trim() }); link.value = ""; toast("Getting it - it appears in My clips"); } };
  link.addEventListener("keydown", (e) => e.key === "Enter" && goLink());
  const gc = h("div", { class: "card getcard" });
  left.append(gc);
  let more = store.get("homeMore", false);
  const streams = h("div", { class: "card" });
  left.append(streams);
  let HS = null;
  const set = async (values) => { HS = await act("home.set", { values }); drawGet(); };
  const seg = (items, cur, fn) => h("div", { class: "seg" }, items.map(([v, label, tip]) =>
    h("button", { class: cur === v ? "on" : "", title: tip || "", onclick: () => fn(v) }, label)));
  const toggle = (label, on, fn, tip) => {
    const i = h("input", { type: "checkbox" }); i.checked = !!on; i.onchange = () => fn(i.checked);
    return h("label", { class: "toggle", title: tip || "" }, i, h("span", { class: "sw" }), label);
  };
  const num = (v, fn, w = 4) => { const i = h("input", { type: "text", value: v, style: { width: w + "em", textAlign: "center" } }); i.onchange = () => fn(parseInt(i.value) || 0); return i; };
  function drawGet() {
    if (!HS) return;
    const ch = h("input", { type: "text", value: HS.channel, placeholder: "channel name", style: { flex: 1, minWidth: 0 } });
    ch.onchange = () => { set({ channel: ch.value }); setTimeout(loadStreams, 300); };
    // Clipped by: only the clips one person made (People's clips and Both; Best of streams finds its own moments)
    const by = h("input", { type: "text", value: HS.clipper || "", placeholder: "Anyone (optional)", spellcheck: "false", style: { flex: 1, minWidth: 0 },
      title: "Type someone's Twitch name to get only the clips they made. Leave it empty for anyone's.\nBest of streams isn't affected - it finds its own moments." });
    by.onchange = () => set({ clipper: by.value.trim() });
    const vods = HS.source !== "twitch";
    const field = (label, ...kids) => h("div", { class: "frow" }, h("label", {}, label), h("div", { class: "fval" }, ...kids));
    fill(gc,
      h("h3", {}, "➕ Add clips", h("span", { class: "grow" }), HS.running ? h("span", { class: "pill warn" }, HS.status || "working…") : null),
      h("div", { class: "row", style: { marginTop: 0 } }, link, h("button", { class: "btn primary", onclick: goLink }, "Get it")),
      h("div", { class: "row" }, h("button", { class: "ghost small", title: "Add video files from this PC (Ctrl+O)", onclick: () => act("home.files") }, "📁 Video files on this PC…")),
      h("div", { class: "divider" }, h("span", {}, "or from Twitch")),
      field("Channel", ch),
      field("Clipped by", by),
      field("From the", h("select", { onchange: (e) => set({ range: e.target.value }) }, HS.ranges.map((r) => h("option", { selected: r === HS.range }, r)))),
      h("div", { class: "fstack" }, h("label", {}, "Clips from"), (() => { const g = seg([["twitch", "People's clips", "The channel's Twitch clips, most viewed first."],
        ["vods", "Best of streams", "Listens to each stream and its chat to find the best moments, then downloads just those bits."],
        ["both", "Both", "Clips people made, plus the best moments nobody clipped."]], HS.source, (v) => set({ source: v })); g.classList.add("full"); return g; })()),
      h("div", { class: "row getrow" },
        HS.running ? h("button", { class: "btn big", onclick: () => act("home.stop") }, "■ Stop")
          : h("button", { class: "btn primary big", onclick: () => act("home.get") }, HS.best ? `⬇ Get the best ${HS.limit}` : `⬇ Get up to ${HS.limit}`),
        h("div", { class: "gettoggles" },
          toggle("and post them", HS.and_post, (v) => set({ and_post: v }), "Post each new reel to the accounts ticked under Upload"),
          toggle("then review them", HS.then_review, (v) => set({ then_review: v }), "Open Review when the new clips are in: keep or skip each, pick its look, post the kept ones"))),
      h("button", { class: "linkish", onclick: () => { more = !more; store.set("homeMore", more); drawGet(); } }, (more ? "▾ " : "▸ ") + "More options"),
      more ? h("div", { class: "moreopts" },
        field("", toggle("Pick the best ones for me", HS.best, (v) => set({ best: v }))),
        field("Up to", num(HS.limit, (v) => set({ limit: v })), h("span", { class: "muted" }, "new clips each time")),
        !vods ? field("At least", num(HS.min_views, (v) => set({ min_views: v }), 5), h("span", { class: "muted" }, "views"))
          : field("Best", num(HS.top, (v) => set({ top: v }), 3), h("span", { class: "muted" }, "moments per stream")),
        field("My name", (() => { const i = h("input", { type: "text", value: HS.me, placeholder: "your Twitch name", style: { width: "9em" } }); i.onchange = () => set({ me: i.value }); return i; })(),
          toggle("Only mine", HS.only_me, (v) => set({ only_me: v }), "Only clips you made yourself")),
        field("Check itself", h("select", { onchange: (e) => set({ auto: e.target.value }) }, HS.autos.map((a) => h("option", { selected: a === HS.auto }, a))))) : null,
      h("div", { class: "row", style: { marginTop: "10px" } },
        h("button", { class: "ghost", onclick: () => finderModal(HS.channel, { "Last hour": 1, "Last 6 hours": 6, "Last 24 hours": 24, "Last 3 days": 72, "Last 7 days": 168, "Last 14 days": 336, "Last 30 days": 720, "Last 90 days": 2160 }[HS.range]) }, "🔎 Look for clips…"),
        h("button", { class: "ghost", onclick: () => act("home.stream_clips") }, "📺 Clips from my stream…")),
      HS.detail ? h("div", { class: "muted small" }, HS.detail) : null);
  }
  get("/api/home").then((x) => { HS = x; drawGet(); loadStreams(); });

  // ---- whole streams
  let VODS = [], pick = null, vodErr = "";
  async function loadStreams() {
    fill(streams, h("h3", {}, "Whole streams", h("span", { class: "grow" }), h("button", { class: "ghost small", onclick: loadStreams }, "↻")),
      h("div", { class: "muted small" }, "Loading the channel's streams…"));
    try {
      const r = await get("/api/streams?channel=" + encodeURIComponent(HS ? HS.channel : ""));
      VODS = r.vods || []; vodErr = r.error || "";
    } catch (e) { VODS = []; vodErr = "Couldn't reach Twitch - try ↻ in a moment."; }
    drawStreams();
  }
  const hm = (s) => { s = Math.round(s || 0); const hh = Math.floor(s / 3600), mm = Math.round((s % 3600) / 60); return hh ? `${hh} h ${mm} min` : `${mm} min`; };
  async function listenOk(v, what) {
    if (v.scanned) return true;
    const hrs = (v.duration || 0) / 3600;
    return ask("Listen to the whole stream?", `${what} needs to listen to the whole stream first.\n\n"${(v.title || "").slice(0, 60)}" is ${hm(v.duration)} long, so that's about ${Math.max(10, Math.round(hrs * 75))} MB of sound to download and a few minutes of listening (the video isn't downloaded). It only happens once per stream.`, "Go ahead");
  }
  function drawStreams() {
    const list = h("div", { class: "vods" });
    if (!VODS.length) list.append(h("div", { class: "muted small" }, vodErr ? vodErr : HS && HS.channel ? "No streams found for this channel (VODs may be turned off)." : "Type a Twitch channel above to see its streams."));
    for (const v of VODS) {
      const row = h("div", { class: "vod" + (pick && pick.id === v.id ? " sel" : ""), onclick: () => { pick = v; drawStreams(); }, ondblclick: async () => { if (await listenOk(v, "Reviewing it")) act("streams.review", { vod: v, tab: "best" }); } },
        h("div", { class: "t", title: v.title }, v.title || "Stream"),
        h("div", { class: "m" }, v.scanned ? "✓ listened" : ""),
        h("div", { class: "m" }, [v.when || v.date || "", hm(v.duration), v.views ? v.views + " views" : ""].filter(Boolean).join(" · ")));
      list.append(row);
    }
    let n = store.get("findN", 5), flen = store.get("findLen", "short");
    const nIn = h("select", { title: "How many moments to find", onchange: (e) => { store.set("findN", +e.target.value); drawStreams(); } },
      [3, 5, 8, 10, 15].map((k) => h("option", { value: k, selected: k === n }, `${k} moments`)));
    const lenIn = h("select", { title: "How long each clip should be", onchange: (e) => store.set("findLen", e.target.value) },
      FIND_LENS.map(([k, l]) => h("option", { value: k, selected: k === flen }, l)));
    const topicIn = h("input", { type: "search", class: "topic-in", placeholder: "About… (optional)", value: store.get("findTopic", ""),
      title: "Only moments about this, e.g. \"the boss fight\" or \"when chat trolls him\". Leave empty for the best of everything.",
      oninput: (e) => store.set("findTopic", e.target.value) });
    const need = async (what) => { if (!pick) { toast("Pick a stream first"); return false; } return listenOk(pick, what); };
    fill(streams, 
      h("h3", {}, "Whole streams", h("span", { class: "grow" }), h("button", { class: "ghost small", title: "Look again", onclick: loadStreams }, "↻")),
      list,
      h("div", { class: "row", style: { marginTop: "10px" } },
        h("button", { class: "btn", onclick: async () => (await need("Reviewing it")) && act("streams.review", { vod: pick, tab: "best" }) }, "Review it"),
        h("button", { class: "btn", onclick: async () => (await need("Finding laughs and TTS")) && act("streams.review", { vod: pick, tab: "tts" }) }, "😂 Laughs & TTS"),
      ),
      h("div", { class: "row findrow" },
        h("button", { class: "btn primary", onclick: async () => { if (await need("Finding the best moments")) { toast("Finding the best moments - progress shows below, and they appear in My clips"); await act("streams.find", { vod: pick, n: parseInt(nIn.value) || 5, length: lenIn.value, topic: topicIn.value.trim() }); } } }, "⭐ Find the best"), nIn, lenIn, topicIn),
      findProg);
    drawFindProg(S.snap);
  }
  // getting clips (Get the best / Find the best) shows its progress right here, not only in the strip at the bottom
  function drawFindProg(snap) {
    const j = snap && (snap.jobs || []).find((x) => x.lane === "import");
    findProg.classList.toggle("hidden", !j);
    if (!j) return;
    const known = j.progress > 0.001;
    fill(findProg,
      h("div", { class: "fp-top" }, h("span", { class: "fp-t" }, j.status === "running" ? j.title : j.title + " - waiting"), h("span", { class: "grow" }),
        h("span", { class: "muted small" }, known ? Math.round(j.progress * 100) + "%" : ""),
        h("button", { class: "ghost small", title: "Stop", onclick: () => act("jobs.cancel", { id: j.id }) }, "Stop")),
      h("div", { class: "act-bar" + (known ? "" : " spin") }, h("div", { class: "act-fill", style: { width: Math.round(j.progress * 100) + "%" } })),
      j.msg ? h("div", { class: "muted small fp-m" }, j.msg) : null);
  }

  // ---- my clips + player
  const clipsCard = h("div", { class: "card clips-card" });
  const playerCard = h("div", { class: "card playcard" });
  mid.append(clipsCard); right.append(playerCard);
  const player = new Player(playerCard, { emptyText: "Pick a clip in My clips to watch it here", onEmptyClick: () => toast("Pick a clip in My clips first") });
  // the look to watch clips in: the default (★) shows the reel as it's made; any other is drawn live from the clip
  // (ClipReel, like Look's "My clip"), so nothing is rendered - just to see it
  const lookSel = h("select", { class: "homelook", title: "Look" });
  const lookReel = new ClipReel(h("div"), player.va);
  let LOOKS = null, showing = "", lookSeq = 0, looksLoading = false;
  if (S.homeLook === undefined) { try { S.homeLook = sessionStorage.getItem("rs.homeLook") || null; } catch { S.homeLook = null; } }
  const lookNow = () => LOOKS && (LOOKS.looks.find((x) => x.letter === (S.homeLook || LOOKS.default)) || LOOKS.looks.find((x) => x.letter === LOOKS.default));
  function drawLooks() {
    const cur = lookNow();
    lookSel.classList.toggle("hidden", !cur);
    if (!cur) return;
    fill(lookSel, [...LOOKS.looks].sort((a, b) => (b.letter === LOOKS.default) - (a.letter === LOOKS.default)).map((x) =>
      h("option", { value: x.letter, selected: x.letter === cur.letter }, `${x.letter} · ${x.name}${x.letter === LOOKS.default ? " ★" : ""}`)));
  }
  async function loadLooks() {
    looksLoading = true;
    LOOKS = await get("/api/looks").catch(() => LOOKS);
    looksLoading = false;
    drawLooks();
  }
  lookSel.onchange = () => {
    S.homeLook = LOOKS && lookSel.value !== LOOKS.default ? lookSel.value : null;      // the ★ one: follow the default
    try { sessionStorage.setItem("rs.homeLook", S.homeLook || ""); } catch { /* not kept */ }
    const p = S.snap && S.snap.projects.find((x) => x.id === S.playing);
    if (p && player.item) showClip(p);
  };
  // a clip in the player: as made (the reel, or the original if it isn't made yet), or live in the look picked
  async function showClip(p) {
    const n = ++lookSeq, lk = lookNow(), other = !!lk && lk.letter !== LOOKS.default, ready = p.captions === "done";
    const keep = player.item && S.playing === p.id && showing !== "live" ? { t: player.sourceTime(), playing: !player.va.paused } : null;
    S.playing = p.id; S.lastReel = p.reel; S.lastCaps = p.captions;
    const plain = () => {
      showing = p.reel ? "reel" : "orig";
      playClip(player, p, { at: keep ? keep.t : null, badge: other ? `Look ${lk.letter} · ${lk.name} (once it has captions)` : "" });
      if (keep && !keep.playing) player.pause();
    };
    if (!ready || (!other && p.reel)) return plain();
    // the clip as it's made (no reel yet), or with the other look tried on a copy of it
    const [r] = await Promise.all([get(other ? `/api/lookclip?pid=${p.id}&look=${encodeURIComponent(JSON.stringify(lk.settings))}` : `/api/edit?pid=${p.id}`).catch(() => null), stylebook()]);
    if (n !== lookSeq || S.playing !== p.id || !wrap.isConnected) return;
    if (!r || r.none) return plain();
    if (r.chat && r.chat.scanning) setTimeout(() => { if (n === lookSeq && wrap.isConnected) showClip(p); }, 1500);   // still looking for its chat
    if (keep && (showing === "look" || showing === "now")) crossfade(lookReel);
    lookReel.setClip(r);
    lookReel.face = r.layout.face_box; lookReel.faceTrack = false;
    showing = other ? "look" : "now";
    const sub = clipSub(p);
    player.load({ src: withT("/proxy.mp4?pid=" + p.id), title: p.title, sub: other ? sub : "Live preview - the reel isn't made yet · " + sub,
      badge: other ? `Look ${lk.letter} · ${lk.name} (preview)` : "", at: keep ? keep.t : null,
      view: lookReel.root, clock: { segs: lookReel.segs, speed: +((r.edit || {}).speed) || 1 }, draw: (t) => lookReel.render(t) }, keep ? keep.playing : true);
  }
  loadLooks(); stylebook();
  const tbody = h("tbody");
  const filter = h("input", { type: "search", class: "clipsearch", placeholder: "Search" });
  filter.oninput = () => drawRows(S.snap);
  const actions = h("div", { class: "row clipacts" });
  let view = store.get("clipsView", "session");
  const viewBar = h("div", { class: "seg" });
  const sessNote = h("div", { class: "muted small sessnote" });
  const reviewBtn = h("button", { class: "btn small reviewgo hidden", title: "Watch each clip, keep or skip it, pick its look, then post the kept ones", onclick: () => reviewAt(S.sel.size === 1 ? [...S.sel][0] : "") });
  clipsCard.append(h("h3", {}, "🎞 My clips", viewBar, h("span", { class: "grow" }), lookSel, filter), sessNote,
    h("div", { class: "table-wrap" }, h("table", { class: "clipt" }, h("thead", {}, h("tr", {}, h("th", {}, "Clip"), h("th", {}, "Clipped by"), h("th", { class: "num" }, "Length"), h("th", {}, "State"))), tbody)),
    actions);
  const inSession = (p, snap) => (p.added || 0) >= (snap.session_start || 0);
  const closed = new Set(store.get("closedGroups", []));
  let rowsCache = [];
  function drawRows(snap) {
    if (!snap) return;
    const q = filter.value.trim().toLowerCase();
    const nS = snap.projects.filter((p) => inSession(p, snap)).length, nH = snap.projects.length - nS;
    fill(viewBar, [["session", `This session (${nS})`], ["history", `History (${nH})`]].map(([k, l]) =>
      h("button", { class: view === k ? "on" : "", onclick: () => { view = k; store.set("clipsView", k); drawRows(S.snap); } }, l)));
    const since = snap.session_start ? new Date(snap.session_start * 1000) : null;
    fill(sessNote, h("span", { class: "grow" }, view === "session"
      ? [`Clips added since ${since ? since.toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" }) : "you opened Chimpanzee"}. Older ones move to History. `,
        h("a", { onclick: async () => { if (await ask("Start a new session?", "The clips here move to History. Nothing is deleted.", "Start new session")) act("home.new_session"); } }, "Start a new session")]
      : "Every clip from before this session, newest first."), reviewBtn);
    // Review them →: the main way on from here once clips are in (new = not kept or skipped yet)
    const fresh = snap.projects.filter((p) => inSession(p, snap) && !p.review).length;
    reviewBtn.classList.toggle("hidden", !snap.projects.length);
    reviewBtn.classList.toggle("primary", fresh > 0);
    reviewBtn.textContent = fresh ? `Review ${fresh} new clip${fresh === 1 ? "" : "s"} →` : "Review them →";
    const rows = snap.projects.filter((p) => (view === "session") === inSession(p, snap) && (!q || (p.title + " " + p.by + " " + p.game).toLowerCase().includes(q)));
    rowsCache = rows;
    fill(tbody);
    let group = null;
    if (!rows.length) tbody.append(h("tr", {}, h("td", { colspan: 4, class: "muted empty-cell" }, q ? "Nothing matches." : view === "session" ? "No clips this session yet - paste a link or press Get." : "No older clips.")));
    for (const p of rows) {
      if (view === "history" && p.group !== group) {
        group = p.group;
        const g = group;
        tbody.append(h("tr", { class: "group", onclick: () => { closed.has(g) ? closed.delete(g) : closed.add(g); store.set("closedGroups", [...closed]); drawRows(S.snap); } },
          h("td", { colspan: 4 }, (closed.has(g) ? "▸ " : "▾ ") + (g || "Clips"))));
      }
      if (view === "history" && closed.has(p.group)) continue;
      const tr = h("tr", { class: "clip" + (S.sel.has(p.id) ? " sel" : ""), "data-id": p.id },
        h("td", { title: p.title }, p.title), h("td", {}, p.by || "", p.score != null ? scorePill(p.score, p.parts) : null), h("td", { class: "num" }, p.dur ? fmt(p.dur).replace(/\.\d$/, "") : ""),
        h("td", { class: p.tag || "", title: [p.posted, p.stats ? (statText(p.stats) || p.stats.error || "") + (p.stats.when ? ` (checked ${agoT(p.stats.when)})` : "") : ""].filter(Boolean).join("\n") },
          p.state + (p.posted ? "  " + p.posted : ""), p.stats && p.stats.views != null ? h("span", { class: "stat-sm" }, `▶ ${shortN(p.stats.views)}`) : null));
      tr.addEventListener("click", (e) => pickRow(p, e));
      tr.addEventListener("dblclick", () => { player.pause(); reviewAt(p.id); });
      tbody.append(tr);
    }
    drawActions();
  }
  function pickRow(p, e) {
    if (e.ctrlKey || e.metaKey) { S.sel.has(p.id) ? S.sel.delete(p.id) : S.sel.add(p.id); }
    else if (e.shiftKey && S.last) {
      const ids = rowsCache.map((x) => x.id), a = ids.indexOf(S.last), b = ids.indexOf(p.id);
      for (const id of ids.slice(Math.min(a, b), Math.max(a, b) + 1)) S.sel.add(id);
    } else { S.sel = new Set([p.id]); if (S.playing !== p.id || !player.item) showClip(p); }
    S.last = p.id;
    for (const tr of tbody.querySelectorAll("tr.clip")) tr.classList.toggle("sel", S.sel.has(tr.dataset.id));
    drawActions();
  }
  const selected = () => (S.snap ? S.snap.projects.filter((p) => S.sel.has(p.id)) : []);
  async function remove() {
    const ps = selected(); if (!ps.length) return;
    if (!(await ask("Remove from My clips?", ps.length === 1 ? `"${ps[0].title}" is taken off the list. Its files stay in your folder.` : `${ps.length} clips are taken off the list. Their files stay in your folder.`, "Remove"))) return;
    if (ps.some((p) => p.id === S.playing)) { lookSeq++; showing = ""; player.clear(); }
    await act("clip.remove", { pids: ps.map((p) => p.id) });
    S.sel.clear();
  }
  function drawActions() {
    const ps = selected(), p = ps.length === 1 ? ps[0] : null;
    const b = (label, fn, tip, cls = "btn") => h("button", { class: cls, title: tip || "", disabled: !p, onclick: fn }, label);
    fill(actions, 
      h("button", { class: "btn primary", title: "Keep or skip, pick the look, post (double-click a clip does this too)", disabled: !S.snap || !S.snap.projects.length, onclick: () => { player.pause(); reviewAt(p ? p.id : ""); } }, "✓ Review"),
      b(p && p.reel ? "🎬 Make again" : "🎬 Make the reel", () => act(p.reel || p.captions === "done" ? "clip.render" : "clip.captions", { pid: p.id }), "Make (or remake) the reel with its look"),
      b("👁 Preview", () => { lookSeq++; showing = "live"; playClip(player, p, { live: true }); }, "Watch the reel straight away without saving it (lower quality)"),
      b("📤 Post…", () => postModal([p.id])),
      p && p.posts.length ? b(p.posts.some((x) => x.status === "failed") ? "⚠ Posts" : p.posts.some((x) => x.status === "unconfirmed") ? "❔ Posts" : "⏲ Posts", () => postsModal(p.id), "Try failed posts again, or cancel ones that are waiting for their time") : null,
      b("🧪 A/B…", () => abPostModal(p.id), "A/B test: post it to several channels, each in its own look and with its own title"),
      b("Editor", () => editAt(p.id, S.playing === p.id ? player : null), "Advanced: trim it, move the crop boxes, fix the captions", "ghost adv"),
      b("⇆", () => { S.navArgs = { compare: { pid: p.id, mode: "looks" } }; go("clips", "look"); }, "Compare: see it in every look side by side", "ghost"),
      b("📁", () => act("clip.folder", { pid: p.id }), "Show in folder", "ghost"),
      h("span", { style: { flex: 1 } }),
      ps.length > 1 ? h("span", { class: "muted small" }, `${ps.length} picked`) : null,
      h("button", { class: "ghost", disabled: !ps.length, title: "Remove from My clips (Delete)", onclick: remove }, "🗑"));
  }
  let rowsKey = "";
  const off = onSnap((snap) => {
    // My clips is only redrawn when a clip changed (live updates come every second while something's working)
    const k = JSON.stringify([view, filter.value, snap.session_start, snap.projects]);
    if (k !== rowsKey) { rowsKey = k; drawRows(snap); }
    drawFindProg(snap);
    // the clip being watched: its reel just finished (switch to it), or its captions (now it can be shown in a look)
    const cur = snap.projects.find((p) => p.id === S.playing);
    if (cur && player.item && ((cur.reel && cur.reel !== S.lastReel && (showing === "orig" || showing === "now")) ||
      (cur.captions === "done" && S.lastCaps !== "done" && showing === "orig"))) showClip(cur);
    if (cur) { S.lastReel = cur.reel; S.lastCaps = cur.captions; }
    // the default look changed somewhere else: follow it (unless another one is picked here)
    if (LOOKS && !looksLoading && snap.default_look && snap.default_look !== LOOKS.default)
      loadLooks().then(() => { const p = S.snap && S.snap.projects.find((x) => x.id === S.playing); if (p && player.item && showing !== "live" && wrap.isConnected) showClip(p); });
  });
  const keys = (e) => {
    if (S.page !== "clips" || S.sub !== "home" || e.target.closest("input,select,textarea")) return;
    if (e.key === "Delete") { remove(); return; }
    if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !e.shiftKey && document.activeElement !== player.stage) {
      const ids = rowsCache.map((x) => x.id); const i = ids.indexOf(S.last);
      const p = rowsCache[Math.max(0, Math.min(ids.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))];
      if (p) { e.preventDefault(); pickRow(p, {}); }
      return;
    }
    if (document.activeElement !== player.stage) player.key(e);
  };
  document.addEventListener("keydown", keys);
  return () => { off(); document.removeEventListener("keydown", keys); player.clear(); };
};


// ------------------------------------------------------------------------------------------- Edit
const FACE_C = "#FFD400", GAME_C = "#00C8FF", COVER_C = "#FF4040", CHAT_C = "#3DDC84";
const SHORT_LAYOUT = { split_top: "Face on top", split_bottom: "Game on top", face_bubble: "Face bubble", cam_only: "Facecam only", gameplay_only: "Gameplay only" };
PAGES.edit = (el) => {
  let E = null, t = 0, peaks = [], playing = false, hover = false, dragBox = null, dirtyFocus = false;
  let tab = store.get("editTab", "layout");
  if (tab === "fx") tab = "layout";       // the Effects tab is gone
  let postStyle = null;
  act("post.style", {}).then((r) => { postStyle = r; if (tab === "post") drawTabs(); });
  const pidNow = () => store.get("editPid", "") || S.playing || (S.snap && S.snap.projects[0] && S.snap.projects[0].id) || "";
  let pid = pidNow();
  const wrap = h("div", { class: "edit" }); el.append(wrap);
  const head = h("div", { class: "card ehead" });
  const srcCard = h("div", { class: "card esrc" });
  const prevCard = h("div", { class: "card eprev" });
  const tabsCard = h("div", { class: "card etabs" });
  wrap.append(head, tabsCard, srcCard, prevCard);

  // ---- source: the clip itself (the browser plays it), with the crop boxes drawn over it
  const box = h("div", { class: "srcbox" });
  const frame = h("div", { class: "frame" });
  const video = h("video", { preload: "auto", playsinline: true });
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  const prep = h("div", { class: "prep" }, "Getting the clip ready to scrub…");
  const srcPlay = h("div", { class: "srcplay" });     // shown over a paused picture: click anywhere on it to play
  frame.append(video, svg, srcPlay); box.append(frame, prep);
  video.addEventListener("loadeddata", () => prep.classList.add("hidden"));
  video.addEventListener("error", () => { prep.textContent = "Couldn't load the clip."; });
  const tl = h("canvas", { class: "timeline" });
  const capInput = h("input", { type: "text", class: "capedit hidden", spellcheck: "true", "aria-label": "Caption word" });
  const tlWrap = h("div", { class: "tlwrap" }, tl, capInput);
  const capHint = h("div", { class: "muted small caphint" }, "Captions: click a word to fix it · drag its edges to retime, its middle to move · N adds a word · right-drag ↕ zooms");
  const tlBarSlot = h("div", {});
  const transport = h("div", { class: "row transport" });
  fill(srcCard, h("h3", {}, "Source clip", h("span", { class: "muted small" }, "drag the yellow box onto the face, the blue box over the gameplay, the green box over the chat · drag a corner to resize (Shift keeps the shape)"), h("span", { class: "grow" }), h("button", { class: "pill keysbtn", title: "Every key and mouse move in the Editor (?)", onclick: () => editorKeys() }, "⌨ keys")), box, tlBarSlot, tlWrap, capHint, transport);
  new ResizeObserver(() => fit()).observe(box);
  function fit() {
    if (!E) return;
    const W = box.clientWidth, H = box.clientHeight, k = Math.min(W / E.w, H / E.h);
    frame.style.width = Math.floor(E.w * k) + "px"; frame.style.height = Math.floor(E.h * k) + "px";
    drawTimeline(); drawBoxes();
  }

  // ---- reel preview: drawn live from the source video (same frame, no waiting), or the real render playing
  const pbox = h("div", { class: "pbox" });
  const reel = new ClipReel(pbox, video);
  const pnote = h("div", { class: "muted small", style: { textAlign: "center" } }, "");
  const player = new Player(h("div"), { emptyText: "" });
  let reelPlaying = false;
  let sel = null;
  const playReel = h("button", { class: "btn", title: "Make the real reel with sound (not saved) - takes a moment to start", onclick: () => toggleReel() }, "▶ Exact preview");
  const LIVE_NOTE = "Live preview - plays along with the clip. ▶ Exact preview makes the real reel with sound.";
  fill(prevCard, h("h3", {}, "Reel preview", h("span", { class: "grow" }), playReel), pbox, pnote);
  pnote.textContent = LIVE_NOTE;
  stylebook();     // the caption fonts
  function toggleReel() {
    if (!E) return;
    reelPlaying = !reelPlaying;
    playReel.textContent = reelPlaying ? "■ Back to live preview" : "▶ Exact preview";
    if (reelPlaying) {
      video.pause();
      fill(pbox, player.root);
      player.load({ src: withT(`/live.mp4?pid=${E.id}&r=${Date.now()}`), live: true, title: "", sub: "", duration: E.reel_len,
        liveFrom: (t) => withT(`/live.mp4?pid=${E.id}&from=${t.toFixed(2)}&r=${Date.now()}`) }, true);
      pnote.textContent = "The real reel with sound - captions, cuts and all (not saved).";
    } else { player.clear(); fill(pbox, reel.root); pnote.textContent = LIVE_NOTE; reel.fit(); drawReel(); }
  }
  // the reel at the playhead: straight from the video on screen, so it's always the same frame
  function drawReel() {
    if (!E || reelPlaying) return;
    reel.E = E;           // the boxes as they are this moment (a drag changes them before the server hears)
    reel.face = faceNow(); reel.faceTrack = !!(E.layout.face_follow && E.layout.face_path && !E.layout.face_manual);
    reel.render(video.readyState >= 2 ? video.currentTime : t);
  }
  function setReel() { if (E) { reel.setClip(E); drawOverlay(); drawReel(); } }
  video.addEventListener("seeked", () => drawReel());
  video.addEventListener("loadeddata", () => drawReel());
  if (video.requestVideoFrameCallback) {      // a new frame on screen: draw the reel from it at once
    const onFrame = () => { if (!el.isConnected) return; drawReel(); video.requestVideoFrameCallback(onFrame); };
    video.requestVideoFrameCallback(onFrame);
  }

  // ---- loading a clip
  async function open(id) {
    if (!id) { E = null; drawAll(); return; }
    pid = id; store.set("editPid", id);
    sel = null; zoom = 1; view0 = 0;
    // start the video and the sound wave straight away, alongside asking for the clip's settings
    const at = store.get("editAt", null); store.set("editAt", null);
    prep.classList.remove("hidden"); prep.textContent = "Getting the clip ready to scrub…";
    video.src = withT("/proxy.mp4?pid=" + id);
    peaks = []; get("/api/wave?pid=" + id).then((r) => { if (pid === id) { peaks = r.peaks || []; drawTimeline(); } }).catch(() => { });
    E = await act("edit.open", { pid: id });
    if (!E || pid !== id) { drawAll(); return; }
    // carry on from where it was being watched (Home or Review), else just after the start
    t = at && at.pid === id && at.t != null ? Math.max(0, Math.min(E.dur - 0.05, at.t)) : Math.min(E.dur, (E.trim[0] || 0) + Math.min(1, E.dur / 3));
    video.currentTime = t;
    drawAll(); fit();
  }
  async function change(changes) {
    const r = await act("edit.set", { pid: E.id, changes });
    if (r) { E = r; drawAll(); }
  }

  // ---- header
  function drawHead() {
    const projects = S.snap ? S.snap.projects : [];
    const pick = h("select", { onchange: (e) => open(e.target.value), style: { maxWidth: "300px" } },
      projects.map((p) => h("option", { value: p.id, selected: E && p.id === E.id }, (p.edited ? "✓ " : "") + p.title)));
    const i = E ? projects.findIndex((p) => p.id === E.id) : -1, nDone = projects.filter((p) => p.edited).length;
    const u = h("button", { class: "ghost", title: "Undo (Ctrl+Z)", disabled: !E || !E.undo, onclick: () => undo("edit.undo") }, "↶");
    const r = h("button", { class: "ghost", title: "Redo (Ctrl+Y)", disabled: !E || !E.redo, onclick: () => undo("edit.redo") }, "↷");
    fill(head, h("div", { class: "row", style: { margin: 0 } }, h("b", {}, "Editing"),
      h("button", { class: "ghost", title: "Previous clip ([ or Page Up)", disabled: i <= 0, onclick: () => stepClip(-1) }, "◀"), pick,
      h("button", { class: "ghost", title: "Next clip (] or Page Down)", disabled: i < 0 || i >= projects.length - 1, onclick: () => stepClip(1) }, "▶"),
      E ? h("span", { class: "muted small", title: "Clips marked done" }, `${i + 1} of ${projects.length} · ${nDone} done`) : null,
      E ? h("button", { class: "btn small" + (E.done ? " on" : ""), title: E.done ? "Marked done - click to unmark" : "Mark done and go to the next clip (Ctrl+Enter)", onclick: () => E.done ? change({ done: false }) : doneNext() }, E.done ? "✓ Done" : "Done → next") : null,
      h("button", { class: "ghost small", disabled: !E, title: "Copy this clip's layout, chat, look and timing onto the next clips", onclick: () => applyModal() }, "⇉ Apply to next…"),
      u, r, h("span", { class: "grow" }),
      h("button", { class: "btn", disabled: !E, title: "Make 5 seconds from the playhead to check it", onclick: () => act("edit.test_render", { pid: E.id, t }) }, "Test render (5 s)"),
      h("button", { class: "btn", disabled: !E, title: "Post this clip to several channels, each in its own look, with its own title", onclick: () => abPostModal(E.id) }, "A/B test…"),
      h("button", { class: "btn", disabled: !E, onclick: () => postModal([E.id]) }, "Post…"),
      h("button", { class: "btn primary", disabled: !E, onclick: () => { act("clip.render", { pid: E.id }); toast("Making the reel - it shows in the activity bar"); } }, "🎬 Make the reel")));
  }
  async function undo(a) { if (capEdit) closeCap(); const r = await act(a, { pid: E.id }); if (r) { E = r; drawAll(); } }

  // ---- boxes over the source
  function faceNow() {
    const L = E.layout;
    if (L.face_follow && L.face_path && !L.face_manual) {
      const [w, hh, path] = L.face_path;
      let best = path[0];
      for (const q of path) if (Math.abs(q[0] - t) < Math.abs(best[0] - t)) best = q;
      return [best[1], best[2], w, hh];
    }
    return L.face_box;
  }
  function boxes() {
    const L = E.layout, out = [];
    if (L.type !== "gameplay_only" && L.face_box) out.push({ name: "face", color: FACE_C, label: "FACE" + (L.face_follow && L.track ? " (follows movement)" : ""), r: faceNow(), aspect: E.aspect.face });
    if (L.game_box && L.type !== "cam_only") out.push({ name: "game", color: GAME_C, label: "GAMEPLAY", r: L.game_box, aspect: E.aspect.game });
    if (E.cover) out.push({ name: "cover", color: COVER_C, label: "OLD CAPTIONS", r: E.cover, aspect: null });
    const C = E.chat || {};
    if (C.box) out.push({ name: "chat", color: CHAT_C, label: C.on ? "CHAT" : "CHAT · off", r: C.box, aspect: null, dim: !C.on,
      seen: C.on && C.seen && C.seen[3] !== C.box[3] ? C.seen : null });
    return out;
  }
  const el2 = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
  function drawBoxes() {
    svg.replaceChildren();
    if (!E) return;
    svg.setAttribute("viewBox", `0 0 ${E.w} ${E.h}`);
    if (!frame.clientWidth) return;
    const sc = E.w / frame.clientWidth;      // source px per screen px
    if (hover || dragBox) E.regions.forEach((rg, i) => {
      if (rg.kind === "cam") return;
      const [x, y, w, hh] = rg.rect, chosen = E.layout.game_region === i;
      svg.append(el2("rect", { x: x + 3 * sc, y: y + 3 * sc, width: Math.max(1, w - 6 * sc), height: Math.max(1, hh - 6 * sc), fill: "none", stroke: chosen ? GAME_C : "#fff", "stroke-width": sc, "stroke-dasharray": `${4 * sc} ${4 * sc}` }));
      const tx = el2("text", { x: x + w - 8 * sc, y: y + hh - 8 * sc, fill: "#fff", "font-size": 11 * sc, "text-anchor": "end", "font-weight": 700 }); tx.textContent = rg.label; svg.append(tx);
    });
    for (const b of boxes()) {
      const [x, y, w, hh] = b.r;
      if (b.dim) {          // the chat when it's left out of the reel: just a faint outline
        const g = el2("g", { opacity: 0.55, "pointer-events": "none" });
        g.append(el2("rect", { x, y, width: w, height: hh, fill: "none", stroke: b.color, "stroke-width": 1.5 * sc, "stroke-dasharray": `${6 * sc} ${5 * sc}` }));
        const tx = el2("text", { x: x + 7 * sc, y: y + 17 * sc, fill: b.color, "font-size": 12 * sc, "font-weight": 800, style: "paint-order: stroke", stroke: "#000", "stroke-width": 3 * sc }); tx.textContent = b.label;
        g.append(tx); svg.append(g);
        continue;
      }
      const g = el2("g", { class: "bx", "data-n": b.name });
      g.append(el2("rect", { x, y, width: w, height: hh, fill: "transparent", stroke: "#000", "stroke-width": 4 * sc, "data-m": "move" }));
      g.append(el2("rect", { x, y, width: w, height: hh, fill: "transparent", stroke: b.color, "stroke-width": 2 * sc, "data-m": "move", style: "cursor: move" }));
      for (const [cn, cx, cy] of [["nw", x, y], ["ne", x + w, y], ["sw", x, y + hh], ["se", x + w, y + hh]])
        g.append(el2("rect", { x: cx - 6 * sc, y: cy - 6 * sc, width: 12 * sc, height: 12 * sc, fill: b.color, stroke: "#000", "stroke-width": sc, "data-m": cn, style: `cursor: ${cn === "nw" || cn === "se" ? "nwse" : "nesw"}-resize` }));
      for (const [cn, cx, cy] of [["n", x + w / 2, y], ["s", x + w / 2, y + hh], ["w", x, y + hh / 2], ["e", x + w, y + hh / 2]])
        g.append(el2("rect", { x: cx - (cn === "n" || cn === "s" ? 9 : 4) * sc, y: cy - (cn === "n" || cn === "s" ? 4 : 9) * sc, width: (cn === "n" || cn === "s" ? 18 : 8) * sc, height: (cn === "n" || cn === "s" ? 8 : 18) * sc,
          fill: b.color, stroke: "#000", "stroke-width": sc, rx: 2 * sc, "data-m": cn, style: `cursor: ${cn === "n" || cn === "s" ? "ns" : "ew"}-resize` }));
      if (b.aspect && Math.abs(w / hh - b.aspect) / b.aspect > 0.03 && (b.name !== "game" || E.layout.game_mode !== "fit_blur")) {
        // the box's shape differs from its place in the reel: show what will be seen (the rest is trimmed)
        const iw = Math.min(w, hh * b.aspect), ih = Math.min(hh, w / b.aspect);
        g.append(el2("rect", { x: x + (w - iw) / 2, y: y + (hh - ih) / 2, width: iw, height: ih, fill: "none", stroke: b.color, "stroke-width": sc, "stroke-dasharray": `${5 * sc} ${4 * sc}`, opacity: 0.8, "pointer-events": "none" }));
      }
      if (b.seen) {   // a tall chat: the reel shows its newest messages (the bottom part)
        const [sx2, sy2, sw2, sh2] = b.seen;
        g.append(el2("rect", { x: sx2, y: sy2, width: sw2, height: sh2, fill: "none", stroke: b.color, "stroke-width": sc, "stroke-dasharray": `${5 * sc} ${4 * sc}`, opacity: 0.8, "pointer-events": "none" }));
      }
      const tx = el2("text", { x: x + 7 * sc, y: y + 17 * sc, fill: b.color, "font-size": 12 * sc, "font-weight": 800, "pointer-events": "none", style: "paint-order: stroke", stroke: "#000", "stroke-width": 3 * sc }); tx.textContent = b.label;
      g.append(tx); svg.append(g);
    }
  }
  const toSrc = (e) => { const r = svg.getBoundingClientRect(); return [(e.clientX - r.left) / r.width * E.w, (e.clientY - r.top) / r.height * E.h]; };
  svg.addEventListener("pointerdown", (e) => {
    const m = e.target.getAttribute && e.target.getAttribute("data-m");
    if (!E) return;
    if (!m) { srcClick = [e.clientX, e.clientY]; return; }
    const name = e.target.parentNode.getAttribute("data-n");
    const b = boxes().find((x) => x.name === name);
    dragBox = { name, mode: m, start: toSrc(e), box: [...b.r], aspect: b.aspect, cur: [...b.r] };   // aspect kept only while Shift is held
    svg.setPointerCapture(e.pointerId); e.preventDefault();
  });
  svg.addEventListener("pointermove", (e) => {
    if (!dragBox) return;
    const [mx, my] = toSrc(e), d = dragBox, [x, y, w, hh] = d.box;
    let nb;
    if (d.mode === "move") nb = [Math.min(Math.max(0, x + mx - d.start[0]), E.w - w), Math.min(Math.max(0, y + my - d.start[1]), E.h - hh), w, hh];
    else if (d.mode.length === 1) {          // one edge: only that side moves
      if (d.mode === "n") { const ny = Math.max(0, Math.min(my, y + hh - 32)); nb = [x, ny, w, y + hh - ny]; }
      else if (d.mode === "s") nb = [x, y, w, Math.max(32, Math.min(my, E.h) - y)];
      else if (d.mode === "w") { const nx = Math.max(0, Math.min(mx, x + w - 32)); nb = [nx, y, x + w - nx, hh]; }
      else nb = [x, y, Math.max(32, Math.min(mx, E.w) - x), hh];
    } else {
      const ax = d.mode.includes("w") ? x + w : x, ay = d.mode.includes("n") ? y + hh : y;
      let nw = Math.max(32, Math.abs(mx - ax)), nh = Math.max(32, Math.abs(my - ay));
      const lock = e.shiftKey && d.aspect;
      if (lock) { if (nw / nh > d.aspect) nh = nw / d.aspect; else nw = nh * d.aspect; }
      const maxw = d.mode.includes("w") ? ax : E.w - ax, maxh = d.mode.includes("n") ? ay : E.h - ay;
      if (nw > maxw) { nw = maxw; if (lock) nh = nw / d.aspect; }
      if (nh > maxh) { nh = maxh; if (lock) nw = nh * d.aspect; }
      nb = [d.mode.includes("w") ? ax - nw : ax, d.mode.includes("n") ? ay - nh : ay, nw, nh];
    }
    d.cur = nb.map(Math.round);
    if (d.name === "face") { E.layout.face_box = d.cur; E.layout.face_follow = false; E.layout.face_manual = true; }
    else if (d.name === "game") E.layout.game_box = d.cur; else if (d.name === "chat") { E.chat.box = d.cur; E.chat.seen = seenOf(d.cur); } else E.cover = d.cur;
    drawBoxes(); drawReel();
  });
  // a plain click on the picture (not a drag of a box) plays / pauses; a double-click picks a window instead
  let srcClick = null, clickTimer = 0;
  const clickPlay = () => { clearTimeout(clickTimer); clickTimer = setTimeout(() => togglePlay(), 230); };
  svg.addEventListener("pointerup", (e) => {
    if (!dragBox) { if (srcClick && Math.hypot(e.clientX - srcClick[0], e.clientY - srcClick[1]) < 5) clickPlay(); srcClick = null; return; }
    const d = dragBox; dragBox = null;
    if (JSON.stringify(d.cur) !== JSON.stringify(d.box)) change({ [{ face: "face_box", game: "game_box", chat: "chat_box" }[d.name] || "cover_rect"]: d.cur });
    else if (d.mode === "move") clickPlay();
  });
  svg.addEventListener("dblclick", (e) => {
    clearTimeout(clickTimer);
    if (!E) return;
    const [sx, sy] = toSrc(e);
    const hits = E.regions.map((r, i) => [r, i]).filter(([r]) => r.kind !== "cam" && r.rect[0] <= sx && sx <= r.rect[0] + r.rect[2] && r.rect[1] <= sy && sy <= r.rect[1] + r.rect[3]);
    if (!hits.length) { toast("No window found there - drag the blue box instead"); return; }
    hits.sort((a, b) => a[0].rect[2] * a[0].rect[3] - b[0].rect[2] * b[0].rect[3]);
    change({ game_region: hits[0][1] });
  });
  frame.addEventListener("mouseenter", () => { hover = true; drawBoxes(); });
  frame.addEventListener("mouseleave", () => { hover = false; drawBoxes(); });

  // ---- timeline: lanes for the clip's pieces (with the sound) and the captions.
  // Zoom by holding the right mouse button and moving up / down (a quick right-click fits the whole clip); drag things around (they snap to words, cuts and the playhead; hold Alt to stop snapping).
  const PAD = 10, RUL = 16, VY = 19, CH = 30;
  let TLH = 140, VH = 80, CY = 104;      // worked out from the canvas's height in drawTimeline
  let TLW = 600, zoom = 1, view0 = 0, snapLine = null;   // sel: {type: "piece", s, e}
  const span = () => E.dur / zoom;
  const tx = (s) => PAD + ((s - view0) / span()) * (TLW - 2 * PAD);
  const ts = (x) => Math.max(0, Math.min(E.dur, view0 + (x - PAD) / (TLW - 2 * PAD) * span()));
  const clampView = () => { view0 = Math.max(0, Math.min(E.dur - span(), view0)); };
  function setZoom(z, at) {
    if (!E) return;
    at = at == null ? t : at;
    const x = tx(at);
    zoom = Math.max(1, Math.min(60, z));
    view0 = at - (x - PAD) / (TLW - 2 * PAD) * span();
    clampView(); drawTimeline(); drawTlBar();
  }
  function follow() {        // keep the playhead in sight when zoomed in
    if (zoom <= 1) return;
    if (t < view0 || t > view0 + span()) { view0 = t - span() * 0.1; clampView(); }
  }
  function css(v) { return getComputedStyle(document.documentElement).getPropertyValue(v).trim() || "#888"; }
  const inPiece = (s) => E.pieces.find((p) => !p.cold && p.s <= s && s < p.e);
  function drawTimeline() {
    const W = tl.clientWidth || 600, dpr = window.devicePixelRatio || 1;
    TLW = W; TLH = tl.clientHeight || 140; CY = TLH - CH - 5; VH = CY - 4 - VY;
    if (tl.width !== Math.round(W * dpr) || tl.height !== Math.round(TLH * dpr)) { tl.width = Math.round(W * dpr); tl.height = Math.round(TLH * dpr); }
    const c = tl.getContext("2d"), H = TLH;
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    c.clearRect(0, 0, W, H);
    c.fillStyle = "#121318"; c.fillRect(0, 0, W, H);
    if (!E) return;
    clampView();
    const t0 = E.trim[0], t1 = E.trim[1] || E.dur, font = css("--font");
    // lanes
    c.fillStyle = "#171920"; c.fillRect(0, VY, W, VH); c.fillRect(0, CY, W, CH);
    // time ruler
    c.fillStyle = "#1b1d24"; c.fillRect(0, 0, W, RUL);
    const steps = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120];
    const step = steps.find((st) => (W - 2 * PAD) / (span() / st) >= 56) || 300;
    c.font = "10px " + font; c.textBaseline = "middle";
    for (let s0 = Math.floor(view0 / step) * step; s0 <= view0 + span() + 1e-6; s0 += step / 2) {
      if (s0 < -1e-6) continue;
      const x = Math.round(tx(s0)) + 0.5, major = Math.abs(s0 / step - Math.round(s0 / step)) < 1e-6;
      c.fillStyle = major ? "#7d8494" : "#454a57"; c.fillRect(x, major ? 10 : 12, 1, major ? 6 : 4);
      if (major) { c.fillStyle = "#9aa1b0"; c.fillText(fmt(s0).replace(/\.0$/, ""), x + 3, 6); }
    }
    // the pieces that make the reel (cut-out parts are hatched)
    const pcs = E.pieces.filter((p) => !p.cold);
    c.save(); c.beginPath(); c.rect(tx(t0), VY, tx(t1) - tx(t0), VH); c.clip();
    c.strokeStyle = "rgba(255,255,255,.06)"; c.lineWidth = 1;
    for (let x = tx(t0) - VH; x < tx(t1); x += 7) { c.beginPath(); c.moveTo(x, VY + VH); c.lineTo(x + VH, VY); c.stroke(); }
    c.restore();
    pcs.forEach((p, i) => {
      const x0 = tx(p.s), x1 = tx(p.e), on = sel && sel.type === "piece" && Math.abs(sel.s - p.s) < 1e-3;
      c.fillStyle = "#1a2433"; c.fillRect(x0 + 1, VY + 1, Math.max(1, x1 - x0 - 2), VH - 2);
      c.fillStyle = on ? "rgba(90,169,255,.42)" : "rgba(90,169,255,.2)";
      c.beginPath(); c.roundRect ? c.roundRect(x0 + 1, VY + 1, Math.max(1, x1 - x0 - 2), VH - 2, 4) : c.rect(x0 + 1, VY + 1, x1 - x0 - 2, VH - 2); c.fill();
      c.strokeStyle = on ? "#fff" : "rgba(90,169,255,.75)"; c.lineWidth = on ? 2 : 1; c.stroke();
      if (pcs.length > 1 && x1 - x0 > 18) { c.fillStyle = "rgba(255,255,255,.55)"; c.font = "bold 9px " + font; c.fillText(String(i + 1 + (E.edit.cold_open ? 1 : 0)), x0 + 4, VY + 8); }
    });
    // sound: bright inside the pieces, dim where it's cut
    const mid = VY + VH / 2 + 4, pw = Math.max(1, (W - 2 * PAD) / Math.max(1, peaks.length) * zoom);
    if (peaks.length) for (let i = 0; i < peaks.length; i++) {
      const s = i / peaks.length * E.dur;
      if (s < view0 - 1 || s > view0 + span() + 1) continue;
      const x = tx(s), a = peaks[i] * Math.max(17, VH / 2 - 6);
      c.fillStyle = inPiece(s) ? "#8fa3bd" : "#3c4250";
      c.fillRect(x, mid - a, pw, a * 2 || 1);
    }
    // the "best bit first" part (top of the clip lane)
    const co = E.edit.cold_open;
    if (co) {
      const x0 = tx(co[0]), x1 = tx(co[1]);
      c.fillStyle = "rgba(255,140,40,.35)"; c.fillRect(x0, VY, x1 - x0, 13);
      c.fillStyle = "#ff8c28"; c.fillRect(x0 - 1, VY, 3, 13); c.fillRect(x1 - 1, VY, 3, 13);
      c.font = "bold 9px " + font; c.fillStyle = "#ffd2a8"; c.textBaseline = "middle"; c.fillText("1 · PLAYS FIRST", x0 + 5, VY + 7);
    }
    // captions
    const col = Object.fromEntries(E.speakers.map((s) => [s.id, s.color]));
    c.font = "600 11px " + font; c.textBaseline = "alphabetic";
    const rr = (x, y, w, hh) => { c.beginPath(); c.roundRect ? c.roundRect(x, y, w, hh, 3) : c.rect(x, y, w, hh); };
    E.words.forEach((w, i) => {
      if (w.type !== "word") return;
      const x0 = tx(w.s), x1 = Math.max(x0 + 2, tx(w.e));
      if (x1 < 0 || x0 > W) return;
      const picked = sel && sel.type === "word" && sel.i === i;
      c.fillStyle = col[w.spk] || "#ddd"; c.globalAlpha = inPiece(w.s) || inPiece(w.e - 0.01) ? .9 : .28;
      rr(x0, CY + 2, x1 - x0, CH - 4); c.fill(); c.globalAlpha = 1;
      if (picked) {
        c.strokeStyle = "#fff"; c.lineWidth = 2; rr(x0 - 1, CY + 1, x1 - x0 + 2, CH - 2); c.stroke();
        c.fillStyle = "#fff"; c.fillRect(x0 - 1, CY + 7, 3, CH - 14); c.fillRect(x1 - 2, CY + 7, 3, CH - 14);
      }
      if (x1 - x0 > 22) { c.fillStyle = "#000"; c.save(); c.beginPath(); c.rect(x0, CY, x1 - x0, CH); c.clip(); c.fillText(w.w, x0 + 4, CY + CH / 2 + 4); c.restore(); }
    });
    if (capEdit && capEdit.isNew) {
      c.setLineDash([4, 3]); c.strokeStyle = "#fff"; c.lineWidth = 1.5; rr(tx(capEdit.s), CY + 2, Math.max(3, tx(capEdit.e) - tx(capEdit.s)), CH - 4); c.stroke(); c.setLineDash([]);
    }
    // lane names
    c.font = "bold 9px " + font; c.fillStyle = "rgba(255,255,255,.22)"; c.textBaseline = "middle";
    c.textAlign = "right";
    c.fillText("CLIP", W - 4, VY + VH - 7); c.fillText("CAPTIONS", W - 4, CY + CH / 2);
    c.textAlign = "left";
    // outside the trim
    c.fillStyle = "rgba(0,0,0,.62)";
    c.fillRect(0, RUL, Math.max(0, tx(t0)), H - RUL); c.fillRect(tx(t1), RUL, Math.max(0, W - tx(t1)), H - RUL);
    for (const x of [tx(t0), tx(t1)]) { c.fillStyle = FACE_C; c.fillRect(x - 2, RUL, 4, H - RUL); c.beginPath(); c.moveTo(x - 7, RUL); c.lineTo(x + 7, RUL); c.lineTo(x, RUL + 8); c.fill(); }
    if (snapLine != null) { c.fillStyle = "#7CFFB2"; c.fillRect(tx(snapLine) - 0.5, RUL, 1, H - RUL); }
    // playhead
    c.fillStyle = "#ff4d4d"; c.fillRect(tx(t) - 1, 0, 2, H); c.beginPath(); c.moveTo(tx(t) - 6, 0); c.lineTo(tx(t) + 6, 0); c.lineTo(tx(t), 8); c.fill();
    placeCap();
  }
  // snapping: to the playhead, the trim, pieces and words
  function snapT(s, e, skip = -1) {
    snapLine = null;
    if (e && e.altKey) return s;
    const pts = [t, E.trim[0], E.trim[1] || E.dur];
    for (const p of E.pieces) pts.push(p.s, p.e);
    E.words.forEach((w, i) => { if (w.type === "word" && i !== skip) pts.push(w.s, w.e); });
    let best = s, bd = 7 / (TLW - 2 * PAD) * span();
    for (const p of pts) { const d = Math.abs(p - s); if (d < bd) { bd = d; best = p; } }
    if (best !== s) snapLine = best;
    return best;
  }
  // what's under the pointer
  function hit(x, y) {
    const near = (s) => Math.abs(tx(s) - x) < 7;
    const co = E.edit.cold_open;
    if (y >= RUL && (near(E.trim[0]) || near(E.trim[1] || E.dur))) return { what: near(E.trim[0]) ? "start" : "end" };
    if (y >= CY && y < CY + CH) {
      const i = wordAt(x);
      if (i < 0) return { what: "cap" };
      const w = E.words[i], x0 = tx(w.s), x1 = tx(w.e), grip = Math.min(6, Math.max(2, (x1 - x0) / 3));
      return { what: x - x0 < grip ? "w_s" : x1 - x < grip ? "w_e" : "w_move", i };
    }
    if (y >= VY && y < VY + VH) {
      if (co && y < VY + 14) {
        if (near(co[0])) return { what: "co_s" };
        if (near(co[1])) return { what: "co_e" };
        if (x > tx(co[0]) && x < tx(co[1])) return { what: "co_move" };
      }
      const pcs = E.pieces.filter((p) => !p.cold);
      for (const p of pcs) {     // an edge next to a cut can be dragged to cut more or bring some back
        if (near(p.s) && !pcs.some((q) => Math.abs(q.e - p.s) < 1e-3)) return { what: "pedge", p, side: "s" };
        if (near(p.e) && !pcs.some((q) => Math.abs(q.s - p.e) < 1e-3)) return { what: "pedge", p, side: "e" };
      }
      const s = ts(x), p = pcs.find((q) => q.s <= s && s < q.e);
      if (p) return { what: "piece", p };
    }
    return { what: "seek" };
  }
  let tlDrag = null, tlDrag0 = null;
  // right button held: up zooms in, down zooms out, around the point where it was pressed
  let zoomDrag = null;
  tl.addEventListener("contextmenu", (e) => e.preventDefault());
  tl.addEventListener("pointerdown", (e) => {
    if (!E) return;
    const r = tl.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    if (e.button === 2) {
      e.preventDefault();
      zoomDrag = { y0: e.clientY, z0: zoom, at: ts(x), moved: false };
      tl.setPointerCapture(e.pointerId); tl.style.cursor = "ns-resize";
      return;
    }
    if (e.button !== 0) return;
    const hh = hit(x, y);
    if (capEdit && !(hh.i != null && hh.i === capEdit.i)) commitCap(0);
    tlDrag = hh.what; tlDrag0 = { x, s: ts(x), moved: false, hit: hh };
    if (hh.i != null) { const w = E.words[hh.i]; tlDrag0.w0 = { s: w.s, e: w.e }; sel = { type: "word", i: hh.i }; }
    else if (hh.what === "cap") { sel = null; tlDrag = "seek"; seek(ts(x)); }
    else if (hh.what === "piece") { sel = { type: "piece", s: hh.p.s, e: hh.p.e }; tlDrag = "seek"; seek(ts(x)); }
    else if (hh.what === "seek") { sel = null; tlDrag = "seek"; seek(ts(x)); }
    else if (hh.what === "co_move") tlDrag0.co = [...E.edit.cold_open];
    else if (hh.what === "pedge") tlDrag0.p0 = { s: hh.p.s, e: hh.p.e };
    drawTimeline(); drawTlBar();
    tl.setPointerCapture(e.pointerId);
  });
  tl.addEventListener("pointermove", (e) => {
    const r = tl.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    if (zoomDrag) {
      const dy = zoomDrag.y0 - e.clientY;
      if (Math.abs(dy) > 3) zoomDrag.moved = true;
      if (zoomDrag.moved) setZoom(zoomDrag.z0 * Math.exp(dy / 60), zoomDrag.at);
      return;
    }
    if (E && !tlDrag) {
      const hh = hit(x, y);
      tl.style.cursor = ["start", "end", "co_s", "co_e", "pedge", "w_s", "w_e"].includes(hh.what) ? "ew-resize"
        : hh.what === "co_move" || hh.what === "w_move" ? "grab" : "pointer";
      tl.title = hh.what === "pedge" ? "Drag to cut more, or to bring back what was cut" : hh.what === "piece" ? "Click to pick this piece (Delete cuts it out) · S splits at the playhead"
        : hh.what === "w_move" ? "Click to fix this word · drag to move it" : hh.what === "w_s" || hh.what === "w_e" ? "Drag to change when this word shows"
        : hh.what === "cap" ? "Double-click to add a word here" : "";
    }
    if (!tlDrag || !E) return;
    if (Math.abs(x - tlDrag0.x) > 3) tlDrag0.moved = true;
    const s = ts(x);
    if (tlDrag === "seek") seek(s);
    else if (tlDrag === "co_s") { E.edit.cold_open[0] = Math.min(snapT(s, e), E.edit.cold_open[1] - 0.5); drawTimeline(); }
    else if (tlDrag === "co_e") { E.edit.cold_open[1] = Math.max(snapT(s, e), E.edit.cold_open[0] + 0.5); drawTimeline(); }
    else if (tlDrag === "co_move") { const d = s - tlDrag0.s, len = tlDrag0.co[1] - tlDrag0.co[0]; const a = Math.max(0, Math.min(E.dur - len, tlDrag0.co[0] + d)); E.edit.cold_open = [a, a + len]; drawTimeline(); }
    else if (tlDrag === "start") { E.trim[0] = Math.min(snapT(s, e), (E.trim[1] || E.dur) - 0.5); drawTimeline(); }
    else if (tlDrag === "end") { E.trim[1] = Math.max(snapT(s, e), E.trim[0] + 0.5); drawTimeline(); }
    else if (tlDrag === "pedge") { tlDrag0.to = snapT(s, e); const p = tlDrag0.hit.p; if (tlDrag0.hit.side === "s") p.s = Math.min(tlDrag0.to, p.e - 0.2); else p.e = Math.max(tlDrag0.to, p.s + 0.2); drawTimeline(); }
    else if (tlDrag.startsWith("w_") && tlDrag0.moved) { dragWord(tlDrag, tlDrag0, s, e); drawTimeline(); previewSoon(); }
  });
  tl.addEventListener("pointerup", (e) => {
    if (zoomDrag) {
      if (e.button !== 2) return;
      const z = zoomDrag; zoomDrag = null; tl.style.cursor = "";
      if (!z.moved) setZoom(1);
      return;
    }
    const d = tlDrag, d0 = tlDrag0; tlDrag = null; snapLine = null;
    if (!E || !d) return;
    if (d === "start" || d === "end") change({ trim: E.trim });
    else if (d.startsWith("co_")) change({ cold_open: E.edit.cold_open.map((v) => Math.round(v * 100) / 100) });
    else if (d === "pedge" && d0.moved && d0.to != null) change({ piece_edge: { s: d0.p0.s, e: d0.p0.e, side: d0.hit.side, to: d0.to } });
    else if (d.startsWith("w_")) {
      const i = d0.hit.i, w = E.words[i];
      if (d0.moved && (Math.abs(w.s - d0.w0.s) > 1e-4 || Math.abs(w.e - d0.w0.e) > 1e-4))
        wordEdit({ op: "time", i, s0: d0.w0.s, s: Math.round(w.s * 1000) / 1000, e: Math.round(w.e * 1000) / 1000 });
      else { if (!d0.moved) { seek(w.s + 0.01); openCap(i); } drawTimeline(); drawTlBar(); }
    }
    else drawTimeline();
  });
  tl.addEventListener("wheel", (e) => {
    if (!E) return;
    if (e.ctrlKey || e.metaKey) { e.preventDefault(); return; }      // zoom is right-drag only (and this stops the page zooming)
    if (zoom > 1) {      // zoomed in: the wheel scrolls along the timeline
      e.preventDefault(); view0 += ((e.deltaX || e.deltaY) / (TLW - 2 * PAD)) * span() * 0.6; clampView(); drawTimeline();
    }
  }, { passive: false });
  tl.addEventListener("dblclick", (e) => {
    if (!E) return;
    const r = tl.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    if (y < CY || y >= CY + CH) return;
    const i = wordAt(x);
    if (i >= 0) openCap(i); else { seek(ts(x)); newCap(); }
  });

  // ---- captions on the timeline: click a word to fix it, drag to retime / move, N to add, Delete to remove.
  // Every change goes to the engine as one edit (so undo / redo cover it); the reel preview shows it straight away.
  let capEdit = null;           // the word being typed: {i, s, e, w0} or {isNew, s, e, spk}
  const isW = (w) => w && w.type === "word";
  function wordAt(x) {
    let best = -1, bd = 1e9;
    E.words.forEach((w, i) => {
      if (!isW(w)) return;
      const x0 = tx(w.s), x1 = Math.max(x0 + 4, tx(w.e));
      const d = x < x0 ? x0 - x : x > x1 ? x - x1 : 0;
      if (d < 3 && d < bd) { bd = d; best = i; }
    });
    return best;
  }
  const nbW = (i, d) => { for (let j = i + d; j >= 0 && j < E.words.length; j += d) if (isW(E.words[j])) return j; return -1; };
  const MINW = 0.05;
  function dragWord(kind, d0, s, e) {
    const i = d0.hit.i, w = E.words[i], a = nbW(i, -1), b = nbW(i, 1);
    const lo = a >= 0 ? E.words[a].e : 0, hi = b >= 0 ? E.words[b].s : E.dur;
    if (kind === "w_s") w.s = Math.max(lo, Math.min(snapT(s, e, i), w.e - MINW));
    else if (kind === "w_e") w.e = Math.min(hi, Math.max(snapT(s, e, i), w.s + MINW));
    else {
      const len = d0.w0.e - d0.w0.s;
      let ns = d0.w0.s + (s - d0.s);
      const sn = snapT(ns, e, i);
      if (sn !== ns) ns = sn; else { const en = snapT(ns + len, e, i); if (en !== ns + len) ns = en - len; }
      ns = Math.max(lo, Math.min(hi - len, ns));
      if (hi - lo >= len) { w.s = ns; w.e = ns + len; }
    }
  }
  let prevT = 0;
  const previewSoon = () => { if (!prevT) prevT = requestAnimationFrame(() => { prevT = 0; setReel(); }); };
  async function wordEdit(op) {
    const r = await act("edit.set", { pid: E.id, changes: { words_edit: op } }).catch(() => null);
    if (r) E = r;
    drawAll();
    return !!r;
  }
  function placeCap() {
    if (!capEdit || !E) { capInput.classList.add("hidden"); return; }
    const x0 = tx(capEdit.s), x1 = tx(capEdit.e), w = Math.max(120, x1 - x0 + 16);
    Object.assign(capInput.style, { left: Math.max(0, Math.min(TLW - w, x0 - 8)) + "px", top: CY - 3 + "px", width: w + "px", height: CH + 6 + "px" });
    capInput.classList.remove("hidden");
  }
  function openCap(i) {
    const w = E.words[i]; if (!isW(w)) return;
    if (capEdit && capEdit.i === i) { capInput.focus(); return; }
    sel = { type: "word", i };
    capEdit = { i, s: w.s, e: w.e, w0: w.w };
    capInput.value = w.w; capInput.placeholder = "";
    placeCap(); drawTimeline(); drawTlBar();
    capInput.focus(); capInput.select();
  }
  function newCap() {
    if (!E) return;
    if (capEdit) commitCap(0);
    // the gap around the playhead (or just after the word it's on)
    let s = t;
    const on = E.words.find((w) => isW(w) && w.s <= s && s < w.e);
    if (on) s = on.e;
    const before = E.words.filter((w) => isW(w) && w.e <= s + 1e-6), after = E.words.filter((w) => isW(w) && w.s >= s - 1e-6 && w !== on);
    const nx = after.length ? Math.min(...after.map((w) => w.s)) : E.dur;
    const e = Math.min(s + 0.45, nx);
    if (e - s < MINW) return toast("No room for a word there - move the playhead to a gap");
    const near = before.length ? before[before.length - 1] : after[0];
    sel = null;
    capEdit = { isNew: true, s, e, spk: near ? near.spk : null };
    capInput.value = ""; capInput.placeholder = "new word";
    placeCap(); drawTimeline(); drawTlBar();
    capInput.focus();
  }
  function closeCap() { capEdit = null; capInput.classList.add("hidden"); if (document.activeElement === capInput) capInput.blur(); }
  function cancelCap() {
    const ce = capEdit; closeCap();
    if (ce && !ce.isNew && E.words[ce.i] && E.words[ce.i].w !== ce.w0) { E.words[ce.i].w = ce.w0; setReel(); }
    drawTimeline();
  }
  async function commitCap(move) {
    const ce = capEdit; if (!ce) return;
    const text = capInput.value.trim().replace(/\s+/g, " ");
    closeCap();
    let ok = true;
    if (ce.isNew) { if (text) ok = await wordEdit({ op: "add", s: Math.round(ce.s * 1000) / 1000, e: Math.round(ce.e * 1000) / 1000, w: text, spk: ce.spk }); }
    else if (text !== ce.w0) {
      if (E.words[ce.i]) { E.words[ce.i].w = text; setReel(); }      // the preview shows it at once
      ok = await wordEdit(text ? { op: "text", i: ce.i, s0: ce.s, w: text } : { op: "delete", i: ce.i, s0: ce.s });
    }
    if (!ok) return drawTimeline();
    if (!move) { drawTimeline(); return; }
    // Tab / Shift+Tab: on to the next / previous word (found by time, so a split or deleted word doesn't matter)
    const idx = E.words.map((w, i) => [w, i]).filter(([w]) => isW(w));
    const nx = move > 0 ? idx.find(([w]) => w.s >= ce.e - 1e-3) : [...idx].reverse().find(([w]) => w.e <= ce.s + 1e-3);
    if (nx) { seek(nx[0].s + 0.01); openCap(nx[1]); } else { sel = null; drawTimeline(); drawTlBar(); }
  }
  capInput.addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (e.key === "Enter") { e.preventDefault(); commitCap(0); }
    else if (e.key === "Escape") { e.preventDefault(); cancelCap(); }
    else if (e.key === "Tab") { e.preventDefault(); commitCap(e.shiftKey ? -1 : 1); }
  });
  capInput.addEventListener("input", () => {
    if (!capEdit || capEdit.isNew || !E.words[capEdit.i]) return;
    E.words[capEdit.i].w = capInput.value; previewSoon(); drawTimeline();
  });
  capInput.addEventListener("blur", () => { if (capEdit) commitCap(0); });
  function joinNext() {
    if (!E || !sel || sel.type !== "word") return;
    const i = sel.i, w = E.words[i];
    if (nbW(i, 1) < 0) return toast("There's no word after this one");
    if (capEdit) closeCap();
    wordEdit({ op: "join", i, s0: w.s });
  }
  // timeline buttons: split, delete, zoom
  const tlBar = h("div", { class: "row tlbar" });
  tlBarSlot.append(tlBar);
  function drawTlBar() {
    if (!E) { fill(tlBar); return; }
    const cutN = (E.removed || []).length;
    fill(tlBar,
      h("button", { class: "ghost small", title: "Split the piece at the playhead (S)", onclick: () => splitHere() }, "✂ Split"),
      h("button", { class: "ghost small", title: sel && sel.type === "word" ? "Delete the picked word (Delete)" : "Cut the picked piece out (Delete)", disabled: !sel, onclick: () => deleteSel() }, sel && sel.type === "word" ? "🗑 Delete word" : "🗑 Delete"),
      cutN ? h("button", { class: "ghost small", title: "Put back every part you cut out", onclick: () => change({ restore_cuts: true }) }, `↺ Put back ${cutN} cut${cutN > 1 ? "s" : ""}`) : null,
      h("span", { class: "sep" }),
      h("button", { class: "ghost small", title: "Add a caption word at the playhead (N)", onclick: () => newCap() }, "＋ Word"),
      sel && sel.type === "word" ? h("button", { class: "ghost small", title: "Fix the picked word (Enter)", onclick: () => openCap(sel.i) }, "✏ Fix") : null,
      sel && sel.type === "word" ? h("button", { class: "ghost small", title: "Put the picked word together with the next one, e.g. 'basket' + 'ball'", onclick: () => joinNext() }, "⇥ Join") : null,
      h("span", { class: "grow" }),
      h("span", { class: "muted small zoomnote", title: "Hold the right mouse button on the timeline and move up to zoom in, down to zoom out. A quick right-click shows the whole clip." },
        zoom > 1.01 ? `🔍 ${zoom.toFixed(zoom < 10 ? 1 : 0)}× · right-click to fit` : "🖱 right-drag ↕ to zoom"));
  }
  function splitHere() {
    if (!E) return;
    const p = inPiece(t);
    if (!p || t - p.s < 0.1 || p.e - t < 0.1) return toast("Put the playhead inside a piece to split it");
    change({ split: Math.round(t * 1000) / 1000 });
  }
  function deleteSel() {
    if (!E || !sel) return;
    const s = sel; sel = null;
    if (s.type === "word") { const w = E.words[s.i]; if (capEdit) closeCap(); if (isW(w)) wordEdit({ op: "delete", i: s.i, s0: w.s }); return; }
    change({ delete_piece: [s.s, s.e] });
  }

  // ---- handles over the live reel
  // a tall chat shows its newest (bottom) messages, square (like chat.visible)
  const seenOf = (b) => b[2] / b[3] >= 1 ? [...b] : [b[0], b[1] + b[3] - b[2], b[2], b[2]];
  function drawOverlay() {
    const ov = reel.overlay;
    ov.replaceChildren();
    if (!E || reelPlaying) return;
    const r = { width: reel.frame.clientWidth, height: reel.frame.clientHeight };
    if (r.width) chatPanel(r);
  }
  reel.onfit = () => drawOverlay();
  // the chat on the reel: drag to move it, its corner to resize (it keeps its shape)
  function chatPanel(r) {
    const C = E.chat || {};
    if (!C.on || !C.panel) return;
    const k = r.width / 1080, [px, py, pw, ph] = C.panel, asp = pw / ph;
    const o = { x: px * k, y: py * k, w: pw * k };
    const box = h("div", { class: "chatpanel", title: "Chat - drag to move, drag the corner to resize" }, h("b", {}, "CHAT"), h("i", { class: "chatgrip" }));
    const place = (dragging) => {
      Object.assign(box.style, { left: o.x + "px", top: o.y + "px", width: o.w + "px", height: o.w / asp + "px" });
      if (dragging) { C.panel = [o.x / k, o.y / k, o.w / k, o.w / asp / k]; drawReel(); }     // the picture follows straight away
    };
    place();
    box.addEventListener("pointerdown", (e) => {
      e.preventDefault(); e.stopPropagation();
      const grip = e.target.classList.contains("chatgrip"), x0 = e.clientX, y0 = e.clientY, s0 = { ...o };
      box.classList.add("drag"); box.setPointerCapture(e.pointerId);
      let moved = false;
      const mv = (ev) => {
        const dx = ev.clientX - x0, dy = ev.clientY - y0;
        if (Math.abs(dx) + Math.abs(dy) > 2) moved = true;
        if (grip) o.w = Math.max(r.width * 0.15, Math.min(r.width - s0.x, (r.height - s0.y) * asp, s0.w + dx));
        else { o.x = Math.max(0, Math.min(r.width - o.w, s0.x + dx)); o.y = Math.max(0, Math.min(r.height - o.w / asp, s0.y + dy)); }
        place(true);
      };
      const up = () => {
        box.removeEventListener("pointermove", mv); box.removeEventListener("pointerup", up); box.classList.remove("drag");
        const rd = (v) => Math.round(v * 10000) / 10000;
        if (moved) change({ chat_place: [rd((o.x + o.w / 2) / r.width), rd((o.y + o.w / asp / 2) / r.height), rd(o.w / r.width)] });
      };
      box.addEventListener("pointermove", mv); box.addEventListener("pointerup", up);
    });
    reel.overlay.append(box);
  }
  // ---- going through a batch of clips
  const projList = () => (S.snap ? S.snap.projects : []);
  function stepClip(d) {
    if (!E) return;
    const L = projList(), i = L.findIndex((p) => p.id === E.id), n = L[i + d];
    if (n) open(n.id); else toast(d > 0 ? "That's the last clip" : "That's the first clip");
  }
  async function doneNext() {
    if (!E) return;
    await change({ done: true });
    toast("Marked done ✓");
    stepClip(1);
  }
  const APPLY = [["layout", "Layout and crop boxes"], ["chat", "Chat (on / off, where it goes and how big)"], ["look", "Caption style and position"], ["timing", "Timing (tight start, cut silences, speed)"]];
  function applyModal() {
    const L = projList(), i = L.findIndex((p) => p.id === E.id), left = L.length - i - 1;
    if (left <= 0) return toast("This is the last clip in the list");
    const m = modal("Use these settings on the next clips");
    const parts = new Set(["layout", "chat", "look", "timing"]);
    const n = h("input", { type: "number", min: 1, max: left, value: Math.min(5, left), style: { width: "5em" } });
    const boxes = h("input", { type: "checkbox" }); boxes.checked = true;
    fill(m.body,
      h("div", { class: "muted small" }, "Copies this clip's settings onto the clips after it in the list (newest first) - handy when they're all from the same stream."),
      h("div", { class: "frow" }, h("label", {}, "How many"), h("div", { class: "row" }, n, h("span", { class: "muted small" }, `of the ${left} after this one`))),
      h("div", { class: "frow" }, h("label", {}, "What"), h("div", {}, APPLY.map(([k, l]) => { const c = h("input", { type: "checkbox" }); c.checked = parts.has(k); c.onchange = () => c.checked ? parts.add(k) : parts.delete(k); return h("label", { class: "toggle", style: { display: "flex", margin: "3px 0" } }, c, h("span", { class: "sw" }), l); }))),
      h("div", { class: "frow" }, h("label", {}, ""), h("label", { class: "toggle" }, boxes, h("span", { class: "sw" }), "Same crop and chat boxes when the clip is the same size")));
    fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"),
      h("button", { class: "btn primary", onclick: async () => {
        const r = await act("edit.apply_next", { pid: E.id, n: +n.value, parts: [...parts], boxes: boxes.checked });
        m.close(); if (r) toast(`Done - ${r.n} clip${r.n === 1 ? "" : "s"} updated`);
      } }, "Apply"));
  }


  // ---- playback of the source + transport
  const timeEl = h("span", { class: "time" });
  const playBtn = h("button", { class: "btn primary", style: { minWidth: "92px" }, onclick: () => togglePlay() }, "▶ Play");
  function seek(s, keepPlaying) {
    if (!E) return;
    t = Math.max(0, Math.min(E.dur - 0.02, s));
    if (!keepPlaying && !video.paused) video.pause();
    video.currentTime = t;
    follow(); drawTimeline(); drawTime(); drawBoxes(); drawReel();
  }
  function togglePlay() {
    if (!E) return;
    if (video.paused) {
      if (t >= (E.trim[1] || E.dur) - 0.05) seek(E.trim[0]);
      if (reelPlaying) toggleReel();
      if (video.readyState < 2) { prep.classList.remove("hidden"); prep.textContent = "Loading the clip - it plays as soon as it's ready…"; }
      const pr = video.play();
      if (pr && pr.catch) pr.catch((err) => { if (err && err.name !== "AbortError") toast("Couldn't play the clip: " + (err.message || err)); });
    } else video.pause();
  }
  video.addEventListener("play", () => { playing = true; playBtn.textContent = "❚❚ Pause"; srcPlay.classList.add("hidden"); prep.classList.add("hidden"); tick(); });
  video.addEventListener("pause", () => { playing = false; playBtn.textContent = "▶ Play"; srcPlay.classList.remove("hidden"); drawReel(); });
  function tick() {
    if (!playing || !E) return;
    t = video.currentTime;
    const t1 = E.trim[1] || E.dur;
    if (t >= t1) { video.pause(); }
    else if (t >= E.trim[0] && !inPiece(t)) {     // a part cut from the reel: jump over it, so clip and reel stay together
      const nx = E.pieces.filter((p) => !p.cold && p.s > t).sort((a, b) => a.s - b.s)[0];
      if (nx) { video.currentTime = nx.s; t = nx.s; } else video.pause();
    }
    follow(); drawTimeline(); drawTime(); if (E.layout.face_follow) drawBoxes();
    if (!video.requestVideoFrameCallback) drawReel();
    requestAnimationFrame(tick);
  }
  function drawTime() {
    if (!E) return;
    timeEl.textContent = `${fmt(t)} / ${fmt(E.dur)}`;
  }
  function drawTransport() {
    if (!E) { fill(transport); return; }
    const a = E.trim[0], b = E.trim[1] || E.dur;
    fill(transport,
      h("button", { class: "ghost", title: "Back to the start (Home)", onclick: () => seek(E.trim[0]) }, "⏮"), playBtn, timeEl,
      h("span", { class: "sep" }),
      h("button", { class: "btn", title: "Start the reel at the playhead (I)", onclick: () => change({ trim: [t, E.trim[1]] }) }, "⇤ Start here"),
      h("button", { class: "btn", title: "End the reel at the playhead (O)", onclick: () => change({ trim: [E.trim[0], t] }) }, "End here ⇥"),
      h("button", { class: "ghost", title: "Use the whole clip again", onclick: () => change({ trim: [0, null] }) }, "↔ Whole clip"),
      h("span", { class: "muted small" }, `Using ${fmt(a)} – ${fmt(b)} · reel ${fmt(E.reel_len)} long${E.segs.length > 1 ? `, ${E.segs.length} pieces` : ""}`));
    drawTime();
  }

  // ---- bottom tabs
  const TABS = [["layout", "🧩 Layout"], ["captions", "💬 Captions"], ["text", "⏱ Timing"], ["post", "📝 Post"], ["transcript", "✏ .srt"]];
  const sec = (title, note, ...kids) => h("section", { class: "esec" }, h("div", { class: "esec-h" }, h("span", {}, title), note ? h("span", { class: "muted small" }, note) : null), ...kids);
  // a little drawing of each layout: yellow = face, blue = gameplay
  const LAYOUT_ART = { split_top: [["f", 0, 0, 100, 40], ["g", 0, 40, 100, 60]], split_bottom: [["g", 0, 0, 100, 60], ["f", 0, 60, 100, 40]],
    face_bubble: [["g", 0, 0, 100, 100], ["b", 30, 6, 40, 22]], cam_only: [["f", 0, 0, 100, 100]], gameplay_only: [["g", 0, 0, 100, 100]] };
  const layoutTile = (k, label, tip, on) => h("button", { class: "ltile" + (on ? " on" : ""), title: tip, onclick: () => change({ type: k }) },
    h("div", { class: "lart" }, (LAYOUT_ART[k] || []).map(([kind, x, y, w, hh]) => h("i", { class: "la-" + kind, style: { left: x + "%", top: y + "%", width: w + "%", height: hh + "%" } }))),
    h("span", {}, label));
  function keyBlock() {
    const K = E.key || {};
    if (K.error) return h("div", { class: "muted small" }, "Green screen removal isn't available: " + K.error);
    const head = h("div", { class: "muted small" }, "For a facecam with a green (or blue) screen behind you: CorridorKey 2.0 cuts you out and puts you on a new background.");
    if (!K.installed) {
      return [head, h("div", { class: "kbox" },
        h("div", {}, h("b", {}, K.installing ? "Downloading CorridorKey…" : "Optional download"), h("div", { class: "muted small" }, `${K.size} · ${K.gpu}`)),
        K.installing ? h("span", { class: "pill warn" }, "see the activity bar")
          : h("button", { class: "btn primary small", disabled: !K.gpu_ok, title: K.gpu_ok ? "" : K.gpu, onclick: async () => { if (await ask("Download CorridorKey?", `About ${K.size}. It runs on your graphics card and only needs downloading once.\n\nCorridorKey is by Corridor Digital - free to use, including on videos you post.`, "Download")) { await act("key.install"); toast("Downloading - it shows in the activity bar"); } } }, "⬇ Download"))];
    }
    const status = K.keying ? h("span", { class: "pill warn" }, "removing it…") : K.state === "ready" ? h("span", { class: "pill ok" }, "✓ done") : K.on ? h("span", { class: "pill" }, "needs doing") : null;
    const col = h("input", { type: "color", class: "swatch", value: K.colour || "#101418" }); col.onchange = () => act("key.set", { pid: E.id, colour: col.value }).then(() => refresh());
    return [head,
      h("div", { class: "row" }, tg("Remove the green screen", K.on, (v) => act("key.set", { pid: E.id, on: v }).then(() => refresh())), status),
      K.on ? optrow("Behind you", sg(K.backgrounds, K.bg, (v) => act("key.set", { pid: E.id, bg: v }).then(() => refresh())), K.bg === "colour" ? col : null) : null,
      K.on ? optrow("Green edges", h("input", { type: "range", min: 0, max: 1, step: 0.05, value: K.spill, title: "How much green fringe to take off your edges",
        onchange: (e) => act("key.set", { pid: E.id, spill: +e.target.value }).then(() => refresh()) })) : null,
      K.on && K.state !== "ready" && !K.keying ? h("div", { class: "row" }, h("button", { class: "btn small", onclick: () => act("key.make", { pid: E.id }) }, "Do it now"), h("span", { class: "muted small" }, "or it happens when you make the reel")) : null];
  }
  function chatBlock() {
    const C = E.chat || {};
    const pill = C.scanning ? h("span", { class: "pill warn" }, "Looking for chat…")
      : C.box ? h("span", { class: "pill ok" }, C.manual ? "Chat box set by hand" : "Chat found") : h("span", { class: "pill" }, "No chat found");
    const note = !C.box ? (C.scanning ? "Chimpanzee looks for a Twitch chat on screen when you open a clip." : "Didn't spot a chat on screen. Add a box and drag it over the chat if there is one.")
      : C.on ? "Drag the green box onto the chat. On the reel preview, drag the chat to move it, or its corner to resize."
        : "Left out of the reel. Turn it on to show it.";
    const auto = !C.box ? "" : C.auto ? `Follows the look (Stream chat: ${C.default ? "on" : "off"}).`
      : h("span", {}, `Set for this clip (the look says ${C.default ? "on" : "off"}). `, h("a", { onclick: () => change({ chat_on: null }) }, "Follow the look"));
    return [
      h("div", { class: "row" }, tg("Show chat in the reel", C.on, (v) => (v && !C.box ? change({ chat_add: true }) : change({ chat_on: v })), "Puts the stream chat from the clip in a small panel on the reel", C.scanning && !C.box), pill),
      h("div", { class: "muted small hint" }, note, auto ? h("br") : null, auto),
      h("div", { class: "row" },
        !C.box && !C.scanning ? h("button", { class: "btn small", onclick: () => change({ chat_add: true }) }, "＋ Add chat box") : null,
        h("button", { class: "ghost small", disabled: C.scanning, onclick: async () => { const r = await act("edit.find_chat", { pid: E.id }); if (r) { E = r; drawAll(); } } }, "🔍 Find chat again"),
        C.on && C.placed ? h("button", { class: "ghost small", title: "Put the chat back where it goes by itself", onclick: () => change({ chat_place: null }) }, "Reset its place") : null)];
  }
  async function refresh() { const r = await get("/api/edit?pid=" + E.id).catch(() => null); if (r && !r.none) { E = r; drawAll(); } }
  const tg = (label, on, fn, tip, disabled) => { const i = h("input", { type: "checkbox", disabled }); i.checked = !!on; i.onchange = () => fn(i.checked); return h("label", { class: "toggle" + (disabled ? " off" : ""), title: tip || "" }, i, h("span", { class: "sw" }), label); };
  const sg = (items, cur, fn) => h("div", { class: "seg" }, items.map(([v, l, tip]) => h("button", { class: String(cur) === String(v) ? "on" : "", title: tip || "", onclick: () => fn(v) }, l)));
  const optrow = (label, ...kids) => h("div", { class: "optrow" }, h("div", { class: "lbl" }, label), h("div", { class: "row", style: { margin: 0 } }, ...kids));
  function drawTabs() {
    if (!E) { fill(tabsCard, h("div", { class: "empty-note" }, "Pick a clip at the top to edit it.")); return; }
    if (tabsCard.contains(document.activeElement) && /INPUT|TEXTAREA/.test(document.activeElement.tagName) && document.activeElement.type !== "checkbox") { dirtyFocus = true; return; }
    const C = E.choices, L = E.layout;
    const bar = h("div", { class: "itabs" }, TABS.map(([k, l]) => h("button", { class: "tab" + (tab === k ? " on" : ""), onclick: () => { tab = k; store.set("editTab", k); drawTabs(); } }, l)));
    let body;
    if (tab === "layout") {
      body = h("div", { class: "cols2" },
        sec("Layout", "", h("div", { class: "ltiles" }, Object.keys(C.layouts).map((k) => layoutTile(k, SHORT_LAYOUT[k] || k, C.layouts[k], L.type === k)))),
        L.type !== "cam_only" && L.type !== "gameplay_only" && L.type !== "face_bubble" ? sec("Sizes", "",
          optrow("Face size", sg(Object.entries(C.splits).map(([k, v]) => [k, v.split(" (")[0].replace(" face", "").replace("Half and half", "Half"), v]), L.ratio, (v) => change({ ratio: +v })))) : null,
        L.type !== "cam_only" ? sec("Gameplay", "the blue box",
          optrow("Fit", sg(Object.entries(C.game_modes).map(([k, v]) => [k, k === "crop" ? "Zoom to fill" : "Whole picture", v]), L.game_mode, (v) => change({ game_mode: v }))),
          optrow("Show", h("select", { disabled: !E.regions.length, onchange: (e) => change({ game_region: e.target.value === "" ? null : +e.target.value }) },
            h("option", { value: "" }, "Automatic (everything next to the cam)"),
            E.regions.map((r, i) => r.kind === "cam" ? null : h("option", { value: i, selected: L.game_region === i }, r.label)))),
          h("div", { class: "muted small hint" }, "Tip: double-click a window in the clip to show just that.")) : null,
        L.type !== "gameplay_only" ? sec("Camera", "the yellow box",
          h("div", { class: "row" }, h("span", { class: "pill " + (/No face|failed/.test(E.face_msg) ? "bad" : "ok") }, E.face_msg || "-")),
          E.faces > 1 ? optrow("Which face", h("select", { onchange: (e) => change({ face_index: +e.target.value }) },
            Array.from({ length: E.faces }, (_, i) => h("option", { value: i, selected: (L.face_index || 0) === i }, `Face ${i + 1}${i ? "" : " (main)"}`)))) : null,
          tg("Follow the face as it moves (full-screen cameras)", L.face_follow, (v) => change({ face_follow: v }), "", !L.track),
          h("div", { class: "row" }, h("button", { class: "btn small", onclick: () => { act("edit.redetect", { pid: E.id }); toast("Looking for the face…"); } }, "🔍 Find the face again"),
            h("button", { class: "ghost small", onclick: async () => { const r = await act("edit.reset_boxes", { pid: E.id }); if (r) { E = r; drawAll(); } } }, "Reset boxes"))) : null,
        L.type !== "gameplay_only" ? sec("Green screen", "CorridorKey 2.0", keyBlock()) : null,
        sec("Chat", "the green box", chatBlock()),
        sec("Old captions", E.cover ? "found - the red box" : E.burned ? "" : "none found",
          tg("Keep captions already in the clip out of the crop", E.cover_on, (v) => change({ cover_old_captions: v }), "Zooms in a little so the clip's own subtitles don't show twice")));
    } else if (tab === "captions") {
      body = h("div", { class: "cols2" },
        sec("Captions", E.engine, tg("Burn captions into the video", E.captions_on, (v) => change({ captions_on: v })),
          h("div", { class: "row" }, h("button", { class: "ghost small", onclick: async () => { if (!E.words.length || await ask("Make the captions again?", "Any edits you made to the transcript will be replaced.", "Make them again")) { act("edit.retranscribe", { pid: E.id }); toast("Making captions…"); } } }, "↻ Make captions again"))),
        sec("Style", "hover for a description", h("div", { class: "stylegrid" }, C.styles.map((st) => h("button", { class: st.id === E.style_id ? "on" : "", title: st.note, onclick: () => change({ style_id: st.id }) }, st.name.split(" (")[0])))),
        sec("Position", "", h("div", { class: "stylegrid two" }, Object.entries(C.positions).map(([k, v]) => h("button", { class: k === E.caption_pos ? "on" : "", onclick: () => change({ caption_pos: k }) }, v)))),
        sec("Speakers", "name and colour",
          E.speakers.length ? E.speakers.map((sp) => {
            const c = h("input", { type: "color", value: sp.color.length === 7 ? sp.color : "#ffffff", class: "swatch" }); c.onchange = () => change({ speaker: { id: sp.id, color: c.value } });
            const n = h("input", { type: "text", value: sp.name, style: { flex: 1, minWidth: 0 } }); n.onchange = () => change({ speaker: { id: sp.id, name: n.value } });
            return h("div", { class: "row" }, c, n, h("span", { class: "muted small" }, `${sp.n} words`));
          }) : h("div", { class: "muted" }, "Speakers appear after captions are made.")));
    } else if (tab === "text") {
      const ed = E.edit;
      const title = h("input", { type: "text", value: ed.hook_text || "", placeholder: "e.g. " + (E.name || "").slice(0, 40), style: { width: "100%" }, disabled: !ed.hook_text && !E._hookOn });
      title.onchange = () => change({ hook_text: title.value });
      const num = (v, fn, step = 0.1, min = 0, max = 10) => { const i = h("input", { type: "number", value: v, step, min, max, style: { width: "5em" } }); i.onchange = () => fn(+i.value); return i; };
      const co = ed.cold_open;
      const cs = h("input", { type: "number", step: 0.1, value: co ? co[0] : "", style: { width: "5.5em" } }), ce = h("input", { type: "number", step: 0.1, value: co ? co[1] : "", style: { width: "5.5em" } });
      const setCold = () => { if (cs.value && ce.value) change({ cold_open: [+cs.value, +ce.value] }); };
      cs.onchange = ce.onchange = setCold;
      const hookOn = !!ed.hook_text || !!E._hookOn;
      body = h("div", { class: "cols3" },
        h("div", { class: "sub" }, h("h4", {}, "Title on the video"),
          tg("Show a title over the first seconds", hookOn, (v) => { if (v) { E._hookOn = true; change({ hook_text: ed.hook_text || (E.title || E.name).slice(0, 60) }); } else { E._hookOn = false; change({ hook_text: "" }); } }),
          h("div", { class: "muted small", style: { margin: "4px 0 8px" } }, "Big text at the very start - a reason not to swipe away. Off by default."),
          hookOn ? [title, h("div", { class: "row" }, h("select", { onchange: (e) => change({ hook_style: e.target.value }) }, Object.entries(C.hook_styles).map(([k, v]) => h("option", { value: k, selected: k === ed.hook_style }, v))),
            "for", num(ed.hook_dur || 2.5, (v) => change({ hook_dur: v }), 0.5, 1, 6), "s")] : null),
        h("div", { class: "sub" }, h("h4", {}, "Timing"),
          tg("Start on the first word, end right after the last", ed.tight, (v) => change({ tight: v })),
          h("div", { class: "row" }, tg("Cut silences longer than", ed.cut_pauses, (v) => change({ cut_pauses: v })), num(ed.pause || 0.8, (v) => change({ pause: v }), 0.1, 0.4, 3), "s"),
          tg("Play the best bit first, then the clip from the start", !!co, (v) => v ? act("edit.find_cold", { pid: E.id }).then((r) => { if (r) { E = r; drawAll(); } }) : change({ cold_open: null })),
          co ? h("div", { class: "row", style: { paddingLeft: "44px" } }, "from", cs, "to", ce, h("button", { class: "ghost small", onclick: () => act("edit.find_cold", { pid: E.id }).then((r) => { if (r) { E = r; drawAll(); } }) }, "Find it")) : null,
          h("div", { class: "row" }, h("span", { class: "lbl", style: { minWidth: 0 } }, "Speed"), sg([[0.75, "0.75×"], [1, "1×"], [1.1, "1.1×"], [1.25, "1.25×"], [1.5, "1.5×"]], ed.speed || 1, (v) => change({ speed: +v }))),
          h("div", { class: "muted small" }, `Reel length: ${fmt(E.reel_len)}${E.segs.length > 1 ? `, ${E.segs.length} pieces` : ""}`)),
      );
    } else if (tab === "post") {
      const ptitle = h("input", { type: "text", value: E.title, style: { width: "100%" } }); ptitle.onchange = () => change({ title: ptitle.value });
      const pcap = h("textarea", { rows: 5 }); pcap.value = E.caption_text; pcap.onchange = () => change({ caption_text: pcap.value });
      const ptags = h("input", { type: "text", value: E.hashtags, style: { width: "100%" }, placeholder: "uses the defaults from Upload when empty" }); ptags.onchange = () => change({ hashtags: ptags.value });
      const PS = postStyle;
      const styleRow = PS ? h("div", { class: "stylegrid two" }, PS.presets.map(([k, label, text]) => h("button", { class: PS.style === k ? "on" : "", title: text, onclick: async () => { postStyle = await act("post.style", { style: k }); drawTabs(); } }, label)),
        h("button", { class: PS.style === "custom" ? "on" : "", title: "Your own prompt", onclick: async () => { postStyle = await act("post.style", { style: "custom" }); drawTabs(); } }, "✏ My own prompt")) : h("div", { class: "muted small" }, "Loading…");
      let custom = null;
      if (PS && PS.style === "custom") {
        const ta = h("textarea", { rows: 6, placeholder: "e.g. You write post text for short vertical gaming clips. Title: under 50 characters, all lower case, dry humour…" }); ta.value = PS.prompt;
        const idea = h("input", { type: "text", placeholder: "Describe the style, e.g. \"chaotic, lots of emojis\"", style: { flex: 1, minWidth: 0 } });
        custom = h("div", { class: "promptbox" }, ta,
          h("div", { class: "row" }, h("button", { class: "btn small primary", onclick: async () => { postStyle = await act("post.style", { prompt: ta.value }); toast("Prompt saved"); drawTabs(); } }, "Save prompt"),
            h("span", { class: "muted small" }, "The clip's title, game and transcript are added after it.")),
          h("div", { class: "row" }, idea, h("button", { class: "btn small", onclick: async (e) => {
            if (!idea.value.trim()) return toast("Describe the style first");
            e.target.disabled = true; e.target.textContent = "Writing…";
            const r = await act("post.make_prompt", { idea: idea.value });
            e.target.disabled = false; e.target.textContent = "✨ Write a prompt";
            if (r && r.prompt) { ta.value = r.prompt; toast("Here's a prompt - edit it, then Save prompt"); } else toast("The AI didn't answer - try again");
          } }, "✨ Write a prompt")));
      }
      body = h("div", { class: "cols2" },
        sec("Post text", "what the post goes up with",
          h("div", { class: "small muted" }, "Title (YouTube uses this)"), ptitle, h("div", { class: "small muted", style: { marginTop: "6px" } }, "Caption (the other sites use this)"), pcap,
          h("div", { class: "small muted", style: { marginTop: "6px" } }, "Hashtags"), ptags),
        sec("Write it with AI", PS && PS.ai && PS.ai.key ? "Gemini, with your key" : "free",
          h("div", { class: "small muted", style: { marginBottom: "6px" } }, "Style"), styleRow, custom,
          h("div", { class: "row" }, h("button", { class: "btn primary", onclick: () => { act("edit.write", { pid: E.id }); E.ai_note = "Writing…"; drawTabs(); } }, "✨ Write them for me")),
          h("div", { class: "muted small" }, E.ai_note || "When reels post by themselves, the AI writes this in the chosen style first. Empty boxes use the defaults from Upload."),
          PS && PS.ai ? h("div", { class: "muted small", style: { marginTop: "6px" } }, `The clip's title, game and what was said in it are sent to ${PS.ai.to} for this.`,
            PS.ai.problem ? h("div", { class: "bad" }, `${PS.ai.problem}, so titles and captions are simple ones made from the clip. A free Gemini key fixes that:`) : null,
            h("div", { class: "row" }, h("input", { type: "password", placeholder: PS.ai.key ? "Gemini key saved - type to replace" : "Your own Gemini key (optional)", style: { flex: 1, minWidth: 0 },
              onchange: async (e) => { const v = e.target.value.trim(); if (!v) return; if (await act("settings.key", { name: "gemini", value: v })) { postStyle = await act("post.style", {}); toast("Key saved"); drawTabs(); } } }),
              h("button", { class: "btn small", onclick: () => act("open.url", { url: PS.ai.key_url }) }, "Get a free key"),
              PS.ai.key ? h("button", { class: "btn small", onclick: async () => { await act("settings.key", { name: "gemini", value: "" }); postStyle = await act("post.style", {}); drawTabs(); } }, "Remove") : null)) : null));
    } else {
      const rows = E.lines.map((ln) => {
        const sp = h("select", { class: "small", onchange: async (e) => { const r = await act("edit.line", { pid: E.id, i: ln.i, spk: e.target.value }); if (r) { E = r; drawAll(); } } },
          E.speakers.map((s2) => h("option", { value: s2.id, selected: s2.id === ln.spk }, s2.name)), h("option", { value: "new" }, "New speaker"));
        const tx2 = h("textarea", { rows: 1, class: "line" }); tx2.value = ln.text;
        const grow = () => { tx2.style.height = "auto"; tx2.style.height = tx2.scrollHeight + 2 + "px"; };
        tx2.oninput = grow; setTimeout(grow, 0);
        tx2.onchange = async () => { const r = await act("edit.line", { pid: E.id, i: ln.i, text: tx2.value.replace(/\n/g, " ") }); if (r) { E = r; drawAll(); } };
        tx2.onfocus = () => seek(ln.t + 0.15);
        const dot = (E.speakers.find((x) => x.id === ln.spk) || {}).color || "#888";
        return h("div", { class: "wline" + (t >= ln.t && t <= ln.e ? " now" : "") },
          h("div", { class: "wl-h" }, h("a", { class: "wl-t", title: "Jump here", onclick: () => seek(ln.t + 0.15) }, fmt(ln.t)), h("i", { class: "wl-dot", style: { background: dot } }), sp, h("span", { class: "grow" }),
            h("button", { class: "ghost small", title: "Delete this line", onclick: async () => { const r = await act("edit.line", { pid: E.id, i: ln.i, text: "" }); if (r) { E = r; drawAll(); } } }, "✕")),
          tx2);
      });
      const srt = () => E.lines.map((ln, i) => `${i + 1}\n${srtTime(ln.t)} --> ${srtTime(ln.e)}\n${ln.text}`).join("\n\n") + "\n";
      body = E.lines.length ? [h("div", { class: "row", style: { margin: "2px 0 6px" } },
          h("button", { class: "btn small", onclick: () => copyText(srt()) }, "📋 Copy .srt"),
          h("button", { class: "btn small", onclick: async () => { const r = await act("save.text", { text: srt(), ext: ".srt", name: (E.title || E.name || "captions").replace(/[\\/:*?"<>|]/g, "") + ".srt", title: "Save the captions" }); if (r && r.path) toast("Saved " + r.path); } }, "💾 Export .srt…"),
          h("span", { class: "muted small" }, `${E.lines.length} lines`)),
        h("div", { class: "muted small", style: { margin: "0 0 8px" } }, "Fix any word, change who said it, or delete a line. Click a time to jump there."), h("div", { class: "wlines" }, rows)]
        : h("div", { class: "empty-note" }, "No captions yet - make them on the Captions tab.");
    }
    fill(tabsCard, bar, body);
  }
  function drawAll() {
    if (E && sel && sel.type === "piece" && !E.pieces.some((p) => Math.abs(p.s - sel.s) < 1e-3 && Math.abs(p.e - sel.e) < 1e-3)) sel = null;
    if (E && sel && sel.type === "word" && !(E.words[sel.i] && E.words[sel.i].type === "word")) sel = null;
    if (E && capEdit && !capEdit.isNew && !(E.words[capEdit.i] && Math.abs(E.words[capEdit.i].s - capEdit.s) < 2e-3)) closeCap();
    drawHead(); drawTransport(); drawBoxes(); drawTimeline(); drawTlBar(); drawTabs(); setReel();
  }

  // ---- keys
  const keys = (e) => {
    if (S.page !== "clips" || S.sub !== "edit" || !E) return;
    if ((e.ctrlKey || e.metaKey) && (e.key === "z" || e.key === "y")) { if (e.target.closest("input,textarea")) return; e.preventDefault(); undo(e.key === "z" && !e.shiftKey ? "edit.undo" : "edit.redo"); return; }
    if ((e.ctrlKey || e.metaKey) && !e.target.closest("input,select,textarea")) {
      if (e.key === "Enter") { e.preventDefault(); doneNext(); return; }
    }
    if (document.querySelector(".modal-back")) return;
    if (e.target.closest("input,select,textarea") || e.ctrlKey || e.altKey) return;
    if (reelPlaying && player.key(e)) return;
    const k = e.key, step = e.shiftKey ? 10 : 1;
    // same keys as the players (YouTube's), with , . for one frame and I / O for start / end
    const fn = { " ": togglePlay, k: togglePlay, K: togglePlay, ArrowLeft: () => seek(t - step, true), ArrowRight: () => seek(t + step, true),
      j: () => seek(t - 10, true), J: () => seek(t - 10, true), l: () => seek(t + 10, true), L: () => seek(t + 10, true),
      ",": () => seek(t - 1 / 30), ".": () => seek(t + 1 / 30),
      Home: () => seek(E.trim[0]), End: () => seek((E.trim[1] || E.dur) - 0.05),
      i: () => change({ trim: [t, E.trim[1]] }), I: () => change({ trim: [t, E.trim[1]] }), o: () => change({ trim: [E.trim[0], t] }), O: () => change({ trim: [E.trim[0], t] }),
      s: splitHere, S: splitHere, Delete: deleteSel, Backspace: deleteSel, Escape: () => { sel = null; drawTimeline(); drawTlBar(); drawTabs(); drawOverlay(); },
      n: newCap, N: newCap,
      Enter: sel && sel.type === "word" ? () => openCap(sel.i) : null, F2: sel && sel.type === "word" ? () => openCap(sel.i) : null,
      Tab: sel && sel.type === "word" ? () => { const j = nbW(sel.i, e.shiftKey ? -1 : 1); if (j >= 0) { seek(E.words[j].s + 0.01); openCap(j); } } : null,
      "[": () => stepClip(-1), "]": () => stepClip(1), PageUp: () => stepClip(-1), PageDown: () => stepClip(1), "?": editorKeys }[k];
    if (fn) { e.preventDefault(); fn(); }
  };
  document.addEventListener("keydown", keys);
  const off = onSnap(async () => {
    if (!E || dragBox || tlDrag) return;
    const r = await get("/api/edit?pid=" + E.id).catch(() => null);
    if (r && !r.none) {
      const changed = JSON.stringify({ ...r, undo: 0, redo: 0 }) !== JSON.stringify({ ...E, _hookOn: undefined, undo: 0, redo: 0 });
      const hk = E._hookOn; E = r; E._hookOn = hk;
      if (changed || dirtyFocus) { dirtyFocus = false; drawAll(); } else drawHead();
    }
  });
  open(pid);
  return () => { off(); document.removeEventListener("keydown", keys); video.pause(); video.removeAttribute("src"); video.load(); player.clear(); };
};

// ------------------------------------------------------------------------------------------- Chat TTS
PAGES.tts = (el) => {
  let T = null, since = 0, tab = store.get("ttsTab", "live"), q = "", alive = true, vcat = store.get("ttsVcat", ""), vq = "";
  const log = [];
  const wrap = h("div", { class: "tts" }); el.append(wrap);
  const top = h("div", { class: "card ttop" }), body = h("div", { class: "tbody" });
  wrap.append(top, body);
  const logBox = h("div", { class: "chatlog" });
  const tact = async (a, args = {}) => { const r = await act(a, { ...args, since }); if (r && !r.none) take(r); return r; };
  let packSig = "", packBy = {};
  function take(r) {
    T = r;
    for (const x of r.log || []) log.push(x);
    log.splice(0, Math.max(0, log.length - 400));
    since = r.log_n;
    packSig = JSON.stringify([T.default, T.pack.map((v) => [v.num, v.name, v.disabled])]);
    packBy = Object.fromEntries(T.pack.map((v) => [v.name, v]));
    draw();
  }
  async function poll1() { try { const r = await get("/api/tts?since=" + since); if (!r.none) take(r); } catch { } }
  async function poll() {
    while (alive) {
      try { const r = await get("/api/tts?since=" + since); if (r.none) { fill(wrap, h("div", { class: "classic card" }, h("h2", {}, "Chat TTS couldn't start"), h("p", { class: "muted" }, "Details are in the log."))); return; } if (alive) take(r); } catch { }
      await new Promise((res) => setTimeout(res, 800));
    }
  }
  // what's on screen is only redrawn when its data changed (this updates every 0.8 s): rebuilding the whole
  // page each time closed open dropdowns, wiped the channel box while typing and made big lists slow
  const busyIn = (box) => { const a = document.activeElement; return userBusy(box) || !!(a && box.contains(a) && (a.tagName === "TEXTAREA" || (a.tagName === "INPUT" && /^(text|search|number|password)$/.test(a.type)))); };
  let topKey = "";
  function draw() {
    if (!T) return;
    // ---- top: connection + live controls (always visible)
    const k = JSON.stringify([T.connected, T.status, T.channel, T.paused, T.queue, T.now, T.volume, T.hotkeys, T.spotlight, T.download, T.dl_pct]);
    if (k !== topKey && !busyIn(top)) { topKey = k; drawTop(); }
    drawBody();
  }
  function drawTop() {
    const chIn = h("input", { type: "text", value: T.channel, placeholder: "your channel", style: { width: "14em" }, disabled: T.connected });
    chIn.addEventListener("keydown", (e) => e.key === "Enter" && tact("tts.connect", { channel: chIn.value }));
    const dot = T.status.startsWith("Connected") ? "ok" : /^(Connecting|Lost)/.test(T.status) ? "warn" : /^Twitch says/.test(T.status) ? "bad" : "";
    const vol = h("input", { type: "range", min: 0, max: 100, value: T.volume, style: { width: "130px" } });
    vol.onchange = () => tact("tts.volume", { v: +vol.value });
    vol.oninput = () => { vl.textContent = vol.value + "%"; };
    const vl = h("span", { class: "muted small", style: { width: "3em" } }, T.volume + "%");
    fill(top,
      h("div", { class: "row", style: { margin: 0 } },
        h("b", {}, "Twitch channel"), chIn,
        h("button", { class: "btn" + (T.connected ? "" : " primary"), onclick: () => tact("tts.connect", { channel: chIn.value }) }, T.connected ? "Disconnect" : "Connect"),
        h("span", { class: "dot " + dot }, "●"), h("span", { class: "status-text", title: T.status }, T.status),
        h("span", { class: "grow" }),
        h("button", { class: "btn" + (T.paused ? " primary" : ""), onclick: () => tact("tts.pause"), title: "Stop reading chat for now (mods: !tts off / !tts on)" }, T.paused ? "▶ Resume TTS" : "❚❚ Pause TTS"),
        h("button", { class: "btn", onclick: () => tact("tts.skip"), title: "Skip the message being read (mods: !skip)" }, "⏭ Skip"),
        h("button", { class: "ghost", onclick: () => tact("tts.clear"), title: "Throw away the messages waiting to be read" }, "Clear queue")),
      h("div", { class: "row", style: { margin: "8px 0 0" } },
        h("span", { class: "now" }, T.now), h("span", { class: "pill" }, T.queue),
        T.spotlight ? h("span", { class: "pill warn" }, T.spotlight, " ", h("a", { onclick: () => tact("tts.spotlight_off") }, "turn off")) : null,
        T.download ? h("span", { class: "row", style: { margin: 0 } }, h("span", { class: "muted small" }, T.download), h("div", { class: "bar", style: { width: "140px", flex: "none" } }, h("div", { style: { width: T.dl_pct + "%" } }))) : null,
        h("span", { class: "grow" }),
        T.hotkeys ? h("a", { class: "small", onclick: async () => { const ST = await get("/api/tts/settings").catch(() => null); if (ST) hotkeysModal(ST, () => poll1()); }, title: "Keyboard shortcuts that work anywhere, even in a game - click to change them" }, T.hotkeys) : null,
        h("span", { class: "muted small", style: { marginLeft: "14px" } }, "Volume"), vol, vl));
  }

  // ---- the tabs: each one's frame is built once, then only the parts that changed are redrawn
  const tabsBar = h("div", { class: "itabs" });
  let drawnTab = null, tabsKey = "", F = null;
  const rowsL = new Map(), rowsV = new Map(), rowsU = new Map();
  function drawBody() {
    const TABS = [["live", "Live chat"], ["voices", `Voices (${T.pack.length})`], ["viewers", `Viewers (${T.viewers.length})`], ["settings", "Settings"]];
    const tk = JSON.stringify([tab, TABS]);
    if (tk !== tabsKey) {
      tabsKey = tk;
      fill(tabsBar, TABS.map(([k, l]) => h("button", { class: "tab" + (tab === k ? " on" : ""), onclick: () => { if (tab === k) return; tab = k; store.set("ttsTab", k); drawBody(); } }, l)));
    }
    if (drawnTab !== tab) {
      drawnTab = tab;
      F = null;
      if (tab === "settings") { fill(body, tabsBar); ttsSettingsView(body); return; }
      F = { live: liveFrame, voices: voicesFrame, viewers: viewersFrame }[tab]();
      fill(body, tabsBar, F.root);
    }
    if (F) F.update();
  }

  // ---- Live chat
  function liveFrame() {
    const user = h("input", { type: "text", value: store.get("ttsUser", "testviewer"), style: { width: "9em" }, title: "Pretend to be this viewer" });
    const msg = h("input", { type: "text", placeholder: "a chat message, or a command like !voice 3", style: { flex: 1 } });
    const send = () => { if (!msg.value.trim()) return; store.set("ttsUser", user.value); tact("tts.test", { user: user.value, text: msg.value }); if (!msg.value.startsWith("!")) msg.value = ""; };
    msg.addEventListener("keydown", (e) => e.key === "Enter" && send());
    const tog = h("input", { type: "checkbox" }); tog.checked = T.collect; tog.onchange = () => tact("tts.collect", { on: tog.checked });
    const empty = h("div", { class: "empty-note" }, "Chat shows here once you connect. Try it below without going live.");
    const line = (x) => x.kind === "chat"
      ? h("div", { class: "msg" }, h("span", { class: "vk" }, x.voice), h("b", {}, x.name), ": ", x.text, x.left ? h("span", { class: "muted small", title: "Left out as emotes" }, "  (left out: " + x.left + ")") : null)
      : h("div", { class: "msg sys " + x.kind }, x.text);
    let first = true;
    return {
      root: h("div", { class: "card livecard" }, logBox,
        h("div", { class: "row" }, h("span", { class: "muted" }, "Try it:"), user, msg, h("button", { class: "btn primary", onclick: send }, "Send")),
        h("div", { class: "row muted small" }, h("label", { class: "toggle" }, tog, h("span", { class: "sw" }), "Gather the clips viewers make after each stream", h("span", { class: "muted", title: "Checked when Chat TTS disconnects and when Chimpanzee opens - not every few minutes. A stream that crashed and restarted counts as one." }, " ⓘ")),
          h("button", { class: "ghost small", onclick: () => { tact("tts.review"); toast("Looking at your recent streams…"); } }, "Gather & review now…"))),
      update() {
        // new lines are added at the bottom (the old ones stay as they are), following along if it was at the end
        const atEnd = first || logBox.scrollTop + logBox.clientHeight >= logBox.scrollHeight - 30;
        placeRows(logBox, log.length ? keyedRows(rowsL, log.map((x) => [x.n, "", () => line(x)])) : [empty]);
        if (atEnd) logBox.scrollTop = logBox.scrollHeight;
        if (tog.checked !== T.collect && document.activeElement !== tog) tog.checked = T.collect;
        first = false;
      },
    };
  }

  // ---- Voices
  async function copyForViewers() {
    const r = await act("pack.copy");
    if (!r || r.text == null) return;
    try { await navigator.clipboard.writeText(r.text); toast(`Copied ${r.count} voice${r.count === 1 ? "" : "s"} - paste it into a Twitch panel or chat`, 4000); }
    catch { toast("Couldn't copy"); }
  }
  function voicesFrame() {
    const search = h("input", { type: "search", class: "vsearch", value: q, placeholder: "Search voices", style: { width: "13em" } });
    search.oninput = () => { q = search.value; update(); };
    const chips = h("div", { class: "chips" });
    const tbody = h("tbody");
    let chipsKey = "";
    const WHO = { subs: "subs", trusted: "trusted" };
    const row = (v) => h("tr", { class: v.disabled ? "off" : "" },
      h("td", { class: "muted" }, v.num), h("td", {}, h("b", {}, v.name), v.default ? h("span", { class: "pill ok", style: { marginLeft: "6px" } }, "★ default") : null, v.backup ? h("span", { class: "pill", style: { marginLeft: "6px" } }, "backup") : null,
        WHO[v.who] ? h("span", { class: "pill warn", style: { marginLeft: "6px" }, title: v.who === "subs" ? "Only subs, VIPs and mods can pick it" : "Only trusted viewers and mods can pick it" }, "🔒 " + WHO[v.who]) : null,
        v.only.length ? h("span", { class: "pill", style: { marginLeft: "6px" }, title: "Exclusive to " + v.only.join(", ") }, "👤 " + v.only.join(", ")) : null),
      h("td", { title: v.label }, v.label),
      h("td", { class: "muted small" }, v.gain !== 100 ? `${v.gain}%` : ""),
      h("td", { class: "muted small", title: v.notes.join(" · ") }, v.disabled ? "switched off" : v.notes.join(" · ")),
      h("td", { style: { textAlign: "right", whiteSpace: "nowrap" } },
        h("button", { class: "ghost small", title: "Hear it", onclick: () => tact("tts.preview", { name: v.name }) }, "▶"),
        h("button", { class: "ghost small", title: "Edit name, speed, pitch, volume and who can use it", onclick: () => editVoiceModal({ name: v.name }, () => poll1()) }, "✏"),
        h("button", { class: "ghost small", title: "Move up", onclick: async () => { await act("pack.move", { name: v.name, d: -1 }); poll1(); } }, "▲"),
        h("button", { class: "ghost small", title: "Move down", onclick: async () => { await act("pack.move", { name: v.name, d: 1 }); poll1(); } }, "▼"),
        h("button", { class: "ghost small", disabled: v.backup, title: "Make it the backup voice (used when a voice fails)", onclick: async () => { await act("pack.backup", { name: v.name }); poll1(); } }, "B"),
        h("button", { class: "ghost small", disabled: v.default, title: "The voice everyone gets until they pick one", onclick: () => tact("tts.default", { name: v.name }) }, "★"),
        h("button", { class: "ghost small", title: v.disabled ? "Switch it back on" : "Switch it off for now (viewers can't pick it)", onclick: () => tact("tts.disable", { name: v.name }) }, v.disabled ? "On" : "Off"),
        h("button", { class: "ghost small", title: "Remove from the list for good", onclick: async () => { if (await ask("Remove for good?", `'${v.name}' is removed from your list. Viewers using it go back to the default.`, "Remove")) { await act("pack.delete", { name: v.name }); poll1(); } } }, "🗑")));
    const nothingTd = h("td", { colspan: 6, class: "muted empty-cell" }), nothing = h("tr", {}, nothingTd);
    function update() {
      const kinds = [...new Set(T.pack.map((v) => v.kind))];
      const cat = kinds.includes(vcat) ? vcat : "";
      const ck = JSON.stringify([cat, kinds.map((k) => [k, T.pack.filter((v) => v.kind === k).length]), T.pack.length]);
      if (ck !== chipsKey) {
        chipsKey = ck;
        fill(chips, [["", `All (${T.pack.length})`], ...kinds.map((k) => [k, `${k.replace(/^Offline \((.*)\)$/, "$1").replace(/^Online \(Microsoft\)$/, "Online")} (${T.pack.filter((v) => v.kind === k).length})`])].map(([k, l]) =>
          h("button", { class: "chip" + (cat === k ? " on" : ""), onclick: () => { vcat = k; store.set("ttsVcat", k); update(); } }, l)));
      }
      const ql = q.toLowerCase();
      const rows = T.pack.filter((v) => (!cat || v.kind === cat) && (!q || `${v.num} ${v.name} ${v.label} ${v.kind}`.toLowerCase().includes(ql)));
      const groups = cat ? [[cat, rows]] : kinds.map((k) => [k, rows.filter((v) => v.kind === k)]).filter(([, r]) => r.length);
      const list = groups.flatMap(([k, r]) => [cat ? null : ["g:" + k, String(r.length), () => h("tr", { class: "group" }, h("td", { colspan: 6 }, `${k} · ${r.length}`))],
        ...r.map((v) => ["v:" + v.name, JSON.stringify(v), () => row(v)])]).filter(Boolean);
      nothingTd.textContent = T.pack.length ? "No voices match." : "No voices yet - add some with + Add voices…";
      placeRows(tbody, list.length ? keyedRows(rowsV, list) : [nothing]);
    }
    return {
      root: h("div", { class: "card" },
        h("div", { class: "row" }, h("span", { class: "muted" }, "Viewers pick one by typing  !voice 3  or  !voice heart"), h("span", { class: "grow" }), search,
          h("button", { class: "btn primary", onclick: () => libraryModal(() => poll1()) }, "+ Add voices…"),
          h("button", { class: "ghost", onclick: () => customVoicesModal(() => poll1()) }, "🎙 My own voices…"),
          h("button", { class: "ghost", title: "Copy the list (numbers and names) to paste into a Twitch panel or chat. Switched-off and exclusive voices are left out.", onclick: copyForViewers }, "📋 Copy list for viewers")),
        chips,
        h("div", { class: "table-wrap", style: { maxHeight: "calc(100vh - 360px)" } }, h("table", { class: "vtable" },
          h("thead", {}, h("tr", {}, h("th", {}, "#"), h("th", {}, "Name"), h("th", {}, "Voice"), h("th", { title: "This voice's own volume" }, "Vol"), h("th", {}, ""), h("th", {}, ""))),
          tbody))),
      update,
    };
  }

  // ---- Viewers
  function viewersFrame() {
    const search = h("input", { type: "search", class: "vsearch", value: vq, placeholder: "Search viewers", style: { width: "13em" } });
    search.oninput = () => { vq = search.value; update(); };
    const vact = async (a, args) => { await act(a, args); poll1(); };
    const BADGE = { broadcaster: ["🎥", "Broadcaster"], mod: ["🗡", "Mod"], vip: ["💎", "VIP"], sub: ["⭐", "Sub"] };
    // their voice: the full list of voices is only put in when it's opened - a list of every voice in every
    // viewer's row was most of what made this page slow
    const voiceSel = (u) => {
      const s = h("select", { onchange: (e) => tact("tts.viewer", { user: u.user, voice: e.target.value }) },
        h("option", { value: "", selected: !u.voice }, `(default: ${T.default})`),
        packBy[u.voice] ? h("option", { value: u.voice, selected: true }, `#${packBy[u.voice].num} ${u.voice}`) : null);
      const all = () => {
        if (s._ps === packSig) return;
        s._ps = packSig;
        const val = s.value;
        s.replaceChildren(h("option", { value: "" }, `(default: ${T.default})`),
          ...T.pack.filter((v) => !v.disabled || v.name === u.voice).map((v) => h("option", { value: v.name }, `#${v.num} ${v.name}`)));
        s.value = val;
      };
      for (const ev of ["pointerdown", "focus", "keydown"]) s.addEventListener(ev, all);
      return s;
    };
    const muteSel = (u) => h("select", { class: "small", title: "Mute for a while", onchange: async (e) => { const v = e.target.value; e.target.value = "";
        if (v === "always") await act("tts.flag", { flag: "muted", user: u.user, on: true });
        else if (v) await act("tts.v.mute", { user: u.user, mins: +v });
        poll1(); } },
      h("option", { value: "" }, u.short_mute || u.status.includes("muted") ? "🔇 Muted ▾" : "🔇 Mute ▾"),
      h("option", { value: "10" }, "for 10 minutes"), h("option", { value: "60" }, "for 1 hour"), h("option", { value: "-1" }, "for this stream"),
      h("option", { value: "always" }, "until I unmute them"), u.short_mute || u.status.includes("muted") ? h("option", { value: "0" }, "Unmute") : null);
    const more = (u) => h("select", { class: "small", onchange: async (e) => { const v = e.target.value; e.target.value = "";
        if (v === "exclusive") exclusiveModal(u, T, () => poll1());
        else if (v === "history") historyModal(u);
        else if (v === "spot") vact("tts.flag", { flag: "spotlight", user: u.user, on: !u.status.includes("spotlight") });
        else if (v === "trust") vact("tts.v.trust", { user: u.user, on: !u.trusted });
        else if (v === "reset") vact("tts.v.reset", { user: u.user });
        else if (v === "forget" && await ask("Forget this viewer?", `${u.user}'s voice, volume, mutes and history are cleared.`, "Forget")) vact("tts.v.forget", { user: u.user }); } },
      h("option", { value: "" }, "More ▾"), h("option", { value: "exclusive" }, "🔒 Give them an exclusive voice…"),
      h("option", { value: "spot" }, u.status.includes("spotlight") ? "⭐ Out of the spotlight" : "⭐ Spotlight (only they're read)"),
      h("option", { value: "trust" }, u.trusted ? "Not trusted any more" : "✓ Trusted (can use trusted-only voices)"),
      h("option", { value: "history" }, "🕘 Voice history…"), h("option", { value: "reset" }, "Back to the default voice"), h("option", { value: "forget" }, "Forget this viewer…"));
    const vol = (u) => { const r = h("input", { type: "range", min: 0, max: 200, step: 10, value: u.volume, class: "vvol", title: "This viewer's volume (100% = normal)" });
      const l = h("span", { class: "muted small vvl" }, u.volume + "%"); r.oninput = () => l.textContent = r.value + "%"; r.onchange = () => vact("tts.v.volume", { user: u.user, v: +r.value });
      return h("span", { class: "row", style: { margin: 0, flexWrap: "nowrap", gap: "4px" } }, r, l); };
    const pills = (u) => [u.status.includes("muted") ? h("span", { class: "pill bad" }, "muted") : null, u.short_mute ? h("span", { class: "pill bad" }, "muted · " + u.short_mute) : null,
      u.status.includes("locked") ? h("span", { class: "pill warn", title: "Can't change their own voice" }, "🔒 locked") : null,
      u.status.includes("spotlight") ? h("span", { class: "pill warn" }, "⭐ spotlight") : null, u.trusted ? h("span", { class: "pill ok" }, "trusted") : null,
      u.exclusive ? h("span", { class: "pill" }, "exclusive voice") : null];
    const row = (u) => h("tr", { class: u.status.includes("muted") || u.short_mute ? "off" : "" },
      h("td", { title: u.seen ? "Last seen " + u.seen : "" }, (u.badges || []).map((b) => BADGE[b] ? h("span", { class: "badge-i", title: BADGE[b][1] }, BADGE[b][0]) : null), h("b", {}, u.display || u.user),
        u.seen ? h("div", { class: "muted small" }, "seen " + u.seen) : null),
      h("td", {}, voiceSel(u)),
      h("td", {}, vol(u)),
      h("td", { class: "vpills" }, pills(u)),
      h("td", { style: { textAlign: "right", whiteSpace: "nowrap" } }, muteSel(u),
        h("button", { class: "ghost small", title: u.status.includes("locked") ? "Let them change their own voice again" : "Stop them changing their own voice (mods: !lock name)", onclick: () => vact("tts.v.lock", { user: u.user, on: !u.status.includes("locked") }) }, u.status.includes("locked") ? "🔓 Unlock" : "🔒 Lock"),
        more(u)));
    const trustedBtn = h("button", { class: "ghost", onclick: () => trustedModal(T, () => poll1()) });
    const tbody = h("tbody");
    const table = h("div", { class: "table-wrap", style: { maxHeight: "calc(100vh - 330px)" } }, h("table", { class: "viewers" },
      h("thead", {}, h("tr", {}, h("th", {}, "Viewer"), h("th", {}, "Voice"), h("th", {}, "Volume"), h("th", {}, ""), h("th", {}, ""))), tbody));
    const empty = h("div", { class: "empty-note" });
    function update() {
      trustedBtn.textContent = `Trusted viewers (${T.trusted.length})…`;
      const ql = vq.toLowerCase();
      const list = T.viewers.filter((u) => !vq || `${u.user} ${u.display} ${u.voice}`.toLowerCase().includes(ql));
      table.classList.toggle("hidden", !list.length);
      empty.classList.toggle("hidden", !!list.length);
      empty.textContent = vq ? "Nobody matches." : "Viewers show up here once they pick a voice with !voice, or when you add one.";
      placeRows(tbody, keyedRows(rowsU, list.map((u) => ["u:" + u.user, JSON.stringify([u, T.default, packBy[u.voice] ? packBy[u.voice].num : 0]), () => row(u)])));
    }
    return {
      root: h("div", { class: "card" },
        h("div", { class: "row" }, h("span", { class: "muted" }, "Who picked which voice. Everyone else gets the default voice."), h("span", { class: "grow" }), search,
          h("button", { class: "btn primary", onclick: () => addViewerModal(T, () => poll1()) }, "+ Add viewer…"),
          trustedBtn,
          h("button", { class: "ghost", title: "Copy who uses which voice, plus locks, mutes, trusted viewers and volumes - to move them to another PC or copy of Chat TTS", onclick: async () => { const r = await act("tts.viewers_export"); if (!r) return; try { await navigator.clipboard.writeText(r.text); toast(`Copied ${r.count} viewers' voices`); } catch { toast("Couldn't copy"); } } }, "📋 Copy"),
          h("button", { class: "ghost", title: "Paste viewers' voices copied with 📋 Copy (here or on another PC)", onclick: () => viewersImportModal(() => poll1()) }, "📥 Paste…")),
        table, empty,
        h("div", { class: "muted small", style: { marginTop: "8px" } }, "Locked = can't change their own voice · Muted = never read · Spotlight = while anyone is spotlighted, only they're read · Trusted = can use trusted-only voices. Mods can type !mute, !lock, !spotlight and !setvoice.")),
      update,
    };
  }
  poll();
  return () => { alive = false; };
};

// ------------------------------------------------------------------------------------------- Tests
const TESTS = [
  ["bench", "⚡", "Chat TTS voices", "Get voice packs, and test how fast each kind is on this PC while you game."],
  ["asr", "💬", "Caption engines", "Pick and download the engine that writes your captions, and test them on a clip."],
  ["spk", "👥", "Who's talking", "Optional speaker colours: the detectors, and a test to compare them."],
  ["similar", "🎭", "Look-alike voices", "Check your Chat TTS list for voices that sound like the same person."],
];
PAGES.tests = (el) => {
  let which = store.get("testsWhich", "bench"), D = null, SUM = {}, pid = store.get("testsPid", ""), people = 0, same = 0.82, alive = true;
  const wrap = h("div", { class: "tests" }); el.append(wrap);
  const nav = h("div", { class: "tnav" }), main = h("div", { class: "card tmain" });
  wrap.append(nav, main);
  let lastLoad = "";
  async function load(quiet) {
    const q = new URLSearchParams({ which, pid, people, same });
    const r = await get("/api/tests?" + q).catch(() => null);
    if (!r) return;
    const k = which + JSON.stringify(r);
    if (quiet && k === lastLoad && D) return;
    lastLoad = k;
    D = r[which]; SUM = r.summary || {};
    if (D && D.pid) pid = D.pid;
    draw();
  }
  async function tact(a, args = {}) { const r = await act(a, { which, pid, people, same, ...args }); if (r) { D = r[which] || D; draw(); } return r; }
  function drawNav() {
    fill(nav, h("div", { class: "muted small", style: { margin: "2px 4px 8px" } }, "Engines and tests"), TESTS.map(([k, icon, name, desc]) =>
      h("div", { class: "tcard" + (k === which ? " on" : ""), onclick: () => { which = k; store.set("testsWhich", k); D = null; if (watch) { watch.player.clear(); watch = null; } drawNav(); fill(main, h("div", { class: "empty-note" }, "Loading…")); load(); } },
        h("div", { class: "ticon" }, icon), h("div", {}, h("div", { class: "t" }, name), h("div", { class: "m" }, desc),
          SUM[k] ? h("div", { class: "s" }, SUM[k]) : null))));
  }
  function draw() { drawNav(); if (!D) return; ({ bench: drawBench, asr: drawAsr, spk: drawSpk, similar: drawSimilar })[which](); }
  const ago = (ts) => { if (!ts) return ""; const m = Math.round((Date.now() / 1000 - ts) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`; };
  const metric = (label, val, frac, tip, tone) => h("div", { class: "metric", title: tip },
    h("div", { class: "ml" }, label), h("div", { class: "mv" }, val ?? "—"),
    h("div", { class: "mbar" }, h("div", { class: tone || "", style: { width: Math.max(0, Math.min(1, frac || 0)) * 100 + "%" } })));

  const adviceBox = (text, ...extra) => text ? h("div", { class: "advice" }, h("span", { class: "ai" }, "💡"), h("div", { style: { flex: 1 } }, text), ...extra) : null;

  // ---- voice speed
  function drawBench() {
    const B = D;
    const rows = B.rows.map((r) => {
      const has = r.latency != null;
      const tone = (v, good, ok) => v == null ? "" : v <= good ? "good" : v <= ok ? "ok" : "bad";
      return h("div", { class: "brow" + (r.testing ? " testing" : "") },
        h("div", { class: "bhead" }, h("div", { style: { flex: 1, minWidth: 0 } }, h("div", { class: "t" }, r.kind, h("span", { class: "m", style: { fontWeight: 400, marginLeft: "8px" } }, r.voice)),
            r.advice ? h("div", { class: "adv" }, r.advice) : null),
          r.need ? h("button", { class: "btn small", onclick: () => tact("tests.voices.get", r.need).then(() => toast("Downloading - it shows in the activity bar")) }, `⬇ Get these voices (${r.need.size})`) : null,
          r.testing ? h("span", { class: "pill warn" }, "testing…") : r.verdict ? h("span", { class: "pill verdict " + (r.tag || ""), title: r.verdict }, r.need && /skipped/.test(r.verdict) ? "not downloaded" : r.verdict) : h("span", { class: "pill" }, r.need ? "not downloaded" : "not tested"),
          h("div", { class: "bact" },
            h("button", { class: "ghost small", disabled: !r.sample, title: r.sample ? "Hear what it made" : "Run the test first", onclick: () => tact("tests.bench.play", { kind: r.kind }) }, "▶ Hear it"),
            h("button", { class: "ghost small", disabled: B.running, onclick: () => tact("tests.bench.run", { only: r.kind }) }, "Test only this"))),
        has ? h("div", { class: "metrics" },
          metric("Starts after", `${r.latency} s`, r.latency / 3, "How long a typical chat message takes before it can be heard. Under 1 s feels instant.", tone(r.latency, 1, 2.5)),
          metric("Speed", `${r.speed}× realtime`, Math.min(1, r.speed / 20), "Seconds of speech made per second of work. Higher is better.", r.speed >= 3 ? "good" : r.speed >= 1.2 ? "ok" : "bad"),
          metric("CPU while talking", r.talk != null ? `${r.talk}%` : null, (r.talk || 0) / 40, "The average cost to the whole processor while chat is read non-stop. Under 8% is light.", tone(r.talk, 8, 20)),
          metric("CPU making", r.cpu != null ? `${r.cpu}% · peak ${r.cpu_peak}%` : null, (r.cpu || 0) / 100, "% of the whole processor while a message is being made."),
          metric("Memory", r.ram != null ? `${r.ram} MB` : null, (r.ram || 0) / 2000, "Extra memory the voice takes once loaded."),
          metric("GPU", r.gpu != null ? `${r.gpu}% · ${r.vram} GB` : r.no_gpu ? "no NVIDIA card" : null, (r.gpu || 0) / 100, "Graphics card use while making speech."),
          metric("First load", `${r.load} s`, r.load / 10, "How long the voice takes to load the first time after Chimpanzee starts."))
          : null);
    });
    fill(main,
      h("div", { class: "thead" }, h("div", {}, h("h2", {}, "⚡ Chat TTS voices"), h("div", { class: "muted" }, "Every kind of voice Chat TTS can use. Get the packs you want, then test how they run on this PC."))),
      adviceBox(B.advice, h("button", { class: "ghost small", onclick: () => libraryModal() }, "📚 Browse every voice…")),
      testPanel("Voice speed test", "Makes a short, a medium and a long chat message with one voice of each kind (yours if they're in your list) while watching the processor, memory and graphics card. Run it with your game open to see the real effect. Results show on each voice below.",
        h("div", { class: "row", style: { margin: 0 } },
          h("button", { class: "btn", onclick: async () => { const r = await get("/api/tests?which=bench"); copyText(benchText(r.bench)); } }, "Copy results"),
          h("button", { class: "btn primary runbtn", disabled: B.running, onclick: () => tact("tests.bench.run") }, B.running ? "Testing…" : "▶ Run the test")),
        h("div", { class: "muted small" }, B.msg || (B.when ? `Last run ${ago(B.when)}.` : "Not run yet - voices that aren't downloaded are skipped."))),
      h("h4", { class: "secth" }, "Voice kinds"),
      h("div", { class: "brows" }, rows),
      (B.extra || []).length ? h("div", { class: "tsec" }, h("h4", {}, "More you can download"), B.extra.map((x) => h("div", { class: "brow" },
        h("div", { class: "bhead" }, h("div", { style: { flex: 1 } }, h("div", { class: "t" }, x.name), h("div", { class: "adv" }, x.advice)),
          h("button", { class: "btn small", onclick: async () => { if (await ask("Download it?", `${x.name}: ${x.size}.`, "Download")) { tact("tests.voices.get", x); toast("Downloading - it shows in the activity bar"); } } }, `⬇ Download (${x.size.replace(/ \(.*/, "")})`))))) : null);
  }
  function benchText(B) {
    const cols = ["Kind", "Voice", "First load", "Starts after", "Speed", "CPU making", "CPU while talking", "Memory", "GPU", "While streaming"];
    return [cols.join("\t")].concat(B.rows.map((r) => [r.kind, r.voice, r.load != null ? r.load + " s" : "", r.latency != null ? r.latency + " s" : "", r.speed ? r.speed + "× realtime" : "",
      r.cpu != null ? `${r.cpu}% / ${r.cpu_peak}%` : "", r.talk != null ? r.talk + "%" : "", r.ram != null ? r.ram + " MB" : "", r.gpu != null ? `${r.gpu}% · ${r.vram} GB` : r.no_gpu ? "no NVIDIA card" : "", r.verdict || ""].join("\t"))).join("\n");
  }

  // ---- speech engines
  // clips to test on, as cards you click (newest first)
  function clipSel(clips, label) {
    return h("div", { class: "clippick" }, clips.map((c) => h("button", { class: "cpc" + (c.id === pid ? " on" : ""), title: label(c), onclick: () => { pid = c.id; store.set("testsPid", pid); load(); } },
      h("span", { class: "cpc-t" }, c.name), h("span", { class: "cpc-m" }, label(c).slice(c.name.length).replace(/^\s*[·(]?\s*/, "").replace(/\)$/, "") || " "))));
  }
  // the part of a page that actually runs a test: boxed and labelled so it's clearly a test
  const testPanel = (title, note, runBtn, ...kids) => h("section", { class: "testpanel" },
    h("div", { class: "tp-h" }, h("span", { class: "tp-tag" }, "🧪 TEST"), h("b", {}, title), h("span", { class: "grow" }), runBtn),
    note ? h("div", { class: "muted small", style: { margin: "2px 0 8px" } }, note) : null, ...kids);
  const norm = (w) => w.toLowerCase().replace(/[^\p{L}\p{N}']/gu, "");
  function drawAsr() {
    const A = D, O = A.options || { rows: [] };
    const res = Object.fromEntries(A.engines.map((e) => [e.id, e]));
    const ranIds = A.engines.filter((e) => e.text).map((e) => e.id);
    const bags = Object.fromEntries(ranIds.map((id) => [id, new Set(res[id].text.split(/\s+/).map(norm).filter(Boolean))]));
    const agree = (id) => {
      if (ranIds.length < 2) return null;
      const ws = res[id].text.split(/\s+/).map(norm).filter(Boolean); if (!ws.length) return 0;
      const ok = ws.filter((n) => ranIds.filter((j) => j !== id && bags[j].has(n)).length >= (ranIds.length - 1) / 2).length;
      return Math.round(ok / ws.length * 100);
    };
    const heard = (id) => res[id].text.split(/\s+/).map((w) => {
      const n = norm(w); if (!n || ranIds.length < 2) return w + " ";
      const others = ranIds.filter((j) => j !== id && bags[j].has(n)).length;
      return others < (ranIds.length - 1) / 2 ? h("mark", { title: "Most of the other engines didn't hear this word" }, w + " ") : w + " ";
    });
    const rows = O.rows.map((o) => {
      const r = res[o.id], ran = r && r.text, ag = ran ? agree(o.id) : null;
      return h("div", { class: "brow" + (o.in_use ? " inuse" : "") },
        h("div", { class: "bhead" }, h("div", { style: { flex: 1, minWidth: 0 } },
            h("div", { class: "t" }, o.name, o.tag ? h("span", { class: "pill " + (o.tag === "Recommended" ? "ok" : ""), style: { marginLeft: "8px", fontWeight: 400 } }, o.tag) : null),
            h("div", { class: "adv" }, o.advice), h("div", { class: "m" }, [o.gpu, o.size].filter(Boolean).join(" · "))),
          o.in_use ? h("span", { class: "pill ok" }, "✓ makes your captions")
            : o.installed ? h("button", { class: "btn small primary", onclick: () => tact("tests.eng.use", { id: o.id }).then(() => toast(`${o.name} now makes new captions`)) }, "Use this one")
            : !o.local ? h("button", { class: "btn small", onclick: () => go("settings", "settings.engines") }, "Add API key…")
            : o.status === "Installing…" ? h("span", { class: "pill warn" }, "downloading…")
            : h("button", { class: "btn small", onclick: async () => { if (await ask(`Download ${o.name}?`, `About ${o.size || "a few GB"}. It runs on this PC and only downloads once.`, "Download")) { tact("tests.eng.install", { id: o.id }); toast("Downloading - it shows in the activity bar"); } } }, `⬇ Download${o.size ? " (" + o.size.replace(/ incl.*| \(.*/, "") + ")" : ""}`)),
        ran ? h("div", { class: "metrics" },
          metric("Words heard", String(r.words), Math.min(1, r.words / Math.max(...ranIds.map((j) => res[j].words), 1)), "How many words it wrote down."),
          metric("Took", `${r.secs} s`, Math.min(1, r.secs / Math.max(...ranIds.map((j) => res[j].secs || 0), 1)), "Time to do the whole clip on this PC.", r.secs <= 10 ? "good" : r.secs <= 30 ? "ok" : "bad"),
          ag != null ? metric("Agrees with the others", `${ag}%`, ag / 100, "Share of its words most of the other engines also heard. Higher usually means fewer mistakes.", ag >= 90 ? "good" : ag >= 75 ? "ok" : "bad") : null) : null,
        ran ? h("details", { class: "heard" }, h("summary", {}, "What it heard"), h("div", { class: "atext" }, heard(o.id))) : null);
    });
    const missing = O.rows.filter((o) => o.local && !o.installed && o.status !== "Installing…").length;
    fill(main,
      h("div", { class: "thead" }, h("div", {}, h("h2", {}, "💬 Caption engines"), h("div", { class: "muted" }, "The engine that turns what's said into your captions."))),
      adviceBox(O.advice),
      A.clips.length ? testPanel("Caption engine test", "Runs every downloaded engine on one clip, on this PC: what each heard, how long it took, and how much it agrees with the others (words most others didn't hear are highlighted). Results show on each engine below.",
          h("button", { class: "btn primary runbtn", disabled: A.running, onclick: () => tact("tests.asr.run", { pid }) }, A.running ? "Testing…" : "▶ Run the test"),
          clipSel(A.clips, (c) => c.name + (c.tested ? "  ✓ tested" : "")),
          A.running ? h("div", { class: "muted small" }, "Running - the bar at the top shows how far along.") : null)
        : h("div", { class: "muted small" }, "Get a clip with sound to test the engines on."),
      h("div", { class: "row secth" }, h("h4", { style: { margin: 0 } }, "Your options"), h("span", { class: "grow" }),
        missing ? h("button", { class: "btn small", onclick: async () => { if (await ask("Download every engine?", "That's a lot of downloads (several GB). They're already listed best first, from our own test on an RTX 4060 - so the top ones are usually all you need. Download them all anyway to run your own test?", "Download all")) { tact("tests.asr.install"); toast("Downloading - it shows in the activity bar"); } } }, `⬇ Download all (${missing})`) : null),
      h("div", { class: "muted small", style: { margin: "-2px 0 8px" } }, "Listed best first, from our own test on an RTX 4060 with this channel's clips. Your PC and clips may differ, so you can run your own test above."),
      h("div", { class: "brows" }, rows));
  }

  // ---- who's talking
  function whoOptions(P) {
    return h("div", { class: "tsec" }, h("h4", {}, "Your options"),
      h("div", { class: "advice warnbox" }, h("span", { class: "ai" }, "⚠"), h("div", {}, "Every detector makes mistakes, so its colours need checking by hand in the Editor - that's why this is off by default. Use the test below to see which suits your clips before turning one on.")),
      h("div", { class: "brows" }, (P.who || []).map((w) => h("div", { class: "brow" + (w.on ? " inuse" : "") },
        h("div", { class: "bhead" }, h("div", { style: { flex: 1, minWidth: 0 } }, h("div", { class: "t" }, w.name), h("div", { class: "adv" }, w.desc),
            null),
          w.on ? h("span", { class: "pill ok" }, "✓ in use")
            : w.installed || w.key === "none" ? h("button", { class: "btn small primary", onclick: () => tact("tests.eng.who", { key: w.key }).then(() => toast("Used for new clips")) }, "Use this")
            : h("button", { class: "btn small", onclick: async () => { if (await ask(`Download ${w.name.split(" —")[0]}?`, `About ${w.size || "a few hundred MB"}.${w.key === "pyannote" && !P.hf ? "\n\nIt also needs a free Hugging Face sign-in (Settings → Speech engines)." : ""}`, "Download")) { tact("tests.eng.install", { id: w.key }); toast("Downloading - it shows in the activity bar"); } } }, `⬇ Download${w.size ? " (" + w.size.replace(/ \(.*/, "") + ")" : ""}`))))));
  }
  // the clip itself, played right in the test panel: made once and kept across redraws so it doesn't stop
  let watch = null;
  function watchBox(open) {
    if (watch && watch.pid !== pid) { watch.player.clear(); watch = null; }
    if (!watch && !open) return null;
    if (!watch) {
      const box = h("div", { class: "spkwatch" });
      const player = new Player(box, { pageKeys: true, emptyText: "" });
      const clip = (P0) => (P0.clips || []).find((c) => c.id === pid);
      watch = { pid, box, player, rows: [] };
      player.load({ src: withT("/proxy.mp4?pid=" + pid), title: (clip(D) || {}).name || "", sub: "The clip as it came" }, false);
      player.va.addEventListener("timeupdate", () => markNow());
    }
    return watch;
  }
  function markNow() {
    if (!watch) return;
    const t = watch.player.now();
    let cur = null;
    for (const r of watch.rows) if (r.t <= t + 0.05) cur = r;
    for (const r of watch.rows) r.tr.classList.toggle("now", r === cur);
  }
  function watchAt(t) {
    const w = watchBox(true); draw();
    const v = w.player.va;
    const go = () => { w.player.seekTo(Math.max(0, t - 0.15)); w.player.play(); };
    if (v.readyState >= 1) go(); else v.addEventListener("loadedmetadata", go, { once: true });
  }
  function drawSpk() {
    const P = D;
    if (!P.clips.length) { fill(main, h("h2", {}, "👥 Who's talking"), whoOptions(P), h("div", { class: "empty-note" }, "No clips with captions yet to compare them on.")); return; }
    const C = P.colors || [];
    const head = (P.cols || []).map((c) => h("th", {}, h("div", {}, c.name, c.in_use ? h("span", { class: "pill ok", style: { marginLeft: "6px" } }, "✓") : null),
      h("div", { class: "m" }, c.note),
      c.key !== "clip" ? h("button", { class: "ghost small", style: { marginTop: "4px" }, disabled: c.in_use, onclick: () => useIt(c) }, c.in_use ? "In use" : "Use this one") : null));
    const w = watchBox(false);
    const rows = (P.lines || []).map((ln) => ({ t: ln.t, tr: h("tr", { class: "seekrow", title: "Click to watch this line", onclick: () => watchAt(ln.t) },
      h("td", { class: "muted" }, h("span", { class: "tplay" }, "▶"), fmt(ln.t).replace(/\.\d$/, "")), h("td", { class: "said", title: ln.text }, ln.text),
      ln.cells.map((c) => c ? h("td", { style: { color: C[c.n % C.length], fontWeight: 700 } }, c.label + (c.others.length ? ` (+${c.others.map((o) => o + 1).join(", ")})` : "")) : h("td", {}, "-"))) }));
    if (w) { w.rows = rows; setTimeout(markNow); }
    const body = rows.map((r) => r.tr);
    fill(main,
      h("div", { class: "thead" }, h("div", {}, h("h2", {}, "👥 Who's talking"), h("div", { class: "muted" }, "Gives each person their own caption colour."))),
      whoOptions(P),
      testPanel("Who's talking test", "Each line of the clip, with who each detector thinks said it - the same colour means the same person. Chat read out by TTS is left out (those are viewers, not people in the room).",
        h("div", { class: "row", style: { margin: 0 } },
          h("button", { class: "btn", disabled: !(P.cols || []).length || (P.cols || []).length < 2, onclick: async () => { if (!P.captions_done) return toast("This clip's captions aren't finished yet."); if (await ask("Watch them side by side?", `Renders the clip ${(P.cols || []).length} times (once per guess) into one side-by-side video. A minute or two.`, "Make it")) tact("tests.spk.watch", { pid }); } }, "🎬 Watch side by side"),
          P.running ? h("button", { class: "btn", onclick: () => act("jobs.cancel_lane", { lane: "speech" }) }, "■ Stop") : null,
          h("button", { class: "btn primary runbtn", disabled: P.running, onclick: () => tact("tests.spk.run", { pid, people: 0 }) }, P.running ? "Testing…" : "▶ Run the test")),
        clipSel(P.clips, (c) => `${c.name}  (${c.people} people${c.tested ? " ✓ tested" : ""})`),
        h("div", { class: "row spkclip" },
          w ? h("button", { class: "btn", onclick: () => { watch.player.clear(); watch = null; draw(); } }, "✕ Hide the clip")
            : h("button", { class: "btn primary", onclick: () => watchAt(0) }, "▶ Watch the clip"),
          h("button", { class: "ghost small", title: "Open the video file in your usual video player", onclick: () => act("clip.open_source", { pid }) }, "Open file"),
          h("button", { class: "ghost small", title: "Show the video file in its folder", onclick: () => act("clip.source_folder", { pid }) }, "📁 Show in folder"),
          h("button", { class: "ghost small", onclick: () => { store.set("editPid", pid); store.set("editTab", "transcript"); go("clips", "edit"); } }, "Open the clip in the Editor"),
          h("span", { class: "muted small" }, "Click a line to watch it.")),
        w ? w.box : null,
        h("div", { class: "table-wrap", style: { maxHeight: "460px" } }, h("table", { class: "spk" }, h("thead", {}, h("tr", {}, h("th", {}, ""), h("th", {}, "What was said"), head)), h("tbody", {}, body)))));
  }
  async function useIt(c) {
    const people2 = (c.key.split("#")[1] || "");
    let always = false;
    if (people2) always = await ask("Always say how many people?", `Always tell it there are ${people2} people in new clips? Only say yes if that's nearly always true (you can change it in Settings).`, "Yes, always", "No");
    const apply = await ask(`${c.name} is now used for new clips`, "Put its guess on this clip too (and make its reel again)?", "Yes, this clip too", "Just new clips");
    tact("tests.spk.use", { pid, id: c.key, always, apply });
  }

  // ---- look-alike voices
  function drawSimilar() {
    const V = D;
    const slider = h("input", { type: "range", min: 0.7, max: 0.95, step: 0.01, value: same, style: { width: "180px" } });
    slider.onchange = () => { same = +slider.value; load(); };
    slider.oninput = () => { sv.textContent = Math.round(slider.value * 100) + "%"; };
    const sv = h("b", {}, Math.round(same * 100) + "%");
    const groups = V.groups.map((g) => h("div", { class: "sgroup" }, h("div", { class: "row", style: { margin: "0 0 6px" } }, h("span", { class: "pill warn" }, `${g.score}% alike`), h("span", { class: "muted small" }, `${g.voices.length} voices - keep one`)),
      g.voices.map((v) => h("div", { class: "svoice" },
        h("button", { class: "ghost small", title: "Hear it say the test line", onclick: () => tact("tests.similar.play", { name: v.name, voice: v.voice }) }, "▶"),
        h("div", { style: { flex: 1, minWidth: 0 } }, h("b", {}, v.name), h("div", { class: "m" }, v.label)),
        v.in_list ? h("button", { class: "ghost small", onclick: async () => { if (await ask("Take it off your list?", `'${v.name}' is removed from your Chat TTS voices. Viewers using it go back to the default.`, "Remove")) tact("tests.similar.remove", { name: v.name }); } }, "Remove from my list") : h("span", { class: "muted small" }, "removed")))));
    fill(main,
      h("div", { class: "thead" }, h("div", {}, h("h2", {}, "🎭 Look-alike voices"), h("div", { class: "muted" }, "Make your Chat TTS list shorter without losing variety."))),
      testPanel("Look-alike check", "Each voice in your list says the same line, and voices that sound like the same person are grouped. Online voices need the internet; a few seconds per voice.",
        V.running ? h("button", { class: "btn", onclick: () => tact("tests.similar.stop") }, "■ Stop") : h("button", { class: "btn primary runbtn", onclick: () => tact("tests.similar.run") }, `▶ Check my ${V.voices} voices`)),
      adviceBox("A shorter list of clearly different voices is easier for viewers to pick from. Keep the one you like best from each group - viewers using a removed voice go back to the default.",
        h("button", { class: "ghost small", onclick: () => libraryModal() }, "📚 Browse every voice…")),
      h("div", { class: "row" }, h("span", { class: "muted" }, "How alike"), slider, sv, h("span", { class: "muted small" }, "(right = only near-identical)")),
      h("div", { class: "muted small", style: { margin: "4px 0 10px" } }, V.msg || (V.checked ? `${V.groups.length} group(s) out of ${V.checked} voices checked${V.when ? " " + ago(V.when) : ""}.` : "Not checked yet.")),
      V.checked && !V.groups.length ? h("div", { class: "empty-note" }, "None of your voices sound alike at this setting.") : h("div", { class: "sgroups" }, groups));
  }

  // live updates: only redrawn when something changed (and not while a slider is held or a box typed in)
  const off = onSnap(() => load(true));
  (async () => { while (alive) { await new Promise((r) => setTimeout(r, 1200)); if (D && D.running && !userBusy(wrap)) load(true); } })();
  load();
  return () => { alive = false; off(); if (watch) watch.player.clear(); };
};
function srtTime(t) {
  const ms = Math.max(0, Math.round(t * 1000)), hh = Math.floor(ms / 3600000), mm = Math.floor(ms / 60000) % 60, ss = Math.floor(ms / 1000) % 60;
  return `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")},${String(ms % 1000).padStart(3, "0")}`;
}
function copyText(t) {
  try { navigator.clipboard.writeText(t).then(() => toast("Copied")); } catch { toast("Couldn't copy"); }
}

// ------------------------------------------------------------------------------------------- Review
PAGES.review = (el) => {
  // which list: asked for (Home's Review, a stream that just ended), else a stream nobody has reviewed yet,
  // else what was picked here earlier (while that's still the newest stream), else My clips
  let mode = S.navArgs.mode || "";
  let sid = S.navArgs.sid || "", vid = S.navArgs.vid || store.get("reviewVid", ""), vtab = S.navArgs.tab || "best";
  const want = S.navArgs.pid || "";
  S.navArgs = {};
  const wrap = h("div", { class: "review" }); el.append(wrap);
  const bar = h("div", { class: "card rbar" }), body = h("div", { class: "rbody" });
  wrap.append(bar, body);
  let cleanup = null, fresh = "", gone = false;
  const MODES = [["clips", "✂ My clips"], ["stream", "📺 Clips from my stream"], ["vod", "🎞 Whole streams"]];
  const NOTE = { clips: "Your clips from Home: watch each, keep or skip it, pick its look, then post the kept ones.",
    stream: "The clips viewers made during your stream: watch each, keep or skip it, then post the kept ones.",
    vod: "Any past stream: its best moments (picked from sound, chat and an AI's rating), biggest laughs and funniest TTS." };
  function drawBar() {
    fill(bar, h("div", { class: "row", style: { margin: 0, flexWrap: "nowrap" } },
      h("div", { class: "itabs modetabs" }, MODES.map(([k, l]) =>
        h("button", { class: "tab" + (mode === k ? " on" : ""), onclick: () => { if (mode === k) return; mode = k; sid = ""; S.reviewPick = { mode: k, fresh }; show(); } }, l))),
      h("span", { class: "muted small" }, NOTE[mode])));
  }
  function show() { drawBar(); if (cleanup) cleanup(); fill(body); cleanup = (mode === "vod" ? vodMode : listMode)(body); }
  if (mode) show();
  else get("/api/review/fresh").catch(() => ({})).then((r) => {
    if (gone) return;
    fresh = (r && r.sid) || "";
    const pk = S.reviewPick;
    mode = pk && pk.fresh === fresh ? pk.mode : fresh ? "stream" : "clips";
    show();
  });
  return () => { gone = true; if (cleanup) cleanup(); };

  // ---- a list to go through: the clips from my stream (a stream session), or My clips (sid "clips" / "clips:all")
  function listMode(host) {
    const kind = mode;
    let sid0 = kind === "clips" ? (sid.startsWith("clips") ? sid : store.get("reviewScope", "clips")) : (sid.startsWith("clips") ? "" : sid);
    let R = null, sel = null, acc = null, first = want;
    const left = h("div", { class: "card rleft" }), right = h("div", { class: "card rright" });
    fill(host, left, right);
    const player = new Player(right, { emptyText: "Pick a clip to watch it", pageKeys: true });
    const info = h("div", { class: "rinfo" });
    right.append(info);
    // ---- face / gameplay boxes: what the detector found, swapped with a click (or B / G / S)
    let B = null, waitReel = null, remakeT = null, remakePid = null;
    const boxBar = h("div", { class: "boxbar" });
    const still = h("div", { class: "rstill hidden", title: "Play to watch it with the new boxes", onclick: () => player.play() }, h("img", { alt: "" }), h("span", { class: "rstill-note" }, "New boxes - the reel is being made again"));
    player.stage.append(still);
    const hideStill = () => still.classList.add("hidden");
    player.va.addEventListener("play", () => {
      if (still.classList.contains("hidden")) return;
      hideStill();
      const p = R && R.rows.find((x) => x.id === sel), proj = S.snap && S.snap.projects.find((x) => x.id === sel);
      if (p && p.stale && proj) { lookSeq++; liveFor = null; playClip(player, proj, { live: true }); }     // the old reel has the old boxes: preview the new ones
    });
    async function loadBoxes(id) { const r = await get("/api/review/boxes?pid=" + id).catch(() => null); if (r && sel === id) { B = r; drawBoxes(); } }
    function remakeSoon(id, ms = 2500) {
      if (remakePid && remakePid !== id) remakeNow();
      clearTimeout(remakeT); remakePid = id;
      remakeT = setTimeout(remakeNow, ms);
    }
    function remakeNow() { clearTimeout(remakeT); const id = remakePid; remakeT = remakePid = null; if (id) act("rs.remake", { pid: id }).catch(() => { }); }
    async function boxAct(op, which, key) {
      if (!sel || !B) return;
      const id = sel, t = player.item ? player.sourceTime() : null;
      const r = await act("rs.boxes", { pid: id, op, which, key }).catch(() => null);
      if (!r || sel !== id) return;
      B = r; drawBoxes();
      if (!r.stale) { hideStill(); if (remakePid === id) { clearTimeout(remakeT); remakeT = remakePid = null; } }
      else {                  // the reel was made with the old boxes: show a still with the new ones straight away
        waitReel = id;
        player.pause();
        const at = t != null && isFinite(t) ? t : (R.rows.find((x) => x.id === id) || {}).trim0 || 0;
        still.querySelector("img").src = withT(`/api/still?pid=${id}&src=${(+at).toFixed(2)}&r=${Date.now()}`);
        still.querySelector(".rstill-note").textContent = op === "chat" ? (r.chat.on ? "Chat on" : "Chat off") + " - the reel is being made again" : "New boxes - the reel is being made again";
        still.classList.remove("hidden");
        remakeSoon(id);
      }
      const nm = (list, k) => ((list || []).find((c) => c.key === k) || {}).label || "";
      if (op === "chat") toast((r.chat.on ? "Chat in the reel" : "Chat left out") + (r.chat.auto ? " (as the look says)" : ""));
      else if (op === "swap") toast(r.swapped ? "Swapped the face and gameplay boxes" : "Swapped back");
      else if (op !== "pick") toast(which === "face" ? `Face: ${nm(r.face, r.face_on)}` : `Gameplay: ${nm(r.game, r.game_on)}`);
    }
    function chip(c, which, on) {
      const k = 30 / Math.max(1, c.rect[3]), w = Math.max(22, Math.min(58, Math.round(c.rect[2] * k)));
      const fx = (w - c.rect[2] * k) / 2;
      return h("button", { class: "bchip " + which + (on ? " on" : ""), title: which === "chat" ? c.label + (on ? " - in the reel (click to leave it out)" : " - left out (click to show it)") : c.label + (on ? " (in use)" : " - click to use it"),
        style: { width: w + "px", backgroundImage: `url("${frameUrl()}")`, backgroundSize: `${B.w * k}px ${B.h * k}px`, backgroundPosition: `${fx - c.rect[0] * k}px ${-c.rect[1] * k}px` },
        onclick: (e) => { e.currentTarget.blur(); if (which === "chat") boxAct("chat", !on); else if (!on) boxAct("pick", which, c.key); } });
    }
    // the stream chat: its cut-out, and a switch to put it in the reel or leave it out (C)
    function chatGroup() {
      const C = B.chat;
      if (!C || !C.scanned) return null;
      if (!C.rect) return h("div", { class: "bgroup nochat", title: "No stream chat found on screen in this clip (draw one in Editor if there is)" }, h("span", { class: "blbl chat" }, "Chat"), h("span", { class: "muted small" }, "no chat"));
      const tip = (C.on ? "In the reel" : "Left out") + (C.auto ? " - as the look says" : " - your choice for this clip (the look says " + (C.look ? "on" : "off") + ")") + " (C)";
      const sw = h("input", { type: "checkbox" }); sw.checked = !!C.on;
      sw.onchange = () => boxAct("chat", sw.checked);
      return h("div", { class: "bgroup" }, h("span", { class: "blbl chat", title: "The green box - the stream's chat" }, "Chat"),
        chip({ rect: C.rect, label: "Stream chat" }, "chat", C.on),
        h("label", { class: "toggle bsw", title: tip, onclick: (e) => e.currentTarget.blur() }, sw, h("span", { class: "sw" })),
        h("kbd", { title: "C = chat in the reel on / off" }, "C"));
    }
    function frameUrl() {
      const p = R && R.rows.find((x) => x.id === sel);
      const at = p ? Math.round(((p.trim0 || 0) + Math.min(4, (p.dur || 10) * 0.3)) * 10) / 10 : 1;
      return withT(`/api/frame?pid=${sel}&at=${at}`);
    }
    function drawBoxes() {
      if (!B || B.none || B.pid !== sel || (!B.face.length && !B.game.length && !(B.chat && B.chat.rect))) {
        fill(boxBar, B && B.looking ? h("span", { class: "muted small" }, "Looking for the face and gameplay…") : null);
        return;
      }
      const group = (which, label, list) => list.length ? h("div", { class: "bgroup" }, h("span", { class: "blbl " + which, title: which === "face" ? "The yellow box - goes in the face part of the reel" : "The blue box - goes in the gameplay part of the reel" }, label),
        list.map((c) => chip(c, which, c.key === B[which + "_on"])), list.filter((c) => c.key !== "hand").length > 1 ? h("kbd", { title: `${which === "face" ? "B" : "G"} = next one, Shift+${which === "face" ? "B" : "G"} = the one before` }, which === "face" ? "B" : "G") : null) : null;
      fill(boxBar, group("face", "Face", B.face), group("game", "Game", B.game), chatGroup(), h("span", { class: "grow" }),
        B.swap ? h("button", { class: "ghost small bswap" + (B.swapped ? " on" : ""), title: "Swap the face and gameplay boxes - for when they're the wrong way round (S)", onclick: (e) => { e.currentTarget.blur(); boxAct("swap"); } }, "⇅ Swap", h("kbd", {}, "S")) : null);
    }

    // ---- the clip's look: a dropdown and ▲ ▼ (or [ ]). The preview changes at once (drawn live from the clip,
    // as Home's look picker does); the look is kept for the clip and its reel made again in the background.
    let LOOKS = null, lookSeq = 0, liveFor = null, lookKey = "";
    const lookReel = new ClipReel(h("div"), player.va);
    const lookRow = h("div", { class: "row lookrow" });
    get("/api/looks").then((r) => { LOOKS = r; drawLook(); }).catch(() => { });
    stylebook();
    const looksInOrder = () => LOOKS ? [...LOOKS.looks].sort((a, b) => (b.letter === LOOKS.default) - (a.letter === LOOKS.default)) : [];
    const lookOf = (p) => LOOKS && p && (LOOKS.looks.find((x) => x.letter === p.look) || LOOKS.looks.find((x) => x.letter === LOOKS.default));
    const lookName = (x) => `${x.letter} · ${x.name}${x.letter === LOOKS.default ? " ★" : ""}`;
    function drawLook() {
      const p = R && R.rows.find((x) => x.id === sel), cur = lookOf(p);
      const key = p && cur ? [p.id, cur.letter, p.state, p.captions, p.stale, p.rendering, LOOKS.default, LOOKS.looks.length].join("|") : "";
      if (key === lookKey) return;
      lookKey = key;
      if (!key) { fill(lookRow); return; }
      const pickSel = h("select", { class: "rlook", title: "This clip's look ([ and ])", onchange: (e) => { e.target.blur(); setLook(e.target.value); } },
        looksInOrder().map((x) => h("option", { value: x.letter, selected: x.letter === cur.letter }, lookName(x))));
      const arrow = (d, t, tip) => h("button", { class: "ghost small larrow", title: tip, onclick: (e) => { e.currentTarget.blur(); stepLook(d); } }, t);
      const make = p.state === "not made yet" || p.state === "failed";
      fill(lookRow, h("span", { class: "blbl look" }, "Look"), pickSel,
        h("span", { class: "larrows" }, arrow(-1, "▲", "The look before ([)"), arrow(1, "▼", "The next look (])")),
        h("kbd", { title: "[ = the look before, ] = the next one" }, "[ ]"),
        h("span", { class: "grow" }),
        p.stale || p.rendering || p.state === "being made" ? h("span", { class: "pill" }, p.stale ? "Making it again…" : "Making the reel…")
          : make ? h("button", { class: "btn small", title: p.captions === "done" ? "Make the reel in this look" : "Make its captions, then the reel", onclick: async (e) => { e.currentTarget.blur(); await ract("rs.make", { pid: p.id }); toast("Making the reel - it plays here when it's done"); } }, p.state === "failed" ? "🎬 Try again" : "🎬 Make the reel")
          : p.reel && !p.stale ? h("span", { class: "pill ok" }, "✓ Reel ready") : null);
    }
    function stepLook(d) {
      const p = R && R.rows.find((x) => x.id === sel), cur = lookOf(p);
      if (!cur) return;
      const L = looksInOrder(), i = L.findIndex((x) => x.letter === cur.letter);
      setLook(L[(i + d + L.length) % L.length].letter);
    }
    async function setLook(letter) {
      const id = sel, p = R && R.rows.find((x) => x.id === id), lk = LOOKS && LOOKS.looks.find((x) => x.letter === letter);
      if (!p || !lk) return;
      p.look = letter; drawLook();
      const keep = player.item ? { t: player.sourceTime(), playing: !player.va.paused } : null;
      const r = await act("rs.look", { pid: id, letter }).catch(() => null);
      if (!r || sel !== id) return;
      if (r.stale) { p.stale = true; waitReel = id; remakeSoon(id); }
      hideStill();
      if (p.captions === "done") showLive(id, keep, true);
      else toast(`Look ${lk.letter} · ${lk.name} - you'll see it once the captions are made`);
    }
    // the clip as it is now (look, boxes, cuts), drawn live from the clip itself: nothing to wait for
    async function showLive(id, keep, autoplay) {
      const n = ++lookSeq;
      liveFor = id;                 // (asked for: a redraw meanwhile mustn't ask again)
      const [r] = await Promise.all([get("/api/edit?pid=" + id).catch(() => null), stylebook()]);
      const p = R && R.rows.find((x) => x.id === id);
      if (n !== lookSeq || sel !== id || !host.isConnected || !p) return;
      if (!r || r.none) return;
      if (r.chat && r.chat.scanning) setTimeout(() => { if (n === lookSeq && sel === id && host.isConnected) showLive(id, player.item ? { t: player.sourceTime(), playing: !player.va.paused } : keep, autoplay); }, 1500);
      if (keep && player.item && player.item.view === lookReel.root) crossfade(lookReel);
      lookReel.setClip(r);
      lookReel.face = r.layout.face_box; lookReel.faceTrack = false;
      const lk = lookOf(p);
      player.load({ src: withT("/proxy.mp4?pid=" + id), title: p.title, sub: subOf(p),
        badge: lk ? `Look ${lk.letter} · ${lk.name}` + (p.reel ? (p.stale ? " (preview)" : "") : " (preview)") : "", at: keep ? keep.t : null,
        view: lookReel.root, clock: { segs: lookReel.segs, speed: +((r.edit || {}).speed) || 1 }, draw: (t) => lookReel.render(t) }, keep ? keep.playing : autoplay);
    }
    const subOf = (p) => [p.by && `clipped by ${p.by}`, p.views && `${p.views} views`, p.game, fmt(p.dur).replace(/\.\d$/, "")].filter(Boolean).join(" · ") +
      (p.reel ? (p.stale ? " · changed - the reel is being made again" : "") : p.captions === "done" ? " · live preview - the reel isn't made yet" : " · reel not made yet");

    async function load(quiet) {
      const r = await get("/api/review/stream?sid=" + encodeURIComponent(sid0 || "")).catch(() => null);
      if (!r || !host.isConnected) return;
      if (quiet && R && JSON.stringify(r) === JSON.stringify(R)) return;     // a live update with nothing new
      R = r;
      sid0 = R.sid || sid0;
      if (!acc) acc = new Set(R.accounts.filter((a) => a.on).map((a) => a.id));
      draw();
    }
    const ract = async (a, args = {}) => { const r = await act(a, { sid: sid0, ...args }); if (r && r.rows) { R = r; draw(); } return r; };
    // keep: carry on from {t (in the clip), playing} - when its new reel takes over from the preview
    function pick(id, autoplay, fromClick, keep) {
      if (fromClick && id === sel && player.item) { player.toggle(); return; }    // the one playing: pause / play
      if (id !== sel) { if (remakePid) remakeNow(); B = null; fill(boxBar); }
      sel = id; const p = R.rows.find((x) => x.id === id); if (!p) return;
      hideStill(); waitReel = p.stale || !p.reel ? id : null;
      if ((!p.reel || p.stale) && p.captions === "done") showLive(id, null, autoplay);     // not made yet, or changed since
      else {
        lookSeq++; liveFor = null;
        const proj = S.snap && S.snap.projects.find((x) => x.id === id);
        const m = proj ? reelMap(proj) : {};
        player.load({ src: p.reel ? media(p.reel) + "&v=" + Date.now() : "", alt: withT("/proxy.mp4?pid=" + id), title: p.title, sub: subOf(p), ...m,
          at: keep && keep.t != null && isFinite(keep.t) ? (p.reel && m.unmap && player.mode !== "orig" ? m.unmap(keep.t) : keep.t) : null }, keep ? keep.playing : autoplay);
      }
      if (!B || B.pid !== id) loadBoxes(id);
      draw();
    }
    function step(d, autoplay) {
      const ids = R.rows.map((x) => x.id); const i = ids.indexOf(sel);
      const j = Math.max(0, Math.min(ids.length - 1, i + d));
      if (j === i && d > 0) { toast("That was the last one"); return; }
      pick(ids[j], autoplay);
    }
    async function decide(keep) { if (!sel) return; await ract("rs.decide", { pid: sel, keep }); step(1, true); }
    const decideRow = h("div", { class: "row decide" }), longerRow = h("div", { class: "row" });
    const khint = h("div", { class: "khint" }, "K keep · X or Delete skip · ↑ ↓ previous / next · Space play / pause · [ ] look · B face box · G game box · S swap them · C chat on / off");
    let infoFor;
    function drawEmpty() {
      if (kind === "clips") {
        const all = (R.scopes || []).find((s) => s.id === "clips:all");
        fill(left, h("h3", {}, "My clips"), h("div", { class: "empty-note" }, R.sid === "clips" ? "No clips this session yet. Get some on Home and they're here to review." : "No clips yet. Get some on Home and they're here to review."),
          h("div", { class: "row", style: { justifyContent: "center" } }, h("button", { class: "btn primary", onclick: () => go("clips", "home") }, "Go to Home"),
            R.sid === "clips" && all && all.n ? h("button", { class: "btn", onclick: () => { sid0 = "clips:all"; store.set("reviewScope", sid0); sel = null; load(); } }, `All my clips (${all.n})`) : null));
      } else {
        fill(left, h("h3", {}, "Clips from my stream"), h("div", { class: "empty-note" }, "No streams yet. While Chat TTS is connected, the clips viewers make are gathered here when the stream ends."),
          h("div", { class: "row", style: { justifyContent: "center" } }, h("button", { class: "btn primary", onclick: () => ract("rs.collect", { channel: R.channel }) }, "Check my stream now")));
      }
      infoFor = null; fill(info); player.clear(); sel = null;
    }
    function draw() {
      if (!R) return;
      if (kind === "clips" ? !R.rows.length : !R.sessions.length) return drawEmpty();
      if (first && R.rows.some((x) => x.id === first)) { const f = first; first = ""; setTimeout(() => pick(f, false)); }
      else if (!sel || !R.rows.some((x) => x.id === sel)) { const f = R.rows.find((x) => !x.decision) || R.rows[0]; first = ""; if (f) setTimeout(() => pick(f.id, false)); }
      const pill = (p) => p.state === "ready" ? (p.stale ? h("span", { class: "pill" }, "making again") : h("span", { class: "pill ok" }, "✓ ready"))
        : h("span", { class: "pill " + (p.state === "failed" ? "bad" : p.state === "not made yet" ? "dim" : "") }, p.state === "being made" ? "making…" : p.state);
      const rows = R.rows.map((p) => h("div", { class: "ritem" + (p.id === sel ? " sel" : "") + (p.decision ? " " + p.decision : ""), onclick: () => pick(p.id, true, true) },
        h("button", { class: "dec " + p.decision, title: "Keep / skip (click to change)", onclick: (e) => { e.stopPropagation(); ract("rs.decide", { pid: p.id, keep: p.decision === "keep" ? false : p.decision === "skip" ? null : true }); } }, p.decision === "keep" ? "✓" : p.decision === "skip" ? "✗" : "·"),
        h("div", { style: { minWidth: 0 } }, h("div", { class: "t" }, p.title), h("div", { class: "m" }, [p.by && "by " + p.by, p.views ? p.views + " views" : "", fmt(p.dur).replace(/\.\d$/, ""), kind === "clips" && p.look ? "look " + p.look : ""].filter(Boolean).join(" · "))),
        h("div", { class: "m", style: { textAlign: "right" } }, pill(p), p.posted ? h("div", { class: "ok small" }, p.posted) : null)));
      const left_n = R.rows.length - R.kept - R.skipped, total = Math.max(1, R.rows.length);
      const notMade = R.rows.filter((x) => x.state === "not made yet").length;
      const head = kind === "clips"
        ? h("section", { class: "esec", style: { paddingTop: 0 } }, h("div", { class: "esec-h" }, h("span", {}, "My clips"), h("span", { class: "muted small" }, "from Home")),
          h("div", { class: "row", style: { margin: 0 } },
            h("select", { style: { flex: 1, minWidth: 0 }, onchange: (e) => { sid0 = e.target.value; store.set("reviewScope", sid0); sel = null; load(); } }, (R.scopes || []).map((s) => h("option", { value: s.id, selected: s.id === R.sid }, `${s.label} · ${s.n} clip${s.n === 1 ? "" : "s"}`))),
            notMade ? h("button", { class: "ghost", title: "Make the reels that aren't made yet, each in its own look", onclick: async () => { const r = await ract("rs.make_all"); if (r) toast(`Making ${notMade} reel${notMade === 1 ? "" : "s"}`); } }, `🎬 Make ${notMade}`) : null))
        : h("section", { class: "esec", style: { paddingTop: 0 } }, h("div", { class: "esec-h" }, h("span", {}, "Stream"), h("span", { class: "muted small" }, "clips viewers made")),
          h("div", { class: "row", style: { margin: 0 } },
            h("select", { style: { flex: 1, minWidth: 0 }, onchange: (e) => { sid0 = e.target.value; sel = null; load(); } }, R.sessions.map((s) => h("option", { value: s.id, selected: s.id === R.sid }, `${s.label} · ${s.n} clips${s.reviewed ? " ✓" : ""}`))),
            h("button", { class: "ghost", title: "Look at your recent streams again (all parts, if one crashed) and get any new clips", onclick: () => { ract("rs.collect", { channel: R.channel }); toast("Looking at your recent streams…"); } }, "↻ Gather again")));
      const removeSkipped = h("button", { class: "ghost", onclick: async () => { if (!R.skipped) return toast("Nothing skipped yet - press X on the ones you don't want."); if (await ask("Remove the skipped clips?", `${R.skipped} skipped clip(s) are taken off your clip list. The downloaded files stay in the Imported clips folder.`, "Remove")) ract("rs.remove_skipped"); } }, "Remove the skipped ones");
      const accBoxes = R.accounts.map((a) => { const c = h("input", { type: "checkbox" }); c.checked = acc.has(a.id); c.onchange = () => { c.checked ? acc.add(a.id) : acc.delete(a.id); }; return h("label", { class: "toggle" }, c, h("span", { class: "sw" }), `${a.site} - ${a.label}`); });
      const post = kind === "clips"
        // My clips: the usual post box (accounts, title, caption), with the kept ones
        ? h("section", { class: "esec racc" }, h("div", { class: "esec-h" }, h("span", {}, "Post the kept clips"), h("span", { class: "muted small" }, `${R.kept} clip${R.kept === 1 ? "" : "s"}`)),
          h("div", { class: "row" },
            h("button", { class: "btn primary", disabled: !R.kept, onclick: () => postModal(R.rows.filter((x) => x.decision === "keep").map((x) => x.id)) }, "📤 Post the kept ones…"), removeSkipped))
        : h("section", { class: "esec racc" }, h("div", { class: "esec-h" }, h("span", {}, "Post the kept clips"), h("span", { class: "muted small" }, `${R.kept} clip${R.kept === 1 ? "" : "s"}`)),
          R.accounts.length ? h("div", { class: "accgrid" }, accBoxes) : h("div", { class: "muted small" }, "No accounts yet - add them under Clips → Upload."),
          h("div", { class: "row" },
            h("button", { class: "btn primary", disabled: !R.kept, onclick: async () => { const r = await ract("rs.post", { accounts: [...acc] }); if (r) toast(`Posting ${r.posting} clip(s)`); } }, "📤 Post the kept ones"), removeSkipped));
      fill(left, head,
        h("div", { class: "rprog" },
          h("div", { class: "rbarline" }, h("i", { class: "k", style: { width: R.kept / total * 100 + "%" } }), h("i", { class: "s", style: { width: R.skipped / total * 100 + "%" } })),
          h("div", { class: "row", style: { margin: "6px 0 0" } }, h("span", { class: "pill ok" }, `✓ ${R.kept} kept`), h("span", { class: "pill bad" }, `✗ ${R.skipped} skipped`), h("span", { class: "pill" }, `${left_n} to go`),
            h("span", { class: "grow" }), h("a", { onclick: () => ract("rs.all", { on: true }) }, "Keep all"))),
        h("div", { class: "rlist" }, rows), post);
      const p = R.rows.find((x) => x.id === sel);
      if (p) {
        // the reel was made again (new boxes or look): play the new one
        if (waitReel === p.id && p.reel && !p.stale && !p.rendering) {
          waitReel = null;
          const keep = player.item && still.classList.contains("hidden") ? { t: player.sourceTime(), playing: !player.va.paused } : null;
          setTimeout(() => pick(p.id, false, false, keep));
        }
        else if (p.stale && !p.rendering && p.state === "ready" && remakePid !== p.id) remakeSoon(p.id, 800);
        if (B && B.pid === p.id && ((B.looking && p.state !== "being made") || (B.chat && !B.chat.scanned))) loadBoxes(p.id);
        // its captions just got made: now it can be shown in its look
        if (!p.reel && p.captions === "done" && liveFor !== p.id && player.va.paused) setTimeout(() => pick(p.id, false));
      }
      if (infoFor !== (p ? p.id : null)) {
        infoFor = p ? p.id : null;
        if (p) {
          fill(decideRow,
            h("button", { class: "btn primary big", onclick: () => decide(true) }, "✓ Keep", h("kbd", {}, "K")),
            h("button", { class: "btn big", onclick: () => decide(false) }, "✗ Skip", h("kbd", {}, "X")),
            h("button", { class: "ghost", title: "Previous (↑)", onclick: () => step(-1, true) }, "◀"), h("button", { class: "ghost", title: "Next (↓)", onclick: () => step(1, true) }, "▶"),
            h("span", { class: "grow" }),
            h("button", { class: "btn", title: "A/B test: post this clip to several channels, each in its own look and with its own title", onclick: () => abPostModal(p.id) }, "🧪 A/B…"),
            h("button", { class: "ghost adv", title: "Advanced: trim it, fix the captions - opens at the moment you're watching", onclick: () => editAt(p.id, player) }, "Editor"));
          fill(longerRow, kind === "stream" || p.longer ? [h("span", { class: "muted" }, "Starts or ends too soon?"),
            h("button", { class: "btn small", onclick: () => { ract("rs.longer", { pid: p.id, before: 5, after: 0 }); toast("Getting a longer version from the stream…"); } }, "+5 s before"),
            h("button", { class: "btn small", onclick: () => { ract("rs.longer", { pid: p.id, before: 0, after: 10 }); toast("Getting a longer version from the stream…"); } }, "+10 s after"),
            h("span", { class: "muted small" }, "(from the saved stream, then the reel is made again)")] : null);
        }
        fill(info, p ? [decideRow, boxBar, lookRow, longerRow.firstChild ? longerRow : null, khint] : null);
      }
      drawLook();
    }
    const keys = (e) => {
      if (S.page !== "clips" || S.sub !== "review" || e.target.closest("input,select,textarea") || e.ctrlKey || e.altKey) return;
      if (e.key === " " && e.target.closest("button")) { e.preventDefault(); e.target.blur(); }   // Space = play / pause, not "press the last button"
      const k = e.key.toLowerCase();
      if (k === "k") { e.preventDefault(); decide(true); } else if (k === "x" || e.key === "Delete") { e.preventDefault(); decide(false); }
      else if (e.key === "ArrowDown") { e.preventDefault(); step(1, true); } else if (e.key === "ArrowUp") { e.preventDefault(); step(-1, true); }
      else if (e.key === "[" || e.key === "]") { e.preventDefault(); stepLook(e.key === "]" ? 1 : -1); }
      else if (k === "b" || k === "g") { e.preventDefault(); if (!e.repeat) boxAct(e.shiftKey ? "prev" : "next", k === "b" ? "face" : "game"); }
      else if (k === "s") { e.preventDefault(); if (!e.repeat && B && B.swap) boxAct("swap"); }
      else if (k === "c") { e.preventDefault(); if (!e.repeat && B && B.chat && B.chat.rect) boxAct("chat", null); }
      else player.key(e);
    };
    document.addEventListener("keydown", keys);
    const off = onSnap(() => load(true));
    load();
    return () => { off(); document.removeEventListener("keydown", keys); if (remakePid) remakeNow(); lookSeq++; player.clear(); still.remove(); };
  }

  // ---- whole streams
  function vodMode(host) {
    let V = null, graph = null, sel = 0, order = false, VODLIST = [], zoom = null;
    const left = h("div", { class: "card vleft" }), right = h("div", { class: "card vright" });
    fill(host, left, right);
    const g = h("canvas", { class: "vgraph", height: 86 });
    const z = h("canvas", { class: "vzoom", height: 70 });
    const player = new Player(h("div"), { emptyText: "Click ▶ Watch to get this part of the stream from Twitch", pageKeys: true });
    const aroundBox = h("div", { class: "around" });
    let partsInfo = null;
    async function loadList() {
      const ch = (await get("/api/home").catch(() => ({}))).channel || "";
      const r = await get("/api/streams?channel=" + encodeURIComponent(ch)).catch(() => ({ vods: [] }));
      VODLIST = r.vods || [];
      if (!vid && VODLIST[0]) vid = "";
      draw();
    }
    let lastV = "";
    async function load(withGraph, quiet) {
      if (!vid) { draw(); return; }
      const r = await get(`/api/review/vod?vid=${vid}&graph=${withGraph || !graph ? 1 : 0}`).catch(() => null);
      if (!r || r.none) { V = null; lastV = ""; draw(); return; }
      const k = vid + JSON.stringify(r);
      if (quiet && k === lastV && V) return;      // a live update with nothing new
      lastV = k;
      V = r; if (r.graph) graph = r.graph;
      draw();
    }
    const vact = async (a, args = {}) => { const r = await act(a, { vid, key: vtab, ...args }); if (r && !r.none && r.lists) { V = { ...V, ...r }; draw(); } return r; };
    function openVod(v, tab) {
      vid = v.id; store.set("reviewVid", vid); vtab = tab || "best"; graph = null; sel = 0;
      act("vod.open", { vod: v }).then((r) => { if (r) { V = r; if (r.graph) graph = r.graph; draw(); } });
    }
    const items = () => (V && V.lists[vtab]) || [];
    const COL = { best: "#FFD400", laughs: "#ff6b6b", tts: "#bf94ff" };
    function drawGraph() {
      const [c, W, H] = hidpi(g, 86);
      c.clearRect(0, 0, W, H); c.fillStyle = "#15161a"; c.fillRect(0, 0, W, H);
      if (!V || !graph || !V.duration) return;
      const dur = V.duration;
      c.beginPath(); c.moveTo(0, H - 6);
      graph.forEach((y, i) => c.lineTo(i / graph.length * W, H - 6 - y * (H - 20)));
      c.lineTo(W, H - 6); c.closePath(); c.fillStyle = "rgba(122,215,160,.22)"; c.fill();
      c.beginPath(); graph.forEach((y, i) => i ? c.lineTo(i / graph.length * W, H - 6 - y * (H - 20)) : c.moveTo(0, H - 6 - y * (H - 20))); c.strokeStyle = "#7ad7a0"; c.lineWidth = 1; c.stroke();
      c.fillStyle = "#8a8f9c"; c.font = "10px " + getComputedStyle(document.documentElement).getPropertyValue("--font");
      for (let hh = 0; hh <= dur / 3600; hh++) { const x = hh * 3600 / dur * W; c.fillRect(x, H - 4, 1, 4); c.fillText(hh + "h", x + 2, H - 1); }
      for (const k of ["best", "laughs", "tts"]) for (const it of V.lists[k]) {
        const x = it.at / dur * W, r0 = k === vtab ? 5 : 3;
        c.fillStyle = it.use ? COL[k] : "#555"; c.beginPath(); c.moveTo(x - r0, 2); c.lineTo(x + r0, 2); c.lineTo(x, 2 + r0 * 1.6); c.fill();
      }
      const it = items()[sel];
      if (it) { c.strokeStyle = "#fff"; c.strokeRect(it.start / dur * W, 0.5, Math.max(2, (it.end - it.start) / dur * W), H - 1); }
    }
    g.addEventListener("click", (e) => {
      if (!V || !V.duration) return; const L = items(); if (!L.length) return;
      const at = (e.offsetX / g.clientWidth) * V.duration;
      let best = 0; L.forEach((x, i) => { if (Math.abs(x.at - at) < Math.abs(L[best].at - at)) best = i; });
      pickItem(best);
    });
    function drawZoom() {
      const [c, W, H] = hidpi(z, 70);
      c.clearRect(0, 0, W, H); c.fillStyle = "#15161a"; c.fillRect(0, 0, W, H);
      const it = items()[sel]; if (!zoom || !it) return;
      const X = (rel) => (rel + 30) / 60 * W;
      c.fillStyle = "#24262e"; c.fillRect(X(it.start - it.at), 0, X(it.end - it.at) - X(it.start - it.at), H);
      if (zoom.t.length > 1) {
        c.beginPath(); c.moveTo(X(zoom.t[0]), H); zoom.t.forEach((t, i) => c.lineTo(X(t), H - 4 - zoom.y[i] * (H - 12))); c.lineTo(X(zoom.t[zoom.t.length - 1]), H); c.closePath(); c.fillStyle = "#2f5c45"; c.fill();
        c.beginPath(); zoom.t.forEach((t, i) => i ? c.lineTo(X(t), H - 4 - zoom.y[i] * (H - 12)) : c.moveTo(X(t), H - 4 - zoom.y[i] * (H - 12))); c.strokeStyle = "#7ad7a0"; c.lineWidth = 2; c.stroke();
      }
      for (const tk of zoom.ticks) { c.fillStyle = "#bf94ff"; c.fillRect(X(tk) - (Math.abs(tk) < 0.5 ? 1.5 : 0.5), 0, Math.abs(tk) < 0.5 ? 3 : 1, H); }
      c.fillStyle = "#777"; c.font = "10px sans-serif"; c.fillText("-30 s", 4, 11); c.fillText("+30 s", W - 34, 11);
    }
    async function pickItem(i) {
      sel = i; partsInfo = null; const it = items()[i]; draw();
      if (!it) return;
      zoom = await get(`/api/review/zoom?vid=${vid}&at=${it.at}`).catch(() => null);
      drawZoom();
      fill(aroundBox, zoom && zoom.around.length ? zoom.around.map((m) => h("div", { class: "amsg" + (m.tts ? " tts" : "") }, h("span", { class: "muted" }, (m.rel >= 0 ? "+" : "−") + Math.abs(Math.round(m.rel)) + "s"), " ", m.tts ? `🔊 ${m.who}: ${m.text}` : m.text)) : h("div", { class: "muted small" }, "No chat around it."));
      if (it.file) player.load({ src: media(it.file), title: "", sub: "" }, false); else player.clear("Click ▶ Watch to get this part of the stream from Twitch");
    }
    function streamCards() {
      if (!VODLIST.length) return h("div", { class: "empty-note" }, "Loading the channel's streams…");
      return h("div", { class: "vcards" }, VODLIST.map((v) => h("button", { class: "vcard" + (v.id === vid ? " on" : ""), onclick: () => openVod(v, vtab) },
        h("div", { class: "t" }, v.title || "Stream"),
        h("div", { class: "m" }, [v.when || "", v.duration ? `${Math.floor(v.duration / 3600)} h ${Math.round(v.duration % 3600 / 60)} min` : "", v.views ? `${v.views} views` : ""].filter(Boolean).join(" · ")),
        h("div", { class: "m" }, v.scanned ? h("span", { class: "ok" }, "✓ listened - opens straight away") : "first look listens to its sound (a few minutes)"))));
    }
    function draw() {
      const L = items();
      if (!V) {
        // ---- no stream open yet: pick one
        fill(left, h("section", { class: "esec", style: { paddingTop: 0 } }, h("div", { class: "esec-h" }, h("span", {}, "Pick a stream"), h("span", { class: "muted small" }, "recent ones from your channel")), streamCards()));
        fill(right, h("h3", {}, "How it works"),
          h("ol", { class: "howto" },
            h("li", {}, "Chimpanzee listens to the whole stream's sound once (the video isn't downloaded) and reads its chat replay."),
            h("li", {}, "Laughing, screaming, sudden loud moments, chat bursts and emotes point to the likely moments."),
            h("li", {}, "The best ones get their words written down, and an AI rates which would make good clips (free - no key; skipped when offline)."),
            h("li", {}, "Watch any of them here, then make them into reels or one long video.")));
        return;
      }
      const tabs = h("div", { class: "itabs" }, [["best", "★ Best moments"], ["laughs", "😂 Most laughter"], ["tts", "💬 Funniest TTS"]].map(([k, l]) =>
        h("button", { class: "tab" + (vtab === k ? " on" : ""), onclick: () => { vtab = k; sel = 0; draw(); pickItem(0); } }, l, V && V.lists ? h("span", { class: "muted small" }, ` ${V.lists[k].length}`) : null)));
      let knobs = null;
      if (V && vtab !== "best") {
        const K = V.knobs[vtab];
        const kn = (k, v) => vact("vod.knob", { knobs: { [k]: v } });
        const num = (k, min, max, step = 1) => { const i = h("input", { type: "number", value: K[k], min, max, step, style: { width: "4.5em" } }); i.onchange = () => kn(k, +i.value); return i; };
        const thr = h("input", { type: "range", min: 0, max: 0.9, step: 0.01, value: K.thr, style: { width: "140px" } }); thr.onchange = () => kn("thr", +thr.value);
        knobs = h("div", { class: "knobs" },
          h("div", { class: "row" }, "Laughs", h("span", { class: "muted small" }, "small ones too"), thr, h("span", { class: "muted small" }, "only big ones"), h("span", { style: { marginLeft: "10px" } }, "Show up to"), num("n", 1, 50)),
          vtab === "laughs" ? [
            h("div", { class: "row" }, "Heard", h("div", { class: "seg" }, [["both", "anywhere"], ["voice", "on stream"], ["chat", "in chat (lol, KEKW…)"]].map(([v, l]) => h("button", { class: K.src === v ? "on" : "", onclick: () => kn("src", v) }, l))), "at least", num("gap", 5, 600, 5), "s apart"),
            h("div", { class: "row" }, "Each clip starts", num("before", 2, 60), "s before the laugh and ends", num("after", 2, 60), "s after")]
            : h("div", { class: "row" }, "Message has", (() => { const i = h("input", { type: "search", value: K.q, style: { width: "12em" } }); i.onchange = () => kn("q", i.value); return i; })(), "laugh counts if within", num("win", 3, 40), "s after it's read out"),
          h("div", { class: "muted small" }, L.length ? `${L.length} found${vtab === "tts" && V.n_messages != null ? ` (of ${V.n_messages} TTS messages in the stream)` : ""}` : "Nothing found - slide towards \"small ones too\" or widen the search"));
      } else if (V) {
        const K = V.knobs.best || { length: "short", topic: "", n: 10 };
        const tIn = h("input", { type: "search", class: "topic-in", placeholder: "Moments about… (optional)", value: K.topic || "",
          title: "Find moments about something, e.g. \"the boss fight\" or \"when chat trolls him\". Empty = the best of everything.",
          onkeydown: (e) => { if (e.key === "Enter") again(); } });
        const again = (more = {}) => vact("vod.knob", { knobs: { topic: tIn.value.trim(), ...more } });
        knobs = h("div", { class: "knobs" },
          h("div", { class: "row" }, "Length", h("div", { class: "seg" }, FIND_LENS.map(([k, l]) => h("button", { class: (K.length || "short") === k ? "on" : "", disabled: V.busy, onclick: () => again({ length: k }) }, l))),
            tIn, h("button", { class: "btn small", disabled: V.busy, onclick: () => again() }, V.busy ? "Finding…" : "Find again")),
          h("div", { class: "muted small" }, L.length ? `${L.length} found${K.topic ? ` about "${K.topic}"` : ""} · hover a score for its hook, payoff, chat and audio` : V.busy ? "Finding…" : "Nothing found - try another topic or length"));
      }
      const why = (it) => vtab === "tts" && it.msg ? `“${it.msg}” - ${it.who}` : (it.why || "-").replace(/^AI \d+\/10: /, "");
      const rows = L.map((it, i) => h("div", { class: "vitem" + (i === sel ? " sel" : "") + (it.use ? "" : " off"), onclick: () => { if (i === sel && player.item) player.toggle(); else pickItem(i); } },
        h("button", { class: "dec " + (it.use ? "keep" : ""), title: "Use it (click to change)", onclick: (e) => { e.stopPropagation(); vact("vod.tick", { i }); } }, it.use ? "✓" : ""),
        h("div", { class: "vi-main" },
          h("div", { class: "vi-top" }, h("span", { class: "tnum" }, stamp(it.at)),
            it.score99 != null ? scorePill(it.score99, it.parts) : h("span", { class: "sbar", title: `Score ${Math.round(it.score * 100)}` }, h("i", { style: { width: Math.min(100, Math.round(it.score * 100)) + "%" } })),
            it.ai != null ? h("span", { class: "pill aipill", title: "The AI's rating of it as a clip" }, `AI ${Math.round(it.ai * 10)}/10`) : null,
            h("span", { class: "grow" }),
            it.fetching ? h("span", { class: "pill warn" }, "getting…") : it.file ? h("span", { class: "pill ok" }, "got") : null),
          h("div", { class: "vi-why", title: it.text ? `Said: ${it.text}` : "" }, why(it)))));
      const n = L.filter((x) => x.use).length;
      const ord = h("input", { type: "checkbox" }); ord.checked = order; ord.onchange = () => { order = ord.checked; };
      const vodSel = h("select", { style: { flex: 1, minWidth: 0 }, onchange: (e) => { const v = VODLIST.find((x) => x.id === e.target.value); if (v) openVod(v, vtab); } },
        VODLIST.some((v) => v.id === vid) ? null : h("option", { value: vid }, V.vod ? V.vod.title : "This stream"),
        VODLIST.map((v) => h("option", { value: v.id, selected: v.id === vid }, `${v.title}  ·  ${v.when || ""}${v.scanned ? "  ✓" : ""}`)));
      fill(left,
        h("div", { class: "row", style: { margin: "0 0 4px" } }, h("b", {}, "Stream"), vodSel,
          h("button", { class: "ghost small", title: "Back to the list of streams", onclick: () => { vid = ""; store.set("reviewVid", ""); V = null; graph = null; draw(); } }, "All streams")),
        h("div", { class: "muted small" }, V.busy ? "Listening to the stream - the bar at the top shows how far along." : V.error || V.head || ""),
        h("div", { class: "glabel muted small" }, "Laughter through the stream ", h("span", { style: { color: COL.best } }, "▼ best"), " ", h("span", { style: { color: COL.laughs } }, "▼ laughs"), " ", h("span", { style: { color: COL.tts } }, "▼ TTS"), " - click to jump"), g,
        tabs, knobs, h("div", { class: "vlist" }, rows),
        h("div", { class: "row" },
          h("button", { class: "ghost small", disabled: !L.length, title: "Remove it from the list (Delete)", onclick: () => vact("vod.remove", { i: sel }) }, "✕ Remove"),
          h("button", { class: "ghost small", disabled: !L.length, title: "Move up", onclick: () => { order = true; vact("vod.move", { i: sel, d: -1 }); sel = Math.max(0, sel - 1); } }, "↑"),
          h("button", { class: "ghost small", disabled: !L.length, title: "Move down", onclick: () => { order = true; vact("vod.move", { i: sel, d: 1 }); sel = Math.min(L.length - 1, sel + 1); } }, "↓"),
          h("span", { class: "muted small" }, `${n} ticked`), h("span", { class: "grow" }),
          h("button", { class: "btn small", disabled: !n || V.joining, onclick: () => vact("vod.play_all", { order }) }, V.joining ? "Getting them…" : "▶ Watch the ticked ones in a row")),
        h("section", { class: "esec racc" }, h("div", { class: "esec-h" }, h("span", {}, "Use the ticked ones"), h("span", { class: "muted small" }, n ? sizeNote(L.filter((x) => x.use)) : "tick some first")),
          h("div", { class: "row" },
            h("button", { class: "btn primary", disabled: !n, onclick: async () => { if (await ask("Make them separate reels?", sizeNote(L.filter((x) => x.use)) + " are downloaded, then each becomes its own reel.", "⬇ Make the reels")) { vact("vod.separate"); go("clips", "home"); } } }, "⬇ Separate reels"),
            h("button", { class: "btn", disabled: !n, onclick: async () => { if (await ask("Render them together?", `One 16:9 video with subtitles from ${sizeNote(L.filter((x) => x.use))}. It downloads those parts, makes their subtitles and joins them - a few minutes.`, "🎬 Render it")) vact("vod.together", { order }); } }, "🎬 One 16:9 video"),
            h("label", { class: "toggle" }, ord, h("span", { class: "sw" }), "in this order"))));
      drawGraph();
      // ---- right: the picked one
      const it = L[sel];
      fill(right,
        h("h3", {}, it ? (it.msg ? `“${it.msg}” - ${it.who}` : `${stamp(it.start)} - ${(it.why || "moment").split(" · ")[0]}`) : "Pick one on the left"),
        it && it.score99 != null ? h("div", { class: "row scorerow" }, scorePill(it.score99, it.parts, "big"), scoreParts(it.parts)) : null,
        it && it.text ? h("div", { class: "said" }, h("span", { class: "muted" }, "Said: "), `“${it.text}”`) : null,
        z, h("div", { class: "muted small" }, "Laughter 30 s either side - purple lines are TTS messages"),
        h("div", { class: "vplayer" }, player.root),
        h("div", { class: "row" },
          h("button", { class: "btn primary", disabled: !it || it.fetching, onclick: () => { if (it.file) { player.load({ src: media(it.file), title: "", sub: stamp(it.start) }, true); } else { vact("vod.fetch", { i: sel }); toast("Getting it from Twitch…"); } } }, it && it.fetching ? "Getting it…" : "▶ Watch"),
          V && V.joined ? h("button", { class: "btn", onclick: () => { partsInfo = V.joined.parts; player.load({ src: media(V.joined.file), title: "The ticked ones in a row", sub: `${V.joined.parts.length} moments` }, true); } }, `▶ Play the ${V.joined.parts.length} in a row`) : null,
          h("button", { class: "ghost", disabled: !it, onclick: () => vact("vod.twitch", { t: it.start }) }, "Open on Twitch here")),
        h("div", { class: "muted small", style: { marginTop: "6px" } }, "Messages around it"), aroundBox,
        h("div", { class: "khint" }, "↑ ↓ previous / next · Delete remove · Space play / pause · click the playing moment to pause"));
      drawZoom();
    }
    const sizeNote = (L) => { const mins = L.reduce((a, x) => a + (x.end - x.start), 0) / 60; return `${L.length} part(s) of the stream, about ${mins.toFixed(1)} min of video (roughly ${Math.round(mins * 25)} MB)`; };
    const stamp = (t) => { t = Math.max(0, Math.floor(t)); return `${Math.floor(t / 3600)}:${String(Math.floor(t % 3600 / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`; };
    const ro = new ResizeObserver(() => { drawGraph(); drawZoom(); }); ro.observe(left); ro.observe(right);
    const keys = (e) => {
      if (S.page !== "clips" || S.sub !== "review" || e.target.closest("input,select,textarea") || !V) return;
      if (e.key === " " && e.target.closest("button")) { e.preventDefault(); e.target.blur(); }
      if (e.key === "Delete") { vact("vod.remove", { i: sel }); }
      else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); pickItem(Math.max(0, Math.min(items().length - 1, sel + (e.key === "ArrowDown" ? 1 : -1)))); }
      else player.key(e);
    };
    document.addEventListener("keydown", keys);
    const off = onSnap(() => { if (vid) load(false, true); });
    loadList(); if (vid) load(true).then(() => pickItem(0));
    return () => { off(); ro.disconnect(); document.removeEventListener("keydown", keys); player.clear(); };
  }
};

// ------------------------------------------------------------------------------------------- Upload
PAGES.upload = (el) => {
  const wrap = h("div", { class: "upload" }); el.append(wrap);
  const post = h("div", { class: "card" }), opts = h("div", { class: "card" }), abc = h("div", { class: "card ab" }), res = h("div", { class: "card res" });
  wrap.append(post, opts, abc, res);
  let U = null, pickTest = null;
  const SITE_ICON = { youtube: "▶", tiktok: "♪", instagram: "◎", facebook: "f" };
  async function load() { U = await get("/api/upload"); draw(); }
  const upd = async (action, args) => { const r = await act(action, args); if (r && r.accounts) { U = r; draw(); } return r; };
  const lookSel = (cur, onPick, none = "Each clip's own look") => h("select", { onchange: (e) => onPick(e.target.value) },
    h("option", { value: "", selected: !cur }, none), U.looks.map((l) => h("option", { value: l.letter, selected: l.letter === cur }, l.label)));
  function draw() {
    // ---- accounts
    const rows = h("div", { class: "accounts" });
    if (!U.accounts.length) rows.append(h("div", { class: "empty-note" }, "No accounts yet. Add one and sign in to YouTube, TikTok, Instagram or Facebook normally - each gets its own private browser."));
    for (const a of U.accounts) {
      const tick = h("input", { type: "checkbox" }); tick.checked = a.ticked; tick.onchange = () => upd("upload.tick", { id: a.id });
      const menu = h("select", { class: "small", title: "More for this account", onchange: async (e) => {
        const v = e.target.value; e.target.value = "";
        if (v === "rename") { const n = await promptText("Rename account", "Name for this account:", a.label); if (n) upd("account.rename", { id: a.id, label: n }); }
        else if (v === "remove") { if (await ask("Remove this account?", `"${a.label}" is removed and its saved browser profile here is deleted (you're only signed out in Chimpanzee).`, "Remove")) upd("account.remove", { id: a.id }); }
        else if (v === "signin") signinModal(a);
        else if (v === "own") stickyModal(a.id, load);
        else if (v) { await act("account." + v, { id: a.id }); if (v === "check") toast("Checking it's still signed in…"); }
      } }, h("option", { value: "" }, "More ▾"), h("option", { value: "signin" }, "Sign in again"), h("option", { value: "check" }, "Check it's still signed in"),
        h("option", { value: "browser" }, "Open its browser"), h("option", { value: "own" }, "Its own look…"), h("option", { value: "rename" }, "Rename…"), h("option", { value: "remove" }, "Remove…"));
      rows.append(h("div", { class: "acc" + (a.ticked ? " on" : "") },
        h("label", { class: "toggle", title: a.ticked ? "New reels are posted here - click to stop" : "Click to post new reels here" }, tick, h("span", { class: "sw" })),
        h("span", { class: "site " + a.platform, title: a.site }, SITE_ICON[a.platform] || "•"),
        h("div", { class: "who" }, h("div", { class: "t" }, a.label),
          h("div", { class: "m" }, a.site, " · ", a.signed_in ? h("span", { class: "ok" }, "signed in") : h("a", { onclick: () => signinModal(a) }, "sign in"), a.last ? ` · last post ${a.last}` : ""),
          U.stats && U.stats.accounts[a.id] && statText(U.stats.accounts[a.id]) ? h("div", { class: "m statline", title: "All its posts together" }, statText(U.stats.accounts[a.id])) : null),
        h("div", { class: "lk" }, h("div", { class: "row", style: { margin: 0, flexWrap: "nowrap" } }, h("span", { class: "muted small" }, "Look"), lookSel(a.preset, (v) => upd("upload.look", { id: a.id, letter: v }))), h("div", { class: "m", title: a.summary }, a.summary)),
        menu));
    }
    const nOn = U.accounts.filter((a) => a.ticked).length;
    fill(post, h("h3", {}, h("span", { class: "step" }, "1"), "Where new reels go", h("span", { class: "grow" }),
      h("button", { class: "btn primary", onclick: () => signinModal(null) }, "+ Add account…")),
      h("div", { class: "muted small explain" }, nOn ? `Each new reel is posted to the ${nOn} switched-on account${nOn > 1 ? "s" : ""}, each in the look picked beside it.` : "Switch an account on to post new reels there. Each account posts in the look picked beside it."),
      rows,
      h("div", { class: "row", style: { marginTop: "10px" } }, h("a", { onclick: () => go("clips", "look") }, "Change the looks"), h("span", { class: "muted" }, "·"),
        h("a", { onclick: () => { S.navArgs = { compare: { pid: S.playing, mode: "looks" } }; go("clips", "look"); } }, "Compare every look on a clip")));
    // ---- options
    const text = (key, val, ph) => { const i = h("input", { type: "text", value: val, placeholder: ph, style: { flex: 1, minWidth: "12em" } }); i.onchange = () => upd("upload.set", { key, value: i.value }); return i; };
    const segs = (key, cur, items) => h("div", { class: "seg" }, items.map(([v, l]) => h("button", { class: cur === v ? "on" : "", onclick: () => upd("upload.set", { key, value: v }) }, l)));
    const rv = h("input", { type: "checkbox" }); rv.checked = U.review; rv.onchange = () => upd("upload.set", { key: "review", value: rv.checked });
    fill(opts, h("h3", {}, h("span", { class: "step" }, "2"), "How they go up"),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "When"), h("select", { onchange: (e) => upd("upload.set", { key: "gap", value: e.target.value }) }, U.gaps.map((g) => h("option", { selected: g === U.gap }, g)))),
      h("div", { class: "row" }, h("label", { class: "lbl" }, ""), h("label", { class: "toggle", title: "The site's upload page opens filled in, and you press Post yourself" }, rv, h("span", { class: "sw" }), "Let me check each post first")),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "Default look"), lookSel(U.default, (v) => upd("upload.default", { letter: v }), "-"), h("span", { class: "muted small" }, "for new accounts and clips")),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "YouTube"), segs("yt_visibility", U.visibility, [["public", "Public"], ["unlisted", "Unlisted"], ["private", "Private"]])),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "Browser"), segs("browser", U.browser, [["auto", "Edge (or Chrome)"], ["edge", "Edge"], ["chrome", "Chrome"]])),
      h("div", { class: "muted small explain", style: { marginTop: "12px" } }, "Text for clips that don't have their own (Editor → Post):"),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "Caption"), text("default_caption", U.caption, "e.g. Clip from last night's stream")),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "Hashtags"), text("default_hashtags", U.hashtags, "#gaming #twitch")));
    // ---- A/B tests
    const list = h("div", { class: "list" });
    if (!U.tests.length) list.append(h("div", { class: "empty-note" }, "No tests yet. A quick test posts 2-3 versions of one clip to see which does better."));
    pickTest = U.tests.find((t) => pickTest && t.id === pickTest.id) || U.tests[0] || null;
    for (const t of U.tests) list.append(h("div", { class: "item" + (pickTest && t.id === pickTest.id ? " sel" : ""), onclick: () => { pickTest = t; draw(); }, ondblclick: () => abStepModal(t.id) },
      h("div", { class: "t" }, t.name), h("span", { class: "pill " + (t.key === "done" ? "ok" : t.key === "winner" || t.key === "results" ? "warn" : "") }, t.next)));
    const det = h("div", { class: "abdet" });
    if (pickTest) {
      det.append(h("div", { class: "row" }, h("b", {}, pickTest.name)), h("div", { class: "muted small" }, pickTest.verdict));
      for (const v of pickTest.variants) det.append(h("div", { class: "variant" }, h("span", { class: "vl" }, v.label),
        h("div", { style: { flex: 1, minWidth: 0 } }, h("div", { class: "small" }, v.what || "as it is"), h("div", { class: "muted small" }, statText(v.metrics) ? statText(v.metrics) + (v.auto ? " · read automatically" : "") : v.output ? "made" : "not made yet"),
        (v.checks || []).map((c) => h("div", { class: "small " + (c.bad ? "bad" : "muted"), title: c.line }, `${c.bad ? "⚠" : "✓"} ${c.where}: ${c.line}`)))));
      det.append(h("div", { class: "row" }, h("button", { class: "btn primary", onclick: () => abStepModal(pickTest.id), disabled: pickTest.key === "done" }, pickTest.next),
        h("span", { class: "grow" }), h("button", { class: "ghost", onclick: async () => { if (await ask("Delete this test?", `"${pickTest.name}" is deleted. Rendered videos are kept.`, "Delete")) upd("ab.delete", { id: pickTest.id }); } }, "Delete")));
    }
    fill(abc, h("h3", {}, h("span", { class: "step" }, "3"), "Test what works", h("span", { class: "muted small" }, "optional"), h("span", { class: "grow" }),
      h("button", { class: "btn primary", onclick: () => abPostModal() }, "+ New A/B test…")),
      h("div", { class: "muted small explain" }, "An A/B test posts one clip to several channels - each in its own look, or with one thing changed - and never cuts the clip. Each post is checked once it's up, its views, likes and retention are read by themselves, and after a few days it tells you which version won."),
      h("div", { class: "abgrid" }, list, det));
    drawResults();
  }
  function drawResults() {
    const R = U.stats;
    if (!R) { fill(res); return; }
    const auto = h("input", { type: "checkbox" }); auto.checked = R.auto; auto.onchange = () => upd("stats.auto", { on: auto.checked }).then(load);
    const rows = R.posts.map((x) => h("div", { class: "resrow" },
      h("span", { class: "site " + x.platform, title: U.platforms[x.platform] || x.platform }, SITE_ICON[x.platform] || "•"),
      h("div", { class: "rt", title: x.url || "" }, x.title),
      h("div", { class: "statline" }, statText(x.last) ? h("span", { class: "st" }, statText(x.last)) : null,
        x.error ? (x.url ? h("span", { class: "muted", title: x.error }, statText(x.last) ? "(last check failed)" : x.error)
          : h("a", { onclick: async () => { const u = await promptText("Link to the post", "Paste the post's link so its numbers can be read:", ""); if (u) { await act("stats.link", { ref: x.ref, url: u }); load(); } } }, "no link - add it")) : null,
        x.when ? h("span", { class: "muted stale" }, agoT(x.when)) : null)));
    fill(res, h("h3", {}, "📈 How they're doing", h("span", { class: "grow" }),
      h("label", { class: "toggle small", title: "Check when Chimpanzee starts and every few hours while it's open" }, auto, h("span", { class: "sw" }), "Check by itself"),
      h("button", { class: "btn", disabled: R.running, onclick: async () => { const r = await act("stats.refresh"); if (r && !r.started && r.note) toast(r.note); load(); } }, R.running ? h("span", {}, h("span", { class: "spinner" }), " Checking…") : "↻ Refresh stats")),
      h("div", { class: "muted small explain" }, (R.last_run ? `Last checked ${agoT(R.last_run)}. ` : "") + (R.note || "Views, likes and comments are read from each post's page (retention from the creator pages, using each account's own signed-in browser). A/B tests fill in by themselves.")),
      rows.length ? h("div", { class: "reslist" }, rows) : h("div", { class: "empty-note" }, "Nothing posted yet."));
  }
  load();
  // posting states change as jobs run: redrawn when something did change
  return onSnap(() => { if (U) get("/api/upload").then((x) => { if (x && JSON.stringify(x) !== JSON.stringify(U)) { U = x; draw(); } }).catch(() => { }); });
};

// ------------------------------------------------------------------------------------------- Look
function stylesView(el) {
  let D = null, sid = store.get("styleId", ""), nth = 0, pid = "";
  const wrap = h("div", { class: "styles" }); el.append(wrap);
  const list = h("div", { class: "card slist" }), form = h("div", { class: "card sform" }), prev = h("div", { class: "card preview" });
  wrap.append(list, form, prev);
  // preview: sample captions moving in this style over an example reel; or a frame of one of your clips
  let onClip = false;
  const img = h("img", { alt: "" }), shot = h("div", { class: "shot demo-host" }), note = h("div", { class: "muted small" });
  const demo = new DemoReel(shot);
  const nextBtn = h("button", { class: "btn small", onclick: () => { nth++; still(); } }, "Next caption");
  const seg = h("div", { class: "seg" });
  const drawSeg = () => fill(seg, h("button", { class: onClip ? "" : "on", onclick: () => { onClip = false; drawSeg(); still(); } }, "Example"),
    h("button", { class: onClip ? "on" : "", onclick: () => { onClip = true; drawSeg(); still(); } }, "My clip"));
  drawSeg();
  fill(prev, h("h3", {}, "Preview", h("span", { class: "grow" }), seg), shot, h("div", { class: "row" }, nextBtn), note);
  async function load() { D = await get("/api/styles?id=" + sid).catch(() => null); if (D) { sid = D.id; store.set("styleId", sid); draw(); still(); } }
  const sact = async (a, args = {}) => { const r = await act(a, { id: sid, ...args }); if (r && r.styles) { D = r; sid = r.id; store.set("styleId", sid); draw(); STYLEBOOK = null; still(); } };
  let t = 0;
  async function still() {
    clearTimeout(t);
    nextBtn.classList.toggle("hidden", !onClip);
    if (!onClip) {
      fill(shot, demo.root); shot.classList.add("demo-host");
      const B = await stylebook(); if (!B || !D) return;
      demo.set({ ...(B.styles[sid] || {}), ...D.values }, { layout: "split_top", ratio: 0.4, caption_pos: "split" });
      note.textContent = "Sample captions moving in this style, on an example reel. Two people talk, so you can see speaker colours too.";
      return;
    }
    shot.classList.remove("demo-host"); fill(shot, img);
    t = setTimeout(() => {
      const p = S.snap && (S.snap.projects.find((x) => x.id === S.playing && x.captions === "done") || S.snap.projects.find((x) => x.captions === "done"));
      if (!p) { note.textContent = "Needs a clip with captions to show the style on."; return; }
      note.textContent = "Drawing…";
      const url = withT(`/api/still?pid=${p.id}&cmode=styles&ckey=${encodeURIComponent(sid)}&nth=${nth}&r=${Date.now()}`);
      const im = new Image(); im.onload = () => { img.src = url; note.textContent = `On "${p.title}"`; }; im.onerror = () => { note.textContent = "Couldn't draw it."; }; im.src = url;
    }, 300);
  }
  function draw() {
    fill(list, h("h3", {}, "Caption styles"),
      h("div", { class: "looklist", style: { maxHeight: "none", flex: 1 } }, D.styles.map((s) => h("button", { class: s.id === sid ? "on" : "", onclick: () => { sid = s.id; nth = 0; load(); } }, (s.builtin ? "" : "✎ ") + s.name + (s.id === D.default ? "  ★" : "")))),
      h("div", { class: "row" }, h("button", { class: "btn", onclick: () => sact("style.dup") }, "Duplicate"), h("button", { class: "btn", onclick: () => sact("style.generate") }, "🎲 Make me one")),
      h("div", { class: "row" }, h("button", { class: "ghost", onclick: () => sact("style.import") }, "Import…"), h("button", { class: "ghost", onclick: () => sact("style.export") }, "Export…"),
        h("button", { class: "ghost", disabled: D.builtin, onclick: async () => { if (await ask("Delete this style?", "Clips using it go back to the default style.", "Delete")) sact("style.delete"); } }, "Delete")),
      h("div", { class: "muted small" }, "★ = new clips use it. ✎ = your own."));
    const ro = D.builtin;
    const ctl = (f) => {
      const v = D.values[f.key];
      if (f.kind === "bool") { const i = h("input", { type: "checkbox", disabled: ro }); i.checked = !!v; i.onchange = () => sact("style.set", { key: f.key, value: i.checked }); return h("label", { class: "toggle" + (ro ? " off" : "") }, i, h("span", { class: "sw" }), f.label); }
      let c;
      if (f.kind === "map" || f.kind === "choice") c = h("select", { disabled: ro, onchange: (e) => sact("style.set", { key: f.key, value: e.target.value }) }, f.options.map(([k, l]) => h("option", { value: k, selected: k === v }, l)));
      else if (f.kind === "int") { c = h("div", { class: "row", style: { margin: 0 } }); const r = h("input", { type: "range", min: f.min, max: f.max, value: v, disabled: ro, style: { width: "160px" } }), n = h("b", {}, String(v)); r.oninput = () => n.textContent = r.value; r.onchange = () => sact("style.set", { key: f.key, value: +r.value }); c.append(r, n); }
      else if (f.kind === "color") { c = h("input", { type: "color", class: "swatch", value: (v || "#FFFFFF").slice(0, 7), disabled: ro }); c.onchange = () => sact("style.set", { key: f.key, value: c.value }); }
      else { c = h("input", { type: "text", value: v || "", disabled: ro, style: { width: "100%" } }); c.onchange = () => sact("style.set", { key: f.key, value: c.value }); }
      return [h("div", { class: "lbl" }, f.label), c];
    };
    fill(form, h("h3", {}, D.values.name, h("span", { class: "grow" }),
      h("button", { class: "btn", disabled: D.id === D.default, onclick: () => sact("style.default") }, "★ Use for new clips"),
      h("button", { class: "ghost", onclick: async () => { if (await ask("Use it for every clip?", `Use '${D.values.name}' for every clip in your list?`, "Use it")) sact("style.apply_all"); } }, "Use for all clips")),
      ro ? h("div", { class: "warn small" }, "Built-in style - press Duplicate to make your own version you can change.") : null,
      D.note ? h("div", { class: "muted small" }, D.note) : null,
      h("div", { class: "sgrid" }, D.fields.filter((f) => f.kind !== "bool").flatMap(ctl)),
      h("div", { class: "togs" }, D.fields.filter((f) => f.kind === "bool").map(ctl)));
  }
  load();
}

// Look page = the look manager, or Compare (every look / caption style / speed on one clip)
PAGES.look = (el) => {
  let mode = S.navArgs.compare ? "compare" : store.get("lookMode", "looks");
  let cm0 = S.navArgs.compare; S.navArgs = {};
  const wrap = h("div", { class: "lookwrap" }); el.append(wrap);
  const bar = h("div", { class: "row", style: { margin: "0 0 10px" } }), body = h("div", { class: "lookbody" });
  wrap.append(bar, body);
  let cleanup = null;
  function show() {
    fill(bar, h("div", { class: "itabs modetabs" }, [["looks", "🎨 Looks", "A look = caption style + layout + extras. Each account posts in its own look."], ["styles", "🔤 Caption styles", "Fonts, colours and highlights for captions."], ["compare", "⚖ Compare on a clip", "Every look, caption style or speed on one clip, side by side."]].map(([k, l, tip]) => h("button", { class: "tab" + (mode === k ? " on" : ""), title: tip, onclick: () => { mode = k; store.set("lookMode", k); show(); } }, l))),
      h("span", { class: "muted small" }, mode === "looks" ? "A look = caption style + layout + extras. Each account posts in its own look (Upload)." : mode === "styles" ? "How captions look: fonts, colours, highlights - change your own, duplicate a built-in one, or make one at random." : "Every look, caption style or speed on one of your clips, side by side - click one to watch it."));
    if (cleanup) cleanup(); fill(body);
    cleanup = mode === "looks" ? lookEditor(body, (pid) => { cm0 = { mode: "looks", pid }; mode = "compare"; store.set("lookMode", mode); show(); }) : mode === "styles" ? stylesView(body) : compareView(body, cm0);
  }
  show();
  return () => cleanup && cleanup();
};

function compareView(el, want) {
  let C = null, mode = (want && want.mode) || store.get("cmpMode", "looks"), pid = (want && want.pid) || S.playing || "", chosen = null;
  const wrap = h("div", { class: "cmp" }); el.append(wrap);
  const left = h("div", { class: "card cleft" }), right = h("div", { class: "card cright" });
  wrap.append(left, right);
  const player = new Player(right, { emptyText: "Click one to watch it play" });
  const useRow = h("div", { class: "row" }); right.append(useRow);
  async function load() { C = await get(`/api/compare?pid=${pid}&mode=${mode}`).catch(() => null); if (C) { pid = C.pid || ""; draw(); } }
  function draw() {
    const tiles = (C.variants || []).map((v) => h("div", { class: "ctile" + (chosen && chosen.key === v.key ? " sel" : ""), onclick: () => pick(v) },
      h("div", { class: "cimg" }, h("img", { loading: "lazy", src: withT(`/api/still?pid=${pid}&cmode=${mode}&ckey=${encodeURIComponent(v.key)}&small=1`), alt: "" }),
        mode === "speeds" ? h("div", { class: "cbadge" }, "▶ " + v.name) : null),
      h("div", { class: "t" }, `${v.tag}  ${v.name}`, v.star ? " ★" : ""), h("div", { class: "m" }, v.note)));
    fill(left,
      h("div", { class: "row", style: { margin: "0 0 8px" } },
        h("div", { class: "seg" }, [["looks", "Looks"], ["styles", "Caption styles"], ["speeds", "Speeds"]].map(([k, l]) => h("button", { class: mode === k ? "on" : "", onclick: () => { mode = k; store.set("cmpMode", k); chosen = null; player.clear(); load(); } }, l))),
        h("span", { class: "muted" }, "on"),
        C.clips.length ? h("select", { style: { maxWidth: "320px" }, onchange: (e) => { pid = e.target.value; chosen = null; player.clear(); load(); } }, C.clips.map((c) => h("option", { value: c.id, selected: c.id === pid }, c.name))) : null,
        h("span", { class: "grow" }),
        h("button", { class: "btn", disabled: !pid, onclick: async () => { if (await ask("Make it one video?", `Renders all ${C.variants.length} versions into one side-by-side video file. A minute or two.`, "🎬 Make it")) act("compare.video", { pid, mode }); } }, "🎬 Make it one video")),
      C.clips.length ? h("div", { class: "cgrid" }, tiles) : h("div", { class: "empty-note" }, "None of your clips has captions yet - get one on Home first."));
    fill(useRow, chosen ? [h("button", { class: "btn primary", onclick: async () => { const r = await act("compare.use", { pid, mode, key: chosen.key }); if (r) { toast(r.note); load(); } } },
      mode === "looks" ? "★ Use this look for new reels" : mode === "styles" ? "Use this caption style in my ★ look" : "Use this speed in my ★ look"),
      h("span", { class: "muted small" }, `${chosen.tag}  ${chosen.name}`)] : h("span", { class: "muted small" }, "Click one to watch it play."));
  }
  function pick(v) {
    chosen = v; draw();
    player.load({ src: withT(`/live.mp4?pid=${pid}&cmode=${mode}&ckey=${encodeURIComponent(v.key)}&r=${Date.now()}`), live: true, title: `${v.tag}  ${v.name}`, sub: "not saved - just to watch" }, true);
  }
  load();
  return () => player.clear();
}

function lookEditor(el, goCompare) {
  const wrap = h("div", { class: "look" }); el.append(wrap);
  const listCard = h("div", { class: "card", style: { display: "flex", flexDirection: "column", gap: "8px", minHeight: 0 } });
  const optsCard = h("div", { class: "card opts" });
  const prevCard = h("div", { class: "card preview" });
  wrap.append(listCard, optsCard, prevCard);
  let L = null, cur = null, vals = {}, dirty = false, changedKey = null;
  async function load(pickLetter) {
    L = await get("/api/looks");
    cur = L.looks.find((x) => x.letter === (pickLetter || (cur && cur.letter))) || L.looks.find((x) => x.letter === L.default) || L.looks[0];
    vals = { ...(cur ? cur.settings : {}) }; dirty = false;
    draw();
  }
  function draw() {
    fill(listCard, h("h3", {}, "Looks", h("span", { class: "grow" }), h("button", { class: "btn small primary", onclick: newLook }, "+ New")),
      h("div", { class: "looklist cards" }, [...L.looks].sort((a, b) => (b.letter === L.default) - (a.letter === L.default)).map((x) => h("button", {
        class: "lookitem" + (cur && x.letter === cur.letter ? " on" : "") + (x.letter === L.default ? " pinned" : ""), title: x.why,
        onclick: async () => { if (dirty && !(await ask("Leave without saving?", `Your changes to "${cur.name}" aren't saved.`, "Leave them"))) return; cur = x; vals = { ...x.settings }; dirty = false; draw(); },
      }, h("span", { class: "badge" }, x.letter), h("span", { class: "li-main" }, h("span", { class: "li-n" }, x.name, x.letter === L.default ? h("span", { class: "star", title: "Default: used for new accounts and clips" }, " ★") : null),
        h("span", { class: "li-w" }, x.why || ""))))),
      h("div", { class: "row looktools" },
        h("button", { class: "ghost small", disabled: !cur || cur.letter === L.default, title: "Use this look for new accounts and clips", onclick: async () => { L = await act("look.default", { letter: cur.letter }); draw(); toast(`"${cur.name}" is now the default`); } }, "★ Default"),
        h("button", { class: "ghost small", disabled: !cur, onclick: rename }, "Rename"),
        h("button", { class: "ghost small", disabled: !cur || L.looks.length < 2, onclick: removeLook }, "Remove")));
    // options
    fill(optsCard, h("h3", {}, h("span", { class: "badge" }, cur ? cur.letter : ""), cur ? cur.name : "", dirty ? h("span", { class: "dirty small" }, "● not saved") : null, h("span", { class: "grow" }),
      h("button", { class: "btn", disabled: !dirty, onclick: () => { vals = { ...cur.settings }; dirty = false; draw(); } }, "Undo"),
      h("button", { class: "btn primary", disabled: !dirty, onclick: save }, "Save")));
    if (cur && cur.why) optsCard.append(h("div", { class: "muted small", style: { marginTop: "-4px", marginBottom: "4px" } }, cur.why));
    const fields = Object.fromEntries(L.fields.map((f) => [f.key, f]));
    const setv = async (k, v) => {
      if (k === "people" && v === "on" && vals.people !== "on" && !(await ask("Own colours for each person?",
        "Each person's words get their own colour. Working out who's talking makes mistakes, so the colours need checking by hand in Editor - that's why this is off by default.", "OK", "Cancel"))) return;
      vals[k] = v; dirty = true; changedKey = k; draw();      // (draw shows it in the preview too)
    };
    const grid = h("div", { class: "lookgroups" });
    for (const g of L.groups) {
      const box = h("section", { class: "esec" }, h("div", { class: "esec-h" }, h("span", {}, g.name)));
      for (const k of g.keys) {
        const f = fields[k]; if (!f) continue;
        if (k === "chat_theme" && vals.chat !== "on") continue;      // only matters when the TTS chat window is on
        const cur2 = String(vals[k]);
        let ctl;
        if (f.options.length > 5) {
          const o = f.options.find((x) => String(x.value) === cur2);
          const at = f.options.indexOf(o);
          // ▲ ▼ flick through them (wraps round at the ends)
          const flick = (d) => setv(k, f.options[((at < 0 ? 0 : at) + d + f.options.length) % f.options.length].value);
          ctl = [h("select", { onchange: (e) => setv(k, f.options[+e.target.value].value) }, f.options.map((x, i) => h("option", { value: i, selected: String(x.value) === cur2 }, x.short))),
            k === "style_id" ? h("span", { class: "flick" }, h("button", { class: "ghost", title: "Previous caption style", onclick: () => flick(-1) }, "▲"), h("button", { class: "ghost", title: "Next caption style", onclick: () => flick(1) }, "▼")) : null,
            o && (o.long || o.note) ? h("div", { class: "muted small", style: { flexBasis: "100%" } }, [o.long !== o.short ? o.long : "", o.note].filter(Boolean).join(" - ")) : null];
        } else {
          ctl = h("div", { class: "seg" }, f.options.map((x) => h("button", { class: String(x.value) === cur2 ? "on" : "", title: x.long + (x.note ? " - " + x.note : ""), onclick: () => setv(k, x.value) }, x.short)));
        }
        box.append(h("div", { class: "optrow" }, h("div", { class: "lbl" }, f.label), h("div", { class: "row", style: { margin: 0 } }, ctl)));
      }
      grid.append(box);
    }
    optsCard.append(grid);
    drawPreview();
  }
  // the preview, playing by itself: an example reel (made-up streamer and game) in this look, or this look on one
  // of your clips - drawn live from the clip in the browser (like Edit's reel preview), so a change shows at once
  const lookOf = (v) => ({ layout: v.layout, ratio: v.ratio, caption_pos: v.caption_pos, game_mode: v.game_mode, zoom: v.zoom,
    progress: v.progress, hook: v.hook, hook_style: v.hook_style, sounds: v.sounds, people: v.people, speed: v.speed, chat: v.chat,
    chat_theme: v.chat_theme, stream_chat: v.stream_chat });
  let mode = store.get("lookPrev", "demo") === "clip" ? "clip" : "demo";
  const shot = h("div", { class: "shot demo-host" });
  const demo = new DemoReel(h("div"));
  const video = h("video", { class: "lookvid", muted: true, playsinline: true, preload: "auto" });
  video.muted = true;
  const reel = new ClipReel(h("div"), video);
  const pick = h("select", { class: "lookpick", title: "The clip to show this look on", onchange: (e) => { store.set("lookPid", e.target.value); openClip(e.target.value); } });
  const note = h("div", { class: "muted small" });
  let CE = null, cpid = null, seq = 0;
  const clips = () => (S.snap ? S.snap.projects : []).filter((x) => x.captions === "done");
  function drawPreview() {
    if (!prevCard.childElementCount) {
      prevCard.append(h("h3", {}, "Preview", h("span", { class: "grow" }),
        h("div", { class: "seg" }, h("button", { "data-m": "demo", title: "An example reel in this look - captions, layout and extras, moving", onclick: () => setMode("demo") }, "Example"),
          h("button", { "data-m": "clip", title: "This look on one of your clips, playing (no sound)", onclick: () => setMode("clip") }, "My clip"))),
        shot, pick, note);
      setMode(mode, true);
    }
    still();
  }
  function setMode(m, first) {
    if (m === mode && !first) return;
    mode = m; store.set("lookPrev", m);
    for (const b of prevCard.querySelectorAll(".seg button")) b.classList.toggle("on", b.dataset.m === m);
    fill(shot);
    pick.classList.toggle("hidden", m !== "clip");
    if (m === "demo") { video.pause(); shot.append(demo.root); demo.fit(); if (!first) still(); return; }
    shot.append(reel.root, video);
    const list = clips();
    if (!list.length) { fill(shot, h("div", { class: "empty-note" }, "Needs a clip with captions")); note.textContent = ""; return; }
    const want = [cpid, S.playing, store.get("lookPid", "")].find((id) => list.some((x) => x.id === id)) || list[0].id;
    fill(pick, list.map((x) => h("option", { value: x.id, selected: x.id === want }, x.title)));
    reel.fit();
    if (want !== cpid || !CE) openClip(want); else { still(); video.play().catch(() => { }); }
  }
  async function openClip(id) {
    cpid = id; CE = null;
    video.src = withT("/proxy.mp4?pid=" + id);
    await still();
  }
  // the look on the clip: its settings tried on a copy of the clip (no render), then drawn from the video
  async function still() {
    const key = changedKey; changedKey = null;       // the setting just changed: the preview shows a moment with it
    if (mode === "demo") {
      const B = await stylebook(); if (!B) return;
      if (demo.style) crossfade(demo);
      demo.set(B.styles[vals.style_id] || Object.values(B.styles)[0], lookOf(vals));
      if (key) demo.showKey(key);
      note.textContent = "An example reel in this look (made-up streamer and game). \"My clip\" shows it on one of yours.";
      return;
    }
    if (!cpid) return;
    const n = ++seq, id = cpid;
    await stylebook();
    const r = await get(`/api/lookclip?pid=${id}&look=${encodeURIComponent(JSON.stringify(vals))}`).catch(() => null);
    if (n !== seq || id !== cpid || mode !== "clip") return;
    if (!r || r.none) { note.textContent = "Couldn't show this clip."; return; }
    if (r.chat && r.chat.scanning) setTimeout(() => { if (n === seq) still(); }, 1500);    // looking for its chat: show it once found
    const first = !CE; CE = r;
    if (!first) crossfade(reel);
    reel.setClip(r);
    reel.E = r; reel.face = r.layout.face_box; reel.faceTrack = false;
    video.playbackRate = +((r.edit || {}).speed) || 1;
    if (first) { const go = () => { video.currentTime = reel.segs[0][0]; video.play().catch(() => { }); }; video.readyState >= 1 ? go() : video.addEventListener("loadedmetadata", go, { once: true }); }
    let alone = false;
    if (key === "people") {             // on to someone other than the main person talking, so the change shows
      const others = new Set(reel.people.slice(1)), segs = reel.segs, now = video.currentTime;
      const ws = r.words.filter((w) => others.has(w.spk) && w.type !== "event" && segs.some(([a, b]) => w.s >= a && w.s < b));
      const w = ws.find((x) => x.s >= now) || ws[0];
      if (w) video.currentTime = w.s + 0.02; else alone = true;
    }
    reel.render(video.readyState >= 2 ? video.currentTime : reel.segs[0][0]);
    note.textContent = (alone ? "Only one person talks in this clip, so People talking looks the same here. " : "") +
      (r.chat.found && !r.chat.auto ? `This clip has its own stream chat choice (${r.chat.on ? "on" : "off"}, set in Editor or Review), so Stream chat here doesn't change it. ` : "") +
      "Your clip in this look, live (no sound). For the real reel with sound, use ";
    note.append(h("a", { onclick: () => goCompare && goCompare(cpid) }, "⚖ Compare on a clip"), ".");
  }
  // play the reel's pieces in a loop, drawing each frame
  const tick = () => {
    if (!el.isConnected) { video.pause(); video.removeAttribute("src"); return; }
    if (mode === "clip" && CE && reel.segs && !video.paused) {
      const t = video.currentTime, segs = reel.segs;
      const i = segs.findIndex(([a, b]) => t >= a - 0.05 && t < b - 0.02);
      if (i < 0) {                          // past a piece: on to the next one (or round again)
        const nx = segs.find(([a]) => a > t);
        video.currentTime = nx ? nx[0] : segs[0][0];
      }
      reel.render(video.currentTime);
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  async function save() { L = await act("look.save", { letter: cur.letter, values: vals }); cur = L.looks.find((x) => x.letter === cur.letter); vals = { ...cur.settings }; dirty = false; draw(); toast("Saved"); }
  async function newLook() {
    const name = await promptText("New look", "Name it (it starts as a copy of what's showing):", (cur ? cur.name + " copy" : "My look"));
    if (!name) return;
    const r = await act("look.new", { name, values: vals });
    await load(r.picked);
  }
  async function rename() {
    const name = await promptText("Rename look", "New name:", cur.name);
    if (!name) return;
    L = await act("look.rename", { letter: cur.letter, name }); await load(cur.letter);
  }
  async function removeLook() {
    if (!(await ask("Remove this look?", `"${cur.name}" is removed. Accounts using it switch to the default.`, "Remove"))) return;
    L = await act("look.remove", { letter: cur.letter }); cur = null; await load();
  }
  load();
  return () => { video.pause(); video.removeAttribute("src"); video.load(); };
};

// message boxes and questions from the engine, shown here instead of separate Windows dialogs
function showNotices(list) {
  if (S.noticeSeen == null) {          // first look after (re)loading: skip old messages, still answer open questions
    S.noticeSeen = 0;
    for (const n of list) if (n.kind === "info" || n.kind === "warn" || n.kind === "error" || n.answered) S.noticeSeen = Math.max(S.noticeSeen, n.id);
  }
  for (const n of list) {
    if (n.id <= S.noticeSeen) continue;
    S.noticeSeen = n.id;
    if (n.answered) continue;
    let title = n.title || "Chimpanzee", msg = n.msg || "";
    if (title === "Chimpanzee" && msg.includes("\n\n")) { const i = msg.indexOf("\n\n"); title = msg.slice(0, i); msg = msg.slice(i + 2); }
    if (n.kind === "info" && msg.length < 120 && !msg.includes("\n")) { toast((title !== "Chimpanzee" ? title + ": " : "") + msg, 5000); continue; }
    if (n.kind === "info" || n.kind === "warn" || n.kind === "error") { ask((n.kind === "error" ? "⚠ " : "") + title, msg, "OK", null); continue; }
    if (n.kind === "text") { promptText(title, msg, n.default || "").then((v) => act("notice.answer", { id: n.id, value: v === "" ? "\x00cancel" : v })); continue; }
    if (n.kind === "ask3") { ask3(title, msg).then((v) => act("notice.answer", { id: n.id, value: v })); continue; }
    ask(title, msg, n.yes || "Yes", n.no || "No").then((v) => act("notice.answer", { id: n.id, value: v ? "yes" : "no" }));
  }
}

// ---- the Editor's cheat sheet: every key and mouse move, grouped (read-only - the Editor's keys are fixed)
// a token is a key name, "+" / "/" between keys, or a mouse move: {m: "L" | "R" | "W", a: "click" | "drag" | "2×" | "↕" | ...}
const EDITOR_KEYS = [
  ["🎬", "Playback", "#5aa9ff", [
    [["Space", "/", "K"], "Play / pause"],
    [[{ m: "L", a: "click" }], "Click the picture to play / pause"],
    [["←", "/", "→"], "Back / on 1 second"],
    [["Shift", "+", "←", "/", "→"], "Back / on 10 seconds"],
    [["J", "/", "L"], "Back / on 10 seconds"],
    [[",", "/", "."], "One frame back / on"],
    [["Home", "/", "End"], "Jump to the start / end"]]],
  ["✂️", "Timeline", "#ffb020", [
    [[{ m: "R", a: "↕" }], "Hold right-click and move up / down to zoom in / out"],
    [[{ m: "R", a: "click" }], "Quick right-click: fit the whole clip"],
    [[{ m: "W", a: "scroll" }], "Scroll along when zoomed in"],
    [["I", "/", "O"], "Start / end the reel at the playhead"],
    [[{ m: "L", a: "drag" }], "Drag the yellow handles to trim"],
    [["S"], "Split the piece at the playhead"],
    [[{ m: "L", a: "click" }, "+", "Delete"], "Pick a piece, then cut it out"],
    [[{ m: "L", a: "drag" }], "Drag an edge by a cut: cut more or bring it back"],
    [["Alt", "+", { m: "L", a: "drag" }], "Drag without snapping"],
    [["Esc"], "Unpick"]]],
  ["💬", "Captions", "#2fd47a", [
    [[{ m: "L", a: "click" }], "Click a word to fix it"],
    [["Enter"], "Save the word"],
    [["Esc"], "Leave it as it was"],
    [["Tab", "/", "Shift", "+", "Tab"], "Save and go to the next / previous word"],
    [[{ m: "L", a: "drag" }], "Drag a word's edges to retime it, its middle to move it"],
    [["N"], "Add a word at the playhead"],
    [[{ m: "L", a: "2×" }], "Double-click a gap to add a word there"],
    [["Delete"], "Remove the picked word"],
    [["Space"], "Typed inside a word: splits it in two"]]],
  ["🟨", "Boxes", "#ff6b9a", [
    [[{ m: "L", a: "drag" }], "Drag a box to move it, an edge or corner to resize"],
    [["Shift", "+", { m: "L", a: "drag" }], "Resize and keep the shape"],
    [[{ m: "L", a: "2×" }], "Double-click a window in the clip to show just it"],
    [[{ m: "L", a: "drag" }], "Reel preview: drag the chat, or its corner to resize"]]],
  ["🎞️", "Clips", "#b38cff", [
    [["[", "/", "]"], "Previous / next clip"],
    [["PgUp", "/", "PgDn"], "Previous / next clip"],
    [["Ctrl", "+", "Enter"], "Mark done and go to the next clip"],
    [["Ctrl", "+", "Z"], "Undo"],
    [["Ctrl", "+", "Y"], "Redo"],
    [["?"], "Show this card"]]],
];
function mouseCap(m, a) {
  const L = m === "L", R = m === "R", W = m === "W";
  const svg = `<svg viewBox="0 0 16 22" width="13" height="18" aria-hidden="true"><rect x="1" y="1" width="14" height="20" rx="7" fill="none" stroke="currentColor" stroke-width="1.6"/>` +
    `<path d="M8 1v8" stroke="currentColor" stroke-width="1.4"/>` +
    (L ? `<path d="M8 1.8A6.2 6.2 0 0 0 1.8 8V9H8Z" fill="var(--kc-hi)"/>` : "") + (R ? `<path d="M8 1.8A6.2 6.2 0 0 1 14.2 8V9H8Z" fill="var(--kc-hi)"/>` : "") +
    (W ? `<rect x="6.6" y="3.5" width="2.8" height="5" rx="1.4" fill="var(--kc-hi)"/>` : "") + `</svg>`;
  return h("span", { class: "kc mouse", title: (L ? "Left" : R ? "Right" : "Wheel") + " mouse button" }, h("span", { class: "mi", html: svg }), a ? h("span", { class: "ma" }, a) : null);
}
function editorKeys() {
  if (document.querySelector(".kmodal")) return;
  const m = modal(h("span", { class: "khead" }, h("span", { class: "kbig" }, "🐒"), h("span", {}, "Editor cheat sheet", h("span", { class: "muted small ksub" }, "every key and mouse move · press ? or Esc to close"))), "kmodal");
  const caps = (toks) => h("span", { class: "kcaps" }, toks.map((t) => typeof t === "object" ? mouseCap(t.m, t.a)
    : t === "+" || t === "/" ? h("span", { class: "kj" }, t) : h("kbd", { class: "kc" }, t)));
  fill(m.body, h("div", { class: "kgroups" }, EDITOR_KEYS.map(([icon, name, col, rows]) =>
    h("section", { class: "kgroup", style: `--g: ${col}` }, h("h4", {}, h("span", { class: "kgi" }, icon), name),
      h("div", { class: "krows" }, rows.map(([toks, text]) => [caps(toks), h("span", { class: "kt" }, text)]))))));
  m.foot.remove();
  const back = m.box.parentElement;
  back.addEventListener("pointerdown", (e) => { if (e.target === back) m.close(); });
  const q = (e) => { if (e.key === "?") { e.preventDefault(); m.close(); } };
  document.addEventListener("keydown", q);
  m.onClose = () => document.removeEventListener("keydown", q);
}

function promptText(title, text, value = "") {
  return new Promise((res) => {
    const back = h("div", { class: "modal-back" });
    const inp = h("input", { type: "text", value, style: { width: "100%" } });
    const done = (v) => { back.remove(); res(v); };
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") done(inp.value.trim()); if (e.key === "Escape") done(""); });
    back.append(h("div", { class: "modal card" }, h("h3", {}, title), h("p", { class: "muted" }, text), inp,
      h("div", { class: "row", style: { justifyContent: "flex-end" } }, h("button", { class: "btn", onclick: () => done("") }, "Cancel"),
        h("button", { class: "btn primary", onclick: () => done(inp.value.trim()) }, "OK"))));
    document.body.append(back); inp.focus(); inp.select();
  });
}

// ------------------------------------------------------------------------------------------- Settings
PAGES["settings.general"] = (el) => {
  const wrap = h("div", { class: "settings" }); el.append(wrap);
  let ST = null;
  const set = async (key, value) => { ST = await act("settings.set", { key, value }); draw(); };
  const seg = (key, items) => h("div", { class: "seg" }, items.map(([v, label, tip]) =>
    h("button", { class: String(ST.values[key]) === String(v) ? "on" : "", title: tip || "", onclick: () => set(key, v) }, label)));
  const tog = (key, label, tip) => {
    const i = h("input", { type: "checkbox" }); i.checked = !!ST.values[key]; i.onchange = () => set(key, i.checked);
    return h("label", { class: "toggle", title: tip || "" }, i, h("span", { class: "sw" }), label);
  };
  function draw() {
    const themes = h("div", { class: "themes" });
    const card = (k, name) => {
      const pal = ST.palettes[k];
      const sw = pal ? h("div", { class: "sw" }, [pal.bg, pal.field, pal.select, pal.accent].map((c) => h("span", { style: { background: c } })))
        : h("div", { class: "sw" }, [ST.palettes.light.bg, ST.palettes.dark.bg].map((c) => h("span", { style: { background: c } })));
      return h("div", { class: "theme-card" + ((ST.values.theme || "system") === k ? " on" : ""), onclick: () => {
        if (pal) applyTheme(pal, k);              // straight away - the engine catches up in the background
        ST.values.theme = k; draw(); set("theme", k);
      } }, sw, h("div", { class: "small" }, name));
    };
    const OLD = ["system", "light", "dark", "classic", "classic_dark"];
    themes.append(h("div", { class: "theme-group" }, "Classic"));
    for (const k of OLD) if (ST.themes[k]) themes.append(card(k, ST.themes[k]));
    themes.append(h("div", { class: "theme-group" }, "Fun"));
    for (const [k, name] of Object.entries(ST.themes)) if (!OLD.includes(k)) themes.append(card(k, name));
    fill(wrap, 
      h("div", { class: "card", style: { gridColumn: "1 / -1" } }, h("h3", {}, "Colours"), themes),
      h("div", { class: "card" }, h("h3", {}, "Videos"),
        h("div", { class: "row" }, h("label", { class: "lbl" }, "Quality"), seg("quality", [["small", "Small files"], ["balanced", "Balanced"], ["high", "High"]])),
        h("div", { class: "row" }, h("label", { class: "lbl" }, "Frame rate"), seg("fps", [["source", "Same as clip"], ["30", "30"], ["60", "60"]])),
        h("div", { class: "row" }, h("label", { class: "lbl" }, "Encoder"), seg("encoder", [["auto", "Automatic"], ["nvenc", "NVIDIA"], ["x264", "Processor"]])),
        h("div", { class: "row" }, h("label", { class: "lbl" }, "Make reels"), seg("parallel_renders", [[1, "One at a time"], [2, "Two at once"]])),
        h("div", { class: "row" }, h("label", { class: "lbl" }, ""), tog("loudnorm", "Even out the volume")),
        h("div", { class: "row" }, h("label", { class: "lbl" }, ""), tog("save_srt", "Save a subtitle file too")),
        h("div", { class: "row" }, h("label", { class: "lbl" }, ""), tog("auto_pipeline", "Make reels automatically", "New clips get captions and a reel straight away")),
        h("div", { class: "row" }, h("label", { class: "lbl" }, "Stream chat"), h("span", { class: "muted small", style: { flex: 1 } }, "Shown or left out is set in each look now (Clips → Look → Stream chat). Each clip can still choose in Editor or Review."),
          h("button", { class: "ghost", onclick: () => go("clips", "look") }, "Open Look")),
        h("div", { class: "row" }, h("label", { class: "lbl" }, "Saved in"), h("span", { class: "muted small", style: { flex: 1, overflow: "hidden", textOverflow: "ellipsis" } }, ST.output_dir || ""),
          h("button", { class: "ghost", onclick: () => act("app.folder", { which: "output_dir" }) }, "Open"))),
      h("div", { class: "card" }, h("h3", {}, "Chimpanzee"),
        h("div", { class: "row" }, h("label", { class: "lbl" }, "Version"), ST.version, h("a", { onclick: () => act("app.github"), style: { marginLeft: "auto" } }, "GitHub")),
        h("div", { class: "row" }, h("label", { class: "lbl" }, ""), tog("update_check", "Tell me when there's an update")),
        h("div", { class: "row" }, h("label", { class: "lbl" }, "Guide"), h("a", { onclick: () => startTour() }, "Take the tour"),
          h("span", { class: "muted" }, "·"), h("a", { onclick: () => firstStart({ again: true }) }, "First-start steps")),
        h("div", { class: "row", style: { marginTop: "12px" } },
          h("button", { class: "btn", onclick: () => go("settings", "upkeep") }, "Backup (import / export)…"),
          h("button", { class: "btn", onclick: () => go("settings", "upkeep") }, "Folders & tools…"))));
  }
  get("/api/settings").then((x) => { ST = x; draw(); });
};

// ---- Chat TTS: settings, voice library, editing a voice, word swaps, hotkeys
function ttsSettingsView(host) {
  let T = null;
  const box = h("div", { class: "ttsset" }); host.append(box);
  async function load() { T = await get("/api/tts/settings").catch(() => null); if (T) draw(); }
  const set = async (key, value) => { const r = await act("ttsset.set", { key, value }); if (r) { T = r; } return r; };
  function field(f) {
    if (f.kind === "check") { const i = h("input", { type: "checkbox" }); i.checked = !!f.value; i.onchange = () => set(f.key, i.checked); return h("label", { class: "toggle srow", title: f.tip }, i, h("span", { class: "sw" }), h("span", {}, f.label, f.tip ? h("span", { class: "tipdot", title: f.tip }, " ⓘ") : null)); }
    let ctl;
    if (f.kind === "choice") ctl = h("select", { onchange: (e) => set(f.key, e.target.value) }, (f.options || []).map((o) => h("option", { selected: o === f.value }, o)));
    else if (f.kind === "voice") ctl = h("select", { onchange: (e) => set(f.key, e.target.value) }, (f.options || []).map(([v, l]) => h("option", { value: v, selected: v === (f.value || "") }, l)));
    else if (f.kind === "number") { ctl = h("input", { type: "number", value: f.value, min: f.min, max: f.max, step: f.step, style: { width: "7em" } }); ctl.onchange = () => set(f.key, String(ctl.value)); }
    else if (f.kind === "secret") {
      ctl = h("div", { class: "row", style: { margin: 0, flexWrap: "nowrap" } });
      const inp = h("input", { type: "password", placeholder: f.set ? "saved - paste a new one to replace it" : "paste it here", style: { flex: 1, minWidth: 0 } });
      fill(ctl, inp, h("button", { class: "btn small", onclick: async () => { if (await set(f.key, inp.value)) { toast(inp.value ? "Saved" : "Removed"); draw(); } } }, "Save"),
        f.set ? h("span", { class: "pill ok" }, "✓ saved") : null);
    } else { ctl = h("input", { type: "text", value: f.value || "", placeholder: f.kind === "text" && f.key.startsWith("ev_tpl") ? f.tip : "", style: { width: "100%" } }); ctl.onchange = () => set(f.key, ctl.value); }
    return h("div", { class: "sfield", title: f.kind === "text" && f.key.startsWith("ev_tpl") ? "You can use: " + f.tip : f.tip },
      h("div", { class: "lbl" }, f.label), h("div", { class: "sval" }, ctl, f.kind === "secret" && f.tip ? h("div", { class: "muted small" }, f.tip) : null,
        f.key.startsWith("ev_tpl") ? h("div", { class: "muted small" }, "You can use " + f.tip) : null));
  }
  const byTitle = () => Object.fromEntries(T.sections.map((x) => [x.title, x]));
  function groupCard([icon, title, note, names]) {
    const secs = names.map((n) => byTitle()[n]).filter(Boolean);
    const exp = title === "Experimental";
    const extra = [];
    if (title === "Reading") extra.push(h("div", { class: "row" }, h("button", { class: "btn small", onclick: () => swapsModal(T, load) }, `Word swaps… (${T.swaps.length})`), h("span", { class: "muted small" }, "e.g. read \"brb\" as \"be right back\"")));
    if (title === "Subs, bits and donations") extra.push(h("div", { class: "row" }, h("span", { class: "muted small" }, "Hear a test:"),
      [["sub", "⭐ Sub"], ["gift", "🎁 Gifted subs"], ["bits", "💎 Bits"], ["dono", "💰 Donation"]].map(([k, l]) => h("button", { class: "ghost small", onclick: () => act("tts.test_event", { kind: k }) }, l)),
      T.streamlabs ? h("span", { class: "pill ok" }, "Streamlabs connected") : null));
    return h("div", { class: "card scard" + (exp ? " exp" : "") }, h("h3", {}, h("span", { class: "sicon" }, icon), title, note ? h("span", { class: "muted small" }, note) : null),
      exp ? h("div", { class: "warn small", style: { marginTop: "-6px", marginBottom: "6px" } }, "They may misbehave. Switching one off puts things back exactly as they were.") : null,
      secs.flatMap((x) => x.fields.map(field)), extra);
  }
  function draw() {
    const groups = (T.groups || []).map(groupCard);
    fill(box,
      h("div", { class: "scols" }, groups.slice(0, 3),
        h("div", { class: "card scard" }, h("h3", {}, h("span", { class: "sicon" }, "⌨"), "Hotkeys", h("span", { class: "muted small" }, "work anywhere - even in a game")),
          T.hotkeys.map((k) => h("div", { class: "sfield" }, h("div", { class: "lbl" }, k.label), h("b", {}, k.text))),
          h("button", { class: "btn small", onclick: () => hotkeysModal(T, load) }, "Change hotkeys…")),
        groups.slice(3),
        h("div", { class: "card scard" }, h("h3", {}, h("span", { class: "sicon" }, "🧰"), "Tools"),
          h("div", { class: "row" }, h("button", { class: "btn small", onclick: () => act("ttstool.test").then(() => toast("Testing - results show in Live chat")) }, "Test voices"),
            h("span", { class: "muted small" }, "plays one voice of each kind and says what goes wrong")),
          h("div", { class: "row" }, h("button", { class: "btn small", onclick: () => { store.set("testsWhich", "bench"); go("tests"); } }, "Voice speed test…"), h("button", { class: "btn small", onclick: () => act("ttstool.update") }, "Update online voices now")),
          h("div", { class: "row" }, h("button", { class: "btn small", onclick: () => setupModal() }, "Run the first-time setup again"), h("button", { class: "ghost small", onclick: () => act("ttstool.folder") }, "Open the settings folder")))),
      h("div", { class: "muted small", style: { margin: "8px 4px" } }, "Changes save automatically."));
  }
  load();
}

// first-time setup: channel, main voice, done
async function setupModal() {
  const I = await act("ttstool.setup"); if (!I) return;
  const m = modal("Welcome to Chat TTS");
  let step = 0, voice = I.default;
  const ch = h("input", { type: "text", value: I.channel || "", placeholder: "your channel", style: { width: "16em", fontSize: "1.05em" } });
  const conn = h("input", { type: "checkbox" }); conn.checked = true;
  function draw() {
    if (step === 0) fill(m.body, h("p", {}, "It reads your Twitch chat out loud, and every viewer can pick their own voice. Setting it up takes about a minute."),
      h("b", {}, "What's your Twitch channel?"), h("div", { class: "row" }, ch), h("div", { class: "muted small" }, "The part after twitch.tv/ - for twitch.tv/shroud you'd type shroud"));
    else if (step === 1) fill(m.body, h("p", {}, "Pick the main voice. Everyone gets it until they choose their own - press ▶ to hear one. You can change it any time."),
      h("div", { class: "setupvoices" }, I.voices.map(([n, d]) => h("label", { class: "svrow" + (voice === n ? " on" : "") },
        h("button", { class: "ghost small", onclick: (e) => { e.preventDefault(); act("tts.preview", { name: n, text: "Hi chat! This is how I'll read your messages." }); } }, "▶"),
        h("input", { type: "radio", name: "sv", checked: voice === n, onchange: () => { voice = n; draw(); } }), h("b", {}, n), h("span", { class: "muted small" }, d)))));
    else fill(m.body, h("p", {}, "You're all set! Here's what to tell your viewers:"),
      h("ul", {}, h("li", {}, "Type ", h("b", {}, "!voice 3"), " or ", h("b", {}, "!voice heart"), " to pick a voice"), h("li", {}, "Mods can type ", h("b", {}, "!skip"), ", and ", h("b", {}, "!tts off"), " / ", h("b", {}, "!tts on"))),
      h("p", { class: "muted small" }, "OBS picks the voices up through Desktop Audio - nothing to set up. Voices → 📋 Copy list for viewers gives you the numbered list for a panel."),
      h("label", { class: "toggle" }, conn, h("span", { class: "sw" }), `Connect to #${ch.value.trim().toLowerCase()} now`));
    fill(m.foot, h("span", { class: "muted small", style: { marginRight: "auto" } }, `Step ${step + 1} of 3`),
      step ? h("button", { class: "btn", onclick: () => { step--; draw(); } }, "Back") : null,
      h("button", { class: "btn primary", onclick: async () => {
        if (step === 0 && !/^[a-z0-9_]{3,25}$/i.test(ch.value.trim().replace(/.*\//, "").replace(/^#/, ""))) return toast("That doesn't look like a Twitch channel name - check the spelling.");
        if (step < 2) { step++; draw(); return; }
        if (await act("ttstool.setup_done", { channel: ch.value, voice, connect: conn.checked })) { m.close(); toast("All set"); }
      } }, step === 2 ? "Finish" : "Next"));
  }
  draw();
}

// "My own voices": copy a voice from a recording (Pocket TTS) - in the window
function customVoicesModal(after) {
  const m = modal("🎙 My own voices", "wide");
  let C = null, alive = true;
  m.onClose = () => { alive = false; if (after) after(); };
  const nm = h("input", { type: "text", placeholder: "name viewers type, e.g. myvoice", style: { width: "14em" } });
  async function load() { const r = await act("custom.state"); if (r) { C = r; draw(); } }
  const cact = async (a, args = {}) => { const r = await act(a, args); if (r && r.voices) { C = r; draw(); } return r; };
  function draw() {
    if (!C) return;
    fill(m.body,
      h("p", { class: "muted" }, "Give it 5-15 seconds of one person talking clearly - no music, no one else talking. It copies the voice's sound and accent. Uses the Pocket engine (98 MB the first time), which runs on the processor and is slower than other voices. Only copy the voice of someone who's happy for you to."),
      h("div", { class: "row" }, h("b", {}, "Name"), nm,
        h("button", { class: "btn primary", disabled: C.busy, onclick: () => cact("custom.file", { name: nm.value }) }, "📁 From a file or clip…"),
        h("button", { class: "btn", disabled: C.busy, onclick: () => cact("custom.record", { name: nm.value }) }, "● Record 10 s from my mic")),
      C.msg ? h("div", { class: "advice" }, C.busy ? h("span", { class: "spin" }) : null, h("div", {}, C.msg)) : null,
      h("h4", {}, "Your custom voices"),
      C.voices.length ? h("div", { class: "table-wrap", style: { maxHeight: "40vh" } }, h("table", {}, h("tbody", {}, C.voices.map((v) => h("tr", {},
        h("td", {}, h("b", {}, v.name.charAt(0).toUpperCase() + v.name.slice(1)), v.sample ? h("span", { class: "muted small" }, "  (sample)") : null),
        h("td", { class: "muted small" }, v.secs != null ? `${v.secs} s recording` : ""),
        h("td", { class: "muted small" }, v.in_list.length ? "in your list as " + v.in_list.join(", ") : ""),
        h("td", { style: { textAlign: "right", whiteSpace: "nowrap" } },
          h("button", { class: "ghost small", onclick: () => cact("custom.hear", { name: v.name }) }, "▶ Hear it"),
          h("button", { class: "btn small", onclick: () => editVoiceModal({ add: { id: v.id, name: v.name, accent: "your recording", people: 1 } }, load) }, "+ Add to my list"),
          v.sample ? null : h("button", { class: "ghost small", onclick: async () => { if (await ask("Delete this voice?", `'${v.name}' is deleted.` + (v.in_list.length ? ` The viewer voice(s) ${v.in_list.join(", ")} use it and will stop working.` : ""), "Delete")) cact("custom.delete", { name: v.name }); } }, "🗑"))))))) : h("div", { class: "empty-note" }, "None yet."));
  }
  fill(m.foot, h("button", { class: "btn primary", onclick: () => m.close() }, "Done"));
  load();
  (async () => { while (alive) { await new Promise((r) => setTimeout(r, 1000)); if (alive && C && (C.busy || /^Making a preview/.test(C.msg)) && !userBusy(m.box)) load(); } })();
}

function swapsModal(T, after) {
  const m = modal("Word swaps", "wide");
  let rows = T.swaps.map((p) => [...p]);
  function draw() {
    fill(m.body, h("p", { class: "muted" }, "When chat says the word on the left, it's read out as the words on the right."),
      h("div", { class: "swaps" }, rows.map((r, i) => {
        const a = h("input", { type: "text", value: r[0], placeholder: "when chat says" }); a.oninput = () => r[0] = a.value;
        const b = h("input", { type: "text", value: r[1], placeholder: "read it as" }); b.oninput = () => r[1] = b.value;
        return h("div", { class: "swaprow" }, a, h("span", { class: "muted" }, "→"), b, h("button", { class: "ghost small", title: "Try it", onclick: () => act("pack.try", { name: null, voice: "", text: r[1] }).catch(() => { }) }, "▶"), h("button", { class: "ghost small", onclick: () => { rows.splice(i, 1); draw(); } }, "✕"));
      })), h("button", { class: "btn", onclick: () => { rows.push(["", ""]); draw(); setTimeout(() => { const ins = m.body.querySelectorAll(".swaprow input"); ins[ins.length - 2].focus(); }); } }, "+ Add one"));
  }
  draw();
  fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"), h("button", { class: "btn primary", onclick: async () => { if (await act("ttsset.swaps", { swaps: rows })) { m.close(); toast("Saved"); after(); } } }, "Save"));
}

function hotkeysModal(T, after) {
  const m = modal("Hotkeys");
  const combos = Object.fromEntries(T.hotkeys.map((k) => [k.action, [...k.combo]]));
  const desc = (c) => c.length ? c.map((x) => x.length === 1 ? x.toUpperCase() : x).join(" + ") : "(none)";
  fill(m.body, h("p", { class: "muted" }, "Click a box, then press the keys (e.g. Ctrl + Alt + S). Backspace clears it."),
    T.hotkeys.map((k) => {
      const inp = h("input", { type: "text", value: k.text, readonly: true, style: { width: "14em", textAlign: "center" } });
      inp.addEventListener("keydown", (e) => {
        e.preventDefault();
        if (["Control", "Alt", "Shift", "Meta"].includes(e.key)) return;
        if (e.key === "Backspace" || e.key === "Escape") { combos[k.action] = []; inp.value = "(none)"; return; }
        const mods = [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift"].filter(Boolean);
        let key = e.code.startsWith("Key") ? e.code.slice(3) : e.code.startsWith("Digit") ? e.code.slice(5) : e.code;
        if (!mods.length && !/^F\d+$/.test(key)) { inp.value = "add Ctrl, Alt or Shift"; return; }
        combos[k.action] = [...mods, key]; inp.value = desc(combos[k.action]);
      });
      return h("div", { class: "sgrid", style: { margin: "6px 0" } }, h("div", { class: "lbl" }, k.label), inp);
    }));
  fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"), h("button", { class: "btn primary", onclick: async () => { if (await act("ttsset.hotkeys", { hotkeys: combos })) { m.close(); toast("Saved"); after(); } } }, "Save"));
}

function libraryModal(after) {
  after = after || (() => { });
  const m = modal("Add voices", "huge");
  let L = null, q = "", lang = 0, kind = 0, avail = 0, sel = null, timer = 0, seq = 0;
  // the parts of the window: built once, then only the list (and the voice picked) are redrawn - redrawing the
  // whole window also took the cursor out of the search box after each result
  const search = h("input", { type: "search", placeholder: "Search name, accent, type…", style: { flex: 1 } });
  const filters = h("div", { class: "row", style: { margin: "0 0 8px" } }, search);
  const cats = h("div", { class: "chips" }), info = h("div"), side = h("div", { class: "libside" });
  const tbody = h("tbody"), count = h("div", { class: "muted small", style: { marginTop: "6px" } });
  const trs = new Map();
  let built = false;
  fill(m.body, h("div", { class: "empty-note" }, h("span", { class: "spinner" }), " Loading the voices…"));
  async function load() {
    const n = ++seq;
    const r = await get(`/api/tts/library?q=${encodeURIComponent(q)}&lang=${lang}&kind=${kind}&avail=${avail}`).catch(() => null);
    if (n !== seq || !m.box.isConnected) return;      // an older search answering late
    if (!r) { if (!built) fill(m.body, h("div", { class: "empty-note" }, "Couldn't load the voices - close this and try again.")); return; }
    L = r; draw();
  }
  search.oninput = () => { q = search.value; clearTimeout(timer); timer = setTimeout(load, 250); };
  async function preview(v) {
    const r = await act("lib.preview", { id: v.id });
    if (r && r.needs_download) {
      const what = r.all_kokoro ? "All the Kokoro voices come in one" : r.hq ? "The high-quality voices need a" : "This offline voice needs a";
      if (await ask("Download it?", `${what} one-time download${r.mb ? ` (${r.mb} MB)` : ""}. Download it now?`, "Download")) act("lib.preview", { id: v.id, download: true });
    }
  }
  const SPC = { "very light": "ok", light: "ok", instant: "ok", fast: "ok", heavier: "warn", heavy: "bad" };
  function drawSide() {
    if (!sel) { side.classList.add("muted"); fill(side, "Click a voice to see more. Double-click to hear it."); return; }
    side.classList.remove("muted");
    fill(side, h("h3", {}, sel.name), h("div", { class: "muted" }, `${sel.accent} · ${sel.gender} · ${sel.type}`),
      sel.note ? h("p", { class: "small" }, sel.note) : null, h("p", { class: "small" }, sel.status),
      h("div", { class: "row" }, h("button", { class: "btn", onclick: () => preview(sel) }, "▶ Hear it"),
        h("button", { class: "btn primary", onclick: () => editVoiceModal({ add: sel }, () => { load(); after(); }) }, "+ Add to my list")),
      sel.people > 1 ? h("button", { class: "btn", onclick: async () => { if (await ask("Add every person?", `Add all ${sel.people} people from this pack as viewer voices?`, "Add them")) { const r = await act("lib.every_person", { id: sel.id }); if (r) { toast(`Added ${r.added}`); load(); after(); } } } }, `Add all ${sel.people} people`) : null);
  }
  function pick(v) {
    // just the highlight and the side panel - not the whole list again
    if (sel && trs.get(sel.id)) trs.get(sel.id).classList.remove("sel");
    sel = v;
    if (trs.get(v.id)) trs.get(v.id).classList.add("sel");
    drawSide();
  }
  function draw() {
    if (!built) {
      built = true;
      filters.append(
        h("select", { onchange: (e) => { lang = +e.target.value; load(); } }, L.langs.map((x, i) => h("option", { value: i, selected: i === lang }, x))),
        h("select", { onchange: (e) => { avail = +e.target.value; load(); } }, L.avails.map((x, i) => h("option", { value: i, selected: i === avail }, x))));
      fill(m.body, filters, cats, info, h("div", { class: "libgrid" }, h("div", { class: "table-wrap", style: { maxHeight: "60vh" } }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", {}, ""), h("th", {}, "Voice"), h("th", {}, "Accent"), h("th", {}, "Gender"), h("th", {}, "Type"), h("th", {}, "Can I add it?"))), tbody)), side), count);
      setTimeout(() => search.focus(), 0);
    }
    fill(cats, h("button", { class: "chip" + (kind === 0 ? " on" : ""), onclick: () => { kind = 0; load(); } }, `All kinds (${L.total})`),
      (L.cats || []).map((c) => h("button", { class: "chip" + (kind === c.i ? " on" : ""), title: `${c.note} ${c.speed ? "· " + c.speed + ": " + c.speed_note : ""}`, onclick: () => { kind = c.i; load(); } },
        c.type.replace(/^Offline \((.*)\)$/, "$1").replace(/^Online \(Microsoft\)$/, "Online (Microsoft)"), h("span", { class: "muted" }, ` ${c.n}`), c.mine ? h("span", { class: "pill ok", style: { marginLeft: "4px" } }, `${c.mine} in list`) : null)));
    const C = (L.cats || []).find((c) => c.i === kind);
    fill(info, C ? h("div", { class: "advice" }, h("div", { style: { flex: 1 } }, h("b", {}, C.type), "  ", C.speed ? h("span", { class: "pill " + (SPC[C.speed] || "") }, C.speed) : null,
        h("div", { class: "muted small" }, [C.note, C.speed_note].filter(Boolean).join(" · "))),
      h("button", { class: "btn small", onclick: async () => { if (await ask(`Add every ${C.type} voice shown?`, `Adds the ${L.shown} voices shown here that aren't in your list yet. Narrow it down with search or the filters first if that's too many.`, "Add them")) { const r = await act("lib.add_all", { q, lang, kind, avail }); if (r) { toast(`Added ${r.added}`); load(); after(); } } } }, `+ Add all ${L.shown} shown`)) : null);
    trs.clear();
    if (sel) sel = L.rows.find((v) => v.id === sel.id) || sel;     // its status may have changed (added, downloaded)
    fill(tbody, L.rows.length ? L.rows.map((v) => {
      const tr = h("tr", { class: "clip" + (sel && sel.id === v.id ? " sel" : ""), onclick: () => pick(v), ondblclick: () => preview(v) },
        h("td", { style: { whiteSpace: "nowrap" } }, h("button", { class: "ghost small", title: "Hear it", onclick: (e) => { e.stopPropagation(); preview(v); } }, "▶"),
          v.tag === "inlist" ? null : h("button", { class: "ghost small", title: "Add it now with its own name (✏ in Voices to change it later)", onclick: async (e) => { e.stopPropagation(); const r = await act("lib.add", { id: v.id }); if (r && r.name) { toast(`Added - viewers can type !voice ${r.name}`); load(); after(); } } }, "+")),
        h("td", {}, (v.new ? "★ " : "") + v.name + (v.quality ? `  (${v.quality})` : "")), h("td", {}, v.accent), h("td", {}, v.gender), h("td", { class: "muted" }, v.type),
        h("td", { class: v.tag === "ready" || v.tag === "online" ? "ok" : v.tag === "no" ? "bad" : "" }, v.status));
      trs.set(v.id, tr);
      return tr;
    }) : h("tr", {}, h("td", { colspan: 6, class: "muted empty-cell" }, L.total ? "No voices match." : "The voice list is still loading - give it a few seconds and search again.")));
    drawSide();
    fill(count, `${L.shown} of ${L.total} voices${L.shown > L.rows.length ? ` (first ${L.rows.length} shown - search to narrow it down)` : ""} · ${L.pack_n} in your list`);
  }
  fill(m.foot,
    h("button", { class: "btn", onclick: async () => { const n = await promptText("Kokoro mixes", "Each mix blends two Kokoro voices into a brand new voice. How many mixes to add?", "20"); if (n) { const r = await act("lib.mixes", { count: +n }); if (r) { toast(`Added ${r.added} mixes`); load(); after(); } } } }, "Add Kokoro mixes…"),
    h("button", { class: "btn", onclick: () => customVoicesModal(() => { load(); after(); }) }, "🎙 My own voices (cloning)…"),
    h("span", { class: "grow" }), h("button", { class: "btn primary", onclick: () => m.close() }, "Done"));
  load();
}

// ---- Chat TTS viewers: add, exclusive voice, history, trusted list, import
function addViewerModal(T, after) {
  const m = modal("Add a viewer");
  const user = h("input", { type: "text", placeholder: "their Twitch username", style: { width: "16em" } });
  const voice = h("select", {}, h("option", { value: "" }, `(default: ${T.default})`), T.pack.filter((v) => !v.disabled).map((v) => h("option", { value: v.name }, `#${v.num} ${v.name}`)));
  fill(m.body, h("p", { class: "muted" }, "Give someone a voice before they've typed anything in chat."),
    h("div", { class: "sgrid" }, h("div", { class: "lbl" }, "Username"), user, h("div", { class: "lbl" }, "Voice"), voice));
  fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"), h("button", { class: "btn primary", onclick: async () => { if (await act("tts.v.add", { user: user.value, voice: voice.value })) { m.close(); after(); } } }, "Add"));
  setTimeout(() => user.focus(), 50);
}
function exclusiveModal(u, T, after) {
  const m = modal(`Exclusive voice for ${u.user}`);
  const opts = T.pack.filter((v) => !v.disabled && !v.default && !v.backup);
  const sel = h("select", {}, opts.map((v) => h("option", { value: v.name, selected: v.name === u.voice }, `#${v.num} ${v.name}${v.only.length ? "  (" + v.only.join(", ") + ")" : ""}`)));
  const share = h("input", { type: "checkbox" });
  fill(m.body, h("p", { class: "muted" }, "A voice only they can use - it's taken off the list other viewers see."),
    h("div", { class: "sgrid" }, h("div", { class: "lbl" }, "Voice"), sel), h("label", { class: "toggle", style: { marginTop: "8px" } }, share, h("span", { class: "sw" }), "If it's already someone's exclusive voice, share it with them"));
  fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"), h("button", { class: "btn primary", onclick: async () => { if (await act("tts.v.exclusive", { user: u.user, voice: sel.value, share: share.checked })) { m.close(); after(); toast("Done"); } } }, "Give it to them"));
}
function historyModal(u) {
  const m = modal(`${u.display || u.user}'s voices`);
  fill(m.body, u.history.length ? h("div", { class: "table-wrap" }, h("table", {}, h("tbody", {}, u.history.map((x) => h("tr", {}, h("td", {}, h("b", {}, x.voice)), h("td", { class: "muted" }, x.when), h("td", { class: "muted small" }, x.by ? "set by " + x.by : "they picked it"))))))
    : h("div", { class: "empty-note" }, "No voice changes yet."));
  fill(m.foot, h("button", { class: "btn primary", onclick: () => m.close() }, "Close"));
}
function trustedModal(T, after) {
  const m = modal("Trusted viewers");
  const ta = h("textarea", { rows: 6, placeholder: "one username per line, or separated by commas" }); ta.value = T.trusted.join("\n");
  fill(m.body, h("p", { class: "muted" }, "Trusted viewers (and mods) can use voices set to \"Trusted viewers\" (✏ on a voice → Who can use it)."), ta);
  fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"), h("button", { class: "btn primary", onclick: async () => {
    const want = new Set(ta.value.split(/[\s,]+/).map((x) => x.trim().replace(/^@/, "").toLowerCase()).filter(Boolean));
    for (const u of T.trusted) if (!want.has(u)) await act("tts.v.trust", { user: u, on: false });
    for (const u of want) if (!T.trusted.includes(u)) { if (!(await act("tts.v.trust", { user: u, on: true }))) return; }
    m.close(); after(); toast("Saved");
  } }, "Save"));
}
function viewersImportModal(after) {
  const m = modal("Paste viewers' voices");
  const ta = h("textarea", { rows: 8, placeholder: "Paste what you copied with 📋 Copy (from this or another copy of Chat TTS)" });
  let mode = "merge";
  const seg = () => h("div", { class: "seg" }, [["merge", "Add to mine"], ["replace", "Replace mine"]].map(([k, l]) => h("button", { class: mode === k ? "on" : "", onclick: () => { mode = k; fill(segBox, seg()); } }, l)));
  const segBox = h("div", {}, seg());
  fill(m.body, ta, h("div", { class: "row" }, segBox, h("span", { class: "muted small" }, "Viewers whose voice isn't in your list are skipped.")));
  fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"), h("button", { class: "btn primary", onclick: async () => {
    const r = await act("tts.viewers_import", { text: ta.value, mode }); if (!r) return;
    m.close(); after(); toast(`Added ${r.added} viewers' voices` + (r.missing.length ? ` - skipped voices you don't have: ${r.missing.slice(0, 4).join(", ")}${r.missing.length > 4 ? "…" : ""}` : ""), 5000);
  } }, "Paste them in"));
  setTimeout(() => ta.focus(), 50);
}

async function editVoiceModal(o, after) {
  // o.add = a library voice to add, or o.name = a voice in the list to change
  let I;
  if (o.name) I = await act("pack.info", { name: o.name }); else I = { name: "", voice: o.add.id, label: `${o.add.name} · ${o.add.accent}`, rate: 0, pitch: 0, speaker: 0, people: o.add.people, only: [], gain: 100, who: "everyone" };
  if (!I) return;
  const m = modal(o.name ? `Edit '${o.name}'` : "Add a viewer voice");
  const nm = h("input", { type: "text", value: I.name, placeholder: "short name viewers type, e.g. ryan", style: { width: "14em" } });
  const rate = h("input", { type: "range", min: -50, max: 50, step: 5, value: I.rate }), pitch = h("input", { type: "range", min: -50, max: 50, step: 5, value: I.pitch });
  const rl = h("b", {}, `${I.rate > 0 ? "+" : ""}${I.rate}%`), pl = h("b", {}, `${I.pitch > 0 ? "+" : ""}${I.pitch} Hz`);
  rate.oninput = () => rl.textContent = `${rate.value > 0 ? "+" : ""}${rate.value}%`; pitch.oninput = () => pl.textContent = `${pitch.value > 0 ? "+" : ""}${pitch.value} Hz`;
  const spk = I.people > 1 ? h("input", { type: "number", min: 1, max: I.people, value: (I.speaker || 0) + 1, style: { width: "5em" } }) : null;
  const only = h("input", { type: "text", value: (I.only || []).join(", "), placeholder: "nobody in particular", style: { width: "100%" }, disabled: I.protected });
  const gain = h("input", { type: "range", min: 20, max: 200, step: 10, value: I.gain || 100 }), gl = h("b", {}, `${I.gain || 100}%`);
  gain.oninput = () => gl.textContent = gain.value + "%";
  const who = h("select", { disabled: I.protected }, [["everyone", "Everyone"], ["subs", "Subs, VIPs and mods"], ["trusted", "Trusted viewers and mods"]].map(([k, l]) => h("option", { value: k, selected: k === (I.who || "everyone") }, l)));
  const tryIt = () => act("pack.try", o.name ? { name: o.name, gain: +gain.value, rate: +rate.value, pitch: +pitch.value, speaker: spk ? +spk.value - 1 : null } : { name: null, voice: I.voice, rate: +rate.value, pitch: +pitch.value, speaker: spk ? +spk.value - 1 : null });
  fill(m.body, h("div", { class: "muted" }, I.label),
    h("div", { class: "sgrid" }, h("div", { class: "lbl" }, "Command name"), h("div", {}, nm, h("span", { class: "muted small", style: { marginLeft: "8px" } }, "viewers type !voice name")),
      h("div", { class: "lbl" }, "Speed"), h("div", { class: "row", style: { margin: 0 } }, rate, rl),
      h("div", { class: "lbl" }, "Pitch"), h("div", { class: "row", style: { margin: 0 } }, pitch, pl),
      spk ? [h("div", { class: "lbl" }, "Person"), h("div", {}, spk, h("span", { class: "muted small" }, ` of ${I.people}`))] : null,
      h("div", { class: "lbl" }, "Volume"), h("div", { class: "row", style: { margin: 0 } }, gain, gl, h("span", { class: "muted small" }, "for a voice that's too loud or quiet")),
      h("div", { class: "lbl" }, "Who can use it"), h("div", {}, who, I.protected ? h("div", { class: "muted small" }, "The default and backup voices are for everyone.") : null),
      o.name ? [h("div", { class: "lbl" }, "Only for"), h("div", {}, only, h("div", { class: "muted small" }, I.protected ? "" : "Exclusive: Twitch usernames, separated by commas - empty = not exclusive"))] : null),
    h("button", { class: "btn", onclick: tryIt }, "▶ Try it"));
  fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"), h("button", { class: "btn primary", onclick: async () => {
    const r = await act("lib.add", { id: I.voice, name: nm.value, rate: +rate.value, pitch: +pitch.value, speaker: spk ? +spk.value - 1 : null, old_name: o.name || null });
    if (!r) return;
    if (+gain.value !== (I.gain || 100)) await act("pack.gain", { name: r.name, gain: +gain.value });
    if (!I.protected && who.value !== (I.who || "everyone")) await act("pack.who", { name: r.name, who: who.value });
    if (o.name && !I.protected && only.value.trim() !== (I.only || []).join(", ")) await act("pack.only", { name: r.name, users: only.value });
    m.close(); toast(o.name ? "Saved" : `Added - viewers can type !voice ${r.name}`); after();
  } }, o.name ? "Save" : "Add it"));
}

// ------------------------------------------------------------------------------------------- modals
function modal(title, cls = "") {
  const back = h("div", { class: "modal-back" });
  const box = h("div", { class: "modal card " + cls });
  const body = h("div", {}), foot = h("div", { class: "row", style: { justifyContent: "flex-end", marginTop: "12px" } });
  box.append(h("h3", {}, title, h("span", { class: "grow" }), h("button", { class: "ghost small", title: "Close (Esc)", onclick: () => close() }, "✕")), body, foot);
  back.append(box); document.body.append(back);
  const k = (e) => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", k);
  let onClose = null;
  function close() { back.remove(); document.removeEventListener("keydown", k); if (onClose) onClose(); }
  return { body, foot, close, box, set onClose(f) { onClose = f; } };
}

// ---- Look for clips: every clip on the channel, tick the good ones, get them (and post them)
async function finderModal(channel, hours) {
  const m = modal("Look for clips", "wide finder");
  let F = null, ticked = new Set(), sortBy = "made", hideGot = false, onlyMine = false, byWho = null;
  // Clipped by (Home's, to start with): their Twitch login or display name, any case
  const norm = (x) => String(x || "").trim().replace(/^@/, "").toLowerCase();
  const madeBy = (c, who) => !who || [c.by, c.by_login].some((n) => norm(n) === who || norm(n).replace(/ /g, "") === who.replace(/ /g, ""));
  hours = hours || store.get("finderHours", 24);
  const list = h("div", { class: "table-wrap", style: { maxHeight: "56vh" } });
  const msg = h("span", { class: "muted small" });
  async function load(refresh) {
    fill(list, h("div", { class: "empty-note" }, h("span", { class: "spinner" }), " Asking Twitch…"));
    F = await get(`/api/finder?channel=${encodeURIComponent(channel || "")}&hours=${hours}${refresh ? "&refresh=1" : ""}`).catch(() => null);
    draw();
  }
  const fmtLen = (d) => d ? `${Math.floor(d / 60)}:${String(Math.floor(d % 60)).padStart(2, "0")}` : "";
  function draw() {
    if (!F) { fill(list, h("div", { class: "empty-note" }, "Couldn't reach Twitch - try again.")); return; }
    if (F.error) { fill(list, h("div", { class: "empty-note" }, F.error)); return; }
    const key = { views: (c) => -c.views, len: (c) => -c.dur, made: (c) => -c.created, pick: (c) => -c.score }[sortBy];
    const who = norm(byIn.value);
    const rows = F.clips.filter((c) => !(hideGot && c.imported) && !(onlyMine && F.me && c.by.toLowerCase() !== F.me) && madeBy(c, who)).sort((a, b) => key(a) - key(b));
    const th = (k, label, cls) => h("th", { class: (cls || "") + (k ? " sortable" : "") + (sortBy === k ? " sorted" : ""), onclick: k ? () => { sortBy = k; draw(); } : null }, label);
    fill(list, rows.length ? h("table", { class: "finder-t" }, h("thead", {}, h("tr", {}, th(null, ""), th("pick", "Pick"), th(null, "Clip"), th(null, "Clipped by"), th(null, "Game"), th("views", "Views", "num"), th("len", "Length", "num"), th("made", "Made"), th(null, ""))),
      h("tbody", {}, rows.map((c) => { const on = ticked.has(c.key);
        return h("tr", { class: "clip" + (on ? " sel" : "") + (c.imported ? " have" : ""), onclick: () => { on ? ticked.delete(c.key) : ticked.add(c.key); draw(); }, ondblclick: () => act("open.url", { url: c.url }) },
          h("td", { class: "tick" }, h("input", { type: "checkbox", checked: on, tabIndex: -1, onclick: (e) => e.preventDefault() })),
          h("td", { class: "rate", title: c.star ? `${(c.star.match(/★/g) || []).length} of 3 - how good a pick it looks` : "" },
            [0, 1, 2].map((i) => h("span", { class: i < (c.star.match(/★/g) || []).length ? "on" : "" }, "★"))), h("td", { title: c.title }, c.title), h("td", {}, c.by || "—"), h("td", {}, c.game || "—"),
          h("td", { class: "num" }, String(c.views)), h("td", { class: "num" }, fmtLen(c.dur)), h("td", {}, c.ago), h("td", { class: c.imported ? "muted" : "ok" }, c.imported ? "✓ have it" : "new")); })))
      : h("div", { class: "empty-note" }, F.clips.length ? "Nothing left with these filters." : "No clips in this time range."));
    const nNew = F.clips.filter((c) => !c.imported).length;
    msg.textContent = `${F.clips.length} clips, ${nNew} new${rows.length < F.clips.length ? ` · ${rows.length} shown` : ""} · ${ticked.size} ticked${F.note ? " · " + F.note : ""}`;
  }
  const rng = h("select", { onchange: (e) => { hours = +e.target.value; store.set("finderHours", hours); ticked.clear(); load(); } });
  const hide = h("input", { type: "checkbox" }); hide.onchange = () => { hideGot = hide.checked; draw(); };
  const mine = h("input", { type: "checkbox" }); mine.onchange = () => { onlyMine = mine.checked; draw(); };
  const byIn = h("input", { type: "search", class: "finder-by", placeholder: "anyone", spellcheck: "false", title: "Only the clips this person made (their Twitch name)", oninput: () => draw() });
  await load();
  if (byWho === null) { byWho = (F && F.clipper) || ""; byIn.value = byWho; if (byWho) draw(); }
  if (F && F.ranges) fill(rng, F.ranges.map(([n, hh]) => h("option", { value: hh, selected: hh === hours }, n)));
  channel = (F && F.channel) || channel;
  m.box.querySelector("h3").firstChild.textContent = `Clips on ${channel || "the channel"}`;
  fill(m.body,
    h("div", { class: "row", style: { marginTop: 0 } }, rng,
      h("label", { class: "toggle" }, hide, h("span", { class: "sw" }), "Hide ones I already have"),
      h("span", { class: "muted" }, "Clipped by"), byIn,
      F && F.me ? h("label", { class: "toggle" }, mine, h("span", { class: "sw" }), `Only ones ${F.me} made`) : null,
      h("span", { class: "grow" }), h("button", { class: "ghost small", onclick: () => load(true) }, "↻ Refresh")),
    h("div", { class: "muted small", style: { margin: "2px 0 6px" } }, "Click a clip to tick it, double-click to watch it on Twitch. Click Pick, Views, Length or Made to sort."),
    list);
  const go2 = async (post) => {
    if (!ticked.size) return toast("Tick at least one clip");
    const again = F.clips.filter((c) => ticked.has(c.key) && c.imported);
    if (again.length && !(await ask("Get them again?", `${again.length} of these you already have.`, "Get them again", "Skip those"))) again.forEach((c) => ticked.delete(c.key));
    if (!ticked.size) return;
    const r = await act("finder.get", { channel, hours, keys: [...ticked], post });
    if (r) { m.close(); toast(`Getting ${r.started} clip${r.started > 1 ? "s" : ""} - they appear in My clips`); }
  };
  fill(m.foot, msg, h("span", { class: "grow" }),
    h("button", { class: "ghost", onclick: async () => { const r = await act("finder.best", { channel, hours, n: F ? F.best_n : 5, by: byIn.value.trim() }); if (r) { ticked = new Set(r.keys); sortBy = "pick"; draw(); } }, title: "Ticks the most promising new clips: views that came in fast, plenty of views, and a length that suits a short." }, "★ Tick the best for me"),
    h("button", { class: "btn", onclick: () => go2(false) }, "Get ticked"),
    h("button", { class: "btn primary", onclick: () => go2(true) }, "Get ticked and post"));
}

// ---- A/B test: one window for the whole thing. Pick the clip, the channels and what differs (each channel's own
// look, or one thing only); main title on the first channel, AI titles for the rest; watch the versions back to back;
// Upload posts them all, public. Every version is checked as it's made (nothing cut, frames as picked, look in) and
// every post once it's up (public, its title, the whole video). Numbers then come in by themselves (Upload page).
async function abPostModal(pid) {
  let I = await act("abpost.info", { pid });
  if (!I) return;
  if (I.accounts.length < 2) return toast("Add at least 2 channels on Upload first - an A/B test needs two or more");
  const m = modal("A/B test", "wide");
  let order = [], mode = I.mode, who = "", busy = false, B = null, alive = true, cur = 0, shown = "", wrote = "";
  let mix = [], gen = 0;                           // mixed mode: one random version per ticked channel, in order (🎲 picks again)
  const titles = {};                      // account id -> title (the first one in `order` has the main title)
  const main = h("input", { type: "text", maxlength: 100, placeholder: "The title for the first channel", style: { flex: 1, minWidth: 0 } });
  function startFrom(info) {
    I = info; main.value = I.title || "";
    order = I.accounts.filter((a) => a.on).map((a) => a.id);
    if (order.length < 2) order = I.accounts.filter((a) => a.signed_in).map((a) => a.id).slice(0, 4);
    for (const k of Object.keys(titles)) delete titles[k];
    wrote = ""; who = ""; mix = [];
  }
  async function randomize(redraw = true) {
    const r = await act("abpost.mix", { pid: I.pid, n: Math.max(2, order.length) }).catch(() => null);
    if (r && r.versions) mix = r.versions;
    if (redraw && alive && !B) setup();
  }
  startFrom(I);
  m.onClose = () => { alive = false; };
  const accName = (id) => { const a = I.accounts.find((x) => x.id === id); return a ? `${a.site} - ${a.label}` : "?"; };

  // the other channels' titles are written by themselves (and again when the main title or the channels change)
  async function writeTitles(force) {
    const n = order.length - 1, want = main.value.trim() + "|" + n;
    if (!main.value.trim() || n < 1 || busy || (!force && wrote === want)) return;
    busy = true; setup();
    const r = await act("abpost.titles", { pid: I.pid, main: main.value.trim(), n }).catch(() => null);
    busy = false; wrote = want;
    if (r && r.titles) { order.slice(1).forEach((id, i) => { if (r.titles[i] && (force || !titles[id])) titles[id] = r.titles[i]; }); who = r.who; }
    if (alive && !B) setup();
  }
  main.onchange = () => writeTitles(true);

  function setup() {
    const M = I.modes.find((x) => x.key === mode) || I.modes[0];
    const rows = I.accounts.map((a) => {
      const on = order.includes(a.id), first = order[0] === a.id;
      const c = h("input", { type: "checkbox" }); c.checked = on;
      c.onchange = () => { order = c.checked ? [...order, a.id] : order.filter((x) => x !== a.id); setup(); writeTitles(false); if (mode === "mix" && mix.length < order.length) randomize(); };
      const t = first ? h("span", { class: "muted small" }, "the main title")
        : on ? h("input", { type: "text", value: titles[a.id] || "", maxlength: 100, placeholder: busy ? "Writing…" : "Its own title", style: { width: "100%" }, oninput: (e) => { titles[a.id] = e.target.value; } })
          : null;
      const k = order.indexOf(a.id);
      const v = mode === "mix" ? (on ? (mix[k] ? `${"ABCDEFGHIJKL"[k]}: ${mix[k].what}` : "picking…") : "")
        : on && mode !== "looks" ? `Version ${"AB"[k % 2]}` : a.look;
      return h("tr", { class: on ? "" : "muted" },
        h("td", {}, h("label", { class: "toggle" }, c, h("span", { class: "sw" }), `${a.site} - ${a.label}${a.signed_in ? "" : " (not signed in)"}`)),
        h("td", { class: "small" }, on || mode === "looks" ? v : ""), h("td", { style: { width: "36%" } }, t));
    });
    fill(m.body,
      h("div", { class: "frow" }, h("label", {}, "Clip"), h("select", { onchange: async (e) => { const r = await act("abpost.info", { pid: e.target.value }); if (r) { startFrom(r); setup(); writeTitles(false); } } },
        I.clips.map((c) => h("option", { value: c.id, selected: c.id === I.pid }, c.name + (c.tested ? "  (tested before)" : ""))))),
      !I.made ? h("div", { class: "warn small" }, "This clip's captions aren't made yet - make its reel first (the versions are made from it).") : null,
      h("div", { class: "frow" }, h("label", {}, "What differs"), h("div", { class: "row", style: { margin: 0, flex: 1 } },
        h("select", { style: { flex: 1, minWidth: 0 }, onchange: (e) => { mode = e.target.value; setup(); if (mode === "mix" && mix.length < order.length) randomize(); } },
          I.modes.map((x) => h("option", { value: x.key, selected: x.key === mode }, x.name + (x.suggested ? "  ★ not tested yet" : "")))),
        h("button", { class: "ghost", title: "Pick a new random look for every version (fonts, caption position, which frame is on top, a preview on one) - the clip itself stays exactly the same", onclick: () => { mode = "mix"; randomize(); } }, "🎲 Randomize"))),
      h("div", { class: "frow" }, h("label", {}, ""), h("div", { class: "muted small" }, M.why, mode !== "looks" && mode !== "mix" ? " Version A is the clip as it is; the channels take turns: A, B, A, B." : "")),
      h("div", { class: "frow" }, h("label", {}, "Main title"), h("div", { class: "row", style: { margin: 0, flex: 1 } }, main,
        h("button", { class: "ghost", disabled: busy || order.length < 2, title: "Write the other channels' titles again", onclick: () => writeTitles(true) }, busy ? "Writing…" : "✨ New titles"))),
      h("table", { class: "abgrid-t", style: { width: "100%", marginTop: "8px" } }, h("thead", {}, h("tr", {}, h("th", {}, `Channels (${order.length})`), h("th", {}, mode === "looks" ? "Its look" : mode === "mix" ? "Its version" : "Posts"), h("th", {}, "Title"))), h("tbody", {}, rows)),
      h("div", { class: "muted small", style: { marginTop: "8px" } },
        (who ? `Titles by ${who} - change any of them. ` : wrote && !busy && order.length > 1 ? "The AI didn't answer, so the other titles are simple rewordings of yours - change any of them. " : "") + "Nothing is ever cut: every version is the whole clip at its own speed, with your frames. Each one is checked when it's made and again once it's up."));
    fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"),
      h("button", { class: "btn primary", disabled: !I.made || busy || order.length < 2, onclick: prepare }, "Make and watch them ▶"));
  }

  async function prepare() {
    const items = order.map((id, i) => ({ account: id, title: i === 0 ? main.value.trim() : (titles[id] || "").trim(),
      changes: mode === "mix" && mix[i] ? mix[i].changes : undefined }));
    const miss = items.find((x) => !x.title);
    if (miss) return toast(miss === items[0] ? "Type the main title" : `${accName(miss.account)} needs a title - press ✨ or type one`);
    const nb = await act("abpost.prepare", { pid: I.pid, mode, items }).catch(() => null);
    if (!nb) return;
    B = nb; shown = ""; cur = 0; vid.removeAttribute("src");
    m.box.querySelector("h3").firstChild.textContent = "A/B test - watch them back to back";
    preview(); poll(++gen);
  }

  async function poll(g) {
    if (!alive || !B || g !== gen) return;
    const r = await act("abpost.state", { id: B.id }).catch(() => null);
    if (g !== gen) return;
    if (r) {
      const sig = (x) => x.stage + JSON.stringify(x.items.map((i) => [i.status, i.video, i.url, i.error, i.check, i.post_check]));
      const allMade = (y) => y.items.some((x) => x.video) && y.items.every((x) => x.video || x.status === "failed");
      const was = shown, first = !allMade(B) && allMade(r);
      B = r; shown = sig(r);
      if (shown !== was) preview(first);       // redrawn only when something changed, so the video keeps playing
    }
    const waiting = B.items.some((x) => x.post_check && x.post_check[0] !== "ok" && /waiting/.test(JSON.stringify(x.post_checks || [])));
    if (B.stage !== "done" || waiting) setTimeout(() => poll(g), 1500);
  }

  const vid = h("video", { playsinline: true, controls: true, style: { width: "100%", maxHeight: "62vh", background: "#000", borderRadius: "6px" } });
  const cap = h("div", { class: "small", style: { margin: "6px 0" } });
  function play(i, go = true) {
    cur = ((i % B.items.length) + B.items.length) % B.items.length;
    const it = B.items[cur];
    if (!it.video) return;
    vid.src = media(it.video);
    fill(cap, h("b", {}, `${cur + 1} of ${B.items.length} · ${it.site} - ${it.label}`), h("div", {}, `“${it.title}”`), h("div", { class: "muted" }, `${it.look} · ${it.what}`));
    if (go) vid.play().catch(() => {});
    preview();
  }
  vid.onended = () => { if (B && cur < B.items.length - 1) play(cur + 1); };

  const mark = (c) => !c ? null : h("span", { class: "small " + (c[0] === "ok" ? "ok" : c[0] === "warn" ? "bad" : "muted"), title: c[1] }, (c[0] === "ok" ? "✓ " : c[0] === "warn" ? "⚠ " : "… ") + c[1]);
  function preview(start) {
    if (!B) return;
    const made = B.items.filter((x) => x.video).length;
    const pill = (x) => ({ waiting: ["", "waiting"], making: ["", "making…"], ready: ["ok", "✓ made"], failed: ["bad", "✗ failed"], uploading: ["", "uploading…"], up: ["ok", "✓ up"] }[x.status] || ["", x.status]);
    const list = h("div", {}, B.items.map((x, i) => { const [c, t] = pill(x);
      return h("div", { class: "ritem abv" + (i === cur ? " sel" : ""), onclick: () => x.video && play(i) },
        h("div", { style: { minWidth: 0 } }, h("div", { class: "t" }, `${i + 1}. ${x.site} - ${x.label}`), h("div", { class: "m" }, x.title),
          x.check ? h("div", { class: "muted small" }, "Version: ", mark(x.check)) : null,
          x.post_check ? h("div", { class: "muted small" }, "Post: ", mark(x.post_check)) : null,
          x.error ? h("div", { class: "bad small" }, x.error.split("\n")[0]) : null,
          x.again ? h("button", { class: "btn small", onclick: async (e) => { e.stopPropagation(); const r = await act("abpost.again", { id: B.id, account: x.account }).catch(() => null); if (r) { B = r; preview(); poll(++gen); } } }, B.stage === "making" || B.stage === "ready" || B.stage === "failed" ? "Make it again" : "Post it again") : null,
          x.url ? h("div", { class: "small" }, h("a", { onclick: (e) => { e.stopPropagation(); act("open.url", { url: x.url }); } }, "open the post")) : null),
        h("span", { class: "pill " + c }, t)); }));
    const broken = B.items.filter((x) => x.status === "failed").length, ready = B.items.length - (B.stage === "ready" ? broken : 0);
    const problems = B.items.filter((x) => x.check && x.check[0] === "warn");
    fill(m.body, h("div", { style: { display: "grid", gridTemplateColumns: "minmax(0, 1.2fr) minmax(0, 1fr)", gap: "14px" } },
      h("div", {}, made ? [vid, cap] : B.stage === "failed" ? h("div", { class: "empty-note" }, "None of the versions could be made.") : h("div", { class: "empty-note" }, h("span", { class: "spinner" }), ` Making the versions… ${made} of ${B.items.length}`)),
      h("div", {}, list,
        problems.length && (B.stage === "ready" || B.stage === "making") ? h("div", { class: "warn small", style: { marginTop: "8px" } }, `⚠ ${problems.length} version${problems.length > 1 ? "s" : ""} didn't come out as set - see above. You can still upload.`) : null,
        B.stage === "uploading" ? h("div", { class: "muted small", style: { marginTop: "8px" } }, "Posting one after another - public, nothing for you to click. You can close this.") : null,
        broken && B.stage === "ready" ? h("div", { class: "warn small", style: { marginTop: "8px" } }, `⚠ ${broken} couldn't be made. Make it again, or upload without it.`) : null,
        broken && B.stage === "failed" ? h("div", { class: "warn small", style: { marginTop: "8px" } }, "⚠ An A/B test needs at least 2 versions - press Make it again.") : null,
        B.stage === "done" && broken ? h("div", { class: "warn small", style: { marginTop: "8px" } }, `⚠ ${B.items.filter((x) => x.status === "up").length} of ${B.items.length} posted - see the ones that didn't above.`) : null,
        B.stage === "done" && !broken ? h("div", { class: "ok small", style: { marginTop: "8px" } }, "All posted. Each post is checked once the site shows it, and the numbers come in by themselves - the test is on the Upload page.") : null)));
    const upNow = B.stage === "ready";
    const canShuffle = B.stage === "ready" || B.stage === "making" || B.stage === "failed";
    fill(m.foot,
      h("button", { class: "ghost", disabled: !made, onclick: () => play(0) }, "▶ Play all"),
      canShuffle ? h("button", { class: "ghost", title: "Make every version again with a new random look - fonts, caption position, which frame is on top, a preview on one. Titles stay; the clip itself stays exactly the same.", onclick: reshuffle }, "🎲 Randomize") : null,
      h("span", { class: "grow" }),
      h("button", { class: "btn", onclick: () => m.close() }, canShuffle ? "Not now" : "Close"),
      B.stage === "done" || B.stage === "uploading" ? null : h("button", { class: "btn primary", disabled: !upNow, title: upNow ? "Each version goes straight up on its channel, public" : "Wait until every version is made", onclick: upload }, ready < B.items.length ? `⬆ Upload the ${ready} that are made (public)` : `⬆ Upload all ${B.items.length} (public)`));
    if (start) play(0);
    else if (!vid.src && B.items[0] && B.items[0].video) play(0, false);
  }

  async function reshuffle() {
    mode = "mix";
    await randomize(false);
    const ids = B.items.map((x) => x.account), ts = B.items.map((x) => x.title);
    order = ids; ids.forEach((id, i) => { if (i) titles[id] = ts[i]; }); main.value = ts[0];
    toast("New random versions - making them now");
    await prepare();
  }

  async function upload() {
    const go = B.items.filter((x) => x.status === "ready");
    if (!(await ask(go.length < B.items.length ? "Upload the ones that are made?" : "Upload them all?", `${go.length} posts go up now, public, one on each channel:\n\n` + go.map((x) => `${x.site} - ${x.label}: “${x.title}”`).join("\n"), "Upload"))) return;
    const r = await act("abpost.upload", { id: B.id }).catch(() => null);
    if (r) { B = r; preview(); toast("Uploading - see the activity bar"); }
  }

  setup();
  writeTitles(false);
  if (mode === "mix") randomize();
}

// ---- A/B tests: start one, post the versions, enter results, pick the winner

async function abStepModal(id) {
  const T = await act("ab.step", { id });
  if (!T) return;
  if (T.step === "render") { await act("ab.render", { id }); return toast("Rendering the versions - see the activity bar"); }
  if (T.step === "post") {
    const m = modal("Post the versions", "wide");
    const grid = new Set(), trial = h("input", { type: "checkbox" }), rv = h("input", { type: "checkbox" });
    trial.checked = true; rv.checked = T.review;
    T.accounts.forEach((a, i) => { const v = T.variants[i % T.variants.length]; if (a.instagram || T.accounts.length > 1) grid.add(a.id + "|" + v.id); });
    const gap = h("input", { type: "number", value: 24, min: 0, max: 168, style: { width: "5em" } });
    fill(m.body, h("div", { class: "muted small" }, "Tick where each version goes."),
      h("table", { class: "abgrid-t" }, h("thead", {}, h("tr", {}, h("th", {}, ""), T.variants.map((v) => h("th", { title: v.what }, `Version ${v.label}`)))),
        h("tbody", {}, T.accounts.map((a) => h("tr", {}, h("td", {}, `${a.site} - ${a.label}`), T.variants.map((v) => { const c = h("input", { type: "checkbox" }); const k = a.id + "|" + v.id; c.checked = grid.has(k); c.onchange = () => c.checked ? grid.add(k) : grid.delete(k); return h("td", { style: { textAlign: "center" } }, c); }))))),
      h("label", { class: "toggle", style: { marginTop: "10px" } }, trial, h("span", { class: "sw" }), "Post to Instagram as Trial Reels (shown to non-followers first)"),
      h("div", { class: "row" }, "Hours between versions on the same account", gap),
      h("div", { class: "muted small" }, "0 = post everything now. Later posts wait in a queue and go out when they're due (Chimpanzee has to be open then). Trial Reels can all go out at once."),
      h("label", { class: "toggle", style: { marginTop: "8px" } }, rv, h("span", { class: "sw" }), "Let me check each post before it goes live"));
    fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"),
      h("button", { class: "btn primary", onclick: async () => { const r = await act("ab.post_versions", { id, grid: [...grid].map((k) => k.split("|")), trial: trial.checked, gap: +gap.value, review: rv.checked }); if (r) { m.close(); toast("Posting - see the activity bar"); } } }, "Post"));
    return;
  }
  if (T.step === "results" || T.step === "winner" || T.step === "wait") {
    const m = modal(`Results - ${T.name}`, "wide");
    const vals = {};
    fill(m.body, h("div", { class: "muted small" }, "Copy these from each post's stats (Instagram: the trial reel's insights; YouTube Studio: Analytics → 'Viewed vs swiped away' and 'Average percentage viewed'; TikTok: the video's analytics). Compare versions at the same age. Leave anything you can't find empty."),
      h("table", { class: "abgrid-t" }, h("thead", {}, h("tr", {}, h("th", {}, ""), T.variants.map((v) => h("th", { title: v.what }, `Version ${v.label}`)), h("th", {}, ""))),
        h("tbody", {}, T.metrics.map((mt) => h("tr", {}, h("td", {}, mt.label), T.variants.map((v) => { const i = h("input", { type: "text", value: v.metrics[mt.key] ?? "", style: { width: "6em" } }); (vals[v.id] = vals[v.id] || {})[mt.key] = v.metrics[mt.key] ?? ""; i.oninput = () => { vals[v.id][mt.key] = i.value; }; return h("td", {}, i); }), h("td", { class: "muted small", style: { whiteSpace: "normal" } }, mt.hint))))),
      h("div", { class: "sub", style: { marginTop: "12px" } }, h("b", {}, "Winner"), h("div", { class: "muted small" }, T.verdict)));
    let win = T.auto; const ap = h("input", { type: "checkbox" }); ap.checked = true;
    const pick = h("div", { class: "stylegrid" });
    const drawPick = () => fill(pick, T.variants.map((v) => h("button", { class: v.id === win ? "on" : "", title: v.what, onclick: () => { win = v.id; drawPick(); } }, `${v.label} - ${v.what}`)));
    drawPick();
    m.body.append(pick, h("label", { class: "toggle", style: { marginTop: "8px" } }, ap, h("span", { class: "sw" }), "Use the winner's settings for new clips from now on"));
    fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"),
      h("button", { class: "btn", onclick: async () => { const r = await act("ab.results", { id, values: vals }); if (r) { m.close(); toast("Results saved"); } } }, "Save results"),
      h("button", { class: "btn primary", onclick: async () => { await act("ab.results", { id, values: vals }); const r = await act("ab.winner", { id, winner: win, apply: ap.checked }); if (r) { m.close(); toast(`Version ${win} won`); } } }, "Save and pick the winner"));
    return;
  }
  toast(T.step === "done" ? "This test is finished." : "Nothing to do yet - " + (T.step === "posting" ? "the versions are posting." : "the versions are rendering."));
}

// a clip's posts that failed, are waiting for their time, or were never confirmed
function postsModal(pid) {
  const m = modal("Its posts");
  const p0 = S.snap.projects.find((x) => x.id === pid);
  const when = (t) => new Date(t * 1000).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
  let posts = (p0 && p0.posts) || [];
  const run = async (name, args, said) => { const r = await act(name, { pid, ...args }).catch(() => null); if (r) { posts = r; if (said) toast(said); draw(); } };
  function draw() {
    const failed = posts.filter((x) => x.status === "failed" && !x.gone), waiting = posts.filter((x) => x.status === "scheduled");
    fill(m.body, h("div", { class: "muted" }, p0 ? p0.title : ""),
      posts.length ? posts.map((x) => h("div", { class: "ritem", style: { display: "flex", marginTop: "8px" } },
        h("div", { style: { minWidth: 0, flex: 1 } }, h("div", { class: "t" }, x.label),
          h("div", { class: "small " + (x.status === "failed" ? "bad" : "muted") },
            x.status === "failed" ? "✗ " + (x.error || "Didn't go up") : x.status === "scheduled" ? "⏲ Goes up " + (x.due > Date.now() / 1000 ? when(x.due) : "in a moment")
              : "❔ " + (x.error || "The site didn't confirm it") + " - look on the site first")),
        x.status === "failed" && !x.gone ? h("button", { class: "btn small", onclick: () => run("posts.retry", { i: x.i }, "Posting it again") }, "Try again") : null,
        x.status === "scheduled" ? h("button", { class: "btn small", onclick: () => run("posts.cancel", { i: x.i }, "Cancelled") }, "Cancel") : null,
        x.status === "unconfirmed" ? [h("button", { class: "btn small", onclick: () => run("posts.is_up", { i: x.i }, "Marked as posted") }, "It's up"),
          x.gone ? null : h("button", { class: "ghost small", onclick: async () => { if (await ask("Post it again?", "Only if you've looked and it isn't there - otherwise it goes up twice.", "Post it again")) run("posts.retry", { i: x.i, unsure: true }, "Posting it again"); } }, "Post again")] : null))
        : h("div", { class: "muted", style: { marginTop: "10px" } }, "Nothing left to sort out."));
    fill(m.foot, failed.length > 1 ? h("button", { class: "btn", onclick: () => run("posts.retry", {}, "Posting them again") }, `Try all ${failed.length} again`) : null,
      waiting.length > 1 ? h("button", { class: "btn", onclick: () => run("posts.cancel", {}, "Cancelled") }, `Cancel all ${waiting.length} waiting`) : null,
      h("span", { class: "grow" }), h("button", { class: "btn primary", onclick: () => m.close() }, "Done"));
  }
  draw();
}

async function postModal(pids) {
  const I = await act("post.info", { pids });
  if (!I) return;
  const m = modal(I.pids.length === 1 ? "Post" : `Post ${I.pids.length} clips`, "wide");
  if (!I.accounts.length) {
    fill(m.body, h("p", {}, "You haven't added any accounts yet."));
    fill(m.foot, h("button", { class: "btn primary", onclick: () => { m.close(); go("clips", "upload"); } }, "Add one on Upload"));
    return;
  }
  const picked = new Set(I.accounts.filter((a) => a.signed_in).map((a) => a.id));
  const title = h("input", { type: "text", value: I.title || "", style: { width: "100%" } });
  const cap = h("textarea", { rows: 4 }); cap.value = I.caption || "";
  const rv = h("input", { type: "checkbox" }); rv.checked = I.review;
  fill(m.body,
    h("div", { class: "muted" }, I.names.slice(0, 3).join(", ") + (I.names.length > 3 ? "…" : ""),
      I.pids.length === 1 && I.accounts.length > 1 ? h("a", { style: { marginLeft: "10px" }, onclick: () => { m.close(); abPostModal(I.pids[0]); } }, "🧪 A/B test across channels instead…") : null),
    I.not_ready.length ? h("div", { class: "warn small", style: { marginTop: "4px" } }, "Not made yet (skipped): " + I.not_ready.slice(0, 4).join(", ")) : null,
    h("h4", {}, "Post to"),
    h("div", { class: "accgrid" }, I.accounts.map((a) => { const c = h("input", { type: "checkbox" }); c.checked = picked.has(a.id); c.onchange = () => c.checked ? picked.add(a.id) : picked.delete(a.id);
      return h("label", { class: "toggle" }, c, h("span", { class: "sw" }), `${a.site} - ${a.label}${a.signed_in ? "" : " (not signed in)"}`); })),
    I.title != null ? [h("h4", {}, "Title (YouTube)"), title, h("h4", {}, "Caption with hashtags (TikTok, Instagram, Facebook)"), cap]
      : h("div", { class: "muted small", style: { marginTop: "10px" } }, "Each clip uses its own title and caption (Editor → Post text)."),
    h("div", { class: "row", style: { marginTop: "12px" } }, h("label", { class: "toggle" }, rv, h("span", { class: "sw" }), "Let me check each post before it goes live (I click Post myself)")));
  fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"),
    h("button", { class: "btn primary", onclick: async () => {
      const r = await act("post.go", { pids: I.pids, accounts: [...picked], review: rv.checked, title: I.title != null ? title.value : null, caption: cap.value });
      if (!r) return; m.close();
      if (r.review) ask("Check each post", "A browser window opens for each account with everything filled in. Check it, then click Post / Share / Publish there.\n\nChimpanzee spots when it's posted and moves on to the next one.", "OK", null);
      else toast("Posting - it shows in the activity bar");
    } }, "📤 Post"));
}

async function signinModal(acc) {
  const m = modal(acc && acc.id ? `Sign in again - ${acc.label}` : "Add an account");
  let aid = acc && acc.id, plat = "youtube", timer = 0;
  const name = h("input", { type: "text", placeholder: "e.g. Main channel", style: { width: "100%" } });
  const state = h("div", { class: "muted", style: { marginTop: "10px", minHeight: "20px" } });
  const openBtn = h("button", { class: "btn primary", onclick: start }, "Open sign-in");
  const PL = [["youtube", "YouTube Shorts"], ["tiktok", "TikTok"], ["instagram", "Instagram Reels"], ["facebook", "Facebook Reels"]];
  function draw() {
    fill(m.body, aid ? null : [h("div", { class: "lbl" }, "Site"), h("div", { class: "seg", style: { margin: "4px 0 10px" } }, PL.map(([k, l]) => h("button", { class: plat === k ? "on" : "", onclick: () => { plat = k; draw(); } }, l))),
      h("div", { class: "lbl" }, "Name (just for you)"), name],
      h("p", { class: "muted", style: { marginTop: "12px" } }, "Click Open sign-in, log in normally in the browser window that opens (2-step codes and passkeys work), then close that window. Chimpanzee then checks you're in. Each account gets its own private browser."),
      state);
  }
  async function start() {
    const r = await act("signin.start", aid ? { id: aid } : { platform: plat, label: name.value });
    if (!r) return;
    aid = r.id; openBtn.disabled = true; state.textContent = r.state; draw();
    clearInterval(timer);
    timer = setInterval(async () => {
      const s = await act("signin.state", { id: aid }).catch(() => null);
      if (!s) return;
      state.textContent = s.state; state.className = s.ok ? "ok" : "muted";
      if (s.done) { clearInterval(timer); openBtn.disabled = s.ok; done.textContent = s.ok ? "Done" : "Close"; }
    }, 1500);
  }
  const done = h("button", { class: "btn", onclick: () => m.close() }, "Close");
  m.onClose = () => { clearInterval(timer); if (aid) act("signin.close", { id: aid }); };
  draw();
  fill(m.foot, done, openBtn);
}

async function stickyModal(aid, after) {
  const I = await act("sticky.info", { id: aid });
  if (!I) return;
  const m = modal("Its own look - " + I.title, "wide");
  const vals = Object.fromEntries(I.fields.map((f) => [f.key, f.value]));
  const en = h("input", { type: "checkbox" }); en.checked = I.enabled;
  const tags = h("input", { type: "text", value: I.hashtags, style: { width: "100%" }, placeholder: "empty = the clip's / default hashtags" });
  const note = h("input", { type: "text", value: I.note, style: { width: "100%" } });
  const trial = h("input", { type: "checkbox" }); trial.checked = I.trial;
  fill(m.body,
    h("label", { class: "toggle" }, en, h("span", { class: "sw" }), "Always use these settings for clips posted to this account"),
    h("div", { class: "sgrid" }, I.fields.map((f) => [h("div", { class: "lbl" }, f.label),
      h("select", { onchange: (e) => { vals[f.key] = e.target.value; } }, f.options.map(([k, v]) => h("option", { value: k, selected: k === f.value }, v)))])),
    h("div", { class: "sgrid" }, h("div", { class: "lbl" }, "Hashtags"), tags, h("div", { class: "lbl" }, "Note"), note),
    I.instagram ? h("label", { class: "toggle", style: { marginTop: "8px" } }, trial, h("span", { class: "sw" }), "Instagram: post as Trial Reels (shown to non-followers first)") : null,
    h("p", { class: "muted small" }, "Tip: for a fair test, make two accounts on the same site the same except for one thing (e.g. caption style)."));
  fill(m.foot, h("button", { class: "btn", onclick: () => m.close() }, "Cancel"),
    h("button", { class: "btn primary", onclick: async () => { if (await act("sticky.save", { id: aid, enabled: en.checked, values: vals, hashtags: tags.value, note: note.value, trial: trial.checked })) { m.close(); toast("Saved"); if (after) after(); } } }, "Save"));
}

// ---- Settings → Speech engines
PAGES["settings.engines"] = (el) => {
  let E = null, sel = null, showAll = store.get("engAll", false);
  const wrap = h("div", { class: "engines" }); el.append(wrap);
  async function load(quiet) { const r = await get("/api/engines").catch(() => null); if (!r || (quiet && E && JSON.stringify(r) === JSON.stringify(E))) return; E = r; draw(); }
  const eact = async (a, args = {}) => { const r = await act(a, args); if (r && r.tiers) { E = r; draw(); } return r; };
  const choice = (items, onPick, onInstall) => h("div", { class: "choices" }, items.map((c) => h("div", { class: "choice" + (c.on ? " on" : ""), onclick: () => onPick(c) },
    h("div", { class: "radio" }), h("div", { style: { flex: 1 } }, h("div", { class: "t" }, c.name), h("div", { class: "m" }, c.desc)),
    c.installed ? h("span", { class: "pill ok" }, "Installed") : h("button", { class: "btn small primary", onclick: (e) => { e.stopPropagation(); onInstall(c); } }, `Install${c.size ? ` (${c.size})` : ""}`))));
  function draw() {
    const tok = h("input", { type: "password", placeholder: E.hf ? "signed in - paste a new token to replace it" : "hf_…", style: { flex: 1 } });
    const all = E.tiers.flatMap((t) => t.rows);
    const d = all.find((x) => x.id === sel) || all.find((x) => x.in_use);
    fill(wrap,
      h("div", { class: "card" }, h("h3", {}, "💬 Captions - which engine writes them", h("span", { class: "grow" }), h("button", { class: "btn", onclick: () => { store.set("testsWhich", "asr"); go("tests"); } }, "▶ Try them on a clip")),
        choice(E.simple, (c) => eact("eng.simple", { key: c.key }), (c) => eact("eng.install", { id: c.key.split("|")[0] }))),
      h("div", { class: "card" }, h("h3", {}, "👥 Who's talking", h("span", { class: "grow" }), h("button", { class: "btn", onclick: () => { store.set("testsWhich", "spk"); go("tests"); } }, "Which works best? Test it")),
        choice(E.who, async (c) => { await eact("eng.who", { key: c.key }); if (!c.installed && c.key !== "none" && await ask("Install it?", `${c.name} isn't installed yet (${c.size}). Install it now?`, "Install")) eact("eng.install", { id: c.key }); }, (c) => eact("eng.install", { id: c.key })),
        h("div", { class: "hf" }, h("b", {}, "Hugging Face sign-in"), h("span", { class: "pill " + (E.hf ? "ok" : "") }, E.hf ? "signed in" : "not signed in - only needed for pyannote"),
          h("ol", {}, h("li", {}, "Make a free token (sign up first if you need to): pick 'Read', any name. ", h("a", { onclick: () => act("open.url", { url: "https://huggingface.co/settings/tokens" }) }, "Open Hugging Face")),
            h("li", {}, h("div", { class: "row", style: { margin: 0 } }, "Paste it:", tok, h("button", { class: "btn", onclick: () => eact("eng.hf_check", { token: tok.value }) }, "Check & save"))),
            h("li", {}, "Open pyannote's page and click 'Agree and access repository'. ", h("a", { onclick: () => act("open.url", { url: "https://huggingface.co/pyannote/speaker-diarization-community-1" }) }, "Open pyannote"))),
          E.hf_msg ? h("div", { class: E.hf_ok ? "ok" : E.hf_ok === false ? "bad" : "muted" }, E.hf_msg) : null)),
      h("div", { class: "card" }, h("h3", {}, "Options"),
        h("div", { class: "sgrid" },
          h("div", { class: "lbl" }, "Language"), h("select", { onchange: (e) => eact("eng.opt", { key: "language", value: e.target.value }) }, E.langs.map(([k, v]) => h("option", { value: k, selected: k === E.language }, v))),
          h("div", { class: "lbl" }, "People talking"), h("div", { class: "seg" }, [[0, "Work it out"], [1, "1"], [2, "2"], [3, "3"], [4, "4"], [5, "5"], [6, "6"]].map(([v, l]) => h("button", { class: E.num_speakers === v ? "on" : "", onclick: () => eact("eng.opt", { key: "num_speakers", value: v }) }, l))),
          h("div", { class: "lbl" }, "Names and game words"), (() => { const i = h("input", { type: "text", value: E.vocabulary, placeholder: "e.g. Clive, Valorant, Jett, clutch, ace - comma separated", style: { width: "100%" } }); i.onchange = () => eact("eng.opt", { key: "vocabulary", value: i.value }); return i; })(),
          h("div", { class: "lbl" }, "Run on"), h("div", { class: "seg" }, [["auto", "Graphics card if possible"], ["cuda", "Graphics card"], ["cpu", "Processor (slow)"]].map(([v, l]) => h("button", { class: E.device === v ? "on" : "", onclick: () => eact("eng.opt", { key: "device", value: v }) }, l)))),
        h("div", { class: "muted small" }, E.gpu == null ? h("a", { onclick: () => act("eng.gpu") }, "Check my graphics card") : E.gpu ? `GPU: ${E.gpu}` : "No NVIDIA GPU detected - engines will use the processor.")),
      E.key && !E.key.error ? h("div", { class: "card" }, h("h3", {}, "🟩 Green screen remover", h("span", { class: "muted small" }, "CorridorKey 2.0 - used in Editor → Layout")),
        h("div", { class: "row", style: { margin: 0 } }, h("div", { style: { flex: 1 } }, h("div", {}, "Cuts you out of a green-screen facecam and puts you on a new background."),
            h("div", { class: "muted small" }, `${E.key.size} · ${E.key.gpu}`)),
          E.key.installed ? [h("span", { class: "pill ok" }, "Installed"), h("button", { class: "ghost small", onclick: async () => { if (await ask("Remove CorridorKey?", "Deletes its download. Clips already done keep their result.", "Remove")) { await act("key.remove"); load(); } } }, "Remove")]
            : E.key.installing ? h("span", { class: "pill warn" }, "downloading…")
            : h("button", { class: "btn primary small", disabled: !E.key.gpu_ok, onclick: async () => { await act("key.install"); toast("Downloading - it shows in the activity bar"); } }, "⬇ Download"))) : null,
      h("div", { class: "card" }, h("h3", {}, "Extra steps"),
        E.steps.map((st) => h("div", { class: "sgrid", style: { margin: "4px 0" } }, h("div", { class: "lbl" }, st.label),
          h("div", { class: "row", style: { margin: 0 } }, h("select", { onchange: async (e) => { await eact("eng.step", { key: st.key, value: e.target.value }); } }, st.options.map(([k, v]) => h("option", { value: k, selected: k === st.value }, v))),
            st.state ? h("span", { class: "pill " + (st.state === "Installed" ? "ok" : "warn") }, st.state) : null,
            st.state === "Not installed" ? h("button", { class: "btn small", onclick: () => eact("eng.install", { id: st.value }) }, "Install") : null))),
        h("div", { class: "muted small" }, E.step_note)),
      h("div", { class: "card" }, h("h3", {}, "Every engine", h("span", { class: "grow" }), h("button", { class: "btn", onclick: () => eact("eng.install_all") }, "⬇ Install all…"), h("button", { class: "ghost", onclick: () => { showAll = !showAll; store.set("engAll", showAll); draw(); } }, showAll ? "Hide" : "Show")),
        showAll ? h("div", { class: "englist" }, h("div", {}, E.tiers.map((t) => [h("div", { class: "muted small", style: { margin: "8px 0 4px" } }, t.label),
          t.rows.map((r) => h("div", { class: "item" + (d && d.id === r.id ? " sel" : ""), onclick: () => { sel = r.id; draw(); } },
            h("div", { class: "t" }, (r.in_use ? "✓ " : "") + r.name), h("span", { class: "pill " + (r.status === "Installed" || r.status === "Ready" ? "ok" : "") }, r.status),
            h("div", { class: "m" }, (r.tested || "").split(":")[0]), h("div", { class: "m" }, [r.words, r.speakers ? "knows speakers" : ""].filter(Boolean).join(" · "))))])),
          d ? h("div", { class: "engdet" }, h("h3", {}, d.name), d.tested ? h("p", { class: "small" }, "Our test: " + d.tested) : null, h("p", { class: "small muted" }, d.notes),
            d.models.length ? h("div", { class: "row" }, "Model", h("select", { onchange: (e) => eact("eng.model", { id: d.id, model: e.target.value }) }, d.models.map(([k, v]) => h("option", { value: k, selected: k === d.model }, v)))) : null,
            h("div", { class: "muted small" }, [d.gpu && `GPU memory: ${d.gpu}`, d.size && `Download: ${d.size}`, d.needs_hf && "Needs your Hugging Face token", d.langs.length && "Languages: " + d.langs.join(", ")].filter(Boolean).join(" · ")),
            h("div", { class: "row" }, h("button", { class: "btn primary", disabled: d.in_use, onclick: async () => { await eact("eng.use", { id: d.id }); if (d.local && !d.installed && await ask("Install it?", `Install ${d.name} now? (${d.size})`, "Install")) eact("eng.install", { id: d.id }); } }, d.in_use ? "In use" : "Use this engine"),
              d.local ? h("button", { class: "btn", onclick: () => eact("eng.install", { id: d.id }) }, d.installed ? "Reinstall" : "Install") : null,
              d.local ? h("button", { class: "ghost", disabled: !d.installed, onclick: async () => { if (await ask("Remove it?", `Remove ${d.name}? Engines that share its files are removed too. Downloaded models are kept.`, "Remove")) eact("eng.remove", { id: d.id }); } }, "Remove") : null)) : null) : null),
      h("div", { class: "card" }, h("h3", {}, "Keys"), E.keys.map((k) => h("div", { class: "sgrid", style: { margin: "4px 0" } }, h("div", { class: "lbl" }, k.label),
        (() => { const i = h("input", { type: "password", placeholder: k.set ? "saved - type to replace" : "", style: { width: "100%" } }); i.onchange = () => eact("eng.key", { key: k.key, value: i.value }); return i; })())),
        h("div", { class: "muted small" }, E.keys[0].hint)),
      E.log.length ? h("div", { class: "card" }, h("h3", {}, "Install log"), h("pre", { class: "elog" }, E.log.join("\n"))) : null);
  }
  load();
  return onSnap(() => load(true));
};

// ---- Settings → Folders & tools
PAGES["settings.upkeep"] = (el) => {
  let U = null;
  const wrap = h("div", { class: "settings" }); el.append(wrap);
  async function load() { U = await get("/api/upkeep").catch(() => null); if (U) draw(); }
  const uact = async (a, args = {}) => { const r = await act(a, args); if (r && r.folders) { U = r; draw(); } };
  function draw() {
    fill(wrap,
      h("div", { class: "card" }, h("h3", {}, "📁 Folders"), h("div", { class: "fgrid" }, Object.entries(U.folders).map(([k, v]) => [h("span", { class: "lbl" }, k), h("span", { class: "path", title: v }, v), h("button", { class: "ghost small", onclick: () => uact("up.folder", { path: v }) }, "Open")])),
        h("div", { class: "row" }, h("button", { class: "btn", onclick: () => uact("up.output") }, "Change where reels are saved…"))),
      h("div", { class: "card" }, h("h3", {}, "🎞 FFmpeg", h("span", { class: "muted small" }, "makes every video and preview")),
        h("div", { class: "fgrid" },
          h("span", { class: "lbl" }, "Version"), h("span", {}, U.ff.version || "not found", U.ff.date ? h("span", { class: "muted small" }, `  (${U.ff.date})`) : null), h("span"),
          h("span", { class: "lbl" }, "From"), h("span", { class: "path", title: U.ffmpeg }, U.ff.source || U.ffmpeg || "-"), h("span"),
          h("span", { class: "lbl" }, "Graphics card"), h("span", {}, U.ff.nvenc ? "✓ NVIDIA encoding works (fast renders)" : "Not used - renders run on the processor"), h("span"),
          h("span", { class: "lbl" }, "HEVC clips"), h("span", {}, U.ff.hevc ? "✓ can read them" : "can't read them - update FFmpeg"), h("span")),
        h("div", { class: "row" }, h("button", { class: "btn", onclick: () => uact("up.ffmpeg") }, U.ffmpeg ? "⬇ Update FFmpeg" : "⬇ Download FFmpeg"),
          h("span", { class: "muted small" }, "Gets the latest full build (gyan.dev, about 90 MB). Chimpanzee uses its own copy, so other programs aren't affected."))),
      h("div", { class: "card" }, h("h3", {}, "📦 Backup", h("span", { class: "muted small" }, "import and export")),
        h("div", { class: "muted small" }, "One file with every setting, look, caption style, account name and Chat TTS voice - for a second PC, reinstalling, or sharing your setup. Keys, tokens and sign-ins are never included, so it's safe to share."),
        h("div", { class: "row" }, h("button", { class: "btn", onclick: async () => { const r = await act("app.backup"); if (r && r.path) toast(`Exported ${r.n} files`); } }, "⬆ Export…"),
          h("button", { class: "btn", onclick: async () => { if (await ask("Import settings?", "Your settings, looks, accounts list and Chat TTS voices are replaced by the ones in the file. Your own keys and sign-ins stay.\n\nChimpanzee restarts afterwards.", "Pick the file…")) act("app.restore"); } }, "⬇ Import…"))),
      h("div", { class: "card" }, h("h3", {}, "Imported clips"), h("div", { class: "muted small" }, `Chimpanzee remembers ${U.imported} clip(s) it has imported so it never imports them twice.`),
        h("div", { class: "row" }, h("button", { class: "btn", disabled: !U.imported, onclick: async () => { if (await ask("Forget them all?", "The next import could bring the same clips in again.", "Forget")) uact("up.forget"); } }, "Forget which clips were imported…"))),
      h("div", { class: "card" }, h("h3", {}, "Help"), h("div", { class: "row" }, h("button", { class: "btn", onclick: () => startTour() }, "Take the tour"), updBtn(), h("button", { class: "ghost", onclick: () => act("app.github") }, "Chimpanzee on GitHub"))));
  }
  load();
};

// "Check for updates now": checks in place with a little spinner and a line of text
function updBtn() {
  const note = h("span", { class: "muted small" });
  const b = h("button", { class: "btn", onclick: async () => {
    b.disabled = true; fill(note, h("span", { class: "spinner" }), " Checking…");
    const r = await act("app.check_update", { quiet: true }).catch(() => null);
    b.disabled = false;
    fill(note, !r ? "Couldn't check - try again in a moment." : r.version ? h("a", { onclick: () => $("#updateNote").click() }, `Chimpanzee ${r.version} is out - update…`) : `✓ You have the latest (${r.current}).`);
    drawGhDot(r);
  } }, "Check for updates now");
  return h("span", { style: { display: "inline-flex", alignItems: "center", gap: "8px" } }, b, note);
}
function drawGhDot(r) {
  const gh = $("#ghLink"); if (!gh) return;
  gh.classList.toggle("dot-ok", !!r && !r.version); gh.classList.toggle("dot-new", !!r && !!r.version);
  gh.title = !r ? "Chimpanzee on GitHub" : r.version ? `Chimpanzee ${r.version} is out (you have ${r.current})` : `Up to date (${r.current}) - Chimpanzee on GitHub`;
}

// ------------------------------------------------------------------------------------------- first start + tour
// The first start (welcome, Twitch channel, tools) and a short tour with pictures. The engine keeps
// settings.onboarding; anyone below the current steps (new or old users) gets them once (web/onboard_web.py).
const TOUR = [
  { img: "home", title: "Get the best clips", text: "Type a channel or paste a link, then Get the best 10 - captions and reels are made by themselves. Then Review them.", go: ["clips", "home"], spot: ".getcard .getrow" },
  { img: "review", title: "Keep or skip", text: "Watch each new clip: keep it or skip it, give it a look with [ and ], and swap the face and game boxes if they're the wrong way round. Then post the kept ones.", go: ["clips", "review"], spot: ".rinfo" },
  { img: "upload", title: "Accounts post by themselves", text: "Add YouTube, TikTok, Instagram or Facebook once. New reels go up on their own, each account in its own look.", go: ["clips", "upload"], spot: ".upload > .card" },
  { img: "look", title: "Pick your style", text: "A look is a caption style, a layout and a few extras. Make your own, or start from one of ours.", go: ["clips", "look"], spot: ".look .card.opts" },
  { img: "editor", title: "The Editor, for the fiddly bits", text: "Trim, drag the yellow, blue and green boxes onto the face, game and chat, and fix captions. The reel preview beside it follows along.", go: ["clips", "edit"], spot: ".esrc .srcbox" },
  { img: "tts", title: "Voices for your viewers", text: "Connect to your channel and chat is read aloud. Viewers pick their own voice by typing !voice 3.", go: ["tts"], spot: ".ttop" },
  { img: "keys", title: "Keys and help", text: "Press ? in the Editor for every key and mouse move. You can replay this tour from Settings → General.", go: ["clips", "edit"], spot: ".keysbtn" },
];
const guideImg = (name) => "/ui/guide/" + name + ".webp";

/** the shell both use: a card in the middle with progress dots; keys are the caller's */
function onbShell(cls) {
  const back = h("div", { class: "onb-back" });
  const box = h("div", { class: "onb card " + cls, role: "dialog", "aria-modal": "true" });
  back.append(box); document.body.append(back);
  return { back, box, close: () => back.remove() };
}
const onbDots = (n, at, jump) => h("div", { class: "onb-dots" }, Array.from({ length: n }, (_, i) =>
  h("button", { class: "onb-dot" + (i === at ? " on" : i < at ? " done" : ""), title: `${i + 1} of ${n}`, "aria-label": `Step ${i + 1} of ${n}`, onclick: jump ? () => jump(i) : null })));

let onbOpen = false;
async function firstStart(opts = {}) {
  if (onbOpen) return;
  const I = await act("onboard.state").catch(() => null);
  if (!I || (!I.need && !opts.again)) return;
  onbOpen = true;
  const old = !!(I.channel || (S.snap && S.snap.projects.length));
  const sh = onbShell("onb-setup");
  let step = 0, T = I, busyMsg = "";
  const chan = h("input", { type: "text", class: "onb-input", value: I.channel || "", placeholder: "e.g. shroud", spellcheck: "false", autocomplete: "off" });
  chan.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); next(); } });
  const err = h("div", { class: "onb-err" });
  const unsnap = onSnap(() => step === 2 && drawTools());
  const toolsBox = h("div", { class: "onb-tools" });
  function drawTools() {
    const jobs = (S.snap && S.snap.jobs) || [];
    fill(toolsBox, T.tools.map((t) => {
      const j = jobs.find((x) => x.title === t.job);
      if (t.busy && !j) { t.busy = false; refresh(); }                       // finished (or stopped): ask again
      const st = t.ready ? h("span", { class: "onb-ok" }, "✓ Ready")
        : j ? h("span", { class: "onb-prog" }, h("span", { class: "bar" + (j.progress > 0.001 ? "" : " spin") }, h("div", { style: { width: Math.round(j.progress * 100) + "%" } })),
          h("span", { class: "muted small" }, j.progress > 0.001 ? Math.round(j.progress * 100) + "%" : j.status === "running" ? "working…" : "waiting"))
        : h("span", { class: "muted small" }, t.size);
      return h("div", { class: "onb-tool" + (t.ready ? " ready" : "") }, h("div", {}, h("b", {}, t.name), h("div", { class: "muted small" }, t.what)), st);
    }));
  }
  async function refresh() { const r = await act("onboard.state").catch(() => null); if (r) { T = r; if (step === 2) draw(); } }
  const needs = () => T.tools.filter((t) => !t.ready);
  function draw() {
    const body = [];
    if (step === 0) body.push(h("img", { class: "onb-logo", src: "/ui/logo.png", alt: "" }),
      h("h2", {}, old ? "Welcome back to Chimpanzee" : "Welcome to Chimpanzee"),
      h("p", { class: "onb-lead" }, "It reads your Twitch chat aloud, and turns clips into captioned vertical reels that post themselves."),
      old ? h("p", { class: "muted small" }, "Getting started is quicker now: two checks and a short tour. Your clips, looks, voices and accounts stay as they are.") : h("p", { class: "muted small" }, "Two quick steps and a short tour. Everything can be skipped."));
    else if (step === 1) body.push(h("h2", {}, "Your Twitch channel"),
      h("p", { class: "onb-lead" }, "Chat TTS reads its chat, and Clips gets clips from it."),
      h("div", { class: "onb-field" }, h("span", { class: "onb-pre" }, "twitch.tv/"), chan), err,
      h("p", { class: "muted small" }, "Optional - leave it empty and add it later on Chat TTS or Clips → Home."));
    else {
      const left = needs();
      body.push(h("h2", {}, "Tools"),
        h("p", { class: "onb-lead" }, left.length ? "Making reels needs these. They download once." : "Everything's already here."), toolsBox,
        left.length && left.every((t) => t.busy) ? h("p", { class: "muted small" }, "They keep downloading in the background - carry on, the bar at the top shows how it's going.")
          : left.length ? h("p", { class: "muted small" }, "Chat TTS works without them. You can get them later in Settings too.") : null,
        busyMsg ? h("p", { class: "onb-err" }, busyMsg) : null);
      drawTools();
    }
    const left = step === 2 ? needs() : [];
    const get = left.some((t) => !t.busy);
    fill(sh.box, onbDots(3, step, (i) => { step = i; draw(); }), h("div", { class: "onb-body" + (step === 0 ? " center" : "") }, body),
      h("div", { class: "onb-foot" },
        step === 0 ? h("button", { class: "ghost", onclick: skip, title: "Skip the setup and the tour (Esc)" }, "Skip setup")
          : step === 1 ? h("button", { class: "ghost", onclick: () => { err.textContent = ""; step++; draw(); }, title: "Leave the channel for now" }, "Skip") : null,
        h("span", { class: "grow" }),
        step ? h("button", { class: "btn", onclick: () => { step--; draw(); } }, "Back") : null,
        get ? h("button", { class: "btn primary", onclick: getTools }, "Get them") : null,
        h("button", { class: get ? "btn" : "btn primary", onclick: next }, step === 0 ? "Let's go" : step === 2 ? (get ? "Later" : "Next") : "Next")));
    const f = step === 1 ? chan : sh.box.querySelector(".onb-foot .primary");
    if (f) f.focus();
  }
  async function getTools() {
    const r = await act("onboard.tools").catch(() => null);
    if (r) { T = r; busyMsg = ""; draw(); }
  }
  async function next() {
    if (step === 1) {
      err.textContent = "";
      const v = chan.value.trim();
      if (v) {                         // same rule as the engine's (onboard_web): a name, @name or a twitch.tv link
        const m = v.match(/twitch\.tv\/([A-Za-z0-9_]+)/), name = (m ? m[1] : v.replace(/\/+$/, "").replace(/^[@#]/, "")).toLowerCase();
        if (!/^[a-z0-9_]{3,25}$/.test(name)) { err.textContent = "That doesn't look like a Twitch channel name - check the spelling, or leave it empty."; chan.focus(); return; }
        const r = await act("onboard.channel", { channel: name }).catch(() => null);
        if (!r) { chan.focus(); return; }
        T = r; chan.value = name;
      }
    }
    if (step < 2) { step++; draw(); return; }
    finish(true);
  }
  function skip() { finish(false); }
  async function finish(tour) {
    document.removeEventListener("keydown", keys, true); unsnap(); sh.close(); onbOpen = false;
    await act("onboard.done").catch(() => null);
    if (tour) { go("clips", "home"); setTimeout(() => startTour(), 250); }
    else toast("The tour is in Settings → General whenever you want it.", 4500);
  }
  const keys = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); skip(); }
    else if (e.target !== chan && e.key === "ArrowRight") { e.preventDefault(); next(); }
    else if (e.target !== chan && e.key === "ArrowLeft" && step) { e.preventDefault(); step--; draw(); }
  };
  document.addEventListener("keydown", keys, true);
  draw();
}

let tourOpen = false;
function startTour(at = 0) {
  if (tourOpen) return;
  tourOpen = true;
  const sh = onbShell("onb-tour");
  let i = at, spot = null;
  function draw() {
    const c = TOUR[i], last = i === TOUR.length - 1;
    fill(sh.box, h("div", { class: "onb-pic" }, h("img", { src: guideImg(c.img), alt: c.title, draggable: "false" })),
      h("div", { class: "onb-body" }, h("h2", {}, c.title), h("p", { class: "onb-lead" }, c.text)),
      onbDots(TOUR.length, i, (k) => { i = k; draw(); }),
      h("div", { class: "onb-foot" },
        h("button", { class: "ghost", onclick: close, title: "Close the tour (Esc)" }, "Skip tour"),
        h("span", { class: "grow" }),
        i ? h("button", { class: "btn", onclick: () => move(-1) }, "Back") : null,
        h("button", { class: "btn", onclick: showMe, title: "Go there and point it out" }, "Show me"),
        h("button", { class: "btn primary", onclick: () => (last ? close() : move(1)) }, last ? "Done" : "Next")));
    sh.box.querySelector(".onb-foot .primary").focus();
    const n = TOUR[i + 1]; if (n) new Image().src = guideImg(n.img);          // the next picture, ready before it's needed
  }
  function move(d) { const k = i + d; if (k < 0 || k >= TOUR.length) return; i = k; if (spot) unspot(); draw(); }
  function close() { if (spot) unspot(); document.removeEventListener("keydown", keys, true); sh.close(); tourOpen = false; }
  function unspot() { spot.stop(); spot = null; sh.back.classList.remove("hidden"); }
  async function showMe() {
    const c = TOUR[i];
    go(...c.go);
    sh.back.classList.add("hidden");
    spot = spotlight(c, i, { back: () => { unspot(); draw(); }, next: () => (i === TOUR.length - 1 ? close() : move(1)), close });
  }
  const keys = (e) => {
    if (spot && e.key !== "Escape") return;            // pointing at the page: its own keys work as normal
    if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); if (spot) { unspot(); draw(); } else close(); }
    else if (e.key === "ArrowRight") { e.preventDefault(); e.stopImmediatePropagation(); if (i === TOUR.length - 1) { if (!spot) close(); } else move(1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); e.stopImmediatePropagation(); move(-1); }
  };
  document.addEventListener("keydown", keys, true);
  draw();
}

/** a ring round the real control (the page stays usable) and a small note beside it */
function spotlight(c, i, on) {
  const ring = h("div", { class: "tour-ring" });
  const note = h("div", { class: "tour-note card" }, h("div", { class: "row tour-nhead" }, h("b", {}, c.title), h("span", { class: "grow" }), h("span", { class: "muted small" }, `${i + 1} / ${TOUR.length}`)),
    h("div", { class: "small" }, c.text),
    h("div", { class: "row" }, h("button", { class: "ghost small", onclick: () => on.close() }, "End tour"), h("span", { class: "grow" }),
      h("button", { class: "btn small", onclick: () => on.back() }, "Back to the tour"),
      h("button", { class: "btn small primary", onclick: () => on.next() }, i === TOUR.length - 1 ? "Done" : "Next")));
  document.body.append(ring, note);
  let raf = 0, t0 = performance.now(), el = null, scrolled = false;
  const fallback = () => document.querySelector(`#subTabs [data-k="${c.go.join(".")}"]`) || [...document.querySelectorAll("#mainTabs .tab")].find((b) => b.classList.contains("on"));
  function place() {
    if (!el || !el.isConnected) { el = document.querySelector(c.spot); if (!el && performance.now() - t0 > 1500) el = fallback(); }
    if (el && el.isConnected) {
      if (!scrolled) { el.scrollIntoView({ block: "nearest" }); scrolled = true; }
      const r = el.getBoundingClientRect(), p = 6, W = innerWidth, H = innerHeight;
      const x = Math.max(4, r.left - p), y = Math.max(4, r.top - p), w = Math.min(W - 8, r.right + p) - x, hh = Math.min(H - 8, r.bottom + p) - y;
      Object.assign(ring.style, { left: x + "px", top: y + "px", width: w + "px", height: hh + "px", opacity: 1 });
      const nw = note.offsetWidth, nh = note.offsetHeight;
      let ny = y + hh + 12 + nh < H ? y + hh + 12 : y - nh - 12 > 0 ? y - nh - 12 : H - nh - 16;
      let nx = Math.min(Math.max(12, x), W - nw - 12);
      if (ny < y + hh && ny + nh > y && nx < x + w && nx + nw > x) { nx = W - nw - 16; ny = H - nh - 40; }   // tall target: a corner
      Object.assign(note.style, { left: nx + "px", top: ny + "px", opacity: 1 });
    }
    raf = requestAnimationFrame(place);
  }
  place();
  return { stop: () => { cancelAnimationFrame(raf); ring.remove(); note.remove(); } };
}

// ------------------------------------------------------------------------------------------- start
$("#ghLink").onclick = () => act("app.github");
$("#updateNote").onclick = async () => {
  const I = await act("app.update_info"); if (!I || !I.version) return;
  const m = modal(`Chimpanzee ${I.version} is out`);
  const off = h("input", { type: "checkbox" });
  fill(m.body, h("div", { class: "muted small" }, "Your settings, looks, accounts and voices are kept."),
    I.notes ? h("pre", { class: "notes" }, I.notes) : null,
    h("label", { class: "toggle", style: { marginTop: "10px" } }, off, h("span", { class: "sw" }), "Don't check for updates any more"),
    I.installed ? null : h("div", { class: "warn small", style: { marginTop: "6px" } }, "This copy wasn't installed with the installer, so Update now opens the download page."));
  fill(m.foot, h("button", { class: "ghost", onclick: async () => { await act("app.update_skip", { off: off.checked }); m.close(); } }, "Skip this version"),
    h("button", { class: "btn", onclick: async () => { if (off.checked) await act("app.update_skip", { off: true }); m.close(); } }, "Not now"),
    h("button", { class: "btn primary", onclick: async () => { if (off.checked) await act("app.update_skip", { off: true }); m.close(); act("app.update_now"); toast("Updating - Chimpanzee restarts by itself"); } }, "Update now"));
};
document.addEventListener("contextmenu", (e) => { if (!e.target.closest("input,textarea")) e.preventDefault(); });
drawTabs();
render();
poll();
setTimeout(() => firstStart(), 700);            // the first-start steps + tour, once (see firstStart)
