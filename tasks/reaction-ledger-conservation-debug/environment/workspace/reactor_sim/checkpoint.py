"""Checkpoint save, load, and resume utilities."""

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
from typing import Any, Dict, Tuple

from .kinetics import ReactionParams, ReactionState, SimulationResult, simulate_batch


def save_checkpoint(path: str | Path, result: SimulationResult) -> Path:
    """Save final simulation state and parameters to JSON."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    final = result.final_state
    # BUG: omits species 'd' and writes no integrity digest
    payload = {
        "schema": "reactor-checkpoint-v1",
        "params": asdict(result.params),
        "state": {
            "t": round(final.t, 4),
            "a": round(final.a, 4),
            "b": round(final.b, 4),
            "c": round(final.c, 4),
            "temp": round(final.temp, 4),
        },
    }
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out


def load_checkpoint(path: str | Path) -> Tuple[ReactionParams, ReactionState]:
    """Load checkpoint state and parameters from JSON."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    params = ReactionParams(**raw["params"])
    st = raw["state"]
    state = ReactionState(
        t=float(st["t"]),
        a=float(st["a"]),
        b=float(st["b"]),
        c=float(st["c"]),
        d=float(st.get("d", 0.0)),
        temp=float(st["temp"]),
    )
    return params, state


def resume_simulation(
    checkpoint_path: str | Path,
    *,
    t_end: float | str,
    dt: float | str = 0.1,
) -> SimulationResult:
    """Resume a batch simulation from a saved checkpoint."""
    params, state = load_checkpoint(checkpoint_path)
    cfg: Dict[str, Any] = asdict(params)
    return simulate_batch(cfg, t_end=t_end, dt=dt, initial_state=state)
