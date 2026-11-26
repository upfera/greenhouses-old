"""The provider boundary: work-item reads and privileged publication.

A provider owns the external system. A run reads through it and publishes
through it; an execution never publishes directly. The provider is the trusted
boundary that performs the side effect, after a run has validated its result.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from greenhouses.core.domain.publication import Publication, PublicationReceipt
from greenhouses.core.domain.work_item import WorkItem


@runtime_checkable
class WorkItemProvider(Protocol):
    """Reads work items and publishes results.

    Publication is fenced. The provider records the highest token it has accepted for an item and
    refuses anything lower, so a holder that lost its lease cannot publish after a newer holder has.

    The guarantee is only as strong as what the provider has already accepted. A token of zero or
    below is refused outright, because no lease can issue one. Before any token has been accepted
    there is nothing to compare against, so a positive yet stale token still passes. That window is
    acknowledged, not closed: closing it needs the provider to know the lease store's token, which
    would make the trusted boundary depend on the lease store.
    """

    def read(self, item_id: str) -> WorkItem | None:
        """Return the current item, or ``None`` when it does not exist."""
        ...

    def publish(self, publication: Publication) -> PublicationReceipt:
        """Perform the privileged publication.

        Raises:
            StaleWorkItem: the item moved away from the revision the result was validated against,
                so publishing would overwrite a change the result never saw.
            SupersededPublication: a higher fencing token was already accepted for the item, which
                means this publication comes from a holder that lost its lease, or the token is not
                one a lease could have issued at all (``fence <= 0``). Either way nothing was
                published, and the caller should treat its lease as gone.
        """
        ...
