// Stream viewer: asks the Workhub agent a question and shows every SSE event as it arrives.
// Plain browser JS, no build step. Talks to the same origin that served this page.
"use strict";

const TOKEN_KEY = "workhub-viewer-token";
const CONVERSATION_KEY = "workhub-viewer-conversation";
const CHART_MARKER = /\[\[chart:([^\]]*)\]\]/g;
const PALETTE = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7"];

const $ = (id) => document.getElementById(id);
const el = {
  token: $("token"),
  claims: $("claims"),
  conversation: $("conversation"),
  newConversation: $("new-conversation"),
  reloadConversations: $("reload-conversations"),
  form: $("ask-form"),
  question: $("question"),
  ask: $("ask"),
  stop: $("stop"),
  status: $("status"),
  statusText: $("status-text"),
  statusTool: $("status-tool"),
  statusClock: $("status-clock"),
  metrics: $("metrics"),
  answer: $("answer"),
  loose: $("loose"),
  looseCharts: $("loose-charts"),
  log: $("log"),
  clearLog: $("clear-log"),
};

// ---- state of the current run ---------------------------------------------------------------

let run = null; // { started, controller, answer, charts: Map, stats, tokenRow, reasoningRow }
let clockTimer = null;
let renderQueued = false;

function newRun() {
  return {
    started: performance.now(),
    controller: new AbortController(),
    answer: "",
    charts: new Map(), // chart id -> { spec, box, chart }
    stats: {
      run_id: "-",
      events: 0,
      statuses: 0,
      tokens: 0,
      chars: 0,
      charts: 0,
      first_status: null,
      first_token: null,
      total: null,
      outcome: "running",
    },
    tokenRow: null,
    reasoningRow: null,
  };
}

const elapsed = () => (run ? (performance.now() - run.started) / 1000 : 0);
const seconds = (value) => (value == null ? "-" : `${value.toFixed(2)}s`);

// ---- auth and conversations -----------------------------------------------------------------

function token() {
  return el.token.value.trim();
}

