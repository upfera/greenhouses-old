"""Failure at every step persists a defined final state and releases the lease."""

from __future__ import annotations

from datetime import timedelta

import pytest
from support import (
    CAPABILITY,
    CONTROL_PLANE_SECRET,
    CONTROL_PLANE_SECRET_VALUE,
    EPOCH,
    EXECUTION_SECRET,
    EXECUTION_SECRET_VALUE,
    ClockAdvancingExecutor,
    CrashingExecutor,
    FailingExecutor,
    Harness,
    MutatingProvider,
    NeverFinishingExecutor,
    RogueExecutor,
    build_harness,
    default_definition,
    default_item,
    deliver,
    moved_item,
)

from greenhouses.core.domain.errors import ExecutionFailed
from greenhouses.core.domain.execution import ExecutionOutput, ExecutionRequest, ExecutionState
from greenhouses.core.domain.identity import AutomationId
from greenhouses.core.domain.lifecycle import Finalization, RunRecord, RunState
from greenhouses.core.domain.secrets import Capability, SecretScope
from greenhouses.core.ports.state import Lease
from greenhouses.fakes.clock import ManualClock
from greenhouses.fakes.executor import InMemoryExecutor
from greenhouses.fakes.secrets import InMemorySecretStore
from greenhouses.fakes.state import InMemoryLeaseStore, InMemoryRunStateStore
from greenhouses.roles.synthetic import SyntheticRole


def _assert_finalized(record: RunRecord, outcome: Finalization) -> None:
    assert record.state is RunState.FINALIZED
    assert record.finalization is outcome
    assert not record.history or record.history[-1] is RunState.FINALIZED


def _assert_lease_released(harness: Harness) -> None:
    probe = harness.leases.acquire(
        harness.item_id, "probe", timedelta(seconds=60), harness.clock.now()
    )
    assert probe is not None, "the run did not release its lease"
    harness.leases.release(probe)


def test_an_unknown_automation_fails() -> None:
    harness = build_harness()

    record = deliver(harness, automation=AutomationId("absent"))

    _assert_finalized(record, Finalization.FAILED)
    assert harness.provider.publications == []


def test_an_unsupported_configuration_version_fails() -> None:
    harness = build_harness(definition=default_definition(configuration_version="99"))

    record = deliver(harness)

    _assert_finalized(record, Finalization.FAILED)
    assert harness.provider.publications == []


def test_a_missing_work_item_fails() -> None:
    harness = build_harness()

    record = deliver(harness, item_id="absent-item")

    _assert_finalized(record, Finalization.FAILED)
    assert harness.provider.publications == []


def test_a_lease_held_by_another_run_denies_the_run() -> None:
    harness = build_harness()
    held = harness.leases.acquire(
        harness.item_id, "other-run", timedelta(seconds=60), harness.clock.now()
    )
    assert held is not None

    record = deliver(harness)

    _assert_finalized(record, Finalization.DENIED)
    assert harness.provider.publications == []


def test_an_unsupported_permission_scope_denies_the_grant() -> None:
    definition = default_definition(
        capabilities=(
            Capability(CAPABILITY, secret="supervisor-secret", scope=SecretScope.CONTROL_PLANE),
        )
    )
    harness = build_harness(definition=definition)

    record = deliver(harness)

    _assert_finalized(record, Finalization.DENIED)
    assert harness.provider.publications == []
    _assert_lease_released(harness)


def test_an_executor_failure_is_finalized_and_the_lease_released() -> None:
    harness = build_harness(executor=FailingExecutor())

    record = deliver(harness)

    _assert_finalized(record, Finalization.FAILED)
    assert harness.provider.publications == []
    _assert_lease_released(harness)


def test_an_execution_that_never_finishes_is_stopped_and_fails() -> None:
    executor = NeverFinishingExecutor()
    harness = build_harness(executor=executor)

    record = deliver(harness)

    _assert_finalized(record, Finalization.FAILED)
    assert executor.stopped == ["never"]
    assert harness.provider.publications == []
    _assert_lease_released(harness)


