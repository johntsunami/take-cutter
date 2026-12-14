// Take Cutter screen logic. Python does the work; this file only shows things and passes on clicks.
const $ = (id) => document.getElementById(id);
const api = () => window.pywebview.api;

const state = {
  data: null, sel: {}, defaults: {}, gap: 0.5, open: new Set(), useAudio: false,
  looks: {}, mixSeed: 0, aiming: false, voice: false, matched: false, matchZoom: 1.18,
  cap: { on: false, style: "pop" }, capData: null, capSetup: null, fixes: {}, upright: false,
  plan: { pieces: [], total: 0 }, picked: new Set(), anchor: null, undo: [],
  edits: { removed: [], splits: [] }, head: 0, pxPerSec: 40, zoom: 1, wave: null, waveStep: 0.02,
};
// How far zoomed in, t seconds into a clip. The same sums as looks.zoom_at() in Python, which the
// export uses, so the preview shows exactly what you'll get.
function lookProgress(look, t) {   // looks._progress()
  if (look.ramp <= 0) return 1;
  let u = Math.min(1, Math.max(0, (t - (look.delay || 0)) / look.ramp));
  if (look.back) u = 1 - Math.abs(2 * u - 1);
  return look.ease === "inout" ? u * u * (3 - 2 * u) : look.ease === "out" ? 1 - (1 - u) ** 2 : u;
}
function zoomAt(look, t) {
  if (!look || look.z0 === look.z1 || look.ramp <= 0) return look ? look.z1 : 1;
  return look.z0 + (look.z1 - look.z0) * lookProgress(look, t);
}
function anchorAt(look, t) {   // looks.anchor_at(): the point that stays put (it slides for a drift)
  const ax1 = look.ax1 ?? look.ax, ay1 = look.ay1 ?? look.ay;
  if (ax1 === look.ax && ay1 === look.ay) return [look.ax, look.ay];
  const e = lookProgress(look, t);
  return [look.ax + (ax1 - look.ax) * e, look.ay + (ay1 - look.ay) * e];
}
function frame(m, seg, t) {
  const look = seg && seg.look;
  if (!look || (look.z0 === 1 && look.z1 === 1)) { m.style.transform = ""; return; }
  const into = t - (seg.from ?? seg.start);
  const [ax, ay] = anchorAt(look, into);
  m.style.transformOrigin = `${ax * 100}% ${ay * 100}%`;
  m.style.transform = `scale(${zoomAt(look, into).toFixed(5)})`;
}

// ---------- your preferences ----------
// Kept by Python in a small file on this computer (the window itself forgets everything when it
// closes). The page works from localStorage; every change is sent on to Python, and at start the
// file is read back in (see loadPrefs).
const store = {
  t: null,
  ready: false,   // nothing is written to the file until it has been read
  get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
  set(k, v) {
    try { localStorage.setItem(k, v); } catch (e) { /* not important */ }
    clearTimeout(store.t);
    store.t = setTimeout(store.push, 400);
  },
  push() {
    if (!store.ready) return;
    const all = {};
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (k.startsWith("tc-")) all[k] = localStorage.getItem(k);
      }
    } catch (e) { return; }
    if (window.pywebview && window.pywebview.api && window.pywebview.api.save_prefs) api().save_prefs(all);
  },
};

// ---------- little helpers ----------
function clock(s) {
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return (h ? `${h}:${String(m).padStart(2, "0")}` : `${m}`) + `:${String(sec).padStart(2, "0")}`;
}
function length(s) {
  s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  if (h) return `${h} h ${m} min`;
  if (m) return `${m} min ${sec} s`;
  return `${sec} s`;
}
function show(screen) {
  for (const id of ["start", "working", "review"]) $(id).hidden = id !== screen;
  $("again").hidden = screen !== "review";
  $("export").hidden = screen !== "review";
}
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
function dialog(message, text, buttons, bar) {
  $("overlay").hidden = false;
  $("ov-msg").textContent = message;
  $("ov-text").textContent = text || "";
  $("ov-barwrap").hidden = bar === undefined;
  if (bar !== undefined) $("ov-bar").style.width = `${Math.round(bar * 100)}%`;
  const box = $("ov-buttons");
  box.innerHTML = "";
  for (const [label, fn, primary] of buttons || []) {
    const b = el("button", primary ? "primary" : "", label);
    b.onclick = fn;
    box.appendChild(b);
  }
}
const closeDialog = () => { $("overlay").hidden = true; };

