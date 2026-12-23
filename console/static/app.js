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
const percent = (n) => (has(n) ? `${Math.round(n * 100)}%` : "No data");
const seconds = (n) => (has(n) ? `${n.toFixed(2)} s` : "No data");
const times = (n) => (has(n) ? `${n.toFixed(2)}x` : "No data");

const GATES = {
  "eval-pass-rate": {
    title: "Answer quality", about: "Share of canary answers that pass every check", format: percent, max: 1,
    why: (v, l) => `Only ${percent(v)} of its answers passed the checks. It needed ${percent(l)}.`,
  },
  "error-rate": {
    title: "Errors", about: "Share of canary requests that failed", format: percent, max: 0.2,
    why: (v, l) => `${percent(v)} of its requests failed. The limit is ${percent(l)}.`,
  },
  "p95-latency": {
    title: "Speed", about: "95% of canary answers arrive within this time", format: seconds, max: 4,
    why: (v, l) => `Its slowest answers took ${seconds(v)} or more. The limit is ${seconds(l)}.`,
  },
  "cost-ratio": {
    title: "Cost", about: "Cost per answer compared with the stable version", format: times, max: 4,
    why: (v, l) => `Each answer cost ${times(v)} the stable version's. The limit is ${times(l)}.`,
  },
};
const gateInfo = (name) => GATES[name] || {
  title: name, about: "", format: (n) => (has(n) ? String(n) : "No data"), max: 1, why: (v, l) => `${name} was ${v}. The limit is ${l}.`,
};
const CHECKS = {
  grounded: "Not backed by the help articles",
  no_forbidden_promises: "Makes a promise support can't keep",
  no_refusal: "Refuses to answer",
  length_ok: "Too long",
  not_empty: "Empty answer",
  llm_judge: "The LLM judge found a made-up claim",
};
const explain = (checks) => checks.map((c) => CHECKS[c] || c).join(". ");

/* ---------- release view ---------- */

const birds = new Map(); // pod name -> element, so a pod keeps its bird between updates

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

function failedGate(run) {
  for (const gate of run ? run.gates : []) {
    const miss = gate.measurements.filter((m) => !m.ok).pop();
    if (miss && gate.phase === "Failed") return gateInfo(gate.name).why(miss.value, gate.limit);
  }
  return "";
}

