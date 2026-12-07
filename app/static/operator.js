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
      renderPost(m.post); renderSections(); renderDate();
      break;
    case "sections": state.sections = m.sections; renderSections(); break;
    case "transcript": appendTranscript(m.text, m.t); break;
    case "suggestions":
      const keys = new Set(m.items.map((i) => i.key));
      state.suggestions = [...m.items, ...state.suggestions.filter((s) => !keys.has(s.key))].slice(0, 30);
      renderSuggestions();
      if (!selected || selected.confidence < m.items[0].confidence) select(m.items[0]);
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
    case "level": $("level").style.width = Math.min(100, m.rms * 1500) + "%"; break;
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
    box.innerHTML = '<div class="card empty">Suggestions appear here as verses are detected.</div>';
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
  if (!live) { l.className = "card live-card empty"; l.textContent = "Nothing on screen."; return; }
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
  $("error").hidden = !st.error; $("error").textContent = st.error || "";
}

function renderPost(p) {
  const c = $("chip-post");
  if (!p || p.state === "idle") { c.hidden = true; $("final").hidden = true; return; }
  c.hidden = false;
  if (p.state === "running") { c.className = "chip"; c.textContent = "Writing final transcript…";
    c.title = "Transcribing the whole recording. A few minutes per hour of audio."; }
  else if (p.state === "done") { setChip("chip-post", true, "Final transcript ready"); c.title = ""; }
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

renderSuggestions();
connect();