// ---------- the player ----------
// Two players take turns: while one plays a piece, the other is already waiting at the start of
// the next piece, so the preview runs on without a stall at each cut.
const play = { segs: null, i: 0, cur: 0, btn: null, onSeg: null, startTime: 0 };
function players() { return state.useAudio ? [$("audio"), $("audio2")] : [$("video"), $("video2")]; }
function prepare(m, seg) {
  m.pause();
  m.currentTime = seg.start;
  frame(m, seg, seg.start);
}
function stopPlaying() {
  for (const m of players()) m.pause();
  if (play.btn) { play.btn.classList.remove("playing"); play.btn.textContent = play.btn.dataset.label || "▶"; }
  play.segs = null; play.btn = null;
  document.querySelectorAll(".clip.now").forEach((c) => c.classList.remove("now"));
}
function playSegments(segs, btn, onSeg) {
  stopPlaying();
  if (!segs.length) return;
  const [a, b] = players();
  Object.assign(play, { segs, i: 0, cur: 0, btn, onSeg });
  if (btn) { btn.dataset.label = btn.dataset.label || btn.textContent; btn.classList.add("playing"); btn.textContent = btn.dataset.stop || "■ Stop"; if (btn.classList.contains("play")) btn.textContent = "■"; }
  prepare(a, segs[0]);
  if (segs[1]) prepare(b, segs[1]);
  a.classList.add("active"); b.classList.remove("active");
  a.play();
  if (onSeg) onSeg(0, segs[0].start - (segs[0].from ?? segs[0].start));
  const tick = () => {
    if (play.segs !== segs) return;
    const ms = players(), m = ms[play.cur], seg = segs[play.i];
    if (window.__played) window.__played.push(m.currentTime);
    if (m.currentTime >= seg.end - 0.005 || m.ended) {
      play.i += 1;
      if (play.i >= segs.length) return stopPlaying();
      const next = ms[1 - play.cur];
      m.pause();
      next.classList.add("active"); m.classList.remove("active");
      next.play();
      play.cur = 1 - play.cur;
      if (onSeg) onSeg(play.i, segs[play.i].start - (segs[play.i].from ?? segs[play.i].start));
      if (segs[play.i + 1]) prepare(m, segs[play.i + 1]);
    } else {
      frame(m, seg, m.currentTime);
      if (onSeg) onSeg(play.i, m.currentTime - (seg.from ?? seg.start));
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}
// Can the window show this video? (Many PCs can't show iPhone HEVC videos.) If not, play the
// sound for now and ask for a small preview copy, which replaces it when it's ready.
function audioOnly(text) {
  stopPlaying();
  state.useAudio = true;
  $("screenbox").hidden = true;
  $("audio-note").hidden = false;
  $("audio-note").textContent = text;
}
function needPreview() {
  if (state.preview === "making" || state.preview === "ready") return;
  state.preview = "making";
  api().make_preview();
  if (state.data) audioOnly("Getting the picture ready… You can already listen and edit.");
}
function checkPlayable() {
  state.preview = "checking";
  const v = $("video");
  const done = (ok) => {
    clearTimeout(timer);
    v.removeEventListener("loadeddata", yes);
    v.removeEventListener("error", no);
    if (state.preview !== "checking") return;
    if (ok) state.preview = "original"; else needPreview();
  };
  const yes = () => done(v.videoWidth > 0);
  const no = () => done(false);
  const timer = setTimeout(no, 8000);
  v.addEventListener("loadeddata", yes);
  v.addEventListener("error", no);
  v.src = `video?t=${Date.now()}`;
}
function onMediaError() {
  if (state.data && state.preview === "original") { state.preview = null; needPreview(); }
}
$("video").addEventListener("error", onMediaError);
$("video").addEventListener("loadedmetadata", () => sizeVideo());

async function playLine(line, take, btn) {
  if (play.btn === btn) return stopPlaying();
  const r = await api().take_range(line, take, state.gap);
  playSegments([{ start: r.start, end: r.end }], btn);
}

// ---------- the review list ----------
function isDefault(id) {
  const s = state.sel[id], d = state.defaults[id];
  return s.kept === d.kept && s.take === d.take;
}
function render() {
  const list = $("lines");
  list.innerHTML = "";
  const selLines = new Set(pickedList().flatMap((i) => state.plan.pieces[i].lines));
  let n = -1;
  state.data.lines.forEach((line) => {
    const sel = state.sel[line.id];
    if (sel.gone) return; // deleted for good
    n += 1;
    const take = line.takes[sel.take];
    const row = el("li", "row" + (sel.kept ? "" : " removed") + (selLines.has(line.id) ? " picked" : ""));
    row.dataset.line = line.id;
    const main = el("div", "row-main");
    main.appendChild(el("div", "num", n + 1));
    const p = el("button", "play", "▶");
    p.title = "Play this line";
    p.onclick = () => playLine(line.id, sel.take, p);
    main.appendChild(p);

    const body = el("div", "body");
    const fixKey = `${line.id}:${sel.take}`;
    const textRow = el("div", "text", state.fixes[fixKey] || take.text);
    const pencil = el("button", "edit-text", "✎");
    pencil.title = "Correct the words (for the captions)";
    pencil.onclick = () => editWords(textRow, fixKey, state.fixes[fixKey] || take.text, take.text);
    textRow.appendChild(pencil);
    body.appendChild(textRow);
    const meta = el("div", "meta");
    meta.textContent = `at ${clock(take.start)}` +
      (line.takes.length > 1 ? ` · take ${sel.take + 1} of ${line.takes.length}` : "") +
      (sel.kept ? "" : " · removed") + (isDefault(line.id) ? "" : " · changed by you");
    body.appendChild(meta);
    if (line.unsure.length && isDefault(line.id)) {
      const r = el("div", "reason");
      r.innerHTML = '<span class="badge check">Please check</span> ';
      r.appendChild(document.createTextNode(line.unsure.join(" ")));
      body.appendChild(r);
    }
    if (line.takes.length > 1) {
      const others = line.takes.length - 1;
      const t = el("button", "toggle-takes",
        (state.open.has(line.id) ? "▾ Hide other takes" : `▸ Other takes (${others})`));
      t.onclick = () => { state.open.has(line.id) ? state.open.delete(line.id) : state.open.add(line.id); render(); };
      body.appendChild(t);
    }
    main.appendChild(body);

    const actions = el("div", "actions");
    const keep = el("button", "", sel.kept ? "Remove" : "Bring back");
    keep.onclick = () => { sel.kept = !sel.kept; changed(); };
    actions.appendChild(keep);
    if (!sel.kept) {
      const bin = el("button", "small danger forever", "Delete for good");
      bin.title = "Take this line off the list. Your original video is not changed.";
      bin.onclick = () => deleteForGood(line.id);
      actions.appendChild(bin);
    }
    main.appendChild(actions);
    row.appendChild(main);

    if (line.takes.length > 1 && state.open.has(line.id)) {
      const box = el("div", "takes");
      line.takes.forEach((t, i) => {
        const tr = el("div", "take" + (i === sel.take ? " current" : ""));
        const tp = el("button", "play", "▶");
        tp.onclick = () => playLine(line.id, i, tp);
        tr.appendChild(tp);
        tr.appendChild(el("small", "", `Take ${i + 1} · ${clock(t.start)}`));
        tr.appendChild(el("span", "ttext", t.text));
        if (i === sel.take) tr.appendChild(el("small", "", "In use"));
        else {
          const use = el("button", "", "Use this take");
          use.onclick = () => { sel.take = i; sel.kept = true; changed(); };
          tr.appendChild(use);
        }
        box.appendChild(tr);
      });
      row.appendChild(box);
    }
    list.appendChild(row);
  });
}

// ---------- the clip timeline ----------
// state.picked holds the chosen clips (by number). Click = choose one, Ctrl+click = add/remove,
// Shift+click = a range, drag across the clips = everything the box touches.
// state.head is the red line: a time in the finished video. Your own edits (trimmed edges, split
// points, cut-out parts) live in state.edits, in the original video's seconds.
function lineText(id) {
  const line = state.data.lines[id];
  return line.takes[state.sel[id].take].text;
}
function clipSegs(from = 0, to = state.plan.pieces.length) {
  return state.plan.pieces.slice(from, to).map((p, k) => ({
    start: p.start, end: p.end, from: p.start, look: p.look, clip: from + k,
  }));
}
function pickedList() { return [...state.picked].filter((i) => i < state.plan.pieces.length).sort((a, b) => a - b); }
function offsets() {
  let t = 0;
  return state.plan.pieces.map((p) => { const o = t; t += p.end - p.start; return o; });
}
// a time in the finished video -> which clip, and where in the original video
function locate(T) {
  const ps = state.plan.pieces;
  let t = 0;
  for (let i = 0; i < ps.length; i++) {
    const d = ps[i].end - ps[i].start;
    if (T < t + d || i === ps.length - 1) return { i, src: ps[i].start + Math.min(d, Math.max(0, T - t)), into: Math.min(d, Math.max(0, T - t)) };
    t += d;
  }
  return null;
}
function renderTimeline() {
  const lane = $("lane");
  lane.innerHTML = "";
  const pieces = state.plan.pieces;
  const usable = Math.max(300, $("track").clientWidth - 16 - pieces.length * 6);
  const fit = Math.min(140, Math.max(28, usable / Math.max(1, state.plan.total)));
  state.zoom = Math.min(MAX_PPS / fit, Math.max(1, state.zoom));
  state.pxPerSec = fit * state.zoom;
  waveWatch.disconnect();
  pieces.forEach((p, i) => {
    const c = el("div", "clip" + (state.picked.has(i) ? " selected" : ""));
    c.dataset.clip = i;
    c.style.width = `${Math.max(64, (p.end - p.start) * state.pxPerSec)}px`;
    if (state.wave) {
      const cv = el("canvas", "wave");
      cv.dataset.a = p.start; cv.dataset.b = p.end;
      c.appendChild(cv);
      waveWatch.observe(cv);
    }
    c.title = p.lines.map(lineText).join(" ");
    c.appendChild(el("div", "clip-num", `${i + 1}`));
    c.appendChild(el("div", "clip-text", p.lines.map(lineText).join(" ")));
    const foot = el("div", "clip-foot");
    foot.appendChild(el("span", "clip-len", `${(p.end - p.start).toFixed(1)} s`));
    if (p.look && p.look.name !== "none") foot.appendChild(el("span", "clip-look", `🔍 ${p.look.label}`));
    c.appendChild(foot);
    for (const side of ["l", "r"]) {
      const g = el("div", `grip ${side}`);
      g.title = side === "l" ? "Drag to trim the start of this clip" : "Drag to trim the end of this clip";
      g.onmousedown = (e) => startTrim(e, i, side);
      g.onclick = (e) => e.stopPropagation();
      c.appendChild(g);
    }
    c.onclick = (e) => { if (!lasso.justDid) selectClip(i, e); };
    c.ondblclick = () => playSegments(clipSegs(i, i + 1), $("clip-play"), (k, into) => followPlayhead(i, into));
    c.oncontextmenu = (e) => { e.preventDefault(); seekFromX(e.clientX); openMenu(i, e.clientX, e.clientY); };
    lane.appendChild(c);
  });
  $("ruler").style.width = `${lane.scrollWidth}px`;
  $("zoom-out").disabled = state.zoom <= 1.001;
  $("zoom-fit").disabled = state.zoom <= 1.001;
  $("zoom-in").disabled = state.pxPerSec >= MAX_PPS - 0.5;
  $("undo").disabled = !state.undo.length;
  $("undo").textContent = state.undo.length > 1 ? `↶ Undo (${state.undo.length})` : "↶ Undo";
  $("play-all").disabled = !pieces.length;
  $("split").disabled = !pieces.length;
  const picked = pickedList();
  $("clip-tools").hidden = !picked.length;
  $("tl-hint").hidden = !!picked.length;
  if (picked.length) {
    const secs = picked.reduce((s, i) => s + pieces[i].end - pieces[i].start, 0);
    $("clip-name").textContent = picked.length === 1
      ? `Clip ${picked[0] + 1} · ${secs.toFixed(1)} s` : `${picked.length} clips chosen · ${secs.toFixed(1)} s`;
    $("clip-delete").textContent = picked.length === 1 ? "Delete this clip" : `Delete ${picked.length} clips`;
    $("clip-play").textContent = picked.length === 1 ? "▶ Play this clip" : "▶ Play these";
  }
  drawHead();
  showLookTools();
  placeToast();
}
// ---- the sound wave on each clip ----
// Drawn only while a clip is on screen (and let go again when it scrolls away), so even an hour
// of video zoomed right in stays quick.
const MAX_PPS = 600;   // most zoomed in: 600 pixels for one second
function drawWave(cv, a, b) {
  const w = cv.clientWidth, h = cv.clientHeight;
  if (!state.wave || !w || !h || b <= a) return;
  const dpr = Math.min(2, devicePixelRatio || 1);
  const scale = Math.min(1, 8192 / (w * dpr));   // very wide clips: a slightly coarser drawing
  cv.width = Math.max(1, Math.round(w * dpr * scale));
  cv.height = Math.round(h * dpr);
  const g = cv.getContext("2d");
  g.fillStyle = document.querySelector(".timeline").classList.contains("small") ? "rgba(47,111,94,.22)" : "rgba(47,111,94,.30)";
  // big timeline: the wave sits in the lower part, under the clip's words; small timeline: full height
  const small = document.querySelector(".timeline").classList.contains("small");
  const W = cv.width, H = cv.height, mid = small ? H / 2 : H * 0.66, room = small ? H * 0.46 : H * 0.3;
  const bar = Math.max(1, Math.round(2 * dpr * scale));
  const perPx = (b - a) / W, step = state.waveStep, n = state.wave.length;
  for (let x = 0; x < W; x += bar) {
    const t0 = a + x * perPx, t1 = a + (x + bar) * perPx;
    let k0 = Math.floor(t0 / step), k1 = Math.max(k0 + 1, Math.ceil(t1 / step));
    let v = 0;
    for (let k = Math.max(0, k0); k < Math.min(n, k1); k++) if (state.wave[k] > v) v = state.wave[k];
    const half = Math.max(0.5, (v / 255) * room);
    g.fillRect(x, mid - half, Math.max(1, bar - Math.max(1, Math.round(dpr * scale * 0.6))), half * 2);
  }
}
const waveWatch = new IntersectionObserver((seen) => {
  for (const e of seen) {
    const cv = e.target;
    if (e.isIntersecting) drawWave(cv, +cv.dataset.a, +cv.dataset.b);
    else { cv.width = 0; cv.height = 0; }
  }
}, { root: $("track"), rootMargin: "0px 400px" });
// where a time in the finished video is on the timeline (in pixels from its left end), and back
function timeToX(T) {
  const at = locate(T);
  const c = at && $("lane").querySelectorAll(".clip")[at.i];
  if (!c) return 0;
  const d = state.plan.pieces[at.i].end - state.plan.pieces[at.i].start;
  return c.offsetLeft + Math.min(1, Math.max(0, at.into / d)) * c.offsetWidth;
}
function xToTime(x) {
  const clips = [...$("lane").querySelectorAll(".clip")];
  const offs = offsets();
  for (let k = 0; k < clips.length; k++) {
    const c = clips[k], d = state.plan.pieces[k].end - state.plan.pieces[k].start;
    if (x < c.offsetLeft) return offs[k];
    if (x <= c.offsetLeft + c.offsetWidth) return offs[k] + d * (x - c.offsetLeft) / c.offsetWidth;
  }
  return state.plan.total;
}
// zoom the timeline in or out, keeping the time under `screenX` (or the red line) where it is
function setZoom(z, screenX = null) {
  const track = $("track"), r = track.getBoundingClientRect();
  const sx = screenX === null ? timeToX(state.head) - track.scrollLeft : screenX - r.left;
  const T = screenX === null ? state.head : xToTime(sx + track.scrollLeft);
  state.zoom = Math.max(1, z);
  renderTimeline();
  track.scrollLeft = Math.max(0, timeToX(T) - sx);
}
$("zoom-in").onclick = () => setZoom(state.zoom * 1.6);
$("zoom-out").onclick = () => setZoom(state.zoom / 1.6);
$("zoom-fit").onclick = () => setZoom(1);
$("track").addEventListener("wheel", (e) => {
  if (!e.ctrlKey) return;   // Ctrl + mouse wheel zooms; the wheel alone scrolls as usual
  e.preventDefault();
  setZoom(state.zoom * Math.pow(1.0015, -e.deltaY), e.clientX);
}, { passive: false });

// ---- the red line ----
function drawHead(scroll = false) {
  const total = state.plan.total;
  state.head = Math.min(Math.max(0, state.head || 0), total);
  $("tl-time").textContent = `${clock(state.head)} / ${clock(total)}`;
  drawCaption(state.head);
  drawTall();
  const at = locate(state.head);
  const clips = $("lane").querySelectorAll(".clip");
  const c = at && clips[at.i];
  if (!c) { $("playhead").hidden = true; return; }
  const p = state.plan.pieces[at.i];
  const frac = Math.min(1, Math.max(0, at.into / (p.end - p.start)));
  const x = c.offsetLeft + frac * c.offsetWidth;
  $("playhead").hidden = false;
  $("playhead").style.left = `${x}px`;
  if (scroll) keepInView(x);
}
// scroll the timeline so the red line can be seen (it stays a little way in from the edges)
function keepInView(x) {
  const track = $("track"), m = Math.min(80, track.clientWidth / 4);
  if (x < track.scrollLeft + m) track.scrollLeft = Math.max(0, x - m);
  else if (x > track.scrollLeft + track.clientWidth - m) track.scrollLeft = x - track.clientWidth + m;
}
function followPlayhead(i, into = 0) {
  $("lane").querySelectorAll(".clip").forEach((c, k) => c.classList.toggle("now", k === i));
  state.head = offsets()[i] + into;
  drawHead(true);
}
// show the picture at the red line, without playing
function showFrame() {
  const at = locate(state.head);
  if (!at) return;
  const seg = clipSegs(at.i, at.i + 1)[0];
  const m = players().find((x) => x.classList.contains("active")) || players()[0];
  frame(m, seg, at.src);
  m.currentTime = at.src;
}
function seekTo(T, scroll = true) {
  if (play.segs) stopPlaying();
  state.head = T;
  drawHead(scroll);
  showFrame();
}
function seekFromX(clientX) {
  const track = $("track");
  seekTo(xToTime(clientX - track.getBoundingClientRect().left + track.scrollLeft), false);
}
const seek = { on: false };
for (const id of ["ruler", "ph-knob"]) {
  $(id).addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    e.stopPropagation(); e.preventDefault();
    seek.on = true;
    edge.x = e.clientX;
    seekFromX(e.clientX);
    edgeScroll();
  });
}
// While you drag the red line (or a box) to the left or right edge of the timeline, it scrolls by
// itself, faster the further out you go, so you can reach the start or the end of a long video.
const edge = { x: 0, raf: 0 };
function edgeScroll() {
  if (edge.raf) return;
  const step = () => {
    edge.raf = 0;
    if (!seek.on && !lasso.on) return;
    const track = $("track"), r = track.getBoundingClientRect();
    const zone = 50;
    let v = 0;
    if (edge.x < r.left + zone) v = -Math.min(30, (r.left + zone - edge.x) / 4 + 2);
    else if (edge.x > r.right - zone) v = Math.min(30, (edge.x - (r.right - zone)) / 4 + 2);
    if (v) {
      const before = track.scrollLeft;
      track.scrollLeft += v;
      if (track.scrollLeft !== before) { if (seek.on) seekFromX(edge.x); else lassoMove(); }
      else if (seek.on) seekFromX(edge.x); // already at the very start or end: go right to it
    }
    edge.raf = requestAnimationFrame(step);
  };
  edge.raf = requestAnimationFrame(step);
}
function afterPick() {
  stopPlaying();
  renderTimeline();
  render();
  const row = document.querySelector(".row.picked");
  if (row) row.scrollIntoView({ block: "nearest", behavior: "smooth" });
}
function selectClip(i, e = {}) {
  if (e.ctrlKey || e.metaKey) {
    state.picked.has(i) ? state.picked.delete(i) : state.picked.add(i);
    state.anchor = i;
  } else if (e.shiftKey && state.anchor !== null) {
    const [a, b] = [Math.min(state.anchor, i), Math.max(state.anchor, i)];
    state.picked = new Set(Array.from({ length: b - a + 1 }, (_, k) => a + k));
  } else {
    const only = state.picked.size === 1 && state.picked.has(i);
    state.picked = only ? new Set() : new Set([i]);
    state.anchor = only ? null : i;
  }
  afterPick();
}
function clearPicked() { state.picked = new Set(); state.anchor = null; afterPick(); }

