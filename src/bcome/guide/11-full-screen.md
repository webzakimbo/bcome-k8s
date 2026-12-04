# Full-screen view

`bcome ui` (or `ui` in the bcome shell) opens a full-screen view of where you are, made for iTerm2 on a Mac. It is an early version: one place at a time, the way the shell works, the commands that apply there, and panes for output, logs, kubectl and Helm, with more to come (a running list of tunnels, an AI chat beside you).

```text
dev store ❯ ui                 # here
dev store ❯ ui prod/store      # somewhere else
bcome dev ui                   # straight from your own shell
```

## What it shows

- **At the top:** the path you are at; click a part of it to go there. A protected environment is a red band that says so.
- **The place:** what it is, and a few facts: an environment's account, region and cluster; an object's kind, status, age and image.
- **Below:** what is under it, with each thing's health as a glyph, a word and a colour (✓ fine, ! degraded, ✗ broken). Things you can go into end in `›`. Above the list: how many there are, how many are broken or degraded, and how long ago they were read.
- **The command bar:** the commands that apply here, as `help` lists them, less the ones the page does itself (`ls`, `cd`). Click one to run it.

What is below is loaded in the background, so the screen never waits; a place that can't be read says why. It is read again every 15 seconds (`ui: refresh` in [settings](04-settings.md)), or now with `r`, keeping your highlight. If a refresh fails (off the VPN, say), the last rows stay, marked stale with the reason. If the place itself has gone (a pod replaced), the page moves to the level above and says so.

## Keys

| Key | Does |
|---|---|
| `↑ ↓` | move the highlight; it never changes where you are (mouse: scroll) |
| `enter` | go into the highlighted row (mouse: click a row twice) |
| `esc` | go up; the highlight lands on where you came from (mouse: click a part of the path at the top) |
| `-` | go back to the previous place |
| `:` | type a command to run here, as in the shell (mouse: click a command in the bar) |
| `o` | show or hide the output pane |
| `k` | open the kubectl pane, or go to its prompt (`\q` there closes it) |
| `ctrl+c` | stop the command running into the output pane (what it streams) |
| `p` | pause or resume the logs pane; what arrives meanwhile is counted, then shown |
| `x` | close a plugin's panel (ending its command), or else stop following and close the logs pane |
| `r` | read what is below again now (it also refreshes on its own: `ui: refresh` in settings) |
| `t` | switch between light and dark |
| `?` | list these keys |
| `q` | back to the shell, at the place you reached |

## Running commands

Click a command in the bar, or type `:` and a command line, as you would in the shell (`→` takes the grey suggestion). It runs at the place the page shows: `:restart` restarts the deployment you are looking at, `:describe` describes it, `:cd ../svc` and `:go checkout` move the page. `logs`, `k` and `helm`, and plugin consoles open panes of their own (below).

- **Output** goes to a pane beside what is below, each command headed by `❯` and where it ran. `o` hides or shows the pane. One command runs at a time.
- **Questions** a command asks, such as typing a protected environment's name before a change, open as a dialog. `esc` answers nothing, and nothing is changed.
- **A command that needs a keyboard and screen of its own** steps aside: `shell`, `exec` and `login`, and kubectl lines that need a TTY (`exec -it`, `edit`, `attach`), get the terminal, as in the shell, and `enter` brings you back to the page afterwards. Plugin commands say so with `ui="terminal"` (see [Plugins](08-plugins.md)).
- A bar command that needs more words, such as `scale` or `find`, opens the command line with its name typed for you.
- `ctrl+c` stops a command that is streaming into the output pane.
- Tunnels opened here run in the background, as in the shell; `:tunnels` lists them.

## kubectl and Helm

`k` (the key, the bar, or `:k`) opens a kubectl pane with its own prompt; `:helm` opens one for Helm. It is the `k` shell, beside the page:

- Each line runs as kubectl in the namespace the page is at, or in the environment with no namespace; the pane's title says which, in red in a protected environment. Move the page and the pane follows; `\cd deploy` in the pane moves the page.
- Everything the `k` shell takes works: a habitual `kubectl` at the start is dropped, `| grep api` pipes through local commands, `\` runs a bcome command (`\?` lists what you can type), and changes in a protected environment ask for its name in a dialog.
- `→` takes the suggested completion (verbs, kinds, names in the namespace); `↑` `↓` go through what you typed; `esc` goes back to the list, leaving the pane open; `\q` closes it.
- `:k get pods` opens the pane and runs the line. A line that needs a TTY (`exec -it`, `edit`, `attach`) steps aside to the terminal and comes back on `enter`. `ctrl+c` stops a line that keeps going (`get pods -w`, `logs -f`).
- One command runs at a time, in this pane or the output pane.

## Plugin panels

A plugin command made as a console (a SQL client, an admin API) opens a full-height panel when it runs here: the list narrows to a column of names beside it, and the panel has its own prompt for the command's lines. Between lines you can move, run commands and follow logs; the panel stays with the place it was opened at. `\q` in its prompt ends the command; `x` closes the panel and ends it too. Plugins choose this with `ui="panel"` (see [Plugins](08-plugins.md#in-bcome-ui)).

## Logs

`logs` (from the bar, or `:logs` with any of its options, such as `:logs --tail 50` or `:logs -c sidecar`) opens a logs pane under the output and follows: the pod's last 100 lines, or the last 10 of each pod for a workload, app or namespace, then new lines as they come, each with its pod's name in its own colour.

- The logs keep following while you move around and run other commands, so you can watch a deployment's pods while you restart it. The pane's title says what it follows.
- `p` pauses: new lines are held and counted (`↓ 12 new`) so you can read; `p` again shows them and carries on.
- `x` stops following and closes the pane (when no plugin panel is open: `x` closes that first). `logs` somewhere else replaces what it followed; leaving `ui` stops it.
- `:logs --no-follow` prints the last lines into the output pane instead.

## Installing and colours

`ui` needs the `ui` extra: `pipx inject bcome-eks "textual==8.2.8"` (see [Setup](01-setup.md#optional-extras)). Without it, `ui` says so.

Colours are bcome's Solarized palette. `ui` starts light or dark from your terminal's background (iTerm2 tells it, through `COLORFGBG`); `t` switches if it guessed wrong.
