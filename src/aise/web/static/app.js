// aise web-shell behaviour (no inline scripts: the CSP only allows files from this server).
"use strict";

let previewCounter = 0;

async function renderDiagrams(root) {
  if (!window.mermaid) return;
  const nodes = (root || document).querySelectorAll("pre.mermaid:not([data-processed])");
  if (!nodes.length) return;
  await window.mermaid.run({ nodes: Array.from(nodes), suppressErrors: true });
  makeCommentable(root || document);
}

// Click-to-comment (P3): map rendered SVG elements back to design element addresses using the
// element index the server sends with each figure. No Mermaid click directives are used.
function candidatesOf(element) {
  const names = [];
  if (element.id) {
    // mermaid.run() prefixes ids with the diagram's svg id: "mermaid-1795…-classId-Task-0",
    // "mermaid-1795…-flowchart-UC_1-1", "mermaid-1795…-n_AppServer".
    const id = element.id.replace(/^mermaid-\d+-/, "");
    names.push(element.id, id);
    names.push(id.replace(/^[A-Za-z]+-/, "").replace(/-\d+$/, ""));
  }
  const name = element.getAttribute("name");
  if (name) names.push(name);
  if (element.tagName.toLowerCase() === "text") names.push(element.textContent.trim());
  return names;
}

function makeCommentable(root) {
  for (const figure of root.querySelectorAll("figure.diagram[data-elements]")) {
    let index;
    try {
      index = JSON.parse(figure.dataset.elements || "{}");
    } catch {
      continue;
    }
    const svg = figure.querySelector("svg");
    if (!svg || svg.dataset.commentable) continue;
    svg.dataset.commentable = "1";
    for (const element of svg.querySelectorAll("g[id], rect[name], text")) {
      const match = candidatesOf(element).find((name) => Object.hasOwn(index, name));
      if (!match) continue;
      element.classList.add("commentable");
      element.addEventListener("click", (event) => {
        event.stopPropagation();
        openComment(index[match]);
      });
    }
  }
}

// A clicked diagram element (or trace id) becomes a reference chip in the page's composer.
function openComment(address) {
  addChip(address);
}

function addChip(address) {
  const form = document.querySelector("[data-composer]");
  if (!form || !address) return;
  const chips = form.querySelector("[data-chips]");
  if (Array.from(chips.querySelectorAll("input")).some((input) => input.value === address)) return;
  const chip = document.createElement("span");
  chip.className = "chip";
  chip.textContent = address;
  const input = document.createElement("input");
  input.type = "hidden";
  input.name = "refs";
  input.value = address;
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "chip-remove";
  remove.setAttribute("aria-label", `Remove ${address}`);
  remove.textContent = "×";
  remove.addEventListener("click", () => chip.remove());
  chip.append(input, remove);
  chips.appendChild(chip);
  form.querySelector("textarea[name=message]").focus();
}

async function renderPreview(target, source) {
  if (!window.mermaid || !target) return;
  try {
    const { svg } = await window.mermaid.render(`preview-${++previewCounter}`, source);
    target.innerHTML = svg; // produced by Mermaid in strict mode (sanitised SVG)
  } catch (error) {
    target.textContent = `Diagram has an error: ${error.message || error}`;
  }
}

function debounce(fn, ms) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
}

async function mountEditors(root) {
  if (!window.aiseEditor) return;
  for (const host of (root || document).querySelectorAll(".editor:not([data-ready])")) {
    host.dataset.ready = "1";
    const shell = host.closest(".editor-shell");
    const status = shell.querySelector(".editor-status");
    const preview = shell.querySelector(".diagram-preview");
    const response = await fetch(host.dataset.raw);
    const text = response.ok ? await response.text() : "";
    let current = text;
    const update = debounce((value) => renderPreview(preview, value), 400);
    window.aiseEditor.open(host, host.dataset.path, text, (value) => {
      current = value;
      status.textContent = "unsaved changes";
      if (preview) update(value);
    });
    if (preview) renderPreview(preview, text);
    shell.querySelector("[data-editor-save]").addEventListener("click", async () => {
      const body = new URLSearchParams({ content: current });
      const saved = await fetch(host.dataset.save, { method: "POST", body });
      const html = await saved.text();
      const result = shell.querySelector(".editor-result");
      if (saved.ok && result) {
        // our own server-rendered (escaped) partial: what the edit means for the other phases
        result.innerHTML = html;
        status.textContent = "saved";
        const rail = document.getElementById("rail");
        if (rail && window.htmx) window.htmx.trigger(rail, "sse:rail");
      } else {
        status.textContent = html.replace(/<[^>]*>/g, "").trim();
      }
    });
  }
}

async function textOf(url) {
  if (!url) return "";
  const response = await fetch(url);
  return response.ok ? response.text() : "";
}

