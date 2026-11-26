"""Reusable contract suite for ``WorkItemProvider``.

Any adapter runs this suite unchanged by subclassing ``ProviderContract`` and
supplying a ``provider`` fixture seeded with ``CONTRACT_ITEM``.
"""

from __future__ import annotations

import pytest

from greenhouses.core.domain.errors import StaleWorkItem, SupersededPublication
from greenhouses.core.domain.identity import AutomationId
from greenhouses.core.domain.publication import Publication
from greenhouses.core.domain.work_item import Revision, WorkItem
from greenhouses.core.ports.provider import WorkItemProvider

CONTRACT_ITEM = WorkItem(
    item_id="contract-item",
    title="Contract item",
    state="open",
    labels=("contract",),
    body="body",
)


def _publication(
    expected_revision: Revision, item_id: str = CONTRACT_ITEM.item_id, fence: int = 1
) -> Publication:
    return Publication(
        fence=fence,
        automation=AutomationId("contract"),
        item_id=item_id,
        expected_revision=expected_revision,
        artifact_id="artifact-1",
        summary="summary",
    )


class ProviderContract:
    """Behaviours every provider adapter must have."""

    @pytest.fixture
    def provider(self) -> WorkItemProvider:
        raise NotImplementedError("a provider adapter must supply its implementation")

    def test_reads_the_seeded_item(self, provider: WorkItemProvider) -> None:
        item = provider.read(CONTRACT_ITEM.item_id)
        assert item == CONTRACT_ITEM
        assert item is not None
        assert item.revision == CONTRACT_ITEM.revision

    def test_reads_a_missing_item_as_none(self, provider: WorkItemProvider) -> None:
        assert provider.read("absent-item") is None

    def test_publish_performs_the_effect_and_receipts_it(self, provider: WorkItemProvider) -> None:
        receipt = provider.publish(_publication(CONTRACT_ITEM.revision))

        assert receipt.item_id == CONTRACT_ITEM.item_id
        assert receipt.revision == CONTRACT_ITEM.revision
        assert receipt.artifact_id == "artifact-1"

    def test_publish_rejects_a_stale_revision(self, provider: WorkItemProvider) -> None:
        publication = _publication(Revision("not-the-current-revision"))

        with pytest.raises(StaleWorkItem):
            provider.publish(publication)

    def test_publish_rejects_an_absent_item(self, provider: WorkItemProvider) -> None:
        publication = _publication(CONTRACT_ITEM.revision, item_id="absent-item")

        with pytest.raises(StaleWorkItem):
            provider.publish(publication)

    def test_publish_rejects_a_superseded_fence(self, provider: WorkItemProvider) -> None:
        """A holder that lost its lease cannot publish once a higher token was accepted.

        The token check runs before the revision check: a moved revision must not hide that the
        token was already superseded, because that is what tells the caller its lease is gone.
        """
        provider.publish(_publication(CONTRACT_ITEM.revision, fence=2))
        superseded = _publication(CONTRACT_ITEM.revision, fence=1)

        with pytest.raises(SupersededPublication):
            provider.publish(superseded)

    @pytest.mark.parametrize("fence", [0, -5])
    def test_publish_rejects_a_token_no_lease_could_issue(
        self, provider: WorkItemProvider, fence: int
    ) -> None:
        """Even with nothing accepted yet, a token that no lease could issue is refused.

        This is the edge of the guarantee: with no higher token there is nothing to compare against,
        so the only defence left is requiring a token a lease could have produced. It does not close
        the window, it narrows it.
        """
        refused = _publication(CONTRACT_ITEM.revision, fence=fence)

        with pytest.raises(SupersededPublication):
            provider.publish(refused)
