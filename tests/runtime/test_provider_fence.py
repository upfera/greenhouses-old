"""Fencing: a superseded lease holder cannot publish after a higher fence was accepted."""

from __future__ import annotations

import threading
from dataclasses import replace

import pytest
from support import build_harness, default_item, deliver

from greenhouses.core.domain.errors import SupersededPublication
from greenhouses.core.domain.identity import AutomationId
from greenhouses.core.domain.lifecycle import Finalization
from greenhouses.core.domain.publication import Publication
from greenhouses.core.domain.work_item import Revision
from greenhouses.fakes.provider import InMemoryProvider


def _publication(item_id: str, revision: Revision, fence: int) -> Publication:
    return Publication(
        automation=AutomationId("test-automation"),
        item_id=item_id,
        expected_revision=revision,
        artifact_id="artifact-b",
        summary="published by the newer holder",
        fence=fence,
    )


def test_a_late_publication_with_a_superseded_fence_is_rejected() -> None:
    """Run B holds fence 2 and publishes; run A then arrives with fence 1 and must be refused.

    A's own lease check cannot catch this in every window: A may pass it before B publishes and
    reach the provider afterwards. The provider is the backstop, and it can only refuse an old
    token once it has accepted a higher one, which is exactly what this pins.
    """
    item = default_item()
    provider = InMemoryProvider([item])
    provider.publish(_publication(item.item_id, item.revision, fence=2))

    harness = build_harness(provider=provider)

    delivered = deliver(harness)

    assert delivered.finalization is Finalization.LEASE_LOST
    assert len(provider.publications) == 1
    assert provider.publications[0].fence == 2
    assert provider.read(item.item_id) is not None


def test_the_provider_refuses_a_superseded_fence_directly() -> None:
    item = default_item()
    provider = InMemoryProvider([item])
    provider.publish(_publication(item.item_id, item.revision, fence=5))
    superseded = _publication(item.item_id, item.revision, fence=4)

    with pytest.raises(SupersededPublication):
        provider.publish(superseded)

    assert len(provider.publications) == 1


def test_a_superseded_fence_is_reported_before_a_stale_revision() -> None:
    """A stale revision must not hide that the token was already superseded.

    Both checks fail here, and the caller learns the sharper of the two: an accepted publication
    with a higher fence is a fact, while the moved revision may be its consequence.
    """
    item = default_item()
    moved = replace(item, body="moved after the newer holder published")
    provider = InMemoryProvider([item])
    provider.publish(_publication(item.item_id, item.revision, fence=5))
    both_wrong = _publication(item.item_id, moved.revision, fence=4)

    with pytest.raises(SupersededPublication):
        provider.publish(both_wrong)


@pytest.mark.parametrize("fence", [0, -5])
def test_a_non_positive_fence_is_refused_even_by_an_empty_provider(fence: int) -> None:
    """A provider with nothing accepted yet still refuses a token no lease could have issued.

    This is the boundary of what fencing can promise: with no higher token accepted there is nothing
    to compare against, so the only defence left is requiring a token a lease could have produced.
    """
    item = default_item()
    provider = InMemoryProvider([item])
    refused = _publication(item.item_id, item.revision, fence=fence)

    with pytest.raises(SupersededPublication):
        provider.publish(refused)


def test_publications_are_serialized_so_two_cannot_both_be_accepted() -> None:
    """Comparing the token and recording the publication are one step.

    A worker that reaches `publish` while the lock is held must wait. Without that, two holders
    could each read the same highest token and both be accepted, which is the race fencing stops.
    """
    item = default_item()
    provider = InMemoryProvider([item])
    reached = threading.Event()
    finished = threading.Event()

    def attempt() -> None:
        reached.set()
        provider.publish(_publication(item.item_id, item.revision, fence=1))
        finished.set()

    provider._lock.acquire()  # noqa: SLF001 - holding the lock is the point of this test
    try:
        worker = threading.Thread(target=attempt)
        worker.start()
        assert reached.wait(5.0), "the worker never started"
        assert not finished.wait(0.3), "the publication completed while the lock was held"
    finally:
        provider._lock.release()

    assert finished.wait(5.0), "the publication did not finish after the release"
    worker.join()
    assert len(provider.publications) == 1
