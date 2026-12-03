from __future__ import annotations

import io

from rich.text import Text

from bcome.errors import AuthError, BcomeError
from bcome.k8s.model import Health, Status
from bcome.ui import render
from bcome.ui.theme import PALETTE, PROMPT_STYLES, make_console


def plain(renderable: object, width: int = 100) -> str:
    buf = io.StringIO()
    console = make_console(file=buf, force_terminal=False, width=width)
    console.print(renderable)
    return buf.getvalue()


def coloured(renderable: object) -> str:
    buf = io.StringIO()
    console = make_console(file=buf, force_terminal=True, width=100)
    console.print(renderable)
    return buf.getvalue()


def rgb(hex_colour: str) -> str:
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return f"38;2;{r};{g};{b}"


class TestTheme:
    def test_solarized_palette_values(self) -> None:
        assert PALETTE == {
            "cyan": "#2aa198", "green": "#859900", "blue": "#268bd2", "magenta": "#d33682",
            "yellow": "#b58900", "orange": "#cb4b16", "red": "#dc322f", "white": "#ffffff", "grey": "#808080",
            # Solarized base tones, darkest to lightest: surfaces, borders and secondary text
            "base03": "#002b36", "base02": "#073642", "base01": "#586e75", "base00": "#657b83",
            "base0": "#839496", "base1": "#93a1a1", "base2": "#eee8d5", "base3": "#fdf6e3",
        }

    def test_semantic_styles_use_the_palette(self) -> None:
        out = coloured(Text("x", style="bc.error"))
        assert rgb(PALETTE["red"]) in out

    def test_no_colour_when_not_a_terminal(self) -> None:
        assert "\x1b[" not in plain(Text("x", style="bc.error"))

    def test_no_color_env_is_respected(self, monkeypatch) -> None:  # type: ignore[no-untyped-def]
        monkeypatch.setenv("NO_COLOR", "1")
        buf = io.StringIO()
        make_console(file=buf, force_terminal=True).print(Text("x", style="bc.error"))
        assert rgb(PALETTE["red"]) not in buf.getvalue()

    def test_prompt_styles_use_the_palette(self) -> None:
        assert set(PROMPT_STYLES.values()) <= {f"{p} {v}".strip() for p in ("", "bold") for v in PALETTE.values()}


class TestStatus:
    def test_health_colours(self) -> None:
        assert rgb(PALETTE["green"]) in coloured(render.status_text(Status("Running", Health.OK)))
        assert rgb(PALETTE["yellow"]) in coloured(render.status_text(Status("Pending", Health.WARN)))
        assert rgb(PALETTE["red"]) in coloured(render.status_text(Status("CrashLoopBackOff", Health.BAD)))

    def test_text(self) -> None:
        assert plain(render.status_text(Status("Running", Health.OK))).strip() == "Running"


class TestTree:
    def test_glyphs_and_structure(self) -> None:
        tree = render.tree("namespace", "/prod/shop", [
            render.Branch(Text("deploy/web"), [render.Branch(Text("pod-a")), render.Branch(Text("pod-b"))]),
            render.Branch(Text("svc/web")),
        ])
        lines = [line.rstrip() for line in plain(tree).splitlines()]
        assert lines == [
            "    ▐▆   namespace   /prod/shop",
            "    │",
            "    ├───╸ deploy/web",
            "    │   ├───╸ pod-a",
            "    │   └───╸ pod-b",
            "    └───╸ svc/web",
        ]

    def test_empty_tree(self) -> None:
        assert "(empty)" in plain(render.tree("t", "/", []))

    def test_cluster_text_is_not_interpreted_as_markup(self) -> None:
        tree = render.tree("t", "/", [render.Branch(Text("[bold]evil[/bold]"))])
        assert "[bold]evil[/bold]" in plain(tree)


class TestTable:
    def test_columns_and_rows(self) -> None:
        table = render.table(["NAME", "STATUS"], [[Text("a"), render.status_text(Status("ok", Health.OK))]])
        out = plain(table)
        assert "NAME" in out and "STATUS" in out and "a" in out

    def test_strings_are_escaped(self) -> None:
        out = plain(render.table(["A"], [["[red]x"]]))
        assert "[red]x" in out


class TestMessages:
    def test_error_with_hint(self) -> None:
        out = plain(render.error(AuthError("token expired", hint="Run 'login'")))
        assert "✗ token expired" in out
        assert "→ Run 'login'" in out

    def test_error_without_hint(self) -> None:
        assert plain(render.error(BcomeError("bad"))).strip() == "✗ bad"

    def test_hint_on_its_own(self) -> None:
        assert plain(render.hint("try \\ls")).rstrip() == "  → try \\ls"

    def test_info_success_warning(self) -> None:
        assert "✓ done" in plain(render.success("done"))
        assert "! careful" in plain(render.warning("careful"))
        assert plain(render.info("hi")).strip() == "hi"

    def test_key_values(self) -> None:
        out = plain(render.key_values([("image", "repo/app:1"), ("restarts", Text("3"))]))
        assert "image" in out and "repo/app:1" in out and "restarts" in out

    def test_title(self) -> None:
        assert plain(render.title("pods", "/prod/shop/po")).strip() == "▐▆   pods   /prod/shop/po"


class TestNoTruncation:
    def test_identifier_columns_are_never_truncated_at_narrow_widths(self) -> None:
        table = render.table(["ENV", "CLUSTER", "NOTE"],
                             [["dev", "demo-dev-cluster", "a long description that may wrap"]])
        out = plain(table, width=50)
        assert "demo-dev-cluster" in out
        assert "…" not in out

    def test_piped_output_is_wide(self) -> None:
        buf = io.StringIO()
        assert make_console(file=buf).width >= 200


class TestBusy:
    def test_a_spinner_line_that_leaves_nothing_behind(self) -> None:
        buf = io.StringIO()
        console = make_console(file=buf, force_terminal=True, width=80)
        with render.busy(console)("prod · kubectl get namespaces"):
            pass
        assert "kubectl get namespaces" in buf.getvalue()

    def test_silent_when_not_a_terminal(self) -> None:
        buf = io.StringIO()
        console = make_console(file=buf, force_terminal=False, width=80)
        with render.busy(console)("prod · kubectl get namespaces"):
            pass
        assert buf.getvalue() == ""
