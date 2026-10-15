// aise web-shell behaviour (no inline scripts: the CSP only allows files from this server).
"use strict";

function renderDiagrams(root) {
  if (!window.mermaid) return;
  const nodes = (root || document).querySelectorAll("pre.mermaid:not([data-processed])");
  if (nodes.length) window.mermaid.run({ nodes: Array.from(nodes), suppressErrors: true });
}

document.addEventListener("DOMContentLoaded", () => {
  if (window.mermaid) {
    // Diagrams are LLM-written: strict mode (no click handlers, no HTML labels).
    window.mermaid.initialize({ startOnLoad: false, securityLevel: "strict" });
  }
  renderDiagrams(document);
});

document.addEventListener("htmx:afterSwap", (event) => renderDiagrams(event.target));
