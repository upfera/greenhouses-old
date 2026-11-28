"""The versioned manifest, its envelope schema and the role descriptor.

A manifest is a portable, vendor-neutral declaration of one automation: its
identity, the role it runs, the versioned configuration that role accepts, the
capabilities it may be granted, and its lease duration. It is a JSON document,
and it is closed: every object in it rejects unknown keys.

Configuration is not permission policy, code, prompts or identity, and a
manifest has no field that could carry any of them. A capability names a secret
by reference, never by value.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from greenhouses.core.domain.identity import AutomationId
from greenhouses.core.domain.secrets import Capability
from greenhouses.core.manifest.errors import (
    ERR_DEPTH,
    ERR_DUPLICATE_CAPABILITY,
    ERR_DUPLICATE_KEY,
    ERR_JSON,
    ERR_REQUIRED,
    ERR_SCHEMA,
    ERR_TYPE,
    ERR_UNKNOWN_CAPABILITY,
    ERR_UNKNOWN_ROLE,
    ERR_UNSUPPORTED_CONFIGURATION_VERSION,
    ERR_UNSUPPORTED_MANIFEST_VERSION,
    ManifestError,
    Violation,
)
from greenhouses.core.manifest.schema import (
    _escape_token,
    freeze,
    validate_instance,
    validate_schema,
)

MANIFEST_VERSION = "1"

# The name grammar shared by an automation identity and a secret reference name:
# a leading lowercase letter, then lowercase letters, digits or single hyphens,
# at most 63 characters. A trailing or doubled hyphen is not a name.
NAME_PATTERN = r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*(?![\s\S])"
NAME_MAX_LENGTH = 63

LEASE_TTL_MIN = 1
LEASE_TTL_MAX = 3600
LEASE_TTL_DEFAULT = 60
_MAX_CAPABILITIES = 64
_MAX_DEPTH = 64

# The envelope schema. Its ``configuration`` slot is a placeholder: the effective
# schema for a manifest is this document with the resolved role's closed schema
# substituted there. The committed copy at docs/schemas/manifest-v1.json shows
# the slot empty, and a drift test keeps the two in step. The parser validates
# the configuration against the role's schema separately, so the envelope's own
# keys are still checked when no role schema resolves.
MANIFEST_ENVELOPE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "manifest_version",
        "automation",
        "role",
        "configuration_version",
        "configuration",
    ],
    "properties": {
        "manifest_version": {"type": "string"},
        "automation": {"type": "string", "pattern": NAME_PATTERN, "maxLength": NAME_MAX_LENGTH},
        "role": {"type": "string", "minLength": 1},
        "configuration_version": {"type": "string", "minLength": 1},
        "configuration": {"type": "object", "additionalProperties": False, "properties": {}},
        "capabilities": {
            "type": "array",
            "maxItems": _MAX_CAPABILITIES,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "secret"],
                "properties": {
                    "name": {"type": "string", "minLength": 1},
                    "secret": {
                        "type": "string",
                        "pattern": NAME_PATTERN,
                        "maxLength": NAME_MAX_LENGTH,
                    },
                },
            },
        },
        "lease_ttl_seconds": {
            "type": "integer",
            "minimum": LEASE_TTL_MIN,
            "maximum": LEASE_TTL_MAX,
        },
    },
}

_ENVELOPE_SCHEMA: Mapping[str, Any] = freeze(MANIFEST_ENVELOPE_SCHEMA)
_ENVELOPE_VIOLATIONS = validate_schema(_ENVELOPE_SCHEMA)
if _ENVELOPE_VIOLATIONS:
    # The envelope schema is a constant, so this can only fire if the constant is
    # edited into an unsupported shape. Failing at import keeps that from shipping.
    raise ManifestError(_ENVELOPE_VIOLATIONS)  # pragma: no cover


@dataclass(frozen=True, slots=True)
class RoleDescriptor:
    """What core needs to know about a role to validate a manifest for it.

    Core receives descriptors as injected values and never imports a role. A
    descriptor declares the role's name, a closed configuration schema per
    version, and the capability names a manifest for that role may require.
    """

    name: str
    configuration_schemas: Mapping[str, Mapping[str, Any]]
    capability_names: frozenset[str]

    def __post_init__(self) -> None:
        if not self.name:
            raise ManifestError((Violation("", ERR_SCHEMA, "a role descriptor needs a name"),))
        violations: list[Violation] = []
        for version, schema in self.configuration_schemas.items():
            violations += validate_schema(schema, f"/{version}")
            violations += _configuration_schema_violations(schema, version)
        if violations:
            raise ManifestError(violations)
        object.__setattr__(self, "configuration_schemas", freeze(self.configuration_schemas))
        object.__setattr__(self, "capability_names", frozenset(self.capability_names))


def _configuration_schema_violations(schema: Mapping[str, Any], version: str) -> list[Violation]:
    """Check a role's configuration schema describes what version 1 can serve.

    The configuration values are strings in this version, and the schema is
    validated separately against them, so a schema this parser can never satisfy
    is refused when the role is defined rather than when its first manifest fails.
    """
    root = f"/{version}"
    if schema.get("type") != "object":
        return [Violation(root, ERR_SCHEMA, "a configuration schema must describe an object")]
    violations: list[Violation] = []
    for name, property_schema in (schema.get("properties") or {}).items():
        if property_schema.get("type") != "string":
            violations.append(
                Violation(
                    f"{root}/properties/{name}",
                    ERR_SCHEMA,
                    "a configuration value must be a string",
                )
            )
    return violations


@dataclass(frozen=True, slots=True)
class Manifest:
    """A parsed, validated automation manifest."""

    manifest_version: str
    automation: AutomationId
    role: str
    configuration_version: str
    configuration: Mapping[str, str]
    capabilities: tuple[Capability, ...]
    lease_ttl_seconds: int


class _Pairs(list[tuple[str, Any]]):
    """A JSON object kept as its ordered pairs, so duplicate keys survive parsing."""


def parse_manifest(text: str, descriptors: Mapping[str, RoleDescriptor]) -> Manifest:
    """Parse and validate a manifest document, or raise ``ManifestError``.

    Malformed JSON, duplicate object keys and excessive nesting fail closed. The
    input text is never mutated.
    """
    data, violations = _decode(text)
    if not isinstance(data, Mapping):
        raise ManifestError((*violations, Violation("", ERR_TYPE, "a manifest must be an object")))
    found = list(violations)
    found += _validate(data, descriptors)
    if found:
        raise ManifestError(found)
    return _build(data)


def parse_manifest_mapping(
    data: Mapping[str, Any], descriptors: Mapping[str, RoleDescriptor]
) -> Manifest:
    """Validate an already-decoded manifest mapping, or raise ``ManifestError``.

    Duplicate keys cannot be detected here, because a mapping has already lost
    them; use :func:`parse_manifest` for text. The mapping is never mutated.
    """
    violations = _validate(data, descriptors)
    if violations:
        raise ManifestError(violations)
    return _build(data)


def _decode(text: str) -> tuple[Any, tuple[Violation, ...]]:
    """Decode JSON into plain data, collecting duplicate-key and depth violations.

    Malformed JSON and excessive nesting raise here, because there is no data to
    return; duplicate keys and depth are collected so the rest can be validated.
    """
    try:
        raw = json.loads(text, object_pairs_hook=_Pairs)
    except RecursionError as error:
        raise ManifestError(
            (Violation("", ERR_DEPTH, "the document is nested too deeply"),)
        ) from error
    except json.JSONDecodeError as error:
        raise ManifestError(
            (Violation("", ERR_JSON, f"the document is not valid JSON: {error.msg}"),)
        ) from error
    except ValueError as error:
        # An integer beyond the interpreter's conversion limit raises a plain
        # ValueError rather than a JSONDecodeError, and must still fail closed.
        raise ManifestError(
            (Violation("", ERR_JSON, "the document contains a value outside the supported range"),)
        ) from error
    violations: list[Violation] = []
    return _convert(raw, "", 0, violations), tuple(violations)


def _convert(value: Any, pointer: str, depth: int, violations: list[Violation]) -> Any:
    """Turn the parsed pairs into plain data, recording duplicates and depth."""
    if depth > _MAX_DEPTH:
        violations.append(Violation(pointer, ERR_DEPTH, "the document is nested too deeply"))
        return {}
    if isinstance(value, _Pairs):
        result: dict[str, Any] = {}
        for key, item in value:
            if key in result:
                violations.append(
                    Violation(
                        f"{pointer}/{_escape_token(key)}",
                        ERR_DUPLICATE_KEY,
                        "the key appears more than once",
                    )
                )
            result[key] = _convert(item, f"{pointer}/{_escape_token(key)}", depth + 1, violations)
        return result
    if isinstance(value, list):
        return [
            _convert(item, f"{pointer}/{index}", depth + 1, violations)
            for index, item in enumerate(value)
        ]
    return value


def _validate(
    data: Mapping[str, Any], descriptors: Mapping[str, RoleDescriptor]
) -> list[Violation]:
    """Return every way ``data`` fails the envelope and the role's contract."""
    violations: list[Violation] = []
    role = data.get("role")
    version = data.get("configuration_version")
    descriptor = descriptors.get(role) if isinstance(role, str) else None
    role_schema = (
        descriptor.configuration_schemas.get(version)
        if descriptor is not None and isinstance(version, str)
        else None
    )
    without_configuration = {key: value for key, value in data.items() if key != "configuration"}
    violations += validate_instance(_envelope_structure_schema(), without_configuration)
    violations += _validate_configuration(data, role_schema)

    manifest_version = data.get("manifest_version")
    if isinstance(manifest_version, str) and manifest_version != MANIFEST_VERSION:
        violations.append(
            Violation(
                "/manifest_version",
                ERR_UNSUPPORTED_MANIFEST_VERSION,
                "the manifest version is not supported",
            )
        )
    if isinstance(role, str):
        if descriptor is None:
            violations.append(
                Violation("/role", ERR_UNKNOWN_ROLE, "the role is not known to the descriptors")
            )
        elif isinstance(version, str) and role_schema is None:
            violations.append(
                Violation(
                    "/configuration_version",
                    ERR_UNSUPPORTED_CONFIGURATION_VERSION,
                    "the configuration version is not declared by the role",
                )
            )
    violations += _validate_capabilities(data.get("capabilities"), descriptor)
    return violations