def test_an_unexpected_port_error_fails_closed_and_records_the_message() -> None:
    harness = build_harness(executor=CrashingExecutor())

    record = deliver(harness)

    _assert_finalized(record, Finalization.FAILED)
    assert "RuntimeError" in record.detail
    assert "misbehaved" in record.detail
    assert harness.provider.publications == []
    _assert_lease_released(harness)


def test_a_result_for_another_work_item_is_rejected() -> None:
    harness = build_harness(executor=RogueExecutor("somewhere-else"))

    record = deliver(harness)

    _assert_finalized(record, Finalization.FAILED)
    assert harness.provider.publications == []


def test_a_work_item_that_changed_during_the_run_is_not_published() -> None:
    provider = MutatingProvider([default_item()], moved_item(), after_read=1)
    harness = build_harness(provider=provider)

    record = deliver(harness)

    _assert_finalized(record, Finalization.STALE)
    assert harness.provider.publications == []
    _assert_lease_released(harness)


def test_a_publication_rejected_by_the_provider_is_stale() -> None:
    provider = MutatingProvider([default_item()], moved_item(), after_read=2)
    harness = build_harness(provider=provider)

    record = deliver(harness)

    _assert_finalized(record, Finalization.STALE)
    assert harness.provider.publications == []


def test_a_lease_that_expires_during_the_run_cannot_publish() -> None:
    clock = ManualClock(EPOCH)
    inner = InMemoryExecutor(SyntheticRole())
    executor = ClockAdvancingExecutor(inner, clock, timedelta(seconds=61))
    harness = build_harness(clock=clock, executor=executor)

    record = deliver(harness)

    _assert_finalized(record, Finalization.LEASE_LOST)
    assert harness.provider.publications == []
    _assert_lease_released(harness)


class FailingPollExecutor:
    """Raises while polling, after the execution has started."""

    def __init__(self) -> None:
        self.stopped: list[str] = []

    def start(self, request: ExecutionRequest) -> str:
        return "failing-poll"

    def poll(self, execution_id: str) -> ExecutionState:
        raise ExecutionFailed("polling failed")

    def result(self, execution_id: str) -> ExecutionOutput:
        raise AssertionError("a failed execution has no result")

    def stop(self, execution_id: str) -> None:
        self.stopped.append(execution_id)


def test_an_execution_is_stopped_when_polling_fails() -> None:
    executor = FailingPollExecutor()
    harness = build_harness(executor=executor)

    record = deliver(harness)

    assert record.finalization is Finalization.FAILED
    assert executor.stopped == ["failing-poll"]


def test_the_history_contains_executing_when_the_executor_fails() -> None:
    """Step 7 must be visible in the history exactly when it did not succeed."""
    harness = build_harness(executor=CrashingExecutor())

    record = deliver(harness)

    assert record.finalization is Finalization.FAILED
    assert RunState.EXECUTING in record.history
    assert record.history[-1] is RunState.FINALIZED


class FailingReleaseLeases(InMemoryLeaseStore):
    """A lease store that refuses to release, as a broken or partitioned one would."""

    def release(self, lease: Lease) -> None:
        raise RuntimeError("the lease store refuses to release")


def test_a_release_failure_does_not_replace_the_run_outcome() -> None:
    """Releasing the lease is cleanup; it must not change what the run did."""
    harness = build_harness(leases=FailingReleaseLeases())

    record = deliver(harness)

    assert record.finalization is Finalization.PUBLISHED
    assert record.detail == "published"


def test_a_release_failure_does_not_mask_the_original_error() -> None:
    """A broken cleanup must not hide why the run failed in the first place."""
    harness = build_harness(leases=FailingReleaseLeases(), executor=CrashingExecutor())

    record = deliver(harness)

    assert record.finalization is Finalization.FAILED
    assert "RuntimeError" in record.detail
    assert "refuses to release" not in record.detail


def test_a_release_failure_is_recorded_without_changing_the_outcome() -> None:
    """A lease left behind must be visible somewhere durable, not silently dropped."""
    harness = build_harness(leases=FailingReleaseLeases())

    delivered = deliver(harness)

    assert delivered.finalization is Finalization.PUBLISHED
    assert delivered.detail == "published"
    stored = harness.runs.get(delivered.trigger_id)
    assert stored is not None
    assert stored.finalization is Finalization.PUBLISHED
    assert "refuses to release" in stored.detail


