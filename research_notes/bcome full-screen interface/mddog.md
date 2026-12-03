# mddog, 3 December 2026

Read on 3 December 2026 for the bcome full-screen interface report, from the repository's README, `Cargo.toml`, `ARCHITECTURE.md` and `docs/behavior.md` (the last only partly read: about 40k of 53.5k characters). mddog is a Markdown viewer, not a cluster tool; it is here for its interaction design. Source: https://github.com/qu8n/mddog

## What it is

- A terminal Markdown viewer (binary `mdd`, version 1.9.0, Rust, MIT), described as reading Markdown "like it's on GitHub or Obsidian". https://github.com/qu8n/mddog
- It draws the page as pixel tiles sent with the Kitty graphics protocol, not as terminal text, and refuses to start where images can't be shown (zellij, Warp, tmux without passthrough). It never falls back to text. https://raw.githubusercontent.com/qu8n/mddog/main/ARCHITECTURE.md
- No TUI framework: raw mode, key and mouse parsing, and image handling are hand-written. https://raw.githubusercontent.com/qu8n/mddog/main/Cargo.toml

## Interaction patterns worth taking

All from https://raw.githubusercontent.com/qu8n/mddog/main/docs/behavior.md unless stated.

- **A behaviour contract with a test per row.** `docs/behavior.md` lists every key and event, and each row has a test. The `?` key screen is generated from the key table, and a test checks that every listed key works.
- **Link labels.** `f` puts one- or two-letter labels on every link, button and collapsible summary; typing a label clicks it. Keyboard access to anything clickable, without Tab cycling.
- **Back history.** Backspace or Ctrl-O goes back, up to 50 steps, across jumps within and between files.
- **A picker with a live preview.** Ctrl-P (or no file argument) opens a fuzzy list of files, newest first, each row showing path, first heading and age. The selected file is previewed beside the list when the window is at least 30×8; previews render on a background thread. Esc returns to the previous place at the same position.
- **Contents sidebar.** `t` opens a heading list (30 cells, capped at a third of the width, hidden below 40 columns). Digits jump to the Nth top-level heading; repeating the digit steps through its children.
- **Mouse everywhere.** Wheel, sideways wheel, drag selection, double-click word selection, hover that shows a link's target in the status row, and a pointer shape change over clickable things.
- **Copy buttons and flashes.** Each code block and diagram has a copy button at its top right; a click copies and flashes "Copied!".
- **Search that waits for Enter.** `/` or Ctrl-F; literal, smart-case; all matches highlighted, the current one stronger; `n`/`N` wrap with a notice.
- **Motion with a purpose.** Jump keys glide about 200 ms per screen; single-row keys don't. Synchronised output (mode 2026) keeps the glide flicker-free.
- **Live reload that keeps your place.** The parent directory is watched; on change the page re-renders within about 200 ms, keeps position by content (mapping through a diff), and shows "Reloaded". A deleted file keeps its last version and marks the status row.
- **Light and dark.** With a light/dark theme pair it asks the terminal for its background (OSC 11), then falls back to the system setting.
- **Hand back the terminal.** `e` opens `$EDITOR` in the same terminal and re-renders after; Ctrl-Z suspends as a shell job and redraws on `fg`.

## Architecture worth taking

From https://raw.githubusercontent.com/qu8n/mddog/main/ARCHITECTURE.md:

- **Renderer separate from terminal.** The renderer knows nothing about terminals; the viewer is an event loop around a pure state machine (`app.rs`). Search marks, selection and hover live in an overlay apart from layout, so they don't re-layout.
- **One main thread owns state and terminal writes;** input, signals, file watching and loading run in threads that send events over a channel.
- **A headless mode** writes tiles and prints one JSON line, which a Claude Code plugin shows in a side pane.

## What this means for bcome

- Take the interaction patterns, not the rendering: pixel tiles redrawn often are what iTerm2's Kitty support is weakest at (see `iterm2_capabilities.md`), and bcome's content is live tables, not documents.
- Link labels map well onto `relations.py`: label each related object (owner, pods, backends, autoscaler) and jump by typing its label.
- Back history and a picker with a preview map onto `cd -` generalised and `go`'s search.
- A behaviour contract with a test per key fits bcome's test-first rule and `tests/test_guide.py`'s habit of keeping docs honest.
- Keeping place across a refresh, by content rather than row number, is what a live list of pods needs when pods come and go.
