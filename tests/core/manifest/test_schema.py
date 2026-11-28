"""The closed schema subset: what is accepted and what is refused at load time.

A schema that uses a keyword outside the subset, or that leaves an object open,
is refused when the descriptor is built, never at validation time.
"""

from __future__ import annotations

from typing import Any

import pytest

from greenhouses.core.manifest import (
    ERR_ENUM,
    ERR_INVALID_PATTERN,
    ERR_MAX_ITEMS,
    ERR_MAX_LENGTH,
    ERR_MAXIMUM,
    ERR_MIN_LENGTH,
    ERR_MINIMUM,
    ERR_REQUIRED,
    ERR_TYPE,
    ERR_UNKNOWN_KEY,
    ManifestError,
    RoleDescriptor,
    parse_manifest,
    validate_instance,
    validate_schema,
)
from greenhouses.core.manifest.model import (
    MANIFEST_ENVELOPE_SCHEMA,
    NAME_PATTERN,
    _validate_capabilities,
    _validate_configuration,
)
from greenhouses.core.manifest.schema import FrozenMapping


def _descriptor(schema: Any) -> RoleDescriptor:
    return RoleDescriptor(
        name="example",
        configuration_schemas={"1": schema},
        capability_names=frozenset(),
    )


def test_a_closed_object_schema_is_accepted() -> None:
    descriptor = _descriptor(
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "mode": {"type": "string", "enum": ["safe", "fast"]},
                "note": {"type": "string", "maxLength": 10},
            },
        }
    )

    assert descriptor.name == "example"


def test_an_array_configuration_schema_is_refused() -> None:
    with pytest.raises(ManifestError):
        _descriptor(
            {
                "type": "array",
                "maxItems": 2,
                "items": {"type": "integer", "minimum": 0, "maximum": 5},
            }
        )


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "object", "additionalProperties": False, "properties": {}, "$ref": "#/x"},
        {"type": "object", "additionalProperties": False, "properties": {}, "format": "email"},
        {"type": "object", "properties": {}},
        {"type": "object", "additionalProperties": True, "properties": {}},
        {"type": "boolean"},
        {"type": "number"},
        {"type": "string", "minLength": "one"},
        {"type": "string", "pattern": "("},
        {"type": "string", "minimum": 1},
        {"type": "array", "items": {"type": "object"}},
        {"type": "object", "additionalProperties": False, "properties": {"a": {"type": "object"}}},
        {"type": "object", "additionalProperties": False, "required": "mode", "properties": {}},
        {"type": "object", "additionalProperties": False, "enum": "x", "properties": {}},
    ],
)
def test_a_schema_outside_the_subset_is_refused(schema: Any) -> None:
    with pytest.raises(ManifestError):
        _descriptor(schema)


def test_validate_schema_names_the_unsupported_keyword() -> None:
    violations = validate_schema({"type": "object", "additionalProperties": False, "$ref": "#/x"})

    assert [v.code for v in violations] == ["ERR_SCHEMA"]
    assert violations[0].pointer == "/$ref"


def test_validate_instance_reports_enum_pattern_and_bounds() -> None:
    schema: dict[str, object] = {
        "type": "string",
        "enum": ["a", "b"],
        "pattern": "^a",
        "maxLength": 1,
    }

    codes = {v.code for v in validate_instance(schema, "zz")}

    assert codes == {ERR_ENUM, ERR_INVALID_PATTERN, ERR_MAX_LENGTH}


def test_validate_instance_reports_required_and_unknown_keys() -> None:
    schema: dict[str, object] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["name"],
        "properties": {"name": {"type": "string"}},
    }

    violations = validate_instance(schema, {"extra": 1})

    assert {(v.pointer, v.code) for v in violations} == {
        ("/name", ERR_REQUIRED),
        ("/extra", ERR_UNKNOWN_KEY),
    }


