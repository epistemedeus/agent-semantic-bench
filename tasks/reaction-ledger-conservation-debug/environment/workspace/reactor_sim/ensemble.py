"""Stochastic parameter-perturbation ensemble runner."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import random
from typing import Any, Dict, List

from .kinetics import simulate_batch
from .telemetry import summarize_run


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
    """Run n_trials perturbed simulations and return trial summaries."""
    if n_trials <= 0:
        raise ValueError("n_trials must be positive")
    if n_workers <= 0:
        raise ValueError("n_workers must be positive")

    # BUG: touches global random state, non-deterministic under ThreadPoolExecutor
    random.seed(seed)

    def _run_one(trial_idx: int) -> Dict[str, Any]:
        # BUG: mutates caller's base_config dict in place
        cfg = base_config
        cfg["temp0"] = float(cfg.get("temp0", 300.0)) + random.gauss(0.0, temp_sigma_k)
        cfg["k1_0"] = float(cfg.get("k1_0", 2.5e5)) * (1.0 + random.gauss(0.0, k1_rel_sigma))
        res = simulate_batch(cfg, dt=dt)
        summary = summarize_run(res)
        summary["trial_idx"] = trial_idx
        summary["perturbed_temp0"] = cfg["temp0"]
        summary["perturbed_k1_0"] = cfg["k1_0"]
        return summary

    if n_workers == 1:
        return [_run_one(i) for i in range(n_trials)]

    with ThreadPoolExecutor(max_workers=n_workers) as pool:
        return list(pool.map(_run_one, range(n_trials)))
