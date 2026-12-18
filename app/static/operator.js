// Operator panel: shows transcript + suggestions, sends verses live.
const $ = (id) => document.getElementById(id);
let ws, state = { listening:false, suggestions:[], threshold:0.6, log:[], started_at:null, sections:[] }, selected = null;

function connect() {
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/operator`);
  ws.onopen = () => setChip("chip-conn", true, "Connected");
  ws.onclose = () => { setChip("chip-conn", false, "Disconnected"); setTimeout(connect, 1500); };
  ws.onmessage = (e) => handle(JSON.parse(e.data));
}
const send = (msg) => ws && ws.readyState === 1 && ws.send(JSON.stringify(msg));

function handle(m) {
  switch (m.type) {
    case "state":
      state = m;
      $("transcript").textContent = m.transcript;
      $("threshold").textContent = m.threshold.toFixed(2);
      renderSuggestions(); renderLive(m.live); renderStatus(m.status); renderListening(); renderLog();
      renderPost(m.post); renderSections(); renderDate(); renderTest(); renderSound(m.sound); renderJob(m.transcribe);
      break;
    case "background": if (bgDlg.open) loadBackgrounds(); break;  // another tab changed it
    case "sections": state.sections = m.sections; renderSections(); break;
    case "transcript": appendTranscript(m.text, m.t); break;
    case "suggestions":
      const keys = new Set(m.items.map((i) => i.key));
      state.suggestions = [...m.items, ...state.suggestions.filter((s) => !keys.has(s.key))].slice(0, 30);
      // select() re-renders the list, so render only once
      if (!selected || selected.confidence < m.items[0].confidence) select(m.items[0]);
      else renderSuggestions();
      break;
    case "live": renderLive(m.live); break;
    case "lookup": if (m.item) select(m.item); else flash($("lookup")); break;
    case "status": renderStatus(m.status); break;
    case "log": {
      state.started_at = m.started_at; state.date = m.date; renderDate();
      for (const e of m.entries) {
        const i = state.log.findIndex((x) => x.id === e.id);
        if (i >= 0) state.log[i] = e; else state.log.push(e);
      }
      renderLog();
      break;
    }
    case "post": renderPost(m.post); break;
    case "test": state.test = m.test; renderTest(); break;
    case "transcribe": renderJob(m.transcribe); break;
    case "level": {
      const pct = Math.min(100, m.rms * 1500) + "%";
      $("level").style.width = pct;
      const bar = document.querySelector("#sound-status .sound-live-bar");
      if (bar) bar.style.width = pct;
      break;
    }
    case "sound": renderSound(m); break;
    case "sound_test": renderSoundTest(m); break;
  }
}

let lastMark = -Infinity;
function appendTranscript(text, at) {
  const t = $("transcript");
  t.querySelectorAll(".new").forEach((n) => n.classList.remove("new"));
  if (at != null && at - lastMark >= 60) {  // a time marker about once a minute
    lastMark = at;
    const mark = document.createElement("span");
    mark.className = "tmark"; mark.textContent = fmt(at);
    t.appendChild(mark);
  }
  const span = document.createElement("span");
  span.className = "new"; span.textContent = " " + text;
  t.appendChild(span);
  while (t.childNodes.length > 300) t.removeChild(t.firstChild);
  t.scrollTop = t.scrollHeight;
}

function esc(s) { const d = document.createElement("div"); d.textContent = s; return d.innerHTML; }

function renderSuggestions() {
  const box = $("suggestions");
  box.innerHTML = "";
  if (!state.suggestions.length) {
    box.innerHTML = `<div class="card empty">${state.listening ? "Listening… verses will appear here" : "Press Start listening to begin"}</div>`;
    return;
  }
  for (const s of state.suggestions) {
    const el = document.createElement("div");
    const hot = s.confidence >= state.threshold;
    el.className = "card sugg" + (hot ? " hot" : "") + (selected && selected.key === s.key ? " selected" : "");
    el.innerHTML = `
      <div class="top">
        <span class="ref">${esc(s.reference)}</span>
        ${s.time ? `<span class="when">${s.time}</span>` : ""}
        ${s.sources.map((x) => `<span class="badge ${x}">${x}</span>`).join("")}
        <span class="conf"><span class="bar"><div style="width:${Math.round(s.confidence*100)}%"></div></span>${Math.round(s.confidence*100)}%</span>
      </div>
      <div class="text">${esc(s.text)}</div>
      <div class="row"><span class="trigger">“${esc(s.trigger.slice(-90))}”</span><span class="spacer"></span>
        <button class="btn live send-mini">Send live</button></div>`;
    el.onclick = () => select(s);
    el.querySelector(".send-mini").onclick = (e) => { e.stopPropagation(); select(s); sendLive(); };
    box.appendChild(el);
  }
}

function select(s) {
  selected = s;
  const p = $("preview");
  p.classList.remove("empty");
  p.innerHTML = `<div class="ref">${esc(s.reference)}</div><div>${esc(s.text)}</div>`;
  renderSuggestions();
}

function renderLive(live) {
  const l = $("live");
  if (!live) { l.className = "card live-card empty"; l.textContent = "Nothing showing"; return; }
  l.className = "card live-card";
  l.innerHTML = `<div class="ref">${esc(live.reference)}${live.time ? ` <small class="when">at ${live.time}</small>` : ""}</div><div>${esc(live.text)}</div>`;
}

function renderLog() {
  const box = $("log");
  if (!state.log.length) {
    box.innerHTML = '<div class="empty">Scriptures are logged here with the time they were mentioned.</div>';
    return;
  }
  const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 4;
  box.innerHTML = "";
  for (const e of state.log) {
    const row = document.createElement("div");
    row.className = "row-entry";
    const repeats = e.mentions.length > 1 ? `<small>×${e.mentions.length}</small>` : "";
    row.title = `First mentioned ${e.time} (${e.at.slice(11)})` +
      (e.mentions.length > 1 ? `\nMentions: ${e.mentions.map(fmt).join(", ")}` : "") +
      (e.live_times.length ? `\nOn screen: ${e.live_times.join(", ")}` : "") +
      (e.trigger ? `\n“${e.trigger.slice(-120)}”` : "");
    row.innerHTML = `<span class="t">${e.time}</span><span class="r">${esc(e.reference)}${repeats}</span>` +
      (e.live_times.length ? `<span class="live-tag">live ${e.live_times[0]}</span>` : "<span></span>");
    row.onclick = () => select(e);
    box.appendChild(row);
  }
  if (atBottom) box.scrollTop = box.scrollHeight;
}

function fmt(sec) {
  sec = Math.max(0, Math.floor(sec));
  const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
  const mm = String(m).padStart(2, "0"), ss = String(s).padStart(2, "0");
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

setInterval(() => {
  $("clock").textContent = state.started_at ? fmt(Date.now() / 1000 - state.started_at) : "--:--";
}, 1000);

function setChip(id, ok, text) {
  const c = $(id); c.className = "chip " + (ok ? "ok" : "bad"); if (text) c.textContent = text;
}

function renderStatus(st) {
  if (!st) return;
  $("chip-translation").textContent = st.translation;
  setChip("chip-semantic", st.semantic, st.semantic ? "Paraphrase on" : "Paraphrase off");
  const pp = st.propresenter || {};
  if (!pp.enabled) { $("chip-pp").className = "chip"; $("chip-pp").textContent = "ProPresenter off"; }
  else setChip("chip-pp", pp.connected, pp.connected ? "ProPresenter" : "ProPresenter ✕");
  $("chip-pp").title = pp.error || "";
  $("model-note").hidden = !st.model_note; $("model-note").textContent = st.model_note || "";
  $("error").hidden = !st.error; $("error").textContent = st.error || "";
}

function renderPost(p) {
  const c = $("chip-post");
  if (!p || p.state === "idle") { c.hidden = true; $("final").hidden = true; return; }
  c.hidden = false;
  if (p.state === "running") { c.className = "chip"; c.textContent = "Writing final transcript…";
    c.title = "Transcribing the whole recording. A few minutes per hour of audio."; }
  else if (p.state === "done") { setChip("chip-post", true, p.note ? "Final transcript ready (backup model)" : "Final transcript ready"); c.title = p.note || ""; }
  else { setChip("chip-post", false, "Final transcript failed"); c.title = p.error || ""; }
  $("final").hidden = p.state !== "done";
}

function renderDate() {
  $("date").textContent = state.date || "";
  $("download").title = (state.date ? `Transcriptions - ${state.date}: ` : "") +
    "one folder with the Word and testimonies (Word + text), one file per testifier, the full transcript and the scriptures";
}

const KIND_LABEL = { word:"The Word", testimony:"Testimony", announcements:"Announcements", other:"Other" };
function renderSections() {
  const secs = state.sections || [], cur = secs[secs.length - 1];
  document.querySelectorAll(".sec-btn").forEach((b) => b.classList.toggle("active", !!cur && b.dataset.kind === cur.kind));
  const inTestimony = !!cur && cur.kind === "testimony";
  $("testifier-box").hidden = !inTestimony;
  if (inTestimony && document.activeElement !== $("testifier")) $("testifier").value = cur.name || "";
  const tl = $("timeline");
  tl.innerHTML = secs.length ? "" : '<span class="hint">Mark the parts of the service with the buttons above; only <b>The Word</b> and <b>Testimonies</b> go in the document.</span>';
  let n = 0;
  for (const s of secs) {
    const el = document.createElement("span");
    el.className = "seg " + s.kind + (s === cur ? " cur" : "");
    let label = KIND_LABEL[s.kind] || s.kind;
    if (s.kind === "testimony") { n++; label = `Testimony ${n}: ${s.name || "name?"}`; el.title = "Click to set the testifier's name"; }
    el.innerHTML = `<b>${fmt(s.start)}</b> ${esc(label)}${s.auto ? ' <small title="Switched by a spoken cue">heard</small>' : ""}`;
    if (s.kind === "testimony") el.onclick = () => {
      const name = prompt("Testifier's name", s.name || "");
      if (name !== null) send({ type:"rename", id:s.id, name });
    };
    tl.appendChild(el);
  }
  tl.scrollLeft = tl.scrollWidth;
}

function renderListening() {
  const b = $("listen");
  b.textContent = state.listening ? "Listening — stop" : "Start listening";
  b.classList.toggle("on", state.listening);
  if (!state.suggestions.length) renderSuggestions();
}

function sendLive() { if (selected) send({ type:"send_live", item:selected }); }
function flash(el) { el.style.borderColor = "var(--live)"; setTimeout(() => (el.style.borderColor = ""), 600); }

$("listen").onclick = () => send({ type: state.listening ? "stop" : "start" });
$("reset").onclick = () => {
  if (state.log.length && !confirm("Start a new service? This clears the transcript, suggestions and log (the old log stays saved in data/logs).")) return;
  selected = null; state.log = []; state.sections = []; renderSections(); lastMark = -Infinity; $("transcript").textContent = ""; send({ type:"reset" }); };
$("send").onclick = sendLive;
document.querySelectorAll(".sec-btn").forEach((b) => (b.onclick = () => {
  const cur = (state.sections || []).slice(-1)[0];
  if (!cur || cur.kind !== b.dataset.kind) send({ type:"section", kind:b.dataset.kind });
}));
$("next-testifier").onclick = () => { $("testifier").value = ""; send({ type:"section", kind:"testimony" }); };
const renameCurrent = () => {
  const cur = (state.sections || []).slice(-1)[0];
  if (cur && cur.kind === "testimony" && $("testifier").value.trim() !== (cur.name || ""))
    send({ type:"rename", id:cur.id, name:$("testifier").value });
};
$("testifier").onchange = renameCurrent;
$("testifier").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); renameCurrent(); $("testifier").blur(); } };
$("clear").onclick = () => send({ type:"clear" });
$("nudge-back").onclick = () => selected && send({ type:"nudge", item:selected, delta:-1 });
$("nudge-fwd").onclick = () => selected && send({ type:"nudge", item:selected, delta:1 });
$("lookup-form").onsubmit = (e) => { e.preventDefault(); send({ type:"lookup", query:$("lookup").value }); };
$("inject-form").onsubmit = (e) => { e.preventDefault(); send({ type:"inject", text:$("inject").value }); $("inject").value = ""; };

document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT") return;
  if (document.querySelector("dialog[open]")) return;  // keys belong to the dialog
  if (e.key === "Enter") { e.preventDefault(); sendLive(); }
  else if (e.key === "Escape") send({ type:"clear" });
  else if (e.key === "ArrowRight") $("nudge-fwd").click();
  else if (e.key === "ArrowLeft") $("nudge-back").click();
  else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    const i = state.suggestions.findIndex((s) => selected && s.key === selected.key);
    const n = state.suggestions[Math.max(0, Math.min(state.suggestions.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))];
    if (n) { e.preventDefault(); select(n); }
  }
});

document.addEventListener("click", (e) => {
  const menu = $("export-menu");
  if (!menu || !menu.open) return;
  if (!menu.contains(e.target) || e.target.closest("a, #reset, #test-open, #sound-open, #bg-open, #job-open, #words-open")) menu.open = false;
});

(function initTheme() {
  const btn = $("theme-toggle");
  if (!btn) return;
  const mq = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)");
  const current = () => {
    const t = document.documentElement.getAttribute("data-theme");
    if (t === "light" || t === "dark") return t;
    return mq && mq.matches ? "dark" : "light";
  };
  const syncLabel = () => {
    const dark = current() === "dark";
    btn.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
    btn.setAttribute("aria-pressed", String(dark));
  };
  btn.onclick = () => {
    const next = current() === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("scripture-theme", next); } catch (e) {}
    syncLabel();
  };
  if (mq && mq.addEventListener) mq.addEventListener("change", syncLabel);
  syncLabel();
})();

// ---- Connect ProPresenter (Menu, or click the ProPresenter pill)
const ppDlg = $("pp-dialog");
const api = (path, body) => fetch(path, { method: body === undefined ? "GET" : "POST",
  headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body),
}).then((r) => r.json());
function ppMsg(id, text, kind) { const el = $(id); el.textContent = text || ""; el.className = "pp-msg " + (kind || ""); }
function ppThemes(themes, current) {
  const sel = $("pp-theme"); sel.innerHTML = "";
  for (const t of themes) {
    const o = document.createElement("option"); o.value = t.uuid; o.textContent = t.name; o.dataset.index = t.index;
    if (current && current.uuid === t.uuid) o.selected = true;
    sel.append(o);
  }
  $("pp-step2").hidden = false;
  if (!themes.length) ppMsg("pp-setup-msg", "ProPresenter didn't list any themes. Make one in the Theme Editor first.", "bad");
}
function ppVersion(v) {  // ProPresenter 6 has no theme picker and needs the once-only message
  $("pp6-help").open = v === 6;
  if (v === 6) $("pp-step2").hidden = true;
}
async function ppOpen() {
  document.getElementById("export-menu").open = false;
  const cfg = await api("/api/propresenter").catch(() => ({}));
  const here = !cfg.host || cfg.host === "127.0.0.1";
  document.querySelector(`input[name=pp-where][value=${here ? "here" : "other"}]`).checked = true;
  $("pp-host").hidden = here; $("pp-host").value = here ? "" : cfg.host;
  $("pp-port").value = cfg.port || "";
  $("pp-password").value = "";  // never sent back to the browser
  $("pp-password").placeholder = cfg.password_set ? "Saved (leave empty to keep it)" : "ProPresenter 6 only";
  ppVersion(cfg.version);
  ["pp-connect-msg", "pp-setup-msg", "pp-test-msg"].forEach((id) => ppMsg(id, ""));
  $("pp-step2").hidden = $("pp-step3").hidden = !cfg.connected;
  ppVersion(cfg.version);
  ppDlg.showModal();
  if (cfg.connected) ppConnect();
}
async function ppConnect() {
  const other = document.querySelector("input[name=pp-where]:checked").value === "other";
  const host = other ? $("pp-host").value.trim() : "127.0.0.1";
  if (other && !host) { ppMsg("pp-connect-msg", "Type the other Mac's IP address (ProPresenter shows it in Settings → Network).", "bad"); return; }
  const port = parseInt($("pp-port").value, 10) || null;
  ppMsg("pp-connect-msg", "Looking for ProPresenter…");
  const r = await api("/api/propresenter/connect", { host, port, password: $("pp-password").value }).catch(() => ({ error: "The app didn't answer." }));
  if (!r.connected) {
    ppMsg("pp-connect-msg", r.error, "bad"); $("pp-step2").hidden = $("pp-step3").hidden = true;
    if ($("pp-password").value) $("pp6-help").open = true;  // they're on ProPresenter 6: show the steps
    return;
  }
  $("pp-port").value = r.port;
  ppVersion(r.version);
  if (r.version === 6) {
    ppMsg("pp-connect-msg", `Connected to ProPresenter 6 on port ${r.port}. Found the “${r.message.title}” message.`, "ok");
    $("pp-step3").hidden = false;
    return;
  }
  ppMsg("pp-connect-msg", `Connected to ${r.name || "ProPresenter"} on port ${r.port}.`, "ok");
  ppThemes(r.themes || [], r.theme);
  $("pp-step3").hidden = !r.theme;
}
async function ppSetup() {
  const o = $("pp-theme").selectedOptions[0]; if (!o) return;
  ppMsg("pp-setup-msg", "Setting up the Scripture message…");
  const r = await api("/api/propresenter/setup", { uuid: o.value, name: o.textContent, index: +o.dataset.index || 0 });
  if (!r.ok) { ppMsg("pp-setup-msg", r.error, "bad"); return; }
  ppMsg("pp-setup-msg", (r.result === "created" ? "Scripture message created" : "Scripture message updated")
    + ` with “${o.textContent}”.` + (r.warnings.length ? " " + r.warnings.join(" ") : ""), r.warnings.length ? "warn" : "ok");
  $("pp-step3").hidden = false;
}
async function ppTest() {
  ppMsg("pp-test-msg", "Sending…");
  const r = await api("/api/propresenter/test", {});
  if (!r.ok) { ppMsg("pp-test-msg", r.error, "bad"); return; }
  ppMsg("pp-test-msg", "Sent. Check the screens: John 3:16 should be showing." + (r.warnings.length ? " " + r.warnings.join(" ") : ""), r.warnings.length ? "warn" : "ok");
}
$("pp-open").onclick = ppOpen;
$("chip-pp").onclick = ppOpen;
$("chip-pp").style.cursor = "pointer";
$("chip-pp").tabIndex = 0;
$("chip-pp").onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ppOpen(); } };
document.querySelectorAll("input[name=pp-where]").forEach((r) => (r.onchange = () => {
  $("pp-host").hidden = r.value === "here" ? r.checked : !r.checked; if (!$("pp-host").hidden) $("pp-host").focus();
}));
$("pp-connect").onclick = ppConnect;
$("pp-setup").onclick = ppSetup;
$("pp-test").onclick = ppTest;
$("quit").onclick = async () => {
  document.getElementById("export-menu").open = false;
  if (!confirm("Quit Scripture? Open it again from the Scripture icon.")) return;
  const r = await api("/api/quit", {}).catch(() => ({ ok: true }));
  if (!r.ok) { alert(r.error); return; }
  document.body.innerHTML = '<p style="font:16px/1.5 var(--font-sans);padding:48px;text-align:center">'
    + "Scripture has closed. You can close this window.</p>";
};
$("pp-off").onclick = async () => { await api("/api/propresenter/disconnect", {}); ppDlg.close(); };

// ---- Test with a recording (Menu): plays a file through the live pipeline at real speed
const testDlg = $("test-dialog");
const minSec = (s) => `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
function testText(t) {
  if (!t) return "";
  if (t.error && !t.playing) return `TEST stopped: ${t.error}`;
  const keeping = t.skipped >= 1 ? `live skipped ${Math.round(t.skipped)} s of audio${t.behind ? " (still behind)" : ""}` : "live is keeping up";
  if (t.playing) return t.duration
    ? `TEST: playing ${fmt(t.position)} of ${fmt(t.duration)}. ${keeping[0].toUpperCase() + keeping.slice(1)}.`
    : "TEST: getting the recording ready…";
  if (t.final_seconds != null)
    return `TEST finished (${fmt(t.position)} played, ${keeping}). The final transcript took ${minSec(t.final_seconds)} after Stop`
      + `${t.final_model ? " with " + t.final_model : ""}. A timing summary is saved with the transcripts.`;
  return `TEST stopped at ${fmt(t.position)} (${keeping}). Making the final transcript… the clock runs until it says ready.`;
}
function renderTest() {
  const t = state.test, text = testText(t);
  $("test-banner").hidden = !text; $("test-banner").textContent = text;
  $("test-progress").textContent = text;
  $("test-start").disabled = !!(t && t.playing);
  $("test-stop").hidden = !(t && t.playing);
}
function testMsg(text, kind) { const el = $("test-msg"); el.textContent = text || ""; el.className = "pp-msg " + (kind || ""); }
$("test-open").onclick = () => { $("export-menu").open = false; testMsg(""); renderTest(); testDlg.showModal(); };
$("test-stop").onclick = () => send({ type: "stop" });
$("test-start").onclick = async () => {
  const file = $("test-file").files[0];
  if (!file) { testMsg("Choose a recording first (.wav, .m4a, .mp3 or .mp4).", "bad"); return; }
  const real = state.started_at && !(state.date || "").startsWith("TEST") && (state.log.length || state.transcript);
  if (real && !confirm("This clears the current service from the screen (its files stay saved). Start the test?")) return;
  $("test-start").disabled = true;
  testMsg("Copying the recording… a long one takes a moment.");
  const r = await fetch("/api/test/start", { method: "POST", body: file,
    headers: { "X-Filename": encodeURIComponent(file.name), "Content-Type": "application/octet-stream" },
  }).then((x) => x.json()).catch(() => ({ ok: false, error: "The app didn't answer." }));
  $("test-start").disabled = false;
  if (!r.ok) { testMsg(r.error, "bad"); return; }
  testMsg("Test started. It plays at normal speed; press Stop test to end it early.", "ok");
};

// ---- Menu > Transcribe a recording…: a copied file is transcribed whole, at full speed
// (POST /api/transcribe/start: raw body, X-Filename, X-Date YYYY-MM-DD, X-Title; all URL-encoded)
const jobDlg = $("job-dialog");
let job = null, jobTimer = null;
function jobMsg(text, kind) { const el = $("job-msg"); el.textContent = text || ""; el.className = "pp-msg " + (kind || ""); }
function today() { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); }
function jobText(j) {
  if (!j || j.state === "idle") return "";
  if (j.state === "uploading") return "Copying the recording… a long one takes a moment.";
  if (j.state === "running") {
    const secs = Math.max(0, Math.round(Date.now() / 1000 - j.started_at));
    return j.percent == null ? `Transcribing… ${minSec(secs)} so far. A long recording can take a while.`
                             : `Transcribing… ${j.percent}% (${minSec(secs)} so far)`;
  }
  if (j.state === "done") return `Done: Transcriptions - ${j.date}. It is saved in your Service Transcriptions folder too.` + (j.note ? " " + j.note : "");
  return j.error || "That didn't work.";
}
function renderJob(j) {
  job = j;
  const running = !!j && (j.state === "running" || j.state === "uploading");
  $("job-progress").textContent = jobText(j);
  $("job-progress").className = "pp-msg " + (j && j.state === "error" ? "bad" : j && j.state === "done" ? "ok" : "");
  $("job-start").disabled = running;
  $("job-download").hidden = !(j && j.state === "done");
  clearInterval(jobTimer);
  if (j && j.state === "running") jobTimer = setInterval(() => { $("job-progress").textContent = jobText(job); }, 1000);
}
$("job-open").onclick = () => {
  $("export-menu").open = false; jobMsg("");
  if (!$("job-date").value) $("job-date").value = today();
  renderJob(job); jobDlg.showModal();
};
$("job-start").onclick = async () => {
  const file = $("job-file").files[0];
  if (!file) { jobMsg("Choose a recording first (.wav, .m4a, .mp3 or .mp4).", "bad"); return; }
  const date = $("job-date").value;
  if (!date) { jobMsg("Choose the date of the service.", "bad"); return; }
  $("job-start").disabled = true;
  jobMsg("Copying the recording… a long one takes a moment.");
  const r = await fetch("/api/transcribe/start", { method: "POST", body: file, headers: {
    "X-Filename": encodeURIComponent(file.name), "X-Date": encodeURIComponent(date),
    "X-Title": encodeURIComponent($("job-title").value.trim()), "Content-Type": "application/octet-stream" },
  }).then((x) => x.json()).catch(() => ({ ok: false, error: "The app didn't answer." }));
  if (!r.ok) { $("job-start").disabled = false; jobMsg(r.error, "bad"); return; }
  jobMsg("Started. You can close this window; it keeps going. Open it again to see how far it is.", "ok");
};

