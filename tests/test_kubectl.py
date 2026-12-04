from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bcome.config import ClusterConfig, Settings
from bcome.errors import AuthError, ConfigError, KubectlError, NetworkError, NotFoundError
from bcome.k8s.kubectl import Kubectl, classify

CLUSTER = ClusterConfig(key="prod", cluster_name="demo-prod", region="eu-west-1",
                        account_id="210987654321", profile="prod-profile")


class FakeRun:
    """Records argv and replays scripted (returncode, stdout, stderr) results."""

    def __init__(self, *results: tuple[int, str, str]) -> None:
        self.results = list(results)
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append(argv)
        code, out, err = self.results.pop(0) if self.results else (0, "", "")
        return subprocess.CompletedProcess(argv, code, out, err)


def make(run: FakeRun, tmp_path: Path, **kwargs: Any) -> Kubectl:
    settings = Settings(kubeconfig=tmp_path / "kubeconfig")
    return Kubectl(settings, CLUSTER, run=run, **kwargs)


CONTEXT = "bcome-210987654321-demo-prod"


class TestKubeconfig:
    def test_registers_context_with_aws_when_missing(self, tmp_path: Path) -> None:
        run = FakeRun((0, "other\n", ""), (0, "", ""), (0, '{"items": []}', ""))
        make(run, tmp_path).get_json(["get", "namespaces"])
        check, update, get = run.calls
        assert check[:2] == ["kubectl", "config"]
        assert update == ["aws", "eks", "update-kubeconfig", "--name", "demo-prod", "--region", "eu-west-1",
                          "--kubeconfig", str(tmp_path / "kubeconfig"), "--alias", CONTEXT,
                          "--profile", "prod-profile"]
        assert get[0] == "kubectl"

    def test_skips_registration_when_context_exists(self, tmp_path: Path) -> None:
        run = FakeRun((0, f"{CONTEXT}\n", ""), (0, "{}", ""), (0, "{}", ""))
        kubectl = make(run, tmp_path)
        kubectl.get_json(["get", "ns"])
        kubectl.get_json(["get", "ns"])
        assert len(run.calls) == 3

    def test_registration_failure_is_classified(self, tmp_path: Path) -> None:
        run = FakeRun((0, "", ""), (255, "", "Error loading SSO Token: Token for x does not exist"))
        with pytest.raises(AuthError) as exc:
            make(run, tmp_path).get_json(["get", "ns"])
        assert "aws sso login --profile prod-profile" in exc.value.hint

    def test_missing_binary_is_a_config_error(self, tmp_path: Path) -> None:
        def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            raise FileNotFoundError(argv[0])
        with pytest.raises(ConfigError, match="'kubectl' not found"):
            Kubectl(Settings(kubeconfig=tmp_path / "k"), CLUSTER, run=run).get_json(["get", "ns"])


