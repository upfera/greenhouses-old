# Automation manifests

A manifest is a portable, vendor-neutral declaration of one automation: its
identity, the role it runs, the versioned configuration that role accepts, the
capabilities it may be granted, and its lease duration. It is a JSON document.
YAML and TOML are out of scope.

Parsing and validation live in `greenhouses.core.manifest`. They are pure: text
or a mapping goes in, a typed `Manifest` or a `ManifestError` comes out. That holds for every input, including text the decoder itself refuses, such as an integer beyond the interpreter's conversion limit. Nothing
here reads a file, the environment or the network. Role-specific schemas live
next to their role in `greenhouses.roles` and are injected as `RoleDescriptor`
values; core never imports a role.

A manifest that parses is not thereby trusted. The `AutomationDefinition` it
converts to still passes `Configuration.validated()` and every runtime check, as
defense in depth.

## The envelope (version `"1"`)

A manifest is a closed object with exactly these keys. Any other key is refused.

| Key | Type | Rule |
| --- | --- | --- |
| `manifest_version` | string | must be `"1"`; any other value is unsupported |
| `automation` | string | the automation identity: `^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$`, at most 63 characters |
| `role` | string | a role name known to the injected descriptors |
| `configuration_version` | string | a version declared by that role's descriptor |
| `configuration` | object | validated against the role's closed schema for that version |
| `capabilities` | array | requirements `{name, secret}`; may be empty, at most 64 entries |
| `lease_ttl_seconds` | integer | `1` to `3600`; defaults to `60` when absent |

`manifest_version`, `automation`, `role`, `configuration_version` and
`configuration` are required. `capabilities` and `lease_ttl_seconds` are
optional.

### Capabilities

Each entry is a closed object with exactly `name` and `secret`:

- `name` must be one of the capability names the role's descriptor declares, and
  must be unique across the array; a duplicate name is refused.
- `secret` is a secret **reference name**, never a value. It uses the same
  grammar as `automation`.
- The scope is always execution and cannot be written. A `scope` key, or any
  other key, is an unknown key.

### The lease

`lease_ttl_seconds` is an integer from `1` to `3600`. When it is absent the
default is `60`.

## The closed schema subset

A role's configuration schema, and the envelope schema, are JSON Schema
documents validated by a small standard-library validator. The repository has no
runtime dependencies, so the validator supports exactly this subset:

`type` (`object`, `string`, `integer`, `array`), `required`, `properties`,
`additionalProperties` (which must be `false` on every object schema), `enum`,
`pattern`, `minLength`, `maxLength`, `minimum`, `maximum`, `items`, `maxItems`.

Any other keyword in a schema, including `$ref`, is refused when the schema is
loaded. An object schema that does not set `additionalProperties: false` is
refused too. There is no general JSON Schema implementation, no remote
reference, and no YAML or TOML.

Configuration values are strings in this version. A role's configuration schema must therefore describe an object whose properties are strings; a descriptor that describes anything else is refused when the role is defined, not when its first manifest is parsed. The string, integer and array
types exist for the envelope fields (`lease_ttl_seconds`, `capabilities`), while
configuration parameters remain string key-values.

## A secret reference name versus a secret value

A manifest carries a secret reference name, not a credential, so this layer
cannot prove that a string is not a credential. The rule is therefore
deterministic and shape-based: the `secret` field must satisfy the same grammar
as `automation` — a leading lowercase letter, then lowercase letters, digits or
single hyphens, at most 63 characters.

A value outside that grammar is rejected at the `secret` pointer: uppercase
letters, underscores, dots, slashes, whitespace, a leading `Bearer `, and
provider token prefixes such as `ghp_`, `ghs_`, `github_pat_`, `sk-` and
`xoxb-`. A credential that satisfies the grammar by coincidence, such as a long
lowercase string without hyphens, is not detectable here and is out of scope.
Rejecting a valid-looking name would break legitimate manifests without adding a
security property, because a secret value has no use in a manifest.

Secret values stay protected where they are actually enforced: grants are
execution-scoped, the executor never sees control-plane secrets, and no secret
value is written to state or artifacts.

## What a manifest cannot carry

A manifest has no field for a secret value, code, prompts, agent identity or
permission policy. Each attempt to add one fails with a violation naming the
location and the rule code, and the offending value never appears in the error
text.

## Errors

Parsing raises `ManifestError`, which carries a tuple of `Violation` values.
Each violation has:

- `pointer`: a JSON Pointer into the manifest, such as `/capabilities/0/secret`;
- `code`: a stable rule code, such as `ERR_UNKNOWN_KEY`, `ERR_INVALID_PATTERN`
  or `ERR_DUPLICATE_KEY`;
- `message`: a description that names the rule and the location, never the
  offending value.

Violations are sorted deterministically by JSON Pointer, with numeric array
index awareness, so `/capabilities/2` sorts before `/capabilities/10`. Identical
input yields identical violations in the same order, with no network
dependency.

Stable codes: `ERR_JSON`, `ERR_DEPTH`, `ERR_DUPLICATE_KEY`, `ERR_UNKNOWN_KEY`,
`ERR_REQUIRED`, `ERR_TYPE`, `ERR_ENUM`, `ERR_INVALID_PATTERN`, `ERR_MIN_LENGTH`,
`ERR_MAX_LENGTH`, `ERR_MINIMUM`, `ERR_MAXIMUM`, `ERR_MAX_ITEMS`,
`ERR_UNSUPPORTED_MANIFEST_VERSION`, `ERR_UNSUPPORTED_CONFIGURATION_VERSION`,
`ERR_UNKNOWN_ROLE`, `ERR_UNKNOWN_CAPABILITY`, `ERR_DUPLICATE_CAPABILITY`,
`ERR_SCHEMA`.

## Examples

A valid manifest:

```json
{
  "manifest_version": "1",
  "automation": "local-demo",
  "role": "synthetic",
  "configuration_version": "1",
  "configuration": {"mode": "safe"},
  "capabilities": [{"name": "summarize", "secret": "execution-token"}],
  "lease_ttl_seconds": 60
}
```

A manifest with an unknown key fails at `/extra` with `ERR_UNKNOWN_KEY`. A
duplicate object key fails at the repeated key with `ERR_DUPLICATE_KEY`. A
`manifest_version` other than `"1"` fails at `/manifest_version` with
`ERR_UNSUPPORTED_MANIFEST_VERSION`. A `secret` outside the name grammar fails at
`/capabilities/0/secret` with `ERR_INVALID_PATTERN`. The fixtures under
`tests/fixtures/manifests/` hold one invalid example per failure mode.

## Limits

- A manifest loader, file reading and the operator workflow are later work.
- Bundles, digests, deployment targets and deployment-specific fields are out of
  scope.
- Triage, Reviewer and Developer role schemas are out of scope; only the
  synthetic role has a descriptor today.
- General JSON Schema, remote references, YAML and TOML are out of scope.
- Detecting a credential that happens to satisfy the reference-name grammar is
  out of scope, as described above.
- Strict `Artifact.from_json` parsing is tracked separately.

## Committed schema

The envelope schema is committed at
[`docs/schemas/manifest-v1.json`](schemas/manifest-v1.json). Its `configuration`
slot is a placeholder: the effective schema for a manifest is that document with
the resolved role's closed configuration schema substituted there. A drift test
keeps the committed copy in step with the parser contract.
