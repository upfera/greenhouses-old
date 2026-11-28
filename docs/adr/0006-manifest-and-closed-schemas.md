# ADR 0006: Versioned automation manifests and closed configuration schemas

- Status: accepted
- Date: 2026-11-27
- Partly supersedes: [ADR 0005](0005-configuration-boundary.md)

## Context

Today an automation is defined as an in-code `AutomationDefinition`: a role name,
a configuration version, declared capabilities, string parameters and a lease
TTL. [ADR 0005](0005-configuration-boundary.md) recorded five items that only a
closed schema could define and deliberately left them unbuilt, so the schema
could be designed against the automations that need it. This ADR builds them: a
portable, vendor-neutral manifest that declares an automation, a closed schema
for its operator configuration, and a validator that fails closed.

Configuration is not permission policy, code, prompts or identity, and a manifest
must never be able to carry any of those.

## Decision

### Format and dependencies

The manifest is a JSON document. YAML and TOML are out of scope. No new
dependency is added: the repository has no runtime dependencies and the build is
locked. Schemas are JSON Schema documents validated by a small standard-library
validator supporting exactly this subset: `type` (`object`, `string`,
`integer`, `array`), `required`, `properties`, `additionalProperties` (which must
be `false` on every object schema), `enum`, `pattern`, `minLength`, `maxLength`,
`minimum`, `maximum`, `items`, `maxItems`. Any other keyword in a schema,
including `$ref`, is refused when the schema is loaded.

### Where it lives

Pure parsing and validation (text or mapping in, typed manifest or errors out)
is in `greenhouses.core.manifest`: standard library only, no filesystem,
environment or network access. Role-specific schemas live next to their role in
`greenhouses.roles`; core receives them as injected `RoleDescriptor` values and
never imports a role. Nothing in this task reads a file outside tests;
`AGENTS.md` keeps configuration-file loading in the CLI and profiles.

### Configuration values are strings in this version

Non-string typed configuration values are recorded as a limitation, not built.
The string, integer and array types in the validator exist for envelope fields
(`lease_ttl_seconds`, `capabilities`), while configuration parameters remain
string key-values.

### The manifest (version `"1"`)

A closed object with exactly these keys:

- `manifest_version`: `"1"`. Any other value is refused as unsupported.
- `automation`: the automation identity (lowercase letters, digits, hyphens;
  starting with a letter; max 63 characters).
- `role`: a role name that must be known to the injected role descriptors.
- `configuration_version`: a version declared by the role's descriptor; an
  unknown version is refused.
- `configuration`: an object validated against that role's closed schema for that
  version; every parameter key a role accepts is declared in its schema with a
  type and bounds.
- `capabilities`: an array of requirements `{name, secret}`. `name` must be in
  the role descriptor's declared capability names and unique across the array;
  `secret` is a secret reference name, never a value. An empty array is valid.
  The scope is always execution and cannot be written: a `scope` key, or any
  other key, is an unknown key.
- `lease_ttl_seconds`: an integer from 1 to 3600, default 60 when absent.

A `RoleDescriptor` carries the role name, a mapping from configuration version
to closed schema, and the set of capability names a manifest for that role may
require. One descriptor is provided, for the existing synthetic role.

Parsing returns a typed `Manifest`; `definition_from_manifest` translates it to
the existing `AutomationDefinition`. A manifest that parses is not thereby
trusted: `Configuration.validated()` and every runtime flow check still run as
defense in depth.

### A secret value versus a reference name

A manifest carries a secret **reference name**, not a credential, so this layer
cannot prove that a string is not a credential. The rule is therefore
deterministic and shape-based: the `secret` field must satisfy the same grammar
as `automation` — a leading lowercase letter, then lowercase letters, digits or
single hyphens, at most 63 characters.

A value outside that grammar is rejected at the `secret` pointer: uppercase
letters, underscores, dots, slashes, whitespace, a leading `Bearer `, and
provider token prefixes such as `ghp_`, `ghs_`, `github_pat_`, `sk-` and
`xoxb-`. A credential that satisfies the grammar by coincidence, such as a long
lowercase string without hyphens, is not detectable here and is out of scope.
That is a deliberate limitation, not an open question: rejecting a valid-looking
name would break legitimate manifests without adding a security property, because
a secret value has no use in a manifest.

Secret values stay protected where they are actually enforced: grants are
execution-scoped, the executor never sees control-plane secrets, and no secret
value is written to state or artifacts.

### Errors

Parsing raises `ManifestError`, carrying a list of violations. Each violation has
a `pointer` (a JSON Pointer, e.g. `/capabilities/0/secret`), a stable rule `code`
(e.g. `ERR_UNKNOWN_KEY`, `ERR_INVALID_PATTERN`, `ERR_DUPLICATE_KEY`) and a
message. A message names the rule and the location but never echoes the offending
value. Violations are sorted deterministically by JSON Pointer, with numeric
array index awareness. Duplicate object keys are rejected during JSON parsing
(`json.loads(..., object_pairs_hook=...)`), and recursion depth limits and
exception wrapping fail closed on malformed deeply nested JSON.

### Resolving the five items recorded in ADR 0005

1. **Capability catalogue.** The per-role declared set. A descriptor declares the
   capability names a manifest for that role may require, and an undeclared name
   is refused at configuration time rather than at grant time.
2. **Lease bounds.** 1 to 3600 seconds, default 60.
3. **Execution parameters schema.** Typed by the role's closed schema. Every
   parameter a role accepts is declared with a type and bounds; an undeclared key
   is refused.
4. **The manifest itself.** This specification. Version selection, identity and
   the definition are carried by the version-`"1"` manifest rather than by an
   in-code `AutomationDefinition`.
5. **Approval provenance.** Remains a later policy field and is not added here.

## Correcting ADR 0005

ADR 0005 is partly superseded by this ADR: the manifest format and closed
configuration schemas it deferred now exist. Its "Implemented and planned"
counterpart in `docs/architecture.md` moves accordingly.

ADR 0005's decision section said "The `parameters` mapping flows from a trigger
into an `ExecutionRequest` unchanged". That sentence is stale: the same ADR's
final section, and `RunService._parameters`, establish that a definition is
supervisor policy and a trigger is input, so the definition wins on every key it
sets and a trigger may only add keys the definition does not set. ADR 0005 has
been corrected to match definition precedence.

## Consequences

- An automation is declared in a portable document, and a manifest cannot carry a
  secret value, code, prompts, identity or permission policy.
- Unknown keys, duplicate keys, unsupported versions, wrong types, out-of-bounds
  values, unknown roles, duplicate capabilities and undeclared capabilities each
  fail closed with an actionable violation.
- Validation is deterministic and offline, and an invalid manifest mutates
  nothing.
- Adding another role means adding its descriptor and closed schema in
  `greenhouses.roles`, with no change to core.
- A manifest loader, file reading and the operator workflow remain later work.
