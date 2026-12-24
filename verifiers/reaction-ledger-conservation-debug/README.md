# reaction-ledger-conservation-debug (Prime Intellect verifiers package)

A self-contained, deterministic RL environment for long-horizon scientific coding and physical conservation debugging (`A + B <-> C -> D` non-isothermal chemical kinetics simulator).

## Compatibility

- Prime Intellect `verifiers` v1 style: exports `ReactionLedgerTaskset`, `ReactionLedgerTask`, `ReactionLedgerTaskData`, and `ReactionLedgerConfig` from `reaction_ledger_conservation_debug`.
- Prime Intellect `verifiers` v0 style: exports `load_environment(...)` and registers the `verifiers.environments` entry point.
- Zero mandatory runtime or network dependencies (Python 3.11+ standard library only).

## Reference Agents

- `noop_agent`: leaves the buggy workspace untouched (smoke tests pass; hidden verifier scores `0.0`).
- `naive_patch_agent`: fixes only unit conversion constants (hidden verifier scores `0.0`).
- `oracle_agent`: repairs all 5 coupled root causes (hidden verifier scores `1.0`).