// ---- trimming a clip by dragging its edge ----
const trim = { on: false };
function startTrim(e, i, side) {
  if (e.button !== 0) return;
  e.stopPropagation(); e.preventDefault();
  stopPlaying();
  const ps = state.plan.pieces, p = ps[i], prev = ps[i - 1], next = ps[i + 1];
  // the edge can go back out as far as the app first kept it (or the next part of a split clip)
  const lim = side === "l"
    ? [prev && prev.base[0] === p.base[0] ? prev.end : p.base[0], p.end - 0.3]
    : [p.start + 0.3, next && next.base[0] === p.base[0] ? next.start : p.base[1]];
  const edge0 = side === "l" ? p.start : p.end;
  Object.assign(trim, { on: true, i, side, x0: e.clientX, edge0, edge: edge0, lim, grip: e.target,
    clip: e.target.parentElement, w0: e.target.parentElement.offsetWidth });
  e.target.classList.add("dragging");
  const tip = el("div", "trim-tip");
  tip.id = "trim-tip";
  document.body.appendChild(tip);
}
function moveTrim(e) {
  const d = (e.clientX - trim.x0) / state.pxPerSec;
  trim.edge = Math.min(trim.lim[1], Math.max(trim.lim[0], trim.edge0 + d));
  const change = trim.edge - trim.edge0;
  trim.clip.style.width = `${Math.max(24, trim.w0 + (trim.side === "l" ? -change : change) * state.pxPerSec)}px`;
  const cv = trim.clip.querySelector("canvas.wave");
  if (cv) {   // show the sound of the new range, so you can see where the words start and stop
    const pp = state.plan.pieces[trim.i];
    drawWave(cv, trim.side === "l" ? trim.edge : pp.start, trim.side === "l" ? pp.end : trim.edge);
  }
  const tip = $("trim-tip");
  const p = state.plan.pieces[trim.i];
  const len = trim.side === "l" ? p.end - trim.edge : trim.edge - p.start;
  tip.textContent = `${change > 0 === (trim.side === "l") ? "Cutting" : "Keeping"} ${Math.abs(change).toFixed(1)} s · clip is now ${len.toFixed(1)} s`;
  tip.style.left = `${e.clientX + 12}px`;
  tip.style.top = `${e.clientY - 36}px`;
  const m = players().find((x) => x.classList.contains("active")) || players()[0];
  m.currentTime = trim.edge; // show the picture right at the new edge
}
function endTrim() {
  trim.on = false;
  trim.grip.classList.remove("dragging");
  if ($("trim-tip")) $("trim-tip").remove();
  const { i, side, edge0, edge } = trim;
  if (Math.abs(edge - edge0) < 0.02) { renderTimeline(); return; }
  remember([i]);
  if (side === "l") edge > edge0 ? addRemoved(edge0, edge) : unremove(edge, edge0);
  else edge < edge0 ? addRemoved(edge, edge0) : unremove(edge0, edge);
  state.picked = new Set([i]);
  state.anchor = i;
  changed();
}
function addRemoved(a, b) {
  const all = [...state.edits.removed, [a, b]].sort((x, y) => x[0] - y[0]);
  const merged = [];
  for (const [s, e] of all) {
    const last = merged[merged.length - 1];
    if (last && s <= last[1] + 1e-4) last[1] = Math.max(last[1], e); else merged.push([s, e]);
  }
  state.edits.removed = merged;
}
function unremove(a, b) {
  const out = [];
  for (const [s, e] of state.edits.removed) {
    if (e <= a || s >= b) { out.push([s, e]); continue; }
    if (s < a) out.push([s, a]);
    if (e > b) out.push([b, e]);
  }
  state.edits.removed = out;
}
function splitHere() {
  const at = locate(state.head);
  if (!at) return;
  const p = state.plan.pieces[at.i];
  if (at.src < p.start + 0.15 || at.src > p.end - 0.15) {
    toast("Move the red line into the middle of a clip to split it.");
    return;
  }
  stopPlaying();
  remember([at.i]);
  state.edits.splits.push(Math.round(at.src * 1000) / 1000);
  state.picked = new Set([at.i + 1]);
  state.anchor = at.i + 1;
  toast("Clip split in two. Choose a part and press Delete to cut it out.");
  changed();
}

// Press and drag anywhere on the timeline except the red line's strip (best: the dotted strip above
// the clips) to choose several clips at once. Every clip the box reaches from left to right is
// chosen; how high or low you drag doesn't matter.
const lasso = { on: false, down: false, x0: 0, cx0: 0, cy0: 0, base: null, justDid: false };
$("track").addEventListener("mousedown", (e) => {
  if (e.button !== 0) return;
  const r = $("track").getBoundingClientRect();
  // the scroll bar at the bottom of the timeline is not for drawing a box
  if (e.clientY > r.top + $("track").clientHeight) return;
  e.preventDefault();
  Object.assign(lasso, { on: false, down: true, x0: e.clientX - r.left + $("track").scrollLeft, cx0: e.clientX, cy0: e.clientY,
    base: (e.ctrlKey || e.metaKey) ? new Set(state.picked) : new Set(), justDid: false });
  edge.x = e.clientX;
});
function lassoMove() {
  const track = $("track"), r = track.getBoundingClientRect(), lane = $("lane");
  const x = edge.x - r.left + track.scrollLeft;
  const left = Math.max(0, Math.min(x, lasso.x0)), right = Math.min(track.scrollWidth, Math.max(x, lasso.x0));
  const top = $("band").offsetTop, bottom = lane.offsetTop + lane.offsetHeight;
  Object.assign($("lasso").style, { left: `${left}px`, width: `${right - left}px`, top: `${top}px`, height: `${bottom - top}px` });
  $("lasso").hidden = false;
  const picked = new Set(lasso.base);
  lane.querySelectorAll(".clip").forEach((c) => {
    const touches = c.offsetLeft < right && c.offsetLeft + c.offsetWidth > left;
    c.classList.toggle("selected", touches || picked.has(+c.dataset.clip));
    if (touches) picked.add(+c.dataset.clip);
  });
  lasso.picked = picked;
}
document.addEventListener("mousemove", (e) => {
  if (trim.on) return moveTrim(e);
  if (seek.on) { edge.x = e.clientX; return seekFromX(e.clientX); }
  if (!lasso.down) return;
  if (!(e.buttons & 1)) { lasso.down = false; lasso.on = false; $("lasso").hidden = true; return; } // let go outside the window
  edge.x = e.clientX;
  if (!lasso.on && Math.hypot(e.clientX - lasso.cx0, e.clientY - lasso.cy0) < 6) return;
  if (!lasso.on) { lasso.on = true; edgeScroll(); }
  lassoMove();
});
document.addEventListener("mouseup", () => {
  if (trim.on) return endTrim();
  if (seek.on) { seek.on = false; drawHead(true); return; }
  if (!lasso.down) return;
  lasso.down = false;
  $("lasso").hidden = true;
  if (!lasso.on) return;
  lasso.on = false;
  lasso.justDid = true; // the click that follows the drag is not a click on a clip
  setTimeout(() => { lasso.justDid = false; }, 0);
  state.picked = lasso.picked || new Set();
  state.anchor = pickedList()[0] ?? null;
  afterPick();
});
// a click on the empty part of the timeline chooses nothing
$("track").addEventListener("click", (e) => {
  if ([$("track"), $("lane"), $("band")].includes(e.target) && !lasso.justDid && state.picked.size) clearPicked();
});

