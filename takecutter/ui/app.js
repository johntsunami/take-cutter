// Take Cutter screen logic. Python does the work; this file only shows things and passes on clicks.
const $ = (id) => document.getElementById(id);
const api = () => window.pywebview.api;

const state = {
  data: null, sel: {}, defaults: {}, gap: 0.5, zoom: false, open: new Set(), useAudio: false,
  plan: { pieces: [], total: 0 }, picked: new Set(), anchor: null, undo: [],
};
const ZOOM = 1.08; // matches the export's "slight zoom"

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
  m.style.transform = seg.zoom ? `scale(${ZOOM})` : "";
}
function stopPlaying() {
  for (const m of players()) m.pause();
  if (play.btn) { play.btn.classList.remove("playing"); play.btn.textContent = play.btn.dataset.label || "▶"; }
  play.segs = null; play.btn = null;
  $("playhead").hidden = true;
  document.querySelectorAll(".clip.now").forEach((c) => c.classList.remove("now"));
}
function playSegments(segs, btn, onSeg) {
  stopPlaying();
  if (!segs.length) return;
  const [a, b] = players();
  Object.assign(play, { segs, i: 0, cur: 0, btn, onSeg });
  if (btn) { btn.dataset.label = btn.dataset.label || btn.textContent; btn.classList.add("playing"); btn.textContent = "■ Stop"; if (btn.classList.contains("play")) btn.textContent = "■"; }
  prepare(a, segs[0]);
  if (segs[1]) prepare(b, segs[1]);
  a.classList.add("active"); b.classList.remove("active");
  a.play();
  if (onSeg) onSeg(0);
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
      if (onSeg) onSeg(play.i);
      if (segs[play.i + 1]) prepare(m, segs[play.i + 1]);
    } else if (onSeg) onSeg(play.i, m.currentTime - seg.start);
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
$("video").addEventListener("loadedmetadata", () => {
  const v = $("video");
  if (v.videoWidth) $("screenbox").style.aspectRatio = `${v.videoWidth} / ${v.videoHeight}`;
});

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
    body.appendChild(el("div", "text", take.text));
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
// Shift+click = a range, drag across the track = everything the box touches.
function lineText(id) {
  const line = state.data.lines[id];
  return line.takes[state.sel[id].take].text;
}
function clipSegs(from = 0, to = state.plan.pieces.length) {
  return state.plan.pieces.slice(from, to).map((p, k) => ({
    start: p.start, end: p.end, zoom: state.zoom && (from + k) % 2 === 1, clip: from + k,
  }));
}
function pickedList() { return [...state.picked].filter((i) => i < state.plan.pieces.length).sort((a, b) => a - b); }
function renderTimeline() {
  const track = $("track");
  track.querySelectorAll(".clip").forEach((c) => c.remove());
  const pieces = state.plan.pieces;
  const usable = Math.max(300, track.clientWidth - 16 - pieces.length * 6);
  const pxPerSec = Math.min(140, Math.max(28, usable / Math.max(1, state.plan.total)));
  pieces.forEach((p, i) => {
    const c = el("div", "clip" + (state.picked.has(i) ? " selected" : "") + (state.zoom && i % 2 ? " zoomed" : ""));
    c.dataset.clip = i;
    c.style.width = `${Math.max(64, (p.end - p.start) * pxPerSec)}px`;
    c.title = p.lines.map(lineText).join(" ");
    c.appendChild(el("div", "clip-num", `${i + 1}`));
    c.appendChild(el("div", "clip-text", p.lines.map(lineText).join(" ")));
    c.appendChild(el("div", "clip-len", `${(p.end - p.start).toFixed(1)} s`));
    c.onclick = (e) => { if (!lasso.justDid) selectClip(i, e); };
    c.ondblclick = () => playSegments(clipSegs(i, i + 1), $("clip-play"), (k, into) => followPlayhead(i, into));
    c.oncontextmenu = (e) => { e.preventDefault(); openMenu(i, e.clientX, e.clientY); };
    track.appendChild(c);
  });
  $("tl-time").textContent = `0:00 / ${clock(state.plan.total)}`;
  $("undo").disabled = !state.undo.length;
  $("undo").textContent = state.undo.length > 1 ? `↶ Undo delete (${state.undo.length})` : "↶ Undo delete";
  $("play-all").disabled = !pieces.length;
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

// drag a box across the track to choose several clips at once
const lasso = { on: false, x0: 0, y0: 0, base: null, justDid: false };
$("track").addEventListener("mousedown", (e) => {
  if (e.button !== 0) return;
  const r = $("track").getBoundingClientRect();
  Object.assign(lasso, { on: false, down: true, x0: e.clientX - r.left + $("track").scrollLeft, y0: e.clientY - r.top,
    base: (e.ctrlKey || e.metaKey) ? new Set(state.picked) : new Set(), justDid: false });
});
document.addEventListener("mousemove", (e) => {
  if (!lasso.down) return;
  const track = $("track"), r = track.getBoundingClientRect();
  const x = e.clientX - r.left + track.scrollLeft, y = e.clientY - r.top;
  if (!lasso.on && Math.hypot(x - lasso.x0, y - lasso.y0) < 6) return;
  lasso.on = true;
  const left = Math.min(x, lasso.x0), right = Math.max(x, lasso.x0);
  const top = Math.min(y, lasso.y0), bottom = Math.max(y, lasso.y0);
  Object.assign($("lasso").style, { left: `${left}px`, width: `${right - left}px`, top: `${top}px`, height: `${bottom - top}px` });
  $("lasso").hidden = false;
  const picked = new Set(lasso.base);
  track.querySelectorAll(".clip").forEach((c) => {
    const touches = c.offsetLeft < right && c.offsetLeft + c.offsetWidth > left &&
      c.offsetTop < bottom && c.offsetTop + c.offsetHeight > top;
    c.classList.toggle("selected", touches || picked.has(+c.dataset.clip));
    if (touches) picked.add(+c.dataset.clip);
  });
  lasso.picked = picked;
  if (e.clientX > r.right - 30) track.scrollLeft += 12;
  if (e.clientX < r.left + 30) track.scrollLeft -= 12;
});
document.addEventListener("mouseup", () => {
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
// a click on the empty part of the track chooses nothing
$("track").addEventListener("click", (e) => {
  if (e.target === $("track") && !lasso.justDid && state.picked.size) clearPicked();
});

let toastTimer = null;
function toast(text) {
  $("toast-text").textContent = text;
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").hidden = true; }, 10000);
}
// Every delete (clips, or a line deleted for good) is one undo step holding the lines as they were.
function remember(clips, ids) {
  state.undo.push({ clips, lines: ids.map((id) => ({ id, ...state.sel[id] })) });
}
function deleteClips() {
  const picked = pickedList();
  if (!picked.length) return;
  stopPlaying();
  const ids = picked.flatMap((i) => state.plan.pieces[i].lines);
  remember(picked, ids);
  for (const id of ids) state.sel[id].kept = false;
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
  remember([], [id]);
  Object.assign(state.sel[id], { kept: false, gone: true });
  toast("Line deleted for good.");
  changed();
}
function undoDelete() {
  const last = state.undo.pop();
  if (!last) return;
  for (const s of last.lines) { const { id, ...rest } = s; state.sel[id] = { ...rest }; }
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
  m.style.left = `${Math.min(x, innerWidth - m.offsetWidth - 8)}px`;
  m.style.top = `${Math.min(y, innerHeight - m.offsetHeight - 8)}px`;
}
const closeMenu = () => { $("ctx").hidden = true; };
$("ctx").onclick = (e) => {
  const act = e.target.dataset && e.target.dataset.act;
  if (!act) return;
  closeMenu();
  if (act === "play") $("clip-play").click();
  if (act === "from") $("clip-from").click();
  if (act === "delete") deleteClips();
  if (act === "undo") undoDelete();
};
document.addEventListener("mousedown", (e) => { if (!$("ctx").contains(e.target)) closeMenu(); });
$("track").addEventListener("scroll", closeMenu);
$("toast-undo").onclick = undoDelete;
$("toast-close").onclick = () => { $("toast").hidden = true; };
function followPlayhead(i, into = 0) {
  const clips = $("track").querySelectorAll(".clip");
  clips.forEach((c, k) => c.classList.toggle("now", k === i));
  const c = clips[i];
  if (!c) return;
  const p = state.plan.pieces[i];
  const frac = Math.min(1, Math.max(0, into / (p.end - p.start)));
  const ph = $("playhead");
  ph.hidden = false;
  ph.style.left = `${c.offsetLeft + frac * c.offsetWidth}px`;
  const before = state.plan.pieces.slice(0, i).reduce((s, q) => s + q.end - q.start, 0);
  $("tl-time").textContent = `${clock(before + into)} / ${clock(state.plan.total)}`;
  const track = $("track");
  if (c.offsetLeft < track.scrollLeft || c.offsetLeft + 80 > track.scrollLeft + track.clientWidth) {
    track.scrollLeft = c.offsetLeft - 40;
  }
}
// smaller / bigger timeline, remembered for next time
function setTimelineSmall(small) {
  document.querySelector(".timeline").classList.toggle("small", small);
  $("tl-size").textContent = small ? "▴ Bigger" : "▾ Smaller";
  $("tl-size").title = small ? "Make the timeline bigger again" : "Make the timeline smaller, to see more above it";
  try { localStorage.setItem("tc-timeline-small", small ? "1" : ""); } catch (e) { /* not important */ }
  if (state.data) renderTimeline();
}
$("tl-size").onclick = () => setTimelineSmall(!document.querySelector(".timeline").classList.contains("small"));
try { setTimelineSmall(localStorage.getItem("tc-timeline-small") === "1"); } catch (e) { /* not important */ }
async function refreshPlan() {
  clearTimeout(planTimer);
  state.plan = await api().plan(state.sel, state.gap);
  state.picked = new Set(pickedList());
  return state.plan;
}

// ---------- after any change ----------
let planTimer = null;
function changed() {
  stopPlaying();
  render();
  clearTimeout(planTimer);
  planTimer = setTimeout(updateSummary, 120);
}
async function updateSummary() {
  const plan = await refreshPlan();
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
  renderTimeline();
  render();
}

// ---------- called from Python ----------
window.TC = {
  fileChosen(path) {
    if (!path || !$("working").hidden) return; // still busy with the last one
    stopPlaying();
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
    state.sel = {}; state.defaults = {}; state.open = new Set(); state.picked = new Set(); state.anchor = null; state.undo = [];
    for (const l of data.lines) {
      state.sel[l.id] = { kept: true, take: l.chosen };
      state.defaults[l.id] = { kept: true, take: l.chosen };
    }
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
    if (!data.lines.length) {
      dialog("No speech found", "The app couldn't hear anyone speaking in this video.", [["OK", closeDialog, true]]);
    }
    changed();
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
  exported(path) {
    dialog("Done!", `Saved as:\n${path}`, [
      ["Show in folder", () => api().show_in_folder(path)],
      ["Play it", () => api().open_file(path)],
      ["Close", closeDialog, true],
    ]);
  },
};

// ---------- buttons and settings ----------
$("choose").onclick = async () => TC.fileChosen(await api().pick_file());
$("again").onclick = () => { stopPlaying(); show("start"); $("filename").textContent = ""; };
const NOW_MS = 600; // what the pause was before this setting existed
function showGap() {
  const ms = parseInt($("gap").value, 10);
  state.gap = ms / 1000;
  $("gap-val").textContent = `${ms} ms`;
  const pct = Math.round((ms / NOW_MS) * 100);
  $("gap-note").textContent = ms === 500 ? "(the usual setting)" : `(${pct}% of the pause in the first version)`;
}
showGap();
$("gap").oninput = () => {
  showGap();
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
    { start: from, end: a.end, zoom: state.zoom && i % 2 === 1, clip: i },
    { start: b.start, end: Math.min(b.end, b.start + HEAR), zoom: state.zoom && (i + 1) % 2 === 1, clip: i + 1 },
  ], $("hear-gap"), (k, into = 0) => followPlayhead(i + k, k === 0 ? into + from - a.start : into));
};
for (const r of document.querySelectorAll('input[name="jump"]')) {
  r.onchange = () => { state.zoom = r.value === "zoom" && r.checked; stopPlaying(); renderTimeline(); };
}
$("play-all").onclick = () => {
  if (play.btn === $("play-all")) return stopPlaying();
  playSegments(clipSegs(), $("play-all"), followPlayhead);
};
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
  const typing = ["INPUT", "TEXTAREA"].includes(e.target.tagName) && e.target.type !== "range" && e.target.type !== "radio";
  if (typing) return;
  if ((e.key === "Delete" || e.key === "Backspace") && state.picked.size) { e.preventDefault(); deleteClips(); }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
    e.preventDefault();
    state.picked = new Set(state.plan.pieces.map((_, i) => i));
    state.anchor = 0;
    afterPick();
  }
  if (e.key === " " && e.target.tagName !== "BUTTON") { e.preventDefault(); $("play-all").click(); }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undoDelete(); }
});
window.addEventListener("resize", () => { if (state.data) renderTimeline(); });
$("export").onclick = () => {
  stopPlaying();
  dialog("Making your finished video…", "0%", [], 0);
  api().export(state.sel, state.gap, state.zoom);
};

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
  setInterval(async () => {
    for (const [fn, args] of await (await fetch("events")).json()) TC[fn](...args);
  }, 150);
}
