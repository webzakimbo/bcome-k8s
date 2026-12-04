from __future__ import annotations

from datetime import datetime, timedelta, timezone

from bcome.config import StatusSettings
from bcome.findings import findings_for, rank
from bcome.k8s.model import Finding, Health, Resource, Status
from tests import factories as f

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)  # factories create things at 10:00
DEFAULTS = StatusSettings()


def check(raw: dict, settings: StatusSettings = DEFAULTS, now: datetime = NOW) -> list[Finding]:
    return findings_for([(f"/prod/shop/x/{raw['metadata']['name']}", Resource(raw))], settings, now)


class TestThresholds:
    def test_problems_are_findings_and_the_rest_are_not(self) -> None:
        found = check(f.pod("bad", waiting="CrashLoopBackOff"))
        assert [(x.path, x.status.reason) for x in found] == [("/prod/shop/x/bad", "CrashLoopBackOff")]
        assert check(f.pod("fine")) == []

    def test_a_running_pod_that_keeps_restarting_is_a_warning(self) -> None:
        raw = f.pod("flaky", restarts=7)
        raw["status"]["containerStatuses"][0]["lastState"] = {"terminated": {"finishedAt": "2026-12-01T11:40:00Z"}}
        (found,) = check(raw)
        assert (found.status.health, found.status.reason, found.status.text) == (Health.WARN, "Restarting",
                                                                                  "Running, 7 restarts")
        assert found.status.since == datetime(2026, 12, 1, 11, 40, tzinfo=timezone.utc)

    def test_fewer_restarts_than_the_threshold_are_not(self) -> None:
        assert check(f.pod("p", restarts=4)) == []
        assert check(f.pod("p", restarts=2), StatusSettings(restarts=2)) != []

    def test_a_pod_pending_less_than_the_threshold_is_starting(self) -> None:
        raw = f.pod("new", phase="Pending")
        raw["status"]["containerStatuses"] = []
        assert check(raw, now=datetime(2026, 12, 1, 10, 3, tzinfo=timezone.utc)) == []
        assert check(raw, now=datetime(2026, 12, 1, 10, 6, tzinfo=timezone.utc))[0].status.reason == "Pending"

    def test_creating_containers_counts_as_pending(self) -> None:
        raw = f.pod("new", phase="Pending", waiting="ContainerCreating")
        assert check(raw, now=datetime(2026, 12, 1, 10, 1, tzinfo=timezone.utc)) == []

    def test_a_pending_pod_that_cant_pull_its_image_is_reported_at_once(self) -> None:
        raw = f.pod("new", phase="Pending", waiting="ImagePullBackOff")
        assert check(raw, now=datetime(2026, 12, 1, 10, 1, tzinfo=timezone.utc)) != []

    def test_ignored_reasons(self) -> None:
        assert check(f.pod("bad", waiting="CrashLoopBackOff"), StatusSettings(ignore=("CrashLoopBackOff",))) == []


class TestRank:
    def test_bad_before_warn_then_oldest_first_then_by_path(self) -> None:
        def made(path: str, health: Health, minutes_ago: int | None) -> Finding:
            since = NOW - timedelta(minutes=minutes_ago) if minutes_ago is not None else None
            return Finding(path, "Pod", Status("x", health, "R", since))
        found = [made("/a/warn-new", Health.WARN, 1), made("/a/bad-unknown", Health.BAD, None),
                 made("/a/bad-old", Health.BAD, 60), made("/a/warn-old", Health.WARN, 30), made("/a/bad-new", Health.BAD, 5)]
        assert [x.path for x in rank(found)] == ["/a/bad-old", "/a/bad-new", "/a/bad-unknown", "/a/warn-old", "/a/warn-new"]