let toastTimer = null;
let toastAction = null;
function toast(text, action = null) {
  // action: [button label, what it does]; without one the button is Undo; "none": just the message
  toastAction = action === "none" ? null : action;
  $("toast-undo").hidden = action === "none";
  $("toast-undo").textContent = toastAction ? toastAction[0] : "↶ Undo";
  $("toast-text").textContent = text;
  $("toast").hidden = false;
  placeToast();
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").hidden = true; }, action ? 15000 : 10000);
}
// just above the timeline, however tall it is (called again whenever the timeline changes size)
function placeToast() {
  if ($("toast").hidden) return;
  const tl = document.querySelector(".timeline").getBoundingClientRect();
  $("toast").style.bottom = `${Math.max(20, innerHeight - tl.top + 14)}px`;
}
// Every change on the timeline (delete, trim, split, delete for good) is one Undo step.
function remember(clips) {
  state.undo.push({ clips, snap: JSON.parse(JSON.stringify({ sel: state.sel, edits: state.edits, looks: state.looks, fixes: state.fixes })) });
}
function deleteClips() {
  const picked = pickedList();
  if (!picked.length) return;
  stopPlaying();
  remember(picked);
  for (const i of picked) {
    const p = state.plan.pieces[i];
    // a whole line goes (and can be brought back from the list); part of a clip is cut out
    if (p.whole) for (const id of p.lines) state.sel[id].kept = false;
    else addRemoved(p.start, p.end);
  }
  toast(picked.length === 1 ? `Clip ${picked[0] + 1} deleted. The clips either side are joined up.`
    : `${picked.length} clips deleted. The clips either side are joined up.`);
  // keep one clip chosen (the one that moved into the gap), so you can keep deleting with the Delete key
  const left = state.plan.pieces.length - picked.length;
  const next = Math.min(picked[0], left - 1);
  state.picked = next >= 0 ? new Set([next]) : new Set();
  state.anchor = next >= 0 ? next : null;
  changed();
}
function deleteForGood(id) {
  stopPlaying();
  remember([]);
  Object.assign(state.sel[id], { kept: false, gone: true });
  toast("Line deleted for good.");
  changed();
}
function undoDelete() {
  const last = state.undo.pop();
  if (!last) return;
  state.sel = last.snap.sel;
  state.edits = last.snap.edits;
  state.looks = last.snap.looks || {};
  state.fixes = last.snap.fixes || {};
  state.picked = new Set(last.clips);
  state.anchor = last.clips[0] ?? null;
  $("toast").hidden = true;
  changed();
}
function openMenu(i, x, y) {
  stopPlaying();
  if (!state.picked.has(i)) { state.picked = new Set([i]); state.anchor = i; }
  renderTimeline();
  render();
  const n = state.picked.size;
  $("ctx-play").textContent = n === 1 ? "▶ Play this clip" : `▶ Play these ${n} clips`;
  $("ctx-delete").textContent = n === 1 ? "✕ Delete this clip" : `✕ Delete ${n} clips`;
  const m = $("ctx");
  $("ctx-undo").disabled = !state.undo.length;
  m.hidden = false;
  if ($("look-pick").options.length < 2) fillLookPicker();
  showLookTools();
  m.style.left = `${Math.max(8, Math.min(x, innerWidth - m.offsetWidth - 8))}px`;
  m.style.top = `${Math.max(8, Math.min(y, innerHeight - m.offsetHeight - 8))}px`;
}
const closeMenu = () => {
  // let go of the keyboard too, so the space bar, Ctrl+Z etc. work again straight away
  if ($("ctx").contains(document.activeElement)) document.activeElement.blur();
  $("ctx").hidden = true;
};
// The menu's Zoom section works the same as the zoom tools beside the video (which show the clips
// the menu was opened on): the same list of looks, and the same depth slider.
function syncMenuZoom() {
  if ($("ctx").hidden) return;
  const from = $("look-pick"), to = $("ctx-look");
  if (to.options.length !== from.options.length) {
    to.innerHTML = "";
    for (const o of from.options) { const c = el("option", "", o.textContent); c.value = o.value; to.appendChild(c); }
  }
  [...from.options].forEach((o, k) => { to.options[k].hidden = o.hidden; to.options[k].disabled = o.disabled; });
  to.value = from.value;
  const n = state.picked.size;
  $("ctx-zoom-for").textContent = state.matched ? (n === 1 ? "Zoom for this clip (matched zooms on)" : `Zoom for these ${n} clips (matched)`)
    : n === 1 ? "Zoom for this clip" : `Zoom for these ${n} clips`;
  $("ctx-depth-label").textContent = state.matched ? "All close-ups" : "Depth";
  $("ctx-undo").disabled = !state.undo.length;
  $("ctx-depth").min = $("look-zoom").min;
  $("ctx-depth").value = $("look-zoom").value;
  $("ctx-depth-val").textContent = `${$("ctx-depth").value}%`;
  // the point the zoom moves toward
  const ts = lookTargets(), aimed = ts.filter((p) => (state.looks[p.key] || {}).face);
  const how = ts.length === 1 ? ts[0].face.how : aimed.length === ts.length ? "you" : aimed.length ? "mixed" : "auto";
  $("ctx-aim-note").textContent = {
    you: "Zooms toward the spot you chose.", found: "Zooms toward your face (found by the app).",
    guess: "No face found here, so it zooms toward the middle.", auto: "Zooms toward your face (found by the app).",
    mixed: "Some of these clips zoom toward a spot you chose.",
  }[how];
  $("ctx-aim-auto").hidden = !aimed.length;
}
$("ctx-aim").onclick = () => {
  closeMenu();
  setAiming(true);
  toast(state.picked.size === 1 ? "Click the spot in the picture the zoom should move toward."
    : `Click the spot in the picture the zooms on these ${state.picked.size} clips should move toward.`, "none");
};
$("ctx-aim-auto").onclick = () => setLooks((old) => ({ ...old, face: undefined }), "Back to aiming at your face automatically.");
$("ctx-look").onchange = () => {
  $("look-pick").value = $("ctx-look").value;
  $("look-pick").onchange();
};
$("ctx-depth").oninput = () => { $("ctx-depth-val").textContent = `${$("ctx-depth").value}%`; };
$("ctx-depth").onchange = () => {
  $("look-zoom").value = $("ctx-depth").value;
  $("look-zoom").onchange();
};
$("ctx").onclick = (e) => {
  const act = e.target.dataset && e.target.dataset.act;
  if (!act) return;
  closeMenu();
  if (act === "play") $("clip-play").click();
  if (act === "from") $("clip-from").click();
  if (act === "delete") deleteClips();
  if (act === "split") splitHere();
  if (act === "undo") undoDelete();
};
document.addEventListener("mousedown", (e) => { if (!$("ctx").contains(e.target)) closeMenu(); });
$("track").addEventListener("scroll", closeMenu);
$("toast-undo").onclick = () => { if (toastAction) { $("toast").hidden = true; toastAction[1](); } else undoDelete(); };
$("toast-close").onclick = () => { $("toast").hidden = true; };
// smaller / bigger timeline, remembered for next time
function setTimelineSmall(small) {
  document.querySelector(".timeline").classList.toggle("small", small);
  $("tl-size").textContent = small ? "▴ Bigger" : "▾ Smaller";
  $("tl-size").title = small ? "Make the timeline bigger again" : "Make the timeline smaller, to see more above it";
  store.set("tc-timeline-small", small ? "1" : "");
  if (state.data) renderTimeline();
  sizeVideo();
}
$("tl-size").onclick = () => setTimelineSmall(!document.querySelector(".timeline").classList.contains("small"));
// Drag the top edge of the timeline up to make it taller: the extra room goes above and below the
// clips (more space to start a box). Remembered for next time.
state.tlExtra = 0;
function setTimelineExtra(px, save = true) {
  const review = $("review"), tl = document.querySelector(".timeline");
  px = Math.max(0, Math.round(px));
  if (review.clientHeight) {
    // always leave the video and the list at least 220 pixels
    const base = tl.offsetHeight - (tl.classList.contains("small") ? 0 : state.tlExtra);
    px = Math.min(px, Math.max(0, review.clientHeight - 44 - 220 - base));
  }
  state.tlExtra = px;
  review.style.setProperty("--tl-extra", `${px}px`);
  placeToast();
  if (save) { store.set("tc-timeline-extra", String(px)); }
  sizeVideo();
}
const tlDrag = { on: false };
$("tl-grip").addEventListener("mousedown", (e) => {
  if (e.button !== 0) return;
  e.preventDefault();
  if (document.querySelector(".timeline").classList.contains("small")) setTimelineSmall(false);
  Object.assign(tlDrag, { on: true, y0: e.clientY, extra0: state.tlExtra });
  $("tl-grip").classList.add("dragging");
});
document.addEventListener("mousemove", (e) => { if (tlDrag.on) setTimelineExtra(tlDrag.extra0 + (tlDrag.y0 - e.clientY), false); });
document.addEventListener("mouseup", () => {
  if (!tlDrag.on) return;
  tlDrag.on = false;
  $("tl-grip").classList.remove("dragging");
  setTimelineExtra(state.tlExtra);
});
async function refreshPlan() {
  clearTimeout(planTimer);
  state.plan = await api().plan(state.sel, state.gap, { edits: state.edits, looks: state.looks });
  state.picked = new Set(pickedList());
  return state.plan;
}

