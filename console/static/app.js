"use strict";
const $ = (id) => document.getElementById(id);

/** Build an element. Strings always become text nodes, so model output can never become HTML. */
function h(tag, props, ...children) {
  const el = document.createElement(tag);
  Object.assign(el, props);
  el.append(...children.filter((c) => c !== null && c !== undefined));
  return el;
}
function svg(tag, attrs, text) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  if (text !== undefined) el.textContent = text;
  return el;
}

const has = (n) => n !== null && n !== undefined;
const percent = (n) => (has(n) ? `${Math.round(n * 100)}%` : "n/a");
const seconds = (n) => (has(n) ? `${n.toFixed(2)}s` : "n/a");
const times = (n) => (has(n) ? `${n.toFixed(2)}x` : "n/a");
const FORMAT = { "eval-pass-rate": percent, "error-rate": percent, "p95-latency": seconds, "cost-ratio": times };
const format = (metric, n) => (FORMAT[metric] || ((v) => (has(v) ? String(v) : "n/a")))(n);

/* ---------- rollout ---------- */

/** What the page needs to know about the release, worked out once per update. */
function summarize(state) {
  const c = state.cluster;
  if (!c) return { roles: Object.fromEntries(state.versions.map((v, i) => [v.hash, ["stable", "canary"][i] || "other"])) };
  const { rollout } = c;
  const releasing = rollout.current !== rollout.stable;
  const roles = { [rollout.stable]: "stable" };
  if (releasing) roles[rollout.current] = "canary";
  // While releasing, only this release's own gates count, not an earlier try of the same prompt.
  const run = releasing ? c.releases.find((r) => r.revision === rollout.revision) : c.releases[0];
  const name = (hash) => c.prompts[hash] || hash;
  return { roles, rollout, releasing, run, name, rolledBack: releasing && (rollout.aborted || rollout.phase === "Degraded") };
}

/** "eval-pass-rate 70%, needs >= 85%" for the metric that ended a release. */
function failureReason(run) {
  for (const gate of run ? run.gates : []) {
    const miss = gate.measurements.filter((m) => !m.ok).pop();
    if (miss && gate.phase === "Failed") return `${gate.name} ${format(gate.name, miss.value)}, needs ${gate.op} ${format(gate.name, gate.limit)}`;
  }
  return "";
}

function drawStatus(state, info) {
  const { rollout, name, releasing, rolledBack, run } = info;
  $("rollout-row").hidden = $("facts").hidden = !rollout;
  if (!rollout) {
    $("headline").textContent = state.versions.length
      ? `${state.versions.map((v) => v.prompt).join(" vs ")} (no Kubernetes rollout)` : "No live data. Start the cluster or pick a recording.";
    return;
  }
  const pods = state.cluster.pods;
  const count = (role) => pods.filter((p) => info.roles[p.hash] === role).length;
  const stable = name(rollout.stable), canary = name(rollout.current);
  const reason = failureReason(run);
  $("headline").textContent = rolledBack ? `${canary} rolled back${reason ? `: ${reason}` : ""}`
    : releasing ? `${canary} rolling out, ${count("canary")} of ${pods.length} pods` : `${stable} stable, no rollout in progress`;

  const fact = (label, ...value) => h("div", {}, h("dt", {}, label), h("dd", {}, ...value));
  const version = (role, hash) => fact(role, h("span", { className: `key ${role}` }), `${name(hash)} ${hash}`);
  $("facts").replaceChildren(...[
    fact("phase", h("span", { className: rolledBack ? "bad" : rollout.phase === "Healthy" ? "good" : "" }, rollout.phase)),
    version("stable", rollout.stable), releasing ? version("canary", rollout.current) : null, fact("revision", rollout.revision || "n/a"),
  ].filter(Boolean));

  $("pods").replaceChildren(...pods.map((p) => h("span", {
    className: `pod ${info.roles[p.hash] || "other"}${p.ready ? "" : " waiting"}`, title: `${p.name} (${name(p.hash)}${p.ready ? "" : ", not ready"})`,
  })));
  $("pods").setAttribute("aria-label", `${count("stable")} stable pods, ${count("canary")} canary pods`);
  const label = { weight: (s) => `setWeight ${s.weight}`, pause: (s) => `pause ${s.duration}`, analysis: () => "analysis", done: () => "promote" };
  $("steps").hidden = !releasing || rolledBack;
  $("steps").replaceChildren(...[...rollout.steps, { kind: "done" }].map((step, i) => h("li", {
    className: i < rollout.step ? "done" : i === rollout.step ? "now" : "",
    ariaCurrent: i === rollout.step ? "step" : null,
  }, h("span", {}, label[step.kind](step)))));
}

