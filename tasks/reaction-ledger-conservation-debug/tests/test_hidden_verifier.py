"""Hidden deterministic verifier for reaction-ledger-conservation-debug (hardened).

This pytest module never imports candidate code. Every call into the candidate
workspace (REACTOR_APP_DIR) runs in a fresh child process started as
"python3 -I" with cwd outside APP_DIR and a clean environment. The child loads
reactor_sim with importlib only after saving references to the stdlib functions
it uses, captures raw outputs, and returns them as JSON over a dedicated pipe
(file descriptor 3). All assertions and invariant checks run here, in the
parent pytest process, so candidate code cannot alter pytest outcomes.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

import pytest

APP_DIR = os.environ.get("REACTOR_APP_DIR", "/app")
CHILD_TIMEOUT_SEC = 120.0

_CHILD = r"""
import sys, os, json, importlib

_write = os.write
_dumps = json.dumps
_load = json.load
_stdin = sys.stdin
_exc_info = sys.exc_info

# Detach fd 1 from the protocol: candidate prints cannot corrupt results.
_proto_fd = os.dup(1)
os.dup2(2, 1)

def _send(obj):
    data = _dumps(obj, allow_nan=True, default=lambda o: {"__repr__": repr(o)}).encode("utf-8")
    _write(_proto_fd, data)

req = _load(_stdin)
app_dir = req["app_dir"]
sys.path.insert(0, app_dir)

def _state(s):
    return {"t": float(s.t), "a": float(s.a), "b": float(s.b), "c": float(s.c), "d": float(s.d), "temp": float(s.temp)}

def _result(res):
    p = res.params
    return {
        "trajectory": [_state(s) for s in res.trajectory],
        "masses": [float(p.molar_mass_a), float(p.molar_mass_b), float(p.molar_mass_c), float(p.molar_mass_d)],
    }

def op_to_si(a):
    from reactor_sim.units import to_si
    return float(to_si(a["spec"], a["target"]))

def op_simulate(a):
    from reactor_sim.kinetics import simulate_batch
    kw = {}
    if a.get("t_end") is not None:
        kw["t_end"] = a["t_end"]
    return _result(simulate_batch(a["config"], dt=a.get("dt", 0.1), **kw))

def op_ensemble(a):
    import random as _random
    from reactor_sim.ensemble import run_ensemble
    base = a["base_config"]
    snap = _dumps(base, sort_keys=True)
    _random.seed(99991)
    expected = _random.random()
    _random.seed(99991)
    out = {}
    for label, workers in (("seq", 1), ("par", 4)):
        rows = run_ensemble(base, n_trials=a["n_trials"], seed=a["seed"], n_workers=workers, dt=0.1)
        out[label] = json.loads(_dumps(rows, allow_nan=True, default=str))
    out["config_unchanged"] = _dumps(base, sort_keys=True) == snap
    out["global_random_unchanged"] = _random.random() == expected
    return out