// ---------- clear, even voice ----------
// The export does it properly in FFmpeg (voice.py). The preview plays the sound through the same
// kind of filters in the window: rumble filter, compressor, and the volume change the export will make.
const sound = { ctx: null, dry: null, wet: null, level: null };
function soundGraph() {
  if (sound.ctx) return sound;
  const ctx = new AudioContext();
  const hp = ctx.createBiquadFilter(); hp.type = "highpass"; hp.frequency.value = 80;
  const comp = ctx.createDynamicsCompressor();
  comp.threshold.value = -20; comp.ratio.value = 3; comp.attack.value = 0.010; comp.release.value = 0.200; comp.knee.value = 6;
  const level = ctx.createGain();
  const limit = ctx.createDynamicsCompressor();
  limit.threshold.value = -1; limit.ratio.value = 20; limit.attack.value = 0.002; limit.release.value = 0.1; limit.knee.value = 0;
  const dry = ctx.createGain(), wet = ctx.createGain();
  hp.connect(comp); comp.connect(level); level.connect(limit); limit.connect(wet);
  dry.connect(ctx.destination); wet.connect(ctx.destination);
  for (const id of ["video", "video2", "audio", "audio2"]) {
    const src = ctx.createMediaElementSource($(id));
    src.connect(dry); src.connect(hp);
  }
  Object.assign(sound, { ctx, dry, wet, level });
  return sound;
}
function setVoicePreview(on, gainDb = 0) {
  const g = soundGraph();
  g.ctx.resume();
  g.level.gain.value = 2 * 10 ** (gainDb / 20);  // the export's makeup (x2), then its loudness change
  g.dry.gain.value = on ? 0 : 1;
  g.wet.gain.value = on ? 1 : 0;
}
$("voice").onchange = async () => {
  const on = $("voice").checked;
  state.voice = on;
  saveSoon();
  if (!on) { setVoicePreview(false); $("voice-note").textContent = "Off: your sound is kept exactly as recorded."; return; }
  setVoicePreview(true, 0);
  $("voice-note").textContent = "Measuring your voice…";
  const r = await api().voice_gain(state.sel, state.gap, { edits: state.edits });
  if (!state.voice) return;
  if (r.error) { $("voice-note").textContent = r.error; return; }
  setVoicePreview(true, r.gain);
  state.voiceGain = r.gain;
  $("voice-note").textContent = `On: ${r.gain >= 0 ? "about " + Math.round(r.gain) + " dB louder" : "about " + Math.round(-r.gain) + " dB quieter"}, evened out, rumble and hiss taken out. Press Play to hear it.`;
};

// ---------- upright copy ----------
// The same sums as export.upright_size() and face_on_screen(): the 9:16 window, centred on the face.
function drawTall() {
  const box = $("tall");
  if (!state.upright || !state.data) { box.hidden = true; return; }
  const at = locate(state.head);
  const p = at && state.plan.pieces[at.i];
  const W = state.data.width, H = state.data.height;
  const cw = Math.floor(Math.floor((H - (H % 2)) * 9 / 16) / 2) * 2;
  let fx = p && p.face ? p.face.x : 0.5;
  const look = p && p.look;
  if (look && !(look.z0 === 1 && look.z1 === 1)) {   // export.face_on_screen()
    const drift = (look.ax1 ?? look.ax) !== look.ax;
    const z = drift ? look.depth : look.z1, ax = (look.ax + (look.ax1 ?? look.ax)) / 2;
    fx = (fx - ax * (1 - 1 / z)) * z;
  }
  const x = Math.min(Math.max(fx * W - cw / 2, 0), W - cw);
  box.querySelector(".tall-l").style.width = `${(x / W) * 100}%`;
  box.querySelector(".tall-r").style.width = `${((W - cw - x) / W) * 100}%`;
  box.hidden = false;
}
$("upright").onchange = () => { state.upright = $("upright").checked; drawTall(); saveSoon(); };

// ---------- captions ----------
// captions.py works out the timing and the layout (in pixels of the finished video); this draws
// them over the preview with the same fonts and sizes, so the preview matches the export.
async function captionSetup() {
  if (state.capSetup) return state.capSetup;
  const setup = await api().caption_setup();
  const css = Object.entries(setup.fonts).map(([name, url]) =>
    `@font-face { font-family: "TC ${name}"; src: url("${url}"); font-display: block; }`).join("\n");
  const tag = el("style"); tag.textContent = css; document.head.appendChild(tag);
  await Promise.all(Object.keys(setup.fonts).map((n) => document.fonts.load(`40px "TC ${n}"`).catch(() => null)));
  const pick = $("cap-font");
  pick.innerHTML = "";
  for (const name of Object.keys(setup.fonts)) {
    const o = el("option", "", name); o.value = name; o.style.fontFamily = `"TC ${name}"`; pick.appendChild(o);
  }
  state.capSetup = setup;
  return setup;
}
function capOptions() {
  const base = state.capSetup.styles[state.cap.style];
  return { ...base, ...state.cap };
}
function showCapTools() {
  const o = capOptions();
  document.querySelectorAll("#cap-style button").forEach((b) => b.classList.toggle("on", b.dataset.style === state.cap.style));
  $("cap-font").value = o.font;
  $("cap-size").value = o.size;
  $("cap-size-val").textContent = `${o.size}`;
  $("cap-color").value = o.color.toLowerCase();
  $("cap-highlight").value = o.highlight.toLowerCase();
  $("cap-outline").value = o.outline.toLowerCase();
  $("cap-pos").value = o.position;
  $("cap-words").value = String(o.words);
}
async function refreshCaptions() {
  state.capData = await api().captions(state.sel, state.gap, { edits: state.edits, captions: state.cap, fixes: state.fixes });
  drawCaption(state.head);
}
function capText(t, o) {
  if (!o.upper) return t;
  return t.toUpperCase().replace(/[,.;:]+(?=\s|$)/g, "");
}
function drawCaption(T) {
  const box = $("caption");
  const d = state.capData;
  if (!state.cap.on || !d || !state.capSetup) { box.hidden = true; return; }
  const ev = d.events.find((e) => e.start <= T + 1e-3 && T < e.end);
  if (!ev) { box.hidden = true; return; }
  const o = d.options, lay = d.layout, m = state.capSetup.metrics[o.font];
  const scale = $("screenbox").clientHeight / d.height;
  const hexA = (hex, a) => { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };
  const light = o.highlight.toLowerCase() !== o.color.toLowerCase();
  let now = -1;
  ev.words.forEach((w, k) => { if (w.start <= T + 1e-3) now = k; });
  if (now < 0) now = 0;
  box.innerHTML = "";
  const inner = el("span", o.box ? "bx" : "");
  ev.words.forEach((w, k) => {
    const sp = el("span", "w", capText(w.text, o));
    if (light && k === now) sp.style.color = o.highlight;
    inner.appendChild(sp);
    if (k < ev.words.length - 1) inner.appendChild(document.createTextNode(" "));
  });
  box.appendChild(inner);
  Object.assign(box.style, {
    fontFamily: `"TC ${o.font}"`, fontSize: `${lay.size * m.em * scale}px`, lineHeight: `${lay.size * scale}px`,
    color: o.color, left: `${lay.margin_h * scale}px`, right: `${lay.margin_h * scale}px`,
    top: "", bottom: "", transform: "",
  });
  if (lay.align === 8) box.style.top = `${lay.margin_v * scale}px`;
  else if (lay.align === 5) { box.style.top = "50%"; box.style.transform = "translateY(-50%)"; }
  else box.style.bottom = `${lay.margin_v * scale}px`;
  const ow = lay.outline * scale;
  if (o.box) {
    Object.assign(inner.style, { background: hexA(o.outline, 0.62), padding: `${ow}px ${ow}px`, borderRadius: "2px" });
    box.querySelectorAll(".w").forEach((w) => { w.style.webkitTextStroke = ""; });
  } else {
    box.querySelectorAll(".w").forEach((w) => { w.style.webkitTextStroke = `${2 * ow}px ${o.outline}`; });
  }
  box.style.textShadow = lay.shadow ? `${lay.shadow * scale}px ${lay.shadow * scale}px 0 rgba(0,0,0,0.5)` : "";
  box.hidden = false;
}
function setCap(change) {
  Object.assign(state.cap, change);
  saveSoon();
  showCapTools();
  clearTimeout(capTimer);
  capTimer = setTimeout(refreshCaptions, 80);
}
let capTimer = null;
$("cap-on").onchange = async () => {
  await captionSetup();
  state.cap.on = $("cap-on").checked;
  saveSoon();
  $("cap-tools").hidden = !state.cap.on;
  showCapTools();
  if (state.cap.on) await refreshCaptions(); else drawCaption(state.head);
};
document.querySelectorAll("#cap-style button").forEach((b) => {
  // a style starts from its own look (your on/off and the style name are kept)
  b.onclick = () => { state.cap = { on: state.cap.on, style: b.dataset.style }; setCap({}); };
});
$("cap-font").onchange = () => setCap({ font: $("cap-font").value });
$("cap-size").oninput = () => setCap({ size: +$("cap-size").value });
for (const k of ["color", "highlight", "outline"]) {
  $(`cap-${k}`).oninput = () => {
    const v = $(`cap-${k}`).value.toUpperCase(), o = capOptions();
    // the highlight follows the text colour, unless you've picked a different one
    if (k === "color" && o.highlight.toUpperCase() === o.color.toUpperCase()) setCap({ color: v, highlight: v });
    else setCap({ [k]: v });
  };
}
$("cap-pos").onchange = () => setCap({ position: $("cap-pos").value });
$("cap-words").onchange = () => setCap({ words: +$("cap-words").value });
// correct the words of a line (for the captions and the .srt)
function editWords(textRow, key, current, heard) {
  const input = el("input", "text-input");
  input.value = current;
  textRow.replaceWith(input);
  input.focus();
  input.select();
  let done = false;
  const finish = (save) => {
    if (done) return;
    done = true;
    const text = input.value.trim();
    if (save && text && text !== current) {
      remember([]);
      if (text === heard) delete state.fixes[key]; else state.fixes[key] = text;
      changed();
    } else render();
  };
  input.onkeydown = (e) => {
    e.stopPropagation();
    if (e.key === "Enter") finish(true);
    if (e.key === "Escape") finish(false);
  };
  input.onblur = () => finish(true);
}

