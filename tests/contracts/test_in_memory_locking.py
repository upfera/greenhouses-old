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
_REACHED_WITHIN = 5.0
_BLOCKED_FOR = 0.3
_COMPLETES_WITHIN = 5.0


def _assert_waits_for_the_lock(store: object, operation: Callable[[], object]) -> None:
    """Prove the operation waits for the lock, without inferring it from a bare timeout.

    A worker that had not been scheduled yet would let an unlocked store pass an assertion based on
    a timeout alone. So the worker announces that it is running and about to call, the test waits
    for that announcement, and only then asserts that the operation has not completed. Both halves
    are needed: the handshake establishes that the call is imminent, and the assertion establishes
    that the lock, not the scheduler, is what stops it.
    """
    lock = store._lock  # noqa: SLF001 - holding the lock is the point of this test
    reached = threading.Event()
    finished = threading.Event()

    def attempt() -> None:
        reached.set()
        operation()
        finished.set()

    lock.acquire()
    try:
        worker = threading.Thread(target=attempt)
        worker.start()
        assert reached.wait(_REACHED_WITHIN), "the worker never started"
        assert not finished.wait(_BLOCKED_FOR), "the operation completed while the lock was held"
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


def test_get_waits_for_the_lock() -> None:
    """Reading is part of the same discipline, not an exemption from it."""
    store = InMemoryRunStateStore()
    store.put(contract_record())

    _assert_waits_for_the_lock(store, lambda: store.get("trigger-1"))


def test_last_sequence_waits_for_the_lock() -> None:
    store = InMemoryRunStateStore()
    store.put(contract_record())

    _assert_waits_for_the_lock(store, lambda: store.last_sequence(_ITEM))


def test_is_current_waits_for_the_lock() -> None:
    leases = InMemoryLeaseStore()
    lease = leases.acquire(_ITEM, "run-a", _TTL, _T0)
    assert lease is not None

    _assert_waits_for_the_lock(leases, lambda: leases.is_current(lease, _T0))
