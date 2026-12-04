from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from bcome.k8s.model import (
    Health,
    Resource,
    containers_of,
    finding,
    format_age,
    kind_for_item,
    resolve_kind,
    selector_matches,
)
from tests import factories as f

NOW = datetime(2026, 12, 1, 12, 30, tzinfo=timezone.utc)


class TestKinds:
    @pytest.mark.parametrize("token", ["po", "pod", "pods", "Pod", "PODS"])
    def test_resolves_aliases(self, token: str) -> None:
        kind = resolve_kind(token)
        assert kind is not None and kind.name == "Pod" and kind.short == "po"

    @pytest.mark.parametrize(("token", "name"), [("svc", "Service"), ("deploy", "Deployment"),
                                                 ("cj", "CronJob"), ("hpa", "HorizontalPodAutoscaler"),
                                                 ("ing", "Ingress"), ("sts", "StatefulSet")])
    def test_short_names(self, token: str, name: str) -> None:
        kind = resolve_kind(token)
        assert kind is not None and kind.name == name

    def test_unknown_returns_none(self) -> None:
        assert resolve_kind("KongConsumer") is None

    def test_crd_item_gets_dynamic_kind(self) -> None:
        kind = kind_for_item({"kind": "KongConsumer"})
        assert kind.name == "KongConsumer"
        assert kind.short == "kongconsumer"
        assert kind.bulk is False

    def test_secrets_are_not_bulk_loaded(self) -> None:
        secret = resolve_kind("secret")
        assert secret is not None and secret.bulk is False


class TestResource:
    def test_metadata_accessors(self) -> None:
        r = Resource(f.pod("p1", labels={"app": "x"}))
        assert (r.name, r.namespace, r.labels, r.kind.short) == ("p1", "shop", {"app": "x"}, "po")

    def test_age(self) -> None:
        assert Resource(f.pod("p1")).age(NOW) == "2h30m"

    def test_owned_by(self) -> None:
        r = Resource(f.job("j1", owner="cj1"))
        assert r.owned_by("CronJob", "cj1")
        assert not r.owned_by("CronJob", "other")


class TestFormatAge:
    @pytest.mark.parametrize(("seconds", "text"), [(5, "5s"), (125, "2m5s"), (3 * 3600, "3h"),
                                                   (3 * 86400 + 7200, "3d2h"), (40 * 86400, "40d")])
    def test_formats(self, seconds: int, text: str) -> None:
        assert format_age(seconds) == text

    def test_missing_timestamp(self) -> None:
        assert Resource({"kind": "Pod", "metadata": {"name": "x"}}).age(NOW) == ""

    def test_bad_timestamp(self) -> None:
        assert Resource({"kind": "Pod", "metadata": {"name": "x", "creationTimestamp": "nope"}}).age(NOW) == ""


class TestPodStatus:
    def test_running_and_ready(self) -> None:
        status = Resource(f.pod("p")).status
        assert (status.text, status.health) == ("Running 1/1", Health.OK)

    def test_running_not_ready(self) -> None:
        status = Resource(f.pod("p", ready=False)).status
        assert (status.text, status.health) == ("Running 0/1", Health.WARN)

    def test_crashloop(self) -> None:
        status = Resource(f.pod("p", waiting="CrashLoopBackOff")).status
        assert (status.text, status.health) == ("CrashLoopBackOff", Health.BAD)

    def test_benign_waiting_reason(self) -> None:
        status = Resource(f.pod("p", waiting="ContainerCreating", phase="Pending")).status
        assert (status.text, status.health) == ("ContainerCreating", Health.WARN)

    def test_completed(self) -> None:
        assert Resource(f.pod("p", phase="Succeeded")).status.health == Health.NEUTRAL

    def test_failed(self) -> None:
        assert Resource(f.pod("p", phase="Failed")).status.health == Health.BAD

    def test_terminating(self) -> None:
        status = Resource(f.pod("p", deletionTimestamp=f.CREATED)).status
        assert (status.text, status.health) == ("Terminating", Health.WARN)

    def test_restarts_in_info(self) -> None:
        assert Resource(f.pod("p", restarts=7)).info == "↺ 7"
        assert Resource(f.pod("p")).info == ""

    def test_restarts_count(self) -> None:
        assert Resource(f.pod("p", restarts=7)).restarts == 7


