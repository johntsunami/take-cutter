// Take Cutter screen logic. Python does the work; this file only shows things and passes on clicks.
const $ = (id) => document.getElementById(id);
const api = () => window.pywebview.api;

const state = { data: null, sel: {}, defaults: {}, gap: 0.5, zoom: false, open: new Set(), useAudio: false };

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

// ---------- playing one piece ----------
let stopAt = null, playingBtn = null;
function player() { return state.useAudio ? $("audio") : $("video"); }
function stopPlaying() {
  player().pause();
  stopAt = null;
  if (playingBtn) { playingBtn.classList.remove("playing"); playingBtn.textContent = "▶"; }
  playingBtn = null;
}
async function playRange(line, take, btn) {
  if (playingBtn === btn) return stopPlaying();
  stopPlaying();
  const r = await api().take_range(line, take, state.gap);
  const m = player();
  m.currentTime = r.start;
  stopAt = r.end;
  playingBtn = btn;
  btn.classList.add("playing");
  btn.textContent = "■";
  m.play();
  const tick = () => {
    if (stopAt === null) return;
    if (m.currentTime >= stopAt || m.ended) return stopPlaying();
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}
$("video").addEventListener("error", () => {
  // e.g. some iPhone videos can't be shown in this window; fall back to the sound only
  if (!state.data) return;
  state.useAudio = true;
  $("video").hidden = true;
  $("audio-note").hidden = false;
});

// ---------- the review list ----------
function isDefault(id) {
  const s = state.sel[id], d = state.defaults[id];
  return s.kept === d.kept && s.take === d.take;
}
function render() {
  const list = $("lines");
  list.innerHTML = "";
  state.data.lines.forEach((line, n) => {
    const sel = state.sel[line.id];
    const take = line.takes[sel.take];
    const row = el("li", "row" + (sel.kept ? "" : " removed"));
    const main = el("div", "row-main");
    main.appendChild(el("div", "num", n + 1));
    const play = el("button", "play", "▶");
    play.title = "Play this line";
    play.onclick = () => playRange(line.id, sel.take, play);
    main.appendChild(play);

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
    main.appendChild(actions);
    row.appendChild(main);

    if (line.takes.length > 1 && state.open.has(line.id)) {
      const box = el("div", "takes");
      line.takes.forEach((t, i) => {
        const tr = el("div", "take" + (i === sel.take ? " current" : ""));
        const p = el("button", "play", "▶");
        p.onclick = () => playRange(line.id, i, p);
        tr.appendChild(p);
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

let planTimer = null;
function changed() {
  stopPlaying();
  render();
  clearTimeout(planTimer);
  planTimer = setTimeout(updateSummary, 120);
}
async function updateSummary() {
  const plan = await api().plan(state.sel, state.gap);
  const lines = state.data.lines;
  const kept = lines.filter((l) => state.sel[l.id].kept).length;
  const check = lines.filter((l) => l.unsure.length && isDefault(l.id)).length;
  $("summary").innerHTML = "";
  $("summary").appendChild(el("div", "", `Finished video: about ${length(plan.total)} (the original is ${length(state.data.duration)}).`));
  $("summary").appendChild(el("div", "hint",
    `${kept} of ${lines.length} lines kept, in ${plan.pieces.length} piece${plan.pieces.length === 1 ? "" : "s"}.` +
    (check ? ` ${check} row${check === 1 ? "" : "s"} to check.` : "")));
  $("export").disabled = plan.pieces.length === 0;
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
  },
  progress(msg, frac) {
    $("work-msg").textContent = msg;
    $("work-bar").style.width = `${Math.round(frac * 100)}%`;
    $("work-pct").textContent = `${Math.round(frac * 100)}%`;
  },
  loaded(data) {
    state.data = data;
    state.sel = {}; state.defaults = {}; state.open = new Set();
    for (const l of data.lines) {
      state.sel[l.id] = { kept: true, take: l.chosen };
      state.defaults[l.id] = { kept: true, take: l.chosen };
    }
    state.useAudio = false;
    $("video").hidden = false;
    $("audio-note").hidden = true;
    const stamp = `?t=${Date.now()}`;
    $("video").src = "video" + stamp;
    $("audio").src = "audio.wav" + stamp;
    const dot = data.name.lastIndexOf(".");
    $("export-hint").textContent =
      `It's saved next to your original as “${data.name.slice(0, dot)} - cut${data.name.slice(dot)}”. Your original is never changed.`;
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
  clearTimeout(planTimer);
  planTimer = setTimeout(updateSummary, 120);
};
for (const r of document.querySelectorAll('input[name="jump"]')) {
  r.onchange = () => { state.zoom = r.value === "zoom" && r.checked; };
}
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
