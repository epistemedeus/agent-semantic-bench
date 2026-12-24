"""CLI entry point for reactor_sim."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .kinetics import simulate_batch
from .telemetry import export_telemetry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run reactor_sim batch simulation")
    parser.add_argument("--config", required=True, help="Path to JSON config file")
    parser.add_argument("--out", required=True, help="Output directory for telemetry")
    parser.add_argument("--dt", type=float, default=0.1, help="Base step size in seconds")
    args = parser.parse_args(argv)

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    res = simulate_batch(cfg, dt=args.dt)
    export_telemetry(res, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
