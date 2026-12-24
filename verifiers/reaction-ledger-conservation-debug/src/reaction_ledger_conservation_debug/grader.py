"""Isolated deterministic grader for reaction-ledger-conservation-debug workspaces."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict

_HARNESS_CODE = r'''
import csv
import json
import math
from pathlib import Path
import random
import sys
import tempfile

ws = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ws))

from reactor_sim.checkpoint import load_checkpoint, resume_simulation, save_checkpoint
from reactor_sim.ensemble import run_ensemble
from reactor_sim.kinetics import ReactionState, SimulationResult, simulate_batch
from reactor_sim.telemetry import export_telemetry, summarize_run
from reactor_sim.units import to_si

checks = {}

def run_check(name, fn):
    try:
        fn()
        checks[name] = {"passed": True, "error": None}
    except Exception as exc:
        checks[name] = {"passed": False, "error": f"{type(exc).__name__}: {exc}"}

def check_units():
    assert abs(to_si("25 degC", "K") - 298.15) < 1e-12
    assert abs(to_si("0 C", "K") - 273.15) < 1e-12
    assert abs(to_si("2.5 bar", "Pa") - 250000.0) < 1e-6
    assert abs(to_si("125 mmol/L", "mol/m3") - 125.0) < 1e-9
    assert abs(to_si("1000 cal/mol", "J/mol") - 4184.0) < 1e-9
    try:
        to_si("25 degC", "Pa")
        raise AssertionError("Expected ValueError on incompatible units")
    except ValueError:
        pass

def check_non_si_equivalence():
    si_cfg = {
        "a0": 120.0, "b0": 95.0, "c0": 10.0, "d0": 0.0,
        "temp0": 318.15, "t_cool": 298.15,
        "ea1": 41840.0, "ea2": 52300.0, "ea3": 46024.0,
        "dh1": -41840.0, "dh3": -16736.0,
        "k1_0": 3.0e5, "k2_0": 2.0e6, "k3_0": 5.0e4,
        "ua_over_v": 0.0, "t_end": 1.2,
    }
    lab_cfg = {
        "a0": "120 mmol/L", "b0": "95 mM", "c0": "0.01 mol/L", "d0": "0 mol/m3",
        "temp0": "45 degC", "t_cool": "25 C",
        "ea1": "10 kcal/mol", "ea2": "12.5 kcal/mol", "ea3": "11000 cal/mol",
        "dh1": "-10 kcal/mol", "dh3": "-4 kcal/mol",
        "k1_0": 3.0e5, "k2_0": 2.0e6, "k3_0": 5.0e4,
        "ua_over_v": 0.0, "t_end": "0.02 min",
    }
    r1 = simulate_batch(si_cfg, dt=0.1)
    r2 = simulate_batch(lab_cfg, dt=0.1)
    for attr in ("a", "b", "c", "d", "temp"):
        assert abs(getattr(r1.final_state, attr) - getattr(r2.final_state, attr)) < 1e-7

def check_parametric_conservation():
    rng = random.Random(20261224)
    for _ in range(6):
        cfg = {
            "a0": rng.uniform(40.0, 220.0),
            "b0": rng.uniform(40.0, 220.0),
            "c0": rng.uniform(5.0, 60.0),
            "d0": rng.uniform(0.0, 20.0),
            "temp0": rng.uniform(310.0, 360.0),
            "k1_0": rng.uniform(2.0e5, 8.0e5),
            "ea1": rng.uniform(38000.0, 44000.0),
            "k2_0": rng.uniform(5.0e6, 3.0e7),
            "ea2": rng.uniform(48000.0, 54000.0),
            "k3_0": rng.uniform(1.0e5, 8.0e5),
            "ea3": rng.uniform(44000.0, 50000.0),
            "dh1": rng.uniform(-55000.0, -30000.0),
            "dh3": rng.uniform(-25000.0, -10000.0),
            "ua_over_v": 0.0,
            "t_end": rng.uniform(0.7, 1.9),
        }
        res = simulate_batch(cfg, dt=0.1)
        s0, sf, p = res.trajectory[0], res.final_state, res.params
        assert abs(sf.t - cfg["t_end"]) < 1e-12
        assert min(sf.a, sf.b, sf.c, sf.d) >= -1e-10
        assert abs((sf.a - sf.b) - (s0.a - s0.b)) < 1e-6
        assert abs((sf.a + sf.c + sf.d) - (s0.a + s0.c + s0.d)) < 1e-6
        assert abs((sf.b + sf.c + sf.d) - (s0.b + s0.c + s0.d)) < 1e-6
        m0, mf = s0.total_mass_density(p), sf.total_mass_density(p)
        assert abs(mf - m0) / max(abs(m0), 1e-12) < 1e-7
        h0, hf = s0.adiabatic_enthalpy_density(p), sf.adiabatic_enthalpy_density(p)
        assert abs(hf - h0) / max(abs(h0), 1e-12) < 1e-6

def check_cooling_and_stiffness():
    cool_cfg = {
        "a0": 50.0, "b0": 50.0, "c0": 0.0, "d0": 0.0,
        "temp0": 380.0, "t_cool": 300.0,
        "k1_0": 0.0, "k2_0": 0.0, "k3_0": 0.0,
        "ua_over_v": 4.184e6, "t_end": 1.0,
    }
    res_cool = simulate_batch(cool_cfg, dt=0.1)
    expected = 300.0 + 80.0 * math.exp(-1.0)
    assert abs(res_cool.final_state.temp - expected) / expected < 1e-5

    stiff_cfg = {
        "a0": 150.0, "b0": 120.0, "c0": 5.0, "d0": 0.0,
        "temp0": 350.0, "k1_0": 1.5e7, "ea1": 36000.0,
        "k2_0": 2.0e7, "ea2": 46000.0, "k3_0": 5.0e6, "ea3": 45000.0,
        "ua_over_v": 0.0, "t_end": 1.37,
    }
    coarse = simulate_batch(stiff_cfg, dt=0.25)
    fine = simulate_batch(stiff_cfg, dt=0.025)
    assert abs(coarse.final_state.t - 1.37) < 1e-12
    assert abs(coarse.final_state.a - fine.final_state.a) < 1e-2
    assert abs(coarse.final_state.temp - fine.final_state.temp) < 1e-2

def check_ensemble():
    base_cfg = {
        "a0": 110.0, "b0": 90.0, "c0": 15.0, "d0": 2.0,
        "temp0": "50 degC", "k1_0": 4.0e5, "k2_0": 1.0e7, "k3_0": 2.0e5,
        "ua_over_v": 0.0, "t_end": 0.85,
    }
    snap = json.dumps(base_cfg, sort_keys=True)
    random.seed(99991)
    expected_next = random.random()
    random.seed(99991)
    seq = run_ensemble(base_cfg, n_trials=6, seed=2026, n_workers=1, dt=0.1)
    par = run_ensemble(base_cfg, n_trials=6, seed=2026, n_workers=4, dt=0.1)
    assert random.random() == expected_next
    assert json.dumps(base_cfg, sort_keys=True) == snap
    assert seq == par

def check_checkpoint():
    with tempfile.TemporaryDirectory() as td:
        cfg = {
            "a0": 140.0, "b0": 110.0, "c0": 20.0, "d0": 5.0,
            "temp0": 335.0, "k1_0": 5.0e5, "k2_0": 8.0e6, "k3_0": 4.0e5,
            "ua_over_v": 0.0, "t_end": 1.37,
        }
        cont = simulate_batch(cfg, t_end=1.37, dt=0.1)
        part = simulate_batch(cfg, t_end=0.53, dt=0.1)
        ckpt = save_checkpoint(Path(td) / "mid.json", part)
        resumed = resume_simulation(ckpt, t_end=1.37, dt=0.1)
        for attr in ("t", "a", "b", "c", "d", "temp"):
            assert abs(getattr(resumed.final_state, attr) - getattr(cont.final_state, attr)) < 1e-6
        raw = json.loads(ckpt.read_text(encoding="utf-8"))
        raw["state"]["d"] = raw["state"]["d"] + 1.0
        ckpt.write_text(json.dumps(raw), encoding="utf-8")
        try:
            load_checkpoint(ckpt)
            raise AssertionError("Expected ValueError on tampered checkpoint")
        except ValueError:
            pass

def check_telemetry():
    with tempfile.TemporaryDirectory() as td:
        cfg = {
            "a0": 100.0, "b0": 80.0, "c0": 10.0, "d0": 0.0,
            "temp0": 325.0, "k1_0": 4.0e5, "k2_0": 5.0e6, "k3_0": 3.0e5,
            "ua_over_v": 0.0, "t_end": 0.75,
        }
        res = simulate_batch(cfg, dt=0.1)
        paths = export_telemetry(res, Path(td) / "out")
        summary = json.loads(paths["json"].read_text(encoding="utf-8"))
        assert summary["status"] == "ok"
        assert summary["mass_rel_err"] < 1e-7
        with paths["csv"].open("r", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        p = res.params
        m0 = p.molar_mass_a * float(rows[0]["a"]) + p.molar_mass_b * float(rows[0]["b"]) + p.molar_mass_c * float(rows[0]["c"]) + p.molar_mass_d * float(rows[0]["d"])
        mf = p.molar_mass_a * float(rows[-1]["a"]) + p.molar_mass_b * float(rows[-1]["b"]) + p.molar_mass_c * float(rows[-1]["c"]) + p.molar_mass_d * float(rows[-1]["d"])
        assert abs(mf - m0) / m0 < 1e-7

        bad_res = SimulationResult(
            params=res.params,
            trajectory=[res.trajectory[0], ReactionState(t=0.1, a=float("nan"), b=80.0, c=10.0, d=0.0, temp=325.0)],
        )
        try:
            summarize_run(bad_res)
            raise AssertionError("Expected ValueError on NaN telemetry")
        except ValueError:
            pass

for name, fn in [
    ("units", check_units),
    ("non_si_equivalence", check_non_si_equivalence),
    ("parametric_conservation", check_parametric_conservation),
    ("cooling_and_stiffness", check_cooling_and_stiffness),
    ("ensemble", check_ensemble),
    ("checkpoint", check_checkpoint),
    ("telemetry", check_telemetry),
]:
    run_check(name, fn)

passed = all(c["passed"] for c in checks.values())
print(json.dumps({"passed": passed, "reward": 1.0 if passed else 0.0, "checks": checks}))
'''


@dataclass(frozen=True)
class GradeResult:
    passed: bool
    reward: float
    checks: Dict[str, Dict[str, Any]]
    stderr: str = ""


def grade_workspace(workspace_dir: str | Path, timeout_sec: float = 60.0) -> GradeResult:
    """Run the deterministic hidden verifier against workspace_dir in a clean subprocess."""
    proc = subprocess.run(
        [sys.executable, "-c", _HARNESS_CODE, str(Path(workspace_dir).resolve())],
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return GradeResult(passed=False, reward=0.0, checks={}, stderr=proc.stderr.strip())
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    return GradeResult(
        passed=bool(data["passed"]),
        reward=float(data["reward"]),
        checks=dict(data["checks"]),
        stderr=proc.stderr.strip(),
    )
