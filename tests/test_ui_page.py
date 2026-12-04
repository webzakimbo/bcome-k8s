from __future__ import annotations

from pathlib import Path

import pytest

from bcome.k8s.model import Health
from bcome.ui.page import commands_at, facts_of, rows_of
from bcome.ui.theme import PALETTE, terminal_background, ui_theme
from tests.fakes import cluster_backend
from tests.test_session import Harness


@pytest.fixture
def h(project_dir: Path) -> Harness:
    return Harness(project_dir, cluster_backend())


class TestTheme:
    """`ui`'s colours come only from the palette (D37), as surfaces for a dark or a light terminal."""

    @pytest.mark.parametrize("mode", ["dark", "light"])
    def test_every_colour_is_in_the_palette(self, mode: str) -> None:
        theme = ui_theme(mode)
        colours = {v for k, v in theme.items() if k != "variables" and isinstance(v, str) and v.startswith("#")}
        colours |= {v for v in theme["variables"].values() if v.startswith("#")}
        assert colours and colours <= set(PALETTE.values())

    def test_dark_and_light_swap_the_surfaces(self) -> None:
        dark, light = ui_theme("dark"), ui_theme("light")
        assert (dark["background"], light["background"]) == (PALETTE["base03"], PALETTE["base3"])
        assert dark["dark"] is True and light["dark"] is False

    @pytest.mark.parametrize("value, mode", [("15;0", "dark"), ("0;15", "light"), ("12;7", "light"),
                                             ("7;8", "dark"), ("0;default;15", "light"), ("", "dark"),
                                             ("nonsense", "dark")])
    def test_the_terminals_background(self, value: str, mode: str) -> None:
        assert terminal_background({"COLORFGBG": value}) == mode

    def test_no_hint_means_dark(self) -> None:
        assert terminal_background({}) == "dark"


class TestPage:
    """What a node page shows, without Textual: rows below, facts about the place, commands that apply."""

    def test_rows_below_a_namespace(self, h: Harness) -> None:
        rows = rows_of(h.session.resolve("/prod/shop"))
        segments = [r.segment for r in rows]
        assert segments[0] == "app" and {"deploy", "po", "svc"} <= set(segments)
        assert all(r.opens for r in rows)

    def test_rows_below_a_kind_carry_status_and_info(self, h: Harness) -> None:
        rows = {r.segment: r for r in rows_of(h.session.resolve("/prod/shop/po"))}
        assert rows["checkout-def"].status is not None
        assert rows["checkout-def"].status.health == Health.BAD and rows["checkout-def"].kind == "po"

    def test_a_container_has_nothing_below(self, h: Harness) -> None:
        assert rows_of(h.session.resolve("/prod/shop/po/checkout-abc/app")) == []

    def test_facts_of_an_environment_and_an_object(self, h: Harness) -> None:
        env = dict(facts_of(h.session.resolve("/prod")))
        assert env["account"] == "210987654321" and env["protected"] == "yes"
        deploy = dict(facts_of(h.session.resolve("/prod/shop/deploy/checkout")))
        assert deploy["status"] == "2/2" and "age" in deploy

    def test_commands_that_apply_here(self, h: Harness) -> None:
        at_deploy = commands_at(h.session.table, h.session.resolve("/prod/shop/deploy/checkout"))
        assert "restart" in at_deploy and "explain" in at_deploy and "ui" not in at_deploy
        assert "restart" not in commands_at(h.session.table, h.session.resolve("/prod"))


class TestKeys:
    """One table of keys and mouse actions (the behaviour contract) drives the key bar, `?` and the guide."""

    def test_each_key_once(self) -> None:
        from bcome.ui.page import KEYS
        bound = [k for row in KEYS for k in row.keys]
        assert len(bound) == len(set(bound)) and all(row.words for row in KEYS)

    def test_the_guide_lists_every_key(self) -> None:
        from bcome.guide import guide_text
        from bcome.ui.page import KEYS
        page = guide_text("11-full-screen.md")
        for row in KEYS:
            assert f"| `{row.label}`" in page, row.label


class TestProblems:
    def test_counted_below(self, h: Harness) -> None:
        from bcome.ui.page import problems
        assert problems(rows_of(h.session.resolve("/prod/shop/po"))) == (1, 0)
        assert problems(rows_of(h.session.resolve("/prod"))) == (0, 0)
