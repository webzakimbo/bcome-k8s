from __future__ import annotations

from pathlib import Path

import pytest

from bcome.search import candidates, rank, score
from tests.fakes import cluster_backend
from tests.test_session import Harness


@pytest.fixture
def h(project_dir: Path) -> Harness:
    return Harness(project_dir, cluster_backend())


class TestScore:
    def test_ordering(self) -> None:
        exact, prefix, inner, fuzzy = (score("check", t) for t in ("check", "checkout", "shop-check", "c-h-e-c-k"))
        assert exact is not None and prefix is not None and inner is not None and fuzzy is not None
        assert exact > prefix > inner > fuzzy

    def test_no_match(self) -> None:
        assert score("zzz", "check") is None

    def test_case_insensitive(self) -> None:
        assert score("CHECK", "check") == score("check", "check")


class TestCandidates:
    def test_at_root_only_environments(self, h: Harness) -> None:
        assert [n.path for n in candidates(h.session)] == ["/dev", "/prod"]
        assert h.backend.calls == []

    def test_in_a_namespace_includes_namespaces_apps_and_resources(self, h: Harness) -> None:
        h.run("cd prod/shop")
        paths = {n.path for n in candidates(h.session)}
        assert {"/prod/kong", "/prod/shop/app/checkout", "/prod/shop/deploy/checkout",
                "/prod/shop/po/checkout-abc", "/prod/shop/ing/public"} <= paths

    def test_namespaces_visited_earlier_are_searched(self, h: Harness) -> None:
        h.run("ls prod/shop")
        h.run("cd prod/kong")
        assert "/prod/shop/deploy/checkout" in {n.path for n in candidates(h.session)}

    def test_leaves_are_skipped(self, h: Harness) -> None:
        h.run("cd prod/shop")
        h.run("ls secret")
        assert not any(n.is_leaf for n in candidates(h.session))


class TestRank:
    def test_apps_win_ties(self, h: Harness) -> None:
        h.run("cd prod/shop")
        ranked = rank("checkout", candidates(h.session))
        assert ranked[0].path == "/prod/shop/app/checkout"

    def test_slash_terms_match_paths(self, h: Harness) -> None:
        h.run("cd prod/shop")
        assert rank("svc/check", candidates(h.session))[0].path == "/prod/shop/svc/checkout"


class TestGoCommand:
    def test_goes_to_the_best_match(self, h: Harness) -> None:
        h.run("cd prod/shop")
        h.run("go checkout")
        assert h.cwd == "/prod/shop/app/checkout"

    def test_goes_to_an_environment(self, h: Harness) -> None:
        h.run("go pro")
        assert h.cwd == "/prod"

    def test_ambiguous_asks_which(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["2"])
        h.run("cd prod/shop")
        out = h.run("go checkout-")
        assert "checkout-abc" in out and "checkout-def" in out
        assert h.cwd == "/prod/shop/po/checkout-def"

    def test_ambiguous_without_an_answer(self, h: Harness) -> None:
        h.run("cd prod/shop")
        out = h.run("go checkout-")
        assert "Nothing chosen" in out
        assert h.cwd == "/prod/shop"

    def test_bad_choice(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["9"])
        h.run("cd prod/shop")
        assert "Nothing chosen" in h.run("go checkout-")

    def test_no_match(self, h: Harness) -> None:
        out = h.run("go zzz")
        assert "Nothing matches 'zzz'" in out