function drawGates(info) {
  const { run, name, releasing } = info;
  $("gates-section").hidden = !info.rollout;
  if (!info.rollout) return;
  $("gates-title").textContent = run ? `Analysis: ${name(run.hash)}, revision ${run.revision || "n/a"}` : "Analysis";
  if (!run) {
    $("gates").replaceChildren(h("tr", {}, h("td", { colSpan: 4, className: "soft" }, releasing ? "Starts about a minute after the canary." : "No analysis runs yet.")));
    return;
  }
  $("gates").replaceChildren(...run.gates.map((gate) => h("tr", {},
    h("td", { className: "m" }, gate.name),
    h("td", { className: "m values" }, ...(gate.measurements.length
      ? gate.measurements.slice(-6).map((m) => h("span", { className: m.ok ? "" : "bad" }, format(gate.name, m.value)))
      : [h("span", { className: "soft" }, "waiting")])),
    h("td", { className: "m" }, `${gate.op} ${format(gate.name, gate.limit)}`),
    h("td", { className: gate.phase === "Failed" || gate.phase === "Error" ? "bad" : gate.phase === "Successful" ? "good" : "soft" }, gate.phase))));
}

let chart = null; // geometry of the last drawing, used by the tooltip
function drawChart(state, info) {
  const box = $("chart");
  const role = (hash) => info.roles[hash] || "other";
  const series = state.timeline.filter((s) => s.points.length > 1);
  if (!series.length) {
    chart = null;
    box.replaceChildren(h("p", { className: "empty" }, "No graded answers in the last few minutes."));
    return;
  }
  const W = box.clientWidth, H = 176, left = 38, right = 72, top = 8, bottom = 22;
  const all = series.flatMap((s) => s.points.map((p) => p[0]));
  const t0 = Math.min(...all), t1 = Math.max(...all, t0 + 60);
  const x = (t) => left + ((t - t0) / (t1 - t0)) * (W - left - right);
  const y = (v) => top + (1 - v) * (H - top - bottom);
  const out = svg("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": "Share of answers passing every check, by version over time. Current values are in the versions table." });
  for (const v of [0, 0.5, 1]) {
    out.append(svg("line", { class: "grid", x1: left, x2: W - right, y1: y(v), y2: y(v) }), svg("text", { x: left - 8, y: y(v) + 4, "text-anchor": "end" }, percent(v)));
  }
  const clock = (t) => new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  out.append(svg("text", { x: left, y: H - 6 }, clock(t0)), svg("text", { x: W - right, y: H - 6, "text-anchor": "end" }, clock(t1)));
  const gate = info.run && info.run.gates.find((g) => g.name === "eval-pass-rate");
  if (gate) {
    out.append(svg("line", { class: "limit", x1: left, x2: W - right, y1: y(gate.limit), y2: y(gate.limit) }),
      svg("text", { x: left + 4, y: y(gate.limit) + 14 }, percent(gate.limit)));
  }
  const order = { other: 0, stable: 1, canary: 2 };
  series.sort((a, b) => order[role(a.hash)] - order[role(b.hash)]);
  const labels = [];
  for (const s of series) {
    const last = s.points[s.points.length - 1];
    // Break the line where Prometheus had no data instead of drawing across the gap.
    const path = s.points.map((p, i) => `${i && p[0] - s.points[i - 1][0] <= 30 ? "L" : "M"}${x(p[0]).toFixed(1)} ${y(p[1]).toFixed(1)}`).join("");
    out.append(svg("path", { class: `series ${role(s.hash)}`, d: path }));
    labels.push({ text: s.prompt, x: x(last[0]) + 6, y: y(last[1]) + 4 });
  }
  labels.sort((a, b) => a.y - b.y);
  labels.forEach((l, i) => { if (i) l.y = Math.max(l.y, labels[i - 1].y + 14); out.append(svg("text", { class: "name", x: l.x, y: l.y }, l.text)); });
  const cross = svg("line", { class: "cross", y1: top, y2: H - bottom, visibility: "hidden" });
  out.append(cross);
  box.replaceChildren(out);
  chart = { series, t0, t1, x, left, right, W, cross, clock };
}