async function mountDiffs(root) {
  if (!window.aiseEditor) return;
  for (const host of (root || document).querySelectorAll(".diff:not([data-ready])")) {
    host.dataset.ready = "1";
    const [before, after] = await Promise.all([textOf(host.dataset.before), textOf(host.dataset.after)]);
    window.aiseEditor.mergeView(host, host.dataset.path, before, after);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  if (window.mermaid) {
    // Diagrams are LLM-written: strict mode (no click handlers, no HTML labels).
    const dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    window.mermaid.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      theme: "base",
      fontFamily: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Inter', 'Segoe UI', sans-serif",
      themeVariables: dark
        ? {
            darkMode: true, background: "#18181d", primaryColor: "#23233a", primaryBorderColor: "#7c7cf0",
            primaryTextColor: "#ececf1", secondaryColor: "#1f1f25", tertiaryColor: "#18181d",
            lineColor: "#74747f", textColor: "#ececf1", noteBkgColor: "#2a2618", noteTextColor: "#ececf1",
            actorBkg: "#23233a", actorBorder: "#7c7cf0", actorTextColor: "#ececf1", signalColor: "#a9a9b5",
            signalTextColor: "#ececf1", labelBoxBkgColor: "#1f1f25", fontSize: "13px",
          }
        : {
            background: "#fafafb", primaryColor: "#eeeefc", primaryBorderColor: "#8b8be6",
            primaryTextColor: "#17171c", secondaryColor: "#f2f2f4", tertiaryColor: "#ffffff",
            lineColor: "#8b8b96", textColor: "#17171c", noteBkgColor: "#fdf3e4", noteTextColor: "#17171c",
            actorBkg: "#eeeefc", actorBorder: "#8b8be6", actorTextColor: "#17171c", signalColor: "#55555f",
            signalTextColor: "#17171c", labelBoxBkgColor: "#f2f2f4", fontSize: "13px",
          },
    });
  }
  renderDiagrams(document);
  mountEditors(document);
  mountDiffs(document);
});

// Failed requests must not look like "nothing happened": htmx drops 4xx/5xx responses, so show
// the server's message (refused gate, busy project, cross-origin check, crash) in a toast.
function showError(text) {
  let toast = document.getElementById("error-toast");
  if (!toast) {
    toast = document.createElement("div");
    toast.id = "error-toast";
    toast.className = "error toast";
    toast.setAttribute("role", "alert");
    toast.addEventListener("click", () => toast.remove());
    document.body.appendChild(toast);
  }
  toast.textContent = text;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => toast.remove(), 10000);
}

document.addEventListener("htmx:responseError", (event) => {
  const xhr = event.detail.xhr;
  const body = new DOMParser().parseFromString(xhr.responseText || "", "text/html");
  const message = (body.body.textContent || "").trim() || `Request failed (${xhr.status}).`;
  showError(message);
});

document.addEventListener("htmx:sendError", () => {
  showError("The aise server cannot be reached. Is it still running?");
});

document.addEventListener("htmx:afterSwap", (event) => {
  renderDiagrams(event.target);
  mountEditors(event.target);
  mountDiffs(event.target);
});

// Keep the page in step with the workflow. The pipeline (#rail) is refreshed by SSE whenever a
// phase changes; then every [data-refresh] region and the open artefact view are reloaded too,
// unless the developer is typing in it, so no unsaved input is lost.
let currentTab = null;

// Only typing counts: a focused button (e.g. the "Generate requirements" just clicked) or a mode
// radio must not stop the region from showing the new state.
function isEditing(content) {
  const active = document.activeElement;
  if (active && content.contains(active) && active.matches("textarea, select, input:not([type=radio]):not([type=checkbox]):not([type=hidden]), [contenteditable]")) {
    return true;
  }
  if (Array.from(content.querySelectorAll(".editor-status")).some((s) => s.textContent.includes("unsaved"))) {
    return true;
  }
  if (content.querySelector(".chip")) return true;
  return Array.from(content.querySelectorAll("textarea, input[type=text], input:not([type])")).some(
    (field) => field.value.trim() !== "",
  );
}

function refreshRegion(element, url) {
  if (!element || !url || !window.htmx || isEditing(element)) return;
  // `source` matters: without it every request comes from <body>, and htmx keeps only the last
  // one queued per element, so most regions silently never refreshed.
  window.htmx.ajax("GET", url, { source: element, target: element, swap: "innerHTML" });
}

const refreshAll = debounce(() => {
  for (const region of document.querySelectorAll("[data-refresh]")) {
    refreshRegion(region, region.dataset.refresh);
  }
  const content = document.getElementById("tab-content");
  if (content && currentTab) refreshRegion(content, currentTab);
}, 150);

