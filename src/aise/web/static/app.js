// aise web-shell behaviour (no inline scripts: the CSP only allows files from this server).
"use strict";

let previewCounter = 0;

function renderDiagrams(root) {
  if (!window.mermaid) return;
  const nodes = (root || document).querySelectorAll("pre.mermaid:not([data-processed])");
  if (nodes.length) window.mermaid.run({ nodes: Array.from(nodes), suppressErrors: true });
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

document.addEventListener("htmx:afterSwap", (event) => {
  renderDiagrams(event.target);
  mountEditors(event.target);
  mountDiffs(event.target);
});

// Adopt edits made in another editor (e.g. VS Code) when the developer comes back.
window.addEventListener("focus", () => {
  const layout = document.querySelector("[data-project]");
  if (layout && window.htmx) {
    window.htmx.ajax("POST", `/p/${layout.dataset.project}/sync`, { target: "#sync-status" });
  }
});