// ---- Menu > Word list…: names Whisper should spell right (app/words.py; /api/words)
const wordsDlg = $("words-dialog");
function wordsMsg(text, kind) { const el = $("words-msg"); el.textContent = text || ""; el.className = "pp-msg " + (kind || ""); }
function wordsReport(r) {
  const lines = [];
  if (r.dropped.length) lines.push("Left out, so a verse can't be heard by mistake: "
    + r.dropped.map((d) => `“${d.line}” (${d.reason})`).join("; ") + ".");
  if (r.too_many.length) lines.push(`No room for: ${r.too_many.join(", ")}. The list holds about ${r.max_chars} letters, and the top of the list is used first.`);
  return lines.join(" ");
}
$("words-open").onclick = async () => {
  $("export-menu").open = false; wordsMsg("");
  const r = await api("/api/words").catch(() => null);
  if (!r) { wordsMsg("The app didn't answer.", "bad"); wordsDlg.showModal(); return; }
  $("words-text").value = r.text;
  $("words-limit").textContent = `One word or name per line. Keep it short: about ${r.max_chars} letters in all (roughly 40 names), each ${r.max_line_words} words or fewer. No numbers: a line with a number, or a chapter or verse, is left out.`;
  const note = wordsReport(r);
  if (note) wordsMsg(note, "warn");
  wordsDlg.showModal();
};
$("words-save").onclick = async () => {
  const r = await fetch("/api/words", { method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: $("words-text").value }) }).then((x) => x.json()).catch(() => null);
  if (!r || !r.ok) { wordsMsg("The app didn't answer.", "bad"); return; }
  const note = wordsReport(r);
  wordsMsg(`Saved ${r.kept.length} word${r.kept.length === 1 ? "" : "s"}. It applies from the next Start listening or transcription.` + (note ? " " + note : ""),
           note ? "warn" : "ok");
};

