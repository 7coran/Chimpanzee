// Reel Studio's new window. Data and actions come from the engine (Python) through /api; nothing here edits files.
import { Player, fmt, store } from "./player.js";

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
  for (const k of kids.flat()) if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(k));
  return e;
};
const fill = (el, ...kids) => el.replaceChildren(...kids.flat().filter((k) => k != null && k !== false));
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
async function act(action, args = {}) {
  try {
    const r = await fetch(withT("/api/do"), { method: "POST", headers: { "Content-Type": "application/json", "X-Token": TOKEN }, body: JSON.stringify({ action, args }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || r.statusText);
    return j.result;
  } catch (e) { toast(String(e.message || e)); throw e; }
}
const media = (p) => p ? withT("/media?p=" + encodeURIComponent(p)) : "";

function toast(text, ms = 3200) {
  const t = $("#toast"); t.textContent = text; t.classList.remove("hidden");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), ms);
}

/** a small question box (instead of the browser's own) */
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
const S = { snap: null, v: -1, page: store.get("page", "clips"), sub: store.get("sub", "home"), ssub: "general", sel: new Set(), last: null, playing: null };

const SKIN = { light: "native", dark: "native", classic: "w98", classic_dark: "w98" };
function applyTheme(pal, name) {
  if (!pal) return;
  document.documentElement.dataset.skin = SKIN[name] || "modern";
  document.documentElement.dataset.theme = name || "";
  const r = document.documentElement.style;
  for (const k of ["bg", "fg", "field", "muted", "select", "selectfg", "border", "accent", "ok", "warn", "bad", "trough", "canvas"])
    if (pal[k]) r.setProperty("--" + k, pal[k]);
  const font = Array.isArray(pal.font) ? pal.font : null;
  if (font) r.setProperty("--font", font.map((f) => `"${f}"`).join(", ") + ", system-ui, sans-serif"); else r.removeProperty("--font");
  if (pal.size) r.setProperty("--size", Math.round(pal.size * 1.4) + "px"); else r.removeProperty("--size");
  document.documentElement.dataset.dark = pal.dark === true || /^#[0-3]/.test(pal.bg || "") ? "1" : "0";
}

// ------------------------------------------------------------------------------------------- tabs
const MAIN = [["tts", "Chat TTS"], ["clips", "Clips"], ["settings", "Settings"]];
const SUBS = { clips: [["look", "Look"], ["home", "Home"], ["edit", "Edit"], ["upload", "Upload"]], settings: [["general", "General"], ["engines", "Speech engines"]] };