class TestCommands:
    def registered(self, tmp_path: Path, *results: tuple[int, str, str]) -> tuple[Kubectl, FakeRun]:
        run = FakeRun((0, CONTEXT, ""), *results)
        return make(run, tmp_path), run

    def test_get_json_argv_has_no_token_and_keeps_arguments_intact(self, tmp_path: Path) -> None:
        kubectl, run = self.registered(tmp_path, (0, json.dumps({"items": [1]}), ""))
        assert kubectl.get_json(["get", "pods", "-l", "app in (a, b)"], namespace="shop") == {"items": [1]}
        argv = run.calls[-1]
        assert argv == ["kubectl", "--kubeconfig", str(tmp_path / "kubeconfig"), "--context", CONTEXT,
                        "--request-timeout", "15s", "-n", "shop", "get", "pods", "-l", "app in (a, b)", "-o", "json"]
        assert not any("token" in a for a in argv)

    def test_text(self, tmp_path: Path) -> None:
        kubectl, run = self.registered(tmp_path, (0, "described", ""))
        assert kubectl.text(["describe", "pod", "p"], namespace="shop") == "described"

    def test_invalid_json(self, tmp_path: Path) -> None:
        kubectl, _ = self.registered(tmp_path, (0, "not json", ""))
        with pytest.raises(KubectlError, match="non-JSON"):
            kubectl.get_json(["get", "ns"])

    def test_timeout_is_a_network_error(self, tmp_path: Path) -> None:
        calls = {"n": 0}

        def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            calls["n"] += 1
            if calls["n"] == 1:
                return subprocess.CompletedProcess(argv, 0, CONTEXT, "")
            raise subprocess.TimeoutExpired(argv, 1)
        kubectl = Kubectl(Settings(kubeconfig=tmp_path / "k"), CLUSTER, run=run)
        with pytest.raises(NetworkError):
            kubectl.text(["get", "ns"])

    def test_argv_for_interactive_use(self, tmp_path: Path) -> None:
        kubectl, _ = self.registered(tmp_path)
        argv = kubectl.argv(["logs", "-f", "p"], namespace="shop", timeout=False)
        assert argv == ["kubectl", "--kubeconfig", str(tmp_path / "kubeconfig"), "--context", CONTEXT,
                        "-n", "shop", "logs", "-f", "p"]

    def test_interactive_runs_the_child_and_returns_its_exit_code(self, tmp_path: Path) -> None:
        seen: list[list[str]] = []

        def call(argv: list[str]) -> int:
            seen.append(argv)
            return 3
        run = FakeRun((0, CONTEXT, ""))
        kubectl = make(run, tmp_path, call=call)
        assert kubectl.interactive(["exec", "-it", "p", "--", "/bin/sh"], namespace="shop") == 3
        assert seen[0][-5:] == ["exec", "-it", "p", "--", "/bin/sh"]

    def test_piped_hands_kubectl_and_the_pipeline_to_the_pipe_runner(self, tmp_path: Path) -> None:
        seen: list[tuple[list[str], str]] = []

        def pipe(argv: list[str], pipeline: str) -> tuple[int, int]:
            seen.append((argv, pipeline))
            return 0, 1
        kubectl = make(FakeRun((0, CONTEXT, "")), tmp_path, pipe=pipe)
        assert kubectl.piped(["get", "pods"], "grep api | wc -l", namespace="shop") == (0, 1)
        argv, pipeline = seen[0]
        assert argv == ["kubectl", "--kubeconfig", str(tmp_path / "kubeconfig"), "--context", CONTEXT,
                        "-n", "shop", "get", "pods"]
        assert pipeline == "grep api | wc -l"

    def test_helm_gets_the_same_kubeconfig_context_and_namespace(self, tmp_path: Path) -> None:
        seen: list[list[str]] = []
        kubectl = make(FakeRun((0, CONTEXT, "")), tmp_path, call=lambda argv: seen.append(argv) or 4)
        assert kubectl.helm(["ls", "--all"], namespace="shop") == (4, 0)
        assert seen == [["helm", "--kubeconfig", str(tmp_path / "kubeconfig"), "--kube-context", CONTEXT,
                         "--namespace", "shop", "ls", "--all"]]
        kubectl.helm(["ls", "-A"])
        assert seen[-1][-3:] == [CONTEXT, "ls", "-A"]

    def test_helm_piped(self, tmp_path: Path) -> None:
        seen: list[tuple[list[str], str]] = []
        kubectl = make(FakeRun((0, CONTEXT, "")), tmp_path,
                       pipe=lambda argv, pipeline: seen.append((argv, pipeline)) or (0, 1))
        assert kubectl.helm(["ls"], namespace="shop", pipeline="grep api") == (0, 1)
        assert seen[0][0][0] == "helm" and seen[0][1] == "grep api"

    def test_helm_binary_from_settings_and_missing_binary(self, tmp_path: Path) -> None:
        def call(argv: list[str]) -> int:
            raise FileNotFoundError(argv[0])
        settings = Settings(kubeconfig=tmp_path / "kubeconfig", helm_bin="/opt/helm3")
        kubectl = Kubectl(settings, CLUSTER, run=FakeRun((0, CONTEXT, "")), call=call)
        with pytest.raises(ConfigError, match="'/opt/helm3' not found") as exc:
            kubectl.helm(["ls"])
        assert "helm_bin" in exc.value.hint

    def test_login_runs_aws_sso_login(self, tmp_path: Path) -> None:
        seen: list[list[str]] = []
        kubectl = make(FakeRun(), tmp_path, call=lambda argv: seen.append(argv) or 0)
        assert kubectl.login() == 0
        assert seen == [["aws", "sso", "login", "--profile", "prod-profile"]]

    def test_login_without_profile(self, tmp_path: Path) -> None:
        cluster = ClusterConfig(key="d", cluster_name="c", region="r", account_id="111122223333")
        kubectl = Kubectl(Settings(kubeconfig=tmp_path / "k"), cluster, run=FakeRun(), call=lambda argv: 0)
        with pytest.raises(ConfigError, match="no 'profile'"):
            kubectl.login()