function drawSky(state, info) {
  const { rollout, name, releasing, rolledBack, run } = info;
  $("wire").hidden = $("steps").hidden = !rollout;
  if (!rollout) {
    $("headline").textContent = state.versions.length
      ? `Comparing ${state.versions.map((v) => v.prompt).join(" and ")}` : "No live data yet";
    $("subline").textContent = state.versions.length
      ? "Both versions get the same traffic. There is no Kubernetes rollout here, so nothing is promoted or rolled back."
      : "Start the cluster, or choose a recorded release at the top of the page.";
    $("legend").replaceChildren();
    return;
  }
  const pods = state.cluster.pods;
  const canaryPods = pods.filter((p) => info.roles[p.hash] === "canary").length;
  const stable = name(rollout.stable), canary = name(rollout.current);
  if (rolledBack) {
    $("headline").textContent = `${canary} was rolled back`;
    $("subline").textContent = `${failedGate(run) || "The release was stopped."} ${stable} is serving everyone again.`;
  } else if (releasing) {
    $("headline").textContent = `Trying ${canary} on ${percent(pods.length ? canaryPods / pods.length : 0)} of pods`;
    $("subline").textContent = `Everyone else still gets ${stable}. If a gate fails, all traffic goes back to it.`;
  } else {
    $("headline").textContent = `${stable} is serving everyone`;
    $("subline").textContent = run && run.hash === rollout.stable ? "It passed every gate and was promoted." : "No release is running.";
  }

  const now = new Set();
  for (const pod of pods) {
    now.add(pod.name);
    let bird = birds.get(pod.name);
    if (!bird) {
      const drawing = svg("svg", { "aria-hidden": "true" });
      drawing.append(svg("use", { href: "#bird" }));
      bird = h("div", { className: "bird away" }, drawing);
      birds.set(pod.name, bird);
      $("wire").append(bird);
      bird.getBoundingClientRect(); // makes the browser animate from "away"
    }
    bird.className = `bird ${info.roles[pod.hash] || "other"}${pod.ready ? "" : " waiting"}`;
    bird.title = `${pod.name} runs ${name(pod.hash)}`;
  }
  for (const [podName, bird] of birds) {
    if (now.has(podName)) continue;
    birds.delete(podName);
    bird.classList.add("away");
    setTimeout(() => bird.remove(), 700);
  }
  const count = (role) => pods.filter((p) => info.roles[p.hash] === role).length;
  const entries = [["stable", stable, "stable"], releasing ? ["canary", canary, "canary"] : null].filter(Boolean);
  $("legend").replaceChildren(...entries.map(([role, label, word]) =>
    h("li", {}, h("span", { className: `key ${role}` }), `${label} (${word}): ${count(role)} ${count(role) === 1 ? "pod" : "pods"}`)));
  $("wire").setAttribute("aria-label", entries.map(([role, label]) => `${count(role)} pods run ${label}`).join(", "));

  const steps = [...rollout.steps, { kind: "done" }];
  $("steps").hidden = !releasing || rolledBack;
  $("steps").replaceChildren(...steps.map((step, i) => h("li", {
    className: i < rollout.step ? "done" : i === rollout.step ? "now" : "",
    ariaCurrent: i === rollout.step ? "step" : null,
  }, { weight: `Send ${step.weight}%`, pause: `Watch for ${step.duration}`, analysis: "Final check", done: "Everyone" }[step.kind])));
}