// ---- Menu > Display background… (app/backgrounds.py; /api/backgrounds)
// GET list -> {chosen, backgrounds:[{id,name,kind,css,url,darken,credit,licence,chosen,deletable}]}
const bgDlg = $("bg-dialog");
function bgMsg(text, kind) { const el = $("bg-msg"); el.textContent = text || ""; el.className = "pp-msg " + (kind || ""); }
function renderBackgrounds(r) {
  const box = $("bg-list");
  box.querySelectorAll(".bg-option").forEach((n) => n.remove());
  r.backgrounds.forEach((b) => {
    const row = document.createElement("div");
    row.className = "bg-option"; row.dataset.id = b.id; row.dataset.kind = b.kind;
    const label = document.createElement("label"); label.className = "bg-choice";
    const radio = document.createElement("input");
    radio.type = "radio"; radio.name = "bg-choice"; radio.checked = b.chosen;
    radio.onchange = () => chooseBackground(b.id);
    const sw = document.createElement("span"); sw.className = "bg-swatch";
    sw.style.background = b.url ? "center / cover url(" + JSON.stringify(b.url) + ")" : (b.css || "#000");
    sw.style.setProperty("--darken", String(b.darken || 0));
    const name = document.createElement("span"); name.className = "bg-name"; name.textContent = b.name;
    label.append(radio, sw, name);
    const shortCredit = (b.credit || "").replace(/\s*·\s*https?:\/\/\S+/g, "").trim();
    const displayCredit = [shortCredit, b.licence].filter(Boolean).join(" · ");
    const fullCredit = [b.credit, b.licence].filter(Boolean).join(" · ");
    if (displayCredit) {
      const c = document.createElement("small"); c.className = "bg-credit";
      c.textContent = displayCredit; c.title = fullCredit; label.append(c);
    }
    row.append(label);
    if (b.deletable) {
      const del = document.createElement("button");
      del.type = "button"; del.className = "btn ghost bg-delete"; del.textContent = "Delete";
      del.setAttribute("aria-label", "Delete " + b.name);
      del.onclick = () => deleteBackground(b);
      row.append(del);
    }
    box.append(row);
  });
}
async function bgCall(url, opts) {
  return fetch(url, opts).then((x) => x.json()).catch(() => ({ ok: false, error: "The app didn't answer." }));
}
async function loadBackgrounds() { renderBackgrounds(await bgCall("/api/backgrounds")); }
async function chooseBackground(id) {
  const r = await bgCall("/api/backgrounds/chosen", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }) });
  if (!r.ok) { bgMsg(r.error, "bad"); loadBackgrounds(); return; }
  bgMsg("Changed. Every display now shows it.", "ok"); renderBackgrounds(r);
}
async function deleteBackground(b) {
  if (!confirm("Delete “" + b.name + "”?")) return;
  const r = await bgCall("/api/backgrounds/" + encodeURIComponent(b.id), { method: "DELETE" });
  if (!r.ok) { bgMsg(r.error, "bad"); return; }
  bgMsg("Deleted.", "ok"); renderBackgrounds(r);
}
$("bg-upload").onclick = async () => {
  const file = $("bg-file").files[0];
  if (!file) { bgMsg("Choose a JPG, PNG or WebP picture first.", "bad"); return; }
  $("bg-upload").disabled = true; bgMsg("Adding…");
  const r = await bgCall("/api/backgrounds", { method: "POST", body: file,
    headers: { "X-Filename": encodeURIComponent(file.name), "Content-Type": "application/octet-stream" } });
  $("bg-upload").disabled = false;
  if (!r.ok) { bgMsg(r.error, "bad"); return; }
  $("bg-file").value = "";
  bgMsg("Added. Tick it to use it.", "ok"); loadBackgrounds();
};
$("bg-open").onclick = () => { $("export-menu").open = false; bgMsg(""); loadBackgrounds(); bgDlg.showModal(); };