// ---------- camera moves ----------
// Looks are kept per clip (by the clip's key, which stays the same when other clips change).
// They apply to the chosen clips, or to every clip when none are chosen.
function lookTargets() {
  const picked = pickedList();
  const ps = state.plan.pieces;
  return (picked.length ? picked : ps.map((_, i) => i)).map((i) => ps[i]).filter(Boolean);
}
function setLooks(fn, note) {
  const targets = lookTargets();
  if (!targets.length) return;
  stopPlaying();
  remember(pickedList());
  for (const p of targets) {
    const old = state.looks[p.key] || {};
    const next = fn(old, p);
    if (next.look === "none" && !next.face) delete state.looks[p.key]; else state.looks[p.key] = next;
  }
  if (note) toast(note);
  changed();
}
function showLookTools() {
  const picked = pickedList(), ps = state.plan.pieces;
  $("look-for").textContent = !ps.length ? "" : picked.length === 1 ? `Clip ${picked[0] + 1}:`
    : picked.length ? `The ${picked.length} chosen clips:` : "All clips (choose clips on the timeline to change just those):";
  const shown = picked.length ? ps[picked[0]] : ps[0];
  const choice = shown ? state.looks[shown.key] || {} : {};
  const same = lookTargets().every((p) => ((state.looks[p.key] || {}).look || "none") === (choice.look || "none"));
  for (const o of $("look-pick").options) if (o.value) o.hidden = state.matched ? !["none", "match"].includes(o.value) : o.value === "match" || o.value === "custom";
  $("zoom-label").textContent = state.matched ? "Close-ups" : "Zoom depth";
  if (state.matched) {
    const kind = (c) => (!c || !c.look || c.look === "none" ? "none" : isMatched(c) ? "match" : "other");
    const kinds = new Set(lookTargets().map((p) => kind(state.looks[p.key])));
    $("look-pick").value = kinds.size === 1 && !kinds.has("other") ? [...kinds][0] : "";
    $("look-zoom").min = 105;
    $("look-zoom").value = Math.round(state.matchZoom * 100);
  } else {
    $("look-pick").value = same ? (choice.look || "none") : "";
    const z = shown && shown.look ? (shown.look.depth ?? Math.max(shown.look.z0, shown.look.z1)) : 1;
    $("look-zoom").min = 100;
    $("look-zoom").value = Math.round((choice.look === "custom" ? choice.zoom : z) * 100);
  }
  $("look-zoom-val").textContent = `${$("look-zoom").value}%`;
  syncMenuZoom();
  // the face point of one chosen clip
  const one = picked.length === 1 ? ps[picked[0]] : null;
  $("aim-auto").hidden = !(one && state.looks[one.key] && state.looks[one.key].face) &&
    !(!picked.length && Object.values(state.looks).some((c) => c.face));
  const dot = $("face-dot");
  dot.hidden = !one || state.aiming;
  if (one) {
    dot.style.left = `${one.face.x * 100}%`;
    dot.style.top = `${one.face.y * 100}%`;
    dot.classList.toggle("you", one.face.how === "you");
    dot.title = { you: "You aimed here", found: "The app found your face here", guess: "No face found, so the zooms aim here" }[one.face.how];
    $("aim-note").textContent = { you: "Aimed by you.", found: "Aimed at your face.", guess: "No face found; aiming at the middle." }[one.face.how];
  } else $("aim-note").textContent = "";
}
async function fillLookPicker() {
  const list = await api().looks();
  const pick = $("look-pick");
  pick.innerHTML = "";
  const mixed = el("option", "", "(mixed)");
  mixed.value = ""; mixed.disabled = true; mixed.hidden = true;
  pick.appendChild(mixed);
  for (const { name, label } of list) {
    const o = el("option", "", label);
    o.value = name;
    pick.appendChild(o);
  }
  const custom = el("option", "", "Your own zoom (slider)");
  custom.value = "custom"; custom.disabled = true; custom.hidden = true;
  pick.appendChild(custom);
  const match = el("option", "", "Close-up (the matched zoom)");
  match.value = "match"; match.hidden = true;
  pick.appendChild(match);
  showLookTools();
}
// "Keep zooms matched": every clip is either as filmed or the one close-up, all at state.matchZoom
const matchedLook = () => ({ look: "custom", zoom: state.matchZoom });
const isMatched = (c) => c && c.look === "custom" && Math.abs(c.zoom - state.matchZoom) < 1e-6;
function zoomedClips() {
  return state.plan.pieces.filter((p) => { const c = state.looks[p.key]; return c && c.look && c.look !== "none"; });
}
function matchAll() {
  for (const p of zoomedClips()) state.looks[p.key] = { ...state.looks[p.key], ...matchedLook() };
}
$("matched").onchange = () => {
  state.matched = $("matched").checked;
  store.set("tc-matched", state.matched ? "1" : "");
  saveSoon();
  if (state.matched && state.data && zoomedClips().length) {
    stopPlaying();
    remember([]);
    matchAll();
    toast(`Every zoomed clip now uses the same close-up (${Math.round(state.matchZoom * 100)}%). Move the Close-ups slider to change them all at once.`);
    changed();
  } else showLookTools();
};

$("look-pick").onchange = () => {
  const name = $("look-pick").value;
  if (!name) return;
  if (name === "match") return setLooks((old) => ({ ...old, ...matchedLook() }));
  setLooks((old) => ({ ...old, look: name, zoom: undefined, depth: undefined }));
};
$("look-zoom").oninput = () => { $("look-zoom-val").textContent = `${$("look-zoom").value}%`; };
$("look-zoom").onchange = () => {
  const z = +$("look-zoom").value / 100;
  if (state.matched) {
    // one slider for every close-up (and for the chosen clips, if they're as filmed now)
    state.matchZoom = Math.max(1.05, z);
    store.set("tc-match-zoom", String(state.matchZoom));
    stopPlaying();
    remember(pickedList());
    matchAll();
    for (const i of pickedList()) { const p = state.plan.pieces[i]; state.looks[p.key] = { ...(state.looks[p.key] || {}), ...matchedLook() }; }
    return changed();
  }
  // a still zoom (or none yet): your own zoom; a camera move: how deep it goes
  setLooks((old) => (z <= 1 ? { ...old, look: "none", zoom: undefined, depth: undefined }
    : !old.look || old.look === "none" || old.look === "custom" ? { ...old, look: "custom", zoom: z, depth: undefined }
    : { ...old, depth: z, zoom: undefined }));
};
async function mixLooks() {
  const ps = state.plan.pieces;
  if (!ps.length) return;
  const names = await api().mix_looks(ps.map((p) => p.end - p.start), state.mixSeed, ps.map((p) => p.face.how !== "guess"), state.matched);
  stopPlaying();
  remember([]);
  ps.forEach((p, i) => {
    const old = state.looks[p.key] || {};
    if (names[i] === "none" && !old.face) delete state.looks[p.key];
    else if (names[i] !== "none" && state.matched) state.looks[p.key] = { ...old, ...matchedLook() };
    else state.looks[p.key] = { ...old, look: names[i], zoom: undefined, depth: undefined };
  });
  $("shuffle").hidden = false;
  const blind = ps.filter((p) => p.face.how === "guess").length;
  toast(blind === ps.length ? "Your face wasn't found in these clips, so they're left as filmed. Press 🎯 Aim at my face first, then Mix for me."
    : blind ? `Camera moves added. ${blind} clip${blind === 1 ? "" : "s"} where your face wasn't seen stay as filmed. Press ▶ Play to watch.`
    : "Every clip has a camera move. Press ▶ Play to watch it, or Shuffle for a different mix.");
  changed();
}
$("mix").onclick = () => mixLooks();
$("shuffle").onclick = () => { state.mixSeed += 1; mixLooks(); };
$("looks-reset").onclick = () => {
  stopPlaying();
  remember([]);
  for (const [k, c] of Object.entries(state.looks)) {
    if (c.face) state.looks[k] = { face: c.face, look: "none" }; else delete state.looks[k];
  }
  $("shuffle").hidden = true;
  toast("Every clip is back to as filmed.");
  changed();
};
// aim: click your face in the picture
function setAiming(on) {
  state.aiming = on;
  if (!on && $("toast-undo").hidden) $("toast").hidden = true;   // the "click the spot" message
  if (on) stopPlaying();
  $("screenbox").classList.toggle("aiming", on);
  $("aim-tip").hidden = !on;
  $("aim").textContent = on ? "Cancel" : "🎯 Aim at my face";
  if (on) {
    for (const m of players()) m.style.transform = "";
    $("screenbox").scrollIntoView({ block: "nearest" });
  }
  showLookTools();
}
$("aim").onclick = () => setAiming(!state.aiming);
$("screenbox").addEventListener("click", (e) => {
  if (!state.aiming) return;
  const r = $("screenbox").getBoundingClientRect();
  const x = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
  const y = Math.min(1, Math.max(0, (e.clientY - r.top) / r.height));
  setAiming(false);
  setLooks((old) => ({ look: "none", ...old, face: [+x.toFixed(4), +y.toFixed(4)] }),
    pickedList().length ? "Zooms on the chosen clips now aim there." : "Zooms on every clip now aim there.");
});
$("aim-auto").onclick = () => setLooks((old) => ({ ...old, face: undefined }));

