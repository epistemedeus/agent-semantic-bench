#!/usr/bin/env bash
set -euo pipefail
TARGET_DIR="${TARGET_DIR:-/app}"
PKG_DIR="${TARGET_DIR}/reactor_sim"

cat <<'EOF' > "${PKG_DIR}/units.py"
"""SI unit parsing and conversion utilities."""

from __future__ import annotations

from typing import Tuple

_DIMENSION_FACTORS = {
    "pressure": {
        "Pa": 1.0,
        "kPa": 1e3,
        "bar": 1e5,
        "atm": 101325.0,
    },
    "concentration": {
        "mol/m3": 1.0,
        "mol/L": 1e3,
        "M": 1e3,
        "mmol/L": 1.0,
        "mM": 1.0,
    },
    "molar_energy": {
        "J/mol": 1.0,
        "kJ/mol": 1e3,
        "cal/mol": 4.184,
        "kcal/mol": 4184.0,
    },
    "time": {
        "s": 1.0,
        "min": 60.0,
        "h": 3600.0,
    },
    "volume": {
        "m3": 1.0,
        "L": 1e-3,
        "mL": 1e-6,
    },
}

_UNIT_TO_DIM = {
    unit: dim
    for dim, table in _DIMENSION_FACTORS.items()
    for unit in table
}
_UNIT_TO_DIM["K"] = "temperature"
_UNIT_TO_DIM["degC"] = "temperature"
_UNIT_TO_DIM["C"] = "temperature"


def parse_quantity(spec: str | float | int, default_unit: str) -> Tuple[float, str]:
    """Parse a scalar or '<value> <unit>' string."""
    if isinstance(spec, (int, float)):
        return float(spec), default_unit
    parts = str(spec).strip().split()
    if len(parts) == 1:
        return float(parts[0]), default_unit
    if len(parts) != 2:
        raise ValueError(f"Invalid quantity specification: {spec!r}")
    return float(parts[0]), parts[1]


def to_si(spec: str | float | int, target_unit: str) -> float:
    """Convert a quantity into the requested SI base unit."""
    if target_unit not in _UNIT_TO_DIM:
        raise ValueError(f"Unsupported target unit: {target_unit!r}")
    val, unit = parse_quantity(spec, target_unit)
    if unit not in _UNIT_TO_DIM:
        raise ValueError(f"Unsupported source unit: {unit!r}")
    src_dim = _UNIT_TO_DIM[unit]
    dst_dim = _UNIT_TO_DIM[target_unit]
    if src_dim != dst_dim:
        raise ValueError(f"Incompatible dimensions: {unit} ({src_dim}) -> {target_unit} ({dst_dim})")

    if src_dim == "temperature":
        if unit in ("degC", "C"):
            kelvin = val + 273.15
        else:
            kelvin = val
        if target_unit == "K":
            return kelvin
        return kelvin - 273.15

    table = _DIMENSION_FACTORS[src_dim]
    si_val = val * table[unit]
    return si_val / table[target_unit]
EOF