function drawTabs() {
  const m = $("#mainTabs"); fill(m);
  for (const [k, label] of MAIN) m.append(h("button", { class: "tab" + (S.page === k ? " on" : ""), onclick: () => go(k) }, label));
  const s = $("#subTabs"); fill(s);
  const subs = SUBS[S.page];
  s.classList.toggle("hidden", !subs);
  if (subs) {
    const cur = S.page === "clips" ? S.sub : S.ssub;
    for (const [k, label] of subs) s.append(h("button", { class: "tab" + (cur === k ? " on" : ""), onclick: () => go(S.page, k) }, label));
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
  const fn = PAGES[key] || classicPage(key);
  pageCleanup = fn(el) || null;
}

function classicPage(key) {
  const info = {
    "settings.engines": ["Speech engines", "Pick and install the engines that write captions and work out who's talking.", "engines"],
  }[key] || [key, "", key];
  return (el) => {
    el.append(h("div", { class: "classic card" },
      h("h2", {}, info[0]), h("p", { class: "muted" }, info[1]),
      h("p", {}, "This part hasn't moved to the new window yet. It opens in the classic window, which works exactly as before."),
      h("div", { class: "row", style: { justifyContent: "center" } },
        h("button", { class: "btn primary", onclick: () => act("classic", { tab: info[2] }) }, `Open ${info[0]}`),
        key === "settings.engines" ? [h("button", { class: "btn", onclick: () => act("app.speech_test") }, "Test the speech engines…"),
          h("button", { class: "btn", onclick: () => act("app.install_engines") }, "Install them all…")] : null)));
  };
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
      const u = $("#updateNote");
      u.classList.toggle("hidden", !snap.update);
      u.textContent = snap.update ? `Update ${snap.update}` : "";
      $("#statusText").textContent = `Reel Studio ${snap.version} · ${snap.projects.length} clip${snap.projects.length === 1 ? "" : "s"}`;
      for (const f of listeners) f(snap);
    } catch (e) {
      $("#statusText").textContent = "Lost touch with Reel Studio - retrying…";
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

function playClip(player, p, opts = {}) {
  S.playing = p.id;
  const sub = [p.by && `clipped by ${p.by}`, p.views && `${p.views} views`, p.game, p.dur && fmt(p.dur)].filter(Boolean).join(" · ");
  const m = reelMap(p);
  if (p.reel && !opts.live) {
    player.load({ src: media(p.reel) + "&v=" + (p.added || 0), alt: withT("/proxy.mp4?pid=" + p.id), title: p.title, sub: "Reel · " + sub, ...m });
  } else if (opts.live) {
    player.load({ src: withT(`/live.mp4?pid=${p.id}&r=${Date.now()}`), alt: withT("/proxy.mp4?pid=" + p.id), live: true, title: p.title, sub: "Preview (not saved) · " + sub, ...m });
  } else {
    player.load({ src: "", alt: withT("/proxy.mp4?pid=" + p.id), title: p.title, sub: "Original - the reel isn't made yet · " + sub });
  }
}

const PAGES = {};

PAGES.home = (el) => {
  const wrap = h("div", { class: "home" });
  const left = h("div", { class: "left" });
  const right = h("div", { class: "right" });
  wrap.append(left, right); el.append(wrap);

  // ---- paste a link
  const link = h("input", { type: "text", placeholder: "Paste a clip, stream (VOD) or channel link", style: { flex: 1 } });
  const goLink = () => { if (link.value.trim()) { act("home.link", { link: link.value.trim() }); link.value = ""; toast("Getting it - it appears in My clips"); } };
  link.addEventListener("keydown", (e) => e.key === "Enter" && goLink());
  left.append(h("div", { class: "card" }, h("h3", {}, "Paste a link"),
    h("div", { class: "row" }, link, h("button", { class: "btn primary", onclick: goLink }, "Get it"))));

  // ---- get clips
  const gc = h("div", { class: "card" });
  left.append(gc);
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
    const ch = h("input", { type: "text", value: HS.channel, placeholder: "channel name", style: { flex: 1 } });
    ch.onchange = () => set({ channel: ch.value });
    const vods = HS.source !== "twitch";
    fill(gc, 
      h("h3", {}, "Get clips", h("span", { class: "grow" }), HS.running ? h("span", { class: "muted small" }, HS.status) : null),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "Twitch channel"), ch),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "From the"),
        h("select", { onchange: (e) => set({ range: e.target.value }) }, HS.ranges.map((r) => h("option", { selected: r === HS.range }, r)))),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "Clips from"),
        seg([["twitch", "Clips people made", "The channel's Twitch clips, most viewed first."],
          ["vods", "Best of full streams", "Listens to each stream and its chat to find the best moments, then downloads just those bits."],
          ["both", "Both", "Clips people made, plus the best moments nobody clipped."]], HS.source, (v) => set({ source: v }))),
      h("div", { class: "row" }, h("label", { class: "lbl" }, ""), toggle("Pick the best ones for me", HS.best, (v) => set({ best: v }))),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "Up to"), num(HS.limit, (v) => set({ limit: v })), "new clips each time"),
      !vods ? h("div", { class: "row" }, h("label", { class: "lbl" }, "At least"), num(HS.min_views, (v) => set({ min_views: v }), 5), "views")
        : h("div", { class: "row" }, h("label", { class: "lbl" }, "Best"), num(HS.top, (v) => set({ top: v }), 3), "moments per stream"),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "My Twitch name"),
        (() => { const i = h("input", { type: "text", value: HS.me, style: { width: "11em" } }); i.onchange = () => set({ me: i.value }); return i; })(),
        toggle("Only clips I made", HS.only_me, (v) => set({ only_me: v }))),
      h("div", { class: "row", style: { marginTop: "12px" } },
        HS.running ? h("button", { class: "btn", onclick: () => act("home.stop") }, "■ Stop")
          : h("button", { class: "btn primary", onclick: () => act("home.get") }, HS.best ? "⬇ Get the best" : "⬇ Get all new"),
        toggle("and post them", HS.and_post, (v) => set({ and_post: v }), "Post each new reel to the accounts ticked under Upload"),
        h("span", { class: "grow", style: { flex: 1 } }),
        h("button", { class: "ghost", onclick: () => act("home.look") }, "Look for clips…")),
      h("div", { class: "row" }, h("button", { class: "ghost", onclick: () => act("home.stream_clips") }, "Clips from my stream…")),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "Check by itself"),
        h("select", { onchange: (e) => set({ auto: e.target.value }) }, HS.autos.map((a) => h("option", { selected: a === HS.auto }, a)))),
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
    let n = store.get("findN", 5);
    const nIn = h("input", { type: "text", value: n, style: { width: "3em", textAlign: "center" }, onchange: (e) => store.set("findN", parseInt(e.target.value) || 5) });
    const need = async (what) => { if (!pick) { toast("Pick a stream first"); return false; } return listenOk(pick, what); };
    fill(streams, 
      h("h3", {}, "Whole streams", h("span", { class: "grow" }), h("button", { class: "ghost small", title: "Look again", onclick: loadStreams }, "↻")),
      list,
      h("div", { class: "row", style: { marginTop: "10px" } },
        h("button", { class: "btn", onclick: async () => (await need("Reviewing it")) && act("streams.review", { vod: pick, tab: "best" }) }, "Review it"),
        h("button", { class: "btn", onclick: async () => (await need("Finding laughs and TTS")) && act("streams.review", { vod: pick, tab: "tts" }) }, "😂 Laughs & TTS"),
        h("span", { style: { flex: 1 } }),
        h("button", { class: "btn primary", onclick: async () => { if (await need("Finding the best moments")) { await act("streams.find", { vod: pick, n: parseInt(nIn.value) || 5 }); toast("Finding the best moments - they appear in My clips"); } } }, "Find the best"), nIn));
  }

  // ---- my clips + player
  const clipsCard = h("div", { class: "card clips-card" });
  const playerCard = h("div", { class: "card", style: { minHeight: 0, display: "flex", flexDirection: "column" } });
  right.append(clipsCard, playerCard);
  const player = new Player(playerCard, { emptyText: "Pick a clip in My clips to watch it here", onEmptyClick: () => toast("Pick a clip in My clips first") });
  const tbody = h("tbody");
  const filter = h("input", { type: "search", placeholder: "Search", style: { width: "12em" } });
  filter.oninput = () => drawRows(S.snap);
  const actions = h("div", { class: "row", style: { marginBottom: 0 } });
  clipsCard.append(h("h3", {}, "My clips", h("span", { class: "grow" }), filter),
    h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Clip"), h("th", {}, "Clipped by"), h("th", {}, "Length"), h("th", {}, "State"))), tbody)),
    actions);
  const closed = new Set(store.get("closedGroups", []));
  let rowsCache = [];
  function drawRows(snap) {
    if (!snap) return;
    const q = filter.value.trim().toLowerCase();
    const rows = snap.projects.filter((p) => !q || (p.title + " " + p.by + " " + p.game).toLowerCase().includes(q));
    rowsCache = rows;
    fill(tbody);
    let group = null;
    if (!rows.length) tbody.append(h("tr", {}, h("td", { colspan: 4, class: "muted" }, q ? "Nothing matches." : "No clips yet - paste a link or press Get.")));
    for (const p of rows) {
      if (p.group !== group) {
        group = p.group;
        const g = group;
        tbody.append(h("tr", { class: "group", onclick: () => { closed.has(g) ? closed.delete(g) : closed.add(g); store.set("closedGroups", [...closed]); drawRows(S.snap); } },
          h("td", { colspan: 4 }, (closed.has(g) ? "▸ " : "▾ ") + (g || "Clips"))));
      }
      if (closed.has(p.group)) continue;
      const tr = h("tr", { class: "clip" + (S.sel.has(p.id) ? " sel" : ""), "data-id": p.id },
        h("td", { title: p.title }, p.title), h("td", {}, p.by || ""), h("td", {}, p.dur ? fmt(p.dur).replace(/\.\d$/, "") : ""),
        h("td", { class: p.tag || "", title: p.posted || "" }, p.state + (p.posted ? "  " + p.posted : "")));
      tr.addEventListener("click", (e) => pickRow(p, e));
      tr.addEventListener("dblclick", () => { store.set("editPid", p.id); go("clips", "edit"); });
      tbody.append(tr);
    }
    drawActions();
  }
  function pickRow(p, e) {
    if (e.ctrlKey || e.metaKey) { S.sel.has(p.id) ? S.sel.delete(p.id) : S.sel.add(p.id); }
    else if (e.shiftKey && S.last) {
      const ids = rowsCache.map((x) => x.id), a = ids.indexOf(S.last), b = ids.indexOf(p.id);
      for (const id of ids.slice(Math.min(a, b), Math.max(a, b) + 1)) S.sel.add(id);
    } else { S.sel = new Set([p.id]); if (S.playing !== p.id) playClip(player, p); }
    S.last = p.id;
    for (const tr of tbody.querySelectorAll("tr.clip")) tr.classList.toggle("sel", S.sel.has(tr.dataset.id));
    drawActions();
  }
  const selected = () => (S.snap ? S.snap.projects.filter((p) => S.sel.has(p.id)) : []);
  async function remove() {
    const ps = selected(); if (!ps.length) return;
    if (!(await ask("Remove from My clips?", ps.length === 1 ? `"${ps[0].title}" is taken off the list. Its files stay in your folder.` : `${ps.length} clips are taken off the list. Their files stay in your folder.`, "Remove"))) return;
    if (ps.some((p) => p.id === S.playing)) player.clear();
    await act("clip.remove", { pids: ps.map((p) => p.id) });
    S.sel.clear();
  }
  function drawActions() {
    const ps = selected(), p = ps.length === 1 ? ps[0] : null;
    const b = (label, fn, tip, cls = "btn") => h("button", { class: cls, title: tip || "", disabled: !p, onclick: fn }, label);
    fill(actions, 
      b(p && p.reel ? "🎬 Make again" : "🎬 Make the reel", () => act("clip.render", { pid: p.id }), "Make (or remake) the reel with its look", "btn primary"),
      b("👁 Preview", () => playClip(player, p, { live: true }), "Watch the reel straight away without saving it (lower quality)"),
      b("✏ Edit", () => { store.set("editPid", p.id); act("clip.edit", { pid: p.id }); go("clips", "edit"); }, "Trim it, move the crop boxes, fix the captions"),
      b("📤 Post…", () => act("clip.post", { pid: p.id })),
      b("⇆ Compare", () => act("clip.compare", { pid: p.id, mode: "looks" }), "See it in every look side by side"),
      b("📁", () => act("clip.folder", { pid: p.id }), "Show in folder", "ghost"),
      h("span", { style: { flex: 1 } }),
      h("span", { class: "muted small" }, ps.length > 1 ? `${ps.length} picked` : ""),
      h("button", { class: "ghost", disabled: !ps.length, title: "Remove from My clips (Delete)", onclick: remove }, "🗑 Remove"));
  }
  const off = onSnap((snap) => {
    drawRows(snap);
    // reel just finished for the clip being watched: switch to it
    const cur = snap.projects.find((p) => p.id === S.playing);
    if (cur && cur.reel && player.item && !player.item.src && cur.reel !== S.lastReel) { S.lastReel = cur.reel; playClip(player, cur); }
    if (cur) S.lastReel = cur.reel;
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
const FACE_C = "#FFD400", GAME_C = "#00C8FF", COVER_C = "#FF4040";
const SHORT_LAYOUT = { split_top: "Face on top", split_bottom: "Game on top", face_bubble: "Face bubble", cam_only: "Facecam only", gameplay_only: "Gameplay only" };
PAGES.edit = (el) => {
  let E = null, t = 0, peaks = [], playing = false, hover = false, dragBox = null, dirtyFocus = false;
  let tab = store.get("editTab", "layout");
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
  frame.append(video, svg); box.append(frame, prep);
  video.addEventListener("loadeddata", () => prep.classList.add("hidden"));
  video.addEventListener("error", () => { prep.textContent = "Couldn't load the clip."; });
  const tl = h("canvas", { class: "timeline", height: 84 });
  const transport = h("div", { class: "row transport" });
  const keysHelp = "Keys: Space play · ←/→ one frame (Shift = 1 s) · I / O set start / end · Ctrl+Z / Ctrl+Y undo / redo.\nDrag the yellow handles on the timeline to trim; double-click a word to fix it; double-click a window in the clip to put it in the bottom pane.";
  fill(srcCard, h("h3", {}, "Source clip", h("span", { class: "muted small" }, "drag the yellow box onto the face, the blue box over the gameplay"), h("span", { class: "grow" }), h("span", { class: "pill", title: keysHelp }, "⌨ keys")), box, tl, transport);
  new ResizeObserver(() => fit()).observe(box);
  function fit() {
    if (!E) return;
    const W = box.clientWidth, H = box.clientHeight, k = Math.min(W / E.w, H / E.h);
    frame.style.width = Math.floor(E.w * k) + "px"; frame.style.height = Math.floor(E.h * k) + "px";
    drawTimeline(); drawBoxes();
  }

  // ---- reel preview: a still at the playhead, or the reel playing
  const still = h("img", { class: "still", alt: "" });
  const pbox = h("div", { class: "pbox" }, still);
  const pnote = h("div", { class: "muted small", style: { textAlign: "center" } }, "");
  const player = new Player(h("div"), { emptyText: "" });
  let reelPlaying = false;
  const playReel = h("button", { class: "btn primary", onclick: () => toggleReel() }, "▶ Play reel");
  fill(prevCard, h("h3", {}, "Reel preview", h("span", { class: "grow" }), playReel), pbox, pnote);
  function toggleReel() {
    if (!E) return;
    reelPlaying = !reelPlaying;
    playReel.textContent = reelPlaying ? "■ Back to picture" : "▶ Play reel";
    if (reelPlaying) {
      video.pause();
      fill(pbox, player.root);
      player.load({ src: withT(`/live.mp4?pid=${E.id}&r=${Date.now()}`), live: true, title: "", sub: "" }, true);
      pnote.textContent = "The whole reel with sound - captions, cuts and all (not saved).";
    } else { player.clear(); fill(pbox, still); stillNow(); }
  }
  let stillT = 0, stillN = 0;
  function stillNow() {
    if (!E || reelPlaying) return;
    clearTimeout(stillT);
    stillT = setTimeout(() => {
      const n = ++stillN;
      pnote.textContent = "Drawing…";
      const url = withT(`/api/still?pid=${E.id}&src=${t.toFixed(2)}&r=${Date.now()}`);
      const im = new Image();
      im.onload = () => { if (n === stillN) { still.src = url; pnote.textContent = "How the reel looks at the playhead. ▶ Play reel plays it with sound."; } };
      im.onerror = () => { if (n === stillN) pnote.textContent = "Couldn't draw the preview."; };
      im.src = url;
    }, 280);
  }

  // ---- loading a clip
  async function open(id) {
    if (!id) { E = null; drawAll(); return; }
    pid = id; store.set("editPid", id);
    E = await act("edit.open", { pid: id });
    if (!E) { drawAll(); return; }
    prep.classList.remove("hidden"); prep.textContent = "Getting the clip ready to scrub…";
    video.src = withT("/proxy.mp4?pid=" + id);
    t = Math.min(E.dur, (E.trim[0] || 0) + Math.min(1, E.dur / 3));
    video.currentTime = t;
    peaks = []; get("/api/wave?pid=" + id).then((r) => { peaks = r.peaks || []; drawTimeline(); }).catch(() => { });
    drawAll(); fit(); stillNow();
  }
  async function change(changes) {
    const r = await act("edit.set", { pid: E.id, changes });
    if (r) { E = r; drawAll(); stillNow(); }
  }

  // ---- header
  function drawHead() {
    const projects = S.snap ? S.snap.projects : [];
    const sel = h("select", { onchange: (e) => open(e.target.value), style: { maxWidth: "340px" } },
      projects.map((p) => h("option", { value: p.id, selected: E && p.id === E.id }, p.title)));
    const u = h("button", { class: "ghost", title: "Undo (Ctrl+Z)", disabled: !E || !E.undo, onclick: () => undo("edit.undo") }, "↶");
    const r = h("button", { class: "ghost", title: "Redo (Ctrl+Y)", disabled: !E || !E.redo, onclick: () => undo("edit.redo") }, "↷");
    fill(head, h("div", { class: "row", style: { margin: 0 } }, h("b", {}, "Editing"), sel, u, r, h("span", { class: "grow" }),
      h("button", { class: "btn", disabled: !E, title: "Make 5 seconds from the playhead to check it", onclick: () => act("edit.test_render", { pid: E.id, t }) }, "Test render (5 s)"),
      h("button", { class: "btn", disabled: !E, onclick: () => act("edit.ab", { pid: E.id }) }, "A/B test…"),
      h("button", { class: "btn", disabled: !E, onclick: () => act("edit.post", { pid: E.id }) }, "Post…"),
      h("button", { class: "btn primary", disabled: !E, onclick: () => { act("clip.render", { pid: E.id }); toast("Making the reel - it shows in the activity bar"); } }, "🎬 Make the reel")));
  }
  async function undo(a) { const r = await act(a, { pid: E.id }); if (r) { E = r; drawAll(); stillNow(); } }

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
      const g = el2("g", { class: "bx", "data-n": b.name });
      g.append(el2("rect", { x, y, width: w, height: hh, fill: "transparent", stroke: "#000", "stroke-width": 4 * sc, "data-m": "move" }));
      g.append(el2("rect", { x, y, width: w, height: hh, fill: "transparent", stroke: b.color, "stroke-width": 2 * sc, "data-m": "move", style: "cursor: move" }));
      for (const [cn, cx, cy] of [["nw", x, y], ["ne", x + w, y], ["sw", x, y + hh], ["se", x + w, y + hh]])
        g.append(el2("rect", { x: cx - 6 * sc, y: cy - 6 * sc, width: 12 * sc, height: 12 * sc, fill: b.color, stroke: "#000", "stroke-width": sc, "data-m": cn, style: `cursor: ${cn === "nw" || cn === "se" ? "nwse" : "nesw"}-resize` }));
      const tx = el2("text", { x: x + 7 * sc, y: y + 17 * sc, fill: b.color, "font-size": 12 * sc, "font-weight": 800, "pointer-events": "none", style: "paint-order: stroke", stroke: "#000", "stroke-width": 3 * sc }); tx.textContent = b.label;
      g.append(tx); svg.append(g);
    }
  }
  const toSrc = (e) => { const r = svg.getBoundingClientRect(); return [(e.clientX - r.left) / r.width * E.w, (e.clientY - r.top) / r.height * E.h]; };
  svg.addEventListener("pointerdown", (e) => {
    const m = e.target.getAttribute && e.target.getAttribute("data-m"); if (!m || !E) return;
    const name = e.target.parentNode.getAttribute("data-n");
    const b = boxes().find((x) => x.name === name);
    dragBox = { name, mode: m, start: toSrc(e), box: [...b.r], aspect: b.aspect, cur: [...b.r] };
    svg.setPointerCapture(e.pointerId); e.preventDefault();
  });
  svg.addEventListener("pointermove", (e) => {
    if (!dragBox) return;
    const [mx, my] = toSrc(e), d = dragBox, [x, y, w, hh] = d.box;
    let nb;
    if (d.mode === "move") nb = [Math.min(Math.max(0, x + mx - d.start[0]), E.w - w), Math.min(Math.max(0, y + my - d.start[1]), E.h - hh), w, hh];
    else {
      const ax = d.mode.includes("w") ? x + w : x, ay = d.mode.includes("n") ? y + hh : y;
      let nw = Math.max(32, Math.abs(mx - ax)), nh = Math.max(32, Math.abs(my - ay));
      if (d.aspect) { if (nw / nh > d.aspect) nh = nw / d.aspect; else nw = nh * d.aspect; }
      const maxw = d.mode.includes("w") ? ax : E.w - ax, maxh = d.mode.includes("n") ? ay : E.h - ay;
      if (nw > maxw) { nw = maxw; if (d.aspect) nh = nw / d.aspect; }
      if (nh > maxh) { nh = maxh; if (d.aspect) nw = nh * d.aspect; }
      nb = [d.mode.includes("w") ? ax - nw : ax, d.mode.includes("n") ? ay - nh : ay, nw, nh];
    }
    d.cur = nb.map(Math.round);
    if (d.name === "face") { E.layout.face_box = d.cur; E.layout.face_follow = false; E.layout.face_manual = true; }
    else if (d.name === "game") E.layout.game_box = d.cur; else E.cover = d.cur;
    drawBoxes();
  });
  svg.addEventListener("pointerup", () => {
    if (!dragBox) return;
    const d = dragBox; dragBox = null;
    if (JSON.stringify(d.cur) !== JSON.stringify(d.box)) change({ [d.name === "face" ? "face_box" : d.name === "game" ? "game_box" : "cover_rect"]: d.cur });
  });
  svg.addEventListener("dblclick", (e) => {
    if (!E) return;
    const [sx, sy] = toSrc(e);
    const hits = E.regions.map((r, i) => [r, i]).filter(([r]) => r.kind !== "cam" && r.rect[0] <= sx && sx <= r.rect[0] + r.rect[2] && r.rect[1] <= sy && sy <= r.rect[1] + r.rect[3]);
    if (!hits.length) { toast("No window found there - drag the blue box instead"); return; }
    hits.sort((a, b) => a[0].rect[2] * a[0].rect[3] - b[0].rect[2] * b[0].rect[3]);
    change({ game_region: hits[0][1] });
  });
  frame.addEventListener("mouseenter", () => { hover = true; drawBoxes(); });
  frame.addEventListener("mouseleave", () => { hover = false; drawBoxes(); });

  // ---- timeline: sound wave, words, what's kept, trim handles, playhead
  const PAD = 10;
  const tx = (s) => PAD + (s / E.dur) * (tl.width - 2 * PAD);
  const ts = (x) => Math.max(0, Math.min(E.dur, (x - PAD) / (tl.width - 2 * PAD) * E.dur));
  function css(v) { return getComputedStyle(document.documentElement).getPropertyValue(v).trim() || "#888"; }
  function drawTimeline() {
    const W = tl.clientWidth || 600; if (tl.width !== W) tl.width = W;
    const c = tl.getContext("2d"), H = tl.height;
    c.clearRect(0, 0, W, H);
    c.fillStyle = "#111"; c.fillRect(0, 0, W, H);
    if (!E) return;
    const t0 = E.trim[0], t1 = E.trim[1] || E.dur;
    // kept pieces
    c.fillStyle = "rgba(90,169,255,.13)";
    for (const [a, b] of E.segs) c.fillRect(tx(a), 0, tx(b) - tx(a), H);
    // wave
    const mid = 26;
    c.fillStyle = "#5f6b7a";
    if (peaks.length) for (let i = 0; i < peaks.length; i++) { const x = PAD + i / peaks.length * (W - 2 * PAD), a = peaks[i] * 22; c.fillRect(x, mid - a, Math.max(1, (W - 2 * PAD) / peaks.length), a * 2 || 1); }
    else { c.fillStyle = "#444"; c.fillRect(PAD, mid, W - 2 * PAD, 1); }
    // words
    const col = Object.fromEntries(E.speakers.map((s) => [s.id, s.color]));
    c.font = "11px " + css("--font");
    E.words.forEach((w) => {
      if (w.type !== "word") return;
      const x0 = tx(w.s), x1 = Math.max(x0 + 2, tx(w.e));
      c.fillStyle = col[w.spk] || "#ddd"; c.globalAlpha = .85; c.fillRect(x0, 54, x1 - x0, 22); c.globalAlpha = 1;
      if (x1 - x0 > 22) { c.fillStyle = "#000"; c.save(); c.beginPath(); c.rect(x0, 54, x1 - x0, 22); c.clip(); c.fillText(w.w, x0 + 3, 69); c.restore(); }
    });
    // outside the trim
    c.fillStyle = "rgba(0,0,0,.62)";
    c.fillRect(0, 0, tx(t0), H); c.fillRect(tx(t1), 0, W - tx(t1), H);
    for (const x of [tx(t0), tx(t1)]) { c.fillStyle = FACE_C; c.fillRect(x - 3, 0, 6, H); c.fillRect(x - 7, 0, 14, 10); }
    // playhead
    c.fillStyle = "#ff4d4d"; c.fillRect(tx(t) - 1, 0, 2, H);
  }
  let tlDrag = null;
  tl.addEventListener("pointerdown", (e) => {
    if (!E) return;
    const r = tl.getBoundingClientRect(), x = e.clientX - r.left;
    const near = (s) => Math.abs(tx(s) - x) < 8;
    if (near(E.trim[0])) tlDrag = "start"; else if (near(E.trim[1] || E.dur)) tlDrag = "end"; else { tlDrag = "seek"; seek(ts(x)); }
    tl.setPointerCapture(e.pointerId);
  });
  tl.addEventListener("pointermove", (e) => {
    const r = tl.getBoundingClientRect(), x = e.clientX - r.left;
    if (E && !tlDrag) tl.style.cursor = (Math.abs(tx(E.trim[0]) - x) < 8 || Math.abs(tx(E.trim[1] || E.dur) - x) < 8) ? "ew-resize" : "pointer";
    if (!tlDrag || !E) return;
    if (tlDrag === "seek") seek(ts(x));
    else if (tlDrag === "start") { E.trim[0] = Math.min(ts(x), (E.trim[1] || E.dur) - 0.5); drawTimeline(); }
    else { E.trim[1] = Math.max(ts(x), E.trim[0] + 0.5); drawTimeline(); }
  });
  tl.addEventListener("pointerup", () => { if (tlDrag === "start" || tlDrag === "end") change({ trim: E.trim }); tlDrag = null; });
  tl.addEventListener("dblclick", async (e) => {
    if (!E) return;
    const r = tl.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    if (y < 50) return;
    const s0 = ts(x), i = E.words.findIndex((w) => w.type === "word" && w.s <= s0 && s0 <= w.e);
    if (i < 0) return;
    const nw = await promptText("Fix a word", "What was said:", E.words[i].w);
    if (nw && nw !== E.words[i].w) change({ word: { i, w: nw } });
  });

  // ---- playback of the source + transport
  const timeEl = h("span", { class: "time" });
  const playBtn = h("button", { class: "btn primary", style: { minWidth: "92px" }, onclick: () => togglePlay() }, "▶ Play");
  function seek(s, keepPlaying) {
    if (!E) return;
    t = Math.max(0, Math.min(E.dur - 0.02, s));
    if (!keepPlaying && !video.paused) video.pause();
    video.currentTime = t;
    drawTimeline(); drawTime(); drawBoxes(); stillNow();
  }
  function togglePlay() {
    if (!E) return;
    if (video.paused) { if (t >= (E.trim[1] || E.dur) - 0.05) seek(E.trim[0]); if (reelPlaying) toggleReel(); video.play(); }
    else video.pause();
  }
  video.addEventListener("play", () => { playing = true; playBtn.textContent = "❚❚ Pause"; tick(); });
  video.addEventListener("pause", () => { playing = false; playBtn.textContent = "▶ Play"; stillNow(); });
  function tick() {
    if (!playing || !E) return;
    t = video.currentTime;
    if (t >= (E.trim[1] || E.dur)) { video.pause(); }
    drawTimeline(); drawTime(); if (E.layout.face_follow) drawBoxes();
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
      h("button", { class: "btn", title: "Start the reel at the playhead (I)", onclick: () => change({ trim: [t, E.trim[1]] }) }, "Start here"),
      h("button", { class: "btn", title: "End the reel at the playhead (O)", onclick: () => change({ trim: [E.trim[0], t] }) }, "End here"),
      h("button", { class: "ghost", onclick: () => change({ trim: [0, null] }) }, "Whole clip"),
      h("span", { class: "muted small" }, `Using ${fmt(a)} – ${fmt(b)} · reel ${fmt(E.reel_len)} long${E.segs.length > 1 ? `, ${E.segs.length} pieces` : ""}`));
    drawTime();
  }

  // ---- bottom tabs
  const TABS = [["layout", "Layout"], ["captions", "Captions"], ["text", "Title & timing"], ["post", "Post text"], ["transcript", "Words"]];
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
        h("div", {},
          optrow("Layout", sg(Object.keys(C.layouts).map((k) => [k, SHORT_LAYOUT[k] || k, C.layouts[k]]), L.type, (v) => change({ type: v }))),
          optrow("Face size", sg(Object.entries(C.splits).map(([k, v]) => [k, v.split(" (")[0]]), L.ratio, (v) => change({ ratio: +v }))),
          optrow("Gameplay", sg(Object.entries(C.game_modes).map(([k, v]) => [k, k === "crop" ? "Zoom to fill" : "Whole picture", v]), L.game_mode, (v) => change({ game_mode: v }))),
          optrow("Bottom pane", h("select", { disabled: !E.regions.length, onchange: (e) => change({ game_region: e.target.value === "" ? null : +e.target.value }) },
            h("option", { value: "" }, "Automatic (everything next to the cam)"),
            E.regions.map((r, i) => r.kind === "cam" ? null : h("option", { value: i, selected: L.game_region === i }, r.label))),
            h("span", { class: "muted small" }, "or double-click a window in the clip"))),
        h("div", {},
          optrow("Which face", h("select", { disabled: E.faces < 2, onchange: (e) => change({ face_index: +e.target.value }) },
            E.faces ? Array.from({ length: E.faces }, (_, i) => h("option", { value: i, selected: (L.face_index || 0) === i }, `Face ${i + 1}${i ? "" : " (main)"}`)) : h("option", {}, "-"))),
          optrow("", tg("Follow the face as it moves (for full-screen cameras)", L.face_follow, (v) => change({ face_follow: v }), "", !L.track)),
          optrow("", h("button", { class: "btn", onclick: () => { act("edit.redetect", { pid: E.id }); toast("Looking for the face…"); } }, "Find the face again"),
            h("button", { class: "btn", onclick: async () => { const r = await act("edit.reset_boxes", { pid: E.id }); if (r) { E = r; drawAll(); stillNow(); } } }, "Reset boxes to automatic")),
          optrow("", h("span", { class: "muted small" }, E.face_msg)),
          optrow("Old captions", tg("Keep captions already in the clip out of the crop (zooms in a little)", E.cover_on, (v) => change({ cover_old_captions: v })),
            h("span", { class: "muted small" }, E.cover ? "Found - the red box." : E.burned ? "" : "None found in the clip."))));
    } else if (tab === "captions") {
      body = h("div", { class: "cols2" },
        h("div", {},
          optrow("", tg("Burn captions into the video", E.captions_on, (v) => change({ captions_on: v }))),
          optrow("Style", h("div", { class: "seg wrap" }, C.styles.map((s) => h("button", { class: s.id === E.style_id ? "on" : "", title: s.note, onclick: () => change({ style_id: s.id }) }, s.name.split(" (")[0])))),
          optrow("Position", sg(Object.entries(C.positions).map(([k, v]) => [k, v]), E.caption_pos, (v) => change({ caption_pos: v }))),
          optrow("", h("button", { class: "btn", onclick: async () => { if (!E.words.length || await ask("Make the captions again?", "Any edits you made to the transcript will be replaced.", "Make them again")) { act("edit.retranscribe", { pid: E.id }); toast("Making captions…"); } } }, "Make captions again"), h("span", { class: "muted small" }, E.engine))),
        h("div", {}, h("div", { style: { fontWeight: 700, marginBottom: "6px" } }, "Speakers (name and colour)"),
          E.speakers.length ? E.speakers.map((sp) => {
            const c = h("input", { type: "color", value: sp.color.length === 7 ? sp.color : "#ffffff", class: "swatch" }); c.onchange = () => change({ speaker: { id: sp.id, color: c.value } });
            const n = h("input", { type: "text", value: sp.name, style: { width: "13em" } }); n.onchange = () => change({ speaker: { id: sp.id, name: n.value } });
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
          tg("Play the best bit first, then the clip from the start", !!co, (v) => v ? act("edit.find_cold", { pid: E.id }).then((r) => { if (r) { E = r; drawAll(); stillNow(); } }) : change({ cold_open: null })),
          co ? h("div", { class: "row", style: { paddingLeft: "44px" } }, "from", cs, "to", ce, h("button", { class: "ghost small", onclick: () => act("edit.find_cold", { pid: E.id }).then((r) => { if (r) { E = r; drawAll(); stillNow(); } }) }, "Find it")) : null,
          h("div", { class: "row" }, h("span", { class: "lbl", style: { minWidth: 0 } }, "Speed"), sg([[0.75, "0.75×"], [1, "1×"], [1.1, "1.1×"], [1.25, "1.25×"], [1.5, "1.5×"]], ed.speed || 1, (v) => change({ speed: +v }))),
          h("div", { class: "muted small" }, `Reel length: ${fmt(E.reel_len)}${E.segs.length > 1 ? `, ${E.segs.length} pieces` : ""}`)),
      );
    } else if (tab === "post") {
      const ptitle = h("input", { type: "text", value: E.title, style: { width: "100%" } }); ptitle.onchange = () => change({ title: ptitle.value });
      const pcap = h("textarea", { rows: 5 }); pcap.value = E.caption_text; pcap.onchange = () => change({ caption_text: pcap.value });
      const ptags = h("input", { type: "text", value: E.hashtags, style: { width: "100%" }, placeholder: "uses the defaults from Upload when empty" }); ptags.onchange = () => change({ hashtags: ptags.value });
      body = h("div", { class: "cols3" }, h("div", { class: "sub" }, h("h4", {}, "Text the post goes up with"),
          h("div", { class: "small muted" }, "Title (YouTube uses this)"), ptitle, h("div", { class: "small muted", style: { marginTop: "6px" } }, "Caption (the other sites use this)"), pcap,
          h("div", { class: "small muted", style: { marginTop: "6px" } }, "Hashtags"), ptags,
          h("div", { class: "row" }, h("button", { class: "btn", title: "A free AI writes them from what's said in the clip - no key or sign-up. With a Gemini key in Settings, Gemini writes them.", onclick: () => { act("edit.write", { pid: E.id }); E.ai_note = "Writing…"; drawTabs(); } }, "✨ Write them for me")),
          h("div", { class: "muted small" }, E.ai_note || "Empty caption or hashtags use the defaults from Upload.")));
    } else {
      const rows = E.lines.map((ln) => {
        const sp = h("select", { class: "small", onchange: async (e) => { const r = await act("edit.line", { pid: E.id, i: ln.i, spk: e.target.value }); if (r) { E = r; drawAll(); } } },
          E.speakers.map((s) => h("option", { value: s.id, selected: s.id === ln.spk }, s.name)), h("option", { value: "new" }, "New speaker"));
        const tx2 = h("input", { type: "text", value: ln.text, class: "line" });
        tx2.onchange = async () => { const r = await act("edit.line", { pid: E.id, i: ln.i, text: tx2.value }); if (r) { E = r; drawAll(); stillNow(); } };
        tx2.onfocus = () => seek(ln.t + 0.15);
        return h("tr", {}, h("td", { class: "muted", style: { cursor: "pointer" }, onclick: () => seek(ln.t + 0.15) }, fmt(ln.t)), h("td", {}, sp), h("td", { style: { width: "100%", maxWidth: "none" } }, tx2),
          h("td", {}, h("button", { class: "ghost small", title: "Delete this line", onclick: async () => { const r = await act("edit.line", { pid: E.id, i: ln.i, text: "" }); if (r) { E = r; drawAll(); stillNow(); } } }, "✕")));
      });
      body = E.lines.length ? h("div", { class: "table-wrap", style: { maxHeight: "230px" } }, h("table", { class: "lines" }, h("tbody", {}, rows)))
        : h("div", { class: "empty-note" }, "No captions yet - make them on the Captions tab.");
    }
    fill(tabsCard, bar, body);
  }
  function drawAll() { drawHead(); drawTransport(); drawBoxes(); drawTimeline(); drawTabs(); }

  // ---- keys
  const keys = (e) => {
    if (S.page !== "clips" || S.sub !== "edit" || !E) return;
    if ((e.ctrlKey || e.metaKey) && (e.key === "z" || e.key === "y")) { if (e.target.closest("input,textarea")) return; e.preventDefault(); undo(e.key === "z" && !e.shiftKey ? "edit.undo" : "edit.redo"); return; }
    if (e.target.closest("input,select,textarea") || e.ctrlKey || e.altKey) return;
    if (reelPlaying && player.key(e)) return;
    const k = e.key, step = e.shiftKey ? 1 : 1 / 30;
    const fn = { " ": togglePlay, ArrowLeft: () => seek(t - step), ArrowRight: () => seek(t + step), Home: () => seek(E.trim[0]), End: () => seek((E.trim[1] || E.dur) - 0.05),
      i: () => change({ trim: [t, E.trim[1]] }), I: () => change({ trim: [t, E.trim[1]] }), o: () => change({ trim: [E.trim[0], t] }), O: () => change({ trim: [E.trim[0], t] }) }[k];
    if (fn) { e.preventDefault(); fn(); }
  };
  document.addEventListener("keydown", keys);
  const off = onSnap(async () => {
    if (!E || dragBox || tlDrag) return;
    const r = await get("/api/edit?pid=" + E.id).catch(() => null);
    if (r && !r.none) {
      const changed = JSON.stringify({ ...r, undo: 0, redo: 0 }) !== JSON.stringify({ ...E, _hookOn: undefined, undo: 0, redo: 0 });
      const hk = E._hookOn; E = r; E._hookOn = hk;
      if (changed || dirtyFocus) { dirtyFocus = false; drawAll(); stillNow(); } else drawHead();
    }
  });
  open(pid);
  return () => { off(); document.removeEventListener("keydown", keys); video.pause(); video.removeAttribute("src"); video.load(); player.clear(); };
};