$("chart").addEventListener("pointermove", (e) => {
  if (!chart) return;
  const px = e.clientX - $("chart").getBoundingClientRect().left;
  const t = chart.t0 + ((px - chart.left) / (chart.W - chart.left - chart.right)) * (chart.t1 - chart.t0);
  const rows = chart.series.map((s) => [s.prompt, s.points.reduce((a, b) => (Math.abs(b[0] - t) < Math.abs(a[0] - t) ? b : a))])
    .filter(([, p]) => Math.abs(p[0] - t) <= 20);
  if (!rows.length) return hideTip();
  const at = rows[0][1][0];
  chart.cross.setAttribute("x1", chart.x(at)); chart.cross.setAttribute("x2", chart.x(at)); chart.cross.setAttribute("visibility", "visible");
  $("tip").replaceChildren(h("div", {}, chart.clock(at)), ...rows.map(([n, p]) => h("div", {}, `${percent(p[1]).padStart(4)} ${n}`)));
  $("tip").hidden = false;
  $("tip").style.left = `${Math.min(e.clientX + 14, innerWidth - 150)}px`;
  $("tip").style.top = `${e.clientY + 14}px`;
});
function hideTip() { $("tip").hidden = true; if (chart) chart.cross.setAttribute("visibility", "hidden"); }
$("chart").addEventListener("pointerleave", hideTip);

function drawLists(state, info) {
  const failures = (state.cluster && info.releasing && state.cluster.failures) || [];
  $("failures-section").hidden = !failures.length;
  if (failures.length) $("failures-title").textContent = `Failed answers from ${info.name(info.rollout.current)}`;
  $("failures").replaceChildren(...failures.slice(0, 8).map((f) => h("tr", {},
    h("td", {}, f.question), h("td", {}, f.answer), h("td", { className: "m bad" }, f.failed_checks.join(", ")))));

  // Old versions stay in Prometheus for a while with no traffic; leave them out.
  const live = state.versions.filter((v) => v.rps > 0.01);
  $("versions").replaceChildren(...(live.length ? live.map((v) => h("tr", {},
    h("td", {}, h("span", { className: `key ${info.roles[v.hash] || "other"}` }), v.prompt),
    ...[percent(v.pass_rate), percent(v.error_rate), seconds(v.p95), has(v.cost) ? (v.cost * 1000).toFixed(3) : "n/a", v.rps.toFixed(1)].map((c) => h("td", {}, c))))
    : [h("tr", {}, h("td", { colSpan: 6, className: "soft" }, "No traffic"))]));

  const releases = state.cluster ? state.cluster.releases : [];
  $("history-section").hidden = !releases.length;
  const outcome = { Successful: ["good", "passed"], Failed: ["bad", "rolled back"], Error: ["bad", "analysis error"], Running: ["soft", "running"] };
  $("history").replaceChildren(...releases.map((r) => {
    const [cls, word] = outcome[r.phase] || ["soft", r.phase];
    const reason = failureReason(r);
    return h("tr", {}, h("td", { className: "m" }, r.revision || ""), h("td", { className: "m" }, info.name(r.hash)),
      h("td", { className: "m" }, new Date(r.started).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })),
      h("td", {}, h("span", { className: cls }, word), reason ? h("span", { className: "soft" }, `, ${reason}`) : null));
  }));
}

let shown = null;
function draw(state) {
  shown = state;
  const info = summarize(state);
  $("problems").hidden = !state.problems.length;
  $("problems").textContent = state.problems.length ? `${state.problems.join(". ")}. Some numbers are missing.` : "";
  drawStatus(state, info); drawGates(info); drawChart(state, info); drawLists(state, info);
}
new ResizeObserver(() => shown && $("chart").clientWidth && drawChart(shown, summarize(shown))).observe($("chart"));

/* ---------- where the data comes from: live, or a recording ---------- */

let recordings = [], source = "live", frames = [], frame = 0, playing = false;
const getJson = async (url, options) => {
  const r = await fetch(url, options);
  if (!r.ok) throw new Error(`${url} answered ${r.status}`);
  return r.json();
};

async function poll() {
  if (source !== "live" || document.hidden) return;
  try {
    const state = await getJson("api/state");
    if (source === "live") draw(state);
    return state;
  } catch {
    if (shown && source === "live") { $("problems").hidden = false; $("problems").textContent = "The console server stopped answering. Showing the last data it sent."; }
  }
}

