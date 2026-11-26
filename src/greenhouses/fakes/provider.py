"""An in-memory work-item provider."""

from __future__ import annotations

import threading
from collections.abc import Iterable

from greenhouses.core.domain.errors import StaleWorkItem, SupersededPublication
from greenhouses.core.domain.publication import Publication, PublicationReceipt
from greenhouses.core.domain.work_item import WorkItem


class InMemoryProvider:
    """Reads and publishes against items held in a dictionary.

    ``publish`` compares the current item's revision with the publication's
    expected revision, so a publication against a moved item is rejected even
    if a run somehow skipped its own validation.

    It also tracks the highest fencing token it has accepted for each item and
    refuses a lower one, so a holder that lost its lease cannot publish after a
    newer holder has. The token check runs first: a moved revision must not hide
    that the token was already superseded. Comparing the token and recording the
    publication happen under one lock, so two publications cannot both read the
    same highest token and both be accepted.
    """

    def __init__(self, items: Iterable[WorkItem] = ()) -> None:
        self._items: dict[str, WorkItem] = {item.item_id: item for item in items}
        self._fences: dict[str, int] = {}
        self._lock = threading.Lock()
        self.publications: list[Publication] = []

    def read(self, item_id: str) -> WorkItem | None:
        return self._items.get(item_id)

    def write(self, item: WorkItem) -> None:
        """Replace an item, simulating an external change during a run."""
        self._items[item.item_id] = item

    def publish(self, publication: Publication) -> PublicationReceipt:
        if publication.fence <= 0:
            raise SupersededPublication(
                f"a publication needs a positive fencing token, got {publication.fence}"
            )
        with self._lock:
            accepted = self._fences.get(publication.item_id)
            if accepted is not None and publication.fence < accepted:
                raise SupersededPublication(
                    f"a publication with fence {accepted} was already accepted for "
                    f"{publication.item_id!r}"
                )
            item = self._items.get(publication.item_id)
            if item is None or item.revision != publication.expected_revision:
                raise StaleWorkItem(
                    f"the work item {publication.item_id!r} moved before publication"
                )
            self._fences[publication.item_id] = publication.fence
            self.publications.append(publication)
        return PublicationReceipt(
            item_id=publication.item_id,
            revision=item.revision,
            artifact_id=publication.artifact_id,
        )
