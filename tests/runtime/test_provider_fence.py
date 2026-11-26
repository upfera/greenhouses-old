"""Fencing: a superseded lease holder cannot publish after a higher fence was accepted."""

from __future__ import annotations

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

    with pytest.raises(SupersededPublication):
        provider.publish(_publication(item.item_id, item.revision, fence=4))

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

    with pytest.raises(SupersededPublication):
        provider.publish(_publication(item.item_id, moved.revision, fence=4))
