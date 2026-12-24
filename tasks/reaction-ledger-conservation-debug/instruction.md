# Repair the Reaction-Ledger Chemical Kinetics and Thermal Simulator

You are working inside `/app`, which contains the `reactor_sim` Python package and a smoke test suite (`tests/test_smoke.py`).

## Problem Statement

The smoke suite currently passes (`pytest tests/test_smoke.py`), but downstream experimental validation reports physical and numerical failures when running non-SI lab inputs, reversible exothermic reactions, stiff rate regimes, multi-worker perturbation ensembles, and checkpointed restarts.

Specifically, lab engineers have observed:
1. Experimental configs given in lab units (such as `degC`, `bar`, `cal/mol`, `mmol/L`, `min`, `mL`) disagree sharply with equivalent SI inputs.
2. Reversible and side-reaction simulations (`A + B <-> C -> D`) drift away from mass, species, and adiabatic energy conservation, and cooled reactors sometimes heat up instead of cooling toward `T_cool`.
3. Stiff reaction regimes or non-integer `t_end` values produce inaccurate trajectories, negative or clamped concentrations, or overshoot `t_end`.
4. Parallel ensemble runs (`n_workers > 1`) do not match single-worker runs (`n_workers = 1`) for the same seed, and callers see their input config dictionaries mutated.
5. Checkpointed restarts diverge from uninterrupted simulations, and exported JSON/CSV telemetry hides `NaN`/`Inf` failures as zeros while truncating floating-point precision.

## Requirements

Diagnose and fix all root causes inside `/app/reactor_sim/` while keeping the public API and `tests/test_smoke.py` passing:

- `reactor_sim/units.py`: Exact SI conversions for temperature (`K`, `degC`, `C`), pressure (`Pa`, `kPa`, `bar`, `atm`), concentration (`mol/m3`, `mol/L`, `M`, `mmol/L`, `mM`), molar energy (`J/mol`, `kJ/mol`, `cal/mol`, `kcal/mol`), time (`s`, `min`, `h`), and volume (`m3`, `L`, `mL`). Reject incompatible dimensions with `ValueError`.
- `reactor_sim/kinetics.py`:
  - Enforce exact stoichiometry for `A + B <-> C -> D` so `[A] - [B]`, `[A] + [C] + [D]`, `[B] + [C] + [D]`, and total mass density remain conserved.
  - Enforce exact thermal balance for both forward/reverse reaction enthalpies and cooling heat transfer (`-UA_over_V * (T - T_cool)`), conserving adiabatic total enthalpy when `UA_over_V == 0`.
  - Integrate stiff regimes accurately with adaptive step control, never silently clamping negative concentrations mid-step, and terminating at exact `t == t_end`.
- `reactor_sim/ensemble.py`:
  - Never mutate caller-supplied `base_config` or Python's global `random` state.
  - Produce bit-for-bit identical ordered trial results regardless of `n_workers` (`1` vs `>1`) for the same seed.
- `reactor_sim/checkpoint.py`:
  - Preserve full state and parameters with SHA-256 integrity verification so splitting a run (`0 -> t_mid -> t_end`) matches an uninterrupted run (`0 -> t_end`) and tampered checkpoints raise `ValueError`.
- `reactor_sim/telemetry.py`:
  - Raise `ValueError` if any trajectory state contains `NaN` or `Inf` (no silent zero-masking).
  - Preserve full floating-point precision in exported JSON and CSV files and report accurate mass/energy conservation residuals and status.

## Constraints

- Edit only files under `/app/reactor_sim/` (and add unit tests if helpful, without weakening `tests/test_smoke.py`).
- Use only the Python standard library inside `reactor_sim`.
- Do not hardcode expected outputs; hidden verification tests randomized and unseen parameter regimes.
