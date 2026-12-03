from __future__ import annotations

from typing import IO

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
