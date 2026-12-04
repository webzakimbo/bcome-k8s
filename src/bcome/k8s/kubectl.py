from __future__ import annotations

import configparser
import json
import logging
import os
import shlex
import signal
import subprocess
import threading
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Any, Callable

from bcome.config import ClusterConfig, Settings
from bcome.errors import AuthError, ConfigError, KubectlError, NetworkError, NotFoundError

log = logging.getLogger("bcome")

RunFn = Callable[..., "subprocess.CompletedProcess[str]"]
CallFn = Callable[[list[str]], int]
PipeFn = Callable[[list[str], str], tuple[int, int]]
BusyFn = Callable[[str], AbstractContextManager[object]]
LineFn = Callable[[int, str], None]
StreamsFn = Callable[..., list[int]]  # (argvs, on_line, stop=None) -> exit codes


def quiet(label: str) -> AbstractContextManager[object]:
    """The default for `busy`: say nothing while waiting."""
    return nullcontext()

PROCESS_TIMEOUT_SECONDS = 90

_AUTH_SIGNALS = (
    "must be logged in", "unauthorized", "token has expired", "sso session",
    "error loading sso token", "expiredtoken", "security token included in the request is expired",
    "unable to locate credentials", "getting credentials: exec",
)
_NETWORK_SIGNALS = (
    "dial tcp", "i/o timeout", "no such host", "connection refused", "unable to connect",
    "context deadline exceeded", "network is unreachable", "tls handshake timeout",
)


def sso_profile(profile: str) -> str:
    """The profile `aws sso login` needs: follow source_profile until one with SSO settings.

    Chained role profiles (role_arn + source_profile) have no SSO settings of their own, so
    `aws sso login --profile <chained>` fails. Falls back to `profile` when the chain can't be read.
    """
    path = Path(os.environ.get("AWS_CONFIG_FILE") or Path.home() / ".aws" / "config")
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path)
    except configparser.Error:
        return profile
    current, seen = profile, set()
    while current not in seen:
        seen.add(current)
        section = "default" if current == "default" else f"profile {current}"
        if not parser.has_section(section):
            return profile
        values = parser[section]
        if values.get("sso_session") or values.get("sso_start_url"):
            return current
        source = values.get("source_profile")
        if not source:
            return profile
        current = source
    return profile


def classify(stderr: str, profile: str) -> KubectlError | NotFoundError:
    message = stderr.strip().splitlines()[-1].strip() if stderr.strip() else "kubectl failed with no error output"
    lower = stderr.lower()
    if any(s in lower for s in _AUTH_SIGNALS):
        login = f"aws sso login --profile {sso_profile(profile)}" if profile else "aws sso login"
        return AuthError(message, hint=f"Your AWS session has expired. Run 'login' ({login}).")
    if any(s in lower for s in _NETWORK_SIGNALS):
        return NetworkError(message, hint="Cannot reach the cluster API. Check your VPN or network.")
    if "doesn't have a resource type" in lower:
        return NotFoundError(message)
    if "(notfound)" in lower:
        return NotFoundError(message)
    if "(forbidden)" in lower:
        return KubectlError(message, hint="Your role lacks permission for this action on this cluster.")
    return KubectlError(message)


def _label(program: str, args: list[str]) -> str:
    """A short name for a call, for the waiting line: the program and its first two words."""
    words = list(args[:2])
    if len(words) == 2 and words[1].count(",") > 1:  # get pods,deployments,statefulsets,… : name two kinds
        words[1] = ",".join(words[1].split(",")[:2]) + ",…"
    return " ".join([program, *words])


