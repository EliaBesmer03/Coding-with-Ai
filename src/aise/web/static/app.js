// aise web-shell behaviour (no inline scripts: the CSP only allows files from this server).
"use strict";

document.addEventListener("DOMContentLoaded", () => {
  if (window.mermaid) {
    // Diagrams are LLM-written: strict mode (no click handlers, no HTML labels).
    window.mermaid.initialize({ startOnLoad: false, securityLevel: "strict" });
  }
});
