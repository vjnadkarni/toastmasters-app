"use strict";

// ---------- helpers ----------

const view = document.getElementById("view");
let pollTimer = null;

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (_) { /* not JSON */ }
    throw new Error(detail);
  }
  return res.json();
}

function jsonBody(method, body) {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

function fmtTs(seconds) {
  if (seconds == null || isNaN(seconds)) return "";
  const sign = seconds < 0 ? "-" : "";
  const s = Math.round(Math.abs(seconds));
  return `${sign}${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function parseTs(ts) {
  const m = /^(-?)(\d+):(\d{1,2})$/.exec(String(ts || "").trim());
  if (!m) return null;
  const v = Number(m[2]) * 60 + Number(m[3]);
  return m[1] ? -v : v;
}

function fmtBytes(n) {
  if (!n) return "0 MB";
  if (n >= 1e9) return `${(n / 1e9).toFixed(2)} GB`;
  return `${Math.round(n / 1e6)} MB`;
}

function fmtDate(iso) {
  const d = new Date(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

const TIMING_LABELS = {
  under_time: ["Under time (below 4:30)", "var(--red)"],
  before_green: ["Ended before green", "var(--muted)"],
  on_target: ["On target (5:00–7:00)", "var(--green)"],
  after_red: ["Past red (7:00–7:30)", "var(--red)"],
  over_time: ["Over time (past 7:30)", "var(--red)"],
};

function tsButton(ts) {
  if (!ts) return "";
  return `<button class="ts" data-ts="${esc(ts)}" title="Play from here">${esc(ts)}</button>`;
}

// Timestamp buttons play the recording from that moment. One handler for the
// whole page; times are m:ss from t = 0, so add where t = 0 is in the recording.
let currentSpeechStart = 0;
view.addEventListener("click", (e) => {
  const b = e.target.closest("button.ts");
  const player = document.getElementById("player");
  if (!b || !player) return;
  const s = parseTs(b.dataset.ts);
  if (s == null) return;
  player.currentTime = Math.max(0, currentSpeechStart + s - 1);
  player.play();
});

function stopPolling() {
  if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
}

// ---------- router ----------

async function route() {
  stopPolling();
  const hash = location.hash || "#/";
  try {
    if (hash.startsWith("#/new")) return await renderNew();
    const m = /^#\/r\/(\d+)/.exec(hash);
    if (m) return await renderRecording(Number(m[1]));
    return await renderHistory();
  } catch (err) {
    view.innerHTML = `<div class="notice bad">${esc(err.message)}</div>`;
  }
}
window.addEventListener("hashchange", route);
route();

// ---------- history ----------

function sparkline(points, key, label, fmt) {
  const vals = points.map((p) => p[key]).filter((v) => v != null);
  if (vals.length < 2) return "";
  const w = 220, h = 48, pad = 4;
  const min = Math.min(...vals), max = Math.max(...vals);
  const span = max - min || 1;
  const pts = vals.map((v, i) => `${pad + (i * (w - 2 * pad)) / (vals.length - 1)},${h - pad - ((v - min) / span) * (h - 2 * pad)}`).join(" ");
  return `<div class="tile"><div class="k">${esc(label)}</div>
    <svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}"><polyline fill="none" stroke="var(--accent)" stroke-width="2" points="${pts}"/></svg>
    <div class="small muted">first ${esc(fmt(vals[0]))} → latest ${esc(fmt(vals[vals.length - 1]))}</div></div>`;
}

async function renderHistory() {
  const [data, trends] = await Promise.all([api("/api/recordings"), api("/api/trends")]);
  const st = data.storage;
  const pct = Math.min(100, (st.used_bytes / st.limit_bytes) * 100);
  const rows = data.recordings.map((r) => {
    const m = r.metrics || {};
    const [label, color] = TIMING_LABELS[m.timing_status] || ["", "transparent"];
    const status = r.status === "done" ? "" : `<span class="status ${r.status}">${esc(r.status === "failed" ? "Failed" : r.stage || r.status)}</span>`;
    return `<tr class="clickable" data-id="${r.id}">
      <td><strong>${esc(r.name)}</strong><div class="small muted">${esc(r.title)} · ${esc(r.speech_type)} · ${esc(r.media_type)}</div></td>
      <td>${esc(fmtDate(r.recorded_at))}</td>
      <td>${status || (m.total_seconds != null ? `<span class="light" style="background:${color}" title="${esc(label)}"></span>${esc(fmtTs(m.total_seconds))}` : "")}</td>
      <td class="num">${m.words_per_minute ?? ""}</td>
      <td class="num">${m.filler_per_minute ?? ""}</td>
      <td class="num">${m.repeated_word_count ?? ""}</td>
      <td class="num">${m.eye_contact_ratio != null ? Math.round(m.eye_contact_ratio * 100) + "%" : ""}</td>
      <td class="num">${r.file_present ? esc(fmtBytes(r.bytes)) : '<span class="muted small">video deleted</span>'}</td>
      <td><label class="switch" title="A kept recording is never deleted"><input type="checkbox" data-keep="${r.id}" ${r.keep ? "checked" : ""}> Keep</label></td>
    </tr>`;
  }).join("");

  view.innerHTML = `
    <div class="panel">
      <div class="storage-head">
        <div><div class="muted small">Recording storage</div>
          <div class="storage-big">${esc(fmtBytes(st.used_bytes))} <span class="muted small">of ${esc(fmtBytes(st.limit_bytes))} used · ${esc(fmtBytes(st.free_bytes))} free</span></div></div>
        <button class="danger" id="delete-all" ${st.used_bytes ? "" : "disabled"}>Delete all videos (except kept)</button>
      </div>
      <div class="meter ${pct > 90 ? "warn" : ""}"><div style="width:${pct}%"></div></div>
      <div class="small muted">When storage is full, the oldest video that isn't marked Keep is deleted to make room. Reports, transcripts and metrics are always kept.</div>
    </div>
    ${trends.points.length >= 2 ? `<h2>Progress</h2><div class="tiles">
      ${sparkline(trends.points, "filler_per_minute", "Fillers per minute", (v) => v.toFixed(1))}
      ${sparkline(trends.points, "words_per_minute", "Words per minute", (v) => Math.round(v))}
      ${sparkline(trends.points, "repeated_word_count", "Repeated words", (v) => v)}
      ${sparkline(trends.points, "total_seconds", "Speaking time", fmtTs)}
      ${sparkline(trends.points, "eye_contact_ratio", "Eye contact", (v) => Math.round(v * 100) + "%")}
    </div>` : ""}
    <h2>Speeches</h2>
    ${data.recordings.length ? `<div class="panel" style="padding:6px 12px"><table>
      <thead><tr><th>Name</th><th>Recorded</th><th>Time</th><th class="num">WPM</th><th class="num">Fillers/min</th><th class="num">Repeats</th><th class="num">Eye contact</th><th class="num">Storage</th><th></th></tr></thead>
      <tbody>${rows}</tbody></table></div>`
      : `<div class="panel">No speeches yet. <a href="#/new">Evaluate your first one</a>.</div>`}
  `;

  view.querySelectorAll("tr.clickable").forEach((tr) => tr.addEventListener("click", (e) => {
    if (e.target.closest("label")) return;
    location.hash = `#/r/${tr.dataset.id}`;
  }));
  view.querySelectorAll("input[data-keep]").forEach((cb) => cb.addEventListener("change", async () => {
    await api(`/api/recordings/${cb.dataset.keep}`, jsonBody("PATCH", { keep: cb.checked }));
  }));
  document.getElementById("delete-all").addEventListener("click", async () => {
    if (!confirm("Delete every video that isn't marked Keep? Their reports, transcripts and metrics stay.")) return;
    const r = await api("/api/recordings/files", { method: "DELETE" });
    alert(`Deleted ${r.deleted} video(s).${r.kept ? ` ${r.kept} kept video(s) were left alone.` : ""}`);
    route();
  });

  if (data.recordings.some((r) => r.status === "queued" || r.status === "processing")) {
    pollTimer = setTimeout(route, 4000);
  }
}