cat <<'EOF' > "${PKG_DIR}/kinetics.py"
"""Coupled chemical kinetics and thermal-balance ODE solver for A + B <-> C -> D."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any, Dict, List

from .units import to_si

R_GAS = 8.31446261815324  # J / (mol * K)


@dataclass
class ReactionParams:
    k1_0: float = 2.5e5       # m3 / (mol * s) for A + B -> C
    ea1: float = 42000.0      # J / mol
    k2_0: float = 0.0         # 1 / s for C -> A + B
    ea2: float = 55000.0      # J / mol
    k3_0: float = 1.0e4       # 1 / s for C -> D
    ea3: float = 48000.0      # J / mol
    dh1: float = -45000.0     # J / mol for A + B -> C
    dh3: float = -18000.0     # J / mol for C -> D
    rho_cp: float = 4.184e6   # J / (m3 * K)
    ua_over_v: float = 0.0    # W / (m3 * K)
    t_cool: float = 300.0     # K
    molar_mass_a: float = 0.044
    molar_mass_b: float = 0.056
    molar_mass_c: float = 0.100
    molar_mass_d: float = 0.100

    @classmethod
    def from_config(cls, cfg: Dict[str, Any]) -> "ReactionParams":
        return cls(
            k1_0=float(cfg.get("k1_0", 2.5e5)),
            ea1=to_si(cfg.get("ea1", 42000.0), "J/mol"),
            k2_0=float(cfg.get("k2_0", 0.0)),
            ea2=to_si(cfg.get("ea2", 55000.0), "J/mol"),
            k3_0=float(cfg.get("k3_0", 1.0e4)),
            ea3=to_si(cfg.get("ea3", 48000.0), "J/mol"),
            dh1=to_si(cfg.get("dh1", -45000.0), "J/mol"),
            dh3=to_si(cfg.get("dh3", -18000.0), "J/mol"),
            rho_cp=float(cfg.get("rho_cp", 4.184e6)),
            ua_over_v=float(cfg.get("ua_over_v", 0.0)),
            t_cool=to_si(cfg.get("t_cool", 300.0), "K"),
            molar_mass_a=float(cfg.get("molar_mass_a", 0.044)),
            molar_mass_b=float(cfg.get("molar_mass_b", 0.056)),
            molar_mass_c=float(cfg.get("molar_mass_c", 0.100)),
            molar_mass_d=float(cfg.get("molar_mass_d", 0.100)),
        )


@dataclass
class ReactionState:
    t: float
    a: float
    b: float
    c: float
    d: float
    temp: float

    def as_dict(self) -> Dict[str, float]:
        return asdict(self)

    def total_mass_density(self, params: ReactionParams) -> float:
        return (
            params.molar_mass_a * self.a
            + params.molar_mass_b * self.b
            + params.molar_mass_c * self.c
            + params.molar_mass_d * self.d
        )

    def adiabatic_enthalpy_density(self, params: ReactionParams) -> float:
        """Conserved quantity when ua_over_v == 0: rho*Cp*T + dh1*(C + D) + dh3*D."""
        return params.rho_cp * self.temp + params.dh1 * (self.c + self.d) + params.dh3 * self.d


@dataclass
class SimulationResult:
    params: ReactionParams
    trajectory: List[ReactionState]

    @property
    def final_state(self) -> ReactionState:
        return self.trajectory[-1]


def arrhenius(k0: float, ea: float, temp: float) -> float:
    if k0 == 0.0:
        return 0.0
    if not math.isfinite(temp) or temp <= 0.0:
        raise ValueError(f"Non-positive or non-finite temperature: {temp}")
    return k0 * math.exp(-ea / (R_GAS * temp))


def rhs(state: ReactionState, params: ReactionParams) -> tuple[float, float, float, float, float]:
    k1 = arrhenius(params.k1_0, params.ea1, state.temp)
    k2 = arrhenius(params.k2_0, params.ea2, state.temp)
    k3 = arrhenius(params.k3_0, params.ea3, state.temp)

    r1 = k1 * state.a * state.b
    r2 = k2 * state.c
    r3 = k3 * state.c

    da = -r1 + r2
    db = -r1 + r2
    dc = r1 - r2 - r3
    dd = r3

    q_rxn = -(params.dh1 * (r1 - r2) + params.dh3 * r3)
    q_cool = -params.ua_over_v * (state.temp - params.t_cool)
    dtemp = (q_rxn + q_cool) / params.rho_cp
    return da, db, dc, dd, dtemp


def step_rk4(state: ReactionState, params: ReactionParams, dt: float) -> ReactionState:
    def add_scaled(s: ReactionState, k: tuple[float, float, float, float, float], scale: float) -> ReactionState:
        return ReactionState(
            t=s.t + scale,
            a=s.a + scale * k[0],
            b=s.b + scale * k[1],
            c=s.c + scale * k[2],
            d=s.d + scale * k[3],
            temp=s.temp + scale * k[4],
        )

    k1 = rhs(state, params)
    k2 = rhs(add_scaled(state, k1, 0.5 * dt), params)
    k3 = rhs(add_scaled(state, k2, 0.5 * dt), params)
    k4 = rhs(add_scaled(state, k3, dt), params)

    return ReactionState(
        t=state.t + dt,
        a=state.a + (dt / 6.0) * (k1[0] + 2.0 * k2[0] + 2.0 * k3[0] + k4[0]),
        b=state.b + (dt / 6.0) * (k1[1] + 2.0 * k2[1] + 2.0 * k3[1] + k4[1]),
        c=state.c + (dt / 6.0) * (k1[2] + 2.0 * k2[2] + 2.0 * k3[2] + k4[2]),
        d=state.d + (dt / 6.0) * (k1[3] + 2.0 * k2[3] + 2.0 * k3[3] + k4[3]),
        temp=state.temp + (dt / 6.0) * (k1[4] + 2.0 * k2[4] + 2.0 * k3[4] + k4[4]),
    )


def _state_valid(st: ReactionState) -> bool:
    vals = (st.t, st.a, st.b, st.c, st.d, st.temp)
    if not all(math.isfinite(v) for v in vals):
        return False
    if st.temp <= 0.0:
        return False
    if min(st.a, st.b, st.c, st.d) < -1e-12:
        return False
    return True


def _step_error(s1: ReactionState, s2: ReactionState, rtol: float, atol: float) -> float:
    pairs = (
        (s1.a, s2.a),
        (s1.b, s2.b),
        (s1.c, s2.c),
        (s1.d, s2.d),
        (s1.temp, s2.temp),
    )
    err = 0.0
    for v1, v2 in pairs:
        scale = atol + rtol * max(abs(v1), abs(v2))
        err = max(err, abs(v1 - v2) / scale)
    return err / 15.0


def _advance_adaptive(
    state: ReactionState,
    params: ReactionParams,
    target_t: float,
    h_init: float,
    rtol: float = 1e-8,
    atol: float = 1e-10,
) -> ReactionState:
    h = min(h_init, target_t - state.t)
    min_h = 1e-12
    cur = state
    while cur.t < target_t - 1e-13:
        rem = target_t - cur.t
        if h > rem:
            h = rem
        try:
            full = step_rk4(cur, params, h)
            half = step_rk4(cur, params, 0.5 * h)
            two_half = step_rk4(half, params, 0.5 * h)
        except ValueError:
            full = None
            two_half = None

        if full is None or two_half is None or not _state_valid(full) or not _state_valid(two_half):
            h *= 0.5
            if h < min_h:
                raise RuntimeError("Adaptive RK4 failed to find a valid step size")
            continue

        err = _step_error(full, two_half, rtol=rtol, atol=atol)
        if err <= 1.0:
            # Accept the more accurate two-half step (exact conservation holds because RK4 is linear-invariant)
            cur = two_half
            if err < 0.05:
                h = min(h * 2.0, h_init)
        else:
            factor = max(0.2, min(0.5, 0.9 * (err ** -0.2)))
            h *= factor
            if h < min_h:
                raise RuntimeError("Adaptive RK4 exceeded minimum step size")

    # Snap final timestamp to exact target_t to avoid floating-point drift
    return ReactionState(
        t=target_t,
        a=cur.a,
        b=cur.b,
        c=cur.c,
        d=cur.d,
        temp=cur.temp,
    )


def build_initial_state(cfg: Dict[str, Any]) -> ReactionState:
    return ReactionState(
        t=to_si(cfg.get("t0", 0.0), "s"),
        a=to_si(cfg.get("a0", 100.0), "mol/m3"),
        b=to_si(cfg.get("b0", 100.0), "mol/m3"),
        c=to_si(cfg.get("c0", 0.0), "mol/m3"),
        d=to_si(cfg.get("d0", 0.0), "mol/m3"),
        temp=to_si(cfg.get("temp0", 300.0), "K"),
    )


def simulate_batch(
    config: Dict[str, Any],
    *,
    t_end: float | str | None = None,
    dt: float | str = 0.1,
    initial_state: ReactionState | None = None,
    rtol: float = 1e-8,
    atol: float = 1e-10,
) -> SimulationResult:
    """Run batch simulation from initial state to exact t_end with adaptive RK4 sub-stepping."""
    params = ReactionParams.from_config(config)
    state = initial_state if initial_state is not None else build_initial_state(config)
    end_t = to_si(t_end if t_end is not None else config.get("t_end", 1.0), "s")
    step_dt = to_si(dt, "s")
    if step_dt <= 0.0:
        raise ValueError("dt must be positive")
    if end_t < state.t - 1e-12:
        raise ValueError("t_end must be >= initial time")

    traj = [state]
    if abs(end_t - state.t) <= 1e-12:
        return SimulationResult(params=params, trajectory=traj)

    while state.t < end_t - 1e-12:
        next_t = min(state.t + step_dt, end_t)
        state = _advance_adaptive(state, params, next_t, min(step_dt, next_t - state.t), rtol=rtol, atol=atol)
        traj.append(state)
    return SimulationResult(params=params, trajectory=traj)
EOF

cat <<'EOF' > "${PKG_DIR}/ensemble.py"
"""Stochastic parameter-perturbation ensemble runner."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import random
from typing import Any, Dict, List