class TestWorkloadStatus:
    def test_deployment_healthy(self) -> None:
        status = Resource(f.deployment("d")).status
        assert (status.text, status.health) == ("2/2", Health.OK)

    def test_deployment_partial(self) -> None:
        assert Resource(f.deployment("d", ready=1)).status.health == Health.WARN

    def test_deployment_down(self) -> None:
        assert Resource(f.deployment("d", ready=0)).status.health == Health.BAD

    def test_deployment_scaled_to_zero(self) -> None:
        status = Resource(f.deployment("d", replicas=0, ready=0)).status
        assert (status.text, status.health) == ("0/0", Health.NEUTRAL)

    def test_deployment_info_is_short_image(self) -> None:
        assert Resource(f.deployment("d")).info == "d:1.4.2"

    def test_statefulset(self) -> None:
        raw = f.item("StatefulSet", "s", spec={"replicas": 3}, status={"readyReplicas": 3})
        assert Resource(raw).status.text == "3/3"

    def test_daemonset(self) -> None:
        raw = f.item("DaemonSet", "d", status={"desiredNumberScheduled": 4, "numberReady": 3})
        status = Resource(raw).status
        assert (status.text, status.health) == ("3/4", Health.WARN)

    def test_job_states(self) -> None:
        assert Resource(f.job("j", succeeded=1)).status.health == Health.OK
        assert Resource(f.job("j", failed=True)).status.health == Health.BAD
        assert Resource(f.job("j", active=1)).status.text == "Running"

    def test_cronjob(self) -> None:
        assert Resource(f.cronjob("c")).status.text == "*/5 * * * *"
        assert Resource(f.cronjob("c", suspend=True)).status.text == "Suspended"

    def test_hpa(self) -> None:
        raw = f.item("HorizontalPodAutoscaler", "h", spec={"minReplicas": 2, "maxReplicas": 6},
                     status={"currentReplicas": 3, "desiredReplicas": 3})
        assert Resource(raw).status.text == "3/3 (2-6)"

    def test_pvc(self) -> None:
        assert Resource(f.item("PersistentVolumeClaim", "c", status={"phase": "Bound"})).status.health == Health.OK
        assert Resource(f.item("PersistentVolumeClaim", "c", status={"phase": "Lost"})).status.health == Health.BAD

    def test_service_status_and_info(self) -> None:
        r = Resource(f.service("s"))
        assert r.status.text == "ClusterIP"
        assert r.info == "8080/TCP"

    def test_ingress_info(self) -> None:
        assert Resource(f.ingress("i", "a.example.com", "s")).info == "a.example.com"

    def test_unknown_kind_is_neutral(self) -> None:
        status = Resource(f.item("KongConsumer", "k")).status
        assert (status.text, status.health) == ("", Health.NEUTRAL)


