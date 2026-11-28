"""Versioned automation manifests and closed configuration schemas.

Pure parsing and validation live here: text or a mapping goes in, a typed
:class:`Manifest` or a :class:`ManifestError` comes out. This package is
standard-library only and touches no filesystem, environment or network. Role
schemas are injected as :class:`RoleDescriptor` values; core never imports a
role.
"""

from __future__ import annotations

from greenhouses.core.manifest.errors import (
    ERR_DEPTH,
    ERR_DUPLICATE_CAPABILITY,
    ERR_DUPLICATE_KEY,
    ERR_ENUM,
    ERR_INVALID_PATTERN,
    ERR_JSON,
    ERR_MAX_ITEMS,
    ERR_MAX_LENGTH,
    ERR_MAXIMUM,
    ERR_MIN_LENGTH,
    ERR_MINIMUM,
    ERR_REQUIRED,
    ERR_SCHEMA,
    ERR_TYPE,
    ERR_UNKNOWN_CAPABILITY,
    ERR_UNKNOWN_KEY,
    ERR_UNKNOWN_ROLE,
    ERR_UNSUPPORTED_CONFIGURATION_VERSION,
    ERR_UNSUPPORTED_MANIFEST_VERSION,
    ManifestError,
    Violation,
    pointer_sort_key,
    sort_violations,
)
from greenhouses.core.manifest.model import (
    LEASE_TTL_DEFAULT,
    LEASE_TTL_MAX,
    LEASE_TTL_MIN,
    MANIFEST_ENVELOPE_SCHEMA,
    MANIFEST_VERSION,
    NAME_MAX_LENGTH,
    NAME_PATTERN,
    Manifest,
    RoleDescriptor,
    parse_manifest,
    parse_manifest_mapping,
)
from greenhouses.core.manifest.schema import validate_instance, validate_schema

__all__ = [
    "ERR_DEPTH",
    "ERR_DUPLICATE_CAPABILITY",
    "ERR_DUPLICATE_KEY",
    "ERR_ENUM",
    "ERR_INVALID_PATTERN",
    "ERR_JSON",
    "ERR_MAX_ITEMS",
    "ERR_MAX_LENGTH",
    "ERR_MAXIMUM",
    "ERR_MIN_LENGTH",
    "ERR_MINIMUM",
    "ERR_REQUIRED",
    "ERR_SCHEMA",
    "ERR_TYPE",
    "ERR_UNKNOWN_CAPABILITY",
    "ERR_UNKNOWN_KEY",
    "ERR_UNKNOWN_ROLE",
    "ERR_UNSUPPORTED_CONFIGURATION_VERSION",
    "ERR_UNSUPPORTED_MANIFEST_VERSION",
    "LEASE_TTL_DEFAULT",
    "LEASE_TTL_MAX",
    "LEASE_TTL_MIN",
    "MANIFEST_ENVELOPE_SCHEMA",
    "MANIFEST_VERSION",
    "NAME_MAX_LENGTH",
    "NAME_PATTERN",
    "Manifest",
    "ManifestError",
    "RoleDescriptor",
    "Violation",
    "parse_manifest",
    "parse_manifest_mapping",
    "pointer_sort_key",
    "sort_violations",
    "validate_instance",
    "validate_schema",
]
