"""The local environment builds its definition from an embedded manifest.

The definition the offline operator flow runs is parsed from a manifest text
held in ``fakes/local.py``; nothing is read from disk.
"""

from __future__ import annotations

from greenhouses.core.domain.identity import AutomationId
from greenhouses.core.domain.secrets import Capability
from greenhouses.fakes.local import DEFAULT_AUTOMATION, build_local_environment


def test_the_local_definition_comes_from_the_embedded_manifest() -> None:
    environment = build_local_environment()

    definition = environment.definition

    assert definition.automation == DEFAULT_AUTOMATION
    assert definition.role == "synthetic"
    assert definition.configuration_version == "1"
    assert definition.capabilities == (Capability("summarize", secret="execution-token"),)
    assert definition.lease_ttl_seconds == 60


def test_a_custom_automation_is_carried_by_the_manifest() -> None:
    environment = build_local_environment(automation=AutomationId("other-demo"))

    assert environment.automation == AutomationId("other-demo")
    assert environment.definition.automation == AutomationId("other-demo")