// ---------- the video's size: drag the line beside it, or press Bigger ----------
// Normal: the video stays at the top while the settings scroll under it, so it leaves room for them.
// Bigger: the video gets the whole height of the left side (and as much width as it needs), and the
// settings are below it. Upright phone videos are limited by height, so that's what Bigger grows.
function videoRatio() {
  const v = $("video");
  return v.videoWidth ? v.videoWidth / v.videoHeight : state.data && state.data.width ? state.data.width / state.data.height : 16 / 9;
}
function maxVideoHeight() {
  const side = document.querySelector(".side");
  return state.bigVideo ? Math.max(200, side.clientHeight - 8)
    : Math.max(200, Math.min(innerHeight * 0.55, side.clientHeight - 150));
}
function fitVideo() {
  const box = $("screenbox"), side = document.querySelector(".side");
  if (!side || !side.clientWidth) return;
  const ar = videoRatio();
  const w = Math.min(side.clientWidth - 2, maxVideoHeight() * ar);
  box.style.aspectRatio = "auto";
  box.style.width = `${w}px`;
  box.style.height = `${w / ar}px`;
  if (state.data) drawCaption(state.head);
}
function setSideWidth(px, save = true) {
  px = Math.round(Math.min(Math.max(360, innerWidth - 560), Math.max(320, px)));
  $("review").style.setProperty("--side-w", `${px}px`);
  if (save && !state.bigVideo) { store.set("tc-side-w", String(px)); }
  fitVideo();
}
function normalWidth() {
  try { return parseInt(store.get("tc-side-w"), 10) || 420; } catch (e) { return 420; }
}
// the side gets just wide enough for the bigger video (the list keeps the rest)
function sizeVideo() {
  $("review").classList.toggle("big-video", !!state.bigVideo);
  $("grow").textContent = state.bigVideo ? "⤡ Smaller video" : "⤢ Bigger video";
  if (state.bigVideo && document.querySelector(".side").clientHeight) {
    setSideWidth(Math.max(normalWidth(), maxVideoHeight() * videoRatio() + 2), false);
  } else fitVideo();
}
$("grow").onclick = (e) => {
  e.stopPropagation(); // not a click on the picture (that's for aiming)
  state.bigVideo = !state.bigVideo;
  store.set("tc-big-video", state.bigVideo ? "1" : "");
  if (!state.bigVideo) setSideWidth(normalWidth(), false);
  sizeVideo();
};
const divider = { on: false };
$("divider").addEventListener("mousedown", (e) => {
  e.preventDefault();
  divider.on = true;
  $("divider").classList.add("dragging");
});
document.addEventListener("mousemove", (e) => {
  if (divider.on) setSideWidth(e.clientX - $("review").getBoundingClientRect().left - 20);
});
document.addEventListener("mouseup", () => {
  if (divider.on) { divider.on = false; $("divider").classList.remove("dragging"); }
});
// put your preferences in place (at start, and again once Python has read them from the file)
function applyPrefs() {
  state.matched = store.get("tc-matched") === "1";
  state.matchZoom = Math.min(2, Math.max(1.05, parseFloat(store.get("tc-match-zoom")) || 1.18));
  $("matched").checked = state.matched;
  state.bigVideo = store.get("tc-big-video") === "1";
  setSideWidth(normalWidth(), false);
  setTimelineSmall(store.get("tc-timeline-small") === "1");
  setTimelineExtra(parseInt(store.get("tc-timeline-extra"), 10) || 0, false);
  sizeVideo();
}
async function loadPrefs() {
  try {
    const saved = await api().load_prefs();
    for (const [k, v] of Object.entries(saved || {})) if (k.startsWith("tc-")) localStorage.setItem(k, v);
  } catch (e) { /* not important */ }
  applyPrefs();
  store.ready = true;
}
applyPrefs();

// ---------- your work is saved as you go ----------
// A second after each change the edit is kept on this computer (saved.py), so opening the same
// video again brings it back. Your settings (captions, clear voice, upright copy, matched zooms)
// are also remembered for the next new video. The pause is not: new videos start at 60 ms.
function editSnapshot() {
  return { id: state.data.id, sel: state.sel, gap: state.gap, edits: state.edits, looks: state.looks,
    fixes: state.fixes, head: state.head, mixSeed: state.mixSeed, ...currentSettings() };
}
function currentSettings() {
  return { cap: state.cap, voice: state.voice, upright: state.upright, matched: state.matched, matchZoom: state.matchZoom };
}
let saveTimer = null;
function saveSoon() {
  if (!state.data || !state.data.id || state.restoring) return;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveNow, 1000);
  store.set("tc-settings", JSON.stringify(currentSettings()));
}
async function saveNow() {
  clearTimeout(saveTimer);
  saveTimer = null;
  if (!state.data || !state.data.id) return;
  try { await api().save_edit(editSnapshot()); } catch (e) { /* not important */ }
}
async function flushSave() { if (saveTimer) await saveNow(); }
// put settings back (from a saved edit, or remembered from last time); the switches do their usual work
async function applySettings(o) {
  if (!o) return;
  state.matched = !!o.matched;
  $("matched").checked = state.matched;
  if (o.matchZoom) state.matchZoom = Math.min(2, Math.max(1.05, +o.matchZoom));
  state.upright = !!o.upright && state.data.width > state.data.height;
  $("upright").checked = state.upright;
  if (o.cap && o.cap.style) {
    state.cap = { ...o.cap };
    $("cap-on").checked = !!state.cap.on;
    if (state.cap.on) {
      await captionSetup();
      if (!state.capSetup.fonts[state.cap.font]) delete state.cap.font; // a font that isn't there any more
      $("cap-tools").hidden = false;
      showCapTools();
    } else $("cap-tools").hidden = true;
  }
  if (o.voice && !state.voice) { $("voice").checked = true; $("voice").onchange(); }
  showLookTools();
}
function rememberedSettings() {
  try { return JSON.parse(store.get("tc-settings") || "null"); } catch (e) { return null; }
}
// put a saved edit back over the app's own cut (only lines that are still there)
function restoreEdit(e) {
  for (const [id, v] of Object.entries(e.sel || {})) {
    const line = state.data.lines[id];
    if (!line || !state.sel[id] || !v) continue;
    state.sel[id] = { kept: !!v.kept, take: v.take >= 0 && v.take < line.takes.length ? v.take : state.sel[id].take,
      ...(v.gone ? { gone: true } : {}) };
  }
  state.edits = { removed: (e.edits && e.edits.removed) || [], splits: (e.edits && e.edits.splits) || [] };
  state.looks = e.looks || {};
  state.fixes = e.fixes || {};
  state.mixSeed = e.mixSeed || 0;
  state.pendingHead = e.head || 0;   // put back once the new clips are worked out
  if (e.gap) { $("gap").value = Math.round(e.gap * 1000); showGap(); }
}
function startOver() {
  dialog("Start over?", "Every cut, take, trim, zoom and word fix for this video goes back to how the app first cut it. " +
    "Your caption and voice settings stay. You can press Undo afterwards.", [
    ["Cancel", closeDialog],
    ["Start over", () => {
      closeDialog();
      stopPlaying();
      remember([]);
      state.sel = JSON.parse(JSON.stringify(state.defaults));
      state.edits = { removed: [], splits: [] };
      state.looks = {};
      state.fixes = {};
      state.picked = new Set(); state.anchor = null;
      $("shuffle").hidden = true;
      toast("Back to the app's own cut.");
      changed();
    }, true],
  ]);
}
$("start-over").onclick = startOver;
window.addEventListener("beforeunload", () => { if (saveTimer) saveNow(); });

// ---------- after any change ----------
let planTimer = null;
function changed() {
  stopPlaying();
  render();
  clearTimeout(planTimer);
  planTimer = setTimeout(updateSummary, 120);
  saveSoon();
}
async function updateSummary() {
  const plan = await refreshPlan();
  const restored = state.pendingHead != null;
  if (restored) { state.head = state.pendingHead; state.pendingHead = null; }
  const lines = state.data.lines.filter((l) => !state.sel[l.id].gone);
  const kept = lines.filter((l) => state.sel[l.id].kept).length;
  const check = lines.filter((l) => l.unsure.length && isDefault(l.id)).length;
  $("summary").innerHTML = "";
  $("summary").appendChild(el("div", "", `Finished video: about ${length(plan.total)} (the original is ${length(state.data.duration)}).`));
  $("summary").appendChild(el("div", "hint",
    `${kept} of ${lines.length} lines kept, in ${plan.pieces.length} clip${plan.pieces.length === 1 ? "" : "s"}.` +
    (check ? ` ${check} row${check === 1 ? "" : "s"} to check.` : "")));
  $("export").disabled = plan.pieces.length === 0;
  $("hear-gap").disabled = plan.pieces.length < 2;
  if (state.cap.on) await refreshCaptions();
  renderTimeline();
  render();
  if (restored) { drawHead(true); showFrame(); }
}

// ---------- called from Python ----------
window.TC = {
  fileChosen(path) {
    if (!path || !$("working").hidden) return; // still busy with the last one
    stopPlaying();
    flushSave();
    state.data = null;
    $("filename").textContent = path.split(/[\\/]/).pop();
    $("work-msg").textContent = "Opening the video…";
    $("work-bar").style.width = "0%";
    $("work-pct").textContent = "0%";
    show("working");
    api().start(path, $("script").value);
    checkPlayable();
  },
  progress(msg, frac) {
    $("work-msg").textContent = msg;
    $("work-bar").style.width = `${Math.round(frac * 100)}%`;
    $("work-pct").textContent = `${Math.round(frac * 100)}%`;
  },
  loaded(data) {
    state.data = data;
    state.wave = data.wave ? Uint8Array.from(atob(data.wave), (ch) => ch.charCodeAt(0)) : null;
    state.waveStep = data.wave_step || 0.02;
    state.zoom = 1;
    state.sel = {}; state.defaults = {}; state.open = new Set(); state.picked = new Set(); state.anchor = null; state.undo = [];
    state.edits = { removed: [], splits: [] }; state.head = 0; state.looks = {}; state.mixSeed = 0;
    state.fixes = {}; state.capData = null; state.upright = false; $("upright").checked = false;
    $("upright-box").hidden = !(data.width > data.height);
    if (state.voice) { $("voice").checked = false; state.voice = false; if (sound.ctx) setVoicePreview(false); }
    $("shuffle").hidden = true;
    for (const l of data.lines) {
      state.sel[l.id] = { kept: true, take: l.chosen };
      state.defaults[l.id] = { kept: true, take: l.chosen };
    }
    const back = data.saved_edit;
    $("gap").value = USUAL_MS; showGap();
    if (back) restoreEdit(back);
    if (state.mixSeed || Object.values(state.looks).some((c) => c.look && c.look !== "none")) $("shuffle").hidden = false;
    const stamp = `?t=${Date.now()}`;
    for (const id of ["audio", "audio2"]) $(id).src = "audio.wav" + stamp;
    if (state.preview === "making") {
      audioOnly("Getting the picture ready… You can already listen and edit.");
    } else {
      state.useAudio = false;
      $("screenbox").hidden = false;
      $("audio-note").hidden = true;
      const src = state.preview === "ready" ? "preview.mp4" : "video";
      for (const id of ["video", "video2"]) $(id).src = src + stamp;
    }
    const dot = data.name.lastIndexOf(".");
    $("export-hint").textContent =
      `When you're happy, press “Export finished video” at the top right. It's saved next to your original as “${data.name.slice(0, dot)} - cut${data.name.slice(dot)}”. Your original is never changed.`;
    show("review");
    setTimelineExtra(state.tlExtra, false);
    sizeVideo();
    if ($("look-pick").options.length < 2) fillLookPicker();
    if (!data.lines.length) {
      dialog("No speech found", "The app couldn't hear anyone speaking in this video.", [["OK", closeDialog, true]]);
    }
    state.restoring = true;   // don't save while putting things back
    changed();
    applySettings(back || rememberedSettings()).finally(() => {
      state.restoring = false;
      if (back) {
        const when = new Date((back.saved_at || 0) * 1000);
        const day = when.toDateString() === new Date().toDateString() ? "" : ` on ${when.toLocaleDateString([], { day: "numeric", month: "short" })}`;
        toast(`Welcome back: your edit from ${when.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}${day} is back.`,
          ["Start over", startOver]);
      }
      if (state.pendingHead == null) drawHead(true);
    });
  },
  error(msg) {
    if (!state.data) show("start");
    dialog("Something went wrong", msg, [["OK", closeDialog, true]]);
  },
  previewProgress(frac) {
    if (state.data && state.useAudio) {
      $("audio-note").textContent = `Getting the picture ready… ${Math.round(frac * 100)}%. You can already listen and edit.`;
    }
  },
  previewReady() {
    state.preview = "ready";
    if (!state.data) return; // still listening: loaded() will use the copy
    stopPlaying();
    state.useAudio = false;
    const stamp = `?t=${Date.now()}`;
    for (const id of ["video", "video2"]) $(id).src = "preview.mp4" + stamp;
    $("screenbox").hidden = false;
    $("audio-note").hidden = true;
  },
  previewFailed() {
    state.preview = "failed";
    if (state.data) audioOnly("This video can't be shown here, so you'll only hear the sound. The export is not affected.");
  },
  exportProgress(frac) {
    dialog("Making your finished video…", `${Math.round(frac * 100)}%`, [], frac);
  },
  exported(path, extra) {
    dialog("Done!", `Saved as:\n${path}` + (extra ? `\n\nUpright copy:\n${extra}` : ""), [
      ["Show in folder", () => api().show_in_folder(path)],
      ["Play it", () => api().open_file(path)],
      ["Close", closeDialog, true],
    ]);
  },
};