// ---- Sound status line + Menu > Sound input (the sound message: see app/sound.py, Hub.sound_info)
const SOUND_LABEL = { idle: "Not listening", starting: "Starting…", receiving: "Sound OK",
                      silent: "No sound", error: "Input problem" };
let soundNow = null;
function renderSound(s) {
  if (!s) return;
  soundNow = s;
  const box = $("sound-status");
  box.dataset.state = s.state;
  box.setAttribute("aria-live", s.state === "error" ? "assertive" : "polite");
  $("sound-state").textContent = SOUND_LABEL[s.state] || s.state;
  const dev = $("sound-device");
  dev.textContent = s.device || "";
  dev.title = s.device || "";
  $("sound-message").textContent = s.message || "";
  const bar = box.querySelector(".sound-live-bar");
  if (bar) bar.style.width = s.state === "receiving" ? Math.min(100, (s.rms || 0) * 1500) + "%" : "0%";
  if (!soundDlg.open) return;
  soundBusy();
}
const soundDlg = $("sound-dialog");
let soundTestRunning = false;
function soundMsg(id, text, kind) { const el = $(id); el.textContent = text || ""; el.className = "pp-msg " + (kind || ""); }
function soundBusy() {
  const listening = !!state.listening || (soundNow && soundNow.state !== "idle" && soundNow.state !== "error");
  $("sound-test").disabled = listening || soundTestRunning;
  document.querySelectorAll("input[name=sound-device]").forEach((r) => (r.disabled = listening));
  if (listening) soundMsg("sound-msg", "Press Stop to change the input or test the sound.", "warn");
}
async function loadSoundDevices() {
  const r = await api("/api/devices").catch(() => null);
  const box = $("sound-devices");
  box.querySelectorAll("label").forEach((n) => n.remove());
  if (!r) { soundMsg("sound-msg", "The app didn't answer.", "bad"); return; }
  const options = [{ name: "", label: `Mac's default input${r.default ? " (" + r.default + ")" : ""}`, current: !r.saved }]
    .concat(r.devices.map((d) => ({ name: d.name, label: `${d.name} (${d.channels} ch)`, current: !!r.saved && d.name === r.saved })));
  for (const o of options) {
    const label = document.createElement("label");
    label.className = "sound-device-option";
    const radio = document.createElement("input");
    radio.type = "radio"; radio.name = "sound-device"; radio.value = o.name; radio.checked = o.current;
    radio.onchange = () => chooseSound(o.name);
    label.append(radio, " " + o.label);
    box.appendChild(label);
  }
  soundMsg("sound-msg", r.message, r.message ? "warn" : "");
  soundBusy();
}
async function chooseSound(name) {
  const r = await api("/api/audio/device", { name: name || null }).catch(() => ({ ok: false, error: "The app didn't answer." }));
  if (!r.ok) { soundMsg("sound-msg", r.error, "bad"); loadSoundDevices(); return; }
  soundMsg("sound-msg", name ? `Using ${name}.` : "Using the Mac's default input.", "ok");
}
function renderSoundTest(m) {
  $("sound-meter").style.width = Math.min(100, m.rms * 1500) + "%";
  if (!m.done) { soundTestRunning = true; soundMsg("sound-result", `Listening… ${Math.ceil(m.seconds_left)} s. Speak, or play something from the desk.`); return; }
  soundTestRunning = false;
  soundMsg("sound-result", m.message, m.error ? "bad" : m.heard ? "ok" : "warn");
  soundBusy();
}
$("sound-open").onclick = () => {
  $("export-menu").open = false; soundMsg("sound-result", ""); $("sound-meter").style.width = "0";
  soundDlg.showModal(); loadSoundDevices();
};
$("sound-test").onclick = async () => {
  soundMsg("sound-result", "Starting…");
  const r = await api("/api/audio/test", {}).catch(() => ({ ok: false, error: "The app didn't answer." }));
  if (!r.ok) { soundMsg("sound-result", r.error, "bad"); return; }
  soundTestRunning = true; soundBusy();
};
soundDlg.addEventListener("close", () => {
  if (soundTestRunning) { soundTestRunning = false; api("/api/audio/test/stop", {}); }
});

renderSuggestions();
connect();
