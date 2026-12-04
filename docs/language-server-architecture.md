# KODEX language server integration

## Current editor capabilities

The editor is built from `Gtk.TextView` and a dependency-free tokenizer. It provides useful lexical coloring for the language profiles in `languages.py` and `languages_more.py`, but it does not parse programs, resolve symbols, type-check code, or produce compiler diagnostics. GtkSourceView is not installed in this environment, and no language-server executables (`pylsp`, `pyright-langserver`, `typescript-language-server`, `gopls`, `rust-analyzer`, `clangd`, or `jdtls`) are available.

The tokenizer should remain a fast display fallback. It must not be presented as universal syntax validation or diagnostics.

## Recommended architecture

Add a workspace-scoped `LanguageServerManager` that discovers explicitly supported servers with `shutil.which`, starts them with an argument vector (never through a shell), and owns one JSON-RPC process per language/workspace. The manager should use LSP `initialize`/`initialized`, versioned `didOpen`/`didChange`/`didClose` notifications, and `shutdown`/`exit` lifecycle messages. It should keep protocol IO off the GTK thread, marshal diagnostics and completions to GTK with `GLib.idle_add`, and ignore notifications for stale document versions or a previous project.

The editor adapter should translate LSP UTF-16 ranges to `Gtk.TextBuffer` offsets, render diagnostics with severity-specific tags and gutter marks, and request completion only on explicit user input or a deliberate trigger character. Server absence, timeout, or crash should leave editing and local highlighting fully usable and report the unavailable language service in the status area.

Server selection should be a small allowlist keyed by language and executable, with project root as the process working directory. Do not automatically install servers, execute project configuration, or run shell commands. Project-local servers should require a separate trust decision before launch. Use incremental sync only after full-sync behavior and stale-version tests are reliable.

This is the appropriate extension point for diagnostics and semantic completion. Until a server is installed and that adapter is implemented, the editor's diagnostics and language-aware completion remain unavailable; a regex tokenizer is not a safe substitute.