// ---------- new evaluation ----------

async function renderNew() {
  const [{ name }, cfg] = await Promise.all([api("/api/default-name"), api("/api/config")]);
  const missing = Object.entries(cfg.keys_present).filter(([, ok]) => !ok).map(([k]) => k);
  view.innerHTML = `
    <h1>New evaluation</h1>
    <p class="muted">Choose a recording of a speech: video from your iPhone, Photos or a folder, or audio only. Up to ${cfg.max_recording_seconds / 60} minutes.</p>
    ${missing.length ? `<div class="notice bad">Missing API key(s) in .env: ${esc(missing.join(", "))}. The analysis will fail until they're added.</div>` : ""}
    <div class="panel">
      <form class="grid" id="new-form">
        <div class="full"><label for="file">Recording</label>
          <input type="file" id="file" name="file" accept=".mp4,.mov,.m4v,.m4a,.mp3,.wav,video/*,audio/*" required></div>
        <div><label for="name">Recording name</label><input type="text" id="name" name="name" value="${esc(name)}"></div>
        <div><label for="title">Speech title</label><input type="text" id="title" name="title" placeholder="e.g. The day I learned to sail"></div>
        <div><label for="speech_type">Type</label>
          <select id="speech_type" name="speech_type"><option value="rehearsal">Rehearsal</option><option value="delivered">Delivered speech</option></select></div>
        <div><label>&nbsp;</label><label class="check"><input type="checkbox" id="timing_lights_on" name="timing_lights_on" checked> Timing lights on (5–7 minute speech)</label></div>
        <div><label for="pathways_path">Pathways path (optional)</label><input type="text" id="pathways_path" name="pathways_path" placeholder="e.g. Presentation Mastery"></div>
        <div><label for="pathways_project">Pathways project (optional)</label><input type="text" id="pathways_project" name="pathways_project" placeholder="e.g. Ice Breaker"></div>
        <div class="full"><label for="speaker_goals">Your goals for this speech (optional)</label>
          <textarea id="speaker_goals" name="speaker_goals" placeholder="e.g. More pauses after key lines; use the full 7 minutes"></textarea></div>
        <div class="full"><label for="notes_text">Speech notes or draft (optional)</label>
          <textarea id="notes_text" name="notes_text" placeholder="Paste your notes, cue card or draft text"></textarea></div>
        <div class="full actions"><button class="primary" type="submit" id="submit">Upload and evaluate</button></div>
        <div class="full" id="upload-status" hidden><div class="progress"><div id="bar"></div></div><div class="small muted" id="upload-text"></div></div>
      </form>
    </div>`;

  const form = document.getElementById("new-form");
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const fd = new FormData(form);
    fd.set("timing_lights_on", document.getElementById("timing_lights_on").checked ? "true" : "false");
    const xhr = new XMLHttpRequest();
    const bar = document.getElementById("bar");
    const text = document.getElementById("upload-text");
    document.getElementById("upload-status").hidden = false;
    document.getElementById("submit").disabled = true;
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable) {
        const p = (ev.loaded / ev.total) * 100;
        bar.style.width = `${p}%`;
        text.textContent = p < 100 ? `Uploading… ${Math.round(p)}%` : "Checking the recording…";
      }
    };
    xhr.onload = () => {
      let body = {};
      try { body = JSON.parse(xhr.responseText); } catch (_) { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300) {
        if (body.evicted && body.evicted.length) alert(`To make room, these older videos were deleted (their reports are kept): ${body.evicted.join(", ")}`);
        location.hash = `#/r/${body.id}`;
      } else {
        text.innerHTML = `<span class="error">${esc(body.detail || xhr.statusText)}</span>`;
        document.getElementById("submit").disabled = false;
      }
    };
    xhr.onerror = () => {
      text.innerHTML = '<span class="error">The upload failed. Is the app still running?</span>';
      document.getElementById("submit").disabled = false;
    };
    xhr.open("POST", "/api/recordings");
    xhr.send(fd);
  });
}

