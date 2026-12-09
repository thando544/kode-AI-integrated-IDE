# KODEX IDE

A local desktop app (Python + GTK4/libadwaita) where a local model explores a project before it changes anything,
like Cline. It talks to Ollama directly on `127.0.0.1:11434`, so it works offline and does not go through the gateway.

## Run

```bash
./run.sh /path/to/project        # desktop app
python3 -m kodex_ide.cli /path/to/project "your task" [--model qwen3:8b] [--yes]   # terminal agent
python3 -m kodex_ide.cli /path/to/project --analyze [--format text|json] [--out FILE]  # read-only repo intelligence
python3 -m unittest discover -s tests -t .                                         # tests
```

The built-in terminal uses GTK4 VTE and starts your interactive shell in the opened project folder. Commands typed
there run as your user in a PTY; AI tool suggestions do not execute in the terminal. Install the GTK4 VTE introspection
bindings (`gir1.2-vte-3.91`) alongside GTK4 and libadwaita.

Syntax colours are built in (no extra packages). The theme follows your system dark/light setting
(One Dark / One Light colours). Python, JavaScript/TypeScript, Java, C#, C, C++, Go, Rust, shell, JSON, YAML, SQL, HTML and CSS are coloured;
other files show as plain text.
PNG, JPEG, GIF, SVG, WebP, BMP, TIFF, ICO, AVIF and HEIF images open in fitted preview tabs. Previews are local to the IDE; image content is not sent to the assistant.

Visual checks (need a graphical session, not part of the unit tests):

```bash
python3 -m tests.render_check /tmp/ide.png dark    # saves a screenshot of the window with sample chat content (or: light)
python3 -m tests.click_check                       # confirms one click opens a file and expands a folder
```

## Install on this computer (no sudo)

```bash
./install.sh      # adds "KODEX IDE" to the app grid with its icon, and a `kodex-ide [folder]` command
./uninstall.sh    # removes both; your projects and data/ are left alone
```

The launcher points at this folder, so code changes apply the next time you open the app. If you move or rename the folder, run `./install.sh` again.
To rebuild the icon from a different picture: `python3 tools/make_icons.py path/to/picture.png` (needs Pillow), then `./install.sh`.
Checks after installing: `python3 -m tests.install_check`.

## How it works

1. **Explore first.** The model's first request includes `project_overview` (languages, frameworks, entry points, a compact module/test layout,
   and root manifest excerpts such as project scripts and setup notes). For architecture, dependencies, data-flow and Mermaid diagrams it calls
   `architecture_report`. It then uses `list_dir`, `search_code` and `read_file` (max 200 lines per call) for details that need
   paging. The file it reads is shown in the editor with the lines highlighted. Analysis is read-only and does not execute
   project code. See `tests/benchmarks/comprehension_cases.md`.
2. **Enforced, not just requested.** `edit_file` is refused for any file the model has not read in this conversation.
3. **You approve every change.** `edit_file` (shown as a diff), `create_file` and `run_checks` wait for Approve or Decline.
4. **Bounded.** 16 steps per task. At most 2 nudges when the model says "let me do X" but forgets to call the tool.
5. **Safe paths.** Everything stays inside the opened folder. Symlink escapes, `..`, `.env`, keys, `.git` and
   `.secrets` are refused. `run_checks` only runs the project's own `npm` typecheck/check/test script, or `pytest`, with a minimal environment.

## Training data

Every run is saved to `data/sessions/*.jsonl` (your task, each tool call and result, the model's replies, approvals and declines).
Declined edits and failed checks are the useful negative examples. `data/` is git-ignored. Nothing is trained automatically.

## Limits

- `apply` is exact-text replacement (one match required), not a multi-file patch.
- Files over 1 MiB, binary files and files over 256 KiB written are refused.
- The model is small; expect to review its work. Pick another installed model from the dropdown to compare.