function drawGates(info) {
  const { run, name, releasing } = info;
  $("gates-section").hidden = !info.rollout;
  if (!info.rollout) return;
  $("gates-title").textContent = !run ? "Release gates" : releasing ? `Release gates for ${name(run.hash)}` : `Last release judged: ${name(run.hash)}`;
  if (!run) {
    $("gates").replaceChildren(h("p", { className: "empty" }, releasing ? "The first measurement comes about a minute after the canary starts." : "No release has been judged yet."));
    return;
  }
  $("gates").replaceChildren(...run.gates.map((gate) => {
    const meta = gateInfo(gate.name);
    // A failed measurement decides the release, so show that one and not a later one.
    const failed = gate.phase === "Failed";
    const list = gate.measurements.filter((m) => has(m.value) && (!failed || !m.ok));
    const last = list[list.length - 1];
    const misses = gate.measurements.filter((m) => !m.ok).length;
    const max = Math.max(meta.max, last ? last.value * 1.1 : 0);
    const place = (v) => `${Math.min(100, (v / max) * 100)}%`;
    const word = !last ? ["none", "Waiting for data"] : last.ok ? ["ok", "✓ Passing"]
      : ["bad", failed ? "✕ Failed" : `! Missed ${misses} time${misses === 1 ? "" : "s"}`];
    const fill = h("i", {}); fill.style.width = last ? place(last.value) : "0";
    const tick = h("b", {}); tick.style.left = place(gate.limit);
    const tag = h("span", {}, `${gate.op === ">=" ? "at least" : "at most"} ${meta.format(gate.limit)}`); tag.style.left = `clamp(45px, ${place(gate.limit)}, 100% - 45px)`;
    return h("div", { className: "gate" },
      h("div", {}, h("h3", {}, meta.title), h("p", {}, meta.about)),
      h("div", {}, h("div", { className: "value" }, last ? meta.format(last.value) : "–"), h("div", { className: `verdict ${word[0]}` }, word[1])),
      h("div", { className: `meter${last && !last.ok ? " over" : ""}` }, fill, tick, tag));
  }));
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
  const W = box.clientWidth, H = 260, left = 44, right = 96, top = 12, bottom = 28;
  const all = series.flatMap((s) => s.points.map((p) => p[0]));
  const t0 = Math.min(...all), t1 = Math.max(...all, t0 + 60);
  const x = (t) => left + ((t - t0) / (t1 - t0)) * (W - left - right);
  const y = (v) => top + (1 - v) * (H - top - bottom);
  const out = svg("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": "Share of answers passing every check, by version over time. Current values are in the versions table." });
  for (const v of [0, 0.5, 1]) {
    out.append(svg("line", { class: "grid", x1: left, x2: W - right, y1: y(v), y2: y(v) }), svg("text", { x: left - 8, y: y(v) + 5, "text-anchor": "end" }, percent(v)));
  }
  const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  out.append(svg("text", { x: left, y: H - 6 }, clock(t0)), svg("text", { x: W - right, y: H - 6, "text-anchor": "end" }, clock(t1)));
  const gate = info.run && info.run.gates.find((g) => g.name === "eval-pass-rate");
  if (gate) {
    out.append(svg("line", { class: "limit", x1: left, x2: W - right, y1: y(gate.limit), y2: y(gate.limit) }),
      svg("text", { x: left + 6, y: y(gate.limit) + 18 }, `Limit ${percent(gate.limit)}`));
  }
  const order = { other: 0, stable: 1, canary: 2 };
  series.sort((a, b) => order[role(a.hash)] - order[role(b.hash)]);
  const labels = [];
  for (const s of series) {
    const last = s.points[s.points.length - 1];
    // Break the line where Prometheus had no data instead of drawing across the gap.
    const path = s.points.map((p, i) => `${i && p[0] - s.points[i - 1][0] <= 30 ? "L" : "M"}${x(p[0]).toFixed(1)} ${y(p[1]).toFixed(1)}`).join("");
    out.append(svg("path", { class: `series ${role(s.hash)}`, d: path }), svg("circle", { class: `dot ${role(s.hash)}`, r: 5, cx: x(last[0]), cy: y(last[1]) }));
    labels.push({ text: s.prompt, x: x(last[0]) + 10, y: y(last[1]) + 5 });
  }
  labels.sort((a, b) => a.y - b.y);
  labels.forEach((l, i) => { if (i) l.y = Math.max(l.y, labels[i - 1].y + 18); out.append(svg("text", { class: "name", x: l.x, y: l.y }, l.text)); });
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
  $("tip").replaceChildren(h("div", {}, chart.clock(at)), ...rows.map(([n, p]) => h("div", {}, h("strong", {}, percent(p[1])), ` ${n}`)));
  $("tip").hidden = false;
  $("tip").style.left = `${Math.min(e.clientX + 14, innerWidth - 150)}px`;
  $("tip").style.top = `${e.clientY + 14}px`;
});
function hideTip() { $("tip").hidden = true; if (chart) chart.cross.setAttribute("visibility", "hidden"); }
$("chart").addEventListener("pointerleave", hideTip);