// ---------- recording / report ----------

function timelineSvg(d) {
  const m = d.metrics;
  if (!m) return "";
  const total = m.summary.total_seconds;
  const lights = m.timing.lights_on;
  const end = Math.max(total, lights ? 480 : total) || 1;
  const W = 1000, H = 74;
  const x = (t) => Math.max(0, Math.min(W, (t / end) * W));
  let zones = "";
  if (lights) {
    const z = [[0, 300, "#ecebe7"], [300, 360, "var(--green)"], [360, 420, "var(--yellow)"], [420, 450, "var(--red)"], [450, end, "#5c1a1a"]];
    zones = z.filter(([a]) => a < end).map(([a, b, c]) => `<rect x="${x(a)}" y="30" width="${x(Math.min(b, end)) - x(a)}" height="14" fill="${c}" opacity=".85"/>`).join("");
  } else {
    zones = `<rect x="0" y="30" width="${W}" height="14" fill="#ecebe7"/>`;
  }
  const spoken = `<rect x="0" y="34" width="${x(total)}" height="6" fill="var(--ink)" opacity=".55"/>`;
  const tick = (t, y1, y2, color, title) => `<line x1="${x(t)}" x2="${x(t)}" y1="${y1}" y2="${y2}" stroke="${color}" stroke-width="3"><title>${esc(title)}</title></line>`;
  const fillers = m.fillers.certain.map((f) => tick(f.t, 18, 28, "var(--filler)", `${f.ts} ${f.text}`)).join("");
  const likely = m.fillers.likely.map((f) => tick(f.t, 22, 28, "#f2b866", `${f.ts} ${f.text}?`)).join("");
  const repeats = m.repeated_words.map((r) => tick(r.t, 46, 56, "var(--repeat)", `${r.ts} repeated "${r.text}"`)).join("");
  const pauses = m.pauses.filter((p) => p.long).map((p) => `<rect x="${x(p.start)}" y="46" width="${Math.max(2, x(p.start + p.duration) - x(p.start))}" height="10" fill="var(--pause)"><title>${esc(p.ts)} pause ${p.duration}s</title></rect>`).join("");
  const laughs = (d.audience_events || []).map((e) => tick(e.t, 58, 70, "var(--laugh)", `${e.ts} ${e.type}`)).join("");
  const labels = [0, 60, 120, 180, 240, 300, 360, 420, 480, 540, 600, 660, 720, 780, 840, 900, 960]
    .filter((t) => t <= end).map((t) => `<text x="${Math.min(W - 18, x(t) + 2)}" y="12" font-size="11" fill="var(--muted)">${fmtTs(t)}</text>`).join("");
  return `<div class="timeline"><svg id="timeline" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" data-end="${end}">
      ${labels}${zones}${spoken}${fillers}${likely}${repeats}${pauses}${laughs}
      <line id="playhead" x1="0" x2="0" y1="14" y2="${H}" stroke="var(--accent)" stroke-width="2"/></svg>
    <div class="legend">
      ${lights ? '<span><i style="background:var(--green)"></i>green 5:00</span><span><i style="background:var(--yellow)"></i>yellow 6:00</span><span><i style="background:var(--red)"></i>red 7:00</span><span><i style="background:#5c1a1a"></i>over 7:30</span>' : ""}
      <span><i style="background:var(--filler)"></i>filler</span><span><i style="background:#f2b866"></i>likely filler</span>
      <span><i style="background:var(--repeat)"></i>repeated word</span><span><i style="background:var(--pause)"></i>long pause</span>
      <span><i style="background:var(--laugh)"></i>audience</span>
    </div></div>`;
}

