import * as monaco from "monaco-editor";

import "monaco-editor/min/vs/editor/editor.main.css";

import EditorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";

import JsonWorker from "monaco-editor/esm/vs/language/json/json.worker?worker";

import CssWorker from "monaco-editor/esm/vs/language/css/css.worker?worker";

import HtmlWorker from "monaco-editor/esm/vs/language/html/html.worker?worker";
import "./style.css";
import TypeScriptWorker from "monaco-editor/esm/vs/language/typescript/ts.worker?worker";


globalThis.MonacoEnvironment = {
  getWorker(_workerId, label) {
    switch (label) {
      case "json":
        return new JsonWorker();

      case "css":
      case "scss":
      case "less":
        return new CssWorker();

      case "html":
      case "handlebars":
      case "razor":
        return new HtmlWorker();

      case "javascript":
      case "typescript":
        return new TypeScriptWorker();

      default:
        return new EditorWorker();
    }
  },
};

const container = document.getElementById("editor-container");

monaco.editor.defineTheme("kodex-dark", {
  base: "vs-dark",
  inherit: true,
  rules: [],
  colors: {
    "editor.background": "#101010",
    "editor.foreground": "#F5F5F5",
    "editorLineNumber.foreground": "#666666",
    "editorLineNumber.activeForeground": "#F5A623",
    "editorCursor.foreground": "#F5A623",
    "editor.selectionBackground": "#663F1C",
    "editor.lineHighlightBackground": "#191919",
    "editorIndentGuide.background1": "#292929",
    "editorIndentGuide.activeBackground1": "#F5A623",
    "editorWidget.background": "#181818",
    "editorWidget.border": "#333333",
  },
});

const editor = monaco.editor.create(container, {
  value: [
    "// Welcome to KODEX",
    "// Local Monaco editor prototype",
    "",
    "function greet(name) {",
    "    return `Hello, ${name}! Welcome to KODEX.`;",
    "}",
    "",
    'console.log(greet("Engineer"));',
  ].join("\n"),

  language: "javascript",
  theme: "kodex-dark",

  automaticLayout: true,
  minimap: {
    enabled: true,
  },

  fontSize: 14,
  fontFamily: "JetBrains Mono, Fira Code, monospace",
  fontLigatures: true,
  lineNumbers: "on",
  roundedSelection: false,
  scrollBeyondLastLine: false,
  smoothScrolling: true,
  cursorBlinking: "smooth",
  cursorSmoothCaretAnimation: "on",
  folding: true,
  bracketPairColorization: {
    enabled: true,
  },
  guides: {
    indentation: true,
    bracketPairs: true,
  },
  padding: {
    top: 14,
    bottom: 14,
  },
});

const status = document.getElementById("editor-status");
const count = document.getElementById("character-count");
const position = document.getElementById("cursor-position");

function updateStatus() {
  const model = editor.getModel();

  if (!model) return;

  const value = model.getValue();
  const cursor = editor.getPosition();

  count.textContent = `${value.length} characters`;

  if (cursor) {
    position.textContent = `Ln ${cursor.lineNumber}, Col ${cursor.column}`;
  }
}

editor.onDidChangeModelContent(updateStatus);
editor.onDidChangeCursorPosition(updateStatus);

editor.onDidChangeModel(() => {
  const model = editor.getModel();

  if (model) {
    document.getElementById("language").textContent = model.getLanguageId();
  }
});

updateStatus();

status.textContent = "Monaco ready";

editor.focus();

globalThis.kodexMonaco = {
  getValue: () => editor.getValue(),

  setValue: (value) => editor.setValue(value),

  focus: () => editor.focus(),

  getEditor: () => editor,

  getMonaco: () => monaco,

  dispose: () => editor.dispose(),
};

const observer = new ResizeObserver(() => {
  editor.layout();
});

observer.observe(container);