function showClaims() {
  const parts = token().split(".");
  if (parts.length !== 3) {
    el.claims.textContent = token() ? "not a JWT" : "paste a token to start";
    return;
  }
  try {
    const binary = atob(parts[1].replace(/-/g, "+").replace(/_/g, "/"));
    const bytes = Uint8Array.from(binary, (c) => c.charCodeAt(0));
    const claims = JSON.parse(new TextDecoder().decode(bytes));
    const exp = claims.exp ? new Date(claims.exp * 1000).toLocaleString() : "never";
    el.claims.textContent =
      `user ${claims.user_id} · company ${claims.company_id} · permission ${claims.permission} · expires ${exp}`;
  } catch {
    el.claims.textContent = "unreadable JWT payload";
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      Authorization: `Bearer ${token()}`,
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  if (!response.ok) {
    let detail = await response.text();
    try {
      detail = JSON.stringify(JSON.parse(detail).detail);
    } catch {
      /* keep the raw body */
    }
    throw new Error(`HTTP ${response.status} ${path}: ${detail}`);
  }
  return response;
}

async function loadConversations(select) {
  if (!token()) return;
  try {
    const conversations = await (await api("/conversations")).json();
    el.conversation.replaceChildren(
      ...conversations.map((c) => {
        const option = document.createElement("option");
        option.value = c.id;
        const when = new Date(c.updated_at).toLocaleString();
        option.textContent = `${c.title || c.id.slice(0, 8)} · ${when}`;
        return option;
      }),
    );
    const wanted = select || localStorage.getItem(CONVERSATION_KEY);
    if (wanted && conversations.some((c) => c.id === wanted)) el.conversation.value = wanted;
    if (!conversations.length) {
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "none yet: Ask creates one";
      el.conversation.replaceChildren(option);
    }
  } catch (error) {
    setStatus("failed", error.message);
  }
}

async function createConversation(title) {
  const conversation = await (
    await api("/conversations", { method: "POST", body: JSON.stringify({ title }) })
  ).json();
  localStorage.setItem(CONVERSATION_KEY, conversation.id);
  await loadConversations(conversation.id);
  return conversation.id;
}

// ---- status bar and metrics -----------------------------------------------------------------

function setStatus(state, text, tool) {
  el.status.dataset.state = state;
  el.statusText.textContent = text;
  el.statusTool.hidden = !tool;
  el.statusTool.textContent = tool || "";
}

function tickClock() {
  el.statusClock.textContent = run ? seconds(elapsed()) : "";
}

function renderMetrics() {
  if (!run) return;
  const s = run.stats;
  const items = [
    ["run_id", s.run_id],
    ["outcome", s.outcome],
    ["events", s.events],
    ["statuses", s.statuses],
    ["tokens", s.tokens],
    ["answer chars", s.chars],
    ["charts", s.charts],
    ["first status", seconds(s.first_status)],
    ["first token", seconds(s.first_token)],
    ["total", seconds(s.total)],
  ];
  el.metrics.replaceChildren(
    ...items.map(([name, value]) => {
      const div = document.createElement("div");
      const dt = document.createElement("dt");
      const dd = document.createElement("dd");
      dt.textContent = name;
      dd.textContent = String(value);
      div.append(dt, dd);
      return div;
    }),
  );
}

// ---- event log ------------------------------------------------------------------------------

function logRow(kind, seq, body, extraClass) {
  const li = document.createElement("li");
  li.dataset.kind = kind;
  if (extraClass) li.className = extraClass;
  const cells = [
    ["t", `+${elapsed().toFixed(2)}s`],
    ["seq", seq == null ? "" : `#${seq}`],
    ["kind", kind],
  ];
  for (const [cls, text] of cells) {
    const span = document.createElement("span");
    span.className = cls;
    span.textContent = text;
    li.append(span);
  }
  const content = document.createElement("span");
  content.className = "body";
  if (body instanceof Node) content.append(body);
  else content.textContent = body;
  li.append(content);

  const atBottom = el.log.scrollHeight - el.log.scrollTop - el.log.clientHeight < 40;
  el.log.append(li);
  if (atBottom) el.log.scrollTop = el.log.scrollHeight;
  return li;
}

// Consecutive token (or reasoning) events share one row that grows, instead of one row each.
function groupedRow(kind, event) {
  const key = kind === "token" ? "tokenRow" : "reasoningRow";
  let group = run[key];
  if (!group) {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    const text = document.createElement("div");
    details.append(summary, text);
    group = { count: 0, first: event.seq, summary, text, row: logRow(kind, event.seq, details) };
    run[key] = group;
  }
  group.count += 1;
  group.text.textContent += event.text;
  group.summary.textContent =
    `×${group.count} (#${group.first}–#${event.seq}, ${group.text.textContent.length} chars)`;
  // Any other event closes the group; the next delta then starts a new row.
  if (kind === "token") run.reasoningRow = null;
  else run.tokenRow = null;
}

function closeGroups() {
  run.tokenRow = null;
  run.reasoningRow = null;
}

// ---- answer and charts ----------------------------------------------------------------------

function chartConfig(spec) {
  const pie = spec.type === "pie";
  return {
    type: spec.type,
    data: {
      labels: spec.labels,
      datasets: spec.datasets.map((d, i) => ({
        label: d.label,
        data: d.data,
        backgroundColor: pie ? spec.labels.map((_, j) => PALETTE[j % PALETTE.length]) : PALETTE[i % PALETTE.length],
        borderColor: pie ? undefined : PALETTE[i % PALETTE.length],
      })),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      plugins: {
        title: { display: true, text: spec.title },
        legend: { display: pie || spec.datasets.length > 1 },
      },
      scales: pie
        ? undefined
        : {
            x: { title: { display: Boolean(spec.x_title), text: spec.x_title } },
            y: { beginAtZero: true, title: { display: Boolean(spec.y_title), text: spec.y_title } },
          },
    },
  };
}

// Returns the chart's figure and its Chart.js instance (null without Chart.js). Chart.js keeps
// every instance in a global registry until destroy(), so the caller must destroy it.
function buildChart(spec) {
  let chart = null;
  const box = document.createElement("figure");
  box.className = "chart-box";
  const caption = document.createElement("figcaption");
  caption.textContent = `${spec.id} · ${spec.type} · ${spec.labels.length} points · source ${spec.source}`;
  if (window.Chart) {
    const css = getComputedStyle(document.documentElement);
    window.Chart.defaults.color = css.getPropertyValue("--muted").trim();
    window.Chart.defaults.borderColor = css.getPropertyValue("--line").trim();
    const holder = document.createElement("div");
    holder.className = "canvas";
    const canvas = document.createElement("canvas");
    holder.append(canvas);
    box.append(holder, caption);
    chart = new window.Chart(canvas, chartConfig(spec));
  } else {
    const pre = document.createElement("pre");
    pre.textContent = JSON.stringify(spec, null, 2);
    box.append(pre, caption);
  }
  return { box, chart };
}

function destroyCharts(previous) {
  if (!previous) return;
  for (const { chart } of previous.charts.values()) chart?.destroy();
}

function queueRender() {
  if (renderQueued) return;
  renderQueued = true;
  requestAnimationFrame(() => {
    renderQueued = false;
    renderAnswer();
  });
}

// Renders the markdown answer and moves each chart into the slot its [[chart:id]] marker left.
// Chart boxes are reused across renders, so charts are drawn once, not on every token.
function renderAnswer() {
  const text = run.answer;
  const slotted = text.replace(CHART_MARKER, (_, id) => {
    const safeId = id.replace(/[^\w-]/g, "");
    return `\n\n<div class="chart-slot" data-chart="${safeId}"></div>\n\n`;
  });
  if (window.marked && window.DOMPurify) {
    el.answer.classList.remove("plain");
    el.answer.innerHTML = window.DOMPurify.sanitize(window.marked.parse(slotted));
  } else {
    el.answer.classList.add("plain");
    el.answer.textContent = text;
  }

  const placed = new Set();
  for (const slot of el.answer.querySelectorAll(".chart-slot")) {
    const chart = run.charts.get(slot.dataset.chart);
    if (chart) {
      slot.append(chart.box);
      placed.add(slot.dataset.chart);
    } else {
      slot.classList.add("missing");
      slot.textContent = `[[chart:${slot.dataset.chart}]]: no chart event with this id yet`;
    }
  }
  const loose = [...run.charts.entries()].filter(([id]) => !placed.has(id)).map(([, c]) => c.box);
  el.looseCharts.replaceChildren(...loose);
  el.loose.hidden = loose.length === 0;
}

// ---- SSE ------------------------------------------------------------------------------------

function handleEvent(event) {
  const s = run.stats;
  s.events += 1;
  s.run_id = event.run_id;

  switch (event.kind) {
    case "status":
      closeGroups();
      s.statuses += 1;
      if (s.first_status == null) s.first_status = elapsed();
      setStatus("running", event.text, event.tool);
      logRow("status", event.seq, event.tool ? `${event.text}  [${event.tool}]` : event.text);
      break;
    case "reasoning":
      groupedRow("reasoning", event);
      break;
    case "token":
      s.tokens += 1;
      if (s.first_token == null) s.first_token = elapsed();
      run.answer += event.text;
      s.chars = run.answer.length;
      groupedRow("token", event);
      queueRender();
      break;
    case "chart": {
      closeGroups();
      const spec = event.chart;
      s.charts += 1;
      run.charts.get(spec.id)?.chart?.destroy(); // a repeated id replaces the earlier chart
      run.charts.set(spec.id, { spec, ...buildChart(spec) });
      logRow("chart", event.seq, `${spec.id} ${spec.type} "${spec.title}" · ${spec.labels.length} points · ${spec.datasets.map((d) => d.label).join(", ")}`);
      queueRender();
      break;
    }
    case "completed":
      closeGroups();
      run.answer = event.text; // the final answer is authoritative over the summed tokens
      s.chars = run.answer.length;
      s.outcome = "completed";
      setStatus("completed", "Completed");
      logRow("completed", event.seq, `${event.text.length} chars`);
      queueRender();
      break;
    case "failed":
      closeGroups();
      s.outcome = "failed";
      setStatus("failed", event.text);
      logRow("failed", event.seq, event.text);
      break;
    default:
      closeGroups();
      logRow(event.kind, event.seq, JSON.stringify(event));
  }
  renderMetrics();
}

function handleBlock(block) {
  const data = [];
  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) continue; // comments are keep-alives
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    let value = colon < 0 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "data") data.push(value);
  }
  if (!data.length) return;
  try {
    handleEvent(JSON.parse(data.join("\n")));
  } catch (error) {
    logRow("error", null, `unparsable event: ${error.message}\n${data.join("\n")}`);
  }
}