function tile(value, label) {
  return `<div class="tile"><div class="v">${value ?? "—"}</div><div class="k">${esc(label)}</div></div>`;
}

function obsList(items, key = "note") {
  if (!items || !items.length) return "";
  return `<ul class="items">${items.map((o) => `<li>${tsButton(o.ts)}${esc(o[key])}</li>`).join("")}</ul>`;
}

const REPORT_SECTIONS = [
  ["timing", "Timing"],
  ["fillers", "Filler words"],
  ["repeated_words", "Repeated words and false starts"],
  ["vocal_delivery", "Vocal delivery"],
  ["body_language", "Body language and eye contact"],
  ["content_structure", "Content and structure"],
  ["audience_interest", "Audience interest"],
  ["humor", "Humor"],
  ["grammarian", "Grammarian"],
];

function reportHtml(r) {
  if (!r) return "";
  const j = r.json;
  const s = j.summary;
  const sections = REPORT_SECTIONS.map(([key, title]) => {
    const sec = j[key] || { assessment: "", points: [] };
    let heading = esc(title);
    let extra = "";
    if (key === "audience_interest") {
      if (j.audience_estimated_from_content_only) heading += ' <span class="muted small">(estimated from content only — no audience in the recording)</span>';
      extra = engagementSvg(j.engagement_curve);
    }
    return `<h2>${heading}</h2><div class="panel"><p>${esc(sec.assessment)}</p>${extra}
      ${sec.points.length ? `<ul class="items">${sec.points.map((p) => `<li>${tsButton(p.ts)}${esc(p.text)}</li>`).join("")}</ul>` : ""}</div>`;
  }).join("");
  return `<div class="report">
    <div class="panel">
      <p><strong>Central message:</strong> ${esc(j.central_message)}</p>
      <h3>Commend</h3><ul class="items">${s.commend_opening.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>
      <h3>Recommend</h3><ol class="recommend">${s.recommend.map((x) => `<li><strong>${esc(x.title)}.</strong> ${esc(x.detail)}</li>`).join("")}</ol>
      <h3>Commend</h3><p>${esc(s.commend_closing)}</p>
      ${s.goals.length ? `<h3>Your goals</h3><ul class="items">${s.goals.map((g) => `<li><strong>${esc(g.goal)}</strong> — ${esc(g.met)}. ${esc(g.evidence)}</li>`).join("")}</ul>` : ""}
    </div>
    ${sections}
    ${j.pathways_fit ? `<h2>Pathways project fit</h2><div class="panel"><p>${esc(j.pathways_fit)}</p></div>` : ""}
    <p class="small muted">Written by ${esc(r.model)} with prompt ${esc(r.prompt_version)} on ${esc(fmtDate(r.created_at))}.</p>
  </div>`;
}

