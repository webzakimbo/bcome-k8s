from __future__ import annotations

import os
from typing import IO, Any, Mapping

from rich.console import Console
from rich.theme import Theme

# Solarized palette. The only place colours are defined.
PALETTE: dict[str, str] = {
    "cyan": "#2aa198",
    "green": "#859900",
    "blue": "#268bd2",
    "magenta": "#d33682",
    "yellow": "#b58900",
    "orange": "#cb4b16",
    "red": "#dc322f",
    "white": "#ffffff",
    "grey": "#808080",
    # Base tones, darkest to lightest: surfaces, borders and secondary text. On a
    # dark background base03/base02 are surfaces and base01 is dim text; on a light
    # one base3/base2 and base1 take those roles.
    "base03": "#002b36",
    "base02": "#073642",
    "base01": "#586e75",
    "base00": "#657b83",
    "base0": "#839496",
    "base1": "#93a1a1",
    "base2": "#eee8d5",
    "base3": "#fdf6e3",
}

_P = PALETTE

THEME = Theme({
    "bc.error": f"bold {_P['red']}",
    "bc.warning": f"bold {_P['orange']}",
    "bc.title": f"underline {_P['cyan']}",
    "bc.info": _P["blue"],
    "bc.instruct": _P["magenta"],
    "bc.key": _P["white"],
    "bc.value": _P["green"],
    "bc.muted": _P["grey"],
    "bc.hierarchy": f"bold {_P['green']}",
    "bc.namespace": _P["cyan"],
    "bc.success": _P["green"],
    "bc.highlight": _P["yellow"],
    "bc.header": f"bold {_P['cyan']}",
    "bc.env": f"bold {_P['cyan']}",
    "bc.protected": f"bold {_P['red']}",
    "bc.ok": _P["green"],
    "bc.warn": _P["yellow"],
    "bc.bad": f"bold {_P['red']}",
    "bc.neutral": _P["grey"],
    "bc.group": f"bold {_P['cyan']}",
    "bc.command": f"bold {_P['white']}",
    # one colour for each source when several are shown together (logs of many pods)
    "bc.stream0": _P["cyan"],
    "bc.stream1": _P["green"],
    "bc.stream2": _P["blue"],
    "bc.stream3": _P["magenta"],
    "bc.stream4": _P["yellow"],
    "bc.stream5": _P["orange"],
}, inherit=False)

STREAM_STYLES = 6

# prompt_toolkit style classes for the interactive prompt.
PROMPT_STYLES: dict[str, str] = {
    "env": f"bold {_P['cyan']}",
    "env-protected": f"bold {_P['red']}",
    "path": _P["blue"],
    "subshell": f"bold {_P['magenta']}",
    "selection": f"bold {_P['yellow']}",
    "arrow": f"bold {_P['green']}",
    "muted": _P["grey"],
    "toolbar-key": f"bold {_P['white']}",
    "toolbar": _P["grey"],
    "completion-dir": _P["blue"],
    "completion-command": _P["green"],
}


PIPED_WIDTH = 240


def make_console(file: IO[str] | None = None, force_terminal: bool | None = None, width: int | None = None) -> Console:
    def build(w: int | None) -> Console:
        return Console(
            theme=THEME,
            file=file,
            force_terminal=force_terminal,
            width=w,
            highlight=False,
            color_system="truecolor" if force_terminal else "auto",
        )
    console = build(width)
    if width is None and not console.is_terminal:
        console = build(PIPED_WIDTH)  # don't squeeze piped output into 80 columns
    return console


# ── bcome ui (D38, D53): surfaces from the base tones, for a dark or a light terminal ──

UI_ROLES: dict[str, dict[str, str]] = {
    "dark": {"page": _P["base03"], "raised": _P["base02"], "body": _P["base0"], "muted": _P["base01"],
             "emph": _P["base1"]},
    "light": {"page": _P["base3"], "raised": _P["base2"], "body": _P["base00"], "muted": _P["base1"],
              "emph": _P["base01"]},
}


def ui_theme(mode: str) -> dict[str, Any]:
    """The arguments of a Textual `Theme` for `mode`, every colour from `PALETTE`. Textual derives shades of
    the ones it is given; those its widgets use are pinned here so nothing outside the palette is drawn."""
    r = UI_ROLES[mode]
    return {
        "name": f"bcome-{mode}", "primary": _P["blue"], "secondary": _P["cyan"], "accent": _P["magenta"],
        "warning": _P["yellow"], "error": _P["red"], "success": _P["green"], "foreground": r["body"],
        "background": r["page"], "surface": r["page"], "panel": r["raised"], "boost": r["raised"],
        "dark": mode == "dark",
        "variables": {
            **r,
            "block-cursor-background": r["raised"], "block-cursor-foreground": r["emph"],
            "block-cursor-blurred-background": r["raised"], "block-cursor-blurred-foreground": r["body"],
            "block-hover-background": r["raised"], "scrollbar": r["raised"], "scrollbar-hover": r["muted"],
            "scrollbar-active": _P["blue"], "scrollbar-background": r["page"],
            "scrollbar-background-hover": r["page"], "scrollbar-background-active": r["page"],
            "scrollbar-corner-color": r["page"], "input-cursor-background": r["emph"],
            "input-cursor-foreground": r["page"], "input-selection-background": r["raised"],
            "border": _P["blue"], "border-blurred": r["raised"],
            "screen-selection-background": r["raised"], "screen-selection-foreground": r["emph"],
        },
    }


def terminal_background(env: Mapping[str, str] = os.environ) -> str:
    """"light" or "dark", from COLORFGBG ("fg;bg", which iTerm2 sets): a white or light grey background is
    light. Without it, dark; `t` switches in `ui`."""
    last = env.get("COLORFGBG", "").split(";")[-1]
    return "light" if last in ("7", "15") else "dark"

