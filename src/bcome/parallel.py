"""Work on several environments at once without waiting for one that doesn't answer."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any, Callable, Hashable, Sequence, TypeVar

from bcome.errors import BcomeError, NetworkError

Item = TypeVar("Item", bound=Hashable)
Result = TypeVar("Result")


def within(items: Sequence[Item], work: Callable[[Item], Result], workers: int,
           seconds: float) -> tuple[dict[Item, Result], dict[Item, BcomeError], list[Item]]:
    """Run `work` on each item in parallel for at most `seconds`. Returns what finished, what failed with a
    BcomeError, and what was still running, in the items' order. Anything still running is left to finish on
    its own: the caller cancels it (`Kubectl.cancel`). Any other exception is a bug, and is raised."""
    if not items:
        return {}, {}, []
    pool = ThreadPoolExecutor(max_workers=max(1, min(workers, len(items))), thread_name_prefix="bcome")
    futures = {pool.submit(work, item): item for item in items}
    _, pending = wait(futures, timeout=seconds)
    pool.shutdown(wait=False, cancel_futures=True)
    results: dict[Item, Result] = {}
    errors: dict[Item, BcomeError] = {}
    late: list[Item] = []
    for future, item in futures.items():
        if future in pending:
            late.append(item)
            continue
        try:
            results[item] = future.result()
        except BcomeError as exc:
            errors[item] = exc
    return results, errors, late


def too_slow(node: Any, seconds: float) -> NetworkError:
    """The error for an environment that didn't answer in time; its calls are cancelled."""
    cluster = getattr(node, "cluster_node", None)
    env = cluster.path.lstrip("/") if cluster is not None else node.path
    backend = getattr(cluster, "backend", None)
    cancel = getattr(backend, "cancel", None)
    if callable(cancel):
        cancel()
    return NetworkError(f"{env} didn't answer within {seconds:g}s, so it was skipped",
                        hint=f"Check the VPN, or log in: bcome {env} login. "
                             "environment_timeout in bcome-eks.yml sets how long to wait.")