document.addEventListener("htmx:afterSwap", (event) => {
  if (event.target.id === "tab-content") {
    // only a GET can be repeated: a POST (e.g. "Run all") leaves the tab address as it was
    const verb = event.detail.requestConfig && event.detail.requestConfig.verb;
    if (!verb || verb.toLowerCase() === "get") {
      currentTab = event.detail.pathInfo && event.detail.pathInfo.requestPath;
    }
  } else if (event.target.id === "rail") {
    markCurrentPage();
    refreshAll();
  }
  if (event.target.closest && event.target.closest(".conversation")) {
    startTimers();
    if (event.target.id === "conversation-log") scrollConversation();
  }
});

// A next-step action swaps nothing itself; show its effect at once instead of waiting for SSE.
document.addEventListener("htmx:afterRequest", (event) => {
  const source = event.detail.elt;
  if (event.detail.successful && source && source.hasAttribute && source.hasAttribute("data-refresh-after")) {
    refreshAll();
    const rail = document.getElementById("rail");
    if (rail && window.htmx) window.htmx.trigger(rail, "sse:rail");
  }
  if (event.detail.successful && source && source.matches && source.matches("[data-composer]")) {
    source.reset();
    for (const chip of source.querySelectorAll(".chip")) chip.remove();
    applyMode(source);
  }
});

function markCurrentPage() {
  const page = document.querySelector("[data-page].workspace, .workspace[data-page]");
  const current = page && page.dataset.page;
  for (const stage of document.querySelectorAll("#rail .stage")) {
    stage.classList.toggle("current", stage.dataset.page === current);
  }
}

// Composer: the chosen mode decides which fields and hints are visible.
function applyMode(form) {
  const checked = form.querySelector("input[name=mode]:checked");
  const mode = checked ? checked.value : "";
  for (const hint of form.querySelectorAll("[data-hint]")) hint.hidden = hint.dataset.hint !== mode;
  for (const part of form.querySelectorAll("[data-mode-only]")) part.hidden = part.dataset.modeOnly !== mode;
  const message = form.querySelector("textarea[name=message]");
  if (message) {
    message.placeholder =
      mode === "answer" ? "Anything else? (optional)" : mode === "ask" ? "Ask a question…" : "Describe the change…";
  }
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") refreshAll();
});

// Cmd/Ctrl + Enter sends the composer.
document.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || !(event.metaKey || event.ctrlKey)) return;
  const form = event.target.closest && event.target.closest("[data-composer]");
  if (form) {
    event.preventDefault();
    form.requestSubmit();
  }
});

document.addEventListener("change", (event) => {
  const form = event.target.closest && event.target.closest("[data-composer]");
  if (form && event.target.name === "mode") applyMode(form);
});

document.addEventListener("click", (event) => {
  const compose = event.target.closest && event.target.closest("[data-compose]");
  if (compose) {
    const form = document.querySelector("[data-composer]");
    if (!form) return;
    const radio = form.querySelector(`input[name=mode][value="${compose.dataset.compose}"]`);
    if (radio) radio.checked = true;
    applyMode(form);
    const first = form.querySelector("[data-mode-only]:not([hidden]) textarea, textarea[name=message]");
    if (first) first.focus();
    return;
  }
  if (event.target.closest && event.target.closest("[data-close-trace]")) {
    document.getElementById("trace-panel").innerHTML = "";
    return;
  }
  const chip = event.target.closest && event.target.closest("[data-chip]");
  if (chip) {
    event.preventDefault();
    addChip(chip.dataset.chip);
  }
});

// Running time of the current operation ("3:12").
function scrollConversation() {
  const log = document.getElementById("conversation-log");
  if (log) log.scrollTop = log.scrollHeight;
}

function startTimers() {
  for (const time of document.querySelectorAll("time[data-since]")) {
    const since = Date.parse(time.dataset.since);
    if (Number.isNaN(since)) continue;
    const seconds = Math.max(0, Math.floor((Date.now() - since) / 1000));
    time.textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  }
}
setInterval(startTimers, 1000);

document.addEventListener("DOMContentLoaded", () => {
  markCurrentPage();
  for (const form of document.querySelectorAll("[data-composer]")) applyMode(form);
  startTimers();
  scrollConversation();
});

document.addEventListener("htmx:afterSettle", (event) => {
  for (const form of event.target.querySelectorAll ? event.target.querySelectorAll("[data-composer]") : []) {
    applyMode(form);
  }
});

// Adopt edits made in another editor (e.g. VS Code) when the developer comes back.
window.addEventListener("focus", () => {
  refreshAll(); // a background tab may have missed an update
  const layout = document.querySelector("[data-project]");
  if (layout && window.htmx) {
    window.htmx.ajax("POST", `/p/${layout.dataset.project}/sync`, { target: "#sync-status" });
  }
});