// ------------------------------------------------------------------------------------------- Chat TTS
PAGES.tts = (el) => {
  let T = null, since = 0, tab = store.get("ttsTab", "live"), q = "", alive = true;
  const log = [];
  const wrap = h("div", { class: "tts" }); el.append(wrap);
  const top = h("div", { class: "card ttop" }), body = h("div", { class: "tbody" });
  wrap.append(top, body);
  const logBox = h("div", { class: "chatlog" });
  const tact = async (a, args = {}) => { const r = await act(a, { ...args, since }); if (r && !r.none) take(r); return r; };
  function take(r) {
    T = r;
    for (const x of r.log || []) log.push(x);
    log.splice(0, Math.max(0, log.length - 400));
    since = r.log_n;
    draw();
  }
  async function poll() {
    while (alive) {
      try { const r = await get("/api/tts?since=" + since); if (r.none) { fill(wrap, h("div", { class: "classic card" }, h("h2", {}, "Chat TTS couldn't start"), h("p", { class: "muted" }, "Details are in the log."))); return; } take(r); } catch { }
      await new Promise((res) => setTimeout(res, 800));
    }
  }
  let drawnTab = null;
  function draw() {
    if (!T) return;
    // ---- top: connection + live controls (always visible)
    const chIn = h("input", { type: "text", value: T.channel, placeholder: "your channel", style: { width: "14em" }, disabled: T.connected });
    chIn.addEventListener("keydown", (e) => e.key === "Enter" && tact("tts.connect", { channel: chIn.value }));
    const dot = T.status.startsWith("Connected") ? "ok" : /^(Connecting|Lost)/.test(T.status) ? "warn" : /^Twitch says/.test(T.status) ? "bad" : "";
    const vol = h("input", { type: "range", min: 0, max: 100, value: T.volume, style: { width: "130px" } });
    vol.onchange = () => tact("tts.volume", { v: +vol.value });
    vol.oninput = () => { vl.textContent = vol.value + "%"; };
    const vl = h("span", { class: "muted small", style: { width: "3em" } }, T.volume + "%");
    if (document.activeElement === chIn || top.contains(document.activeElement) && document.activeElement.type === "range") return drawBody();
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
        T.hotkeys ? h("a", { class: "small", onclick: () => tact("tts.hotkeys"), title: "Keyboard shortcuts that work anywhere, even in a game - click to change them" }, T.hotkeys) : null,
        h("span", { class: "muted small", style: { marginLeft: "14px" } }, "Volume"), vol, vl));
    drawBody();
  }
  function drawBody() {
    const TABS = [["live", "Live chat"], ["voices", `Voices (${T.pack.length})`], ["viewers", `Viewers (${T.viewers.length})`]];
    const bar = h("div", { class: "itabs" }, TABS.map(([k, l]) => h("button", { class: "tab" + (tab === k ? " on" : ""), onclick: () => { tab = k; store.set("ttsTab", k); drawnTab = null; drawBody(); } }, l)),
      h("span", { class: "grow" }), h("button", { class: "ghost small", onclick: () => tact("tts.classic", { tab: 3 }) }, "Chat TTS settings…"));
    if (tab === "live") {
      // keep the log element (and its scroll) between updates
      const atEnd = logBox.scrollTop + logBox.clientHeight >= logBox.scrollHeight - 30;
      fill(logBox, log.length ? log.map((x) => x.kind === "chat"
        ? h("div", { class: "msg" }, h("span", { class: "vk" }, x.voice), h("b", {}, x.name), ": ", x.text)
        : h("div", { class: "msg sys " + x.kind }, x.text)) : h("div", { class: "empty-note" }, "Chat shows here once you connect. Try it below without going live."));
      if (atEnd) logBox.scrollTop = logBox.scrollHeight;
      if (drawnTab === "live") { fill(body.firstChild, ...bar.childNodes); return; }
      const user = h("input", { type: "text", value: store.get("ttsUser", "testviewer"), style: { width: "9em" }, title: "Pretend to be this viewer" });
      const msg = h("input", { type: "text", placeholder: "a chat message, or a command like !voice 3", style: { flex: 1 } });
      const send = () => { if (!msg.value.trim()) return; store.set("ttsUser", user.value); tact("tts.test", { user: user.value, text: msg.value }); if (!msg.value.startsWith("!")) msg.value = ""; };
      msg.addEventListener("keydown", (e) => e.key === "Enter" && send());
      const tog = h("input", { type: "checkbox" }); tog.checked = T.collect; tog.onchange = () => tact("tts.collect", { on: tog.checked });
      fill(body, bar, h("div", { class: "card livecard" }, logBox,
        h("div", { class: "row" }, h("span", { class: "muted" }, "Try it:"), user, msg, h("button", { class: "btn primary", onclick: send }, "Send")),
        h("div", { class: "row muted small" }, h("label", { class: "toggle" }, tog, h("span", { class: "sw" }), "Gather the clips viewers make when my stream ends"),
          h("button", { class: "ghost small", onclick: () => tact("tts.review") }, "Review them now…"))));
      logBox.scrollTop = logBox.scrollHeight;
    } else if (tab === "voices") {
      if (document.activeElement && document.activeElement.classList.contains("vsearch")) return;
      const search = h("input", { type: "search", class: "vsearch", value: q, placeholder: "Search voices", style: { width: "14em" } });
      search.oninput = () => { q = search.value; drawnTab = null; drawBody(); search.focus(); };
      const rows = T.pack.filter((v) => !q || `${v.num} ${v.name} ${v.label} ${v.kind}`.toLowerCase().includes(q.toLowerCase()));
      fill(body, bar, h("div", { class: "card" },
        h("div", { class: "row" }, h("span", { class: "muted" }, "Viewers pick one by typing  !voice 3  or  !voice heart"), h("span", { class: "grow" }), search,
          h("button", { class: "btn primary", onclick: () => tact("tts.library") }, "+ Add voices…"),
          h("button", { class: "ghost", onclick: () => tact("tts.custom") }, "My own voices…"),
          h("button", { class: "ghost", onclick: () => tact("tts.swaps") }, "Word swaps…"),
          h("button", { class: "ghost", onclick: () => tact("tts.classic", { tab: 1 }) }, "More…")),
        h("div", { class: "table-wrap", style: { maxHeight: "calc(100vh - 330px)" } }, h("table", {},
          h("thead", {}, h("tr", {}, h("th", {}, "#"), h("th", {}, "Name"), h("th", {}, "Voice"), h("th", {}, "Type"), h("th", {}, ""), h("th", {}, ""))),
          h("tbody", {}, rows.map((v) => h("tr", { class: v.disabled ? "off" : "" },
            h("td", { class: "muted" }, v.num), h("td", {}, h("b", {}, v.name), v.default ? h("span", { class: "pill ok", style: { marginLeft: "6px" } }, "★ default") : null, v.backup ? h("span", { class: "pill", style: { marginLeft: "6px" } }, "backup") : null),
            h("td", { title: v.label }, v.label), h("td", { class: "muted" }, v.kind),
            h("td", { class: "muted small", title: v.notes.join(" · ") }, v.disabled ? "switched off" : v.notes.join(" · ")),
            h("td", { style: { textAlign: "right" } },
              h("button", { class: "ghost small", title: "Hear it", onclick: () => tact("tts.preview", { name: v.name }) }, "▶"),
              h("button", { class: "ghost small", disabled: v.default, title: "The voice everyone gets until they pick one", onclick: () => tact("tts.default", { name: v.name }) }, "★"),
              h("button", { class: "ghost small", title: v.disabled ? "Switch it back on" : "Switch it off (viewers can't pick it)", onclick: () => tact("tts.disable", { name: v.name }) }, v.disabled ? "On" : "Off")))))))));
    } else {
      fill(body, bar, h("div", { class: "card" },
        T.viewers.length ? h("div", { class: "table-wrap", style: { maxHeight: "calc(100vh - 300px)" } }, h("table", {},
          h("thead", {}, h("tr", {}, h("th", {}, "Viewer"), h("th", {}, "Voice"), h("th", {}, ""), h("th", {}, ""))),
          h("tbody", {}, T.viewers.map((u) => h("tr", {},
            h("td", {}, h("b", {}, u.user)),
            h("td", {}, h("select", { onchange: (e) => tact("tts.viewer", { user: u.user, voice: e.target.value }) },
              h("option", { value: "", selected: !u.voice }, `(default: ${T.default})`), T.pack.filter((v) => !v.disabled || v.name === u.voice).map((v) => h("option", { value: v.name, selected: v.name === u.voice }, `#${v.num} ${v.name}`)))),
            h("td", { class: "muted small" }, u.status.join(" · ")),
            h("td", { style: { textAlign: "right" } },
              h("button", { class: "ghost small", onclick: () => tact("tts.flag", { flag: "muted", user: u.user, on: !u.status.includes("muted") }) }, u.status.includes("muted") ? "Unmute" : "Mute"),
              h("button", { class: "ghost small", onclick: () => tact("tts.flag", { flag: "spotlight", user: u.user, on: !u.status.includes("spotlight") }) }, u.status.includes("spotlight") ? "Unspotlight" : "Spotlight")))))))
          : h("div", { class: "empty-note" }, "Viewers show up here once they pick a voice with !voice.")));
    }
    drawnTab = tab;
  }
  poll();
  return () => { alive = false; };
};