class TestContainers:
    def test_merges_spec_and_status(self) -> None:
        (c,) = containers_of(Resource(f.pod("p")))
        assert c.name == "app"
        assert c.image == "repo/app:1.0"
        assert c.status.text == "Running"
        assert c.status.health == Health.OK
        assert c.env == [("A", "1")]

    def test_waiting_container(self) -> None:
        (c,) = containers_of(Resource(f.pod("p", waiting="ImagePullBackOff")))
        assert (c.status.text, c.status.health) == ("ImagePullBackOff", Health.BAD)

    def test_terminated_container(self) -> None:
        raw = f.pod("p")
        raw["status"]["containerStatuses"][0]["state"] = {"terminated": {"reason": "Error", "exitCode": 1}}
        (c,) = containers_of(Resource(raw))
        assert c.status.health == Health.BAD

    def test_completed_container(self) -> None:
        raw = f.pod("p")
        raw["status"]["containerStatuses"][0]["state"] = {"terminated": {"reason": "Completed", "exitCode": 0}}
        (c,) = containers_of(Resource(raw))
        assert c.status.health == Health.NEUTRAL

    def test_init_containers_are_flagged(self) -> None:
        raw = f.pod("p")
        raw["spec"]["initContainers"] = [{"name": "init", "image": "busybox"}]
        names = [(c.name, c.init) for c in containers_of(Resource(raw))]
        assert names == [("init", True), ("app", False)]

    def test_container_without_status(self) -> None:
        raw = f.pod("p")
        raw["status"]["containerStatuses"] = []
        (c,) = containers_of(Resource(raw))
        assert c.status.text == "Unknown"

    def test_env_from_reference(self) -> None:
        raw = f.pod("p")
        raw["spec"]["containers"][0]["env"] = [{"name": "S", "valueFrom": {"secretKeyRef": {"name": "s", "key": "k"}}}]
        (c,) = containers_of(Resource(raw))
        assert c.env == [("S", "<secretKeyRef s/k>")]


class TestSelectorMatches:
    def test_flat_selector(self) -> None:
        assert selector_matches({"app": "x"}, {"app": "x", "v": "1"})
        assert not selector_matches({"app": "x"}, {"app": "y"})

    def test_empty_selector_matches_nothing(self) -> None:
        assert not selector_matches({}, {"app": "x"})

    def test_match_labels_and_expressions(self) -> None:
        selector = {"matchLabels": {"app": "x"}, "matchExpressions": [
            {"key": "tier", "operator": "In", "values": ["web", "api"]},
            {"key": "canary", "operator": "DoesNotExist"},
            {"key": "zone", "operator": "NotIn", "values": ["b"]},
            {"key": "app", "operator": "Exists"},
        ]}
        assert selector_matches(selector, {"app": "x", "tier": "api", "zone": "a"})
        assert not selector_matches(selector, {"app": "x", "tier": "db"})
        assert not selector_matches(selector, {"app": "x", "tier": "api", "canary": "1"})
        assert not selector_matches(selector, {"app": "x", "tier": "api", "zone": "b"})

    def test_unknown_operator_does_not_match(self) -> None:
        assert not selector_matches({"matchExpressions": [{"key": "a", "operator": "Gt"}]}, {"a": "1"})


STALLED_SINCE = "2026-12-01T12:16:00Z"