def test_a_release_failure_joins_the_original_error_instead_of_replacing_it() -> None:
    harness = build_harness(leases=FailingReleaseLeases(), executor=CrashingExecutor())

    delivered = deliver(harness)

    assert delivered.finalization is Finalization.FAILED
    assert "a port misbehaved" in delivered.detail
    assert "refuses to release" not in delivered.detail
    stored = harness.runs.get(delivered.trigger_id)
    assert stored is not None
    assert "a port misbehaved" in stored.detail
    assert "refuses to release" in stored.detail


class FailsAtFinalization(InMemoryRunStateStore):
    """Writes succeed until the record is finalized, which is when the store dies."""

    def put(self, record: RunRecord) -> None:
        if record.state is RunState.FINALIZED:
            raise RuntimeError("the store failed at finalization")
        return super().put(record)


class FailsOnlyOnTheCleanupNote(InMemoryRunStateStore):
    """Fails only when the cleanup note is written, after the outcome is durable."""

    def put(self, record: RunRecord) -> None:
        if record.detail and "cleanup:" in record.detail:
            raise RuntimeError("the store refuses the note")
        return super().put(record)


def test_cleanup_on_a_run_that_never_finalized_adds_no_note() -> None:
    """Nothing durable holds the outcome, so there is nothing to annotate.

    This is the mid-flight gap: the store that was supposed to write the finalization failed, and
    cleanup cannot repair a record the store never accepted.
    """
    harness = build_harness(leases=FailingReleaseLeases())
    # The harness does not expose the run-state store, and this test needs one that fails.
    harness.service._runs = FailsAtFinalization()

    with pytest.raises(RuntimeError, match="failed at finalization"):
        deliver(harness)


def test_a_store_that_refuses_the_note_leaves_the_outcome_alone() -> None:
    """A note is best effort: failing to write it must not undo the recorded outcome."""
    harness = build_harness(leases=FailingReleaseLeases())
    harness.service._runs = FailsOnlyOnTheCleanupNote()

    delivered = deliver(harness)

    assert delivered.finalization is Finalization.PUBLISHED
    assert delivered.detail == "published"


class FailsOnPublishedWrite(InMemoryRunStateStore):
    """The publication succeeds, but the PUBLISHED state cannot be stored."""

    def put(self, record: RunRecord) -> None:
        if record.state is RunState.PUBLISHED:
            raise RuntimeError("the store failed on the PUBLISHED write")
        return super().put(record)


def test_a_published_write_failure_reports_failed_and_publishes_once() -> None:
    """See ADR 0001: the outcome is `failed`, and idempotency still holds.

    A run must not claim a state it failed to store. The artifact is already with the provider, so
    the record says `failed` beside something that exists; the detail names the store failure, which
    is what distinguishes it. A re-delivery returns the recorded outcome without publishing again,
    so the guarantee stays at most one publication.
    """
    harness = build_harness()
    harness.service._runs = FailsOnPublishedWrite()

    delivered = deliver(harness)

    assert delivered.finalization is Finalization.FAILED
    assert "PUBLISHED write" in delivered.detail
    assert len(harness.provider.publications) == 1

    again = deliver(harness)

    assert again.finalization is Finalization.FAILED
    assert len(harness.provider.publications) == 1


class BrokenScrubSecretStore(InMemorySecretStore):
    """Resolves the same secrets as the default store, but cannot redact."""

    def scrub(self, text: str) -> str:
        raise RuntimeError("scrub is broken")