// ------------------------------------------------------------------------------------------- Upload
PAGES.upload = (el) => {
  const wrap = h("div", { class: "upload" }); el.append(wrap);
  const post = h("div", { class: "card" }), opts = h("div", { class: "card" }), abc = h("div", { class: "card ab" });
  wrap.append(post, opts, abc);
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
        else if (v === "remove") { if (await ask("Remove this account?", `"${a.label}" is removed and its saved browser profile here is deleted (you're only signed out in Reel Studio).`, "Remove")) upd("account.remove", { id: a.id }); }
        else if (v) { await act("account." + v, { id: a.id }); if (v === "check") toast("Checking it's still signed in…"); }
      } }, h("option", { value: "" }, "More ▾"), h("option", { value: "signin" }, "Sign in again"), h("option", { value: "check" }, "Check it's still signed in"),
        h("option", { value: "browser" }, "Open its browser"), h("option", { value: "rename" }, "Rename…"), h("option", { value: "remove" }, "Remove…"));
      rows.append(h("div", { class: "acc" + (a.ticked ? " on" : "") },
        h("label", { class: "toggle", title: "Post new reels here" }, tick, h("span", { class: "sw" })),
        h("span", { class: "site " + a.platform, title: a.site }, SITE_ICON[a.platform] || "•"),
        h("div", { class: "who" }, h("div", { class: "t" }, a.label), h("div", { class: "m" }, `${a.site} · ${a.signed_in ? "signed in" : "needs sign-in"}${a.last ? " · last post " + a.last : ""}`)),
        h("div", { class: "lk" }, lookSel(a.preset, (v) => upd("upload.look", { id: a.id, letter: v })), h("div", { class: "m", title: a.summary }, a.summary)),
        menu));
    }
    fill(post, h("h3", {}, "Post to", h("span", { class: "muted small" }, "tick the accounts new reels go to"), h("span", { class: "grow" }),
      h("button", { class: "btn primary", onclick: () => act("account.add") }, "+ Add account…")), rows,
      h("div", { class: "row", style: { marginTop: "10px" } }, h("label", { class: "lbl" }, "New reels look like"),
        lookSel(U.default, (v) => upd("upload.default", { letter: v }), "-"),
        h("a", { onclick: () => go("clips", "look") }, "Edit looks"), h("a", { onclick: () => act("clip.compare", { pid: S.playing || (S.snap && S.snap.projects[0] || {}).id, mode: "looks" }) }, "Compare every look on a clip"),
        h("span", { class: "muted small" }, "· an account's own look wins")));
    // ---- options
    const text = (key, val, ph) => { const i = h("input", { type: "text", value: val, placeholder: ph, style: { flex: 1, minWidth: "12em" } }); i.onchange = () => upd("upload.set", { key, value: i.value }); return i; };
    const segs = (key, cur, items) => h("div", { class: "seg" }, items.map(([v, l]) => h("button", { class: cur === v ? "on" : "", onclick: () => upd("upload.set", { key, value: v }) }, l)));
    const rv = h("input", { type: "checkbox" }); rv.checked = U.review; rv.onchange = () => upd("upload.set", { key: "review", value: rv.checked });
    fill(opts, h("h3", {}, "How posting works"),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "New reels go up"), h("select", { onchange: (e) => upd("upload.set", { key: "gap", value: e.target.value }) }, U.gaps.map((g) => h("option", { selected: g === U.gap }, g))),
        h("label", { class: "toggle", style: { marginLeft: "12px" } }, rv, h("span", { class: "sw" }), "Let me check each post first")),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "YouTube"), segs("yt_visibility", U.visibility, [["public", "Public"], ["unlisted", "Unlisted"], ["private", "Private"]])),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "Browser"), segs("browser", U.browser, [["auto", "Edge (or Chrome)"], ["edge", "Edge"], ["chrome", "Chrome"]])),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "Caption"), text("default_caption", U.caption, "used when a clip has no post text of its own")),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "Hashtags"), text("default_hashtags", U.hashtags, "#gaming #twitch")));
    // ---- A/B tests
    const list = h("div", { class: "list" });
    if (!U.tests.length) list.append(h("div", { class: "empty-note" }, "No tests yet. A quick test posts 2-3 versions of one clip to see which does better."));
    pickTest = U.tests.find((t) => pickTest && t.id === pickTest.id) || U.tests[0] || null;
    for (const t of U.tests) list.append(h("div", { class: "item" + (pickTest && t.id === pickTest.id ? " sel" : ""), onclick: () => { pickTest = t; draw(); }, ondblclick: () => act("ab.next", { id: t.id }) },
      h("div", { class: "t" }, t.name), h("span", { class: "pill " + (t.key === "done" ? "ok" : t.key === "winner" || t.key === "results" ? "warn" : "") }, t.next)));
    const det = h("div", { class: "abdet" });
    if (pickTest) {
      det.append(h("div", { class: "row" }, h("b", {}, pickTest.name)), h("div", { class: "muted small" }, pickTest.verdict));
      for (const v of pickTest.variants) det.append(h("div", { class: "variant" }, h("span", { class: "vl" }, v.label),
        h("div", { style: { flex: 1, minWidth: 0 } }, h("div", { class: "small" }, v.what || "as it is"), h("div", { class: "muted small" }, v.views != null ? `${v.views} views` : v.output ? "made" : "not made yet"))));
      det.append(h("div", { class: "row" }, h("button", { class: "btn primary", onclick: () => act("ab.next", { id: pickTest.id }), disabled: pickTest.key === "done" }, pickTest.next),
        h("span", { class: "grow" }), h("button", { class: "ghost", onclick: async () => { if (await ask("Delete this test?", `"${pickTest.name}" is deleted. Rendered videos are kept.`, "Delete")) upd("ab.delete", { id: pickTest.id }); } }, "Delete")));
    }
    fill(abc, h("h3", {}, "A/B tests", h("span", { class: "muted small" }, "post versions of a clip, keep what works"), h("span", { class: "grow" }),
      h("button", { class: "btn primary", onclick: () => act("ab.quick") }, "+ Quick test…"),
      h("button", { class: "ghost", onclick: () => act("classic", { tab: "upload" }) }, "All test tools…")),
      h("div", { class: "abgrid" }, list, det));
  }
  load();
  return onSnap(() => { /* posting states change as jobs run */ if (U) get("/api/upload").then((x) => { U = x; draw(); }); });
};