// ---------- buttons and settings ----------
$("choose").onclick = async () => TC.fileChosen(await api().pick_file());
$("again").onclick = () => { stopPlaying(); show("start"); $("filename").textContent = ""; };
const USUAL_MS = 60;
function showGap() {
  const ms = parseInt($("gap").value, 10);
  state.gap = ms / 1000;
  $("gap-val").textContent = `${ms} ms`;
  $("gap-note").textContent = ms === USUAL_MS ? "(the usual setting)"
    : ms < 40 ? "(very tight: press Hear this pause to check no word is clipped)" : "";
}
showGap();
$("gap").oninput = () => {
  showGap();
  saveSoon();
  stopPlaying();
  clearTimeout(planTimer);
  planTimer = setTimeout(updateSummary, 120);
};
// Hear the pause: the end of one clip and the start of the next, joined as they will be.
const HEAR = 2.0;
$("hear-gap").onclick = async () => {
  if (play.btn === $("hear-gap")) return stopPlaying();
  const pieces = (await refreshPlan()).pieces;
  renderTimeline();
  if (pieces.length < 2) return;
  const first = pickedList()[0];
  const i = first !== undefined ? Math.min(first, pieces.length - 2) : 0;
  const a = pieces[i], b = pieces[i + 1];
  const from = Math.max(a.start, a.end - HEAR);
  playSegments([
    { start: from, end: a.end, from: a.start, look: a.look, clip: i },
    { start: b.start, end: Math.min(b.end, b.start + HEAR), from: b.start, look: b.look, clip: i + 1 },
  ], $("hear-gap"), (k, into = 0) => followPlayhead(i + k, k === 0 ? into + from - a.start : into));
};
// Play carries on from the red line; pressing it again pauses there.
$("play-all").dataset.stop = "⏸ Pause";
$("play-all").onclick = () => {
  if (play.btn === $("play-all")) return stopPlaying();
  if (state.head >= state.plan.total - 0.05) state.head = 0;
  const at = locate(state.head);
  if (!at) return;
  const segs = clipSegs(at.i);
  segs[0].start = at.src;
  playSegments(segs, $("play-all"), (k, into) => followPlayhead(at.i + k, into));
};
$("to-start").onclick = () => seekTo(0);
function playOrPause() {
  if (play.segs) return stopPlaying();
  $("play-all").click();
}
$("split").onclick = splitHere;
$("clip-play").onclick = () => {
  if (play.btn === $("clip-play")) return stopPlaying();
  const picked = pickedList();
  if (!picked.length) return;
  const segs = picked.map((i) => clipSegs(i, i + 1)[0]);
  playSegments(segs, $("clip-play"), (k, into) => followPlayhead(picked[k], into));
};
$("clip-from").onclick = () => {
  if (play.btn === $("clip-from")) return stopPlaying();
  const i = pickedList()[0];
  if (i === undefined) return;
  playSegments(clipSegs(i), $("clip-from"), (k, into) => followPlayhead(i + k, into));
};
$("clip-delete").onclick = deleteClips;
$("clip-clear").onclick = clearPicked;
$("undo").onclick = undoDelete;
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { const open = !$("ctx").hidden; closeMenu(); if (!open && state.picked.size && !$("review").hidden) clearPicked(); }
  if ($("review").hidden || !$("overlay").hidden) return;
  if ($("ctx").contains(e.target)) return;   // using the menu's zoom list or slider: keys are theirs
  const typing = e.target.tagName === "TEXTAREA" ||
    (e.target.tagName === "INPUT" && !["range", "radio", "checkbox", "color", "button"].includes(e.target.type));
  if (typing) return;
  if (e.key === " ") {
    // whatever button or box was clicked last, the space bar plays and pauses (it doesn't press that button)
    e.preventDefault();
    if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
    if (!e.repeat) playOrPause();
    return;
  }
  if (e.key === "Home" || e.key === "End") { e.preventDefault(); seekTo(e.key === "Home" ? 0 : state.plan.total); }
  if ((e.key === "Delete" || e.key === "Backspace") && state.picked.size) { e.preventDefault(); deleteClips(); }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
    e.preventDefault();
    state.picked = new Set(state.plan.pieces.map((_, i) => i));
    state.anchor = 0;
    afterPick();
  }
  if (e.key.toLowerCase() === "s" && !e.ctrlKey && !e.metaKey) { e.preventDefault(); splitHere(); }
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
    e.preventDefault();
    seekTo(state.head + (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 1 : 0.1));
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undoDelete(); }
});
window.addEventListener("resize", () => { if (state.data) setTimelineExtra(state.tlExtra, false); sizeVideo(); if (state.data) renderTimeline(); });
$("export").onclick = () => {
  stopPlaying();
  dialog("Making your finished video…", "0%", [], 0);
  api().export(state.sel, state.gap, { edits: state.edits, looks: state.looks, voice: state.voice,
    captions: state.cap, fixes: state.fixes, upright: state.upright });
};

// ---------- updates ----------
const MB = (n) => `${Math.round(n / 1e6)} MB`;
function offerUpdate(info) {
  $("update-text").textContent = `Take Cutter ${info.latest} is ready (you have ${info.current}).`;
  $("update-bar").hidden = false;
}
function startUpdate() {
  const go = async () => {
    stopPlaying();
    await flushSave();
    dialog("Getting the update…", "", [["Cancel", () => api().cancel_update()]], 0);
    if (!(await api().update_now())) dialog("Please wait", "Take Cutter is busy right now. Try again when it has finished.", [["Close", closeDialog, true]]);
  };
  if (state.data) {
    dialog("Update now?", "Take Cutter will close, update, and open again by itself in about a minute.\n\n" +
      "Your edit is saved: open the same video again afterwards and it's all there.",
      [["Not now", closeDialog], ["Update now", go, true]]);
  } else go();
}
async function checkForUpdate() {
  const btn = $("check-update");
  btn.disabled = true; btn.textContent = "Checking…";
  const info = await api().check_update();
  btn.disabled = false; btn.textContent = "Check for updates";
  if (info.error) return dialog("Couldn't check", "Take Cutter couldn't reach GitHub. Check your internet and try again.", [["Close", closeDialog, true]]);
  if (!info.newer) return dialog("You're up to date", `You have the newest version (${info.current}).`, [["Close", closeDialog, true]]);
  offerUpdate(info);
  dialog(`Take Cutter ${info.latest} is ready`, `You have ${info.current}. The update is about ${MB(info.size)} and installs by itself.`,
    [["Later", closeDialog], ["What's new", () => api().open_update_page()], ["Update now", () => { closeDialog(); startUpdate(); }, true]]);
}
$("check-update").onclick = checkForUpdate;
$("update-now").onclick = startUpdate;
$("update-news").onclick = () => api().open_update_page();
$("update-later").onclick = () => { $("update-bar").hidden = true; };
Object.assign(window.TC, {
  updateReady: offerUpdate,
  updateProgress(got, size) {
    dialog("Getting the update…", `${MB(got)} of ${MB(size)}`, [["Cancel", () => api().cancel_update()]], got / size);
  },
  updateInstalling() {
    $("update-bar").hidden = true;
    dialog("Installing the update…", "Take Cutter will close now and open again by itself in about a minute.", []);
  },
  updateDownloaded(path) {  // only the developer copy ends here
    dialog("Update downloaded and checked", `This copy runs from the code, so it can't replace itself.\n${path}`, [["Close", closeDialog, true]]);
  },
  updateCancelled() { closeDialog(); },
  updateFailed(message) {
    dialog("The update didn't work", message, [["Download it myself", () => api().open_update_page()], ["Close", closeDialog, true]]);
  },
});
async function showVersion() {
  loadPrefs();
  const { version } = await api().about();
  $("version").textContent = `Take Cutter ${version}`;
}
if (window.pywebview && window.pywebview.api && window.pywebview.api.about) showVersion();
else window.addEventListener("pywebviewready", showVersion, { once: true });

// highlight the drop area while a file is dragged over the window (Python handles the actual drop)
let dragDepth = 0;
document.addEventListener("dragenter", () => { dragDepth++; $("drop").classList.add("over"); });
document.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("drop").classList.remove("over"); } });
document.addEventListener("drop", () => {
  dragDepth = 0;
  $("drop").classList.remove("over");
  if (!$("start").hidden) $("work-msg").textContent = "Opening the video…";
});

// Automatic screen test only: talk to Python over the local server instead of the app window.
if (new URLSearchParams(location.search).has("test")) {
  const call = (name) => async (...args) =>
    (await fetch(`api/${name}`, { method: "POST", body: JSON.stringify(args) })).json();
  window.pywebview = { api: new Proxy({}, { get: (_, name) => call(name) }) };
  showVersion();
  setInterval(async () => {
    for (const [fn, args] of await (await fetch("events")).json()) TC[fn](...args);
  }, 150);
}