function showFrame(i) {
  frame = i;
  draw(frames[i]);
  $("scrub").value = i;
  const s = frames[i].time - frames[0].time;
  $("clock").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
function setPlaying(on) { playing = on; $("play").textContent = on ? "Pause" : frame === frames.length - 1 ? "Replay" : "Play"; }
setInterval(() => {
  if (!playing || document.hidden) return;
  if (frame >= frames.length - 1) return setPlaying(false);
  showFrame(frame + 1);
  if (frame === frames.length - 1) setPlaying(false);
}, 450);
$("play").onclick = () => { if (!playing && frame === frames.length - 1) showFrame(0); setPlaying(!playing); };
$("scrub").oninput = (e) => { showFrame(Number(e.target.value)); setPlaying(false); };

async function choose(name) {
  source = name;
  $("source").value = name;
  $("player").hidden = name === "live";
  if (name === "live") { setPlaying(false); return poll(); }
  const loaded = await getJson(`recordings/${encodeURIComponent(name)}.json`);
  if (source !== name) return;
  frames = loaded;
  $("scrub").max = frames.length - 1;
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  showFrame(still ? frames.length - 1 : 0);
  setPlaying(!still);
}
$("source").onchange = (e) => choose(e.target.value);

/* ---------- compare prompts ---------- */

const SAMPLES = ["Can I get a refund?", "How do I deploy my project?", "Do you support SMS codes for 2FA?", "How much does the Pro plan cost?", "What is the weather tomorrow?"];
let promptNames = null;
$("samples").append(...SAMPLES.map((q) => h("option", { value: q })));
$("ask").onsubmit = (e) => { e.preventDefault(); compare(); };

async function compare() {
  $("ask-button").disabled = true; $("answers").classList.add("busy");
  try {
    if (!promptNames) {
      const info = await getJson("api/prompts");
      promptNames = info.prompts.map((p) => p.name);
      $("play-status").textContent = `model: ${info.model}`;
    }
    const { answers } = await getJson("api/compare", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: $("question").value.trim(), prompts: promptNames }),
    });
    const base = answers.find((a) => a.cost_usd > 0);
    $("answer-rows").replaceChildren(...answers.map((a) => {
      if (a.error) return h("tr", {}, h("td", { className: "m" }, a.prompt), h("td", { colSpan: 4, className: "bad" }, a.error));
      const failed = a.checks.filter((c) => !c.passed);
      const cell = (label, text) => { const td = h("td", { className: "m" }, text); td.dataset.label = label; return td; };
      return h("tr", {}, h("td", { className: "m" }, a.prompt),
        h("td", {}, h("p", {}, a.answer), h("p", { className: "soft" }, a.sources.length ? `from ${a.sources.join(", ")}` : "no article matched")),
        h("td", { className: "m" }, ...(failed.length ? failed.map((c) => h("div", { className: "bad" }, c.name)) : [h("span", { className: "good" }, "pass")])),
        cell("tokens", String(a.tokens)), cell("cost", base ? times(a.cost_usd / base.cost_usd) : "n/a"));
    }));
  } catch {
    $("play-status").textContent = "Request failed. Is the console server running?";
  }
  $("ask-button").disabled = false; $("answers").classList.remove("busy");
}

/* ---------- start ---------- */

function route() {
  const pages = ["overview", "release", "playground"];
  // A ?replay= link without a hash means the rollout page; a plain visit starts at the overview.
  const fallback = new URLSearchParams(location.search).has("replay") ? "release" : "overview";
  const page = pages.includes(location.hash.slice(1)) ? location.hash.slice(1) : fallback;
  for (const p of pages) {
    $(p).hidden = p !== page;
    if (p === page) $(`nav-${p}`).setAttribute("aria-current", "page"); else $(`nav-${p}`).removeAttribute("aria-current");
  }
  $("source-box").hidden = page !== "release";
  scrollTo(0, 0);
  if (page === "playground" && !promptNames) compare();
}
addEventListener("hashchange", route);
document.addEventListener("visibilitychange", poll);

(async () => {
  route();
  recordings = await getJson("recordings/index.json").catch(() => []);
  $("source").append(...recordings.map((r) => h("option", { value: r.name }, `recording: ${r.title}`)));
  const wanted = new URLSearchParams(location.search).get("replay");
  if (recordings.some((r) => r.name === wanted)) await choose(wanted);
  else {
    const state = await poll();
    // Nothing live to show: play a real release that was recorded earlier.
    if (!(state && (state.cluster || state.versions.length)) && recordings.length) await choose(recordings[0].name);
    else if (!state) draw({ versions: [], timeline: [], cluster: null, problems: [] });
  }
  setInterval(poll, 3000);
})();
