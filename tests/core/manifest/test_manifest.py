"""The manifest model: parsing, the closed envelope and every failure mode.

Each failure asserts the JSON Pointer, the stable rule code, and that the
offending value never appears in the error text. Parsing is deterministic and
never mutates its input.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from greenhouses.core.domain.identity import AutomationId
from greenhouses.core.domain.secrets import Capability
from greenhouses.core.manifest import (
    ERR_DEPTH,
    ERR_DUPLICATE_CAPABILITY,
    ERR_DUPLICATE_KEY,
    ERR_ENUM,
    ERR_INVALID_PATTERN,
    ERR_JSON,
    ERR_MAXIMUM,
    ERR_MINIMUM,
    ERR_REQUIRED,
    ERR_TYPE,
    ERR_UNKNOWN_CAPABILITY,
    ERR_UNKNOWN_KEY,
    ERR_UNKNOWN_ROLE,
    ERR_UNSUPPORTED_CONFIGURATION_VERSION,
    ERR_UNSUPPORTED_MANIFEST_VERSION,
    LEASE_TTL_DEFAULT,
    Manifest,
    ManifestError,
    RoleDescriptor,
    parse_manifest,
    parse_manifest_mapping,
)
from greenhouses.roles.synthetic import SYNTHETIC_DESCRIPTOR
from greenhouses.runtime.definition import definition_from_manifest

DESCRIPTORS = {SYNTHETIC_DESCRIPTOR.name: SYNTHETIC_DESCRIPTOR}
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "manifests"


def _base() -> dict[str, Any]:
    return {
        "manifest_version": "1",
        "automation": "local-demo",
        "role": "synthetic",
        "configuration_version": "1",
        "configuration": {},
    }


def _violations(text: str) -> list[tuple[str, str, str]]:
    with pytest.raises(ManifestError) as excinfo:
        parse_manifest(text, DESCRIPTORS)
    return [(v.pointer, v.code, v.message) for v in excinfo.value.violations]


def test_a_valid_manifest_parses() -> None:
    manifest = parse_manifest((FIXTURES / "valid.json").read_text(), DESCRIPTORS)

    assert manifest.manifest_version == "1"
    assert manifest.automation == AutomationId("local-demo")
    assert manifest.role == "synthetic"
    assert manifest.configuration_version == "1"
    assert manifest.configuration == {"mode": "safe"}
    assert manifest.capabilities == (Capability("summarize", secret="execution-token"),)
    assert manifest.lease_ttl_seconds == 60


def test_the_lease_defaults_to_sixty_when_absent() -> None:
    manifest = parse_manifest(json.dumps(_base()), DESCRIPTORS)

    assert manifest.lease_ttl_seconds == LEASE_TTL_DEFAULT == 60


@pytest.mark.parametrize("lease", [1, 3600])
def test_a_lease_within_bounds_is_accepted(lease: int) -> None:
    manifest = parse_manifest(json.dumps({**_base(), "lease_ttl_seconds": lease}), DESCRIPTORS)

    assert manifest.lease_ttl_seconds == lease


def test_empty_capabilities_are_valid() -> None:
    manifest = parse_manifest(json.dumps({**_base(), "capabilities": []}), DESCRIPTORS)

    assert manifest.capabilities == ()


def test_a_mapping_parses_without_text() -> None:
    manifest = parse_manifest_mapping(_base(), DESCRIPTORS)

    assert manifest.automation == AutomationId("local-demo")


def test_configuration_is_validated_against_the_role_schema() -> None:
    violations = _violations(json.dumps({**_base(), "configuration": {"bogus": "x"}}))

    assert [(pointer, code) for pointer, code, _ in violations] == [
        ("/configuration/bogus", ERR_UNKNOWN_KEY)
    ]


def test_a_configuration_value_outside_the_enum_is_rejected() -> None:
    violations = _violations(json.dumps({**_base(), "configuration": {"mode": "dangerous"}}))

    assert [(pointer, code) for pointer, code, _ in violations] == [
        ("/configuration/mode", ERR_ENUM)
    ]


def test_configuration_must_be_an_object() -> None:
    violations = _violations(json.dumps({**_base(), "configuration": "nope"}))

    assert [(pointer, code) for pointer, code, _ in violations] == [("/configuration", ERR_TYPE)]


def test_an_unknown_configuration_version_does_not_flag_configuration_keys() -> None:
    text = json.dumps(
        {
            **_base(),
            "configuration_version": "9",
            "configuration": {"mode": "safe"},
        }
    )

    assert [(pointer, code) for pointer, code, _ in _violations(text)] == [
        ("/configuration_version", ERR_UNSUPPORTED_CONFIGURATION_VERSION)
    ]


def test_an_unknown_role_does_not_flag_configuration_keys() -> None:
    text = json.dumps({**_base(), "role": "no-such-role", "configuration": {"mode": "safe"}})

    assert [(pointer, code) for pointer, code, _ in _violations(text)] == [
        ("/role", ERR_UNKNOWN_ROLE)
    ]


def test_a_valid_manifest_converts_to_an_automation_definition() -> None:
    manifest = parse_manifest((FIXTURES / "valid.json").read_text(), DESCRIPTORS)

    definition = definition_from_manifest(manifest)

    assert definition.automation == AutomationId("local-demo")
    assert definition.role == "synthetic"
    assert definition.configuration_version == "1"
    assert definition.capabilities == (Capability("summarize", secret="execution-token"),)
    assert definition.parameters == {"mode": "safe"}
    assert definition.lease_ttl_seconds == 60
    assert definition.configuration().validated() is not None


EXPECTED_FIXTURES: dict[str, list[tuple[str, str]]] = {
    "unknown_key.json": [("/extra", ERR_UNKNOWN_KEY)],
    "duplicate_key.json": [("/manifest_version", ERR_DUPLICATE_KEY)],
    "unsupported_manifest_version.json": [("/manifest_version", ERR_UNSUPPORTED_MANIFEST_VERSION)],
    "unsupported_configuration_version.json": [
        ("/configuration_version", ERR_UNSUPPORTED_CONFIGURATION_VERSION)
    ],
    "wrong_type.json": [("/lease_ttl_seconds", ERR_TYPE)],
    "lease_out_of_range.json": [("/lease_ttl_seconds", ERR_MAXIMUM)],
    "missing_required.json": [("/automation", ERR_REQUIRED)],
    "unknown_role.json": [("/role", ERR_UNKNOWN_ROLE)],
    "duplicate_capability.json": [("/capabilities/1/name", ERR_DUPLICATE_CAPABILITY)],
    "undeclared_capability.json": [("/capabilities/0/name", ERR_UNKNOWN_CAPABILITY)],
    "invalid_secret.json": [("/capabilities/0/secret", ERR_INVALID_PATTERN)],
    "forbidden_field.json": [("/prompt", ERR_UNKNOWN_KEY)],
    "malformed.json": [("", ERR_JSON)],
    "huge_integer.json": [("", ERR_JSON)],
}


@pytest.mark.parametrize("name,expected", sorted(EXPECTED_FIXTURES.items()))
def test_a_fixture_fails_with_the_expected_violation(
    name: str, expected: list[tuple[str, str]]
) -> None:
    violations = _violations((FIXTURES / name).read_text())

    assert [(pointer, code) for pointer, code, _ in violations] == expected


def test_a_deeply_nested_document_fails_closed() -> None:
    violations = _violations((FIXTURES / "deeply_nested.json").read_text())

    assert ERR_DEPTH in {code for _, code, _ in violations}


def test_a_lease_below_the_minimum_is_rejected() -> None:
    violations = _violations(json.dumps({**_base(), "lease_ttl_seconds": 0}))

    assert [(pointer, code) for pointer, code, _ in violations] == [
        ("/lease_ttl_seconds", ERR_MINIMUM)
    ]


def test_a_manifest_that_is_not_an_object_is_rejected() -> None:
    violations = _violations("[]")

    assert [(pointer, code) for pointer, code, _ in violations] == [("", ERR_TYPE)]


@pytest.mark.parametrize("field", ["prompt", "code", "permissions", "identity"])
def test_a_manifest_cannot_carry_a_forbidden_field(field: str) -> None:
    value = f"SECRET-{field}-VALUE"
    violations = _violations(json.dumps({**_base(), field: value}))

    assert [(pointer, code) for pointer, code, _ in violations] == [(f"/{field}", ERR_UNKNOWN_KEY)]
    assert all(value not in message for _, _, message in violations)


def test_a_capability_cannot_carry_a_control_plane_scope() -> None:
    capability = {"name": "summarize", "secret": "execution-token", "scope": "control-plane"}
    violations = _violations(json.dumps({**_base(), "capabilities": [capability]}))

    assert [(pointer, code) for pointer, code, _ in violations] == [
        ("/capabilities/0/scope", ERR_UNKNOWN_KEY)
    ]
    assert all("control-plane" not in message for _, _, message in violations)


@pytest.mark.parametrize(
    "secret",
    [
        "UPPER",
        "under_score",
        "dot.name",
        "slash/name",
        "white space",
        "Bearer abc",
        "ghp_abc",
        "ghs_abc",
        "github_pat_abc",
        "sk-",
        "xoxb-",
    ],
)
def test_a_secret_outside_the_reference_name_grammar_is_rejected(secret: str) -> None:
    capability = {"name": "summarize", "secret": secret}
    violations = _violations(json.dumps({**_base(), "capabilities": [capability]}))

    assert [(pointer, code) for pointer, code, _ in violations] == [
        ("/capabilities/0/secret", ERR_INVALID_PATTERN)
    ]
    assert all(secret not in message for _, _, message in violations)


def test_violations_sort_with_numeric_array_index_awareness() -> None:
    descriptors = {
        "example": RoleDescriptor(
            name="example",
            configuration_schemas={
                "1": {"type": "object", "additionalProperties": False, "properties": {}}
            },
            capability_names=frozenset(),
        )
    }
    capabilities = [{"name": f"cap-{index}", "secret": "execution-token"} for index in range(11)]
    text = json.dumps({**_base(), "role": "example", "capabilities": capabilities})

    with pytest.raises(ManifestError) as excinfo:
        parse_manifest(text, descriptors)

    assert [v.pointer for v in excinfo.value.violations] == [
        f"/capabilities/{index}/name" for index in range(11)
    ]


def test_parsing_the_same_invalid_input_twice_is_identical() -> None:
    text = (FIXTURES / "unknown_key.json").read_text()

    first = _violations(text)
    second = _violations(text)

    assert first
    assert first == second


def test_a_duplicate_key_inside_a_capability_is_rejected() -> None:
    text = (
        '{"manifest_version": "1", "automation": "local-demo", "role": "synthetic",'
        ' "configuration_version": "1", "configuration": {},'
        ' "capabilities": ['
        '{"name": "summarize", "name": "summarize", "secret": "execution-token"}]}'
    )

    assert [(pointer, code) for pointer, code, _ in _violations(text)] == [
        ("/capabilities/0/name", ERR_DUPLICATE_KEY)
    ]


def test_the_error_text_never_echoes_a_value() -> None:
    value = "SECRET-VALUE-123"
    text = json.dumps({**_base(), "prompt": value})

    with pytest.raises(ManifestError) as excinfo:
        parse_manifest(text, DESCRIPTORS)

    assert value not in str(excinfo.value)
    assert value not in repr(excinfo.value.violations)


def test_an_invalid_mapping_is_not_mutated() -> None:
    data = {**_base(), "extra": True}
    before = copy.deepcopy(data)

    with pytest.raises(ManifestError):
        parse_manifest_mapping(data, DESCRIPTORS)

    assert data == before


def test_the_descriptors_are_not_mutated() -> None:
    descriptors = {SYNTHETIC_DESCRIPTOR.name: SYNTHETIC_DESCRIPTOR}
    before = copy.deepcopy(descriptors)

    parse_manifest((FIXTURES / "valid.json").read_text(), descriptors)

    assert descriptors == before


def test_parsing_touches_no_file(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    text = (FIXTURES / "valid.json").read_text()

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("manifest parsing must not read a file")

    monkeypatch.setattr(builtins, "open", refuse)

    manifest = parse_manifest(text, DESCRIPTORS)

    assert manifest.automation == AutomationId("local-demo")


def test_a_duplicate_key_pointer_escapes_the_token() -> None:
    violations = _violations('{"x/y": 1, "x/y": 2}')

    assert any(entry[0] == "/x~1y" for entry in violations)


def test_definition_parameters_are_immutable_after_conversion() -> None:
    manifest = Manifest(
        manifest_version="1",
        automation=AutomationId("example"),
        role="example",
        configuration_version="1",
        configuration={"mode": "safe"},
        capabilities=(),
        lease_ttl_seconds=60,
    )

    with pytest.raises(TypeError):
        definition_from_manifest(manifest).parameters["mode"] = "dangerous"


def test_parsing_never_raises_anything_but_manifest_error() -> None:
    cases = [
        "",
        "\ufeff{}",
        '{"lease_ttl_seconds": NaN}',
        '{"lease_ttl_seconds": Infinity}',
        '{"automation": "\\ud800"}',
        "[" * 100_000 + "]" * 100_000,
        '{"lease_ttl_seconds": ' + "9" * 5000 + "}",
    ]

    for text in cases:
        try:
            parse_manifest(text, DESCRIPTORS)
        except ManifestError:
            continue
        except Exception as error:  # noqa: BLE001
            pytest.fail(f"{type(error).__name__} escaped parse_manifest")


def test_a_long_numeric_key_does_not_leak_a_conversion_error() -> None:
    text = '{"lease_ttl_seconds": 60, "' + "9" * 5000 + '": 1}'

    violations = _violations(text)

    assert ERR_UNKNOWN_KEY in {code for _, code, _ in violations}
