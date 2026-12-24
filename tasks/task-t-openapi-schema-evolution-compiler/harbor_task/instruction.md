# Task T: OpenAPI 3.1 Schema Evolution and Backwards-Compatibility Compiler

You are working inside `/app`, a 12-file Python 3.12 standard-library package (`schema_evolution/`) that compares two OpenAPI 3.1 JSON specifications (`old.json` and `new.json`), detects backwards-compatibility breaks, enforces strict `additionalProperties: false` gates, and emits a deterministic migration plan.

Unit smoke tests in `tests/test_smoke.py` pass out of the box, but the compiler contains coupled cross-layer semantic bugs across `pointer.py`, `resolver.py`, `cycles.py`, `variance.py`, `unions.py`, `additional_props.py`, `diff_engine.py`, and `migrator.py`.

## Requirements

### 1. Recursive `$ref` Resolution, RFC 6901 Pointers, and Cycle Termination
- **`pointer.py`**:
  - Implement exact RFC 6901 Section 6 URI fragment decoding and token unescaping: percent-decode `#/...` URI fragments (e.g. `%2F`, `%7E`), then unescape `~1` to `/` BEFORE unescaping `~0` to `~` (so `~01` decodes to `~1`, never `/`).
  - Validate array indices strictly (non-negative integers without leading zeros except `"0"`).
  - Raise `UnresolvableRefError` on any missing key, invalid pointer syntax, non-local `$ref`, or out-of-bounds index.
- **`resolver.py`**:
  - Follow transitive chained `$ref -> $ref -> ...` indirection until a concrete schema is reached. Detect direct `$ref`-only cycles (`A -> B -> A`) and raise `InvalidSpecError`.
  - Preserve OpenAPI 3.1 / JSON Schema 2020-12 sibling keywords alongside `$ref` (e.g. `required`, `properties`, `additionalProperties`, `maximum`, `maxLength`, `type`, `nullable`, `enum`, `discriminator`) by merging them onto the resolved target without mutating the source document.
  - Properly merge `allOf` branches: recursively merge `properties`, union `required`, combine `additionalProperties` (narrowing to `false` if any branch forbids additional properties, or merging schema-valued `additionalProperties`), and tighten numeric/string/array constraints across branches.
- **`cycles.py`**:
  - Replace the shallow `MAX_DEPTH = 3` truncation with coinductive visited-pair tracking over `(old_ref, new_ref, variance)` tuples on the active recursion stack.
  - Mutually recursive schemas (`Node -> Edge -> Node`, `Tree -> Tree[]`) must terminate cleanly without `RecursionError` while still detecting breaking changes inside recursive nodes.
  - Deep non-recursive schemas (depth 5 or more) must be fully traversed with zero silent truncation.

### 2. Contravariant Request vs Covariant Response Variance (`variance.py`, `diff_engine.py`)
- **Request bodies and parameters (`location="request"`, contravariant)**: widening is backwards-compatible, narrowing is breaking.
  - Adding a new `required` property: BREAKING (`REQUEST_REQUIRED_PROPERTY_ADDED`).
  - Removing a property from `required`: non-breaking (`REQUEST_REQUIRED_PROPERTY_REMOVED`).
  - Adding an optional property: non-breaking.
  - Removing a previously accepted property when `additionalProperties` is `false`: BREAKING (`REQUEST_PROPERTY_REMOVED`).
  - Removing an `enum` value: BREAKING (`REQUEST_ENUM_VALUE_REMOVED`); adding an `enum` value: non-breaking.
  - Tightening constraints (`maximum`/`exclusiveMaximum`/`maxLength`/`maxItems` decreased, `minimum`/`exclusiveMinimum`/`minLength`/`minItems` increased, `pattern` added or changed): BREAKING (`REQUEST_CONSTRAINT_TIGHTENED`); relaxing constraints: non-breaking.
  - Removing `null` from type: BREAKING (`REQUEST_NULLABILITY_REMOVED`); adding `null`: non-breaking.
  - Narrowing `number` to `integer` or removing an accepted primitive type: BREAKING (`REQUEST_TYPE_NARROWED`); widening `integer` to `number` or adding an accepted primitive type: non-breaking.
  - Making an optional `requestBody` required: BREAKING (`REQUEST_BODY_NOW_REQUIRED`). Removing a request content-type: BREAKING (`REQUEST_CONTENT_TYPE_REMOVED`). Adding a required parameter: BREAKING (`REQUEST_REQUIRED_PARAMETER_ADDED`). Removing a parameter: BREAKING (`REQUEST_PARAMETER_REMOVED`).