async function readStream(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer = (buffer + value).replace(/\r\n/g, "\n");
    let end;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      handleBlock(buffer.slice(0, end));
      buffer = buffer.slice(end + 2);
    }
  }
  if (buffer.trim()) handleBlock(buffer);
}

async function ask(question) {
  if (!token()) {
    setStatus("failed", "Paste a JWT first.");
    return;
  }
  destroyCharts(run);
  run = newRun();
  el.answer.replaceChildren();
  el.looseCharts.replaceChildren();
  el.loose.hidden = true;
  el.ask.disabled = true;
  el.stop.disabled = false;
  setStatus("running", "Waiting for the agent…");
  clearInterval(clockTimer);
  clockTimer = setInterval(tickClock, 100);
  renderMetrics();
  logRow("client", null, `ask: ${question}`, "run-start");

  try {
    let conversation = el.conversation.value;
    if (!conversation) {
      conversation = await createConversation(question.slice(0, 60));
      logRow("client", null, `created conversation ${conversation}`);
    }
    localStorage.setItem(CONVERSATION_KEY, conversation);
    const response = await api(`/conversations/${conversation}/ask`, {
      method: "POST",
      headers: { Accept: "text/event-stream" },
      body: JSON.stringify({ question }),
      signal: run.controller.signal,
    });
    logRow("client", null, `HTTP ${response.status} · stream open`);
    await readStream(response);
    logRow("client", null, "stream closed");
    if (run.stats.outcome === "running") {
      run.stats.outcome = "no final event";
      setStatus("failed", "The stream ended without a completed or failed event.");
    }
  } catch (error) {
    if (error.name === "AbortError") {
      run.stats.outcome = "cancelled";
      setStatus("cancelled", "Stopped by you");
      logRow("client", null, "aborted by user");
    } else {
      run.stats.outcome = "error";
      setStatus("failed", error.message);
      logRow("error", null, error.message);
    }
  } finally {
    run.stats.total = elapsed();
    clearInterval(clockTimer);
    tickClock();
    renderMetrics();
    el.ask.disabled = false;
    el.stop.disabled = true;
  }
}

// ---- wiring ---------------------------------------------------------------------------------

el.token.value = localStorage.getItem(TOKEN_KEY) || "";
showClaims();
loadConversations();

el.token.addEventListener("change", () => {
  localStorage.setItem(TOKEN_KEY, token());
  showClaims();
  loadConversations();
});
el.token.addEventListener("input", showClaims);
el.conversation.addEventListener("change", () => localStorage.setItem(CONVERSATION_KEY, el.conversation.value));
el.reloadConversations.addEventListener("click", () => loadConversations());
el.newConversation.addEventListener("click", () =>
  createConversation(null).catch((error) => setStatus("failed", error.message)),
);
el.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const question = el.question.value.trim();
  if (question && !el.ask.disabled) ask(question);
});
el.question.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) el.form.requestSubmit();
});
el.stop.addEventListener("click", () => run && run.controller.abort());
el.clearLog.addEventListener("click", () => el.log.replaceChildren());