from .kinetics import simulate_batch
from .telemetry import summarize_run
from .units import to_si


def _trial_seed(master_seed: int, trial_idx: int) -> int:
    digest = hashlib.sha256(f"{master_seed}:{trial_idx}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def run_ensemble(
    base_config: Dict[str, Any],
    *,
    n_trials: int = 8,
    seed: int = 42,
    temp_sigma_k: float = 1.5,
    k1_rel_sigma: float = 0.05,
    n_workers: int = 1,
    dt: float = 0.1,
) -> List[Dict[str, Any]]:
    """Run n_trials perturbed simulations with deterministic per-trial RNG seeding."""
    if n_trials <= 0:
        raise ValueError("n_trials must be positive")
    if n_workers <= 0:
        raise ValueError("n_workers must be positive")

    base_snapshot = copy.deepcopy(base_config)
    base_temp_k = to_si(base_snapshot.get("temp0", 300.0), "K")
    base_k1_0 = float(base_snapshot.get("k1_0", 2.5e5))

    def _run_one(trial_idx: int) -> Dict[str, Any]:
        rng = random.Random(_trial_seed(seed, trial_idx))
        cfg = copy.deepcopy(base_snapshot)
        cfg["temp0"] = base_temp_k + rng.gauss(0.0, temp_sigma_k)
        cfg["k1_0"] = max(1e-12, base_k1_0 * (1.0 + rng.gauss(0.0, k1_rel_sigma)))
        res = simulate_batch(cfg, dt=dt)
        summary = summarize_run(res)
        summary["trial_idx"] = trial_idx
        summary["perturbed_temp0"] = cfg["temp0"]
        summary["perturbed_k1_0"] = cfg["k1_0"]
        return summary

    if n_workers == 1:
        return [_run_one(i) for i in range(n_trials)]

    with ThreadPoolExecutor(max_workers=n_workers) as pool:
        results = list(pool.map(_run_one, range(n_trials)))
    results.sort(key=lambda item: item["trial_idx"])
    return results
