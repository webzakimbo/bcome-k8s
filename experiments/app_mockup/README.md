# bcome app mock-up (D61)

A throwaway Textual app showing the bcome app that replaces the shell (D61): the place on the left, one work area of tabs on the right, a grouped command menu, go to, forms and dialogs. It uses the invented estate of `../ui_mockup` (`demo-dev`, `demo-staging`, `demo-prod` (protected)), never runs `kubectl` or `aws`, and is not part of the bcome package.

Its purpose is to settle the "to decide" rows of the parity checklist in `docs/plan.md` (A0): each has a proposal here to try.

## Run it

Uses the earlier mock-up's environment (Textual 8.2.8):

```sh
python3.12 -m venv experiments/ui_mockup/.venv        # once, if it isn't there
experiments/ui_mockup/.venv/bin/pip install textual==8.2.8
cd experiments/app_mockup && ../ui_mockup/.venv/bin/python bcome_app_mockup.py [PATH]
```

Any terminal, at least 140×40. `../ui_mockup/.venv/bin/python smoke.py` walks through every proposal headlessly.

## The proposals, row by row

| A person needs to… | Proposal | Try |
|---|---|---|
| see where they are, which environment, whether it is protected | a breadcrumb on the top line (each part clickable), a red band across it in a protected environment, the place's card with its facts | start at `/demo-prod/shop` |
| move down, up, back, and to any place they can name | `enter` in, `esc` up, `-` back, click the breadcrumb; `/` "go to" for anywhere. No `cd` | `/`, type `prod pay` |
| find something by name, and choose when several match | the same "go to": every match listed with its path, kind and health; empty, it lists recent places | `/`, type `pay` |
| see what is below, as a list or a tree | the place's tabs: Below (the list) and Tree (expandable); Health lists the problems below, each one a way there | the tabs under the card |
| act on many places at once, and see what is selected | `m` marks rows; `ctrl+a` in "go to" selects every match; a magenta chip `◉ N selected ×` at the top; the menu says it acts on them; × clears | `m` twice, then `space` |
| learn the techniques | the guide in a tab of the work area (the real guide's files) | `space`, type `guide` |
| read health, explain problems, query many places | `s` status: a block whose findings are rows you can go to; `e` explain with "go there" and "logs" actions; `query` asks through a form | `s`, then `enter` on a row |
| look at an object | the object's own tabs: YAML, Describe, Events beside its overview, not commands | go to a deployment |
| reach a port | `tunnel` asks for ports in a form; the block offers "copy address"; it counts in `⇄ N running` | at a service, `space`, `tunnel` |
| change things, confirming in protected environments | from the menu (marked "changes"), a form if it needs input, then a red dialog to type the environment's name; esc changes nothing | `restart` on a prod deployment |
| take output elsewhere | each Output block has `[again] [copy] [json]` (and `a`, `c`, `j` on a focused block); copying goes to the clipboard | `s`, `tab`, `c` |
| repeat what they did | the menu's RECENT group, and `[again]` on every block; consoles keep their own `↑` history | `space` after running something |
| log in again | an expired session says so where it matters, with `[Log in]`; login runs in a terminal tab and the page reads again | go to `/demo-staging/shop` |
| leave | `q`; with things running it says what will stop (tunnels, logs, consoles) | open logs, then `q` |
| use kubectl and Helm; a team's CLIs | consoles in tabs that follow you (kubectl, Helm) or stay where opened (a plugin's `psql`); a plugin's real program in a terminal tab | `k`; at `shop`, `psql` and `psql (real)` |

Also: `space` the menu, `:` a command typed as in the CLI, `tab` between the place and the work area, `ctrl+w` closes the work area's tab (stopping what it runs), `t` light or dark, `?` every key.

## Not decided by this mock-up

How tunnels are listed and stopped beyond a block (a "Running" tab or the `⇄` count), whether the place's tabs remember the last one used per kind, and the terminal tab (shown as a placeholder: an embedded terminal is A4's work).