function drawLists(state, info) {
  const failures = (state.cluster && info.releasing && state.cluster.failures) || [];
  $("failures-section").hidden = !failures.length;
  if (failures.length) $("failures-title").textContent = `Answers ${info.name(info.rollout.current)} got wrong`;
  $("failures").replaceChildren(...failures.slice(0, 6).map((f) => h("div", { className: "failure" },
    h("q", {}, f.question), h("div", {}, h("p", {}, f.answer), h("p", { className: "why" }, `✕ ${explain(f.failed_checks)}`)))));

  // Old versions stay in Prometheus for a while with no traffic; leave them out.
  const live = state.versions.filter((v) => v.rps > 0.01);
  $("versions").replaceChildren(...(live.length ? live.map((v) => h("tr", {},
    h("td", {}, h("span", { className: `key ${info.roles[v.hash] || "other"}` }), v.prompt),
    ...[percent(v.pass_rate), percent(v.error_rate), seconds(v.p95), has(v.cost) ? `$${(v.cost * 1000).toFixed(3)}` : "No data", v.rps.toFixed(1)].map((c) => h("td", {}, c))))
    : [h("tr", {}, h("td", { colSpan: 6 }, "No traffic right now."))]));

  const releases = state.cluster ? state.cluster.releases : [];
  $("history-section").hidden = !releases.length;
  const words = { Successful: ["ok", "✓ Passed every gate"], Failed: ["bad", "✕ Rolled back"], Error: ["bad", "✕ Stopped: a gate could not be measured"], Running: ["none", "Being measured"] };
  $("history").replaceChildren(...releases.map((r) => {
    const [cls, word] = words[r.phase] || ["none", r.phase];
    return h("li", {}, h("strong", {}, info.name(r.hash)),
      h("span", {}, h("span", { className: `verdict ${cls}` }, word), ` ${failedGate(r)}`),
      h("time", { dateTime: r.started }, new Date(r.started).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })));
  }));
}

let shown = null;
function draw(state) {
  shown = state;
  const info = summarize(state);
  $("problems").hidden = !state.problems.length;
  $("problems").textContent = state.problems.length ? `${state.problems.join(". ")}. Some numbers are missing.` : "";
  drawSky(state, info); drawGates(info); drawChart(state, info); drawLists(state, info);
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
  birds.forEach((b) => b.remove()); birds.clear();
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

/* ---------- playground ---------- */

const SAMPLES = ["Can I get a refund?", "How do I deploy my project?", "Do you support SMS codes for 2FA?", "How much does the Pro plan cost?", "What is the weather tomorrow?"];
let promptNames = null;
$("samples").append(...SAMPLES.map((q) => h("button", { type: "button", onclick: () => { $("question").value = q; compare(); } }, q)));
$("ask").onsubmit = (e) => { e.preventDefault(); compare(); };

async function compare() {
  $("ask-button").disabled = true; $("answers").classList.add("busy");
  try {
    if (!promptNames) {
      const info = await getJson("api/prompts");
      promptNames = info.prompts.map((p) => p.name);
      $("play-status").textContent = `Answers come from the ${info.model} and get the same checks as live traffic.`;
    }
    const { answers } = await getJson("api/compare", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: $("question").value.trim(), prompts: promptNames }),
    });
    const base = answers.find((a) => a.cost_usd > 0);
    $("answers").replaceChildren(...answers.map((a) => a.error
      ? h("div", { className: "answer" }, h("h2", {}, a.prompt), h("p", { className: "why" }, a.error))
      : h("div", { className: "answer" },
        h("div", {}, h("h2", {}, a.prompt), h("div", { className: `verdict ${a.passed ? "ok" : "bad"}` }, a.passed ? "✓ Passed every check" : "✕ Would count against it")),
        h("div", {}, h("p", { className: "text" }, a.answer),
          a.passed ? null : h("p", { className: "why" }, explain(a.checks.filter((c) => !c.passed).map((c) => c.name))),
          h("p", { className: "meta" }, `${a.sources.length ? `Used: ${a.sources.join(", ")}` : "No matching help article"}. ${a.tokens} tokens${base && a !== base ? `, ${times(a.cost_usd / base.cost_usd)} the cost of ${base.prompt}` : ""}.`)))));
  } catch {
    $("play-status").textContent = "Could not get answers. Check that the console server is running, then try again.";
  }
  $("ask-button").disabled = false; $("answers").classList.remove("busy");
}

/* ---------- start ---------- */

function route() {
  const page = location.hash === "#playground" ? "playground" : "release";
  for (const p of ["release", "playground"]) {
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
  $("source").append(...recordings.map((r) => h("option", { value: r.name }, `Recording: ${r.title}`)));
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