EOF

cat <<'EOF' > "${PKG_DIR}/checkpoint.py"
"""Checkpoint save, load, and resume utilities."""

from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Tuple

from .kinetics import ReactionParams, ReactionState, SimulationResult, simulate_batch


def _compute_digest(body: Dict[str, Any]) -> str:
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def save_checkpoint(path: str | Path, result: SimulationResult) -> Path:
    """Save complete final simulation state, parameters, and SHA-256 digest."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    final = result.final_state
    body = {
        "schema": "reactor-checkpoint-v2",
        "params": asdict(result.params),
        "state": {
            "t": final.t,
            "a": final.a,
            "b": final.b,
            "c": final.c,
            "d": final.d,
            "temp": final.temp,
        },
    }
    payload = {
        **body,
        "sha256": _compute_digest(body),
    }
    out.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return out


def load_checkpoint(path: str | Path) -> Tuple[ReactionParams, ReactionState]:
    """Load and integrity-verify checkpoint state and parameters from JSON."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if "sha256" not in raw:
        raise ValueError("Checkpoint missing required sha256 integrity digest")
    expected_hash = raw["sha256"]
    body = {k: v for k, v in raw.items() if k != "sha256"}
    actual_hash = _compute_digest(body)
    if actual_hash != expected_hash:
        raise ValueError("Checkpoint integrity verification failed: sha256 mismatch")

    params = ReactionParams(**body["params"])
    st = body["state"]
    for key in ("t", "a", "b", "c", "d", "temp"):
        if key not in st:
            raise ValueError(f"Checkpoint state missing required field: {key}")
    state = ReactionState(
        t=float(st["t"]),
        a=float(st["a"]),
        b=float(st["b"]),
        c=float(st["c"]),
        d=float(st["d"]),
        temp=float(st["temp"]),
    )
    return params, state


