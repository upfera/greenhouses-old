"""A small, closed JSON Schema validator.

It supports exactly the subset the manifest format needs: ``type`` (``object``,
``string``, ``integer``, ``array``), ``required``, ``properties``,
``additionalProperties`` (which must be ``false`` on every object schema),
``enum``, ``pattern``, ``minLength``, ``maxLength``, ``minimum``, ``maximum``,
``items`` and ``maxItems``. Any other keyword, including ``$ref``, is refused
when a schema is loaded, so a schema can never reach out of itself.

There is no general JSON Schema implementation here and none is wanted: the
repository has no runtime dependencies, and a closed subset is what makes the
validation deterministic and auditable.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from copy import deepcopy
from typing import Any, TypeGuard

from greenhouses.core.manifest.errors import (
    ERR_ENUM,
    ERR_INVALID_PATTERN,
    ERR_MAX_ITEMS,
    ERR_MAX_LENGTH,
    ERR_MAXIMUM,
    ERR_MIN_LENGTH,
    ERR_MINIMUM,
    ERR_REQUIRED,
    ERR_SCHEMA,
    ERR_TYPE,
    ERR_UNKNOWN_KEY,
    Violation,
)

_TYPES = frozenset({"object", "string", "integer", "array"})
_KEYWORDS = frozenset(
    {
        "type",
        "required",
        "properties",
        "additionalProperties",
        "enum",
        "pattern",
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "items",
        "maxItems",
    }
)
_STRING_KEYWORDS = ("pattern", "minLength", "maxLength")
_INTEGER_KEYWORDS = ("minimum", "maximum")
_ARRAY_KEYWORDS = ("items", "maxItems")
_OBJECT_KEYWORDS = ("properties", "required", "additionalProperties")
_BOUND_KEYWORDS = ("minLength", "maxLength", "minimum", "maximum", "maxItems")


def _is_integer(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_schema(schema: object, pointer: str = "") -> tuple[Violation, ...]:
    """Return the ways ``schema`` leaves the supported subset, or an empty tuple.

    This is the load-time check: a schema that is not a closed object schema, or
    that uses any keyword outside the subset, is refused here rather than at
    validation time.
    """
    if not isinstance(schema, Mapping):
        return (Violation(pointer, ERR_SCHEMA, "a schema must be an object"),)
    violations: list[Violation] = []
    for keyword in schema:
        if keyword not in _KEYWORDS:
            violations.append(
                Violation(
                    f"{pointer}/{keyword}",
                    ERR_SCHEMA,
                    "an unsupported schema keyword is not allowed",
                )
            )
    schema_type = schema.get("type")
    if schema_type not in _TYPES:
        violations.append(
            Violation(
                f"{pointer}/type",
                ERR_SCHEMA,
                "a schema must declare one of the supported types",
            )
        )
    violations += _validate_keyword_placement(schema, schema_type, pointer)
    violations += _validate_subschemas(schema, pointer)
    return tuple(violations)


def _validate_subschemas(schema: Mapping[str, object], pointer: str) -> list[Violation]:
    """Validate the nested schemas a schema declares."""
    violations: list[Violation] = []
    if "properties" in schema:
        properties = schema["properties"]
        if not isinstance(properties, Mapping):
            violations.append(
                Violation(f"{pointer}/properties", ERR_SCHEMA, "properties must be an object")
            )
        else:
            for key, sub_schema in properties.items():
                violations += validate_schema(
                    sub_schema, f"{pointer}/properties/{_escape_token(key)}"
                )
    if "items" in schema:
        violations += validate_schema(schema["items"], f"{pointer}/items")
    return violations


def _validate_keyword_placement(
    schema: Mapping[str, object], schema_type: object, pointer: str
) -> list[Violation]:
    """Refuse a keyword that belongs to a type other than the one declared."""
    violations: list[Violation] = []
    if schema_type == "object":
        if schema.get("additionalProperties") is not False:
            violations.append(
                Violation(
                    f"{pointer}/additionalProperties",
                    ERR_SCHEMA,
                    "an object schema must be closed with additionalProperties false",
                )
            )
    elif "additionalProperties" in schema:
        violations.append(
            Violation(
                f"{pointer}/additionalProperties",
                ERR_SCHEMA,
                "additionalProperties is only valid on an object schema",
            )
        )
    for keyword in _OBJECT_KEYWORDS:
        if schema_type != "object" and keyword in schema:
            violations.append(
                Violation(f"{pointer}/{keyword}", ERR_SCHEMA, "the keyword needs an object schema")
            )
    for keyword in _STRING_KEYWORDS:
        if schema_type != "string" and keyword in schema:
            violations.append(
                Violation(f"{pointer}/{keyword}", ERR_SCHEMA, "the keyword needs a string schema")
            )
    for keyword in _INTEGER_KEYWORDS:
        if schema_type != "integer" and keyword in schema:
            violations.append(
                Violation(f"{pointer}/{keyword}", ERR_SCHEMA, "the keyword needs an integer schema")
            )
    for keyword in _ARRAY_KEYWORDS:
        if schema_type != "array" and keyword in schema:
            violations.append(
                Violation(f"{pointer}/{keyword}", ERR_SCHEMA, "the keyword needs an array schema")
            )
    violations += _validate_keyword_values(schema, pointer)
    return violations


def _validate_keyword_values(schema: Mapping[str, object], pointer: str) -> list[Violation]:
    """Refuse a keyword whose own value is not the shape the subset requires."""
    violations: list[Violation] = []
    if "required" in schema and not _is_string_sequence(schema["required"]):
        violations.append(
            Violation(f"{pointer}/required", ERR_SCHEMA, "required must be an array of strings")
        )
    if "enum" in schema and not _is_sequence(schema["enum"]):
        violations.append(Violation(f"{pointer}/enum", ERR_SCHEMA, "enum must be an array"))
    if "pattern" in schema:
        pattern = schema["pattern"]
        if not isinstance(pattern, str):
            violations.append(
                Violation(f"{pointer}/pattern", ERR_SCHEMA, "pattern must be a string")
            )
        else:
            try:
                re.compile(pattern)
            except re.error:
                violations.append(
                    Violation(f"{pointer}/pattern", ERR_SCHEMA, "pattern must be a valid regex")
                )
    for keyword in _BOUND_KEYWORDS:
        if keyword in schema and not _is_integer(schema[keyword]):
            violations.append(
                Violation(f"{pointer}/{keyword}", ERR_SCHEMA, "the bound must be an integer")
            )
    return violations


class FrozenMapping(Mapping[str, Any]):
    """An immutable mapping that deep-copies and compares like a plain mapping."""

    __slots__ = ("_items",)

    def __init__(self, items: Mapping[str, Any]) -> None:
        self._items = dict(items)

    def __getitem__(self, key: str) -> Any:
        return self._items[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Mapping):
            return dict(self._items) == dict(other)
        return NotImplemented

    def __deepcopy__(self, memo: dict[int, Any]) -> FrozenMapping:
        return FrozenMapping({key: deepcopy(item, memo) for key, item in self._items.items()})


def _json_equal(left: object, right: object) -> bool:
    """Compare two JSON values, keeping booleans distinct from integers.

    Python equality conflates ``True`` with ``1``, which JSON does not, so the
    comparison is type-aware and recurses into arrays and objects.
    """
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left is right
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        return set(left) == set(right) and all(_json_equal(left[key], right[key]) for key in left)
    if isinstance(left, list | tuple) and isinstance(right, list | tuple):
        return len(left) == len(right) and all(
            _json_equal(one, other) for one, other in zip(left, right, strict=True)
        )
    return left == right


def freeze(value: Any) -> Any:
    """Return an immutable snapshot of validated data, nested structures included."""
    if isinstance(value, Mapping):
        return FrozenMapping({key: freeze(item) for key, item in value.items()})
    if isinstance(value, list | tuple):
        return tuple(freeze(item) for item in value)
    return value


def _escape_token(token: str) -> str:
    """Escape a JSON Pointer reference token as the specification requires."""
    return token.replace("~", "~0").replace("/", "~1")


def _is_sequence(value: object) -> TypeGuard[Sequence[object]]:
    return isinstance(value, Sequence) and not isinstance(value, str | bytes)


def _is_string_sequence(value: object) -> TypeGuard[Sequence[str]]:
    if not _is_sequence(value):
        return False
    return all(isinstance(item, str) for item in value)


def validate_instance(
    schema: Mapping[str, object], instance: object, pointer: str = ""
) -> tuple[Violation, ...]:
    """Return the ways ``instance`` fails ``schema``, or an empty tuple.

    The schema is assumed to have passed :func:`validate_schema`. Every detected
    problem is reported, not only the first.
    """
    schema_type = schema["type"]
    if schema_type == "object":
        violations = _validate_object(schema, instance, pointer)
    elif schema_type == "string":
        violations = _validate_string(schema, instance, pointer)
    elif schema_type == "integer":
        violations = _validate_integer(schema, instance, pointer)
    else:
        violations = _validate_array(schema, instance, pointer)
    enum = schema.get("enum")
    if _is_sequence(enum) and not any(_json_equal(candidate, instance) for candidate in enum):
        return (
            Violation(pointer, ERR_ENUM, "the value is not one of the allowed values"),
            *violations,
        )
    return violations


def _validate_object(
    schema: Mapping[str, object], instance: object, pointer: str
) -> tuple[Violation, ...]:
    if not isinstance(instance, Mapping):
        return (Violation(pointer, ERR_TYPE, "expected an object"),)
    violations: list[Violation] = []
    required = schema.get("required", ())
    if isinstance(required, Sequence) and not isinstance(required, str):
        for key in required:
            if key not in instance:
                violations.append(
                    Violation(
                        f"{pointer}/{_escape_token(key)}",
                        ERR_REQUIRED,
                        "a required key is missing",
                    )
                )
    properties = schema.get("properties", {})
    if isinstance(properties, Mapping):
        for key, value in instance.items():
            sub_schema = properties.get(key)
            if isinstance(sub_schema, Mapping):
                violations += validate_instance(
                    sub_schema, value, f"{pointer}/{_escape_token(key)}"
                )
            else:
                violations.append(
                    Violation(
                        f"{pointer}/{_escape_token(key)}",
                        ERR_UNKNOWN_KEY,
                        "an unknown key is not allowed",
                    )
                )
    return tuple(violations)


def _validate_string(
    schema: Mapping[str, object], instance: object, pointer: str
) -> tuple[Violation, ...]:
    if not isinstance(instance, str):
        return (Violation(pointer, ERR_TYPE, "expected a string"),)
    violations: list[Violation] = []
    pattern = schema.get("pattern")
    if isinstance(pattern, str) and re.search(pattern, instance) is None:
        violations.append(
            Violation(pointer, ERR_INVALID_PATTERN, "the value does not match the required pattern")
        )
    min_length = schema.get("minLength")
    if _is_integer(min_length) and len(instance) < min_length:
        violations.append(
            Violation(pointer, ERR_MIN_LENGTH, "the value is shorter than the minimum length")
        )
    max_length = schema.get("maxLength")
    if _is_integer(max_length) and len(instance) > max_length:
        violations.append(
            Violation(pointer, ERR_MAX_LENGTH, "the value is longer than the maximum length")
        )
    return tuple(violations)


def _validate_integer(
    schema: Mapping[str, object], instance: object, pointer: str
) -> tuple[Violation, ...]:
    if not _is_integer(instance):
        return (Violation(pointer, ERR_TYPE, "expected an integer"),)
    violations: list[Violation] = []
    minimum = schema.get("minimum")
    if _is_integer(minimum) and instance < minimum:
        violations.append(Violation(pointer, ERR_MINIMUM, "the value is below the minimum"))
    maximum = schema.get("maximum")
    if _is_integer(maximum) and instance > maximum:
        violations.append(Violation(pointer, ERR_MAXIMUM, "the value is above the maximum"))
    return tuple(violations)


def _validate_array(
    schema: Mapping[str, object], instance: object, pointer: str
) -> tuple[Violation, ...]:
    if not isinstance(instance, list):
        return (Violation(pointer, ERR_TYPE, "expected an array"),)
    violations: list[Violation] = []
    max_items = schema.get("maxItems")
    if _is_integer(max_items) and len(instance) > max_items:
        violations.append(Violation(pointer, ERR_MAX_ITEMS, "the array has too many items"))
    items = schema.get("items")
    if isinstance(items, Mapping):
        for index, item in enumerate(instance):
            violations += validate_instance(items, item, f"{pointer}/{index}")
    return tuple(violations)