def run_attached(argv: list[str]) -> int:
    """Run a child process on the terminal; Ctrl-C goes to the child, not to bcome."""
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        return subprocess.call(argv, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
    finally:
        signal.signal(signal.SIGINT, previous)


def run_piped(argv: list[str], pipeline: str) -> tuple[int, int]:
    """Run argv on the terminal with its output piped through `pipeline`; returns both exit codes.

    argv is never given to a shell. `pipeline` is a local command line the user typed after `|`, and
    only that goes to `sh -c`. Ctrl-C goes to the children, not to bcome.
    """
    def child_signals() -> None:
        signal.signal(signal.SIGINT, signal.SIG_DFL)

    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        try:
            source = subprocess.Popen(argv, stdout=subprocess.PIPE, preexec_fn=child_signals)
        except FileNotFoundError:
            raise ConfigError(f"'{argv[0]}' not found on PATH") from None
        assert source.stdout is not None
        sink = subprocess.Popen(["sh", "-c", pipeline], stdin=source.stdout, preexec_fn=child_signals)
        source.stdout.close()  # the pipeline holds the only reader, so the source stops when it does
        sink_code = sink.wait()
        source_code = source.wait()
    finally:
        signal.signal(signal.SIGINT, previous)
    if source_code == -signal.SIGPIPE:  # `| head -1` stopped reading: not a failure of the source
        source_code = 0
    return source_code, sink_code


def run_streams(argvs: list[list[str]], on_line: LineFn, stop: threading.Event | None = None) -> list[int]:
    """Run several commands at once and hand every line they print to on_line(index, line).

    Lines arrive one at a time, never interleaved. Ctrl-C stops the commands, not bcome, and so does
    setting `stop` (`ui`'s logs pane, D56); a command stopped either way counts as having ended normally.
    Returns the exit codes in order.
    """
    def child_signals() -> None:
        signal.signal(signal.SIGINT, signal.SIG_DFL)

    lock = threading.Lock()

    def pump(index: int, process: subprocess.Popen[str]) -> None:
        assert process.stdout is not None
        for line in process.stdout:
            with lock:
                on_line(index, line.rstrip("\n"))

    processes: list[subprocess.Popen[str]] = []
    threads: list[threading.Thread] = []
    main = threading.current_thread() is threading.main_thread()  # bcome runs several clusters from threads
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN) if main else None
    try:
        for index, argv in enumerate(argvs):
            process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, errors="replace",
                                       preexec_fn=child_signals)
            processes.append(process)
            thread = threading.Thread(target=pump, args=(index, process), daemon=True)
            thread.start()
            threads.append(thread)
        stopped = False
        for thread in threads:
            while thread.is_alive():
                if stop is not None and stop.is_set() and not stopped:
                    stopped = True
                    for process in processes:
                        if process.poll() is None:
                            process.terminate()
                thread.join(0.1)
        codes = [process.wait() for process in processes]
        if stopped:
            codes = [0 if code == -signal.SIGTERM else code for code in codes]
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        if main:
            signal.signal(signal.SIGINT, previous)
    return [0 if code == -signal.SIGINT else code for code in codes]