def resume_simulation(
    checkpoint_path: str | Path,
    *,
    t_end: float | str,
    dt: float | str = 0.1,
) -> SimulationResult:
    """Resume a batch simulation from a verified checkpoint."""
    params, state = load_checkpoint(checkpoint_path)
    cfg: Dict[str, Any] = asdict(params)
    return simulate_batch(cfg, t_end=t_end, dt=dt, initial_state=state)
EOF

cat <<'EOF' > "${PKG_DIR}/telemetry.py"
"""Telemetry summarization and JSON/CSV export."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any, Dict

from .kinetics import ReactionState, SimulationResult

CONSERVATION_RTOL = 1e-6


def _require_finite(val: float, field: str) -> float:
    if not math.isfinite(val):
        raise ValueError(f"Non-finite telemetry value for {field}: {val!r}")
    return float(val)


def _validate_state(st: ReactionState) -> None:
    _require_finite(st.t, "t")
    _require_finite(st.a, "a")
    _require_finite(st.b, "b")
    _require_finite(st.c, "c")
    _require_finite(st.d, "d")
    _require_finite(st.temp, "temp")


def summarize_run(result: SimulationResult) -> Dict[str, Any]:
    """Compute exact summary metrics and conservation residuals."""
    if not result.trajectory:
        raise ValueError("Empty trajectory")
    for st in result.trajectory:
        _validate_state(st)

    s0 = result.trajectory[0]
    sf = result.trajectory[-1]
    p = result.params

    m0 = s0.total_mass_density(p)
    mf = sf.total_mass_density(p)
    mass_rel_err = abs(mf - m0) / max(abs(m0), 1e-12)

    h0 = s0.adiabatic_enthalpy_density(p)
    hf = sf.adiabatic_enthalpy_density(p)
    enthalpy_rel_err = abs(hf - h0) / max(abs(h0), 1e-12) if p.ua_over_v == 0.0 else None

    species_a_err = abs((sf.a + sf.c + sf.d) - (s0.a + s0.c + s0.d)) / max(abs(s0.a + s0.c + s0.d), 1e-12)
    species_b_err = abs((sf.b + sf.c + sf.d) - (s0.b + s0.c + s0.d)) / max(abs(s0.b + s0.c + s0.d), 1e-12)

    ok = mass_rel_err <= CONSERVATION_RTOL and species_a_err <= CONSERVATION_RTOL and species_b_err <= CONSERVATION_RTOL
    if enthalpy_rel_err is not None and enthalpy_rel_err > CONSERVATION_RTOL:
        ok = False

    return {
        "steps": len(result.trajectory) - 1,
        "t_start": s0.t,
        "t_end": sf.t,
        "final_a": sf.a,
        "final_b": sf.b,
        "final_c": sf.c,
        "final_d": sf.d,
        "final_temp": sf.temp,
        "mass_rel_err": mass_rel_err,
        "species_a_rel_err": species_a_err,
        "species_b_rel_err": species_b_err,
        "enthalpy_rel_err": enthalpy_rel_err,
        "status": "ok" if ok else "conservation_violation",
    }


def export_telemetry(result: SimulationResult, out_dir: str | Path) -> Dict[str, Path]:
    """Write full-precision trajectory.csv and summary.json."""
    summary = summarize_run(result)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    csv_path = out / "trajectory.csv"
    json_path = out / "summary.json"

    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["t", "a", "b", "c", "d", "temp"])
        for st in result.trajectory:
            writer.writerow([
                repr(st.t),
                repr(st.a),
                repr(st.b),
                repr(st.c),
                repr(st.d),
                repr(st.temp),
            ])

    json_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
    return {"csv": csv_path, "json": json_path}
EOF

echo "Oracle solution applied to ${PKG_DIR}"
