# `bcome ui` mock-up

A throwaway Textual app over an invented estate, used to try the design of `bcome ui` before building it (decisions D38–D42, `reports/bcome full-screen interface.md`). It is not part of the bcome package, is not tested by the project's suite, and never runs `kubectl` or `aws`.

The estate: `demo-dev`, `demo-staging` and `demo-prod` (protected), each with namespaces `shop`, `search` and `ops`. Staging's `checkout` has a stalled rollout, prod's `payments` has a crash-looping pod, and dev's `indexer` cronjob has failed.

## Run it

```sh
python3.12 -m venv experiments/ui_mockup/.venv
experiments/ui_mockup/.venv/bin/pip install textual==8.2.8
cd experiments/ui_mockup && .venv/bin/python bcome_ui_mockup.py [PATH]
```

Use iTerm2, at least 130×40. Colours come from `src/bcome/ui/theme.py` (imported by path). `BCOME_UI_TERMINAL=aside` makes programs step aside instead of opening an iTerm2 split; a split only prints what bcome would run and waits for Enter. The first split makes macOS ask whether your terminal may control iTerm2.

## What to try

- Move: `enter` goes in, `esc` closes a pane or goes up, `-` goes back, the breadcrumb is clickable, `Ctrl-P` goes to any place, `:` runs a command (`:help`).
- Commands here: the "AT …" bar, e.g. `l` logs, `e` events, `r` restart (types the name on demo-prod), `f` tunnel, `x` exec, `a` and `b` (mock plugins).
- `k` / `h`: the kubectl and Helm pane beside BELOW: `get pods | grep payments`, `logs -f POD`, `port-forward svc/checkout 9000:8080`, `\cd /demo-prod/shop`.
- `w` or the `⇄ N` indicator: the running list of tunnels and follows.
- `Ctrl-A`: the chat panel (canned answers; ask "why is this unhealthy?" at `/demo-staging/shop/app/checkout`).
- `t` light and dark, `p` pause refresh, `?` every key, `q` twice to quit with tunnels open.

## Headless checks

`smoke.py` (node page), `smoke_console.py` (kubectl pane) and `smoke_more.py` (tunnels, running list, rds, chat, quitting), each run with `.venv/bin/python`. To look at a screen, call `app.save_screenshot()` and render the SVG with `qlmanage -t -s 1400 -o OUT FILE.svg`; `rsvg-convert` drops spaces between styled runs.
