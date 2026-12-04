# A full-screen interface for bcome

bcome can have a full-screen, mouse-driven, live interface for iTerm2 that applies GUI interaction and visual design to the terminal, opened from the shell and handing back to it, built on Textual in an optional extra (`bcome-eks[ui]`).

**What it is for.** The line shell is good at "run this command here". It is weak at looking around: seeing several things at once, noticing what changed, following a relation and coming back. The full-screen interface is for that, and keeps the shell for everything else.

**What it would be like:**
- **A fixed layout:** a breadcrumb at the top, a list and the selected item's details in the middle, a key bar at the bottom.
- **Everything reachable both ways:** by keyboard and by mouse, and from one command palette (`Ctrl-P`) over the same commands, plugins and views the shell has.
- **Live, and honest about it:** lists refresh on their own, say how old they are, and stop moving when you scroll away.
- **Calm to look at:** Solarized surfaces (D37) instead of boxes, colour only where it means something, and never colour alone.

**Why it isn't one more Kubernetes browser.** General tools already browse kinds and objects. bcome's interface would show the team's own vocabulary: environments as `networks.yml` names them, apps, views, plugin commands, protected environments, and the same path for everything.

**The main costs:**
- A new dependency, kept out of the core install.
- A framework with one maintainer.
- A data layer bcome doesn't have yet, which the MCP plan (D36) also needs.

**Limits of this report:**
- bcome was read at `5e25f7a` plus the base tones (D37), without contacting a cluster.
- The iTerm2, framework and design facts come from web research on 3 December 2026, with sources in `research_notes/bcome full-screen interface/`:
  - [iterm2_capabilities.md](../research_notes/bcome%20full-screen%20interface/iterm2_capabilities.md)
  - [python_tui_frameworks.md](../research_notes/bcome%20full-screen%20interface/python_tui_frameworks.md)
  - [ux_principles_and_exemplars.md](../research_notes/bcome%20full-screen%20interface/ux_principles_and_exemplars.md)
  - [mddog.md](../research_notes/bcome%20full-screen%20interface/mddog.md)
  - [acp_chat.md](../research_notes/bcome%20full-screen%20interface/acp_chat.md)
- Two mock-ups were built in Textual over invented data (untracked, in `experiments/`). The user ran the first in iTerm2; the rest has run headless only.

## Revised after the mock-ups (4 December)

The user tried the first mock-up. It worked, but its layout got in the way of navigation: it showed a list and the highlighted row's details at once, acted on the highlighted row, and jumped sideways through related items, so "where am I" was unclear. The design below replaces the layout in "What it looked like at first", and adds what came up while building the second mock-up. Decisions D39 to D42.

### The node page (D39)

```text
 / demo-dev › shop › checkout                                   ⇄ 2   ● live · 3s
 ┌──────────────────────────────────────────────────────────────────────────────┐
 │ checkout   app   ✓ healthy                                                    │
 │ images  checkout:1.43     pods  3            ✓ nothing wrong below            │
 └──────────────────────────────────────────────────────────────────────────────┘
  BELOW · 4 RESOURCES
 ▌deploy/checkout ›    ✓ 3/3 ready     checkout:1.43
  svc/checkout ›       · ClusterIP     8080/TCP
  ing/checkout ›       · alb           checkout.demo-dev.example.test
  hpa/checkout ›       ✓ 3 replicas    cpu 41% / 70%

  AT CHECKOUT   l logs   e events   f tunnel   k kubectl   h helm
  enter go in   esc up   : command   ^p go to   ^a ask   ? keys   q quit
```

- **You are at one node,** as in the shell: its status and facts at the top, what's below it in the middle, the commands that apply here in the bar. Commands act on where you are.
- **The highlight only highlights.** `enter` goes in; `esc` closes a pane or goes up, landing on where you came from; `-` is `cd -`. `Ctrl-P` and `:go` are the only jumps, and say so.

### Panes beside BELOW (D39)

A pane takes the main area; BELOW narrows to a column of names and status, so you can keep descending while the pane's scope follows you.