def _envelope_structure_schema() -> Mapping[str, Any]:
    """Return the envelope schema without its role-specific configuration slot.

    The configuration is validated separately, against the resolved role's schema,
    so the envelope's own keys can be checked even when no role schema resolves.
    """
    schema = dict(_ENVELOPE_SCHEMA)
    properties = dict(schema["properties"])
    del properties["configuration"]
    schema["properties"] = properties
    schema["required"] = [key for key in schema["required"] if key != "configuration"]
    return schema


_CONFIGURATION_POINTER = "/configuration"


def _validate_configuration(
    data: Mapping[str, Any], role_schema: Mapping[str, Any] | None
) -> list[Violation]:
    """Check that configuration is present, string-valued, and matches the role schema."""
    if "configuration" not in data:
        return [Violation(_CONFIGURATION_POINTER, ERR_REQUIRED, "a required key is missing")]
    configuration = data["configuration"]
    if not isinstance(configuration, Mapping):
        return [Violation(_CONFIGURATION_POINTER, ERR_TYPE, "expected an object")]
    violations = [
        Violation(
            f"{_CONFIGURATION_POINTER}/{_escape_token(key)}",
            ERR_TYPE,
            "configuration values must be strings in version 1",
        )
        for key, value in configuration.items()
        if not isinstance(value, str)
    ]
    if role_schema is None:
        return violations
    violations += validate_instance(role_schema, configuration, _CONFIGURATION_POINTER)
    return violations


