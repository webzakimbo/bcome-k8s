# Full-screen view

`ui` opens a full-screen view of where you are, made for iTerm2 on a Mac. It is an early version: one place at a time, the way the shell works, and the commands that apply there, with more to come (panes for kubectl and Helm, a running list of tunnels, an AI chat beside you).

```text
dev store ❯ ui                 # here
dev store ❯ ui prod/store      # somewhere else
bcome dev ui                   # straight from your own shell
```

## What it shows

- **At the top:** the path you are at. A protected environment is a red band that says so.
- **The place:** what it is, and a few facts: an environment's account, region and cluster; an object's kind, status, age and image.
- **Below:** what is under it, with each thing's health as a glyph, a word and a colour (✓ fine, ! degraded, ✗ broken). Things you can go into end in `›`.
- **The command bar:** the commands that apply here, as `help` lists them, less the ones the page does itself (`ls`, `cd`). Click one to run it.

What is below is loaded in the background, so the screen never waits; a place that can't be read says why.

## Keys

| Key | Does |
|---|---|
| `↑ ↓` | move the highlight; it never changes where you are (mouse: scroll) |
| `enter` | go into the highlighted row (mouse: click a row twice) |
| `esc` | go up; the highlight lands on where you came from |
| `-` | go back to the previous place |
| `:` | type a command to run here, as in the shell (mouse: click a command in the bar) |
| `o` | show or hide the output pane |
| `t` | switch between light and dark |
| `?` | list these keys |
| `q` | back to the shell, at the place you reached |

## Running commands

Click a command in the bar, or type `:` and a command line, as you would in the shell (`→` takes the grey suggestion). It runs at the place the page shows: `:restart` restarts the deployment you are looking at, `:logs` shows the pod's last lines, `:cd ../svc` and `:go checkout` move the page.

- **Output** goes to a pane beside what is below, each command headed by `❯` and where it ran. `o` hides or shows the pane. One command runs at a time.
- **Questions** a command asks, such as typing a protected environment's name before a change, open as a dialog. `esc` answers nothing, and nothing is changed.
- **A command that needs a keyboard and screen of its own** steps aside: `shell`, `exec`, `k` and `helm`, `logs -f` and `login` get the terminal, as in the shell, and `enter` brings you back to the page afterwards. Plugin commands say so with `ui="terminal"` (see [Plugins](08-plugins.md)).
- A bar command that needs more words, such as `scale` or `find`, opens the command line with its name typed for you.
- Tunnels opened here run in the background, as in the shell; `:tunnels` lists them.

## Installing and colours

`ui` needs the `ui` extra: `pipx inject bcome-eks "textual==8.2.8"`. Without it, `ui` says so.

Colours are bcome's Solarized palette. `ui` starts light or dark from your terminal's background (iTerm2 tells it, through `COLORFGBG`); `t` switches if it guessed wrong.
