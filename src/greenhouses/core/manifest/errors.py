"""Manifest violations and the error that carries them.

A violation names a location (a JSON Pointer) and a stable rule code, and its
message never echoes the offending value. A manifest may carry a secret
reference, and an error is observable state, so no value from the input is ever
repeated in a message.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from greenhouses.core.domain.errors import GreenhousesError

# Stable rule codes. A caller may branch on these; the message text may change.
ERR_JSON = "ERR_JSON"
ERR_DEPTH = "ERR_DEPTH"
ERR_DUPLICATE_KEY = "ERR_DUPLICATE_KEY"
ERR_UNKNOWN_KEY = "ERR_UNKNOWN_KEY"
ERR_REQUIRED = "ERR_REQUIRED"
ERR_TYPE = "ERR_TYPE"
ERR_ENUM = "ERR_ENUM"
ERR_INVALID_PATTERN = "ERR_INVALID_PATTERN"
ERR_MIN_LENGTH = "ERR_MIN_LENGTH"
ERR_MAX_LENGTH = "ERR_MAX_LENGTH"
ERR_MINIMUM = "ERR_MINIMUM"
ERR_MAXIMUM = "ERR_MAXIMUM"
ERR_MAX_ITEMS = "ERR_MAX_ITEMS"
ERR_UNSUPPORTED_MANIFEST_VERSION = "ERR_UNSUPPORTED_MANIFEST_VERSION"
ERR_UNSUPPORTED_CONFIGURATION_VERSION = "ERR_UNSUPPORTED_CONFIGURATION_VERSION"
ERR_UNKNOWN_ROLE = "ERR_UNKNOWN_ROLE"
ERR_UNKNOWN_CAPABILITY = "ERR_UNKNOWN_CAPABILITY"
ERR_DUPLICATE_CAPABILITY = "ERR_DUPLICATE_CAPABILITY"
ERR_SCHEMA = "ERR_SCHEMA"


@dataclass(frozen=True, slots=True)
class Violation:
    """One failed rule, located by a JSON Pointer and named by a stable code."""

    pointer: str
    code: str
    message: str


def pointer_sort_key(pointer: str) -> tuple[tuple[int, object], ...]:
    """Return a key that orders JSON Pointers with numeric array indexes.

    ``/capabilities/2`` sorts before ``/capabilities/10``, which a plain string
    comparison would get wrong. A numeric segment compares as an integer; every
    other segment compares as a string. The leading ``(0 | 1, ...)`` tag keeps
    the two kinds from ever being compared with each other.
    """
    segments = pointer.split("/")[1:]
    key: list[tuple[int, object]] = []
    for segment in segments:
        if segment.isdigit():
            key.append((0, _numeric_order(segment)))
        else:
            key.append((1, segment))
    return tuple(key)


def _numeric_order(segment: str) -> tuple[int, str]:
    """Order a numeric segment by magnitude without converting it to ``int``.

    ``int`` refuses strings beyond the interpreter's conversion limit, and a
    pointer segment is unbounded input, so the significant digits are compared
    by length first and then by text.
    """
    digits = segment.lstrip("0") or "0"
    return (len(digits), digits)


def sort_violations(violations: Iterable[Violation]) -> tuple[Violation, ...]:
    """Return the violations in a deterministic order, independent of discovery order."""
    return tuple(sorted(violations, key=lambda v: (pointer_sort_key(v.pointer), v.code, v.message)))


class ManifestError(GreenhousesError):
    """A manifest that failed validation, carrying every violation found.

    The message names the distinct rule codes and never repeats a value from the
    input; the violations carry the pointers and codes a caller acts on.
    """

    def __init__(self, violations: Iterable[Violation]) -> None:
        self.violations = sort_violations(violations)
        codes = ", ".join(sorted({violation.code for violation in self.violations}))
        super().__init__(f"invalid manifest: {codes}")