// ------------------------------------------------------------------------------------------- Look
PAGES.look = (el) => {
  const wrap = h("div", { class: "look" }); el.append(wrap);
  const listCard = h("div", { class: "card", style: { display: "flex", flexDirection: "column", gap: "8px", minHeight: 0 } });
  const optsCard = h("div", { class: "card opts" });
  const prevCard = h("div", { class: "card preview" });
  wrap.append(listCard, optsCard, prevCard);
  let L = null, cur = null, vals = {}, dirty = false;
  const player = new Player(h("div"), {});
  async function load(pickLetter) {
    L = await get("/api/looks");
    cur = L.looks.find((x) => x.letter === (pickLetter || (cur && cur.letter))) || L.looks.find((x) => x.letter === L.default) || L.looks[0];
    vals = { ...(cur ? cur.settings : {}) }; dirty = false;
    draw();
  }
  function draw() {
    fill(listCard, h("h3", {}, "Looks"),
      h("div", { class: "looklist" }, L.looks.map((x) => h("button", {
        class: cur && x.letter === cur.letter ? "on" : "", title: x.why,
        onclick: async () => { if (dirty && !(await ask("Leave without saving?", `Your changes to "${cur.name}" aren't saved.`, "Leave them"))) return; cur = x; vals = { ...x.settings }; dirty = false; draw(); },
      }, `${x.letter}  ${x.name}${x.letter === L.default ? "  ★" : ""}`))),
      h("div", { class: "row" },
        h("button", { class: "btn", onclick: newLook }, "+ New"),
        h("button", { class: "btn", disabled: !cur || cur.letter === L.default, onclick: async () => { L = await act("look.default", { letter: cur.letter }); draw(); toast(`"${cur.name}" is now the default`); } }, "★ Default")),
      h("div", { class: "row" },
        h("button", { class: "ghost", disabled: !cur, onclick: rename }, "Rename"),
        h("button", { class: "ghost", disabled: !cur || L.looks.length < 2, onclick: removeLook }, "Remove")),
      h("div", { class: "muted small" }, "★ = used for new accounts and clips."));
    // options
    fill(optsCard, h("h3", {}, cur ? cur.name : "", dirty ? h("span", { class: "dirty small" }, "● changed") : null, h("span", { class: "grow" }),
      h("button", { class: "btn", disabled: !dirty, onclick: () => { vals = { ...cur.settings }; dirty = false; draw(); } }, "Undo"),
      h("button", { class: "btn primary", disabled: !dirty, onclick: save }, "Save")));
    if (cur && cur.why) optsCard.append(h("div", { class: "muted small", style: { marginTop: "-4px" } }, cur.why));
    const fields = Object.fromEntries(L.fields.map((f) => [f.key, f]));
    for (const g of L.groups) {
      const box = h("div", {}, h("div", { style: { fontWeight: 700, margin: "12px 0 2px" } }, g.name));
      for (const k of g.keys) {
        const f = fields[k]; if (!f) continue;
        box.append(h("div", { class: "optrow" }, h("div", { class: "lbl" }, f.label),
          h("div", { class: "seg" }, f.options.map((o) => h("button", {
            class: String(vals[k]) === String(o.value) ? "on" : "", title: o.long + (o.note ? " - " + o.note : ""),
            onclick: () => { vals[k] = o.value; dirty = true; draw(); still(); },
          }, o.short)))));
      }
      optsCard.append(box);
    }
    drawPreview();
  }
  let mode = "still";
  const img = h("img", { alt: "" });
  const shot = h("div", { class: "shot" }, img);
  const note = h("div", { class: "muted small" });
  function drawPreview() {
    if (prevCard.childElementCount) return;
    prevCard.append(h("h3", {}, "Preview", h("span", { class: "grow" }),
      h("div", { class: "seg" }, h("button", { class: "on", "data-m": "still", onclick: (e) => setMode("still", e) }, "Picture"), h("button", { "data-m": "play", onclick: (e) => setMode("play", e) }, "Play it"))),
      shot, note);
    still();
  }
  function setMode(m, e) {
    mode = m;
    for (const b of e.target.parentElement.children) b.classList.toggle("on", b.dataset.m === m);
    fill(shot);
    if (m === "still") { shot.append(img); player.clear(); still(); return; }
    shot.append(player.root);
    const p = S.snap && (S.snap.projects.find((x) => x.id === S.playing && x.captions === "done") || S.snap.projects.find((x) => x.captions === "done"));
    if (!p) { player.clear("Needs a clip with captions"); return; }
    player.load({ src: withT(`/live.mp4?pid=${p.id}&look=${encodeURIComponent(JSON.stringify(vals))}&r=${Date.now()}`), live: true, title: cur.name, sub: "on " + p.title }, true);
  }
  let stillT = 0;
  function still() {
    if (mode !== "still") { if (mode === "play") setMode("play", { target: prevCard.querySelector(".seg button") }); return; }
    clearTimeout(stillT);
    stillT = setTimeout(() => {
      note.textContent = "Drawing…";
      const pid = S.playing || "";
      const url = withT(`/api/still?pid=${pid}&look=${encodeURIComponent(JSON.stringify(vals))}&r=${Date.now()}`);
      const im = new Image();
      im.onload = () => { img.src = url; note.textContent = "A frame of the clip in this look. \"Play it\" plays it with sound."; };
      im.onerror = () => { note.textContent = "Couldn't draw the preview."; };
      im.src = url;
    }, 250);
  }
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
  return () => player.clear();
};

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
      return h("div", { class: "theme-card" + ((ST.values.theme || "system") === k ? " on" : ""), onclick: () => set("theme", k) }, sw, h("div", { class: "small" }, name));
    };
    const OLD = ["system", "light", "dark", "classic", "classic_dark"];
    themes.append(h("div", { class: "theme-group" }, "The original looks"));
    for (const k of OLD) if (ST.themes[k]) themes.append(card(k, ST.themes[k]));
    themes.append(h("div", { class: "theme-group" }, "New looks"));
    for (const [k, name] of Object.entries(ST.themes)) if (!OLD.includes(k)) themes.append(card(k, name));
    const key = h("input", { type: "password", placeholder: ST.gemini ? "saved - type to replace" : "optional", style: { flex: 1 } });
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
        h("div", { class: "row" }, h("label", { class: "lbl" }, "Saved in"), h("span", { class: "muted small", style: { flex: 1, overflow: "hidden", textOverflow: "ellipsis" } }, ST.output_dir || ""),
          h("button", { class: "ghost", onclick: () => act("app.folder", { which: "output_dir" }) }, "Open"))),
      h("div", { class: "card" }, h("h3", {}, "Reel Studio"),
        h("div", { class: "row" }, h("label", { class: "lbl" }, "Version"), ST.version, h("a", { onclick: () => act("app.github"), style: { marginLeft: "auto" } }, "GitHub")),
        h("div", { class: "row" }, h("label", { class: "lbl" }, ""), tog("update_check", "Tell me when there's an update")),
        h("div", { class: "row" }, h("label", { class: "lbl" }, ""), tog("web_ui", "Use this new window", "Off = the classic window opens instead, from the next start")),
        h("div", { class: "row" }, h("label", { class: "lbl" }, "Gemini key"), key,
          h("button", { class: "btn", onclick: async () => { ST = await act("settings.key", { name: "gemini", value: key.value }); draw(); toast("Saved"); } }, "Save")),
        h("div", { class: "muted small" }, "Optional. Without it the free AI writes titles and post text."),
        h("div", { class: "row", style: { marginTop: "12px" } },
          h("button", { class: "btn", onclick: () => act("app.backup") }, "Back up / restore…"),
          h("button", { class: "btn", onclick: () => act("classic", { tab: "settings" }) }, "More settings (classic)…"))));
  }
  get("/api/settings").then((x) => { ST = x; draw(); });
};

// ------------------------------------------------------------------------------------------- start
$("#ghLink").onclick = () => act("app.github");
$("#updateNote").onclick = () => act("app.update");
document.addEventListener("contextmenu", (e) => { if (!e.target.closest("input,textarea")) e.preventDefault(); });
drawTabs();
render();
poll();
