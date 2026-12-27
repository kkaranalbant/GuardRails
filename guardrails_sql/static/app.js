"use strict";
const $ = id => document.getElementById(id);
const paths = {
  terminal:"M4 5h16v14H4z M8 9l3 3-3 3m5 0h3",
  history:"M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v5l3 2",
  shield:"M12 2l8 3v6q0 7-8 11-8-4-8-11V5z M8.5 12l2.5 2.5 5-5",
  external:"M14 4h6v6M20 4l-9 9m-1-8H5v14h14v-5",
  arrow:"M4 12h16m-6-6 6 6-6 6",
  database:"M3 6a9 3 0 1 0 18 0 9 3 0 1 0-18 0v12a9 3 0 0 0 18 0V6M3 12a9 3 0 0 0 18 0",
  chevron:"M9 6l6 6-6 6",
  spark:"m10 4 2.5 6.5L19 13l-6.5 2.5L10 22l-2.5-6.5L1 13l6.5-2.5z M19 2v6m-3-3h6",
  code:"m7 7-5 5 5 5M17 7l5 5-5 5M14 4l-4 16",
  play:"M6 4v16l13-8z",
  copy:"M9 9h12v12H9z M15 6V3H3v12h3",
  edit:"m3 21 5-1L21 7l-4-4L4 16zM14 6l4 4",
  table:"M3 4h18v16H3zM3 10h18M3 15h18M10 10v10",
  check:"m5 12 5 5L20 7",
  close:"M6 6l12 12M18 6 6 18",
  blocked:"M12 2l8 3v6q0 7-8 11-8-4-8-11V5z M9 9l6 6m0-6-6 6",
  lock:"M6 10h12v10H6z M8 10V7a4 4 0 0 1 8 0v3",
  clock:"M3 12a9 9 0 1 1 18 0 9 9 0 1 1-18 0M12 7v5l3 2",
  minus:"M5 12h14",
  pulse:"M2 12h5l3-8 4 16 3-8h5",
};
function icon(key) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", paths[key]);
  svg.append(path);
  return svg;
}
function el(tag, text = "", cls = "") {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
}
document.querySelectorAll("[data-icon]").forEach(i => i.replaceWith(icon(i.dataset.icon)));
let config, last, mode = "question", busy = false;
const drafts = {question: "", sql: ""};
const sources = {example:"Example", sql:"Manual SQL", ollama:"Ollama"};
const input = $("input");
function alertUser(message = "") {
  $("alert").hidden = !message;
  $("alert").textContent = message;
}
async function request(path, options) {
  const response = await fetch("/api/" + path, options);
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(typeof err.detail === "string" ? err.detail : "Request failed. Check the input and try again.");
  }
  return response.json();
}
function switchMode(next, value) {
  if (busy) return;
  drafts[mode] = input.value;
  mode = next;
  input.value = value ?? drafts[mode];
  input.maxLength = mode === "sql" ? 4096 : 1000;
  input.placeholder = mode === "sql" ? "SELECT name FROM products LIMIT 5;" : "Ask a question in English or Turkish…";
  input.setAttribute("aria-label", mode === "sql" ? "SQL statement" : "Question");
  input.classList.toggle("mono", mode === "sql");
  for (const name of ["sql","question"]) $(name).setAttribute("aria-pressed", name === mode);
  input.focus();
  markDraft();
}
function markDraft() {
  $("run").disabled = busy || !input.value.trim();
  const changed = last && (last.input !== input.value || last.mode !== mode);
  $("sql-title").textContent = changed
    ? "Previous SQL" : mode === "sql" ? "Submitted SQL" : "Generated SQL";
  $("decision-title").textContent = changed ? "Previous checks" : "Guardrail checks";
}
function showSQL(sql) {
  $("statement").replaceChildren();
  const keywords = /('(?:[^']|'')*'|\b(?:select|from|as|join|on|where|and|or|by|order|group|desc|asc|limit|delete|drop|table|update|set|having|insert|into|with|left|inner|distinct|offset|case|when|end|then|else|null)\b|\b\w+(?=\()|\b\d+\b)/ig;
  for (const line of (sql || "No SQL generated.").split("\n")) {
    const row = el("span","","code-line");
    line.split(keywords).forEach((part,i) => {
      const cls = i%2 === 0 ? "" : part.startsWith("'") ? "string" :
        /^\d/.test(part) ? "number" : config.functions.includes(part.toLowerCase()) ? "fn" : "keyword";
      row.append(el("span",part,cls));
    });
    $("statement").append(row);
  }
}
function table(columns, rows, demo = false) {
  const grid = el("table");
  const header = grid.createTHead().insertRow();
  const numeric = columns.map((_, i) => rows.length && typeof rows[0][i] === "number");
  columns.forEach((key,i) => header.append(el("th", key, numeric[i] ? "num" : "")));
  const body = grid.createTBody();
  for (const values of rows) {
    const row = body.insertRow();
    values.forEach((v,i) => {
      const cell = row.insertCell();
      if (numeric[i]) cell.className = "num";
      if (demo && columns[i] === "revenue") {
        const meter = el("meter");
        meter.max = rows[0][i];
        meter.value = v;
        meter.setAttribute("aria-hidden", "true");
        cell.append(meter, v.toLocaleString("en-US",{style:"currency",currency:"USD"}));
      } else if (v instanceof Node) cell.append(v);
      else cell.textContent = v ?? "NULL";
    });
  }
  return grid;
}
function checks(target, result) {
  target.replaceChildren();
  let skipped = result?.status === "error";
  for (const [key, [name, help]] of Object.entries(config.checks)) {
    const failed = result?.stage === key;
    const item = el("li","",failed ? "fail" : skipped ? "skip" : "");
    const dot = el("span","","dot");
    dot.append(icon(failed ? "close" : skipped ? "minus" : "check"));
    const details = el("div");
    details.append(el("strong",name),el("p",failed ? result.reason : skipped ? "Not evaluated" : help));
    item.append(dot,details);
    target.append(item);
    skipped ||= failed;
  }
}
function render(result) {
  last = {...result, input:input.value, mode};
  const ok = result.status === "allowed", error = result.status === "error";
  $("source").textContent = sources[result.source];
  $("copy").disabled = $("edit").disabled = !result.sql;
  showSQL(result.sql);
  $("count").textContent = ok ? result.row_count + (result.truncated ? "+ rows · capped" : result.row_count === 1 ? " row" : " rows") : "";
  $("elapsed").replaceChildren(icon("clock"), result.elapsed_ms + " ms");
  $("output").replaceChildren(ok && result.row_count
    ? table(result.columns,result.rows,result.source === "example")
    : el("p", ok ? "No matching rows." : result.reason,"empty"));
  const title = ok ? "Query allowed" : error ? "Generation failed" : "Query blocked";
  const subtitle = ok ? "All checks passed" : error ? "No SQL to evaluate" :
    result.stage === "budget" ? "Result withheld" : "Stopped before execution";
  const badge = el("span","","badge");
  badge.append(icon(ok ? "shield" : "blocked"));
  const label = el("div");
  label.append(el("strong",title),el("p",subtitle));
  $("verdict").className = result.status;
  $("verdict").replaceChildren(badge,label);
  checks($("checks"),result);
  $("foot").replaceChildren(icon("lock"),"Read-only sandbox", el("span",result.id));
  markDraft();
}
async function submit(event) {
  event.preventDefault();
  if (busy || !input.value.trim()) return;
  alertUser();
  busy = true;
  document.querySelector(".workspace").setAttribute("aria-busy","true");
  for (const control of $("composer").elements) control.disabled = true;
  $("run").querySelector("span").textContent = "Running…";
  try {
    render(await request("query", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({mode,text:input.value}),
    }));
  } catch (e) { alertUser(e.message); }
  finally {
    busy = false;
    document.querySelector(".workspace").setAttribute("aria-busy","false");
    for (const control of $("composer").elements) control.disabled = false;
    $("run").querySelector("span").textContent = "Run query";
    markDraft();
  }
}
async function audit() {
  try {
    const entries = await request("audit");
    const rows = entries.map(e => [
      new Date(e.timestamp).toLocaleTimeString(), e.id, sources[e.source],
      el("span",e.status,"pill "+e.status), e.code, e.row_count, e.elapsed_ms,
    ]);
    $("events").replaceChildren(rows.length
      ? table(["Time","Request ID","Source","Decision","Code","Rows","Time (ms)"],rows)
      : el("p","Run a query to see its decision here.","empty"));
  } catch (e) { alertUser(e.message); }
}
function navigate() {
  const key = ["#audit","#policy"].includes(location.hash) ? location.hash.slice(1) : "console";
  document.querySelectorAll("main > section").forEach(s => s.hidden = s.id !== key);
  document.querySelectorAll("nav a").forEach(a => a.setAttribute("aria-current",a.hash === "#"+key ? "page" : "false"));
  alertUser();
  if (key === "audit") audit();
}
async function init() {
  config = await request("config");
  $("model").replaceChildren(icon("pulse"),"Ollama · "+config.model);
  for (const [name, question] of Object.entries(config.examples)) {
    const sample = el("button",name);
    sample.type = "button";
    sample.title = question;
    sample.onclick = () => {
      switchMode("question",question);
      $("composer").requestSubmit();
    };
    $("samples").append(sample);
  }
  for (const [name,columns] of Object.entries(config.schema)) {
    $("tables").append(el("h3",name),el("p",Object.entries(columns).map(([k,v]) => k+" "+v).join(", "),"mono"));
  }
  $("functions").textContent = config.functions.join(", ");
  checks($("rules"));
  input.value = Object.values(config.examples)[0];
  render(config.preview);
  $("composer").onsubmit = submit;
  input.oninput = markDraft;
  input.onkeydown = e => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      $("composer").requestSubmit();
    }
  };
  $("sql").onclick = () => switchMode("sql");
  $("question").onclick = () => switchMode("question");
  $("edit").onclick = () => switchMode("sql",last.sql);
  $("clear").onclick = () => switchMode(mode,"");
  $("copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(last.sql);
      $("copy").replaceChildren(icon("check"));
      setTimeout(() => $("copy").replaceChildren(icon("copy")),1500);
    } catch { alertUser("Clipboard unavailable. Select the SQL to copy it manually."); }
  };
  $("schema").onclick = () => $("database").showModal();
  $("close").onclick = () => $("database").close();
  $("refresh").onclick = audit;
  window.addEventListener("hashchange", navigate);
  navigate();
}
init().catch(e => alertUser("Console unavailable. "+e.message));