function engagementSvg(curve) {
  const pts = (curve || []).map((p) => ({ t: parseTs(p.ts), level: p.level })).filter((p) => p.t != null);
  if (pts.length < 2) return "";
  const W = 600, H = 90, end = Math.max(...pts.map((p) => p.t)) || 1;
  const xy = pts.map((p) => `${(p.t / end) * (W - 20) + 10},${H - 10 - ((p.level - 1) / 4) * (H - 20)}`).join(" ");
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" aria-label="Engagement curve">
    <line x1="10" x2="${W - 10}" y1="${H - 10}" y2="${H - 10}" stroke="var(--line)"/>
    <polyline fill="none" stroke="var(--accent)" stroke-width="2.5" points="${xy}"/>
    <text x="10" y="12" font-size="11" fill="var(--muted)">engagement (1–5)</text></svg>`;
}

function transcriptHtml(lines) {
  if (!lines || !lines.length) return "";
  const fmtWord = (tok) => {
    let cls = "", t = tok;
    if (t.startsWith("~")) { cls += " fs"; t = t.slice(1); }
    const rep = /^\[\[(.*)\]\]$/.exec(t);
    if (rep) { cls += " rp"; t = rep[1]; }
    const fl = /^\{(.*)\?\}$/.exec(t);
    const f = /^\{(.*)\}$/.exec(t);
    if (fl) { cls += " fl"; t = fl[1]; } else if (f) { cls += " f"; t = f[1]; }
    return cls ? `<span class="${cls.trim()}">${esc(t)}</span>` : esc(t);
  };
  return `<div class="transcript">${lines.map((l) => `<div class="line">${tsButton(l.ts)}${l.text.split(" ").map(fmtWord).join(" ")}</div>`).join("")}</div>
    <div class="legend"><span><span class="transcript"><span class="f">um</span></span> filler</span><span><span class="transcript"><span class="fl">so</span></span> likely filler</span>
    <span><span class="transcript"><span class="rp">the</span></span> repeated</span><span><span class="transcript"><span class="fs">we</span></span> false start</span></div>`;
}

function ahCounterHtml(m) {
  if (!m) return "";
  const byWord = Object.entries(m.fillers.by_word).map(([w, n]) => `<span class="chip">${esc(w)} × ${n}</span>`).join("");
  const likely = Object.entries(m.fillers.likely_by_word).map(([w, n]) => `<span class="chip">${esc(w)}? × ${n}</span>`).join("");
  const list = (items) => items.map((x) => tsButton(x.ts)).join("");
  return `<div class="panel">
    <h3>Fillers (${m.summary.filler_count}, ${m.summary.filler_per_minute} per minute)</h3><div class="chips">${byWord || '<span class="muted">None</span>'}</div>
    <div style="margin-top:6px">${list(m.fillers.certain)}</div>
    <h3>Likely fillers (${m.summary.filler_likely_count})</h3><div class="chips">${likely || '<span class="muted">None</span>'}</div>
    <div style="margin-top:6px">${list(m.fillers.likely)}</div>
    <h3>Repeated words (${m.summary.repeated_word_count})</h3>
    <div>${m.repeated_words.map((x) => `${tsButton(x.ts)}<span class="small">${esc(x.text)}</span> `).join("") || '<span class="muted">None</span>'}</div>
    <h3>False starts (${m.summary.false_start_count})</h3>
    <div>${m.false_starts.map((x) => `${tsButton(x.ts)}<span class="small">${esc(x.text)}…</span> `).join("") || '<span class="muted">None</span>'}</div>
    ${m.overused_words.length ? `<h3>Most-used words</h3><div class="chips">${m.overused_words.map((x) => `<span class="chip">${esc(x.word)} × ${x.count}</span>`).join("")}</div>` : ""}
    ${m.vocal.monotone_stretches.length ? `<h3>Monotone stretches</h3><div>${m.vocal.monotone_stretches.map((x) => `${tsButton(x.ts)}<span class="small">${Math.round(x.end - x.start)} s</span> `).join("")}</div>` : ""}
  </div>`;
}

function usageHtml(usage) {
  if (!usage || !usage.length) return "";
  const total = usage.reduce((acc, u) => ({ i: acc.i + u.input_tokens, o: acc.o + u.output_tokens, t: acc.t + u.thinking_tokens }), { i: 0, o: 0, t: 0 });
  const n = (v) => v.toLocaleString();
  return `<h2>Tokens used</h2><div class="panel" style="padding:6px 12px"><table>
    <thead><tr><th>Stage</th><th>Model</th><th class="num">Input</th><th class="num">Output</th><th class="num">Thinking</th></tr></thead>
    <tbody>${usage.map((u) => u.audio_seconds ? `<tr><td>${esc(u.stage.replace("_", " "))}</td><td>${esc(u.model_name)}</td><td class="num" colspan="3">${fmtTs(u.audio_seconds)} of audio</td></tr>` : `<tr><td>${esc(u.stage.replace("_", " "))}</td><td>${esc(u.model_name)}</td><td class="num">${n(u.input_tokens)}</td><td class="num">${n(u.output_tokens)}</td><td class="num">${u.thinking_tokens ? n(u.thinking_tokens) : "—"}</td></tr>`).join("")}
    <tr><td><strong>Total</strong></td><td></td><td class="num"><strong>${n(total.i)}</strong></td><td class="num"><strong>${n(total.o)}</strong></td><td class="num"><strong>${total.t ? n(total.t) : "—"}</strong></td></tr></tbody>
  </table><p class="small muted">Deepgram is measured by audio length, not tokens. Gemini reports thinking tokens separately; Claude's output count includes its thinking.</p></div>`;
}

