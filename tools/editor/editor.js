// Bundle entry for aise's editor (built by scripts/build-editor.sh, not loaded directly).
// Exposes a tiny API on window.aiseEditor so app.js needs no module loader.
import { EditorView, basicSetup } from "codemirror";
import { EditorState } from "@codemirror/state";
import { python } from "@codemirror/lang-python";
import { markdown } from "@codemirror/lang-markdown";
import { MergeView } from "@codemirror/merge";

function language(path) {
  if (path.endsWith(".py")) return [python()];
  if (path.endsWith(".md")) return [markdown()];
  return [];
}

window.aiseEditor = {
  // Editable editor for `path`; onChange(text) is called on every edit.
  open(parent, path, text, onChange) {
    return new EditorView({
      parent,
      doc: text,
      extensions: [
        basicSetup,
        ...language(path),
        EditorView.updateListener.of((update) => {
          if (update.docChanged && onChange) onChange(update.state.doc.toString());
        }),
      ],
    });
  },
  // Read-only side-by-side diff of `before` and `after`.
  mergeView(parent, path, before, after) {
    const readOnly = [basicSetup, ...language(path), EditorState.readOnly.of(true), EditorView.editable.of(false)];
    return new MergeView({
      parent,
      a: { doc: before, extensions: readOnly },
      b: { doc: after, extensions: readOnly },
      highlightChanges: true,
      gutter: true,
    });
  },
};