- **kubectl and Helm** (`k`, `h`): a scope line (context, namespace, whether changes ask first) that flashes when the scope moves; each command a block with fold, copy and run again; completion, history, pipes and `\` for bcome commands; typed confirmation on protected environments; names in output link to nodes; one session per cluster.
- **Plugins** declare their surface: output in the command log (default), `ui="panel"` for a full-height pane fed by `ctx.table`/`ctx.show`, or `ui="terminal"` for an interactive program.
- **The running list** (D40) uses the same slot.

### Tunnels and the running list (D40)

`tunnel` runs in the background and is held by bcome, several at once with one local port each, kept alive across rollouts. A `⇄ N` indicator opens the running list: each tunnel with its address, target, status and age, and open, copy, go to, restart and stop; log follows and plugin processes appear there too. The shell gets `tunnels`, `tunnel stop` and `tunnel restart`.

### Interactive programs in a split (D41)

`exec -it`, `kubectl edit` and a plugin's `psql` open in a new iTerm2 split beside `ui`, so you can keep debugging while a CLI runs. How a terminal is opened is a setting; without one, bcome steps aside and comes back.

### An inline AI chat (D42)

A side panel on the right, open while you navigate, talking to an agent over ACP. Every prompt carries where you are; paths in answers are "go to" links. The agent's view of the estate is `bcome mcp` (D36), so its limits are bcome's: read-only, listed environments, sensitive data off. The agent's own file and terminal tools are declined or restricted. Sources: [acp_chat.md](../research_notes/bcome%20full-screen%20interface/acp_chat.md).

### What changes in the order of work

The MCP data layer is still step 1. `bcome mcp` (MCP plan step 4) now comes before the chat, which needs it. Tunnels held by bcome (D40) are useful in the shell on their own and can come early.

## The brief

From the user, 3 December 2026:
- **Terminal:** iTerm2 on macOS.
- **Priorities:** interaction first, then look and liveness.
- **Aim:** aesthetically beautiful while remaining usable, applying non-console UX heuristics and UI design principles to the console.
- **Scope:** bcome runs locally and calls only `kubectl` and `aws`; there is no SSH to design for.

## What it looked like at first (replaced by D39)

One screen, three regions that never move. An example in a namespace, with neutral names:

```text
 demo-dev › shop › app › checkout                         ● 3 apps · updated 4s ago
 ────────────────────────────────────────────────────────────────────────────────────
  APPS                          │  checkout
  ▸ checkout    ✓ healthy       │  deploy/checkout   ✓ 3/3 ready   image checkout:1.42
    payments    ! 1 restarting  │  svc/checkout      ClusterIP 8080
    search      ✓ healthy       │  ing/checkout      shop.example.test /checkout
                                │
                                │  PODS
                                │  checkout-7d9f…-abc12  ✓ Running   0 restarts  2h
                                │  checkout-7d9f…-def34  ✓ Running   0 restarts  2h
                                │  checkout-7d9f…-ghi56  ✓ Running   1 restart   2h
 ────────────────────────────────────────────────────────────────────────────────────
  enter open   l logs   d describe   f jump   / filter   ^P commands   ? keys   esc back