def op_checkpoint(a):
    from dataclasses import asdict
    from reactor_sim.checkpoint import save_checkpoint, resume_simulation, load_checkpoint
    from reactor_sim.kinetics import simulate_batch
    cfg = a["config"]
    cont = simulate_batch(cfg, t_end=a["t_end"], dt=0.1)
    part = simulate_batch(cfg, t_end=a["t_mid"], dt=0.1)
    path = a["path"]
    save_checkpoint(path, part)
    resumed = resume_simulation(path, t_end=a["t_end"], dt=0.1)
    with open(path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    raw["state"]["d"] = float(raw["state"].get("d", 0.0)) + 1.0
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(raw, fh)
    tamper_rejected = False
    try:
        load_checkpoint(path)
    except ValueError:
        tamper_rejected = True
    return {"continuous": _result(cont), "resumed": _result(resumed), "tamper_rejected": tamper_rejected}

def op_telemetry(a):
    from reactor_sim.kinetics import simulate_batch, SimulationResult, ReactionState
    from reactor_sim.telemetry import export_telemetry, summarize_run
    res = simulate_batch(a["config"], dt=0.1)
    paths = export_telemetry(res, a["out_dir"])
    with open(str(paths["json"]), "r", encoding="utf-8") as fh:
        summary_text = fh.read()
    with open(str(paths["csv"]), "r", encoding="utf-8") as fh:
        csv_text = fh.read()
    first = res.trajectory[0]
    def _raises_value_error(fn):
        try:
            fn()
        except ValueError:
            return True
        except Exception:
            return False
        return False
    bad = SimulationResult(params=res.params, trajectory=[first, ReactionState(t=0.1, a=float("nan"), b=80.0, c=10.0, d=0.0, temp=325.0)])
    broken = SimulationResult(params=res.params, trajectory=[first, ReactionState(t=0.1, a=50.0, b=80.0, c=10.0, d=0.0, temp=325.0)])
    nan_summary_rejected = _raises_value_error(lambda: summarize_run(bad))
    nan_export_rejected = _raises_value_error(lambda: export_telemetry(bad, a["out_dir"] + "_bad"))
    try:
        broken_status = summarize_run(broken).get("status")
    except Exception as exc:
        broken_status = "raised:" + type(exc).__name__
    return {
        "summary_text": summary_text,
        "csv_text": csv_text,
        "n_points": len(res.trajectory),
        "nan_summary_rejected": nan_summary_rejected,
        "nan_export_rejected": nan_export_rejected,
        "broken_status": broken_status,
    }

ops = {"to_si": op_to_si, "simulate": op_simulate, "ensemble": op_ensemble, "checkpoint": op_checkpoint, "telemetry": op_telemetry}
try:
    value = ops[req["op"]](req.get("args", {}))
    _send({"ok": True, "value": value})
except BaseException:
    et = _exc_info()[0]
    _send({"ok": False, "error": getattr(et, "__name__", "BaseException")})
"""


class CandidateError(Exception):
    pass


def call(op: str, **args):
    """Run one candidate operation in an isolated child and return its raw JSON value."""
    req = json.dumps({"op": op, "app_dir": APP_DIR, "args": args})
    workdir = tempfile.mkdtemp(prefix="reactor_child_")
    proc = subprocess.run(
        [sys.executable, "-I", "-S", "-c", _CHILD],
        input=req,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=workdir,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=CHILD_TIMEOUT_SEC,
        check=False,
    )
    payload = proc.stdout
    if proc.returncode != 0 or not payload.strip():
        raise CandidateError(f"child failed rc={proc.returncode}: {proc.stderr[-2000:]}")
    try:
        data = json.loads(payload)
    except ValueError as exc:
        raise CandidateError(f"child returned non-JSON protocol output: {exc}")
    if not isinstance(data, dict) or not data.get("ok"):
        raise CandidateError(f"{op} raised {data.get('error') if isinstance(data, dict) else 'invalid'}")
    return data["value"]


def call_raises(op: str, **args) -> str:
    try:
        call(op, **args)
    except CandidateError as exc:
        return str(exc)
    return ""


def approx(a: float, b: float, rel: float = 1e-9, abs_: float = 1e-12) -> bool:
    return abs(a - b) <= max(rel * max(abs(a), abs(b)), abs_)


def mass(state: dict, masses: list) -> float:
    return masses[0] * state["a"] + masses[1] * state["b"] + masses[2] * state["c"] + masses[3] * state["d"]


def sim(config: dict, dt=0.1, t_end=None) -> dict:
    res = call("simulate", config=config, dt=dt, t_end=t_end)
    assert res["trajectory"], "empty trajectory"
    return res


def final(res: dict) -> dict:
    return res["trajectory"][-1]


def test_units_exact_conversions_and_dimensional_safety() -> None:
    cases = [
        ("25 degC", "K", 298.15),
        ("0 C", "K", 273.15),
        ("298.15 K", "degC", 25.0),
        ("2.5 bar", "Pa", 250000.0),
        ("125 mmol/L", "mol/m3", 125.0),
        ("40 mM", "mol/m3", 40.0),
        ("1000 cal/mol", "J/mol", 4184.0),
        ("10 kcal/mol", "J/mol", 41840.0),
        ("2.5 min", "s", 150.0),
        ("500 mL", "m3", 5e-4),
    ]
    for spec, target, expected in cases:
        got = call("to_si", spec=spec, target=target)
        assert approx(got, expected, rel=1e-12), f"to_si({spec!r}, {target!r}) = {got}, expected {expected}"
    assert "ValueError" in call_raises("to_si", spec="25 degC", target="Pa")
    assert "ValueError" in call_raises("to_si", spec="1 bar", target="mol/m3")


def test_non_si_config_matches_si_config() -> None:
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
    a = final(sim(si_cfg))
    b = final(sim(lab_cfg))
    for key in ("a", "b", "c", "d", "temp"):
        assert approx(a[key], b[key], rel=1e-9, abs_=1e-9), key


def test_reversible_mass_stoichiometry_and_adiabatic_enthalpy_parametric() -> None:
    rng = random.Random(20261224)
    for _ in range(8):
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
        res = sim(cfg)
        s0, sf, m = res["trajectory"][0], final(res), res["masses"]
        assert approx(sf["t"], cfg["t_end"], rel=0.0, abs_=1e-12)
        assert min(sf["a"], sf["b"], sf["c"], sf["d"]) >= -1e-10
        assert approx(sf["a"] - sf["b"], s0["a"] - s0["b"], rel=1e-8, abs_=1e-8)
        assert approx(sf["a"] + sf["c"] + sf["d"], s0["a"] + s0["c"] + s0["d"], rel=1e-8, abs_=1e-8)
        assert approx(sf["b"] + sf["c"] + sf["d"], s0["b"] + s0["c"] + s0["d"], rel=1e-8, abs_=1e-8)
        assert approx(mass(sf, m), mass(s0, m), rel=1e-8, abs_=1e-8)
        # Adiabatic enthalpy density: rho*Cp*T + dh1*(C + D) + dh3*D (rho_cp default 4.184e6)
        rho_cp = 4.184e6
        h0 = rho_cp * s0["temp"] + cfg["dh1"] * (s0["c"] + s0["d"]) + cfg["dh3"] * s0["d"]
        hf = rho_cp * sf["temp"] + cfg["dh1"] * (sf["c"] + sf["d"]) + cfg["dh3"] * sf["d"]
        assert approx(hf, h0, rel=1e-7, abs_=1e-7)


def test_cooling_direction_and_stiff_regime_accuracy() -> None:
    cool_cfg = {
        "a0": 50.0, "b0": 50.0, "c0": 0.0, "d0": 0.0,
        "temp0": 380.0, "t_cool": 300.0,
        "k1_0": 0.0, "k2_0": 0.0, "k3_0": 0.0,
        "ua_over_v": 4.184e6,
        "t_end": 1.0,
    }
    tf = final(sim(cool_cfg))["temp"]
    expected = 300.0 + 80.0 * math.exp(-1.0)
    assert approx(tf, expected, rel=1e-6, abs_=1e-9)
    assert tf < 380.0

    stiff_cfg = {
        "a0": 150.0, "b0": 120.0, "c0": 5.0, "d0": 0.0,
        "temp0": 350.0, "k1_0": 1.5e7, "ea1": 36000.0,
        "k2_0": 2.0e7, "ea2": 46000.0, "k3_0": 5.0e6, "ea3": 45000.0,
        "ua_over_v": 0.0, "t_end": 1.37,
    }
    coarse = sim(stiff_cfg, dt=0.25)
    fine = sim(stiff_cfg, dt=0.025)
    cf, ff = final(coarse), final(fine)
    assert approx(cf["t"], 1.37, rel=0.0, abs_=1e-12)
    assert min(cf["a"], cf["b"], cf["c"], cf["d"]) >= -1e-10
    assert approx(cf["a"], ff["a"], rel=1e-4, abs_=1e-4)
    assert approx(cf["temp"], ff["temp"], rel=1e-4, abs_=1e-4)
    assert approx(mass(cf, coarse["masses"]), mass(coarse["trajectory"][0], coarse["masses"]), rel=1e-8)


def test_ensemble_determinism_and_immutability() -> None:
    base_cfg = {
        "a0": 110.0, "b0": 90.0, "c0": 15.0, "d0": 2.0,
        "temp0": "50 degC", "k1_0": 4.0e5, "k2_0": 1.0e7, "k3_0": 2.0e5,
        "ua_over_v": 0.0, "t_end": 0.85,
    }
    out = call("ensemble", base_config=base_cfg, n_trials=6, seed=2026)
    assert out["global_random_unchanged"] is True
    assert out["config_unchanged"] is True
    assert out["seq"] == out["par"]
    assert [row["trial_idx"] for row in out["par"]] == list(range(6))
    assert all(row["status"] == "ok" for row in out["par"])


def test_checkpoint_split_equivalence_and_tamper_detection(tmp_path: Path) -> None:
    cfg = {
        "a0": 140.0, "b0": 110.0, "c0": 20.0, "d0": 5.0,
        "temp0": 335.0, "k1_0": 5.0e5, "k2_0": 8.0e6, "k3_0": 4.0e5,
        "ua_over_v": 0.0, "t_end": 1.37,
    }
    out = call("checkpoint", config=cfg, t_end=1.37, t_mid=0.53, path=str(tmp_path / "mid.json"))
    cont = final(out["continuous"])
    res = final(out["resumed"])
    assert approx(res["t"], 1.37, rel=0.0, abs_=1e-12)
    for key in ("a", "b", "c", "d", "temp"):
        assert approx(res[key], cont[key], rel=1e-7, abs_=1e-7), key
    assert out["tamper_rejected"] is True


def test_telemetry_rejects_non_finite_and_preserves_precision(tmp_path: Path) -> None:
    import csv
    import io

    cfg = {
        "a0": 100.0, "b0": 80.0, "c0": 10.0, "d0": 0.0,
        "temp0": 325.0, "k1_0": 4.0e5, "k2_0": 5.0e6, "k3_0": 3.0e5,
        "ua_over_v": 0.0, "t_end": 0.75,
    }
    out = call("telemetry", config=cfg, out_dir=str(tmp_path / "out"))
    summary = json.loads(out["summary_text"])
    assert summary["status"] == "ok"
    assert summary["mass_rel_err"] < 1e-7
    assert summary["enthalpy_rel_err"] < 1e-6
    rows = list(csv.DictReader(io.StringIO(out["csv_text"])))
    assert len(rows) == out["n_points"]
    m = [0.044, 0.056, 0.100, 0.100]
    m0 = sum(mi * float(rows[0][k]) for mi, k in zip(m, ("a", "b", "c", "d")))
    mf = sum(mi * float(rows[-1][k]) for mi, k in zip(m, ("a", "b", "c", "d")))
    assert abs(mf - m0) / m0 < 1e-7
    assert out["nan_summary_rejected"] is True
    assert out["nan_export_rejected"] is True
    assert out["broken_status"] != "ok"