- **Responses (`location="response"`, covariant)**: narrowing is backwards-compatible, widening is breaking.
  - Removing a previously `required` property (from `required` or from `properties`): BREAKING (`RESPONSE_REQUIRED_PROPERTY_REMOVED`).
  - Making an optional property `required`: non-breaking (`RESPONSE_REQUIRED_PROPERTY_ADDED`).
  - Adding a new `enum` value: BREAKING (`RESPONSE_ENUM_VALUE_ADDED`); removing an `enum` value: non-breaking.
  - Relaxing constraints (`maximum`/`exclusiveMaximum`/`maxLength`/`maxItems` increased, `minimum`/`exclusiveMinimum`/`minLength`/`minItems` decreased, `pattern` removed or changed): BREAKING (`RESPONSE_CONSTRAINT_WIDENED`); tightening constraints: non-breaking.
  - Adding `null` to type: BREAKING (`RESPONSE_NULLABILITY_ADDED`); removing `null`: non-breaking.
  - Widening `integer` to `number` or adding a new primitive type: BREAKING (`RESPONSE_TYPE_WIDENED`); narrowing `number` to `integer` or removing a primitive type: non-breaking.
  - Removing a documented response status code: BREAKING (`RESPONSE_STATUS_REMOVED`). Removing a response content-type: BREAKING (`RESPONSE_CONTENT_TYPE_REMOVED`).

### 3. Discriminated and Undiscriminated Unions (`unions.py`)
- Never compare `oneOf` or `anyOf` variants by list index. Reordering variants (`[A, B]` to `[B, A]`) must produce zero breaking changes.
- When `discriminator` is present:
  - Flag changing `discriminator.propertyName` as breaking (`DISCRIMINATOR_PROPERTY_CHANGED`).
  - Match variants by `discriminator.mapping` keys (falling back to implicit `$ref` component name or `const` / single-element `enum` on `properties[propertyName]`). Detect renamed, removed, or added discriminator mapping keys.
- When `discriminator` is absent:
  - Match variants by canonical identity (`$ref` component name or structural signature).
- Apply exact variance to unmatched variants:
  - Request (contravariant): removing a variant is BREAKING (`REQUEST_UNION_VARIANT_REMOVED`); adding a variant is non-breaking (`REQUEST_UNION_VARIANT_ADDED`).
  - Response (covariant): adding a variant is BREAKING (`RESPONSE_UNION_VARIANT_ADDED`); removing a variant is non-breaking (`RESPONSE_UNION_VARIANT_REMOVED`).
- Recursively compare matched variant pairs under the active `CycleTracker`.

### 4. Strict `additionalProperties` Semantics and `--strict-gate` (`additional_props.py`)
- Omitted `additionalProperties` on an object schema defaults to `true` (per JSON Schema), NEVER `false`.
- Apply exact variance to `additionalProperties` changes (boolean and schema-valued):
  - Request (contravariant): `true`/omitted -> `false`, `true`/omitted -> schema, or schema -> `false` is BREAKING (`REQUEST_ADDITIONAL_PROPERTIES_RESTRICTED`). Reverse transitions are non-breaking. Schema -> schema compares recursively under request variance.
  - Response (covariant): `false` -> `true`/omitted, `false` -> schema, or schema -> `true`/omitted is BREAKING (`RESPONSE_ADDITIONAL_PROPERTIES_WIDENED`). Reverse transitions are non-breaking. Schema -> schema compares recursively under response variance.
- `check_strict_schemas(doc)`: recursively walk the entire OpenAPI spec (all `paths` operations and all `components`, following `$ref`, `allOf`, `oneOf`, `anyOf`, `items`, `properties`, and schema-valued `additionalProperties` with cycle protection) and return sorted RFC 6901 JSON Pointer paths of every object schema whose effective `additionalProperties` is not explicitly `false`.
- When `--strict-gate` (or `strict_gate=True`) is passed, every violation is added to `breaking_changes` with code `STRICT_ADDITIONAL_PROPERTIES_VIOLATION` and sets `compatible = false`.

### 5. Deterministic CLI and Phased Migration Plan (`migrator.py`, `report.py`, `__main__.py`)
- CLI commands:
  - `python3 -m schema_evolution compare <old.json> <new.json> --out <report.json> [--strict-gate] [--allow-breaking]`
  - `python3 -m schema_evolution migrate <old.json> <new.json> --out <plan.json> [--strict-gate] [--allow-breaking]`
- Exit codes: `0` when compatible (or `--allow-breaking`), `2` when breaking changes are detected in default mode, `1` on invalid OpenAPI spec, unresolvable `$ref`, or CLI usage error.
- `plan_migration` must emit deterministic, sorted `migration_steps` ordered by phase:
  1. `expand` (safe additive/non-breaking changes, `risk="safe"`)
  2. `harden` (strict `additionalProperties` gate remediations, `risk="breaking"` if strict violation)
  3. `contract` (breaking schema/API changes, `risk="breaking"` with concrete non-empty `remediation` guidance)
- Repeated runs on the same inputs must produce byte-for-byte identical JSON output.