def _validate_capabilities(
    capabilities: object, descriptor: RoleDescriptor | None
) -> list[Violation]:
    """Check capability names are unique and declared by the role."""
    if not isinstance(capabilities, list):
        return []
    violations: list[Violation] = []
    seen: set[str] = set()
    for index, entry in enumerate(capabilities):
        if not isinstance(entry, Mapping):
            continue
        name = entry.get("name")
        if not isinstance(name, str):
            continue
        if name in seen:
            violations.append(
                Violation(
                    f"/capabilities/{index}/name",
                    ERR_DUPLICATE_CAPABILITY,
                    "the capability name is duplicated",
                )
            )
        seen.add(name)
        if descriptor is not None and name not in descriptor.capability_names:
            violations.append(
                Violation(
                    f"/capabilities/{index}/name",
                    ERR_UNKNOWN_CAPABILITY,
                    "the capability is not declared by the role",
                )
            )
    return violations


def _build(data: Mapping[str, Any]) -> Manifest:
    """Build a manifest from validated data."""
    configuration = freeze(dict(data["configuration"]))
    capabilities = [
        Capability(name=entry["name"], secret=entry["secret"])
        for entry in data.get("capabilities", [])
    ]
    return Manifest(
        manifest_version=data["manifest_version"],
        automation=AutomationId(data["automation"]),
        role=data["role"],
        configuration_version=data["configuration_version"],
        configuration=configuration,
        capabilities=tuple(capabilities),
        lease_ttl_seconds=data.get("lease_ttl_seconds", LEASE_TTL_DEFAULT),
    )
