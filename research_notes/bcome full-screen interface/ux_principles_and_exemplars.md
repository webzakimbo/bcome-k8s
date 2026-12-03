# UX principles and exemplars for terminal interfaces, 3 December 2026

Gathered by web research on 3 December 2026 for the bcome full-screen interface report.

Notes on sources: "fetched" means the page was read on this date. "Unconfirmed" means the point comes from search summaries, secondary write-ups or prior knowledge and was not checked against the primary page. Two Apple HIG pages and the Material motion page returned no body text when fetched, so points from them are marked unconfirmed.

## A. Principles, translated to a character grid

### Nielsen's 10 usability heuristics

Source for the list: https://www.nngroup.com/articles/ten-usability-heuristics/ (fetched).

- **1. Visibility of system status.** In a grid: one fixed status row that always says where you are (environment / cluster / namespace), when data was last fetched, and what is running. Technique: a breadcrumb in the top row, a "fetched 12s ago" age stamp per panel, and a spinner glyph in the cell where the work happens, not in a far corner. NN/g response limits: 0.1 s feels instant, 1 s keeps flow, 10 s needs percent-done and a cancel (https://www.nngroup.com/articles/response-times-3-important-limits/, fetched). Clig.dev: "Print something to the user in <100ms" (https://clig.dev/, fetched).
- **2. Match with the real world.** Use the user's own words: the names of their environments, apps and views, not internal object names. Technique: label panes with the hierarchy noun ("Namespaces", "Pods") and show counts.
- **3. User control and freedom.** Clearly marked exits. Technique: `Esc` always goes back one level and never does anything else; `q` quits only from the top. A TUI essay puts it as "Esc should always return the user to a responsive UI. A TUI that hangs is a TUI that gets killed" (https://dev.to/hyperb1iss/the-terminal-renaissance-designing-beautiful-tuis-in-the-age-of-ai-24do, fetched). Clig.dev: "Let the user escape", Ctrl-C must work during network waits (https://clig.dev/).
- **4. Consistency and standards.** Same key, same meaning, in every pane. Follow macOS where the terminal lets keys through (see "Consistency" below).
- **5. Error prevention.** Constrain before confirming: grey out or hide actions that cannot apply; make the protected environment visibly different before the user acts, not only at the confirmation.
- **6. Recognition rather than recall.** Visible key hints, a command palette, which-key popups (see below).
- **7. Flexibility and efficiency.** Layer it: arrows and mouse for novices; single-key actions, `:` commands and palette for experts. The TUI essay suggests "universal keys first, then vim motions, then single-key actions, then composed power commands" (https://dev.to/hyperb1iss/the-terminal-renaissance-designing-beautiful-tuis-in-the-age-of-ai-24do).
- **8. Aesthetic and minimalist design.** Every cell is scarce; spend it on data. Use whitespace and tone, not boxes, to separate (see Hierarchy).
- **9. Recognise, diagnose, recover from errors.** Plain-language message, the failing object named, and a suggested next action. Clig.dev: "Catch errors and rewrite them for humans", put the most important line last, use red sparingly (https://clig.dev/).
- **10. Help and documentation.** In context: `?` opens help for the focused pane only; `help COMMAND` text is reused, not duplicated.

### Gestalt

- **Proximity.** Whitespace groups more strongly than colour or shape: proximity "can overpower competing visual cues such as similarity of color or shape" (https://www.nngroup.com/articles/gestalt-proximity/, fetched). In a grid: one blank row or two blank columns between groups; zero inside a group. Keep a label on the same row as its value.
- **Similarity.** Same kind of thing, same style. Technique: every status uses one glyph + colour pair (`●` running green, `◐` pending yellow, `✕` failed red) in every pane.
- **Common region.** A shaded background block (Solarized base02 on base03) groups as well as a border does and costs no cells. Refactoring UI: before a border, try spacing, a different background, or nothing (https://medium.com/refactoring-ui/7-practical-tips-for-cheating-at-design-40c736799886, search summary, unconfirmed wording).
- **Continuity.** Tree guides (`├─ └─ │`) carry the eye down a hierarchy; aligned columns carry it across. Align numbers right, text left, and keep column positions stable as data refreshes.
- **Figure/ground.** The focused pane is the figure: brighter text (base1) and an accent marker; unfocused panes recede (base01 text). Overlays (palette, confirm) sit on a background tone one step higher so they read as "above".

### Visual hierarchy and typography with one monospace font

- **Levers you have.** Bold, dim (faint), italic (font-dependent), underline, reverse video, case, indentation, spacing and colour tone. No size change. Unconfirmed: some fonts render dim and italic poorly; test in iTerm2 with the user's font.
- **Emphasise by de-emphasising.** Make the surroundings quieter rather than the target louder (Refactoring UI, via https://github-wiki-see.page/m/KeynesYouDigIt/Knowledge/wiki/Refactoring-UI, secondary summary, unconfirmed wording). In a grid: secondary columns in base01, primary column in base0, the one key value in base1 bold.
- **Use fewer borders.** Box-drawing uses two columns and two rows per box, and copy-paste picks it up. Will McGugan criticises tools where copying "picks up line numbers and box-drawing characters" (https://willmcgugan.github.io/announcing-toad, fetched). Technique: separate with whitespace and background tone; reserve one rule line for the main split.
- **Case.** Small-caps does not exist; uppercase short headings (`PODS  12`) in base01 work as section labels. Use sparingly; uppercase reads slower in runs.
- **Alignment.** Right-align numbers and ages; decimal-align where needed; truncate the middle of long names (`checkout-…-7f9c`) so prefix and suffix stay legible.
- **Text selection.** Draw nothing inside a data line that the user would not want when copying it.

### Colour

- **Restraint.** "Use color with intention", highlight what matters (https://clig.dev/). The TUI essay: "usable at 16 colors, beautiful at true color", with monochrome as the baseline, and colour slots named by function, not appearance (https://dev.to/hyperb1iss/the-terminal-renaissance-designing-beautiful-tuis-in-the-age-of-ai-24do).
- **Semantic colour.** Map meanings to tokens once (focus, ok, warn, error, protected, stale, link) and use them only for those meanings. Lip Gloss models this with adaptive colours chosen at runtime for light or dark backgrounds, and downsamples TrueColor → 256 → 16 → 1-bit (https://github.com/charmbracelet/lipgloss, fetched).
- **Solarized roles.** Dark mode: base03 background, base02 background highlight, base0 body text (explicitly "not base00"), base1 emphasis; light mode inverts (base3, base2, base00, base01). The monotones have symmetric CIELAB lightness steps, so a design keeps its contrast when switched between light and dark (https://ethanschoonover.com/solarized/, fetched). Use: base03 = page, base02 = raised surface / selection / overlay, base01 = secondary text and rules, base0 = body, base1 = emphasis. That gives three "elevation" levels without new colours.
- **Contrast.** base0 on base03 is about 4.75:1, which passes WCAG AA (4.5:1) but not AAA (7:1); base00 on base03 is about 3.4:1 and fails AA for body text (https://lists.gnu.org/r/emacs-devel/2020-09/msg01266.html, via search summary; threshold from https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html). So: never set body text in base01/base00 on base03; keep them for labels and de-emphasis only. Solarized's author aimed for reduced brightness contrast, not WCAG (https://ethanschoonover.com/solarized/).
- **Colour-blind safety.** WCAG 1.4.1: colour must not be the only way information is conveyed; pair it with text, symbols or pattern (https://www.w3.org/WAI/WCAG22/Understanding/use-of-color.html, fetched). Solarized red and green are distinguished by hue, which red-green colour-blind users may not see (unconfirmed for Solarized specifically). Technique: every status has a glyph and a word; the protected marker is a word plus a colour.
- **Honour `NO_COLOR`.** Disable colour when `NO_COLOR` is set non-empty or `TERM=dumb` (https://clig.dev/).

### Fitts's law and hit targets in cells

- Bigger and nearer targets are faster; include the label in the clickable area; screen edges act as near-infinite targets for a mouse (https://www.nngroup.com/articles/fitts-law/, fetched).
- In a grid: a cell is roughly 8×16 points, so a one-cell target is tiny. Make the whole row the target, not the name; make tabs and hint buttons at least the width of their label plus one cell each side; put the always-used bar on the top or bottom edge.
- Do not crowd small targets side by side; NN/g warns users overshoot onto the wrong one (https://www.nngroup.com/articles/fitts-law/).
- btop shows the pattern: "all buttons with a highlighted key are clickable" (https://github.com/aristocratos/btop, fetched). The key letter is both the keyboard hint and the mouse target.

### Affordances and signifiers

- Without hover: signifiers must be static. Techniques: a highlighted key letter inside a label (btop), brackets or reverse-video on buttons, `▸` on expandable rows, underline on links, `↑ N more` / `↓ N more` rows at list edges.
- With hover (iTerm2 reports mouse motion when the app asks): highlight the row under the pointer. Claude Code's fullscreen mode does this for suggestion lists: "Hovering highlights the row under your cursor" (https://code.claude.com/docs/en/fullscreen, fetched). Treat hover as a bonus, never the only signifier.
- Links: OSC 8 hyperlinks are Cmd-clickable in iTerm2 (https://iterm2.com/documentation-escape-codes.html, fetched). Use them for console URLs and docs.

### Progressive disclosure

- Show the core first; defer advanced options; "It must be obvious how users progress" to the second level; more than two levels confuses (https://www.nngroup.com/articles/progressive-disclosure/, fetched).
- In a grid: footer shows 3–5 hints; `?` shows all keys for the pane; docs hold the rest (https://dev.to/hyperb1iss/the-terminal-renaissance-designing-beautiful-tuis-in-the-age-of-ai-24do). Details (labels, events, YAML) live in a preview pane or expandable row, not in the list.
- Claude Code's fullscreen mode collapses tool output and expands it on click; "Only messages that have more to show are clickable" (https://code.claude.com/docs/en/fullscreen).

### Direct manipulation

- Act on the thing you see: select a row, press a key or click, see it change in place. Lazygit's author: he wanted to "press 'd' on a file in a 'changed files' view and have it just go away"; and the model is "state -> action -> new state", exposing state rather than making users reconstruct it (https://jesseduffield.com/Lazygit-5-Years-On/, fetched).
- Under 0.1 s the user feels they are manipulating the object directly (https://www.nngroup.com/articles/response-times-3-important-limits/). Local UI changes (selection, expand, filter) must hit that; cluster calls cannot, so show the pending state on the row itself.

### Recognition over recall

- **Command palette.** Textual's palette: Ctrl+P, fuzzy match with matched letters highlighted, each result has help text, and "discover" entries show before typing (https://textual.textualize.io/guide/command_palette/, fetched). Posting uses Ctrl+P for its palette too (https://posting.sh/, fetched).
- **Visible keys.** A footer that lists the keys valid now. Lazygit renders "the options available for the current context at the bottom of the screen", and highlights a key in a different colour when a mode makes it likely needed (https://sources.debian.org/src/lazygit/0.50.0%2Bds1-1/pkg/gui/options_map.go, via search summary). Zellij's status bar shows the current mode and the keys available in it, and the hints can be clicked (https://zellij.dev/documentation/status-bar-alias, via search summary).
- **Which-key.** After a prefix key, pop up the keys that can follow. Emacs which-key and which-key.nvim (with a "helix" layout preset and a configurable delay) are the reference (https://github.com/folke/which-key.nvim, search summary). Unconfirmed: Helix's own docs describe space mode and goto mode but not the popup itself (https://docs.helix-editor.com/keymap.html, fetched).
- **Jump labels.** Posting's jump mode (Ctrl+O): "Every pane, tab and request gets a label. Type it to go straight there" (https://posting.sh/).

### Feedback and system status

- **Spinner, skeleton or progress.** Under 1 s show nothing; 2–10 s a spinner for one module or a skeleton for a whole view; over 10 s a progress bar with an estimate (https://www.nngroup.com/articles/skeleton-screens/, fetched). Skeletons must show real structure, not just frame (same source). In a grid: draw the panel with its column headers and dim placeholder bars (`░░░░`) in base02 while the first fetch runs.
- **Optimistic UI.** Show the intended state on the row at once, marked pending, and roll back with a message if the call fails. No design source fetched for this; standard practice, unconfirmed.
- **Staleness.** Live data needs an age. Technique: "updated 4s ago" in base01 per panel; switch to yellow + word "stale" past a threshold; show "paused" when the user has scrolled away from live. Claude Code pauses auto-follow when the user scrolls up and shows "Jump to bottom" with a count of new messages (https://code.claude.com/docs/en/fullscreen). Toolong live-tails files (https://github.com/Textualize/toolong, fetched).
- **Honest UI.** Keys, status bar and help must reflect what is actually possible now: "The UI earns trust by always being accurate about what's possible" (https://dev.to/hyperb1iss/the-terminal-renaissance-designing-beautiful-tuis-in-the-age-of-ai-24do).
- **Background tasks.** Yazi: all I/O async, a task manager with real-time progress, cancellation and priorities (https://yazi-rs.github.io/, fetched). gitui: "Async git API for fluid control" (https://github.com/gitui-org/gitui, fetched).
- **Outside the window.** iTerm2 supports OSC 9 notifications and an OSC 9;4 progress indicator, and OSC 6 tab colour (https://iterm2.com/documentation-escape-codes.html). A long action can report progress in the tab; a protected environment can tint the tab.

### Motion and animation

- Apple HIG: purposeful, brief, never required to understand state, respect Reduce Motion (https://developer.apple.com/design/human-interface-guidelines/motion, summary only, unconfirmed wording).
- Material motion tokens (short durations for small changes, longer for large) could not be read (https://m3.material.io/styles/motion/easing-and-duration/tokens-specs, unconfirmed). Rule of thumb, unconfirmed: under 200 ms for anything in a terminal.
- "Jank" is "anything happening in the UI which is unpleasant to the eye"; Toad avoids flicker by updating regions "as small as a single character" (https://willmcgugan.github.io/announcing-toad, fetched). Claude Code's fullscreen renderer sends only changed cells and uses synchronised output where the terminal reports it (https://code.claude.com/docs/en/fullscreen).
- In a grid, motion means: spinner glyphs, a brief highlight flash on a row whose value changed, smooth scroll. No sliding panels. Provide a setting to turn animation off; no animations when output is not a TTY (https://clig.dev/).

### Empty, error and loading states

- Empty: say why and what to do ("No pods match `checkout` — Esc clears the filter").
- Error: inline in the panel that failed, with the rest of the screen still usable; group similar errors under one header (https://clig.dev/).
- Loading: skeleton for first load, spinner in the panel title for refresh (https://www.nngroup.com/articles/skeleton-screens/).

### Undo and safe confirmation

- Confirm only serious, irreversible actions; name the object and effect; label the buttons with outcomes ("Delete pod", "Keep"), not Yes/No; prefer undo; for the most dangerous, require typing a word; never default to the destructive choice (https://www.nngroup.com/articles/confirmation-dialog/, fetched).
- Clig.dev: for severe actions, require typing a non-trivial value such as the name of the thing; offer `--confirm=name` for scripts; offer a dry run (https://clig.dev/).
- k9s: `ctrl-d` delete needs TAB and ENTER; `ctrl-k` kills with no dialog; `--readonly` disables all modification commands (https://github.com/derailed/k9s, fetched). The no-dialog kill is the anti-pattern to avoid on protected environments.
- Lazygit: `z` undo, `Z` redo, via the reflog, with known limits (https://github.com/jesseduffield/lazygit, fetched). In Kubernetes, few actions are truly undoable; where they are (scale, cordon), offer "undo" in the result toast.

### Consistency and standards (macOS, Cmd in a terminal)

- Apple HIG: keep standard shortcuts (Cmd+F find, Cmd+W close, Cmd+, settings, Cmd+Z undo, Esc cancel) and display modifiers in the order ⌃⌥⇧⌘ (https://developer.apple.com/design/human-interface-guidelines/keyboards, page body not retrieved, unconfirmed).
- In a terminal, iTerm2 keeps most Cmd keys for itself. Cmd+C reaches the app only with the kitty keyboard protocol, which iTerm2 supports; iTerm2 handles Cmd+K itself (https://code.claude.com/docs/en/fullscreen). Cmd-click opens OSC 8 links. So: do not rely on Cmd shortcuts; offer them where they arrive, and always have a Ctrl or plain-key equivalent.
- Alternate screen loses native Cmd+F and scrollback. Claude Code's answer: an in-app `/` search and a key that writes the content to native scrollback or opens it in `$EDITOR` (https://code.claude.com/docs/en/fullscreen).
- Zellij 0.41 addressed keys colliding with the apps inside it (https://zellij.dev/news/colliding-keybinds-plugin-manager/, title only, details unconfirmed). Lesson: a host UI must not swallow keys its children need.

### Density vs calm

- Tufte: maximise data-ink, erase non-data ink; sparklines are "data-intense, design-simple, word-sized graphics" that sit inside tables and text (https://www.edwardtufte.com/notebook/sparkline-theory-and-practice-edward-tufte/, via search summary). In a grid: braille or block sparklines (`▁▂▃▅▇`) inline in a row, no axes.
- btop offers braille, block and tty graph symbols, per box, with fallbacks (https://github.com/aristocratos/btop). Pick block for font safety, braille for resolution.
- Calm comes from stable layout: "Panels shouldn't move without explicit user action" so users navigate by location memory (https://dev.to/hyperb1iss/the-terminal-renaissance-designing-beautiful-tuis-in-the-age-of-ai-24do).
- Dense where scanning (tables), calm where reading (details, help). Lazygit's author: space limits lead to "compact designs with little in the way of superfluous clutter" (https://jesseduffield.com/Lazygit-5-Years-On/).

### Keyboard and mouse parity

- Every mouse action has a key; every key action shown in the footer is clickable. Claude Code's fullscreen mode shows the full mouse set: click to select, wheel scroll, scrollbars with arrows, click to expand, double/triple click to select word/line, Cmd-click links (https://code.claude.com/docs/en/fullscreen).
- Mouse capture breaks native selection. Provide in-app selection that copies on release (pbcopy locally, OSC 52 remotely), tell the user the Option-drag bypass in iTerm2, and a setting to disable capture. iTerm2 needs "Enable mouse reporting" on per profile, and OSC 52 clipboard access turned on (https://code.claude.com/docs/en/fullscreen).

## B. Exemplars

- **lazygit.** Fixed panels, context-sensitive key bar at the bottom, highlighted keys when a mode makes them likely, command log shown by default ("one of the things people like best"), `z` undo (https://jesseduffield.com/Lazygit-5-Years-On/; https://github.com/jesseduffield/lazygit; https://sources.debian.org/src/lazygit/0.50.0%2Bds1-1/pkg/gui/options_map.go). Why it works: it shows the commands it runs, which teaches the underlying tool and builds trust. Transferable: a bcome command log pane showing the kubectl argv it ran.
- **btop.** Highlighted key letters in labels that are also clickable; game-like menus; theme files; graph symbol choice with tty fallback; 9 layout presets (https://github.com/aristocratos/btop). Why it works: one signifier serves keyboard and mouse. Transferable: highlighted-letter labels; layout presets.
- **k9s.** `:` resource command mode, `/` filter (fuzzy and inverted), `?` help, crumbs with `esc` back, skins, `--readonly`, delete needs TAB+ENTER (https://github.com/derailed/k9s). Why it works: a small vocabulary reaches everything. Not to clone; note the no-confirm kill key and the dense header as things not to copy.
- **gitui.** "Context based help (no need to memorize tons of hot-keys)", async, remappable keys (https://github.com/gitui-org/gitui). Transferable: help changes with focus.
- **yazi.** Async I/O with a visible, cancellable task manager; pre-cached previews (https://yazi-rs.github.io/). Miller-column layout is from prior knowledge (unconfirmed on the page fetched). Transferable: a task list for long cluster actions; prefetch the selected item's details.
- **Helix / which-key.** Prefix-key modes (space, goto) grouping related actions (https://docs.helix-editor.com/keymap.html); which-key popups with a short delay so experts never see them (https://github.com/folke/which-key.nvim, search summary). Transferable: a which-key popup after a prefix, shown only after a pause.
- **Charm (Lip Gloss, gum, Bubble Tea).** CSS-like immutable styles with padding/margin, adaptive light/dark colours, automatic colour downsampling, tables/lists/trees from the same styles (https://github.com/charmbracelet/lipgloss). gum's components are a vocabulary of single-purpose interactions: choose, filter, confirm, spin (hides output unless asked), input with placeholders, pager (https://github.com/charmbracelet/gum, fetched). Why it works: generous padding, few colours, rounded borders used sparingly; one interaction per screen. Aesthetic description is unconfirmed (from prior knowledge).
- **Posting (Textual).** Ctrl+P palette, Ctrl+O jump labels, persistent footer of the main keys, number keys for panes, switchable themes (https://posting.sh/). Transferable: jump labels for mouse-free direct access to any pane.
- **Harlequin (Textual).** Catalog / editor / results layout (https://harlequin.sh/ returned 429; details unconfirmed). Transferable, unconfirmed: a three-region layout with a tree on the left and results below.
- **Toolong (Textual).** Live tail, merges multiple logs by timestamp, pretty-prints JSONL, opens huge files fast, F1 help (https://github.com/Textualize/toolong). Transferable: merged multi-pod log view interleaved by time.
- **Textual in general.** Goal of bringing web and desktop design to the terminal, a "minimal web interface that focuses on typography" (Will McGugan interview, via search summary: https://talkpython.fm/episodes/transcript/380/7-lessons-from-building-a-modern-tui-framework, unconfirmed wording). Command palette guide as above.
- **Claude Code fullscreen mode.** Alternate screen with only visible content rendered; fixed input at bottom; hover highlight; click to expand; scrollbar with arrows; auto-follow paused on scroll with a "Jump to bottom · 3 new messages" button; dim sticky header for the prompt scrolled out of view; hints adapt to what the keyboard can actually send on macOS; mouse capture can be turned off; toast says which clipboard path was used (https://code.claude.com/docs/en/fullscreen). Why it works: every compromise of the alternate screen gets an explicit escape hatch.
- **Warp blocks.** Each command and its output is one unit: copy command or output, jump to its start, re-run, share, search, filter (https://docs.warp.dev/terminal/blocks, fetched). Transferable: each action bcome runs becomes a block in a history pane.
- **Zellij.** Status bar shows the current mode and its keys, clickable (https://zellij.dev/documentation/status-bar-alias, search summary); later work on keys that collide with inner apps (https://zellij.dev/news/colliding-keybinds-plugin-manager/, title only). Transferable: mode name always visible, so there are no hidden modes.
- **atuin.** Ctrl-R inside the search cycles filter scope (global, host, session, directory, workspace); Ctrl-S cycles match mode; an inspector tab; Alt+1..9 picks by number (https://docs.atuin.sh/main/guide/advanced-usage/, search summary). Transferable: one key cycles the scope (namespace → cluster → environment) of a search.
- **fzf.** Incremental fuzzy filter; preview pane with configurable position and `:hidden`; sticky header/footer; `--info` match count; `--ghost` hint text; `--highlight-line`; `--gap`; style presets default/minimal/full; ASCII fallback with `--no-unicode` (https://junegunn.github.io/fzf/reference/, fetched). Transferable: list + preview as the default layout; ghost text in empty inputs; match count always shown.
- **mddog.** No tool by that name found (search returned only other terminal Markdown renderers such as mdcat). Unconfirmed; may be a misspelling.
- **Glow, soft-serve.** Not researched on this date beyond the Charm libraries above.

### Essays and talks, 2024–2026

- "The Terminal Renaissance", April 2026: seven layout archetypes; pick one first; fixed panels; semantic colour slots; tiered colour; 3–5 footer hints + `?` overlay; async everything (https://dev.to/hyperb1iss/the-terminal-renaissance-designing-beautiful-tuis-in-the-age-of-ai-24do).
- Will McGugan, "Announcing Toad", July 2025: jank, flicker, partial updates, selection that works when content is cropped (https://willmcgugan.github.io/announcing-toad).
- "Stop Making TUIs", August 2026: argues against TUIs on accessibility (screen readers read redraws line by line), scrolling, selection with in-band borders, and poor composition; concedes TUIs are fast, dense, keyboard-driven, and work over SSH (https://sockpuppet.org/blog/2026/08/20/stop-making-tuis/, fetched). Useful as a checklist of failure modes to design against.
- Clig.dev: line-oriented CLI guidelines; explicitly does not cover full-screen programs, but its colour, progress, confirmation and error rules carry over (https://clig.dev/).
- A draft "VT-HIG" accessibility cheat sheet recommends a plain/CLI view of the same data (https://gist.github.com/subtleGradient/fd3d1ef74053d9ed3481b84a2c198751, search summary, unconfirmed).

### Anti-patterns

- **Box-drawing overload.** Costs cells, pollutes copy-paste (https://willmcgugan.github.io/announcing-toad; https://sockpuppet.org/blog/2026/08/20/stop-making-tuis/).
- **Rainbow colour / colour as decoration.** Breaks without colour; dilutes semantic colour (https://clig.dev/; https://dev.to/hyperb1iss/the-terminal-renaissance-designing-beautiful-tuis-in-the-age-of-ai-24do).
- **Hidden modes.** A mode the user cannot see changes what keys do. Zellij shows the mode name always (https://zellij.dev/documentation/status-bar-alias).
- **Unlabelled keys / wall of shortcuts.** Either nothing shown or everything shown (https://dev.to/hyperb1iss/the-terminal-renaissance-designing-beautiful-tuis-in-the-age-of-ai-24do).
- **Reshuffling layout** on data change (same source).
- **Flicker and full redraws** (https://willmcgugan.github.io/announcing-toad; https://code.claude.com/docs/en/fullscreen).
- **Destructive keys without confirmation** (k9s `ctrl-k`, https://github.com/derailed/k9s) and **routine confirmations** that train users to click through (https://www.nngroup.com/articles/confirmation-dialog/).
- **Hanging UI** during network waits (https://clig.dev/).

## What this means for bcome

1. **Three fixed regions, never reshuffled.** Top: breadcrumb (environment › cluster › namespace › app) plus a protected badge. Middle: list on the left, preview/details on the right. Bottom: context key bar. Panels move only when the user moves them.
2. **Context key bar, 3–5 hints, every hint clickable.** It lists only keys valid for the focused pane, with the key letter highlighted inside the label (btop/lazygit). `?` opens the full list for that pane. Plugin commands registered for the current selector appear here and in `?` automatically, so teams extend it without code in bcome.
3. **One palette for everything.** Ctrl+P (and `:`) opens a fuzzy palette over built-in commands, plugin commands and views, with matched letters highlighted and the `help` one-liner as the description. Reuse the existing help text; no second source of truth.
4. **Which-key after a pause.** Prefix keys (for example `g` for go-to, `v` for views) show a popup of what can follow after ~400 ms (value unconfirmed; tune by hand), so experts never see it.
5. **Esc always backs out one level; nothing else.** Ctrl-C cancels the running call within a second and the UI stays responsive. All cluster calls are async.
6. **Solarized as three surfaces.** base03 page, base02 raised (selection, overlays, focused-pane band), base01 secondary text and rules, base0 body, base1 emphasis. Never body text in base01/base00. Accents only for semantic tokens defined once in `theme.py`.
7. **Colour never alone.** Every status is glyph + word + colour. The protected environment shows the word "protected" in the breadcrumb, a red/orange band, and (where iTerm2 allows) a tinted tab via OSC 6.
8. **Whitespace before borders.** Group with blank rows and background tone; at most one rule line for the main split; no boxes around list rows; nothing in a data line that a user would not want in a copy.
9. **Every live panel shows its age.** "updated 4s ago" in base01; yellow "stale" past a threshold; "paused" when the user scrolls away, with a "↓ N new" jump control (Claude Code pattern). First load draws a skeleton with real column headers; refresh shows a spinner in the panel title only.
10. **Direct manipulation on rows.** Select a row, act with a key or click; the row shows a pending state at once and its result in place. Results that can be reversed (scale, cordon) offer undo in the result toast.
11. **Confirmation scaled to risk.** No prompt for reads. Labelled two-choice prompt (no destructive default) for changes on unprotected environments. Typed confirmation of the target's name on protected environments, with the exact effect and the kubectl argv shown. No destructive key ever skips this.
12. **A visible command log.** A toggleable pane listing each action as a block: the argv run, duration, exit status, output. Copy, re-run and search per block (lazygit + Warp).
13. **Mouse parity with an escape hatch.** Row click selects, double-click opens, wheel scrolls, scrollbars and "↑ N more" rows are clickable, hover highlights rows. In-app selection copies on release (pbcopy / OSC 52) with a toast; a setting turns mouse capture off; the footer tells iTerm2 users Option-drag gives native selection.
14. **Respect the terminal and the platform.** No Cmd-only shortcuts; Ctrl or plain-key equivalents always; Cmd-click on OSC 8 links to consoles and docs; an in-app `/` search plus a key that dumps the current view to scrollback or `$EDITOR`; honour `NO_COLOR`; flicker-free diff rendering with synchronised output; a reduced-motion setting that turns off flashes and smooth scroll.
15. **Extensible by the same paths as the shell.** Views, plugin commands and settings in `bcome-eks.yml` drive the panes, palette, key bar and thresholds (staleness, refresh interval, pop-up delay); the full-screen interface adds no project-specific behaviour.
