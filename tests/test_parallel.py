from __future__ import annotations

import threading
import time

import pytest

from bcome.errors import KubectlError
from bcome.parallel import within


class TestWithin:
    def test_what_finished_what_failed_and_what_ran_out_of_time(self) -> None:
        release = threading.Event()

        def work(item: str) -> str:
            if item == "slow":
                release.wait(5)
                return "late"
            if item == "bad":
                raise KubectlError("boom")
            return item.upper()
        started = time.monotonic()
        results, errors, late = within(["a", "bad", "slow", "b"], work, workers=4, seconds=0.3)
        release.set()
        assert time.monotonic() - started < 2
        assert results == {"a": "A", "b": "B"}
        assert [e.message for e in errors.values()] == ["boom"] and list(errors) == ["bad"]
        assert late == ["slow"]

    def test_a_bug_is_not_hidden(self) -> None:
        def work(item: str) -> str:
            raise ValueError("bug")
        with pytest.raises(ValueError):
            within(["a"], work, workers=1, seconds=1)

    def test_nothing_to_do(self) -> None:
        assert within([], str, workers=4, seconds=1) == ({}, {}, [])