class TestReasons:
    """Every problem carries a stable reason code and, where Kubernetes records it, when it began."""

    def test_healthy_pod_has_no_reason(self) -> None:
        status = Resource(f.pod("p")).status
        assert (status.reason, status.since) == ("", None)

    def test_crashloop_reason_and_since_from_the_ready_condition(self) -> None:
        raw = f.pod("p", waiting="CrashLoopBackOff", conditions=[f.condition("Ready", "False", since=STALLED_SINCE)])
        status = Resource(raw).status
        assert status.reason == "CrashLoopBackOff"
        assert status.since == datetime(2026, 12, 1, 12, 16, tzinfo=timezone.utc)

    def test_not_ready_pod(self) -> None:
        status = Resource(f.pod("p", ready=False)).status
        assert (status.reason, status.since) == ("NotReady", None)

    def test_unschedulable_pod_takes_the_scheduler_reason(self) -> None:
        raw = f.pod("p", phase="Pending", conditions=[f.condition("PodScheduled", "False", "Unschedulable")])
        raw["status"]["containerStatuses"] = []
        status = Resource(raw).status
        assert (status.text, status.health, status.reason) == ("Pending", Health.WARN, "Unschedulable")
        assert status.since == datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)

    def test_terminating_since_deletion(self) -> None:
        status = Resource(f.pod("p", deletionTimestamp=STALLED_SINCE)).status
        assert status.reason == "Terminating"
        assert status.since == datetime(2026, 12, 1, 12, 16, tzinfo=timezone.utc)

    def test_short_deployment(self) -> None:
        raw = f.deployment("d", ready=1, conditions=[f.condition("Available", "False", "MinimumReplicasUnavailable")])
        status = Resource(raw).status
        assert (status.health, status.reason) == (Health.WARN, "NotReady")
        assert status.since == datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)

    def test_failed_job_takes_the_condition_reason(self) -> None:
        raw = f.job("j", failed=True)
        raw["status"]["conditions"][0].update(reason="BackoffLimitExceeded", lastTransitionTime=STALLED_SINCE)
        status = Resource(raw).status
        assert (status.health, status.reason) == (Health.BAD, "BackoffLimitExceeded")

    def test_pending_volume_claim(self) -> None:
        status = Resource(f.item("PersistentVolumeClaim", "c", status={"phase": "Pending"})).status
        assert status.reason == "Pending"

    def test_waiting_container(self) -> None:
        (c,) = containers_of(Resource(f.pod("p", waiting="ImagePullBackOff")))
        assert c.status.reason == "ImagePullBackOff"

    def test_status_as_data(self) -> None:
        raw = f.pod("p", waiting="CrashLoopBackOff", conditions=[f.condition("Ready", "False", since=STALLED_SINCE)])
        assert Resource(raw).status.to_dict() == {
            "text": "CrashLoopBackOff", "health": "bad", "reason": "CrashLoopBackOff",
            "since": "2026-12-01T12:16:00+00:00"}


class TestStalledRollouts:
    """A rollout past its progress deadline is a problem, even while the old replicas still serve."""

    def stalled(self, ready: int) -> dict[str, Any]:
        return f.deployment("d", replicas=3, ready=ready, conditions=[
            f.condition("Available", "True", "MinimumReplicasAvailable"),
            f.condition("Progressing", "False", "ProgressDeadlineExceeded", since=STALLED_SINCE)])

    def test_old_replicas_still_serving_is_a_warning(self) -> None:
        status = Resource(self.stalled(ready=3)).status
        assert (status.text, status.health, status.reason) == ("3/3 stalled", Health.WARN, "ProgressDeadlineExceeded")
        assert status.since == datetime(2026, 12, 1, 12, 16, tzinfo=timezone.utc)

    def test_nothing_serving_is_bad(self) -> None:
        assert Resource(self.stalled(ready=0)).status.health == Health.BAD

    def test_progressing_rollout_is_not_a_problem(self) -> None:
        raw = f.deployment("d", conditions=[f.condition("Progressing", "True", "ReplicaSetUpdated")])
        assert Resource(raw).status.health == Health.OK

    def test_replica_failure_is_bad(self) -> None:
        raw = f.deployment("d", ready=0, conditions=[f.condition("ReplicaFailure", "True", "FailedCreate")])
        status = Resource(raw).status
        assert (status.health, status.reason) == (Health.BAD, "FailedCreate")


class TestFinding:
    def test_problems_become_findings(self) -> None:
        raw = f.pod("p", waiting="CrashLoopBackOff", conditions=[f.condition("Ready", "False", since=STALLED_SINCE)])
        found = finding("/prod/shop/po/p", Resource(raw))
        assert found is not None
        assert found.to_dict() == {
            "path": "/prod/shop/po/p", "kind": "Pod", "source": "bcome", "text": "CrashLoopBackOff", "health": "bad",
            "reason": "CrashLoopBackOff", "since": "2026-12-01T12:16:00+00:00"}

    def test_healthy_and_neutral_are_not_findings(self) -> None:
        assert finding("/prod/shop/po/p", Resource(f.pod("p"))) is None
        assert finding("/prod/shop/svc/s", Resource(f.service("s"))) is None
