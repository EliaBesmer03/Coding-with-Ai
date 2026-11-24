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

function openComment(address) {
  const box = document.getElementById("comment-box");
  if (!box) return;
  box.hidden = false;
  box.querySelector("[data-comment-address]").textContent = address;
  box.querySelector("input[name=address]").value = address;
  box.querySelector("#comment-result").textContent = "";
  box.querySelector("textarea").focus();
}

document.addEventListener("click", (event) => {
  if (event.target.closest("[data-comment-close]")) {
    document.getElementById("comment-box").hidden = true;
  }
});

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
      status.textContent = (await saved.text()).replace(/<[^>]*>/g, "").trim();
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
    window.mermaid.initialize({ startOnLoad: false, securityLevel: "strict" });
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

// Keep the open artefact tab in step with the workflow. The rail is refreshed whenever a phase
// changes (run finished, revision from the chat, approval); then the tab is reloaded too, unless
// the developer is typing in it, so no unsaved input is lost.
let currentTab = null;

function isEditing(content) {
  if (content.contains(document.activeElement) && document.activeElement !== content) return true;
  if (Array.from(content.querySelectorAll(".editor-status")).some((s) => s.textContent.includes("unsaved"))) {
    return true;
  }
  return Array.from(content.querySelectorAll("textarea, input[type=text], input:not([type])")).some(
    (field) => field.value.trim() !== "",
  );
}

const refreshTab = debounce(() => {
  const content = document.getElementById("tab-content");
  if (!content || !currentTab || !window.htmx || isEditing(content)) return;
  window.htmx.ajax("GET", currentTab, { target: "#tab-content", swap: "innerHTML" });
}, 150);

document.addEventListener("htmx:afterSwap", (event) => {
  if (event.target.id === "tab-content") {
    // only a GET can be repeated: a POST (e.g. "Start change") leaves the tab address as it was
    const verb = event.detail.requestConfig && event.detail.requestConfig.verb;
    if (!verb || verb.toLowerCase() === "get") {
      currentTab = event.detail.pathInfo && event.detail.pathInfo.requestPath;
    }
  } else if (event.target.id === "rail") {
    refreshTab();
  }
});

// Adopt edits made in another editor (e.g. VS Code) when the developer comes back.
window.addEventListener("focus", () => {
  const layout = document.querySelector("[data-project]");
  if (layout && window.htmx) {
    window.htmx.ajax("POST", `/p/${layout.dataset.project}/sync`, { target: "#sync-status" });
  }
});