def test_validate_instance_reports_integer_bounds_and_item_count() -> None:
    integer_schema: dict[str, object] = {"type": "integer", "minimum": 1, "maximum": 3}
    array_schema: dict[str, object] = {
        "type": "array",
        "maxItems": 1,
        "items": {"type": "integer"},
    }

    assert {v.code for v in validate_instance(integer_schema, 0)} == {ERR_MINIMUM}
    assert {v.code for v in validate_instance(integer_schema, 4)} == {ERR_MAXIMUM}
    assert {v.code for v in validate_instance(integer_schema, True)} == {ERR_TYPE}
    assert {v.code for v in validate_instance(array_schema, [1, 2])} == {ERR_MAX_ITEMS}


def test_a_null_properties_is_refused_at_load() -> None:
    with pytest.raises(ManifestError):
        _descriptor({"type": "object", "additionalProperties": False, "properties": None})


def test_enum_is_enforced_for_an_object_instance() -> None:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"mode": {"type": "string"}},
        "enum": [{"mode": "safe"}],
    }

    violations = validate_instance(schema, {"mode": "dangerous"})

    assert [v.code for v in violations] == [ERR_ENUM]


def test_pattern_matches_anywhere_as_json_schema_requires() -> None:
    assert validate_instance({"type": "string", "pattern": "foo"}, "prefix foo suffix") == ()
    assert validate_instance({"type": "string", "pattern": "^foo$"}, "prefix foo") != ()


def test_pointer_tokens_are_escaped() -> None:
    schema = {"type": "object", "additionalProperties": False, "properties": {}}

    assert [v.pointer for v in validate_instance(schema, {"x/y": 1})] == ["/x~1y"]
    assert [v.pointer for v in validate_instance(schema, {"x~y": 1})] == ["/x~0y"]


def test_a_null_keyword_is_refused_at_load() -> None:
    for schema in (
        {"type": "object", "additionalProperties": False, "properties": {}, "required": None},
        {"type": "string", "pattern": None},
        {"type": "string", "minLength": None},
        {"type": "array", "items": None},
    ):
        with pytest.raises(ManifestError):
            _descriptor(schema)


def test_a_descriptor_freezes_its_validated_schemas() -> None:
    source = {"type": "object", "additionalProperties": False, "properties": {}}
    descriptor = _descriptor(source)

    source["properties"] = None
    frozen = next(iter(descriptor.configuration_schemas.values()))

    assert frozen["properties"] == {}
    with pytest.raises(TypeError):
        frozen["properties"] = None


def test_malformed_keyword_values_are_reported() -> None:
    for schema in (
        {"type": "object", "additionalProperties": False, "properties": {}, "required": 5},
        {"type": "string", "enum": 5},
        {"type": "string", "pattern": 5},
        {"type": "string", "pattern": "("},
        {"type": "string", "minLength": 1.5},
    ):
        assert validate_schema(schema) != ()


def test_a_descriptor_needs_a_name() -> None:
    with pytest.raises(ManifestError):
        RoleDescriptor(
            name="",
            configuration_schemas={"1": {"type": "string"}},
            capability_names=frozenset(),
        )


def test_a_frozen_mapping_behaves_like_a_mapping() -> None:
    frozen = FrozenMapping({"a": 1})

    assert len(frozen) == 1
    assert list(frozen) == ["a"]
    assert frozen["a"] == 1
    assert frozen == {"a": 1}
    assert frozen != 5


def test_wrong_instance_types_are_reported() -> None:
    object_schema = {"type": "object", "additionalProperties": False, "properties": {}}

    assert [v.code for v in validate_instance(object_schema, 5)] == [ERR_TYPE]
    assert [v.code for v in validate_instance({"type": "string"}, 5)] == [ERR_TYPE]
    assert [v.code for v in validate_instance({"type": "integer"}, "x")] == [ERR_TYPE]
    assert [
        v.code for v in validate_instance({"type": "array", "items": {"type": "string"}}, 5)
    ] == [ERR_TYPE]


