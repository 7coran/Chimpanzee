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

function applyTheme(pal) {
  if (!pal) return;
  const r = document.documentElement.style;
  for (const k of ["bg", "fg", "field", "muted", "select", "selectfg", "border", "accent", "ok", "warn", "bad", "trough", "canvas"])
    if (pal[k]) r.setProperty("--" + k, pal[k]);
  const font = Array.isArray(pal.font) ? pal.font : null;
  r.setProperty("--font", font ? font.map((f) => `"${f}"`).join(", ") + ", system-ui, sans-serif" : '"Segoe UI", system-ui, sans-serif');
  r.setProperty("--size", pal.size ? Math.round(pal.size * 1.4) + "px" : "14px");
  r.setProperty("--radius", pal.light ? "2px" : "10px");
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
    tts: ["Chat TTS", "Reads your Twitch chat out loud with a voice per viewer.", "tts"],
    edit: ["Edit", "Trim the clip, fix captions, the title and the post text.", "edit"],
    upload: ["Upload", "Your accounts, which look each one uses, posting and A/B tests.", "upload"],
    "settings.engines": ["Speech engines", "Pick and install the engines that write captions and work out who's talking.", "engines"],
  }[key] || [key, "", key];
  return (el) => {
    el.append(h("div", { class: "classic card" },
      h("h2", {}, info[0]), h("p", { class: "muted" }, info[1]),
      h("p", {}, "This part hasn't moved to the new window yet. It opens in the classic window, which works exactly as before."),
      h("button", { class: "btn primary", onclick: () => act("classic", { tab: info[2] }) }, `Open ${info[0]}`)));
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
      if (themeChanged) applyTheme(snap.palette);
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
    player.load({ src: media(p.reel) + "&v=" + (p.added || 0), alt: media(p.source), title: p.title, sub: "Reel · " + sub, ...m });
  } else if (opts.live) {
    player.load({ src: withT(`/live.mp4?pid=${p.id}&r=${Date.now()}`), alt: media(p.source), live: true, title: p.title, sub: "Preview (not saved) · " + sub, ...m });
  } else {
    player.load({ src: "", alt: media(p.source), title: p.title, sub: "Original - the reel isn't made yet · " + sub });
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
      h("div", { class: "row" }, h("label", { class: "lbl" }, "Up to"), num(HS.limit, (v) => set({ limit: v })), "clips",
        !vods ? [h("span", { class: "muted", style: { marginLeft: "10px" } }, "with at least"), num(HS.min_views, (v) => set({ min_views: v }), 5), "views"]
          : [h("span", { class: "muted", style: { marginLeft: "10px" } }, "best"), num(HS.top, (v) => set({ top: v }), 3), "moments per stream"]),
      h("div", { class: "row" }, h("label", { class: "lbl" }, "My Twitch name"),
        (() => { const i = h("input", { type: "text", value: HS.me, style: { width: "11em" } }); i.onchange = () => set({ me: i.value }); return i; })(),
        toggle("Only clips I made", HS.only_me, (v) => set({ only_me: v }))),
      h("div", { class: "row", style: { marginTop: "12px" } },
        HS.running ? h("button", { class: "btn", onclick: () => act("home.stop") }, "■ Stop")
          : h("button", { class: "btn primary", onclick: () => act("home.get") }, HS.best ? "⬇ Get the best" : "⬇ Get all new"),
        toggle("and post them", HS.and_post, (v) => set({ and_post: v }), "Post each new reel to the accounts ticked under Upload"),
        h("span", { class: "grow", style: { flex: 1 } }),
        h("button", { class: "ghost", onclick: () => act("home.look") }, "Look for clips…")),
      h("div", { class: "row" },
        h("button", { class: "ghost", onclick: () => act("home.stream_clips") }, "Clips from my stream…"),
        h("span", { class: "muted", style: { marginLeft: "auto" } }, "Check by itself"),
        h("select", { onchange: (e) => set({ auto: e.target.value }) }, HS.autos.map((a) => h("option", { selected: a === HS.auto }, a)))),
      HS.detail ? h("div", { class: "muted small" }, HS.detail) : null);
  }
  get("/api/home").then((x) => { HS = x; drawGet(); loadStreams(); });

  // ---- whole streams
  let VODS = [], pick = null;
  async function loadStreams() {
    fill(streams, h("h3", {}, "Whole streams", h("span", { class: "grow" }), h("button", { class: "ghost small", onclick: loadStreams }, "↻")),
      h("div", { class: "muted small" }, "Loading the channel's streams…"));
    try {
      const r = await get("/api/streams?channel=" + encodeURIComponent(HS ? HS.channel : ""));
      VODS = r.vods || [];
    } catch (e) { VODS = []; }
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
    if (!VODS.length) list.append(h("div", { class: "muted small" }, HS && HS.channel ? "No streams found for this channel (VODs may be turned off)." : "Type a Twitch channel above to see its streams."));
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
      tr.addEventListener("dblclick", () => playClip(player, p));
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
      b("✏ Edit", () => act("clip.edit", { pid: p.id }), "Open it in the editor (classic window)"),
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
    for (const [k, name] of Object.entries(ST.themes)) {
      const pal = ST.palettes[k] || (k === "system" ? null : null);
      const sw = pal ? h("div", { class: "sw" }, [pal.bg, pal.field, pal.select, pal.accent].map((c) => h("span", { style: { background: c } })))
        : h("div", { class: "sw" }, [ST.palettes.light.bg, ST.palettes.dark.bg].map((c) => h("span", { style: { background: c } })));
      themes.append(h("div", { class: "theme-card" + ((ST.values.theme || "system") === k ? " on" : ""), onclick: () => set("theme", k) }, sw, h("div", { class: "small" }, name)));
    }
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
