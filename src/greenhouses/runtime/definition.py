"""What the runtime resolves an automation identity to.

A definition is the runtime's view of one automation: the role it runs, the
versioned configuration it loads, the capabilities it may be granted, and the
parameters it passes to an execution. A parsed manifest is translated into a
definition by ``definition_from_manifest``; the definition stays the minimal
shape the flow needs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from greenhouses.core.domain.configuration import Configuration, ExecutionPolicy
from greenhouses.core.domain.identity import AutomationId
from greenhouses.core.domain.secrets import Capability
from greenhouses.core.manifest import Manifest
from greenhouses.core.manifest.schema import freeze


@dataclass(frozen=True, slots=True)
class AutomationDefinition:
    """The runtime's definition of one automation."""

    automation: AutomationId
    role: str
    configuration_version: str = "1"
    capabilities: tuple[Capability, ...] = ()
    parameters: Mapping[str, str] = field(default_factory=dict)
    lease_ttl_seconds: int = 60

    def configuration(self) -> Configuration:
        """Build the versioned configuration this definition implies."""
        return Configuration(
            automation=self.automation,
            version=self.configuration_version,
            role=self.role,
            policy=ExecutionPolicy(
                capabilities=self.capabilities,
                lease_ttl_seconds=self.lease_ttl_seconds,
            ),
        )


def definition_from_manifest(manifest: Manifest) -> AutomationDefinition:
    """Translate a parsed manifest into the runtime's definition of an automation.

    A manifest that parses is not thereby trusted: the definition it produces
    still goes through ``Configuration.validated()`` and every runtime check, as
    defense in depth.
    """
    return AutomationDefinition(
        automation=manifest.automation,
        role=manifest.role,
        configuration_version=manifest.configuration_version,
        capabilities=manifest.capabilities,
        parameters=freeze(manifest.configuration),
        lease_ttl_seconds=manifest.lease_ttl_seconds,
    )