function chatHtml(d) {
  if (!d.report) return "";
  return `<h2>Ask about this evaluation</h2><div class="panel chat" id="chat">
    ${d.followups.map((f) => `<div class="msg ${f.role}">${esc(f.content)}</div>`).join("")}
    <form id="chat-form"><input type="text" id="chat-input" placeholder="e.g. How could I make the opening stronger?" autocomplete="off"><button class="primary" type="submit">Ask</button></form>
  </div>`;
}

async function renderRecording(id) {
  const d = await api(`/api/recordings/${id}`);
  const r = d.recording;
  const m = d.metrics;
  const busy = r.status === "queued" || r.status === "processing";
  const t0 = r.speech_start_seconds || 0;
  const mediaTag = r.file_present
    ? (r.media_type === "video"
      ? `<video id="player" src="/api/recordings/${id}/media" controls preload="metadata" playsinline></video>`
      : `<audio id="player" src="/api/recordings/${id}/media" controls preload="metadata"></audio>`)
    : `<div class="notice">The video was deleted to free space. The report, transcript and metrics are kept, and the report can still be rewritten.</div>`;

  let tiles = "";
  if (m) {
    const s = m.summary;
    const [label, color] = TIMING_LABELS[s.timing_status] || ["", "transparent"];
    tiles = `<div class="tiles">
      ${tile(`<span class="light" style="background:${color}"></span>${esc(s.total_ts)}`, m.timing.lights_on ? label : "Speaking time")}
      ${tile(s.words_per_minute, "Words per minute")}
      ${tile(`${s.filler_count} <span class="small muted">(${s.filler_per_minute}/min)</span>`, "Fillers")}
      ${tile(s.filler_likely_count, "Likely fillers")}
      ${tile(s.repeated_word_count, "Repeated words")}
      ${tile(s.false_start_count, "False starts")}
      ${tile(`${s.pause_count} <span class="small muted">(${s.long_pause_count} long)</span>`, "Pauses")}
      ${tile(s.pitch_variation_semitones != null ? `${s.pitch_variation_semitones} st` : null, "Pitch variation")}
      ${tile(s.volume_variation_db != null ? `${s.volume_variation_db} dB` : null, "Volume variation")}
      ${tile(s.eye_contact_ratio != null ? Math.round(s.eye_contact_ratio * 100) + "%" : null, "Eye contact")}
    </div>`;
  }

  view.innerHTML = `
    <div class="inline-edit" style="justify-content:space-between;flex-wrap:wrap">
      <div><h1 id="rec-name">${esc(r.name)}</h1>
        <div class="muted">${esc(r.title)} · ${esc(r.speech_type)} · recorded ${esc(fmtDate(r.recorded_at))}${r.pathways_project ? ` · ${esc(r.pathways_path || "")} ${esc(r.pathways_project)}` : ""}</div></div>
      <div class="actions">
        <label class="switch" title="A kept recording is never deleted"><input type="checkbox" id="keep" ${r.keep ? "checked" : ""}> Keep</label>
        <button id="rename">Rename</button>
        <button id="regen" ${busy || !m ? "disabled" : ""} title="Rewrite the report from the saved analysis, e.g. after changing the prompt">Rewrite report</button>
        <button id="reanalyse" ${busy || !r.file_present ? "disabled" : ""}>Re-analyse</button>
        <button id="del-file" class="danger" ${busy || !r.file_present ? "disabled" : ""}>Delete video</button>
        <button id="del-all" class="danger" ${busy ? "disabled" : ""}>Delete speech</button>
      </div>
    </div>
    ${busy ? `<div class="notice">⏳ ${esc(r.stage || "Working")}… This usually takes a few minutes. You can leave this page; the analysis continues.</div>` : ""}
    ${r.status === "failed" ? `<div class="notice bad"><strong>The analysis failed:</strong> ${esc(r.error)}</div>` : ""}
    <div class="layout" style="margin-top:16px">
      <div class="sticky">
        ${mediaTag}
        ${timelineSvg(d)}
        ${m ? `<p class="small muted">t = 0 (first spoken word) is at ${esc(fmtTs(t0))} in the recording${r.speech_start_adjusted ? " (adjusted)" : ""}.
          ${r.file_present ? '<button id="set-t0" class="small">Set t = 0 to current position</button>' : ""}</p>` : ""}
        ${tiles}
      </div>
      <div>
        ${reportHtml(d.report)}
        ${chatHtml(d)}
        ${m ? `<h2>Ah-Counter details</h2>${ahCounterHtml(m)}` : ""}
        ${d.transcript.length ? `<h2>Transcript</h2><div class="panel">${transcriptHtml(d.transcript)}</div>` : ""}
        ${usageHtml(d.usage)}
      </div>
    </div>`;

  // playback from timestamps (all m:ss times are from t = 0)
  const player = document.getElementById("player");
  currentSpeechStart = t0;
  const tl = document.getElementById("timeline");
  if (tl && player) {
    tl.addEventListener("click", (e) => {
      const rect = tl.getBoundingClientRect();
      const t = ((e.clientX - rect.left) / rect.width) * Number(tl.dataset.end);
      player.currentTime = Math.max(0, t0 + t);
      player.play();
    });
    player.addEventListener("timeupdate", () => {
      const x = ((player.currentTime - t0) / Number(tl.dataset.end)) * 1000;
      const ph = document.getElementById("playhead");
      ph.setAttribute("x1", x); ph.setAttribute("x2", x);
    });
  }

  document.getElementById("keep").addEventListener("change", async (e) => {
    await api(`/api/recordings/${id}`, jsonBody("PATCH", { keep: e.target.checked }));
  });
  document.getElementById("rename").addEventListener("click", async () => {
    const name = prompt("New name for this recording:", r.name);
    if (!name) return;
    await api(`/api/recordings/${id}`, jsonBody("PATCH", { name }));
    route();
  });
  document.getElementById("regen").addEventListener("click", async () => {
    await api(`/api/recordings/${id}/regenerate-report`, { method: "POST" });
    route();
  });
  document.getElementById("reanalyse").addEventListener("click", async () => {
    if (!confirm("Re-analyse the whole recording? This repeats every step and uses tokens again.")) return;
    await api(`/api/recordings/${id}/reanalyse`, { method: "POST" });
    route();
  });
  document.getElementById("del-file").addEventListener("click", async () => {
    if (r.keep) return alert("This recording is marked Keep. Turn Keep off before deleting the video.");
    if (!confirm("Delete the video to free space? The report, transcript and metrics are kept.")) return;
    try { await api(`/api/recordings/${id}/file`, { method: "DELETE" }); route(); } catch (err) { alert(err.message); }
  });
  document.getElementById("del-all").addEventListener("click", async () => {
    if (r.keep) return alert("This recording is marked Keep. Turn Keep off before deleting it.");
    if (!confirm("Delete this speech completely: the video, transcript, metrics, report and chat? This can't be undone.")) return;
    try { await api(`/api/recordings/${id}`, { method: "DELETE" }); location.hash = "#/"; } catch (err) { alert(err.message); }
  });
  const setT0 = document.getElementById("set-t0");
  if (setT0 && player) {
    setT0.addEventListener("click", async () => {
      if (!confirm(`Set t = 0 to ${fmtTs(player.currentTime)} in the recording? Metrics are recalculated; use Rewrite report to update the evaluation.`)) return;
      await api(`/api/recordings/${id}`, jsonBody("PATCH", { speech_start_seconds: player.currentTime }));
      route();
    });
  }
  const chatForm = document.getElementById("chat-form");
  if (chatForm) {
    chatForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = document.getElementById("chat-input");
      const q = input.value.trim();
      if (!q) return;
      const chat = document.getElementById("chat");
      chatForm.insertAdjacentHTML("beforebegin", `<div class="msg user">${esc(q)}</div><div class="msg assistant" id="pending">Thinking…</div>`);
      input.value = "";
      input.disabled = true;
      try {
        const res = await api(`/api/recordings/${id}/followups`, jsonBody("POST", { message: q }));
        document.getElementById("pending").textContent = res.answer;
      } catch (err) {
        document.getElementById("pending").innerHTML = `<span class="error">${esc(err.message)}</span>`;
      }
      document.getElementById("pending").removeAttribute("id");
      input.disabled = false;
      input.focus();
      chat.scrollIntoView({ block: "end" });
    });
  }

  if (busy) pollTimer = setTimeout(route, 4000);
}
