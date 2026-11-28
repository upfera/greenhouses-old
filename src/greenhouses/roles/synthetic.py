"""One synthetic representative role.

It is the smallest role that exercises the whole lifecycle: it reads the work
item it was given, resolves only the execution secrets its run-scoped grants
allow, and returns a vendor-neutral payload. It never publishes and never sees
a control-plane secret.
"""

from __future__ import annotations

from collections.abc import Mapping

from greenhouses.core.domain.artifact import JsonValue
from greenhouses.core.domain.execution import ExecutionRequest
from greenhouses.core.manifest import RoleDescriptor

SYNTHETIC_ROLE_NAME = "synthetic"
SYNTHETIC_CAPABILITY_NAMES = frozenset({"summarize"})

# The closed configuration schema for the synthetic role. Every parameter the
# role accepts is declared here with a type and bounds; an undeclared key is
# refused. Configuration values are strings in this version.
SYNTHETIC_CONFIGURATION_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "mode": {"type": "string", "enum": ["safe", "fast"]},
        "note": {"type": "string", "maxLength": 200},
    },
}

SYNTHETIC_DESCRIPTOR = RoleDescriptor(
    name=SYNTHETIC_ROLE_NAME,
    configuration_schemas={"1": SYNTHETIC_CONFIGURATION_SCHEMA},
    capability_names=SYNTHETIC_CAPABILITY_NAMES,
)


class SyntheticRole:
    """A representative role that produces a summary of its work item."""

    name = SYNTHETIC_ROLE_NAME

    def produce(self, request: ExecutionRequest) -> Mapping[str, JsonValue]:
        accesses: list[JsonValue] = []
        for grant in request.secrets.grants:
            secret = request.secrets.read(grant.capability)
            entry: dict[str, JsonValue] = {
                "capability": grant.capability,
                "secret": secret.reference.name,
                "resolved": True,
            }
            accesses.append(entry)
        summary = "; ".join(
            f"{key}={value}" for key, value in sorted(request.snapshot.fields.items())
        )
        payload: dict[str, JsonValue] = {
            "role": self.name,
            "item_id": request.snapshot.item_id,
            "revision": request.snapshot.revision.value,
            "summary": summary,
            "capabilities": accesses,
        }
        return payload