def test_length_bounds_are_reported() -> None:
    assert [v.code for v in validate_instance({"type": "string", "maxLength": 2}, "abc")] == [
        ERR_MAX_LENGTH
    ]
    assert [v.code for v in validate_instance({"type": "string", "minLength": 5}, "abc")] == [
        ERR_MIN_LENGTH
    ]


def test_capability_entries_of_another_shape_are_skipped() -> None:
    assert _validate_capabilities([5], None) == []
    assert _validate_capabilities([{"name": 5}], None) == []


def test_keywords_outside_their_type_are_refused() -> None:
    for schema in (
        {"type": "string", "additionalProperties": False},
        {"type": "string", "required": ["a"]},
        {"type": "integer", "pattern": "x"},
        {"type": "string", "items": {"type": "string"}},
        {"type": "string", "maxItems": 1},
    ):
        assert validate_schema(schema) != ()


def test_a_descriptor_normalises_its_capability_names() -> None:
    caps = {"read"}
    descriptor = RoleDescriptor(
        name="example",
        configuration_schemas={
            "1": {"type": "object", "additionalProperties": False, "properties": {}}
        },
        capability_names=caps,  # type: ignore[arg-type]
    )

    caps.add("admin")

    assert descriptor.capability_names == frozenset({"read"})
    with pytest.raises(AttributeError):
        descriptor.capability_names.add("admin")  # type: ignore[attr-defined]


def test_an_array_enum_accepts_the_matching_instance() -> None:
    schema = {"type": "array", "items": {"type": "integer"}, "enum": [[1, 2]]}

    assert validate_instance(schema, [1, 2]) == ()
    assert [v.code for v in validate_instance(schema, [1, 3])] == [ERR_ENUM]


def test_a_missing_required_pointer_escapes_the_token() -> None:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"x/y": {"type": "string"}},
        "required": ["x/y"],
    }

    assert [v.pointer for v in validate_instance(schema, {})] == ["/x~1y"]


def test_the_envelope_export_cannot_relax_the_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from greenhouses.core.manifest.model import MANIFEST_ENVELOPE_SCHEMA

    monkeypatch.setitem(
        MANIFEST_ENVELOPE_SCHEMA["properties"],
        "surprise",
        {"type": "string"},
    )

    with pytest.raises(ManifestError):
        parse_manifest('{"surprise": "x"}', {})


def test_a_trailing_newline_is_refused_in_names() -> None:
    schema = {"type": "string", "pattern": NAME_PATTERN}

    assert validate_instance(schema, "local-demo") == ()
    assert validate_instance(schema, "local-demo\n") != ()
    assert validate_instance(schema, "execution-token\n") != ()
    assert (
        validate_instance(MANIFEST_ENVELOPE_SCHEMA["properties"]["automation"], "local-demo\n")
        != ()
    )


def test_a_configuration_value_pointer_escapes_the_token() -> None:
    violations = _validate_configuration({"configuration": {"x/y": 5}}, None)

    assert [v.pointer for v in violations] == ["/configuration/x~1y"]


def test_enum_keeps_booleans_distinct_from_integers() -> None:
    assert [v.code for v in validate_instance({"type": "integer", "enum": [True]}, 1)] == [ERR_ENUM]
    assert validate_instance({"type": "integer", "enum": [1]}, 1) == ()
    assert [v.code for v in validate_instance({"type": "array", "enum": [[True]]}, [1])] == [
        ERR_ENUM
    ]
    assert validate_instance({"type": "array", "enum": [[True]]}, [True]) == ()


def test_a_descriptor_refuses_a_schema_version_one_cannot_serve() -> None:
    schemas = (
        {"type": "array", "items": {"type": "string"}},
        {"type": "string"},
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {"count": {"type": "integer"}},
        },
    )

    for schema in schemas:
        with pytest.raises(ManifestError):
            RoleDescriptor(
                name="example",
                configuration_schemas={"1": schema},
                capability_names=frozenset(),
            )
