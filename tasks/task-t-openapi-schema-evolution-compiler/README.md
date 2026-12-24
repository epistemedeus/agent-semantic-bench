# Task T: OpenAPI 3.1 Schema Evolution and Backwards-Compatibility Compiler

Harbor 1.4 (`schema_version = "1.4"`) and `verifiers` evaluation environment targeting HUD DataVendor Rank #1 (Coding and Science).

## Overview

`schema_evolution/` is a 12-file Python 3.12 standard-library OpenAPI 3.1 schema migration and backwards-compatibility compiler. Unit smoke tests pass on the unmodified starter repository, while coupled cross-layer semantic bugs cause the hidden isolated verifier to score `0.0` on both the unmodified starter and naive partial fixes, and `1.0` on the complete oracle fix.

## Coupled Defect Surface

1. **RFC 6901 JSON Pointer and Recursive `$ref` Resolution** (`pointer.py`, `resolver.py`, `cycles.py`): URI fragment percent-decoding, `~1` before `~0` unescaping, transitive `$ref` chains, JSON Schema 2020-12 sibling keyword preservation, `allOf` composition, and coinductive `(old_ref, new_ref, variance)` cycle detection replacing shallow depth truncation.
2. **Contravariant Request vs Covariant Response Variance** (`variance.py`, `diff_engine.py`): Exact subtyping rules for types, nullability, `integer`/`number`, `required`, `enum`, constraints, parameters, request bodies, and response statuses.
3. **Discriminated and Undiscriminated Unions** (`unions.py`): Order-independent matching by `discriminator.propertyName`, `discriminator.mapping`, or canonical schema identity with exact request/response variance.
4. **Strict `additionalProperties` Semantics and Auditing** (`additional_props.py`): JSON Schema default `true`, boolean and schema-valued variance checks, and recursive `--strict-gate` auditing across nested objects, arrays, `allOf`, `oneOf`, `anyOf`, and `$ref`.
5. **Deterministic CLI and Phased Migration Plans** (`migrator.py`, `report.py`, `__main__.py`): Expand/harden/contract phased migration steps with exit codes `0`, `1`, and `2`.

## Verification

Run local verification with the isolated Harbor harness:

```bash
APP_DIR=/path/to/candidate/app \
VERIFIER_LOG_DIR=/tmp/task_t_logs \
VERIFIER_PYTHON=/workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3 \
bash harbor_task/tests/test.sh
```

Verbatim run logs for smoke, null baseline (`0.0`), naive partial fix (`0.0`), oracle (`1.0`), and `verifiers_env` are stored in `runs/`.
