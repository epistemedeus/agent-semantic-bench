"""Shallow smoke tests for reactor_sim (pass on initial repo state)."""

from pathlib import Path

from reactor_sim.checkpoint import load_checkpoint, save_checkpoint
from reactor_sim.ensemble import run_ensemble
from reactor_sim.kinetics import simulate_batch
from reactor_sim.telemetry import export_telemetry
from reactor_sim.units import to_si


def test_smoke_units_basic() -> None:
    assert to_si("300 K", "K") == 300.0
    assert to_si("25 degC", "K") > 290.0
    assert to_si("1 kJ/mol", "J/mol") == 1000.0


def test_smoke_batch_and_export(tmp_path: Path) -> None:
    cfg = {
        "a0": 100.0,
        "b0": 100.0,
        "c0": 0.0,
        "d0": 0.0,
        "temp0": 300.0,
        "t_end": 0.2,
        "k2_0": 0.0,
        "ua_over_v": 0.0,
    }
    res = simulate_batch(cfg, dt=0.1)
    assert len(res.trajectory) >= 2
    assert res.final_state.a <= 100.0
    paths = export_telemetry(res, tmp_path / "telemetry")
    assert paths["csv"].exists()
    assert paths["json"].exists()


def test_smoke_checkpoint_roundtrip(tmp_path: Path) -> None:
    cfg = {"a0": 50.0, "b0": 50.0, "temp0": 300.0, "t_end": 0.2, "k2_0": 0.0}
    res = simulate_batch(cfg, dt=0.1)
    ckpt = save_checkpoint(tmp_path / "ckpt.json", res)
    params, state = load_checkpoint(ckpt)
    assert params.rho_cp > 0.0
    assert state.t > 0.0


def test_smoke_ensemble_runs() -> None:
    cfg = {"a0": 50.0, "b0": 50.0, "temp0": 300.0, "t_end": 0.2, "k2_0": 0.0}
    out = run_ensemble(cfg, n_trials=3, seed=7, n_workers=1, dt=0.1)
    assert len(out) == 3
