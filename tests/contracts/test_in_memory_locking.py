"""The in-memory stores wait for their lock.

A reusabable contract cannot reach into an adapter's internals, and a stress loop depends on
scheduling, so the guarantee is asserted here: the test holds the lock, a second thread calls an
operation, and the test asserts it blocks until the lock is released and then completes. This fails
against an unlocked store deterministically, on any machine.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from state_contract import contract_record

from greenhouses.fakes.state import InMemoryLeaseStore, InMemoryRunStateStore

_ITEM = "locking-item"
_TTL = timedelta(seconds=60)
_T0 = datetime(2026, 1, 1, tzinfo=UTC)
_BLOCKED_FOR = 0.3
_COMPLETES_WITHIN = 5.0


def _assert_waits_for_the_lock(store: object, operation: Callable[[], object]) -> None:
    lock = store._lock  # noqa: SLF001 - holding the lock is the point of this test
    finished = threading.Event()

    def attempt() -> None:
        operation()
        finished.set()

    lock.acquire()
    try:
        worker = threading.Thread(target=attempt)
        worker.start()
        assert not finished.wait(_BLOCKED_FOR), "the operation did not wait for the lock"
    finally:
        lock.release()

    assert finished.wait(_COMPLETES_WITHIN), "the operation did not finish after the release"
    worker.join()


def test_begin_waits_for_the_lock() -> None:
    store = InMemoryRunStateStore()

    _assert_waits_for_the_lock(store, lambda: store.begin(contract_record()))


def test_put_waits_for_the_lock() -> None:
    store = InMemoryRunStateStore()

    _assert_waits_for_the_lock(store, lambda: store.put(contract_record()))


def test_acquire_waits_for_the_lock() -> None:
    leases = InMemoryLeaseStore()

    _assert_waits_for_the_lock(leases, lambda: leases.acquire(_ITEM, "run-a", _TTL, _T0))


def test_release_waits_for_the_lock() -> None:
    leases = InMemoryLeaseStore()
    lease = leases.acquire(_ITEM, "run-a", _TTL, _T0)
    assert lease is not None

    _assert_waits_for_the_lock(leases, lambda: leases.release(lease))