class TestClassify:
    @pytest.mark.parametrize("stderr", [
        "error: You must be logged in to the server (Unauthorized)",
        "The SSO session associated with this profile has expired or is otherwise invalid",
        "getting credentials: exec: executable aws failed with exit code 255",
        "Unable to locate credentials. You can configure credentials by running \"aws configure\".",
    ])
    def test_auth_errors(self, stderr: str) -> None:
        error = classify(stderr, "p")
        assert isinstance(error, AuthError)
        assert "login" in error.hint

    @pytest.mark.parametrize("stderr", [
        "Unable to connect to the server: dial tcp 10.0.0.1:443: i/o timeout",
        "Unable to connect to the server: net/http: TLS handshake timeout",
        "dial tcp: lookup x.eks.amazonaws.com: no such host",
    ])
    def test_network_errors(self, stderr: str) -> None:
        error = classify(stderr, "p")
        assert isinstance(error, NetworkError)
        assert "VPN" in error.hint

    def test_unknown_resource_type(self) -> None:
        error = classify('error: the server doesn\'t have a resource type "kongthing"', "p")
        assert isinstance(error, NotFoundError)
        assert "kongthing" in error.message

    def test_not_found(self) -> None:
        error = classify('Error from server (NotFound): pods "x" not found', "p")
        assert isinstance(error, NotFoundError)

    def test_forbidden(self) -> None:
        error = classify("Error from server (Forbidden): pods is forbidden: User cannot list", "p")
        assert isinstance(error, KubectlError)
        assert "permission" in error.hint

    def test_other(self) -> None:
        error = classify("something odd\n", "p")
        assert type(error) is KubectlError
        assert error.message == "something odd"

    def test_empty_stderr(self) -> None:
        assert classify("", "p").message == "kubectl failed with no error output"


class TestSpawn:
    def test_spawns_a_background_process_without_timeout(self, tmp_path: Path) -> None:
        seen: list[tuple[list[str], dict[str, Any]]] = []

        def popen(argv: list[str], **kwargs: Any) -> str:
            seen.append((argv, kwargs))
            return "proc"
        kubectl = make(FakeRun((0, CONTEXT, "")), tmp_path, popen=popen)
        assert kubectl.spawn(["port-forward", "service/x", "1:2"], namespace="shop") == "proc"
        argv, kwargs = seen[0]
        assert argv[-5:] == ["-n", "shop", "port-forward", "service/x", "1:2"]
        assert "--request-timeout" not in argv
        assert kwargs["stdout"] == subprocess.DEVNULL


class TestAws:
    def test_runs_the_aws_cli_with_the_environment_profile_and_region(self, tmp_path: Path) -> None:
        run = FakeRun((0, '{"DBClusters": []}', ""))
        assert make(run, tmp_path).aws(["rds", "describe-db-clusters"]) == '{"DBClusters": []}'
        assert run.calls[-1] == ["aws", "rds", "describe-db-clusters", "--region", "eu-west-1",
                                 "--profile", "prod-profile"]

    def test_without_a_profile(self, tmp_path: Path) -> None:
        cluster = ClusterConfig(key="d", cluster_name="c", region="r", account_id="111122223333")
        run = FakeRun((0, "x", ""))
        Kubectl(Settings(kubeconfig=tmp_path / "k"), cluster, run=run).aws(["sts", "get-caller-identity"])
        assert run.calls[-1] == ["aws", "sts", "get-caller-identity", "--region", "r"]

    def test_errors_are_classified(self, tmp_path: Path) -> None:
        run = FakeRun((255, "", "The SSO session associated with this profile has expired"))
        with pytest.raises(AuthError):
            make(run, tmp_path).aws(["rds", "describe-db-clusters"])


