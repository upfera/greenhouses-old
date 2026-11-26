"""Reusable contract suite for ``SecretStore``.

An adapter runs this suite unchanged by subclassing ``SecretStoreContract`` and
supplying a ``store`` fixture seeded with both ``CONTRACT_SECRET`` and
``CONTRACT_CONTROL_SECRET``, one value per scope. Redaction is asserted across both,
because the service resolves only execution secrets and cannot redact the other scope
on its own.
"""

from __future__ import annotations

import pytest

from greenhouses.core.domain.errors import SecretAccessDenied
from greenhouses.core.domain.secrets import SecretRef, SecretScope
from greenhouses.core.ports.secrets import SecretStore

CONTRACT_SECRET = SecretRef("contract-secret", SecretScope.EXECUTION)
CONTRACT_SECRET_VALUE = "contract-secret-value"
CONTRACT_CONTROL_SECRET = SecretRef("contract-supervisor-secret", SecretScope.CONTROL_PLANE)
CONTRACT_CONTROL_SECRET_VALUE = "contract-supervisor-value"


class SecretStoreContract:
    """Behaviours every secret-store adapter must have."""

    @pytest.fixture
    def store(self) -> SecretStore:
        raise NotImplementedError("a secret adapter must supply its implementation")

    def test_resolves_a_seeded_secret(self, store: SecretStore) -> None:
        value = store.resolve(CONTRACT_SECRET)
        assert value.reference == CONTRACT_SECRET
        assert value.value == CONTRACT_SECRET_VALUE

    def test_an_unknown_secret_is_denied(self, store: SecretStore) -> None:
        with pytest.raises(SecretAccessDenied):
            store.resolve(SecretRef("absent-secret"))

    def test_the_value_is_redacted_in_repr_and_str(self, store: SecretStore) -> None:
        value = store.resolve(CONTRACT_SECRET)
        assert CONTRACT_SECRET_VALUE not in repr(value)
        assert CONTRACT_SECRET_VALUE not in str(value)

    def test_scrub_redacts_every_value_in_every_scope(self, store: SecretStore) -> None:
        text = f"before {CONTRACT_SECRET_VALUE} middle {CONTRACT_CONTROL_SECRET_VALUE} after"

        assert store.scrub(text) == "before [redacted] middle [redacted] after"

    def test_scrub_leaves_unrelated_text_unchanged(self, store: SecretStore) -> None:
        text = "a message that carries no secret at all"

        assert store.scrub(text) == text