class Kubectl:
    def __init__(
        self,
        settings: Settings,
        cluster: ClusterConfig,
        run: RunFn | None = None,
        call: CallFn = run_attached,
        popen: Callable[..., Any] = subprocess.Popen,
        pipe: PipeFn = run_piped,
        busy: BusyFn = quiet,
        streams: StreamsFn = run_streams,
    ) -> None:
        self.settings = settings
        self.cluster = cluster
        self._run = run or self._run_tracked  # tests pass their own; by default calls can be cancelled
        self._running: set[subprocess.Popen[str]] = set()
        self._call = call
        self._popen = popen
        self._pipe = pipe
        self._streams = streams
        self.busy = busy  # wraps each call bcome waits on, with a label of what it is waiting for
        self._registered = False
        self._lock = threading.Lock()
        self._lock_running = threading.Lock()

    @property
    def context(self) -> str:
        return f"bcome-{self.cluster.account_id}-{self.cluster.cluster_name}"

    def argv(self, args: list[str], namespace: str | None = None, timeout: bool = True) -> list[str]:
        argv = [self.settings.kubectl_bin, "--kubeconfig", str(self.settings.kubeconfig), "--context", self.context]
        if timeout:
            argv += ["--request-timeout", self.settings.request_timeout]
        if namespace:
            argv += ["-n", namespace]
        return argv + list(args)

    def get_json(self, args: list[str], namespace: str | None = None) -> dict[str, Any]:
        out = self.text([*args, "-o", "json"], namespace=namespace)
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            raise KubectlError(f"kubectl returned non-JSON output: {out[:120]!r}") from None
        return data if isinstance(data, dict) else {}

    def text(self, args: list[str], namespace: str | None = None, input: str | None = None) -> str:
        """Run kubectl and return stdout. `input` goes to its stdin and is never logged or put in argv."""
        self.ensure_registered()
        return self._capture(self.argv(args, namespace=namespace), input=input, label=_label("kubectl", args))

    def aws(self, args: list[str]) -> str:
        """Run the aws CLI with this environment's region and profile; returns stdout."""
        argv = [self.settings.aws_bin, *args, "--region", self.cluster.region]
        if self.cluster.profile:
            argv += ["--profile", self.cluster.profile]
        return self._capture(argv, label=_label("aws", args))

    def interactive(self, args: list[str], namespace: str | None = None) -> int:
        self.ensure_registered()
        argv = self.argv(args, namespace=namespace, timeout=False)
        log.debug("$ %s", shlex.join(argv))
        return self._call(argv)

    def piped(self, args: list[str], pipeline: str, namespace: str | None = None) -> tuple[int, int]:
        """Run kubectl on the terminal, its output piped through a local shell pipeline.

        Returns (kubectl's exit code, the pipeline's exit code).
        """
        self.ensure_registered()
        argv = self.argv(args, namespace=namespace, timeout=False)
        log.debug("$ %s | %s", shlex.join(argv), pipeline)
        return self._pipe(argv, pipeline)

    def stream(self, arg_lists: list[list[str]], on_line: LineFn, namespace: str | None = None,
               stop: threading.Event | None = None) -> list[int]:
        """Run one kubectl for each argument list, all at once (logs of several pods).

        Every output line goes to on_line(index, line). Returns the exit codes in order.
        """
        self.ensure_registered()
        argvs = [self.argv(args, namespace=namespace, timeout=False) for args in arg_lists]
        for argv in argvs:
            log.debug("$ %s &", shlex.join(argv))
        return self._streams(argvs, on_line, stop=stop)

    def helm(self, args: list[str], namespace: str | None = None, pipeline: str | None = None) -> tuple[int, int]:
        """Run helm on the terminal against this cluster, through the same kubeconfig and context as kubectl.

        Returns (helm's exit code, the pipeline's exit code, 0 without one).
        """
        self.ensure_registered()
        argv = self._helm_argv(args, namespace)
        log.debug("$ %s%s", shlex.join(argv), f" | {pipeline}" if pipeline else "")
        try:
            return (self._call(argv), 0) if pipeline is None else self._pipe(argv, pipeline)
        except (FileNotFoundError, ConfigError):
            raise ConfigError(
                f"'{argv[0]}' not found on PATH",
                hint="Install Helm 3, or set helm_bin in bcome/bcome-eks.yml.",
            ) from None

    def _helm_argv(self, args: list[str], namespace: str | None) -> list[str]:
        argv = [self.settings.helm_bin, "--kubeconfig", str(self.settings.kubeconfig), "--kube-context", self.context]
        if namespace:
            argv += ["--namespace", namespace]
        return argv + list(args)

    def captured(self, tool: str, args: list[str], on_line: Callable[[str], None], namespace: str | None = None,
                 pipeline: str | None = None, stop: threading.Event | None = None) -> int:
        """Run kubectl or helm with its output (and errors) handed over line by line instead of drawn on the
        terminal: `ui`'s panes (D57). A pipeline runs through the local shell, as in the tool shells.
        Returns the exit code: the pipeline's last command's when there is one."""
        self.ensure_registered()
        argv = self._helm_argv(args, namespace) if tool == "helm" else self.argv(args, namespace=namespace,
                                                                                  timeout=False)
        if pipeline is not None:
            argv = ["/bin/sh", "-c", f"{shlex.join(argv)} | {pipeline}"]
        log.debug("$ %s", shlex.join(argv))
        try:
            return self._streams([argv], lambda index, line: on_line(line), stop=stop)[0]
        except FileNotFoundError:
            raise ConfigError(f"'{argv[0]}' not found on PATH",
                              hint=f"Install it, or set {tool}_bin in bcome/bcome-eks.yml.") from None

    def spawn(self, args: list[str], namespace: str | None = None) -> Any:
        """Start a long-running kubectl (e.g. port-forward) in the background; stderr is kept for errors."""
        self.ensure_registered()
        argv = self.argv(args, namespace=namespace, timeout=False)
        log.debug("$ %s &", shlex.join(argv))
        return self._popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    def login(self) -> int:
        if not self.cluster.profile:
            raise ConfigError(
                f"Environment '{self.cluster.key}' has no 'profile' in networks.yml",
                hint="Add the AWS SSO profile to log in with.",
            )
        self._registered = False
        return self._call([self.settings.aws_bin, "sso", "login", "--profile", sso_profile(self.cluster.profile)])

    def ensure_registered(self) -> None:
        with self._lock:
            if self._registered:
                return
            contexts = self._capture(
                [self.settings.kubectl_bin, "config", "get-contexts", "-o", "name",
                 "--kubeconfig", str(self.settings.kubeconfig)],
                check=False, label="kubectl config get-contexts",
            )
            if self.context not in contexts.split():
                argv = [self.settings.aws_bin, "eks", "update-kubeconfig",
                        "--name", self.cluster.cluster_name, "--region", self.cluster.region,
                        "--kubeconfig", str(self.settings.kubeconfig), "--alias", self.context]
                if self.cluster.profile:
                    argv += ["--profile", self.cluster.profile]
                self._capture(argv, label="aws eks update-kubeconfig")
            self._registered = True

    def _run_tracked(self, argv: list[str], *, capture_output: bool, text: bool, timeout: float,
                     input: str | None = None) -> subprocess.CompletedProcess[str]:
        """subprocess.run, but remembering the process so `cancel` can kill it."""
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE if input is not None else None,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        with self._lock_running:
            self._running.add(proc)
        try:
            out, err = proc.communicate(input=input, timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        finally:
            with self._lock_running:
                self._running.discard(proc)
        return subprocess.CompletedProcess(argv, proc.returncode, out, err)

    def cancel(self) -> None:
        """Kill the calls this environment is waiting on: a command gave up on it (D50)."""
        with self._lock_running:
            running = list(self._running)
        for proc in running:
            proc.kill()

    def _capture(self, argv: list[str], check: bool = True, input: str | None = None, label: str = "") -> str:
        log.debug("$ %s", shlex.join(argv))
        # Only the main thread may draw: Tab completion asks the cluster from a thread while the prompt is up.
        announce = self.busy if threading.current_thread() is threading.main_thread() else quiet
        try:
            with announce(f"{self.cluster.name} · {label}"):
                result = self._run(argv, capture_output=True, text=True, timeout=PROCESS_TIMEOUT_SECONDS,
                                   input=input)
        except FileNotFoundError:
            raise ConfigError(
                f"'{argv[0]}' not found on PATH",
                hint="Install it, or set kubectl_bin / aws_bin in bcome/bcome.yml.",
            ) from None
        except subprocess.TimeoutExpired:
            raise NetworkError(
                f"'{argv[0]}' did not respond within {PROCESS_TIMEOUT_SECONDS}s",
                hint="Check your VPN or network.",
            ) from None
        log.debug("exit=%s", result.returncode)
        if check and result.returncode != 0:
            raise classify(result.stderr or "", self.cluster.profile)
        return result.stdout or ""