```

- **The top row** is the breadcrumb (each part clickable), what is in view, and how old the data is. A protected environment shows the word "protected" here on a red band.
- **The left pane** is the current level of the tree, which is the same tree the shell walks: environments, namespaces, apps, kinds, a view's items. Each row has a status glyph, a word and a colour.
- **The right pane** shows the selected item: its key facts, then what is related to it (`relations.py`), as rows you can open.
- **The key bar** shows the 3–5 keys that matter in the focused pane. Each hint is also a button.

The drawing above uses a rule line for the main split only. In the real thing, surfaces do the grouping: `base03` for the page, `base02` for the focused pane and overlays.

## Interaction

Written before the mock-ups. Jump labels, acting on the highlighted row and the list-and-details layout are replaced by the node page (D39); the rest still holds.

This is the user's first priority, and where most of the design work is.

### Finding things

- **A command palette (`Ctrl-P`, also `:`)** with fuzzy search over places, built-in commands, plugin commands and views. Each entry has its `help` one-liner as its description, so there is one source of truth. It is a Textual `Provider` over bcome's own command table and `search.py`, so plugins show up with no new API.
- **A filter (`/`)** narrows the focused list as you type.
- **Which-key hints:** prefix keys (`g` go to, `v` views) show what can follow after a short pause. Experts never see it.
- **Visible keys:** `?` lists every key for the focused pane, generated from the key table, as mddog does. The key bar shows the few that matter.

### Moving around

- **Open and back:** `Enter` or a double-click opens a row; `Esc` goes back one level and does nothing else.
- **History:** `Ctrl-O` and `Ctrl-I` walk back and forward through the places visited, like mddog's back history and a browser's.
- **Jump labels (`f`):** every related object in the details pane gets a one- or two-letter label, and typing it opens that object. This turns `relations.py` (owner, selected pods, backends, autoscaler) into one-keystroke navigation. It comes from mddog's and Vimium's link labels.
- **The breadcrumb** is clickable at every level.

### Acting

- **Actions on the selected row:** a key or a click. Each action runs through `Session.run_argv`, so `writes`, `applies`, protected confirmation and the error boundary are exactly the shell's.
- **Confirmation scaled to risk:**
  - no prompt for reads;
  - a labelled two-button prompt, with no destructive default, for changes on unprotected environments;
  - typed confirmation of the name on protected environments, with the exact `kubectl` argv shown.

  No key skips it.
- **Feedback in place:** the row shows a pending state at once and its result when the action ends. Errors appear as `✗ message → hint` in a toast, never a traceback (D8).
- **Handing over the terminal:** `exec`, `shell`, `edit` and `k` with no arguments suspend the full-screen view (`App.suspend()`), run in the plain terminal, and come back to where you were.

### A visible log of what ran

A pane, toggled with one key, lists each action as a block: the argv bcome ran, the time it took, its exit status and its output. Each block can be copied or run again. lazygit's command log and Warp's blocks are the models. It also answers "what did that button actually do?", which matters most for changes.

### A command line

Decided in D38: the interface is complete on its own, without dropping back to the shell.

- **Opening it:** `:` opens a line at the bottom, at the place shown, with the shell's completion of commands, paths and options.
- **Running:** the line goes through `Session.run_line`, so any bcome command runs, plugin commands included, with the same parsing, confirmation and errors as the shell.
- **Output:** each command becomes a block in the command log pane, which opens if it is closed. A command that changes the place (`cd`, `go`) moves the view instead.
- **Commands that need the terminal** (`exec`, `shell`, `edit`, `k` and `helm` with no arguments) suspend the full-screen view and return to it.
- **History:** the line keeps its own history file, as the tool shells do.

### Mouse, with keyboard parity

- **Mouse:** click selects, double-click opens, the wheel scrolls, hover highlights rows, and the pointer becomes a hand over clickable things (iTerm2 3.7 or later).
- **Keyboard parity:** everything the mouse does has a key, and every key hint is clickable.
- **Selecting text:** in-app selection copies on release with `pbcopy` and says so. A setting turns mouse capture off. The key bar reminds iTerm2 users that Option-drag gives the terminal's own selection.
- **Shortcuts:** no Cmd-only shortcuts, since the terminal keeps those, and nothing that depends on the Option key, which each user configures differently.

## Look

- **Surfaces, not boxes:**
  - `base03` is the page, `base02` is raised (the focused pane, the selection, overlays);
  - `base0` is body text and `base1` emphasis;
  - `base01` is for secondary text and rules only, since it is too low in contrast for body text.

  Group with blank rows and tone, and keep one rule line at most.
- **Light and dark:** iTerm2 3.6.6 and later reports its theme and tells the program when it changes. The interface swaps to the light roles (`base3`, `base2`, `base00`, `base01`) when it does.
- **Colour means something or isn't used:** accents are kept for status (green, yellow, red), the protected environment (red), focus (blue) and matches (yellow). Every status is a glyph, a word and a colour, so it reads without colour too, and `NO_COLOR` is honoured.
- **Typography in one font:** hierarchy comes from weight, dim, case and alignment. Identifiers never wrap, as in today's tables. There are no emoji in aligned columns, because iTerm2 draws some at the wrong width in the full-screen buffer. Glyphs are chosen to work without Nerd Fonts.
- **Motion only with a purpose:**
  - a short slide when a pane opens;
  - a flash on a row whose status just changed;
  - no animation while you are reading.

  Frames are small and sent as synchronised updates (no flicker), since iTerm2 may be running at 30 fps on battery. A reduced-motion setting turns motion off.
- **Graphics:** text cells first, pixels later. Live charts (restarts, ready replicas over time) use Textual's `Sparkline` and plotext, in text cells. iTerm2 shows static images well, but refuses Kitty graphics animation and was still fixing leaks with often-redrawn images in November 2026, so pixel graphics are a later, separate extra for things that rarely change.

## Liveness

- **What refreshes:** the namespaces in view, on an interval, through the same `NamespaceStore` that `tree` loads in parallel. The selected item's details refresh with them.
- **Showing age:**
  - every live pane says how old its data is ("updated 4s ago", in `base01`);
  - it turns yellow and says "stale" past a threshold;
  - the first load draws a placeholder layout with real column headers, and later refreshes show a small spinner in the pane title only.
- **Keeping your place:** rows are kept by identity, not position, so a replaced pod doesn't move the cursor. When you scroll away from the newest log lines, the pane pauses and offers "↓ 12 new". mddog keeps position by content across reloads in the same way.
- **Logs in a pane:** the multi-pod streams `logs` already has (`Backend.stream`), with the same per-pod colours, follow by default, and pausing when scrolled.
- **The cost:**
  - Each refresh is a `kubectl` call, and each call costs about 0.5–1 s of token fetching today. Phase 3 (an in-process client) would remove that, and comes after the interface (D38).
  - Until then, refresh intervals are seconds rather than sub-second.
  - Refreshes run in worker threads that drop stale results, so the screen never waits on the cluster.
  - Watching (`kubectl get -w`) instead of polling is worth trying later.
- **Outside the full-screen view:** iTerm2's tab progress bar and session status dot can show long work, such as a `tree /` load or a rollout, even while you are in another tab. These are gated on iTerm2's version.

## How it fits the code

### Launching it

A new built-in command, `ui` (D38), opens the full-screen view at the current place (or at a path: `bcome demo-dev/shop ui`).

- **Taking turns with the shell:** the shell (D4) stays the default. The Textual app runs after prompt_toolkit's `prompt()` returns, and exit drops back to the prompt at the place the user reached. This was checked headless in one process; it must be checked in a real iTerm2 session before building on it.
- **Without the extra:** `ui` stops with a `BcomeError` whose hint says how to install `bcome-eks[ui]`, the same pattern D36 chose for MCP.

### What it reuses

| Need | Already in bcome |
|---|---|
| Places, levels, paths | `tree.py` nodes, `resolve`, views as paths (D34) |
| What is related | `k8s/relations.py` |
| Apps | `k8s/apps.py` |
| Search | `search.py` (`go`) |
| Loading in parallel, caching | `NamespaceStore`, `tree`'s `_prefetch` |
| Running a command, with confirmation and errors | `Session.run_argv`, `confirm_write`, `Session.guarded` |
| Several log streams | `Backend.stream`, `render.stream_line` colours |
| Commands, plugins, where each applies | `CommandTable`, `Command.applies`, `Selector` |
| Colours | `PALETTE` with base tones (D37) |

### What it needs

- **Data, not drawing.** Today each command computes and draws in one go, and `Status` is a display string plus a colour. A live interface needs nodes, objects and health findings (with reasons and since-times) as data, which panes then draw. This is step 1 of the MCP plan, unchanged: one data layer serves the CLI (`-o json`), the MCP server and this interface.
- **Stalled rollouts fixed** (an open item). A live screen that shows a stuck rollout as healthy is worse than a static one.
- **Commands that return data.** Panes need a command's result, not its printout. The built-ins the interface shows directly (listings, `describe`, `env`, `events`) get data functions beside their renderers. Plugin commands keep printing, and their output is shown in a pane, captured as the MCP report describes.
- **A theme built from `PALETTE`.** A Textual `Theme` is made in `ui/theme.py` from `PALETTE`, so colours stay in one place. Textual derives lighter and darker shades of each colour, so the variables we use are overridden, and a test checks that every colour the interface resolves comes from `PALETTE`.

### Threads

- **Calls:** cluster calls run in Textual thread workers (`@work(thread=True, exclusive=True)`), with the same argv helpers.
- **Thread safety:** `NamespaceStore` is already thread-safe, because completion uses a thread.
- **Progress:** `Kubectl.busy` announces only from the main thread, so the spinner on stderr stays off and panes show their own loading state.

### Testing

- **Pilot tests:** Textual's Pilot drives keys, clicks and hover in tests, against `FakeBackend`. The tests are async, so `pytest-asyncio` joins the `dev` extra. They count towards the 85% gate.
- **Snapshot tests:** used if the plugin installs cleanly with our pins; otherwise Pilot assertions only.
- **A behaviour contract:** each key and mouse action is listed in one table that drives `?`, the key bar and a test per row, as mddog's `docs/behavior.md` does.
- **For projects:** `bcome.testing` gains a way to open the interface over a project with `FakeBackend`, so a team can check that its plugins and views look right.

## How projects extend it

Per the definition of done (D30), through the paths that already exist:

- **Views** are paths (D34), so each one is a place to browse, with its own levels. A namespace's `default_view` decides what its first screen shows.
- **Plugin commands** appear in the palette, the key bar (for the selected item, by their `Selector`) and `?`, with their `help` text. No new API.
- **Plugin checks.** When `@check` exists (the MCP plan, step 2), plugin findings show in the status column and in a "problems" pane like other findings.
- **Settings** go under a `ui:` key in `bcome-eks.yml` (D12):
  - refresh interval and staleness threshold;
  - mouse capture;
  - reduced motion;
  - the which-key delay.
- **Later, if wanted:** a plugin decides how its own command's result is laid out (a table, key/values, a chart) through `ctx.table` and `ctx.show`, which already describe structure rather than characters.

## Dependencies

D5 keeps the core at four dependencies, so the interface is an optional extra.

| Option | For | Against |
|---|---|---|
| **Textual 8.2.8, pinned, in `bcome-eks[ui]`** (decided, D38) | Has the pieces this design needs: panes, a fuzzy palette, hover with enter and leave, drag, animation, tables, trees, tabs, sparklines, charts via plotext, workers, Pilot tests. Adds five pure-Python packages on top of rich. Renders rich objects, so existing renderers carry over | One maintainer since the company closed in 2025, no release since June 2026, two major versions in early 2026. Derived colour shades must be overridden to keep the palette rule |
| prompt_toolkit full-screen | No new dependency, exact palette, the same library as the shell | Every table, tree, palette, hover state, animation and test helper written by us: a much larger build for a worse result |
| Hand-written terminal layer, as mddog does in Rust | Full control | Duplicates prompt_toolkit, at Python speed, with everything to test |
| urwid, pytermgui, newer libraries | | No hover styling, archived, or too young |

The risk in Textual is contained:
- an exact pin;
- screens written against a thin layer of our own, using few Textual APIs;
- the line shell as a complete fallback.

If Textual stalls for good, the extra can be dropped or rewritten on prompt_toolkit without touching the core.

## Safety

The interface changes how commands are reached, not what they may do:

- Every action runs through `Session.run_argv`, so `writes`, `applies`, protected confirmation (D22) and the error boundary (D8) are the shell's.
- Confirmation on protected environments is typed and shows the exact argv. No key, button or palette entry skips it.
- Cluster-derived text is rendered as `rich.text.Text` and never as markup or Textual markup. This matters more here, since Textual markup can carry actions.
- Images are optional, and never built from cluster data in a way that lets that data reach the terminal unescaped. iTerm2 3.7.9 itself fixed a flaw where crafted image replies could run commands.

## Suggested order

Each step is useful on its own. The first is shared with the MCP plan.

1. **The data layer:** nodes, objects and findings as data, with reasons and since-times; stalled rollouts fixed. (MCP plan step 1.)
2. **A spike in a real iTerm2:**
   - `ui` opens a Textual app from the shell and comes back;
   - the theme from `PALETTE`, with light and dark followed;
   - one list pane over the tree, mouse and keys.

   This settles the coexistence, palette and hover questions before more is built. A decision entry records the outcome.
3. **Browse:** the three regions, breadcrumb, details with relations, jump labels, history, palette, key bar, `?`, and the behaviour contract with its tests.
4. **Live:** interval refresh with age and staleness, keeping place, logs in a pane.
5. **Act:** actions with scaled confirmation, suspend for `exec`/`shell`/`edit`/`k`, the command log, the `:` command line.
6. **Problems:** a pane listing findings across what is in view, with `@check` when it exists (MCP plan step 2).
7. **Later:** iTerm2's tab progress and status dot, pixel charts in their own extra, watching instead of polling.

## Decided

Recorded as D38 (3 December 2026):

- **The command is `ui`.**
- **Textual, as the optional extra `bcome-eks[ui]`.** Its maintenance risk is accepted, with the line shell as the fallback.
- **Phase 3 (the in-process client) comes after the interface.** Refreshes every few seconds are enough to start.
- **The interface has its own command line** (`:`), so it is complete on its own.

## Open questions

- **Other terminals.** Designing for iTerm2 alone keeps the work smaller. The features used are common to modern terminals (kitty, Ghostty, WezTerm), but nothing else will be tested.