class TestStdin:
    def test_text_can_send_input_without_putting_it_in_argv(self, tmp_path: Path) -> None:
        seen: list[dict[str, Any]] = []

        def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            seen.append({"argv": argv, **kwargs})
            return subprocess.CompletedProcess(argv, 0, CONTEXT, "")
        kubectl = Kubectl(Settings(kubeconfig=tmp_path / "k"), CLUSTER, run=run)
        kubectl.text(["exec", "-i", "p", "--", "sh", "-c", "cat > /tmp/x"], namespace="shop", input="s3cr3t\n")
        last = seen[-1]
        assert last["input"] == "s3cr3t\n"
        assert not any("s3cr3t" in a for a in last["argv"])

    def test_input_is_never_logged(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        import logging
        caplog.set_level(logging.DEBUG, logger="bcome")
        run = FakeRun((0, CONTEXT, ""), (0, "", ""))
        make(run, tmp_path).text(["exec", "-i", "p", "--", "cat"], input="s3cr3t")
        assert "s3cr3t" not in caplog.text


class TestLoginProfile:
    CONFIG = """\
[sso-session corp]
sso_start_url = https://example.awsapps.com/start
[profile tooling]
sso_session = corp
sso_role_name = Admin
[profile hop]
role_arn = arn:aws:iam::111122223333:role/Hop
source_profile = tooling
[profile prod-profile]
role_arn = arn:aws:iam::210987654321:role/Exec
source_profile = hop
[profile loop-a]
source_profile = loop-b
[profile loop-b]
source_profile = loop-a
[default]
sso_start_url = https://legacy.example/start
"""

    @pytest.fixture
    def config(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        path = tmp_path / "aws-config"
        path.write_text(self.CONFIG)
        monkeypatch.setenv("AWS_CONFIG_FILE", str(path))
        return path

    def test_follows_source_profile_to_the_sso_profile(self, config: Path) -> None:
        from bcome.k8s.kubectl import sso_profile
        assert sso_profile("prod-profile") == "tooling"
        assert sso_profile("tooling") == "tooling"
        assert sso_profile("default") == "default"

    def test_unknown_or_looping_profiles_fall_back_to_themselves(self, config: Path) -> None:
        from bcome.k8s.kubectl import sso_profile
        assert sso_profile("missing") == "missing"
        assert sso_profile("loop-a") == "loop-a"

    def test_missing_config_file(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from bcome.k8s.kubectl import sso_profile
        monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "nope"))
        assert sso_profile("prod-profile") == "prod-profile"

    def test_login_uses_the_sso_profile(self, config: Path, tmp_path: Path) -> None:
        seen: list[list[str]] = []
        make(FakeRun(), tmp_path, call=lambda argv: seen.append(argv) or 0).login()
        assert seen == [["aws", "sso", "login", "--profile", "tooling"]]

    def test_expired_session_hint_names_the_sso_profile(self, config: Path, tmp_path: Path) -> None:
        run = FakeRun((0, "", ""), (255, "", "Error loading SSO Token: Token for x does not exist"))
        with pytest.raises(AuthError) as exc:
            make(run, tmp_path).get_json(["get", "ns"])
        assert "aws sso login --profile tooling" in exc.value.hint


class TestRunPiped:
    """Real local processes, never kubectl: the first command's output goes through a shell pipeline."""

    def test_output_flows_through_the_pipeline(self, tmp_path: Path) -> None:
        import sys

        from bcome.k8s.kubectl import run_piped
        out = tmp_path / "out"
        codes = run_piped([sys.executable, "-c", "print('alpha'); print('beta')"], f"grep beta > '{out}'")
        assert codes == (0, 0)
        assert out.read_text() == "beta\n"

    def test_both_exit_codes_are_returned(self) -> None:
        import sys

        from bcome.k8s.kubectl import run_piped
        assert run_piped([sys.executable, "-c", "import sys; sys.exit(3)"], "cat > /dev/null") == (3, 0)
        assert run_piped([sys.executable, "-c", "print('x')"], "grep -q nothing") == (0, 1)

    def test_a_pipeline_that_stops_reading_early_is_not_a_kubectl_failure(self) -> None:
        from bcome.k8s.kubectl import run_piped
        assert run_piped(["yes"], "head -1 > /dev/null") == (0, 0)  # `yes` dies of SIGPIPE, as kubectl would

    def test_missing_binary_is_a_config_error(self) -> None:
        from bcome.k8s.kubectl import run_piped
        with pytest.raises(ConfigError, match="not found"):
            run_piped(["bcome-no-such-binary"], "cat")


class TestBusy:
    """Calls bcome waits on say what they are waiting for, so a slow cluster doesn't look like a hang."""

    @staticmethod
    def recorder() -> tuple[list[str], Any]:
        from contextlib import contextmanager
        seen: list[str] = []

        @contextmanager
        def busy(label: str) -> Any:
            seen.append(label)
            yield
        return seen, busy

    def test_each_captured_call_is_announced(self, tmp_path: Path) -> None:
        seen, busy = self.recorder()
        run = FakeRun((0, "other", ""), (0, "", ""), (0, '{"items": []}', ""), (0, "[]", ""))
        kubectl = make(run, tmp_path, busy=busy)
        kubectl.get_json(["get", "pods,deployments,statefulsets,daemonsets,services,ingresses"], namespace="shop")
        kubectl.aws(["rds", "describe-db-clusters", "--query", "x"])
        assert seen == [
            "prod · kubectl config get-contexts",
            "prod · aws eks update-kubeconfig",
            "prod · kubectl get pods,deployments,…",
            "prod · aws rds describe-db-clusters",
        ]

    def test_nothing_is_announced_from_a_background_thread(self, tmp_path: Path) -> None:
        import threading
        seen, busy = self.recorder()
        kubectl = make(FakeRun((0, CONTEXT, ""), (0, "{}", "")), tmp_path, busy=busy)
        thread = threading.Thread(target=lambda: kubectl.get_json(["get", "ns"]))  # as Tab completion does
        thread.start()
        thread.join()
        assert seen == []

    def test_quiet_by_default(self, tmp_path: Path) -> None:
        kubectl = make(FakeRun((0, CONTEXT, ""), (0, "{}", "")), tmp_path)
        assert kubectl.get_json(["get", "ns"]) == {}


class TestStreams:
    def test_stream_runs_one_kubectl_for_each_argument_list(self, tmp_path: Path) -> None:
        seen: list[list[list[str]]] = []

        def streams(argvs: list[list[str]], on_line: Any, stop: Any = None) -> list[int]:
            seen.append(argvs)
            on_line(1, "hello")
            return [0, 3]
        lines: list[tuple[int, str]] = []
        kubectl = make(FakeRun((0, CONTEXT, "")), tmp_path, streams=streams)
        codes = kubectl.stream([["logs", "pod/a", "-f"], ["logs", "pod/b", "-f"]], lambda i, l: lines.append((i, l)),
                               namespace="shop")
        assert codes == [0, 3] and lines == [(1, "hello")]
        assert [argv[-5:] for argv in seen[0]] == [["-n", "shop", "logs", "pod/a", "-f"], ["-n", "shop", "logs", "pod/b", "-f"]]
        assert "--request-timeout" not in seen[0][0]

    def test_run_streams_hands_over_every_line_with_its_source(self) -> None:
        import sys

        from bcome.k8s.kubectl import run_streams
        lines: list[tuple[int, str]] = []
        codes = run_streams([
            [sys.executable, "-c", "print('a1'); print('a2')"],
            [sys.executable, "-c", "import sys; print('b1'); print('oops', file=sys.stderr); sys.exit(4)"],
        ], lambda index, line: lines.append((index, line)))
        assert codes == [0, 4]
        assert [line for index, line in lines if index == 0] == ["a1", "a2"]
        assert sorted(line for index, line in lines if index == 1) == ["b1", "oops"]

    def test_a_stream_stopped_with_ctrl_c_is_not_a_failure(self) -> None:
        import sys

        from bcome.k8s.kubectl import run_streams
        interrupted = "import os, signal; print('x', flush=True); os.kill(os.getpid(), signal.SIGINT)"
        assert run_streams([[sys.executable, "-c", f"import signal; signal.signal(signal.SIGINT, signal.SIG_DFL); "
                                                   f"{interrupted}"]], lambda index, line: None) == [0]


    def test_a_stop_event_ends_the_streams_and_is_not_a_failure(self) -> None:
        import sys
        import threading
        import time

        from bcome.k8s.kubectl import run_streams
        stop = threading.Event()
        lines: list[str] = []

        def on_line(index: int, line: str) -> None:
            lines.append(line)
            stop.set()  # `x` in ui's logs pane
        started = time.monotonic()
        codes = run_streams([[sys.executable, "-c", "import time; print('first', flush=True); time.sleep(30)"]],
                            on_line, stop=stop)
        assert codes == [0] and lines == ["first"] and time.monotonic() - started < 10

    def test_stream_passes_the_stop_event_on(self, tmp_path: Path) -> None:
        import threading
        seen: list[Any] = []

        def streams(argvs: list[list[str]], on_line: Any, stop: Any = None) -> list[int]:
            seen.append(stop)
            return [0]
        kubectl = make(FakeRun((0, CONTEXT, "")), tmp_path, streams=streams)
        event = threading.Event()
        kubectl.stream([["logs", "pod/a", "-f"]], lambda i, l: None, stop=event)
        assert seen == [event]


class TestCaptured:
    """kubectl or helm with its output as lines, for `ui`'s panes (D57): pipes included, stoppable."""

    def run(self, tmp_path: Path, tool: str, args: list[str], pipeline: str | None = None,
            namespace: str | None = "shop") -> tuple[int, list[list[str]], list[str]]:
        seen: list[list[str]] = []

        def streams(argvs: list[list[str]], on_line: Any, stop: Any = None) -> list[int]:
            seen.extend(argvs)
            on_line(0, "NAME  READY")
            return [3]
        lines: list[str] = []
        kubectl = make(FakeRun((0, CONTEXT, "")), tmp_path, streams=streams)
        code = kubectl.captured(tool, args, lines.append, namespace=namespace, pipeline=pipeline)
        return code, seen, lines

    def test_kubectl(self, tmp_path: Path) -> None:
        code, (argv,), lines = self.run(tmp_path, "kubectl", ["get", "pods"])
        assert code == 3 and lines == ["NAME  READY"]
        assert argv[-4:] == ["-n", "shop", "get", "pods"] and "--request-timeout" not in argv

    def test_helm(self, tmp_path: Path) -> None:
        _, (argv,), _ = self.run(tmp_path, "helm", ["list"])
        assert argv[0] == "helm" and argv[-3:] == ["--namespace", "shop", "list"] and "--kube-context" in argv

    def test_a_pipe_runs_through_the_local_shell(self, tmp_path: Path) -> None:
        import shlex
        _, (argv,), _ = self.run(tmp_path, "kubectl", ["get", "pods", "-l", "app=a b"], pipeline="grep api")
        assert argv[:2] == ["/bin/sh", "-c"] and argv[2].endswith(" | grep api")
        assert shlex.split(argv[2].rsplit(" | ", 1)[0])[-4:] == ["get", "pods", "-l", "app=a b"]


class TestCancel:
    """Commands that read many environments give up on one that doesn't answer, and kill what it was running."""

    def test_cancel_kills_the_running_call(self, tmp_path: Path) -> None:
        import threading
        import time
        kubectl = Kubectl(Settings(kubeconfig=tmp_path / "kubeconfig", kubectl_bin="sleep"), CLUSTER)
        errors: list[Exception] = []

        def slow() -> None:
            try:
                kubectl._capture(["sleep", "30"], label="slow")
            except Exception as exc:  # noqa: BLE001 - recorded for the assertion
                errors.append(exc)
        thread = threading.Thread(target=slow)
        started = time.monotonic()
        thread.start()
        time.sleep(0.3)
        kubectl.cancel()
        thread.join(5)
        assert not thread.is_alive() and time.monotonic() - started < 5
        assert errors and isinstance(errors[0], KubectlError)

    def test_cancel_with_nothing_running(self, tmp_path: Path) -> None:
        Kubectl(Settings(kubeconfig=tmp_path / "kubeconfig"), CLUSTER).cancel()

    def test_output_and_input_still_pass_through(self, tmp_path: Path) -> None:
        kubectl = Kubectl(Settings(kubeconfig=tmp_path / "kubeconfig"), CLUSTER)
        assert kubectl._capture(["cat"], input="hello") == "hello"

