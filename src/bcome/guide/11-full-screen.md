# Full-screen view

`ui` opens a full-screen view of where you are, made for iTerm2 on a Mac. It is an early version: one place at a time, the way the shell works, with more to come (panes for kubectl and Helm, a running list of tunnels, an AI chat beside you).

```text
dev store ❯ ui                 # here
dev store ❯ ui prod/store      # somewhere else
bcome dev ui                   # straight from your own shell
```

## What it shows

- **At the top:** the path you are at. A protected environment is a red band that says so.
- **The place:** what it is, and a few facts: an environment's account, region and cluster; an object's kind, status, age and image.
- **Below:** what is under it, with each thing's health as a glyph, a word and a colour (✓ fine, ! degraded, ✗ broken). Things you can go into end in `›`.
- **The command bar:** the commands that apply here, as `help` lists them.

What is below is loaded in the background, so the screen never waits; a place that can't be read says why.

## Keys

| Key | Does |
|---|---|
| `↑` `↓`, mouse | move the highlight (it never changes where you are) |
| `enter`, or click a row twice | go into it |
| `esc` | go up; the highlight lands on where you came from |
| `-` | go back to the previous place |
| `t` | switch between light and dark |
| `q` | back to the shell, at the place you reached |

## Installing and colours

`ui` needs the `ui` extra: `pipx inject bcome-eks "textual==8.2.8"`. Without it, `ui` says so.

Colours are bcome's Solarized palette. `ui` starts light or dark from your terminal's background (iTerm2 tells it, through `COLORFGBG`); `t` switches if it guessed wrong.
