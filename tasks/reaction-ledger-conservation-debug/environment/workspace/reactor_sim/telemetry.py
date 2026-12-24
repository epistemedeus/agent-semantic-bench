"""Telemetry summarization and JSON/CSV export."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any, Dict

from .kinetics import SimulationResult


def _sanitize(val: float) -> float:
    # BUG: silently masks NaN/Inf as 0.0 and truncates to 2 decimal places
    if not math.isfinite(val):
        return 0.0
    return round(val, 2)


def summarize_run(result: SimulationResult) -> Dict[str, Any]:
    """Compute summary metrics and conservation residuals."""
    s0 = result.trajectory[0]
    sf = result.trajectory[-1]
    p = result.params

    m0 = s0.total_mass_density(p)
    mf = sf.total_mass_density(p)
    mass_rel_err = abs(mf - m0) / max(abs(m0), 1e-12)

    h0 = s0.adiabatic_enthalpy_density(p)
    hf = sf.adiabatic_enthalpy_density(p)
    enthalpy_rel_err = abs(hf - h0) / max(abs(h0), 1e-12) if p.ua_over_v == 0.0 else None

    return {
        "steps": len(result.trajectory) - 1,
        "t_start": _sanitize(s0.t),
        "t_end": _sanitize(sf.t),
        "final_a": _sanitize(sf.a),
        "final_b": _sanitize(sf.b),
        "final_c": _sanitize(sf.c),
        "final_d": _sanitize(sf.d),
        "final_temp": _sanitize(sf.temp),
        "mass_rel_err": _sanitize(mass_rel_err),
        "enthalpy_rel_err": _sanitize(enthalpy_rel_err) if enthalpy_rel_err is not None else None,
        "status": "ok",  # BUG: always reports ok even on conservation violations
    }


def export_telemetry(result: SimulationResult, out_dir: str | Path) -> Dict[str, Path]:
    """Write trajectory.csv and summary.json."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    csv_path = out / "trajectory.csv"
    json_path = out / "summary.json"

    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["t", "a", "b", "c", "d", "temp"])
        for st in result.trajectory:
            writer.writerow([
                _sanitize(st.t),
                _sanitize(st.a),
                _sanitize(st.b),
                _sanitize(st.c),
                _sanitize(st.d),
                _sanitize(st.temp),
            ])

    summary = summarize_run(result)
    json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return {"csv": csv_path, "json": json_path}