def test_a_scrub_failure_does_not_escape_or_lose_the_record() -> None:
    """See ADR 0001: a detail is diagnostics, and diagnostics must not cost the record.

    `_detail` runs inside the handler for a failure, so a redaction that raises there replaces the
    error being reported and takes the finalization with it: the caller gets an exception, and the
    store keeps a record that never finished. The secret store resolves what the grant needs, so the
    run reaches the executor and the only thing broken is redaction.
    """
    harness = build_harness(
        executor=FailingExecutor(),
        secrets=BrokenScrubSecretStore(
            {
                EXECUTION_SECRET: EXECUTION_SECRET_VALUE,
                CONTROL_PLANE_SECRET: CONTROL_PLANE_SECRET_VALUE,
            }
        ),
    )

    delivered = deliver(harness)

    assert delivered.finalization is Finalization.FAILED
    assert delivered.detail == "ExecutionFailed"
    stored = harness.runs.get(delivered.trigger_id)
    assert stored is not None
    assert stored.finalization is Finalization.FAILED


class FailsOnceOnLastSequence(InMemoryRunStateStore):
    """Fails the ordering check once, then recovers: a store that comes back."""

    def __init__(self) -> None:
        super().__init__()
        self.remaining = 1

    def last_sequence(self, item_id: str) -> int:
        if self.remaining:
            self.remaining -= 1
            raise RuntimeError("the store is unavailable")
        return super().last_sequence(item_id)


def test_a_failing_ordering_check_finalizes_instead_of_stranding_the_trigger() -> None:
    """See ADR 0001: the ordering check runs inside the flow's failure handling.

    A store that fails the check must not leave a record that never finalizes. The trigger would
    stay at `received`, and every later delivery would return that unfinished record without a
    single publication ever being attempted - stuck with a store that has recovered and would work.
    """
    harness = build_harness()
    harness.service._runs = FailsOnceOnLastSequence()

    first = deliver(harness)

    assert first.finalization is Finalization.FAILED
    assert first.state is RunState.FINALIZED

    again = deliver(harness)

    assert again.trigger_id == first.trigger_id
    assert again.finalization is Finalization.FAILED
    assert again.state is RunState.FINALIZED
    assert harness.provider.publications == []


class RunsANewerTriggerWhileAcquiring(InMemoryLeaseStore):
    """Lets a newer trigger finish from inside the first `acquire`, then delegates.

    This is the race the ordering check has to survive: nothing newer existed when the older trigger
    started, and a newer one completes before that run has taken its lease.
    """

    def __init__(self) -> None:
        super().__init__()
        self.harness: Harness | None = None
        self.fired = False

    def acquire(self, item_id, run_id, ttl, now):
        if not self.fired and self.harness is not None:
            self.fired = True
            deliver(self.harness, sequence=2)
        return super().acquire(item_id, run_id, ttl, now)


def test_a_newer_trigger_finishing_during_acquire_supersedes_the_older_one() -> None:
    """See ADR 0001: the ordering check is re-read after the lease is taken.

    The first check runs before the lease, so a newer trigger that completes in between is invisible
    to it. Without a second check, the older run publishes on top of the newer result and the item
    carries two publications.
    """
    harness = build_harness()
    leases = RunsANewerTriggerWhileAcquiring()
    harness.service._leases = leases
    leases.harness = harness

    delivered = deliver(harness, sequence=1)

    assert delivered.finalization is Finalization.SUPERSEDED
    assert len(harness.provider.publications) == 1
    probe = leases.acquire(harness.item_id, "probe", timedelta(seconds=1), harness.clock.now())
    assert probe is not None, "the superseded run must not leave its lease held"


class FailsOnGet(InMemoryRunStateStore):
    """Refuses to read, like a store that has gone away."""

    def get(self, trigger_id: str) -> RunRecord | None:
        raise RuntimeError("the store is unavailable")


def test_a_cleanup_note_never_takes_a_published_run_with_it() -> None:
    """See ADR 0001: annotating a cleanup failure is best effort from end to end.

    The outcome was decided before the lease was released, so a store that cannot even be read
    while the note is written must not turn a published run into an exception. Recording the note
    needs the stored record; failing to get it loses the note, not the outcome.
    """
    harness = build_harness()
    harness.service._leases = FailingReleaseLeases()
    harness.service._runs = FailsOnGet()

    delivered = deliver(harness)

    assert delivered.finalization is Finalization.PUBLISHED
    assert len(harness.provider.publications) == 1
